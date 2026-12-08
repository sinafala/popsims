//! `spehs_rs.hdss`: the `hdss` crate for the app's Observation tab, and the SPEHS tab's household
//! HDSS (the `*_households` functions). Each function's docstring names the Python it replaced
//! (the Observation tab's now in `apps/teaching/tests/reference/observation.py`; the household
//! HDSS's in `spehs/hdss.py` and `spehs/history.py`).

use numpy::{AllowTypeChange, IntoPyArray, PyArray1, PyArrayLike1, PyArrayLike2};
use pyo3::prelude::*;
use pyo3::types::PyDict;

use crate::convert::*;
use demog::stochastic::Micro;
use hdss::fieldwork::{Fieldwork, Observation};
use hdss::{Times, analysis, dates, fieldwork, households};
use prng::Rng;

/// Registers the functions and constants.
pub fn register(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add("DAYS", hdss::DAYS)?;
    m.add("DEATH_ROUNDS", fieldwork::DEATH_ROUNDS)?;
    m.add("OPEN_EXTRA_CAP", dates::OPEN_EXTRA_CAP)?;
    m.add_function(wrap_pyfunction!(seeds, m)?)?;
    m.add_function(wrap_pyfunction!(event_times, m)?)?;
    m.add_function(wrap_pyfunction!(observe, m)?)?;
    m.add_function(wrap_pyfunction!(rates, m)?)?;
    m.add_function(wrap_pyfunction!(population_over_time, m)?)?;
    m.add_function(wrap_pyfunction!(horizon_years, m)?)?;
    m.add_function(wrap_pyfunction!(observe_households, m)?)?;
    m.add_function(wrap_pyfunction!(observed_rates_households, m)?)?;
    m.add_function(wrap_pyfunction!(true_rates_households, m)?)?;
    m.add_function(wrap_pyfunction!(rounds_summary_households, m)?)?;
    m.add_function(wrap_pyfunction!(history_households, m)?)?;
    Ok(())
}

type Ints<'py> = PyArrayLike1<'py, i64, AllowTypeChange>;
type Bools<'py> = PyArrayLike1<'py, bool, AllowTypeChange>;

fn ints(d: &Bound<'_, PyDict>, key: &str) -> PyResult<Vec<i64>> {
    Ok(get(d, key)?
        .extract::<Ints>()?
        .as_array()
        .iter()
        .cloned()
        .collect())
}

fn floats(d: &Bound<'_, PyDict>, key: &str) -> PyResult<Vec<f64>> {
    Ok(vec1(&get(d, key)?.extract::<In1>()?))
}

fn bools(d: &Bound<'_, PyDict>, key: &str) -> PyResult<Vec<bool>> {
    Ok(get(d, key)?
        .extract::<Bools>()?
        .as_array()
        .iter()
        .cloned()
        .collect())
}

/// Person records from the dict `demog.run_replicates` gives in `micro`.
fn micro(d: &Bound<'_, PyDict>) -> PyResult<Micro> {
    let small = |v: Vec<i64>| v.into_iter().map(|x| x as u8).collect::<Vec<u8>>();
    let mid = |v: Vec<i64>| v.into_iter().map(|x| x as i32).collect::<Vec<i32>>();
    let m = Micro {
        sex: small(ints(d, "sex")?),
        birth: mid(ints(d, "birth")?),
        mother: ints(d, "mother")?,
        entry: small(ints(d, "entry")?),
        entry_int: mid(ints(d, "entry_int")?),
        exit: small(ints(d, "exit")?),
        exit_int: mid(ints(d, "exit_int")?),
    };
    let n = m.len();
    let same = [
        m.birth.len(),
        m.mother.len(),
        m.entry.len(),
        m.entry_int.len(),
        m.exit.len(),
        m.exit_int.len(),
    ]
    .iter()
    .all(|&l| l == n);
    if !same {
        return Err(value_error("person records' columns differ in length"));
    }
    if m.mother.iter().any(|&x| x >= n as i64) {
        return Err(value_error("a mother id is not a person"));
    }
    Ok(m)
}

fn times(d: &Bound<'_, PyDict>, people: usize) -> PyResult<Times> {
    let t = Times {
        birth: floats(d, "birth")?,
        entry: floats(d, "entry")?,
        exit: floats(d, "exit")?,
    };
    if [t.birth.len(), t.entry.len(), t.exit.len()]
        .iter()
        .any(|&l| l != people)
    {
        return Err(value_error("times and person records differ in length"));
    }
    Ok(t)
}

fn times_dict(py: Python<'_>, t: Times) -> PyResult<Bound<'_, PyDict>> {
    let d = PyDict::new(py);
    d.set_item("birth", arr1(py, t.birth))?;
    d.set_item("entry", arr1(py, t.entry))?;
    d.set_item("exit", arr1(py, t.exit))?;
    Ok(d)
}

fn i64s(py: Python<'_>, v: Vec<usize>) -> Bound<'_, PyArray1<i64>> {
    v.into_iter()
        .map(|x| x as i64)
        .collect::<Vec<i64>>()
        .into_pyarray(py)
}

/// `seeds(seed, run)`: the seeds `(dates, fieldwork)` of the random streams for observing
/// replicate `run` (was `observation.seeds`, which gave numpy generators).
#[pyfunction]
fn seeds(seed: u64, run: usize) -> (u64, u64) {
    hdss::seeds(seed, run)
}

/// `event_times(micro, params, horizon, seed)`: exact times, a dict of `birth`, `entry`, `exit`
/// (years since the start; exit NaN while still there), for a run of `horizon` years (was
/// `observation.event_times`).
#[pyfunction]
fn event_times<'py>(
    py: Python<'py>,
    micro_d: &Bound<'py, PyDict>,
    params: &Bound<'py, PyDict>,
    horizon: f64,
    seed: u64,
) -> PyResult<Bound<'py, PyDict>> {
    let m = micro(micro_d)?;
    let sch = schedules(params)?;
    if m.sex.iter().any(|&s| s > 1) {
        return Err(value_error("sex must be 0 (female) or 1 (male)"));
    }
    let groups = sch.fx.len();
    if groups == 0 || sch.mx.iter().any(|r| r.len() != groups) {
        return Err(value_error(
            "mx and fx must have the same, positive number of age groups",
        ));
    }
    if m.birth.iter().any(|&b| i64::from(b) < -(groups as i64)) {
        return Err(value_error(
            "a birth interval is before the oldest age group's",
        ));
    }
    let late = |v: &[i32], birth: &[i32]| v.iter().zip(birth).any(|(&x, &b)| x >= 0 && x < b);
    if late(&m.entry_int, &m.birth) || late(&m.exit_int, &m.birth) {
        return Err(value_error(
            "someone enters or leaves before their birth interval",
        ));
    }
    let steps = horizon / sch.n as f64;
    if !(0.0..=1e6).contains(&steps) {
        return Err(value_error("horizon must be the run's length in years"));
    }
    let t = py.allow_threads(|| {
        let mut rng = Rng::new(seed);
        dates::event_times(
            &m,
            sch.n as f64,
            &sch.mx,
            &sch.fx,
            steps.round() as usize,
            &mut rng,
        )
    });
    times_dict(py, t)
}

/// `observe(times, micro, horizon, seed, rounds_per_year=2, round_months=3.0,
/// found=(0.90, 0.98))`: the fieldwork, a dict as the Python's (was `observation.observe`).
#[pyfunction]
#[pyo3(signature = (times_d, micro_d, horizon, seed, rounds_per_year=2.0, round_months=3.0, found=(0.90, 0.98)))]
#[allow(clippy::too_many_arguments)]
fn observe<'py>(
    py: Python<'py>,
    times_d: &Bound<'py, PyDict>,
    micro_d: &Bound<'py, PyDict>,
    horizon: f64,
    seed: u64,
    rounds_per_year: f64,
    round_months: f64,
    found: (f64, f64),
) -> PyResult<Bound<'py, PyDict>> {
    let m = micro(micro_d)?;
    let t = times(times_d, m.len())?;
    let positive = |x: f64| x > 0.0; // false for NaN
    if !positive(rounds_per_year) || !positive(round_months) || horizon.is_nan() || horizon < 0.0 {
        return Err(value_error(
            "rounds per year, months per round and the horizon must be positive",
        ));
    }
    let how = Fieldwork {
        rounds_per_year,
        round_months,
        found,
    };
    let ob = py.allow_threads(|| {
        let mut rng = Rng::new(seed);
        fieldwork::observe(&t, &m, horizon, &mut rng, &how)
    });
    observation_dict(py, ob)
}

fn observation_dict(py: Python<'_>, ob: Observation) -> PyResult<Bound<'_, PyDict>> {
    let d = PyDict::new(py);
    d.set_item("cycle", ob.cycle)?;
    d.set_item("fieldwork", ob.fieldwork)?;
    d.set_item("horizon_day", ob.horizon_day)?;
    let r = ob.rounds;
    let rounds = PyDict::new(py);
    rounds.set_item("round", i64s(py, (0..r.start_day.len()).collect()))?;
    rounds.set_item("start_day", arr1(py, r.start_day))?;
    rounds.set_item("end_day", arr1(py, r.end_day))?;
    rounds.set_item("found_rate", arr1(py, r.found_rate))?;
    rounds.set_item("visited", r.visited.into_pyarray(py))?;
    rounds.set_item("found", r.found.into_pyarray(py))?;
    rounds.set_item("deaths_recorded", r.deaths_recorded.into_pyarray(py))?;
    rounds.set_item("moves_recorded", r.moves_recorded.into_pyarray(py))?;
    d.set_item("rounds", rounds)?;
    d.set_item("registered", ob.registered.into_pyarray(py))?;
    d.set_item("from_birth", ob.from_birth.into_pyarray(py))?;
    d.set_item("enroll", arr1(py, ob.enroll))?;
    d.set_item("obs_start", arr1(py, ob.obs_start))?;
    d.set_item("obs_end", arr1(py, ob.obs_end))?;
    d.set_item("death_known", ob.death_known.into_pyarray(py))?;
    d.set_item("death_rec", arr1(py, ob.death_rec))?;
    d.set_item("move_known", ob.move_known.into_pyarray(py))?;
    d.set_item("move_rec", arr1(py, ob.move_rec))?;
    d.set_item("n_visits", ob.n_visits.into_pyarray(py))?;
    let a = ob.attempts;
    let attempts = PyDict::new(py);
    attempts.set_item("pid", i64s(py, a.pid))?;
    attempts.set_item("round", i64s(py, a.round))?;
    attempts.set_item("day", arr1(py, a.day))?;
    attempts.set_item("hit", a.hit.into_pyarray(py))?;
    attempts.set_item("dead", a.dead.into_pyarray(py))?;
    attempts.set_item("gone", a.gone.into_pyarray(py))?;
    d.set_item("attempts", attempts)?;
    let v = ob.visits;
    let visits = PyDict::new(py);
    visits.set_item("pid", i64s(py, v.pid))?;
    visits.set_item("day", arr1(py, v.day))?;
    let result: Vec<i8> = v.result.into_iter().map(|x| x as i8).collect();
    visits.set_item("result", result.into_pyarray(py))?;
    d.set_item("visits", visits)?;
    Ok(d)
}

/// The parts of an observation dict that rates and counts need.
struct ObservedCols {
    registered: Vec<bool>,
    from_birth: Vec<bool>,
    obs_start: Vec<f64>,
    obs_end: Vec<f64>,
    death_known: Vec<bool>,
}

impl ObservedCols {
    fn from_dict(d: &Bound<'_, PyDict>, people: usize) -> PyResult<Self> {
        let o = ObservedCols {
            registered: bools(d, "registered")?,
            from_birth: bools(d, "from_birth")?,
            obs_start: floats(d, "obs_start")?,
            obs_end: floats(d, "obs_end")?,
            death_known: bools(d, "death_known")?,
        };
        let lens = [
            o.registered.len(),
            o.from_birth.len(),
            o.obs_start.len(),
            o.obs_end.len(),
            o.death_known.len(),
        ];
        if lens.iter().any(|&l| l != people) {
            return Err(value_error(
                "observation and person records differ in length",
            ));
        }
        Ok(o)
    }

    fn view(&self) -> analysis::Observed<'_> {
        analysis::Observed {
            registered: &self.registered,
            from_birth: &self.from_birth,
            obs_start: &self.obs_start,
            obs_end: &self.obs_end,
            death_known: &self.death_known,
        }
    }
}

/// `rates(times, obs, micro, params, horizon)`: `{"true": …, "obs": …}`, each a dict of `E`,
/// `D` (2, G), `B` (G), `mx` (2, G), `fx` (G) (was `observation.rates`).
#[pyfunction]
fn rates<'py>(
    py: Python<'py>,
    times_d: &Bound<'py, PyDict>,
    obs: &Bound<'py, PyDict>,
    micro_d: &Bound<'py, PyDict>,
    params: &Bound<'py, PyDict>,
    horizon: f64,
) -> PyResult<Bound<'py, PyDict>> {
    let m = micro(micro_d)?;
    let t = times(times_d, m.len())?;
    let o = ObservedCols::from_dict(obs, m.len())?;
    let sch = schedules(params)?;
    let (truth, seen) = analysis::rates(&t, &o.view(), &m, sch.n as f64, sch.groups(), horizon);
    let d = PyDict::new(py);
    for (name, r) in [("true", truth), ("obs", seen)] {
        let x = PyDict::new(py);
        x.set_item("E", sex_arr(py, &r.e)?)?;
        x.set_item("D", sex_arr(py, &r.d)?)?;
        x.set_item("B", arr1(py, r.b))?;
        x.set_item("mx", sex_arr(py, &r.mx)?)?;
        x.set_item("fx", arr1(py, r.fx))?;
        d.set_item(name, x)?;
    }
    Ok(d)
}

/// `population_over_time(times, obs, horizon, step=0.25)`: `(t, present, observed)` on a grid
/// of years (was `observation.population_over_time`).
#[pyfunction]
#[pyo3(signature = (times_d, obs, horizon, step=0.25))]
#[allow(clippy::type_complexity)]
fn population_over_time<'py>(
    py: Python<'py>,
    times_d: &Bound<'py, PyDict>,
    obs: &Bound<'py, PyDict>,
    horizon: f64,
    step: f64,
) -> PyResult<(
    Bound<'py, PyArray1<f64>>,
    Bound<'py, PyArray1<i64>>,
    Bound<'py, PyArray1<i64>>,
)> {
    if step.is_nan() || step <= 0.0 {
        return Err(value_error("step must be positive"));
    }
    let people = get(times_d, "entry")?.extract::<In1>()?.as_array().len();
    let t = times(times_d, people)?;
    let o = ObservedCols::from_dict(obs, people)?;
    let (grid, present, observed) = analysis::population_over_time(&t, &o.view(), horizon, step);
    Ok((
        arr1(py, grid),
        present.into_pyarray(py),
        observed.into_pyarray(py),
    ))
}

/// `horizon_years(counts, n)`: years actually simulated by one run, from its counts (T+1, 2, G)
/// (was `observation.horizon_years`).
#[pyfunction]
fn horizon_years(counts: In3<'_>, n: f64) -> PyResult<f64> {
    Ok(analysis::horizon_years(&by_time(&counts)?, n))
}

// ---------------------------------------------------------------------- the household HDSS

type IntRows<'py> = PyArrayLike2<'py, i64, AllowTypeChange>;

/// Rows of `W` integers from `d[key]` (a (k, W) array; absent or None: no rows).
fn int_rows<const W: usize>(d: &Bound<'_, PyDict>, key: &str) -> PyResult<Vec<[i64; W]>> {
    let Some(v) = get_opt(d, key)? else {
        return Ok(Vec::new());
    };
    let a = v.extract::<IntRows>()?;
    let a = a.as_array();
    if a.nrows() > 0 && a.ncols() != W {
        return Err(value_error(format!(
            "{key}: expected {W} columns, got {}",
            a.ncols()
        )));
    }
    Ok(a.outer_iter()
        .map(|r| std::array::from_fn(|j| r[j]))
        .collect())
}

/// A run's record as plain arrays: the dict `spehs_hdss.record(sim)` makes.
struct RecordCols {
    horizon: f64,
    mother: Vec<i64>,
    dob: Vec<f64>,
    sex: Vec<i64>,
    hiv: Vec<bool>,
    doi: Vec<f64>,
    cause: Vec<i64>,
    h_pos: Vec<f64>,
    h_start: Vec<f64>,
    h_end: Vec<f64>,
    h_start_ev: Vec<i64>,
    persons0: Vec<i64>,
    hh0: Vec<i64>,
    status0: Vec<i64>,
    households0: Vec<i64>,
    ev_type: Vec<i64>,
    ev_time: Vec<f64>,
    moves: Vec<[i64; 4]>,
    roles: Vec<[i64; 3]>,
}

impl RecordCols {
    fn from_dict(d: &Bound<'_, PyDict>) -> PyResult<Self> {
        let r = RecordCols {
            horizon: get(d, "horizon")?.extract()?,
            mother: ints(d, "mother")?,
            dob: floats(d, "dob")?,
            sex: ints(d, "sex")?,
            hiv: bools(d, "hiv")?,
            doi: floats(d, "doi")?,
            cause: ints(d, "cause")?,
            h_pos: floats(d, "h_pos")?,
            h_start: floats(d, "h_start")?,
            h_end: floats(d, "h_end")?,
            h_start_ev: ints(d, "h_start_ev")?,
            persons0: ints(d, "persons0")?,
            hh0: ints(d, "hh0")?,
            status0: ints(d, "status0")?,
            households0: ints(d, "households0")?,
            ev_type: ints(d, "ev_type")?,
            ev_time: floats(d, "ev_time")?,
            moves: int_rows(d, "moves")?,
            roles: int_rows(d, "roles")?,
        };
        r.view().check().map_err(value_error)?;
        Ok(r)
    }

    fn view(&self) -> households::Record<'_> {
        households::Record {
            horizon: self.horizon,
            mother: &self.mother,
            dob: &self.dob,
            sex: &self.sex,
            hiv: &self.hiv,
            doi: &self.doi,
            cause: &self.cause,
            h_pos: &self.h_pos,
            h_start: &self.h_start,
            h_end: &self.h_end,
            h_start_ev: &self.h_start_ev,
            persons0: &self.persons0,
            hh0: &self.hh0,
            status0: &self.status0,
            households0: &self.households0,
            ev_type: &self.ev_type,
            ev_time: &self.ev_time,
            moves: &self.moves,
            roles: &self.roles,
        }
    }
}

/// `d[key]` as a double, or `default` when absent.
fn f64_or(d: &Bound<'_, PyDict>, key: &str, default: f64) -> PyResult<f64> {
    get_opt(d, key)?.map_or(Ok(default), |v| v.extract())
}

/// `d[key]`'s truth, or `default` when absent.
fn bool_or(d: &Bound<'_, PyDict>, key: &str, default: bool) -> PyResult<bool> {
    get_opt(d, key)?.map_or(Ok(default), |v| v.is_truthy())
}

/// Serosurvey settings from a dict with the fields of `hdss.Serosurvey` (None: the defaults).
fn serosurvey(d: Option<&Bound<'_, PyDict>>) -> PyResult<households::Serosurvey> {
    let x = households::Serosurvey::default();
    let Some(d) = d else { return Ok(x) };
    Ok(households::Serosurvey {
        // the Python's int(every): toward zero
        every: f64_or(d, "every", x.every as f64)?.trunc() as i64,
        offset: f64_or(d, "offset", x.offset)?,
        min_age: f64_or(d, "min_age", x.min_age)?,
        max_age: f64_or(d, "max_age", x.max_age)?,
        consent: f64_or(d, "consent", x.consent)?,
        sensitivity: f64_or(d, "sensitivity", x.sensitivity)?,
        specificity: f64_or(d, "specificity", x.specificity)?,
        enabled: bool_or(d, "enabled", x.enabled)?,
    })
}

/// Verbal autopsy settings from a dict with the fields of `hdss.VerbalAutopsy`.
fn verbal_autopsy(d: Option<&Bound<'_, PyDict>>) -> PyResult<households::VerbalAutopsy> {
    let x = households::VerbalAutopsy::default();
    let Some(d) = d else { return Ok(x) };
    Ok(households::VerbalAutopsy {
        completion: f64_or(d, "completion", x.completion)?,
        sensitivity: f64_or(d, "sensitivity", x.sensitivity)?,
        specificity: f64_or(d, "specificity", x.specificity)?,
        enabled: bool_or(d, "enabled", x.enabled)?,
    })
}

fn dict_of<'py>(
    py: Python<'py>,
    items: Vec<(&str, Bound<'py, PyAny>)>,
) -> PyResult<Bound<'py, PyDict>> {
    let d = PyDict::new(py);
    for (k, v) in items {
        d.set_item(k, v)?;
    }
    Ok(d)
}

fn ia(py: Python<'_>, v: Vec<i64>) -> Bound<'_, PyAny> {
    v.into_pyarray(py).into_any()
}

fn fa(py: Python<'_>, v: Vec<f64>) -> Bound<'_, PyAny> {
    v.into_pyarray(py).into_any()
}

fn ba(py: Python<'_>, v: Vec<bool>) -> Bound<'_, PyAny> {
    v.into_pyarray(py).into_any()
}

fn residences_dict(py: Python<'_>, r: households::Residences) -> PyResult<Bound<'_, PyDict>> {
    dict_of(
        py,
        vec![
            ("pid", ia(py, r.pid)),
            ("hh", ia(py, r.hh)),
            ("start", fa(py, r.start)),
            ("start_ev", ia(py, r.start_ev)),
            ("end", fa(py, r.end)),
            ("end_ev", ia(py, r.end_ev)),
            ("start_init", ba(py, r.start_init)),
        ],
    )
}

fn episodes_items(
    py: Python<'_>,
    e: households::Episodes,
) -> Vec<(&'static str, Bound<'_, PyAny>)> {
    vec![
        ("pid", ia(py, e.pid)),
        ("start", fa(py, e.start)),
        ("start_ev", ia(py, e.start_ev)),
        ("end", fa(py, e.end)),
        ("end_ev", ia(py, e.end_ev)),
        ("end_kind", ia(py, e.end_kind)),
        ("start_init", ba(py, e.start_init)),
    ]
}

/// The observation as a dict with the keys of `hdss.observe`'s (without its `sero` and
/// `va_settings`), plus `draws` (uniforms used) and `passes` (the babies' fixed point).
fn households_dict(
    py: Python<'_>,
    ob: households::HouseholdObservation,
    draws: usize,
) -> PyResult<Bound<'_, PyDict>> {
    let v = ob.visits;
    let visits = dict_of(
        py,
        vec![
            ("hh", ia(py, v.hh)),
            ("round", ia(py, v.round)),
            ("t", fa(py, v.t)),
            ("found", ba(py, v.found)),
        ],
    )?;
    let o = ob.obs;
    let obs = dict_of(
        py,
        vec![
            ("pid", ia(py, o.pid)),
            ("visit", ia(py, o.visit)),
            ("t", fa(py, o.t)),
            ("ep", ia(py, o.ep)),
            ("res", ia(py, o.res)),
        ],
    )?;
    let x = ob.episode_obs;
    let mut items = episodes_items(py, ob.episodes);
    items.extend([
        ("n_obs", ia(py, x.n_obs)),
        ("first_o", fa(py, x.first_o)),
        ("last_o", fa(py, x.last_o)),
        ("first_v", ia(py, x.first_v)),
        ("last_v", ia(py, x.last_v)),
        ("from_birth", ba(py, x.from_birth)),
        ("death_rec", ba(py, x.death_rec)),
        ("death_v", ia(py, x.death_v)),
        ("out_rec", ba(py, x.out_rec)),
        ("out_v", ia(py, x.out_v)),
        ("notice_v", ia(py, x.notice_v)),
        ("report_v", ia(py, x.report_v)),
        ("period", ia(py, x.period)),
        ("registered", ba(py, x.registered)),
        ("end_hh", ia(py, x.end_hh)),
        ("start_kind", ia(py, x.start_kind)),
    ]);
    let episodes = dict_of(py, items)?;
    let p = ob.periods;
    let periods = dict_of(
        py,
        vec![
            ("pid", ia(py, p.pid)),
            ("start", fa(py, p.start)),
            ("end", fa(py, p.end)),
            ("death", ba(py, p.death)),
            ("out", ba(py, p.out)),
            ("stop_kind", ia(py, p.stop_kind)),
            ("stop_v", ia(py, p.stop_v)),
            ("from_birth", ba(py, p.from_birth)),
            ("start_kind", ia(py, p.start_kind)),
            ("first_ep", ia(py, p.first_ep)),
            ("last_ep", ia(py, p.last_ep)),
        ],
    )?;
    let t = ob.tests;
    let tests = dict_of(
        py,
        vec![
            ("pid", ia(py, t.pid)),
            ("visit", ia(py, t.visit)),
            ("t", fa(py, t.t)),
            ("result", t.result.into_pyarray(py).into_any()),
            ("true", ba(py, t.truth)),
        ],
    )?;
    // the causes as the Python's object array of "AIDS", "Other" and ""
    let names: [PyObject; 3] =
        ["", "AIDS", "Other"].map(|s| s.into_pyobject(py).unwrap().into_any().unbind());
    let a = ob.va;
    let cause: Vec<PyObject> = a
        .cause
        .iter()
        .map(|&c| names[c as usize].clone_ref(py))
        .collect();
    let va = dict_of(
        py,
        vec![
            ("period", ia(py, a.period)),
            ("done", ba(py, a.done)),
            ("cause", PyArray1::from_vec(py, cause).into_any()),
            ("true_aids", ba(py, a.true_aids)),
        ],
    )?;
    let d = PyDict::new(py);
    d.set_item("tests", tests)?;
    d.set_item("va", va)?;
    d.set_item("cycle", ob.cycle)?;
    d.set_item("fieldwork", ob.fieldwork)?;
    d.set_item("horizon", ob.horizon)?;
    d.set_item("p_round", arr1(py, ob.p_round))?;
    d.set_item("visits", visits)?;
    d.set_item("obs", obs)?;
    d.set_item("episodes", episodes)?;
    d.set_item("periods", periods)?;
    d.set_item("residences", residences_dict(py, ob.residences)?)?;
    d.set_item("silent_babies", ob.silent_babies)?;
    d.set_item("passes", ob.passes)?;
    d.set_item("draws", draws)?;
    Ok(d)
}

/// `observe_households(record, rounds_per_year=2, round_months=3.0, found=(0.90, 0.98),
/// sero=None, va=None, seed=None, uniforms=None)`: the SPEHS tab's household HDSS on a run's
/// record (the dict of `spehs_hdss.record`), a dict with the keys of `hdss.observe`'s (was
/// `spehs/hdss.py` `observe`; the reference now, with the fixes listed in the `hdss` crate's
/// `households` module). `sero`, `va`: dicts of the fields of `hdss.Serosurvey` and
/// `hdss.VerbalAutopsy` (None: their defaults). The uniforms: `seed` (the workspace's
/// generator) or `uniforms`, numbers consumed in the module's order (an error if too few).
#[pyfunction]
#[pyo3(signature = (record, rounds_per_year=2.0, round_months=3.0, found=(0.90, 0.98), sero=None, va=None, seed=None, uniforms=None))]
#[allow(clippy::too_many_arguments)]
fn observe_households<'py>(
    py: Python<'py>,
    record: &Bound<'py, PyDict>,
    rounds_per_year: f64,
    round_months: f64,
    found: (f64, f64),
    sero: Option<&Bound<'py, PyDict>>,
    va: Option<&Bound<'py, PyDict>>,
    seed: Option<u64>,
    uniforms: Option<In1<'py>>,
) -> PyResult<Bound<'py, PyDict>> {
    let rec = RecordCols::from_dict(record)?;
    let positive = |x: f64| x > 0.0; // false for NaN
    if !positive(rounds_per_year) || !positive(round_months) || !rec.horizon.is_finite() {
        return Err(value_error(
            "rounds per year and months per round must be positive, the horizon finite",
        ));
    }
    let how = Fieldwork {
        rounds_per_year,
        round_months,
        found,
    };
    let (s, v) = (serosurvey(sero)?, verbal_autopsy(va)?);
    let (ob, draws) = match (seed, uniforms) {
        (Some(seed), None) => py.allow_threads(|| {
            let mut rng = Rng::new(seed);
            let ob = households::observe(&rec.view(), &how, &s, &v, &mut rng);
            ob.map(|o| (o, rng.draws() as usize))
        }),
        (None, Some(u)) => {
            let u = vec1(&u);
            let (ob, used, short) = py.allow_threads(|| {
                let mut g = households::Given::new(&u);
                let ob = households::observe(&rec.view(), &how, &s, &v, &mut g);
                (ob, g.used(), g.short())
            });
            if short {
                return Err(value_error(format!(
                    "{} uniforms given, {used} needed",
                    u.len()
                )));
            }
            ob.map(|o| (o, used))
        }
        _ => return Err(value_error("give one of seed and uniforms")),
    }
    .map_err(value_error)?;
    households_dict(py, ob, draws)
}

fn rates_dict(py: Python<'_>, r: analysis::Rates) -> PyResult<Bound<'_, PyDict>> {
    let d = PyDict::new(py);
    d.set_item("E", sex_arr(py, &r.e)?)?;
    d.set_item("D", sex_arr(py, &r.d)?)?;
    // the Python's births are counts (np.bincount)
    let b: Vec<i64> = r.b.iter().map(|&x| x as i64).collect();
    d.set_item("B", b.into_pyarray(py))?;
    d.set_item("mx", sex_arr(py, &r.mx)?)?;
    d.set_item("fx", arr1(py, r.fx))?;
    Ok(d)
}

fn group_count(g: usize) -> PyResult<usize> {
    if g == 0 {
        Err(value_error("there must be at least one age group"))
    } else {
        Ok(g)
    }
}

/// `observed_rates_households(record, ob, n, G)`: rates from an observation's periods (dict of
/// `E`, `D` (2, G), `B` (G), `mx` (2, G), `fx` (G)) (was `spehs/hdss.py` `observed_rates`).
/// Reads `ob["periods"]` (pid, start, end, death) and `ob["episodes"]` (pid, start,
/// from_birth), so it takes the Python's observation or the Rust's.
#[pyfunction]
#[pyo3(name = "observed_rates_households")]
fn observed_rates_households<'py>(
    py: Python<'py>,
    record: &Bound<'py, PyDict>,
    ob: &Bound<'py, PyDict>,
    n: f64,
    g: usize,
) -> PyResult<Bound<'py, PyDict>> {
    let rec = RecordCols::from_dict(record)?;
    let g = group_count(g)?;
    let per = get(ob, "periods")?.downcast_into::<PyDict>()?;
    let ep = get(ob, "episodes")?.downcast_into::<PyDict>()?;
    let (pid, start, end, death) = (
        ints(&per, "pid")?,
        floats(&per, "start")?,
        floats(&per, "end")?,
        bools(&per, "death")?,
    );
    let (ep_pid, ep_start, from_birth) = (
        ints(&ep, "pid")?,
        floats(&ep, "start")?,
        bools(&ep, "from_birth")?,
    );
    let n_p = pid.len();
    let n_e = ep_pid.len();
    let people = rec.mother.len() as i64;
    if start.len() != n_p || end.len() != n_p || death.len() != n_p {
        return Err(value_error("the periods' columns differ in length"));
    }
    if ep_start.len() != n_e || from_birth.len() != n_e {
        return Err(value_error("the episodes' columns differ in length"));
    }
    if pid.iter().chain(&ep_pid).any(|&p| p < 0 || p >= people) {
        return Err(value_error("a period's person is not in the record"));
    }
    if (0..n_e).any(|e| from_birth[e] && rec.mother[ep_pid[e] as usize] < 0) {
        return Err(value_error("a baby observed from birth has no mother"));
    }
    let view = households::ObservedPeriods {
        pid: &pid,
        start: &start,
        end: &end,
        death: &death,
        ep_pid: &ep_pid,
        ep_start: &ep_start,
        from_birth: &from_birth,
    };
    let r = households::observed_rates(&rec.view(), &view, n, g);
    rates_dict(py, r)
}

/// `true_rates_households(record, n, G)`: rates from the complete record (was
/// `spehs/history.py` `true_rates`; births now counted per baby).
#[pyfunction]
fn true_rates_households<'py>(
    py: Python<'py>,
    record: &Bound<'py, PyDict>,
    n: f64,
    g: usize,
) -> PyResult<Bound<'py, PyDict>> {
    let rec = RecordCols::from_dict(record)?;
    let g = group_count(g)?;
    let r = py.allow_threads(|| households::true_rates(&rec.view(), n, g));
    rates_dict(py, r)
}

/// `rounds_summary_households(ob)`: per round, a dict as `hdss.rounds_summary` returns (was
/// `spehs/hdss.py` `rounds_summary`).
#[pyfunction]
fn rounds_summary_households<'py>(
    py: Python<'py>,
    ob: &Bound<'py, PyDict>,
) -> PyResult<Bound<'py, PyDict>> {
    let p_round = vec1(&get(ob, "p_round")?.extract::<In1>()?);
    let cycle: f64 = get(ob, "cycle")?.extract()?;
    let fieldwork: f64 = get(ob, "fieldwork")?.extract()?;
    let v = get(ob, "visits")?.downcast_into::<PyDict>()?;
    let o = get(ob, "obs")?.downcast_into::<PyDict>()?;
    let (v_round, v_found, o_visit) = (ints(&v, "round")?, bools(&v, "found")?, ints(&o, "visit")?);
    if v_found.len() != v_round.len() {
        return Err(value_error("the visits' columns differ in length"));
    }
    if o_visit
        .iter()
        .any(|&i| i < 0 || i as usize >= v_round.len())
    {
        return Err(value_error("an observation's visit is out of range"));
    }
    let s = households::rounds_summary(&p_round, cycle, fieldwork, &v_round, &v_found, &o_visit);
    dict_of(
        py,
        vec![
            ("round", ia(py, (0..p_round.len() as i64).collect())),
            ("start", fa(py, s.start)),
            ("end", fa(py, s.end)),
            ("found_rate", fa(py, s.found_rate)),
            ("households_visited", ia(py, s.households_visited)),
            ("households_found", ia(py, s.households_found)),
            ("people_observed", ia(py, s.people_observed)),
        ],
    )
}

/// `history_households(record)`: the record's views, a dict of `households` (the record's,
/// `history.record_households`), `moves` (`history.moves`), `residences`
/// (`history.residences`) and `episodes` (`history.area_episodes`).
#[pyfunction]
fn history_households<'py>(
    py: Python<'py>,
    record: &Bound<'py, PyDict>,
) -> PyResult<Bound<'py, PyDict>> {
    let rec = RecordCols::from_dict(record)?;
    let r = rec.view();
    let hhs = households::record_households(&r);
    let mv = households::moves(&r);
    let rs = households::residences(&mv);
    let ep = households::area_episodes(&mv, r.ev_type);
    let moves = dict_of(
        py,
        vec![
            ("ev", ia(py, mv.ev)),
            ("pid", ia(py, mv.pid)),
            ("frm", ia(py, mv.frm)),
            ("to", ia(py, mv.to)),
            ("t", fa(py, mv.t)),
            ("init", ba(py, mv.init)),
        ],
    )?;
    dict_of(
        py,
        vec![
            ("households", ia(py, hhs)),
            ("moves", moves.into_any()),
            ("residences", residences_dict(py, rs)?.into_any()),
            ("episodes", dict_of(py, episodes_items(py, ep))?.into_any()),
        ],
    )
}
