"""Çeviriyi okunaklı PDF ve EPUB olarak dışa aktarır."""
import html
import re

import pymupdf
from ebooklib import epub

from core import IMG_RE

CSS = """body{font-family:serif;font-size:11pt;line-height:1.5;text-align:justify}
p{margin:0 0 .6em 0} h1{text-align:center;font-size:20pt}
img{max-width:100%} .fig{text-align:center;margin:.8em 0}"""


def _body(book, img_src):
    parts = []
    for chunk in book.s["out"]:
        if not chunk:
            continue
        for para in re.split(r"\n\s*\n", chunk):
            para = para.strip()
            if not para:
                continue
            last = 0
            for m in IMG_RE.finditer(para):
                txt = para[last:m.start()].strip()
                if txt:
                    parts.append(f"<p>{html.escape(txt)}</p>")
                parts.append(f'<div class="fig"><img src="{img_src(m.group(1))}"/></div>')
                last = m.end()
            txt = para[last:].strip()
            if txt:
                parts.append(f"<p>{html.escape(txt)}</p>")
    return "\n".join(parts)


def _title(book):
    return (book.s.get("analysis") or {}).get("title") or book.s["name"]


def to_pdf(book, out_path):
    title = _title(book)
    body = _body(book, lambda n: f"{n}.png")
    page_w = 420  # A5 genişliği (pt)
    src = f"<h1>{html.escape(title)}</h1>\n{body}"
    css = CSS + f" img{{max-width:{page_w - 80}px}}"
    story = pymupdf.Story(html=src, user_css=css, archive=pymupdf.Archive(str(book.dir / "img")))
    rect = pymupdf.paper_rect("a5")
    where = rect + (40, 45, -40, -45)
    writer = pymupdf.DocumentWriter(str(out_path))
    more = True
    while more:
        dev = writer.begin_page(rect)
        more, _ = story.place(where)
        story.draw(dev)
        writer.end_page()
    writer.close()
    # sayfa numaraları
    doc = pymupdf.open(out_path)
    for i, p in enumerate(doc, 1):
        p.insert_text((rect.width / 2 - 6, rect.height - 20), str(i), fontsize=8)
    doc.saveIncr()
    return out_path


def to_epub(book, out_path):
    title = _title(book)
    e = epub.EpubBook()
    e.set_identifier(book.dir.name)
    e.set_title(title)
    e.set_language("tr")
    css = epub.EpubItem(uid="css", file_name="style.css", media_type="text/css", content=CSS)
    e.add_item(css)
    used = set()

    def src(n):
        used.add(n)
        return f"img/{n}.png"

    c = epub.EpubHtml(title=title, file_name="book.xhtml", lang="tr")
    c.content = f"<h1>{html.escape(title)}</h1>{_body(book, src)}"
    c.add_item(css)
    e.add_item(c)
    for n in used:
        e.add_item(epub.EpubItem(uid=f"img{n}", file_name=f"img/{n}.png", media_type="image/png",
                                 content=(book.dir / "img" / f"{n}.png").read_bytes()))
    e.toc = [c]
    e.spine = ["nav", c]
    e.add_item(epub.EpubNcx())
    e.add_item(epub.EpubNav())
    epub.write_epub(str(out_path), e)
    return out_path
