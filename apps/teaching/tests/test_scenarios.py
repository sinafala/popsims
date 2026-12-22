"""The Scenarios tab's computation (app/popsims/scenarios.py): the levers write exactly the parameter
values they name, a scenario with the same seed is the same run (common random numbers), and
the replicates combine and draw as the design says (docs/design/scenarios.md)."""

import csv
import filecmp
import os

import numpy as np
import pytest

from popsims import scenarios as SC
from popsims import spehs_rust
import surfaces


def _table(d, name):
    with open(os.path.join(d, name + ".csv"), newline="") as f:
        rows = list(csv.reader(f))
    return rows[0], rows[1:]


def test_defaults_are_v03_byte_for_byte():
    base = spehs_rust.data_dir() / spehs_rust.PARAMS["v0.3"]
    d = SC.params_dir(SC.DEFAULTS)
    assert sorted(os.listdir(d)) == sorted(os.listdir(base))
    assert all(filecmp.cmp(base / f, os.path.join(d, f), shallow=False) for f in os.listdir(base))
    assert SC.params_dir(dict(SC.DEFAULTS)) == d          # made once
    # HIV at the start is the run's, not a parameter table's: the same folder
    assert SC.params_dir(dict(SC.DEFAULTS, start=0.0)) == d


def test_every_lever_is_in_one_group():
    """A card shows each lever once, and everything that sets HIV is in the one group."""
    grouped = [k for _title, keys in SC.GROUPS for k in keys]
    assert sorted(grouped) == sorted(k for k, *_ in SC.LEVERS)
    assert dict(SC.GROUPS)["HIV"] == ("start", "transmission", "outside")


def test_levers_change_only_their_columns():
    base = spehs_rust.data_dir() / spehs_rust.PARAMS["v0.3"]
    v = {"affairs": 0.5, "casual": 0.2, "transmission": 2.0, "outside": 3.0, "marriage": 1.5}
    d = SC.params_dir(v)
    changed = {"tblAffairs": {"LevelWomen": 0.5, "LevelMen": 0.5, "CasualShare": ("set", 0.2)},
               "tblHIV": {"tm": 2.0, "tf": 2.0, "RandomIncidence": ("set", 3e-4)}}
    for name in ("tblAffairs", "tblHIV", "tblNuptiality"):
        h0, r0 = _table(base, name)
        h1, r1 = _table(d, name)
        assert h0 == h1 and len(r0) == len(r1)
        for a, b in zip(r0, r1):
            for col, x, y in zip(h0, a, b):
                want = changed.get(name, {}).get(col)
                # the women's factors only: every cell has one, so each age's odds are scaled
                # once (the men's, for grooms under 20, would scale those cells twice)
                if name == "tblNuptiality" and col.startswith("OddsWomen"):
                    want = 1.5
                if want is None:
                    assert x == y, (name, col)
                elif isinstance(want, tuple):
                    assert float(y) == pytest.approx(want[1], rel=1e-9)
                else:
                    assert float(y) == pytest.approx(float(x) * want, rel=1e-9)
    others = set(os.listdir(base)) - {"tblAffairs.csv", "tblHIV.csv", "tblNuptiality.csv"}
    assert all(filecmp.cmp(base / f, os.path.join(d, f), shallow=False) for f in others)


@pytest.fixture(scope="module")
def runs():
    v = dict(SC.DEFAULTS, start=20)
    a = [SC.run_one(v, 6, s) for s in (1, 2)]
    return a, SC.run_one(v, 6, 1)


def test_same_seed_same_run(runs):
    (a1, _), again = runs
    for k in SC.LINES:
        np.testing.assert_array_equal(a1["lines"][k], again["lines"][k])
    for k in a1["grids"]:
        np.testing.assert_array_equal(a1["grids"][k], again["grids"][k])


def test_no_affairs_lever():
    r = SC.run_one(dict(SC.DEFAULTS, affairs=0.0), 4, 1)
    assert np.nansum(r["lines"]["affairs"]) == 0
    assert np.nansum(SC.run_one(SC.DEFAULTS, 4, 1)["lines"]["affairs"]) > 0


def test_hiv_at_the_start_is_a_lever():
    """Each scenario has its own share infected at the start."""
    none = SC.run_one(dict(SC.DEFAULTS, start=0.0), 3, 1)
    some = SC.run_one(dict(SC.DEFAULTS, start=20.0), 3, 1)
    assert none["lines"]["hiv"][0] == 0 and some["lines"]["hiv"][0] > 10


def test_a_scenario_with_no_hiv_has_incidence_zero_not_missing():
    """No HIV at the start and none from outside. The analysis used to report no time at risk
    when a database recorded no infection, which made the incidence surface empty, and an empty
    surface stopped every 3D panel of the page from drawing (2026-12-08). The complete history
    now says that it holds every HIV infection, so the analysis itself gives everyone at risk
    for all their time, with incidence and prevalence 0 (spec 4.7, 4.8, Q2): `run_one` takes
    the analysis's tables as they are."""
    v = dict(SC.DEFAULTS, start=0.0, outside=0.0)
    S = SC.combine([SC.run_one(v, 5, s) for s in (1, 2)])
    assert np.nansum(S["lines"]["infections"]) == 0
    np.testing.assert_array_equal(S["grids"]["risk"], S["grids"]["py"])
    for m in ("incidence", "prevalence"):
        Z, _ = SC.surface(S, m)
        assert np.isfinite(Z).any() and np.nanmax(Z) == 0
    Z, ages = SC.surface(S, "incidence")
    data, _ = surfaces.drawable([surfaces.surface(Z, 2025 + np.arange(len(Z)), ages, "z")], {})
    assert len(data) == 1


def test_a_surface_with_no_value_is_not_sent():
    """Plotly's 3D drawing throws on a surface with no value, and after that no 3D panel on
    the page draws again (tried in a browser, 2026-12-08): the panel gets a note instead."""
    years, ages = np.arange(3.0), np.arange(4.0)
    empty = surfaces.surface(np.full((3, 4), np.nan), years, ages, "z")
    line = {"type": "scatter3d", "x": [0, 1], "y": [0, 1], "z": [0, 1]}
    layout = surfaces.layout("t", "z")
    data, out = surfaces.drawable([empty, line], layout)
    assert data == [] and out["annotations"][0]["text"] == surfaces.NOTHING
    assert "annotations" not in layout                       # the caller's is not changed
    one = np.full((3, 4), np.nan)
    one[1, 2] = 5.0                                          # one value is enough to draw
    good = surfaces.surface(one, years, ages, "z")
    data, out = surfaces.drawable([good, line], layout)
    assert data == [good, line] and out is layout


def test_combine_and_surfaces(runs):
    (a1, a2), _ = runs
    S = SC.combine([a1, a2])
    assert S["reps"] == 2 and S["years"] == a1["years"]
    m, lo, hi = S["lines"]["people"]
    np.testing.assert_allclose(m, (a1["lines"]["people"] + a2["lines"]["people"]) / 2)
    assert (lo <= m).all() and (m <= hi).all()
    np.testing.assert_array_equal(S["grids"]["py"], a1["grids"]["py"] + a2["grids"]["py"])
    for measure in SC.MEASURES:
        Z, ages = SC.surface(S, measure)
        assert Z.shape == (6, len(ages)) and ages.max() < SC.MAX_AGE
    Z, ages = SC.surface(S, "mortality")
    k = len(ages)
    thin = S["grids"]["py"][:, :k] < SC.MIN_PY
    assert np.isnan(Z[thin]).all() and np.isfinite(Z[~thin]).all()
    # a scenario against itself: B − A is zero everywhere
    D = SC.surface(S, "prevalence")[0] - SC.surface(SC.combine([a1, a2]), "prevalence")[0]
    assert np.nanmax(np.abs(D)) == 0
