"""The About section: who made popsims, how to cite it, its licences and what this copy runs on.
How to use the app, and how its simulators work, is the Guide's (guide.py).

The author's details are stated once, here; the release's other files (CITATION.cff, NOTICE, the
README, the package metadata) state the same, and tests/test_authorship.py keeps them equal.
The roles are R's: author (aut), maintainer (cre) and copyright holder (cph). AI assistance is
an acknowledgement, never an author."""

import csv
import platform
import sys
from pathlib import Path

from popsims import provenance
from common import IN_BROWSER, PAPER_TITLE, PAPER_URL, PLOTLY_FILE, REPOSITORY

NAME = "Samuel J. Clark"
ROLES = "author, maintainer, copyright holder"
AFFILIATION = "Department of Sociology, The Ohio State University"
ORCID = "0000-0002-4929-6231"
EMAIL = "work@samclark.net"
SITE = "https://samclark.net"
AI = ("Developed with the assistance of Claude (Anthropic) as a research assistant; every "
      "scientific and software development decision is the author's, and the author reviewed "
      "everything it produced.")
WEB = "https://sinafala.github.io/popsims/"
DISSERTATION = ("Clark, Samuel J. (2001). *An investigation into the impact of HIV on population "
                "dynamics in Africa.* PhD dissertation, University of Pennsylvania.")
MODEL = "v0.3"                                   # the SPEHS model the app runs (spehs_rust.py)


def running_as():
    """How this copy runs: the desktop program, in a browser, or from the source."""
    if IN_BROWSER:
        return "In a browser (Shinylive: Python compiled to WebAssembly)"
    if getattr(sys, "frozen", False):
        return "The desktop program"
    return "From the source"


def system():
    """The system this copy runs on, as its user would name it."""
    if IN_BROWSER:
        return "A browser (WebAssembly)"
    machine = f" ({platform.machine()})" if platform.machine() else ""
    if sys.platform == "darwin":
        return f"macOS {platform.mac_ver()[0]}{machine}"
    return f"{platform.system() or sys.platform} {platform.release()}{machine}".strip()


def metadata_version():
    """The version of the SPEHR metadata tables this copy carries."""
    path = Path(__file__).resolve().parent / "spehs" / "data" / "spehr" / "Metadata_Version.csv"
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.reader(f))[-1][0]


def _version(name):
    try:
        return __import__(name).__version__
    except Exception:       # a package this copy runs without, or one that does not say
        return "not known"


def software():
    """What this copy runs on: (what, value) rows."""
    return [
        ("popsims", provenance.VERSION),
        ("Running", running_as()),
        ("System", system()),
        ("Python", sys.version.split()[0]),
        ("Shiny for Python", _version("shiny")),
        ("NumPy", _version("numpy")),
        ("Matplotlib", _version("matplotlib")),
        ("DuckDB", _version("duckdb")),
        ("Plotly.js", PLOTLY_FILE.removeprefix("plotly-").removesuffix(".min.js")),
        ("SPEHS model", f"{MODEL}, run by the Rust engine (`spehs_rs`)"),
        ("SPEHR metadata", metadata_version()),
        ("Model schedules", "from the UN's World Population Prospects 2024"),
    ]


_SOFTWARE = "\n".join(f"| {k} | {v} |" for k, v in software())

ABOUT = f"""
*popsims {provenance.VERSION}*

**popsims** (Population Simulators) is an app for learning how populations change and how we
observe them: a cohort-component projection, its stochastic forecast, and SPEHS (the
Structured Population Event History Simulator), an individual-level simulation of households,
unions, births, deaths, migration and HIV. A simulated health and demographic surveillance
system (HDSS) can watch a forecast run or a SPEHS run, as a field team would. How to use the app, and how each simulator works, is in the
[Guide](#gd-what); the equations and algorithms are in [the paper](#gd-paper).

### Authors and contributors

| Person | Roles | |
|---|---|---|
| {NAME} | {ROLES} | {AFFILIATION}; [ORCID {ORCID}](https://orcid.org/{ORCID}); {EMAIL} |

The roles are R's (`aut`, `cre`, `cph`). Sources of data are cited, not listed as people.

{AI}

### How to cite

{DISSERTATION}

{NAME} (2026). *popsims (Population Simulators)*, version {provenance.VERSION}.
<{REPOSITORY}>

For the simulators' equations: {NAME} (2026). *{PAPER_TITLE}.* Draft, distributed with
popsims. <{PAPER_URL}>

### Licence

Copyright (c) 2001–2026 {NAME} (<{SITE}>).

popsims is free to use, change and share for any noncommercial purpose: research, teaching,
study and personal projects, and use by educational, charitable, public research, public health
and government organizations. Commercial use needs a separate licence: write to {EMAIL}.

| What | Licence |
|---|---|
| The software | PolyForm Noncommercial License 1.0.0 |
| The data and documents: the SPEHS parameters and base population, the SPEHR metadata tables, this app's texts and the paper | Creative Commons Attribution-NonCommercial 4.0 International (CC BY-NC 4.0) |

The full texts come with the program and are in the repository (`LICENSE.md`, `NOTICE`,
`LICENSES/`).

### Data and software from others

- **World Population Prospects 2024** (United Nations, Department of Economic and Social
  Affairs, Population Division, 2024, Online Edition): the model fertility and mortality
  schedules and the mystery populations are derived from it. Licensed by the United Nations
  under CC BY 3.0 IGO. The app's use of it is not endorsed by the United Nations.
- **The packages the app runs on** (the table below, and others) keep their own licences. The
  desktop program lists every package and its licence with `popsims --licenses`.

### This copy

| | |
|---|---|
{_SOFTWARE}

- **Source:** <{REPOSITORY}>
- **In a browser:** <{WEB}>
- **Problems and questions:** write to {EMAIL}, with the version above and what you did. The
  desktop program keeps a log of its last start in its data folder (`logs/popsims.log`; on a Mac
  in `~/Library/Application Support/popsims`, on Windows in `%LOCALAPPDATA%\\popsims`).
"""
