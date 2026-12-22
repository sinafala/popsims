# popsims (Population Simulators)

An app for learning how populations change and how we observe them. Set fertility, mortality and
migration, and the app moves the population forward two ways: a projection (the cohort-component
method, with no chance) and a forecast (the same model run person by person, with chance). A
simulated health and demographic surveillance system (HDSS) then watches the population, so you
can compare what it recorded with what happened. SPEHS (the Structured Population Event
History Simulator), the second simulator, is a full individual-level simulation of the Gwembe Tonga of Zambia: households, marriage and affairs,
births, deaths, migration and HIV, month by month, observed the same way.

The app has a section for each simulator (**Projection & forecast**, **SPEHS**), a **Guide**
(how to use every page and how the simulators work), **Save & load** (every setting, to a file
and back) and **About** (authors, licences, versions). Most pages have a **guided example** and
their own **help**. New to it? The Guide's **Start here** is a first session, step by step,
beginning with the guided example on Projection & forecast › Fertility.

**The paper:** [*The popsims simulators*](popsims-simulators.pdf) (PDF) gives each simulator's
equations and algorithms, and checks what they produce. The app's Guide links to the same file.

## Use it

| How | Where |
|---|---|
| **In your browser** (nothing to install; the first start takes a minute) | <https://sinafala.github.io/popsims/> |
| **On a Mac** (Apple silicon or Intel) | [Releases](https://github.com/sinafala/popsims/releases/latest): `popsims-<version>-macos-arm64.dmg` (Apple silicon: M1 and later) or `…-macos-x86_64.dmg` (Intel) |
| **On Windows** (10 or 11, 64-bit) | [Releases](https://github.com/sinafala/popsims/releases/latest): `popsims-<version>-windows-x64-setup.exe`, or the portable `…-windows-x64.zip`. Not yet signed, so Windows warns about it, and some computers block it; the browser version is the easier way on Windows |
| **From your own programs** (Python 3.11 or later) | [Releases](https://github.com/sinafala/popsims/releases/latest): `popsims-<version>-cp311-abi3-<system>.whl`, a Python package and a command that run the same simulators and give the same files. [Its guide](apps/teaching/API.md) |

The one-page [student guide](STUDENT-GUIDE.md) says how to install and start it on each system.

## What is inside

| Folder | What |
|---|---|
| `popsims-simulators.pdf` | The paper on the simulators (its LaTeX source is in the development repository) |
| `apps/teaching/app/` | The app (Shiny for Python). `app.py` builds the page (sections, their pages and the pages' views); a module per page or group of views; `guides.py` and `help.py` hold the guided examples and the help, `guide.py` the Guide, `about.py` the authors and licences; `www/popsims-simulators.pdf` is the paper the Guide links to |
| `engines/rust/` | The computation, in Rust: the projection and the forecast (`crates/demog`), the HDSS (`crates/hdss`), the SPEHS engine (the root crate) with its households and migration, the SPEHR databases and their analyses (`crates/spehr`), and the Python extension `spehs_rs` (`crates/py`) |
| `apps/teaching/app/engine_data/` | The SPEHS parameters (Gwembe Tonga, Clark 2001) and its base populations (the one the app starts from, grown by the current model, and the original one) |
| `python/spehs/spehs/data/spehr/` | The SPEHR metadata tables, which define the databases' semantics; the Rust compiles them in |
| `apps/teaching/app/popsims/` | What the app computes, without its page: the package that other programs use (`API.md` is its guide) |
| `apps/teaching/desktop/` | The desktop program: a local server and a native window, and its installers |
| `apps/teaching/tests/` | The app's tests |

Comments in the code sometimes cite design notes of the development repository, which is not
public.

## Run it from the source

You need Python 3.12 or later and Rust (<https://rustup.rs>).

```sh
python3 -m venv ~/.venvs/popsims
~/.venvs/popsims/bin/pip install -r requirements.txt maturin
(cd engines/rust/crates/py && VIRTUAL_ENV=~/.venvs/popsims ~/.venvs/popsims/bin/maturin develop --release)
~/.venvs/popsims/bin/shiny run apps/teaching/app/app.py      # then open http://127.0.0.1:8000
~/.venvs/popsims/bin/python -m pytest apps/teaching/tests    # the tests
```

The browser version is the same app exported with Shinylive; its Rust extension is built for
Pyodide (`apps/teaching/app/wheels/`).

## Authors and contributors

| Person | Roles | |
|---|---|---|
| Samuel J. Clark | author, maintainer, copyright holder | Department of Sociology, The Ohio State University; [ORCID 0000-0002-4929-6231](https://orcid.org/0000-0002-4929-6231); work@samclark.net |

The roles are R's (`aut`, `cre`, `cph`). Sources of data are cited, not listed as people.

Developed with the assistance of Claude (Anthropic) as a research assistant; every scientific and software development decision is the author's, and the author reviewed everything it produced.

## Cite

Clark, Samuel J. (2001). *An investigation into the impact of HIV on population dynamics in
Africa.* PhD dissertation, University of Pennsylvania. And this repository:
<https://github.com/sinafala/popsims> (see [`CITATION.cff`](CITATION.cff)). For the simulators'
equations, the paper: Clark, Samuel J. (2026). *The popsims simulators: the cohort-component
projection, the stochastic forecast, and SPEHS.* Draft, distributed with popsims
([`popsims-simulators.pdf`](popsims-simulators.pdf)).

## Licence

Free for any noncommercial use: research, teaching, study and personal projects, and use by
educational, charitable and public research organizations. The code is under the PolyForm
Noncommercial License 1.0.0; the documents, the parameter tables and the base population are
under CC BY-NC 4.0. See [`LICENSE.md`](LICENSE.md) and [`NOTICE`](NOTICE).
