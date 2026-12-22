//! `spehs_rs.demog`: the `demog` crate for the app. Each function's docstring names the Python it
//! replaced (now in `apps/teaching/tests/reference/`).

use numpy::{IntoPyArray, PyArray1, PyArray2};
use pyo3::prelude::*;
use pyo3::types::{PyDict, PyList};

use crate::convert::*;
use demog::nudges::{Clicks, N5};
use demog::stochastic;
use demog::{FEMALE, MALE};

/// Two (2, G) arrays, such as out- and in-migration rates.
type Pair<'py> = (Bound<'py, PyArray2<f64>>, Bound<'py, PyArray2<f64>>);

/// Registers the functions and constants.
pub fn register(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add("FEMALE", FEMALE)?;
    m.add("MALE", MALE)?;
    m.add("OPEN_AGE", demog::ages::OPEN_AGE)?;
    m.add("N5", N5)?;
    m.add("MX_STEP", demog::nudges::MX_STEP)?;
    m.add("FX_STEP", demog::nudges::FX_STEP)?;
    m.add("NU_STEP", demog::nudges::NU_STEP)?;
    m.add("INITIAL", stochastic::INITIAL)?;
    m.add("OPEN_EXTRA_CAP", stochastic::OPEN_EXTRA_CAP)?;
    m.add("BORN", stochastic::BORN)?;
    m.add("IMMIGRATED", stochastic::IMMIGRATED)?;
    m.add("ALIVE", stochastic::ALIVE)?;
    m.add("DIED", stochastic::DIED)?;
    m.add("EMIGRATED", stochastic::EMIGRATED)?;
    m.add("FLOW_KEYS", FLOW_KEYS)?;
    m.add_function(wrap_pyfunction!(life_table, m)?)?;
    m.add_function(wrap_pyfunction!(survival_ratios, m)?)?;
    m.add_function(wrap_pyfunction!(age_groups, m)?)?;
    m.add_function(wrap_pyfunction!(group_mean, m)?)?;
    m.add_function(wrap_pyfunction!(group_mx, m)?)?;
    m.add_function(wrap_pyfunction!(single_year, m)?)?;
    m.add_function(wrap_pyfunction!(svd_mx_single, m)?)?;
    m.add_function(wrap_pyfunction!(svd_mx, m)?)?;
    m.add_function(wrap_pyfunction!(svd_fx_shape, m)?)?;
    m.add_function(wrap_pyfunction!(svd_fx, m)?)?;
    m.add_function(wrap_pyfunction!(svd_z_range, m)?)?;
    m.add_function(wrap_pyfunction!(migration_schedule, m)?)?;
    m.add_function(wrap_pyfunction!(migration_rates, m)?)?;
    m.add_function(wrap_pyfunction!(migration_split, m)?)?;
    m.add_function(wrap_pyfunction!(nudge_index, m)?)?;
    m.add_function(wrap_pyfunction!(apply_nudges, m)?)?;
    m.add_function(wrap_pyfunction!(components, m)?)?;
    m.add_function(wrap_pyfunction!(project, m)?)?;
    m.add_function(wrap_pyfunction!(projection_matrix, m)?)?;
    m.add_function(wrap_pyfunction!(stable, m)?)?;
    m.add_function(wrap_pyfunction!(summary, m)?)?;
    m.add_function(wrap_pyfunction!(integer_population, m)?)?;
    m.add_function(wrap_pyfunction!(initial_population, m)?)?;
    m.add_function(wrap_pyfunction!(measures, m)?)?;
    m.add_function(wrap_pyfunction!(run_replicates, m)?)?;
    Ok(())
}

// ------------------------------------------------------------------------------ life tables

/// `life_table(mx, n)`: a dict of arrays `mx, qx, ax, lx, dx, Lx, Tx, ex` (was
/// `lifetable.life_table`).
#[pyfunction]
fn life_table<'py>(py: Python<'py>, mx: In1<'py>, n: f64) -> PyResult<Bound<'py, PyDict>> {
    let mx = vec1(&mx);
    mortality_ok(&mx)?;
    if !(n.is_finite() && n > 0.0) {
        return Err(value_error("the age groups' width must be positive"));
    }
    lt_dict(py, demog::life_table(&mx, n))
}

/// `survival_ratios(lt, n)`: `(S, b)` from a life-table dict (was `lifetable.survival_ratios`).
#[pyfunction]
fn survival_ratios<'py>(
    py: Python<'py>,
    lt: &Bound<'py, PyDict>,
    n: f64,
) -> PyResult<(Bound<'py, PyArray1<f64>>, f64)> {
    let table = lt_from_dict(lt)?;
    let g = table.big_lx.len();
    if g < 2 || table.tx.len() != g || table.lx.len() != g {
        return Err(value_error(
            "survival ratios need Lx, Tx and lx of one length, at least two age groups",
        ));
    }
    let (s, b) = demog::survival_ratios(&table, n);
    Ok((arr1(py, s), b))
}

// ------------------------------------------------------------------------------ ages

/// `age_groups(n)`: lower bounds 0, n, …, 100 (was `schedules.age_groups`).
#[pyfunction]
fn age_groups(py: Python<'_>, n: usize) -> PyResult<Bound<'_, PyArray1<i64>>> {
    let a: Vec<i64> = demog::ages::age_groups(width(n)?)
        .into_iter()
        .map(|a| a as i64)
        .collect();
    Ok(a.into_pyarray(py))
}

/// `group_mean(single, n)`: single-year values 0..100 averaged in n-year groups (was
/// `migration.to_groups`, `inputs._to_width_mean`).
#[pyfunction]
fn group_mean<'py>(
    py: Python<'py>,
    single: In1<'py>,
    n: usize,
) -> PyResult<Bound<'py, PyArray1<f64>>> {
    let single = single_ages(&single)?;
    Ok(arr1(py, demog::ages::group_mean(&single, width(n)?)))
}

/// `group_mx(single, n)`: single-year death rates 0..100 as n-year rates (was
/// `svdmodel.aggregate_mx`, `inputs._to_width_mx`).
#[pyfunction]
fn group_mx<'py>(
    py: Python<'py>,
    single: In1<'py>,
    n: usize,
) -> PyResult<Bound<'py, PyArray1<f64>>> {
    let single = single_ages(&single)?;
    mortality_ok(&single)?;
    Ok(arr1(py, demog::ages::group_mx(&single, width(n)?)))
}

/// A single-year schedule, checked to have 101 values.
fn single_ages(a: &In1) -> PyResult<Vec<f64>> {
    let v = vec1(a);
    if v.len() != demog::ages::SINGLE_AGES {
        return Err(value_error(format!(
            "expected {} single-year values, got {}",
            demog::ages::SINGLE_AGES,
            v.len()
        )));
    }
    Ok(v)
}

/// `single_year(ages, values)`: rows at increasing lower bounds expanded to single ages 0..100
/// (was `inputs._single_year`).
#[pyfunction]
fn single_year<'py>(
    py: Python<'py>,
    ages: In1<'py>,
    values: In1<'py>,
) -> PyResult<Bound<'py, PyArray1<f64>>> {
    let (ages, values) = (vec1(&ages), vec1(&values));
    if ages.len() != values.len() {
        return Err(value_error("ages and values differ in length"));
    }
    finite("ages", &ages)?;
    if ages.windows(2).any(|w| w[1] <= w[0]) {
        return Err(value_error("ages must increase"));
    }
    Ok(arr1(py, demog::ages::single_year(&ages, &values)))
}

// ------------------------------------------------------------------------------ schedules

/// `svd_mx_single(z)`: single-year death rates (2, 101) for standardised mortality weights z
/// (was `svdmodel.mx_single`).
#[pyfunction]
fn svd_mx_single<'py>(py: Python<'py>, z: In1<'py>) -> PyResult<Bound<'py, PyArray2<f64>>> {
    sex_arr(py, &demog::svd::mx_single(three(&z)?))
}

/// `svd_mx(z, n)`: death rates (2, G) in n-year groups (was
/// `svdmodel.aggregate_mx(svdmodel.mx_single(z), n)`).
#[pyfunction]
fn svd_mx<'py>(py: Python<'py>, z: In1<'py>, n: usize) -> PyResult<Bound<'py, PyArray2<f64>>> {
    sex_arr(py, &demog::svd::mx_groups(three(&z)?, width(n)?))
}

fn three(z: &In1) -> PyResult<[f64; 3]> {
    let v = vec1(z);
    finite("weights", &v)?;
    v.try_into()
        .map_err(|_| value_error("expected three weights"))
}

/// `svd_fx_shape(z2, z3)`: the proportional fertility schedule, single ages 15..49 (was
/// `svdmodel.fx_shape`).
#[pyfunction]
fn svd_fx_shape(py: Python<'_>, z2: f64, z3: f64) -> Bound<'_, PyArray1<f64>> {
    arr1(py, demog::svd::fx_shape(z2, z3))
}

/// `svd_fx(tfr, z2, z3, n)`: fertility rates in n-year groups (was `svdmodel.fx_groups`).
#[pyfunction]
fn svd_fx(
    py: Python<'_>,
    tfr: f64,
    z2: f64,
    z3: f64,
    n: usize,
) -> PyResult<Bound<'_, PyArray1<f64>>> {
    rates_ok("the total fertility rate", &[tfr])?;
    finite("weights", &[z2, z3])?;
    Ok(arr1(py, demog::svd::fx_groups(tfr, z2, z3, width(n)?)))
}

/// `svd_z_range(kind, j)`: a slider's limits, kind "mort" or "fert" (was `svdmodel.z_range`).
#[pyfunction]
fn svd_z_range(kind: &str, j: usize) -> PyResult<(f64, f64)> {
    let model = match kind {
        "mort" => demog::svd::Model::Mortality,
        "fert" => demog::svd::Model::Fertility,
        _ => return Err(value_error("kind must be \"mort\" or \"fert\"")),
    };
    if j > 2 {
        return Err(value_error("component index must be 0, 1 or 2"));
    }
    Ok(demog::svd::z_range(model, j))
}

/// `migration_schedule(level, peak, child, ratio, n)`: rates (2, G) (was
/// `migration.nu_schedule`).
#[pyfunction]
fn migration_schedule(
    py: Python<'_>,
    level: f64,
    peak: f64,
    child: f64,
    ratio: f64,
    n: usize,
) -> PyResult<Bound<'_, PyArray2<f64>>> {
    sex_arr(
        py,
        &demog::migration::schedule(level, peak, child, ratio, width(n)?),
    )
}

/// `migration_rates(out_level, in_level, peak, child, ratio, n)`: `(out, in)` rates, each
/// (2, G) (was `migration.rates`).
#[pyfunction]
fn migration_rates(
    py: Python<'_>,
    out_level: f64,
    in_level: f64,
    peak: f64,
    child: f64,
    ratio: f64,
    n: usize,
) -> PyResult<Pair<'_>> {
    let (o, i) = demog::migration::rates(out_level, in_level, peak, child, ratio, width(n)?);
    Ok((sex_arr(py, &o)?, sex_arr(py, &i)?))
}

/// `migration_split(nu)`: `(out, in)` rates (2, G) from net rates: the net's negative and
/// positive parts (was `migration.split` for a schedule with net rates only).
#[pyfunction]
fn migration_split<'py>(py: Python<'py>, nu: In2<'py>) -> PyResult<Pair<'py>> {
    let (o, i) = demog::migration::split_net(&by_sex(&nu)?);
    Ok((sex_arr(py, &o)?, sex_arr(py, &i)?))
}

// ------------------------------------------------------------------------------ nudges

/// `nudge_index(n)`: each n-year group's five-year nudge group (was `inputs.nudge_index`).
#[pyfunction]
fn nudge_index(py: Python<'_>, n: usize) -> PyResult<Bound<'_, PyArray1<i64>>> {
    let idx: Vec<i64> = demog::nudges::nudge_index(width(n)?)
        .into_iter()
        .map(|i| i as i64)
        .collect();
    Ok(idx.into_pyarray(py))
}

/// `apply_nudges(params, k_mx, k_fx, k_out=None, k_in=None)`: a copy of `params` with `mx`,
/// `fx`, `out`, `inr` and `nu` nudged (was `inputs.apply_nudges`). Out- and in-migration rates
/// come from `params["out"]` and `params["inr"]`, or from the net rate `params["nu"]`.
#[pyfunction]
#[pyo3(signature = (params, k_mx, k_fx, k_out=None, k_in=None))]
fn apply_nudges<'py>(
    py: Python<'py>,
    params: &Bound<'py, PyDict>,
    k_mx: In2<'py>,
    k_fx: In1<'py>,
    k_out: Option<In2<'py>>,
    k_in: Option<In2<'py>>,
) -> PyResult<Bound<'py, PyDict>> {
    let sch = schedules(params)?;
    let (out, inr) = match (get_opt(params, "out")?, get_opt(params, "inr")?) {
        (Some(o), Some(i)) => (by_sex(&o.extract::<In2>()?)?, by_sex(&i.extract::<In2>()?)?),
        _ => {
            let nu = by_sex(&get(params, "nu")?.extract::<In2>()?)?;
            demog::migration::split_net(&nu)
        }
    };
    let grid2 = |k: &In2| -> PyResult<[[f64; N5]; 2]> {
        let r = by_sex(k)?;
        let row = |v: &Vec<f64>| -> PyResult<[f64; N5]> {
            v.clone()
                .try_into()
                .map_err(|_| value_error(format!("nudges need {N5} five-year groups")))
        };
        Ok([row(&r[FEMALE])?, row(&r[MALE])?])
    };
    let k_mx = grid2(&k_mx)?;
    let k_fx: [f64; N5] = vec1(&k_fx)
        .try_into()
        .map_err(|_| value_error(format!("nudges need {N5} five-year groups")))?;
    let k_out = k_out.as_ref().map(&grid2).transpose()?;
    let k_in = k_in.as_ref().map(&grid2).transpose()?;
    let clicks = Clicks {
        mx: &k_mx,
        fx: &k_fx,
        out: k_out.as_ref(),
        inr: k_in.as_ref(),
    };
    let r = demog::nudges::apply(sch.n, &sch.mx, &sch.fx, &out, &inr, &clicks);
    let d = params.copy()?;
    d.set_item("mx", sex_arr(py, &r.mx)?)?;
    d.set_item("fx", arr1(py, r.fx))?;
    d.set_item("out", sex_arr(py, &r.out)?)?;
    d.set_item("inr", sex_arr(py, &r.inr)?)?;
    d.set_item("nu", sex_arr(py, &r.nu)?)?;
    Ok(d)
}

// ------------------------------------------------------------------------------ projection

/// `components(params, migration=True)`: dict of `lt` (two life-table dicts), `S`, `b`, `p`, `m`,
/// `m0` (was `ccpm.components`).
#[pyfunction]
#[pyo3(signature = (params, migration=true))]
fn components<'py>(
    py: Python<'py>,
    params: &Bound<'py, PyDict>,
    migration: bool,
) -> PyResult<Bound<'py, PyDict>> {
    let c = demog::ccpm::components(&schedules(params)?, migration);
    let d = PyDict::new(py);
    let [lf, lm] = c.lt;
    d.set_item("lt", PyList::new(py, [lt_dict(py, lf)?, lt_dict(py, lm)?])?)?;
    d.set_item("S", sex_arr(py, &c.s)?)?;
    d.set_item("b", arr1(py, c.b.to_vec()))?;
    d.set_item("p", arr1(py, c.p.to_vec()))?;
    d.set_item("m", sex_arr(py, &c.m)?)?;
    d.set_item("m0", arr1(py, c.m0.to_vec()))?;
    Ok(d)
}

/// `project(params, K0, steps)`: dict of `K` (steps+1, 2, G), `births` (steps, 2), `births_age`
/// (steps, G), `deaths` (steps, 2), `netmig` (steps, 2) (was `ccpm.project`).
///
/// `params`: a parameter dict (the same schedules at every step), or a list of `steps` dicts,
/// the schedules of each step (`ccpm::project_path`).
#[pyfunction]
#[pyo3(name = "project")]
fn project<'py>(
    py: Python<'py>,
    params: &Bound<'py, PyAny>,
    k0: In2<'py>,
    steps: usize,
) -> PyResult<Bound<'py, PyDict>> {
    let inp = inputs(params, steps)?;
    let sch = inp.first().clone();
    let k0 = by_sex(&k0)?;
    if k0.iter().any(|r| r.len() != sch.groups()) {
        return Err(value_error("K0 must have one count per age group"));
    }
    rates_ok("starting counts", k0.iter().flatten())?;
    let pr = match &inp {
        Inputs::Same(sch) => demog::ccpm::project(sch, &k0, steps),
        Inputs::ByStep(path) => demog::ccpm::project_path(path, &k0),
    };
    let col = |f: &dyn Fn(&demog::Flows) -> Vec<f64>| -> Vec<Vec<f64>> {
        pr.flows.iter().map(f).collect()
    };
    let d = PyDict::new(py);
    d.set_item("births", flows2(py, col(&|f| f.births.to_vec()), 2)?)?;
    d.set_item(
        "births_age",
        flows2(py, col(&|f| f.births_age.clone()), sch.groups())?,
    )?;
    d.set_item("deaths", flows2(py, col(&|f| f.deaths.to_vec()), 2)?)?;
    d.set_item("netmig", flows2(py, col(&|f| f.netmig.to_vec()), 2)?)?;
    d.set_item("K", arr3(py, &pr.k)?)?;
    Ok(d)
}

/// A (steps, width) array, also when there are no steps.
fn flows2(py: Python<'_>, rows: Vec<Vec<f64>>, width: usize) -> PyResult<Bound<'_, PyArray2<f64>>> {
    if rows.is_empty() {
        return Ok(numpy::ndarray::Array2::<f64>::zeros((0, width)).into_pyarray(py));
    }
    arr2(py, &rows)
}

/// `projection_matrix(params, migration=True)`: the (2G, 2G) projection matrix (was
/// `ccpm.projection_matrix`).
#[pyfunction]
#[pyo3(signature = (params, migration=true))]
fn projection_matrix<'py>(
    py: Python<'py>,
    params: &Bound<'py, PyDict>,
    migration: bool,
) -> PyResult<Bound<'py, PyArray2<f64>>> {
    arr2(
        py,
        &demog::ccpm::projection_matrix(&schedules(params)?, migration),
    )
}

/// `stable(params, migration=True)`: dict of `lam`, `r` and `dist` (2, G) (was `ccpm.stable`).
#[pyfunction]
#[pyo3(signature = (params, migration=true))]
fn stable<'py>(
    py: Python<'py>,
    params: &Bound<'py, PyDict>,
    migration: bool,
) -> PyResult<Bound<'py, PyDict>> {
    let st = demog::ccpm::stable(&schedules(params)?, migration);
    let d = PyDict::new(py);
    d.set_item("lam", st.lam)?;
    d.set_item("r", st.r)?;
    d.set_item("dist", sex_arr(py, &st.dist)?)?;
    Ok(d)
}

/// `summary(params)`: dict of `tfr, mac, srb, e0_f, e0_m, nrr, r, r_mig, gen_length` (was
/// `ccpm.summary`).
#[pyfunction]
fn summary<'py>(py: Python<'py>, params: &Bound<'py, PyDict>) -> PyResult<Bound<'py, PyDict>> {
    let s = demog::ccpm::summary(&schedules(params)?);
    let d = PyDict::new(py);
    for (k, v) in [
        ("tfr", s.tfr),
        ("mac", s.mac),
        ("srb", s.srb),
        ("e0_f", s.e0_f),
        ("e0_m", s.e0_m),
        ("nrr", s.nrr),
        ("r", s.r),
        ("r_mig", s.r_mig),
        ("gen_length", s.gen_length),
    ] {
        d.set_item(k, v)?;
    }
    Ok(d)
}

fn counts_arr(py: Python<'_>, k: [Vec<u64>; 2]) -> PyResult<Bound<'_, PyArray2<i64>>> {
    let rows: Vec<Vec<i64>> = k
        .iter()
        .map(|r| r.iter().map(|&v| v as i64).collect())
        .collect();
    arr2(py, &rows)
}

/// `integer_population(dist, total)`: integer counts (2, G) summing to `total`; ties in the
/// remainders go to the earlier cell (was `ccpm.integer_population`).
#[pyfunction]
fn integer_population<'py>(
    py: Python<'py>,
    dist: In2<'py>,
    total: u64,
) -> PyResult<Bound<'py, PyArray2<i64>>> {
    counts_arr(py, demog::ccpm::integer_population(&by_sex(&dist)?, total))
}

/// `initial_population(params, total, kind="stable")`: integer counts (2, G); kind "stable",
/// "rect" or "young" (was `ccpm.initial_population`).
#[pyfunction]
#[pyo3(signature = (params, total, kind="stable"))]
fn initial_population<'py>(
    py: Python<'py>,
    params: &Bound<'py, PyDict>,
    total: u64,
    kind: &str,
) -> PyResult<Bound<'py, PyArray2<i64>>> {
    let kind = match kind {
        "stable" => demog::InitialKind::Stable,
        "rect" => demog::InitialKind::Rectangular,
        "young" => demog::InitialKind::Young,
        other => return Err(value_error(format!("unknown initial population {other:?}"))),
    };
    counts_arr(
        py,
        demog::ccpm::initial_population(&schedules(params)?, total, kind),
    )
}

/// `measures(K, births, births_age, deaths, netmig, n, ages)`: dict of time series (was
/// `ccpm.measures`).
#[pyfunction]
#[allow(clippy::too_many_arguments)]
fn measures<'py>(
    py: Python<'py>,
    k: In3<'py>,
    births: In2<'py>,
    births_age: In2<'py>,
    deaths: In2<'py>,
    netmig: In2<'py>,
    n: usize,
    ages: In1<'py>,
) -> PyResult<Bound<'py, PyDict>> {
    let k = by_time(&k)?;
    let ages = vec1(&ages);
    let (births, deaths, netmig) = (
        rows::<2>(&births)?,
        rows::<2>(&deaths)?,
        rows::<2>(&netmig)?,
    );
    let births_age = rows_vec(&births_age);
    let steps = k.len().saturating_sub(1);
    let shapes_ok = k.iter().all(|kt| kt.iter().all(|r| r.len() == ages.len()))
        && [births.len(), deaths.len(), netmig.len(), births_age.len()]
            .iter()
            .all(|&l| l == steps)
        && births_age.iter().all(|r| r.len() == ages.len());
    if !shapes_ok {
        return Err(value_error("counts, flows and ages do not match in shape"));
    }
    let flows = demog::measures::RunFlows {
        births: &births,
        births_age: &births_age,
        deaths: &deaths,
        netmig: &netmig,
    };
    let m = demog::measures::measures(&k, &flows, width(n)?, &ages);
    let d = PyDict::new(py);
    for (key, v) in [
        ("total", m.total),
        ("female", m.female),
        ("male", m.male),
        ("sex_ratio", m.sex_ratio),
        ("dep_ratio", m.dep_ratio),
        ("child_dep", m.child_dep),
        ("old_dep", m.old_dep),
        ("growth", m.growth),
        ("cbr", m.cbr),
        ("cdr", m.cdr),
        ("cnmr", m.cnmr),
        ("tfr", m.tfr),
    ] {
        d.set_item(key, arr1(py, v))?;
    }
    Ok(d)
}

// ------------------------------------------------------------------------------ stochastic

/// The flows `run_replicates` returns, each (reps, steps, …).
const FLOW_KEYS: [&str; 6] = [
    "births",
    "births_age",
    "deaths",
    "immigrants",
    "emigrants",
    "netmig",
];

/// `run_replicates(params, K0, steps, reps, seed, keep=(0,), max_alive=400_000)`: `reps`
/// independent stochastic runs from integer counts `K0` (was `stochastic.run_replicates`).
///
/// Returns a dict: `counts` (reps, steps+1, 2, G); the flows of `FLOW_KEYS`, each (reps, steps,
/// 2) or, for `births_age`, (reps, steps, G); `micro`, person records (a dict of columns `sex,
/// birth, mother, entry, entry_int, exit, exit_int, id`) by replicate for those in `keep`; and
/// `truncated`, the replicates that stopped early. Counts and flows after a stop are NaN.
///
/// `params`: a parameter dict (the same schedules at every step), or a list of `steps` dicts,
/// the schedules of each step (`stochastic::run_replicates_path`).
#[pyfunction]
#[pyo3(signature = (params, k0, steps, reps, seed, keep=vec![0], max_alive=400_000))]
#[allow(clippy::too_many_arguments)]
fn run_replicates<'py>(
    py: Python<'py>,
    params: &Bound<'py, PyAny>,
    k0: In2<'py>,
    steps: usize,
    reps: usize,
    seed: u64,
    keep: Vec<usize>,
    max_alive: usize,
) -> PyResult<Bound<'py, PyDict>> {
    let inp = inputs(params, steps)?;
    let sch = inp.first().clone();
    let k0 = by_sex(&k0)?;
    if k0.iter().any(|r| r.len() != sch.groups()) {
        return Err(value_error("K0 must have one count per age group"));
    }
    if k0
        .iter()
        .flatten()
        .any(|&v| v < 0.0 || v.fract() != 0.0 || !v.is_finite())
    {
        return Err(value_error("K0 must hold whole, non-negative counts"));
    }
    if reps > MAX_REPS {
        return Err(value_error(format!(
            "at most {MAX_REPS} replicates, got {reps}"
        )));
    }
    let start: f64 = k0.iter().flatten().sum();
    if start > max_alive as f64 {
        return Err(value_error(format!(
            "K0 holds {start} people; a run holds at most {max_alive} (max_alive)"
        )));
    }
    let k0: [Vec<u64>; 2] = [FEMALE, MALE].map(|s| k0[s].iter().map(|&v| v as u64).collect());
    let runs = py.allow_threads(|| match &inp {
        Inputs::Same(sch) => {
            stochastic::run_replicates(sch, &k0, steps, reps, seed, &keep, max_alive)
        }
        Inputs::ByStep(path) => {
            stochastic::run_replicates_path(path, &k0, reps, seed, &keep, max_alive)
        }
    });

    let g = sch.groups();
    let d = PyDict::new(py);
    let counts: Vec<f64> = runs
        .iter()
        .flat_map(|r| r.counts.iter().flat_map(|kt| kt.iter().flatten()))
        .cloned()
        .collect();
    d.set_item("counts", arr_nd(py, counts, &[reps, steps + 1, 2, g])?)?;
    let pairs = |f: &dyn Fn(&stochastic::Run) -> &Vec<[f64; 2]>| -> Vec<f64> {
        runs.iter()
            .flat_map(|r| f(r).iter().flatten())
            .cloned()
            .collect()
    };
    let netmig: Vec<f64> = runs
        .iter()
        .flat_map(|r| {
            r.immigrants
                .iter()
                .zip(&r.emigrants)
                .flat_map(|(i, e)| [i[0] - e[0], i[1] - e[1]])
        })
        .collect();
    let births_age: Vec<f64> = runs
        .iter()
        .flat_map(|r| r.births_age.iter().flatten())
        .cloned()
        .collect();
    d.set_item(
        "births",
        arr_nd(py, pairs(&|r| &r.births), &[reps, steps, 2])?,
    )?;
    d.set_item("births_age", arr_nd(py, births_age, &[reps, steps, g])?)?;
    d.set_item(
        "deaths",
        arr_nd(py, pairs(&|r| &r.deaths), &[reps, steps, 2])?,
    )?;
    d.set_item(
        "immigrants",
        arr_nd(py, pairs(&|r| &r.immigrants), &[reps, steps, 2])?,
    )?;
    d.set_item(
        "emigrants",
        arr_nd(py, pairs(&|r| &r.emigrants), &[reps, steps, 2])?,
    )?;
    d.set_item("netmig", arr_nd(py, netmig, &[reps, steps, 2])?)?;

    let micro = PyDict::new(py);
    let mut truncated = Vec::new();
    for (i, r) in runs.into_iter().enumerate() {
        if r.truncated {
            truncated.push(i);
        }
        if let Some(m) = r.micro {
            micro.set_item(i, micro_dict(py, m)?)?;
        }
    }
    d.set_item("micro", micro)?;
    d.set_item("truncated", truncated)?;
    Ok(d)
}

/// An n-dimensional numpy array of doubles from a flat vector.
fn arr_nd<'py>(
    py: Python<'py>,
    flat: Vec<f64>,
    shape: &[usize],
) -> PyResult<Bound<'py, numpy::PyArrayDyn<f64>>> {
    let a = numpy::ndarray::ArrayD::from_shape_vec(shape, flat)
        .map_err(|e| value_error(e.to_string()))?;
    Ok(a.into_pyarray(py))
}

/// Person records as numpy columns, with the Python's dtypes; exact times in years since the
/// start (`t_exit` NaN while present).
fn micro_dict(py: Python<'_>, m: stochastic::Micro) -> PyResult<Bound<'_, PyDict>> {
    let d = PyDict::new(py);
    let n = m.len() as i64;
    let i8s = |v: Vec<u8>| -> Vec<i8> { v.into_iter().map(|x| x as i8).collect() };
    d.set_item("sex", i8s(m.sex).into_pyarray(py))?;
    d.set_item("birth", m.birth.into_pyarray(py))?;
    d.set_item("mother", m.mother.into_pyarray(py))?;
    d.set_item("entry", i8s(m.entry).into_pyarray(py))?;
    d.set_item("entry_int", m.entry_int.into_pyarray(py))?;
    d.set_item("exit", i8s(m.exit).into_pyarray(py))?;
    d.set_item("exit_int", m.exit_int.into_pyarray(py))?;
    d.set_item("t_birth", m.t_birth.into_pyarray(py))?;
    d.set_item("t_entry", m.t_entry.into_pyarray(py))?;
    d.set_item("t_exit", m.t_exit.into_pyarray(py))?;
    d.set_item("id", (0..n).collect::<Vec<i64>>().into_pyarray(py))?;
    Ok(d)
}
