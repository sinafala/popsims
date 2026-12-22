"""The `popsims` command: start the app's server and show it.

By default the app opens in a native window (window.py): at once, on a splash page, which the
app replaces when it has been imported and is being served; the program ends when the window is
closed. When no window can be made, or with `--browser`, the page opens in the default browser
and the program ends when the page has been closed for `--grace` seconds (or on Ctrl-C).
`--no-window` serves without opening anything, until stopped. `--self-test` and `--smoke-test`
check the program as installed (their report goes to stdout, or with `--report FILE` to a JSON
file, which also works for a windowed program with no console); `--licenses` prints the
licences.

Every run writes its log to `<data folder>/logs/popsims.log` (replaced at each start), so that a
program started from the Finder or the Start menu leaves a record of any error."""

import argparse
import html
import json
import logging
import os
import re
import sys
import threading
import time
import webbrowser
from pathlib import Path

from . import __version__, paths

START = time.perf_counter()
log = logging.getLogger("popsims")


def _parser():
    p = argparse.ArgumentParser(prog="popsims", description="popsims (Population Simulators): "
                                "population simulations for teaching.")
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--browser", action="store_true",
                      help="open the app in the default browser, not a window")
    mode.add_argument("--no-window", action="store_true",
                      help="serve the app and print its address only")
    mode.add_argument("--self-test", action="store_true",
                      help="check the program in-process (the page, the engine) and report")
    mode.add_argument("--smoke-test", action="store_true",
                      help="open the window, show every page, report what it shows and close")
    mode.add_argument("--licenses", action="store_true",
                      help="print the licences of the program and of its packages")
    p.add_argument("--port", type=int, default=0, help="port on 127.0.0.1 (default: a free one)")
    p.add_argument("--data-dir", type=Path, default=None,
                   help="the folder for the log (default: the user's data folder)")
    p.add_argument("--report", type=Path, default=None,
                   help="with --self-test or --smoke-test: write the report here (JSON)")
    p.add_argument("--timeout", type=float, default=600.0,
                   help="with --smoke-test: seconds before it gives up")
    p.add_argument("--grace", type=float, default=30.0,
                   help="in the browser: seconds after the page is closed before the program ends")
    p.add_argument("--version", action="version", version=f"popsims {__version__}")
    return p


def _logging(data_dir):
    folder = data_dir / "logs"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "popsims.log"
    handlers = [logging.FileHandler(path, mode="w", encoding="utf-8")]
    if sys.stderr is not None:
        handlers.append(logging.StreamHandler(sys.stderr))
    logging.basicConfig(level=logging.WARNING, handlers=handlers, force=True,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    log.setLevel(logging.INFO)
    # a windowed program on Windows has no stdout or stderr: prints and tracebacks go to a file
    if sys.stdout is None or sys.stderr is None:
        stream = open(folder / "popsims.out", "w", encoding="utf-8", buffering=1)  # noqa: SIM115
        sys.stdout = sys.stdout or stream
        sys.stderr = sys.stderr or stream
    return path


def _write(report, path):
    text = json.dumps(report, indent=1, default=str)
    if path is not None:
        Path(path).write_text(text, encoding="utf-8", newline="\n")
    print(text)


def _licences():
    from . import notices
    print(notices.text())
    return 0


def _app():
    """The Shiny app (app/app.py), imported after paths.prepare()."""
    t = time.perf_counter()
    import app as popsims_app
    log.info("the app was imported in %.2f s", time.perf_counter() - t)
    return popsims_app.app


def _start(args):
    """Import the app and serve it; returns the server once its page answers."""
    from .server import AppServer

    server = AppServer(_app(), port=args.port).start()
    waited = server.wait_ready()
    log.info("serving %s (%.2f s after the start; the page answered after %.2f s)", server.url,
             time.perf_counter() - START, waited)
    return server


def _stop(server):
    server.stop()
    log.info("the server has stopped")


def _serve(args):
    if not (args.no_window or args.browser):
        return _window(args)
    server = _start(args)
    try:
        if args.no_window:
            print(f"popsims at {server.url} (Ctrl-C to stop)", flush=True)
            server.thread.join()
            return 0
        return _browser(server, args.grace)
    finally:
        _stop(server)


def _window(args):
    """The app in a native window. The window opens at once, on a splash page; the app is
    imported and served behind it (in pywebview's start thread), and its page then replaces
    the splash. With `--smoke-test` the window's pages are then shown and reported."""
    from . import window

    closed = threading.Event()
    state = {"server": None, "thread": None, "error": None}
    report = {"version": __version__}

    def load(w):
        state["thread"] = threading.current_thread()
        try:
            w.events.shown.wait(30)
            log.info("the window opened %.2f s after the start", time.perf_counter() - START)
            server = state["server"] = _start(args)
            if closed.is_set():
                return
            report["url"], report["served_s"] = server.url, round(time.perf_counter() - START, 2)
            w.load_url(server.url)
            if args.smoke_test:
                window.smoke(w, timeout=args.timeout, report=report)
        except Exception as exc:
            if closed.is_set():         # closed while it was starting: nothing to show
                return
            log.exception("the app could not be started (log: %s)", args.log_path)
            state["error"] = report["error"] = repr(exc)
            if args.smoke_test:
                w.destroy()
            else:
                window.failed(w, exc, args.log_path, __version__)

    try:
        try:
            window.run(window.splash(__version__), load, on_closed=closed.set)
        except Exception:
            if args.smoke_test or state["thread"] is not None:
                raise
            # no GUI here: logged, and the browser is used instead
            log.exception("no window could be made; opening the default browser instead")
            state["server"] = _start(args)
            return _browser(state["server"], args.grace)
        closed.set()
        if state["thread"] is not None:
            state["thread"].join()
        if args.smoke_test:
            report["passed"] = window.smoke_passed(report)
            _write(report, args.report)
            return 0 if report["passed"] else 1
        return 1 if state["error"] else 0
    finally:
        if state["server"] is not None:
            _stop(state["server"])


def _browser(server, grace):
    if not webbrowser.open(server.url):
        log.error("no browser could be opened: open %s yourself", server.url)
    print(f"popsims at {server.url}; it stops {grace:.0f} s after its page is closed "
          "(or Ctrl-C).", flush=True)
    while server.thread.is_alive():
        closed = server.guard.closed_for()
        if closed is not None and closed > grace:
            log.info("the page has been closed for %.0f s: stopping", closed)
            break
        time.sleep(1.0)
    return 0


def _self_test():
    """The program's parts, in-process: the app imports and its page is served; the Rust
    engine runs a short SPEHS simulation; the SPEHR databases build and their analyses run; a
    short forecast is run, its events are given exact dates and an HDSS observes it (so that an
    engine that does not match the app's Python fails here, not on a student's screen)."""
    import urllib.request

    from . import fonts
    from .server import AppServer

    report, t = {"version": __version__, "frozen": paths.FROZEN,
                 "python": sys.version.split()[0], "platform": sys.platform}, time.perf_counter()
    try:
        app = _app()
        report["app_import_s"] = round(time.perf_counter() - t, 2)
        # the frozen program draws with matplotlib's own fonts, from its ready-made list
        report["fonts_own"] = fonts.all_own()
        server = AppServer(app, port=0).start()
        try:
            report["page_s"] = round(server.wait_ready(), 2)
            with urllib.request.urlopen(server.url, timeout=10) as r:
                page = r.read().decode("utf-8")
            # every section of the top bar and every page (the app's common.PAGES, with the
            # sections that are a page themselves: Save & load, About)
            report["page_has_tabs"] = all(f'data-value="{html.escape(x)}"' in page for x in (
                "Projection & forecast", "Fertility", "Mortality", "Migration", "Results",
                "Observation", "Export", "SPEHS", "One run", "Scenarios",
                "Mortality & migration inputs", "Guide", "Start here", "Observation & HDSS",
                "SPEHR & downloads", "Data dictionaries", "Save & load", "About"))
            report["page_has_guides"] = len(set(re.findall(r'id="g_(\w+)_start"', page))) == 8
            # the 3D views: the frozen program serves its own Plotly (no internet needed)
            report["plotly_local"] = False
            if 'src="www/plotly-' in page:
                name = re.search(r'src="(www/plotly-[\w.]+\.js)"', page).group(1)
                with urllib.request.urlopen(server.url.rstrip("/") + "/" + name, timeout=10) as r:
                    report["plotly_local"] = r.status == 200 and len(r.read()) > 1_000_000
            # the paper the Guide links to, served by the program itself
            report["paper"] = False
            if 'href="www/popsims-simulators.pdf"' in page:
                with urllib.request.urlopen(server.url + "www/popsims-simulators.pdf",
                                            timeout=10) as r:
                    report["paper"] = r.status == 200 and r.read(5) == b"%PDF-"
        finally:
            server.stop()
        from popsims import spehs_rust
        from popsims import spehs_spehr
        pop = spehs_rust.simulate(model="v0.3", years=2, seed=1)
        rec = spehs_spehr.record(pop)
        T = spehs_spehr.build_truth(pop, "2025-01-01", rec=rec)[0]
        A = spehs_spehr.analyse(T, 1, "five")
        report["spehs_people"] = int(pop.series[-1]["residents"])
        report["analyses"] = len(A)
        from popsims import observation
        from popsims.rust import demog
        mx = demog.svd_mx([0.0, 0.0, 0.0], 5)
        p = dict(n=5, ages=demog.age_groups(5), mx=mx, fx=demog.svd_fx(3.5, 0.0, 0.0, 5),
                 srb=1.05, nu=demog.migration_schedule(5.0, 23.0, 0.3, 0.8, 5), label="svd")
        res = demog.run_replicates(p, demog.initial_population(p, 500, "stable"), 4, 1, 1,
                                   keep=(0,))
        years = observation.horizon_years(res["counts"][0], 5)
        r_fieldwork = observation.fieldwork_seed(1, 0)
        times = observation.event_times(res["micro"][0])
        obs = observation.observe(times, res["micro"][0], years, r_fieldwork)
        report["forecast_people"] = len(times["birth"])
        rows = observation.observed_people_table(times, obs, res["micro"][0])[1]
        report["forecast_registered"] = len(rows)
        report["passed"] = (report["page_has_tabs"] and report["page_has_guides"]
                            and report["forecast_people"] >= 500
                            and report["forecast_registered"] > 0
                            and (report["plotly_local"] or not paths.FROZEN)
                            and (report["fonts_own"] or not paths.FROZEN)
                            and (report["paper"] or not paths.FROZEN)
                            and report["spehs_people"] > 0 and report["analyses"] > 10)
    except Exception as e:      # recorded in the report, which then fails
        log.exception("the self-test failed")
        report["error"], report["passed"] = repr(e), False
    report["seconds"] = round(time.perf_counter() - t, 2)
    return report


def main(argv=None):
    args = _parser().parse_args(argv)
    data_dir = paths.prepare(args.data_dir)
    log_path = args.log_path = _logging(data_dir)
    log.info("popsims %s, Python %s on %s; app %s; log %s", __version__,
             sys.version.split()[0], sys.platform, paths.app_dir(), log_path)
    try:
        if args.licenses:
            return _licences()
        if args.self_test:
            report = _self_test()
            _write(report, args.report)
            return 0 if report["passed"] else 1
        return _serve(args)
    except KeyboardInterrupt:
        return 130
    except Exception:
        log.exception("popsims stopped on an error (log: %s)", log_path)
        raise


if __name__ == "__main__":
    os.environ.setdefault("PYTHONUNBUFFERED", "1")
    raise SystemExit(main())
