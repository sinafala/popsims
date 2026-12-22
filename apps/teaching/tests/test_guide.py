"""The Guide (app/guide.py, app/guide_parts.py) against the app it describes.

- Every control on the app's page is in the Guide once, and the Guide has no control the app
  does not have: its tables take each label, range, choice and starting value from the page.
- A control the server draws later is named as the app's code names it.
- Every view of every page is described, in the app's order; so is every download button.
- Every page of the Guide fills, and every link between its topics leads to a topic.
- The paper the Guide links to is built from the current sources (where they are present).
"""

import re
import sys
from pathlib import Path

import pytest

import app as App
import guide
import guide_parts as gp
import guides
import help
from common import PAGES, PAPER_FILE, PF, PG, PS, WWW

PAGE = App.PAGE
APP = Path(guide.__file__).resolve().parent
REPO = APP.parents[2]
# buttons the Guide describes in words, not row by row: the guided examples' start buttons
# ("On every page") and the ▲▼ nudges (one row for each page's set)
NUDGE = re.compile(r"^(fx|mx|nu)_(up|dn)_\d+$")
NUDGES = {"fx_nudge", "mx_nudge", "nu_nudge"}
START = re.compile(r"^g_[a-z]+_start$")


def _described():
    ids = [i for g in gp.GROUPS.values() for i in g]
    ids += [i for views in gp.VIEWS.values() for v in views for i in v.controls]
    return ids


def _source():
    return "\n".join(p.read_text(encoding="utf-8") for p in sorted([*APP.glob("*.py"), *APP.glob("popsims/*.py")])
                     if not p.name.startswith("guide"))


def test_the_page_reader_reads_labels():
    i = PAGE.inputs
    assert i["s_tfr"].label == "Total fertility rate (level)"
    assert i["auto"].label == "Re-run when inputs change" and i["run"].label == "Run the forecast"
    assert i["init"].labels[0] == "Stable (from the rates)"
    assert i["sm_src"].labels == ["Gwembe table (the model's own)", "Model (sliders)",
                                  "My own file"]
    assert i["ps_consent"].post == "%" and i["s_tfr"].post == ""
    assert all(len(x.labels) == len(x.choices) for x in i.values()
               if x.kind in ("radio", "select"))


def test_every_control_is_described_once():
    ids = _described()
    assert len(ids) == len(set(ids)), sorted(i for i in ids if ids.count(i) > 1)
    assert set(ids) == set(gp.CONTROLS), set(ids) ^ set(gp.CONTROLS)
    on_page = {i for i in PAGE.inputs if not NUDGE.match(i) and not START.match(i)}
    levers_b = {c.pair for c in gp.CONTROLS.values() if c.pair}
    assert on_page - set(ids) - levers_b == set(), "controls the Guide does not describe"
    for i in levers_b:           # scenario B's lever is its A's row
        assert i in PAGE.inputs and i.replace("_b_", "_a_") in ids


def test_the_tables_follow_the_app_and_group_what_is_alike():
    """Each table lists its controls in the app's order (Sex ratio at birth moved above Over the
    projection on 2026-12-09 and the Guide's stayed below), and the end values and knots of a
    changing schedule are one row each (the UI audit, X-2)."""
    order = list(PAGE.inputs)
    tables = list(gp.GROUPS.values()) + [v.controls for vs in gp.VIEWS.values() for v in vs]
    for ids in tables:
        on_page = [i for i in ids if i in PAGE.inputs]
        assert on_page == sorted(on_page, key=order.index), on_page
    fx = gp.controls("fx", PAGE)
    assert fx.count("Knots of the curve") == 1 and fx.count("At the end") == 1
    assert "**At the end:** Total fertility rate (level); Timing; Spread" in fx


def test_controls_take_their_names_and_values_from_the_app():
    src = _source()
    for i in _described():
        c, inp = gp.CONTROLS[i], PAGE.inputs.get(i)
        if inp is None:
            # drawn by the server, or a set of buttons: the Guide's own words
            assert c.label and c.values, i
            if i not in NUDGES:
                name = c.label.split(" (of the database)")[0]
                assert f'"{name}"' in src, (i, name)
        elif inp.label:
            # the app's own; the Guide's words for the values of a text box, and of a choice too
            # long to list
            assert c.label is None and (c.values is None or inp.kind == "text"
                                        or len(inp.choices) > 12), i
        else:
            assert c.label, i                                   # the app shows no label
        assert gp.label(i, PAGE) and c.what.endswith((".", ")")), i


def test_every_view_is_described():
    levels = {"main"} | {navset for navset, _ in PAGES.values()}      # sections and pages
    assert set(gp.VIEWS) == set(PAGE.navsets) - levels
    for navset, views in gp.VIEWS.items():
        assert [v.name for v in views] == PAGE.navsets[navset], navset
        assert all(len(v.what) > 60 for v in views), navset


def test_every_download_button_is_listed():
    src = _source()
    buttons = set(re.findall(r'ui\.download_button\(\s*f?"[^"]+",\s*"([^"]+)"', src))
    listed = {b for rows in gp.DOWNLOADS.values() for _, b, _ in rows}
    assert buttons and listed == buttons, (listed ^ buttons)


@pytest.mark.parametrize("name", PAGES[PG][1])
def test_a_page_fills(name):
    md = guide.markdown(name, PAGE)
    assert len(md) > 2000 and not re.search(r"\{[a-z_0-9:]+\}", md), name
    # the page as the app shows it
    assert f'id="gd-{guide.GUIDE[name][0].key}"' in str(guide.page(name, PAGE))


def test_a_sections_guide_page_follows_its_pages():
    """A section's Guide page takes the section's pages in the app's order, then How it works
    (Sam's decision 7, 2026-12-09)."""
    at = {k: v[0][1] for k, v in guides.TABS.items()} | {"ex": "Export"}   # Export: Help only
    for section in (PF, PS):
        topics = guide.GUIDE[section]
        assert [at[t.help_key] for t in topics if t.help_key] == list(PAGES[section][1])
        how = [i for i, t in enumerate(topics) if t.key in guide.HOW]
        assert len(how) == 1, section
        assert all(i < how[0] for i, t in enumerate(topics) if t.help_key), section
    assert set(help.HELP_ONLY) == {t.help for ts in guide.GUIDE.values() for t in ts if t.help}


def test_topics_and_links():
    keys = [t.key for topics in guide.GUIDE.values() for t in topics]
    assert len(keys) == len(set(keys))
    text = "\n".join(guide.markdown(name, PAGE) for name in guide.GUIDE)
    links = set(re.findall(r"\]\(#gd-([a-z0-9-]+)\)", text))
    assert links and links <= set(keys), links - set(keys)
    # every page with a guided example has its topic, and its help links there
    assert set(guide.WHERE) == set(guides.TABS)
    for k, (page, topic) in guide.WHERE.items():
        assert page in PAGES[PG][1] and topic.page == k


def test_the_guide_names_the_settings_the_app_has():
    """A few facts the texts state in words, against the app's own inputs."""
    i = PAGE.inputs
    assert (i["g_out"].value, i["g_in"].value) == (15, 15)          # "equal at the start"
    assert (i["ps_va_sens"].value, i["ps_va_spec"].value) == (80, 90)   # the VA formula's values
    assert (i["sc_a_affairs"].value, i["sc_b_affairs"].value) == (1, 0.5)
    assert i["ob_rpy"].lo == 1                                      # "the fewest the page offers"
    md = "\n".join(guide.markdown(name, PAGE) for name in guide.GUIDE)
    assert "0.8π + 0.1(1 − π)" in md and "50 to 100%; starts at 80%" in md


def test_the_paper_is_current():
    """The committed PDF at the top of the repository, and the copy the Guide links to if the app
    carries one, were built from the paper's sources as they are now. The public tree has no
    sources: there the file must simply be the paper."""
    pdf = WWW / PAPER_FILE
    if not (REPO / "docs" / "simulators" / "simulators.tex").is_file():
        assert pdf.is_file() and pdf.read_bytes()[:5] == b"%PDF-"
        return
    sys.path.insert(0, str(REPO / "tools"))
    import paper
    why = paper.problem(app=pdf.is_file())
    assert why is None, why


def test_the_smoke_run_visits_every_page():
    """tools/smoke.py lists the pages it visits; a new page (SPEHS › Mortality & migration,
    2026-12-09) was missing from it, and the smoke run still passed."""
    sys.path.insert(0, str(APP.parent / "tools"))
    import smoke

    pages = {(s, p) for s, (_, ps) in PAGES.items() for p in ps}
    assert pages <= {path for path, _ in smoke.TABS}, pages - {path for path, _ in smoke.TABS}
