//! `spehs_rs.spehr`: the `spehr` crate, the SPEHR databases of a SPEHS run (was the app's
//! `spehs/output.py` `build_truth`, `build_observed` and `rounds_table`, with the tables of
//! `spehs/spehr.py`). The app's helper `apps/teaching/app/popsims/spehs_spehr.py` extracts the run's
//! arrays (`record`) and returns what the Python returned.
//!
//! `analyse` (module `spehr_analysis`) runs the SPEHR analyses in Rust, written from the
//! specification to audit the SQL.
//!
//! Tables come back as the Python's: a dict of tables, each a dict of numpy columns (int64,
//! float64, object arrays of str, datetime64[s]), the metadata tables first, then the data
//! tables, in the Python's order.

use std::collections::HashMap;

use numpy::datetime::{Datetime, units};
use numpy::{AllowTypeChange, IntoPyArray, PyArray1, PyArrayLike1, PyArrayLike2};
use pyo3::prelude::*;
use pyo3::types::{PyDict, PyString};

use crate::convert::*;
use hdss::households::{self, VA_AIDS, VA_NONE, VA_OTHER};
use spehr::input::{Autopsies, Episodes, Observations, Periods, Residences, Tests, Visits};
use spehr::schema::{DATA_COLUMNS, MetaColumn, meta_tables};
use spehr::{Observed, Record, RoundsTable, StateIds, Tables, Text};

/// Registers the functions.
pub fn register(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(build_truth, m)?)?;
    m.add_function(wrap_pyfunction!(build_observed, m)?)?;
    m.add_function(wrap_pyfunction!(twin_truth, m)?)?;
    m.add_function(wrap_pyfunction!(twin_observed, m)?)?;
    m.add_function(wrap_pyfunction!(rounds_table, m)?)?;
    m.add_function(wrap_pyfunction!(timestamps, m)?)?;
    m.add_function(wrap_pyfunction!(parse_date, m)?)?;
    m.add_function(wrap_pyfunction!(crate::spehr_analysis::analyse, m)?)?;
    Ok(())
}

// ---------------------------------------------------------------------------------- input

type Ints<'py> = PyArrayLike1<'py, i64, AllowTypeChange>;
type Bools<'py> = PyArrayLike1<'py, bool, AllowTypeChange>;
type IntRows<'py> = PyArrayLike2<'py, i64, AllowTypeChange>;

fn ints(d: &Bound<'_, PyDict>, key: &str) -> PyResult<Vec<i64>> {
    let a = get(d, key)?.extract::<Ints>()?;
    Ok(a.as_array().iter().cloned().collect())
}

fn floats(d: &Bound<'_, PyDict>, key: &str) -> PyResult<Vec<f64>> {
    Ok(vec1(&get(d, key)?.extract::<In1>()?))
}

fn bools(d: &Bound<'_, PyDict>, key: &str) -> PyResult<Vec<bool>> {
    let a = get(d, key)?.extract::<Bools>()?;
    Ok(a.as_array().iter().cloned().collect())
}

fn sub<'py>(d: &Bound<'py, PyDict>, key: &str) -> PyResult<Bound<'py, PyDict>> {
    Ok(get(d, key)?.downcast_into::<PyDict>()?)
}

/// Rows of `W` integers from `d[key]`, a (k, W) array.
fn int_rows<const W: usize>(d: &Bound<'_, PyDict>, key: &str) -> PyResult<Vec<[i64; W]>> {
    let a = get(d, key)?.extract::<IntRows>()?;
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

/// A run's record as plain arrays: the dict `spehs_spehr.record(sim)` makes (the household
/// HDSS's record, with roles, and the rest the tables need).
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
    sex_drive: Vec<i64>,
    circ: Vec<i64>,
    father: Vec<i64>,
    entry: Vec<i64>,
    h_end_ev: Vec<i64>,
    u_female: Vec<i64>,
    u_male: Vec<i64>,
    u_type: Vec<i64>,
    u_start: Vec<f64>,
    u_end: Vec<f64>,
    u_end_type: Vec<i64>,
    u_start_ev: Vec<i64>,
    pregnancies: usize,
    uevents: Vec<[i64; 3]>,
    ev_cause: Vec<[i64; 2]>,
    ev_pregnancy: Vec<[i64; 3]>,
    n_persons0: usize,
    unions0: Vec<i64>,
    pregnancies0: Vec<i64>,
    hiv0: Vec<i64>,
    e_person: Vec<i64>,
    e_partner_id: Vec<i64>,
    e_start: Vec<f64>,
    e_end: Vec<f64>,
    e_end_type: Vec<i64>,
    m_child: Vec<i64>,
    m_mother: Vec<i64>,
    m_mother_id: Vec<i64>,
    m_died: Vec<f64>,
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
            sex_drive: ints(d, "sex_drive")?,
            circ: ints(d, "circ")?,
            father: ints(d, "father")?,
            entry: ints(d, "entry")?,
            h_end_ev: ints(d, "h_end_ev")?,
            u_female: ints(d, "u_female")?,
            u_male: ints(d, "u_male")?,
            u_type: ints(d, "u_type")?,
            u_start: floats(d, "u_start")?,
            u_end: floats(d, "u_end")?,
            u_end_type: ints(d, "u_end_type")?,
            u_start_ev: ints(d, "u_start_ev")?,
            pregnancies: get(d, "pregnancies")?.extract()?,
            uevents: int_rows(d, "uevents")?,
            ev_cause: int_rows(d, "ev_cause")?,
            ev_pregnancy: int_rows(d, "ev_pregnancy")?,
            n_persons0: get(d, "n_persons0")?.extract()?,
            unions0: ints(d, "unions0")?,
            pregnancies0: ints(d, "pregnancies0")?,
            hiv0: ints(d, "hiv0")?,
            e_person: ints(d, "e_person")?,
            e_partner_id: ints(d, "e_partner_id")?,
            e_start: floats(d, "e_start")?,
            e_end: floats(d, "e_end")?,
            e_end_type: ints(d, "e_end_type")?,
            m_child: ints(d, "m_child")?,
            m_mother: ints(d, "m_mother")?,
            m_mother_id: ints(d, "m_mother_id")?,
            m_died: floats(d, "m_died")?,
        };
        r.view().check().map_err(value_error)?;
        Ok(r)
    }

    fn view(&self) -> Record<'_> {
        Record {
            base: households::Record {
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
            },
            sex_drive: &self.sex_drive,
            circ: &self.circ,
            father: &self.father,
            entry: &self.entry,
            h_end_ev: &self.h_end_ev,
            u_female: &self.u_female,
            u_male: &self.u_male,
            u_type: &self.u_type,
            u_start: &self.u_start,
            u_end: &self.u_end,
            u_end_type: &self.u_end_type,
            u_start_ev: &self.u_start_ev,
            pregnancies: self.pregnancies,
            uevents: &self.uevents,
            ev_cause: &self.ev_cause,
            ev_pregnancy: &self.ev_pregnancy,
            n_persons0: self.n_persons0,
            unions0: &self.unions0,
            pregnancies0: &self.pregnancies0,
            hiv0: &self.hiv0,
            e_person: &self.e_person,
            e_partner_id: &self.e_partner_id,
            e_start: &self.e_start,
            e_end: &self.e_end,
            e_end_type: &self.e_end_type,
            m_child: &self.m_child,
            m_mother: &self.m_mother,
            m_mother_id: &self.m_mother_id,
            m_died: &self.m_died,
        }
    }
}

/// The parts of an observation dict (`hdss.observe`'s, or `spehs_hdss.observe`'s) the tables
/// need.
struct ObservedCols {
    horizon: f64,
    cycle: f64,
    fieldwork: f64,
    p_round: Vec<f64>,
    v_hh: Vec<i64>,
    v_round: Vec<i64>,
    v_t: Vec<f64>,
    v_found: Vec<bool>,
    o_pid: Vec<i64>,
    o_visit: Vec<i64>,
    o_t: Vec<f64>,
    o_ep: Vec<i64>,
    o_res: Vec<i64>,
    e_start: Vec<f64>,
    e_first_v: Vec<i64>,
    e_report_v: Vec<i64>,
    e_period: Vec<i64>,
    p_pid: Vec<i64>,
    p_end: Vec<f64>,
    p_death: Vec<bool>,
    p_out: Vec<bool>,
    p_stop_kind: Vec<i64>,
    p_stop_v: Vec<i64>,
    p_from_birth: Vec<bool>,
    p_start_kind: Vec<i64>,
    p_first_ep: Vec<i64>,
    t_pid: Vec<i64>,
    t_visit: Vec<i64>,
    t_t: Vec<f64>,
    t_result: Vec<i8>,
    va_done: Vec<bool>,
    va_cause: Vec<u8>,
    r_pid: Vec<i64>,
    r_hh: Vec<i64>,
}

impl ObservedCols {
    /// The columns `rounds_table` reads; the rest empty.
    fn rounds_from_dict(ob: &Bound<'_, PyDict>) -> PyResult<Self> {
        let v = sub(ob, "visits")?;
        let t = sub(ob, "tests")?;
        Ok(ObservedCols {
            horizon: f64::NAN,
            cycle: get(ob, "cycle")?.extract()?,
            fieldwork: get(ob, "fieldwork")?.extract()?,
            p_round: floats(ob, "p_round")?,
            v_hh: Vec::new(),
            v_round: ints(&v, "round")?,
            v_t: Vec::new(),
            v_found: bools(&v, "found")?,
            o_pid: Vec::new(),
            o_visit: ints(&sub(ob, "obs")?, "visit")?,
            o_t: Vec::new(),
            o_ep: Vec::new(),
            o_res: Vec::new(),
            e_start: Vec::new(),
            e_first_v: Vec::new(),
            e_report_v: Vec::new(),
            e_period: Vec::new(),
            p_pid: Vec::new(),
            p_end: Vec::new(),
            p_death: Vec::new(),
            p_out: Vec::new(),
            p_stop_kind: Vec::new(),
            p_stop_v: Vec::new(),
            p_from_birth: Vec::new(),
            p_start_kind: Vec::new(),
            p_first_ep: Vec::new(),
            t_pid: Vec::new(),
            t_visit: ints(&t, "visit")?,
            t_t: Vec::new(),
            t_result: results(&t)?,
            va_done: Vec::new(),
            va_cause: Vec::new(),
            r_pid: Vec::new(),
            r_hh: Vec::new(),
        })
    }

    fn from_dict(ob: &Bound<'_, PyDict>) -> PyResult<Self> {
        let mut x = ObservedCols::rounds_from_dict(ob)?;
        x.horizon = get(ob, "horizon")?.extract()?;
        let v = sub(ob, "visits")?;
        x.v_hh = ints(&v, "hh")?;
        x.v_t = floats(&v, "t")?;
        let o = sub(ob, "obs")?;
        x.o_pid = ints(&o, "pid")?;
        x.o_t = floats(&o, "t")?;
        x.o_ep = ints(&o, "ep")?;
        x.o_res = ints(&o, "res")?;
        let e = sub(ob, "episodes")?;
        x.e_start = floats(&e, "start")?;
        x.e_first_v = ints(&e, "first_v")?;
        x.e_report_v = ints(&e, "report_v")?;
        x.e_period = ints(&e, "period")?;
        let p = sub(ob, "periods")?;
        x.p_pid = ints(&p, "pid")?;
        x.p_end = floats(&p, "end")?;
        x.p_death = bools(&p, "death")?;
        x.p_out = bools(&p, "out")?;
        x.p_stop_kind = ints(&p, "stop_kind")?;
        x.p_stop_v = ints(&p, "stop_v")?;
        x.p_from_birth = bools(&p, "from_birth")?;
        x.p_start_kind = ints(&p, "start_kind")?;
        x.p_first_ep = ints(&p, "first_ep")?;
        let t = sub(ob, "tests")?;
        x.t_pid = ints(&t, "pid")?;
        x.t_t = floats(&t, "t")?;
        let va = sub(ob, "va")?;
        x.va_done = bools(&va, "done")?;
        x.va_cause = get(&va, "cause")?
            .try_iter()?
            .map(|c| -> PyResult<u8> {
                match c?.extract::<String>()?.as_str() {
                    "" => Ok(VA_NONE),
                    "AIDS" => Ok(VA_AIDS),
                    "Other" => Ok(VA_OTHER),
                    s => Err(value_error(format!("unknown VA cause {s:?}"))),
                }
            })
            .collect::<PyResult<_>>()?;
        let r = sub(ob, "residences")?;
        x.r_pid = ints(&r, "pid")?;
        x.r_hh = ints(&r, "hh")?;
        Ok(x)
    }

    fn view(&self) -> Observed<'_> {
        Observed {
            horizon: self.horizon,
            cycle: self.cycle,
            fieldwork: self.fieldwork,
            p_round: &self.p_round,
            visits: Visits {
                hh: &self.v_hh,
                round: &self.v_round,
                t: &self.v_t,
                found: &self.v_found,
            },
            obs: Observations {
                pid: &self.o_pid,
                visit: &self.o_visit,
                t: &self.o_t,
                ep: &self.o_ep,
                res: &self.o_res,
            },
            episodes: Episodes {
                start: &self.e_start,
                first_v: &self.e_first_v,
                report_v: &self.e_report_v,
                period: &self.e_period,
            },
            periods: Periods {
                pid: &self.p_pid,
                end: &self.p_end,
                death: &self.p_death,
                out: &self.p_out,
                stop_kind: &self.p_stop_kind,
                stop_v: &self.p_stop_v,
                from_birth: &self.p_from_birth,
                start_kind: &self.p_start_kind,
                first_ep: &self.p_first_ep,
            },
            tests: Tests {
                pid: &self.t_pid,
                visit: &self.t_visit,
                t: &self.t_t,
                result: &self.t_result,
            },
            va: Autopsies {
                done: &self.va_done,
                cause: &self.va_cause,
            },
            residences: Residences {
                pid: &self.r_pid,
                hh: &self.r_hh,
            },
        }
    }
}

/// Test results: 1 positive, 0 negative, -1 refused.
fn results(t: &Bound<'_, PyDict>) -> PyResult<Vec<i8>> {
    ints(t, "result")?
        .into_iter()
        .map(|r| match r {
            -1..=1 => Ok(r as i8),
            _ => Err(value_error(format!("a test result is {r}"))),
        })
        .collect()
}

fn start_seconds(start_date: &str) -> PyResult<i64> {
    spehr::parse_date(start_date).map_err(value_error)
}

// ---------------------------------------------------------------------------------- output

fn ia(py: Python<'_>, v: Vec<i64>) -> Bound<'_, PyAny> {
    v.into_pyarray(py).into_any()
}

fn fa(py: Python<'_>, v: Vec<f64>) -> Bound<'_, PyAny> {
    v.into_pyarray(py).into_any()
}

/// Seconds since 1970 as numpy `datetime64[s]` (NaT for `spehr::NAT`, numpy's own NaT).
fn dt(py: Python<'_>, v: Vec<i64>) -> Bound<'_, PyAny> {
    let d: Vec<Datetime<units::Seconds>> = v.into_iter().map(Datetime::from).collect();
    d.into_pyarray(py).into_any()
}

/// Object arrays of Python str, each fixed text made once.
struct TextMaker<'py> {
    py: Python<'py>,
    fixed: HashMap<&'static str, PyObject>,
    buf: String,
}

impl<'py> TextMaker<'py> {
    fn new(py: Python<'py>) -> Self {
        TextMaker {
            py,
            fixed: HashMap::new(),
            buf: String::new(),
        }
    }

    fn one(&mut self, t: &Text) -> PyObject {
        use std::fmt::Write;
        match t {
            Text::Fixed(s) => self
                .fixed
                .entry(s)
                .or_insert_with(|| PyString::new(self.py, s).into_any().unbind())
                .clone_ref(self.py),
            Text::Name(..) => {
                self.buf.clear();
                let _ = write!(self.buf, "{t}");
                PyString::new(self.py, &self.buf).into_any().unbind()
            }
        }
    }

    fn array(&mut self, v: &[Text]) -> Bound<'py, PyAny> {
        let objs: Vec<PyObject> = v.iter().map(|t| self.one(t)).collect();
        PyArray1::from_vec(self.py, objs).into_any()
    }

    fn fixed_array(&mut self, v: &[&'static str]) -> Bound<'py, PyAny> {
        let objs: Vec<PyObject> = v.iter().map(|&s| self.one(&Text::Fixed(s))).collect();
        PyArray1::from_vec(self.py, objs).into_any()
    }
}

/// A dict of `table`'s columns, named as `DATA_COLUMNS` names them.
fn data_table<'py>(
    py: Python<'py>,
    table: usize,
    cols: Vec<Bound<'py, PyAny>>,
) -> PyResult<Bound<'py, PyDict>> {
    let (_, names) = DATA_COLUMNS[table];
    debug_assert_eq!(names.len(), cols.len());
    let d = PyDict::new(py);
    for (name, col) in names.iter().zip(cols) {
        d.set_item(*name, col)?;
    }
    Ok(d)
}

/// All tables as the Python's `Builder.tables`: the metadata tables, then the data tables.
fn tables_dict(py: Python<'_>, t: Tables) -> PyResult<Bound<'_, PyDict>> {
    let mut tx = TextMaker::new(py);
    let out = PyDict::new(py);
    for m in meta_tables() {
        let d = PyDict::new(py);
        for (name, col) in m.columns {
            let a = match col {
                MetaColumn::Ints(v) => ia(py, v),
                MetaColumn::OptInts(v) => fa(
                    py,
                    v.into_iter()
                        .map(|x| x.map_or(f64::NAN, |x| x as f64))
                        .collect(),
                ),
                MetaColumn::Texts(v) => tx.fixed_array(&v),
            };
            d.set_item(name, a)?;
        }
        out.set_item(m.name, d)?;
    }
    let s = t.states;
    let e = t.events;
    let i = t.influences;
    let m = t.memberships;
    let tables = [
        vec![ia(py, s.id), ia(py, s.type_id)],
        vec![
            ia(py, e.id),
            ia(py, e.type_id),
            ia(py, e.obs_event),
            dt(py, e.timestamp),
        ],
        vec![
            ia(py, i.type_id),
            ia(py, i.event),
            ia(py, i.state),
            ia(py, i.obs_event),
            ia(py, i.obs_action),
        ],
        vec![
            ia(py, m.collection),
            ia(py, m.membership),
            ia(py, m.member),
            fa(py, m.percent),
            ia(py, m.type_id),
            ia(py, m.obs_event),
        ],
        {
            let a = t.state_numbers;
            vec![
                ia(py, a.id),
                ia(py, a.type_id),
                ia(py, a.attribute),
                ia(py, a.obs_event),
                ia(py, a.value),
            ]
        },
        {
            let a = t.state_texts;
            let v = tx.array(&a.value);
            vec![
                ia(py, a.id),
                ia(py, a.type_id),
                ia(py, a.attribute),
                ia(py, a.obs_event),
                v,
            ]
        },
        {
            let a = t.event_numbers;
            vec![
                ia(py, a.id),
                ia(py, a.type_id),
                ia(py, a.attribute),
                ia(py, a.obs_event),
                ia(py, a.value),
            ]
        },
        {
            let a = t.event_texts;
            let v = tx.array(&a.value);
            vec![
                ia(py, a.id),
                ia(py, a.type_id),
                ia(py, a.attribute),
                ia(py, a.obs_event),
                v,
            ]
        },
    ];
    for (k, cols) in tables.into_iter().enumerate() {
        out.set_item(DATA_COLUMNS[k].0, data_table(py, k, cols)?)?;
    }
    Ok(out)
}

fn states_dict(py: Python<'_>, s: StateIds) -> PyResult<Bound<'_, PyDict>> {
    let d = PyDict::new(py);
    d.set_item("person_state", ia(py, s.person))?;
    d.set_item("household_state", ia(py, s.household))?;
    d.set_item("union_state", ia(py, s.union))?;
    Ok(d)
}

fn a_rounds(py: Python<'_>, t: RoundsTable) -> PyResult<Bound<'_, PyDict>> {
    let r = t.rounds;
    let d = PyDict::new(py);
    d.set_item("Round", ia(py, r.round))?;
    d.set_item("Start_Timestamp", dt(py, t.start_timestamp))?;
    d.set_item("End_Timestamp", dt(py, t.end_timestamp))?;
    d.set_item("Found_Rate", fa(py, r.found_rate))?;
    d.set_item("Households_Visited", ia(py, r.households_visited))?;
    d.set_item("Households_Found", ia(py, r.households_found))?;
    d.set_item("People_Observed", ia(py, r.people_observed))?;
    d.set_item("Tests_Offered", ia(py, r.tests_offered))?;
    d.set_item("Tests_Done", ia(py, r.tests_done))?;
    Ok(d)
}

// ---------------------------------------------------------------------------------- functions

/// `build_truth(record, start_date="2025-01-01")`: `(tables, states)`, the SPEHR tables of the
/// complete history and the state IDs of people, households and unions (was
/// `spehs/output.py` `build_truth`). `record`: the dict of `spehs_spehr.record(sim)`.
#[pyfunction]
#[pyo3(signature = (record, start_date="2025-01-01"))]
fn build_truth<'py>(
    py: Python<'py>,
    record: &Bound<'py, PyDict>,
    start_date: &str,
) -> PyResult<(Bound<'py, PyDict>, Bound<'py, PyDict>)> {
    let start = start_seconds(start_date)?;
    let rec = RecordCols::from_dict(record)?;
    let (t, ids) = py
        .allow_threads(|| spehr::build_truth(&rec.view(), start))
        .map_err(value_error)?;
    Ok((tables_dict(py, t)?, states_dict(py, ids)?))
}

/// `build_observed(record, ob, start_date="2025-01-01")`: `(tables, states)`, the SPEHR tables of
/// what the HDSS recorded, with `A_Rounds`, and the state IDs (was `spehs/output.py`
/// `build_observed`). `ob`: the observation dict of `hdss.observe` or `spehs_hdss.observe`.
#[pyfunction]
#[pyo3(signature = (record, ob, start_date="2025-01-01"))]
fn build_observed<'py>(
    py: Python<'py>,
    record: &Bound<'py, PyDict>,
    ob: &Bound<'py, PyDict>,
    start_date: &str,
) -> PyResult<(Bound<'py, PyDict>, Bound<'py, PyDict>)> {
    let start = start_seconds(start_date)?;
    let rec = RecordCols::from_dict(record)?;
    let o = ObservedCols::from_dict(ob)?;
    let (t, rounds, ids) = py
        .allow_threads(|| spehr::build_observed(&rec.view(), &o.view(), start))
        .map_err(value_error)?;
    let d = tables_dict(py, t)?;
    d.set_item("A_Rounds", a_rounds(py, rounds)?)?;
    Ok((d, states_dict(py, ids)?))
}

/// A twin run's columns (`micro` and `times` dicts of `observation.event_times`), as owned
/// vectors for [`spehr::TwinRecord`].
struct TwinCols {
    sex: Vec<i64>,
    mother: Vec<i64>,
    entry: Vec<i64>,
    exit: Vec<i64>,
    birth: Vec<f64>,
    entry_t: Vec<f64>,
    exit_t: Vec<f64>,
    horizon: f64,
}

impl TwinCols {
    fn from_dicts(
        times: &Bound<'_, PyDict>,
        micro: &Bound<'_, PyDict>,
        horizon: f64,
    ) -> PyResult<Self> {
        Ok(TwinCols {
            sex: ints(micro, "sex")?,
            mother: ints(micro, "mother")?,
            entry: ints(micro, "entry")?,
            exit: ints(micro, "exit")?,
            birth: floats(times, "birth")?,
            entry_t: floats(times, "entry")?,
            exit_t: floats(times, "exit")?,
            horizon,
        })
    }

    fn view(&self) -> spehr::TwinRecord<'_> {
        spehr::TwinRecord {
            sex: &self.sex,
            mother: &self.mother,
            entry: &self.entry,
            exit: &self.exit,
            birth: &self.birth,
            entry_t: &self.entry_t,
            exit_t: &self.exit_t,
            horizon: self.horizon,
        }
    }
}

/// A twin's observation dict (`observation.observe`), as owned vectors.
struct TwinObs {
    cycle: f64,
    registered: Vec<bool>,
    from_birth: Vec<bool>,
    death_known: Vec<bool>,
    move_known: Vec<bool>,
    pid: Vec<i64>,
    day: Vec<f64>,
    result: Vec<i64>,
}

impl TwinObs {
    fn from_dict(ob: &Bound<'_, PyDict>) -> PyResult<Self> {
        let v = sub(ob, "visits")?;
        let cycle: f64 = ob
            .get_item("cycle")?
            .ok_or_else(|| value_error("the observation has no cycle"))?
            .extract()?;
        Ok(TwinObs {
            cycle,
            registered: bools(ob, "registered")?,
            from_birth: bools(ob, "from_birth")?,
            death_known: bools(ob, "death_known")?,
            move_known: bools(ob, "move_known")?,
            pid: ints(&v, "pid")?,
            day: floats(&v, "day")?,
            result: ints(&v, "result")?,
        })
    }

    fn view(&self) -> spehr::TwinObserved<'_> {
        spehr::TwinObserved {
            cycle: self.cycle,
            registered: &self.registered,
            from_birth: &self.from_birth,
            death_known: &self.death_known,
            move_known: &self.move_known,
            visit_pid: &self.pid,
            visit_day: &self.day,
            visit_result: &self.result,
        }
    }
}

/// `twin_truth(times, micro, horizon, start_date="2025-01-01")`: the SPEHR tables of the
/// complete history of a run of the Projection tab's stochastic simulator (`spehr::twin`).
#[pyfunction]
#[pyo3(signature = (times, micro, horizon, start_date="2025-01-01"))]
fn twin_truth<'py>(
    py: Python<'py>,
    times: &Bound<'py, PyDict>,
    micro: &Bound<'py, PyDict>,
    horizon: f64,
    start_date: &str,
) -> PyResult<Bound<'py, PyDict>> {
    let start = start_seconds(start_date)?;
    let rec = TwinCols::from_dicts(times, micro, horizon)?;
    let t = py
        .allow_threads(|| spehr::build_twin_truth(&rec.view(), start))
        .map_err(value_error)?;
    tables_dict(py, t)
}

/// `twin_observed(times, micro, ob, horizon, start_date="2025-01-01")`: the SPEHR tables of
/// what the Projection tab's HDSS recorded of that run (`spehr::twin`).
#[pyfunction]
#[pyo3(signature = (times, micro, ob, horizon, start_date="2025-01-01"))]
fn twin_observed<'py>(
    py: Python<'py>,
    times: &Bound<'py, PyDict>,
    micro: &Bound<'py, PyDict>,
    ob: &Bound<'py, PyDict>,
    horizon: f64,
    start_date: &str,
) -> PyResult<Bound<'py, PyDict>> {
    let start = start_seconds(start_date)?;
    let rec = TwinCols::from_dicts(times, micro, horizon)?;
    let o = TwinObs::from_dict(ob)?;
    let t = py
        .allow_threads(|| spehr::build_twin_observed(&rec.view(), &o.view(), start))
        .map_err(value_error)?;
    tables_dict(py, t)
}

/// `rounds_table(ob)`: per round, a dict of `round`, `start`, `end`, `found_rate`,
/// `households_visited`, `households_found`, `people_observed`, `tests_offered`, `tests_done`
/// (was `spehs/output.py` `rounds_table`).
#[pyfunction]
fn rounds_table<'py>(py: Python<'py>, ob: &Bound<'py, PyDict>) -> PyResult<Bound<'py, PyDict>> {
    let o = ObservedCols::rounds_from_dict(ob)?;
    let r = spehr::rounds_table(&o.view()).map_err(value_error)?;
    let d = PyDict::new(py);
    d.set_item("round", ia(py, r.round))?;
    d.set_item("start", fa(py, r.start))?;
    d.set_item("end", fa(py, r.end))?;
    d.set_item("found_rate", fa(py, r.found_rate))?;
    d.set_item("households_visited", ia(py, r.households_visited))?;
    d.set_item("households_found", ia(py, r.households_found))?;
    d.set_item("people_observed", ia(py, r.people_observed))?;
    d.set_item("tests_offered", ia(py, r.tests_offered))?;
    d.set_item("tests_done", ia(py, r.tests_done))?;
    Ok(d)
}

/// `timestamps(t, start_date="2025-01-01")`: years since the start as numpy `datetime64[s]`,
/// NaT where `t` is not finite (was `spehs/spehr.py` `timestamps`).
#[pyfunction]
#[pyo3(signature = (t, start_date="2025-01-01"))]
fn timestamps<'py>(py: Python<'py>, t: In1<'py>, start_date: &str) -> PyResult<Bound<'py, PyAny>> {
    let start = start_seconds(start_date)?;
    Ok(dt(py, spehr::timestamps(&vec1(&t), start)))
}

/// `parse_date(s)`: an ISO date (and time) as seconds since 1970-01-01, as
/// `np.datetime64(s, "s").astype(np.int64)`.
#[pyfunction]
fn parse_date(s: &str) -> PyResult<i64> {
    start_seconds(s)
}
