import numpy as np
import pytest

from popsims import observation as O
from params import svd_params
from popsims.rust import demog

BORN, DIED, EMIGRATED, IMMIGRATED = demog.BORN, demog.DIED, demog.EMIGRATED, demog.IMMIGRATED


def params(n=5, level=0.0, tfr=3.5):
    p = svd_params(n, tfr, 0.0, 0.0, 0.0, 0.0, 0.0, 1.05)
    p["nu"] = demog.migration_schedule(level, 23.0, 0.3, 0.8, n)
    return p


def one_run(p, size=3000, years=60, seed=5, run=0):
    K0 = demog.initial_population(p, size, "stable")
    res = demog.run_replicates(p, K0, years // p["n"], run + 1, seed, keep=(run,))
    micro = res["micro"][run]
    H = O.horizon_years(res["counts"][run], p["n"])
    r_o = O.fieldwork_seed(seed, run)
    return res, micro, H, O.event_times(micro), r_o


@pytest.mark.parametrize("n", [1, 5])
@pytest.mark.parametrize("level", [-12.0, 0.0, 10.0])
def test_exact_dates_reproduce_counts_and_respect_steps(n, level):
    p = params(n, level)
    res, micro, H, t, _ = one_run(p, size=2000, years=40)
    G = len(p["fx"])
    ext = np.where(np.isfinite(t["exit"]), t["exit"], np.inf)
    for k in range(res["counts"].shape[1]):
        tk = k * n
        here = (t["entry"] <= tk) & (ext > tk)
        g = np.minimum(np.floor((tk - t["birth"][here]) / n + 1e-9), G - 1).astype(int)
        c = np.bincount(micro["sex"][here].astype(int) * G + g, minlength=2 * G).reshape(2, G)
        assert np.array_equal(c, res["counts"][0][k]), k

    assert np.all(t["entry"] >= t["birth"])
    left = micro["exit"] != 0
    xi = micro["exit_int"][left]
    assert np.all((t["exit"][left] >= xi * n) & (t["exit"][left] <= (xi + 1) * n))
    assert np.all(t["exit"][left] >= t["entry"][left])
    arrived = micro["entry"] == IMMIGRATED
    ei = micro["entry_int"][arrived]
    assert np.all((t["entry"][arrived] >= ei * n) & (t["entry"][arrived] < (ei + 1) * n))
    # babies are born while their mother is there
    kids = np.flatnonzero((micro["entry"] == BORN) & (micro["mother"] >= 0))
    mom = micro["mother"][kids]
    mex = np.where(np.isfinite(t["exit"][mom]), t["exit"][mom], np.inf)
    assert np.all((t["birth"][kids] >= t["entry"][mom]) & (t["birth"][kids] <= mex))


@pytest.mark.parametrize("n", [1, 5])
def test_exact_dates_recover_input_rates(n):
    p = params(n, -6.0)
    res, micro, H, t, r_o = one_run(p, size=30_000 if n == 1 else 40_000, years=30, seed=9)
    ob = O.observe(t, micro, H, r_o)
    rt = O.rates(t, ob, micro, p, H)["true"]
    for s in (0, 1):
        big = rt["D"][s] > 100
        assert big.sum() >= 5
        tol = 4 / np.sqrt(rt["D"][s][big]) + 0.03          # chance plus a little approximation
        assert np.all(np.abs(rt["mx"][s][big] / p["mx"][s][big] - 1) < tol)
    assert n * np.nansum(rt["fx"]) == pytest.approx(n * p["fx"].sum(), rel=0.03)
    if n == 1:      # 1-year steps place births by exact age closely
        k = 5
        B5 = np.add.reduceat(rt["B"][:100], np.arange(0, 100, k))
        W5 = np.add.reduceat(rt["E"][0][:100], np.arange(0, 100, k))
        F5 = np.add.reduceat(p["fx"][:100], np.arange(0, 100, k)) / k
        big = F5 > 0.03
        # chance plus a little approximation, as for mortality: 40-44 has about 800 births
        # (Poisson s.d. 3.5%), so a flat 6% failed about 1 seed in 10 (20 seeds each, Rust and
        # the reference Python, 2026-12-03)
        tol = 4 / np.sqrt(B5[big]) + 0.02
        assert np.all(np.abs((B5 / W5)[big] / F5[big] - 1) < tol)
    else:           # 5-year steps smooth the schedule a little at its edges
        mid = p["fx"] > 0.1
        assert np.all(np.abs(rt["fx"][mid] / p["fx"][mid] - 1) < 0.08)
    assert np.all(rt["fx"][p["fx"] == 0] < 0.003)


def test_everyone_found_when_found_rate_is_one():
    p = params(5, -10.0)
    res, micro, H, t, r_o = one_run(p, size=1500, years=40)
    ob = O.observe(t, micro, H, r_o, rounds_per_year=2, round_months=3, found=(1.0, 1.0))
    C, L = ob["cycle"], ob["fieldwork"]
    ext = np.where(np.isfinite(t["exit"]), t["exit"] * O.DAYS, np.inf)
    initial = micro["entry"] == 0
    # everyone alive at their round-0 visit is enrolled in the census round
    a = ob["attempts"]
    r0 = a["round"] == 0
    assert np.all(a["hit"][r0])
    there = r0 & ~a["dead"] & ~a["gone"]
    assert np.all(ob["registered"][a["pid"][there]])
    assert np.all(ob["enroll"][a["pid"][there]] < L)
    # visits to a person are exactly one cycle apart
    v = ob["visits"]
    seen = v["result"] < 3                       # not a death or departure recorded
    pid, day = v["pid"][seen], v["day"][seen]
    same = pid[1:] == pid[:-1]
    gaps = np.diff(day)[same]
    assert np.allclose(gaps[gaps > 1], C)
    # deaths of registered people are recorded at the next visit, so within one cycle
    dk = ob["death_known"]
    assert np.all(ob["death_rec"][dk] >= ext[dk])
    assert np.all(ob["death_rec"][dk] - ext[dk] <= C + 1e-6)
    died_reg = ob["registered"] & (micro["exit"] == DIED) & (ext + C < ob["horizon_day"] - L)
    assert np.all(dk[died_reg])
    # departures (Sam, 2026-12-05) likewise: recorded at the next visit, with their date, and
    # observed time runs to the move
    mk = ob["move_known"]
    assert np.all(ob["move_rec"][mk] >= ext[mk])
    assert np.all(ob["move_rec"][mk] - ext[mk] <= C + 1e-6)
    left_reg = ob["registered"] & (micro["exit"] == EMIGRATED) & (ext + C < ob["horizon_day"] - L)
    assert left_reg.sum() > 0 and np.all(mk[left_reg])
    assert np.allclose(ob["obs_end"][mk], ext[mk])
    assert not np.any(mk & dk) and not np.any(mk & (micro["exit"] != EMIGRATED))
    # nobody is found after leaving; a baby who left before its mother's next contact is
    # registered at that contact, which also records the departure (as for a death)
    left = micro["exit"][v["pid"]] == EMIGRATED
    late = left & (v["result"] < 3) & (v["day"] >= ext[v["pid"]])
    assert np.all(v["result"][late] == 1)
    assert np.allclose(v["day"][late], ob["move_rec"][v["pid"][late]])
    assert initial[ob["registered"]].sum() > 0.95 * initial.sum()


@pytest.mark.parametrize("n", [1, 5])
def test_observation_invariants(n):
    p = params(n, 8.0)
    res, micro, H, t, r_o = one_run(p, size=2000, years=40)
    ob = O.observe(t, micro, H, r_o, found=(0.85, 0.95))
    reg = ob["registered"]
    d0, d1 = ob["obs_start"][reg], ob["obs_end"][reg]
    assert np.all(d0 <= d1)
    ent = t["entry"] * O.DAYS
    ext = np.where(np.isfinite(t["exit"]), t["exit"] * O.DAYS, np.inf)
    assert np.all(d0 >= ent[reg] - 1e-6) and np.all(d1 <= ext[reg] + 1e-6)
    assert np.all(d1 <= ob["horizon_day"] + 1e-6)
    v = ob["visits"]
    assert set(np.unique(v["pid"])) == set(np.flatnonzero(reg))
    assert np.all(v["day"] >= ob["obs_start"][v["pid"]] - 1e-6)
    assert np.all(v["day"] < ob["horizon_day"])
    # found alive only while present
    alive_rows = v["result"] == 2
    assert np.all(v["day"][alive_rows] < ext[v["pid"][alive_rows]])
    # the share found matches the round found rates
    a = ob["attempts"]
    here = ~a["dead"]
    p_r = ob["rounds"]["found_rate"][a["round"][here]]
    assert a["hit"][here].mean() == pytest.approx(p_r.mean(), abs=0.01)


def test_observed_rates_match_complete_history():
    """Observed occurrence/exposure rates are unbiased for the complete-history rates."""
    p = params(5, -10.0)
    D = {"true": 0.0, "obs": 0.0}
    E = {"true": 0.0, "obs": 0.0}
    B = {"true": 0.0, "obs": 0.0}
    W = {"true": 0.0, "obs": 0.0}
    for run in range(4):
        res, micro, H, t, r_o = one_run(p, size=8000, years=40, seed=21, run=run)
        ob = O.observe(t, micro, H, r_o, found=(0.80, 0.90))
        rt = O.rates(t, ob, micro, p, H)
        for k in ("true", "obs"):
            D[k] += rt[k]["D"].sum()
            E[k] += rt[k]["E"].sum()
            B[k] += rt[k]["B"].sum()
            W[k] += rt[k]["E"][0][3:10].sum()
    cdr_t, cdr_o = D["true"] / E["true"], D["obs"] / E["obs"]
    assert cdr_o == pytest.approx(cdr_t, rel=0.02)
    assert B["obs"] / W["obs"] == pytest.approx(B["true"] / W["true"], rel=0.01)
    assert 0.9 < E["obs"] / E["true"] < 1.0


def test_events_do_not_crowd_toward_the_ends_of_a_step():
    """Deaths under age 5 and births are spread over a 5-year step, not piled at its two ends,
    and the record's death rate at ages 0-4 is the history's. Until 2026-12-08 dates were drawn
    without regard to a person's fate: the first and last tenths of the step then had twice the
    deaths under 5 of the others (z below was 17.6 for deaths and 12.4 for births, on these
    runs), and with monthly rounds that find everyone the record's rate at ages 0-4 read 0.7%
    low (se 0.16; 30 runs of 5,000 people)."""
    n = 5
    p = params(n, 0.0)
    young, births = np.zeros(10), np.zeros(10)
    D = {"true": 0.0, "obs": 0.0}
    E = {"true": 0.0, "obs": 0.0}
    for seed in range(1, 31):
        res, micro, H, t, r_o = one_run(p, size=5000, years=20, seed=seed)
        born, died = micro["entry"] == BORN, micro["exit"] == DIED
        u5 = died & (t["exit"] - t["birth"] < 5.0)
        young += np.histogram((t["exit"][u5] % n) / n, bins=10, range=(0, 1))[0]
        births += np.histogram((t["birth"][born] % n) / n, bins=10, range=(0, 1))[0]
        ob = O.observe(t, micro, H, r_o, rounds_per_year=12, round_months=1.0, found=(1.0, 1.0))
        rt = O.rates(t, ob, micro, p, H)
        for k in ("true", "obs"):
            D[k] += rt[k]["D"][:, 0].sum()
            E[k] += rt[k]["E"][:, 0].sum()
    for name, c in (("deaths under 5", young), ("births", births)):
        # the two end tenths against the eight between: 0 on average for counts that are even,
        # or change in a straight line over the step
        ends, middle = c[0] + c[9], c[1:9].sum()
        z = (ends / 2 - middle / 8) / np.sqrt(ends / 4 + middle / 64)
        assert c.sum() > 2000 and abs(z) < 4, (name, c, z)
    assert (D["obs"] / E["obs"]) / (D["true"] / E["true"]) == pytest.approx(1.0, abs=0.003)


def test_same_seed_same_fieldwork_and_tables():
    p = params(5, 5.0)
    res, micro, H, t, _ = one_run(p, size=800, years=20, seed=3)
    r1 = O.fieldwork_seed(3, 0)
    r2 = O.fieldwork_seed(3, 0)
    a = O.observe(t, micro, H, r1)
    b = O.observe(t, micro, H, r2)
    assert np.array_equal(a["visits"]["day"], b["visits"]["day"])
    cols, rows = O.observed_people_table(t, a, micro, start="2030-01-01")
    assert len(rows) == a["registered"].sum() and cols[0] == "person_id"
    assert rows[0][cols.index("obs_start_date")] >= "2030-01-01"
    cols, rows = O.visits_table(a)
    assert len(rows) == len(a["visits"]["pid"])
    cols, rows = O.event_history_table(t, micro, H)
    assert sum(r[2] == "birth" for r in rows) == len(micro["sex"])
    assert O.iso_dates(np.array([0.0, 365.0, np.nan]), "2025-01-01").tolist() == [
        "2025-01-01", "2026-01-01", None]
