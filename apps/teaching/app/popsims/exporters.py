"""Write tables as CSV, fixed-width text, JSON or Excel (.xlsx), with no extra packages; and read
a sheet of an .xlsx workbook back (`read_xlsx`, for the settings files: settings.py).

A table is (columns, rows): a list of column names and a list of row lists.
"""

import csv
import io
import json
import math
import posixpath
import re
import zipfile
import xml.etree.ElementTree as ET
import zlib
from xml.sax.saxutils import escape

import numpy as np

from popsims.rust import demog


def clean(v):
    if isinstance(v, (np.bool_, bool)):
        return bool(v)
    if isinstance(v, np.integer):
        return int(v)
    if isinstance(v, (np.floating, float)):
        v = float(v)
        # + 0.0: a negative zero (Rust's sum of no terms, as in the fertility model's ages
        # with no fertility) is written as 0, not -0.0
        return None if math.isnan(v) or math.isinf(v) else v + 0.0
    if isinstance(v, np.str_):
        return str(v)
    return v


def to_csv(table):
    cols, rows = table
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(cols)
    for r in rows:
        w.writerow(["" if (c := clean(v)) is None else c for v in r])
    return buf.getvalue()


def _txt(v):
    v = clean(v)
    if v is None:
        return "."
    if isinstance(v, bool):
        return "TRUE" if v else "FALSE"
    if isinstance(v, float):
        text = f"{v:.6g}"
        if "e+" in text and abs(v) < 1e15:
            # six figures would put a large number in an exponent and drop its digits: a
            # population of 1,234,567 is written whole (the export audit, 2026-12-10)
            text = f"{v:.0f}" if v.is_integer() else f"{v:.2f}"
        return text
    return str(v)


def to_fixed_width(table):
    """Right-aligned columns separated by two spaces; '.' marks a missing value."""
    cols, rows = table
    cells = [[_txt(v) for v in r] for r in rows]
    widths = [max([len(c)] + [len(r[j]) for r in cells]) for j, c in enumerate(cols)]
    lines = ["  ".join(c.rjust(w) for c, w in zip(cols, widths))]
    lines += ["  ".join(v.rjust(w) for v, w in zip(r, widths)) for r in cells]
    return "\n".join(lines) + "\n"


def to_records(table):
    cols, rows = table
    return [{c: clean(v) for c, v in zip(cols, r)} for r in rows]


def to_json(tables):
    """tables: {name: table}. One JSON object with a list of records per table."""
    return json.dumps({name: to_records(t) for name, t in tables.items()}, indent=1)


# ----------------------------------------------------------------------------- xlsx

_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_STYLES = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    f'<styleSheet xmlns="{_NS}"><fonts count="2"><font><sz val="11"/><name val="Calibri"/></font>'
    '<font><b/><sz val="11"/><name val="Calibri"/></font></fonts>'
    '<fills count="2"><fill><patternFill patternType="none"/></fill>'
    '<fill><patternFill patternType="gray125"/></fill></fills>'
    '<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>'
    '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
    '<cellXfs count="2"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>'
    '<xf numFmtId="0" fontId="1" fillId="0" borderId="0" xfId="0" applyFont="1"/></cellXfs>'
    '<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles>'
    '</styleSheet>')


def _col(i):
    s = ""
    i += 1
    while i:
        i, r = divmod(i - 1, 26)
        s = chr(65 + r) + s
    return s


def _cell(ref, v, bold=False):
    v = clean(v)
    st = ' s="1"' if bold else ""
    if v is None:
        return ""
    if isinstance(v, bool):
        return f'<c r="{ref}" t="b"{st}><v>{int(v)}</v></c>'
    if isinstance(v, (int, float)):
        return f'<c r="{ref}"{st}><v>{v!r}</v></c>'
    return f'<c r="{ref}" t="inlineStr"{st}><is><t xml:space="preserve">{escape(str(v))}</t></is></c>'


def _sheet_xml(table):
    cols, rows = table
    out = [f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><worksheet xmlns="{_NS}">'
           '<sheetViews><sheetView workbookViewId="0"><pane ySplit="1" topLeftCell="A2" '
           'activePane="bottomLeft" state="frozen"/></sheetView></sheetViews><sheetData>']
    out.append('<row r="1">' + "".join(_cell(f"{_col(j)}1", c, True) for j, c in enumerate(cols))
               + "</row>")
    for i, r in enumerate(rows, start=2):
        out.append(f'<row r="{i}">' + "".join(_cell(f"{_col(j)}{i}", v) for j, v in enumerate(r))
                   + "</row>")
    out.append("</sheetData></worksheet>")
    return "".join(out)


def _sheet_name(name, used):
    bad = '[]:*?/\\'
    s = "".join("_" if ch in bad else ch for ch in name)[:31] or "Sheet"
    base, k = s, 2
    while s.lower() in used:
        s = f"{base[:28]}_{k}"
        k += 1
    used.add(s.lower())
    return s


# The most rows an Excel sheet holds, its header row among them (Excel's specifications)
EXCEL_ROWS = 1_048_576


def too_long_for_excel(tables):
    """The (name, rows) of the first table with more rows than an Excel sheet holds below its
    header, or None (found by the export audit, 2026-12-10: obs_visits has 1.2 million rows at
    6,000 people)."""
    for name, (_, rows) in tables.items():
        if len(rows) > EXCEL_ROWS - 1:
            return name, len(rows)
    return None


def to_xlsx(tables, when=None):
    """tables: {sheet name: table}. Returns the bytes of an .xlsx workbook. `when` (a
    datetime) stamps its parts, as in `to_zip`."""
    used = set()
    names = [_sheet_name(n, used) for n in tables]
    buf = io.BytesIO()
    with _Zip(buf, when) as z:
        overrides = "".join(
            f'<Override PartName="/xl/worksheets/sheet{i}.xml" ContentType="application/'
            'vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
            for i in range(1, len(names) + 1))
        z.writestr("[Content_Types].xml",
                   '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                   '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                   '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                   '<Default Extension="xml" ContentType="application/xml"/>'
                   '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
                   '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
                   f"{overrides}</Types>")
        z.writestr("_rels/.rels",
                   '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                   '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   f'<Relationship Id="rId1" Type="{_REL}/officeDocument" Target="xl/workbook.xml"/>'
                   "</Relationships>")
        sheets = "".join(f'<sheet name="{escape(n)}" sheetId="{i}" r:id="rId{i}"/>'
                         for i, n in enumerate(names, start=1))
        z.writestr("xl/workbook.xml",
                   f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><workbook xmlns="{_NS}" '
                   f'xmlns:r="{_REL}"><sheets>{sheets}</sheets></workbook>')
        rels = "".join(f'<Relationship Id="rId{i}" Type="{_REL}/worksheet" '
                       f'Target="worksheets/sheet{i}.xml"/>' for i in range(1, len(names) + 1))
        rels += (f'<Relationship Id="rId{len(names) + 1}" Type="{_REL}/styles" '
                 'Target="styles.xml"/>')
        z.writestr("xl/_rels/workbook.xml.rels",
                   '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                   '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   f"{rels}</Relationships>")
        z.writestr("xl/styles.xml", _STYLES)
        for i, table in enumerate(tables.values(), start=1):
            z.writestr(f"xl/worksheets/sheet{i}.xml", _sheet_xml(table))
    return buf.getvalue()


class _Zip(zipfile.ZipFile):
    """A deflated zip whose entries are stamped with `when` (a datetime) and not with the
    moment of writing, so the same files and the same `when` give the same bytes."""

    def __init__(self, buf, when=None):
        super().__init__(buf, "w", zipfile.ZIP_DEFLATED)
        self._stamp = when and (max(when.year, 1980), when.month, when.day, when.hour,
                                when.minute, when.second - when.second % 2)

    def writestr(self, name, data):
        if not self._stamp:
            return super().writestr(name, data)
        info = zipfile.ZipInfo(name, self._stamp)
        info.compress_type = zipfile.ZIP_DEFLATED
        info.external_attr = 0o644 << 16
        return super().writestr(info, data)


def to_zip(files, when=None):
    """files: {filename: str or bytes}. Returns zip bytes; `when` (a datetime) stamps the
    entries."""
    buf = io.BytesIO()
    with _Zip(buf, when) as z:
        for name, data in files.items():
            z.writestr(name, data)
    return buf.getvalue()


# ----------------------------------------------------------------------------- reading xlsx

#: the most one part of a workbook may hold when it is read (a settings sheet holds about
#: 30 kB): a guard against a zip that unpacks to gigabytes
_MOST = 20 * 2**20
_INT = re.compile(r"[+-]?\d+")


def _local(tag):
    """An element's or attribute's name without its namespace (Excel and LibreOffice write the
    transitional namespace, "strict" workbooks another)."""
    return tag.rsplit("}", 1)[-1]


def _xml(z, name):
    info = z.getinfo(name)
    if info.file_size > _MOST:
        raise ValueError(f"{name} is too large")
    return ET.fromstring(z.read(info))


def _rels(z, part):
    """{Id: (kind, path)} of a part's relationships: kind the last word of the type
    ("worksheet", "sharedStrings"), path the target's name in the zip."""
    folder, base = posixpath.split(part)
    name = posixpath.join(folder, "_rels", f"{base}.rels")
    if name not in z.namelist():
        return {}
    out = {}
    for r in _xml(z, name):
        if _local(r.tag) != "Relationship" or r.get("TargetMode") == "External":
            continue
        t = r.get("Target", "")
        path = t.lstrip("/") if t.startswith("/") else posixpath.normpath(
            posixpath.join(folder, t))
        out[r.get("Id")] = (r.get("Type", "").rsplit("/", 1)[-1], path)
    return out


def _string(el):
    """The text of a shared or inline string (<si>, <is>): its <t>, or its runs' <t> joined;
    not its phonetic runs (<rPh>)."""
    out = []
    for child in el:
        k = _local(child.tag)
        if k == "t":
            out.append(child.text or "")
        elif k == "r":
            out += [t.text or "" for t in child if _local(t.tag) == "t"]
    return "".join(out)


def _column(ref):
    """The column of a cell reference, from 0 ("B12" -> 1)."""
    n = 0
    for ch in ref:
        if not ch.isalpha():
            break
        n = n * 26 + ord(ch.upper()) - 64
    return n - 1


def _read_cell(c, strings):
    kind = c.get("t", "n")
    v = next((x.text or "" for x in c if _local(x.tag) == "v"), None)
    if kind == "inlineStr":
        return next((_string(x) for x in c if _local(x.tag) == "is"), "")
    if kind == "s":
        return strings[int(v)]
    if kind in ("str", "d"):                  # a formula's text, a date written as text
        return v
    if kind == "b":
        return v is not None and v.strip() in ("1", "true")
    if kind == "e" or v is None or not v.strip():   # an error (#N/A), or nothing
        return None
    v = v.strip()
    return int(v) if _INT.fullmatch(v) else float(v)


def read_xlsx(data, sheet):
    """The rows of the sheet named `sheet` (in any case) of an .xlsx workbook (`data`: its
    bytes), in order, each a list of its cells from column A: text, a whole number (int),
    another number (float), True or False, or None where a cell is empty. Empty rows are left
    out. Reads what this module writes and what Excel and LibreOffice write when they save it
    again: shared and inline strings, numbers, booleans, a formula's last value, the sheet
    anywhere in the workbook. Raises KeyError if the workbook has no such sheet, ValueError
    if `data` is not a workbook that can be read."""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            book = next((p for kind, p in _rels(z, "").values() if kind == "officeDocument"),
                        "xl/workbook.xml")
            rels = _rels(z, book)
            sheets = {s.get("name", "").lower(): next(
                (v for k, v in s.attrib.items() if _local(k) == "id" and k.startswith("{")),
                None) for s in _xml(z, book).iter() if _local(s.tag) == "sheet"}
            if sheet.lower() not in sheets:
                raise KeyError(sheet)
            part = rels[sheets[sheet.lower()]][1]
            shared = next((p for kind, p in rels.values() if kind == "sharedStrings"), None)
            strings = ([_string(si) for si in _xml(z, shared) if _local(si.tag) == "si"]
                       if shared in z.namelist() else [])
            rows = []
            for r in _xml(z, part).iter():
                if _local(r.tag) != "row":
                    continue
                cells, j = {}, 0
                for c in r:
                    if _local(c.tag) != "c":
                        continue
                    j = _column(c.get("r")) if c.get("r") else j
                    cells[j] = _read_cell(c, strings)
                    j += 1
                if any(v is not None for v in cells.values()):
                    rows.append([cells.get(k) for k in range(max(cells) + 1)])
            return rows
    except KeyError as e:
        if e.args == (sheet,):
            raise
        raise ValueError(f"a part of the workbook is missing ({e})") from e
    except (zipfile.BadZipFile, zlib.error, ET.ParseError, IndexError, TypeError, ValueError,
            OSError, EOFError, RuntimeError) as e:
        raise ValueError(f"the workbook cannot be read ({e})") from e


# ----------------------------------------------------------------------------- microdata

ENTRY_NAMES = np.array(["initial", "born", "immigrated"])
EXIT_NAMES = np.array(["alive", "died", "emigrated"])


def microdata_table(micro, params, t0=0.0):
    """Person records as plain columns, with interval bounds in calendar years."""
    n = params["n"]
    b = micro["birth"].astype(np.int64)
    ex = micro["exit"].astype(np.intp)
    xi = micro["exit_int"].astype(np.int64)
    left = ex != demog.ALIVE
    return {
        "person_id": micro["id"],
        "sex": np.where(micro["sex"] == demog.FEMALE, "F", "M"),
        "entry": ENTRY_NAMES[micro["entry"].astype(np.intp)],
        "entry_interval": micro["entry_int"],
        "birth_interval": b,
        "birth_from": t0 + b * n,
        "birth_to": t0 + (b + 1) * n,
        "mother_id": micro["mother"],
        "exit": EXIT_NAMES[ex],
        "exit_interval": np.where(left, xi, -1),
        "exit_from": np.where(left, t0 + xi * n, np.nan),
        "exit_to": np.where(left, t0 + (xi + 1) * n, np.nan),
    }
