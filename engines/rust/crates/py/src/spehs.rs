//! `spehs_rs.spehs`: the SPEHS engine for the app's SPEHS tab (`docs/design/spehs-tab-rust.md`).
//! A run uses the households add-on (H1, H3; H2 with migration) on the chosen model version.

use std::path::PathBuf;
use std::time::Instant;

use numpy::IntoPyArray;
use numpy::ndarray::Array2;
use pyo3::prelude::*;
use pyo3::types::PyDict;

use crate::convert::*;
use spehs::addon::{AddOn, Migration};
use spehs::state::{State, Tables};
use spehs::{Model, Options, Params, SeedRule, Simulation, Snapshot};

pyo3::create_exception!(
    spehs,
    Stopped,
    pyo3::exceptions::PyException,
    "A run stopped because its `on_year` callback asked it to (the app's failsafe)."
);

/// Registers the functions, the `Run` class and the `Stopped` exception.
pub fn register(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(simulate, m)?)?;
    m.add_class::<Run>()?;
    m.add(
        "SEED_INCIDENCE",
        spehs::SEED_INCIDENCE.map(|x| x.to_vec()).to_vec(),
    )?;
    m.add("Stopped", m.py().get_type::<Stopped>())?;
    Ok(())
}

/// Why the run's loop ended early: the engine's error, the callback's own exception, or the
/// callback's request to stop (after that many recorded years).
enum Halt {
    Engine(spehs::Error),
    Callback(PyErr),
    Stopped(u32),
}

impl From<spehs::Error> for Halt {
    fn from(e: spehs::Error) -> Self {
        Halt::Engine(e)
    }
}

/// The highest in-migration rate per person-year. The population would grow 2.7-fold a year at this
/// rate, and `on_year`, the app's failsafe, is asked only once a year.
const MAX_IN_RATE: f64 = 1.0;

/// A finished run: the state at its end, the add-on's records, and yearly snapshots.
#[pyclass(module = "spehs_rs.spehs", frozen)]
pub struct Run {
    state: State,
    addon: AddOn,
    series: Vec<Snapshot>,
    t0: i64,
    record_start: i64,
    months: i64,
    model: String,
    seeded: u64,
    seconds: f64,
    /// Lives at the record's start, and their household and residence then.
    rec0_lives: usize,
    rec0_hh: Vec<u32>,
    rec0_status: Vec<u8>,
}

fn err(e: spehs::Error) -> PyErr {
    value_error(e.to_string())
}

/// `simulate(params_dir, state_dir, t0=1800, model="v0.3", years=15, burnin=0, seed=1, scale=1,
/// seed_prevalence=0.0, random_incidence=True, background=None, migration=None, on_year=None,
/// seed_rule="epidemic")`.
///
/// - `model`: a version (`v0.0`–`v0.3`); the households add-on (H1, H3) is always on, and
///   migration (H2) when `migration` is given.
/// - `scale`: whole copies of the start population (1–8).
/// - `burnin`: years run before the record starts; `years`: years recorded.
/// - `seed_prevalence`: the share of residents aged 15–49 infected at the record's start.
/// - `seed_rule`: who they are and since when: `"epidemic"`, as in the model's settled epidemic;
///   `"even"`, at every age alike and evenly over the last 120 months, as until popsims 1.2.0.
/// - `random_incidence`: random HIV infection from the run's start.
/// - `background`: `(width, rates)`, annual death rates (2, G) by sex in groups of `width` years,
///   replacing the Gwembe table.
/// - `migration`: `(width, out, in)`, out- and in-migration rates (2, G) per person-year.
/// - `on_year`: called after each recorded year as `on_year(year, residents, lives)` (year
///   1, 2, …; living residents; every life the run has held, living or dead, which is what
///   its memory grows with). A true result stops the run, which raises `Stopped`: the app's
///   progress bar and its failsafe against running out of memory or time. The callback runs
///   with the GIL held; without it the run is exactly as before.
#[pyfunction]
#[pyo3(signature = (params_dir, state_dir, t0=1800, model="v0.3", years=15, burnin=0, seed=1,
    scale=1, seed_prevalence=0.0, random_incidence=true, background=None, migration=None,
    on_year=None, seed_rule="epidemic"))]
#[allow(clippy::too_many_arguments)]
fn simulate(
    py: Python<'_>,
    params_dir: PathBuf,
    state_dir: PathBuf,
    t0: i64,
    model: &str,
    years: u32,
    burnin: u32,
    seed: u64,
    scale: usize,
    seed_prevalence: f64,
    random_incidence: bool,
    background: Option<(i64, In2<'_>)>,
    migration: Option<(i64, In2<'_>, In2<'_>)>,
    on_year: Option<PyObject>,
    seed_rule: &str,
) -> PyResult<Run> {
    let seed_rule = match seed_rule {
        "epidemic" => SeedRule::Epidemic,
        "even" => SeedRule::Even,
        _ => return Err(value_error("seed_rule must be \"epidemic\" or \"even\"")),
    };
    if !(1..=8).contains(&scale) {
        return Err(value_error("scale must be 1 to 8 copies"));
    }
    if !(0.0..=1.0).contains(&seed_prevalence) {
        return Err(value_error("seed_prevalence must be between 0 and 1"));
    }
    let mut params = Params::load(&params_dir).map_err(err)?;
    if let Some((width, rates)) = background {
        if width < 1 {
            return Err(value_error("the age groups' width must be at least 1 year"));
        }
        let rates = by_sex(&rates)?;
        mortality_ok(&rates[0])?;
        mortality_ok(&rates[1])?;
        params.mx = spehs::start::monthly_mx(width, &rates);
    }
    let with_migration = migration.is_some();
    if let Some((width, out, inr)) = migration {
        let (out, inr) = (by_sex(&out)?, by_sex(&inr)?);
        let g = out[0].len();
        if width < 1 || g < 1 || [&out, &inr].iter().any(|x| x.iter().any(|r| r.len() != g)) {
            return Err(value_error(
                "migration rates must be (2, G) arrays and width ≥ 1",
            ));
        }
        rates_ok("out-migration rates", out.iter().flatten())?;
        rates_ok("in-migration rates", inr.iter().flatten())?;
        if inr.iter().flatten().any(|&v| v > MAX_IN_RATE) {
            return Err(value_error(format!(
                "in-migration rates are per person-year, at most {MAX_IN_RATE}: were these given \
                 per 1,000?"
            )));
        }
        params.migration = Some(Migration { width, out, inr });
    }
    let features = format!(
        "{model},households,event_times{}",
        if with_migration { ",migration" } else { "" }
    );
    let model_spec = Model::custom(&features).map_err(err)?;
    let loaded = State::load(&state_dir, t0).map_err(err)?;
    let state = State::from_tables(spehs::start::stack(loaded.tables(), scale), t0).map_err(err)?;
    let options = Options {
        t0,
        random_hiv_from: random_incidence.then_some(t0),
        ..Options::default()
    };
    let label = model.to_string();
    py.allow_threads(move || -> Result<Run, Halt> {
        let started = Instant::now();
        let mut sim = Simulation::new(model_spec, params, state, seed, options)?;
        sim.run(12 * burnin as u64)?;
        let record_start = sim.next_month();
        let seeded = if seed_prevalence > 0.0 {
            sim.seed_hiv(seed_prevalence, seed, seed_rule)
        } else {
            0
        };
        let rec0_lives = sim.state().tables().lives.len();
        let (rec0_hh, rec0_status) = sim
            .addon()
            .map(|a| (a.hh[..rec0_lives].to_vec(), a.status[..rec0_lives].to_vec()))
            .unwrap_or_default();
        let mut series = vec![sim.snapshot()];
        for year in 1..=years {
            sim.run(12)?;
            let snap = sim.snapshot();
            let residents = snap.residents;
            series.push(snap);
            if let Some(cb) = &on_year {
                let lives = sim.state().tables().lives.len();
                let stop = Python::with_gil(|py| -> PyResult<bool> {
                    cb.call1(py, (year, residents, lives))?.bind(py).is_truthy()
                })
                .map_err(Halt::Callback)?;
                if stop {
                    return Err(Halt::Stopped(year));
                }
            }
        }
        let addon = sim.addon().cloned().expect("the households add-on is on");
        let months = sim.next_month() - t0;
        Ok(Run {
            state: sim.into_state(),
            addon,
            series,
            t0,
            record_start,
            months,
            model: label,
            seeded,
            seconds: started.elapsed().as_secs_f64(),
            rec0_lives,
            rec0_hh,
            rec0_status,
        })
    })
    .map_err(|h| match h {
        Halt::Engine(e) => err(e),
        Halt::Callback(e) => e,
        Halt::Stopped(year) => Stopped::new_err(format!("stopped after {year} recorded years")),
    })
}

fn f(v: Option<i64>) -> f64 {
    v.map_or(f64::NAN, |x| x as f64)
}

#[pymethods]
impl Run {
    /// The run's first month.
    #[getter]
    fn t0(&self) -> i64 {
        self.t0
    }

    /// The first recorded month (after the burn-in).
    #[getter]
    fn record_start(&self) -> i64 {
        self.record_start
    }

    /// Months simulated (burn-in and record).
    #[getter]
    fn months(&self) -> i64 {
        self.months
    }

    /// The model version.
    #[getter]
    fn model(&self) -> String {
        self.model.clone()
    }

    /// People infected at the record's start (seed prevalence).
    #[getter]
    fn seeded(&self) -> u64 {
        self.seeded
    }

    /// Wall-clock seconds.
    #[getter]
    fn seconds(&self) -> f64 {
        self.seconds
    }

    /// The record's start (after the burn-in and the seed infections): `n_lives`, the lives
    /// then (the first rows of `lives`), and their `hh` (0 none) and `status` (0 resident,
    /// 1 away) then.
    fn rec0<'py>(&self, py: Python<'py>) -> PyResult<Bound<'py, PyDict>> {
        let d = PyDict::new(py);
        d.set_item("n_lives", self.rec0_lives)?;
        let hh: Vec<i64> = self.rec0_hh.iter().map(|&h| h as i64).collect();
        let st: Vec<i64> = self.rec0_status.iter().map(|&x| x as i64).collect();
        d.set_item("hh", hh.into_pyarray(py))?;
        d.set_item("status", st.into_pyarray(py))?;
        Ok(d)
    }

    /// Yearly snapshots from the record's start: a dict of arrays.
    fn series<'py>(&self, py: Python<'py>) -> PyResult<Bound<'py, PyDict>> {
        let d = PyDict::new(py);
        let col = |f: fn(&Snapshot) -> i64| -> Vec<i64> { self.series.iter().map(f).collect() };
        for (k, v) in [
            ("month", col(|s| s.month)),
            ("residents", col(|s| s.residents as i64)),
            ("away", col(|s| s.away as i64)),
            ("households", col(|s| s.households as i64)),
            ("women_15_49", col(|s| s.women_15_49 as i64)),
            ("married_women_15_49", col(|s| s.married_women_15_49 as i64)),
            ("married_men", col(|s| s.married_men as i64)),
            ("polygynous_men", col(|s| s.polygynous_men as i64)),
            ("in_affair_15_49", col(|s| s.in_affair_15_49 as i64)),
            ("adults_15_49", col(|s| s.adults_15_49 as i64)),
            ("hiv_15_49", col(|s| s.hiv_15_49 as i64)),
            ("hiv_all", col(|s| s.hiv_all as i64)),
            ("current_marriages", col(|s| s.current_marriages as i64)),
            ("current_affairs", col(|s| s.current_affairs as i64)),
        ] {
            d.set_item(k, v.into_pyarray(py))?;
        }
        let mean: Vec<f64> = self
            .series
            .iter()
            .map(|s| s.residents as f64 / s.households.max(1) as f64)
            .collect();
        d.set_item("mean_hh_size", mean.into_pyarray(py))?;
        Ok(d)
    }

    /// The run's records, each a dict of numpy columns: `lives`, `unions`, `pregnancies`,
    /// `fertility_events`, `hiv` (the Access tables; months as floats, NaN for none; IDs 0 for
    /// none), and the add-on's `households`, `moves`, `events`. `lives` also has `mother` and
    /// `father` (through the life's pregnancy and its union) and the add-on's `status`, `hh`,
    /// `home`, `entry` and `cause`; `unions` has `male` and `female`.
    fn tables<'py>(&self, py: Python<'py>) -> PyResult<Bound<'py, PyDict>> {
        let t: &Tables = self.state.tables();
        let a = &self.addon;
        let out = PyDict::new(py);
        let table = |cols: Vec<(&str, PyObject)>| -> PyResult<Bound<'py, PyDict>> {
            let d = PyDict::new(py);
            for (k, v) in cols {
                d.set_item(k, v)?;
            }
            Ok(d)
        };
        let ints = |v: Vec<i64>| -> PyObject { v.into_pyarray(py).into_any().unbind() };
        let floats = |v: Vec<f64>| -> PyObject { v.into_pyarray(py).into_any().unbind() };

        // partners of each union, and parents through pregnancies
        let partners = population::partners(t);
        let (mothers, fathers) = population::parents(t, &partners);
        let per = |v: &[u8]| -> Vec<i64> {
            (0..t.lives.len())
                .map(|i| v.get(i).copied().unwrap_or(0) as i64)
                .collect()
        };
        let per32 = |v: &[u32]| -> Vec<i64> {
            (0..t.lives.len())
                .map(|i| v.get(i).copied().unwrap_or(0) as i64)
                .collect()
        };
        out.set_item(
            "lives",
            table(vec![
                ("id", ints(t.lives.iter().map(|l| l.id).collect())),
                ("sex", ints(t.lives.iter().map(|l| l.sex.code()).collect())),
                (
                    "pregnancy",
                    ints(t.lives.iter().map(|l| l.pregnancy.unwrap_or(0)).collect()),
                ),
                (
                    "dob",
                    floats(t.lives.iter().map(|l| l.dob as f64).collect()),
                ),
                ("dod", floats(t.lives.iter().map(|l| f(l.dod)).collect())),
                ("doi", floats(t.lives.iter().map(|l| f(l.doi)).collect())),
                (
                    "infected_by",
                    ints(t.lives.iter().map(|l| l.infected_by.unwrap_or(0)).collect()),
                ),
                (
                    "sex_drive",
                    ints(t.lives.iter().map(|l| l.sex_drive).collect()),
                ),
                ("mother", ints(mothers)),
                ("father", ints(fathers)),
                ("status", ints(per(&a.status))),
                ("hh", ints(per32(&a.hh))),
                ("home", ints(per32(&a.home))),
                ("entry", ints(per(&a.entry))),
                ("cause", ints(per(&a.cause))),
            ])?,
        )?;
        out.set_item(
            "unions",
            table(vec![
                ("id", ints(t.unions.iter().map(|u| u.id).collect())),
                (
                    "kind",
                    ints(t.unions.iter().map(|u| u.kind.code()).collect()),
                ),
                (
                    "dou",
                    floats(t.unions.iter().map(|u| u.dou as f64).collect()),
                ),
                ("dos", floats(t.unions.iter().map(|u| f(u.dos)).collect())),
                (
                    "end_event",
                    ints(t.unions.iter().map(|u| u.end_event.unwrap_or(-1)).collect()),
                ),
                (
                    "male",
                    ints(
                        t.unions
                            .iter()
                            .map(|u| partners.get(&u.id).map_or(0, |p| p.0))
                            .collect(),
                    ),
                ),
                (
                    "female",
                    ints(
                        t.unions
                            .iter()
                            .map(|u| partners.get(&u.id).map_or(0, |p| p.1))
                            .collect(),
                    ),
                ),
            ])?,
        )?;
        out.set_item(
            "pregnancies",
            table(vec![
                ("id", ints(t.pregnancies.iter().map(|p| p.id).collect())),
                (
                    "union",
                    ints(t.pregnancies.iter().map(|p| p.union.unwrap_or(0)).collect()),
                ),
                (
                    "female",
                    ints(
                        t.pregnancies
                            .iter()
                            .map(|p| p.female.unwrap_or(0))
                            .collect(),
                    ),
                ),
                (
                    "doc",
                    floats(t.pregnancies.iter().map(|p| f(p.doc)).collect()),
                ),
                (
                    "doe",
                    floats(t.pregnancies.iter().map(|p| f(p.doe)).collect()),
                ),
                (
                    "end_type",
                    ints(
                        t.pregnancies
                            .iter()
                            .map(|p| p.end_type.unwrap_or(-1))
                            .collect(),
                    ),
                ),
            ])?,
        )?;
        out.set_item(
            "fertility_events",
            table(vec![
                ("id", ints(t.events.iter().map(|e| e.id).collect())),
                (
                    "union",
                    ints(t.events.iter().map(|e| e.union.unwrap_or(0)).collect()),
                ),
                ("female", ints(t.events.iter().map(|e| e.female).collect())),
                ("code", ints(t.events.iter().map(|e| e.code).collect())),
                (
                    "doe",
                    floats(t.events.iter().map(|e| e.doe as f64).collect()),
                ),
            ])?,
        )?;
        out.set_item(
            "hiv",
            table(vec![
                ("id", ints(t.hiv.iter().map(|h| h.id).collect())),
                (
                    "life",
                    ints(t.hiv.iter().map(|h| h.life.unwrap_or(0)).collect()),
                ),
                ("doi", floats(t.hiv.iter().map(|h| f(h.doi)).collect())),
                (
                    "infected_by",
                    ints(t.hiv.iter().map(|h| h.infected_by.unwrap_or(0)).collect()),
                ),
            ])?,
        )?;
        let h = &a.households;
        out.set_item(
            "households",
            table(vec![
                ("id", ints((1..=h.len() as i64).collect())),
                ("place", floats(h.iter().map(|x| x.place).collect())),
                (
                    "start_event",
                    ints(h.iter().map(|x| x.start_event as i64).collect()),
                ),
                (
                    "start_month",
                    ints(h.iter().map(|x| x.start_month).collect()),
                ),
                (
                    "end_event",
                    ints(h.iter().map(|x| x.end_event as i64).collect()),
                ),
                ("end_month", ints(h.iter().map(|x| x.end_month).collect())),
                ("size", ints(h.iter().map(|x| x.size as i64).collect())),
            ])?,
        )?;
        out.set_item(
            "moves",
            table(vec![
                (
                    "event",
                    ints(a.moves.iter().map(|m| m.event as i64).collect()),
                ),
                ("life", ints(a.moves.iter().map(|m| m.life).collect())),
                (
                    "from",
                    ints(a.moves.iter().map(|m| m.from as i64).collect()),
                ),
                ("to", ints(a.moves.iter().map(|m| m.to as i64).collect())),
            ])?,
        )?;
        let e = &a.events;
        out.set_item(
            "events",
            table(vec![
                ("id", ints(e.iter().map(|x| x.id as i64).collect())),
                ("month", ints(e.iter().map(|x| x.month).collect())),
                ("time", floats(e.iter().map(|x| x.time).collect())),
                ("kind", ints(e.iter().map(|x| x.kind as i64).collect())),
                ("life", ints(e.iter().map(|x| x.life).collect())),
                ("other", ints(e.iter().map(|x| x.other).collect())),
                ("union", ints(e.iter().map(|x| x.union).collect())),
                ("pregnancy", ints(e.iter().map(|x| x.pregnancy).collect())),
                (
                    "household",
                    ints(e.iter().map(|x| x.household as i64).collect()),
                ),
            ])?,
        )?;
        Ok(out)
    }

    /// The run as the Python engine's record, computed by the `population` crate (the numpy
    /// `_build` of `apps/teaching/app/popsims/spehs_rust.py` it was ported from is kept in
    /// `apps/teaching/tests/reference/spehs_rust_build.py`): a dict with
    ///
    /// - `P`, `U`, `H`, `G`: dicts of numpy columns in the Python's fields and dtypes, indices
    ///   as `np.intp` (int32 in the browser);
    /// - the event log as numpy arrays, int64 but `ev_time` (float64): `ev_type`, `ev_time`
    ///   (one entry per event); `roles`, `uevents`, `ev_pregnancy` (k, 3) and `moves` (k, 4),
    ///   one row per tuple of the Python's lists; `ev_cause` (k, 2), rows (death event, cause)
    ///   in the order of the deaths (each death event once). `spehs_rust` keeps them as
    ///   `log_arrays` (which the records read) and makes the Python's lists from them only on
    ///   first use;
    /// - `omitted` (a dict of two counts), `unmatched_pregnancy_ends`, `life_id`, `union_id`
    ///   (int64), and `rec0` (a dict: `n_persons` and arrays);
    /// - `earlier` (a dict of columns: `person`, `partner_id`, `start`, `end`, `end_type`): the
    ///   marriages that ended before the record began of which one partner had died before the
    ///   run, so that they are not rows of `U` (`population::Earlier`);
    /// - `lost_mothers` (a dict of columns: `child`, `mother`, `mother_id`, `died`): the mothers
    ///   who died before the record began, by child (`population::LostMothers`).
    fn population<'py>(&self, py: Python<'py>) -> PyResult<Bound<'py, PyDict>> {
        let start = population::Start {
            t0: self.t0,
            record_start: self.record_start,
            lives: self.rec0_lives,
            hh: &self.rec0_hh,
            status: &self.rec0_status,
        };
        let p = py
            .allow_threads(|| population::build(self.state.tables(), &self.addon, start))
            .map_err(|e| value_error(e.0))?;
        let idx = |v: Vec<i64>| -> PyObject {
            let v: Vec<isize> = v.into_iter().map(|x| x as isize).collect();
            v.into_pyarray(py).into_any().unbind()
        };
        fn arr<T: numpy::Element>(py: Python<'_>, v: Vec<T>) -> PyObject {
            v.into_pyarray(py).into_any().unbind()
        }
        let table = |cols: Vec<(&str, PyObject)>| -> PyResult<Bound<'py, PyDict>> {
            let d = PyDict::new(py);
            for (k, v) in cols {
                d.set_item(k, v)?;
            }
            Ok(d)
        };
        let out = PyDict::new(py);
        let q = p.people;
        out.set_item(
            "P",
            table(vec![
                ("sex", arr(py, q.sex)),
                ("dob", arr(py, q.dob)),
                ("sex_drive", arr(py, q.sex_drive)),
                ("circ", arr(py, q.circ)),
                ("mother", idx(q.mother)),
                ("father", idx(q.father)),
                ("parent_union", idx(q.parent_union)),
                ("status", arr(py, q.status)),
                ("hh", idx(q.hh)),
                ("home", idx(q.home)),
                ("entry", arr(py, q.entry)),
                ("dod", arr(py, q.dod)),
                ("cause", arr(py, q.cause)),
                ("hiv", arr(py, q.hiv)),
                ("doi", arr(py, q.doi)),
                ("seed_inf", arr(py, q.seed_inf)),
                ("infected_by", idx(q.infected_by)),
                ("fert", arr(py, q.fert)),
                ("fert_t", arr(py, q.fert_t)),
                ("fert_union", idx(q.fert_union)),
                ("preg", idx(q.preg)),
                ("n_marr", arr(py, q.n_marr)),
                ("n_aff", arr(py, q.n_aff)),
                ("last_t", arr(py, q.last_t)),
            ])?,
        )?;
        let u = p.unions;
        out.set_item(
            "U",
            table(vec![
                ("female", idx(u.female)),
                ("male", idx(u.male)),
                ("type", arr(py, u.kind)),
                ("start", arr(py, u.start)),
                ("end", arr(py, u.end)),
                ("end_type", arr(py, u.end_type)),
                ("nkids", arr(py, u.nkids)),
                ("start_ev", idx(u.start_ev)),
                ("end_ev", idx(u.end_ev)),
                ("acts", arr(py, u.acts)),
            ])?,
        )?;
        let h = p.households;
        out.set_item(
            "H",
            table(vec![
                ("start", arr(py, h.start)),
                ("end", arr(py, h.end)),
                ("pos", arr(py, h.pos)),
                ("size", arr(py, h.size)),
                ("start_ev", idx(h.start_ev)),
                ("end_ev", idx(h.end_ev)),
                ("last_t", arr(py, h.last_t)),
            ])?,
        )?;
        let g = p.pregnancies;
        out.set_item(
            "G",
            table(vec![
                ("woman", idx(g.woman)),
                ("union", idx(g.union)),
                ("start", arr(py, g.start)),
                ("end", arr(py, g.end)),
                ("outcome", arr(py, g.outcome)),
                ("start_ev", idx(g.start_ev)),
                ("end_ev", idx(g.end_ev)),
            ])?,
        )?;
        out.set_item("ev_type", arr(py, p.ev_type))?;
        out.set_item("ev_time", arr(py, p.ev_time))?;
        out.set_item("roles", int_rows(py, p.roles)?)?;
        out.set_item("uevents", int_rows(py, p.uevents)?)?;
        out.set_item("ev_pregnancy", int_rows(py, p.ev_pregnancy)?)?;
        out.set_item("moves", int_rows(py, p.moves)?)?;
        out.set_item("ev_cause", int_rows(py, p.ev_cause)?)?;
        let omitted = PyDict::new(py);
        omitted.set_item("transmissions to the infected", p.omitted_transmissions)?;
        omitted.set_item("conceptions after death", p.omitted_conceptions)?;
        out.set_item("omitted", omitted)?;
        out.set_item("unmatched_pregnancy_ends", p.unmatched_pregnancy_ends)?;
        out.set_item("life_id", arr(py, p.life_id))?;
        out.set_item("union_id", arr(py, p.union_id))?;
        let r = p.rec0;
        let rec0 = PyDict::new(py);
        rec0.set_item("n_persons", r.n_persons)?;
        rec0.set_item("persons", idx(r.persons))?;
        rec0.set_item("hh", idx(r.hh))?;
        rec0.set_item("status", arr(py, r.status))?;
        rec0.set_item("households", idx(r.households))?;
        rec0.set_item("unions", idx(r.unions))?;
        rec0.set_item("pregnancies", idx(r.pregnancies))?;
        rec0.set_item("hiv", idx(r.hiv))?;
        out.set_item("rec0", rec0)?;
        let e = p.earlier;
        out.set_item(
            "earlier",
            table(vec![
                ("person", idx(e.person)),
                ("partner_id", arr(py, e.partner_id)),
                ("start", arr(py, e.start)),
                ("end", arr(py, e.end)),
                ("end_type", arr(py, e.end_type)),
            ])?,
        )?;
        let m = p.lost_mothers;
        out.set_item(
            "lost_mothers",
            table(vec![
                ("child", idx(m.child)),
                ("mother", idx(m.mother)),
                ("mother_id", arr(py, m.mother_id)),
                ("died", arr(py, m.died)),
            ])?,
        )?;
        Ok(out)
    }
}

/// An int64 numpy array (k, N), one row per entry (shape (0, N) when there are none).
fn int_rows<const N: usize>(py: Python<'_>, rows: Vec<[i64; N]>) -> PyResult<PyObject> {
    let k = rows.len();
    let a = Array2::from_shape_vec((k, N), rows.into_flattened())
        .map_err(|e| value_error(e.to_string()))?;
    Ok(a.into_pyarray(py).into_any().unbind())
}
