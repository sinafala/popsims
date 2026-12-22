"""Projection & forecast without the page: from its inputs to the schedules, the projection,
the forecast's runs and what the HDSS records of one.

`Model` reads the page's inputs through one function, `v(id)`, so the app and the API (api.py)
run the same code: the app gives `v` the page as it is now and keeps each result with Shiny's
`reactive.calc`; the API gives a dictionary of settings, and each result is computed once. A
file input's value is what Shiny gives: a list of one {"name", "datapath"}, or None.

`Observer` does the same for one run's record: the Observation page's fieldwork."""

import functools
import hashlib
import itertools

import numpy as np

from popsims import inputs, observation, paths, provenance, resources, seeds, spehs_spehr
from popsims.base import MAX_ALIVE, MAX_KEEP_MICRO, OB_FOUND, clamp, run_person_years
from popsims.mystery import mystery_pick
from popsims.rust import demog

RUN_TOKENS = itertools.count()          # tells one forecast from another
CLICKS = ("mx", "fx", "nu", "nu_in")    # the ▲▼ changes


def no_clicks():
    """No ▲▼ changes: {key: clicks by age group (and sex)}."""
    return {k: np.zeros(inputs.N5 if k == "fx" else (2, inputs.N5), dtype=int) for k in CLICKS}


class Model:
    """The inputs' schedules, the projection and the forecast.

    `v(id)`: an input's value; `clicks_of(key)`: the ▲▼ changes, an array for each of CLICKS;
    `page`: the inputs' ranges and labels (page_inputs.Page); `cache`: keeps the result of a
    method until its inputs change."""

    #: the methods whose results are kept
    KEPT = ("n_width", "mystery_spec", "file_srb", "steps", "series", "path_model",
            "params_model", "path", "params", "path_summary", "summ_end", "hidden", "K0", "det",
            "summ", "summ_model", "meas_det")

    def __init__(self, v, clicks_of, page, cache=functools.cache):
        self.v, self.clicks_of, self.page = v, clicks_of, page
        for name in self.KEPT:
            setattr(self, name, cache(getattr(self, name)))

    def n_width(self):
        return int(self.v("width"))

    def mystery_spec(self):
        return mystery_pick(self.v("code") or "demo") if self.v("mystery") else None

    def hidden(self):
        return bool(self.v("mystery")) and not self.v("reveal")

    # ---------------------------------------------------------------- model schedules

    def from_file(self, prefix):
        """Whether the schedule comes from an uploaded file: "My own file" chosen and a file
        there. Until a file is chosen the sliders' schedule is used (a blank tab and an empty
        "Input problem:" before: audit 2026-12-07)."""
        return self.v(f"{prefix}_src") == "upload" and bool(self.v(f"{prefix}_file"))

    def _upload(self, prefix, kind, n):
        return inputs.read_upload(inputs.read_text(self.v(f"{prefix}_file")), kind, n)

    def file_srb(self):
        """The sex ratio at birth a fertility file gives (it then replaces the slider's), or
        None: no file, no such column, a file that cannot be read, a mystery population."""
        if self.mystery_spec() or not self.from_file("fx"):
            return None
        try:
            return self._upload("fx", "fertility", self.n_width()).get("srb")
        except Exception:  # noqa: BLE001 - the page's readout says what is wrong with the file
            return None

    def slider(self, i, over=None):
        """A model slider's value: the page's, or `over`'s (a step's value of a parameter that
        changes over the projection)."""
        return float(over[i]) if over and i in over else float(self.v(i))

    def fert_at(self, n, over=None):
        """The fertility schedule in n-year groups and the sex ratio at birth, before nudges."""
        ms = self.mystery_spec()
        if ms:
            sp = ms[0]
            return demog.svd_fx(sp["tfr"], sp["zf2"], sp["zf3"], n), sp["srb"]
        if self.from_file("fx"):
            up = self._upload("fx", "fertility", n)
            return up["fx"], up.get("srb", float(self.v("srb")))
        return (demog.svd_fx(*(self.slider(i, over) for i in ("s_tfr", "s_zf2", "s_zf3")), n),
                float(self.v("srb")))

    def mort_at(self, n, over=None):
        """The mortality schedule (2, groups) in n-year groups, before nudges."""
        ms = self.mystery_spec()
        if ms:
            sp = ms[0]
            return demog.svd_mx([sp["zm1"], sp["zm2"], sp["zm3"]], n)
        if self.from_file("mx"):
            up = self._upload("mx", "mortality", n)
            return np.vstack([up["mx_female"], up["mx_male"]])
        return demog.svd_mx([self.slider(i, over) for i in ("s_zm1", "s_zm2", "s_zm3")], n)

    def mig_at(self, n, over=None):
        """The out- and in-migration schedules, (2, groups) each, in n-year groups, before
        nudges."""
        if self.from_file("nu"):
            up = self._upload("nu", "migration", n)
            return (np.vstack([up["out_female"], up["out_male"]]),
                    np.vstack([up["in_female"], up["in_male"]]))
        return demog.migration_rates(self.slider("g_out", over), self.slider("g_in", over),
                                     *(float(self.v(i)) for i in ("g_peak", "g_child",
                                                                  "g_ratio")), n)

    def model_params(self, n, over=None):
        """The three model schedules together (before nudges), at the page's sliders or at a
        step's values `over`."""
        fx, srb = self.fert_at(n, over)
        o, i = self.mig_at(n, over)
        return dict(n=n, ages=demog.age_groups(n), mx=self.mort_at(n, over), fx=fx, out=o,
                    inr=i, nu=i - o, srb=float(srb), label="model")

    # ------------------------------------------------- inputs that change over the projection

    def steps(self):
        return max(1, int(round(clamp("years", self.v("years")) / self.n_width())))

    def changing(self, prefix):
        """Whether the page's parameters change over the projection: "Changes" is chosen and
        the model's sliders make the schedule (a file's or a mystery population's schedule
        has no sliders to change, and stays the same)."""
        if self.v(f"{prefix}_time") != "changes" or self.from_file(prefix):
            return False
        return prefix == "nu" or not self.mystery_spec()

    def _range(self, i):
        inp = self.page.inputs[i]
        return inp.lo, inp.hi

    def knots_of(self, i):
        """The knots of parameter i's curve (paths.read_knots), made safe: () if none."""
        return paths.read_knots(self.v(paths.knots_id(i)), *self._range(i))

    def series(self):
        """{page: {slider id: its value at each step}} for the pages that change (paths.py):
        a line or a curve from the page's sliders to its "At the end" sliders, or a file's
        values (none chosen: the start's). Empty when nothing changes."""
        n, st = self.n_width(), self.steps()
        out = {}
        for prefix, cols in paths.SERIES.items():
            if not self.changing(prefix):
                continue
            start = {i: float(self.v(i)) for i, _ in cols}
            form = self.v(f"{prefix}_form")
            if form == "file":
                vals = {i: np.full(st, x) for i, x in start.items()}
                files = self.v(f"{prefix}_values")
                if files:
                    vals.update(paths.read_values(inputs.read_text(files), prefix, n, st,
                                                  {i: self._range(i) for i in start}))
            else:
                a, b = (float(x) for x in self.v(f"{prefix}_span"))
                vals = {}
                for i in start:
                    lo, hi = self._range(i)
                    vals[i] = paths.series(form, start[i], float(self.v(paths.end_id(i))), a, b,
                                           n, st, knots=self.knots_of(i), lo=lo, hi=hi)
            out[prefix] = vals
        return out

    def path_model(self):
        """The model's schedules of each step (before nudges), or None when nothing changes.
        Steps with the same values share one dict, so each schedule is made once."""
        sr = self.series()
        if not sr:
            return None
        n, made, out = self.n_width(), {}, []
        for t in range(self.steps()):
            over = {i: float(x[t]) for vals in sr.values() for i, x in vals.items()}
            key = tuple(over.values())
            if key not in made:
                made[key] = self.model_params(n, over)
            out.append(made[key])
        return out

    def params_model(self):
        """The model's schedules at the start: of the first step when they change."""
        pm = self.path_model()
        return pm[0] if pm else self.model_params(self.n_width())

    def clicks(self):
        """The ▲▼ clicks in use (none on a mystery population's fertility and mortality)."""
        k = {key: self.clicks_of(key) for key in CLICKS}
        if self.mystery_spec():
            k["mx"], k["fx"] = np.zeros_like(k["mx"]), np.zeros_like(k["fx"])
        return k

    @staticmethod
    def _nudged(p, k):
        return inputs.apply_nudges(p, k["mx"], k["fx"], k["nu"], k["nu_in"])

    def path(self):
        """The schedules of each step, after nudges (the same clicks at every step), or None
        when nothing changes: the projection and the forecast then take `params()` as they
        always did."""
        pm = self.path_model()
        if pm is None:
            return None
        k, made, out = self.clicks(), {}, []
        for p in pm:
            if id(p) not in made:
                made[id(p)] = self._nudged(p, k)
            out.append(made[id(p)])
        return out

    def series_record(self):
        """What makes each changing page's series, for the record of the inputs."""
        out = {}
        for prefix, vals in self.series().items():
            form = self.v(f"{prefix}_form")
            rows = [("Over the projection", "changes"),
                    ("How it changes", paths.FORMS[form].lower())]
            if form == "file":
                files = self.v(f"{prefix}_values")
                rows.append(("Values file", files[0]["name"] if files else
                             "(no file: the values stay the start's)"))
            else:
                a, b = self.v(f"{prefix}_span")
                rows.append(("Years of change (from, to)", f"{a:g}, {b:g}"))
                if form == "curve":
                    for i, _ in paths.SERIES[prefix]:
                        ks = self.knots_of(i)
                        rows.append((f"{self.page.inputs[i].label}: knots (year: value)",
                                     "; ".join(f"{a + tau * (b - a):.4g}: {y:.6g}"
                                               for tau, y in ks) if ks else "none (the line)"))
            for i, _ in paths.SERIES[prefix]:
                rows.append((f"{self.page.inputs[i].label}: first step, last step",
                             f"{vals[i][0]:.6g}, {vals[i][-1]:.6g}"))
            out[prefix] = rows
        return out

    def params(self):
        """The schedules in use at the start (of the first step when they change), with the
        record of what made them."""
        k, pth = self.clicks(), self.path()
        out = dict(pth[0]) if pth else self._nudged(self.params_model(), k)
        # what made these schedules (sources, sliders, files, nudges): it goes with them, so
        # every run and download keeps the record of its own inputs (provenance.py)
        out["made_from"] = provenance.schedule_inputs(
            self.v, self.mystery_spec(), k, out["srb"], out["n"], series=self.series_record())
        return out

    def path_summary(self):
        """Of each step's own schedules, when they change: the TFR, and the long-run growth
        rate without and with migration (arrays, one value a step). None when nothing
        changes."""
        pth = self.path()
        if pth is None:
            return None
        made = {}
        for p in pth:
            if id(p) not in made:
                made[id(p)] = demog.summary(p)
        return {key: np.array([made[id(p)][key] for p in pth]) for key in ("tfr", "r", "r_mig")}

    def summ_end(self):
        """The summary of the last step's schedules, or None when nothing changes."""
        pth = self.path()
        return demog.summary(pth[-1]) if pth else None

    def summ(self):
        return demog.summary(self.params())

    def summ_model(self):
        return demog.summary(self.params_model())

    # ---------------------------------------------------------------- the projection

    def start(self):
        """(the starting size, the form of the starting age structure)"""
        return clamp("n0", self.v("n0")), self.v("init")

    def K0(self):
        return demog.initial_population(self.params(), *self.start())

    def det(self):
        """The projection, with the schedules of each step when they change."""
        return demog.project(self.path() or self.params(), self.K0().astype(float),
                             self.steps())

    def meas_det(self):
        d, p = self.det(), self.params()
        return demog.measures(d["K"], d["births"], d["births_age"], d["deaths"], d["netmig"],
                              p["n"], p["ages"])

    # ---------------------------------------------------------------- the forecast

    def reps(self):
        return clamp("reps", self.v("reps"))

    def signature(self):
        """A fingerprint of what a forecast uses: the schedules, the start population, steps,
        runs and seed. A forecast is stale when its fingerprint differs from the inputs' now,
        whichever control changed them (no hand-kept list of inputs)."""
        p, h = self.params(), hashlib.sha256()
        for key in ("n", "mx", "fx", "srb", "out", "inr", "nu"):
            h.update(key.encode())
            h.update(np.ascontiguousarray(np.asarray(p.get(key, 0), dtype=float)).tobytes())
        seen = set()
        for q in self.path() or ():             # every step's schedules, when they change
            h.update(str(id(q) in seen).encode())
            if id(q) not in seen:
                seen.add(id(q))
                for key in ("mx", "fx", "nu"):
                    h.update(np.ascontiguousarray(np.asarray(q[key], dtype=float)).tobytes())
        h.update(np.ascontiguousarray(self.K0(), dtype=np.int64).tobytes())
        h.update(f"{self.steps()}|{self.reps()}|{seeds.number(self.v('seed'))}".encode())
        return h.hexdigest()

    def forecast(self):
        """The forecast's runs, from the inputs as they are now: demog.run_replicates' results,
        with what made them: `params` (the schedules at the start), `path` (of each step, or
        None: they do not change), `steps`, `reps`, `seed` (the number), `seed_text`, `start`,
        `sig` (`signature`) and `token`, a number of its own."""
        p, pth, k0, st = self.params(), self.path(), self.K0(), self.steps()
        reps, seed = self.reps(), seeds.text(self.v("seed"))
        # a progress window in the app when the forecast is large (Sam, 2026-12-10)
        size = float(np.sum(k0)) * st * p["n"] * reps
        with resources.busy("Running the forecast", f"{reps} run{'' if reps == 1 else 's'}",
                            show=size >= resources.BUSY_FORECAST_PY):
            res = demog.run_replicates(pth or p, k0, st, reps, seeds.number(seed),
                                       keep=tuple(range(min(reps, MAX_KEEP_MICRO))),
                                       max_alive=MAX_ALIVE)
        res.update(sig=self.signature(), params=p, path=pth, steps=st, reps=reps,
                   seed=seeds.number(seed), seed_text=seed, start=self.start(),
                   token=next(RUN_TOKENS))
        return res


def measures_of_runs(res):
    """The summary measures of a forecast's runs: {measure: array (runs, times)}."""
    p = res["params"]
    ms = [demog.measures(res["counts"][r], res["births"][r], res["births_age"][r],
                         res["deaths"][r], res["netmig"][r], p["n"], p["ages"])
          for r in range(res["reps"])]
    return {k: np.array([m[k] for m in ms]) for k in ms[0]}


class Observer:
    """What the HDSS records of the forecast's runs (the Observation page's fieldwork).
    `res()`: the forecast (`Model.forecast`); `v(id)`: an input's value; `allow(run)`: raises
    if the run is too large to observe here."""

    def __init__(self, res, v, allow=lambda run: None):
        self.res, self.v, self.allow = res, v, allow
        self._times, self._observed, self._spehr = {}, {}, {}

    @staticmethod
    def _keep(store, key, most, make):
        """`store[key]`, made if it is not there; the store is emptied when it holds `most`."""
        if key not in store:
            made = make()
            if len(store) >= most:
                store.clear()
            store[key] = made
        return store[key]

    def settings(self):
        """The fieldwork: rounds a year, months a round, the chance of being found (low, high)."""
        lo, hi = self.v("ob_found") or OB_FOUND
        return (clamp("ob_rpy", self.v("ob_rpy")), float(self.v("ob_months") or 3.0),
                lo / 100.0, hi / 100.0)

    def start(self):
        """The calendar date of year 0."""
        return str(self.v("ob_start") or "2025-01-01")

    def person_years(self, run):
        return run_person_years(self.res(), run)

    def times(self, run):
        """Run `run`'s people with the exact times of their events, and its length."""
        res = self.res()

        def make():
            p, micro = res["params"], res["micro"][run]
            return dict(times=observation.event_times(micro), micro=micro, params=p,
                        last=(res.get("path") or [None])[-1],
                        horizon=observation.horizon_years(res["counts"][run], p["n"]))
        return self._keep(self._times, (res["token"], run), 8, make)

    def observed(self, run):
        """`times(run)` and, in `obs`, what the HDSS records of it."""
        self.allow(run)
        d, res, st = self.times(run), self.res(), self.settings()

        def make():
            with resources.busy("Observing the run with the HDSS", f"forecast run {run + 1}",
                                show=(self.person_years(run) or 0) >= resources.BUSY_OBSERVE_PY):
                ob = observation.observe(d["times"], d["micro"], d["horizon"],
                                         observation.fieldwork_seed(res["seed"], run),
                                         rounds_per_year=st[0], round_months=st[1],
                                         found=(st[2], st[3]))
            return dict(d, obs=ob)
        return self._keep(self._observed, (res["token"], run, st), 8, make)

    def spehr(self, run):
        """Run `run`'s SPEHR databases and their analyses: {"truth": (tables, analysis),
        "observed": (tables, analysis)}."""
        d, start = self.observed(run), self.start()

        def make():
            with resources.busy("Building the SPEHR databases", f"forecast run {run + 1}",
                                show=(self.person_years(run) or 0) >= resources.BUSY_SPEHR_PY):
                both = {"truth": observation.spehr_truth(d["times"], d["micro"], d["horizon"],
                                                         start),
                        "observed": observation.spehr_observed(
                            d["times"], d["micro"], d["obs"], d["horizon"], start)}
                return {db: (tabs, spehs_spehr.analyse(tabs, 0, "standard"))
                        for db, tabs in both.items()}
        return self._keep(self._spehr, (self.res()["token"], run, self.settings(), start), 4,
                          make)
