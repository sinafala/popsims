"""The desktop program from the source: the server answers only its own pages, the self-test
passes, the licence notices name every package the program runs with, the font list made for
the frozen program holds matplotlib's own fonts only and is used as it is, and the splash and
failure pages say what they should."""

import json
import os
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from popsims_desktop import __version__, fonts, launcher, notices, paths, window  # noqa: E402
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


def test_the_window_test_expects_the_apps_pages(app):
    """`--smoke-test` shows every page and fails unless it saw window.TABS of them, with
    window.GUIDES guided examples: both follow the app's page. (Settings, a new section, made
    16 pages where the test expected 15: caught on 2026-12-08 before a release build ran.)"""
    import common
    popsims_app = sys.modules["app"]
    navsets = popsims_app.PAGE.navsets
    pages = sum(len(navsets[navset]) for navset, _ in common.PAGES.values())
    alone = [s for s in navsets["main"] if s not in common.PAGES]
    assert pages + len(alone) == window.TABS, (pages, alone)
    assert len(popsims_app.guides.GUIDES) == window.GUIDES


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


def test_the_programs_font_list(tmp_path):
    """The list written at build time names matplotlib's own fonts by paths relative to its
    data folder; installed in a cache folder, matplotlib uses it and looks at no other font."""
    made = tmp_path / "made"
    made.mkdir()
    path = fonts.write(made)
    listed = json.loads(path.read_text())
    names = {e["name"] for e in listed["ttflist"]}
    assert "DejaVu Sans" in names and len(listed["ttflist"]) > 30
    assert not any(os.path.isabs(e["fname"]) for e in listed["ttflist"] + listed["afmlist"])
    cache = tmp_path / "cache"
    cache.mkdir()
    assert fonts.install(made, cache) == [path.name]
    assert fonts.install(made, cache) == []                       # the same file: left alone
    code = ("import sys; sys.path.insert(0, sys.argv[1]); from popsims_desktop import fonts; "
            "from matplotlib import font_manager as fm; "
            "print(len(fm.fontManager.ttflist), fonts.all_own(), "
            "fm.findfont(fm.FontProperties(family=['sans-serif'])).endswith('DejaVuSans.ttf'))")
    r = subprocess.run([sys.executable, "-c", code, str(Path(fonts.__file__).parents[1])],
                       env=dict(os.environ, MPLCONFIGDIR=str(cache)), capture_output=True,
                       text=True, timeout=120)
    assert r.stdout.split() == [str(len(listed["ttflist"])), "True", "True"], r.stderr
    assert (cache / path.name).read_bytes() == path.read_bytes()  # matplotlib did not remake it


def test_the_splash_and_failure_pages():
    page = window.splash(__version__)
    assert "Population Simulators" in page and f"popsims {__version__}" in page
    assert "BODY" not in page and "VERSION" not in page

    class Window:
        def load_html(self, html):
            self.html = html

    w = Window()
    window.failed(w, RuntimeError("no <engine> here"), Path("/a/b/popsims.log"), __version__)
    assert "could not start" in w.html and "no &lt;engine&gt; here" in w.html
    assert "/a/b/popsims.log" in w.html and "BODY" not in w.html
