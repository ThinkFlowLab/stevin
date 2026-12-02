"""Writes the binary fixtures of tests/test_parsers.py, once, with the sandbox's own venv (matplotlib, pypdfium2, Pillow):

    sandbox/.venv/bin/python tests/fixtures/papers/make.py

A two-page PDF with mathematics set by matplotlib's mathtext, the same as PostScript, a JPEG "photograph" of its first
page (rendered, turned a little, darkened at a corner), a DOCX with an Office Math fraction and a superscript, and an
HTML page with MathJax and KaTeX. The LaTeX fixtures are text (sumfree.tex, sumfree-src/)."""

import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
PAGES = [
    ["Lemma 2.1. For every integer $n \\geq 1$,", "$\\sum_{k=1}^{n} k = \\frac{n(n+1)}{2}$.",
     "Proof. Induction on $n$; the case $n = 1$ is $1 = 1$."],
    ["Theorem 3.4. Every set of $n$ nonzero integers has a sum-free", "subset of size more than $n/3$.",
     "Remark. The constant cannot be improved."],
]


def figure(lines):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig = plt.figure(figsize=(8.27, 11.69))
    for k, line in enumerate(lines):
        fig.text(0.1, 0.9 - 0.06 * k, line, fontsize=14)
    return fig, plt


def pdf_and_ps():
    from matplotlib.backends.backend_pdf import PdfPages
    with PdfPages(HERE / "paper.pdf") as pdf:
        for lines in PAGES:
            fig, plt = figure(lines)
            pdf.savefig(fig)
            plt.close(fig)
    fig, plt = figure(PAGES[0])
    fig.savefig(HERE / "paper.ps")
    plt.close(fig)


def photo():
    import pypdfium2 as pdfium
    from PIL import ImageDraw
    img = pdfium.PdfDocument(str(HERE / "paper.pdf"))[0].render(scale=1.2).to_pil().convert("RGB")
    img = img.rotate(2, expand=True, fillcolor=(235, 230, 220))
    ImageDraw.Draw(img).rectangle([0, 0, 120, 120], fill=(90, 90, 90))
    img.save(HERE / "photo.jpg", "JPEG", quality=70)


DOCX_BODY = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"
            xmlns:m="http://schemas.openxmlformats.org/officeDocument/2006/math">
<w:body>
<w:p><w:pPr><w:pStyle w:val="Title"/></w:pPr><w:r><w:t>Notes on sums</w:t></w:r></w:p>
<w:p><w:r><w:t xml:space="preserve">Lemma 1.2. The sum of the first n integers is </w:t></w:r>
<m:oMath><m:f><m:num><m:r><m:t>n(n+1)</m:t></m:r></m:num><m:den><m:r><m:t>2</m:t></m:r></m:den></m:f></m:oMath>
<w:r><w:t xml:space="preserve"> and the sum of squares is at most </w:t></w:r>
<m:oMath><m:sSup><m:e><m:r><m:t>n</m:t></m:r></m:e><m:sup><m:r><m:t>3</m:t></m:r></m:sup></m:sSup></m:oMath>
<w:r><w:t>.</w:t></w:r></w:p>
<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>Square roots</w:t></w:r></w:p>
<w:p><w:r><w:t xml:space="preserve">Theorem 2.1. </w:t></w:r><m:oMathPara><m:oMath><m:rad><m:radPr><m:degHide m:val="1"/></m:radPr><m:deg/><m:e><m:r><m:t>2</m:t></m:r></m:e></m:rad><m:r><m:t>∉ℚ</m:t></m:r></m:oMath></m:oMathPara></w:p>
</w:body></w:document>"""
CORE = """<?xml version="1.0" encoding="UTF-8"?><cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties"
 xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>Notes on sums</dc:title><dc:creator>A. Colleague</dc:creator></cp:coreProperties>"""


def docx():
    with zipfile.ZipFile(HERE / "notes.docx", "w") as z:
        z.writestr("[Content_Types].xml", '<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>')
        z.writestr("word/document.xml", DOCX_BODY)
        z.writestr("docProps/core.xml", CORE)


if __name__ == "__main__":
    pdf_and_ps()
    photo()
    docx()
    print("written:", ", ".join(p.name for p in sorted(HERE.iterdir()) if p.suffix in (".pdf", ".ps", ".jpg", ".docx")))
