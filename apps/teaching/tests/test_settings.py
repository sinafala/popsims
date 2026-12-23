"""Saving and loading the app's settings (settings.py; Sam, 2026-12-08): a file holds every
input of the two sections and the ▲▼ changes, and loading puts back each value the page can
hold, and says what it left. Since 2026-12-10 the file is JSON, Excel or CSV, and loading takes
any of the three."""

import csv
import datetime
import io
import json
import zipfile
from xml.sax.saxutils import escape

import numpy as np
import pytest
from shiny.testserver import test_server

import app as App
from popsims import exporters, inputs
from popsims import settings_file as settings
from test_guides import _browser_start, _html

PAGE = App.PAGE
ZERO = {"mx": np.zeros((2, inputs.N5), int), "fx": np.zeros(inputs.N5, int),
        "nu": np.zeros((2, inputs.N5), int), "nu_in": np.zeros((2, inputs.N5), int)}


def saved(changes=None, nudges=None, files=None):
    values = {i: inp.value for i, inp in PAGE.inputs.items()}
    values.update(changes or {})
    return settings.collect(PAGE, values.get, {**ZERO, **(nudges or {})}, files or {})


def test_a_file_holds_every_input_of_the_two_sections():
    """Every input but those with nothing to keep (buttons, file choosers) and "Reveal"."""
    d = saved()
    kinds = {PAGE.inputs[i].kind for i in d["inputs"]}
    assert not kinds & {"file", "action"} and "reveal" not in d["inputs"]
    left = {i for i, inp in PAGE.inputs.items()
            if i not in d["inputs"] and inp.kind not in ("file", "action")}
    # and the form of the file, which is the Save & load page's own
    assert left == {"reveal", "settings_fmt"}
    # the settings of every page are there
    for i in ("width", "years", "seed", "s_tfr", "s_zm1", "g_out", "ob_rpy", "ob_found",
              "ps_seedprev", "ps_outside", "ps_start", "sm_src", "sn_src", "sc_a_start",
              "sc_b_affairs"):
        assert i in d["inputs"], i
    assert d["format"] == settings.FORMAT and d["made_by"].startswith("popsims ")
    assert json.loads(settings.dumps(d)) == d           # JSON holds it whole


def test_loading_a_saved_file_gives_the_same_settings():
    k = {**ZERO, "mx": ZERO["mx"].copy(), "fx": ZERO["fx"].copy()}
    k["mx"][1, 3], k["fx"][5] = -2, 7
    d = saved({"s_tfr": 5.5, "width": "1", "ob_found": (60, 80), "ps_start": "2010-07-01",
               "mystery": False, "sc_a_start": 0.0, "auto": False}, k)
    values, nudges, notes, made = settings.parse(settings.dumps(d), PAGE)
    assert notes == []
    assert values == {i: (tuple(v) if isinstance(v, list) else v)
                      for i, v in d["inputs"].items()}
    assert values["s_tfr"] == 5.5 and values["ob_found"] == (60, 80)
    assert all(np.array_equal(nudges[key], k[key]) for key in k)
    assert made["made_by"] == d["made_by"]


def test_seeds_of_any_kind_come_back():
    """A seed is any text (Sam, 2026-12-22); a file saved when it was a number still loads."""
    for seed in ("007", "work@samclark.net", "=1+1", "été, \"日本\"; 1,5", "true", "1e5", "-3"):
        for fmt in settings.FORMATS:
            values, _, notes, _ = settings.parse(settings.to_file(saved({"seed": seed}), fmt, PAGE),
                                                 PAGE)
            assert values["seed"] == seed and notes == [], (fmt, seed)
    d = saved()
    d["inputs"].update(seed=12, ps_seed=7.0, sc_seed=[1])
    values, _, notes, _ = settings.parse(json.dumps(d), PAGE)
    assert values["seed"] == "12" and values["ps_seed"] == "7"
    assert "sc_seed" not in values and len(notes) == 1


def test_what_a_copy_cannot_take_is_left_and_said():
    d = saved({"fx_src": "upload", "mystery": True}, files={"fx": "my fertility.csv"})
    d["inputs"].update(ps_years=10**6, s_tfr="high", init="oval", gone_control=3)
    del d["inputs"]["g_out"]
    d["nudges"]["mx"] = [[99] * inputs.N5] * 2
    values, nudges, notes, _ = settings.parse(json.dumps(d), PAGE)
    for i in ("ps_years", "s_tfr", "init", "gone_control", "g_out"):
        assert i not in values
    assert "mx" not in nudges and set(nudges) == {"fx", "nu", "nu_in"}
    text = " ".join(notes)
    assert "“mx”" not in text
    for said in ("gone_control", "Years recorded", "Total fertility rate", "Initial age structure",
                 # the nudges by their page's name, not their key (the UI audit, X-20)
                 "Peak out-migration rate", "▲▼ changes on Mortality", "my fertility.csv",
                 "choose it again on "
                 "Fertility", "loaded hidden"):
        assert said in text, said


@pytest.mark.parametrize("text", ["", "not json", "[1, 2]", '{"format": "other"}',
                                  json.dumps({"format": settings.FORMAT, "format_version": 99})])
def test_another_file_is_refused(text):
    with pytest.raises(settings.NotSettings):
        settings.parse(text, PAGE)


def test_save_and_load_in_the_app(tmp_path):
    """The Save button writes the page's settings and ▲▼ changes; loading a file sets the ▲▼
    changes and reports (the inputs go to the browser, which a test server has not)."""
    with test_server(App.app, client_data={"output_hidden": True}, timeout_secs=600) as ts:
        ts.set_inputs(**_browser_start())
        ts.set_inputs(s_tfr=6.0, sc_a_start=0.0, mx_sex="both")
        ts.set_inputs(mx_up_3=1)
        d = json.loads(_download(ts, "settings_save"))
        assert d["inputs"]["s_tfr"] == 6.0 and d["inputs"]["sc_a_start"] == 0.0
        assert d["nudges"]["mx"][0][3] == 1 and d["nudges"]["mx"][1][3] == 1
        d["nudges"]["mx"][0][3] = 5
        path = tmp_path / "s.json"
        path.write_text(json.dumps(d), encoding="utf-8")
        ts.set_inputs(**{".clientdata_output_settings_note_hidden": False})
        ts.set_inputs(settings_file=[{"name": "s.json", "datapath": str(path)}])
        assert "Loaded" in _html(ts.get_output("settings_note"))
        assert json.loads(_download(ts, "settings_save"))["nudges"]["mx"][0][3] == 5
        path.write_text("nothing", encoding="utf-8")
        ts.set_inputs(settings_file=[{"name": "t.json", "datapath": str(path)}])
        assert "Nothing loaded" in _html(ts.get_output("settings_note"))
        assert ts.is_ok, ts.error


# ----------------------------------------------------------------------------- Excel and CSV
# (Sam, 2026-12-10: "let's have the all settings download be available in excel, csv, and
# json; load settings accept any of those as well")

def full():
    """Settings with a value of every kind changed from the start: a float, a choice that is
    a number's text, a range, a text that is JSON's, a date, an empty text, ▲▼ changes in
    every row, and a file's name."""
    k = {"mx": np.arange(2 * inputs.N5).reshape(2, -1) % 5 - 2,
         "fx": np.where(np.isin(np.arange(inputs.N5), inputs.FERT_NUDGE),
                        np.arange(inputs.N5), 0),
         "nu": -np.ones((2, inputs.N5), int), "nu_in": np.ones((2, inputs.N5), int)}
    return saved({"s_tfr": 5.5, "width": "1", "ob_found": (60, 80), "k_tfr": "[[2030, 5.5]]",
                  "ps_start": "2010-07-01", "code": "", "auto": False, "sc_a_start": 0.0},
                 k, files={"fx": "my fertility.csv"})


def _bytes(out):
    return out if isinstance(out, bytes) else out.encode("utf-8")


@pytest.mark.parametrize("fmt", settings.FORMATS)
def test_each_format_gives_back_what_the_json_holds(fmt):
    """collect -> write -> read gives the dict the JSON gives, value for value and type for
    type (a whole number stays an int, 0.0 a float, "1" text), for every input of the app."""
    d = full()
    want = json.loads(settings.dumps(d))
    got = settings.loads(_bytes(settings.to_file(d, fmt, PAGE)), PAGE)
    assert got == want
    assert json.dumps(got) == json.dumps(want)          # the types too
    assert set(got["inputs"]) == set(settings.kept(PAGE))
    # and what loading makes of it
    assert settings.parse(_bytes(settings.to_file(d, fmt, PAGE)), PAGE)[2] == []


def test_the_layouts():
    d = full()
    rows = list(csv_rows(settings.to_csv(d, PAGE)))
    assert rows[:5] == [["setting", "value", "control"], ["format", settings.FORMAT, ""],
                        ["format_version", str(settings.FORMAT_VERSION), ""],
                        ["made_by", d["made_by"], ""], ["saved", d["saved"], ""]]
    by = {p: v for p, v, _ in rows[1:]}
    # the third column names each control, for the reader (Sam, 2026-12-10)
    names = {p: c for p, _, c in rows[1:]}
    assert names["inputs.s_tfr"] == "Fertility: Total fertility rate (level)"
    assert names["inputs.sm_zm1"] == "SPEHS, inputs, mortality: Level"
    assert names["nudges.mx.1.3"] == "Mortality: ▲▼ clicks, men, ages 15-19"
    assert all(names[p] for p in list(names)[4:])
    assert by["inputs.s_tfr"] == "5.5" and by["inputs.ob_found"] == "[60, 80]"
    assert by["inputs.auto"] == "false" and by["inputs.width"] == "1"
    assert by["nudges.fx.3"] == "3" and by["nudges.mx.1.0"] == str(d["nudges"]["mx"][1][0])
    assert by["files.fx"] == "my fertility.csv" and by["files.mx"] == ""
    n = 4 + len(d["inputs"]) + sum(np.size(a) for a in d["nudges"].values()) \
        + len(d["files"]) + len(d["values_files"])
    assert len(rows) == 1 + n
    book = settings.to_xlsx(d, PAGE)
    with zipfile.ZipFile(io.BytesIO(book)) as z:
        assert 'name="settings"' in z.read("xl/workbook.xml").decode()
        assert 'name="README"' in z.read("xl/workbook.xml").decode()
    sheet = exporters.read_xlsx(book, "settings")
    assert sheet[0] == ["setting", "value", "control"] and len(sheet) == 1 + n
    cells = {r[0]: (r[1] if len(r) > 1 else None) for r in sheet[1:]}
    assert cells["inputs.s_tfr"] == 5.5 and cells["format_version"] == 2
    assert cells["inputs.auto"] is False and cells["inputs.ob_found"] == "[60, 80]"
    assert cells["files.mx"] is None and cells["inputs.code"] == ""      # an empty cell
    readme = [r[0] for r in exporters.read_xlsx(book, "README")]
    assert readme[0] == "About this file" and "Load settings" in readme[2]


def csv_rows(text):
    return csv.reader(io.StringIO(text))


def test_the_file_name_follows_the_format():
    assert [settings.filename(f) for f in settings.FORMATS] == [
        "popsims_settings.json", "popsims_settings.xlsx", "popsims_settings.csv"]
    assert list(settings.FORMATS) == ["json", "xlsx", "csv"]   # JSON first: the default
    assert PAGE.inputs["settings_fmt"].value == "json"


def _resaved(rows, readme_first=True):
    """The workbook Excel writes when it saves one again: every text a shared string (one of
    them in rich-text runs, with a phonetic run), numbers as numbers (60, not 60.0), true and
    false as booleans, empty cells left out and one cell without its reference; the settings
    in sheet2.xml after a README, named by an absolute target."""
    strings, at = [], {}

    def s(text):
        if text not in at:
            at[text] = len(strings)
            strings.append(text)
        return at[text]

    def cell(ref, v):
        if v is None:
            return ""
        if isinstance(v, bool):
            return f'<c r="{ref}" t="b"><v>{int(v)}</v></c>'
        if isinstance(v, (int, float)):
            v = int(v) if float(v).is_integer() else v
            return f'<c r="{ref}" s="0"><v>{v}</v></c>'
        return f'<c r="{ref}" t="s"><v>{s(v)}</v></c>'

    def row(i, r):
        a = cell(f"A{i}", r[0])
        if i == 3:                       # a cell may be written without its reference
            a = a.replace(' r="A3"', "")
        return f'<row r="{i}" spans="1:2">{a}{cell(f"B{i}", r[1]) if len(r) > 1 else ""}</row>'

    body = "".join(row(i, r) for i, r in enumerate(rows, start=1))
    ns = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
    rel = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    sst = "".join(
        f'<si><r><t>{escape(t[:3])}</t></r><r><rPr><b/></rPr><t>{escape(t[3:])}</t></r>'
        '<rPh sb="0" eb="1"><t>x</t></rPh></si>' if t == "inputs.s_tfr"
        else f'<si><t xml:space="preserve">{escape(t)}</t></si>' for t in strings)
    sheets = ['<sheet name="README" sheetId="1" r:id="rId1"/>',
              '<sheet name="Settings" sheetId="2" r:id="rId2"/>']
    files = {
        "[Content_Types].xml": "<Types/>",
        "_rels/.rels": f'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/'
                       f'relationships"><Relationship Id="rId1" Type="{rel}/officeDocument" '
                       'Target="xl/workbook.xml"/></Relationships>',
        "xl/workbook.xml": f'<workbook {ns} xmlns:r="{rel}"><workbookPr/><sheets>'
                           + "".join(sheets if readme_first else sheets[::-1])
                           + "</sheets></workbook>",
        "xl/_rels/workbook.xml.rels":
            f'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/'
            f'relationships"><Relationship Id="rId1" Type="{rel}/worksheet" '
            'Target="worksheets/sheet1.xml"/><Relationship Id="rId2" '
            f'Type="{rel}/worksheet" Target="/xl/worksheets/sheet2.xml"/>'
            f'<Relationship Id="rId3" Type="{rel}/sharedStrings" Target="sharedStrings.xml"/>'
            "</Relationships>",
        "xl/worksheets/sheet1.xml": f'<worksheet {ns}><sheetData><row r="1">'
                                    '<c r="A1" t="s"><v>0</v></c></row></sheetData></worksheet>',
        "xl/worksheets/sheet2.xml": f"<worksheet {ns}><dimension ref=\"A1:B9\"/><sheetData>"
                                    f"{body}</sheetData></worksheet>",
    }
    files["xl/sharedStrings.xml"] = (f'<sst {ns} count="{len(strings)}">{sst}</sst>')
    return exporters.to_zip(files)


def test_a_workbook_saved_again_in_excel_loads():
    """Opened in Excel, changed by hand (a number, a ▲▼ change, a date typed again, which Excel
    keeps as a number of days), and saved: it loads, with the changes."""
    d = full()
    _, rows = settings.table(d, PAGE)
    rows = [list(settings.HEADER)] + [list(r) for r in rows]
    edits = {"inputs.s_tfr": 6.2, "nudges.fx.3": 4.0, "inputs.years": 60,
             "inputs.ps_start": (datetime.date(2012, 3, 4) - datetime.date(1899, 12, 30)).days,
             "inputs.width": 1}                # a choice's text typed as a number
    rows = [[p, edits.get(p, v), c] for p, v, c in rows]
    for readme_first in (True, False):
        values, nudges, notes, made = settings.parse(_resaved(rows, readme_first), PAGE)
        assert notes == [] and made["made_by"] == d["made_by"]
        assert values["s_tfr"] == 6.2 and values["years"] == 60
        assert isinstance(values["years"], int) and nudges["fx"][3] == 4
        assert values["ps_start"] == "2012-03-04" and values["width"] == "1"
        assert values["ob_found"] == (60, 80) and values["k_tfr"] == "[[2030, 5.5]]"
        assert values["auto"] is False and values["code"] == ""
        assert np.array_equal(nudges["mx"], d["nudges"]["mx"])
    # unchanged, it is the JSON's dict
    _, rows = settings.table(d, PAGE)
    assert settings.loads(_resaved([list(settings.HEADER)] + rows), PAGE) \
        == json.loads(settings.dumps(d))


def test_a_workbook_saved_again_by_another_program_loads():
    """openpyxl, another program's code, opens the workbook, changes a value, moves the README
    first and saves it, in its own XML (the sheets named by absolute paths). (Checked by hand
    on 2026-12-10 with LibreOffice 26.8 too, which writes shared strings: its workbook, and its
    CSV with ";" between cells, give the JSON's dict with no notes, 0.0 coming back as 0.)"""
    openpyxl = pytest.importorskip("openpyxl")
    d = full()
    wb = openpyxl.load_workbook(io.BytesIO(settings.to_xlsx(d, PAGE)))
    wb.move_sheet("README", offset=-1)
    next(r for r in wb["settings"].iter_rows() if r[0].value == "inputs.s_tfr")[1].value = 6.2
    buf = io.BytesIO()
    wb.save(buf)
    with zipfile.ZipFile(io.BytesIO(buf.getvalue())) as z:
        assert 'Target="/xl/worksheets/' in z.read("xl/_rels/workbook.xml.rels").decode()
    want = json.loads(settings.dumps(d))
    want["inputs"]["s_tfr"] = 6.2
    assert settings.loads(buf.getvalue(), PAGE) == want


def test_a_csv_changed_by_hand_loads():
    d = full()
    text = settings.to_csv(d, PAGE)
    lines = text.splitlines()

    def edit(path, value, sep=","):
        return [f"{path}{sep}{value}" if ln.split(",")[0] == path else ln for ln in lines]

    lines = edit("inputs.s_tfr", "6.2")
    lines = edit("nudges.fx.3", "4")
    lines = edit("inputs.ob_found", '"60, 85"')            # without the brackets
    lines = edit("inputs.auto", "TRUE")                     # as Excel writes it
    lines = [ln for ln in lines if not ln.startswith("inputs.g_out,")]
    values, nudges, notes, _ = settings.parse("\r\n".join(lines), PAGE)
    assert values["s_tfr"] == 6.2 and nudges["fx"][3] == 4 and values["ob_found"] == (60, 85)
    assert values["auto"] is True and "g_out" not in values
    assert notes == ["Not in the file, so left as they were: Peak out-migration rate (per "
                     "1,000 per year)."]
    # saved again by a spreadsheet: a mark first, ";" between cells and a decimal comma, a
    # date in its own spelling (refused, and said), a nudge as 4.0
    buf = io.StringIO()
    csv.writer(buf, delimiter=";").writerows(csv_rows(text))
    semi = buf.getvalue().splitlines()
    semi = [("inputs.s_tfr;6,2" if ln.startswith("inputs.s_tfr;") else
             "inputs.ps_start;7/1/2010" if ln.startswith("inputs.ps_start;") else
             "nudges.fx.3;4.0" if ln.startswith("nudges.fx.3;") else ln) for ln in semi]
    data = b"\xef\xbb\xbf" + "\r\n".join(semi).encode("utf-8")
    values, nudges, notes, _ = settings.parse(data, PAGE)
    assert values["s_tfr"] == 6.2 and nudges["fx"][3] == 4 and "ps_start" not in values
    assert len(notes) == 1 and "'7/1/2010' is not a value" in notes[0]


@pytest.mark.parametrize("data", [
    b"{not json", b'{"format": "popsims-settings", ',                       # JSON
    b"", b"a,b\nc,d\n", b"setting,value\nformat,other\n", b"\x00\x01\x02garbage",   # CSV
    b"PK\x03\x04 a broken zip",                                             # Excel
    exporters.to_zip({"a.txt": "not a workbook"}),
    exporters.to_xlsx({"other": (["setting", "value"], [["format", settings.FORMAT]])}),
    exporters.to_xlsx({"settings": (["a", "b"], [[1, 2]])}),
    exporters.to_xlsx({"settings": (["setting", "value"], [["format_version", 99],
                                                          ["format", settings.FORMAT]])})])
def test_garbage_is_refused_in_every_format(data):
    """With the words bad JSON gets: "this is not a settings file …", which the page shows
    after "Nothing loaded:"."""
    with pytest.raises(settings.NotSettings) as e:
        settings.parse(data, PAGE)
    assert str(e.value).startswith(("this is not a settings file",
                                    "this settings file was saved by a later version"))


HUGE = [
    ("ps_years", "1" + "0" * 400), ("s_tfr", "-1" + "0" * 400),      # too large for a float
    ("ps_years", "9" * 5000),                         # Python refuses to read or write it
    ("s_tfr", "1e999"), ("k_tfr", '"[[' + "9" * 5000 + ', 1]]"'), ("ob_found", "[[1], [2]]"),
    ("ob_found", "[1" + "0" * 400 + ", 2]"), ("sc_seed", "9" * 4000)]


@pytest.mark.parametrize("name, text", HUGE)
def test_a_settings_file_with_a_huge_number_does_not_end_the_session(tmp_path, name, text):
    """It did (OverflowError, or Python's refusal to read a number of over 4,300 digits: the
    audit of 1.3.0, 2026-12-23): the value is left out and said, or the file refused."""
    d = json.dumps(saved({name: "@@"})).replace('"@@"', text)
    table = "\n".join(("setting,value", f"format,{settings.FORMAT}", "format_version,2",
                       f'inputs.{name},"{text.replace(chr(34), "")}"',
                       "nudges.mx.0." + "1" * 5000 + ",1", ""))
    for data in (d, table):
        try:
            values, _, notes, _ = settings.parse(data, PAGE)
            # none repeats the value or the name whole (one lists every setting left out)
            assert not any("9" * 300 in n or "0" * 300 in n or "1" * 300 in n for n in notes)
        except settings.NotSettings:
            pass
    path = tmp_path / "s.json"
    path.write_text(d, encoding="utf-8")
    with test_server(App.app, client_data={"output_hidden": True}, timeout_secs=600) as ts:
        ts.set_inputs(**_browser_start())
        ts.set_inputs(**{".clientdata_output_settings_note_hidden": False})
        ts.set_inputs(settings_file=[{"name": "s.json", "datapath": str(path)}])
        assert "oaded" in _html(ts.get_output("settings_note"))
        assert ts.is_ok, ts.error


@pytest.mark.parametrize("data", ["[" * 200_000, '{"format": ' + "[" * 200_000])
def test_a_deeply_nested_file_is_refused(data):
    with pytest.raises(settings.NotSettings):
        settings.parse(data, PAGE)


def test_clicks_no_button_makes_are_refused():
    """Fertility has ▲▼ buttons at ages 10 to 54 only; the smallest integer's size is not a
    number of clicks."""
    d = saved({})
    for key, a in (("fx", [3] + [0] * (inputs.N5 - 1)), ("fx", [0] * (inputs.N5 - 1) + [3]),
                   ("fx", [-2**63] * inputs.N5)):
        d["nudges"][key] = a
        _, nudges, notes, _ = settings.parse(json.dumps(d), PAGE)
        assert key not in nudges and any("▲▼" in n for n in notes)


def test_save_and_load_each_format_in_the_app(tmp_path):
    """The format chosen gives the file's name and its form; each loads in the app."""
    from test_downloads import download
    bad = tmp_path / "bad.csv"
    bad.write_bytes(b"\x00")
    with test_server(App.app, client_data={"output_hidden": True}, timeout_secs=600) as ts:
        ts.set_inputs(**_browser_start())
        ts.set_inputs(s_tfr=6.0, **{".clientdata_output_settings_note_hidden": False})
        for fmt in settings.FORMATS:
            ts.set_inputs(settings_fmt=fmt)
            name, data = download(ts, "settings_save")
            assert name == f"popsims_settings.{fmt}"
            assert data.startswith(b"PK") == (fmt == "xlsx")
            assert settings.loads(data, PAGE)["inputs"]["s_tfr"] == 6.0
            path = tmp_path / f"s.{fmt}"
            path.write_bytes(data)
            ts.set_inputs(settings_file=[{"name": "bad.csv", "datapath": str(bad)}])
            assert "Nothing loaded: this is not a settings file" in _html(
                ts.get_output("settings_note"))
            # the name says nothing: the form is read from what the file holds
            ts.set_inputs(settings_file=[{"name": "s.txt", "datapath": str(path)}])
            assert "Loaded" in _html(ts.get_output("settings_note")), fmt
        assert ts.is_ok, ts.error


def _download(ts, name):
    from test_download_records import download
    blob = download(ts, name)
    return blob[1] if isinstance(blob, tuple) else blob
