"""The Rust extension `spehs_rs` (engines/rust/crates/py; docs/design/app-rust.md).

Natively it is installed in the app's venv (`make rust-py`). In the browser build (Shinylive,
Pyodide) the wheel built by `make rust-wasm` sits in `wheels/`; it is unpacked onto `sys.path`
at start-up. Pyodide runs in a web worker, where the WebAssembly module can load synchronously.
"""

import glob
import os
import sys
import zipfile

if sys.platform == "emscripten":
    _here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))    # the app's folder
    _wheels = sorted(glob.glob(os.path.join(_here, "wheels", "spehs_rs-*.whl")))
    if _wheels:
        _target = "/tmp/spehs_rs_wheel"
        zipfile.ZipFile(_wheels[-1]).extractall(_target)
        sys.path.insert(0, _target)

import spehs_rs  # noqa: E402

# One submodule per crate: `from popsims.rust import demog`, then demog.project(...), and so on.
demog = spehs_rs.demog
hdss = spehs_rs.hdss
