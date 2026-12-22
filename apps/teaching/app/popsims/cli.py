"""popsims from a terminal: `popsims forecast --set tfr=4.2 --seed "my phrase" --out results/`.

One command for each kind of run, each over api.py; `popsims names forecast` lists the inputs.
`python -m popsims` is the same program."""

import argparse
import json
import sys

from popsims import api, projection_files, settings_file, spehs_run, vocabulary
from popsims.provenance import VERSION

FORECAST_FORMS = tuple(projection_files.FORMATS)
DATABASE_FORMS = spehs_run.DB_FORMATS


def _pairs(kind, texts, levers=False):
    """{name: value} from "name=value" texts, each value read as its input holds it."""
    out, start = {}, api.Settings()
    for text in texts or ():
        name, eq, value = text.partition("=")
        name = name.strip()
        if not eq:
            raise api.SettingsError(f"{text!r}: write name=value")
        if levers:
            i = f"sc_a_{name}"
            if name not in vocabulary.LEVERS:
                raise api.SettingsError(f"there is no lever {name!r}: use "
                                        + ", ".join(vocabulary.LEVERS))
        else:
            i = start._id(kind, name)
        out[name] = _value(i, value.strip())
    return out


def _value(i, text):
    inp = api._page().inputs[i]
    if i in api._KNOTS:                     # year:value,year:value
        return [tuple(k.split(":")) for k in text.split(",") if k.strip()]
    if inp.kind in ("file", "text"):
        return text
    try:
        return settings_file._value(inp.kind, text)
    except settings_file._Empty:
        raise api.SettingsError(f"{i}: there is no value") from None


def _settings(args, kind):
    s = api.Settings.load(args.settings) if args.settings else api.Settings()
    for note in s.notes:
        print(f"note: {note}", file=sys.stderr)
    s.set(kind, **_pairs(kind, args.set))
    if getattr(args, "seed", None) is not None:
        s.set(kind, seed=args.seed)
    return s


def _parser():
    p = argparse.ArgumentParser(
        prog="popsims", description="Population simulators: a cohort-component projection, its "
        "stochastic forecast, and SPEHS. The same simulators as the popsims app.",
        epilog="popsims names forecast lists the inputs that --set takes.")
    p.add_argument("--version", action="version", version=f"popsims {VERSION}")
    sub = p.add_subparsers(dest="command", required=True, metavar="command")

    def run(name, about, seed=True):
        c = sub.add_parser(name, help=about, description=about)
        c.add_argument("settings", nargs="?", help="a settings file saved by the app "
                       "(.json, .xlsx, .csv); else the app's starting values")
        c.add_argument("--set", nargs="+", action="extend", metavar="name=value",
                       help="inputs that differ, by name")
        if seed:
            c.add_argument("--seed", help="a number or any text, in quotes")
        c.add_argument("--out", default=".", help="the folder or file to write (default: here)")
        return c

    c = run("project", "A cohort-component projection.", seed=False)
    c.add_argument("--table", default="summary_projection", choices=list(api.Projection.tables))
    c.add_argument("--format", choices=FORECAST_FORMS)
    c = run("forecast", "A stochastic forecast, individual by individual.")
    c.add_argument("--table", default="all", choices=["all", *api.Forecast.tables])
    c.add_argument("--run", type=int, default=1, help="the run of a one-run table or database")
    c.add_argument("--format", choices=[*FORECAST_FORMS, "duckdb"])
    c.add_argument("--database", choices=["observed", "truth", "both"],
                   help="write a run's SPEHR database, not a table")
    c.add_argument("--large", action="store_true", help="allow a database past the usual limit")
    c = run("spehs", "One run of SPEHS, with the HDSS's record of it.")
    c.add_argument("--table", default="year_by_year", choices=list(api.SpehsRun.tables))
    c.add_argument("--db", default="truth", choices=["truth", "observed", "both"],
                   help="the complete history, or the HDSS's record of it")
    c.add_argument("--database", choices=["observed", "truth", "both"],
                   help="write the SPEHR database, not a table")
    c.add_argument("--format", choices=DATABASE_FORMS)
    c.add_argument("--large", action="store_true",
                   help="allow more than 60 years, if the computer can")
    c = run("compare", "Two SPEHS scenarios, A and B, over several runs.")
    for side in ("a", "b"):
        c.add_argument(f"--{side}", nargs="+", action="extend", metavar="lever=value",
                       help=f"scenario {side.upper()}'s levers: " + ", ".join(vocabulary.LEVERS))
    c = run("settings", "Write a settings file that the app can load.", seed=False)
    c.add_argument("--kind", default="forecast", choices=list(vocabulary.KINDS),
                   help="whose names --set uses")
    c = sub.add_parser("names", help="List the inputs of a kind of run.")
    c.add_argument("kind", choices=list(vocabulary.KINDS))
    c.add_argument("--json", action="store_true", help="as JSON")
    return p


def _show_names(args):
    t = api.names(args.kind)
    if args.json:
        print(json.dumps(list(t), indent=1, ensure_ascii=False))
        return
    for r in t:
        start = "" if r["start"] in (None, "", []) else f" (starts at {r['start']})"
        print(f"{r['name']}\n    {r['meaning']}: {r['takes']}{start}")


def _run(args):
    if args.command == "names":
        return _show_names(args)
    if args.command == "settings":
        path = _settings(args, args.kind).save(args.out if args.out != "." else
                                               settings_file.filename("json"))
    elif args.command == "project":
        path = api.project(_settings(args, "forecast")).save(args.out, args.table, args.format)
    elif args.command == "forecast":
        f = api.forecast(_settings(args, "forecast"), large=args.large)
        path = f.save_database(args.out, args.database, args.format, args.run) if args.database \
            else f.save(args.out, args.table, args.format, args.run)
    elif args.command == "spehs":
        def on_year(year, residents):
            print(f"\ryear {year}: {residents:,} residents", end="", file=sys.stderr, flush=True)
        r = api.spehs(_settings(args, "spehs"), large=args.large, on_year=on_year)
        print(file=sys.stderr)
        path = r.save_database(args.out, args.database, args.format) if args.database \
            else r.save(args.out, args.table, args.db, args.format)
    else:
        def on_run(side, k, runs):
            print(f"scenario {side.upper()}, run {k} of {runs}", file=sys.stderr)
        s = _settings(args, "scenarios")
        if not args.settings:
            s = api.model_levers(s)
        path = api.compare(s, a=_pairs(None, args.a, True), b=_pairs(None, args.b, True),
                           on_run=on_run).save(args.out)
    print(path)


def main(argv=None):
    # an en dash in a label must not stop the command where the output cannot hold one (a pipe
    # on Windows, in some languages)
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    args = _parser().parse_args(argv)
    try:
        _run(args)
    except (ValueError, OSError, api.TooLarge, api.Stopped) as e:
        print(f"popsims: {e}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("popsims: stopped", file=sys.stderr)
        return 130
    return 0
