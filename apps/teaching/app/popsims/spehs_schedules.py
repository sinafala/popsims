"""The background mortality and the migration of every SPEHS run, as the app's page SPEHS ›
Mortality & migration inputs sets them (spehs_inputs.py says why; here is what they are): each
by single years of age, from the model's sliders or a file, or the Gwembe table and no
migration, which give the engine no schedule."""

import functools

import numpy as np

from popsims import inputs, spehs_rust
from popsims.base import FEMALE, MALE, PS, where
from popsims.rust import demog

PAGE = "Mortality & migration inputs"
WHERE = where(PS, PAGE)
AGES = demog.age_groups(1)
MORT_LABELS = ("Level", "Child vs. adult", "Young adult vs. old age")   # as app.MORT_LABELS
# id -> (label, lowest, highest, starting value, step): Projection & forecast's sliders, the
# same in all five (app.MODEL_SLIDERS, and its Migration page's age pattern)
MORT = {f"sm_zm{k + 1}": (MORT_LABELS[k], *demog.svd_z_range("mort", k), 0.0, 0.1)
        for k in range(3)}
MIG = {"sn_out": ("Peak out-migration rate (per 1,000 per year)", 0.0, 40.0, 15.0, 0.5),
       "sn_in": ("Peak in-migration rate (per 1,000 residents per year)", 0.0, 40.0, 15.0, 0.5),
       "sn_peak": ("Age at the labour-migration peak", 15.0, 35.0, 23.0, 0.5),
       "sn_child": ("Child migration at birth (relative to the peak)", 0.0, 1.0, 0.3, 0.05),
       "sn_ratio": ("Female rate as a share of the male rate", 0.5, 1.5, 1.0, 0.05)}
GWEMBE = "Gwembe table (the model's own)"
NONE = "None (a closed population)"
# each schedule's sources, the default first
SOURCES = {"sm": {"gwembe": GWEMBE, "model": "Model (sliders)", "upload": "My own file"},
           "sn": {"none": NONE, "model": "Model (sliders)", "upload": "My own file"}}
DEFAULT = {"sm": "gwembe", "sn": "model"}
# Projection & forecast's slider of the same meaning: a settings file saved before this page
# existed (version 1) sets these from those, which SPEHS then used (settings.py)
FROM_PF = {"sm_src": "mx_src", "sm_zm1": "s_zm1", "sm_zm2": "s_zm2", "sm_zm3": "s_zm3",
           "sn_src": "nu_src", "sn_out": "g_out", "sn_in": "g_in", "sn_peak": "g_peak",
           "sn_child": "g_child", "sn_ratio": "g_ratio"}
KIND = {"sm": "mortality", "sn": "migration"}

# The Gwembe table: the model's monthly death probabilities by sex in its 25 age groups (0, 1-4,
# 5-9, ..., 115+; spehs.population.age_group), as the engine loads them (spehs_rust.load_mx:
# 115+ dies within the month), as rates per year (a constant hazard over the month: 115+'s is
# infinite), and by single years of age 0 to 115+ for its life table. One run's Rates view
# draws the same from a run; tests/test_coherence.py checks they agree.
GW_STARTS = np.r_[0, 1, np.arange(5, 120, 5)]
with np.errstate(divide="ignore"):
    GW_RATES = -np.log1p(-spehs_rust.load_mx(spehs_rust.data_dir("v0.3")
                                             / spehs_rust.PARAMS["v0.3"])) * 12
GW_SINGLE = GW_RATES[:, np.searchsorted(GW_STARTS, np.arange(116), side="right") - 1]
GW_LABELS = [f"{a}+" if k == len(GW_STARTS) - 1 else
             f"{a}" if a == 0 else f"{a}-{GW_STARTS[k + 1] - 1}" for k, a in enumerate(GW_STARTS)]


def life(single):
    """The life table a run gives each sex, without HIV, from death rates by single years of
    age (the last group open), as the engine applies them (engines/rust/src/start.rs,
    monthly_mx, and prob.rs, mortality): one test a month from the month after birth, so eleven
    before the first birthday, at 1 - exp(-rate / 12), the rate the mean over the engine's age
    group (0, 1-4, 5-9, ...); all die at 115. {sex: {"lx", "qx", "ex"}} by single years, 0 to
    115. (Until 1.3.0 this was a life table of the rates themselves, whose infants die for
    twelve months: 0.5 years of life expectancy less for the Gwembe table than a run has; the
    audit of 2026-12-23.)"""
    single = np.asarray(single, float)
    last = int(GW_STARTS[-1])
    group = np.searchsorted(GW_STARTS, np.arange(last), side="right") - 1
    row = np.minimum(np.arange(last), single.shape[1] - 1)
    out = {}
    for s in (FEMALE, MALE):
        rate = single[s][row]
        mean = np.bincount(group, rate) / np.bincount(group)
        # the test at each age in completed months: none at 0; at 115 all die
        q = np.repeat(-np.expm1(-mean / 12)[group], 12)
        q[0] = 0.0
        alive = np.r_[1.0, np.cumprod(1 - q)]            # alive before the test at age a months
        years = np.cumsum(alive[::-1])[::-1] / 12        # a death at the test at a: a months
        lx = alive[::12]
        ex = (years[::12] - lx / 12) / lx
        out[s] = {"lx": lx, "ex": ex, "qx": np.r_[1 - lx[1:] / lx[:-1], 1.0]}
    return out


def shown_mx(p):
    """The background death rates by single years of age that a run of `take()`'s dict `p`
    has: its schedule's, or the Gwembe table's (0 to 115+)."""
    return GW_SINGLE if p.get("mx") is None else np.asarray(p["mx"], float)


def source(made):
    """A schedule's source in a few words, from its record (`made_from[kind]`)."""
    src = dict(made).get("Schedule from")
    return f"my own file ({dict(made).get('File')})" if src == "my own file" else src


def engine(p):
    """The engine's arguments from `take()`'s dict: (background, migration), each None for
    the Gwembe table or no migration (spehs_rust.simulate)."""
    background = (1, np.asarray(p["mx"], float)) if "mx" in p else None
    migration = ((1, np.asarray(p["out"], float), np.asarray(p["inr"], float))
                 if "out" in p else None)
    return background, migration


def fingerprint(p):
    """The schedules of `take()`'s dict as bytes, to tell when results are out of date."""
    background, migration = engine(p)
    return (None if background is None else background[1].tobytes(),
            None if migration is None else (migration[1].tobytes(), migration[2].tobytes()))


class Schedules:
    """The page's schedules. `v(id)`: an input's value (a file input's is a list of {"name",
    "datapath"}, as Shiny gives it, or None); `cache`: what keeps a method's result until its
    inputs change (the app: reactive.calc; else once is enough, as the inputs do not change)."""

    def __init__(self, v, cache=functools.cache):
        self.v = v
        self.mortality, self.migration = cache(self._mortality), cache(self._migration)

    def from_where(self, prefix):
        """Where the schedule comes from now: "gwembe" or "none" (no schedule), "file" (My own
        file, with a file there), or "model" (the sliders: also My own file until a file is
        chosen, as on Projection & forecast's pages)."""
        src = self.v(f"{prefix}_src")
        if src in ("gwembe", "none"):
            return src
        return "file" if src == "upload" and bool(self.v(f"{prefix}_file")) else "model"

    def _upload(self, prefix):
        files = self.v(f"{prefix}_file")
        return inputs.read_upload(inputs.read_text(files), KIND[prefix], 1), files[0]["name"]

    def _model(self, spec):
        return [("Schedule from", "model (sliders)")] + \
            [(spec[i][0], float(self.v(i))) for i in spec]

    def _mortality(self):
        """The death rates (2, ages) by single years, or None for the Gwembe table, and what
        made them."""
        at = self.from_where("sm")
        if at == "gwembe":
            return None, [("Schedule from", GWEMBE)]
        if at == "file":
            up, name = self._upload("sm")
            return np.vstack([up["mx_female"], up["mx_male"]]), \
                [("Schedule from", "my own file"), ("File", name)]
        return demog.svd_mx([float(self.v(i)) for i in MORT], 1), self._model(MORT)

    def _migration(self):
        """The out- and in-migration rates, (2, ages) each, by single years, or None for no
        migration, and what made them."""
        at = self.from_where("sn")
        if at == "none":
            return None, None, [("Schedule from", "none (a closed population)")]
        if at == "file":
            up, name = self._upload("sn")
            return (np.vstack([up["out_female"], up["out_male"]]),
                    np.vstack([up["in_female"], up["in_male"]]),
                    [("Schedule from", "my own file"), ("File", name)])
        o, i = demog.migration_rates(*[float(self.v(k)) for k in MIG], 1)
        return o, i, self._model(MIG)

    def take(self):
        """The schedules a run takes: n, ages, `mx` unless the Gwembe table, `out` and `inr`
        unless no migration, and `made_from` (provenance.schedule_rows reads it)."""
        width = [("Age groups of the rates (years)", 1)]
        out = dict(n=1, ages=AGES, made_from={"mystery": None})
        mx, made = self.mortality()
        if mx is not None:
            out["mx"] = mx
            made = made + width
        out["made_from"]["mortality"] = made
        o, i, made = self.migration()
        if o is not None:
            out["out"], out["inr"] = o, i
            made = made + width
        out["made_from"]["migration"] = made
        return out
