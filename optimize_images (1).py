#!/usr/bin/env python3
"""
Nael Studios image tool. Run from the site root (the folder with index.html):

    pip install pillow
    python tools/optimize_images.py            # report only, changes nothing
    python tools/optimize_images.py --apply    # make WebP copies + add srcset

What it does
 1. Checks every <img src> in index.html: file exists with the EXACT upper/lower
    case (GitHub Pages is case-sensitive) and prints its size.
 2. JPG/PNG: writes <name>-640.webp and <name>-1200.webp next to the original and
    adds srcset/sizes to that <img>. The original stays as the src fallback, and
    originals are never deleted or overwritten.
 3. SVG: reports size, and flags SVGs that just wrap an embedded raster
    (<image href="data:...">). Those should be exported as WebP/JPG instead of SVG.
    If `npx svgo` is available, --apply also writes <name>.min.svg copies.
"""
import re, sys, os, shutil, subprocess
from pathlib import Path
from urllib.parse import unquote, quote
from html import unescape

APPLY = "--apply" in sys.argv
ROOT = Path.cwd()
HTML = ROOT / "index.html"
SIZES = "(max-width: 720px) 50vw, (max-width: 1200px) 33vw, 400px"

def exact_exists(rel: str) -> bool:
    p = ROOT
    for part in Path(rel).parts:
        if part not in os.listdir(p): return False
        p = p / part
    return p.exists()

def kb(n): return f"{n/1024:.1f} KB"

html = HTML.read_text(encoding="utf-8")
total_before = total_after = 0
missing, svg_flags = [], []

def handle(m):
    global total_before, total_after
    tag = m.group(0)
    sm = re.search(r'\bsrc="([^"]+)"', tag)
    if not sm or sm.group(1).startswith("data:"): return tag
    rel = unquote(unescape(sm.group(1)))
    if not exact_exists(rel):
        missing.append(rel); return tag
    f = ROOT / rel; size = f.stat().st_size; total_before += size
    ext = f.suffix.lower()
    if ext == ".svg":
        text = f.read_text(encoding="utf-8", errors="ignore")
        emb = re.search(r'(?:xlink:)?href="data:image/(png|jpe?g|webp)', text)
        print(f"SVG  {kb(size):>10}  {rel}" + ("   <-- wraps a raster image: export as WebP instead" if emb else ""))
        if emb: svg_flags.append(rel)
        total_after += size
        if APPLY and shutil.which("npx") and not emb:
            out = f.with_suffix(".min.svg")
            subprocess.run(["npx","--yes","svgo",str(f),"-o",str(out)],capture_output=True)
            if out.exists(): print(f"     svgo copy: {kb(out.stat().st_size)}  ({out.name})")
        return tag
    if ext in (".jpg",".jpeg",".png"):
        from PIL import Image
        im = Image.open(f); im = im.convert("RGBA" if im.mode in ("RGBA","LA","P") else "RGB")
        srcs, w_full = [], im.width
        made = 0
        for w in (640, 1200):
            if w >= w_full: continue
            out = f.with_name(f"{f.stem}-{w}.webp")
            if APPLY:
                im.resize((w, round(im.height*w/im.width)), Image.LANCZOS).save(out,"WEBP",quality=80,method=6)
            if out.exists(): made += out.stat().st_size
            srcs.append((out.name, w))
        print(f"IMG  {kb(size):>10}  {rel}  ->  " + (", ".join(f"{n}" for n,_ in srcs) or "already small"))
        total_after += min(size, made) if made else size
        if APPLY and srcs and "srcset=" not in tag:
            base = sm.group(1).rsplit("/",1)[0] + "/" if "/" in sm.group(1) else ""
            enc = lambda u: quote(unquote(unescape(u)), safe="/")
            ss = ", ".join(f'{enc(base + n)} {w}w' for n,w in srcs) + f", {enc(sm.group(1))} {w_full}w"
            tag = tag.replace(sm.group(0), f'{sm.group(0)} srcset="{ss}" sizes="{SIZES}"', 1)
        return tag
    return tag

new_html = re.sub(r"<img\b[^>]*>", handle, html)
print("\n--- Summary ---")
print("Missing / wrong-case files:", missing or "none")
print("SVGs that wrap rasters:", svg_flags or "none")
print(f"Images before: {kb(total_before)}   served to a typical phone after: ~{kb(total_after)}")
if APPLY and new_html != html:
    shutil.copy(HTML, ROOT/"index.before-images.html")
    HTML.write_text(new_html, encoding="utf-8")
    print("index.html updated (backup: index.before-images.html)")
elif not APPLY: print("Report only. Re-run with --apply to write files.")
