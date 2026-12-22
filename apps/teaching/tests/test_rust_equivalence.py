"""The Rust ports (`spehs_rs.demog`, engines/rust/crates/demog) against the Python they replaced,
kept in tests/reference/. Deterministic functions agree to 1e-12 (relative). The native extension
is installed by `make rust-py`."""

import importlib.util
import pathlib

import ccpm as ref_ccpm
import lifetable as ref_lt
import migration as ref_mig
import numpy as np
import pytest
import schedules as ref_sch
import svdmodel as ref_svd
from popsims.mystery import mystery_spec
from params import base_params, svd_params, with_migration
from popsims.rust import demog

KEYS = ("mx", "qx", "ax", "lx", "dx", "Lx", "Tx", "ex")
RTOL = 1e-12


def close(a, b, rtol=RTOL):
    a, b = np.asarray(a, float), np.asarray(b, float)
    assert a.shape == b.shape
    np.testing.assert_allclose(a, b, rtol=rtol, atol=1e-15)


def scalar_close(a, b, rtol=RTOL):
    if np.isnan(b):
        assert np.isnan(a)
    else:
        assert abs(a - b) <= rtol * max(abs(b), 1e-300), (a, b)


# ---------------------------------------------------------------------- life tables

@pytest.mark.parametrize("n", [1, 5])
@pytest.mark.parametrize("seed", range(5))
def test_life_table_matches_the_python(n, seed):
    rng = np.random.default_rng(seed)
    G = 101 if n == 1 else 21
    # realistic schedules: a log-linear adult rise, infant excess, and some tiny rates
    ages = np.arange(G) * n
    mx = np.exp(-9 + 0.08 * ages + rng.normal(0, 0.3, G))
    mx[0] *= 20
    if seed == 4:
        mx[1:4] = 1e-14          # the n*mx <= 1e-12 branch of ax
    got, want = demog.life_table(mx, n), ref_lt.life_table(mx, n)
    for k in KEYS:
        close(got[k], want[k])
    s1, b1 = demog.survival_ratios(got, n)
    s0, b0 = ref_lt.survival_ratios(want, n)
    close(s1, s0)
    scalar_close(b1, b0)


# ---------------------------------------------------------------------- ages and conversions

@pytest.mark.parametrize("n", [1, 5])
def test_age_groups_and_nudge_index(n):
    assert np.array_equal(demog.age_groups(n), ref_sch.age_groups(n))
    assert np.array_equal(demog.nudge_index(n), np.minimum(ref_sch.age_groups(n) // 5, 20))


@pytest.mark.parametrize("n", [1, 5])
@pytest.mark.parametrize("seed", range(3))
def test_group_conversions(n, seed):
    rng = np.random.default_rng(seed)
    single = np.exp(-8 + 0.07 * np.arange(101) + rng.normal(0, 0.2, 101))
    close(demog.group_mean(single, n), ref_mig.to_groups(single, n))
    lt = ref_lt.life_table(single, 1)
    g = ref_sch.age_groups(n)
    want = np.array([lt["dx"][a:(g[i + 1] if i + 1 < len(g) else 101)].sum()
                     / lt["Lx"][a:(g[i + 1] if i + 1 < len(g) else 101)].sum()
                     for i, a in enumerate(g)]) if n > 1 else single
    close(demog.group_mx(single, n), want)
    # piecewise-constant expansion: rows at 0, 1, 5, ... or a fertility file starting at 15
    for ages in (np.array([0.0, 1, 5, 10, 50, 85]), np.array([15.0, 20, 25, 30, 35, 40, 45])):
        v = rng.random(len(ages))
        want = np.array([v[np.searchsorted(ages, a, side="right") - 1]
                         if np.searchsorted(ages, a, side="right") > 0 else 0.0
                         for a in range(101)])
        assert np.array_equal(demog.single_year(ages, v), want)


# ---------------------------------------------------------------------- SVD schedules

Z_GRID = [(0.0, 0.0, 0.0), (-2.1, 1.3, -0.7), (2.5, -2.0, 1.9), (0.4, 3.0, -3.0)]


@pytest.mark.parametrize("z", Z_GRID)
@pytest.mark.parametrize("n", [1, 5])
def test_svd_schedules(z, n):
    close(demog.svd_mx_single(z), ref_svd.mx_single(z))
    close(demog.svd_mx(z, n), ref_svd.aggregate_mx(ref_svd.mx_single(z), n))
    close(demog.svd_fx_shape(z[1], z[2]), ref_svd.fx_shape(z[1], z[2]))
    close(demog.svd_fx(3.7, z[1], z[2], n), ref_svd.fx_groups(3.7, z[1], z[2], n))


def test_svd_slider_ranges():
    for kind, js in (("mort", (0, 1, 2)), ("fert", (1, 2))):
        for j in js:
            assert demog.svd_z_range(kind, j) == ref_svd.z_range(kind, j)


def test_svd_data_is_current():
    """The Rust copy of app/popsims/svd_components.py's numbers (tools/svd_to_rust.py) is up to date."""
    path = pathlib.Path(__file__).resolve().parents[1] / "tools" / "svd_to_rust.py"
    spec = importlib.util.spec_from_file_location("svd_to_rust", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert mod.TARGET.read_text() == mod.render(), "run tools/svd_to_rust.py"


# ---------------------------------------------------------------------- migration and nudges

@pytest.mark.parametrize("n", [1, 5])
@pytest.mark.parametrize("args", [(10.0, 23.0, 0.3, 1.0), (-15.0, 27.5, 0.0, 0.8),
                                  (4.0, 19.0, 1.2, 1.3)])
def test_migration_schedules(n, args):
    level, peak, child, ratio = args
    close(demog.migration_schedule(level, peak, child, ratio, n),
          ref_mig.nu_schedule(level, peak, child, ratio, n))
    o1, i1 = demog.migration_rates(abs(level), 3.0, peak, child, ratio, n)
    o0, i0 = ref_mig.rates(abs(level), 3.0, peak, child, ratio, n)
    close(o1, o0)
    close(i1, i0)


def reference_apply_nudges(params, k_mx, k_fx, k_out=None, k_in=None):
    """inputs.apply_nudges as the app had it before the Rust port."""
    idx = np.minimum(params["ages"] // 5, 20)
    out = dict(params)
    out["mx"] = params["mx"] * 1.10 ** np.asarray(k_mx)[:, idx]
    out["fx"] = np.maximum(params["fx"] + 0.01 * np.asarray(k_fx)[idx], 0.0)
    o, i = ref_mig.split(params)
    if k_out is not None:
        o = np.maximum(o + 0.001 * np.asarray(k_out)[:, idx], 0.0)
    if k_in is not None:
        i = np.maximum(i + 0.001 * np.asarray(k_in)[:, idx], 0.0)
    out["out"], out["inr"], out["nu"] = o, i, i - o
    return out


@pytest.mark.parametrize("n", [1, 5])
@pytest.mark.parametrize("seed", range(4))
def test_apply_nudges(n, seed):
    rng = np.random.default_rng(seed)
    p = base_params(n)
    p["nu"] = ref_mig.nu_schedule(6.0 - 4 * seed, 23.0, 0.3, 0.9, n)
    if seed % 2:     # the app's dicts carry out and in rates; the tests' only net rates
        p["out"], p["inr"] = ref_mig.rates(4.0, 2.0 + seed, 23.0, 0.3, 0.9, n)
    k_mx = rng.integers(-40, 41, (2, 21))
    k_fx = rng.integers(-30, 31, 21)
    k_out = rng.integers(-40, 41, (2, 21)) if seed != 2 else None
    k_in = rng.integers(-40, 41, (2, 21)) if seed != 3 else None
    got = demog.apply_nudges(p, k_mx, k_fx, k_out, k_in)
    want = reference_apply_nudges(p, k_mx, k_fx, k_out, k_in)
    assert set(got) == set(want)
    for k in ("mx", "fx", "out", "inr", "nu"):
        close(got[k], want[k])
    assert got["label"] == p["label"] and got is not p


# ---------------------------------------------------------------------- the CCPM

def param_sets():
    """Schedules across the app's range: both widths, closed and open, SVD and mystery."""
    out = []
    for n in (1, 5):
        out.append((f"base{n}", base_params(n)))
        q = base_params(n, tfr=1.4, e0_f=82.0, e0_m=77.0)
        q["nu"] = ref_mig.nu_schedule(-12.0, 25.0, 0.3, 0.8, n)
        out.append((f"low{n}", q))
        q = base_params(n, tfr=6.5, mac=31.0, sd=7.5, e0_f=42.0, e0_m=38.0)
        q["nu"] = ref_mig.nu_schedule(9.0, 22.0, 0.5, 1.1, n)
        out.append((f"high{n}", q))
        for code in ("demo", "Class 7"):
            out.append((f"{code}{n}", ref_svd.make_params(n, **mystery_spec(code))))
    return out


PARAMS = param_sets()
IDS = [name for name, _ in PARAMS]


@pytest.mark.parametrize("p", [p for _, p in PARAMS], ids=IDS)
def test_components(p):
    for migration in (True, False):
        got, want = demog.components(p, migration), ref_ccpm.components(p, migration)
        for s in (0, 1):
            for k in KEYS:
                close(got["lt"][s][k], want["lt"][s][k])
        for k in ("S", "b", "p", "m", "m0"):
            close(got[k], want[k])


@pytest.mark.parametrize("p", [p for _, p in PARAMS], ids=IDS)
def test_project_and_measures(p):
    K0 = ref_ccpm.initial_population(p, 5000, "rect").astype(float)
    steps = 100 // p["n"]
    got, want = demog.project(p, K0, steps), ref_ccpm.project(p, K0, steps)
    assert set(got) == set(want)
    for k in want:
        close(got[k], want[k])
    m1 = demog.measures(got["K"], got["births"], got["births_age"], got["deaths"],
                        got["netmig"], p["n"], p["ages"])
    m0 = ref_ccpm.measures(want["K"], want["births"], want["births_age"], want["deaths"],
                           want["netmig"], p["n"], p["ages"])
    assert list(m1) == list(m0)
    for k in m0:
        close(m1[k], m0[k])


@pytest.mark.parametrize("n", [1, 5])
def test_project_with_schedules_by_step(n):
    """Schedules that change between steps (a list of one dict a step): the Rust against the
    reference Python, and one set repeated against the projection as it was, to the last bit."""
    steps = 80 // n
    path = []
    for t in range(steps):
        w = (t + 0.5) / steps
        q = svd_params(n, 6.0 - 4.0 * w, 0.5 * w, -0.3 * w, -1.0 + 2.0 * w, 0.2 * w, 0.0, 1.05)
        q["nu"] = demog.migration_schedule(10.0 - 20.0 * w, 23.0, 0.3, 0.9, n)
        path.append(q)
    K0 = ref_ccpm.initial_population(path[0], 5000, "stable").astype(float)
    got, want = demog.project(path, K0, steps), ref_ccpm.project_path(path, K0)
    assert set(got) == set(want)
    for k in want:
        close(got[k], want[k])
    # not the projection with the first step's schedules
    assert got["K"][-1].sum() < 0.8 * demog.project(path[0], K0, steps)["K"][-1].sum()
    same = demog.project([dict(path[0]) for _ in range(steps)], K0, steps)
    whole = demog.project(path[0], K0, steps)
    for k in whole:
        assert np.array_equal(same[k], whole[k]), k
    with pytest.raises(ValueError, match="one for each of the"):
        demog.project(path[:-1], K0, steps)


def test_runs_with_schedules_by_step_are_the_runs_they_were():
    """One set of schedules repeated, passed by step, gives each forecast run as it was (the
    draws are made in the same order); a changing path gives other runs."""
    p = with_migration(base_params(5), level=-6.0)
    K0 = ref_ccpm.initial_population(p, 800, "stable")
    was = demog.run_replicates(p, K0, 12, 3, 5, keep=(0, 1))
    now = demog.run_replicates([dict(p) for _ in range(12)], K0, 12, 3, 5, keep=(0, 1))
    for k in [*demog.FLOW_KEYS, "counts"]:
        assert np.array_equal(was[k], now[k], equal_nan=True), k
    for r in (0, 1):
        for k in was["micro"][r]:
            a, b = was["micro"][r][k], now["micro"][r][k]
            assert np.array_equal(a, b, equal_nan=a.dtype.kind == "f"), (r, k)
    other = [dict(p, fx=p["fx"] * (1.5 - t / 12)) for t in range(12)]
    moved = demog.run_replicates(other, K0, 12, 3, 5, keep=())
    assert not np.array_equal(was["counts"], moved["counts"])


def test_measures_of_a_stopped_run():
    """NaN after a replicate stops (stochastic truncation) behaves as in the Python, but for
    the TFR: the Python gave 0 for the steps after the stop, which drew the mean of the runs
    down to 0 (audit 2026-12-07); it is missing there, like the other measures."""
    p = base_params(5)
    d = ref_ccpm.project(p, ref_ccpm.initial_population(p, 1000, "rect").astype(float), 6)
    for k in ("K", "births", "births_age", "deaths", "netmig"):
        d[k][4:] = np.nan
    args = (d["K"], d["births"], d["births_age"], d["deaths"], d["netmig"], 5, p["ages"])
    m1, m0 = demog.measures(*args), ref_ccpm.measures(*args)
    for k in m0:
        if k == "tfr":
            stopped = np.isnan(np.asarray(m1[k]))
            assert stopped.any() and np.all(np.asarray(m0[k])[stopped] == 0)
            assert np.array_equal(stopped, np.isnan(np.asarray(m1["cbr"])))
            np.testing.assert_allclose(np.asarray(m1[k])[~stopped], np.asarray(m0[k])[~stopped],
                                       rtol=RTOL)
        else:
            np.testing.assert_allclose(m1[k], m0[k], rtol=RTOL, equal_nan=True)


@pytest.mark.parametrize("p", [p for _, p in PARAMS], ids=IDS)
def test_matrix_stable_and_summary(p):
    for migration in (True, False):
        close(demog.projection_matrix(p, migration), ref_ccpm.projection_matrix(p, migration))
        got, want = demog.stable(p, migration), ref_ccpm.stable(p, migration)
        scalar_close(got["lam"], want["lam"])
        # r = ln(lam)/n: near zero growth, absolute rather than relative agreement
        assert abs(got["r"] - want["r"]) <= 1e-13
        close(got["dist"], want["dist"], rtol=1e-10)
    s1, s0 = demog.summary(p), ref_ccpm.summary(p)
    assert list(s1) == list(s0)
    for k in s0:
        if k in ("r", "r_mig"):
            assert abs(s1[k] - s0[k]) <= 1e-13, k
        elif k == "gen_length":
            scalar_close(s1[k], s0[k], rtol=1e-9)    # ln(NRR) / r magnifies r's rounding
        else:
            scalar_close(s1[k], s0[k])


@pytest.mark.parametrize("p", [p for _, p in PARAMS], ids=IDS)
@pytest.mark.parametrize("total", [10, 1000, 123_457])
def test_initial_population(p, total):
    got = demog.initial_population(p, total, "stable")
    assert np.array_equal(got, ref_ccpm.initial_population(p, total, "stable"))
    # rectangular and young: remainders tie, and the Rust gives ties to the earlier cell
    # (numpy's argsort left them to its sort); totals agree, cells within one
    for kind in ("rect", "young"):
        got, want = demog.initial_population(p, total, kind), ref_ccpm.initial_population(
            p, total, kind)
        assert got.sum() == want.sum() == total
        assert np.abs(got - want).max() <= 1


# ---------------------------------------------------------------------- the stochastic twin

@pytest.mark.parametrize("n,level", [(5, 0.0), (5, -12.0), (5, 10.0), (1, 6.0)])
def test_stochastic_matches_the_python_in_distribution(n, level):
    """Rust and Python runs (different random numbers) agree in distribution: the means and
    variances of the final total and of each flow's total, as two-sample z-scores."""
    import stochastic as ref_sto
    p = base_params(n)
    p["nu"] = ref_mig.nu_schedule(level, 23.0, 0.3, 0.8, n)
    K0 = ref_ccpm.initial_population(p, 1500, "rect")
    steps, reps = 40 // n, 400
    rs = demog.run_replicates(p, K0, steps, reps, 11, keep=())
    py = ref_sto.run_replicates(p, K0, steps, reps, 11, keep=())
    stats = {"final total": lambda r: r["counts"][:, -1].sum(axis=(1, 2))}
    for key in ("births", "deaths", "immigrants", "emigrants"):
        stats[key] = lambda r, key=key: r[key].sum(axis=(1, 2))
    for name, f in stats.items():
        a, b = f(rs), f(py)
        if a.var() == 0 and b.var() == 0:          # no migration: both all zero
            assert a.sum() == b.sum() == 0, name
            continue
        z = (a.mean() - b.mean()) / np.sqrt(a.var(ddof=1) / reps + b.var(ddof=1) / reps)
        assert abs(z) < 4.5, (name, a.mean(), b.mean(), z)
        zv = np.log(a.var(ddof=1) / b.var(ddof=1)) / np.sqrt(4 / (reps - 1))
        assert abs(zv) < 4.5, (name, a.var(), b.var(), zv)


def test_stochastic_records_have_the_python_layout():
    import stochastic as ref_sto
    p = base_params(5)
    p["nu"] = ref_mig.nu_schedule(8.0, 23.0, 0.3, 0.8, 5)
    K0 = ref_ccpm.initial_population(p, 300, "stable")
    rs = demog.run_replicates(p, K0, 6, 2, 3, keep=(1,))
    py = ref_sto.run_replicates(p, K0, 6, 2, 3, keep=(1,))
    assert sorted(rs) == sorted(py)
    assert list(rs["micro"]) == [1] and rs["truncated"] == []
    for k in ref_sto.FLOW_KEYS + ("counts",):
        assert rs[k].shape == py[k].shape and rs[k].dtype == py[k].dtype, k
    m1, m0 = rs["micro"][1], py["micro"][1]
    assert list(m1) == list(m0)
    for k in m0:
        assert m1[k].dtype == m0[k].dtype, k
    assert list(demog.FLOW_KEYS) == list(ref_sto.FLOW_KEYS)


# ---------------------------------------------------------------------- observation (hdss)

def observed_run(n, level=8.0, size=2000, years=40, seed=4, women=-0.8):
    """One Rust stochastic run with its exact times and fieldwork, for the comparisons. Women
    have net out-migration and men net in-migration (a negative women's ratio), so the run has
    emigrants and immigrants; with a positive ratio, women arrive too."""
    from popsims import observation as O
    p = base_params(n)
    p["nu"] = ref_mig.nu_schedule(level, 23.0, 0.3, women, n)
    K0 = demog.initial_population(p, size, "stable")
    res = demog.run_replicates(p, K0, years // n, 1, seed, keep=(0,))
    micro = res["micro"][0]
    H = O.horizon_years(res["counts"][0], n)
    times = O.event_times(micro)
    obs = O.observe(times, micro, H, O.fieldwork_seed(seed, 0), found=(0.8, 0.95))
    return p, res, micro, H, times, obs


def load_reference(name):
    """A module from tests/reference/ by file (the app has modules of the same name)."""
    path = pathlib.Path(__file__).resolve().parent / "reference" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(f"reference_{name}", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def demog_hdss():
    from popsims.rust import hdss
    return hdss


@pytest.mark.parametrize("n", [1, 5])
def test_rates_and_counts_match_the_python(n):
    """Given the same times and fieldwork, the rates and counts agree to 1e-12."""
    from popsims import observation as O
    ref = load_reference("observation")
    p, res, micro, H, times, obs = observed_run(n)
    assert O.horizon_years(res["counts"][0], n) == ref.horizon_years(res["counts"][0], n)
    got, want = O.rates(times, obs, micro, p, H), ref.rates(times, obs, micro, p, H)
    for k in ("true", "obs"):
        for col in ("E", "D", "B", "mx", "fx"):
            np.testing.assert_allclose(got[k][col], want[k][col], rtol=RTOL, atol=1e-12,
                                       equal_nan=True)
    for a, b in zip(O.population_over_time(times, obs, H), ref.population_over_time(times, obs, H)):
        assert np.array_equal(a, b)


def two_sample_z(a, b):
    """The z-score of the difference in means of two samples."""
    return (a.mean() - b.mean()) / np.sqrt(a.var(ddof=1) / len(a) + b.var(ddof=1) / len(b))


def time_stats(micro, n):
    """Summaries of one run's exact times (the run draws them; until 2026-12-09 a separate step
    dated the run's events afterwards)."""
    t = dict(birth=micro["t_birth"], entry=micro["t_entry"], exit=micro["t_exit"])
    b, ei, xi = micro["birth"], micro["entry_int"], micro["exit_int"]
    initial = micro["entry"] == 0
    born = micro["entry"] == 1
    died = micro["exit"] == 1
    emig = micro["exit"] == 2
    arrived = (micro["entry"] == 2) & (b != ei)
    young = died & (t["exit"] - t["birth"] < 5.0)
    mom = micro["mother"]
    mean = lambda x: np.mean(x) if len(x) else np.nan         # noqa: E731
    return {
        "initial: age within group": np.mean((b[initial] + 1) * n - t["birth"][initial]),
        "births: offset in step": np.mean(t["birth"][born] - b[born] * n),
        "births: distance from mid-step": np.mean(np.abs(t["birth"][born] % n - n / 2)),
        "births: mother's age": np.mean(t["birth"][born] - t["birth"][mom[born]]),
        "deaths: offset in step": np.mean(t["exit"][died] - xi[died] * n),
        "deaths: age": np.mean(t["exit"][died] - t["birth"][died]),
        "deaths under 5: distance from mid-step": np.mean(np.abs(t["exit"][young] % n - n / 2)),
        "emigrations: offset in step": mean(t["exit"][emig] - xi[emig] * n),
        "arrivals: offset in step": mean(t["entry"][arrived] - ei[arrived] * n),
        "arrivals: age": mean(t["entry"][arrived] - t["birth"][arrived]),
    }


def both_runs(n, women, reps, size=1500, years=30, level=8.0):
    """`reps` runs by each implementation (different random numbers), with their records."""
    import stochastic as ref_sto
    p = base_params(n)
    p["nu"] = ref_mig.nu_schedule(level, 23.0, 0.3, women, n)
    K0 = demog.initial_population(p, size, "stable")
    keep = tuple(range(reps))
    rs = demog.run_replicates(p, K0, years // n, reps, 21, keep=keep)
    py = ref_sto.run_replicates(p, K0, years // n, reps, 21, keep=keep)
    return p, [rs["micro"][i] for i in keep], [py["micro"][i] for i in keep]


@pytest.mark.parametrize("n", [1, 5])
@pytest.mark.parametrize("women", [-0.8, 0.8])
def test_run_times_match_the_python_in_distribution(n, women):
    """40 runs by each implementation: every summary of the exact times agrees as a two-sample
    z-score. Women leaving and men arriving, then women arriving too."""
    _, rs, py = both_runs(n, women, 40)
    a = [time_stats(m, n) for m in rs]
    b = [time_stats(m, n) for m in py]
    seen = set()
    for k in a[0]:
        x, y = (np.array([s[k] for s in v], float) for v in (a, b))
        if np.all(np.isnan(x)) and np.all(np.isnan(y)):
            continue                                    # nobody of that kind in these runs
        assert np.all(np.isfinite(x)) and np.all(np.isfinite(y)), k
        seen.add(k)
        z = two_sample_z(x, y)
        assert abs(z) < 4.5, (k, x.mean(), y.mean(), z)
    # with women arriving too, nobody leaves
    assert seen == set(a[0]) - ({"emigrations: offset in step"} if women > 0 else set())


def by_exact_age(micro, p, H):
    """Deaths, the deaths expected, births and the births expected (the input rates times the
    time lived at each age), by n-year age group, in one run."""
    ref = load_reference("observation")
    n, G = p["n"], len(p["fx"])
    mx, fx = np.asarray(p["mx"], float), np.asarray(p["fx"], float)
    bt, start = micro["t_birth"], micro["t_entry"]
    end = np.where(np.isfinite(micro["t_exit"]), micro["t_exit"], H)
    want_d, want_b, deaths = 0.0, 0.0, np.zeros(G)
    for s in (0, 1):
        sel = micro["sex"] == s
        E = ref.exposure_by_age(bt[sel], start[sel], end[sel], n, G)
        want_d = want_d + E * mx[s]
        if s == 0:
            want_b = E * fx
        d = sel & (micro["exit"] == 1)
        deaths += np.bincount(ref._group(micro["t_exit"][d] - bt[d], n, G), minlength=G)
    kid = np.flatnonzero((micro["entry"] == 1) & (micro["mother"] >= 0))
    births = np.bincount(ref._group(bt[kid] - bt[micro["mother"][kid]], n, G), minlength=G)
    return deaths, want_d, births, want_b


@pytest.mark.parametrize("n", [1, 5])
def test_rates_by_exact_age_are_the_inputs_in_both(n):
    """In 25 runs by each implementation, deaths and births by exact age (five-year groups, to
    80) agree with the input rates times the time lived at each age (a z-score each), and the
    two implementations' rates agree with each other."""
    p, rs, py = both_runs(n, -0.8, 25)
    k = 5 // n                                     # five-year groups, whatever the width
    five = lambda x: np.add.reduceat(x[:80 // n], np.arange(0, 80 // n, k))  # noqa: E731
    per_run = {}
    for name, runs in (("rust", rs), ("python", py)):
        sums = np.zeros((4, 16))
        rows = []
        for m in runs:
            parts = np.array([five(x) for x in by_exact_age(m, p, 30.0)])
            sums += parts
            with np.errstate(divide="ignore", invalid="ignore"):
                rows.append(np.concatenate([parts[0] / parts[1], parts[2] / parts[3]]))
        for what, (got, want) in (("deaths", sums[0:2]), ("births", sums[2:4])):
            ok = want > 20
            assert ok.sum() >= 6, (name, what)
            z = (got[ok] - want[ok]) / np.sqrt(want[ok])
            assert np.all(np.abs(z) < 4.5), (name, what, np.round(z, 2))
        per_run[name] = np.array(rows)
    a, b = per_run["rust"], per_run["python"]
    ok = np.all(np.isfinite(a), 0) & np.all(np.isfinite(b), 0)
    se = np.sqrt(a.var(0, ddof=1) / len(a) + b.var(0, ddof=1) / len(b))
    ok &= se > 0
    z = (a.mean(0) - b.mean(0))[ok] / se[ok]
    assert ok.sum() >= 12 and np.all(np.abs(z) < 4.5), z


def fieldwork_stats(ob):
    return {
        "registered": ob["registered"].sum(),
        "registered from birth": ob["from_birth"].sum(),
        "deaths recorded": ob["death_known"].sum(),
        "departures recorded": ob["move_known"].sum(),
        "observed years": np.nansum(ob["obs_end"] - ob["obs_start"]) / 365.25,
        "visits": len(ob["visits"]["pid"]),
        "found": ob["rounds"]["found"].sum(),
    }


@pytest.mark.parametrize("n", [1, 5])
@pytest.mark.parametrize("women", [-0.8, 0.8])
def test_fieldwork_matches_the_python_in_distribution(n, women):
    """One run, observed 25 times by each implementation (different random numbers): every
    summary of the fieldwork agrees as a two-sample z-score."""
    from popsims import observation as O
    ref = load_reference("observation")
    reps = 25
    p, res, micro, H, times, _ = observed_run(n, size=1500, years=30, women=women)
    seeds = range(100, 100 + reps)
    rs = [fieldwork_stats(O.observe(times, micro, H, s, found=(0.8, 0.95))) for s in seeds]
    py = [fieldwork_stats(ref.observe(times, micro, H, np.random.default_rng(s),
                                      found=(0.8, 0.95))) for s in seeds]
    seen = set()
    for k in rs[0]:
        a, b = (np.array([s[k] for s in v], float) for v in (rs, py))
        if np.all(a == 0) and np.all(b == 0):
            continue                                    # nobody of that kind in this run
        seen.add(k)
        z = two_sample_z(a, b)
        assert abs(z) < 4.5, (k, a.mean(), b.mean(), z)
    # the run with women arriving has nobody leaving
    assert seen == set(rs[0]) - ({"departures recorded"} if women > 0 else set())
