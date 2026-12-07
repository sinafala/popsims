"""The desktop program from the source: the server answers only its own pages, the self-test
passes, and the licence notices name every package the program runs with."""

import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from popsims_desktop import launcher, notices, paths  # noqa: E402
from popsims_desktop.server import AppServer  # noqa: E402


@pytest.fixture(scope="module")
def app():
    paths.prepare()
    import app as popsims_app
    return popsims_app.app


def test_the_server_answers_its_own_pages_only(app):
    server = AppServer(app, port=0).start()
    try:
        server.wait_ready()
        with urllib.request.urlopen(server.url, timeout=10) as r:
            assert r.status == 200 and b'data-value="SPEHS"' in r.read()
        req = urllib.request.Request(server.url, headers={"Host": f"evil.example:{server.port}"})
        with pytest.raises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(req, timeout=10)
        assert e.value.code == 403
    finally:
        server.stop()


def test_self_test(tmp_path, capsys):
    report = tmp_path / "report.json"
    assert launcher.main(["--self-test", "--report", str(report), "--data-dir",
                          str(tmp_path)]) == 0
    r = json.loads(report.read_text())
    assert r["passed"] and r["page_has_tabs"] and r["page_has_guides"]


def test_notices_name_every_package():
    text = notices.third_party_text()
    for name in ("shiny", "numpy", "matplotlib", "duckdb", "uvicorn", "pywebview"):
        assert f"\n  {name} " in text.lower() or f"\n  {name.capitalize()} " in text, name
    assert "Python " in text
    # the vendored Plotly (vendor/README.md), with its licence text
    assert "\n  Plotly.js 2.35.2: MIT" in text and "Copyright (c) 2021 Plotly, Inc" in text
