"""The Networks panel's selections and drawings (app/networks.py) and the GraphML download
(spehs.spehr.to_graphml), on the hand-made graph case of test_spehr_analysis.py: twins 6 and 7
born to 2 and 3; 8 born to 6; 9 born to both twins; 11 born to 4 and 10; 2 and 3 married, 3
and 4 in an affair, 5 and 6 married; 5 infected by 4. The extracts themselves are tested there,
against the SQL."""

import xml.etree.ElementTree as ET

import matplotlib
import numpy as np
import pytest

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

import networks  # noqa: E402
from popsims import spehs_spehr as RS  # noqa: E402
from spehs import spehr  # noqa: E402
from test_spehr_analysis import edge_cases  # noqa: E402


@pytest.fixture(scope="module")
def case():
    tabs = edge_cases()["graph-relations-kin-partners"]
    return tabs, RS.analyse(tabs, 0, "standard")


def test_family(case):
    _, A = case
    up, children, grand = networks.family(A, 9)
    assert up == {"F": 6, "M": 7, "FF": 2, "FM": 3, "MF": 2, "MM": 3}
    assert (children, grand) == ([], {})
    up, children, grand = networks.family(A, 2)
    # 9's parents are both 2's children; it is drawn under the first, 6
    assert (up, children, grand) == ({}, [6, 7], {6: [8, 9]})


def test_partners_and_networks(case):
    _, A = case
    assert networks.partners(A, 3) == ([2, 4], [], [(2, 3, False), (3, 4, True)])
    assert networks.partners(A, 2) == ([3], [4], [(2, 3, False), (3, 4, True)])
    assert networks.partners(A, 8) == ([], [], [])
    share, n, largest = networks.size_shares(A)
    assert (n, largest) == (5, 3)
    assert share[:2] == [40.0, 60.0] and sum(share) == 100.0


def test_example_person(case):
    tabs, A = case
    # 5: infected by 4 (3 points) and one partner (1); 6: a partner, two parents and two
    # children (1 + 2 + 2); 2: a partner and two children (1 + 2); 3: two partners (2)
    assert networks.example_person(A, networks.infection_types(tabs)) == 6


def test_chain(case):
    tabs, A = case
    types = networks.infection_types(tabs)
    assert types == {62}
    up, down = networks.chain(A, 5, types)
    assert [(x, s, str(t)[:10]) for x, s, t in up] == [(5, 4, "2025-09-01")]
    assert down == []
    up, down = networks.chain(A, 4, types)
    assert up == [] and [(x, s) for x, s, _ in down] == [(5, 4)]


def test_people(case):
    tabs, _ = case
    # household 24 has a key of its own, equal to person 6's (as in SPEHS databases)
    n = dict(tabs["State_Numbers"])
    for c, v in (("State_ID", 24), ("State_Type_ID", 3), ("Attribute_Type_ID", spehr.AT_KEY),
                 ("State_Number", 106), ("Observation_Event_ID", 1)):
        n[c] = np.append(n[c], v)
    who = networks.people(dict(tabs, State_Numbers=n))
    assert who[6] == (106, "Female") and who[7] == (107, "Male") and who[10] == (110, None)
    assert 12 not in who and 24 not in who
    root = ET.fromstring(spehr.to_graphml(dict(tabs, State_Numbers=n), case[1]))
    assert 'id="p24"' not in ET.tostring(root, encoding="unicode")


def test_drawings_run(case):
    tabs, A = case
    who, types = networks.people(tabs), networks.infection_types(tabs)
    for pid in (None, 2, 3, 5, 9, 12):
        fig, axes = plt.subplots(1, 3)
        networks.draw_family(axes[0], A, who, pid, "Family")
        networks.draw_partners(axes[1], A, who, pid, "Partners")
        networks.draw_chain(axes[2], A, who, pid, types, "Infections")
        fig.canvas.draw()
        plt.close(fig)


def test_graphml(case):
    tabs, A = case
    root = ET.fromstring(spehr.to_graphml(tabs, A))
    ns = {"g": "http://graphml.graphdrawing.org/xmlns"}
    keys = {k.get("id"): k.get("attr.name") for k in root.findall("g:key", ns)}
    graph = root.find("g:graph", ns)
    nodes = {n.get("id"): {keys[d.get("key")]: d.text for d in n.findall("g:data", ns)}
             for n in graph.findall("g:node", ns)}
    edges = [(e.get("source"), e.get("target"), e.get("directed"),
              {keys[d.get("key")]: d.text for d in e.findall("g:data", ns)})
             for e in graph.findall("g:edge", ns)]
    assert nodes["p6"]["person_key"] == "106" and nodes["p6"]["sex"] == "Female"
    rel = [e for e in edges if e[3]["kind"] == "relation"]
    assert len(rel) == len(A["A_Relations"]["Person_ID"])
    assert ("p2", "p6", None, {"kind": "relation", "relation":
            "Birth, happens to mother, person / Birth, starts, person", "event_id": "6",
            "time": "2025-03-01T00:00:00"}) in edges
    partner = sorted((a, b, d, x["relation"], x["union_id"]) for a, b, d, x in edges
                     if x["kind"] == "partner")
    assert partner == [("p2", "p3", "false", "Wife / Husband", "20"),
                       ("p3", "p4", "false", "Affair partner / Affair partner", "21"),
                       ("p5", "p6", "false", "Husband / Wife", "22")]
