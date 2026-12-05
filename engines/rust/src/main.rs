//! `spehs-rust`: the command line of contract section 11, over the `spehs` library.

#![forbid(unsafe_code)]

use std::collections::BTreeSet;
use std::ffi::OsString;
use std::path::PathBuf;
use std::process::ExitCode;

use spehs::{ENGINE, ENGINE_VERSION, Error, Founders, Model, RunSpec, Start};

const HELP: &str = "\
spehs-rust: the SPEHS population simulator (engines/VERSIONS.md)

Usage:
  spehs-rust [--model NAME [--features LIST]] --params DIR
             (--state DIR | --founders MLOW,MHIGH,FLOW,FHIGH,NM,NF)
             --t0 T --months N --seed S --out DIR
             [--random-hiv-from T] [--migration FILE] [--trace] [--trace-month T]...

  --model NAME           model version (default: v0.1):
                           v0.0    the Access SPEHS exactly (engines/CONTRACT-v0.0.md)
                           v0.1    v0.0 with transmission by direction (engines/CONTRACT-v0.1.md)
                           v0.2    v0.1 with sensible demography (engines/CONTRACT-v0.2.md)
                           v0.3    v0.2 with the partnership network (engines/CONTRACT-v0.3.md)
                           custom  the flags of --features, recorded as custom
  --features LIST        with --model custom: comma-separated, left to right from all off;
                         a model name turns on its flags, NAME turns a flag on, -NAME off
                         (e.g. v0.2,-deaths_first); run_info.json lists the flags
  --params DIR           parameter directory: the 15 tables, and the new ones a model reads
                         (engines/data/v0.2/params for v0.2, engines/data/v0.3/params for v0.3)
  --state DIR            start-state directory (the six tables at the start of month T0)
  --founders ...         founders mode: six integers, subMakeT0's arguments in order
  --t0 T                 first simulated month
  --months N             number of months, N >= 0
  --seed S               generator seed, 0 <= S < 2^64
  --out DIR              output directory (created if absent; files overwritten)
  --random-hiv-from T    random HIV incidence from month T on (default: off)
  --migration FILE       migration rates for the households add-on (CONTRACT-households.md)
  --trace                also write trace.csv
  --trace-month T        also write draws-T.csv; may be repeated
  --help, --version      print and exit

Exit status: 0 on success; 2 on any error, with one line on standard error.
";

/// What the command line asks for.
enum Command {
    Help,
    Version,
    Run(Box<RunSpec>),
}

fn main() -> ExitCode {
    let args: Vec<OsString> = std::env::args_os().skip(1).collect();
    let result = parse(&args).and_then(|command| match command {
        Command::Help => {
            print!("{HELP}");
            Ok(())
        }
        Command::Version => {
            println!("{ENGINE} {ENGINE_VERSION}");
            Ok(())
        }
        Command::Run(spec) => spehs::run(&spec).map(|info| {
            println!(
                "{} months from {}: {} lives ({} alive), {} draws, {:.2} s",
                info.months,
                info.t0,
                info.rows[0],
                info.alive_end,
                info.rng_draws,
                info.wall_seconds
            );
        }),
    });
    match result {
        Ok(()) => ExitCode::SUCCESS,
        Err(e) => {
            eprintln!("{ENGINE}: {e}");
            ExitCode::from(2)
        }
    }
}

fn usage(message: impl Into<String>) -> Error {
    Error::Usage(format!("{} (see --help)", message.into()))
}

/// Parses the arguments after the program name.
fn parse(args: &[OsString]) -> Result<Command, Error> {
    let mut model: Option<String> = None;
    let mut features: Option<String> = None;
    let mut params = None;
    let mut state = None;
    let mut founders = None;
    let mut t0 = None;
    let mut months = None;
    let mut seed = None;
    let mut out = None;
    let mut random_hiv_from = None;
    let mut trace = false;
    let mut trace_months = BTreeSet::new();
    let mut migration = None;

    let mut it = args.iter();
    while let Some(arg) = it.next() {
        let flag = arg
            .to_str()
            .ok_or_else(|| usage(format!("unknown argument {arg:?}")))?;
        let mut value = || {
            it.next()
                .ok_or_else(|| usage(format!("{flag} needs a value")))
        };
        match flag {
            "--help" | "-h" => return Ok(Command::Help),
            "--version" | "-V" => return Ok(Command::Version),
            "--model" => set_once(&mut model, flag, value()?.to_string_lossy().into_owned())?,
            "--features" => {
                set_once(&mut features, flag, value()?.to_string_lossy().into_owned())?;
            }
            "--params" => set_once(&mut params, flag, PathBuf::from(value()?))?,
            "--state" => set_once(&mut state, flag, PathBuf::from(value()?))?,
            "--founders" => set_once(&mut founders, flag, parse_founders(value()?)?)?,
            "--t0" => set_once(&mut t0, flag, parse_i64(flag, value()?)?)?,
            "--months" => set_once(&mut months, flag, parse_months(value()?)?)?,
            "--seed" => set_once(&mut seed, flag, parse_seed(value()?)?)?,
            "--out" => set_once(&mut out, flag, PathBuf::from(value()?))?,
            "--random-hiv-from" => {
                set_once(&mut random_hiv_from, flag, parse_i64(flag, value()?)?)?;
            }
            "--trace" => trace = true,
            "--migration" => set_once(&mut migration, flag, PathBuf::from(value()?))?,
            "--trace-month" => {
                trace_months.insert(parse_i64(flag, value()?)?);
            }
            _ => return Err(usage(format!("unknown argument `{flag}`"))),
        }
    }

    let start = match (state, founders) {
        (Some(dir), None) => Start::State(dir),
        (None, Some(f)) => Start::Founders(f),
        _ => return Err(usage("give exactly one of --state and --founders")),
    };
    let model = match (model.as_deref(), features) {
        (Some("custom"), features) => Model::custom(features.as_deref().unwrap_or(""))
            .map_err(|e| usage(format!("--features: {e}")))?,
        (_, Some(_)) => return Err(usage("--features needs --model custom")),
        (Some(name), None) => Model::from_name(name).map_err(|e| usage(format!("--model: {e}")))?,
        (None, None) => Model::default_model(),
    };
    let required = |name: &str| usage(format!("{name} is required"));
    Ok(Command::Run(Box::new(RunSpec {
        model,
        params_dir: params.ok_or_else(|| required("--params"))?,
        start,
        t0: t0.ok_or_else(|| required("--t0"))?,
        months: months.ok_or_else(|| required("--months"))?,
        seed: seed.ok_or_else(|| required("--seed"))?,
        out: out.ok_or_else(|| required("--out"))?,
        random_hiv_from,
        trace,
        trace_months,
        migration,
    })))
}

fn set_once<T>(slot: &mut Option<T>, flag: &str, value: T) -> Result<(), Error> {
    if slot.replace(value).is_some() {
        return Err(usage(format!("{flag} is given twice")));
    }
    Ok(())
}

/// A decimal integer: an optional `-` and digits.
fn parse_i64(flag: &str, value: &OsString) -> Result<i64, Error> {
    let s = value.to_str().unwrap_or("");
    let digits = s.strip_prefix('-').unwrap_or(s);
    if digits.is_empty() || !digits.bytes().all(|b| b.is_ascii_digit()) {
        return Err(usage(format!(
            "{flag}: `{}` is not an integer",
            value.to_string_lossy()
        )));
    }
    s.parse()
        .map_err(|_| usage(format!("{flag}: `{s}` is out of range")))
}

fn parse_months(value: &OsString) -> Result<u64, Error> {
    let n = parse_i64("--months", value)?;
    u64::try_from(n).map_err(|_| usage("--months must be 0 or more"))
}

/// A decimal integer, `0 ≤ S < 2^64`.
fn parse_seed(value: &OsString) -> Result<u64, Error> {
    let s = value.to_str().unwrap_or("");
    if s.is_empty() || !s.bytes().all(|b| b.is_ascii_digit()) {
        return Err(usage(format!(
            "--seed: `{}` is not a decimal integer from 0 to 2^64 - 1",
            value.to_string_lossy()
        )));
    }
    s.parse()
        .map_err(|_| usage(format!("--seed: `{s}` is not below 2^64")))
}

fn parse_founders(value: &OsString) -> Result<Founders, Error> {
    let text = value.to_string_lossy();
    let fields: Vec<&str> = text.split(',').collect();
    if fields.len() != 6 {
        return Err(usage("--founders needs six comma-separated integers"));
    }
    let mut n = [0i64; 6];
    for (slot, field) in n.iter_mut().zip(&fields) {
        *slot = parse_i64("--founders", &OsString::from(*field))?;
    }
    Ok(Founders {
        male_low: n[0],
        male_high: n[1],
        female_low: n[2],
        female_high: n[3],
        males: n[4],
        females: n[5],
    })
}
