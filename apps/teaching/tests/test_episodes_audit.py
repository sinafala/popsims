"""The audit of the observed event history (tests/episodes_audit.py; Sam, 2026-12-05), on one
seed of every setting of tools/audit_episodes.py: no consistency check may fail, in either
simulator's truth or observed database, truth against observed, or the Projection tab's truth
against its run. (The full audit, five seeds and a report: tools/audit_episodes.py.)"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

import audit_episodes as AE  # noqa: E402
import episodes_audit as AU  # noqa: E402


@pytest.fixture(scope="module")
def reports():
    report = {k: AU.Report() for k in ("SPEHS truth", "SPEHS observed", "SPEHS pair",
                                       "Projection truth", "Projection observed",
                                       "Projection pair", "Projection run")}
    stats = {k: dict(runs=0, episodes=0, inside=0, total=0) for k in ("SPEHS", "Projection")}
    AE.twin_runs([1], report, stats)
    AE.spehs_runs([1], report, stats)
    return report, stats


def test_no_consistency_check_fails(reports):
    report, stats = reports
    failed = {db: {n: (x.bad, x.checked, x.examples) for n, x in rep.failures().items()}
              for db, rep in report.items() if rep.failures()}
    assert not failed, failed
    # and every check ran on something
    for db, rep in report.items():
        for name, line in rep.lines.items():
            # (the twin has no unions, and records no event while a person is away)
            if line.kind == "consistency" and not name.startswith(("partners", "coverage")):
                assert line.checked > 0, (db, name)
    assert stats["SPEHS"]["runs"] == len(AE.SPEHS) and stats["Projection"]["runs"] == len(AE.TWIN)


def test_the_projection_tab_sees_only_time_in_the_area(reports):
    report, stats = reports
    s = stats["Projection"]
    assert s["inside"] == s["total"] > 0
    assert report["Projection pair"].lines["coverage: episodes within the truth"].bad == 0
