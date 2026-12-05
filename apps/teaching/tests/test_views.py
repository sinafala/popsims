"""The SPEHS tab's summary measures by year, on hand-made analyses whose answers are known: the
total fertility rate, the mean age at childbearing and events per 1,000 women
(app/fertility_view.py); the singulate mean age at marriage, polygyny and the share married
(app/nuptiality_view.py). The views only sum the extracts' cells; these check the sums."""

import numpy as np
import pytest

import fertility_view as F
import nuptiality_view as N


def _groups(starts, width=5):
    return {"Age_Group": [f"{a}-{a + width - 1} Years" for a in starts],
            "Start_Age": np.array(starts, float),
            "Stop_Age": np.array(starts, float) + width}


def _table(rows, columns):
    """A table as the analyses return one: {column: values}."""
    return {c: np.array([r[i] for r in rows], dtype=object if isinstance(rows[0][i], str)
                        else float) for i, c in enumerate(columns)}


def _fertility():
    g = _groups([10, 15, 20, 25])
    label = dict(zip(g["Start_Age"], g["Age_Group"]))
    # women: births 0, 10, 30, 0 over 100 woman-years each, none at 25-29; a man's births,
    # which are fathers' and must not count
    rates = [("2025", "Female", label[a], b, py) for a, b, py in
             ((10, 0, 100), (15, 10, 100), (20, 30, 100), (25, 0, 0))]
    rates.append(("2025", "Male", label[20], 50, 100))
    events = [("2025", "Female", label[a], k, n, py) for k, ns in
              (("Conception", (5, 20, 40, 0)), ("Birth", (0, 10, 30, 0)),
               ("Pregnancy loss", (1, 4, 6, 0)))
              for a, n, py in zip((10, 15, 20, 25), ns, (100, 100, 100, 0))]
    return {"AD_Age_Groups": g, "AD_Time_Intervals": {"Time_Interval": ["2025"]},
            "A_Time_Sex_Age_Rates": _table(rates, ("Time_Interval", "Sex", "Age_Group",
                                                   "Births_Observed", "Person_Years_Observed")),
            "A_Time_Sex_Age_Event_Rates": _table(events, ("Time_Interval", "Sex", "Age_Group",
                                                          "Event_Kind", "Events",
                                                          "Person_Years"))}


def test_fertility():
    A = _fertility()
    _, _, f = F.asfr(A, "2025")
    assert np.allclose(f[:3], [0.0, 0.1, 0.3]) and np.isnan(f[3])
    # 5 x (0 + 0.1 + 0.3); the midpoints 17.5 and 22.5 weighted 0.1 and 0.3
    assert F.tfr(A, "2025") == pytest.approx(2.0)
    assert F.mean_age(A, "2025") == pytest.approx((17.5 * 0.1 + 22.5 * 0.3) / 0.4)
    # women 15-49 only: (20 + 40) per 200 woman-years
    assert F.per_1000_women(A, "2025", "Conception") == pytest.approx(300.0)
    assert F.per_1000_women(A, "2025", "Pregnancy loss") == pytest.approx(50.0)
    ys, v = F.by_year(A)
    assert ys == [2025] and v["Birth"][0] == pytest.approx(200.0)
    assert F.lost(A) == pytest.approx(11 / 65)


def test_fertility_empty_year():
    """A year with no woman-years gives missing values, not an error."""
    A = _fertility()
    A["A_Time_Sex_Age_Rates"]["Person_Years_Observed"][:] = 0
    A["A_Time_Sex_Age_Event_Rates"]["Person_Years"][:] = 0
    assert np.isnan(F.tfr(A, "2025")) and np.isnan(F.mean_age(A, "2025"))
    assert np.isnan(F.per_1000_women(A, "2025", "Birth"))


def _marital(single, men=(30, 10)):
    """Women never married in the shares `single` at 15-19 ... 50-54 (100 each, the rest married
    to one spouse); men married to one spouse and to two or more, `men`, at 30-34."""
    starts = list(range(15, 55, 5))
    g = _groups(starts)
    rows = []
    for a, s in zip(starts, single):
        rows += [("2025", "Female", f"{a}-{a + 4} Years", "never married", 100 * s),
                 ("2025", "Female", f"{a}-{a + 4} Years", "married, 1 spouse", 100 * (1 - s))]
    rows += [("2025", "Male", "30-34 Years", "married, 1 spouse", men[0]),
             ("2025", "Male", "30-34 Years", "married, 2+ spouses", men[1])]
    return {"AD_Age_Groups": g, "AD_Time_Intervals": {"Time_Interval": ["2025"]},
            "A_Time_Sex_Age_Marital_Status": _table(rows, ("Time_Interval", "Sex", "Age_Group",
                                                           "Status", "Persons"))}


def test_nuptiality():
    # S = 1 at 15-19, 0.5 at 20-24, 0 after: (15 + 5 x 1.5 - 0) / 1
    A = _marital([1.0, 0.5, 0, 0, 0, 0, 0, 0])
    assert N.smam(A, "2025", "Female") == pytest.approx(22.5)
    assert N.polygyny(A, "2025") == pytest.approx(25.0)
    # 15-49: 550 married of 700
    assert N.share(A, "2025", "Female", N.MARRIED) == pytest.approx(100 * 550 / 700)
    # everyone single at 45-54: S(50) = 1, no singulate mean
    assert np.isnan(N.smam(_marital([1.0] * 8), "2025", "Female"))
