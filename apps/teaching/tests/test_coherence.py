"""One setting, one place, one form (the audit of inputs, 2026-12-08, and Sam: "implement all
fixes"). Each test names the incoherence it keeps away."""

import asyncio

import numpy as np
from shiny import reactive
from shiny.testserver import test_server

import app as App
import common
import scenarios as SC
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


def test_spehs_takes_single_years_whatever_the_projections_age_groups():
    """"Age groups and time step" is the projection's: it changed a SPEHS run, which took
    migration in those groups (a 5-year group's mean in place of the peak)."""
    with test_server(App.app, client_data={"output_hidden": True}, timeout_secs=600) as ts:
        ts.set_inputs(**_browser_start())
        ts.set_inputs(ps_mort="tab")
        five, = show(ts, "ps_uses")
        sc5, = show(ts, "sc_uses")
        assert "by single years of age" in five and "15.0 out and 15.0 in" in five
        assert "15.0 out and 15.0 in" in sc5
        ts.set_inputs(ps_years=2, ps_run=1)
        done, = show(ts, "ps_status")
        assert "Done" in done and "Settings changed" not in done
        ts.set_inputs(width="1")
        one, = show(ts, "ps_uses")
        assert one == five
        assert "Settings changed" not in show(ts, "ps_status")[0]
        ts.set_inputs(g_out=20.0)                  # the Migration page's rates do change it
        assert "Settings changed" in show(ts, "ps_status")[0]
        assert ts.is_ok, ts.error


def test_a_fault_on_fertility_does_not_stop_spehs(tmp_path):
    """SPEHS does not use the Fertility page: a file there that cannot be read stopped One run
    and Scenarios, which read all three schedules to take two."""
    bad = tmp_path / "bad.csv"
    bad.write_text("this is not a schedule\n", encoding="utf-8")
    with test_server(App.app, client_data={"output_hidden": True}, timeout_secs=600) as ts:
        ts.set_inputs(**_browser_start())
        ts.set_inputs(fx_src="upload", fx_file=[{"name": "bad.csv", "datapath": str(bad)}])
        readout, uses, sc = show(ts, "readout", "ps_uses", "sc_uses")
        assert "Input problem" in readout                 # the projection says so
        assert "Migration" in uses and "Migration" in sc
        ts.set_inputs(ps_years=2, ps_run=1)
        assert "Done" in show(ts, "ps_status")[0]
        ts.set_inputs(**{".clientdata_output_ps_rates_hidden": False})
        assert ts.get_output("ps_rates").status == "ok"   # drawn, without the projection's line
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
    """Background mortality and the date of year 0 can be set on One run only: Scenarios says
    what it uses, on the page and in its download's record."""
    import scenarios_tab
    assert "Gwembe" in scenarios_tab.FIXED and "1 January 2025" in scenarios_tab.FIXED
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
