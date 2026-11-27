"""Writes documents (PDF, Word) from a text in plain Markdown, without any dependency.

What the Markdown may contain: headings (#, ##, ###), paragraphs, bullet lists (- or *) and numbered lists (1.), code blocks
(```), separators (---), tables (written as they are, in a fixed font), and, in Word, bold (**x**), italic (*x*) and code
(`x`). The PDF uses the standard fonts (Helvetica, Courier): accented letters and common punctuation pass; a character
outside the Latin alphabet (emoji, ideogram) is replaced by "?" rather than breaking the file.

The files produced are read again by `text_extraction` after writing (outils.outil_document): what Lutin announces as
written is a document that it can open again."""

import re
import time
import zipfile
import zlib
from io import BytesIO
from xml.sax.saxutils import escape

# A4, in points
PAGE = (595, 842)
MARGIN = 56
RE_TITLE = re.compile(r"^(#{1,3})\s+(.*)$")
RE_BULLET = re.compile(r"^(\s*)[-*•]\s+(.*)$")
RE_NUM = re.compile(r"^(\s*)(\d{1,3})[.)]\s+(.*)$")
RE_SEP = re.compile(r"^\s*([-*_])(\s*\1){2,}\s*$")
RE_INLINE = re.compile(r"(\*\*[^*]+\*\*|\*[^*\s][^*]*\*|`[^`]+`)")
MAX_SIZE = 400_000

# Helvetica glyph widths (thousandths of an em) for characters 32 to 126; accented letters take the width of their base letter.
_H = [
    278,
    278,
    355,
    556,
    556,
    889,
    667,
    191,
    333,
    333,
    389,
    584,
    278,
    333,
    278,
    278,
    556,
    556,
    556,
    556,
    556,
    556,
    556,
    556,
    556,
    556,
    278,
    278,
    584,
    584,
    584,
    556,
    1015,
    667,
    667,
    722,
    722,
    667,
    611,
    778,
    722,
    278,
    500,
    667,
    556,
    833,
    722,
    778,
    667,
    778,
    722,
    667,
    611,
    722,
    667,
    944,
    667,
    667,
    611,
    278,
    278,
    278,
    469,
    556,
    333,
    556,
    556,
    500,
    556,
    556,
    278,
    556,
    556,
    222,
    222,
    500,
    222,
    833,
    556,
    556,
    556,
    556,
    333,
    500,
    278,
    556,
    500,
    722,
    500,
    500,
    500,
    334,
    260,
    334,
    584,
]
WIDTH = {chr(32 + i): w for i, w in enumerate(_H)}
BASE = {
    "àáâãä": "a",
    "ç": "c",
    "èéêë": "e",
    "ìíîï": "i",
    "ñ": "n",
    "òóôõö": "o",
    "ùúûü": "u",
    "ýÿ": "y",
    "ÀÁÂÃÄ": "A",
    "Ç": "C",
    "ÈÉÊË": "E",
    "ÌÍÎÏ": "I",
    "Ñ": "N",
    "ÒÓÔÕÖ": "O",
    "ÙÚÛÜ": "U",
    "Ý": "Y",
}
for letters, base in BASE.items():
    for c in letters:
        WIDTH[c] = WIDTH[base]
WIDTH.update(
    {
        "œ": 944,
        "Œ": 1000,
        "æ": 889,
        "Æ": 1000,
        "€": 556,
        "’": 222,
        "‘": 222,
        "“": 333,
        "”": 333,
        "«": 556,
        "»": 556,
        "—": 1000,
        "–": 556,
        "…": 1000,
        "•": 350,
        "°": 400,
        "©": 737,
    }
)
SUBSTITUTIONS = str.maketrans(
    {" ": " ", " ": " ", "→": "->", "←": "<-", "✓": "v", "✔": "v", "✗": "x", "•": "•", "−": "-", "\t": "    "}
)


def _width(text, font, size):
    if font == "F3":
        return len(text) * 0.6 * size
    total = sum(WIDTH.get(c, 556) for c in text) * size / 1000
    return total * (1.07 if font == "F2" else 1.0)


# --------------------------------------------------------------------------- reading the Markdown
def blocks(markdown):
    """List of blocks: ("titre", level, text), ("para", text), ("puce", level, text), ("num", level, "n. text"), ("code", [lines]),
    ("sep",), ("vide",)."""
    out, code, para = [], None, []

    def close_block():
        if para:
            out.append(("para", " ".join(para)))
            para.clear()

    for line in str(markdown).replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if line.strip().startswith("```"):
            close_block()
            if code is None:
                code = []
            else:
                out.append(("code", code))
                code = None
            continue
        if code is not None:
            code.append(line)
            continue
        m = RE_TITLE.match(line.strip())
        if m:
            close_block()
            out.append(("titre", len(m.group(1)), m.group(2).strip()))
        elif RE_SEP.match(line):
            close_block()
            out.append(("sep",))
        elif RE_BULLET.match(line):
            close_block()
            m = RE_BULLET.match(line)
            out.append(("puce", min(3, len(m.group(1).replace("\t", "  ")) // 2), m.group(2).strip()))
        elif RE_NUM.match(line):
            close_block()
            m = RE_NUM.match(line)
            out.append(
                (
                    "num",
                    min(3, len(m.group(1).replace("\t", "  ")) // 2),
                    f"{m.group(2)}. {m.group(3).strip()}",
                )
            )
        elif line.lstrip().startswith("|"):
            close_block()
            # a table row: kept as it is, in a fixed font
            out.append(("code", [line.rstrip()]))
        elif not line.strip():
            close_block()
            out.append(("vide",))
        else:
            para.append(line.strip())
    close_block()
    if code is not None:
        out.append(("code", code))
    merged = []
    # consecutive table rows are merged into one code block
    for b in out:
        if (
            b[0] == "code"
            and merged
            and merged[-1][0] == "code"
            and len(b[1]) == 1
            and b[1][0].lstrip().startswith("|")
            and merged[-1][1][-1].lstrip().startswith("|")
        ):
            merged[-1][1].append(b[1][0])
        else:
            merged.append(b)
    return merged


def without_tags(text):
    """Removes the Markdown marks (bold, italic, code) and keeps their text."""
    return re.sub(r"`([^`]+)`", r"\1", re.sub(r"\*([^*\s][^*]*)\*", r"\1", re.sub(r"\*\*([^*]+)\*\*", r"\1", text)))


# --------------------------------------------------------------------------- PDF
def _pdf_string(text):
    encoded = text.translate(SUBSTITUTIONS).encode("cp1252", "replace")
    return b"(" + encoded.replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)") + b")"


def _wrap(text, font, size, width):
    """Cuts a text into lines that fit in `width` (at the spaces; a word that is too long is cut)."""
    lines, current = [], ""
    for word in text.split(" "):
        trial = (current + " " + word) if current else word
        if _width(trial, font, size) <= width:
            current = trial
            continue
        if current:
            lines.append(current)
        while _width(word, font, size) > width and len(word) > 1:
            n = len(word)
            while n > 1 and _width(word[:n], font, size) > width:
                n -= 1
            lines.append(word[:n])
            word = word[n:]
        current = word
    lines.append(current)
    return lines


def pdf(markdown, title=""):
    """Bytes of a PDF (A4, numbered pages) made from the Markdown."""
    max_width = PAGE[0] - 2 * MARGIN
    pages, current, y = [], [], PAGE[1] - MARGIN

    def new_page():
        nonlocal current, y
        pages.append(current)
        current, y = [], PAGE[1] - MARGIN

    def line(font, size, x, text, before=0, spacing=1.3):
        nonlocal y
        height = size * spacing
        if y - before - height < MARGIN + 14:
            new_page()
            before = 0
        y -= before + height
        current.append((font, size, x, y + size * 0.28, text))

    body = ([("titre", 0, title)] if title else []) + blocks(markdown)
    for b in body:
        if b[0] == "titre":
            size = {0: 22, 1: 18, 2: 14, 3: 12}[b[1]]
            for k, t in enumerate(_wrap(without_tags(b[2]), "F2", size, max_width)):
                line("F2", size, MARGIN, t, before=(size * 0.9 if k == 0 else 0), spacing=1.25)
            y -= 3
        elif b[0] == "para":
            for k, t in enumerate(_wrap(without_tags(b[1]), "F1", 11, max_width)):
                line("F1", 11, MARGIN, t, before=(4 if k == 0 else 0))
        elif b[0] in ("puce", "num"):
            indent = MARGIN + 14 * b[1]
            mark = "•" if b[0] == "puce" else b[2].split(" ", 1)[0]
            rest = b[2] if b[0] == "puce" else b[2].split(" ", 1)[1] if " " in b[2] else ""
            x_text = indent + (14 if b[0] == "puce" else 22)
            for k, t in enumerate(_wrap(without_tags(rest), "F1", 11, max_width - (x_text - MARGIN))):
                if k == 0:
                    line("F1", 11, x_text, t, before=2)
                    # the bullet before its text (reading order)
                    current.insert(len(current) - 1, ("F1", 11, indent, y + 11 * 0.28, mark))
                else:
                    line("F1", 11, x_text, t)
        elif b[0] == "code":
            for k, t in enumerate(b[1] or [""]):
                for j, chunk in enumerate(_wrap(t.expandtabs(4), "F3", 9, max_width) if t.strip() else [""]):
                    line("F3", 9, MARGIN + 6, chunk, before=(4 if k == 0 and j == 0 else 0), spacing=1.25)
        elif b[0] == "sep":
            line("F1", 6, MARGIN, "", before=4)
            current.append(("TRAIT", 0, MARGIN, y + 3, ""))
        elif b[0] == "vide":
            y -= 3
    pages.append(current)

    # content of the objects 1..n (without "n 0 obj")
    objects = []
    objects.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    page_count = len(pages)
    objects.append(
        (
            "<< /Type /Pages /Kids ["
            + " ".join("%d 0 R" % (8 + 2 * i) for i in range(page_count))
            + "] /Count %d >>" % page_count
        ).encode("ascii")
    )
    objects.extend(
        ("<< /Type /Font /Subtype /Type1 /BaseFont /%s /Encoding /WinAnsiEncoding >>" % name).encode("ascii")
        for name in ("Helvetica", "Helvetica-Bold", "Courier")
    )
    info = (
        b"<< /Producer (Lutin) /CreationDate (D:"
        + time.strftime("%Y%m%d%H%M%S").encode("ascii")
        + b") "
        + (b"/Title " + _pdf_string(title) + b" " if title else b"")
        + b">>"
    )
    objects.append(info)  # object 6
    for i, page in enumerate(pages):
        stream = [b"BT"]
        rules = []
        for font, size, x, py, text in page:
            if font == "TRAIT":
                rules.append(py)
                continue
            if text:
                stream.append(
                    b"/%s %s Tf 1 0 0 1 %.1f %.1f Tm " % (font.encode(), (b"%g" % size), x, py)
                    + _pdf_string(text)
                    + b" Tj"
                )
        stream.append(b"ET")
        stream.extend(b"0.6 G %d %.1f m %d %.1f l S" % (MARGIN, py, PAGE[0] - MARGIN, py) for py in rules)
        stream.append(
            b"BT /F1 9 Tf 1 0 0 1 %.1f 28 Tm " % (PAGE[0] / 2 - 10)
            + _pdf_string("%d / %d" % (i + 1, page_count))
            + b" Tj ET"
        )
        compressed = zlib.compress(b"\n".join(stream))
        objects.append(
            b"<< /Length %d /Filter /FlateDecode >>\nstream\n" % len(compressed) + compressed + b"\nendstream"
        )  # object 7 + 2i
        objects.append(
            (
                "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 %d %d] /Contents %d 0 R /Resources << /Font << /F1 3 0 R /F2 4 0 R /F3 5 0 R >> >> >>"
                % (PAGE[0], PAGE[1], 6 + 2 * i + 1)
            ).encode("ascii")
        )  # object 8 + 2i
    out = BytesIO()
    out.write(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    positions = []
    for n, content in enumerate(objects, 1):
        positions.append(out.tell())
        out.write(b"%d 0 obj\n" % n + content + b"\nendobj\n")
    xref = out.tell()
    out.write(b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1))
    for p in positions:
        out.write(b"%010d 00000 n \n" % p)
    out.write(b"trailer\n<< /Size %d /Root 1 0 R /Info 6 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, xref))
    return out.getvalue()


# --------------------------------------------------------------------------- Word
W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
STYLES = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:styles xmlns:w="%s">'
    '<w:docDefaults><w:rPrDefault><w:rPr><w:rFonts w:ascii="Calibri" w:hAnsi="Calibri" w:cs="Calibri"/><w:sz w:val="22"/><w:lang w:val="fr-FR"/></w:rPr></w:rPrDefault>'
    '<w:pPrDefault><w:pPr><w:spacing w:after="120" w:line="276" w:lineRule="auto"/></w:pPr></w:pPrDefault></w:docDefaults>'
    '<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/></w:style>'
    '<w:style w:type="paragraph" w:styleId="Titre"><w:name w:val="Title"/><w:basedOn w:val="Normal"/><w:pPr><w:spacing w:after="240"/></w:pPr><w:rPr><w:b/><w:sz w:val="48"/></w:rPr></w:style>'
    '<w:style w:type="paragraph" w:styleId="Titre1"><w:name w:val="heading 1"/><w:basedOn w:val="Normal"/><w:pPr><w:keepNext/><w:spacing w:before="360" w:after="120"/><w:outlineLvl w:val="0"/></w:pPr><w:rPr><w:b/><w:sz w:val="36"/></w:rPr></w:style>'
    '<w:style w:type="paragraph" w:styleId="Titre2"><w:name w:val="heading 2"/><w:basedOn w:val="Normal"/><w:pPr><w:keepNext/><w:spacing w:before="280" w:after="100"/><w:outlineLvl w:val="1"/></w:pPr><w:rPr><w:b/><w:sz w:val="28"/></w:rPr></w:style>'
    '<w:style w:type="paragraph" w:styleId="Titre3"><w:name w:val="heading 3"/><w:basedOn w:val="Normal"/><w:pPr><w:keepNext/><w:spacing w:before="200" w:after="80"/><w:outlineLvl w:val="2"/></w:pPr><w:rPr><w:b/><w:sz w:val="24"/></w:rPr></w:style>'
    '<w:style w:type="paragraph" w:styleId="Code"><w:name w:val="Code"/><w:basedOn w:val="Normal"/><w:pPr><w:spacing w:after="0" w:line="240" w:lineRule="auto"/><w:ind w:left="284"/></w:pPr>'
    '<w:rPr><w:rFonts w:ascii="Courier New" w:hAnsi="Courier New" w:cs="Courier New"/><w:sz w:val="18"/></w:rPr></w:style></w:styles>'
) % W


def _runs(text):
    """The pieces of a paragraph: plain text, **bold**, *italic*, `code`."""
    xml = []
    for chunk in RE_INLINE.split(text):
        if not chunk:
            continue
        props = ""
        if chunk.startswith("**") and chunk.endswith("**") and len(chunk) > 4:
            chunk, props = chunk[2:-2], "<w:b/>"
        elif chunk.startswith("`") and chunk.endswith("`") and len(chunk) > 2:
            chunk, props = chunk[1:-1], '<w:rFonts w:ascii="Courier New" w:hAnsi="Courier New"/><w:sz w:val="20"/>'
        elif chunk.startswith("*") and chunk.endswith("*") and len(chunk) > 2:
            chunk, props = chunk[1:-1], "<w:i/>"
        xml.append(
            '<w:r>%s<w:t xml:space="preserve">%s</w:t></w:r>'
            % ("<w:rPr>%s</w:rPr>" % props if props else "", escape(_clean(chunk)))
        )
    return "".join(xml) or "<w:r><w:t></w:t></w:r>"


def _clean(text):
    """Removes the characters that XML forbids."""
    return re.sub("[\x00-\x08\x0b\x0c\x0e-\x1f￾￿]", "", text)


def _paragraph(text, style="", indent=0, hanging=0):
    ppr = ""
    if style:
        ppr += '<w:pStyle w:val="%s"/>' % style
    if indent:
        ppr += '<w:ind w:left="%d" w:hanging="%d"/>' % (indent, hanging)
    return "<w:p>%s%s</w:p>" % ("<w:pPr>%s</w:pPr>" % ppr if ppr else "", _runs(text))


def docx(markdown, title=""):
    """Bytes of a Word document (.docx) made from the Markdown."""
    body = []
    if title:
        body.append(_paragraph(title, "Titre"))
    for b in blocks(markdown):
        if b[0] == "titre":
            body.append(_paragraph(b[2], "Titre%d" % b[1]))
        elif b[0] == "para":
            body.append(_paragraph(b[1]))
        elif b[0] == "puce":
            body.append(_paragraph("•  " + b[2], "", 360 + 360 * b[1], 360))
        elif b[0] == "num":
            body.append(_paragraph(b[2], "", 360 + 360 * b[1], 360))
        elif b[0] == "code":
            body.extend(
                '<w:p><w:pPr><w:pStyle w:val="Code"/></w:pPr><w:r><w:t xml:space="preserve">%s</w:t></w:r></w:p>'
                % escape(_clean(t))
                for t in (b[1] or [""])
            )
        elif b[0] == "sep":
            body.append(
                '<w:p><w:pPr><w:pBdr><w:bottom w:val="single" w:sz="6" w:space="1" w:color="999999"/></w:pBdr></w:pPr></w:p>'
            )
    document = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:document xmlns:w="%s"><w:body>%s<w:sectPr><w:pgSz w:w="11906" w:h="16838"/>'
        '<w:pgMar w:top="1134" w:right="1134" w:bottom="1134" w:left="1134" w:header="708" w:footer="708" w:gutter="0"/></w:sectPr></w:body></w:document>'
    ) % (W, "".join(body))
    types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
        '<Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>'
        '<Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/></Types>'
    )
    rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>'
        '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/></Relationships>'
    )
    doc_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/></Relationships>'
    )
    now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    core = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
        'xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:dcterms="http://purl.org/dc/terms/" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"><dc:title>%s</dc:title><dc:creator>Lutin</dc:creator>'
        '<dcterms:created xsi:type="dcterms:W3CDTF">%s</dcterms:created></cp:coreProperties>'
    ) % (escape(title), now)
    out = BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", types)
        z.writestr("_rels/.rels", rels)
        z.writestr("word/document.xml", document)
        z.writestr("word/styles.xml", STYLES)
        z.writestr("word/_rels/document.xml.rels", doc_rels)
        z.writestr("docProps/core.xml", core)
    return out.getvalue()


FORMATS = {".pdf": pdf, ".docx": docx}
