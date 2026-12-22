"""The year-by-year table (app/popsims/yearly.py): its yearly sums add up to the whole record's totals
(the SPEHR analyses with one period), its stocks are the run's yearly snapshots, and the CSV
reads back."""

import csv
import io

import numpy as np
import pytest

from popsims import spehs_hdss as RH
from popsims import spehs_rust as SR
from popsims import spehs_spehr as RS
from popsims import yearly


@pytest.fixture(scope="module")
def run():
    pop = SR.simulate(model="v0.3", years=6, seed=2, seed_prevalence=0.2)
    rec = RS.record(pop)
    ob = RH.observe(pop, seed=11, rec=rec)
    dbs = {"truth": RS.build_truth(pop, "2025-01-01", rec=rec)[0],
           "observed": RS.build_observed(pop, ob, "2025-01-01", rec=rec)[0]}
    return pop, {k: RS.analyse(T, 1, "standard") for k, T in dbs.items()}, \
        {k: RS.analyse(T, 0, "standard") for k, T in dbs.items()}


def _total(A, table, column, women=False, **eq):
    t = A[table]
    k = np.ones(len(t[column]), bool)
    if women:
        k &= np.asarray(t["Sex"], dtype=object) == "Female"
    for c, v in eq.items():
        k &= np.asarray(t[c], dtype=object) == v
    return float(np.asarray(t[column], float)[k].sum())


def test_history_adds_up(run):
    pop, A1, A0 = run
    h = yearly.history(pop, A1["truth"])
    T = A0["truth"]
    assert h["year"] == [str(y) for y in range(2025, 2031)] + ["End"]
    assert np.nansum(h["births"]) == _total(T, "A_Time_Sex_Age_Rates", "Births_Observed", True)
    assert np.nansum(h["deaths"]) == _total(T, "A_Time_Sex_Age_Rates", "Deaths_Observed")
    assert np.nansum(h["py"]) == pytest.approx(
        _total(T, "A_Time_Sex_Age_Rates", "Person_Years_Observed"), rel=1e-12)
    er = "A_Time_Sex_Age_Event_Rates"
    assert np.nansum(h["marriages"]) == _total(T, er, "Events", True, Event_Kind="Marriage")
    assert np.nansum(h["in"]) == _total(T, er, "Events", Event_Kind="In-migration")
    inc = "A_HIV_Incidence"
    assert np.nansum(h["infections"]) == _total(T, inc, "New_Infections") > 0
    assert np.nansum(h["mtct"]) == _total(T, inc, "New_Infections", Source="mother-to-child")
    # the stocks are the snapshots at the start of each year, then at the end
    S = pop.series
    assert h["people"].tolist() == [s["residents"] for s in S]
    assert h["hiv"][0] == pytest.approx(100 * S[0]["hiv_15_49"] / S[0]["adults_15_49"])
    assert np.isnan(h["births"][-1]) and not np.isnan(h["people"][-1])
    with np.errstate(invalid="ignore"):
        assert np.allclose(h["cbr"][:-1], 1000 * h["births"][:-1] / h["py"][:-1])


def test_totals(run):
    """The SPEHS tab's counts over the record (status line, Overview, guide) are the year
    table's sums, and its infections are the HIV sub-tab's infections by source."""
    pop, A1, A0 = run
    h, tot = yearly.history(pop, A1["truth"]), yearly.totals(A1["truth"])
    for k in ("births", "deaths", "aids", "marriages", "separations", "affairs", "infections",
              "in", "out"):
        assert tot[k] == round(float(np.nansum(h[k]))), k
    assert tot["infections"] == _total(A1["truth"], "A_Time_Sex_Age_Infection_Sources",
                                       "Infections")
    assert tot["births"] > 0 and tot["infections"] > 0 and tot["losses"] > 0


def test_recorded_adds_up(run):
    _, A1, A0 = run
    r = yearly.recorded(A1["observed"])
    O = A0["observed"]
    assert r["year"] == [str(y) for y in range(2025, 2031)]
    assert np.sum(r["births"]) == _total(O, "A_Time_Sex_Age_Rates", "Births_Observed", True)
    assert np.sum(r["tested"]) == _total(O, "A_HIV_Prevalence", "Tested") > 0
    assert np.sum(r["aids"]) == _total(O, "A_Time_Sex_Age_Event_Rates", "Events",
                                       Event_Kind="Death (VA): AIDS")


def test_rows_and_csv(run):
    pop, A1, _ = run
    for table, cols in ((yearly.history(pop, A1["truth"]), yearly.HISTORY),
                        (yearly.recorded(A1["observed"]), yearly.RECORDED)):
        head, body = yearly.rows(table, cols)
        assert len(head) == len(cols) and all(len(r) == len(cols) for r in body)
        back = list(csv.reader(io.StringIO(yearly.csv(table, cols))))
        # the CSV's headings are the on-screen ones in plain ASCII (no en dash, no per-mille)
        assert back[0] == [yearly.plain_heading(h) for h in head]
        assert all(h.isascii() for h in back[0]) and len(back) == len(table["year"]) + 1
        k = [c for c, _, _ in cols].index("births")
        assert [int(x) for x in (r[k] for r in back[1:]) if x] == \
            [int(v) for v in table["births"] if np.isfinite(v)]
    assert body[0][0] == "2025"
