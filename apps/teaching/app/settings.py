"""Save the app's settings to a file, and load them from one (Sam, 2026-12-08).

A settings file is every input of the two sections (Projection & forecast, SPEHS) as the page
has it, with the schedule pages' ▲▼ changes: one JSON file. Loading one sets the page to it. The
inputs are the page's own (`page_inputs.read`), so a new control is saved and loaded with no
change here, and a value is put back only if the control can hold it (its range and step, its
choices).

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

The parts that do not touch Shiny (`collect`, `dumps`, `parse`) are plain functions, tested in
tests/test_settings.py."""

import datetime
import json

import numpy as np
from shiny import reactive, render, ui

import guide_parts
import guides
import inputs as schedule_inputs
import page_inputs
import paths
import provenance
import spehs_inputs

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
    | set(spehs_inputs.FROM_PF)
FILENAME = "popsims_settings.json"
# inputs a file does not hold: kinds with nothing to keep, and ids (see the module's text)
NOT_KINDS = ("file", "action")
NOT_IDS = ("reveal",)
# the ▲▼ changes: (key, rows (None: one row), the most clicks either way), each N5 five-year
# groups. Mortality's and migration's stop at 40 clicks (srv_core); fertility's have no stop
# but a rate of 0, so a file's are taken up to a number no one clicks to.
NUDGES = (("mx", 2, 40), ("fx", None, 1000), ("nu", 2, 40), ("nu_in", 2, 40))
# the schedules with a file of their own: prefix -> where it is chosen
FILES = {"fx": "Fertility", "mx": "Mortality", "nu": "Migration",
         "sm": f"{spehs_inputs.WHERE} (its mortality)",
         "sn": f"{spehs_inputs.WHERE} (its migration)"}


#: the ▲▼ changes by name, for the notes
NUDGE_NAMES = {"mx": "Mortality", "fx": "Fertility", "nu": "Migration (out)",
               "nu_in": "Migration (in)"}


def _name(i, page):
    """A control's name in a note: the app's label, else the Guide's, with its page when the
    Guide's alone would not say which (until 2026-12-09 the notes showed ids such as
    "mx_sex": the UI audit, X-20)."""
    if page.inputs[i].label:
        return page.inputs[i].label
    name = guide_parts.label(i, page) if i in guide_parts.CONTROLS else i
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
                     f"mortality and migration: {spehs_inputs.WHERE} is set to One run's "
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


class NotSettings(ValueError):
    """The file is not a settings file of this app."""


def parse(text, page):
    """Read a settings file against the page's inputs. Returns (values, nudges, notes, made):
    `values` {id: value} to set, each one the control can hold; `nudges` {key: array} for the
    keys the file gives well; `notes`: what was left as it is, and why, in sentences; `made`:
    the file's own "made_by" and "saved". Raises NotSettings if the text is not a settings
    file."""
    try:
        d = json.loads(text)
    except (ValueError, TypeError) as e:
        raise NotSettings("this is not a settings file (it is not JSON)") from e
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
        try:
            ok = page_inputs.valid(inp, v)
        except (TypeError, ValueError):
            ok = False
        if ok:
            values[i] = v
        else:
            notes.append(f"{_name(i, page)}: {v!r} is not a value this copy of the app can "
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
        copied = {new: values[was] for new, was in spehs_inputs.FROM_PF.items() if was in values}
        values |= copied
        files = dict(files, sm=files.get("mx"), sn=files.get("nu"))
        if copied:
            notes.append("This file was saved when SPEHS took its mortality and migration from "
                         f"Projection & forecast: {spehs_inputs.WHERE} is set to that "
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
                    or np.abs(a).max() > most:
                raise ValueError
            nudges[key] = a.astype(int)
        except (KeyError, ValueError, TypeError):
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


# ----------------------------------------------------------------------------- the page

WHAT = """
**Save settings** writes one small file, `popsims_settings.json`, with every setting of
*Projection & forecast* and *SPEHS* as it is now: the sidebars, the three schedule pages with
their ▲▼ changes and how they change over the projection, Results, Observation, One run,
Scenarios and SPEHS › Mortality & migration inputs. **Load settings** puts a saved file's
settings back.

- Loading runs nothing by itself, except what always follows the inputs: the projection, and
  the forecast while "Re-run when inputs change" is on. Press **Run SPEHS** and
  **Run scenarios** to make their results again; with the same settings and seeds they are the
  same results.
- A schedule file of your own is not in a settings file, nor is a file of values for each
  step. Loading names the page that needs its file chosen again; until then that page's
  sliders make the schedule.
- A mystery population loads hidden.
- The choices offered only after a run (the run observed, a year, a period) are not settings,
  and start as they do after any run.
- Every download already carries the settings that made it (`Run_Settings`, or `README.txt` in
  a zip). A settings file is for carrying on, or for handing someone the same starting point.
"""


def page():
    """The Save & load page (the top bar's; "Settings" until 2026-12-09): Save, Load, and
    what loading did."""
    return ui.div(
        ui.layout_columns(
            ui.card(ui.card_header("Save settings"),
                    ui.p("Every setting of the two sections, as it is now, in one file."),
                    ui.download_button("settings_save", "Save settings (JSON)",
                                       class_="btn-primary")),
            ui.card(ui.card_header("Load settings"),
                    ui.input_file("settings_file", "A settings file saved by this app",
                                  accept=[".json"]),
                    ui.output_ui("settings_note")),
            col_widths=(5, 7)),
        ui.div(ui.markdown(WHAT), class_="about-text"),
        class_="about-text")


def server(input, page, ctx):
    """Save and load. `page`: the app's inputs (page_inputs.Page); `ctx.nudges` and
    `ctx.nudge_version`: the ▲▼ changes."""
    result = reactive.value(None)        # what the last load did: (kind, html pieces)

    def value(i):
        try:
            return input[i]()
        except Exception:  # noqa: BLE001 - an input the browser has not sent yet
            return None

    def file_name(prefix, which="file"):
        f = value(f"{prefix}_{which}")
        return f[0]["name"] if f else None

    @render.download(filename=FILENAME)
    def settings_save():
        with reactive.isolate():
            d = collect(page, value, {k: v.get() for k, v in ctx.nudges.items()},
                        {p: file_name(p) for p in FILES},
                        values_files={p: file_name(p, "values") for p in paths.SERIES})
        yield dumps(d)

    @reactive.effect
    @reactive.event(input.settings_file)
    def _load():
        files = input.settings_file()
        if not files:
            return
        try:
            with open(files[0]["datapath"], encoding="utf-8") as fh:
                values, nudges, notes, made = parse(fh.read(), page)
        except NotSettings as e:
            result.set(("warning", [f"Nothing loaded: {e}."], []))
            return
        except (OSError, UnicodeDecodeError):
            result.set(("warning", ["Nothing loaded: the file could not be read."], []))
            return
        with reactive.isolate():
            for key, a in nudges.items():
                ctx.nudges[key].set(a)
            ctx.nudge_version.set(ctx.nudge_version.get() + 1)
            for i, v in values.items():
                guides.update(page, i, v)
        by = " ".join(str(made[k]) for k in ("made_by", "saved") if made.get(k))
        head = (f"Loaded {len(values)} settings and the ▲▼ changes from “{files[0]['name']}”"
                + (f" (saved by {by})" if by else "") + ". SPEHS and Scenarios wait for their "
                "Run buttons.")
        result.set(("success" if not notes else "info", [head], notes))

    @render.ui
    def settings_note():
        r = result()
        if r is None:
            return None
        kind, head, notes = r
        return ui.div(*[ui.p(h, class_="mb-1") for h in head],
                      ui.tags.ul(*[ui.tags.li(n) for n in notes]) if notes else None,
                      class_=f"alert alert-{kind} mt-2", style="font-size:0.85rem")

    return {"result": result}
