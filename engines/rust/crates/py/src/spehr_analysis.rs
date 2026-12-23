//! `spehs_rs.spehr.analyse`: the SPEHR analyses in Rust (`spehr::analysis`, the reference;
//! `docs/spec/spehr-analysis.md`). Takes the tables dict the app builds and returns the twenty
//! tables in the shape `study.analyse` (the SQL) returns: a dict of tables, each a dict of numpy
//! columns (int64; float64; bool; object arrays of str with None for missing; datetime64[us]
//! with NaT for missing). As the SQL's driver does, an integer column with a missing value is
//! an object array of int and None, else int64; missing doubles are NaN.

use numpy::datetime::{Datetime, units};
use numpy::{AllowTypeChange, IntoPyArray, PyArray1, PyArrayLike1};
use pyo3::prelude::*;
use pyo3::types::{PyDict, PyString};

use crate::convert::{get, value_error};
use spehr::analysis::db::{
    ConceptRow, EventTexts, Events, InfluenceTypeRow, Influences, Memberships, Named,
    StateAttributeRow, StateNumbers, StateTexts, States,
};
use spehr::analysis::{
    AgeGroup, AgeScheme, Analysis, CellLabels, Database, Params, Sym, TimeInterval,
};

type Ints<'py> = PyArrayLike1<'py, i64, AllowTypeChange>;
type Floats<'py> = PyArrayLike1<'py, f64, AllowTypeChange>;

// ---------------------------------------------------------------------------------- input

fn table<'py>(d: &Bound<'py, PyDict>, name: &str) -> PyResult<Bound<'py, PyDict>> {
    Ok(get(d, name)?.downcast_into::<PyDict>()?)
}

fn ints(t: &Bound<'_, PyDict>, c: &str) -> PyResult<Vec<i64>> {
    Ok(get(t, c)?
        .extract::<Ints>()?
        .as_array()
        .iter()
        .copied()
        .collect())
}

fn floats(t: &Bound<'_, PyDict>, c: &str) -> PyResult<Vec<f64>> {
    Ok(get(t, c)?
        .extract::<Floats>()?
        .as_array()
        .iter()
        .copied()
        .collect())
}

/// A datetime64 column (any unit) as microseconds, `None` for NaT.
fn timestamps(t: &Bound<'_, PyDict>, c: &str) -> PyResult<Vec<Option<i64>>> {
    let np = t.py().import("numpy")?;
    let a = np
        .call_method1("asarray", (get(t, c)?, "datetime64[us]"))?
        .call_method1("view", ("int64",))?;
    let a = a.extract::<Ints>()?;
    Ok(a.as_array()
        .iter()
        .map(|&v| (v != i64::MIN).then_some(v))
        .collect())
}

/// A text column, `None` for None.
fn texts(t: &Bound<'_, PyDict>, c: &str) -> PyResult<Vec<Option<String>>> {
    get(t, c)?
        .try_iter()?
        .map(|x| {
            let x = x?;
            if x.is_none() {
                Ok(None)
            } else {
                Ok(Some(x.str()?.to_string()))
            }
        })
        .collect()
}

/// An ID column whose missing values are negative, NaN or None, as `Option`s.
fn opt_ids(t: &Bound<'_, PyDict>, c: &str) -> PyResult<Vec<Option<i64>>> {
    let col = get(t, c)?;
    let kind: Option<String> = col
        .getattr("dtype")
        .and_then(|d| d.getattr("kind"))
        .and_then(|k| k.extract())
        .ok();
    if matches!(kind.as_deref(), Some("i" | "u")) {
        return Ok(ints(t, c)?
            .into_iter()
            .map(|v| (v >= 0).then_some(v))
            .collect());
    }
    Ok(opt_ints(t, c)?
        .into_iter()
        .map(|v| v.filter(|&v| v >= 0))
        .collect())
}

/// A whole-number column that may have missing values (NaN or None), as `Option`s.
fn opt_ints(t: &Bound<'_, PyDict>, c: &str) -> PyResult<Vec<Option<i64>>> {
    get(t, c)?
        .try_iter()?
        .map(|x| {
            let x = x?;
            if x.is_none() {
                return Ok(None);
            }
            let f: f64 = x.extract()?;
            Ok((!f.is_nan()).then_some(f as i64))
        })
        .collect()
}

fn named(d: &Bound<'_, PyDict>, name: &str, id: &str, text: &str) -> PyResult<Vec<Named>> {
    let t = table(d, name)?;
    let (ids, names) = (ints(&t, id)?, texts(&t, text)?);
    Ok(ids
        .into_iter()
        .zip(names)
        .map(|(id, name)| Named {
            id,
            name: name.unwrap_or_default(),
        })
        .collect())
}

fn database(d: &Bound<'_, PyDict>) -> PyResult<Database> {
    if !d.contains("Metadata_Version")? {
        return Err(pyo3::exceptions::PyValueError::new_err(
            "an older SPEHR database (no Metadata_Version): run spehr.upgrade first",
        ));
    }
    let ac = table(d, "Analysis_Concepts")?;
    let ait = table(d, "Analysis_Influence_Types")?;
    let s = table(d, "States")?;
    let e = table(d, "Events")?;
    let i = table(d, "Influences")?;
    let n = table(d, "State_Numbers")?;
    let st = table(d, "State_Texts")?;
    let et = table(d, "Event_Texts")?;
    let it = table(d, "Influence_Types")?;
    let sa = table(d, "State_Attributes")?;
    let it_names = texts(&it, "Influence_Name")?;
    let sa_names = texts(&sa, "State_Attribute_Name")?;
    // the graph extracts' partners (spec 4.12); none if the database has no Memberships
    let memberships = if d.contains("Memberships")? {
        let m = table(d, "Memberships")?;
        Memberships {
            collection: ints(&m, "Collection_State_ID")?,
            membership: ints(&m, "Membership_State_ID")?,
            member: ints(&m, "Member_State_ID")?,
            type_id: ints(&m, "Membership_Type_ID")?,
        }
    } else {
        Memberships::default()
    };
    Ok(Database {
        states: States {
            id: ints(&s, "State_ID")?,
            type_id: ints(&s, "State_Type_ID")?,
        },
        events: Events {
            id: ints(&e, "Event_ID")?,
            type_id: ints(&e, "Event_Type_ID")?,
            obs_event: ints(&e, "Observation_Event_ID")?,
            timestamp: timestamps(&e, "Event_Timestamp")?,
        },
        influences: Influences {
            type_id: ints(&i, "Influence_Type_ID")?,
            event: ints(&i, "Event_ID")?,
            state: ints(&i, "State_ID")?,
            obs_action: ints(&i, "Observation_Action_ID")?,
        },
        state_numbers: StateNumbers {
            state: ints(&n, "State_ID")?,
            state_type: ints(&n, "State_Type_ID")?,
            attribute: ints(&n, "Attribute_Type_ID")?,
            obs_event: opt_ids(&n, "Observation_Event_ID")?,
            value: ints(&n, "State_Number")?,
        },
        state_texts: StateTexts {
            state: ints(&st, "State_ID")?,
            state_type: ints(&st, "State_Type_ID")?,
            attribute: ints(&st, "Attribute_Type_ID")?,
            obs_event: opt_ids(&st, "Observation_Event_ID")?,
            value: texts(&st, "State_Text")?,
        },
        event_texts: EventTexts {
            event: ints(&et, "Event_ID")?,
            attribute: ints(&et, "Attribute_Type_ID")?,
            value: texts(&et, "Event_Text")?,
        },
        memberships,
        state_types: named(d, "State_Types", "State_Type_ID", "State_Name")?,
        event_types: named(d, "Event_Types", "Event_Type_ID", "Event_Name")?,
        influence_types: ints(&it, "Influence_Type_ID")?
            .into_iter()
            .zip(it_names)
            .zip(ints(&it, "Influence_Action_ID")?)
            .zip(opt_ints(&it, "Counterpart_Influence_Type_ID")?)
            .map(|(((id, name), action), counterpart)| InfluenceTypeRow {
                id,
                name: name.unwrap_or_default(),
                action,
                counterpart,
            })
            .collect(),
        influence_actions: named(
            d,
            "Influence_Actions",
            "Influence_Action_ID",
            "Influence_Action_Name",
        )?,
        observation_actions: named(
            d,
            "Observation_Actions",
            "Observation_Action_ID",
            "Observation_Action_Name",
        )?,
        attribute_types: named(d, "Attribute_Types", "Attribute_Type_ID", "Attribute_Name")?,
        state_attributes: ints(&sa, "State_Type_ID")?
            .into_iter()
            .zip(ints(&sa, "Attribute_Type_ID")?)
            .zip(sa_names)
            .map(|((state_type, attribute), name)| StateAttributeRow {
                state_type,
                attribute,
                name: name.unwrap_or_default(),
            })
            .collect(),
        analysis_concepts: ints(&ac, "Analysis_Concept_ID")?
            .into_iter()
            .zip(texts(&ac, "Analysis_Concept_Name")?)
            .zip(ints(&ac, "In_Event_Rates")?)
            .map(|((id, name), rated)| ConceptRow {
                id,
                name: name.unwrap_or_default(),
                in_event_rates: rated == 1,
            })
            .collect(),
        analysis_influence_types: ints(&ait, "Analysis_Concept_ID")?
            .into_iter()
            .zip(ints(&ait, "Influence_Type_ID")?)
            .collect(),
    })
}

/// Parameters from a dict holding `AD_Time_Intervals` and `AD_Age_Groups` as dicts of columns
/// (the shape `analyse` returns them in).
fn params(ad: &Bound<'_, PyDict>) -> PyResult<Params> {
    let t = table(ad, "AD_Time_Intervals")?;
    let a = table(ad, "AD_Age_Groups")?;
    let missing = || value_error("AD_Time_Intervals: a period with no Start_Date or Stop_Date");
    let (ids, labels) = (ints(&t, "ID")?, texts(&t, "Time_Interval")?);
    let (starts, stops) = (timestamps(&t, "Start_Date")?, timestamps(&t, "Stop_Date")?);
    if [labels.len(), starts.len(), stops.len()] != [ids.len(); 3] {
        return Err(value_error(
            "AD_Time_Intervals: the columns differ in length",
        ));
    }
    let mut periods = Vec::with_capacity(ids.len());
    for k in 0..ids.len() {
        periods.push(TimeInterval {
            id: ids[k],
            label: labels[k].clone().unwrap_or_default(),
            start: starts[k].ok_or_else(missing)?,
            stop: stops[k].ok_or_else(missing)?,
        });
    }
    let (ids, labels) = (ints(&a, "ID")?, texts(&a, "Age_Group")?);
    let (lo, hi) = (floats(&a, "Start_Age")?, floats(&a, "Stop_Age")?);
    let (lu, hu) = (texts(&a, "Start_Age_Unit")?, texts(&a, "Stop_Age_Unit")?);
    if [labels.len(), lo.len(), hi.len(), lu.len(), hu.len()] != [ids.len(); 5] {
        return Err(value_error("AD_Age_Groups: the columns differ in length"));
    }
    let ages = (0..ids.len())
        .map(|k| AgeGroup {
            id: ids[k],
            label: labels[k].clone().unwrap_or_default(),
            start_age: lo[k],
            start_unit: lu[k].clone().unwrap_or_default(),
            stop_age: hi[k],
            stop_unit: hu[k].clone().unwrap_or_default(),
        })
        .collect();
    Ok(Params { periods, ages })
}

// ---------------------------------------------------------------------------------- output

struct Out<'py> {
    py: Python<'py>,
    strings: Vec<PyObject>,
}

impl<'py> Out<'py> {
    fn i64s(&self, v: Vec<i64>) -> Bound<'py, PyAny> {
        v.into_pyarray(self.py).into_any()
    }

    fn f64s(&self, v: Vec<f64>) -> Bound<'py, PyAny> {
        v.into_pyarray(self.py).into_any()
    }

    fn opt_f64s(&self, v: Vec<Option<f64>>) -> Bound<'py, PyAny> {
        self.f64s(v.into_iter().map(|x| x.unwrap_or(f64::NAN)).collect())
    }

    fn bools(&self, v: Vec<bool>) -> Bound<'py, PyAny> {
        v.into_pyarray(self.py).into_any()
    }

    fn ts(&self, v: Vec<i64>) -> Bound<'py, PyAny> {
        let d: Vec<Datetime<units::Microseconds>> = v.into_iter().map(Datetime::from).collect();
        d.into_pyarray(self.py).into_any()
    }

    fn opt_ts(&self, v: Vec<Option<i64>>) -> Bound<'py, PyAny> {
        self.ts(v.into_iter().map(|x| x.unwrap_or(i64::MIN)).collect())
    }

    /// int64 if every value is present, else an object array of int and None.
    fn opt_i64s(&self, v: Vec<Option<i64>>) -> Bound<'py, PyAny> {
        if v.iter().all(|x| x.is_some()) {
            return self.i64s(v.into_iter().flatten().collect());
        }
        let objs: Vec<PyObject> = v
            .into_iter()
            .map(|x| match x {
                Some(k) => k
                    .into_pyobject(self.py)
                    .map_or_else(|_| self.py.None(), |o| o.into_any().unbind()),
                None => self.py.None(),
            })
            .collect();
        PyArray1::from_vec(self.py, objs).into_any()
    }

    fn syms(&self, v: &[Sym]) -> Bound<'py, PyAny> {
        let objs: Vec<PyObject> = v
            .iter()
            .map(|s| self.strings[s.0 as usize].clone_ref(self.py))
            .collect();
        PyArray1::from_vec(self.py, objs).into_any()
    }

    fn opt_syms(&self, v: &[Option<Sym>]) -> Bound<'py, PyAny> {
        let objs: Vec<PyObject> = v
            .iter()
            .map(|s| match s {
                Some(s) => self.strings[s.0 as usize].clone_ref(self.py),
                None => self.py.None(),
            })
            .collect();
        PyArray1::from_vec(self.py, objs).into_any()
    }

    fn texts(&self, v: impl Iterator<Item = String>) -> Bound<'py, PyAny> {
        let objs: Vec<PyObject> = v
            .map(|s| PyString::new(self.py, &s).into_any().unbind())
            .collect();
        PyArray1::from_vec(self.py, objs).into_any()
    }

    fn cells(&self, d: &Bound<'py, PyDict>, c: &CellLabels) -> PyResult<()> {
        d.set_item("Time_Interval", self.syms(&c.time))?;
        d.set_item("Sex", self.syms(&c.sex))?;
        d.set_item("Age_Group", self.syms(&c.age))
    }
}

fn output(py: Python<'_>, a: Analysis) -> PyResult<Bound<'_, PyDict>> {
    let o = Out {
        py,
        strings: a
            .strings
            .list
            .iter()
            .map(|s| PyString::new(py, s).into_any().unbind())
            .collect(),
    };
    let out = PyDict::new(py);
    let new = || PyDict::new(py);

    let p = a.params;
    let d = new();
    d.set_item("ID", o.i64s(p.periods.iter().map(|r| r.id).collect()))?;
    d.set_item(
        "Time_Interval",
        o.texts(p.periods.iter().map(|r| r.label.clone())),
    )?;
    d.set_item(
        "Start_Date",
        o.ts(p.periods.iter().map(|r| r.start).collect()),
    )?;
    d.set_item(
        "Stop_Date",
        o.ts(p.periods.iter().map(|r| r.stop).collect()),
    )?;
    out.set_item("AD_Time_Intervals", d)?;
    let d = new();
    let g = &p.ages;
    d.set_item("ID", o.i64s(g.iter().map(|r| r.id).collect()))?;
    d.set_item("Age_Group", o.texts(g.iter().map(|r| r.label.clone())))?;
    d.set_item("Start_Age", o.f64s(g.iter().map(|r| r.start_age).collect()))?;
    d.set_item(
        "Start_Age_Unit",
        o.texts(g.iter().map(|r| r.start_unit.clone())),
    )?;
    d.set_item("Stop_Age", o.f64s(g.iter().map(|r| r.stop_age).collect()))?;
    d.set_item(
        "Stop_Age_Unit",
        o.texts(g.iter().map(|r| r.stop_unit.clone())),
    )?;
    out.set_item("AD_Age_Groups", d)?;

    let c = a.coalesced;
    let d = new();
    d.set_item("State_ID", o.i64s(c.state))?;
    d.set_item("Start", o.ts(c.start))?;
    d.set_item("Stop", o.ts(c.stop))?;
    out.set_item("A_State_Coalesced_Observed_Intervals", d)?;

    let t = a.person_intervals;
    let d = new();
    d.set_item("Person_ID", o.i64s(t.person))?;
    d.set_item("Person_Name", o.opt_syms(&t.name))?;
    d.set_item("Person_Sex", o.syms(&t.sex))?;
    d.set_item("DOB", o.opt_ts(t.dob))?;
    d.set_item("DOD", o.opt_ts(t.dod))?;
    d.set_item("Start", o.ts(t.start))?;
    d.set_item("Stop", o.ts(t.stop))?;
    out.set_item("A_Person_Name_Sex_Observed_Intervals", d)?;

    let t = a.observed_intervals;
    let d = new();
    d.set_item("Person_ID", o.i64s(t.person))?;
    d.set_item("Person_Key", o.opt_i64s(t.key))?;
    d.set_item("Person_Name", o.opt_syms(&t.name))?;
    d.set_item("Person_Sex", o.syms(&t.sex))?;
    d.set_item("DOB", o.opt_ts(t.dob))?;
    d.set_item("DOD", o.opt_ts(t.dod))?;
    d.set_item("Mother_ID", o.opt_i64s(t.mother))?;
    d.set_item("Interval", o.i64s(t.interval))?;
    d.set_item("Start", o.ts(t.start))?;
    d.set_item("Start_Type", o.syms(&t.start_type))?;
    d.set_item("Stop", o.ts(t.stop))?;
    d.set_item("Stop_Type", o.syms(&t.stop_type))?;
    d.set_item("Years", o.f64s(t.years))?;
    out.set_item("A_Observed_Intervals", d)?;

    let t = a.histories;
    let d = new();
    d.set_item("Person_ID", o.i64s(t.person))?;
    d.set_item("Person_Key", o.opt_i64s(t.key))?;
    d.set_item("Interval", o.i64s(t.interval))?;
    d.set_item("Seq", o.i64s(t.seq))?;
    d.set_item("Event_Timestamp", o.ts(t.timestamp))?;
    d.set_item("Event", o.opt_syms(&t.event))?;
    d.set_item("Influence_Name", o.syms(&t.influence))?;
    d.set_item("Observation_Action", o.opt_syms(&t.action))?;
    d.set_item("Kind", o.opt_syms(&t.kind))?;
    d.set_item("Detail", o.opt_syms(&t.detail))?;
    d.set_item("Other_Person_ID", o.opt_i64s(t.other))?;
    d.set_item("Recorded_Timestamp", o.opt_ts(t.recorded))?;
    d.set_item("Event_ID", o.i64s(t.event_id))?;
    d.set_item("In_Interval", o.bools(t.in_interval))?;
    d.set_item("Starts_Interval", o.bools(t.starts))?;
    d.set_item("Stops_Interval", o.bools(t.stops))?;
    d.set_item("Start_Type", o.syms(&t.start_type))?;
    d.set_item("Stop_Type", o.syms(&t.stop_type))?;
    out.set_item("A_Observed_Event_Histories", d)?;

    let t = a.episodes;
    let d = new();
    d.set_item("Person_ID", o.i64s(t.person))?;
    d.set_item("Person_Key", o.opt_i64s(t.key))?;
    d.set_item("Sex", o.syms(&t.sex))?;
    d.set_item("DOB", o.opt_ts(t.dob))?;
    d.set_item("Mother_ID", o.opt_i64s(t.mother))?;
    d.set_item("Interval", o.i64s(t.interval))?;
    d.set_item("Episode", o.i64s(t.episode))?;
    d.set_item("Start", o.ts(t.start))?;
    d.set_item("Start_Event", o.syms(&t.start_event))?;
    d.set_item("Stop", o.ts(t.stop))?;
    d.set_item("Stop_Event", o.syms(&t.stop_event))?;
    d.set_item("Other_Person_ID", o.opt_i64s(t.other))?;
    d.set_item("Age_Start", o.opt_f64s(t.age_start))?;
    d.set_item("Age_Stop", o.opt_f64s(t.age_stop))?;
    d.set_item("Years", o.f64s(t.years))?;
    out.set_item("A_Observed_Episodes", d)?;

    let t = a.rates;
    let d = new();
    o.cells(&d, &t.cells)?;
    d.set_item("Births_Observed", o.i64s(t.births))?;
    d.set_item("Deaths_Observed", o.i64s(t.deaths))?;
    d.set_item("Person_Years_Observed", o.f64s(t.person_years))?;
    d.set_item("Fx_per_1000", o.opt_f64s(t.fx))?;
    d.set_item("Mx_per_1000", o.opt_f64s(t.mx))?;
    out.set_item("A_Time_Sex_Age_Rates", d)?;

    let t = a.event_rates;
    let d = new();
    o.cells(&d, &t.cells)?;
    d.set_item("Event_Kind", o.syms(&t.kind))?;
    d.set_item("Events", o.i64s(t.events))?;
    d.set_item("Person_Years", o.f64s(t.person_years))?;
    d.set_item("Rate_per_1000", o.opt_f64s(t.rate))?;
    out.set_item("A_Time_Sex_Age_Event_Rates", d)?;

    let t = a.prevalence;
    let d = new();
    o.cells(&d, &t.cells)?;
    d.set_item("Tests_Offered", o.i64s(t.offered))?;
    d.set_item("Refused", o.i64s(t.refused))?;
    d.set_item("Tested", o.i64s(t.tested))?;
    d.set_item("Positive", o.i64s(t.positive))?;
    d.set_item("Prevalence_Tested", o.opt_f64s(t.prevalence_tested))?;
    d.set_item("Person_Years", o.f64s(t.person_years))?;
    d.set_item("Positive_Person_Years", o.f64s(t.positive_person_years))?;
    d.set_item(
        "Prevalence_Person_Time",
        o.opt_f64s(t.prevalence_person_time),
    )?;
    out.set_item("A_HIV_Prevalence", d)?;

    let t = a.incidence;
    let d = new();
    o.cells(&d, &t.cells)?;
    d.set_item("Source", o.syms(&t.source))?;
    d.set_item("New_Infections", o.i64s(t.new_infections))?;
    d.set_item("Person_Years_At_Risk", o.f64s(t.person_years))?;
    d.set_item("Incidence_per_1000", o.opt_f64s(t.incidence))?;
    out.set_item("A_HIV_Incidence", d)?;

    let t = a.dropped;
    let d = new();
    d.set_item("Event_ID", o.i64s(t.event))?;
    d.set_item("State_ID", o.i64s(t.state))?;
    d.set_item("Influence_Type_ID", o.i64s(t.itype))?;
    d.set_item("Observation_Action_ID", o.i64s(t.action))?;
    d.set_item("Problem", o.syms(&t.problem))?;
    out.set_item("A_Dropped_Influences", d)?;

    let t = a.relations;
    let d = new();
    d.set_item("Event_ID", o.i64s(t.event))?;
    d.set_item("Event_Timestamp", o.ts(t.timestamp))?;
    d.set_item("Person_ID", o.i64s(t.person))?;
    d.set_item("Influence_Type_ID", o.i64s(t.itype))?;
    d.set_item("Other_Person_ID", o.i64s(t.other))?;
    d.set_item("Other_Influence_Type_ID", o.i64s(t.other_itype))?;
    out.set_item("A_Relations", d)?;

    let t = a.kin;
    let d = new();
    d.set_item("Person_ID", o.i64s(t.person))?;
    d.set_item("Ancestor_ID", o.i64s(t.ancestor))?;
    d.set_item("Generation", o.i64s(t.generation))?;
    d.set_item("Line", o.syms(&t.line))?;
    out.set_item("A_Kin", d)?;

    let t = a.partners;
    let d = new();
    d.set_item("Union_ID", o.i64s(t.union))?;
    d.set_item("Person_ID", o.i64s(t.person))?;
    d.set_item("Membership_Type_ID", o.i64s(t.mtype))?;
    d.set_item("Partner_ID", o.i64s(t.partner))?;
    d.set_item("Partner_Membership_Type_ID", o.i64s(t.partner_mtype))?;
    out.set_item("A_Partners", d)?;

    let t = a.networks;
    let d = new();
    d.set_item("Person_ID", o.i64s(t.person))?;
    d.set_item("Network_ID", o.i64s(t.network))?;
    d.set_item("Network_Size", o.i64s(t.size))?;
    out.set_item("A_Partner_Networks", d)?;

    let t = a.population;
    let d = new();
    o.cells(&d, &t.cells)?;
    d.set_item("Persons", o.i64s(t.persons))?;
    out.set_item("A_Time_Sex_Age_Population", d)?;

    let t = a.household_sizes;
    let d = new();
    d.set_item("Time_Interval", o.syms(&t.time))?;
    d.set_item("Household_Size", o.i64s(t.size))?;
    d.set_item("Households", o.i64s(t.households))?;
    d.set_item("Persons", o.i64s(t.persons))?;
    out.set_item("A_Time_Household_Sizes", d)?;

    let t = a.mothers;
    let d = new();
    d.set_item("Time_Interval", o.syms(&t.time))?;
    d.set_item("Age_Group", o.syms(&t.age))?;
    let [persons, here, elsewhere, dead, unknown] = t.counts;
    d.set_item("Persons", o.i64s(persons))?;
    d.set_item("Mother_Here", o.i64s(here))?;
    d.set_item("Mother_Elsewhere", o.i64s(elsewhere))?;
    d.set_item("Mother_Dead", o.i64s(dead))?;
    d.set_item("Mother_Unknown", o.i64s(unknown))?;
    out.set_item("A_Time_Age_Mothers", d)?;

    let t = a.infection_sources;
    let d = new();
    o.cells(&d, &t.cells)?;
    d.set_item("Source", o.syms(&t.source))?;
    d.set_item("Infections", o.i64s(t.infections))?;
    out.set_item("A_Time_Sex_Age_Infection_Sources", d)?;

    let t = a.marital;
    let d = new();
    o.cells(&d, &t.cells)?;
    d.set_item("Status", o.syms(&t.status))?;
    d.set_item("Persons", o.i64s(t.persons))?;
    out.set_item("A_Time_Sex_Age_Marital_Status", d)?;
    Ok(out)
}

// ---------------------------------------------------------------------------------- function

/// `analyse(tables, periods=0, ages="standard", ad=None)`: the twenty analysis tables of a SPEHR
/// database (`tables`: the dict `spehs_spehr.build_truth` or `build_observed` returns, with its
/// metadata tables), as `spehs.study.analyse(tables, periods, ages)` returns them. `periods`:
/// whole years per period, 0 for one; `ages`: "standard", "five" or "single". `ad`, if given,
/// replaces both defaults: a dict with `AD_Time_Intervals` and `AD_Age_Groups` as dicts of
/// columns (as returned here).
#[pyfunction]
#[pyo3(signature = (tables, periods=0, ages="standard", ad=None))]
pub fn analyse<'py>(
    py: Python<'py>,
    tables: &Bound<'py, PyDict>,
    periods: u32,
    ages: &str,
    ad: Option<&Bound<'py, PyDict>>,
) -> PyResult<Bound<'py, PyDict>> {
    let db = database(tables)?;
    let given = ad.map(params).transpose()?;
    let scheme = if given.is_none() {
        Some(AgeScheme::parse(ages).map_err(value_error)?)
    } else {
        None
    };
    let a = py
        .allow_threads(|| match (given, scheme) {
            (Some(p), _) => spehr::analysis::analyse(&db, p),
            (None, Some(s)) => spehr::analysis::analyse_default(&db, periods, s),
            (None, None) => Err("no parameters".to_string()),
        })
        .map_err(value_error)?;
    output(py, a)
}
