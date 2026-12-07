"""Write tables as CSV, fixed-width text, JSON or Excel (.xlsx), with no extra packages.

A table is (columns, rows): a list of column names and a list of row lists.
"""

import csv
import io
import json
import math
import zipfile
from xml.sax.saxutils import escape

import numpy as np

from rust import demog


def _clean(v):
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
        w.writerow(["" if (c := _clean(v)) is None else c for v in r])
    return buf.getvalue()


def _txt(v):
    v = _clean(v)
    if v is None:
        return "."
    if isinstance(v, bool):
        return "TRUE" if v else "FALSE"
    if isinstance(v, float):
        return f"{v:.6g}"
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
    return [{c: _clean(v) for c, v in zip(cols, r)} for r in rows]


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
    v = _clean(v)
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
