"""Save the app's settings to a file, and load them from one (Sam, 2026-12-08).

A settings file is every input of the two sections (Projection & forecast, SPEHS) as the page
has it, with the schedule pages' ▲▼ changes: one file, JSON, Excel or CSV (Sam, 2026-12-10;
JSON only until then). Loading one, in any of the three, sets the page to it. The inputs are the
page's own (`page_inputs.read`), so a new control is saved and loaded with no change here, and
a value is put back only if the control can hold it (its range and step, its choices).

Excel and CSV hold what the JSON holds as a table of three columns, setting, value and control, one row
per leaf: `format`, `format_version`, `made_by`, `saved`, then `inputs.<id>`, `nudges.<key>.<age
group>` (`nudges.<key>.<sex>.<age group>` where a page has a row for each sex), `files.<prefix>`
and `values_files.<prefix>`. A value that is not a number, text or true/false (a range) is its
JSON text. Reading one turns it back into the same dict (`loads`, which tells the three apart by
their content), so every format passes the same checks (`parse`).

Not in a file, and why:

- **an uploaded schedule file** (the browser cannot be given a file): the file's name is kept,
  and loading says which page needs its file chosen again; until then that page's sliders make
  the schedule, as they do whenever "My own file" has no file;
- **an uploaded values file** (a page that changes over the projection by "Values for each
  step, from a file": paths.py): the same; until it is chosen again the page's values stay
  the start's;
- **"Reveal"**: a mystery population loads hidden;
- **the choices the server draws after a run** (the run observed, a year, a period, a window):
  they belong to results, which a settings file does not hold;
- **results**: loading runs nothing but what runs by itself (the projection, and the forecast
  while "Re-run when inputs change" is on). SPEHS and Scenarios wait for their Run buttons.

The app's page that saves and loads is settings.py; the API reads and writes the same files
(api.py). Tested in tests/test_settings.py."""

import csv
import datetime
import io
import json
import re

import numpy as np
from popsims import exporters
from popsims import inputs as schedule_inputs
from popsims import page_inputs, paths, provenance, spehs_schedules
from popsims.base import LABELS5, PF, PS

# Version 2 (2026-12-09): inputs may change over the projection (paths.py), and SPEHS has its
# own mortality and migration (spehs_inputs.py). A version-1 file was saved when inputs could not
# change and SPEHS took its rates from Projection & forecast, so loading one sets the three
# schedule pages to "Stays the same" and SPEHS's page to that section's sliders: left as they
# were, an old file would not give its old results.
FORMAT, FORMAT_VERSION = "popsims-settings", 2
#: the controls new in version 2, which a version-1 file is not expected to hold
NEW_IN_2 = {f"{p}_{k}" for p in paths.SERIES for k in ("time", "form", "span")} \
    | {f(i) for cols in paths.SERIES.values() for i, _ in cols
       for f in (paths.end_id, paths.knots_id)} \
    | set(spehs_schedules.FROM_PF)
#: the file's forms (Sam, 2026-12-10), the first the default: the extension, and the choice's
#: words on the page
FORMATS = {"json": "JSON", "xlsx": "Excel (.xlsx)", "csv": "CSV"}
BASE = "popsims_settings"
#: Excel's and CSV's table: its columns (the third, the control's name, is for the reader:
#: loading ignores it), and the workbook's sheet that holds it
HEADER, SHEET = ("setting", "value", "control"), "settings"
# inputs a file does not hold: kinds with nothing to keep, and ids (see the module's text;
# "settings_fmt", the form of the file, is this page's and not a setting of the two sections:
# held, every file saved before it was would load with a note that it is missing)
NOT_KINDS = ("file", "action")
NOT_IDS = ("reveal", "settings_fmt")
# the ▲▼ changes: (key, rows (None: one row), the most clicks either way), each N5 five-year
# groups. The buttons stop at 40 clicks either way (srv_core.CLICKS).
NUDGES = (("mx", 2, 40), ("fx", None, 40), ("nu", 2, 40), ("nu_in", 2, 40))
# the schedules with a file of their own: prefix -> where it is chosen
FILES = {"fx": "Fertility", "mx": "Mortality", "nu": "Migration",
         "sm": f"{spehs_schedules.WHERE} (its mortality)",
         "sn": f"{spehs_schedules.WHERE} (its migration)"}


#: the ▲▼ changes by name, for the notes
NUDGE_NAMES = {"mx": "Mortality", "fx": "Fertility", "nu": "Migration (out)",
               "nu_in": "Migration (in)"}


def _name(i, page):
    """A control's name in a note: the app's label, else the Guide's, with its page when the
    Guide's alone would not say which (until 2026-12-09 the notes showed ids such as
    "mx_sex": the UI audit, X-20)."""
    if page.inputs[i].label:
        return page.inputs[i].label
    name = page.names.get(i, i)
    where = FILES.get(i.split("_")[0])
    return f"{where}: {name}" if where else name


#: One run's and Scenarios' choices of what to take from SPEHS's inputs page, until 2026-12-09:
#: now the page decides for both (spehs_inputs.py). A file that has them sets the page from them.
RETIRED = ("ps_mort", "ps_mig", "sc_mig")


def _from_retired(retired, values):
    """Set the page's sources from a file's One run and Scenarios choices (`retired`, with their
    defaults when missing: "gwembe", on, on): One run's mortality ("tab" took the page's, then
    the model's or a file's; "gwembe" the table), and its migration (off: none). Returns the
    notes to show."""
    notes = []
    if retired.get("ps_mort", "gwembe") == "gwembe":
        values["sm_src"] = "gwembe"
    elif values.get("sm_src") not in ("model", "upload"):
        values["sm_src"] = "model"
    mig = retired.get("ps_mig", True)
    if not mig:
        values["sn_src"] = "none"
    elif values.get("sn_src") not in ("model", "upload"):
        values["sn_src"] = "model"
    if retired:
        notes.append("This file was saved when One run and Scenarios each chose their background "
                     f"mortality and migration: {spehs_schedules.WHERE} is set to One run's "
                     "choices, which both now use.")
    if bool(retired.get("sc_mig", True)) != bool(mig):
        notes.append("Scenarios had migration " + ("off" if mig else "on") + " and One run "
                     + ("on" if mig else "off") + ": both now have One run's.")
    return notes


def kept(page):
    """The ids of the inputs a settings file holds, in the page's order."""
    return [i for i, inp in page.inputs.items()
            if inp.kind not in NOT_KINDS and i not in NOT_IDS]


def _plain(v):
    """A value as JSON holds it."""
    if isinstance(v, (datetime.date, datetime.datetime)):
        return v.isoformat()[:10]
    if isinstance(v, (tuple, list)):
        return [_plain(x) for x in v]
    if isinstance(v, np.generic):
        return v.item()
    return v


def collect(page, value, nudges, files, when=None, values_files=None):
    """The settings as a dict. `value(id)`: the input's value now (None if the browser has not
    sent one: left out); `nudges`: {key: array of clicks}; `files`: {prefix: the uploaded
    schedule file's name, or None}; `values_files`: the same for the values files."""
    values = {}
    for i in kept(page):
        v = value(i)
        if v is not None:
            values[i] = _plain(v)
    return {"format": FORMAT, "format_version": FORMAT_VERSION,
            "made_by": f"{provenance.APP} {provenance.VERSION}",
            "saved": provenance.stamp(when or provenance.now()),
            "inputs": values,
            "nudges": {k: np.asarray(nudges[k], dtype=int).tolist() for k, *_ in NUDGES},
            "files": {p: files.get(p) for p in FILES},
            "values_files": {p: (values_files or {}).get(p) for p in paths.SERIES}}


def dumps(settings):
    return json.dumps(settings, indent=1, ensure_ascii=False) + "\n"


# ----------------------------------------------------------------------------- Excel and CSV

def _cell(v):
    """A value as one cell holds it: a number, text, true or false, or nothing (None);
    anything else (a range, a list) as its JSON text."""
    if v is None or isinstance(v, (bool, int, float, str)):
        return v
    return json.dumps(v, ensure_ascii=False)


#: where a control is, by the start of its id (the first that fits), for the third column
PLACES = (("fx_", "Fertility"), ("mx_", "Mortality"), ("nu_", "Migration"), ("g_", "Migration"),
          (r"[sek]_(tfr|zf)", "Fertility"), (r"[sek]_zm", "Mortality"),
          (r"[ek]_(out|in)$", "Migration"), ("ob_", "Observation"),
          (r"s[fpr]_|logy|rep_show|pyr_scale|show_stable", "Results"),
          ("ps_", f"{PS}, One run"), ("sc_a_", f"{PS}, scenario A"),
          ("sc_b_", f"{PS}, scenario B"), ("sc_", f"{PS}, Scenarios"),
          ("sm_", f"{PS}, inputs, mortality"), ("sn_", f"{PS}, inputs, migration"),
          ("", PF))


def control(path, page):
    """What the setting `path` is, for a reader: where its control is and the control's name
    ("Mortality: Level"); nothing for the rows about the file itself."""
    head, _, rest = path.partition(".")
    if head == "inputs" and rest in page.inputs:
        where = next(w for p, w in PLACES if re.match(p, rest))
        return f"{where}: {page.inputs[rest].label or page.names.get(rest, rest)}"
    if head == "nudges":
        key, *ix = rest.split(".")
        sex = ["women", "men"][int(ix[0])] + ", " if len(ix) == 2 else ""
        return f"{NUDGE_NAMES[key]}: ▲▼ clicks, {sex}ages {LABELS5[int(ix[-1])]}"
    if head == "files":
        return f"{FILES[rest]}: the name of your own file"
    if head == "values_files":
        return f"{FILES[rest]}: the name of your file of values for each step"
    return None


def table(settings, page):
    """The settings as a table of three columns, setting, value and control, one row per leaf: the
    ▲▼ changes one row per age group (`nudges.fx.3`; `nudges.mx.1.3`, men's, where a page has
    a row for each sex), every other part one row per key (`inputs.s_tfr`, `files.fx`)."""
    rows = []
    for k, v in settings.items():
        if k == "nudges" and isinstance(v, dict):
            for key, a in v.items():
                rows += [[f"nudges.{key}." + ".".join(map(str, ix)), int(x)]
                         for ix, x in np.ndenumerate(np.asarray(a, dtype=int))]
        elif isinstance(v, dict):
            rows += [[f"{k}.{i}", _cell(x)] for i, x in v.items()]
        else:
            rows.append([k, _cell(v)])
    return list(HEADER), [[*r, control(r[0], page)] for r in rows]


def _text(v):
    """A cell's value as CSV writes it: true and false as JSON writes them, a number in full."""
    if v is None:
        return ""
    if isinstance(v, bool):
        return "true" if v else "false"
    return repr(v) if isinstance(v, float) else str(v)


def to_csv(settings, page):
    cols, rows = table(settings, page)
    return exporters.to_csv((cols, [[p, _text(v), c] for p, v, c in rows]))


def _readme(settings):
    """The workbook's README sheet: what the file is, and how its rows are named."""
    ages = schedule_inputs.N5 - 1
    return ["About this file"], [[line] for line in (
        f"A settings file of {settings.get('made_by')}, saved {settings.get('saved')}: every "
        "setting of Projection & forecast and SPEHS, with the ▲▼ changes.",
        "Load it with Load settings on the app's Save & load page. Only the sheet "
        f"“{SHEET}” is read.",
        "Each row of that sheet is one setting: its name, its value, and the control's name in the "
        "app (loading does not read that column). inputs.… is a control of the app. "
        f"nudges.… is the ▲▼ clicks on a schedule page, by age group from 0 (ages 0–4) to {ages} "
        "(100+): fx Fertility, mx Mortality, nu Migration (out), nu_in Migration (in); "
        "Mortality and Migration have a row for women (0) and one for men (1) before the age "
        "group, as in nudges.mx.1.3 (men, ages 15–19). files.… and values_files.… are the "
        "names of files of your own, which a settings file does not hold.",
        "A range is written [low, high]. A value may be changed here before loading: one the "
        "app cannot take is left as it was, and loading says so.",
        "The same settings can be saved as JSON or CSV, and loaded from any of the three.")]


def to_xlsx(settings, page, when=None):
    """The settings as an Excel workbook: the sheet "settings" (`table`), and a README.
    `when` (a datetime) stamps the zip's parts (exporters.to_xlsx)."""
    return exporters.to_xlsx({SHEET: table(settings, page), "README": _readme(settings)}, when)


def to_file(settings, fmt, page, when=None):
    """The file in the form `fmt` (a key of FORMATS): text (JSON, CSV) or bytes (Excel)."""
    if fmt == "xlsx":
        return to_xlsx(settings, page, when)
    return to_csv(settings, page) if fmt == "csv" else dumps(settings)


def filename(fmt):
    return f"{BASE}.{fmt if fmt in FORMATS else next(iter(FORMATS))}"


class NotSettings(ValueError):
    """The file is not a settings file of this app."""


_NEITHER = "this is not a settings file (it is not JSON, CSV or an Excel workbook)"
_NUMBER = re.compile(r"[+-]?(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?")
_BOOLS = {"true": True, "false": False, "yes": True, "no": False}


def _number(s, comma=False):
    """The number text `s` writes (an int if it has no point or exponent), or None. `comma`: a
    decimal comma is taken too (a CSV saved with ";" between its cells, where 5,5 is 5.5)."""
    t = s.strip()
    if comma and re.fullmatch(r"[+-]?\d+,\d+", t):
        t = t.replace(",", ".")
    if not _NUMBER.fullmatch(t):
        return None
    if not re.fullmatch(r"[+-]?\d+", t):
        return float(t)
    return int(t) if len(t) <= 300 else None       # Python refuses the text of a huge number


def _as_text(v):
    """A number typed in a spreadsheet cell, as the text of a choice ("5", "0.5")."""
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return repr(v) if isinstance(v, float) else str(v)


def _date(v):
    """A date as the page writes it (2025-01-01), from a spreadsheet's: a date with a time
    after it, or a date Excel keeps as a number (days since 1899-12-30, in the 1900 system that
    Excel and LibreOffice use). Other text is kept, and the checks refuse it."""
    if isinstance(v, (int, float)) and not isinstance(v, bool) and 1 <= v < 2958466:
        return (datetime.date(1899, 12, 30) + datetime.timedelta(days=int(v))).isoformat()
    if isinstance(v, str):
        m = re.fullmatch(r"\s*(\d{4}-\d{2}-\d{2})([T ]\d{2}:\d{2}(:\d{2}(\.\d*)?)?)?\s*", v)
        return m.group(1) if m else v
    return _as_text(v)


def _kind(path, page):
    """What a row's value is: an input's kind; "int" (format_version, a ▲▼ change), "name" (a
    file's name, or nothing), "text"; "any" for a name this copy does not know."""
    head, _, rest = path.partition(".")
    if head == "inputs" and rest:
        inp = page.inputs.get(rest)
        return "any" if inp is None else inp.kind
    if path == "format_version" or head == "nudges":
        return "int"
    if head in ("files", "values_files"):
        return "name"
    return "text" if path in ("format", "made_by", "saved") else "any"


class _Empty(Exception):
    """An empty cell where a value is needed: the setting is left out, as if not in the file."""


def _value(kind, v, comma=False):
    """A cell's value (text from a CSV; text, a number, True or False, or None from Excel) as
    a setting of `kind` holds it. What cannot be read as that kind is kept as it is, for the
    checks to refuse with a note."""
    if kind in ("text", "select", "radio"):
        return "" if v is None else v if isinstance(v, str) else _as_text(v)
    if kind == "date":
        return "" if v is None else _date(v)
    if kind == "name":
        return None if v in (None, "") else v if isinstance(v, str) else _as_text(v)
    if v is None or v == "":
        raise _Empty
    if kind in ("int", "slider", "numeric"):
        x = _number(v, comma) if isinstance(v, str) else v
        if x is None:
            return v
        # a whole number Excel or a person wrote as 3.0, where only whole numbers will do
        return int(x) if kind == "int" and isinstance(x, float) and x.is_integer() else x
    if kind == "checkbox":
        if isinstance(v, str):
            return _BOOLS.get(v.strip().lower(), v)
        return bool(v) if not isinstance(v, bool) and v in (0, 1) else v
    if kind in ("range", "checkbox_group"):
        if not isinstance(v, str):
            return v
        s = v.strip()
        try:
            return json.loads(s if s.startswith("[") else f"[{s}]")   # "60, 80" too
        except ValueError:
            return v
    # a name this copy does not know: what its text says
    if not isinstance(v, str):
        return v
    s = v.strip()
    if s.lower() in ("true", "false"):
        return s.lower() == "true"
    if (x := _number(s)) is not None:
        return x
    if s[:1] in ("[", "{"):
        try:
            return json.loads(s)
        except ValueError:
            pass
    return v


def _put(d, path, v):
    """Set `path` (setting's name: keys joined by ".") in the nested dict `d`. An input's id is
    one key, whatever it holds."""
    head, _, rest = path.partition(".")
    keys = [head, rest] if head == "inputs" and rest else path.split(".")
    for k in keys[:-1]:
        if not isinstance(d.get(k), dict):
            d[k] = {}
        d = d[k]
    d[keys[-1]] = v


def _lists(x, most=10_000):
    """`x` with every dict whose keys are all whole numbers (a ▲▼ row's age groups) made a
    list, a missing one None (which the checks refuse)."""
    if not isinstance(x, dict):
        return x
    x = {k: _lists(v) for k, v in x.items()}
    if x and all(k.isascii() and k.isdigit() and len(k) < 10 for k in x):
        at = {int(k): v for k, v in x.items()}
        if max(at) < most:
            return [at.get(i) for i in range(max(at) + 1)]
    return x


def _from_rows(rows, page, comma=False):
    """The settings dict from a table's rows (setting, value; more columns are ignored)."""
    rows = [r for r in rows if r and r[0] is not None and str(r[0]).strip()]
    if rows and str(rows[0][0]).strip().lower() == HEADER[0]:
        rows = rows[1:]
    if not rows:
        raise NotSettings(_NEITHER)
    d = {}
    for r in rows:
        path = str(r[0]).strip()
        try:
            _put(d, path, _value(_kind(path, page), r[1] if len(r) > 1 else None, comma))
        except _Empty:
            continue
    return _lists(d)


def _csv_rows(text):
    """A CSV's rows, and whether its numbers may have a decimal comma. The separator is the
    header's (Excel writes ";" where a comma is the decimal point, and a tab in a .txt)."""
    first = next((line for line in text.splitlines() if line.strip()), "")
    m = re.match(r'\s*"?setting"?\s*([,;\t])', first, re.IGNORECASE)
    sep = m.group(1) if m else ","
    try:
        rows = list(csv.reader(io.StringIO(text), delimiter=sep))
    except csv.Error as e:
        raise NotSettings(_NEITHER) from e
    return [[c if c != "" else None for c in r] for r in rows], sep == ";"


def _decode(data):
    """A text file's text: UTF-8 (with or without Excel's mark), UTF-16 with its mark, else
    Windows' own (cp1252, which Excel writes for "CSV" that is not "CSV UTF-8")."""
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return data.decode("utf-16", errors="replace")
    if b"\x00" in data:
        raise NotSettings(_NEITHER)
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")


def loads(data, page):
    """The settings as a dict, from a file in any of the three forms (`data`: its bytes, or its
    text), told apart by what the file holds and not by its name: a zip is an Excel workbook,
    text that starts with { or [ is JSON, other text is CSV. Excel's and CSV's values are read
    as each setting holds them (an input's by its kind on `page`), so a file saved by this app
    gives the dict it was written from. Raises NotSettings if the file cannot be read as any of
    the three."""
    if isinstance(data, (bytes, bytearray)):
        data = bytes(data)
        if data[:4] == b"PK\x03\x04":
            try:
                rows = exporters.read_xlsx(data, SHEET)
            except KeyError as e:
                raise NotSettings("this is not a settings file (its workbook has no sheet "
                                  f"named “{SHEET}”)") from e
            except ValueError as e:
                raise NotSettings("this is not a settings file (it is a zip file, but not an "
                                  "Excel workbook that can be read)") from e
            return _from_rows(rows, page)
        data = _decode(data)
    text = data.lstrip(chr(0xFEFF))     # the mark Excel puts first in "CSV UTF-8"
    if text.lstrip()[:1] in ("{", "["):
        try:
            return json.loads(text)
        except (ValueError, RecursionError) as e:
            raise NotSettings("this is not a settings file (it is not valid JSON)") from e
    rows, comma = _csv_rows(text)
    return _from_rows(rows, page, comma)


def _short(v, most=60):
    """A value as a note shows it."""
    s = repr(v)
    return s if len(s) <= most else s[:most] + "…"


def parse(data, page, valid=page_inputs.valid):
    """Read a settings file against the page's inputs. `data`: the file's bytes, or its text,
    in any of the three forms (`loads`). Returns (values, nudges, notes, made): `values`
    {id: value} to set, each one the control can hold; `nudges` {key: array} for the keys the
    file gives well; `notes`: what was left as it is, and why, in sentences; `made`: the
    file's own "made_by" and "saved". `valid(input, value)`: whether an input can hold a value
    (the API takes a slider's values between its steps). Raises NotSettings if it is not a
    settings file."""
    d = loads(data, page)
    if not isinstance(d, dict) or d.get("format") != FORMAT:
        raise NotSettings("this is not a settings file saved by this app")
    if not isinstance(d.get("format_version"), int) or d["format_version"] > FORMAT_VERSION:
        raise NotSettings("this settings file was saved by a later version of the app: "
                          "update this copy to load it")
    values, notes = {}, []
    ids = set(kept(page))
    given = d.get("inputs") if isinstance(d.get("inputs"), dict) else {}
    retired = {i: given.pop(i) for i in RETIRED if i in given}
    for i, v in given.items():
        if i not in ids:
            notes.append(f"“{i}” is not a setting of this version of the app: left out.")
            continue
        inp = page.inputs[i]
        if inp.kind == "range" and isinstance(v, list):
            v = tuple(v)
        if inp.kind == "text" and isinstance(v, (int, float)):
            v = _as_text(v)          # a seed, a number until it could be any text (2026-12-22)
        try:
            ok = valid(inp, v)
        except (TypeError, ValueError):
            ok = False
        if ok:
            values[i] = v
        else:
            notes.append(f"{_name(i, page)}: {_short(v)} is not a value this copy of the app can "
                         "take (its range or choices differ): left as it was.")
    old = d["format_version"] < 2
    files = d.get("files") if isinstance(d.get("files"), dict) else {}
    if old:
        for prefix in paths.SERIES:
            values[f"{prefix}_time"] = "same"
        notes.append("This file was saved before inputs could change over the projection: "
                     "Fertility, Mortality and Migration are set to “Stays the same”.")
        # SPEHS then took its mortality and migration from Projection & forecast's pages: its
        # own page starts from those sliders (and their files)
        copied = {new: values[was] for new, was in spehs_schedules.FROM_PF.items() if was in values}
        values |= copied
        files = dict(files, sm=files.get("mx"), sn=files.get("nu"))
        if copied:
            notes.append("This file was saved when SPEHS took its mortality and migration from "
                         f"Projection & forecast: {spehs_schedules.WHERE} is set to that "
                         "section's Mortality and Migration sliders.")
        if values.get("mystery") and retired.get("ps_mort") == "tab":
            notes.append("One run took the mystery population's mortality, which SPEHS's own "
                         "page cannot: it has Mortality's sliders instead.")
    if old or retired:
        notes += _from_retired(retired, values)
    missing = [_name(i, page) for i in kept(page)
               if i not in given and not (old and i in NEW_IN_2)]
    if missing:
        notes.append("Not in the file, so left as they were: " + "; ".join(missing) + ".")
    nudges = {}
    saved = d.get("nudges") if isinstance(d.get("nudges"), dict) else {}
    for key, rows, most in NUDGES:
        shape = (schedule_inputs.N5,) if rows is None else (rows, schedule_inputs.N5)
        try:
            a = np.asarray(saved[key])
            if a.shape != shape or not np.issubdtype(a.dtype, np.integer) \
                    or a.min() < -most or a.max() > most:
                raise ValueError
            if key == "fx" and np.any(np.delete(a, schedule_inputs.FERT_NUDGE)):
                raise ValueError       # ages with no button
            nudges[key] = a.astype(int)
        except (KeyError, ValueError, TypeError, OverflowError):
            notes.append(f"The ▲▼ changes on {NUDGE_NAMES[key]} are missing or not valid: "
                         "left as they were.")
    if old and any(np.any(nudges.get(k, 0)) for k in ("mx", "nu", "nu_in")):
        notes.append("Its ▲▼ changes on Mortality and Migration applied to SPEHS too when it "
                     "was saved, and no longer do: a SPEHS run can differ from the one it made.")
    for prefix, name in FILES.items():
        if values.get(f"{prefix}_src") == "upload":
            was = f" (it was “{files[prefix]}”)" if files.get(prefix) else ""
            notes.append(f"{name} used a file of your own{was}, which a settings file cannot "
                         f"hold: choose it again on {name}. Until then that page's sliders "
                         "make the schedule.")
    vfiles = d.get("values_files") if isinstance(d.get("values_files"), dict) else {}
    for prefix in paths.SERIES:
        name = FILES[prefix]
        if values.get(f"{prefix}_time") == "changes" and values.get(f"{prefix}_form") == "file":
            was = f" (it was “{vfiles[prefix]}”)" if vfiles.get(prefix) else ""
            notes.append(f"{name} took its values for each step from a file{was}, which a "
                         f"settings file cannot hold: choose it again on {name}. Until then "
                         "its values stay the start's.")
    if values.get("mystery"):
        notes.append("The mystery population is loaded hidden.")
    return values, nudges, notes, {k: d.get(k) for k in ("made_by", "saved")}
