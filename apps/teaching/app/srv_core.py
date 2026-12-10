"""The app's server: core (moved verbatim from app.py's server())."""

import hashlib

import inputs
import knots
import numpy as np
import paths
import provenance
import resources
from mystery import mystery_pick
from rust import demog
from shiny import reactive, render, req, ui
from common import MAX_ALIVE, MAX_KEEP_MICRO, RUN_TOKENS, guarded, link, num, plural


# the number boxes that pick one of the forecast's runs (Results); one value, shown in all four
# (the UI audit's decision 12, 2026-12-09: until then each view kept its own)
RUN_BOXES = ("rep_show", "sf_run", "sp_run", "sr_run")


def register(input, output, session, ctx):
    """Register the core outputs and reactives; take earlier ones from `ctx` and add
    this block's to it."""
    nudges = {"mx": reactive.value(np.zeros((2, inputs.N5), dtype=int)),
              "fx": reactive.value(np.zeros(inputs.N5, dtype=int)),
              "nu": reactive.value(np.zeros((2, inputs.N5), dtype=int)),
              "nu_in": reactive.value(np.zeros((2, inputs.N5), dtype=int))}
    nudge_version = reactive.value(0)

    @reactive.calc
    def n_width():
        return int(input.width())

    @reactive.calc
    def mystery_spec():
        return mystery_pick(input.code() or "demo") if input.mystery() else None

    def from_file(prefix):
        """Whether the schedule comes from an uploaded file: "My own file" chosen and a file
        there. Until a file is chosen the sliders' schedule is used (a blank tab and an empty
        "Input problem:" before: audit 2026-12-07)."""
        return input[f"{prefix}_src"]() == "upload" and bool(input[f"{prefix}_file"]())

    def upload_text(prefix):
        files = input[f"{prefix}_file"]()
        req(files)
        with open(files[0]["datapath"], encoding="utf-8") as fh:
            return fh.read()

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
        says(f"{prefix}_from", lambda prefix=prefix: "file" if from_file(prefix) else "model")

    @reactive.calc
    def file_srb():
        """The sex ratio at birth a fertility file gives (it then replaces the slider's), or
        None: no file, no such column, a file that cannot be read, a mystery population."""
        if mystery_spec() or not from_file("fx"):
            return None
        try:
            return inputs.read_upload(upload_text("fx"), "fertility", n_width()).get("srb")
        except Exception:  # noqa: BLE001 - the page's readout says what is wrong with the file
            return None

    says("srb_from", lambda: "slider" if file_srb() is None else "file")

    @render.ui
    def srb_note():
        v = file_srb()
        if v is None:
            return None
        return ui.help_text(f"Sex ratio at birth: {float(v):g} males per female, from the "
                            "file (it replaces the slider's).")

    # ---------------------------------------------------------------- model schedules

    def slider(i, over=None):
        """A model slider's value: the page's, or `over`'s (a step's value of a parameter that
        changes over the projection)."""
        return float(over[i]) if over and i in over else float(input[i]())

    def fert_at(n, over=None):
        """The fertility schedule in n-year groups and the sex ratio at birth, before nudges."""
        ms = mystery_spec()
        if ms:
            sp = ms[0]
            return demog.svd_fx(sp["tfr"], sp["zf2"], sp["zf3"], n), sp["srb"]
        if from_file("fx"):
            up = inputs.read_upload(upload_text("fx"), "fertility", n)
            return up["fx"], up.get("srb", float(input.srb()))
        return (demog.svd_fx(slider("s_tfr", over), slider("s_zf2", over),
                              slider("s_zf3", over), n), float(input.srb()))

    @reactive.calc
    def fert_model():
        return fert_at(n_width())

    def mort_at(n, over=None):
        """The mortality schedule (2, groups) in n-year groups, before nudges."""
        ms = mystery_spec()
        if ms:
            sp = ms[0]
            return demog.svd_mx([sp["zm1"], sp["zm2"], sp["zm3"]], n)
        if from_file("mx"):
            up = inputs.read_upload(upload_text("mx"), "mortality", n)
            return np.vstack([up["mx_female"], up["mx_male"]])
        z = [slider("s_zm1", over), slider("s_zm2", over), slider("s_zm3", over)]
        return demog.svd_mx(z, n)

    @reactive.calc
    def mort_model():
        return mort_at(n_width())

    def mig_at(n, over=None):
        """The out- and in-migration schedules, (2, groups) each, in n-year groups, before
        nudges."""
        if from_file("nu"):
            up = inputs.read_upload(upload_text("nu"), "migration", n)
            return (np.vstack([up["out_female"], up["out_male"]]),
                    np.vstack([up["in_female"], up["in_male"]]))
        return demog.migration_rates(slider("g_out", over), slider("g_in", over),
                                     float(input.g_peak()), float(input.g_child()),
                                     float(input.g_ratio()), n)

    @reactive.calc
    def mig_model():
        return mig_at(n_width())

    def model_params(n, over=None):
        """The three model schedules together (before nudges), at the page's sliders or at a
        step's values `over`."""
        fx, srb = fert_at(n, over)
        o, i = mig_at(n, over)
        return dict(n=n, ages=demog.age_groups(n), mx=mort_at(n, over), fx=fx, out=o, inr=i,
                    nu=i - o, srb=float(srb), label="model")

    # ------------------------------------------------- inputs that change over the projection

    @reactive.calc
    def steps():
        n = n_width()
        return max(1, int(round(num(input, "years") / n)))

    def changing(prefix):
        """Whether the page's parameters change over the projection: "Changes" is chosen and
        the model's sliders make the schedule (a file's or a mystery population's schedule
        has no sliders to change, and stays the same)."""
        if input[f"{prefix}_time"]() != "changes" or from_file(prefix):
            return False
        return prefix == "nu" or not mystery_spec()

    for prefix in paths.SERIES:
        says(f"{prefix}_changes", lambda prefix=prefix: "yes" if changing(prefix) else "no")

    def values_file(prefix):
        """The text of the page's values file ("Values for each step, from a file"), or None
        while none is chosen: the page's values then stay the start's."""
        files = input[f"{prefix}_values"]()
        if not files:
            return None
        with open(files[0]["datapath"], encoding="utf-8") as fh:
            return fh.read()

    def knots_of(i):
        """The knots of parameter i's curve (knots.py), made safe: () if none."""
        k = paths.knots_id(i)
        if k not in input:
            return ()
        return knots.read(input[k](), ctx.page.inputs[i].lo, ctx.page.inputs[i].hi)

    @reactive.calc
    def series():
        """{page: {slider id: its value at each step}} for the pages that change (paths.py):
        a line or a curve from the page's sliders to its "At the end" sliders, or a file's
        values. Empty when nothing changes."""
        n, st = n_width(), steps()
        out = {}
        for prefix, cols in paths.SERIES.items():
            if not changing(prefix):
                continue
            start = {i: float(input[i]()) for i, _ in cols}
            form = input[f"{prefix}_form"]()
            if form == "file":
                vals = {i: np.full(st, v) for i, v in start.items()}
                text = values_file(prefix)
                if text is not None:
                    ranges = {i: (ctx.page.inputs[i].lo, ctx.page.inputs[i].hi) for i in start}
                    vals.update(paths.read_values(text, prefix, n, st, ranges))
            else:
                a, b = (float(v) for v in input[f"{prefix}_span"]())
                vals = {}
                for i in start:
                    lo, hi = ctx.page.inputs[i].lo, ctx.page.inputs[i].hi
                    vals[i] = paths.series(form, start[i], float(input[paths.end_id(i)]()), a, b,
                                           n, st, knots=knots_of(i), lo=lo, hi=hi)
            out[prefix] = vals
        return out

    @reactive.calc
    def path_model():
        """The model's schedules of each step (before nudges), or None when nothing changes.
        Steps with the same values share one dict, so each schedule is made once."""
        sr = series()
        if not sr:
            return None
        n, made, out = n_width(), {}, []
        for t in range(steps()):
            over = {i: float(v[t]) for vals in sr.values() for i, v in vals.items()}
            key = tuple(over.values())
            if key not in made:
                made[key] = model_params(n, over)
            out.append(made[key])
        return out

    @reactive.calc
    def params_model():
        """The model's schedules at the start: of the first step when they change."""
        pm = path_model()
        return pm[0] if pm else model_params(n_width())

    def clicks():
        """The ▲▼ clicks in use (none on a mystery population's fertility and mortality)."""
        k = {key: nudges[key]() for key in nudges}
        if mystery_spec():
            k["mx"], k["fx"] = np.zeros_like(k["mx"]), np.zeros_like(k["fx"])
        return k

    def nudged(p, k):
        return inputs.apply_nudges(p, k["mx"], k["fx"], k["nu"], k["nu_in"])

    @reactive.calc
    def path():
        """The schedules of each step, after nudges (the same clicks at every step), or None
        when nothing changes: the projection and the forecast then take `params()` as they
        always did."""
        pm = path_model()
        if pm is None:
            return None
        k, made, out = clicks(), {}, []
        for p in pm:
            if id(p) not in made:
                made[id(p)] = nudged(p, k)
            out.append(made[id(p)])
        return out

    def series_record():
        """What makes each changing page's series, for the record of the inputs."""
        out = {}
        for prefix, vals in series().items():
            form = input[f"{prefix}_form"]()
            rows = [("Over the projection", "changes"),
                    ("How it changes", paths.FORMS[form].lower())]
            if form == "file":
                files = input[f"{prefix}_values"]()
                rows.append(("Values file", files[0]["name"] if files else
                             "(no file: the values stay the start's)"))
            else:
                a, b = input[f"{prefix}_span"]()
                rows.append(("Years of change (from, to)", f"{a:g}, {b:g}"))
                if form == "curve":
                    for i, _ in paths.SERIES[prefix]:
                        ks = knots_of(i)
                        rows.append((f"{ctx.page.inputs[i].label}: knots (year: value)",
                                     "; ".join(f"{a + tau * (b - a):.4g}: {y:.6g}"
                                               for tau, y in ks) if ks else "none (the line)"))
            for i, _ in paths.SERIES[prefix]:
                v = vals[i]
                rows.append((f"{ctx.page.inputs[i].label}: first step, last step",
                             f"{v[0]:.6g}, {v[-1]:.6g}"))
            out[prefix] = rows
        return out

    @reactive.calc
    def params():
        """The schedules in use at the start (of the first step when they change), with the
        record of what made them."""
        k, pth = clicks(), path()
        out = dict(pth[0]) if pth else nudged(params_model(), k)
        # what made these schedules (sources, sliders, files, nudges): it goes with them, so
        # every run and download keeps the record of its own inputs (provenance.py)
        out["made_from"] = provenance.schedule_inputs(
            input, mystery_spec(), k, out["srb"], out["n"], series=series_record())
        return out

    def run_inputs():
        """What the projection and the forecast are run with: the schedules of each step when
        they change, else the one set."""
        return path() or params()

    @reactive.calc
    def path_summary():
        """Of each step's own schedules, when they change: the TFR, and the long-run growth
        rate without and with migration (arrays, one value a step). None when nothing
        changes."""
        pth = path()
        if pth is None:
            return None
        made = {}
        for p in pth:
            if id(p) not in made:
                made[id(p)] = demog.summary(p)
        return {key: np.array([made[id(p)][key] for p in pth]) for key in ("tfr", "r", "r_mig")}

    @reactive.calc
    def summ_end():
        """The summary of the last step's schedules, or None when nothing changes."""
        pth = path()
        return demog.summary(pth[-1]) if pth else None

    @reactive.calc
    def hidden():
        return input.mystery() and not input.reveal()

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
                arr[i] += delta
            else:
                rows = {"both": [0, 1], "female": [0], "male": [1]}[input[f"{prefix}_sex"]()]
                arr[rows, i] = np.clip(arr[rows, i] + delta, -40, 40)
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

    # ---------------------------------------------------------------- projection

    @reactive.calc
    def K0():
        return demog.initial_population(params(), num(input, "n0"), input.init())

    @reactive.calc
    def det():
        return demog.project(run_inputs(), K0().astype(float), steps())

    @reactive.calc
    def summ():
        return demog.summary(params())

    @reactive.calc
    def summ_model():
        return demog.summary(params_model())

    def signature():
        """A fingerprint of what a stochastic run uses: the schedules, the start population,
        steps, runs and seed. A run is stale when its fingerprint differs from the inputs' now,
        whichever control changed them (no hand-kept list of inputs)."""
        p, h = params(), hashlib.sha256()
        for key in ("n", "mx", "fx", "srb", "out", "inr", "nu"):
            h.update(key.encode())
            h.update(np.ascontiguousarray(np.asarray(p.get(key, 0), dtype=float)).tobytes())
        seen = set()
        for q in path() or ():             # every step's schedules, when they change
            h.update(str(id(q) in seen).encode())
            if id(q) not in seen:
                seen.add(id(q))
                for key in ("mx", "fx", "nu"):
                    h.update(np.ascontiguousarray(np.asarray(q[key], dtype=float)).tobytes())
        h.update(np.ascontiguousarray(K0(), dtype=np.int64).tobytes())
        h.update(f"{steps()}|{num(input, 'reps')}|{num(input, 'seed')}".encode())
        return h.hexdigest()

    @reactive.calc
    def stoch():
        input.run()
        if input.auto():
            sig, p, pth, k0, st = signature(), params(), path(), K0(), steps()
            reps, seed = num(input, "reps"), num(input, "seed")
        else:
            with reactive.isolate():
                sig, p, pth, k0, st = signature(), params(), path(), K0(), steps()
                reps, seed = num(input, "reps"), num(input, "seed")
        reps = max(1, min(reps, 100))
        keep = tuple(range(min(reps, MAX_KEEP_MICRO)))
        # a progress window when the forecast is large (resources.busy; Sam, 2026-12-10)
        size = float(np.sum(k0)) * st * p["n"] * reps
        with resources.busy("Running the forecast", f"{plural(reps, 'run')}",
                            show=size >= resources.BUSY_FORECAST_PY):
            res = demog.run_replicates(pth or p, k0, st, reps, seed, keep=keep,
                                       max_alive=MAX_ALIVE)
        # `params`: the schedules at the start; `path`: of each step, or None (they do not
        # change)
        res.update(sig=sig, params=p, path=pth, steps=st, reps=reps, seed=seed,
                   token=next(RUN_TOKENS))
        with reactive.isolate():     # what k0 was made from, for the downloads' record
            res["start"] = (num(input, "n0"), input.init())
        return res

    @reactive.calc
    def stale():
        return stoch()["sig"] != signature()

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
    def meas_det():
        d, p = det(), params()
        return demog.measures(d["K"], d["births"], d["births_age"], d["deaths"], d["netmig"],
                             p["n"], p["ages"])

    @reactive.calc
    def meas_runs():
        res = stoch()
        p = res["params"]
        ms = [demog.measures(res["counts"][r], res["births"][r], res["births_age"][r],
                            res["deaths"][r], res["netmig"][r], p["n"], p["ages"])
              for r in range(res["reps"])]
        return {k: np.array([m[k] for m in ms]) for k in ms[0]}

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
        return ui.p(f"The projection and {runs} (seed {res['seed']}), up to date with the "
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
            s = summ()
        except Exception as e:  # noqa: BLE001 - show input problems instead of a stack trace
            return ui.div(f"Input problem: {e}", class_="alert alert-warning")
        if hidden():
            return ui.p("Mystery population: fertility and mortality are hidden.",
                        class_="text-muted readout")
        ms = mystery_spec()

        def lines(s):
            return [ui.p(f"TFR {s['tfr']:.2f}, NRR {s['nrr']:.2f}, mean age of childbearing "
                         f"{s['mac']:.1f}"),
                    ui.p(f"e0 {s['e0_f']:.1f} (F), {s['e0_m']:.1f} (M)"),
                    ui.p(f"Intrinsic r {100 * s['r']:.2f}% per year; with migration "
                         f"{100 * s['r_mig']:.2f}%")]

        end = summ_end()
        return ui.div(
            # a mystery population, revealed: which country and year it is
            ui.p(f"Mystery population: {ms[1]}") if ms else None,
            ui.p(ui.strong("Implied by the inputs")),
            *(lines(s) if end is None else
              [ui.p(ui.em("In the first step")), *lines(s),
               ui.p(ui.em("In the last step"), class_="mt-2"), *lines(end)]),
            class_="text-muted readout")

    ctx.K0 = K0
    ctx.det = det
    ctx.fert_model = fert_model
    ctx.hidden = hidden
    ctx.meas_det = meas_det
    ctx.meas_runs = meas_runs
    ctx.mig_model = mig_model
    ctx.mort_model = mort_model
    ctx.mystery_spec = mystery_spec
    ctx.n_width = n_width
    ctx.nudge_version = nudge_version
    ctx.nudges = nudges
    ctx.params = params
    ctx.params_model = params_model
    ctx.path = path
    ctx.path_model = path_model
    ctx.path_summary = path_summary
    ctx.series = series
    ctx.changing = changing
    ctx.summ_end = summ_end
    ctx.readout = readout
    ctx.register = register
    ctx.register_reset = register_reset
    ctx.signature = signature
    ctx.stale = stale
    ctx.stale_note = stale_note
    ctx.steps = steps
    ctx.stoch = stoch
    ctx.run_shown = run_shown
    ctx.summ = summ
    ctx.summ_model = summ_model
    ctx.upload_text = upload_text
