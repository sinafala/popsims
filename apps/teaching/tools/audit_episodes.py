"""The audit of the observed event history over many runs (Sam, 2026-12-05;
docs/design/observed-episodes.md, section 3; the checks: tests/episodes_audit.py).

Runs both of the app's simulators under several settings and seeds, builds each run's truth
and observed SPEHR databases, analyses them (Rust, as the app does) and checks every episode:
within each database, truth against observed, and the Projection tab's truth against its run.
Writes a report (Markdown) to --out and prints a summary; exits 1 if a consistency check fails.

    tools/run.sh audit-episodes -- ~/.venvs/ccpm-teach/bin/python \\
        apps/teaching/tools/audit_episodes.py --out {run}/audit.md
"""

import argparse
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent / "app"), str(HERE.parent / "tests"),
                str(HERE.parent / "tests" / "reference")]

import numpy as np  # noqa: E402

import episodes_audit as AU  # noqa: E402
from popsims import observation as O  # noqa: E402
from popsims import spehs_hdss  # noqa: E402
from popsims import spehs_rust  # noqa: E402
from popsims import spehs_spehr as RS  # noqa: E402
from params import svd_params  # noqa: E402
from popsims.rust import demog  # noqa: E402

# the SPEHS tab: (years, burn-in, migration rate, fieldwork)
SPEHS = {
    "default": (15, 3, 0.0, dict()),
    "migration": (15, 3, 0.02, dict()),
    "migration, sparse": (15, 3, 0.03, dict(rounds_per_year=1, round_months=6.0,
                                            found=(0.6, 0.8))),
    "migration, dense": (12, 2, 0.02, dict(rounds_per_year=4, round_months=2.0,
                                           found=(0.98, 1.0))),
}
# the Projection tab: (step, migration level, size, years, fieldwork)
TWIN = {
    "5-year, out": (5, -10.0, 1500, 40, dict(found=(0.85, 0.95))),
    "5-year, in": (5, 8.0, 1500, 40, dict(rounds_per_year=1, round_months=6.0,
                                          found=(0.6, 0.8))),
    "1-year, none": (1, 0.0, 1000, 30, dict(rounds_per_year=4, round_months=1.0,
                                             found=(0.95, 1.0))),
    "1-year, out, sparse": (1, -15.0, 1000, 30, dict(rounds_per_year=1, round_months=12.0,
                                                      found=(0.3, 0.5))),
    "5-year, high fertility": (5, 4.0, 1000, 40, dict()),
}


def twin_params(n, level, tfr=3.5):
    p = svd_params(n, tfr, 0.0, 0.0, 0.0, 0.0, 0.0, 1.05)
    p["nu"] = demog.migration_schedule(level, 23.0, 0.3, 0.8, n)
    return p


def spehs_runs(seeds, report, stats):
    G = len(demog.age_groups(5))
    for name, (years, burnin, rate, fw) in SPEHS.items():
        for seed in seeds:
            label = f"SPEHS {name} seed {seed}"
            r = np.full((2, G), rate)
            pop = spehs_rust.simulate("v0.3", years=years, burnin=burnin, seed=seed,
                                      migration=(5, r, r) if rate else None)
            rec = RS.record(pop)
            ob = spehs_hdss.observe(pop, seed=seed, rec=rec, **fw)
            T = RS.build_truth(pop, "2025-01-01", rec=rec)[0]
            Ob = RS.build_observed(pop, ob, "2025-01-01", rec=rec)[0]
            At, Ao = RS.analyse(T, 5, "five"), RS.analyse(Ob, 5, "five")
            AU.audit(At, report["SPEHS truth"], label + " truth")
            AU.audit(Ao, report["SPEHS observed"], label + " observed")
            inside, total = AU.audit_pair(At, Ao, report["SPEHS pair"], label)
            stats["SPEHS"]["episodes"] += len(At["A_Observed_Episodes"]["Person_ID"]) + len(
                Ao["A_Observed_Episodes"]["Person_ID"])
            stats["SPEHS"]["runs"] += 1
            stats["SPEHS"]["inside"] += inside
            stats["SPEHS"]["total"] += total


def twin_runs(seeds, report, stats):
    for name, (n, level, size, years, fw) in TWIN.items():
        tfr = 6.5 if "high" in name else 3.5
        p = twin_params(n, level, tfr)
        for seed in seeds:
            label = f"Projection {name} seed {seed}"
            K0 = demog.initial_population(p, size, "stable")
            res = demog.run_replicates(p, K0, years // n, 1, seed, keep=(0,))
            micro = res["micro"][0]
            H = O.horizon_years(res["counts"][0], n)
            r_o = O.fieldwork_seed(seed, 0)
            t = O.event_times(micro)
            ob = O.observe(t, micro, H, r_o, **fw)
            At = RS.analyse(O.spehr_truth(t, micro, H), 5, "five")
            Ao = RS.analyse(O.spehr_observed(t, micro, ob, H), 5, "five")
            AU.audit(At, report["Projection truth"], label + " truth")
            AU.audit(Ao, report["Projection observed"], label + " observed")
            inside, total = AU.audit_pair(At, Ao, report["Projection pair"], label,
                                          returns_possible=False)
            AU.audit_twin_run(At, micro, t, H, report["Projection run"], label)
            stats["Projection"]["episodes"] += len(At["A_Observed_Episodes"]["Person_ID"]) + len(
                Ao["A_Observed_Episodes"]["Person_ID"])
            stats["Projection"]["runs"] += 1
            stats["Projection"]["inside"] += inside
            stats["Projection"]["total"] += total


def markdown(report, stats, seeds, secs):
    out = ["---", 'title: "Audit of the observed event history (A_Observed_Episodes)"',
           'author: "Samuel J. Clark"', f"date: {time.strftime('%Y-%m-%d')}",
           'date-format: "long"', "---", "",
           "Made by `apps/teaching/tools/audit_episodes.py` (the checks: "
           "`apps/teaching/tests/episodes_audit.py`; the design: "
           "`docs/design/observed-episodes.md`, section 3).", "",
           f"- Seeds {seeds[0]}–{seeds[-1]} of each setting; {secs:.0f} s.",
           "- SPEHS: " + "; ".join(f"{k} ({v[0]} years, migration {v[2]:.0%})"
                                   for k, v in SPEHS.items()) + ".",
           "- Projection: " + "; ".join(TWIN) + ".", ""]
    for sim, s in stats.items():
        share = 100.0 * s["inside"] / max(s["total"], 1)
        out.append(f"- **{sim}:** {s['runs']} runs, {s['episodes']:,} episodes; "
                   f"{share:.3f}% of observed person-time is time in the area.")
    out.append("")
    for kind in ("consistency", "plausibility", "coverage"):
        out += [f"## {kind.capitalize()}", "",
                "| Database | Check | What | Checked | Failing | Examples |",
                "|---|---|---|---:|---:|---|"]
        for db, rep in report.items():
            for name, line in rep.lines.items():
                if line.kind != kind:
                    continue
                ex = "; ".join(line.examples) if line.bad else ""
                out.append(f"| {db} | {name} | {line.what} | {line.checked:,} | {line.bad:,} "
                           f"| {ex} |")
        out.append("")
    return "\n".join(out)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--seeds", type=int, default=5, help="seeds per setting (default 5)")
    ap.add_argument("--out", default=None, help="the report (Markdown)")
    args = ap.parse_args()
    seeds = list(range(1, args.seeds + 1))
    report = {k: AU.Report() for k in ("SPEHS truth", "SPEHS observed", "SPEHS pair",
                                       "Projection truth", "Projection observed",
                                       "Projection pair", "Projection run")}
    stats = {k: dict(runs=0, episodes=0, inside=0, total=0) for k in ("SPEHS", "Projection")}
    t0 = time.time()
    twin_runs(seeds, report, stats)
    spehs_runs(seeds, report, stats)
    text = markdown(report, stats, seeds, time.time() - t0)
    if args.out:
        Path(args.out).write_text(text)
    failed = {db: rep.failures() for db, rep in report.items() if rep.failures()}
    for db, rep in report.items():
        for name, line in rep.lines.items():
            flag = "FAIL" if line.bad and line.kind == "consistency" else (
                "note" if line.bad else "ok")
            print(f"{flag:4}  {db:20} {name:40} {line.bad:>7,} / {line.checked:>9,}")
    for sim, s in stats.items():
        print(f"{sim}: {s['runs']} runs, {s['episodes']:,} episodes, "
              f"{100.0 * s['inside'] / max(s['total'], 1):.3f}% of observed time in the area")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
