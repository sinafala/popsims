"""Impossible or runaway input is refused, or stopped, before it can fill the computer's memory
(2026-12-22). The populations and limits here are small, so that a failure cannot grow large."""

import numpy as np
import pytest

from popsims import inputs, spehs_rust
from popsims.rust import demog, hdss

G = 21


def params(**over):
    mx = np.full((2, G), 0.01)
    mx[:, -1] = 0.3
    fx = np.zeros(G)
    fx[3:10] = 0.1
    p = dict(n=5, mx=mx, fx=fx, srb=1.05, nu=np.zeros((2, G)))
    p.update(over)
    return p


K0 = np.full((2, G), 5.0)


def run(p, k0=K0, steps=2, reps=1, seed=1, max_alive=2000):
    return demog.run_replicates(p, k0, steps, reps, seed, keep=[0], max_alive=max_alive)


@pytest.mark.parametrize("over", [
    {"fx": np.full(G, 200.0)},                       # births per 1,000 women
    {"nu": np.full((2, G), 50.0)},                   # immigrants per 1,000
])
def test_a_runaway_step_is_abandoned(over):
    """The run stops as it was at the end of the last whole step."""
    res = run([params(), params(**over)])
    whole = run([params()], steps=1)
    assert res["truncated"] == [0] and whole["truncated"] == []
    np.testing.assert_array_equal(res["counts"][0, :2], whole["counts"][0])
    assert np.isnan(res["counts"][0, 2]).all() and np.isnan(res["births"][0, 1]).all()
    for key, col in whole["micro"][0].items():
        np.testing.assert_array_equal(res["micro"][0][key], col)


BAD = [
    {"fx": np.full(G, np.nan)}, {"fx": np.full(G, np.inf)}, {"fx": np.full(G, -0.1)},
    {"mx": np.full((2, G), np.nan)}, {"mx": np.full((2, G), -0.1)}, {"mx": np.zeros((2, G))},
    {"nu": np.full((2, G), np.inf)}, {"srb": 0.0}, {"srb": -3.0}, {"srb": np.nan},
]


@pytest.mark.parametrize("over", BAD)
def test_impossible_rates_are_refused(over):
    for f in (run, demog.components, demog.stable, demog.summary,
              lambda p: demog.project(p, K0, 2)):
        with pytest.raises(ValueError):
            f(params(**over))


def test_sizes_beyond_any_use_are_refused():
    for call in (lambda: run(params(), k0=np.full((2, G), 1e15)),
                 lambda: run(params(), steps=2**62),
                 lambda: run(params(), reps=2**62),
                 lambda: run([], steps=0),
                 lambda: demog.project(params(), K0, 10**12),
                 lambda: demog.project(params(), -K0, 2),
                 lambda: hdss.fieldwork_seed(1, 2**64 - 1)):
        with pytest.raises(ValueError):
            call()


def test_schedule_functions_refuse_what_they_cannot_use():
    lt = demog.life_table(np.full(G, 0.02), 5)
    for call in (lambda: demog.life_table(np.full(G, np.nan), 5),
                 lambda: demog.life_table(np.zeros(G), 5),
                 lambda: demog.life_table(np.full(G, 0.02), 0),
                 lambda: demog.survival_ratios({**lt, "Tx": lt["Tx"][:3]}, 5),
                 lambda: demog.single_year([0, 10, 5], [1, 2, 3]),
                 lambda: demog.single_year([0, np.nan], [1, 2]),
                 lambda: demog.svd_fx(-3.0, 0.0, 0.0, 5),
                 lambda: demog.svd_mx([np.nan, 0, 0], 5)):
        with pytest.raises(ValueError):
            call()


def test_fieldwork_refuses_rounds_it_cannot_lay_out():
    res = run(params())
    m = res["micro"][0]
    times = dict(birth=m["t_birth"], entry=m["t_entry"], exit=m["t_exit"])
    for how in (dict(rounds_per_year=1e12), dict(rounds_per_year=np.inf),
                dict(round_months=np.nan)):
        with pytest.raises(ValueError):
            hdss.observe(times, m, 10.0, 1, **how)
    for horizon in (np.inf, np.nan, -1.0):
        with pytest.raises(ValueError):
            hdss.observe(times, m, horizon, 1)


def test_spehs_refuses_in_migration_per_1000():
    d = spehs_rust.data_dir("v0.3")
    out = np.zeros((2, G))
    for inr in (np.full((2, G), 5.0), np.full((2, G), np.inf), np.full((2, G), -0.1)):
        with pytest.raises(ValueError, match="in-migration"):
            spehs_rust.spehs_rs.spehs.simulate(d / spehs_rust.PARAMS["v0.3"], d / spehs_rust.START["v0.3"],
                                               years=1, migration=(5, out, inr))


# ------------------------------------------------------------------------------ uploads

@pytest.mark.parametrize("kind, text, says", [
    ("fertility", "age,fx\n15,120\n20,210\n", "per 1,000"),
    ("mortality", "age,mx_female,mx_male\n0,40,45\n1,2,2\n", "per 1,000"),
    ("migration", "age,out_female,out_male,in_female,in_male\n0,1,1,20,20\n5,1,1,2,2\n",
     "per 1,000"),
    ("migration", "age,nu_female,nu_male\n0,-20,3\n5,1,1\n", "per 1,000"),
    ("fertility", "age,fx\n15,nan\n", "is not a number"),
    ("fertility", "age,fx\n15,inf\n", "is not a number"),
    ("mortality", "age,mx_female,mx_male\n0,nan,0.1\n1,0.1,0.1\n", "is not a number"),
    ("fertility", "age,fx\nnan,0.1\n20,0.1\n", "is not a number"),
    ("fertility", "age,fx,srb\n15,0.1,-1\n", "sex ratio at birth"),
    ("fertility", "age,fx,srb\n15,0.1,105\n", "sex ratio at birth"),
    ("fertility", "age,fx,srb\n15,0.1,x\n", "is not a number"),
])
def test_uploads_with_impossible_rates_are_refused(kind, text, says):
    with pytest.raises(ValueError, match=says):
        inputs.read_upload(text, kind, 5)


@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig", "utf-16", "cp1252"])
def test_uploads_are_read_in_any_spreadsheets_encoding(tmp_path, encoding):
    f = tmp_path / "rates.csv"
    f.write_bytes("age,fx,source\n15,0.1,enqu\u00eate\n20,0.2,\n".encode(encoding))
    up = inputs.read_upload(inputs.read_text([{"datapath": str(f)}]), "fertility", 5)
    assert up["fx"][3] == pytest.approx(0.1) and up["fx"][4] == pytest.approx(0.2)
