#!/usr/bin/env python3
"""
Nael Studios image tool (v2, built for the project pages).
Run from the site root (the folder that holds index.html and your image folders):

    pip install pillow
    python tools/optimize_images.py            # report only, changes nothing
    python tools/optimize_images.py --apply    # create WebP files + update index.html

For every <img> in index.html it:
 1. Checks the file exists with the EXACT upper/lower case (GitHub Pages is case-sensitive).
 2. SVG that only wraps a photo (<image href="data:image/...">): extracts the photo and
    saves 640 / 1200 / 1600 px WebP copies (never upscaled), then points the <img> at them
    with srcset + sizes. width/height, alt, order and data-key stay untouched.
 3. JPG/PNG: same WebP copies, original kept as a fallback entry in srcset.
 4. Real vector SVG: runs `npx svgo` if available and uses the .min.svg copy only when it is
    at least 15% smaller. Heavy vector files (many paths / very large) are flagged.
Originals are never deleted or overwritten. A backup index.before-images.html is written.
"""
import re, sys, os, shutil, subprocess, base64, io
from pathlib import Path
from urllib.parse import unquote, quote
from html import unescape
from collections import defaultdict

APPLY = "--apply" in sys.argv
ROOT = Path.cwd()
HTML = ROOT / "index.html"
WIDTHS = (640, 1200, 1600)
SIZES_DETAIL = "(max-width: 720px) 100vw, 720px"
SIZES_COVER = "(max-width: 640px) 100vw, (max-width: 999px) 50vw, 360px"
QUALITY = 80

def exact_exists(rel):
    p = ROOT
    for part in Path(rel).parts:
        if part not in os.listdir(p): return False
        p = p / part
    return p.is_file()

kb = lambda n: f"{n/1024:,.0f} KB"
enc = lambda u: quote(u, safe="/")
html = HTML.read_text(encoding="utf-8")
missing, heavy, per_project = [], [], defaultdict(lambda: [0, 0])

def make_webps(im, base: Path):
    """Return [(Path, width)] for WebP copies; writes them when --apply."""
    from PIL import Image
    out = []
    for w in WIDTHS:
        if w > im.width and out: break          # never upscale (keep one size if image is small)
        w = min(w, im.width)
        target = base.with_name(f"{base.stem}-{w}.webp")
        if APPLY:
            im.resize((w, max(1, round(im.height * w / im.width))), Image.LANCZOS).save(
                target, "WEBP", quality=QUALITY, method=6)
        out.append((target, w))
        if w == im.width: break
    return out

def attrs_for(tag, files, fallback_src):
    key = re.search(r'data-key="([^"]*)"', tag)
    sizes = SIZES_DETAIL if (key and ":" in key.group(1)) else SIZES_COVER
    rel = lambda p: enc(p.relative_to(ROOT).as_posix())
    srcset = ", ".join(f"{rel(p)} {w}w" for p, w in files)
    default = next((p for p, w in files if w >= 1200), files[-1][0])
    return rel(default), srcset, sizes

def handle(m):
    tag = m.group(0)
    sm = re.search(r'\bsrc="([^"]+)"', tag)
    if not sm or sm.group(1).startswith("data:") or "srcset=" in tag: return tag
    rel = unquote(unescape(sm.group(1)))
    if not exact_exists(rel):
        missing.append(rel); return tag
    f = ROOT / rel
    size = f.stat().st_size
    km = re.search(r'data-key="([^":]+)', tag)
    proj = km.group(1) if km else "(other)"
    ext = f.suffix.lower()
    try:
        from PIL import Image
        if ext == ".svg":
            text = f.read_text(encoding="utf-8", errors="ignore")
            wrap = re.search(r'href="data:image/(?:png|jpe?g|webp);base64,([A-Za-z0-9+/=\s]+)"', text)
            if wrap:
                im = Image.open(io.BytesIO(base64.b64decode(re.sub(r"\s", "", wrap.group(1)))))
                im = im.convert("RGBA" if im.mode in ("RGBA", "LA", "P") else "RGB")
                files = make_webps(im, f)
                after = files[min(1, len(files)-1)][0]
                after_size = after.stat().st_size if after.exists() else size
                print(f"SVG-photo {kb(size):>9} -> {kb(after_size):>7}  {rel}")
                per_project[proj][0] += size; per_project[proj][1] += after_size
                if APPLY:
                    s, ss, sz = attrs_for(tag, files, sm.group(1))
                    tag = tag.replace(sm.group(0), f'src="{s}" srcset="{ss}" sizes="{sz}"', 1)
                return tag
            paths = len(re.findall(r"<(?:path|polygon|polyline|rect|circle|ellipse|line)\b", text))
            note = ""
            if size > 300*1024 or paths > 1500:
                heavy.append(rel); note = "  <-- HEAVY vector: slow to render, consider a WebP export"
            after_size = size
            if APPLY and shutil.which("npx"):
                out = f.with_name(f.stem + ".min.svg")
                subprocess.run(["npx", "--yes", "svgo", str(f), "-o", str(out)], capture_output=True)
                if out.exists() and out.stat().st_size < size * 0.85:
                    after_size = out.stat().st_size
                    tag = tag.replace(sm.group(0), f'src="{enc(out.relative_to(ROOT).as_posix())}"', 1)
            print(f"SVG-vector {kb(size):>8} -> {kb(after_size):>7}  {rel}  ({paths} shapes){note}")
            per_project[proj][0] += size; per_project[proj][1] += after_size
            return tag
        if ext in (".jpg", ".jpeg", ".png"):
            im = Image.open(f)
            im = im.convert("RGBA" if im.mode in ("RGBA", "LA", "P") else "RGB")
            files = make_webps(im, f)
            after = files[min(1, len(files)-1)][0]
            after_size = after.stat().st_size if after.exists() else size
            print(f"RASTER    {kb(size):>9} -> {kb(after_size):>7}  {rel}")
            per_project[proj][0] += size; per_project[proj][1] += after_size
            if APPLY:
                s, ss, sz = attrs_for(tag, files, sm.group(1))
                ss += f", {enc(rel)} {im.width}w"
                tag = tag.replace(sm.group(0), f'src="{enc(rel)}" srcset="{ss}" sizes="{sz}"', 1)
            return tag
    except ImportError:
        sys.exit("Please run:  pip install pillow")
    return tag

new_html = re.sub(r"<img\b[^>]*>", handle, html)
print("\n--- Per project (original -> ~1200px WebP) ---")
for k, (a, b) in per_project.items():
    print(f"{k:<24} {kb(a):>10} -> {kb(b):>8}")
print("\nMissing / wrong-case files:", missing or "none")
print("Heavy vector SVGs:", heavy or "none")
if APPLY and new_html != html:
    shutil.copy(HTML, ROOT / "index.before-images.html")
    HTML.write_text(new_html, encoding="utf-8")
    print("index.html updated (backup: index.before-images.html)")
elif not APPLY:
    print("Report only. Re-run with --apply to write files.")
