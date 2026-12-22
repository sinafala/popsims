"""The app's server: the schedules, the projection, the forecast and the sidebar's notes."""

from shiny import reactive, render, ui

import numpy as np

from common import MAX_ALIVE, guarded, link, plural
from popsims import inputs, paths, projection, seeds


# the number boxes that pick one of the forecast's runs (Results); one value, shown in all four
# (the UI audit's decision 12, 2026-12-09: until then each view kept its own)
RUN_BOXES = ("rep_show", "sf_run", "sp_run", "sr_run")

# the most ▲▼ clicks either way on one age group
CLICKS = 40


def register(input, output, session, ctx):
    """Register the core outputs and reactives; take earlier ones from `ctx` and add
    this block's to it."""
    nudges = {"mx": reactive.value(np.zeros((2, inputs.N5), dtype=int)),
              "fx": reactive.value(np.zeros(inputs.N5, dtype=int)),
              "nu": reactive.value(np.zeros((2, inputs.N5), dtype=int)),
              "nu_in": reactive.value(np.zeros((2, inputs.N5), dtype=int))}
    nudge_version = reactive.value(0)

    # the inputs' schedules, the projection and the forecast (popsims/projection.py): the page is
    # read through `value`, and each result is kept until an input it read changes
    def value(i):
        return input[i]()

    model = projection.Model(value, lambda key: nudges[key](), ctx.page, reactive.calc)
    n_width, params = model.n_width, model.params

    # ---------------------------------------------------------------- what makes a schedule

    def says(name, value):
        """An output the page's conditions read (`output.<name>` in a `ui.panel_conditional`):
        kept up to date though nothing on the page shows it."""
        def fn():
            return value()
        fn.__name__ = name
        output(suspend_when_hidden=False)(render.text(fn))

    for prefix in ("fx", "mx", "nu"):
        # "file" while an uploaded file makes the schedule; else the sliders do, and are shown
        says(f"{prefix}_from", lambda prefix=prefix: "file" if model.from_file(prefix) else "model")

    says("srb_from", lambda: "slider" if model.file_srb() is None else "file")

    @render.ui
    def srb_note():
        v = model.file_srb()
        if v is None:
            return None
        return ui.help_text(f"Sex ratio at birth: {float(v):g} males per female, from the "
                            "file (it replaces the slider's).")

    for prefix in paths.SERIES:
        says(f"{prefix}_changes", lambda prefix=prefix: "yes" if model.changing(prefix) else "no")

    @reactive.effect
    @reactive.event(input.mystery, input.code, ignore_init=True)
    def _hide_the_next_one():
        """A new mystery population starts hidden: "Reveal" kept its tick from the last one,
        so the next code typed (or Mystery turned off and on) showed its answer at once."""
        ui.update_checkbox("reveal", value=False)

    # ---------------------------------------------------------------- nudges

    def register(prefix, i, delta):
        @reactive.effect
        @reactive.event(input[f"{prefix}_{'up' if delta > 0 else 'dn'}_{i}"])
        @guarded
        def _():
            key = "nu_in" if prefix == "nu" and input.nu_dir() == "in" else prefix
            arr = nudges[key]().copy()
            if prefix == "fx":
                if delta < 0:
                    idx = inputs.nudge_index(n_width()) == i
                    if not np.any(params()["fx"][idx] > 0):
                        return
                arr[i] = np.clip(arr[i] + delta, -CLICKS, CLICKS)
            else:
                rows = {"both": [0, 1], "female": [0], "male": [1]}[input[f"{prefix}_sex"]()]
                arr[rows, i] = np.clip(arr[rows, i] + delta, -CLICKS, CLICKS)
            nudges[key].set(arr)
            nudge_version.set(nudge_version() + 1)

    for i in inputs.FERT_NUDGE:
        register("fx", i, 1)
        register("fx", i, -1)
    for prefix in ("mx", "nu"):
        for i in range(inputs.N5):
            register(prefix, i, 1)
            register(prefix, i, -1)

    def register_reset(prefix):
        @reactive.effect
        @reactive.event(input[f"{prefix}_reset"])
        @guarded
        def _():
            nudges[prefix].set(np.zeros_like(nudges[prefix]()))
            if prefix == "nu":
                nudges["nu_in"].set(np.zeros_like(nudges["nu_in"]()))
            nudge_version.set(nudge_version() + 1)

    for prefix in ("fx", "mx", "nu"):
        register_reset(prefix)

    # ---------------------------------------------------------------- the forecast

    @reactive.calc
    def stoch():
        input.run()
        if input.auto():
            return model.forecast()
        with reactive.isolate():
            return model.forecast()

    @reactive.calc
    def stale():
        return stoch()["sig"] != model.signature()

    @reactive.effect
    def _runs_to_choose_from():
        """The boxes that pick one forecast run go up to the number of runs made (until
        2026-12-08 they took 1 to 100 whatever it was, and showed the last run for any number
        above it)."""
        try:
            reps = int(stoch()["reps"])
        except Exception:  # noqa: BLE001 - no forecast (an input problem): the pages say so
            return
        for box in RUN_BOXES:
            ui.update_numeric(box, max=reps)
        with reactive.isolate():
            over = run_shown() > reps
        if over:
            put_run(reps)

    def _run_box(box):
        """A run box's value, if it is a run's number (None while it is empty or mid-typing)."""
        v = input[box]()
        return int(v) if isinstance(v, (int, float)) and v >= 1 and v == int(v) else None

    run_shown = reactive.value(1)
    put_run = link(input, run_shown, RUN_BOXES, _run_box,
                   lambda box, v: ui.update_numeric(box, value=v))

    @reactive.calc
    def meas_runs():
        return projection.measures_of_runs(stoch())

    # ---------------------------------------------------------------- sidebar notes

    @render.ui
    def stale_note():
        if stale():
            return ui.div("Inputs changed since the forecast last ran. Press ",
                          ui.strong("Run the forecast"), ".",
                          class_="alert alert-warning mt-2", style="font-size:0.8rem")
        res = stoch()
        if res["truncated"]:
            n = len(res["truncated"])
            return ui.div(f"{plural(n, 'forecast run')} stopped early: more than "
                          f"{MAX_ALIVE:,} people alive.", class_="alert alert-warning mt-2")
        return None

    def forecast_status():
        """Which forecast the page draws, in one line (the UI audit, PF-7, 2026-12-09): with
        "Re-run when inputs change" off, Results drew the new projection beside the old runs with
        no notice there (only the sidebar said so); with it on, nothing said the runs were
        current."""
        res = stoch()
        runs = plural(res["reps"], "forecast run")
        if stale():
            return ui.div("The projection follows the inputs, but the ", runs, " are from the "
                          "inputs as they were when the forecast last ran. Press ",
                          ui.strong("Run the forecast"), " in the sidebar.",
                          class_="alert alert-warning py-1 px-2 mb-2 small")
        how = ("they run again whenever an input changes" if input.auto() else
               "press Run the forecast after changing an input")
        return ui.p(f"The projection and {runs} (seed {seeds.describe(res['seed_text'])}), up to date with the "
                    f"inputs: {how}.", class_="text-muted small mb-2")

    @render.ui
    def res_forecast():
        return forecast_status()

    @render.ui
    def ob_forecast():
        return forecast_status()

    @render.ui
    def readout():
        try:
            s = model.summ()
        except Exception as e:  # noqa: BLE001 - show input problems instead of a stack trace
            return ui.div(f"Input problem: {e}", class_="alert alert-warning")
        if model.hidden():
            return ui.p("Mystery population: fertility and mortality are hidden.",
                        class_="text-muted readout")
        ms = model.mystery_spec()

        def lines(s):
            return [ui.p(f"TFR {s['tfr']:.2f}, NRR {s['nrr']:.2f}, mean age of childbearing "
                         f"{s['mac']:.1f}"),
                    ui.p(f"e0 {s['e0_f']:.1f} (F), {s['e0_m']:.1f} (M)"),
                    ui.p(f"Intrinsic r {100 * s['r']:.2f}% per year; with migration "
                         f"{100 * s['r_mig']:.2f}%")]

        end = model.summ_end()
        return ui.div(
            # a mystery population, revealed: which country and year it is
            ui.p(f"Mystery population: {ms[1]}") if ms else None,
            ui.p(ui.strong("Implied by the inputs")),
            *(lines(s) if end is None else
              [ui.p(ui.em("In the first step")), *lines(s),
               ui.p(ui.em("In the last step"), class_="mt-2"), *lines(end)]),
            class_="text-muted readout")

    ctx.model = model
    for name in ("det", "hidden", "meas_det", "n_width", "params", "params_model", "path",
                 "path_model", "path_summary", "series", "changing", "summ_end", "steps", "summ",
                 "summ_model"):
        setattr(ctx, name, getattr(model, name))
    ctx.meas_runs = meas_runs
    ctx.nudges, ctx.nudge_version = nudges, nudge_version
    ctx.stoch, ctx.run_shown = stoch, run_shown
