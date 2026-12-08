"""The app's server: core (moved verbatim from app.py's server())."""

import hashlib

import inputs
import numpy as np
import provenance
from mystery import mystery_pick
from rust import demog
from shiny import reactive, render, req, ui
from common import MAX_ALIVE, MAX_KEEP_MICRO, RUN_TOKENS, guarded, num, plural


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

    # ---------------------------------------------------------------- model schedules

    @reactive.calc
    def fert_model():
        n = n_width()
        ms = mystery_spec()
        if ms:
            sp = ms[0]
            return demog.svd_fx(sp["tfr"], sp["zf2"], sp["zf3"], n), sp["srb"]
        if from_file("fx"):
            up = inputs.read_upload(upload_text("fx"), "fertility", n)
            return up["fx"], up.get("srb", float(input.srb()))
        return (demog.svd_fx(float(input.s_tfr()), float(input.s_zf2()),
                              float(input.s_zf3()), n), float(input.srb()))

    def mort_at(n):
        """The mortality schedule (2, groups) in n-year groups, before nudges."""
        ms = mystery_spec()
        if ms:
            sp = ms[0]
            return demog.svd_mx([sp["zm1"], sp["zm2"], sp["zm3"]], n)
        if from_file("mx"):
            up = inputs.read_upload(upload_text("mx"), "mortality", n)
            return np.vstack([up["mx_female"], up["mx_male"]])
        z = [float(input.s_zm1()), float(input.s_zm2()), float(input.s_zm3())]
        return demog.svd_mx(z, n)

    @reactive.calc
    def mort_model():
        return mort_at(n_width())

    @reactive.calc
    def mig_model():
        n = n_width()
        if from_file("nu"):
            up = inputs.read_upload(upload_text("nu"), "migration", n)
            return (np.vstack([up["out_female"], up["out_male"]]),
                    np.vstack([up["in_female"], up["in_male"]]))
        return demog.migration_rates(float(input.g_out()), float(input.g_in()),
                                     float(input.g_peak()), float(input.g_child()),
                                     float(input.g_ratio()), n)

    @reactive.calc
    def params_model():
        n = n_width()
        fx, srb = fert_model()
        o, i = mig_model()
        return dict(n=n, ages=demog.age_groups(n), mx=mort_model(), fx=fx, out=o, inr=i, nu=i - o,
                    srb=float(srb), label="model")

    @reactive.calc
    def params():
        p = params_model()
        k_mx, k_fx = nudges["mx"](), nudges["fx"]()
        if mystery_spec():
            k_mx, k_fx = np.zeros_like(k_mx), np.zeros_like(k_fx)
        out = inputs.apply_nudges(p, k_mx, k_fx, nudges["nu"](), nudges["nu_in"]())
        # the same death rates by single years of age (the model's, or the file's rows, with
        # the nudges), for SPEHS's background mortality: in 5-year groups age 0 would take
        # the 0-4 rate, a quarter of infant mortality
        out["mx1"] = mort_at(1) * demog.MX_STEP ** np.asarray(k_mx)[:, inputs.nudge_index(1)]
        # what made these schedules (sources, sliders, files, nudges): it goes with them, so
        # every run and download keeps the record of its own inputs (provenance.py)
        out["made_from"] = provenance.schedule_inputs(
            input, mystery_spec(), {"mx": k_mx, "fx": k_fx, "nu": nudges["nu"](),
                                    "nu_in": nudges["nu_in"]()}, out["srb"], out["n"])
        return out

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
    def steps():
        n = n_width()
        return max(1, int(round(num(input, "years") / n)))

    @reactive.calc
    def K0():
        return demog.initial_population(params(), num(input, "n0"), input.init())

    @reactive.calc
    def det():
        return demog.project(params(), K0().astype(float), steps())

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
        h.update(np.ascontiguousarray(K0(), dtype=np.int64).tobytes())
        h.update(f"{steps()}|{num(input, 'reps')}|{num(input, 'seed')}".encode())
        return h.hexdigest()

    @reactive.calc
    def stoch():
        input.run()
        if input.auto():
            sig, p, k0, st = signature(), params(), K0(), steps()
            reps, seed = num(input, "reps"), num(input, "seed")
        else:
            with reactive.isolate():
                sig, p, k0, st = signature(), params(), K0(), steps()
                reps, seed = num(input, "reps"), num(input, "seed")
        reps = max(1, min(reps, 100))
        keep = tuple(range(min(reps, MAX_KEEP_MICRO)))
        res = demog.run_replicates(p, k0, st, reps, seed, keep=keep, max_alive=MAX_ALIVE)
        res.update(sig=sig, params=p, steps=st, reps=reps, seed=seed, token=next(RUN_TOKENS))
        with reactive.isolate():     # what k0 was made from, for the downloads' record
            res["start"] = (num(input, "n0"), input.init())
        return res

    @reactive.calc
    def stale():
        return stoch()["sig"] != signature()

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
        return ui.div(
            # a mystery population, revealed: which country and year it is
            ui.p(f"Mystery population: {ms[1]}") if ms else None,
            ui.p(ui.strong("Implied by the inputs")),
            ui.p(f"TFR {s['tfr']:.2f}, NRR {s['nrr']:.2f}, mean age of childbearing "
                 f"{s['mac']:.1f}"),
            ui.p(f"e0 {s['e0_f']:.1f} (F), {s['e0_m']:.1f} (M)"),
            ui.p(f"Intrinsic r {100 * s['r']:.2f}% per year; with migration "
                 f"{100 * s['r_mig']:.2f}%"),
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
    ctx.readout = readout
    ctx.register = register
    ctx.register_reset = register_reset
    ctx.signature = signature
    ctx.stale = stale
    ctx.stale_note = stale_note
    ctx.steps = steps
    ctx.stoch = stoch
    ctx.summ = summ
    ctx.summ_model = summ_model
    ctx.upload_text = upload_text
