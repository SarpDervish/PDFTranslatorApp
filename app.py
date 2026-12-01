"""PDF Kitap Çevirmeni: streamlit run app.py"""
import os
import threading
import time
from pathlib import Path

import pandas as pd
import requests
import streamlit as st

from core import Book, QuotaExhausted, list_books
from export import to_epub, to_pdf

try:
    from dotenv import load_dotenv
    load_dotenv(Path(__file__).with_name(".env"))
except ImportError:
    pass

st.set_page_config(page_title="PDF Kitap Çevirmeni", page_icon="📖", layout="centered")
st.title("📖 PDF Kitap Çevirmeni")


def ollama_models():
    try:
        return [m["name"] for m in requests.get("http://localhost:11434/api/tags", timeout=2).json()["models"]]
    except Exception:
        return []


# ---------------------------------------------------------------- Ayarlar
with st.sidebar:
    st.header("Ayarlar")
    key = os.environ.get("GEMINI_API_KEY", "")
    om = ollama_models()
    engines = ["Gemini (ücretsiz API)", "Ollama (yerel, sınırsız)"]
    engine = st.radio("Çeviri motoru", engines, index=0 if key else 1)
    gemini_model = st.text_input("Gemini modelleri (sırayla denenir)",
                                 os.environ.get("GEMINI_MODEL", "gemini-flash-latest, gemini-3.5-flash, gemini-flash-lite-latest"))
    if om:
        ollama_model = st.selectbox("Ollama modeli", om)
    else:
        ollama_model = st.text_input("Ollama modeli", "gemma3:12b")
        st.caption("Ollama çalışmıyor ya da model yok. README'ye bak.")
    fallback = st.checkbox("Gemini kotası dolunca Ollama ile devam et", value=bool(om))
    with st.expander("Gemini API anahtarı", expanded=not key):
        new_key = st.text_input("Anahtar", value=key, type="password")
        if st.button("Anahtarı kaydet") and new_key.strip():
            Path(__file__).with_name(".env").write_text(f"GEMINI_API_KEY={new_key.strip()}\n")
            os.environ["GEMINI_API_KEY"] = key = new_key.strip()
            st.success("Kaydedildi.")

cfg = {"engine": "gemini" if engine == engines[0] else "ollama", "key": key,
       "gemini_model": gemini_model, "ollama_model": ollama_model, "fallback": fallback}
chunk_size = 12000 if cfg["engine"] == "gemini" else 4000

# ---------------------------------------------------------------- Kitap seç
books = list_books()
tab_new, tab_old = st.tabs(["Yeni PDF yükle", f"Kitaplarım ({len(books)})"])
with tab_new:
    up = st.file_uploader("PDF dosyası", type="pdf")
    if up and st.button("Kitabı aç", type="primary"):
        with st.spinner("PDF okunuyor, görseller ayıklanıyor..."):
            st.session_state.book = str(Book.create(up.getvalue(), up.name).dir)
with tab_old:
    for d in books:
        if st.button(d.name, key=d.name, width="stretch"):
            st.session_state.book = str(d)

if "book" not in st.session_state:
    st.info("Başlamak için bir PDF yükle.")
    st.stop()

book = Book(st.session_state.book)
s = book.s
n_img = sum(1 for i in s["items"] if i["t"] == "img")
st.subheader(s["name"])
st.caption(f"{book.text_len:,} karakter · {n_img} görsel".replace(",", "."))


@st.cache_resource
def jobs():
    return {}


def start_job(folder, cfg):
    job = {"start": time.time(), "stop": False, "error": None}

    def work():
        b = Book(folder)
        try:
            while not job["stop"] and b.translate_next(cfg):
                pass
        except QuotaExhausted as e:
            job["error"] = f"{e} Daha sonra 'Devam et' ile kaldığı yerden sürdürebilirsin ya da Ollama'ya geçebilirsin."
        except requests.ConnectionError:
            job["error"] = "Ollama'ya bağlanılamadı. Ollama uygulaması açık mı?"
        except Exception as e:
            job["error"] = f"Hata: {e}"

    job["thread"] = threading.Thread(target=work, daemon=True)
    jobs()[str(folder)] = job
    job["thread"].start()


def run(fn, *a):
    try:
        return fn(*a)
    except QuotaExhausted as e:
        st.error(f"{e} Yarın kaldığın yerden devam edebilir ya da Ollama'ya geçebilirsin.")
    except requests.ConnectionError:
        st.error("Ollama'ya bağlanılamadı. Ollama uygulaması açık mı?")
    except Exception as e:
        st.error(f"Hata: {e}")


# ---------------------------------------------------------------- 1) Analiz
st.markdown("### 1. Kitabı analiz et")
if st.button("Analiz et" if not s["analysis"] else "Yeniden analiz et"):
    with st.spinner("Konu, üslup ve terimler çıkarılıyor..."):
        run(book.analyze, cfg)
        st.rerun()

if s["analysis"]:
    a = s["analysis"]
    st.markdown(f"**{a['title']}** · {a['language']} · {a['genre']}\n\n{a['summary']}\n\n*Üslup:* {a['tone']}")

    # ------------------------------------------------------------ 2) Sözlük
    st.markdown("### 2. Terim sözlüğü")
    st.caption("Bir terimin aynen kalmasını istiyorsan 'Türkçe' sütununa orijinalini yaz. Satır ekleyip silebilirsin.")
    df = pd.DataFrame(s["glossary"] or [{"term": "", "tr": "", "note": ""}])
    ed = st.data_editor(df, num_rows="dynamic", width="stretch", hide_index=True,
                        column_config={"term": "Terim", "tr": "Türkçe", "note": "Not"})
    job_now = jobs().get(str(book.dir))
    if job_now and job_now["thread"].is_alive():
        st.caption("Çeviri sürerken sözlük değiştirilemez. Önce durdur.")
    elif st.button("Sözlüğü kaydet"):
        s["glossary"] = [r for r in ed.fillna("").to_dict("records") if str(r["term"]).strip()]
        book.save()
        st.success("Kaydedildi.")

    # ------------------------------------------------------------ 3) Çeviri
    st.markdown("### 3. Çevir")
    job = jobs().get(str(book.dir))
    running = bool(job and job["thread"].is_alive())
    if not running:
        book.prepare(chunk_size)
    total = len(s["chunks"])

    @st.fragment(run_every=2 if running else None)
    def progress_panel():
        j = jobs().get(str(book.dir))
        b = Book(book.dir)
        done = sum(1 for o in b.s["out"] if o)
        alive = bool(j and j["thread"].is_alive())
        st.progress(done / total if total else 0, text=f"{done}/{total} bölüm çevrildi")
        if alive:
            sec = int(time.time() - j["start"])
            st.info(f"⏳ Çeviri sürüyor: bölüm {min(done + 1, total)}/{total} çevriliyor... "
                    f"(geçen süre {sec // 60} dk {sec % 60} sn). Bu sayfayı kapatsan da devam eder.")
            if st.button("Durdur"):
                j["stop"] = True
                st.info("Mevcut bölüm bitince duracak.")
        elif running:  # az önce bitti
            st.rerun(scope="app")
        if j and j.get("error"):
            st.error(j["error"])

    progress_panel()
    done = sum(1 for o in s["out"] if o)
    if not running:
        c1, c2 = st.columns(2)
        if done < total and c1.button("Çevir" if done == 0 else "Devam et", type="primary"):
            start_job(book.dir, dict(cfg))
            st.rerun()
        if done and c2.button("Çeviriyi sıfırla"):
            book.reset_translation()
            st.rerun()

    if done:
        with st.expander("Önizleme"):
            st.write(next(o for o in s["out"] if o)[:3000])

        # -------------------------------------------------------- 4) İndir
        st.markdown("### 4. İndir")
        if done < total:
            st.caption("Çeviri bitmedi; indirilen dosyada sadece çevrilmiş bölümler olur.")
        c1, c2 = st.columns(2)
        if c1.button("PDF hazırla"):
            with st.spinner("PDF oluşturuluyor..."):
                p = to_pdf(book, book.dir / f"{s['name']}_TR.pdf")
            c1.download_button("PDF indir", p.read_bytes(), p.name, "application/pdf")
        if c2.button("EPUB hazırla"):
            p = to_epub(book, book.dir / f"{s['name']}_TR.epub")
            c2.download_button("EPUB indir", p.read_bytes(), p.name, "application/epub+zip")
