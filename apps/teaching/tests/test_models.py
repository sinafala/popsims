import numpy as np
import pytest

from popsims import exporters, inputs
import schedules
from popsims.mystery import mystery_spec
from params import base_params, svd_params, with_migration
from popsims.rust import demog

life_table = demog.life_table


def test_constant_hazard_life_table():
    lt = life_table(np.full(21, 0.02), 5)
    assert lt["ex"][0] == pytest.approx(50.0, abs=1e-9)
    assert lt["ax"][0] == pytest.approx(1 / 0.02 - 5 * np.exp(-0.1) / (1 - np.exp(-0.1)))


@pytest.mark.parametrize("n", [1, 5])
@pytest.mark.parametrize("e0", [30.0, 55.0, 80.0])
def test_mortality_hits_target_e0(n, e0):
    mx = schedules.mx_for_e0(e0, n)
    assert life_table(mx, n)["ex"][0] == pytest.approx(e0, abs=1e-5)
    assert np.all(mx > 0)


@pytest.mark.parametrize("n", [1, 5])
def test_fertility_tfr_and_mean_age(n):
    fx = schedules.fx_beta(4.2, 29.0, 6.0, n)
    ages = schedules.age_groups(n)
    assert n * fx.sum() == pytest.approx(4.2, rel=1e-12)
    mac = np.sum((ages + n / 2) * fx) / fx.sum()
    assert mac == pytest.approx(29.0, abs=0.15)
    assert fx[ages < 15].sum() == 0 and fx[ages >= 50].sum() == 0


@pytest.mark.parametrize("n", [1, 5])
def test_stable_population_grows_at_lambda(n):
    p = base_params(n)
    st = demog.stable(p)
    out = demog.project(p, st["dist"] * 1e6, 3)
    ratio = out["K"][1] / out["K"][0]
    assert np.allclose(ratio, st["lam"], rtol=1e-9)
    assert demog.summary(p)["r"] == pytest.approx(st["r"])


def test_projection_matrix_matches_project():
    p = base_params(5)
    K0 = demog.initial_population(p, 10_000, "rect").astype(float)
    A = demog.projection_matrix(p)
    out = demog.project(p, K0, 6)
    v = K0.ravel()
    for _k in range(6):
        v = A @ v
    assert np.allclose(out["K"][6].ravel(), v)


def test_zero_fertility_no_births():
    p = base_params(5, tfr=0.0001)
    p["fx"][:] = 0.0
    out = demog.project(p, demog.initial_population(p, 1000, "rect").astype(float), 5)
    assert out["births"].sum() == 0
    assert np.all(np.diff(out["K"].sum(axis=(1, 2))) < 0)


def test_nrr_one_means_zero_growth():
    p = base_params(5, tfr=2.1)
    s = demog.summary(p)
    # scale fertility so NRR is exactly 1 -> r = 0
    p["fx"] = p["fx"] / s["nrr"]
    assert demog.summary(p)["r"] == pytest.approx(0.0, abs=1e-6)


@pytest.mark.parametrize("n", [1, 5])
def test_stochastic_mean_equals_ccpm(n):
    p = base_params(n)
    K0 = demog.initial_population(p, 2000, "rect")
    steps = 40 // n
    det = demog.project(p, K0.astype(float), steps)["K"]
    res = demog.run_replicates(p, K0, steps, reps=300, seed=12345, keep=())
    tot = res["counts"].sum(axis=(2, 3))                       # (reps, steps+1)
    z = (tot.mean(0) - det.sum(axis=(1, 2))) / (tot.std(0, ddof=1) / np.sqrt(300) + 1e-12)
    assert np.all(np.abs(z[1:]) < 4.0), z
    # cell level: z-scores should look standard normal
    m = res["counts"].mean(0)[1:]
    se = res["counts"].std(0, ddof=1)[1:] / np.sqrt(300)
    ok = se > 0
    zc = (m[ok] - det[1:][ok]) / se[ok]
    assert np.mean(np.abs(zc) > 3) < 0.02


def test_microdata_reproduces_counts():
    p = with_migration(base_params(5), level=8.0)
    K0 = demog.initial_population(p, 500, "stable")
    res = demog.run_replicates(p, K0, 10, reps=1, seed=7, keep=(0,))
    mic = res["micro"][0]
    G = len(p["ages"])
    for k in range(11):
        # present at time k: entered before interval k, and not left before interval k
        entered = np.where(mic["entry"] == demog.INITIAL, -1, mic["entry_int"]) < k
        present = entered & ((mic["exit"] == demog.ALIVE) | (mic["exit_int"] >= k))
        g = np.minimum(k - 1 - mic["birth"][present], G - 1)
        cnt = np.zeros((2, G))
        np.add.at(cnt, (mic["sex"][present], g), 1)
        assert np.array_equal(cnt, res["counts"][0, k])
    born = mic["entry"] == demog.BORN
    assert born.sum() == res["births"][0].sum()
    assert (mic["entry"] == demog.IMMIGRATED).sum() == res["immigrants"][0].sum()
    assert (mic["exit"] == demog.DIED).sum() == res["deaths"][0].sum()
    # every newborn's mother is a woman of reproductive age at the time
    moms = mic["mother"][born]
    assert np.all(mic["sex"][moms] == 0)
    age_grp = mic["birth"][born] - 1 - mic["birth"][moms]
    ages = p["ages"][np.minimum(np.maximum(age_grp, 0), G - 1)]
    assert ages.min() >= 10 and ages.max() <= 50


def test_reproducible_seed():
    p = base_params(5)
    K0 = demog.initial_population(p, 300, "stable")
    a = demog.run_replicates(p, K0, 5, 3, seed=99)
    b = demog.run_replicates(p, K0, 5, 3, seed=99)
    assert np.array_equal(a["counts"], b["counts"])


def test_mystery_is_deterministic():
    assert mystery_spec("Class 1") == mystery_spec("class 1")
    assert mystery_spec("a") != mystery_spec("b")
    p = svd_params(5, **mystery_spec("demo"))
    assert np.isfinite(demog.summary(p)["r"])


@pytest.mark.parametrize("n", [1, 5])
def test_svd_params_tfr_and_e0(n):
    p = svd_params(n, 3.5, 0.0, 0.0, 0.0, 0.0, 0.0, 1.05)
    s = demog.summary(p)
    assert s["tfr"] == pytest.approx(3.5, rel=1e-12)
    e1 = life_table(demog.svd_mx_single([0, 0, 0])[0], 1)["ex"][0]
    assert abs(s["e0_f"] - e1) < 0.6          # 5-year aggregation changes e0 only slightly
    assert 60 < s["e0_f"] < 80 and s["e0_m"] < s["e0_f"]


def test_svd_level_and_timing_monotone():
    e0 = [demog.summary(svd_params(5, 3, 0, 0, z, 0, 0, 1.05))["e0_f"]
          for z in (-1.5, 0, 1.5)]
    assert e0[0] < e0[1] < e0[2]              # component 1: higher weight, lower mortality
    mac = [demog.summary(svd_params(1, 3, z, 0, 0, 0, 0, 1.05))["mac"]
           for z in (-1.5, 0, 1.5)]
    assert mac[0] < mac[1] < mac[2]           # fertility component 2: older childbearing


def test_upload_roundtrip():
    p = base_params(5)
    q = schedules.params_from_table(p["ages"], p["mx"][0], p["mx"][1], p["fx"], p["srb"])
    assert q["n"] == 5
    assert demog.summary(q)["r"] == pytest.approx(demog.summary(p)["r"])


def test_read_schedule_csv():
    p = base_params(5)
    rows = ["age,mx_female,mx_male,fx,srb"] + [
        f"{int(a)},{p['mx'][0][i]},{p['mx'][1][i]},{p['fx'][i]},1.06" for i, a in enumerate(p["ages"])]
    q = schedules.read_schedule_csv("﻿" + "\n".join(rows), default_srb=1.05)
    assert q["srb"] == 1.06 and q["n"] == 5
    assert np.allclose(q["mx"], p["mx"]) and np.allclose(q["fx"], p["fx"])
    with pytest.raises(ValueError):
        schedules.read_schedule_csv("age,mx_female\n0,0.1\n", 1.05)


@pytest.mark.parametrize("level", [-15.0, 12.0])
@pytest.mark.parametrize("n", [1, 5])
def test_stochastic_mean_is_the_ccpm_with_migration(n, level):
    """The mean of 300 runs is the projection, within its own approximation: the counts and the
    births within chance (z-scores under 4). The projection counts moves among survivors, as if
    death came first and the move second; in a run they compete, so the run has a little more
    migration and correspondingly fewer or more deaths. Over 4,000 runs the net migrants were 2.4%
    more with 5-year steps and 0.4% with 1-year steps, the deaths 0.3% and 0.1% off, with 15 per
    1,000 leaving or 12 arriving (docs/design/scripts/exact-dates/flows-2026-12-09.txt); here
    chance plus 4% and 1% is allowed."""
    p = with_migration(base_params(n), level=level, ratio=0.8)
    K0 = demog.initial_population(p, 2000, "rect")
    steps = 30 // n
    det = demog.project(p, K0.astype(float), steps)
    res = demog.run_replicates(p, K0, steps, reps=300, seed=2024, keep=())
    for key, dkey, share in (("counts", "K", 0.0), ("netmig", "netmig", 0.04),
                             ("births", "births", 0.0), ("deaths", "deaths", 0.01)):
        s_tot = res[key].reshape(300, res[key].shape[1], -1).sum(-1)
        d_tot = det[dkey].reshape(det[dkey].shape[0], -1).sum(-1)
        se = s_tot.std(0, ddof=1) / np.sqrt(300) + 1e-12
        off = np.maximum(np.abs(s_tot.mean(0) - d_tot) - share * np.abs(d_tot), 0.0)
        z = off / se
        assert np.all(z[se > 1e-9] < 4.0), (key, z)


def test_ccpm_accounting_and_measures():
    p = with_migration(base_params(5), level=-10.0)
    K0 = demog.initial_population(p, 10_000, "rect").astype(float)
    d = demog.project(p, K0, 8)
    tot = d["K"].sum(axis=(1, 2))
    flow = d["births"].sum(1) - d["deaths"].sum(1) + d["netmig"].sum(1)
    assert np.allclose(np.diff(tot), flow)
    m = demog.measures(d["K"], d["births"], d["births_age"], d["deaths"], d["netmig"], 5, p["ages"])
    assert np.allclose(m["tfr"], demog.summary(p)["tfr"])     # CCPM recovers the input TFR exactly
    assert np.all(m["cnmr"] < 0)


def test_no_migration_is_closed_model():
    p = base_params(5)
    q = with_migration(p, level=0.0)
    assert np.allclose(demog.projection_matrix(p), demog.projection_matrix(q))
    assert demog.summary(q)["r_mig"] == pytest.approx(demog.summary(q)["r"])


def test_migration_raises_growth():
    p = base_params(5)
    assert (demog.summary(with_migration(p, 10.0))["r_mig"] > demog.summary(p)["r"]
            > demog.summary(with_migration(p, -10.0))["r_mig"])


@pytest.mark.parametrize("n", [1, 5])
def test_nudges(n):
    p = with_migration(base_params(n), level=5.0)
    k_mx = np.zeros((2, inputs.N5), int)
    k_fx = np.zeros(inputs.N5, int)
    k_nu = np.zeros((2, inputs.N5), int)
    k_mx[0, 0] = 2
    k_fx[5] = 1          # ages 25-29
    k_nu[1, 20] = 3      # 100+: out-migration up by 3 per 1,000
    q = inputs.apply_nudges(p, k_mx, k_fx, k_out=k_nu)
    idx = inputs.nudge_index(n)
    assert np.allclose(q["mx"][0][idx == 0], p["mx"][0][idx == 0] * 1.21)
    assert np.allclose(q["mx"][1], p["mx"][1])
    assert demog.summary(q)["tfr"] == pytest.approx(demog.summary(p)["tfr"] + 5 * 0.01)
    assert np.allclose(q["nu"][1][idx == 20], p["nu"][1][idx == 20] - 0.003)
    assert np.allclose(q["inr"] - q["out"], q["nu"])
    k_in = np.zeros((2, inputs.N5), int)
    k_in[0, 4] = -100                      # in-migration cannot go below zero
    r = inputs.apply_nudges(p, k_mx, k_fx, k_in=k_in)
    assert np.all(r["inr"] >= 0) and np.all(r["inr"][0][idx == 4] == 0)


def test_legacy_net_migration_upload():
    text = "age,nu_female,nu_male\n0,0.002,-0.003\n50,0,0\n"
    up = inputs.read_upload(text, "migration", 5)
    assert np.allclose(up["in_female"][:10], 0.002) and np.allclose(up["out_male"][:10], 0.003)
    assert np.allclose(up["nu_male"][:10], -0.003)


@pytest.mark.parametrize("n", [1, 5])
def test_fertility_upload_ages_not_listed_get_zero(n):
    """A fertility file's last row covers its own group only (review 2026-12-06: a 15-49 file
    ran on to age 99, so TFR 3.30 was read as 3.80), whatever the projection's width."""
    text = "age,fx\n15,0.05\n20,0.15\n25,0.16\n30,0.13\n35,0.10\n40,0.06\n45,0.01\n"
    up = inputs.read_upload(text, "fertility", n)
    ages = demog.age_groups(n)
    assert n * up["fx"].sum() == pytest.approx(3.30)
    assert np.all(up["fx"][(ages < 15) | (ages >= 50)] == 0)
    # single-year rows: the last row is one year wide
    one = inputs.read_upload("age,fx\n20,0.1\n21,0.2\n", "fertility", 1)
    assert one["fx"].sum() == pytest.approx(0.3)
    # mortality's last row is the open group and does run on
    mx = inputs.read_upload("age,mx_female,mx_male\n0,0.05,0.05\n60,0.03,0.04\n", "mortality", n)
    assert mx["mx_female"][-1] == pytest.approx(0.03)


def test_upload_messages_and_separators():
    """Problems are named by row and column; semicolon files with decimal commas are read."""
    with pytest.raises(ValueError, match="row 2, column fx: 'abc' is not a number"):
        inputs.read_upload("age,fx\n15,0.1\n20,abc\n", "fertility", 5)
    with pytest.raises(ValueError, match="row 1, column fx: the cell is empty"):
        inputs.read_upload("age,fx\n15,\n", "fertility", 5)
    with pytest.raises(ValueError, match="missing column"):
        inputs.read_upload("x,y\n1,2\n", "fertility", 5)
    semi = inputs.read_upload("age;fx\n15;0,05\n20;0,15\n", "fertility", 5)
    comma = inputs.read_upload("age,fx\n15,0.05\n20,0.15\n", "fertility", 5)
    assert np.array_equal(semi["fx"], comma["fx"])


@pytest.mark.parametrize("kind", ["fertility", "mortality", "migration"])
@pytest.mark.parametrize("n_in,n_out", [(5, 5), (1, 1), (1, 5), (5, 1)])
def test_upload_roundtrip_and_conversion(kind, n_in, n_out):
    p = with_migration(base_params(n_in), level=6.0)
    text = inputs.schedule_csv(kind, p)
    up = inputs.read_upload(text, kind, n_out)
    if n_in == n_out:
        key = {"fertility": ["fx"], "mortality": ["mx_female", "mx_male"],
               "migration": ["nu_female", "nu_male", "out_female", "in_male"]}[kind]
        o, i = inputs.migration_split(p)
        src = {"fx": p["fx"], "mx_female": p["mx"][0], "mx_male": p["mx"][1],
               "nu_female": p["nu"][0], "nu_male": p["nu"][1], "out_female": o[0],
               "in_male": i[1]}
        for k in key:
            assert np.allclose(up[k], src[k])
    elif kind == "fertility":
        assert n_out * up["fx"].sum() == pytest.approx(n_in * p["fx"].sum())
    elif kind == "mortality" and n_in == 5:
        # 5-year constant hazards expanded to single years give the same life expectancy
        assert life_table(up["mx_female"], 1)["ex"][0] == pytest.approx(
            life_table(p["mx"][0], 5)["ex"][0], abs=1e-6)


def test_exporters_roundtrip(tmp_path):
    tab = (["a", "b", "c"], [[1, 2.5, "x"], [2, float("nan"), "y"], [3, np.float64(1e-9), None]])
    assert exporters.to_csv(tab).splitlines()[2] == "2,,y"
    assert exporters.to_fixed_width(tab).splitlines()[0].split() == ["a", "b", "c"]
    import json
    assert json.loads(exporters.to_json({"t": tab}))["t"][1]["b"] is None
    data = exporters.to_xlsx({"Summary": tab, "Other: [x]": tab})
    path = tmp_path / "t.xlsx"
    path.write_bytes(data)
    openpyxl = pytest.importorskip("openpyxl")
    wb = openpyxl.load_workbook(path)
    assert wb.sheetnames[0] == "Summary"
    ws = wb["Summary"]
    assert [c.value for c in ws[1]] == ["a", "b", "c"]
    assert ws["B2"].value == 2.5 and ws["B3"].value is None and ws["C2"].value == "x"
