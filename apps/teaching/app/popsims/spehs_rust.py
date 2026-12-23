"""A run of the Rust SPEHS engine as the population object of the Python engine.

`simulate(...)` runs `spehs_rs.spehs.simulate` (engines/rust/crates/py/src/spehs.rs) with the
households add-on (engines/CONTRACT-households.md) and returns a `RustPopulation`: the surface
of `spehs.population.Population` after `start_record` that the Python HDSS (`spehs/hdss.py`,
`spehs/history.py`), the SPEHR output (`spehs/output.py`), the analysis (`spehs/spehr.py`,
`spehs/study.py`) and the SPEHS tab (`spehs_tab.py`) read. They run on it unchanged.

    pop = spehs_rust.simulate("v0.3", years=15, burnin=3, seed=1, migration=(5, out, inr))
    ob = study.observe(pop, study.Fieldwork(), seed=1)
    dbs = study.databases(pop, ob)

The surface
  pop.P, pop.U, pop.H, pop.G   tables (`Table`: numpy columns of length n, `n`, `view(name)`)
                               with the Python's fields, dtypes and codes (0-based indices,
                               -1 for none). P: people; U: marriages and affairs; H: households;
                               G: pregnancies.
  pop.rec0                     the record's start, as `start_record` keeps it.
  pop.earlier                  not the Python engine's (Sam, 2026-12-07): the marriages that ended
                               before the record began of which one partner died before the run,
                               so that they are not rows of U (which holds unions between two
                               people of P). A dict of columns, a row per marriage: `person` (the
                               partner in P), `partner_id` (the Rust life ID of the other),
                               `start`, `end` (years since the record's start, mid-month) and
                               `end_type` (SEPARATED, FEMALE_DIED or MALE_DIED). The complete
                               history carries them (`spehs_spehr.record`), so that a person
                               widowed or separated before the record is formerly married in it.
  pop.lost_mothers             nor this (2026-12-23): the mothers who died before the record
                               began. A dict of columns, a row per child in P: `child`, `mother`
                               (her index in P, -1 if she died before the run), `mother_id` (her
                               Rust life ID) and `died` (years since the record's start). In the
                               complete history the child's mother is dead, not unknown.
  pop.ev_type, pop.ev_time     the event log (lists): the Python's EV_* codes, times in years
                               since the record's start; event 0 is the initiation.
  pop.roles                    [(event, person, R_* role)]
  pop.uevents                  [(event, union, 0 start / 1 during / 2 stop)]
  pop.moves                    [(event, person, from household, to household)], -1 for none
  pop.ev_cause                 {death event: C_OTHER or C_AIDS}
  pop.ev_pregnancy             [(event, pregnancy, 0 start / 2 stop)]
  pop.log_arrays               the same event log as read-only numpy arrays, int64 but ev_time
                               (float64): ev_type, ev_time (n,); roles, uevents,
                               ev_pregnancy (k, 3) and moves (k, 4), a row per tuple;
                               ev_cause (k, 2), rows (death event, cause) in the dict's order.
                               The records (`spehs_hdss.record`, `spehs_spehr.record`) read
                               these; the lists and the dict above are made from them on first
                               use, then kept, so a run that only goes through the records
                               makes none. For indices in numpy, cast with `.astype(np.intp)`
                               (int32 in the browser, where numpy will not cast int64 to it).
  pop.series                   yearly snapshots (dicts, the Python's keys) from the record's start
  pop.horizon, pop.t           years recorded
  pop.p                        `RustParams`: switches.on(), mx, background_mx, migration rates...
  pop.engine, pop.elapsed, pop.seed, pop.run (the `spehs_rs.spehs.Run`), pop.engine_state,
  pop.record_start, pop.t0 (Rust months), pop.omitted (Rust events left out of the log),
  pop.life_id, pop.union_id (the Rust IDs of the rows of P and U)
The constants (RES, AWAY, DEAD, EV_*, R_*, C_*, ...) are those of spehs/population.py, defined
here with the same values.

Mapping (computed in Rust: the `population` crate, engines/rust/crates/population, through
`Run.population()`; the numpy it was ported from is kept in tests/reference/spehs_rust_build.py)
  - Times: Rust months m become years since the record's start, (m - record_start) / 12. An
    event's time is the event log's exact `time`. A date with no event in the log (a birth or
    infection before the run, a newcomer's birth elsewhere, a union formed or ended before the
    run) is put at mid-month, (m + 0.5 - record_start) / 12. The start state's households start
    exactly at the run's start, (t0 - record_start) / 12, as the Python's do.
  - The log holds the events of the record's months (month >= record_start), in the Rust order;
    burn-in events are not in it but give their exact times to dates (births, unions,
    households, infections). Rust event kinds become the Python's events and roles:
        1 out-migration   EV_OUT          R_MIGRANT
        2 return          EV_IN           R_RETURNER
        3 newcomer        EV_BIRTH (R_CHILD, at the birth date) then EV_IN (R_NEWCOMER), as
                          `Population.newcomer` logs them
        4 death           EV_DEATH        R_DECEASED; R_SPOUSE_SURVIVES / R_PARTNER_SURVIVES
                                          for the partner of each union the death ended
        5 wedding         EV_WEDDING      R_WIFE, R_HUSBAND, R_MOVER (her children who move)
        6 affair          EV_AFFAIR_START R_PARTNER (woman, man)
        7 separation      EV_SEPARATION (marriage: R_WIFE, R_HUSBAND, R_MOVER) or
                          EV_AFFAIR_END (affair: R_PARTNER, R_PARTNER)
        8 conception      EV_CONCEPTION   R_PREGNANT, R_FATHER (the man of the union)
        9 miscarriage     EV_LOSS         R_PREGNANT
       10 birth           EV_BIRTH        R_CHILD, R_MOTHER, R_FATHER
       11 transmission    EV_INFECTION    R_INFECTED, R_SOURCE
       12 random infection EV_INFECTION   R_INFECTED
    Union events follow `Population`: a wedding starts its marriage (and stops the couple's
    affair it closes, A2), an affair starts, a separation stops, a death stops the unions it
    ends; a conception, a birth and a transmission happen during a union. Pregnancy events: a
    conception starts one; a miscarriage, a birth, or the woman's death stops it.
  - People: the start state's lives alive at the run's start and every life added in the run,
    in the Rust order (lives that died before the run are left out, and parent links to them
    are dropped, as `init.base1800` drops links to people not in the base population).
    Households are the Rust households in order (number n -> index n - 1); unions are the Rust
    unions between people kept (a marriage with one partner kept, the other dead before the
    run, is a row of `pop.earlier` instead); pregnancies are built from conceptions and their
    ends.
  - Status: RES 0, AWAY 1, DEAD 2 (the Rust keeps a dead life's last status; here it is DEAD).

Differences from the Python engine
  - Circumcision is not modelled (Sam dropped it): `P.circ` is all 0.
  - Vertical transmission. The Rust records a baby infected at birth (doi = dob, infected by
    its mother) in the lives table but not in its event log or `tblAHIVInfections`. Here it is
    an EV_INFECTION just after the birth, at the same time (R_INFECTED the baby, R_SOURCE the
    mother), as `Population.deliver` logs it.
  - Duplicate transmissions. Access, and so the Rust, appends a `tblAHIVInfections` row, and the
    log an event, for every successful transmission test, also to people already infected
    (CONTRACT-v0.0.md section 15). Only the event that infected the person (in the month of
    their `doi`, from their `infected_by`) is an infection here; the others change nothing and
    are left out of the log.
  - Phantom conceptions (v0.0, v0.1; CONTRACT-v0.0.md section 15). A woman who dies in a month
    still takes part in that month's conception tests, one per past fertility event 4, 5 or 7,
    so the log has conceptions after her death, sometimes several. They never end and change
    nothing; they are left out (no event, no pregnancy). v0.2 on (deaths first, A1) has none.
    `pop.omitted` counts the record's events left out, of both kinds.
  - Kept as the Rust has them (v0.0, v0.1; impossible in the Python engine): unions act in the
    month they end, so a partner can be infected, or conceive, by someone who died earlier
    that month; and a dying partner can be infected after their death event in their death
    month (then doi > dod by part of a month).
  - Transmission unions. The Rust does not record the union of a transmission; here it is the
    couple's union that had the month's acts: formed before the month and open in it (if two
    are, one not ending that month, then the lowest ID); so an affair that becomes a marriage
    that month, not the marriage (2026-12-04). Without one, the infection has no union event.
  - Unions before the run keep their real start and end (mid-month); the Python sets ended base
    unions to end a month before the start. Their `end_type` is SEPARATED for a separation or
    ended affair, FEMALE_DIED / MALE_DIED for a death; BECAME_MARRIAGE for an affair closed by
    the couple's wedding (A2, which the Rust logs as part of the wedding).
  - `nkids`: children born of the union (all lives), not the base data's count.
  - `acts`: 0 (the Rust does not output coital acts).
  - `home`: the household left at the last out-migration or death (the Python sets it at
    out-migration only, and for babies born away).
  - Engine state that no observer reads is approximated: `fert` and `fert_union` are the
    woman's last fertility event, `fert_t` its mid-month; `last_t` is the person's last event
    in the run; `seed_inf` marks an infection with no event (seeded at the record's start).
    A person infected by the seed at exactly age 15 has doi = record start in the Rust; here
    doi = 0.0, the record's start, as the Python's seed with no time back.
  - `series` is the engine's own (ages in whole months; HIV+ from the month after infection);
    `mean_hh_size` is NaN with no households, as in the Python.
  - `p` is not a `spehs.params.Params`: it has what the HDSS, output and tab read (see
    `RustParams`). `p.switches.on()` lists the model and the add-on's flags. `p.mx` is the
    background mortality the engine used: monthly probabilities (2, 25) by SPEHS age group
    (0, 1-4, 5-9, ..., 115+), the last group 1, as the Rust uses them.
  - Engine methods (wed, die, move, snapshot, ...) and engine bookkeeping (rng, unions_of,
    current, dirty) are not provided: a Rust run is finished.
  - Whole numbers only: `years`, `burnin` in whole years; `scale` in whole copies (1-8) of the
    start population (the Python also samples households for a fractional scale).
"""

import time
from functools import cached_property
from pathlib import Path

import numpy as np

from popsims.rust import spehs_rs

# ----------------------------------------------------------------------------- where the data are

HERE = Path(__file__).resolve().parent
T0 = 1800
PARAMS = {"v0.0": "access2004/params", "v0.1": "access2004/params", "v0.2": "v0.2/params",
          "v0.3": "v0.3/params"}
# The starting population, the six tables at the start of month T0. v0.3's was made by v0.3
# itself, without HIV or migration (engines/data/v0.3/README.md), so that a run starts in the
# model's own steady state; the earlier models start from the Access SPEHS's stored run.
START = {"v0.0": "access2004/start1800", "v0.1": "access2004/start1800",
         "v0.2": "access2004/start1800", "v0.3": "v0.3/start1800"}


def _data_dirs():
    """Engine data folders, in order: the installed package's (`popsims/engine_data/`), the
    app's (`app/engine_data/`), then the repository's `engines/data/`."""
    out = [HERE / "engine_data", HERE.parent / "engine_data"]
    if len(HERE.parents) > 3:
        out.append(HERE.parents[3] / "engines" / "data")
    return out


DATA_DIRS = _data_dirs()


def data_dir(model="v0.3"):
    """The first of `DATA_DIRS` that holds `model`'s starting population."""
    for d in DATA_DIRS:
        if (d / START[model]).is_dir():
            return d
    raise FileNotFoundError("no SPEHS engine data in " + ", ".join(map(str, DATA_DIRS)))


# ----------------------------------------------------------------------------- constants
# The values of spehs/population.py (the tests check they agree).

RES, AWAY, DEAD = 0, 1, 2
FEMALE, MALE = 0, 1
INITIAL, BORN, NEWCOMER = 0, 1, 2
MARRIAGE, AFFAIR = 0, 1
SEPARATED, FEMALE_DIED, MALE_DIED, BECAME_MARRIAGE = 0, 1, 2, 3
F_BIRTH, F_MISC, F_CONC_BIRTH, F_CONC_MISC, F_END_BF, F_RECOVERED, F_INIT = 0, 1, 2, 3, 4, 5, 7
READY = (F_END_BF, F_RECOVERED, F_INIT)
C_NONE, C_OTHER, C_AIDS = 0, 1, 2
(EV_INITIATE, EV_BIRTH, EV_DEATH, EV_WEDDING, EV_SEPARATION, EV_OUT, EV_IN, EV_OBS,
 EV_AFFAIR_START, EV_AFFAIR_END, EV_CONCEPTION, EV_LOSS, EV_INFECTION, EV_END) = range(1, 15)
(R_CHILD, R_MOTHER, R_FATHER, R_DECEASED, R_WIFE, R_HUSBAND, R_MIGRANT, R_RETURNER,
 R_NEWCOMER, R_SPOUSE_SURVIVES, R_MOVER, R_PARTNER, R_PARTNER_SURVIVES, R_PREGNANT,
 R_INFECTED, R_SOURCE) = range(16)
CHILD_AGE = 15.0

P_FIELDS = [("sex", np.int8), ("dob", np.float64), ("sex_drive", np.int8), ("circ", np.int8),
            ("mother", np.intp), ("father", np.intp), ("parent_union", np.intp),
            ("status", np.int8), ("hh", np.intp), ("home", np.intp), ("entry", np.int8),
            ("dod", np.float64), ("cause", np.int8), ("hiv", np.bool_), ("doi", np.float64),
            ("seed_inf", np.bool_), ("infected_by", np.intp), ("fert", np.int8),
            ("fert_t", np.float64), ("fert_union", np.intp), ("preg", np.intp),
            ("n_marr", np.int16), ("n_aff", np.int16), ("last_t", np.float64)]
U_FIELDS = [("female", np.intp), ("male", np.intp), ("type", np.int8), ("start", np.float64),
            ("end", np.float64), ("end_type", np.int8), ("nkids", np.int16),
            ("start_ev", np.intp), ("end_ev", np.intp), ("acts", np.float64)]
H_FIELDS = [("start", np.float64), ("end", np.float64), ("pos", np.float64),
            ("size", np.int32), ("start_ev", np.intp), ("end_ev", np.intp),
            ("last_t", np.float64)]
G_FIELDS = [("woman", np.intp), ("union", np.intp), ("start", np.float64), ("end", np.float64),
            ("outcome", np.int8), ("start_ev", np.intp), ("end_ev", np.intp)]


class Table:
    """Columns of equal length, as `spehs.population.Table` (without spare capacity)."""

    def __init__(self, fields, cols):
        self._fields = fields
        self.n = len(cols[fields[0][0]])
        for name, dt in fields:
            a = np.ascontiguousarray(cols[name], dtype=dt)
            assert len(a) == self.n, name
            setattr(self, name, a)

    def view(self, name):
        return getattr(self, name)[:self.n]


# ----------------------------------------------------------------------------- parameters

class Switches:
    """`on()`: the model version and the add-on's flags the run used."""

    def __init__(self, names):
        self.names = list(names)

    def on(self):
        return list(self.names)


def load_mx(params_dir):
    """Monthly background death probabilities (2, 25) by SPEHS age group, as the Rust loads
    them (`params.rs` load_mortality): p0 of age 0 is an annual odds c, the others odds
    ratios on it; the last group (115+) is 1 (`prob.rs` mortality)."""
    out = np.ones((2, 25))
    for s, name in ((FEMALE, "tblFemaleMxCoefficients.csv"),
                    (MALE, "tblMalelMxCoefficients.csv")):
        lines = (Path(params_dir) / name).read_text().split()
        j = lines[0].split(",").index("p0")
        raw = np.array([float(r.split(",")[j]) for r in lines[1:26]])
        odds = np.r_[raw[0], raw[0] * raw[1:]]
        out[s] = 1.0 - (1.0 - odds / (1.0 + odds)) ** (1.0 / 12.0)
    out[:, 24] = 1.0
    return out


def monthly_mx(width, rates):
    """`spehs::start::monthly_mx`: annual death rates (2, G) in groups of `width` years as
    monthly probabilities (2, 25) by SPEHS age group (the mean rate over the group's years)."""
    rates = np.asarray(rates, float)
    width = max(int(width), 1)
    out = np.ones((2, 25))
    for i in range(24):
        lo, hi = (0, 0) if i == 0 else (1, 4) if i == 1 else (5 * (i - 1), 5 * (i - 1) + 4)
        g = np.minimum(np.arange(lo, hi + 1) // width, rates.shape[1] - 1)
        out[:, i] = 1.0 - np.exp(-rates[:, g].mean(axis=1) / 12.0)
    return out


def random_incidence_rate(params_dir):
    """tblHIV.RandomIncidence: the monthly probability of random infection."""
    lines = (Path(params_dir) / "tblHIV.csv").read_text().split()
    head = lines[0].split(",")
    return float(lines[1].split(",")[head.index("RandomIncidence")])


class RustParams:
    """What the HDSS, the SPEHR output and the tab read from `pop.p`, plus the run's
    settings. `mx`: monthly background probabilities (2, 25) by SPEHS age group;
    `background_mx`: the annual rates given in place of the Gwembe table (else None);
    `random_incidence`: the monthly probability (0 when off)."""

    def __init__(self, model, params_dir, state_dir, years, burnin, seed, scale,
                 seed_prevalence, random_incidence, background, migration,
                 seed_rule="epidemic"):
        self.model = model
        self.params_dir, self.state_dir = Path(params_dir), Path(state_dir)
        self.years, self.burnin, self.seed, self.scale = years, burnin, seed, scale
        self.features = [model, "households", "event_times"] + \
            (["migration"] if migration is not None else [])
        self.switches = Switches(self.features)
        self.seed_prevalence, self.seed_rule = float(seed_prevalence), seed_rule
        self.random_incidence = random_incidence_rate(params_dir) if random_incidence else 0.0
        self.random_incidence_from = -float(burnin)
        if background is None:
            self.background_mx, self.background_width = None, 5.0
            self.mx = load_mx(params_dir)
        else:
            self.background_width = float(background[0])
            self.background_mx = np.asarray(background[1], float)
            self.mx = monthly_mx(background[0], background[1])
        if migration is None:
            self.out_rate = self.in_rate = None
            self.migration_width = 5.0
        else:
            self.migration_width = float(migration[0])
            self.out_rate = np.asarray(migration[1], float)
            self.in_rate = np.asarray(migration[2], float)


# ----------------------------------------------------------------------------- the run

def _whole(x, name):
    if float(x) != int(x):
        raise ValueError(f"{name} must be a whole number for the Rust engine, got {x}")
    return int(x)


# The engine's per-year callback and its exception (2026-12-10). The browser's wheel
# (app/wheels) was built before them: there a run has no yearly progress or failsafe, and the
# browser refuses the runs the failsafe is for (resources.LIMITED).
Stopped = getattr(spehs_rs.spehs, "Stopped", None)
HAS_ON_YEAR = Stopped is not None
if Stopped is None:
    class Stopped(Exception):  # noqa: N818  (never raised by an engine without on_year)
        pass


def simulate(model="v0.3", years=15, burnin=0, seed=1, scale=1, seed_prevalence=0.0,
             random_incidence=True, background=None, migration=None, params_dir=None,
             state_dir=None, t0=T0, on_year=None, seed_rule="epidemic"):
    """Run the Rust engine and return the run as a `RustPopulation`.

    model: "v0.0" to "v0.3"; years, burnin: whole years; scale: whole copies (1-8) of the
    start population; seed_prevalence: share of residents 15-49 infected at the record's start;
    seed_rule: who they are and since when, "epidemic" (as in the model's settled epidemic) or
    "even" (at every age alike, evenly over the last 10 years, as until popsims 1.2.0);
    background: (width, annual death rates (2, G)); migration: (width, out (2, G), in (2, G))
    rates per person-year. params_dir, state_dir: the engine data (default: the model's
    folders of `PARAMS` and `START` in `data_dir(model)`). on_year: called after each
    recorded year as on_year(year, residents, lives); a true result stops the run, which then
    raises `spehs_rs.spehs.Stopped` (the progress bar and failsafe of `resources.py`). It is
    passed only when given, so an engine built before it (2026-12-10) still runs."""
    wall = time.time()
    years, burnin, scale = _whole(years, "years"), _whole(burnin, "burnin"), \
        _whole(scale, "scale")
    if params_dir is None:
        params_dir = data_dir(model) / PARAMS[model]
    if state_dir is None:
        state_dir = data_dir(model) / START[model]
    bg = None if background is None else (_whole(background[0], "background width"),
                                          np.asarray(background[1], float))
    mig = None if migration is None else (_whole(migration[0], "migration width"),
                                          np.asarray(migration[1], float),
                                          np.asarray(migration[2], float))
    args = dict(t0=int(t0), model=model, years=years, burnin=burnin, seed=int(seed),
                scale=scale, seed_prevalence=float(seed_prevalence),
                random_incidence=bool(random_incidence), background=bg, migration=mig,
                seed_rule=seed_rule)
    if on_year is not None and HAS_ON_YEAR:
        args["on_year"] = on_year
    run = spehs_rs.spehs.simulate(str(params_dir), str(state_dir), **args)
    p = RustParams(model, params_dir, state_dir, years, burnin, int(seed), scale,
                   seed_prevalence, random_incidence, bg, mig, seed_rule)
    pop = RustPopulation(run, p)
    pop.elapsed = time.time() - wall
    return pop


# The event log's arrays (`RustPopulation.log_arrays`), in the order `Run.population()` gives
LOG = ("ev_type", "ev_time", "roles", "uevents", "moves", "ev_pregnancy", "ev_cause")


def _tuples(a):
    """Rows of an int64 array (k, w) as a list of k w-tuples of Python ints (zipping the
    columns is about twice as fast as converting the rows)."""
    return list(zip(*a.T.tolist()))


class RustPopulation:
    """A finished Rust run with the surface of `spehs.population.Population` after the record
    (see the module docstring)."""

    def __init__(self, run, p):
        self.run = self.engine_state = run
        self.p = p
        self.engine = f"rust {run.model}"
        self.seed = p.seed
        self.elapsed = run.seconds
        self.logging = True
        _build(self, run)

    # The event log as the Python engine's lists, made from `log_arrays` on first use and then
    # kept (Python ints and floats, as the Python engine's).

    @cached_property
    def ev_type(self):
        return self.log_arrays["ev_type"].tolist()

    @cached_property
    def ev_time(self):
        return self.log_arrays["ev_time"].tolist()

    @cached_property
    def roles(self):
        return _tuples(self.log_arrays["roles"])

    @cached_property
    def uevents(self):
        return _tuples(self.log_arrays["uevents"])

    @cached_property
    def moves(self):
        return _tuples(self.log_arrays["moves"])

    @cached_property
    def ev_pregnancy(self):
        return _tuples(self.log_arrays["ev_pregnancy"])

    @cached_property
    def ev_cause(self):
        return dict(_tuples(self.log_arrays["ev_cause"]))


def _build(self, run):
    """Set the run's record on `self`: computed in Rust (`Run.population()`, the `population`
    crate, engines/rust/crates/population), an exact port of the numpy this function was
    (kept in tests/reference/spehs_rust_build.py). Here only the yearly series and the run's
    times are assembled. The event log is kept as arrays (`log_arrays`, read-only, as the
    lists made from them on demand must stay equal to them)."""
    d = run.population()
    self.P, self.U, self.H, self.G = (Table(f, d[k]) for f, k in (
        (P_FIELDS, "P"), (U_FIELDS, "U"), (H_FIELDS, "H"), (G_FIELDS, "G")))
    for key in ("omitted", "unmatched_pregnancy_ends", "life_id", "union_id", "rec0",
                "earlier", "lost_mothers"):
        setattr(self, key, d[key])
    self.log_arrays = {key: d[key] for key in LOG}
    for a in self.log_arrays.values():
        a.flags.writeable = False
    t0, rs = int(run.t0), int(run.record_start)

    # ------------------------------------------------------------------ series
    S = run.series()
    self.series = []
    for i, m in enumerate(S["month"]):
        s = dict(t=(int(m) - rs) / 12.0)
        for key in ("residents", "away", "households"):
            s[key] = int(S[key][i])
        s["mean_hh_size"] = float(S["mean_hh_size"][i]) if s["households"] else float("nan")
        for key in ("women_15_49", "married_women_15_49", "married_men", "polygynous_men",
                    "in_affair_15_49", "adults_15_49", "hiv_15_49", "hiv_all",
                    "current_marriages", "current_affairs"):
            s[key] = int(S[key][i])
        self.series.append(s)
    self.horizon = float(run.months - (rs - t0)) / 12.0
    self.t = self.horizon
    self.record_start, self.t0 = rs, t0
