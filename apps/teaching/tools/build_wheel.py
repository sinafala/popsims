"""Build popsims for other programs: one wheel for this kind of computer, for Python 3.11 and
later. It holds the package popsims (the API, the command line and all they need), the engine's
parameter tables, the part of the package spehs that popsims uses, and the Rust engine. No
Shiny.

    make wheel                                        # into apps/teaching/dist/
    PYTHON tools/build_wheel.py [--out FOLDER] [--maturin PATH]

maturin builds the engine against Python's stable interface (abi3), so the one file serves every
later Python. The wheel is put together in a temporary folder."""

import argparse
import os
import re
import shutil
import subprocess
import tempfile
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
ROOT = HERE.parents[1]
APP = HERE / "app"
CRATE = ROOT / "engines" / "rust" / "crates" / "py" / "Cargo.toml"
#: what popsims uses of the package spehs (the public repository carries the same list)
SPEHS = ("hdss", "history", "output", "population", "spehr", "spehr_sql", "study")
INIT = '''"""The parts of SPEHS (Clark 2001) that popsims uses: the simulated HDSS, the SPEHR databases
and their analyses. The simulations run in Rust (spehs_rs)."""

__version__ = "{version}"
'''
PYPROJECT = '''[build-system]
requires = ["maturin>=1.7,<2"]
build-backend = "maturin"

[project]
name = "popsims"
version = "{version}"
description = "Population simulators: cohort-component projection, stochastic forecast and SPEHS"
readme = "README.md"
requires-python = ">=3.11"
authors = [{{ name = "Samuel J. Clark", email = "work@samclark.net" }}]
maintainers = [{{ name = "Samuel J. Clark", email = "work@samclark.net" }}]
license = {{ file = "LICENSE.md" }}
dependencies = ["numpy>=1.26", "duckdb>=1.1"]

[project.optional-dependencies]
pandas = ["pandas"]

[project.scripts]
popsims = "popsims.cli:main"

[tool.maturin]
manifest-path = "{crate}"
module-name = "spehs_rs.spehs_rs"
python-source = "python"
python-packages = ["popsims", "spehs", "spehs_rs"]
features = ["pyo3/abi3-py311"]
strip = true

[tool.maturin.sbom]
rust = false
'''


def version(path, name="__version__"):
    return re.search(rf'^{name} = "([^"]+)"', path.read_text(encoding="utf-8"), re.M).group(1)


def stage(folder):
    """Put the wheel's Python, data and metadata in `folder`."""
    python = folder / "python"
    skip = shutil.ignore_patterns("__pycache__")
    shutil.copytree(APP / "popsims", python / "popsims", ignore=skip)
    shutil.copytree(APP / "engine_data", python / "popsims" / "engine_data", ignore=skip)
    (python / "spehs").mkdir()
    for m in SPEHS:
        shutil.copy2(APP / "spehs" / f"{m}.py", python / "spehs")
    shutil.copytree(APP / "spehs" / "data" / "spehr", python / "spehs" / "data" / "spehr")
    (python / "spehs" / "__init__.py").write_text(
        INIT.format(version=version(APP / "spehs" / "__init__.py")), encoding="utf-8")
    # maturin puts an engine beside other packages inside a package of its own
    (python / "spehs_rs").mkdir()
    (python / "spehs_rs" / "__init__.py").write_text(
        '"""The Rust engine."""\n\nfrom .spehs_rs import *  # noqa: F403\n', encoding="utf-8")
    # the licence: beside the app in this repository, at the top in the public one
    top = HERE / "release" if (HERE / "release").is_dir() else ROOT
    shutil.copy2(top / "LICENSE.md", folder)
    shutil.copy2(HERE / "API.md", folder / "README.md")
    (folder / "pyproject.toml").write_text(
        PYPROJECT.format(version=version(APP / "popsims" / "provenance.py", "VERSION"),
                         crate=CRATE.as_posix()), encoding="utf-8")


def main():
    a = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    a.add_argument("--out", type=Path, default=HERE / "dist")
    a.add_argument("--maturin", default="maturin")
    args = a.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="popsims-wheel-") as tmp:
        stage(Path(tmp))
        # no path of this computer in the wheel: not in the engine (Rust writes its sources' paths
        # for its error messages), nor in a parts list (sbom, above)
        flags = "\x1f".join(f"--remap-path-prefix={a}={b}" for a, b in (
            (ROOT, "popsims"), (Path.home(), "home")))
        subprocess.run([args.maturin, "build", "--release", "--quiet", "--target-dir",
                        str(ROOT / "engines" / "rust" / "target" / "wheel"), "--out",
                        str(args.out.resolve())], cwd=tmp, check=True,
                       env=dict(os.environ, CARGO_ENCODED_RUSTFLAGS=flags))
    for f in sorted(args.out.glob("popsims-*.whl")):
        with zipfile.ZipFile(f) as z:
            leaks = [n for n in z.namelist() if str(Path.home()).encode() in z.read(n)]
        if leaks:
            raise SystemExit(f"{f.name} holds this computer's paths, in {', '.join(leaks)}")
        print(f"{f} ({f.stat().st_size / 1e6:.1f} MB)")


if __name__ == "__main__":
    main()
