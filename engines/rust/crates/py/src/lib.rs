//! `spehs_rs`: the teaching app's way into the Rust crates (`docs/design/app-rust.md`).
//!
//! One submodule per crate (`spehs_rs.demog`, …). Functions take and return numpy arrays and
//! Python dicts in the shapes of the Python code they replace, so the app switches with an
//! import. Built natively and for Pyodide.

// The browser build (Pyodide 0.27.7) uses Rust nightly-2025-02-01, before `if let … && …`
// was stable; the gate enables it there (docs/design/app-rust.md).
#![cfg_attr(target_os = "emscripten", feature(let_chains))]

use pyo3::prelude::*;

mod convert;
mod demog;
mod hdss;
mod spehr;
mod spehr_analysis;
mod spehs;

#[pymodule]
fn spehs_rs(m: &Bound<'_, PyModule>) -> PyResult<()> {
    let sub = PyModule::new(m.py(), "demog")?;
    demog::register(&sub)?;
    m.add_submodule(&sub)?;
    let sub = PyModule::new(m.py(), "hdss")?;
    hdss::register(&sub)?;
    m.add_submodule(&sub)?;
    let sub = PyModule::new(m.py(), "spehs")?;
    spehs::register(&sub)?;
    m.add_submodule(&sub)?;
    let sub = PyModule::new(m.py(), "spehr")?;
    spehr::register(&sub)?;
    m.add_submodule(&sub)?;
    Ok(())
}
