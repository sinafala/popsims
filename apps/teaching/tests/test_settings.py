"""Saving and loading the app's settings (settings.py; Sam, 2026-12-08): a file holds every
input of the two sections and the ▲▼ changes, and loading puts back each value the page can
hold, and says what it left."""

import json

import numpy as np
import pytest
from shiny.testserver import test_server

import app as App
import inputs
import settings
from test_guides import _browser_start, _html

PAGE = App.PAGE
ZERO = {"mx": np.zeros((2, inputs.N5), int), "fx": np.zeros(inputs.N5, int),
        "nu": np.zeros((2, inputs.N5), int), "nu_in": np.zeros((2, inputs.N5), int)}


def saved(changes=None, nudges=None, files=None):
    values = {i: inp.value for i, inp in PAGE.inputs.items()}
    values.update(changes or {})
    return settings.collect(PAGE, values.get, {**ZERO, **(nudges or {})}, files or {})


def test_a_file_holds_every_input_of_the_two_sections():
    """Every input but those with nothing to keep (buttons, file choosers) and "Reveal"."""
    d = saved()
    kinds = {PAGE.inputs[i].kind for i in d["inputs"]}
    assert not kinds & {"file", "action"} and "reveal" not in d["inputs"]
    left = {i for i, inp in PAGE.inputs.items()
            if i not in d["inputs"] and inp.kind not in ("file", "action")}
    assert left == {"reveal"}
    # the settings of every page are there
    for i in ("width", "years", "seed", "s_tfr", "s_zm1", "g_out", "ob_rpy", "ob_found",
              "ps_seedprev", "ps_outside", "ps_start", "sm_src", "sn_src", "sc_a_start",
              "sc_b_affairs"):
        assert i in d["inputs"], i
    assert d["format"] == settings.FORMAT and d["made_by"].startswith("popsims ")
    assert json.loads(settings.dumps(d)) == d           # JSON holds it whole


def test_loading_a_saved_file_gives_the_same_settings():
    k = {**ZERO, "mx": ZERO["mx"].copy(), "fx": ZERO["fx"].copy()}
    k["mx"][1, 3], k["fx"][5] = -2, 7
    d = saved({"s_tfr": 5.5, "width": "1", "ob_found": (60, 80), "ps_start": "2010-07-01",
               "mystery": False, "sc_a_start": 0.0, "auto": False}, k)
    values, nudges, notes, made = settings.parse(settings.dumps(d), PAGE)
    assert notes == []
    assert values == {i: (tuple(v) if isinstance(v, list) else v)
                      for i, v in d["inputs"].items()}
    assert values["s_tfr"] == 5.5 and values["ob_found"] == (60, 80)
    assert all(np.array_equal(nudges[key], k[key]) for key in k)
    assert made["made_by"] == d["made_by"]


def test_what_a_copy_cannot_take_is_left_and_said():
    d = saved({"fx_src": "upload", "mystery": True}, files={"fx": "my fertility.csv"})
    d["inputs"].update(ps_years=10**6, s_tfr="high", init="oval", gone_control=3)
    del d["inputs"]["g_out"]
    d["nudges"]["mx"] = [[99] * inputs.N5] * 2
    values, nudges, notes, _ = settings.parse(json.dumps(d), PAGE)
    for i in ("ps_years", "s_tfr", "init", "gone_control", "g_out"):
        assert i not in values
    assert "mx" not in nudges and set(nudges) == {"fx", "nu", "nu_in"}
    text = " ".join(notes)
    assert "“mx”" not in text
    for said in ("gone_control", "Years recorded", "Total fertility rate", "Initial age structure",
                 # the nudges by their page's name, not their key (the UI audit, X-20)
                 "Peak out-migration rate", "▲▼ changes on Mortality", "my fertility.csv",
                 "choose it again on "
                 "Fertility", "loaded hidden"):
        assert said in text, said


@pytest.mark.parametrize("text", ["", "not json", "[1, 2]", '{"format": "other"}',
                                  json.dumps({"format": settings.FORMAT, "format_version": 99})])
def test_another_file_is_refused(text):
    with pytest.raises(settings.NotSettings):
        settings.parse(text, PAGE)


def test_save_and_load_in_the_app(tmp_path):
    """The Save button writes the page's settings and ▲▼ changes; loading a file sets the ▲▼
    changes and reports (the inputs go to the browser, which a test server has not)."""
    with test_server(App.app, client_data={"output_hidden": True}, timeout_secs=600) as ts:
        ts.set_inputs(**_browser_start())
        ts.set_inputs(s_tfr=6.0, sc_a_start=0.0, mx_sex="both")
        ts.set_inputs(mx_up_3=1)
        d = json.loads(_download(ts, "settings_save"))
        assert d["inputs"]["s_tfr"] == 6.0 and d["inputs"]["sc_a_start"] == 0.0
        assert d["nudges"]["mx"][0][3] == 1 and d["nudges"]["mx"][1][3] == 1
        d["nudges"]["mx"][0][3] = 5
        path = tmp_path / "s.json"
        path.write_text(json.dumps(d), encoding="utf-8")
        ts.set_inputs(**{".clientdata_output_settings_note_hidden": False})
        ts.set_inputs(settings_file=[{"name": "s.json", "datapath": str(path)}])
        assert "Loaded" in _html(ts.get_output("settings_note"))
        assert json.loads(_download(ts, "settings_save"))["nudges"]["mx"][0][3] == 5
        path.write_text("nothing", encoding="utf-8")
        ts.set_inputs(settings_file=[{"name": "t.json", "datapath": str(path)}])
        assert "Nothing loaded" in _html(ts.get_output("settings_note"))
        assert ts.is_ok, ts.error


def _download(ts, name):
    from test_download_records import download
    blob = download(ts, name)
    return blob[1] if isinstance(blob, tuple) else blob
