"""Excel (.xlsx) və CSV oxuma/yazma — əlavə kitabxanasız (zipfile + XML).

read_table(filename, raw_bytes) -> list[list[str]]   (birinci vərəq, sətir-sətir)
write_xlsx(rows, col_widths=None) -> bytes            (sadə şablon faylı)
"""
import csv, io, re, zipfile
import xml.etree.ElementTree as ET
from decimal import Decimal, InvalidOperation
from xml.sax.saxutils import escape

NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
      "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
      "pr": "http://schemas.openxmlformats.org/package/2006/relationships"}
MAX_ROWS = 5000


def _col_index(ref):
    letters = re.match(r"[A-Z]+", ref or "A").group(0)
    n = 0
    for ch in letters: n = n * 26 + (ord(ch) - 64)
    return n - 1


def _num_text(v):
    """Excel rəqəmini mətnə: 4760001294806.0 → '4760001294806', 2.5 → '2.5'."""
    try: d = Decimal(v)
    except InvalidOperation: return v
    if d == d.to_integral_value(): return str(d.quantize(Decimal(1)))
    return format(d.normalize(), "f")


def _read_xlsx(raw):
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        names = set(z.namelist())
        total = sum(i.file_size for i in z.infolist())
        if total > 60_000_000: raise ValueError("Fayl çox böyükdür")
        shared = []
        if "xl/sharedStrings.xml" in names:
            for si in ET.fromstring(z.read("xl/sharedStrings.xml")).findall("m:si", NS):
                shared.append("".join(t.text or "" for t in si.iter("{%s}t" % NS["m"])))
        # birinci vərəqin yolunu workbook.xml-dən tap
        sheet_path = "xl/worksheets/sheet1.xml"
        try:
            wb = ET.fromstring(z.read("xl/workbook.xml"))
            first = wb.find("m:sheets/m:sheet", NS)
            rid = first.get("{%s}id" % NS["r"])
            rels = ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))
            for rel in rels.findall("pr:Relationship", NS):
                if rel.get("Id") == rid:
                    tgt = rel.get("Target").lstrip("/")
                    sheet_path = tgt if tgt.startswith("xl/") else "xl/" + tgt
        except Exception:
            pass
        if sheet_path not in names: raise ValueError("Excel vərəqi tapılmadı")
        rows = []
        for row in ET.fromstring(z.read(sheet_path)).iter("{%s}row" % NS["m"]):
            cells = {}
            for c in row.findall("m:c", NS):
                t, idx = c.get("t"), _col_index(c.get("r"))
                if t == "inlineStr":
                    val = "".join(x.text or "" for x in c.iter("{%s}t" % NS["m"]))
                else:
                    v = c.find("m:v", NS)
                    val = v.text if v is not None and v.text is not None else ""
                    if t == "s":
                        try: val = shared[int(val)]
                        except (ValueError, IndexError): val = ""
                    elif t in (None, "n") and val: val = _num_text(val)
                    elif t == "b": val = "1" if val == "1" else "0"
                cells[idx] = val.strip()
            if cells:
                rows.append([cells.get(i, "") for i in range(max(cells) + 1)])
            if len(rows) > MAX_ROWS: raise ValueError(f"Çox sətir var (maks. {MAX_ROWS})")
        return rows


def _read_csv(raw):
    for enc in ("utf-8-sig", "cp1251", "cp1254"):
        try: txt = raw.decode(enc); break
        except UnicodeDecodeError: continue
    else: raise ValueError("Faylın kodlaşdırması oxunmadı")
    sample = txt[:4000]
    delim = max((";", ",", "\t"), key=sample.count)
    rows = [[x.strip() for x in r] for r in csv.reader(io.StringIO(txt), delimiter=delim)]
    if len(rows) > MAX_ROWS: raise ValueError(f"Çox sətir var (maks. {MAX_ROWS})")
    return [r for r in rows if any(r)]


def read_table(filename, raw):
    fn = (filename or "").lower()
    if raw[:2] == b"PK": return _read_xlsx(raw)
    if fn.endswith(".xls"): raise ValueError("Köhnə .xls formatıdır — Excel-də 'Farklı saxla → .xlsx' edin")
    return _read_csv(raw)


def write_xlsx(rows, col_widths=None):
    """rows: list of lists (str/float). Birinci sətir qalın başlıq."""
    def cell(ci, ri, v):
        ref = f"{_letters(ci)}{ri}"
        style = ' s="1"' if ri == 1 else ' s="2"'
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            return f'<c r="{ref}"{style}><v>{v}</v></c>'
        return f'<c r="{ref}" t="inlineStr"{style}><is><t xml:space="preserve">{escape(str(v))}</t></is></c>'
    body = "".join(f'<row r="{ri}">' + "".join(cell(ci, ri, v) for ci, v in enumerate(r)) + "</row>"
                   for ri, r in enumerate(rows, 1))
    cols = ""
    if col_widths:
        cols = "<cols>" + "".join(f'<col min="{i}" max="{i}" width="{w}" customWidth="1"/>' for i, w in enumerate(col_widths, 1)) + "</cols>"
    sheet = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
             '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
             '<sheetViews><sheetView workbookViewId="0"><pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/></sheetView></sheetViews>'
             f'{cols}<sheetData>{body}</sheetData></worksheet>')
    styles = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
              '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
              '<numFmts count="1"><numFmt numFmtId="164" formatCode="@"/></numFmts>'
              '<fonts count="2"><font><sz val="11"/><name val="Calibri"/></font><font><b/><sz val="11"/><name val="Calibri"/></font></fonts>'
              '<fills count="3"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill>'
              '<fill><patternFill patternType="solid"><fgColor rgb="FFF4EEDF"/></patternFill></fill></fills>'
              '<borders count="1"><border/></borders><cellStyleXfs count="1"><xf/></cellStyleXfs>'
              '<cellXfs count="3"><xf/><xf fontId="1" fillId="2" applyFont="1" applyFill="1"/><xf numFmtId="0"/></cellXfs>'
              '</styleSheet>')
    files = {
        "[Content_Types].xml": '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
            '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
            '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
            '</Types>',
        "_rels/.rels": '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
            '</Relationships>',
        "xl/workbook.xml": '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
            '<sheets><sheet name="Mal qəbulu" sheetId="1" r:id="rId1"/></sheets></workbook>',
        "xl/_rels/workbook.xml.rels": '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>'
            '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
            '</Relationships>',
        "xl/worksheets/sheet1.xml": sheet,
        "xl/styles.xml": styles,
    }
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for n, d in files.items(): z.writestr(n, d)
    return buf.getvalue()


def _letters(i):
    s = ""
    i += 1
    while i: i, r = divmod(i - 1, 26); s = chr(65 + r) + s
    return s
