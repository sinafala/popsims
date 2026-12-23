"""The Save & load page (Sam, 2026-12-08): writes the app's settings to a file and puts a file's
back (popsims/settings_file.py says what a file holds, and reads and writes it)."""

import sys

from shiny import reactive, render, ui

import guides
from popsims import paths, provenance
from popsims.settings_file import FILES, FORMATS, NotSettings, collect, filename, parse, to_file

# ----------------------------------------------------------------------------- the page

WHAT = """
**Save settings** writes one small file with every setting of *Projection & forecast* and
*SPEHS* as it is now: the sidebars, the three schedule pages with their ▲▼ changes and how they
change over the projection, Results, Observation, One run, Scenarios and SPEHS › Mortality &
migration inputs. **Format** chooses the file: JSON (`popsims_settings.json`, the first
choice), Excel (`popsims_settings.xlsx`) or CSV (`popsims_settings.csv`). **Load settings**
puts a saved file's settings back, from any of the three.

- The three hold the same settings. Excel and CSV have one setting a row, in three
  columns: **setting**, **value** and **control** (its name in the app, for you to read; loading
  does not use it). A control's setting is `inputs.` and its name in the app's code
  (`inputs.s_tfr` is the total fertility rate). A ▲▼ change is `nudges.`, the page and the age
  group, counted from 0: `nudges.fx.3` is Fertility at ages 15–19. Mortality and Migration
  have women (0) or men (1) before the age group: `nudges.mx.1.3`. A range is written
  `[60, 80]`. The workbook's README sheet says the same.
- A value can be changed in the file before it is loaded. A value the page cannot take is left
  as it was, and loading says so. To change a file in Excel, use the Excel file: Excel rewrites
  a CSV's dates when it saves one, and loading then leaves them as they were.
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
                    ui.input_radio_buttons("settings_fmt", "Format", FORMATS, inline=True),
                    ui.download_button("settings_save", "Save settings",
                                       class_="btn-primary")),
            ui.card(ui.card_header("Load settings"),
                    ui.input_file("settings_file", "A settings file saved by this app",
                                  accept=[f".{f}" for f in FORMATS]),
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

    def fmt():
        f = value("settings_fmt")
        return f if f in FORMATS else next(iter(FORMATS))

    @render.download_button(filename=lambda: filename(fmt()))
    def settings_save():
        with reactive.isolate():
            when = provenance.now()
            d = collect(page, value, {k: v.get() for k, v in ctx.nudges.items()},
                        {p: file_name(p) for p in FILES}, when=when,
                        values_files={p: file_name(p, "values") for p in paths.SERIES})
            f = fmt()
        yield to_file(d, f, page, when)

    @reactive.effect
    @reactive.event(input.settings_file)
    def _load():
        files = input.settings_file()
        if not files:
            return
        try:
            # bytes: the form is told from what the file holds (`loads`)
            with open(files[0]["datapath"], "rb") as fh:
                values, nudges, notes, made = parse(fh.read(), page)
        except NotSettings as e:
            result.set(("warning", [f"Nothing loaded: {e}."], []))
            return
        except Exception as e:  # noqa: BLE001 - whatever a file holds, it must not end the session
            print(f"settings file: {type(e).__name__}: {e}", file=sys.stderr)
            result.set(("warning", ["Nothing loaded: the file could not be read."], []))
            return
        with reactive.isolate():
            for key, a in nudges.items():
                ctx.nudges[key].set(a)
            ctx.nudge_version.set(ctx.nudge_version.get() + 1)
            guides.put(page, values)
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
