"""Drawings of the SPEHR graph extracts for the SPEHS tab's Networks panel
(docs/design/spehr-graph.md, path c): partner networks by size, and one person's family tree,
partners and transmission chain. The extracts (A_Kin, A_Partners, A_Partner_Networks,
A_Relations) come from the Rust analyses; this module only selects their rows and lays them out.
Persons are shown by simulation key, as the tab chooses them."""

import numpy as np

from spehs import spehr

COL_F, COL_M, GREY = "#c2410c", "#1d4ed8", "#6b7280"
# network sizes, as (smallest, largest, label)
SIZE_BINS = ((2, 2, "2"), (3, 5, "3–5"), (6, 10, "6–10"), (11, 30, "11–30"),
             (31, 100, "31–100"), (101, 1000, "101–\n1,000"), (1001, np.inf, "over\n1,000"))
AFFAIR = 4   # Membership_Type_ID of an affair partner (wife 2, husband 3)
PERSON = 2   # State_Type_ID of a person


def size_shares(A):
    """The percentage of people with a partner whose network's size is in each of SIZE_BINS,
    the number of people with a partner, and the largest network's size."""
    size = np.asarray(A["A_Partner_Networks"]["Network_Size"])
    if not len(size):
        return [0.0] * len(SIZE_BINS), 0, 0
    return ([100.0 * np.mean((size >= lo) & (size <= hi)) for lo, hi, _ in SIZE_BINS],
            len(size), int(size.max()))


def people(tables):
    """Person's State_ID -> (simulation key or None, "Female", "Male" or None), for every person
    state with a key or a sex row (SPEHS databases have one of each per person; households have
    keys too, of their own)."""
    n = tables["State_Numbers"]
    sid, att = np.asarray(n["State_ID"]).tolist(), np.asarray(n["Attribute_Type_ID"]).tolist()
    val = np.asarray(n["State_Number"]).tolist()
    typ = np.asarray(n["State_Type_ID"]).tolist()
    key, sex = {}, {}
    for s_, a, v, t in zip(sid, att, val, typ):
        if t != PERSON:
            continue
        if a == spehr.AT_KEY:
            key[s_] = int(v)
        elif a == spehr.AT_SEX:
            sex[s_] = {0: "Female", 1: "Male"}.get(int(v))
    return {s_: (key.get(s_), sex.get(s_)) for s_ in set(key) | set(sex)}


def _plural(n, word):
    return f"{n:,} {word if n == 1 else word + 's'}"


def _colour(sex):
    return COL_F if sex == "Female" else COL_M if sex == "Male" else GREY


def _node(ax, x, y, pid, who, me=False, label=True, small=False, below=False):
    """A person's dot, coloured by sex, labelled with the key above it (or below, to stagger a
    crowded row); the chosen person larger and ringed."""
    key, sex = who.get(pid, (None, None))
    ax.scatter([x], [y], s=150 if me else 25 if small else 70, color=_colour(sex), zorder=3,
               edgecolors="black" if me else "white", linewidths=2 if me else 0.8)
    if label:
        ax.annotate("?" if key is None else str(key), (x, y), xytext=(0, -9 if below else 7),
                    textcoords="offset points", ha="center", va="top" if below else "baseline",
                    fontsize=7, zorder=4)


def _blank(ax, title, text):
    ax.set_title(title, fontsize=10)
    ax.text(0.5, 0.5, text, ha="center", va="center", fontsize=9, color=GREY,
            transform=ax.transAxes, wrap=True)
    ax.set_axis_off()


def family(A, pid):
    """The person's family tree from A_Kin: ancestors as {line: Person_ID} (each line its
    sexes from the person outward, as in A_Kin), children [Person_ID], and grandchildren
    {child: [Person_ID]}."""
    k = A["A_Kin"]
    per, anc, gen = (np.asarray(k[c]) for c in ("Person_ID", "Ancestor_ID", "Generation"))
    line = np.asarray(k["Line"], dtype=object)
    up = {line[i]: int(anc[i]) for i in np.flatnonzero(per == pid)}
    children = sorted(int(c) for c in per[(anc == pid) & (gen == 1)])
    grand = {}
    for y in sorted(set(per[(anc == pid) & (gen == 2)].tolist())):
        # drawn under the first of its parents who is a child of the person
        c = min(set(anc[(per == y) & (gen == 1)].tolist()) & set(children))
        grand.setdefault(int(c), []).append(int(y))
    return up, children, grand


def draw_family(ax, A, who, pid, title):
    """A pedigree: ancestors above by line (the mother's side on the left), the person, then
    children and grandchildren below."""
    if pid is None:
        return _blank(ax, title, "Not in this database")
    up, children, grand = family(A, pid)
    if not (up or children):
        return _blank(ax, title, "No parents or children recorded")
    pos = {"": (0.0, 0.0)}
    for ln in sorted(up, key=len):
        g = len(ln)
        slot = sum((0 if c == "F" else 1) << (g - 1 - j) for j, c in enumerate(ln))
        pos[ln] = ((slot + 0.5) / 2 ** g - 0.5, float(g))
    for ln, a in up.items():
        (x0, y0), (x1, y1) = pos[ln[:-1]], pos[ln]
        ax.plot([x0, x1], [y0, y1], color=GREY, lw=0.8, zorder=1)
        _node(ax, x1, y1, a, who)
    n_g = sum(len(v) for v in grand.values())
    gx = iter((np.arange(n_g) + 0.5) / max(n_g, 1) - 0.5) if n_g else iter(())
    for i, c in enumerate(children):
        cx = (i + 0.5) / len(children) - 0.5
        ax.plot([0, cx], [0, -1], color=GREY, lw=0.8, zorder=1)
        for y in grand.get(c, []):
            x = next(gx)
            k = int(round((x + 0.5) * n_g - 0.5))
            ax.plot([cx, x], [-1, -2], color=GREY, lw=0.6, zorder=1)
            _node(ax, x, -2, y, who, label=n_g <= 24, below=n_g > 4 and k % 2 == 1)
        _node(ax, cx, -1, c, who, label=len(children) <= 24,
              below=len(children) > 4 and i % 2 == 1)
    _node(ax, 0, 0, pid, who, me=True)
    top = max((len(ln) for ln in up), default=0)
    ax.set_ylim(-2.6 if n_g else -1.6 if children else -0.6, top + 0.6)
    ax.set_xlim(-0.55, 0.55)
    ax.set_yticks([g for g in (3, 2, 1, 0, -1, -2) if -2 <= g <= top],
                  [{3: "great-grandparents", 2: "grandparents", 1: "parents", 0: "person",
                    -1: "children", -2: "grandchildren"}[g] for g in (3, 2, 1, 0, -1, -2)
                   if -2 <= g <= top], fontsize=8)
    ax.set_xticks([])
    for s in ("top", "right", "bottom"):
        ax.spines[s].set_visible(False)
    # two lines, as the other drawings' titles: the generation labels narrow this panel
    ax.set_title(title.replace(": ", "\n", 1), fontsize=10)


def partners(A, pid):
    """The person's partners (ring 1) and their partners (ring 2), and the partnerships among
    them as (Person_ID, Partner_ID, affair) with Person_ID < Partner_ID."""
    p = A["A_Partners"]
    a, b = np.asarray(p["Person_ID"]), np.asarray(p["Partner_ID"])
    affair = np.asarray(p["Membership_Type_ID"]) == AFFAIR
    ring1 = sorted(set(b[a == pid].tolist()))
    ring2 = sorted(set(b[np.isin(a, ring1)].tolist()) - set(ring1) - {pid})
    shown = {pid, *ring1, *ring2}
    edges = {}
    for i in np.flatnonzero(np.isin(a, list(shown)) & np.isin(b, list(shown)) & (a < b)):
        # a pair in a marriage and an affair is drawn as the marriage
        key = (int(a[i]), int(b[i]))
        edges[key] = edges.get(key, True) and bool(affair[i])
    return ring1, ring2, [(x, y, f) for (x, y), f in sorted(edges.items())]


# the most partners' partners drawn; more are counted in the title only
MAX_OUTER = 60


def draw_partners(ax, A, who, pid, title):
    """The person at the centre, partners on the inner ring, their partners outside (up to
    MAX_OUTER), each near the partner who links them; marriages solid, affairs dashed."""
    if pid is None:
        return _blank(ax, title, "Not in this database")
    ring1, ring2, edges = partners(A, pid)
    if not ring1:
        return _blank(ax, title, "No partners recorded")
    n_outer = len(ring2)
    if n_outer > MAX_OUTER:
        ring2 = []
        edges = [e for e in edges if e[0] in {pid, *ring1} and e[1] in {pid, *ring1}]
    pos = {pid: (0.0, 0.0)}
    for i, q in enumerate(ring1):
        t = 2 * np.pi * i / len(ring1)
        pos[q] = (np.cos(t), np.sin(t))
    # each outer person near the first inner partner that links them
    first = {}
    for x, y, _ in edges:
        for u, v in ((x, y), (y, x)):
            if u in ring2 and v in ring1:
                first.setdefault(u, v)
    by = {}
    for u in ring2:
        by.setdefault(first.get(u), []).append(u)
    for q, outer in by.items():
        t0 = np.arctan2(*pos[q][::-1]) if q is not None else 0.0
        # each inner partner's share of the outer ring, less a gap
        span = 0.85 * min(2 * np.pi / max(len(ring1), 1), np.pi)
        for j, u in enumerate(outer):
            t = t0 + span * ((j + 0.5) / len(outer) - 0.5)
            pos[u] = (2 * np.cos(t), 2 * np.sin(t))
    many = len(pos) > 30
    for x, y, affair in edges:
        (x0, y0), (x1, y1) = pos[x], pos[y]
        ax.plot([x0, x1], [y0, y1], color=GREY, lw=0.5 if many else 0.8,
                alpha=0.5 if many else 1.0, ls="--" if affair else "-", zorder=1)
    for q, (x, y) in pos.items():
        inner = q in ring1 and len(ring1) <= 16
        _node(ax, x, y, q, who, me=q == pid, small=many and q != pid,
              label=q == pid or inner or (not many and q in ring2))
    r = 2.4 if ring2 else 1.4
    ax.set_xlim(-r, r)
    ax.set_ylim(-r, r)
    ax.set_aspect("equal")
    ax.set_axis_off()
    outer = f"{n_outer} of theirs" + (" (not drawn)" if n_outer > MAX_OUTER else "")
    ax.set_title(f"{title}\n{_plural(len(ring1), 'partner')}, {outer}", fontsize=10)


def example_person(A, types):
    """A person whose drawings show much and stay readable: with 1-6 partners and at most 30
    partners' partners; the most points for being infected by someone recorded (3), ancestors
    and children (up to 6 each) and partners (up to 4); the smallest Person_ID among ties. None
    if no one has a partner."""
    p = A["A_Partners"]
    pairs = sorted(set(zip(np.asarray(p["Person_ID"]).tolist(),
                           np.asarray(p["Partner_ID"]).tolist())))
    ring1 = {}
    for a, b in pairs:
        ring1.setdefault(a, []).append(b)
    k = A["A_Kin"]
    per, anc, gen = (np.asarray(k[c]).tolist() for c in ("Person_ID", "Ancestor_ID",
                                                          "Generation"))
    ups, kids = {}, {}
    for x, a, g in zip(per, anc, gen):
        ups[x] = ups.get(x, 0) + 1
        if g == 1:
            kids[a] = kids.get(a, 0) + 1
    r = A["A_Relations"]
    keep = np.isin(np.asarray(r["Influence_Type_ID"]), list(types))
    sourced = set(np.asarray(r["Person_ID"])[keep].tolist())
    best, out = None, None
    for x, qs in ring1.items():
        outer = sum(len(ring1.get(q, ())) - 1 for q in qs)
        if not (1 <= len(qs) <= 6 and outer <= 30):
            continue
        score = (3 * (x in sourced) + min(ups.get(x, 0), 6) + min(kids.get(x, 0), 6)
                 + min(len(qs), 4))
        if best is None or score > best or (score == best and x < out):
            best, out = score, x
    return out


def infection_types(tables):
    """The influence types in the concept "HIV infection" (11): the infected person's."""
    a = tables["Analysis_Influence_Types"]
    c = np.asarray(a["Analysis_Concept_ID"]) == 11
    return set(np.asarray(a["Influence_Type_ID"])[c].tolist())


def chain(A, pid, types, depth=2):
    """Who infected whom around the person, from A_Relations: the sources back to the first
    recorded one, [(Person_ID, its source, time)], and the people the person infected and those
    they infected, to `depth` generations, [(Person_ID, its source, time)]."""
    r = A["A_Relations"]
    keep = np.isin(np.asarray(r["Influence_Type_ID"]), list(types))
    infected = np.asarray(r["Person_ID"])[keep]
    source = np.asarray(r["Other_Person_ID"])[keep]
    when = np.asarray(r["Event_Timestamp"])[keep]
    src = {int(i): (int(s), when[k]) for k, (i, s) in enumerate(zip(infected, source))}
    up, x, seen = [], pid, {pid}
    while x in src and src[x][0] not in seen:
        s, t = src[x]
        up.append((x, s, t))
        seen.add(s)
        x = s
    down, front = [], [pid]
    for _ in range(depth):
        nxt = []
        for f in front:
            for k in np.flatnonzero(source == f):
                i = int(infected[k])
                if i not in seen:
                    seen.add(i)
                    down.append((i, f, when[k]))
                    nxt.append(i)
        front = nxt
    return up, down


def draw_chain(ax, A, who, pid, types, title):
    """The transmission chain through the person, by generation from the first recorded
    source: each arrow from the source to the infected, labelled with the year."""
    if pid is None:
        return _blank(ax, title, "Not in this database")
    up, down = chain(A, pid, types)
    if not (up or down):
        recorded = np.isin(np.asarray(A["A_Relations"]["Influence_Type_ID"]), list(types)).any()
        return _blank(ax, title, "Neither infected by nor infecting anyone recorded" if recorded
                      else "No infections recorded (an HDSS does not observe them)")
    gen = {pid: 0}
    for i, (_x, s, _t) in enumerate(up):
        gen[s] = -(i + 1)
    for x, s, _t in down:
        gen[x] = gen[s] + 1
    rows = {}
    for q, g in sorted(gen.items(), key=lambda kv: (kv[1], kv[0])):
        rows.setdefault(g, []).append(q)
    pos = {}
    for g, qs in rows.items():
        for j, q in enumerate(qs):
            pos[q] = (float(g), (j + 0.5) / len(qs) - 0.5 if len(qs) > 1 else 0.0)
    for x, s, t in up + down:
        (x0, y0), (x1, y1) = pos[s], pos[x]
        ax.annotate("", (x1, y1), (x0, y0), zorder=1,
                    arrowprops=dict(arrowstyle="-|>", color=GREY, lw=0.8, shrinkA=6, shrinkB=6))
        if len(gen) <= 16:
            ax.text((x0 + x1) / 2, (y0 + y1) / 2 + 0.04, str(t)[:4], fontsize=6.5,
                    color=GREY, ha="center")
    for q, (x, y) in pos.items():
        _node(ax, x, y, q, who, me=q == pid, label=len(pos) <= 40)
    lo, hi = min(gen.values()), max(gen.values())
    ax.set_xlim(lo - 0.5, hi + 0.5)
    ax.set_ylim(-0.6, 0.6)
    ax.set_xticks(range(lo, hi + 1), [f"{g:+d}" if g else "person" for g in range(lo, hi + 1)],
                  fontsize=8)
    ax.set_xlabel("Generations of transmission", fontsize=8)
    ax.set_yticks([])
    for s in ("top", "right", "left"):
        ax.spines[s].set_visible(False)
    ax.set_title(f"{title}\n{len(up)} back, {len(down)} infected after", fontsize=10)
