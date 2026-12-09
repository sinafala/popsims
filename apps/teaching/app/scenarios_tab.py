"""SPEHS › Scenarios: two SPEHS scenarios, A and B, each run several times with the same seeds,
compared by year (the mean and range over the runs) and as age × year surfaces (A, B and
B − A). docs/design/scenarios.md; the computation is in scenarios.py (Rust runs and analyses)."""

import time

import numpy as np
from shiny import reactive, render, ui

import exporters
import provenance
import scenarios as SC
import surfaces
import spehs_inputs
from common import PS, calendar_axis, goto, grid, guarded, html_table, num, number

# teal and violet, off the sexes' blue and orange (the UI audit's decision 3, 2026-12-09)
COL_A, COL_B = "#0d9488", "#7c3aed"
# B's starting values: half the affair activity, the rest as A (v0.3)
B_START = {"affairs": 0.5}
# the yearly lines drawn: (key, title, a stock on 1 January or the year's events)
PANELS = (("people", "People in the area, 1 January", True),
          ("hiv", "HIV prevalence 15–49 (%)", True),
          ("infections", "New HIV infections a year", False),
          ("cbr", "Births per 1,000", False),
          ("cdr", "Deaths per 1,000", False),
          ("married", "Women 15–49 married (%)", True))


def lever_slider(id, key, value=None):
    """The slider of lever `key` (SC.LEVERS): its label, range, step and starting value, the
    same wherever the lever is set (a scenario's card, and One run's HIV settings)."""
    label, *_r, lo, hi, default, step, _unit = {k: r for k, *r in SC.LEVERS}[key]
    return ui.input_slider(id, label, lo, hi, default if value is None else value, step=step)


def _sliders(side):
    """A scenario's levers, in their groups (SC.GROUPS), side by side."""
    cols = []
    for title, keys in SC.GROUPS:
        sliders = [lever_slider(f"sc_{side}_{k}", k, B_START.get(k) if side == "b" else None)
                   for k in keys]
        cols.append(ui.div(ui.h6(title, class_="text-muted"), *sliders))
    return ui.layout_columns(*cols, col_widths=(6, 6))


# what a scenario does not set (2026-12-08: said nowhere on the page before). Until 2026-12-09
# it added "SPEHS › One run can change it", which read as if One run's date reached Scenarios
FIXED = ("In both scenarios year 0 is 1 January 2025; the calendar date on One run sets only "
         "One run's.")


def page(head=None):
    controls = ui.sidebar(
        ui.input_action_button("sc_run", "Run scenarios", class_="btn-primary"),
        ui.output_ui("sc_status"),
        number("sc_years", "Years"),
        ui.input_slider("sc_scale", "Starting population (copies of the 2,524 people)", 1, 4,
                        1, step=1),
        ui.input_slider("sc_reps", "Runs of each scenario", 1, 8, 3, step=1),
        number("sc_seed", "First seed"),
        # what both scenarios take from SPEHS's inputs page (until 2026-12-09 a tick box here
        # chose its migration, and the mortality was always the Gwembe table)
        *spehs_inputs.sidebar_block("sc"),
        ui.help_text(FIXED),
        ui.help_text("A and B use the same seeds, "
                     "so the differences between them come from the settings, not from "
                     "chance. More runs narrow the bands of chance within each scenario."),
        title="Scenarios", id="sc_sidebar", width=320, open="desktop")
    levers = ui.layout_columns(
        ui.card(ui.card_header("Scenario A"), _sliders("a")),
        ui.card(ui.card_header("Scenario B"), _sliders("b")),
        col_widths=(6, 6))
    tabs = ui.navset_card_tab(
        ui.nav_panel("By year", ui.div(ui.output_plot("sc_bands", height="640px"),
                                       ui.output_ui("sc_table"))),
        ui.nav_panel(
            "Surfaces",
            ui.div(ui.layout_columns(
                       ui.input_radio_buttons("sc_measure", "Show",
                                              {k: v[0] for k, v in SC.MEASURES.items()},
                                              selected="prevalence", inline=True),
                       ui.input_checkbox("sc_coh", "Birth cohorts", False),
                       col_widths=(9, 3), fill=False),
                   ui.layout_columns(surfaces.panel("sc_pa", height=440),
                                     surfaces.panel("sc_pb", height=440), col_widths=(6, 6)),
                   surfaces.panel("sc_pd", height=440),
                   ui.output_ui("sc_surface_note"))),
        id="sc_tabs",
    )
    return ui.layout_sidebar(controls, ui.div(head, ui.output_ui("sc_placeholder"), levers,
                                              tabs))


def server(input, session, take):
    """Register the page's outputs, and return the reactives the guide reads. take: SPEHS's own
    input schedules, `take()` (spehs_inputs.server): the background mortality and the
    migration of both scenarios."""

    @reactive.effect
    @reactive.event(input.sc_open)
    def _():
        goto(PS, spehs_inputs.PAGE)

    @render.ui
    def sc_uses():
        return spehs_inputs.block(take)

    def levers(side):
        return {k: float(input[f"sc_{side}_{k}"]()) for k, *_ in SC.LEVERS}

    def settings():
        """Everything a run depends on, as it is set now (to say when results are out of
        date)."""
        return (tuple(sorted(levers("a").items())), tuple(sorted(levers("b").items())),
                num(input, "sc_years"), int(input.sc_reps() or 3), num(input, "sc_seed"),
                int(input.sc_scale() or 1), *spehs_inputs.fingerprint(take()))

    @reactive.calc
    @reactive.event(input.sc_run)
    def results():
        # by single years of age; None: the Gwembe table, no migration
        p = take()
        background, mig = spehs_inputs.engine(p)
        ran_with = settings()
        years = max(5, min(num(input, "sc_years"), 40))
        reps = max(1, min(int(input.sc_reps() or 3), 8))
        seed = num(input, "sc_seed")
        scale = int(input.sc_scale() or 1)
        t = time.time()
        out = {}
        with ui.Progress(min=0, max=2 * reps) as bar:
            for i, side in enumerate(("a", "b")):
                runs = []
                for r in range(reps):
                    bar.set(i * reps + r, message="Running the scenarios",
                            detail=f"{side.upper()}, run {r + 1} of {reps}")
                    runs.append(SC.run_one(levers(side), years, seed + r, scale, mig,
                                           background=background))
                out[side] = SC.combine(runs)
        out["wall"], out["reps"], out["years"] = time.time() - t, reps, years
        out["settings"] = ran_with
        # what made these results, for the download's record (provenance.py)
        out["made"] = dict(levers={"a": levers("a"), "b": levers("b")}, years=years, reps=reps,
                           seed=seed, scale=scale, migration=mig is not None,
                           background=background is not None, made_from=p["made_from"])
        return out

    @render.ui
    def sc_placeholder():
        if input.sc_run():
            return None
        return ui.div(
            ui.p(ui.strong("Nothing run yet."), " Set scenarios A and B below (B starts with "
                 "half the affairs of A) and press ", ui.strong("Run scenarios"), ". Each "
                 "scenario runs the SPEHS model several times with the same seeds; the results "
                 "compare the two year by year, with the range over the runs, and as surfaces "
                 "by age and year."),
            class_="alert alert-info", style="font-size:0.9rem")

    @render.ui
    def sc_status():
        if not input.sc_run():
            return ui.p("Press Run scenarios. Two scenarios of three 20-year runs take a few seconds "
                        "(longer in the browser version).", class_="text-muted mt-2",
                        style="font-size:0.85rem")
        R = results()
        done = ui.p(f"Done in {R['wall']:.1f} s: 2 scenarios × {R['reps']} runs of "
                    f"{R['years']} years.", class_="text-muted mt-2", style="font-size:0.85rem")
        try:
            changed = R["settings"] != settings()
        except Exception:  # noqa: BLE001 - a file with a fault on the schedules' page: the line
            changed = True  # under the settings says what it is
        if changed:
            return ui.TagList(done, ui.div("Settings changed since this run: the results below are for the earlier "
                              "settings. Press Run scenarios to update them.",
                              class_="alert alert-warning mt-2", style="font-size:0.8rem"))
        return done

    @render.plot(alt="Scenarios A and B by year: people, HIV prevalence, new infections, birth "
                     "and death rates and women married, each the mean and range over the runs")
    def sc_bands():
        R = results()
        fig, axes = grid(2, 3, figsize=(10, 6.2))
        for ax, (k, title, stock) in zip(np.ravel(axes), PANELS):
            for side, col in (("a", COL_A), ("b", COL_B)):
                S = R[side]
                m, lo, hi = S["lines"][k]
                n = len(S["years"]) - 1                   # the years; the last row is "End"
                x, sl = (np.arange(n + 1), slice(0, n + 1)) if stock else \
                    (np.arange(n) + 0.5, slice(0, n))
                ax.fill_between(x, lo[sl], hi[sl], color=col, alpha=0.18, lw=0)
                ax.plot(x, m[sl], color=col, lw=1.8, label=f"{side.upper()}: mean, and range "
                        f"of {R['reps']} runs" if R["reps"] > 1 else side.upper())
            ax.set_title(title, fontsize=10)
            calendar_axis(ax, 2025.0, 0.0, float(n))   # year 0 is 1 January 2025 (FIXED)
            ax.grid(alpha=0.25)
            ax.set_ylim(bottom=0)
        np.ravel(axes)[0].legend(loc="lower right", fontsize=8, framealpha=0.85,
                                 edgecolor="none")
        return fig

    @render.ui
    def sc_table():
        R = results()
        A, B = R["a"], R["b"]
        n = len(A["years"]) - 1

        def at(S, k, i):
            return S["lines"][k][0][i]

        def total(S, k):
            return float(np.nansum(S["lines"][k][0][:n]))

        rows = [("People in the area at the end", lambda S: at(S, "people", n), 0),
                ("HIV prevalence 15–49 at the end (%)", lambda S: at(S, "hiv", n), 1),
                ("Women 15–49 married at the end (%)", lambda S: at(S, "married", n), 1),
                ("New HIV infections, last year", lambda S: at(S, "infections", n - 1), 1),
                ("Births per 1,000, last year", lambda S: at(S, "cbr", n - 1), 1),
                ("Deaths per 1,000, last year", lambda S: at(S, "cdr", n - 1), 1),
                ("HIV infections, whole record", lambda S: total(S, "infections"), 0),
                ("Deaths, whole record", lambda S: total(S, "deaths"), 0),
                ("Affairs begun, whole record", lambda S: total(S, "affairs"), 0)]

        def f(v, d):
            return "—" if not np.isfinite(v) else f"{v:,.{d}f}"

        body = [[name, f(g(A), d), f(g(B), d), f(g(B) - g(A), d)] for name, g, d in rows]
        return ui.div(
            ui.h6("The end of the record: means over the runs", class_="mt-3"),
            html_table(["", "A", "B", "B − A"], body),
            ui.p("Events and rates come from the SPEHR analyses of each run's complete history "
                 "(1-year periods): events to people while they are in the area. The "
                 "population on 1 January comes from the runs' yearly snapshots.",
                 class_="text-muted", style="font-size:0.85rem"),
            ui.download_button("sc_dl", "Download by year (CSV, in a zip)", class_="btn-sm"),
            ui.p("Every year of A and B: the mean, smallest and largest value over the runs "
                 "of each line above (and person-years, births, deaths and affairs begun), "
                 f"with the levers' values. The zip's {provenance.README} gives the seeds and "
                 "settings of these results and what each column means.",
                 class_="text-muted mt-2", style="font-size:0.85rem"))

    DL_NAME = "popsims_spehs_scenarios_by_year"

    @render.download(filename=f"{DL_NAME}_csv.zip")
    def sc_dl():
        R = results()
        m = R["made"]
        rows = [("Scenarios", s, v) for s, v in (
            ("Years", m["years"]),
            ("Starting population (copies of the 2,524 people)", m["scale"]),
            ("Runs of each scenario", m["reps"]),
            ("Seeds (the same for A and B)",
             ", ".join(str(m["seed"] + r) for r in range(m["reps"]))),
            *provenance.spehs_schedule_settings(m["background"], m["migration"]),
            ("Calendar date of year 0", "2025-01-01"))]
        for side in ("a", "b"):
            rows += [(f"Scenario {side.upper()}: levers", label, m["levers"][side][k])
                     for k, label, *_ in SC.LEVERS]
        rows += provenance.schedule_rows(
            m["made_from"], True, (("mortality",) if m["background"] else ())
            + (("migration",) if m["migration"] else ()))
        rec = provenance.Record("Scenarios: A and B by year, the mean and range over the runs",
                                f"{DL_NAME}_csv.zip", rows)
        table = SC.by_year_table(R["a"], R["b"], m["levers"])
        yield rec.zip({f"{DL_NAME}.csv": exporters.to_csv(table)},
                      [(f"{DL_NAME}.csv", "scenarios", table[0])])

    @reactive.effect
    @guarded
    async def _surfaces():
        R = results()
        m = input.sc_measure() or "prevalence"
        label, zt = SC.MEASURES[m]
        (Za, ages), (Zb, _) = SC.surface(R["a"], m), SC.surface(R["b"], m)
        g = min(Za.shape[0], Zb.shape[0])
        Za, Zb = Za[:g], Zb[:g]
        years = 2025 + np.arange(g)
        hi = max([float(np.nanmax(Z)) for Z in (Za, Zb) if np.isfinite(Z).any()] or [1.0])
        for side, Z in (("a", Za), ("b", Zb)):
            data = [surfaces.surface(Z, years, ages, zt, zmin=0, zmax=hi,
                                     showscale=side == "b")]
            if input.sc_coh():
                data += surfaces.cohorts(Z, years, ages, 5)
            await surfaces.send(session, f"sc_p{side}", data,
                                surfaces.layout(f"{side.upper()}: {label}", zt, (0, hi)),
                                group="sc")
        D = Zb - Za
        d = float(np.nanmax(np.abs(D))) if np.isfinite(D).any() else 1.0
        d = d if d > 0 else 1.0
        await surfaces.send(session, "sc_pd",
                            [surfaces.surface(D, years, ages, "B − A", colorscale="RdBu",
                                              zmin=-d, zmax=d, zmid=0)],
                            surfaces.layout(f"B − A: {label} (red: B higher, blue: B lower)",
                                            "B − A"), group="sc")

    @render.ui
    def sc_surface_note():
        if not input.sc_run():
            return None
        return ui.p("By year and 5-year age group, to age 79, pooled over the runs: population "
                    "is person-years a run; prevalence the HIV-positive share of person-years; "
                    "incidence new infections (not mother-to-child) per 1,000 person-years at "
                    "risk; deaths per 1,000 person-years. A rate is left out where the runs "
                    f"have fewer than {SC.MIN_PY:.0f} person-years. Rotate one panel and the "
                    "others follow.", class_="text-muted mt-2", style="font-size:0.85rem")

    # what the guide's texts read (guides.FACTS["sc"])
    return {"results": results}
