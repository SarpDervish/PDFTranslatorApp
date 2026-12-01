"""PDF okuma, parçalara bölme, analiz ve çeviri (Gemini / Ollama)."""
import hashlib
import json
import os
import re
import time
from pathlib import Path

import pymupdf
import requests

WORK_ROOT = Path(os.environ.get("PDFTR_HOME", Path.home() / "PDFTranslator"))
IMG = "⟦IMG{}⟧"
IMG_RE = re.compile(r"⟦IMG(\d+)⟧")


# ---------------------------------------------------------------- PDF okuma
def book_dir(pdf_bytes: bytes, name: str) -> Path:
    h = hashlib.sha1(pdf_bytes).hexdigest()[:10]
    d = WORK_ROOT / f"{Path(name).stem[:40]}-{h}"
    (d / "img").mkdir(parents=True, exist_ok=True)
    return d


def extract(pdf_path: Path, img_dir: Path, min_side=80):
    """Sayfa sırasına göre paragraf ve görsel listesi döndürür.
    Her öğe: {"t": "p", "text": ...} veya {"t": "img", "id": n, "file": ...}"""
    doc = pymupdf.open(pdf_path)
    items, n_img = [], 0
    for page in doc:
        parts = []  # (y, x, item)
        for b in page.get_text("blocks", flags=pymupdf.TEXT_DEHYPHENATE | pymupdf.TEXT_PRESERVE_WHITESPACE):
            if b[6] != 0:
                continue
            txt = re.sub(r"\s*\n\s*", " ", b[4]).strip()
            if not txt or re.fullmatch(r"[\divxlcIVXLC\-–. ]{1,8}", txt):  # sayfa numaraları
                continue
            parts.append((b[1], b[0], {"t": "p", "text": txt}))
        # Gömülü resimler
        rects = []
        for info in page.get_image_info(xrefs=True):
            r = pymupdf.Rect(info["bbox"]) & page.rect
            if r.width >= min_side and r.height >= min_side:
                rects.append(r)
        # Vektör çizimler (grafikler, şemalar)
        try:
            for r in page.cluster_drawings():
                if r.width >= min_side and r.height >= min_side and r.get_area() < page.rect.get_area() * 0.9:
                    rects.append(r)
        except Exception:
            pass
        for r in _merge(rects):
            n_img += 1
            f = img_dir / f"{n_img}.png"
            page.get_pixmap(clip=r, dpi=150).save(f)
            parts.append((r.y0, r.x0, {"t": "img", "id": n_img, "file": f.name}))
        parts.sort(key=lambda p: (round(p[0] / 5), p[1]))
        items += [p[2] for p in parts]
    return _join_broken(items)


def _merge(rects):
    rects = [pymupdf.Rect(r) for r in rects]
    changed = True
    while changed:
        changed = False
        for i in range(len(rects)):
            for j in range(i + 1, len(rects)):
                if rects[i].intersects(rects[j]):
                    rects[i] |= rects.pop(j)
                    changed = True
                    break
            if changed:
                break
    return rects


def _join_broken(items):
    """Sayfa sonunda bölünmüş paragrafları birleştirir."""
    out = []
    for it in items:
        prev = out[-1] if out else None
        if (it["t"] == "p" and prev and prev["t"] == "p"
                and not re.search(r"[.!?:;\"”’)]$", prev["text"]) and it["text"][:1].islower()):
            prev["text"] += " " + it["text"]
        else:
            out.append(it)
    return out


def chunk(items, max_chars):
    """Paragrafları max_chars boyutunda parçalara toplar. Görseller yer tutucu olur."""
    chunks, cur, size = [], [], 0
    for it in items:
        s = it["text"] if it["t"] == "p" else IMG.format(it["id"])
        if cur and size + len(s) > max_chars:
            chunks.append("\n\n".join(cur))
            cur, size = [], 0
        cur.append(s)
        size += len(s) + 2
    if cur:
        chunks.append("\n\n".join(cur))
    return chunks


# ---------------------------------------------------------------- Modeller
class QuotaExhausted(Exception):
    pass


def ask_gemini(prompt, models, key, system=None, json_mode=False):
    """models: virgülle ayrılmış liste. Biri yoğun/erişilemezse sıradakine geçer."""
    body = {"contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {"temperature": 0.3}}
    if system:
        body["systemInstruction"] = {"parts": [{"text": system}]}
    if json_mode:
        body["generationConfig"]["responseMimeType"] = "application/json"
    names = [m.strip() for m in models.split(",") if m.strip()]
    last = ""
    for rnd in range(4):  # tüm listeyi birkaç tur dene
        quota_day = 0
        for model in names:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
            r = requests.post(url, json=body, headers={"x-goog-api-key": key}, timeout=300)
            if r.status_code == 200:
                d = r.json()
                try:
                    parts = d["candidates"][0]["content"]["parts"]
                    return "".join(p.get("text", "") for p in parts if not p.get("thought"))
                except (KeyError, IndexError):
                    raise RuntimeError(f"Gemini boş yanıt verdi: {str(d)[:300]}")
            last = f"{model}: {r.status_code} {r.text[:200]}"
            if r.status_code == 429:
                if "PerDay" in r.text or "per day" in r.text.lower():
                    quota_day += 1
                    continue
                m = re.search(r'"retryDelay":\s*"(\d+)', r.text)
                time.sleep(int(m.group(1)) + 2 if m else 20)
            elif r.status_code in (404, 503) or r.status_code >= 500:
                continue  # sıradaki modeli dene
            else:
                raise RuntimeError(f"Gemini hatası {last}")
        if quota_day == len(names):
            raise QuotaExhausted("Gemini günlük ücretsiz kotası doldu.")
        time.sleep(15 * (rnd + 1))
    raise QuotaExhausted(f"Gemini şu an yanıt vermiyor ({last}).")


def ask_ollama(prompt, model, system=None, json_mode=False, host="http://localhost:11434"):
    msgs = ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": prompt}]
    body = {"model": model, "messages": msgs, "stream": False, "think": False,
            "options": {"temperature": 0.3, "num_ctx": 16384}}
    if json_mode:
        body["format"] = "json"
    r = requests.post(f"{host}/api/chat", json=body, timeout=1800)
    if r.status_code != 200:
        raise RuntimeError(f"Ollama hatası {r.status_code}: {r.text[:300]}")
    return re.sub(r"<think>.*?</think>", "", r.json()["message"]["content"], flags=re.S).strip()


# ---------------------------------------------------------------- Kitap
class Book:
    def __init__(self, folder: Path):
        self.dir = Path(folder)
        self.f = self.dir / "state.json"
        self.s = json.loads(self.f.read_text("utf-8")) if self.f.exists() else {}

    def save(self):
        tmp = self.f.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.s, ensure_ascii=False, indent=1), "utf-8")
        tmp.replace(self.f)

    @classmethod
    def create(cls, pdf_bytes, name):
        d = book_dir(pdf_bytes, name)
        b = cls(d)
        if not b.s:
            pdf = d / "source.pdf"
            pdf.write_bytes(pdf_bytes)
            items = extract(pdf, d / "img")
            b.s = {"name": Path(name).stem, "items": items, "analysis": None,
                   "glossary": [], "chunks": [], "out": [], "chunk_size": None}
            b.save()
        return b

    @property
    def text_len(self):
        return sum(len(i["text"]) for i in self.s["items"] if i["t"] == "p")

    # ---- motor seçimi
    def _ask(self, cfg, prompt, system=None, json_mode=False):
        if cfg["engine"] == "gemini" and not cfg.get("_gemini_off"):
            try:
                return ask_gemini(prompt, cfg["gemini_model"], cfg["key"], system, json_mode)
            except QuotaExhausted:
                if not cfg.get("fallback"):
                    raise
                cfg["_gemini_off"] = True
        return ask_ollama(prompt, cfg["ollama_model"], system, json_mode)

    # ---- 1) Analiz + sözlük
    def analyze(self, cfg):
        paras = [i["text"] for i in self.s["items"] if i["t"] == "p"]
        full = "\n\n".join(paras)
        n = len(full)
        sample = full[:12000] + ("\n\n[...]\n\n" + full[n // 2: n // 2 + 6000] if n > 20000 else "")
        prompt = f"""Aşağıda bir kitaptan örnek metin var. Türkçeye çeviri hazırlığı için analiz et.
JSON döndür:
{{"title": "...", "language": "kaynak dil", "genre": "tür", "summary": "Türkçe 2-3 cümle konu özeti",
 "tone": "anlatım tonu ve üslup notları (Türkçe)",
 "glossary": [{{"term": "kaynak terim", "tr": "Türkçede kullanılacak karşılık", "note": "kısa not"}}]}}
Sözlük kuralları: Karakter, yer, kurum, büyü/teknoloji, ırk, unvan gibi özel ve lore terimlerini listele (en fazla 80).
Özel isimler ve lore'a özgü terimler genelde aynen kalmalı ("tr" = orijinal). Yerleşik Türkçe karşılığı olanları (ör. genel kavramlar) çevir.

METİN:
{sample}"""
        a = json.loads(_strip_json(self._ask(cfg, prompt, json_mode=True)))
        self.s["analysis"] = {k: a.get(k, "") for k in ("title", "language", "genre", "summary", "tone")}
        self.s["glossary"] = [{"term": g.get("term", ""), "tr": g.get("tr", ""), "note": g.get("note", "")}
                              for g in a.get("glossary", []) if g.get("term")]
        self.save()

    # ---- 2) Çeviri
    def prepare(self, chunk_size):
        if self.s["chunk_size"] != chunk_size or not self.s["chunks"]:
            done = any(self.s["out"])
            if done and self.s["chunks"]:
                return  # çeviri başladıysa parçalamayı değiştirme
            self.s["chunks"] = chunk(self.s["items"], chunk_size)
            self.s["out"] = [None] * len(self.s["chunks"])
            self.s["chunk_size"] = chunk_size
            self.save()

    def system_prompt(self):
        a = self.s["analysis"] or {}
        gl = "\n".join(f"- {g['term']} → {g['tr']}" for g in self.s["glossary"] if g.get("term"))
        return f"""Sen deneyimli bir edebi çevirmensin. Kitabı akıcı, doğal ve dilbilgisi kusursuz Türkçeye çeviriyorsun.
Kitap: {a.get('title', '')} | Tür: {a.get('genre', '')}
Konu: {a.get('summary', '')}
Üslup: {a.get('tone', '')}

Kurallar:
1. Anlamı, tonu ve üslubu koru; kelime kelime değil, doğal Türkçe yaz.
2. Sözlükteki terimleri HER ZAMAN aynen sözlükteki gibi kullan. Türkçe ek gerekirse kesme işaretiyle ekle (ör. Hogwarts'a).
3. Lore'a özgü özel isim ve terimleri İngilizce/orijinal bırak; genel kelimeleri çevir.
4. Paragraf yapısını koru (paragraflar arasında boş satır). ⟦IMG..⟧ işaretlerini aynen ve aynı yerde bırak.
5. Sadece çeviriyi yaz. En sona, sözlükte olmayan yeni özel isim/lore terimi geçtiyse şu formatta ekle:
### TERMS
kaynak terim => kullandığın karşılık

SÖZLÜK:
{gl}"""

    def translate_next(self, cfg):
        """Sıradaki çevrilmemiş parçayı çevirir. Kalan parça sayısını döndürür (0 = bitti)."""
        todo = [i for i, o in enumerate(self.s["out"]) if o is None]
        if not todo:
            return 0
        i = todo[0]
        prev = self.s["out"][i - 1][-800:] if i > 0 and self.s["out"][i - 1] else ""
        prompt = (f"Önceki çevrilen bölümün sonu (bağlam için, tekrar çevirme):\n{prev}\n\n" if prev else "")
        prompt += f"Şu metni Türkçeye çevir:\n\n{self.s['chunks'][i]}"
        res = self._ask(cfg, prompt, system=self.system_prompt())
        res, terms = _split_terms(res)
        known = {g["term"].lower() for g in self.s["glossary"]}
        for t, tr in terms:
            if t.lower() not in known:
                self.s["glossary"].append({"term": t, "tr": tr, "note": "çeviri sırasında eklendi"})
                known.add(t.lower())
        # kaybolan görsel işaretlerini sona ekle
        for n in IMG_RE.findall(self.s["chunks"][i]):
            if IMG.format(n) not in res:
                res += "\n\n" + IMG.format(n)
        self.s["out"][i] = res.strip()
        self.save()
        return len(todo) - 1

    def reset_translation(self):
        self.s["out"] = [None] * len(self.s["chunks"])
        self.save()


def _strip_json(t):
    t = t.strip()
    t = re.sub(r"^```(?:json)?|```$", "", t, flags=re.M).strip()
    return t[t.find("{"): t.rfind("}") + 1]


def _split_terms(text):
    parts = re.split(r"\n\s*#{2,3}\s*TERMS\s*\n", text, maxsplit=1)
    terms = []
    if len(parts) == 2:
        for line in parts[1].splitlines():
            if "=>" in line:
                a, b = (x.strip(" -*\t") for x in line.split("=>", 1))
                if a and b and len(a) < 60:
                    terms.append((a, b))
    return parts[0].strip(), terms


def list_books():
    if not WORK_ROOT.exists():
        return []
    return sorted([d for d in WORK_ROOT.iterdir() if (d / "state.json").exists()],
                  key=lambda d: d.stat().st_mtime, reverse=True)
