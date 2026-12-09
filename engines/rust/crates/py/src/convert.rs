//! Conversions between numpy arrays, Python dicts and the crates' types.

use numpy::ndarray::{Array2, Array3};
use numpy::{
    AllowTypeChange, IntoPyArray, PyArray1, PyArray2, PyArray3, PyArrayLike1, PyArrayLike2,
    PyArrayLike3,
};
use pyo3::exceptions::{PyKeyError, PyValueError};
use pyo3::prelude::*;
use pyo3::types::{PyDict, PyList};

/// A 1-D array of doubles from anything numpy can convert (lists, int arrays, …).
pub type In1<'py> = PyArrayLike1<'py, f64, AllowTypeChange>;
/// A 2-D array of doubles from anything numpy can convert.
pub type In2<'py> = PyArrayLike2<'py, f64, AllowTypeChange>;
/// A 3-D array of doubles from anything numpy can convert.
pub type In3<'py> = PyArrayLike3<'py, f64, AllowTypeChange>;

/// A `ValueError`.
pub fn value_error(msg: impl Into<String>) -> PyErr {
    PyValueError::new_err(msg.into())
}

/// `d[key]`, or a `KeyError`.
pub fn get<'py>(d: &Bound<'py, PyDict>, key: &str) -> PyResult<Bound<'py, PyAny>> {
    d.get_item(key)?
        .ok_or_else(|| PyKeyError::new_err(key.to_string()))
}

/// `d[key]` when present and not None.
pub fn get_opt<'py>(d: &Bound<'py, PyDict>, key: &str) -> PyResult<Option<Bound<'py, PyAny>>> {
    Ok(d.get_item(key)?.filter(|v| !v.is_none()))
}

/// A vector from a 1-D array.
pub fn vec1(a: &In1) -> Vec<f64> {
    a.as_array().iter().cloned().collect()
}

/// `[female, male]` from a (2, G) array.
pub fn by_sex(a: &In2) -> PyResult<demog::BySex> {
    let v = a.as_array();
    if v.nrows() != 2 {
        return Err(value_error(format!(
            "expected 2 rows (female, male), got {}",
            v.nrows()
        )));
    }
    Ok([v.row(0).to_vec(), v.row(1).to_vec()])
}

/// The counts at each time from a (T+1, 2, G) array.
pub fn by_time(a: &In3) -> PyResult<Vec<demog::BySex>> {
    let v = a.as_array();
    if v.shape()[1] != 2 {
        return Err(value_error("expected shape (times, 2, groups)"));
    }
    Ok(v.outer_iter()
        .map(|t| [t.row(0).to_vec(), t.row(1).to_vec()])
        .collect())
}

/// Rows of fixed width from a 2-D array, checking the width.
pub fn rows<const W: usize>(a: &In2) -> PyResult<Vec<[f64; W]>> {
    let v = a.as_array();
    if v.ncols() != W {
        return Err(value_error(format!(
            "expected {W} columns, got {}",
            v.ncols()
        )));
    }
    Ok(v.outer_iter()
        .map(|r| std::array::from_fn(|j| r[j]))
        .collect())
}

/// Rows of any width from a 2-D array.
pub fn rows_vec(a: &In2) -> Vec<Vec<f64>> {
    a.as_array().outer_iter().map(|r| r.to_vec()).collect()
}

/// A 1-D numpy array.
pub fn arr1(py: Python<'_>, v: Vec<f64>) -> Bound<'_, PyArray1<f64>> {
    v.into_pyarray(py)
}

/// A 2-D numpy array from equal-length rows.
pub fn arr2<'py, T: numpy::Element + Clone>(
    py: Python<'py>,
    rows: &[Vec<T>],
) -> PyResult<Bound<'py, PyArray2<T>>> {
    let width = rows.first().map_or(0, |r| r.len());
    let flat: Vec<T> = rows.iter().flatten().cloned().collect();
    let a = Array2::from_shape_vec((rows.len(), width), flat)
        .map_err(|e| value_error(e.to_string()))?;
    Ok(a.into_pyarray(py))
}

/// A (T, 2, G) numpy array from counts by time.
pub fn arr3<'py>(py: Python<'py>, k: &[demog::BySex]) -> PyResult<Bound<'py, PyArray3<f64>>> {
    let g = k.first().map_or(0, |kt| kt[0].len());
    let flat: Vec<f64> = k
        .iter()
        .flat_map(|kt| kt.iter().flatten())
        .cloned()
        .collect();
    let a =
        Array3::from_shape_vec((k.len(), 2, g), flat).map_err(|e| value_error(e.to_string()))?;
    Ok(a.into_pyarray(py))
}

/// A (2, G) numpy array from `[female, male]`.
pub fn sex_arr<'py>(py: Python<'py>, x: &demog::BySex) -> PyResult<Bound<'py, PyArray2<f64>>> {
    arr2(py, x)
}

/// A life table as the dict the Python `life_table` returned.
pub fn lt_dict(py: Python<'_>, lt: demog::LifeTable) -> PyResult<Bound<'_, PyDict>> {
    let d = PyDict::new(py);
    d.set_item("mx", arr1(py, lt.mx))?;
    d.set_item("qx", arr1(py, lt.qx))?;
    d.set_item("ax", arr1(py, lt.ax))?;
    d.set_item("lx", arr1(py, lt.lx))?;
    d.set_item("dx", arr1(py, lt.dx))?;
    d.set_item("Lx", arr1(py, lt.big_lx))?;
    d.set_item("Tx", arr1(py, lt.tx))?;
    d.set_item("ex", arr1(py, lt.ex))?;
    Ok(d)
}

/// A life table from such a dict.
pub fn lt_from_dict(d: &Bound<'_, PyDict>) -> PyResult<demog::LifeTable> {
    let col = |k: &str| -> PyResult<Vec<f64>> { Ok(vec1(&get(d, k)?.extract::<In1>()?)) };
    Ok(demog::LifeTable {
        mx: col("mx")?,
        qx: col("qx")?,
        ax: col("ax")?,
        lx: col("lx")?,
        dx: col("dx")?,
        big_lx: col("Lx")?,
        tx: col("Tx")?,
        ex: col("ex")?,
    })
}

/// The age-group width `n`, checked.
pub fn width(n: usize) -> PyResult<usize> {
    if demog::ages::valid_width(n) {
        Ok(n)
    } else {
        Err(value_error(format!(
            "age-group width must divide {}, got {n}",
            demog::ages::OPEN_AGE
        )))
    }
}

/// The input schedules from an app parameter dict (`n`, `mx`, `fx`, `srb`, and `nu` if given).
pub fn schedules(params: &Bound<'_, PyDict>) -> PyResult<demog::Schedules> {
    let n = width(get(params, "n")?.extract()?)?;
    let mx = by_sex(&get(params, "mx")?.extract::<In2>()?)?;
    let fx = vec1(&get(params, "fx")?.extract::<In1>()?);
    let srb: f64 = get(params, "srb")?.extract()?;
    let nu = match get_opt(params, "nu")? {
        None => None,
        Some(v) => Some(by_sex(&v.extract::<In2>()?)?),
    };
    let g = demog::ages::group_count(n);
    let ok = fx.len() == g
        && mx.iter().all(|r| r.len() == g)
        && nu.as_ref().is_none_or(|v| v.iter().all(|r| r.len() == g));
    if !ok {
        return Err(value_error(format!(
            "schedules must have {g} age groups for width {n}"
        )));
    }
    Ok(demog::Schedules { n, mx, fx, srb, nu })
}

/// The input schedules of a run: one set for every step, or one for each step.
pub enum Inputs {
    /// One set of schedules, for every step.
    Same(demog::Schedules),
    /// The schedules of each step.
    ByStep(Vec<demog::Schedules>),
}

impl Inputs {
    /// The schedules of the first step (of every step when they do not change).
    pub fn first(&self) -> &demog::Schedules {
        match self {
            Inputs::Same(s) => s,
            Inputs::ByStep(p) => &p[0],
        }
    }
}

/// A run's schedules from what the app passes: a parameter dict (the same schedules at every
/// step) or a list of `steps` parameter dicts (the schedules of each step, all of one width).
/// A dict that is the same Python object as the one before it is not read again.
pub fn inputs(params: &Bound<'_, PyAny>, steps: usize) -> PyResult<Inputs> {
    if let Ok(d) = params.downcast::<PyDict>() {
        return Ok(Inputs::Same(schedules(d)?));
    }
    let list = params
        .downcast::<PyList>()
        .map_err(|_| value_error("the schedules must be a dict, or a list of one dict a step"))?;
    if list.len() != steps || steps == 0 {
        return Err(value_error(format!(
            "a list of schedules must have one for each of the {steps} steps, got {}",
            list.len()
        )));
    }
    let mut out: Vec<demog::Schedules> = Vec::with_capacity(steps);
    let mut before: Option<Bound<'_, PyAny>> = None;
    for item in list.iter() {
        let same = before.as_ref().is_some_and(|b| b.is(&item));
        let sch = if same {
            out[out.len() - 1].clone()
        } else {
            let d = item
                .downcast::<PyDict>()
                .map_err(|_| value_error("each step's schedules must be a dict"))?;
            schedules(d)?
        };
        if out.first().is_some_and(|f| f.n != sch.n) {
            return Err(value_error("every step's schedules must have one width"));
        }
        out.push(sch);
        before = Some(item);
    }
    Ok(Inputs::ByStep(out))
}
