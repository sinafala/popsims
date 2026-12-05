"""The audit of the observed event history (A_Observed_Episodes; Sam, 2026-12-05: "be sure that
these observed intervals and the events in them are temporally and logically consistent ...
explicitly audit and check"; docs/design/observed-episodes.md, section 3).

Three kinds of check, each counted over the rows it applies to:

- **consistency** (must never fail): within a database, the episodes against the observed
  intervals, the persons and the rates tables; truth against observed for one run; the
  Projection tab's truth against its own simulation;
- **plausibility** (a finding, not an error of the tables): women's birth spacing and ages at
  birth, which describe the simulator;
- **coverage** (how well the HDSS saw the truth): observed person-time outside the person's
  time in the area, which a move out and back between two visits produces.

`audit(A, report)` checks one database's analysis (`spehs_spehr.analyse`); `audit_pair` a run's
truth against its observed; `audit_twin_run` the Projection tab's truth against its run.
"""

from dataclasses import dataclass, field

import numpy as np

YEAR_S = 31_557_600
KIND_OF = {"birth": "Born", "in-migration": "In-migration", "death": "Death",
           "out-migration": "Out-migration"}
IN_STARTS = ("In-migration", "first observation after in-migration")
OBSERVATION = ("enrollment", "first observation", "first observation after in-migration",
               "last observation", "end of record")


@dataclass
class Line:
    kind: str            # "consistency", "plausibility" or "coverage"
    what: str
    checked: int = 0
    bad: int = 0
    examples: list = field(default_factory=list)


class Report:
    """Checks counted by name, over every database audited."""

    def __init__(self):
        self.lines = {}

    def add(self, name, what, ok, describe=None, kind="consistency"):
        ok = np.atleast_1d(np.asarray(ok, bool))
        line = self.lines.setdefault(name, Line(kind, what))
        line.checked += ok.size
        bad = np.flatnonzero(~ok)
        line.bad += len(bad)
        if describe is not None:
            for i in bad[:max(0, 3 - len(line.examples))]:
                line.examples.append(describe(int(i)))

    def failures(self, kind="consistency"):
        return {n: x for n, x in self.lines.items() if x.kind == kind and x.bad}


def secs(a):
    """Timestamps as whole seconds (int64); NaT as the smallest int64."""
    return np.asarray(a).astype("datetime64[s]").astype(np.int64)


def nat(a):
    return np.isnat(np.asarray(a))


def ids(a):
    """Optional IDs (None for missing) as int64, -1 for missing."""
    return np.array([-1 if x is None else int(x) for x in a], np.int64)


def _runs(keys):
    """Start and end of each run of equal consecutive keys."""
    keys = np.asarray(keys)
    if len(keys) == 0:
        return np.zeros(0, np.intp), np.zeros(0, np.intp)
    cut = np.flatnonzero(keys[1:] != keys[:-1]) + 1
    return np.r_[0, cut], np.r_[cut, len(keys)]


def audit(A, report, label=""):
    """The consistency of one database's episodes (A: the analysis tables)."""
    E, I = A["A_Observed_Episodes"], A["A_Observed_Intervals"]
    pid, iv, ep = E["Person_ID"], E["Interval"], E["Episode"]
    s0, s1 = secs(E["Start"]), secs(E["Stop"])
    se, xe = np.asarray(E["Start_Event"], object), np.asarray(E["Stop_Event"], object)
    other = ids(E["Other_Person_ID"])
    has_dob = ~nat(E["DOB"])
    dob = secs(E["DOB"])
    ipid, iiv = I["Person_ID"], I["Interval"]
    i0, i1 = secs(I["Start"]), secs(I["Stop"])
    idod_ok = ~nat(I["DOD"])
    idod = secs(I["DOD"])
    n = len(pid)
    at = lambda i: f"{label} person {pid[i]} episode {ep[i]}"  # noqa: E731

    # the persons' DOD and DOB, and where each person's intervals are
    dod = {int(p): int(d) for p, d, ok in zip(ipid, idod, idod_ok) if ok}
    first_iv = {}
    for k, p in enumerate(ipid):
        first_iv.setdefault(int(p), k)
    persons = set(int(p) for p in ipid)

    # each row
    report.add("row: Start <= Stop", "every episode starts before it stops", s0 <= s1, at)
    report.add("row: DOB <= Start", "no episode before the person's birth",
               ~has_dob | (dob <= s0), at)
    report.add("row: Stop <= DOD", "no episode after the person's death",
               np.array([int(p) not in dod or b <= dod[int(p)] for p, b in zip(pid, s1)]), at)
    report.add("row: Years", "Years = (Stop - Start) in years",
               np.isclose(E["Years"], (s1 - s0) / YEAR_S, rtol=0, atol=1e-12), at)
    with np.errstate(invalid="ignore"):
        a0 = np.where(has_dob, (s0 - dob) / YEAR_S, np.nan)
        a1 = np.where(has_dob, (s1 - dob) / YEAR_S, np.nan)
    same = lambda x, y: np.where(np.isnan(y), np.isnan(x), np.isclose(x, y, rtol=0,  # noqa
                                                                     atol=1e-12))
    report.add("row: ages", "Age_Start and Age_Stop = exact ages at Start and Stop",
               same(np.asarray(E["Age_Start"], float), a0)
               & same(np.asarray(E["Age_Stop"], float), a1), at)

    # the intervals: each is its episodes, end to end, and the labels follow
    report.add("person: episodes numbered", "Episode is 1, 2, ... within the person, in order",
               np.array([ep[k] == (1 if k == 0 or pid[k] != pid[k - 1] else ep[k - 1] + 1)
                         for k in range(n)]), at)
    key = pid.astype(np.int64) * 1_000_000 + iv
    b0, b1 = _runs(key)
    ikey = ipid.astype(np.int64) * 1_000_000 + iiv
    where = {int(k): j for j, k in enumerate(ikey)}
    report.add("interval: has episodes", "every observed interval has its episodes",
               np.isin(ikey, key[b0]) if len(b0) else np.ones(len(ikey), bool),
               lambda j: f"{label} person {ipid[j]} interval {iiv[j]}")
    joined, first_ok, last_ok, labels_ok = [], [], [], []
    for a, b in zip(b0, b1):
        j = where.get(int(key[a]))
        if j is None:
            joined.append(False)
            continue
        joined.append(s0[a] == i0[j] and s1[b - 1] == i1[j]
                      and bool(np.all(s0[a + 1:b] == s1[a:b - 1])))
        st, sp = I["Start_Type"][j], I["Stop_Type"][j]
        first_ok.append(se[a] == KIND_OF.get(st, st))
        last_ok.append(xe[b - 1] == KIND_OF.get(sp, sp))
        labels_ok.append(bool(np.all(se[a + 1:b] == xe[a:b - 1])))
    rows = lambda k: f"{label} person {pid[b0[k]]} interval {iv[b0[k]]}"  # noqa: E731
    report.add("interval: joined", "an interval's episodes run end to end from its Start to its"
               " Stop", joined, rows)
    report.add("interval: start label", "the first episode starts with the interval's start type",
               first_ok, rows)
    report.add("interval: stop label", "the last episode stops with the interval's stop type",
               last_ok, rows)
    report.add("interval: inner labels", "each episode starts with the event that stopped the one"
               " before", labels_ok, rows)
    order = np.array([k == 0 or ipid[k] != ipid[k - 1] or i0[k] >= i1[k - 1]
                      for k in range(len(ipid))])
    report.add("person: intervals apart", "a person's intervals are in order and do not overlap",
               order, lambda j: f"{label} person {ipid[j]} interval {iiv[j]}")

    # where each kind of event may be
    last_of_person = np.r_[pid[1:] != pid[:-1], True] if n else np.zeros(0, bool)
    last_of_iv = np.zeros(n, bool)
    last_of_iv[b1 - 1] = True
    first_of_iv = np.zeros(n, bool)
    first_of_iv[b0] = True
    born = se == "Born"
    report.add("event: Born", "'Born' only as the person's first Start, at the DOB",
               (iv[born] == 1) & (ep[born] == 1) & has_dob[born] & (s0[born] == dob[born]),
               lambda k: at(np.flatnonzero(born)[k]))
    death = xe == "Death"
    report.add("event: Death", "'Death' only as the person's last Stop, at the DOD",
               last_of_person[death] & np.array([dod.get(int(p)) == t for p, t in
                                                 zip(pid[death], s1[death])], bool),
               lambda k: at(np.flatnonzero(death)[k]))
    out = xe == "Out-migration"
    report.add("event: Out-migration", "'Out-migration' only as an interval's last Stop",
               last_of_iv[out], lambda k: at(np.flatnonzero(out)[k]))
    moved_in = np.isin(se, IN_STARTS)
    report.add("event: In-migration", "an in-migration only begins an interval (never while"
               " observed in the area)",
               np.r_[first_of_iv[moved_in], xe != "In-migration"],
               lambda k: f"{label} an in-migration inside an interval")
    report.add("event: nothing after death", "no event after a Death in the same person",
               np.array([not (death[k] and not last_of_person[k]) for k in range(n)], bool), at)

    # births: the child is there, born then, to this mother
    child_dob, child_mother = {}, {}
    for k in range(n):
        if ep[k] == 1 or k == 0 or pid[k] != pid[k - 1]:
            child_dob.setdefault(int(pid[k]), int(dob[k]) if has_dob[k] else None)
    for p, m in zip(E["Person_ID"], E["Mother_ID"]):
        if m is not None:
            child_mother.setdefault(int(p), int(m))
    bi = np.flatnonzero(xe == "Birth")
    named = other[bi] >= 0
    report.add("birth: child named", "a Birth names the child (Other_Person_ID)", named,
               lambda k: at(bi[k]))
    bk = bi[named]
    mother = np.asarray(E["Sex"], object)[bk] == "Female"
    report.add("birth: child in the database", "a woman's child is a person of the database,"
               " observed from the birth", np.isin(other[bk][mother], list(persons)),
               lambda k: at(bk[mother][k]))
    report.add("birth: a man's child born elsewhere", "a man's child born to a mother outside the"
               " area (not in the database)", np.isin(other[bk][~mother], list(persons)),
               lambda k: at(bk[~mother][k]), kind="coverage")
    report.add("birth: child's DOB", "the child's DOB is the Birth's Stop",
               np.array([child_dob.get(int(c)) == int(t) for c, t in zip(other[bk], s1[bk])
                         if int(c) in child_dob], bool),
               lambda k: f"{label} a child's DOB differs from the birth")
    fem = np.asarray(E["Sex"], object)[bk] == "Female"
    report.add("birth: child's mother", "a woman's Birth names a child whose mother is she",
               np.array([child_mother.get(int(c), int(p)) == int(p)
                         for c, p in zip(other[bk][fem], pid[bk][fem])], bool),
               lambda k: f"{label} a child's Mother_ID is not the mother of its birth")

    # partners: a marriage or separation is the spouse's too, at the same instant
    pair_rows = {}
    for k in np.flatnonzero(np.isin(xe, ("Marriage", "Separation"))):
        pair_rows[(int(pid[k]), xe[k], int(s1[k]))] = int(other[k])
    covers = {}
    for p, a, b in zip(ipid, i0, i1):
        covers.setdefault(int(p), []).append((int(a), int(b)))
    recip = []
    for (p, kind, t), o in pair_rows.items():
        if o < 0 or o not in covers or not any(a <= t <= b for a, b in covers[o]):
            continue
        recip.append(pair_rows.get((o, kind, t)) == p)
    report.add("partners: both sides", "a Marriage or Separation is the spouse's too (when the"
               " spouse is observed then)", recip, lambda k: f"{label} a one-sided union event")

    # the counts: every event once, as the rates count them; the same person-time
    rates, ev_rates = A["A_Time_Sex_Age_Rates"], A["A_Time_Sex_Age_Event_Rates"]
    with_dob = has_dob
    ours = {}
    for k in np.flatnonzero(with_dob):
        if xe[k] not in OBSERVATION and not xe[k].endswith("(mother-to-child)"):
            ours[xe[k]] = ours.get(xe[k], 0) + 1
        if first_of_iv[k] and se[k] in IN_STARTS:
            ours["In-migration"] = ours.get("In-migration", 0) + 1
    theirs = {}
    for kind, nev in zip(ev_rates["Event_Kind"], ev_rates["Events"]):
        if ":" not in kind:                       # not the "Death: cause" kinds
            theirs[kind] = theirs.get(kind, 0) + int(nev)
    kinds = sorted(set(ours) | set(theirs))
    report.add("counts: event rates", "events by kind equal A_Time_Sex_Age_Event_Rates",
               [ours.get(k, 0) == theirs.get(k, 0) for k in kinds],
               lambda j: f"{label} {kinds[j]}: episodes {ours.get(kinds[j], 0)}, "
                         f"rates {theirs.get(kinds[j], 0)}")
    report.add("counts: births and deaths", "births and deaths equal A_Time_Sex_Age_Rates",
               [ours.get("Birth", 0) == int(np.sum(rates["Births_Observed"])),
                ours.get("Death", 0) == int(np.sum(rates["Deaths_Observed"]))],
               lambda j: f"{label} {'births' if j == 0 else 'deaths'} differ")
    ey, iy = float(np.sum(E["Years"])), float(np.sum(I["Years"]))
    ry = float(np.sum(rates["Person_Years_Observed"]))
    ey_dob = float(np.sum(np.asarray(E["Years"])[with_dob]))
    report.add("counts: person-time", "the episodes' person-years equal the intervals' and the"
               " rates'", [abs(ey - iy) <= 1e-9 * max(iy, 1), abs(ey_dob - ry) <= 1e-9 * max(ry, 1)],
               lambda j: f"{label} episodes {ey:.6f}, intervals {iy:.6f}, rates {ry:.6f}")

    # plausibility: women's births
    fb = np.flatnonzero((xe == "Birth") & (np.asarray(E["Sex"], object) == "Female"))
    gaps, twins = [], 0
    for a, b in zip(*_runs(pid[fb])):
        t = np.sort(s1[fb[a:b]])
        d = np.diff(t)
        twins += int(np.sum(d == 0))
        gaps.extend(d[d > 0].tolist())
    gaps = np.asarray(gaps) / 86400.0
    report.add("plausibility: birth spacing", "a woman's births at least 270 days apart (twins"
               " apart)", gaps >= 270, lambda k: f"{label} births {gaps[k]:.0f} days apart",
               kind="plausibility")
    age = np.asarray(E["Age_Stop"], float)[fb]
    report.add("plausibility: mother's age", "a woman's age at a birth between 12 and 55",
               (age >= 12) & (age <= 55), lambda k: f"{label} a birth at age {age[k]:.1f}",
               kind="plausibility")
    return report


def audit_pair(At, Ao, report, label="", returns_possible=True):
    """A run's observed database against its truth, person by person (Person_Key)."""
    Et, Eo = At["A_Observed_Episodes"], Ao["A_Observed_Episodes"]
    It, Io = At["A_Observed_Intervals"], Ao["A_Observed_Intervals"]
    tk, ok_ = np.asarray(It["Person_Key"]), np.asarray(Io["Person_Key"])
    report.add("pair: persons", "every person observed lived in the area (by Person_Key)",
               np.isin(ok_, tk), lambda j: f"{label} key {ok_[j]} not in the truth")
    tsex = {int(k): s for k, s in zip(tk, It["Person_Sex"])}
    tdob = {int(k): int(d) for k, d, n in zip(tk, secs(It["DOB"]), nat(It["DOB"])) if not n}
    tdod = {int(k): int(d) for k, d, n in zip(tk, secs(It["DOD"]), nat(It["DOD"])) if not n}
    od, odn = secs(Io["DOB"]), nat(Io["DOB"])
    report.add("pair: sex and DOB", "the HDSS records the true sex and DOB",
               [tsex.get(int(k)) == s and (n or tdob.get(int(k)) == int(d))
                for k, s, d, n in zip(ok_, Io["Person_Sex"], od, odn)],
               lambda j: f"{label} key {ok_[j]}")
    odd, oddn = secs(Io["DOD"]), nat(Io["DOD"])
    report.add("pair: DOD", "a recorded death has the true date",
               [tdod.get(int(k)) == int(d) for k, d, n in zip(ok_, odd, oddn) if not n],
               lambda j: f"{label} a death's date differs")
    # observed events are true events, at the true time
    true_ev = set()
    for k, x, t in zip(Et["Person_Key"], Et["Stop_Event"], secs(Et["Stop"])):
        if x not in OBSERVATION:
            true_ev.add((int(k), x, int(t)))
    for k, x, t in zip(Et["Person_Key"], Et["Start_Event"], secs(Et["Start"])):
        if x in ("Born", "In-migration"):
            true_ev.add((int(k), x, int(t)))
    lived = {}
    for k, a, b in zip(tk, secs(It["Start"]), secs(It["Stop"])):
        lived.setdefault(int(k), []).append((int(a), int(b)))
    here = lambda k, t: any(a <= t <= b for a, b in lived.get(k, []))  # noqa: E731
    recorded = [(int(k), x, int(t)) for k, x, t in zip(Eo["Person_Key"], Eo["Stop_Event"],
                                                        secs(Eo["Stop"])) if x not in OBSERVATION]
    recorded += [(int(k), x, int(t)) for k, x, t in zip(Eo["Person_Key"], Eo["Start_Event"],
                                                         secs(Eo["Start"])) if x == "Born"]
    at_home = [r for r in recorded if here(r[0], r[2])]
    away = [r for r in recorded if not here(r[0], r[2])]
    report.add("pair: events true", "every event the HDSS recorded while the person was in the"
               " area happened, to that person, at that instant",
               [r in true_ev for r in at_home], lambda j: f"{label} key/event/time {at_home[j]}")
    report.add("coverage: events while away", "events the HDSS recorded as in the area while the"
               " person was away (a move out and back it missed)", [False] * len(away),
               lambda j: f"{label} key/event/time {away[j]}",
               kind="coverage" if returns_possible else "consistency")
    # coverage: observed time within the person's true time in the area
    inside, total, contained = 0, 0, []
    for k, a, b in zip(Eo["Person_Key"], secs(Eo["Start"]), secs(Eo["Stop"])):
        ov = sum(max(0, min(b, y) - max(a, x)) for x, y in lived.get(int(k), []))
        inside += ov
        total += b - a
        contained.append(any(x <= a and b <= y for x, y in lived.get(int(k), [])))
    report.add("coverage: episodes within the truth", "each observed episode lies within the"
               " person's time in the area", contained,
               lambda j: f"{label} an observed episode spans time away",
               kind="coverage" if returns_possible else "consistency")
    if not returns_possible:
        report.add("coverage: observed time within the truth", "all observed person-time is time"
                   " in the area", [inside == total],
                   lambda j: f"{label} {total - inside} s observed outside the area")
    return inside, total


def audit_twin_run(At, micro, times, horizon, report, label=""):
    """The Projection tab's truth against its own run: births per mother, deaths, departures."""
    E = At["A_Observed_Episodes"]
    key = np.asarray(E["Person_Key"])
    x = np.asarray(E["Stop_Event"], object)
    born_here = (micro["entry"] == 1) & (micro["mother"] >= 0)
    want = np.bincount(micro["mother"][born_here], minlength=len(micro["sex"]))
    got = np.bincount(key[x == "Birth"], minlength=len(micro["sex"]))
    report.add("run: births per mother", "each woman's births are the run's", want == got,
               lambda i: f"{label} key {i}: run {want[i]}, truth {got[i]}")
    for name, code in (("Death", 1), ("Out-migration", 2)):
        want = np.isfinite(times["exit"]) & (micro["exit"] == code)
        got = np.zeros(len(want), bool)
        got[key[x == name]] = True
        report.add(f"run: {name.lower()}s", f"each {name.lower()} in the run is one in the truth",
                   want == got, lambda i: f"{label} key {i}")
    return report
