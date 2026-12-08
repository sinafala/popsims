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

import guides
import inputs as schedule_inputs
import page_inputs
import provenance

FORMAT, FORMAT_VERSION = "popsims-settings", 1
FILENAME = "popsims_settings.json"
# inputs a file does not hold: kinds with nothing to keep, and ids (see the module's text)
NOT_KINDS = ("file", "action")
NOT_IDS = ("reveal",)
# the ▲▼ changes: (key, rows (None: one row), the most clicks either way), each N5 five-year
# groups. Mortality's and migration's stop at 40 clicks (srv_core); fertility's have no stop
# but a rate of 0, so a file's are taken up to a number no one clicks to.
NUDGES = (("mx", 2, 40), ("fx", None, 1000), ("nu", 2, 40), ("nu_in", 2, 40))
# the pages with a file of their own: prefix -> the page's name
FILES = {"fx": "Fertility", "mx": "Mortality", "nu": "Migration"}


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


def collect(page, value, nudges, files, when=None):
    """The settings as a dict. `value(id)`: the input's value now (None if the browser has not
    sent one: left out); `nudges`: {key: array of clicks}; `files`: {prefix: the uploaded
    file's name, or None}."""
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
            "files": {p: files.get(p) for p in FILES}}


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
            notes.append(f"{inp.label or i}: {v!r} is not a value this copy of the app can "
                         "take (its range or choices differ): left as it was.")
    missing = [page.inputs[i].label or i for i in kept(page) if i not in given]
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
            notes.append(f"The ▲▼ changes “{key}” are missing or not valid: left as they "
                         "were.")
    files = d.get("files") if isinstance(d.get("files"), dict) else {}
    for prefix, name in FILES.items():
        if values.get(f"{prefix}_src") == "upload":
            was = f" (it was “{files[prefix]}”)" if files.get(prefix) else ""
            notes.append(f"{name} used a file of your own{was}, which a settings file cannot "
                         f"hold: choose it again on {name}. Until then that page's sliders "
                         "make the schedule.")
    if values.get("mystery"):
        notes.append("The mystery population is loaded hidden.")
    return values, nudges, notes, {k: d.get(k) for k in ("made_by", "saved")}


# ----------------------------------------------------------------------------- the page

WHAT = """
**Save settings** writes one small file, `popsims_settings.json`, with every setting of
*Projection & forecast* and *SPEHS* as it is now: the sidebars, the three schedule pages with
their ▲▼ changes, Results, Observation, One run and Scenarios. **Load settings** puts a saved
file's settings back.

- Loading runs nothing by itself, except what always follows the inputs: the projection, and
  the forecast while "Re-run when inputs change" is on. Press **Run SPEHS** and
  **Run scenarios** to make their results again; with the same settings and seeds they are the
  same results.
- A schedule file of your own is not in a settings file. Loading names the page that needs its
  file chosen again; until then that page's sliders make the schedule.
- A mystery population loads hidden.
- The choices offered only after a run (the run observed, a year, a period) are not settings,
  and start as they do after any run.
- Every download already carries the settings that made it (`Run_Settings`, or `README.txt` in
  a zip). A settings file is for carrying on, or for handing someone the same starting point.
"""


def page():
    """The Settings page: Save, Load, and what loading did."""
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

    def file_name(prefix):
        f = value(f"{prefix}_file")
        return f[0]["name"] if f else None

    @render.download(filename=FILENAME)
    def settings_save():
        with reactive.isolate():
            d = collect(page, value, {k: v.get() for k, v in ctx.nudges.items()},
                        {p: file_name(p) for p in FILES})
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
