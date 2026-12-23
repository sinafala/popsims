"""One setting, one place, one form (the audit of inputs, 2026-12-08, and Sam: "implement all
fixes"). Each test names the incoherence it keeps away."""

import asyncio
import io
import re
import zipfile

import numpy as np
from shiny import reactive
from shiny.testserver import test_server

import app as App
import common
from popsims import scenarios as SC
from test_downloads import download, table
from test_guides import _browser_start, _html

PAGE = App.PAGE


def show(ts, *names):
    ts.set_inputs(**{f".clientdata_output_{n}_hidden": False for n in names})
    return [_html(ts.get_output(n)) for n in names]


def test_one_run_and_a_scenario_set_hiv_in_one_form():
    """One run's two HIV settings are a scenario's levers: the same label, range, step, unit
    and starting value (infection from outside was a tick box "0.00015 a month" on One run and
    a slider "per 10,000 a month" on Scenarios)."""
    i = PAGE.inputs
    for one, lever in (("ps_seedprev", "start"), ("ps_outside", "outside")):
        a, b = i[one], i[f"sc_a_{lever}"]
        assert (a.kind, a.label, a.lo, a.hi, a.step, a.value) == \
            (b.kind, b.label, b.lo, b.hi, b.step, b.value), one
        assert a.value == SC.DEFAULTS[lever]
    assert "ps_incidence" not in i


def test_spehs_sliders_are_the_projections():
    """SPEHS › Mortality & migration inputs has the same model sliders as Projection &
    forecast's Mortality and Migration: the same label, range, step and starting value. Its
    sources differ: SPEHS also has the Gwembe table, and no migration."""
    import spehs_inputs

    i = PAGE.inputs
    for mine, theirs in spehs_inputs.FROM_PF.items():
        if mine.endswith("_src"):
            assert set(i[theirs].choices) < set(i[mine].choices), mine
            continue
        a, b = i[mine], i[theirs]
        assert (a.kind, a.label, a.lo, a.hi, a.step, a.value, a.choices) == \
            (b.kind, b.label, b.lo, b.hi, b.step, b.value, b.choices), mine


def test_spehs_reads_nothing_of_the_projection():
    """SPEHS took its mortality and migration from Projection & forecast's pages, so "Age groups
    and time step" (until 2026-12-08) and any slider there changed a SPEHS run. Since
    2026-12-09 it has its own page (Sam: "fully separate"), by single years of age."""
    with test_server(App.app, client_data={"output_hidden": True}, timeout_secs=600) as ts:
        ts.set_inputs(**_browser_start())
        ts.set_inputs(sm_src="model")
        was, = show(ts, "ps_uses")
        sc, = show(ts, "sc_uses")
        assert "model (sliders); e₀ 69.5 women" in was and "15.0 out and 15.0 in" in was
        assert sc == was                                   # one page, the same for both
        ts.set_inputs(ps_years=2, ps_run=1)
        done, = show(ts, "ps_status")
        assert "Done" in done and "Settings changed" not in done
        # nothing on Projection & forecast moves it: a slider, the age groups, the nudges, a
        # mystery population, inputs that change over the projection
        ts.set_inputs(width="1", g_out=20.0, s_zm1=2.0, mx_time="changes", e_zm1=-1.0,
                      mystery=True)
        ts.set_inputs(nu_up_5=1)
        assert show(ts, "ps_uses", "sc_uses") == [was, sc]
        assert "Settings changed" not in show(ts, "ps_status")[0]
        # its own page does
        ts.set_inputs(sn_out=20.0)
        assert "Settings changed" in show(ts, "ps_status")[0]
        assert "20.0 out and 15.0 in" in show(ts, "sc_uses")[0]
        ts.set_inputs(sm_zm1=2.0)
        assert show(ts, "ps_uses")[0] != was and "e₀ 69.5" not in show(ts, "sc_uses")[0]
        assert ts.is_ok, ts.error


def test_the_page_draws_the_gwembe_table_a_run_uses():
    """SPEHS › Mortality & migration inputs draws the Gwembe table, by its own age groups,
    before any run: the table a run uses when it is given no background schedule."""
    import spehs_inputs
    from popsims import spehs_rust
    pop = spehs_rust.simulate(model="v0.3", years=1, seed=1, scale=1, seed_prevalence=0.0,
                              random_incidence=True, background=None, migration=None)
    assert pop.p.background_mx is None
    np.testing.assert_array_equal(spehs_inputs.GW_RATES, -np.log1p(-pop.p.mx) * 12)
    assert spehs_inputs.GW_LABELS[:3] == ["0", "1-4", "5-9"]
    assert spehs_inputs.GW_LABELS[-1] == "115+" and len(spehs_inputs.GW_LABELS) == 25


def test_nothing_runs_before_run_is_pressed():
    """A page that opened ran SPEHS at once and drew the results under "Nothing simulated yet"
    (1.2.0 and 1.3.0; the audit of 2026-12-23). The outputs are asked for as a browser does,
    with every input there from the start."""
    from popsims import spehs_run
    runs = []
    was = spehs_run.Inputs.simulate
    try:
        spehs_run.Inputs.simulate = lambda self, *a: runs.append(1) or was(self, *a)
        with test_server(App.app, client_data={"output_hidden": True}, timeout_secs=600) as ts:
            ts.set_inputs(**_browser_start())
            views = ("ps_overview", "ps_summary", "ps_year_table", "ps_event_rates")
            ts.set_inputs(**{f".clientdata_output_{v}_hidden": False for v in views})
            holder, status = show(ts, "ps_placeholder", "ps_status")
            assert "Nothing simulated yet" in holder and "Press Run SPEHS" in status
            assert {_html(ts.get_output(v)) for v in views[1:3]} <= {"", "MISSING"} and not runs
            ts.set_inputs(ps_years=2, ps_run=1)
            assert len(runs) == 1 and "Done" in show(ts, "ps_status")[0]
            assert show(ts, "ps_placeholder") == [""]
            assert ts.is_ok, ts.error
    finally:
        spehs_run.Inputs.simulate = was


def test_a_faulty_file_of_rates_does_not_end_the_session(tmp_path):
    """Pressing Run with a file SPEHS cannot read ended it (the audit of 1.3.0, 2026-12-23)."""
    bad = tmp_path / "bad.csv"
    bad.write_text("age,mx_female,mx_male\n", encoding="utf-8")
    with test_server(App.app, client_data={"output_hidden": True}, timeout_secs=600) as ts:
        ts.set_inputs(**_browser_start())
        ts.set_inputs(sm_src="upload", sm_file=[{"name": "bad.csv", "datapath": str(bad)}])
        ts.set_inputs(ps_years=2, ps_run=1)
        assert "Input problem" in show(ts, "ps_uses")[0]
        assert ts.is_ok, ts.error
        ts.set_inputs(sm_src="gwembe", ps_run=2)            # and the page still works
        assert "Done" in show(ts, "ps_status")[0]


def test_the_life_expectancy_shown_is_a_runs():
    """The page's life table applies the rates as the engine does: one test a month from the
    month after birth, by the engine's age groups (until 1.3.0 half a year too low). Compared
    with the deaths of large runs without HIV."""
    import spehs_inputs
    from popsims import spehs_rust as SR
    lt = spehs_inputs.life(spehs_inputs.GW_SINGLE)
    assert [round(lt[s]["ex"][0], 1) for s in (0, 1)] == [52.9, 49.5]
    assert all(len(lt[s][k]) == 116 for s in (0, 1) for k in ("lx", "qx", "ex"))
    # infants: those born in the first years of 8 copies who died before 11.5 months
    born = died = 0
    want = []
    for seed in (1, 2, 3):
        P = SR.simulate("v0.3", years=8, seed=seed, scale=8, seed_prevalence=0.0,
                        random_incidence=False, migration=None).P
        k = (P.entry == SR.BORN) & (P.dob >= 0) & (P.dob < 7)
        born += k.sum()
        died += (k & (P.dod - P.dob < 1.0)).sum()
        want += [1 - lt[s]["lx"][1] for s in P.sex[k]]
    p = np.mean(want)
    assert abs(died / born - p) < 4 * np.sqrt(p * (1 - p) / born) + 0.004   # exact ages


def test_a_guide_with_no_migration_fills_its_texts():
    import guides
    p = dict(ages=np.arange(101), made_from={})

    class C:
        spehs_take = staticmethod(lambda: p)
    out = guides._sm(type("I", (), {"sm_zm1": staticmethod(lambda: 0.0)}), C, PAGE)
    assert {"out_m", "in_m", "peak"} <= set(out)


def test_another_start_date_has_part_years():
    """With a record that begins on 1 July the first and last calendar years are part-years:
    their events are drawn at their middles, as a number per year."""
    import popsims
    from popsims import yearly
    r = popsims.spehs(years=3, start_date="2025-07-01")
    A = r._results.by_year()["truth"]
    mid, size = yearly.spans(A)
    assert np.allclose(mid, [0.25, 1.0, 2.0, 2.75], atol=0.01)
    assert np.allclose(size, [0.5, 1, 1, 0.5], atol=0.01)
    mid, size = yearly.spans(popsims.spehs(years=3)._results.by_year()["truth"])
    assert np.allclose(mid, [0.5, 1.5, 2.5], atol=0.01) and (size == 1).all()


def test_one_page_decides_for_one_run_and_scenarios(tmp_path):
    """Until 2026-12-09 One run and Scenarios each chose what to take from SPEHS's inputs page
    (a radio and a tick box, a tick box), Scenarios never its mortality, so the page showed by
    default a mortality no run used. Now the page decides for both (Sam: "yes")."""
    import spehs_inputs
    assert not {"ps_mort", "ps_mig", "sc_mig"} & set(PAGE.inputs)
    with test_server(App.app, client_data={"output_hidden": True}, timeout_secs=600) as ts:
        ts.set_inputs(**_browser_start())
        gw, table_gw = show(ts, "ps_uses", "sm_table")
        assert gw == show(ts, "sc_uses")[0] and "Gwembe table" in gw
        assert table_gw.count("<tr>") == 1 + 25 and "<td>115+</td>" in table_gw
        # the model's schedule, for both
        ts.set_inputs(sm_src="model", sm_zm1=1.0, sc_years=5, sc_reps=1, sc_run=1)
        assert "Done" in show(ts, "sc_status")[0]
        assert show(ts, "sm_table")[0].count("<tr>") == 1 + len(spehs_inputs.AGES)
        with zipfile.ZipFile(io.BytesIO(download(ts, "sc_dl")[1])) as z:
            readme = z.read("README.txt").decode()
        assert "from the inputs (below)" in readme and re.search(r"^\s+Level\s\s", readme, re.M)
        ts.set_inputs(sm_zm1=1.5)
        assert "Settings changed" in show(ts, "sc_status")[0]
        # no migration, for both
        ts.set_inputs(sn_src="none")
        said, mig = show(ts, "sc_uses", "sn_table")
        assert "none (a closed population)" in said and said == show(ts, "ps_uses")[0]
        assert "No migration" in mig
        assert ts.is_ok, ts.error


def test_a_fault_elsewhere_does_not_stop_spehs(tmp_path):
    """A file that cannot be read stopped One run and Scenarios when it was on a page they did
    not use: Fertility, whose schedule they read with the two they took (until 2026-12-08).
    Now a fault on Projection & forecast cannot reach SPEHS, and one in SPEHS's own mortality
    file stops only a run that takes that mortality."""
    bad = tmp_path / "bad.csv"
    bad.write_text("this is not a schedule\n", encoding="utf-8")
    file = [{"name": "bad.csv", "datapath": str(bad)}]
    with test_server(App.app, client_data={"output_hidden": True}, timeout_secs=600) as ts:
        ts.set_inputs(**_browser_start())
        ts.set_inputs(fx_src="upload", fx_file=file, mx_src="upload", mx_file=file)
        readout, uses, sc = show(ts, "readout", "ps_uses", "sc_uses")
        assert "Input problem" in readout                 # the projection says so
        assert "Migration" in uses and "Migration" in sc
        ts.set_inputs(ps_years=2, ps_run=1)
        assert "Done" in show(ts, "ps_status")[0]
        ts.set_inputs(**{".clientdata_output_ps_rates_hidden": False})
        assert ts.get_output("ps_rates").status == "ok"
        # SPEHS's own mortality file: both runs take it, and say what is wrong with it; with
        # the Gwembe table again, nothing reads it
        ts.set_inputs(sm_src="upload", sm_file=file)
        assert "Input problem" in show(ts, "sm_readout")[0]
        for out in ("ps_uses", "sc_uses"):
            said, = show(ts, out)
            assert "Input problem on SPEHS › Mortality &amp; migration inputs" in said  # HTML
            assert "no data rows" in said
        ts.set_inputs(sm_src="gwembe")
        assert "Gwembe table (the model's own); e₀ 52.9 women" in show(ts, "ps_uses")[0]
        ts.set_inputs(sc_years=5, sc_reps=1, sc_run=1)
        assert "Done" in show(ts, "sc_status")[0]
        assert ts.is_ok, ts.error


def test_the_page_is_told_what_makes_each_schedule(tmp_path):
    """"My own file" with no file yet: the sliders make the schedule, so they stay (they were
    hidden). A file with a sex ratio at birth replaces the slider, which then goes."""
    f = tmp_path / "fx.csv"
    f.write_text("age,fx,srb\n15,0.1,1.03\n20,0.2,1.03\n25,0.15,1.03\n", encoding="utf-8")
    with test_server(App.app, client_data={"output_hidden": True}, timeout_secs=600) as ts:
        ts.set_inputs(**_browser_start())
        ts.set_inputs(fx_file=None, mx_file=None, nu_file=None)    # as a browser sends them
        assert [ts.get_output(n).value for n in ("fx_from", "mx_from", "nu_from", "srb_from")] \
            == ["model", "model", "model", "slider"]
        ts.set_inputs(fx_src="upload", nu_src="upload")
        assert [ts.get_output(n).value for n in ("fx_from", "nu_from", "srb_from")] \
            == ["model", "model", "slider"]
        ts.set_inputs(fx_file=[{"name": "fx.csv", "datapath": str(f)}])
        assert [ts.get_output(n).value for n in ("fx_from", "nu_from", "srb_from")] \
            == ["file", "model", "file"]
        assert "1.03 males per female, from the file" in show(ts, "srb_note")[0]
        ts.set_inputs(fx_src="model")
        assert [ts.get_output(n).value for n in ("fx_from", "srb_from")] == ["model", "slider"]
        assert ts.is_ok, ts.error


def test_observation_and_export_have_one_run():
    """Export "exports what the Observation page's HDSS recorded", but had a run of its own:
    the run chosen on either page is the run of both."""
    def people(**chosen):
        with test_server(App.app, client_data={"output_hidden": True}, timeout_secs=600) as ts:
            ts.set_inputs(**_browser_start())
            ts.set_inputs(ob_run="0", ex_run="0", ex_fmt="csv", ex_data="obs_people")
            ts.set_inputs(**chosen)
            summary, = show(ts, "ob_summary")
            return table(download(ts, "ex_dl"))[1], summary     # the CSV, not the zip's date

    first, s0 = people()
    by_observation, s1 = people(ob_run="1")
    by_export, s2 = people(ex_run="1")
    assert by_observation == by_export != first
    assert s1 == s2 != s0


def test_one_person_and_one_year_on_one_run():
    """One person and Networks had a person each, Structure and Partnerships a year each: a
    choice in either view is the choice of both."""
    with test_server(App.app, client_data={"output_hidden": True}, timeout_secs=600) as ts:
        ts.set_inputs(**_browser_start())
        ts.set_inputs(ps_years=3, ps_run=1)
        ts.set_inputs(ps_pid=40)
        listed, = show(ts, "ps_person")
        ts.set_inputs(ps_gpid=41)                    # typed on Networks
        other, = show(ts, "ps_person")
        assert other != listed
        ts.set_inputs(ps_gpid=40)
        assert show(ts, "ps_person")[0] == listed
        facts = App.guides.FACTS                     # the year the guide's texts read
        assert facts is not None
        # (the test plays the browser: the other chooser says back the year put into it)
        ts.set_inputs(ps_syear="2026", **{".clientdata_output_ps_married_by_age_hidden": False})
        ts.set_inputs(ps_nyear="2026")
        a = ts.get_output("ps_married_by_age").value
        ts.set_inputs(ps_syear="2027")               # chosen on Structure
        b = ts.get_output("ps_married_by_age").value  # Partnerships' figure follows
        ts.set_inputs(ps_nyear="2027")
        assert a != b
        ts.set_inputs(ps_nyear="2026")
        assert ts.get_output("ps_married_by_age").value == a
        assert ts.is_ok, ts.error


class Browser:
    """A page with boxes, for common.link: it holds each box's value, takes the server's
    messages one at a time, and says back each value that changed a box, as a browser does."""

    def __init__(self, ids, value):
        self.input = {i: reactive.value(None) for i in ids}
        self.box = dict.fromkeys(ids, value)
        self.messages = []

    def update(self, i, v):
        self.messages.append((i, v))

    def choose(self, i, v):
        """The user's choice, sent to the server (which answers before anything else)."""
        self.box[i] = v
        self.input[i].set(v)
        asyncio.run(reactive.flush())

    def deliver(self, most=100):
        """The server's messages, in order. Returns how many there were."""
        n = 0
        while self.messages and n < most:
            i, v = self.messages.pop(0)
            n += 1
            if self.box[i] != v:
                self.choose(i, v)
        return n


def linked(value=5):
    b = Browser(("a", "b"), value)
    shown = reactive.value(value)
    put = common.link(b.input, shown, ("a", "b"), lambda i: b.input[i](), b.update)
    asyncio.run(reactive.flush())
    return b, shown, put


def test_linked_boxes_settle():
    """Two boxes for one value never bounce: two changes to one box before the server's answer
    to the first reached the page came back from the other box one after the other, each
    undoing the other, for ever (the boxes were linked by comparing with the value alone)."""
    b, shown, put = linked()
    b.choose("a", 6)                    # the server is busy: its messages wait
    b.choose("a", 7)
    assert b.deliver() < 10, "the boxes bounce"
    with reactive.isolate():
        assert (shown(), b.box) == (7, {"a": 7, "b": 7})
    # a choice in the other box, and one the server makes itself (a run's example person)
    b.choose("b", 3)
    b.deliver()
    put(9)
    b.deliver()
    with reactive.isolate():
        assert (shown(), b.box) == (9, {"a": 9, "b": 9})
    # a value the server put that never came back (the box held it already) hides no choice
    put(9)
    b.deliver()
    for box, v in (("a", 4), ("b", 9), ("a", 9), ("b", 4)):
        b.choose(box, v)
        b.deliver()
        with reactive.isolate():
            assert (shown(), b.box) == (v, {"a": v, "b": v}), (box, v)


def test_a_scenario_says_what_it_does_not_set():
    """The date of year 0 can be set on One run only: Scenarios says what it uses, on the page
    and in its download's record. (Until 2026-12-09 its background mortality was always the
    Gwembe table too; now SPEHS › Mortality & migration inputs sets it, and the sidebar says
    what it is: test_one_page_decides_for_one_run_and_scenarios.)"""
    import scenarios_tab
    assert "1 January 2025" in scenarios_tab.FIXED
    assert scenarios_tab.FIXED in str(App.app_ui)


def test_no_control_is_offered_where_it_does_nothing():
    """Each of these is inside a condition that shows it only where it has an effect (found
    always shown: consent without a serosurvey, the verbal autopsy's sensitivity and
    specificity without one, the 3D views' run with no run shown, "Run the forecast" while the
    forecast re-runs by itself)."""
    html = str(App.app_ui)

    def condition(i):
        """The nearest condition above input `i`."""
        at = html.index(f'id="{i}"')
        start = html.rindex("data-display-if=", 0, at)
        return html[start:html.index(">", start)]

    assert "input.ps_sero &gt; 0" in condition("ps_consent")
    assert "input.ps_va &gt; 0" in condition("ps_va_sens")
    assert "input.ps_va &gt; 0" in condition("ps_va_spec")
    assert "!input.auto" in condition("run")
    for p in ("sf", "sp"):
        c = condition(f"{p}_run")
        assert f"input.{p}_a === &apos;run&apos;" in c and f"input.{p}_b" in c
    for p in ("fx", "mx", "nu"):
        slider = {"fx": "s_tfr", "mx": "s_zm1", "nu": "g_out"}[p]
        assert f"output.{p}_from !== &apos;file&apos;" in condition(slider)
    assert "output.srb_from !== &apos;file&apos;" in condition("srb")


def test_the_run_boxes_go_up_to_the_runs_made():
    import srv_core
    assert set(srv_core.RUN_BOXES) == {i for i in PAGE.inputs
                                       if i in ("rep_show", "sf_run", "sp_run", "sr_run")}
    assert np.all([PAGE.inputs[i].kind == "numeric" for i in srv_core.RUN_BOXES])


def test_results_views_share_one_forecast_run():
    """Results' four run boxes are one value (the UI audit's decision 12, 2026-12-09): a run
    chosen on Population (3D) is the run of Sex ratio by age too. Until then each view kept its
    own number under three labels."""
    import guide_parts
    import srv_core
    assert {PAGE.inputs[i].label for i in srv_core.RUN_BOXES} == {"Forecast run"}
    # Observation's and Export's are drawn by the server: the Guide states their labels
    assert {guide_parts.CONTROLS[i].label for i in ("ob_run", "ex_run")} == {"Forecast run"}
    with test_server(App.app, client_data={"output_hidden": True}, timeout_secs=600) as ts:
        ts.set_inputs(**_browser_start())
        ts.set_inputs(sr_src="run")
        first, = show(ts, "heat_sexratio")
        ts.set_inputs(sf_run=3)
        then, = show(ts, "heat_sexratio")
        assert "forecast run 1" in first and "forecast run 3" in then


def test_colours_axes_and_defaults_of_the_ui_audit():
    """The UI audit's decisions 3, 5 and 6 (2026-12-09): orange and blue are the sexes only
    (Scenarios' A and B and the infection sources were orange and blue too, the affair partner
    exactly the women's colour); SPEHS's time axes are calendar years; One run's Lexis diagram
    starts with everyone, as Observation's does."""
    import matplotlib.pyplot as plt
    import scenarios_tab
    import spehs_tab
    sexes = {c.lower() for c in (common.COL_F, common.COL_M, common.COL_STO)}
    assert not sexes & {c.lower() for _, _, c in spehs_tab.SOURCES}
    assert not sexes & {scenarios_tab.COL_A.lower(), scenarios_tab.COL_B.lower()}
    assert PAGE.inputs["ps_movers"].value is False
    assert common.decimal_year("2025-01-01") == 2025.0
    fig, ax = plt.subplots()
    common.calendar_axis(ax, 2025.0, 0.0, 20.0)
    assert [t.get_text() for t in ax.get_xticklabels()] == ["2025", "2030", "2035", "2040", "2045"]
    assert ax.get_xlabel() == "Year"
    plt.close(fig)


def test_results_says_whether_the_forecast_is_up_to_date():
    """The UI audit's PF-7 (2026-12-09): Results drew a new projection beside old forecast runs
    with no notice on the page itself."""
    with test_server(App.app, client_data={"output_hidden": True}, timeout_secs=600) as ts:
        ts.set_inputs(**_browser_start())
        now, = show(ts, "res_forecast")
        assert "up to date" in now and "run again whenever" in now
        ts.set_inputs(auto=False)
        ts.set_inputs(s_tfr=5.0)
        later, ob = show(ts, "res_forecast", "ob_forecast")
        assert "Run the forecast" in later and "as they were" in later and ob == later
        ts.set_inputs(**{"run:shiny.action": 1, "run": 1})
        done, = show(ts, "res_forecast")
        assert "up to date" in done and "press Run the forecast after" in done
