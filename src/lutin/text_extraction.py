"""Text of documents (PDF, Word, LibreOffice, PowerPoint, Excel, HTML), without any dependency and without running anything:
what is needed to search them and to read them offline.

Each function returns a list of "parts" (page, slide, sheet): [(title, text)]. The "zip" formats (docx, odt, pptx, xlsx) are
read with regular expressions on the XML (no XML parser, so no entity bomb). The PDF is read at best: page text (compressed
streams, object streams, the ToUnicode tables of the fonts); no scans (images), no encrypted PDF.
`parts(path)` chooses by extension and raises ExtractionError when the file is unreadable or too big.
"""

import base64
import html
import re
import zipfile
import zlib
from pathlib import Path

from .i18n import t as _t

FORMATS = (".pdf", ".docx", ".odt", ".ods", ".odp", ".pptx", ".xlsx", ".html", ".htm")
MAX_SIZE = 30 * 1024 * 1024
DECOMPRESSED_MAX = 80 * 1024 * 1024


class ExtractionError(ValueError):
    pass


class Suspect(ExtractionError):
    """A document that decompresses into too much data: everything stops (the other object errors are skipped)."""


def clean(text):
    """Unescapes HTML entities, collapses the spaces and the blank lines."""
    text = html.unescape(text)
    text = re.sub(r"[ \t ]+", " ", text)
    text = re.sub(r" ?\n ?", "\n", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


# ----------------------------------------------------------------- zip formats
def _zip(path):
    if Path(path).stat().st_size > MAX_SIZE:
        raise ExtractionError(_t("Document trop gros ({} Mo au plus).").format(MAX_SIZE // 1024**2))
    try:
        z = zipfile.ZipFile(path)
    except (zipfile.BadZipFile, OSError) as e:
        raise ExtractionError(_t("Document illisible : {}").format(e)) from e
    if sum(i.file_size for i in z.infolist()) > DECOMPRESSED_MAX:
        raise ExtractionError(_t("Document suspect : trop volumineux une fois décompressé."))
    return z


def _read(z, name):
    try:
        return z.read(name).decode("utf-8", "replace")
    except KeyError:
        return ""


def _concat(xml, tag):
    return "".join(
        m.group(1) if m.group(1) is not None else m.group(2)
        for m in re.finditer(r"<{0}(?:\s[^>]*)?>(.*?)</{0}>|(\t|\n)".format(re.escape(tag)), xml, re.S)
    )


def docx(path):
    """Text of a Word document: one part, paragraphs in order, headings written as Markdown."""
    z = _zip(path)
    xml = _read(z, "word/document.xml")
    if not xml:
        raise ExtractionError(_t("Ce n'est pas un document Word (.docx) lisible."))
    paragraphs = []
    for m in re.finditer(r"<w:p(?:\s[^>]*)?>(.*?)</w:p>", xml, re.S):
        text = _concat(m.group(1), "w:t").strip()
        title = re.search(r'<w:pStyle w:val="(?:Heading|Titre)(\d)"', m.group(1))
        if text:
            paragraphs.append(("#" * int(title.group(1)) + " " + text) if title else text)
    return [("", clean("\n\n".join(paragraphs)))]


def odt(path):
    """Text of a LibreOffice document (content.xml); also used for .ods and .odp: headings written as Markdown."""
    z = _zip(path)
    xml = _read(z, "content.xml")
    if not xml:
        raise ExtractionError(_t("Ce n'est pas un document LibreOffice (.odt) lisible."))
    xml = re.sub(r"<text:s\s*/>", " ", xml)
    blocks = []
    for m in re.finditer(r"<text:(h|p)(?:\s[^>]*)?>(.*?)</text:\1>", xml, re.S):
        text = re.sub(r"<[^>]+>", "", re.sub(r"<text:(?:tab|line-break)\s*/>", " ", m.group(2))).strip()
        if text:
            blocks.append(("# " + text) if m.group(1) == "h" else text)
    return [("", clean("\n\n".join(blocks)))]


def pptx(path):
    """Text of a PowerPoint file: one part per slide, numbered from 1."""
    z = _zip(path)
    names = sorted(
        (n for n in z.namelist() if re.match(r"^ppt/slides/slide\d+\.xml$", n)),
        key=lambda n: int(re.search(r"(\d+)\.xml$", n).group(1)),
    )
    out = []
    for i, n in enumerate(names, 1):
        xml = _read(z, n)
        paragraphs = [
            _concat(m.group(1), "a:t").strip() for m in re.finditer(r"<a:p(?:\s[^>]*)?>(.*?)</a:p>", xml, re.S)
        ]
        text = clean("\n".join(p for p in paragraphs if p))
        if text:
            out.append((_t("Diapositive {}").format(i), text))
    return out


def xlsx(path):
    """Text of an Excel file: one part per sheet, each row as its cells joined by " | "."""
    z = _zip(path)
    shared = [
        _concat(m.group(1), "t")
        for m in re.finditer(r"<si(?:\s[^>]*)?>(.*?)</si>", _read(z, "xl/sharedStrings.xml"), re.S)
    ]
    sheet_names = re.findall(r'<sheet [^>]*name="([^"]*)"', _read(z, "xl/workbook.xml"))
    sheets = sorted(
        (n for n in z.namelist() if re.match(r"^xl/worksheets/sheet\d+\.xml$", n)),
        key=lambda n: int(re.search(r"(\d+)\.xml$", n).group(1)),
    )
    out = []
    for i, n in enumerate(sheets):
        lines = []
        for row in re.finditer(r"<row(?:\s[^>]*)?>(.*?)</row>", _read(z, n), re.S):
            cells = []
            for c in re.finditer(r"<c(\s[^>]*)?>(.*?)</c>", row.group(1), re.S):
                attrs, body = c.group(1) or "", c.group(2)
                v = re.search(r"<v>(.*?)</v>", body, re.S)
                if 't="s"' in attrs and v and v.group(1).strip().isdigit() and int(v.group(1)) < len(shared):
                    cells.append(shared[int(v.group(1))])
                elif 't="inlineStr"' in attrs:
                    cells.append(_concat(body, "t"))
                elif v:
                    cells.append(v.group(1))
            if any(cells):
                lines.append(" | ".join(cells))
        text = clean("\n".join(lines))
        if text:
            out.append(
                (html.unescape(sheet_names[i]) if i < len(sheet_names) else _t("Feuille {}").format(i + 1), text)
            )
    return out


def page_html(path):
    """Text of an HTML page: scripts and styles removed, headings written as Markdown, tags replaced by spaces."""
    if Path(path).stat().st_size > MAX_SIZE:
        raise ExtractionError(_t("Document trop gros ({} Mo au plus).").format(MAX_SIZE // 1024**2))
    raw = Path(path).read_bytes().decode("utf-8", "replace")
    raw = re.sub(r"<(script|style|noscript|svg)\b.*?</\1>", " ", raw, flags=re.S | re.I)
    raw = re.sub(
        r"<(h[1-6])\b[^>]*>(.*?)</\1>",
        lambda m: "\n\n# " + re.sub(r"<[^>]+>", "", m.group(2)) + "\n\n",
        raw,
        flags=re.S | re.I,
    )
    raw = re.sub(r"</(p|div|li|tr|br|h\d)>|<br\s*/?>", "\n", raw, flags=re.I)
    return [("", clean(re.sub(r"<[^>]+>", " ", raw)))]


# ----------------------------------------------------------------- PDF
RE_OBJ = re.compile(rb"(\d+)\s+(\d+)\s+obj\b")


def _filters(dictionary):
    f = dictionary.get("/Filter")
    if f is None:
        return []
    return list(f if isinstance(f, list) else [f])


def _decode_stream(dictionary, raw):
    """The bytes of a stream after its filters; None when a filter is not handled (images, LZW...)."""
    data = raw
    for f in _filters(dictionary):
        try:
            if f in ("/FlateDecode", "/Fl"):
                d = zlib.decompressobj()
                data = d.decompress(data, DECOMPRESSED_MAX)
            elif f in ("/ASCII85Decode", "/A85"):
                data = base64.a85decode(data.strip(), adobe=data.strip().startswith(b"<~"))
            elif f in ("/ASCIIHexDecode", "/AHx"):
                data = bytes.fromhex(re.sub(rb"[^0-9A-Fa-f]", b"", data.split(b">")[0]).decode("ascii"))
            else:
                return None
        except (zlib.error, ValueError):
            return None
    return data


class Analysis:
    """A small reader of PDF objects: numbers, names, strings, arrays, dictionaries, references."""

    def __init__(self, payload):
        self.o, self.i = payload, 0

    ESPACES = b" \t\r\n\x0c\x00"
    DELIMITEURS = b"()<>[]{}/%"

    def sauter(self):
        while self.i < len(self.o):
            c = self.o[self.i : self.i + 1]
            if c in self.ESPACES:
                self.i += 1
            elif c == b"%":
                while self.i < len(self.o) and self.o[self.i : self.i + 1] not in b"\r\n":
                    self.i += 1
            else:
                break

    def valeur(self, depth=0):
        if depth > 40:
            raise ExtractionError("PDF trop imbriqué")
        self.sauter()
        if self.i >= len(self.o):
            raise ExtractionError("fin inattendue")
        c = self.o[self.i : self.i + 1]
        if c == b"/":
            return self.nom()
        if self.o.startswith(b"<<", self.i):
            self.i += 2
            d = {}
            while True:
                self.sauter()
                if self.o.startswith(b">>", self.i):
                    self.i += 2
                    return d
                key = self.valeur(depth + 1)
                d[key] = self.valeur(depth + 1)
        if c == b"[":
            self.i += 1
            items = []
            while True:
                self.sauter()
                if self.o[self.i : self.i + 1] == b"]":
                    self.i += 1
                    return items
                items.append(self.valeur(depth + 1))
        if c == b"(":
            return self.chaine()
        if c == b"<":
            return self.hexa()
        m = re.compile(rb"(\d+)\s+(\d+)\s+R\b").match(self.o, self.i)
        if m:
            self.i = m.end()
            return ("ref", int(m.group(1)))
        m = re.compile(rb"[+-]?(?:\d+\.?\d*|\.\d+)").match(self.o, self.i)
        if m:
            self.i = m.end()
            t = m.group(0)
            return float(t) if b"." in t else int(t)
        m = re.compile(rb"[^\s()<>\[\]{}/%]+").match(self.o, self.i)
        if not m:
            raise ExtractionError("jeton inconnu")
        self.i = m.end()
        word = m.group(0)
        return {b"true": True, b"false": False, b"null": None}.get(word, word.decode("latin-1"))

    def nom(self):
        m = re.compile(rb"/[^\s()<>\[\]{}/%]*").match(self.o, self.i)
        self.i = m.end()
        return re.sub(rb"#([0-9A-Fa-f]{2})", lambda x: bytes([int(x.group(1), 16)]), m.group(0)).decode("latin-1")

    def chaine(self):
        self.i += 1
        level, out = 1, bytearray()
        while self.i < len(self.o):
            c = self.o[self.i]
            self.i += 1
            if c == 0x5C:  # backslash
                s = self.o[self.i : self.i + 1]
                self.i += 1
                if s in b"nrtbf":
                    out.append({b"n": 10, b"r": 13, b"t": 9, b"b": 8, b"f": 12}[s])
                elif s in b"01234567":
                    k = s
                    while len(k) < 3 and self.o[self.i : self.i + 1] in (
                        b"0",
                        b"1",
                        b"2",
                        b"3",
                        b"4",
                        b"5",
                        b"6",
                        b"7",
                    ):
                        k += self.o[self.i : self.i + 1]
                        self.i += 1
                    out.append(int(k, 8) & 255)
                elif s in (b"\r", b"\n"):
                    if s == b"\r" and self.o[self.i : self.i + 1] == b"\n":
                        self.i += 1
                else:
                    out += s
            elif c == 0x28:
                level += 1
                out.append(c)
            elif c == 0x29:
                level -= 1
                if level == 0:
                    return bytes(out)
                out.append(c)
            else:
                out.append(c)
        return bytes(out)

    def hexa(self):
        end = self.o.index(b">", self.i)
        h = re.sub(rb"[^0-9A-Fa-f]", b"", self.o[self.i + 1 : end])
        self.i = end + 1
        if len(h) % 2:
            h += b"0"
        return bytes.fromhex(h.decode("ascii"))


def _pdf_objects(data):
    """{number: (dictionary or value, bytes of the decoded stream or None)} for all the objects, including those stored in
    object streams."""
    objects = {}
    positions = [(int(m.group(1)), m.end()) for m in RE_OBJ.finditer(data)]
    total = 0
    for k, (num, start) in enumerate(positions):
        end = positions[k + 1][1] if k + 1 < len(positions) else len(data)
        chunk = data[start:end]
        try:
            a = Analysis(chunk)
            value = a.valeur()
            stream = None
            after = chunk.find(b"stream", a.i)
            if isinstance(value, dict) and after >= 0 and after - a.i < 20:
                stream_start = after + 6
                if chunk[stream_start : stream_start + 2] == b"\r\n":
                    stream_start += 2
                elif chunk[stream_start : stream_start + 1] in (b"\n", b"\r"):
                    stream_start += 1
                stream_end = chunk.rfind(b"endstream")
                raw = chunk[stream_start : stream_end if stream_end >= stream_start else len(chunk)]
                stream = _decode_stream(value, raw.rstrip(b"\r\n") if "/FlateDecode" not in _filters(value) else raw)
                if stream is not None:
                    total += len(stream)
                    if total > DECOMPRESSED_MAX:
                        raise Suspect(_t("Document suspect : trop volumineux une fois décompressé."))
            objects[num] = (value, stream)
        except Suspect:
            raise
        # ExtractionError is a ValueError: an unreadable object is skipped, not the whole document
        except (ValueError, IndexError):
            continue
    # object streams: other objects are stored in them
    for _num, (value, stream) in list(objects.items()):
        if isinstance(value, dict) and value.get("/Type") == "/ObjStm" and stream:
            try:
                n, first = int(value.get("/N", 0)), int(value.get("/First", 0))
                pairs = [int(x) for x in re.findall(rb"\d+", stream[:first])][: 2 * n]
                for j in range(0, len(pairs) - 1, 2):
                    start = first + pairs[j + 1]
                    obj_end = first + pairs[j + 3] if j + 3 < len(pairs) else len(stream)
                    objects.setdefault(pairs[j], (Analysis(stream[start:obj_end]).valeur(), None))
            except (ValueError, ExtractionError, IndexError):
                continue
    return objects


def _resolve(objects, v):
    for _ in range(10):
        if isinstance(v, tuple) and v and v[0] == "ref":
            v = objects.get(v[1], (None, None))[0]
        else:
            break
    return v


def _cmap(stream):
    """Table code -> text of a font (ToUnicode CMap); the length of the codes (1 or 2 bytes) is worked out."""
    text = stream.decode("latin-1")
    table, length = {}, 1

    def u(h):
        h = re.sub(r"\s", "", h)
        try:
            return bytes.fromhex(h if len(h) % 2 == 0 else "0" + h).decode("utf-16-be", "replace")
        except ValueError:
            return ""

    for block in re.findall(r"beginbfchar(.*?)endbfchar", text, re.S):
        for src, dst in re.findall(r"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>", block):
            table[int(src, 16)] = u(dst)
            length = max(length, (len(src) + 1) // 2)
    for block in re.findall(r"beginbfrange(.*?)endbfrange", text, re.S):
        for lo, hi, dst in re.findall(r"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>\s*(<[0-9A-Fa-f]+>|\[[^\]]*\])", block):
            a, b = int(lo, 16), int(hi, 16)
            length = max(length, (len(lo) + 1) // 2)
            if b - a > 70000:
                continue
            if dst.startswith("<"):
                base = u(dst[1:-1])
                for k in range(a, b + 1):
                    table[k] = (base[:-1] + chr(ord(base[-1]) + (k - a))) if base else ""
            else:
                for k, h in zip(range(a, b + 1), re.findall(r"<([0-9A-Fa-f]+)>", dst), strict=False):
                    table[k] = u(h)
    return table, length


class Font:
    """The text of one font: its ToUnicode table, or the bytes read as cp1252 when it has none."""

    def __init__(self, objects, ref):
        self.table, self.longueur, self.connue = {}, 1, False
        d = _resolve(objects, ref)
        if not isinstance(d, dict):
            return
        to_unicode = d.get("/ToUnicode")
        if isinstance(to_unicode, tuple) and to_unicode[1] in objects and objects[to_unicode[1]][1]:
            self.table, self.longueur = _cmap(objects[to_unicode[1]][1])
            self.connue = True
        elif d.get("/Subtype") == "/Type0":
            self.longueur = 2

    def decoder(self, payload):
        if self.connue:
            n = self.longueur
            return "".join(
                self.table.get(int.from_bytes(payload[i : i + n], "big"), "") for i in range(0, len(payload) - n + 1, n)
            )
        if self.longueur == 2:
            # a font with 2-byte codes and no table: unreadable, so no noise is produced
            return ""
        return payload.decode("cp1252", "replace")


def _content_text(stream, fonts):
    """The text of a page content stream: operators Tf, Tj, TJ, ', \", Td, TD, Tm, T*, ET."""
    a = Analysis(stream)
    stack, out, font, previous_y = [], [], Font({}, None), None

    def show(v):
        if isinstance(v, bytes):
            out.append(font.decoder(v))

    def line():
        if out and not out[-1].endswith("\n"):
            out.append("\n")

    n = len(stream)
    while a.i < n:
        a.sauter()
        if a.i >= n:
            break
        c = stream[a.i : a.i + 1]
        try:
            if c in (b"/", b"(", b"[", b"<"):
                stack.append(a.valeur())
                continue
            m = re.compile(rb"[^\s()<>\[\]{}/%]+").match(stream, a.i)
            if not m:
                a.i += 1
                continue
            a.i = m.end()
            word = m.group(0)
            try:
                stack.append(float(word) if b"." in word else int(word))
                continue
            except ValueError:
                pass
            op = word.decode("latin-1")
            if op == "BI":  # inline image: skip up to EI
                end = re.compile(rb"\sEI(?=\s|$)").search(stream, a.i)
                a.i = end.end() if end else n
            elif op == "Tf" and len(stack) >= 2:
                font = fonts.get(stack[-2], Font({}, None))
            elif op == "Tj" and stack:
                show(stack[-1])
            elif op == "TJ" and stack and isinstance(stack[-1], list):
                for x in stack[-1]:
                    if isinstance(x, bytes):
                        show(x)
                    elif isinstance(x, (int, float)) and x < -250:
                        out.append(" ")
            elif op in ("'", '"') and stack:
                line()
                show(stack[-1])
            elif op in ("Td", "TD") and len(stack) >= 2:
                if abs(stack[-1]) > 0.5:
                    line()
            elif op == "Tm" and len(stack) >= 6:
                y = stack[-1]
                if previous_y is not None and abs(y - previous_y) > 1:
                    line()
                previous_y = y
            elif op in ("T*", "ET"):
                line()
            stack.clear()
        except (ExtractionError, ValueError, IndexError):
            a.i += 1
    return "".join(out)


def pdf(path):
    if Path(path).stat().st_size > MAX_SIZE:
        raise ExtractionError(_t("Document trop gros ({} Mo au plus).").format(MAX_SIZE // 1024**2))
    data = Path(path).read_bytes()
    if not data.startswith(b"%PDF") and b"%PDF" not in data[:1024]:
        raise ExtractionError(_t("Ce n'est pas un PDF lisible."))
    if re.search(rb"/Encrypt\s", data[-4096:]) or re.search(rb"/Encrypt\s*\d", data[-4096:]):
        raise ExtractionError(_t("PDF chiffré : Lutin ne peut pas le lire."))
    objects = _pdf_objects(data)
    # pages in the order of the page tree; otherwise in the order of the file
    pages = []

    def descend(node, resources, depth=0):
        d = _resolve(objects, node)
        if not isinstance(d, dict) or depth > 30:
            return
        res = d.get("/Resources", resources)
        if d.get("/Type") == "/Pages" or "/Kids" in d:
            for k in _resolve(objects, d.get("/Kids")) or []:
                descend(k, res, depth + 1)
        else:
            pages.append((d, res))

    root = next((v for v, _ in objects.values() if isinstance(v, dict) and v.get("/Type") == "/Catalog"), None)
    if root:
        descend(root.get("/Pages"), None)
    if not pages:
        pages = [
            (v, v.get("/Resources"))
            for num, (v, _) in sorted(objects.items())
            if isinstance(v, dict) and v.get("/Type") == "/Page"
        ]
    out = []
    for number, (page, resources) in enumerate(pages, 1):
        res = _resolve(objects, resources) or {}
        families = _resolve(objects, res.get("/Font")) or {} if isinstance(res, dict) else {}
        fonts = {name: Font(objects, ref) for name, ref in families.items()} if isinstance(families, dict) else {}
        content = _resolve(objects, page.get("/Contents"))
        refs = content if isinstance(content, list) else [page.get("/Contents")]
        stream = b"\n".join(
            objects[r[1]][1] for r in refs if isinstance(r, tuple) and r[1] in objects and objects[r[1]][1]
        )
        text = clean(_content_text(stream, fonts)) if stream else ""
        if text:
            out.append((_t("Page {}").format(number), text))
    return out


def parts(path):
    """[(part title, text)] of a document; ExtractionError when it is unreadable."""
    ext = Path(path).suffix.lower()
    functions = {
        ".pdf": pdf,
        ".docx": docx,
        ".odt": odt,
        ".ods": odt,
        ".odp": odt,
        ".pptx": pptx,
        ".xlsx": xlsx,
        ".html": page_html,
        ".htm": page_html,
    }
    if ext not in functions:
        raise ExtractionError(_t("Format non géré : {}").format(ext))
    try:
        return functions[ext](path)
    except ExtractionError:
        raise
    except (OSError, ValueError, KeyError, zlib.error, RecursionError) as e:
        raise ExtractionError(_t("Document illisible : {}").format(e)) from e


def extract_text(path):
    """All the text of a document, the parts separated by their title in Markdown."""
    return "\n\n".join((f"## {title}\n\n" if title else "") + body for title, body in parts(path))
