//! A whole run as the command line makes it (contract 8.1, 10, 11): load, simulate, write.

use std::collections::BTreeSet;
use std::fmt::Write as _;
use std::fs;
use std::path::PathBuf;
use std::time::Instant;

use crate::addon::Migration;
use crate::csv;
use crate::error::Error;
use crate::model::{Flag, Model};
use crate::params::Params;
use crate::sim::{Founders, Options, Simulation};
use crate::state::{MONTH_LIMIT, State, TABLES};
use crate::trace;
use crate::{ENGINE, ENGINE_VERSION};

/// Where the run starts: a start-state directory (6.4) or founders mode (6.5).
#[derive(Clone, Debug, PartialEq, Eq)]
pub enum Start {
    /// `--state DIR`.
    State(PathBuf),
    /// `--founders MLOW,MHIGH,FLOW,FHIGH,NM,NF`.
    Founders(Founders),
}

/// Everything a run needs: the command line of section 11.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct RunSpec {
    /// `--model NAME`: the model version.
    pub model: Model,
    /// `--params DIR`.
    pub params_dir: PathBuf,
    /// `--state` or `--founders`.
    pub start: Start,
    /// `--t0 T`.
    pub t0: i64,
    /// `--months N`.
    pub months: u64,
    /// `--seed S`.
    pub seed: u64,
    /// `--out DIR`.
    pub out: PathBuf,
    /// `--random-hiv-from T`.
    pub random_hiv_from: Option<i64>,
    /// `--trace`.
    pub trace: bool,
    /// `--trace-month T`, each month once.
    pub trace_months: BTreeSet<i64>,
    /// `--migration FILE`: rates for the households add-on's H2
    /// (`engines/CONTRACT-households.md` section 9).
    pub migration: Option<PathBuf>,
}

/// The contents of `run_info.json` (10.2).
#[derive(Clone, Debug, PartialEq)]
pub struct RunInfo {
    /// The model.
    pub model: Model,
    /// The seed.
    pub seed: u64,
    /// The first month.
    pub t0: i64,
    /// The number of months.
    pub months: u64,
    /// The `--state` argument as given, if any.
    pub state_dir: Option<String>,
    /// The founders arguments, if any.
    pub founders: Option<Founders>,
    /// The `--params` argument as given.
    pub params_dir: String,
    /// The first month of random incidence, if any.
    pub random_hiv_from: Option<i64>,
    /// The migration file, if any (`--migration`).
    pub migration: Option<String>,
    /// Calls to `next()` over the whole run.
    pub rng_draws: u64,
    /// The generator's four state words at the end.
    pub rng_state_end: [u64; 4],
    /// Row counts of the six output tables, in the order of [`TABLES`].
    pub rows: [usize; 6],
    /// Lives with `lngDOD` Null at the end.
    pub alive_end: usize,
    /// Run time in seconds.
    pub wall_seconds: f64,
}

impl RunInfo {
    /// `run_info.json`: two-space indent, keys in the contract's order, a final newline.
    pub fn to_json(&self) -> String {
        let mut j = String::new();
        let opt_int = |v: Option<i64>| v.map_or("null".to_string(), |v| v.to_string());
        let opt_str = |v: &Option<String>| v.as_deref().map_or("null".to_string(), json_string);
        let founders = self.founders.map_or("null".to_string(), |f| {
            format!(
                "[{}, {}, {}, {}, {}, {}]",
                f.male_low, f.male_high, f.female_low, f.female_high, f.males, f.females
            )
        });
        let words: Vec<String> = self
            .rng_state_end
            .iter()
            .map(|w| format!("\"0x{w:016x}\""))
            .collect();
        let rows: Vec<String> = TABLES
            .iter()
            .zip(self.rows)
            .map(|((name, _), n)| format!("    \"{name}\": {n}"))
            .collect();
        let start = if self.founders.is_some() {
            "founders"
        } else {
            "state"
        };
        let _ = writeln!(j, "{{");
        let features: Vec<String> = self
            .model
            .features()
            .iter()
            .map(|(name, on)| format!("    \"{name}\": {on}"))
            .collect();
        let _ = writeln!(
            j,
            "  \"contract\": {},",
            json_string(&self.model.contract())
        );
        let _ = writeln!(j, "  \"model\": {},", json_string(self.model.name()));
        let _ = writeln!(j, "  \"features\": {{\n{}\n  }},", features.join(",\n"));
        let _ = writeln!(j, "  \"engine\": {},", json_string(ENGINE));
        let _ = writeln!(j, "  \"engine_version\": {},", json_string(ENGINE_VERSION));
        let _ = writeln!(j, "  \"seed\": \"{}\",", self.seed);
        let _ = writeln!(j, "  \"t0\": {},", self.t0);
        let _ = writeln!(j, "  \"months\": {},", self.months);
        let _ = writeln!(j, "  \"start\": \"{start}\",");
        let _ = writeln!(j, "  \"state_dir\": {},", opt_str(&self.state_dir));
        let _ = writeln!(j, "  \"founders\": {founders},");
        let _ = writeln!(j, "  \"params_dir\": {},", json_string(&self.params_dir));
        let _ = writeln!(
            j,
            "  \"random_hiv_from\": {},",
            opt_int(self.random_hiv_from)
        );
        let _ = writeln!(j, "  \"migration\": {},", opt_str(&self.migration));
        let _ = writeln!(j, "  \"rng_draws\": {},", self.rng_draws);
        let _ = writeln!(j, "  \"rng_state_end\": [{}],", words.join(", "));
        let _ = writeln!(j, "  \"rows\": {{\n{}\n  }},", rows.join(",\n"));
        let _ = writeln!(j, "  \"alive_end\": {},", self.alive_end);
        let _ = writeln!(j, "  \"wall_seconds\": {:.3}", self.wall_seconds);
        let _ = writeln!(j, "}}");
        j
    }
}

/// A JSON string literal.
fn json_string(s: &str) -> String {
    let mut out = String::with_capacity(s.len() + 2);
    out.push('"');
    for c in s.chars() {
        match c {
            '"' => out.push_str("\\\""),
            '\\' => out.push_str("\\\\"),
            '\n' => out.push_str("\\n"),
            '\r' => out.push_str("\\r"),
            '\t' => out.push_str("\\t"),
            c if (c as u32) < 0x20 => {
                let _ = write!(out, "\\u{:04x}", c as u32);
            }
            c => out.push(c),
        }
    }
    out.push('"');
    out
}

/// Runs `spec`: loads the parameters and the start, simulates, and writes the six tables,
/// `run_info.json`, and the trace files asked for (section 10).
///
/// `--t0` and `--t0` + `--months` must be within ±[`MONTH_LIMIT`], as must the founders'
/// birth months.
pub fn run(spec: &RunSpec) -> Result<RunInfo, Error> {
    let started = Instant::now();
    let within = |t: i64| (-MONTH_LIMIT..=MONTH_LIMIT).contains(&t);
    let end = i64::try_from(spec.months)
        .ok()
        .and_then(|m| spec.t0.checked_add(m));
    if !within(spec.t0) || !end.is_some_and(within) {
        return Err(Error::Usage(format!(
            "--t0 and --t0 plus --months must be within ±{MONTH_LIMIT} (2^40)"
        )));
    }
    if let Start::Founders(f) = &spec.start
        && ![f.male_low, f.male_high, f.female_low, f.female_high]
            .into_iter()
            .all(within)
    {
        return Err(Error::Usage(format!(
            "--founders: birth months must be within ±{MONTH_LIMIT} (2^40)"
        )));
    }
    fs::create_dir_all(&spec.out).map_err(|e| Error::io(&spec.out, e))?;

    let mut params = Params::load(&spec.params_dir)?;
    if let Some(path) = &spec.migration {
        if !spec.model.has(Flag::Migration) {
            return Err(Error::Usage(
                "--migration needs the migration feature (--model custom --features …,households,migration)".into(),
            ));
        }
        params.migration = Some(Migration::load(path)?);
    }
    let options = Options {
        t0: spec.t0,
        random_hiv_from: spec.random_hiv_from,
        trace_months: spec.trace_months.clone(),
    };
    let mut sim = match &spec.start {
        Start::State(dir) => {
            let state = State::load(dir, spec.t0)?;
            Simulation::new(spec.model, params, state, spec.seed, options)?
        }
        Start::Founders(f) => {
            Simulation::with_founders(spec.model, params, *f, spec.seed, options)?
        }
    };
    sim.run(spec.months)?;

    let state = sim.state();
    state.write(&spec.out)?;
    if let Some(addon) = sim.addon() {
        addon.write(state, &spec.out)?;
    }
    if spec.trace {
        trace::write_trace(&spec.out.join("trace.csv"), sim.trace())?;
    }
    for &month in &spec.trace_months {
        let path = spec.out.join(format!("draws-{month}.csv"));
        trace::write_draws(&path, sim.draw_log(month).unwrap_or(&[]))?;
    }
    let (state_dir, founders) = match &spec.start {
        Start::State(dir) => (Some(dir.to_string_lossy().into_owned()), None),
        Start::Founders(f) => (None, Some(*f)),
    };
    let info = RunInfo {
        model: spec.model,
        seed: spec.seed,
        t0: spec.t0,
        months: spec.months,
        state_dir,
        founders,
        params_dir: spec.params_dir.to_string_lossy().into_owned(),
        random_hiv_from: spec.random_hiv_from,
        migration: spec
            .migration
            .as_ref()
            .map(|p| p.to_string_lossy().into_owned()),
        rng_draws: sim.rng().draws(),
        rng_state_end: sim.rng().state(),
        rows: state.row_counts(),
        alive_end: state.living_count(),
        wall_seconds: started.elapsed().as_secs_f64(),
    };
    csv::write_file(&spec.out.join("run_info.json"), info.to_json().as_bytes())?;
    Ok(info)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn json_strings_are_escaped() {
        assert_eq!(json_string("a\"b\\c\n\u{1}"), "\"a\\\"b\\\\c\\n\\u0001\"");
        assert_eq!(json_string("Funding:Grants/é"), "\"Funding:Grants/é\"");
    }
}
