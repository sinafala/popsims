"""The app itself loads: every module imports and the Shiny app object exists. (The model tests
call the computation directly, so without this a broken import in a server module would pass
them; the smoke test, tools/smoke.py, then exercises the running app.)"""

import importlib


def test_app_imports():
    app = importlib.import_module("app")
    assert app.app is not None
    for name in ("srv_core", "srv_inputs", "srv_results", "srv_observation", "srv_export",
                 "spehs_tab", "about", "common", "inputs", "observation",
                 "exporters", "mystery", "dictionary", "provenance", "scenarios_tab",
                 "resources"):
        importlib.import_module(name)
