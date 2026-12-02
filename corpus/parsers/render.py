"""Page images for the vision reading: pages [first, last] of a PDF (a PostScript file through Ghostscript first) rendered
by pypdfium2, or a photograph scaled down, each as a JPEG. The images come back as `p0001.jpg` …, after `0info.json`
(the sandbox returns files in name order up to its budget, sandbox/runner.collect_files), so a run covers only as many
pages as fit; the caller asks for the next batch."""

try:
    from corpus.parsers.common import MAX_PAGES
except ImportError:
    pass

import json
import os

LONG_SIDE = 2000                         # pixels: enough for a page's subscripts, small enough for a model's image budget


def scaled(img):
    w, h = img.size
    f = min(1.0, LONG_SIDE / max(w, h))
    return img if f >= 1.0 else img.resize((max(1, int(w * f)), max(1, int(h * f))))


def main():
    job = json.load(open("job.json"))
    first, last, dpi, quality = int(job.get("first", 1)), int(job.get("last", 1)), int(job.get("dpi", 150)), int(job.get("quality", 80))
    budget = int(job.get("budget_bytes", 7_000_000))
    from PIL import Image, ImageOps
    done, total = [], 1
    image = next((f for f in ("paper.jpg", "paper.jpeg", "paper.png") if os.path.exists(f)), None)
    if image:
        img = ImageOps.exif_transpose(Image.open(image)).convert("RGB")
        scaled(img).save("p0001.jpg", "JPEG", quality=quality)
        done = [1]
    else:
        if os.path.exists("paper.ps"):
            ps_to_pdf()                  # noqa: F821 (pdf.py's text comes before this one in the program)
        import pypdfium2 as pdfium
        doc = pdfium.PdfDocument("paper.pdf")
        total = min(len(doc), MAX_PAGES)
        used = 0
        for n in range(max(1, first), min(last, total) + 1):
            img = scaled(doc[n - 1].render(scale=dpi / 72).to_pil().convert("RGB"))
            name = f"p{n:04d}.jpg"
            img.save(name, "JPEG", quality=quality)
            size = os.path.getsize(name)
            if done and used + size > budget:
                os.remove(name)
                break
            used += size
            done.append(n)
        if os.path.exists("paper.ps"):
            os.remove("paper.pdf")       # made here from the PostScript: not handed back
    json.dump({"pages": done, "pagesTotal": total}, open("0info.json", "w"))
    print(json.dumps({"status": "value", "value": f"{len(done)} pages"}))
