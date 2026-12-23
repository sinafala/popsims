"""Guided examples: on each tab, a few steps that set the tab's inputs to a prepared state and
explain what the tab then shows (docs/design/help-guides.md; the pattern is the MDMx app's).

A guide is data (`Guide`, `GUIDES`), written here so that the wording is edited in one place. A
step names the inputs it changes, the sub-tab it shows and whether it needs a run (SPEHS,
Scenarios); every other input the guide uses (`Guide.base`) goes back to its default, and
Projection & forecast's guides clear the ▲▼ nudges, so each step is the same whatever the
student did before, and Back replays the step before exactly. Leaving keeps the last step's
inputs.

A text never types a result. Its `{name}`s are filled by the tab's facts (`FACTS`), read from
the same reactive results the tab's outputs draw. Until the browser has sent back the inputs the
step set (and, for a run, until the run the step pressed has finished), the text shows "…", so
it never describes the state before the step.

Running: input updates reach the browser at the session's next flush, so the click on Run is sent
after it (`session.on_flushed`), and the browser clicks after a delay longer than the sliders'
250 ms debounce (GUIDE_JS), so the run uses the step's inputs. A step that needs a run presses
Run only if the last run the guide made used other inputs, or the student has run since."""

from dataclasses import dataclass, field

import numpy as np
from shiny import reactive, render, ui
from shiny.types import SilentCancelOutputException, SilentException

import fertility_view
import nuptiality_view
from popsims import page_inputs, paths
from popsims import scenarios as SC
import spehs_inputs
import spehs_tab
import structure_view
from popsims import yearly
from common import PF, PS, num
from popsims.rust import demog


@dataclass(frozen=True)
class Step:
    """One step: its `title`, its `text` (Markdown; `{name}`s filled by the tab's facts), the
    inputs it changes from their defaults (`set`), the sub-tab it shows (`show`, a tab of the
    tab's navset) and whether its results need a run (`run`: SPEHS and Scenarios)."""

    title: str
    text: str
    set: dict = field(default_factory=dict)
    show: str | None = None
    run: bool = False


@dataclass(frozen=True)
class Guide:
    """A tab's guided example: its `title`, the inputs every step puts back to their defaults
    unless it sets them (`base`), and its `steps`."""

    title: str
    base: tuple
    steps: tuple


# The pages with a guide: key -> (its section and page (common.PAGES), the id of its navset of
# views, its Run button)
TABS = {"fx": ((PF, "Fertility"), None, None), "mx": ((PF, "Mortality"), None, None),
        "nu": ((PF, "Migration"), None, None), "res": ((PF, "Results"), "res_tabs", None),
        "ob": ((PF, "Observation"), "ob_tabs", None),
        "ps": ((PS, "One run"), "ps_tabs", "ps_run"),
        "sc": ((PS, "Scenarios"), "sc_tabs", "sc_run"),
        "sm": ((PS, spehs_inputs.PAGE), None, None)}

# The inputs the guides put back to their defaults, by the part of the app they belong to
SCHEDULES = ("fx_src", "s_tfr", "s_zf2", "s_zf3", "srb", "mx_src", "s_zm1", "s_zm2", "s_zm3",
             "nu_src", "g_out", "g_in", "g_peak", "g_child", "g_ratio", "mystery", "width",
             "fx_time", "mx_time", "nu_time",
             # how each schedule changes when set to Changes: its form, years and end values
             "fx_form", "fx_span", "e_tfr", "e_zf2", "e_zf3", "k_tfr", "k_zf2", "k_zf3",
             "mx_form", "mx_span", "e_zm1", "e_zm2", "e_zm3", "k_zm1", "k_zm2", "k_zm3",
             "nu_form", "nu_span", "e_out", "e_in", "k_out", "k_in",
             # the years projected cap the years of change: without them, a guide started after
             # a short projection would wait for a value the sliders cannot take
             "years")
PROJECTION = ("n0", "init", "reps", "seed", "auto")
RESULTS = ("logy", "rep_show", "pyr_scale", "show_stable")
OBSERVATION = ("ob_rpy", "ob_months", "ob_found", "ob_start", "ob_npeople", "ob_draw", "ob_pid")
SPEHS = ("ps_scale", "ps_years", "ps_seed", "ps_seedprev", "ps_outside",
         "ps_rpy", "ps_months", "ps_found", "ps_start", "ps_sero",
         "ps_consent", "ps_va", "ps_va_sens", "ps_va_spec", "ps_period", "ps_ages")
# SPEHS's own input schedules (spehs_inputs.py): One run and Scenarios read them, and nothing of
# SCHEDULES
SPEHS_INPUTS = ("sm_src", *spehs_inputs.MORT, "sn_src", *spehs_inputs.MIG)
SCENARIOS = ("sc_years", "sc_scale", "sc_reps", "sc_seed",
             "sc_measure", "sc_coh") + tuple(f"sc_{s}_{k}" for s in "ab" for k, *_ in SC.LEVERS)


# ----------------------------------------------------------------------------- the guides

GUIDES = {
    "fx": Guide("the level and timing of fertility", SCHEDULES, (
        Step("The default schedule", (
            "The schedule's **total fertility rate** is {tfr}: a woman who lived through her "
            "childbearing years at these rates would have {tfr} children. The rates peak at "
            "ages {peak}, at {peak_rate} births per 1,000 women a year, and the mean age at "
            "childbearing is {mac} years. With the Mortality page's death rates, the **net "
            "reproduction rate** is {nrr} (daughters per woman), and the population would grow "
            "by {r}% a year in the long run.")),
        Step("A higher level", (
            "The level is now a TFR of {tfr}. The level multiplies every age's rate by the same "
            "number, so the shape does not change: the mean age at childbearing is still {mac} "
            "years. The NRR is {nrr}, and the long-run growth rate {r}% a year."),
            {"s_tfr": 6.0}),
        Step("Later childbearing", (
            "*Timing* (component 2) is now {zf2}: at the same TFR, births move to older ages. "
            "The mean age at childbearing is {mac} years, against {mac0} with Timing at 0, and "
            "{o35}% of births are to women 35 and over, against {o35_0}%. The long-run growth "
            "rate is {r}% a year, against {r0}% with Timing at 0: later births mean longer "
            "generations, so slower growth."),
            {"s_tfr": 6.0, "s_zf2": 2.0}),
        Step("A wider spread", (
            "*Spread* (component 3) is now {zf3}, with Timing back at 0: births spread over more "
            "ages. {u20}% of births are to women under 20 and {o35}% to women 35 and over, "
            "against {u20_0}% and {o35_0}% with Spread at 0. To change one age group by hand, "
            "use the ▲▼ buttons under the plot (each click is ±0.01 births per woman a year). "
            "Leave the guide to keep these settings."),
            {"s_tfr": 6.0, "s_zf3": 1.4}),
    )),
    "mx": Guide("life expectancy and the age pattern of death", SCHEDULES, (
        Step("The default schedule", (
            "Life expectancy at birth (**e₀**) is {e0_f} years for women and {e0_m} for men. Of "
            "1,000 girls born, {q5_f} die before age 5 ({q5_m} of 1,000 boys). The plot's log "
            "scale shows the usual shape: high in infancy, lowest at ages {low}, then rising "
            "steadily with age.")),
        Step("Lower mortality", (
            "*Level* (component 1) is now {zm1}: death rates fall at every age, and e₀ rises to "
            "{e0_f} years for women and {e0_m} for men. {q5_f} girls in 1,000 die before age "
            "5."),
            {"s_zm1": 2.0}),
        Step("Child against adult mortality", (
            "*Child vs. adult* (component 2) is now {zm2}, with the level back at 0. Children "
            "die less: {q5_f} girls in 1,000 die before age 5, against {q5_f0} with the "
            "component at 0. Adults die more: men's e₀ is {e0_m}, against {e0_m0}, and a man of "
            "65 can expect {e65_m} more years, against {e65_m0}. One number such as e₀ hides "
            "very different age patterns."),
            {"s_zm2": -2.0}),
        Step("The life table", (
            "Under the plot is the life table the projection and the forecast use, by age "
            "group: **mx** the "
            "death rate, **qx** the probability of dying in the group, **lx** the share still "
            "alive at its start (radix 1) and **ex** the years still to live. At these rates a "
            "woman of 65 can expect {e65_f} more years and a man {e65_m}. Leave the guide to "
            "keep these settings."),
            {"s_zm2": -2.0}),
    )),
    "nu": Guide("out, in and net migration", SCHEDULES, (
        Step("Equal rates", (
            "Out- and in-migration both peak at ages {peak}, at {out_m} per 1,000 a year (the "
            "slider's peak, averaged over the five-year age group). The projection and the "
            "forecast use the **net** rate, in minus out, "
            "which is zero at every age here: for them the population is closed, and it grows "
            "by {r_mig}% a year, as without migration ({r}%). SPEHS, which has migration "
            "rates of its own, uses both: people leave at the out-rate and others arrive at "
            "the in-rate.")),
        Step("More out than in", (
            "Out-migration now peaks at {out_m} per 1,000, in-migration at {in_m}: the net "
            "rate is negative at every age, and the long-run growth rate falls from {r}% "
            "(without migration) to {r_mig}% a year."),
            {"g_out": 25.0}),
        Step("Women moving less", (
            "Women now move at half the men's rates: out-migration peaks at {out_f} per 1,000 "
            "for women and {out_m} for men. The long-run growth rate is {r_mig}% a year, "
            "against {r_mig_even}% when women move as much as men: births come from women, so "
            "fewer women leaving means faster growth."),
            {"g_out": 25.0, "g_ratio": 0.5}),
        Step("Later moves", (
            "The peak is now at ages {peak}, with women again moving as much as men. The "
            "long-run growth rate is {r_mig}% a year, against {r_mig_23}% with the peak at "
            "{peak0}: people who leave later have had some of their children first. Leave the "
            "guide to keep these settings."),
            {"g_out": 25.0, "g_peak": 30.0}),
    )),
    "res": Guide("the projection and the forecast", SCHEDULES + PROJECTION + RESULTS, (
        Step("One projection, many forecast runs", (
            "The projection (black; the cohort-component method, with no chance) starts with "
            "{n0} people and has {final_det} after {years} years. The {reps} forecast runs "
            "(blue) use the same rates, but each birth, death and move happens by chance to "
            "individuals: they end between {lo} and {hi} people ({lo_ratio} to {hi_ratio} "
            "times the projection's number), {mean} on average."),
            show="Population size"),
        Step("The growth rate settles", (
            "The population now starts with everyone under 10. In the first {n} years the "
            "projection's growth rate is {g_first}% a year: nobody is old enough to have "
            "children. Then the large first cohort has its children, and theirs a generation "
            "later, so growth swings in waves that fade. In the last {n} years it is "
            "{g_last}% a year, close to the long-run rate the schedules imply, {r_mig}%."),
            {"init": "young"}, show="Growth rate"),
        Step("The stable shape", (
            "The population now starts with equal numbers at every age. After {years} years, "
            "the projection's shares by age (black outline) differ from the stable shape the "
            "rates imply (dotted) by at most {gap} percentage points, against {gap0} at the "
            "start. Whatever the start, fixed rates lead to the same shape."),
            {"init": "rect", "show_stable": True, "pyr_scale": "share"}, show="Age pyramid"),
        # inputs that change over the projection, which no guide showed (the UI audit, PF-13
        # and X-15, 2026-12-09)
        Step("Fertility falls", (
            "Fertility now falls in a straight line from a TFR of 6 in year 10 to 2.1 in year "
            "50 (on the Fertility page, **Over the projection** is set to *Changes*). By year "
            "50 the rates imply a long-run growth rate of {r_end}% a year, yet the projection "
            "still grows by {g_50}% a year then: the many people born while fertility was "
            "high are now at the ages of childbearing. That gap is **population momentum**, "
            "and it fades slowly: in the last {n} years the growth rate is {g_last}%, closer "
            "to the long-run rate. The projection ends with {final_det} people."),
            {"s_tfr": 6.0, "fx_time": "changes", "fx_form": "line", "e_tfr": 2.1,
             "fx_span": (10, 50)}, show="Growth rate"),
        Step("A small population", (
            "With {n0} people at the start, chance matters much more. The projection gives "
            "{final_det} people after {years} years; the forecast runs end between {lo} and "
            "{hi}, from {lo_ratio} to {hi_ratio} times the projection's number "
            "({extinct}). Small populations wander more, and can die out. Leave the guide to "
            "keep these settings."),
            {"n0": 50}, show="Population size"),
    )),
    "ob": Guide("what an HDSS records", SCHEDULES + PROJECTION + OBSERVATION, (
        Step("One round a year", (
            "The projection and the forecast now cover {years} years, and a simulated HDSS "
            "watches the first "
            "forecast run: one round a year, three months of fieldwork, finding {found} of "
            "the people living in the area at each visit. Of the {N} people who ever lived "
            "there, {reg}% were registered. {py}% of the time they lived there was observed, "
            "and {deaths}% of their deaths were recorded: time before a person's first visit, "
            "and after their last, is not observed."),
            {"years": 20, "ob_rpy": 1}, show="Coverage"),
        Step("Fewer found", (
            "Each round now finds only {found} of people. {reg}% were still registered in the "
            "end, but only {py}% of the time lived in the area was observed, and {deaths}% of "
            "deaths were recorded: the record is smaller."),
            {"years": 20, "ob_rpy": 1, "ob_found": (50, 60)}, show="Coverage"),
        Step("The rates survive", (
            "Yet the recorded death rate is close to the complete history's: that has "
            "{dt} deaths in {et} person-years, {cdr_t} per 1,000; the record has {do} deaths in "
            "{eo} person-years, {cdr_o} per 1,000. The HDSS loses deaths and time together, "
            "because a death is recorded only for someone it was observing. Dividing the "
            "recorded deaths by everyone's time would make the rate too low: {cdr_wrong} per "
            "1,000."),
            {"years": 20, "ob_rpy": 1, "ob_found": (50, 60)}, show="Death rates"),
        Step("Lives on a Lexis diagram", (
            "Each grey line is one person's life in the area: it rises with age (up) as time "
            "passes (across). Blue is the time the HDSS observed; a dot is a visit that found "
            "the person, a grey open circle one that did not; a cross is a death and an arrow a move "
            "out, black if it was recorded. Shaded bands are the fieldwork. {missed}% of the visits to people living "
            "in the area did not find them."),
            {"years": 20, "ob_rpy": 1, "ob_found": (50, 60)}, show="Lexis diagram"),
        Step("More rounds", (
            "Back to finding {found} of people, now in {rpy} rounds a year: people are found "
            "sooner after they arrive or are born, and seen closer to when they leave or die. "
            "{py}% of the time lived in the area was observed and {deaths}% of deaths were "
            "recorded. Leave the guide to keep these settings."),
            {"years": 20, "ob_rpy": 4}, show="Coverage"),
    )),
    "ps": Guide("the simulator and its record", SPEHS_INPUTS + SPEHS, (
        Step("A run", (
            "SPEHS simulated the Gwembe population month by month for {years} years. It had "
            "{start} people at the start of the record and "
            "{end} at the end; in the area over the record there were {births} births, "
            "{deaths} deaths, {marriages} marriages, {affairs} affairs and {infections} HIV "
            "infections. A simulated HDSS visited its "
            "households in {rpy} rounds a year, with a serosurvey and verbal autopsies."),
            show="Overview", run=True),
        Step("Structure", (
            "On 1 January {year}, {u15}% of people are under 15 and the dependency ratio is "
            "{dep} (people under 15 and 65 and over per 100 aged 15–64). Households have {hh} "
            "people on average, and {with_mother}% of children under 15 live with their "
            "mother. The right-hand pyramid is the HDSS record on that day."),
            show="Structure", run=True),
        Step("HIV and where it came from", (
            "HIV prevalence at ages 15–49 goes from {hiv0}% on 1 January of the first year to "
            "{hiv1}% at the end. Of the {infections} infections, {spouse}% came from a spouse, "
            "{affair}% from an affair partner, {mother}% from a mother at birth and {outside}% "
            "from outside the population. The HDSS records none of this: a serosurvey sees "
            "only who tests positive."),
            show="HIV", run=True),
        Step("Marriage, against Gwembe", (
            "On 1 January {year}, {married}% of women 15–49 are married, and {married2024}% of "
            "women 20–24, against {gwembe2024}% in the Gwembe sample. {poly}% of married men "
            "have two or more wives, and the singulate mean age at marriage of women is {smam} "
            "years. The Gwembe sample is mostly from before HIV, and the model's marriage odds were "
            "fitted without it. In this run HIV is present: an infected partner makes a "
            "couple much more likely to separate, so fewer are married than in Gwembe. Set "
            "HIV at the start and Infection from outside to 0 to see the fit."),
            show="Partnerships", run=True),
        Step("Fertility, as HIV arrives", (
            "This run's first-year TFR is {tfr0}; in later years it "
            "averages {tfr_later}. The base population has no HIV and is in the model's steady "
            "state; HIV is put in when the record starts, so fertility starts near its level "
            "without HIV and falls over the first years, as infected couples separate and "
            "infected women conceive less. One run's years also differ by chance. The grey "
            "bands are "
            "the Gwembe sample's values. Leave the guide to keep these settings."),
            show="Rates", run=True),
    )),
    "sc": Guide("halving affairs", SPEHS_INPUTS + SCENARIOS, (
        Step("A and B as they open", (
            "Scenario B has half of A's affair activity; everything else is the same, and both "
            "use the same seeds. After {years} years, HIV prevalence at 15–49 is {hiv_a}% in A "
            "and {hiv_b}% in B (means of {reps} runs). Over the whole record, A has {inf_a} HIV "
            "infections on average and B {inf_b}."),
            show="By year", run=True),
        Step("More runs", (
            "With {reps} runs of each, the means are steadier, and the bands (the range over "
            "the runs) show how far one run can be from another. Prevalence at the end is "
            "{hiv_a}% in A ({lo_a}–{hi_a}% over its runs) and {hiv_b}% in B ({lo_b}–{hi_b}%): "
            "the bands {overlap}."),
            {"sc_reps": 8}, show="By year", run=True),
        Step("Transmission doubled in both", (
            "Transmission per sex act is now twice the model's in both scenarios. Prevalence at the "
            "end is {hiv_a}% in A and {hiv_b}% in B, and on average B has {fewer} infections than A "
            "over the record ({inf_a} in A, {inf_b} in B)."),
            {"sc_a_transmission": 2.0, "sc_b_transmission": 2.0}, show="By year", run=True),
        Step("The surfaces", (
            "HIV prevalence by age and year, A and B side by side, and B − A below (blue where B "
            "is lower). Drag a surface to rotate it; the others follow. Prevalence in A reaches "
            "{peak_a}% at its highest age group and year. Leave the guide to keep these "
            "settings."),
            {"sc_a_transmission": 2.0, "sc_b_transmission": 2.0}, show="Surfaces", run=True),
    )),
    "sm": Guide("SPEHS's own mortality and migration", SPEHS_INPUTS, (
        Step("The rates every SPEHS run uses", (
            "One run and both scenarios take their background mortality and their migration "
            "from this page; nothing on Projection & forecast changes them. The mortality is "
            "the model's own Gwembe table: without HIV a girl could expect to live {e0_f} "
            "years and a boy {e0_m}, and {q5_f} girls in 1,000 die before age 5. Men leave at "
            "{out_m} per 1,000 a year at their peak age, {peak}, and arrive at {in_m}.")),
        Step("A model schedule instead", (
            "*Schedule from* is now *Model (sliders)*, with *Level* at {zm1}: life expectancy "
            "at birth is {e0_f} years for women and {e0_m} for men, and {q5_f} girls in 1,000 "
            "die before age 5. In a run, HIV's deaths come on top of these."),
            {"sm_src": "model", "sm_zm1": 2.0}),
        Step("More leave than arrive", (
            "Mortality is the Gwembe table again. Men now leave at {out_m} per 1,000 a year at "
            "their peak and arrive at {in_m}. In SPEHS each person leaves on their own, and "
            "arrivals come at the in-rate times the residents, so a population that loses more "
            "than it gains shrinks: run One run to see it. Leave the guide to keep these "
            "settings."),
            {"sn_out": 25.0}),
    )),
}


# ----------------------------------------------------------------------------- the facts

def _f(x, d=1):
    """A number in a text: d decimals, thousands separated, a true minus sign."""
    if x is None or not np.isfinite(x):
        return "—"
    return f"{x:,.{d}f}".replace("-", "−")


def _n(x):
    return _f(x, 0)


def _group(ages, n, k):
    return f"{ages[k]:.0f}–{ages[k] + n - 1:.0f}"


def _schedules(ctx):
    p = ctx.params()
    return p, p["ages"], p["n"]


def _fx(input, ctx, page):
    p, a, n = _schedules(ctx)
    s = ctx.summ()
    fx = p["fx"]
    k = int(np.argmax(fx))

    def shares(f):
        return 100 * f[a < 20].sum() / f.sum(), 100 * f[a >= 35].sum() / f.sum()

    u20, o35 = shares(fx)
    tfr = float(input.s_tfr())
    base = demog.svd_fx(tfr, 0.0, 0.0, n)
    s0 = demog.summary(dict(p, fx=base))
    u20_0, o35_0 = shares(base)
    return {"tfr": _f(s["tfr"], 2), "mac": _f(s["mac"]), "nrr": _f(s["nrr"], 2),
            "r": _f(100 * s["r"], 2), "peak": _group(a, n, k), "peak_rate": _n(1000 * fx[k]),
            "u20": _n(u20), "o35": _n(o35), "u20_0": _n(u20_0), "o35_0": _n(o35_0),
            "mac0": _f(s0["mac"]), "r0": _f(100 * s0["r"], 2),
            "zf2": _f(float(input.s_zf2())), "zf3": _f(float(input.s_zf3()))}


def _life(p, n, a):
    c = demog.components(p)
    k65 = list(a).index(65)
    return {s: dict(e0=c["lt"][i]["ex"][0], e65=c["lt"][i]["ex"][k65],
                    q5=1000 * (1 - c["lt"][i]["lx"][5 // n])) for i, s in ((0, "f"), (1, "m"))}


def _mx(input, ctx, page):
    p, a, n = _schedules(ctx)
    L = _life(p, n, a)
    z = [float(input.s_zm1()), float(input.s_zm2()), float(input.s_zm3())]
    L0 = _life(dict(p, mx=demog.svd_mx([z[0], 0.0, z[2]], n)), n, a)
    low = int(np.argmin(p["mx"][0][a < 50]))
    out = {"low": _group(a, n, low), "zm1": _f(z[0]), "zm2": _f(z[1])}
    for s in "fm":
        out |= {f"e0_{s}": _f(L[s]["e0"]), f"e65_{s}": _f(L[s]["e65"]),
                f"q5_{s}": _n(L[s]["q5"]), f"e0_{s}0": _f(L0[s]["e0"]),
                f"e65_{s}0": _f(L0[s]["e65"]), f"q5_{s}0": _n(L0[s]["q5"])}
    return out


def _nu(input, ctx, page):
    p, a, n = _schedules(ctx)
    s = ctx.summ()
    g = {k: float(input[k]()) for k in ("g_out", "g_in", "g_peak", "g_child", "g_ratio")}

    def r_mig(**change):
        v = dict(g, **change)
        o, i = demog.migration_rates(v["g_out"], v["g_in"], v["g_peak"], v["g_child"],
                                     v["g_ratio"], n)
        return 100 * demog.summary(dict(p, out=o, inr=i, nu=i - o))["r_mig"]

    peak0 = page.inputs["g_peak"].value
    return {"out_f": _f(1000 * p["out"][0].max()), "out_m": _f(1000 * p["out"][1].max()),
            "in_m": _f(1000 * p["inr"][1].max()), "peak": _group(a, n, int(np.argmax(p["out"][1]))),
            "r": _f(100 * s["r"], 2), "r_mig": _f(100 * s["r_mig"], 2),
            "r_mig_even": _f(r_mig(g_ratio=1.0), 2), "r_mig_23": _f(r_mig(g_peak=peak0), 2),
            "peak0": _f(peak0, 0)}


def _died_out(k, reps):
    return "none died out" if k == 0 else f"{k} of the {reps} died out"


def _res(input, ctx, page):
    md, mr, res = ctx.meas_det(), ctx.meas_runs(), ctx.stoch()
    tot = mr["total"][:, -1]
    p = ctx.params()
    K, K0 = ctx.det()["K"][-1], ctx.det()["K"][0]
    st = demog.stable(p)["dist"]
    return {"n0": _n(num(input, "n0")), "years": _n(ctx.steps() * ctx.n_width()),
            "final_det": _n(md["total"][-1]), "reps": _n(res["reps"]), "lo": _n(np.nanmin(tot)),
            "hi": _n(np.nanmax(tot)), "mean": _n(np.nanmean(tot)),
            "lo_ratio": _f(np.nanmin(tot) / md["total"][-1], 2),
            "hi_ratio": _f(np.nanmax(tot) / md["total"][-1], 2),
            "extinct": _died_out(int(np.sum(tot == 0)), res["reps"]), "n": _n(ctx.n_width()),
            "g_first": _f(100 * md["growth"][0], 2), "g_last": _f(100 * md["growth"][-1], 2),
            "r_mig": _f(100 * ctx.summ()["r_mig"], 2),
            # "Fertility falls": the growth in the step that holds year 50, and the long-run
            # growth of the last step's rates (none while nothing changes)
            "g_50": _f(100 * md["growth"][min(50 // ctx.n_width(), len(md["growth"]) - 1)], 2),
            "r_end": _f(100 * end["r_mig"], 2) if (end := ctx.summ_end()) is not None else "",
            "gap": _f(100 * np.max(np.abs(K / K.sum() - st)), 2),
            "gap0": _f(100 * np.max(np.abs(K0 / K0.sum() - st)), 2)}


def _ob(input, ctx, page):
    d, rt = ctx.ob_cur(), ctx.ob_rates()
    ob, micro = d["obs"], d["micro"]
    died = micro["exit"] == demog.DIED
    Dt, Do = rt["true"]["D"].sum(), rt["obs"]["D"].sum()
    Et, Eo = rt["true"]["E"].sum(), rt["obs"]["E"].sum()
    lo, hi = input.ob_found()
    a = ob["attempts"]
    living = ~a["dead"] & ~a["gone"]
    return {"N": _n(len(micro["sex"])), "reg": _n(100 * ob["registered"].mean()),
            "py": _n(100 * Eo / max(Et, 1e-9)),
            "deaths": _n(100 * ob["death_known"].sum() / max(died.sum(), 1)),
            "rpy": _n(num(input, "ob_rpy")), "found": f"{lo:.0f}–{hi:.0f}%",
            "years": _n(ctx.steps() * ctx.n_width()),
            "dt": _n(Dt), "do": _n(Do), "et": _n(Et), "eo": _n(Eo),
            "cdr_t": _f(1000 * Dt / max(Et, 1e-9), 2), "cdr_o": _f(1000 * Do / max(Eo, 1e-9), 2),
            "cdr_wrong": _f(1000 * Do / max(Et, 1e-9), 2),
            "missed": _n(100 * (~a["hit"][living]).mean()) if living.any() else "0"}


def _ps(input, ctx, page):
    R = ctx.spehs
    pop = R["sim"]()
    ev = yearly.totals(R["yearly_a"]()["truth"])
    out = {"years": _n(num(input, "ps_years")),
           "rpy": _n(num(input, "ps_rpy")), "start": _n(pop.series[0]["residents"]),
           "end": _n(pop.series[-1]["residents"])}
    out |= {k: _n(ev[k]) for k in ("births", "deaths", "marriages", "affairs", "infections")}
    # the year-by-year lines (1-year periods), the structure (1 January of the tab's year)
    Y = yearly.history(pop, R["yearly_a"]()["truth"])
    out |= {"hiv0": _f(Y["hiv"][0]), "hiv1": _f(Y["hiv"][-1])}
    A = R["structure_a"]()["truth"]
    y = R["syear"]()
    ys, v = structure_view.by_year(A)
    k = ys.index(y)
    groups, f, m = structure_view.pyramid_counts(A, y)
    young = np.array([structure_view.starts(A)[x] < 15 for x in groups])
    u15 = 100 * (f[young].sum() + m[young].sum()) / max(f.sum() + m.sum(), 1)
    out |= {"year": y.split("-")[0], "u15": _n(u15), "dep": _n(v["dependency"][k]),
            "hh": _f(v["household"][k]), "with_mother": _n(v["with_mother"][k])}
    # infections by source, over the record
    _, by = R["sources_by"](R["yearly_a"]()["truth"], "Time_Interval")
    tot = {s: by[(s, "all")].sum() for s, *_ in spehs_tab.SOURCES}
    n_inf = sum(tot.values())
    out["n_inf"] = _n(n_inf)
    for s, key in (("spouse", "spouse"), ("affair partner", "affair"), ("mother", "mother"),
                   ("outside", "outside")):
        out[key] = _n(100 * tot[s] / n_inf) if n_inf else "0"
    # marriage on 1 January of the Partnerships sub-tab's year
    yn = R["nyear"]()
    N = nuptiality_view
    w = N.married_by_age(A, yn, "Female")
    out |= {"married": _n(N.share(A, yn, "Female", N.MARRIED)),
            "married2024": _n(100 * dict(zip(*w))[20]),
            "gwembe2024": _n(100 * next(p for s, lo, _hi, p in N.GWEMBE
                                        if s == "Female" and lo == 20)),
            "poly": _n(N.polygyny(A, yn)), "smam": _f(N.smam(A, yn, "Female"))}
    # fertility by year
    yrs, fv = fertility_view.by_year(A)
    out |= {"tfr0": _f(fv["tfr"][0], 2), "tfr_later": _f(np.nanmean(fv["tfr"][1:]), 2)}
    return out


def _sc(input, ctx, page):
    R = ctx.scenarios["results"]()
    out = {"reps": _n(R["reps"]), "years": _n(R["years"])}
    for side in "ab":
        S = R[side]
        n = len(S["years"]) - 1
        m, lo, hi = S["lines"]["hiv"]
        out |= {f"hiv_{side}": _f(m[n]), f"lo_{side}": _f(lo[n]), f"hi_{side}": _f(hi[n]),
                f"inf_{side}": _n(np.nansum(S["lines"]["infections"][0][:n]))}
        if side == "a":
            Z, _ = SC.surface(S, "prevalence")
            out["peak_a"] = _n(np.nanmax(Z)) if np.isfinite(Z).any() else "—"
    la, hb = R["a"]["lines"]["hiv"][1][-1], R["b"]["lines"]["hiv"][2][-1]
    ha, lb = R["a"]["lines"]["hiv"][2][-1], R["b"]["lines"]["hiv"][1][-1]
    out["overlap"] = ("overlap, so a single pair of runs could show no difference, or the "
                      "opposite one" if lb <= ha and la <= hb else
                      "do not overlap, so the difference is unlikely to be chance")
    inf = {s: np.nansum(R[s]["lines"]["infections"][0][:len(R[s]["years"]) - 1]) for s in "ab"}
    less = round(float(inf["a"] - inf["b"]))
    out["fewer"] = f"{_n(abs(less))} {'fewer' if less >= 0 else 'more'}"
    return out


#: Each tab's facts: {name: text} for its guide's texts, from the app's reactive results
def _sm(input, ctx, page):
    p = ctx.spehs_take()
    lt = spehs_inputs.life(spehs_inputs.shown_mx(p))
    out = {"zm1": _f(float(input.sm_zm1()))}
    # a run with no migration (its schedule "None") has no rates: the texts say 0
    if "out" in p:
        out |= {"out_m": _f(1000 * p["out"][1].max()), "in_m": _f(1000 * p["inr"][1].max()),
                "peak": _n(p["ages"][np.argmax(p["out"][1])])}
    else:
        out |= {"out_m": _f(0.0), "in_m": _f(0.0), "peak": "any"}
    for i, s in ((0, "f"), (1, "m")):
        out |= {f"e0_{s}": _f(lt[i]["ex"][0]), f"q5_{s}": _n(1000 * (1 - lt[i]["lx"][5]))}
    return out


FACTS = {"fx": _fx, "mx": _mx, "nu": _nu, "res": _res, "ob": _ob, "ps": _ps, "sc": _sc,
         "sm": _sm}


# ----------------------------------------------------------------------------- the engine

def clears_nudges(guide):
    """Whether starting `guide` clears the ▲▼ nudges: only Projection & forecast's guides,
    whose schedules the nudges change (until 2026-12-09 SPEHS's guides cleared them too,
    though SPEHS never uses them)."""
    return set(SCHEDULES) <= set(guide.base)


def started_note(tab):
    """What starting the guide of `tab` did, said under its first step (the UI audit, PF-13:
    only the help's last line said so)."""
    g = GUIDES[tab]
    # every guide but SPEHS › inputs' sets inputs on other pages too
    return ("Starting this example put the inputs it uses back to their defaults"
            + ("" if tab == "sm" else ", on other pages too")
            + (", and cleared the ▲▼ nudges" if clears_nudges(g) else "")
            + ". **Leave the guide** keeps the last step's settings.")


def step_inputs(page, guide, i):
    """The inputs step `i` sets: the guide's base inputs at their defaults, then the step's own
    values. The years between which a page changes stop at the years projected, as the page's
    sliders do."""
    values = {**page.defaults(guide.base), **guide.steps[i].set}
    for k in paths.SPANS & values.keys():
        values[k] = paths.within(values[k], values["years"])
    return values


def put(page, values):
    """Set many inputs at once: {id: value}. A "Years of change" slider gets its new upper
    end, the years projected (srv_inputs `_span_to_the_years`), with its value: otherwise the
    browser cuts the value to the old end, before the new one arrives."""
    for k, v in values.items():
        if k in paths.SPANS and "years" in values:
            ui.update_slider(k, value=v, max=values["years"])
        else:
            update(page, k, v)


def update(page, id, value):
    """Set input `id` in the browser, by its kind."""
    kind = page.inputs[id].kind
    if kind in ("slider", "range"):
        ui.update_slider(id, value=value)
    elif kind == "numeric":
        ui.update_numeric(id, value=value)
    elif kind == "select":
        ui.update_select(id, selected=str(value))
    elif kind == "radio":
        ui.update_radio_buttons(id, selected=str(value))
    elif kind == "checkbox":
        ui.update_checkbox(id, value=bool(value))
    elif kind == "checkbox_group":
        ui.update_checkbox_group(id, selected=[str(v) for v in value])
    elif kind == "date":
        ui.update_date(id, value=value)
    elif kind == "text":
        ui.update_text(id, value=str(value))
    else:
        raise ValueError(f"a guide cannot set {id!r}, an input of kind {kind!r}")


# the browser presses a Run button when the server asks, after the inputs' updates have arrived
GUIDE_JS = """
(function () {
  function register() {
    Shiny.addCustomMessageHandler('guide-click', function (m) {
      setTimeout(function () {
        var b = document.getElementById(m.id);
        if (b) { b.click(); }
      }, m.delay);
    });
  }
  if (window.Shiny && Shiny.addCustomMessageHandler) { register(); }
  else { document.addEventListener('DOMContentLoaded', register); }
})();
"""
CLICK_DELAY_MS = 700

GUIDE_CSS = """
.tab-head {margin-bottom:.5rem;}
.tab-head .tab-summary {font-size:0.92rem; color:#374151;}
.tab-head .accordion-button {padding:.35rem .75rem; font-size:0.85rem;}
.tab-head .accordion-body {padding:.6rem .9rem;}
/* the folded Help: a faint wash of the Guided example button's green (Bootstrap's success,
   #198754), open or closed (Sam, 2026-12-10); its text keeps the page's colour */
.tab-head .accordion {--bs-accordion-bg: rgba(25, 135, 84, 0.06);
  --bs-accordion-active-bg: rgba(25, 135, 84, 0.06);
  --bs-accordion-active-color: inherit;
  --bs-accordion-border-color: rgba(25, 135, 84, 0.18);}
.guide-step {font-size:0.9rem;}
.guide-step p:last-child {margin-bottom:.25rem;}
"""


def head(tab, help_panel, summary):
    """The top of a tab: what it does in one line, the button of its guided example, its help
    (folded) and the running guide's step."""
    g = GUIDES[tab]
    return ui.div(
        ui.div(ui.p(summary, class_="mb-0 tab-summary flex-grow-1",
                    style="min-width:16rem; flex-basis:30rem;"),
               ui.input_action_button(f"g_{tab}_start", f"▶ Guided example: {g.title}",
                                      class_="btn-sm btn-success"),
               class_="d-flex flex-wrap gap-2 align-items-center mb-2"),
        help_panel,
        ui.output_ui(f"g_{tab}_panel"),
        class_="tab-head")


def server(input, session, page, ctx):
    """Every tab's guide: Start, Back, Next and Leave. Starting a guide closes any other."""
    steps = {tab: reactive.value(-1) for tab in GUIDES}
    for tab in GUIDES:
        _guide(input, session, page, ctx, tab, steps)


def _guide(input, session, page, ctx, tab, steps):
    g = GUIDES[tab]
    _, navset, run_id = TABS[tab]
    step = steps[tab]
    n = len(g.steps)
    # plain state of the step shown: whether its inputs have arrived; the Run count before its
    # click (None: no click); the inputs and Run count of the last run the guide made
    state = {"arrived": False, "armed": None, "last": None}

    def clear_nudges():
        for v in ctx.nudges.values():
            v.set(np.zeros_like(v.get()))
        ctx.nudge_version.set(ctx.nudge_version.get() + 1)

    def go(i):
        values = step_inputs(page, g, i)
        s = g.steps[i]
        with reactive.isolate():
            if clears_nudges(g):
                clear_nudges()
            put(page, values)
            if s.show:
                ui.update_navset(navset, selected=s.show)
            state["arrived"], state["armed"] = False, None
            if s.run:
                count = int(input[run_id]() or 0)
                if state["last"] != (values, count):
                    state["armed"] = count

                    async def click():
                        await session.send_custom_message(
                            "guide-click", {"id": run_id, "delay": CLICK_DELAY_MS})
                    session.on_flushed(click, once=True)
        step.set(i)

    @reactive.effect
    @reactive.event(input[f"g_{tab}_start"])
    def _start():
        for other, v in steps.items():
            if other != tab:
                v.set(-1)
        go(0)

    @reactive.effect
    @reactive.event(input[f"g_{tab}_next"])
    def _next():
        i = step.get()
        if 0 <= i < n - 1:
            go(i + 1)
        else:
            step.set(-1)

    @reactive.effect
    @reactive.event(input[f"g_{tab}_back"])
    def _back():
        if step.get() > 0:
            go(step.get() - 1)

    @reactive.effect
    @reactive.event(input[f"g_{tab}_leave"])
    def _leave():
        step.set(-1)

    def ready(i):
        """Whether the browser has the step's inputs (and the step's run has finished)."""
        if state["arrived"]:
            return True
        values = step_inputs(page, g, i)
        try:
            if not all(page_inputs.same(page.inputs[k].kind, input[k](), v)
                       for k, v in values.items()):
                return False
            if state["armed"] is not None:
                count = int(input[run_id]() or 0)
                if count <= state["armed"]:
                    return False
                state["last"] = (values, count)
            elif g.steps[i].run:
                state["last"] = (values, int(input[run_id]() or 0))
        except (SilentException, SilentCancelOutputException, KeyError):
            return False
        state["arrived"] = True
        return True

    @render.ui
    @output_id(f"g_{tab}_panel")
    def _panel():
        i = step.get()
        if i < 0:
            return None
        s = g.steps[i]
        text = "…"
        if ready(i):
            try:
                text = s.text.format_map(FACTS[tab](input, ctx, page))
            except (SilentException, SilentCancelOutputException):
                text = "…"
        last = i + 1 == n
        buttons = ui.div(
            ui.input_action_button(f"g_{tab}_back", "Back",
                                   class_="btn-sm btn-outline-secondary", disabled=i == 0),
            ui.input_action_button(f"g_{tab}_next", "Finish" if last else "Next",
                                   class_="btn-sm btn-primary"),
            ui.input_action_button(f"g_{tab}_leave", "Leave the guide",
                                   class_="btn-sm btn-link"),
            class_="d-flex flex-wrap gap-2 mt-2")
        started = ui.div(ui.markdown(started_note(tab)),
                         class_="small text-muted mt-1") if i == 0 else None
        return ui.div(
            ui.div(f"Guided example: {g.title} (step {i + 1} of {n})",
                   class_="small text-muted"),
            ui.h6(s.title, class_="mt-1 mb-1"), ui.markdown(text), started, buttons,
            class_="alert alert-success guide-step mb-3", role="status")


def output_id(name):
    """Give a render function the output id `name` (the panels are made in a loop)."""
    def rename(fn):
        fn.__name__ = name
        return fn
    return rename
