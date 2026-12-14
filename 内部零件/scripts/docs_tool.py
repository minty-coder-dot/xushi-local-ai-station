#!/usr/bin/env python3
"""Unified offline document tool for the Agent.

The Agent calls this with the SYSTEM python3 (relative path, allowed by the
wide guard). This file injects the local venv's site-packages into sys.path so
all document libraries are available without installing anything at runtime.

Content comes from FILES (--from), not command-line strings -- keeps the Agent
away from quoting/escape problems and keeps commands short.

Usage: python3 docs_tool.py <command> [options]
Run with no args to see all commands.
"""
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
_VENV_PY = HERE.parent / "venv-docs" / "bin" / "python"

# Re-exec under the venv's own interpreter. Injecting site-packages into the
# SYSTEM python works for pure-Python libs but breaks C-extension libs (lxml,
# PIL, numpy) compiled for a different Python version -- ImportError/segfault.
# The venv python always matches its own site-packages, on any python3.x.
if (_VENV_PY.is_file() and os.environ.get("_DOCS_TOOL_REEXEC") != "1"
        and Path(sys.executable).resolve() != _VENV_PY.resolve()):
    os.environ["_DOCS_TOOL_REEXEC"] = "1"  # guard against any re-exec loop
    os.execv(str(_VENV_PY), [str(_VENV_PY), str(Path(__file__).resolve())] + sys.argv[1:])

import argparse
import csv
import json
import re
import zipfile
from xml.sax.saxutils import escape


# --- Path boundary (defense in depth) -------------------------------------
# The Agent's safe room is 内部零件/agent_workspace. By default every --from /
# --out path must resolve to somewhere inside it. This is NOT the primary
# sandbox (that is the command guard in agent_v2/mini_agent) -- it is a second
# layer so a tricked Agent cannot use this tool to read ~/.ssh or write /etc.
# Set DOCS_TOOL_UNLOCKED=1 only for deliberate manual use outside the room.
# This file runs from two places: scripts/ and agent_workspace/. Handle both.
WORKSPACE = (HERE / "agent_workspace").resolve() if (HERE / "agent_workspace").is_dir() else HERE.resolve()
UNLOCKED = os.environ.get("DOCS_TOOL_UNLOCKED") == "1"


def check_path(p):
    """Reject paths that escape the agent workspace unless explicitly unlocked."""
    if not p or UNLOCKED:
        return Path(p) if p else None
    target = Path(p).resolve()
    try:
        target.relative_to(WORKSPACE)
    except ValueError:
        raise SystemExit(f"拒绝：路径超出工作区（{WORKSPACE}）。"
                         f"如需在别处读写，请手动设 DOCS_TOOL_UNLOCKED=1。")
    return target


def read_text(path):
    if not path:
        return ""
    return check_path(path).read_text(encoding="utf-8")


def lines(text):
    return [ln for ln in text.splitlines() if ln.strip()]


def cmd_docx(a):
    from docx import Document
    d = Document()
    body = read_text(a.src)
    for ln in lines(body):
        if ln.startswith("# "):
            d.add_heading(ln[2:], level=1)
        elif ln.startswith("## "):
            d.add_heading(ln[3:], level=2)
        elif ln.startswith("- "):
            d.add_paragraph(ln[2:], style="List Bullet")
        else:
            d.add_paragraph(ln)
    d.save(a.out)
    return f"Word 文档已生成：{a.out}"


def cmd_pptx(a):
    from pptx import Presentation
    from pptx.util import Inches, Pt
    prs = Presentation()
    body = read_text(a.src)
    chunks, cur = [], []
    for ln in lines(body):
        if ln.startswith("## ") and cur:
            chunks.append(cur); cur = []
        cur.append(ln.lstrip("# ").strip())
    if cur:
        chunks.append(cur)
    for chunk in chunks:
        title = chunk[0]
        slide = prs.slides.add_slide(prs.slide_layouts[1])
        slide.shapes.title.text = title
        tf = slide.placeholders[1].text_frame
        tf.text = "\n".join(chunk[1:])
    prs.save(a.out)
    return f"PPT 已生成：{a.out}（{len(chunks)} 页）"


def cmd_xlsx(a):
    from openpyxl import Workbook
    wb = Workbook()
    ws = wb.active
    body = read_text(a.src)
    delim = a.delim
    for ln in lines(body):
        ws.append([c.strip() for c in ln.split(delim)])
    wb.save(a.out)
    return f"Excel 已生成：{a.out}"


def cmd_pdf(a):
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    c = canvas.Canvas(a.out, pagesize=A4)
    w, h = A4
    # try to register a CJK font so Chinese renders
    font = "Helvetica"
    for fp in ("/System/Library/Fonts/Supplemental/Songti.ttc",
               "/System/Library/Fonts/STHeiti Light.ttc"):
        if Path(fp).exists():
            try:
                pdfmetrics.registerFont(TTFont("CJK", fp, subfontIndex=0))
                font = "CJK"
                break
            except Exception:
                pass
    c.setFont(font, 12)
    y = h - 60
    for ln in lines(read_text(a.src)):
        if y < 60:
            c.showPage(); c.setFont(font, 12); y = h - 60
        c.drawString(60, y, ln[:90])
        y -= 18
    c.save()
    return f"PDF 已生成：{a.out}"


def cmd_md(a):
    import markdown
    body = read_text(a.src)
    html = markdown.markdown(body, extensions=["tables", "fenced_code"])
    Path(a.out).write_text(
        "<!DOCTYPE html><html><head><meta charset='utf-8'></head><body>"
        + html + "</body></html>", encoding="utf-8")
    return f"HTML 已生成：{a.out}"


def cmd_html(a):
    body = read_text(a.src)
    Path(a.out).write_text(
        "<!DOCTYPE html><html><head><meta charset='utf-8'></head><body><pre>"
        + escape(body) + "</pre></body></html>", encoding="utf-8")
    return f"HTML 已生成：{a.out}"


def cmd_txt(a):
    Path(a.out).write_text(read_text(a.src), encoding="utf-8")
    return f"TXT 已生成：{a.out}"


def cmd_csv(a):
    body = read_text(a.src)
    delim = a.delim
    with open(a.out, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        for ln in lines(body):
            w.writerow([c.strip() for c in ln.split(delim)])
    return f"CSV 已生成：{a.out}"


def cmd_json(a):
    obj = [ln for ln in lines(read_text(a.src))]
    Path(a.out).write_text(json.dumps(obj, ensure_ascii=False, indent=2),
                           encoding="utf-8")
    return f"JSON 已生成：{a.out}"


def cmd_rtf(a):
    import subprocess
    body = read_text(a.src)
    tmp = Path(a.out).with_suffix(".txt")
    tmp.write_text(body, encoding="utf-8")
    subprocess.run(["textutil", "-convert", "rtf", str(tmp), "-output", a.out],
                   check=True)
    tmp.unlink()
    return f"RTF 已生成：{a.out}"


def cmd_png(a):
    from PIL import Image, ImageDraw
    body = lines(read_text(a.src))
    img = Image.new("RGB", (a.width, max(80, 30 + 24 * len(body))), "white")
    d = ImageDraw.Draw(img)
    y = 10
    for ln in body:
        d.text((10, y), ln[:80], fill="black")
        y += 24
    img.save(a.out)
    return f"图片已生成：{a.out}"


def cmd_chart(a):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib import font_manager as fm
    # Load a system CJK font so Chinese labels do not render as boxes.
    for fp in ("/System/Library/Fonts/Supplemental/Songti.ttc",
               "/System/Library/Fonts/STHeiti Medium.ttc"):
        if Path(fp).exists():
            try:
                fm.fontManager.addfont(fp)
                name = fm.FontProperties(fname=fp).get_name()
                plt.rcParams["font.sans-serif"] = [name]
                break
            except Exception:
                pass
    plt.rcParams["axes.unicode_minus"] = False
    body = lines(read_text(a.src))
    labels, vals = [], []
    for ln in body:
        parts = ln.split(a.delim)
        if len(parts) >= 2:
            labels.append(parts[0].strip())
            try:
                vals.append(float(parts[1]))
            except ValueError:
                pass
    fig, ax = plt.subplots(figsize=(8, 5))
    ax.bar(labels, vals)
    ax.set_title(a.title or "统计图")
    fig.tight_layout()
    fig.savefig(a.out)
    return f"图表已生成：{a.out}（{len(vals)} 项）"


def cmd_qrcode(a):
    import qrcode
    text = read_text(a.src) or a.text
    img = qrcode.make(text)
    img.save(a.out)
    return f"二维码已生成：{a.out}"


def cmd_ocr(a):
    """Image -> text via system tesseract (Chinese packages preinstalled)."""
    import subprocess
    lang = a.lang
    cmd = ["tesseract", a.src, "stdout", "-l", lang]
    r = subprocess.run(cmd, capture_output=True, check=True)
    text = r.stdout.decode("utf-8", errors="replace").strip()
    Path(a.out).write_text(text, encoding="utf-8")
    return f"OCR 完成：{a.out}（{len(text)} 字符，语言 {lang}）"


def cmd_audio2txt(a):
    """Audio/video -> text via local whisper model (offline).

    We decode with ffmpeg into a 16k mono WAV and feed a numpy float array to
    the model. This bypasses faster-whisper's av.PyAV path, which is broken
    with av 19.x (metadata_errors kwarg removed upstream).
    """
    import subprocess
    import numpy as np
    import wave
    from faster_whisper import WhisperModel
    wav_path = a.src
    if not a.src.lower().endswith(".wav"):
        wav_path = str(Path(a.out).with_suffix(".tmp.wav"))
        subprocess.run(["ffmpeg", "-y", "-i", a.src, "-ar", "16000", "-ac", "1",
                        wav_path], capture_output=True, check=True)
    with wave.open(wav_path) as w:
        audio = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16)
    audio = audio.astype(np.float32) / 32768.0
    if wav_path != a.src:
        Path(wav_path).unlink(missing_ok=True)
    model_dir = a.model or str(HERE.parent / "whisper-models" / "tiny")
    model = WhisperModel(model_dir, device="cpu", compute_type="int8")
    segments, info = model.transcribe(audio, language=a.lang or None,
                                      beam_size=1, vad_filter=True)
    text = "".join(seg.text for seg in segments).strip()
    Path(a.out).write_text(text, encoding="utf-8")
    return (f"转写完成：{a.out}（{len(text)} 字符，"
            f"语言 {info.language}，{info.language_probability:.0%} 置信）")


def cmd_html2md(a):
    """HTML -> clean Markdown using bs4."""
    from bs4 import BeautifulSoup
    html = read_text(a.src)
    soup = BeautifulSoup(html, "lxml")
    for tag in soup(["script", "style", "nav", "footer"]):
        tag.decompose()
    title = soup.title.string.strip() if soup.title and soup.title.string else ""
    md_parts = [f"# {title}"] if title else []
    for h in soup.find_all(["h1", "h2", "h3"]):
        lvl = int(h.name[1])
        md_parts.append(f"{'#' * min(lvl + 1, 6)} {h.get_text(' ', strip=True)}")
    for p in soup.find_all("p"):
        t = p.get_text(" ", strip=True)
        if t:
            md_parts.append(t)
    for li in soup.find_all("li"):
        t = li.get_text(" ", strip=True)
        if t:
            md_parts.append(f"- {t}")
    out = "\n\n".join(md_parts)
    Path(a.out).write_text(out, encoding="utf-8")
    return f"HTML 转 MD：{a.out}（{len(out)} 字符）"


def cmd_pdf_text(a):
    """Extract all text from a PDF."""
    from pypdf import PdfReader
    r = PdfReader(a.src)
    parts = []
    for i, page in enumerate(r.pages, 1):
        t = page.extract_text() or ""
        parts.append(f"--- 第 {i} 页 ---\n{t}")
    out = "\n\n".join(parts)
    Path(a.out).write_text(out, encoding="utf-8")
    return f"PDF 文字提取：{a.out}（{len(r.pages)} 页，{len(out)} 字符）"


def cmd_segfreq(a):
    """Chinese word segmentation + frequency (jieba)."""
    import jieba
    from collections import Counter
    text = read_text(a.src)
    words = [w for w in jieba.cut(text) if len(w.strip()) > 1 and w.strip()]
    stop = set("的 了 和 是 在 有 也 都 就 而 及 与 或 一个 我们 你们 他们 它 这 那 之 其 为 以 于 上 下 中 不".split())
    words = [w for w in words if w not in stop]
    top = Counter(words).most_common(a.top)
    out = "\n".join(f"{i+1}. {w}  {c}" for i, (w, c) in enumerate(top))
    Path(a.out).write_text("词频统计（jieba）\n" + out, encoding="utf-8")
    return f"词频统计：{a.out}（Top {len(top)}，共 {len(words)} 词）"


def cmd_epub(a):
    """Build a simple EPUB from a text file (standard library zipfile)."""
    body = read_text(a.src)
    paras = "".join(f"<p>{escape(ln)}</p>" for ln in lines(body))
    title = a.title or "虚室电子书"
    container = ('<?xml version="1.0"?><container version="1.0" '
                 'xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
                 '<rootfiles><rootfile full-path="OEBPS/content.opf" '
                 'media-type="application/oebps-package+xml"/></rootfiles></container>')
    opf = ('<?xml version="1.0" encoding="utf-8"?>'
           '<package xmlns="http://www.idpf.org/2007/opf" version="2.0" '
           'unique-identifier="id"><metadata xmlns:dc="http://purl.org/dc/elements/1.1/">'
           f'<dc:title>{escape(title)}</dc:title><dc:language>zh</dc:language>'
           '</metadata><manifest><item id="c1" href="chapter.xhtml" '
           'media-type="application/xhtml+xml"/></manifest>'
           '<spine><itemref idref="c1"/></spine></package>')
    chapter = ('<?xml version="1.0" encoding="utf-8"?>'
               '<!DOCTYPE html><html xmlns="http://www.w3.org/1999/xhtml">'
               f'<head><title>{escape(title)}</title></head><body>{paras}</body></html>')
    with zipfile.ZipFile(a.out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("mimetype", "application/epub+zip")
        z.writestr("META-INF/container.xml", container)
        z.writestr("OEBPS/content.opf", opf)
        z.writestr("OEBPS/chapter.xhtml", chapter)
    return f"EPUB 已生成：{a.out}"


def cmd_pdf_merge(a):
    from pypdf import PdfWriter, PdfReader
    w = PdfWriter()
    for src in a.srcs:
        for page in PdfReader(src).pages:
            w.add_page(page)
    with open(a.out, "wb") as f:
        w.write(f)
    return f"PDF 已合并：{a.out}（{len(a.srcs)} 个文件）"


def cmd_pdf_split(a):
    from pypdf import PdfReader, PdfWriter
    r = PdfReader(a.src)
    for i, page in enumerate(r.pages):
        w = PdfWriter(); w.add_page(page)
        name = f"{Path(a.out).stem}_{i+1:03d}.pdf"
        with open(Path(a.out).parent / name, "wb") as f:
            w.write(f)
    return f"PDF 已拆分：{len(r.pages)} 页"


def cmd_zip(a):
    with zipfile.ZipFile(a.out, "w", zipfile.ZIP_DEFLATED) as z:
        for src in a.srcs:
            p = Path(src)
            if p.is_dir():
                for f in p.rglob("*"):
                    if f.is_file():
                        z.write(f, f.relative_to(p.parent))
            elif p.exists():
                z.write(p, p.name)
    return f"压缩包已生成：{a.out}"


def cmd_unzip(a):
    with zipfile.ZipFile(a.src) as z:
        z.extractall(a.out)
    return f"已解压到：{a.out}"


def main():
    p = argparse.ArgumentParser(prog="docs_tool", description="离线文档工具箱")
    sub = p.add_subparsers(dest="cmd")

    def with_src(name, help_text, func):
        sp = sub.add_parser(name, help=help_text)
        sp.add_argument("--from", dest="src", required=True, help="输入文本文件")
        sp.add_argument("-o", "--out", required=True, help="输出文件")
        sp.set_defaults(func=func)
        return sp

    with_src("docx", "生成 Word 文档（#标题 -列表）", cmd_docx)
    with_src("pptx", "生成 PPT（## 分页）", cmd_pptx)
    sp = with_src("xlsx", "生成 Excel", cmd_xlsx)
    sp.add_argument("--delim", default=",", help="分隔符，默认逗号")
    sp = with_src("pdf", "生成 PDF", cmd_pdf)
    with_src("md", "Markdown 转 HTML", cmd_md)
    with_src("html", "文本转 HTML", cmd_html)
    with_src("txt", "复制为 TXT", cmd_txt)
    sp = with_src("csv", "生成 CSV", cmd_csv)
    sp.add_argument("--delim", default=",", help="分隔符，默认逗号")
    with_src("json", "文本行转 JSON 数组", cmd_json)
    with_src("rtf", "生成 RTF", cmd_rtf)
    sp = with_src("png", "文本转图片", cmd_png)
    sp.add_argument("--width", type=int, default=600)
    sp = with_src("chart", "数据生成柱状图（每行 名称<分隔符>数值）", cmd_chart)
    sp.add_argument("--delim", default=",")
    sp.add_argument("--title", default="")
    sp = sub.add_parser("qrcode", help="生成二维码")
    sp.add_argument("--from", dest="src", help="含文本的文件")
    sp.add_argument("--text", help="或直接给文本")
    sp.add_argument("-o", "--out", required=True)
    sp.set_defaults(func=cmd_qrcode)
    sp = sub.add_parser("pdf-merge", help="合并多个 PDF")
    sp.add_argument("srcs", nargs="+")
    sp.add_argument("-o", "--out", required=True)
    sp.set_defaults(func=cmd_pdf_merge)
    sp = sub.add_parser("pdf-split", help="拆分 PDF 每页一个")
    sp.add_argument("--from", dest="src", required=True)
    sp.add_argument("-o", "--out", required=True, help="输出目录")
    sp.set_defaults(func=cmd_pdf_split)
    sp = sub.add_parser("zip", help="打包")
    sp.add_argument("srcs", nargs="+")
    sp.add_argument("-o", "--out", required=True)
    sp.set_defaults(func=cmd_zip)
    sp = sub.add_parser("unzip", help="解压")
    sp.add_argument("--from", dest="src", required=True)
    sp.add_argument("-o", "--out", required=True, help="输出目录")
    sp.set_defaults(func=cmd_unzip)
    # --- new in 1.3.0 ---
    sp = with_src("ocr", "图片转文字（tesseract，中文简繁已装）", cmd_ocr)
    sp.add_argument("--lang", default="chi_sim+eng", help="识别语言，默认 chi_sim+eng")
    sp = with_src("audio2txt", "音频/视频转文字（本地 whisper，离线）", cmd_audio2txt)
    sp.add_argument("--model", help="whisper 模型目录，默认内置 tiny")
    sp.add_argument("--lang", help="语言代码如 zh，默认自动检测")
    with_src("html2md", "网页 HTML 转干净 Markdown", cmd_html2md)
    sp = with_src("pdf-text", "提取 PDF 全部文字", cmd_pdf_text)
    sp = with_src("segfreq", "中文分词 + 词频统计（jieba）", cmd_segfreq)
    sp.add_argument("--top", type=int, default=20, help="显示前 N 个词，默认 20")
    sp = with_src("epub", "生成 EPUB 电子书", cmd_epub)
    sp.add_argument("--title", help="书名")

    a = p.parse_args()
    if not a.cmd:
        print("可用命令：docx pptx xlsx pdf md html txt csv json rtf png chart "
              "qrcode pdf-merge pdf-split zip unzip ocr audio2txt html2md "
              "pdf-text segfreq epub")
        print("通用格式：python3 docs_tool.py <命令> --from 输入.txt -o 输出文件")
        print("用 python3 docs_tool.py <命令> -h 看单个命令的参数")
        return
    # Enforce the workspace boundary on every command before dispatch.
    if getattr(a, "src", None):
        a.src = str(check_path(a.src))
    if getattr(a, "out", None):
        a.out = str(check_path(a.out))
    # zip / pdf-merge take a LIST of positional inputs (srcs), not src.
    # Check each one too -- otherwise those two commands bypass the boundary.
    if getattr(a, "srcs", None):
        a.srcs = [str(check_path(s)) for s in a.srcs]
    print(a.func(a))


if __name__ == "__main__":
    main()
