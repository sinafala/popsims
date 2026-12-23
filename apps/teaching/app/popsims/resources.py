"""Will this computer cope? The gate in front of large operations, and progress windows.

Sam, 2026-12-10: SPEHS runs of more than 60 years, and the SPEHR database and network downloads
past their usual size limit, are allowed only after two warnings, are refused when it appears
the computer cannot complete them, and are refused outright in the browser version or any
deployment marked as limited. While they run, a failsafe stops them before the computer runs
out of memory or the run runs far over its estimated time.

- `LIMITED`: the browser version (Pyodide, a WebAssembly heap of at most 4 GB) or a deployment
  whose environment sets POPSIMS_LIMITED=1 (a shared server, say). No gated operation runs there.
- `Need`: what an operation is estimated to take (memory, disk, time); `spehs_run_need`,
  `database_need` and `network_need` make one, from the measurements below.
- `refusal(need)`: None if the operation may go ahead after the warnings; else why not.
- `confirm(...)`: the two warnings, one after the other, as modal dialogs (Shiny).
- `Failsafe`: checked after each simulated year (the engine's `on_year`); says why to stop.
- `busy(...)`: a progress window while results are computed.

The estimates were measured on 2026-12-10 on an M1 Max (64 GB), through the app's own calls
(docs/design/scripts/resources/: measure_chain.py, a SPEHS run with the tab's defaults, its
HDSS, its SPEHR tables and their analyses, at 60 and 200 years and 1 and 8 copies;
measure_downloads.py, the downloads past their usual limit through the app's test server)."""

import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from popsims.base import IN_BROWSER, database_gb

# memory as the systems report it (a "64 GB" Mac has 64 GiB); disk in decimal GB, as Finder
# and Explorer show it. The measured constants below are decimal GB, so read as GiB they err
# on the safe side (by 7%).
GIB = 2 ** 30

LIMITED = IN_BROWSER or os.environ.get("POPSIMS_LIMITED", "").strip() not in ("", "0")

# SPEHS runs longer than this are gated (the old maximum, kept as the usual limit)
PS_YEARS_USUAL = 60

# The share of the memory free now that a gated operation may be estimated to need: above it
# the operation is refused (the rest is left for the system and the other programs)
MEMORY_SHARE = 0.85
# The failsafe stops a run when the memory free falls below this (GB), or this share of all
MEMORY_FLOOR_GB, MEMORY_FLOOR_SHARE = 0.75, 0.05
# ... or when, at its pace so far, it would take more than this many times its estimate
TIME_OVERRUN = 3.0
# A SPEHS run is compared with its estimate only when it has this many times the estimate's
# person-years so far (chance alone moves a run by a few per cent)
GROWTH_TOLERANCE = 1.05

# ---------------------------------------------------------------- the measurements
# The app after a SPEHS run holds the run, its HDSS record, the SPEHR tables of both databases
# and their analyses. Peak memory of the whole process, measured (person-years in millions,
# GB): 0.30, 0.91 (60 years, 1 copy); 3.86, 9.23 (200 years, 1 copy). The run alone: 0.21 and
# 1.09 GB; 200 years with 8 copies (34.1 million person-years) took 8.3 GB and 551 s for the
# run alone, so its analyses would need about 80 GB.
CHAIN_GB_BASE, CHAIN_GB_PER_MPY = 0.3, 2.4
RUN_GB_PER_MPY = 0.25          # of which the run itself (1.09 GB at 3.86 million)
# Time (s) of the run and the computing after it: 1.6 s at 0.30 million person-years, 32 s at
# 3.86 million (run 14.6, HDSS 0.6, SPEHR 2.6, analyses 14.6), and 551 s for the run alone at
# 34.1 million: it grows faster than the person-years (about their power 1.67).
CHAIN_S_AT_REF, CHAIN_REF_MPY, CHAIN_S_POWER = 32.0, 3.86, 1.67
# With no HIV at the start, the run's residents grow by about 2% a year for its first 50
# years and 1.45% after: 2,524 at the start, 6,766 at 50 years, 13,918 at 100 and 59,118 at
# 200 (1 copy; 3.86 million person-years). With the tab's default of 10% HIV at the start
# they grow more slowly (54,156 at 200 years; 3.44 million). The estimate before a run takes
# the faster growth; the failsafe watches the run's own, and stops a run that grows faster.
START_RESIDENTS, GROWTH_EARLY, GROWTH_LATE, GROWTH_SWITCH = 2524, 0.020, 0.0145, 50
# Downloads of both databases at 0.30 million person-years: DuckDB 38 MB in 3.9 s, JSON 36 MB
# in 16.8 s; the network (GraphML, zipped) 1.2 MB (observed) and 3.6 MB (truth) in under 1 s.
# Disk: the file, twice (it is written once by the app and once where it is saved).
# Downloads past the usual limit, measured through the app (test server) after a 130-year run
# of 1.03 million person-years, both databases, with the run's SPEHR tables held
# (runs/2026-12-10_11-52-53_measure-downloads-130y-all,
# docs/design/scripts/resources/measure_downloads.py): DuckDB 155 MB, +2.2 GB of memory, 16 s;
# JSON 143 MB, +4.2 GB, 89 s (with the analyses, which JSON carries and DuckDB computes in
# SQL); CSV 166 MB, +1.1 GB once the analyses were held, 99 s; the network 4 MB (observed) and
# 14 MB (truth), +0.3 GB at most, 2 and 4 s. Per million person-years, both databases (one
# database: half):
DB_MORE_BASE, DB_MORE_DUCKDB, DB_MORE_OTHER = 0.25, 2.2, 4.1
DB_S_DUCKDB, DB_S_OTHER = 16.0, 100.0
DB_DISK_GB_PER_MPY = 0.17
NET_GB_BASE, NET_GB_PER_MPY, NET_DISK_GB_PER_MPY, NET_S_PER_MPY = 0.2, 0.3, 0.02, 6.0


@dataclass
class Need:
    """What an operation is estimated to take: memory and disk in GB, time in seconds.
    `more`: the memory is on top of what the program holds now (a download), not all it will
    hold (a run)."""
    what: str
    memory_gb: float
    disk_gb: float = 0.0
    seconds: float = 0.0
    more: bool = False


def spehs_person_years(years, scale):
    """Resident person-years a SPEHS run is expected to record, at the faster growth."""
    py, prev = 0.0, float(START_RESIDENTS * scale)
    for y in range(1, int(years) + 1):
        rate = GROWTH_EARLY if y <= GROWTH_SWITCH else GROWTH_LATE
        now = prev * (1.0 + rate)
        py += (prev + now) / 2.0
        prev = now
    return py


def chain_gb(person_years):
    """Memory (GB) the app needs to hold a SPEHS run of `person_years` and its results."""
    return CHAIN_GB_BASE + CHAIN_GB_PER_MPY * float(person_years) / 1e6


def chain_seconds(person_years):
    """Time (s) of the run and the computing after it, on a fast computer."""
    return CHAIN_S_AT_REF * (max(float(person_years), 1.0) / 1e6 / CHAIN_REF_MPY) ** CHAIN_S_POWER


def spehs_run_need(years, scale):
    py = spehs_person_years(years, scale)
    return Need(f"a SPEHS run of {int(years)} years with {int(scale)} "
                f"cop{'y' if int(scale) == 1 else 'ies'} of the starting population",
                chain_gb(py), 0.0, chain_seconds(py))


def database_need(person_years, both=True, fmt="duckdb", built=True):
    """A SPEHR database download: the memory it needs on top of what the program holds.
    `built`: the SPEHR tables and their analyses are held already (SPEHS › One run); else they
    are built for it (the Export of a forecast run), and base.database_gb, the whole
    program's peak, measured, is taken."""
    k = 1.0 if both else 0.5
    mpy = float(person_years) / 1e6
    duck = fmt == "duckdb"
    more = DB_MORE_BASE + k * (DB_MORE_DUCKDB if duck else DB_MORE_OTHER) * mpy if built \
        else database_gb(person_years)
    return Need("the SPEHR database download", more, 2 * k * DB_DISK_GB_PER_MPY * mpy,
                k * (DB_S_DUCKDB if duck else DB_S_OTHER) * mpy, more=True)


def network_need(person_years):
    mpy = float(person_years) / 1e6
    return Need("the network download", NET_GB_BASE + NET_GB_PER_MPY * mpy,
                2 * NET_DISK_GB_PER_MPY * mpy, NET_S_PER_MPY * mpy, more=True)


# ---------------------------------------------------------------- this computer

def _run(cmd):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def total_memory_gb():
    """The computer's memory (GB); None where it cannot be read."""
    if IN_BROWSER:
        return None
    if sys.platform == "darwin":
        out = _run(["/usr/sbin/sysctl", "-n", "hw.memsize"]).strip()
        return int(out) / GIB if out.isdigit() else None
    if sys.platform.startswith("win"):
        st = _win_memory()
        return st.ullTotalPhys / GIB if st else None
    try:
        return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / GIB
    except (ValueError, OSError, AttributeError):
        return None


def _win_memory():
    import ctypes

    class MEMORYSTATUSEX(ctypes.Structure):
        _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("sullAvailExtendedVirtual", ctypes.c_ulonglong)]
    st = MEMORYSTATUSEX()
    st.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
    try:
        return st if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st)) else None
    except (AttributeError, OSError):
        return None


def available_memory_gb():
    """Memory free for programs now (GB), as the system counts it; None where it cannot be
    read. macOS: all memory less what programs, the system (wired) and the compressor hold
    (as Activity Monitor's "Memory Used"), so the file cache counts as free; Linux:
    MemAvailable; Windows: the available physical memory."""
    if IN_BROWSER:
        return None
    if sys.platform == "darwin":
        out, total = _run(["/usr/bin/vm_stat"]), total_memory_gb()
        size = re.search(r"page size of (\d+) bytes", out)
        pages = {m.group(1).strip().lower(): int(m.group(2))
                 for m in re.finditer(r"^([^:\n]+):\s+(\d+)\.", out, re.M)}
        if not size or total is None or not pages:
            return None
        used = (pages.get("anonymous pages", 0) - pages.get("pages purgeable", 0)
                + pages.get("pages wired down", 0)
                + pages.get("pages occupied by compressor", 0))
        return max(total - used * int(size.group(1)) / GIB, 0.0)
    if sys.platform.startswith("win"):
        st = _win_memory()
        return st.ullAvailPhys / GIB if st else None
    try:
        text = Path("/proc/meminfo").read_text()
        m = re.search(r"^MemAvailable:\s+(\d+) kB", text, re.M)
        return int(m.group(1)) * 1024 / GIB if m else None
    except OSError:
        return None


def free_disk_gb():
    """Free disk (GB) where a download is written and most likely saved: the smaller of the
    temporary folder's and the home folder's."""
    free = []
    for p in (tempfile.gettempdir(), str(Path.home())):
        try:
            free.append(shutil.disk_usage(p).free / 1e9)
        except OSError:
            pass
    return min(free) if free else None


def describe_time(seconds):
    if seconds < 90:
        return "under two minutes"
    if seconds < 3600:
        return f"about {max(2, round(seconds / 60))} minutes"
    return f"about {seconds / 3600:.1f} hours"


def refusal(need):
    """None if `need` may go ahead (after the warnings); else the reason it may not."""
    if LIMITED:
        where = "the browser version" if IN_BROWSER else "this deployment"
        return (f"{need.what[0].upper()}{need.what[1:]} is larger than {where} allows, and "
                f"{where} cannot go past its limits. The desktop program can, on a computer "
                f"with enough memory.")
    avail = available_memory_gb()
    if avail is not None and need.memory_gb > MEMORY_SHARE * avail:
        return (f"{need.what[0].upper()}{need.what[1:]} would need about "
                f"{need.memory_gb:.1f} GB of memory, and this computer has about {avail:.1f} GB "
                f"free now. It cannot be done here. Close other programs and try again, or "
                f"make it smaller.")
    disk = free_disk_gb()
    if need.disk_gb > 0 and disk is not None and need.disk_gb > 0.9 * disk:
        return (f"{need.what[0].upper()}{need.what[1:]} would need about {need.disk_gb:.1f} GB "
                f"of disk, and this computer has about {disk:.1f} GB free. It cannot be done "
                f"here.")
    return None


def facts(need):
    """The estimate and this computer's resources, as lines for the warnings."""
    avail, total, disk = available_memory_gb(), total_memory_gb(), free_disk_gb()
    lines = [f"Memory: about {need.memory_gb:.1f} GB"
             + (" more than the program holds now" if need.more else "")
             + (f" (this computer: {avail:.1f} GB free of {total:.0f} GB)"
                if avail is not None and total else "")]
    if need.disk_gb > 0:
        lines.append(f"Disk: about {need.disk_gb:.1f} GB"
                     + (f" ({disk:.0f} GB free)" if disk is not None else ""))
    lines.append(f"Time: {describe_time(need.seconds)} on a fast computer; slower ones take "
                 "longer")
    return lines


# ---------------------------------------------------------------- the two warnings

def confirm(key, need, also=None):
    """Show the first of two warnings about `need`. Each can be cancelled; the operation runs
    only after both are accepted. `key` names this gate's buttons (`<key>_ok1`, `<key>_ok2`);
    `confirm_server(input, key, ...)`, called once in the server, connects them. `also`: one
    more sentence for the first warning."""
    from shiny import ui
    ui.modal_show(ui.modal(
        ui.p(ui.strong(f"This is larger than the program usually allows: {need.what}.")),
        ui.tags.ul(*[ui.tags.li(x) for x in facts(need)]),
        ui.p(also or "", class_="mb-2") if also else None,
        ui.p("It may use most of this computer's memory and make it slow while it runs. "
             "The program stops it if memory runs low or it runs far over its time, but "
             "cannot promise that the computer will not become unresponsive."),
        title="Warning 1 of 2: a large operation",
        footer=ui.TagList(ui.modal_button("Cancel"),
                          ui.input_action_button(f"{key}_ok1", "I understand: continue",
                                                 class_="btn-warning")),
        easy_close=False))


def confirm_server(input, key, get_need, on_go):
    """Connect the gate `key`'s buttons: the first warning's button shows the second; the
    second's checks the computer again and calls `on_go()`. `get_need()` gives the `Need`
    as it is now."""
    from shiny import reactive, ui
    from common import guarded

    @reactive.effect
    @reactive.event(input[f"{key}_ok1"])
    @guarded
    def _second():
        ui.modal_remove()
        need = get_need()
        ui.modal_show(ui.modal(
            ui.p(ui.strong("Last warning. "),
                 f"Before it starts, save anything open in other programs. While it runs, "
                 f"this program will not respond; {describe_time(need.seconds)} on a fast "
                 "computer, longer on a slow one. If the computer runs short of memory, the "
                 "operation is stopped and nothing is lost but the time."),
            title="Warning 2 of 2: start it?",
            footer=ui.TagList(ui.modal_button("Cancel"),
                              ui.input_action_button(f"{key}_ok2", "Start it",
                                                     class_="btn-danger")),
            easy_close=False))

    @reactive.effect
    @reactive.event(input[f"{key}_ok2"])
    @guarded
    def _go():
        ui.modal_remove()
        why = refusal(get_need())      # the computer may have changed since the first
        if why:
            refused(why)
            return
        on_go()


def refused(why, title="Not possible on this computer"):
    """Say why an operation is refused (a dialog)."""
    from shiny import ui
    ui.modal_show(ui.modal(ui.p(why), title=title, easy_close=True,
                           footer=ui.modal_button("Close")))


# ---------------------------------------------------------------- the failsafe

class Failsafe:
    """Checked as an operation goes (`check(done)`, `done` its share finished, 0 to 1): the
    reason to stop it, or None. It stops when the memory free falls below the floor, or when
    at its pace so far it would take more than TIME_OVERRUN times its estimate (after the
    first 10% and 30 s, so that a slow start is not taken for the whole)."""

    def __init__(self, need=None):
        self.need, self.started = need, time.time()
        total = total_memory_gb()
        self.floor = max(MEMORY_FLOOR_GB, MEMORY_FLOOR_SHARE * (total or 0.0))
        # the memory free when it started: what the operation as a whole may use
        self.avail0 = available_memory_gb()

    def check(self, done):
        avail = available_memory_gb()
        if avail is not None and avail < self.floor:
            return (f"the computer was running out of memory ({avail:.1f} GB free), so the "
                    "program stopped it before the computer could stall")
        took = time.time() - self.started
        if self.need is not None and self.need.seconds > 0 and done >= 0.1 and took > 30:
            expect = took / done
            limit = TIME_OVERRUN * max(self.need.seconds, 60.0)
            if expect > limit:
                return (f"at its pace it would have taken {describe_time(expect)}, more than "
                        f"{TIME_OVERRUN:g} times the estimate ({describe_time(self.need.seconds)})"
                        ", so this computer is slower than expected")
        return None


def run_failsafe(years, scale, bar=None):
    """The engine's `on_year` callback for a SPEHS run: moves the progress bar and checks a
    `Failsafe`. Besides the memory floor and the time, it compares the run with the estimate
    made before it: from year 10, the estimate scaled by the run's person-years so far over
    the estimate's, and stops a run that grows enough faster than expected (by more than
    GROWTH_TOLERANCE) for its results to need more memory than was free when it started.
    Returns (callback, state); state["why"] holds the reason if it stopped."""
    need = spehs_run_need(years, scale)
    total = spehs_person_years(years, scale)
    fs, state = Failsafe(need), {"why": None, "py": 0.0, "last": None}
    total_years = int(years)

    def on_year(year, residents, lives):
        prev = state["last"]
        state["py"] += residents if prev is None else (prev + residents) / 2.0
        state["last"] = residents
        if bar is not None:
            bar.set(value=year / total_years,
                    detail=f"Year {year} of {total_years}: {residents:,} residents")
        expected = spehs_person_years(year, scale)
        why = fs.check(min(expected / total, 1.0) if total else 1.0)
        if why is None and 10 <= year < total_years and expected > 0:
            ratio = state["py"] / expected
            projected = chain_gb(total * ratio)
            if ratio > GROWTH_TOLERANCE and fs.avail0 is not None and \
                    projected > MEMORY_SHARE * fs.avail0:
                why = (f"it is growing faster than expected ({ratio:.2f} times the expected "
                       f"person-years so far), so the run and its results would need about "
                       f"{projected:.1f} GB of memory, and this computer had about "
                       f"{fs.avail0:.1f} GB free when it started")
        if why:
            state["why"] = why
            return True
        return False

    return on_year, state


def results_refusal(person_years):
    """After a run: None if the computer appears able to compute its results (the HDSS, the
    SPEHR tables and their analyses); else why not. The run is held already, so the memory
    still needed is that of its results, from the run's own person-years."""
    avail = available_memory_gb()
    more = (CHAIN_GB_PER_MPY - RUN_GB_PER_MPY) * float(person_years) / 1e6
    if avail is None or more <= MEMORY_SHARE * avail:
        return None
    return (f"the run finished with {person_years:,.0f} person-years, and computing its results "
            f"would need about {more:.1f} GB more memory; this computer has about {avail:.1f} GB "
            "free")


class Stop(Exception):  # noqa: N818  (a request, not an error)
    """Raised between the steps of a gated operation when its failsafe says to stop."""


def checker(failsafe, steps):
    """A function to call before each of `steps` steps of an operation: raises `Stop` when
    `failsafe` says to stop."""
    done = {"n": 0}

    def check():
        why = failsafe.check(done["n"] / max(steps, 1))
        done["n"] += 1
        if why:
            raise Stop(why)
    return check


# ---------------------------------------------------------------- gated downloads

def gated_download(input, key, label, get_need, build, filename, source):
    """A download past its usual limit (Sam, 2026-12-10). A button asks for it (`<key>_ask`);
    then the refusal, or the two warnings; then the file is built under a progress window,
    with the failsafe checked between its steps, into a temporary file served by its own
    download button (`<key>_file`).

    `label`: what is prepared ("the SPEHR database"); `build(check)`: the file's bytes, calling
    `check()` between steps (it raises `Stop`); `filename()`: its name; `source()`: a small
    token for what it is made from (the run's number, not the run), so that a file made from
    an earlier run is not offered. The temporary file is removed when it is replaced and when
    the session ends. Returns
    `ask_ui()`, the button (or the prepared file's) to show below the usual limit's note:
    None in a limited deployment, where nothing past the limits runs.

    The failsafe runs between steps (one per database), so a single step that runs out of
    memory is not stopped; the check before the warnings is the main guard."""
    from shiny import reactive, render, ui
    from shiny.session import get_current_session
    from common import guarded
    made = reactive.value(None)
    paths = []

    def _remove(path):
        try:
            os.remove(path)
        except OSError:
            pass
        if path in paths:
            paths.remove(path)

    session = get_current_session()
    if session is not None:
        session.on_ended(lambda: [_remove(x) for x in list(paths)])

    @reactive.effect
    @reactive.event(input[f"{key}_ask"])
    @guarded
    def _ask():
        need = get_need()
        why = refusal(need)
        if why:
            refused(why)
            return
        confirm(key, need)

    def failed(why):
        refused(f"Preparing {label} failed: {why}. Nothing was saved.",
                title="The download was not prepared")

    def prepare():
        need, path = get_need(), None
        try:
            with busy(f"Preparing {label}",
                      f"{describe_time(need.seconds)} on a fast computer"):
                data = build(checker(Failsafe(need), 4))
                if isinstance(data, str):    # a single JSON file is text
                    data = data.encode()
        except Stop as e:
            refused(f"Preparing {label} was stopped: {e}.", title="The download was stopped")
            return
        except MemoryError:
            failed("this computer ran out of memory")
            return
        except OSError as e:         # DuckDB writes its database to a temporary file
            failed(f"a temporary file could not be written ({e.strerror or e})")
            return
        try:
            fd, path = tempfile.mkstemp(prefix="popsims_", suffix="_" + filename())
            paths.append(path)
            with os.fdopen(fd, "wb") as f:
                f.write(data)
        except OSError as e:         # a full disk ended the session (audit of 1.3.0)
            if path:
                _remove(path)
            failed(f"a temporary file could not be written ({e.strerror or e})")
            return
        old = made.get()
        if old:
            _remove(old["path"])
        made.set({"path": path, "name": filename(), "size": len(data), "source": source()})

    confirm_server(input, key, get_need, prepare)

    def _file():
        return made.get()["path"]
    _file.__name__ = f"{key}_file"
    render.download_button(filename=lambda: made.get()["name"])(_file)

    def ask_ui():
        if LIMITED:
            return None
        m = made.get()
        if m and m["source"] == source() and os.path.exists(m["path"]):
            return ui.div(ui.download_button(f"{key}_file",
                                             f"Save {m['name']} ({m['size'] / 1e6:,.0f} MB)",
                                             class_="btn-warning"),
                          class_="mt-2")
        need = get_need()
        return ui.div(
            ui.input_action_button(
                f"{key}_ask", f"Download anyway… (about {need.memory_gb:.1f} GB of memory)",
                class_="btn-sm btn-outline-danger"),
            ui.help_text(" Past the usual limit: two warnings first, and only if this "
                         "computer appears able to do it."),
            class_="mt-2")
    return ask_ui


# ---------------------------------------------------------------- progress windows
# A progress window is shown from these sizes, where the computing takes about a second or
# more on a fast computer (measured 2026-12-10 on the M1 Max, through the app's test server).
# SPEHS: the HDSS, the SPEHR tables and their analyses after a run (32 s in all at 3.86
# million person-years, 1.6 s at 0.30 million).
BUSY_PY = 1.0e6
# The forecast: starting people x years x runs (0.4 s at 100,000 people, 100 years, 10 runs).
BUSY_FORECAST_PY = 2.0e8
# The Observation page's HDSS of one forecast run (1.8 s at 10 million person-years).
BUSY_OBSERVE_PY = 5.0e6
# The Export's SPEHR databases of one forecast run, built with their analyses.
BUSY_SPEHR_PY = 0.5e6


@contextmanager
def busy(message, detail=None, show=True):
    """A progress window while results are computed (Sam, 2026-12-10), like the one of a
    SPEHS run; nothing outside a session (tests, tools) or when `show` is false."""
    p = None
    if show and "shiny" in sys.modules:       # a program that uses the API has no page
        try:
            from shiny import ui
            p = ui.Progress()
        except Exception:      # no session: nothing to show it in
            p = None
    if p is None:
        yield None
        return
    with p:
        p.set(message=message, detail=detail)
        yield p
