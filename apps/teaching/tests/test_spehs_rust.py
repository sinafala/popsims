"""The SPEHS engine through `spehs_rs.spehs` (engines/rust/crates/py/src/spehs.rs): a run's
tables and yearly series agree with each other, and each of the tab's options does what it
says."""

import pathlib

import numpy as np
import pytest

from popsims.rust import demog
import spehs_rs

# the app's copy of the engine data (identical to engines/data: test_spehs_vendored.py)
ENGINES = pathlib.Path(__file__).resolve().parents[1] / "app" / "engine_data"
PARAMS = {"v0.1": ENGINES / "access2004" / "params", "v0.3": ENGINES / "v0.3" / "params"}
# each model's starting population, as the adapter chooses it (spehs_rust.START): v0.3's own
# (engines/data/v0.3/README.md: 2,524 people in 546 households), the Access one for v0.1
# (2,501 people in 410 households)
START = {"v0.1": ENGINES / "access2004" / "start1800", "v0.3": ENGINES / "v0.3" / "start1800"}


def run(model="v0.3", **kw):
    return spehs_rs.spehs.simulate(str(PARAMS[model]), str(START[model]), model=model, **kw)


def test_tables_and_series_agree():
    out, inr = demog.migration_rates(20.0, 16.0, 23.0, 0.3, 1.0, 5)
    r = run(years=10, seed=3, migration=(5, out, inr))
    s, t = r.series(), r.tables()
    L = t["lives"]
    end = r.t0 + r.months
    alive = np.isnan(L["dod"])
    assert s["residents"][-1] == int((alive & (L["status"] == 0)).sum())
    assert s["away"][-1] == int((alive & (L["status"] == 1)).sum())
    assert s["households"][-1] == int((t["households"]["size"] > 0).sum())
    assert s["residents"][0] == 2524 and s["households"][0] == 546
    assert len(s["month"]) == 11 and s["month"][-1] == end
    # every living resident has a household, nobody else
    assert np.all((L["hh"] > 0) == (alive & (L["status"] == 0)))
    # causes are recorded for deaths in the run only, AIDS only for the infected
    died = ~alive & (L["dod"] >= r.t0)
    assert np.all((L["cause"] > 0) == died)
    assert np.all(~np.isnan(L["doi"][L["cause"] == 2]))
    # event times fall in their month
    e = t["events"]
    assert np.all((e["time"] >= e["month"]) & (e["time"] <= e["month"] + 1))
    # partners and parents are lives
    ids = set(L["id"].tolist())
    assert set(t["unions"]["male"].tolist()) <= ids | {0}
    assert set(L["mother"][L["mother"] > 0].tolist()) <= ids


def test_seed_prevalence_and_random_incidence():
    shares = []
    for seed in range(1, 9):
        r = run(years=0, seed=seed, seed_prevalence=0.2, random_incidence=False)
        s = r.series()
        shares.append(s["hiv_15_49"][0] / s["adults_15_49"][0])
    assert np.mean(shares) == pytest.approx(0.2, abs=0.02)
    # no seed and no random incidence: no HIV at all
    r = run(years=5, seed=1, seed_prevalence=0.0, random_incidence=False)
    assert r.series()["hiv_all"][-1] == 0 and r.seeded == 0


def _start(rule, seeds=range(1, 41)):
    """The people infected at the start, over many runs: (sex, age in years, months since
    infection, died of AIDS within a year), and the people aged 15-49 by sex and age."""
    out, everyone = [], []
    for seed in seeds:
        r = run(years=1, seed=seed, seed_prevalence=0.1, random_incidence=False, seed_rule=rule)
        L, t0 = r.tables()["lives"], r.t0
        age = (t0 - L["dob"]) / 12
        a = (age >= 15) & (age < 50) & ~(L["dod"] < t0)
        everyone.append(np.stack([L["sex"][a], age[a]]))
        k = a & (L["doi"] < t0)
        out.append(np.stack([L["sex"][k], age[k], t0 - L["doi"][k],
                             (L["cause"][k] == 2) & (L["dod"][k] < t0 + 12)]))
    return np.hstack(out), np.hstack(everyone)


def test_hiv_at_the_start_is_like_the_settled_epidemic():
    """The rule "epidemic" (2026-12-22): about 10.2 to 11.1% of the infected die of AIDS within a
    year, as in the model's own epidemic after 20 to 40 years (docs/simulators/scripts,
    seed_incidence-*.txt); "even", the rule until 1.2.0, gives 13.5%."""
    (sex, age, months, dies), (_, ages) = _start("epidemic")
    assert np.all(months >= 1) and np.all(months <= np.maximum((age - 15) * 12, 1) + 1e-9)
    assert months.max() < 150                       # nobody lives longer with HIV
    assert len(age) / len(ages) == pytest.approx(0.1, abs=0.006)
    assert dies.mean() == pytest.approx(0.107, abs=0.016)
    assert months.mean() / 12 == pytest.approx(4.2, abs=0.2)
    share = [np.mean((age >= a) & (age < a + 5)) * len(age)
             / np.sum((ages >= a) & (ages < a + 5)) for a in (15, 30, 45)]
    assert share[0] < 0.05 and share[1] > 0.12 and share[2] < 0.09
    (_, _, old, dies_old), _ = _start("even")
    assert dies_old.mean() > 0.12 and old.max() == 120
    with pytest.raises(ValueError, match="seed_rule"):
        run(years=0, seed_prevalence=0.1, seed_rule="survival")


def test_the_two_engines_start_hiv_alike():
    """The Python engine's settled epidemic is the Rust's: the same table, and the same share
    infected and time since infection."""
    init = pytest.importorskip("spehs.init", reason="no Python engine (the public repository)")
    params = pytest.importorskip("spehs.params")
    assert np.array_equal(params.SEED_INCIDENCE, spehs_rs.spehs.SEED_INCIDENCE)
    prevalence, sums = init.settled_epidemic(params.corrected())
    (sex, age, months, _), (all_sex, all_age) = _start("epidemic")
    a, all_a = (np.floor((x - 15) * 12 + 1e-9).astype(int) for x in (age, all_age))
    chance = prevalence[all_sex.astype(int), all_a]
    chance *= 0.1 / chance.mean()
    for s in (0, 1):
        for lo in range(15, 50, 5):
            k = (all_sex == s) & (all_age >= lo) & (all_age < lo + 5)
            seen = np.sum((sex == s) & (age >= lo) & (age < lo + 5))
            want, var = chance[k].sum(), (chance[k] * (1 - chance[k])).sum()
            assert abs(seen - want) < 4 * var ** 0.5, (s, lo, seen, want)
    w = np.diff(sums[sex.astype(int), a], axis=1)
    w /= w.sum(axis=1, keepdims=True)
    m = np.arange(1, w.shape[1] + 1)
    mean = w @ m
    sd = np.sqrt((w @ m**2 - mean**2).sum())
    assert abs(months.sum() - mean.sum()) < 4 * sd


def test_migration_on_and_off():
    out, inr = demog.migration_rates(30.0, 20.0, 23.0, 0.3, 1.0, 5)
    with_mig = run(years=5, seed=2, migration=(5, out, inr)).series()
    without = run(years=5, seed=2).series()
    assert with_mig["away"][-1] > 0 and np.all(without["away"] == 0)


def test_background_mortality_override():
    low = np.full((2, 21), 0.002)
    high = np.full((2, 21), 0.05)
    deaths = {}
    for name, mx in (("low", low), ("high", high)):
        L = run(years=5, seed=4, random_incidence=False, background=(5, mx)).tables()["lives"]
        deaths[name] = int((L["dod"] >= 1800).sum())
    assert deaths["high"] > 5 * deaths["low"]


def test_scale_copies_the_start():
    r = run(years=0, scale=2)
    assert r.series()["residents"][0] == 5048 and r.series()["households"][0] == 1092
    r = run("v0.1", years=0, scale=2)
    assert r.series()["residents"][0] == 5002 and r.series()["households"][0] == 820
    with pytest.raises(ValueError):
        run(years=0, scale=0)


def test_the_adapter_starts_each_model_from_its_own_population():
    from popsims import spehs_rust
    assert {m: (ENGINES / d) for m, d in spehs_rust.START.items() if m in START} == START
    for model, people, households in (("v0.3", 2524, 546), ("v0.1", 2501, 410)):
        pop = spehs_rust.simulate(model, years=0, seed=1)
        assert pop.p.state_dir == START[model]
        assert pop.series[0]["residents"] == people
        assert pop.series[0]["households"] == households


def test_the_v03_start_is_in_the_models_steady_state():
    """What the v0.3 starting population is for (engines/data/v0.3/README.md): no affairs left
    over from another model, no pregnant girls under 13, no HIV, nobody away."""
    r = run(years=1, seed=1, random_incidence=False)
    s, t = r.series(), r.tables()
    L, F = t["lives"], t["fertility_events"]
    assert s["current_marriages"][0] == 437 and s["current_affairs"][0] == 98
    assert s["hiv_all"][0] == 0 and s["away"][0] == 0
    # affairs at the start and a year on are alike (from the Access start: 347, then about 230)
    assert 0.6 < s["current_affairs"][1] / s["current_affairs"][0] < 1.6
    # nobody under 13 is pregnant at the start: no birth in the first 9 months to a girl who
    # was under 13 at the start
    born = (L["dob"] >= r.t0) & (L["dob"] < r.t0 + 9) & (L["mother"] > 0)
    mothers_dob = L["dob"][np.searchsorted(L["id"], L["mother"][born])]
    assert born.sum() > 50 and (r.t0 - mothers_dob).min() >= 13 * 12
    assert len(F["id"]) > 18172          # the start's fertility events, and the year's
