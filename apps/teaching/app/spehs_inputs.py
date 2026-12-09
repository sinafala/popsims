"""SPEHS › Mortality & migration inputs: the background mortality and the migration every SPEHS
run uses, One run's and Scenarios' alike (Sam, 2026-12-09: SPEHS fully separate from
Projection & forecast; then "yes" to one setting for both runs, with tables under the plots).

Until 2026-12-09 SPEHS took these rates from Projection & forecast's Mortality and Migration
pages. Then this page had them, and One run and Scenarios each chose whether to take them (One
run with a radio and a tick box, Scenarios with a tick box, and Scenarios never its mortality),
so the page showed by default a mortality that no run used. Now the page decides for both:

- **Background mortality** (deaths apart from HIV) from the **Gwembe table** (the model's own,
  the default), the **model** (the sliders of Projection & forecast › Mortality, the same
  labels, ranges and starting values: tests/test_coherence.py) or **a file**. With the Gwembe
  table the run is given no schedule and uses its own table, as it always has.
- **Migration**: **none** (a closed population), the **model** (Projection & forecast ›
  Migration's sliders, the default) or **a file**.
- **Single years of age**, for the model and a file: SPEHS steps by months, so age 0 takes the
  infant rate, and a migration peak is the slider's. The Gwembe table keeps its own groups (0,
  1-4, 5-9, ..., 115+).
- **A schedule is read only when chosen**: a file's fault cannot stop a run while the page
  uses the Gwembe table or no migration.
- **Every schedule carries its record** (`made_from`, the form provenance.py writes), so a
  run's downloads say what made its rates.
- No nudges, no mystery population, and the rates do not change over a run."""

import matplotlib.pyplot as plt
import numpy as np
from shiny import reactive, render, ui

import inputs
from common import (AX_LEFT, AX_RIGHT, COL_F, COL_M, FEMALE, MALE, PS, age_labels, desaturate,
                    html_table, where)
import spehs_rust
from rust import demog

PAGE = "Mortality & migration inputs"
WHERE = where(PS, PAGE)
AGES = demog.age_groups(1)
MORT_LABELS = ("Level", "Child vs. adult", "Young adult vs. old age")   # as app.MORT_LABELS
# id -> (label, lowest, highest, starting value, step): Projection & forecast's sliders, the
# same in all five (app.MODEL_SLIDERS, and its Migration page's age pattern)
MORT = {f"sm_zm{k + 1}": (MORT_LABELS[k], *demog.svd_z_range("mort", k), 0.0, 0.1)
        for k in range(3)}
MIG = {"sn_out": ("Peak out-migration rate (per 1,000 per year)", 0.0, 40.0, 15.0, 0.5),
       "sn_in": ("Peak in-migration rate (per 1,000 residents per year)", 0.0, 40.0, 15.0, 0.5),
       "sn_peak": ("Age at the labour-migration peak", 15.0, 35.0, 23.0, 0.5),
       "sn_child": ("Child migration at birth (relative to the peak)", 0.0, 1.0, 0.3, 0.05),
       "sn_ratio": ("Female rate as a share of the male rate", 0.5, 1.5, 1.0, 0.05)}
GWEMBE = "Gwembe table (the model's own)"
NONE = "None (a closed population)"
# each schedule's sources, the default first
SOURCES = {"sm": {"gwembe": GWEMBE, "model": "Model (sliders)", "upload": "My own file"},
           "sn": {"none": NONE, "model": "Model (sliders)", "upload": "My own file"}}
DEFAULT = {"sm": "gwembe", "sn": "model"}
# Projection & forecast's slider of the same meaning: a settings file saved before this page
# existed (version 1) sets these from those, which SPEHS then used (settings.py)
FROM_PF = {"sm_src": "mx_src", "sm_zm1": "s_zm1", "sm_zm2": "s_zm2", "sm_zm3": "s_zm3",
           "sn_src": "nu_src", "sn_out": "g_out", "sn_in": "g_in", "sn_peak": "g_peak",
           "sn_child": "g_child", "sn_ratio": "g_ratio"}
KIND = {"sm": "mortality", "sn": "migration"}

# The Gwembe table: the model's monthly death probabilities by sex in its 25 age groups (0, 1-4,
# 5-9, ..., 115+; spehs.population.age_group), as the engine loads them (spehs_rust.load_mx:
# 115+ dies within the month), as rates per year (a constant hazard over the month: 115+'s is
# infinite), and by single years of age 0 to 115+ for its life table. One run's Rates view
# draws the same from a run; tests/test_coherence.py checks they agree.
GW_STARTS = np.r_[0, 1, np.arange(5, 120, 5)]
with np.errstate(divide="ignore"):
    GW_RATES = -np.log1p(-spehs_rust.load_mx(spehs_rust.data_dir("v0.3")
                                             / spehs_rust.PARAMS["v0.3"])) * 12
GW_SINGLE = GW_RATES[:, np.searchsorted(GW_STARTS, np.arange(116), side="right") - 1]
# the life table's stand-in for an infinite rate (115+): death on average half a month in
OPEN_RATE = 24.0
GW_LABELS = [f"{a}+" if k == len(GW_STARTS) - 1 else
             f"{a}" if a == 0 else f"{a}-{GW_STARTS[k + 1] - 1}" for k, a in enumerate(GW_STARTS)]


def _slider(i, spec):
    label, lo, hi, value, step = spec[i]
    return ui.input_slider(i, label, lo, hi, value, step=step)


def _source(prefix, columns):
    """The choice of the schedule's source, and the file."""
    return [
        ui.input_radio_buttons(f"{prefix}_src", "Schedule from", SOURCES[prefix],
                               selected=DEFAULT[prefix]),
        ui.panel_conditional(
            f"input.{prefix}_src === 'upload'",
            ui.input_file(f"{prefix}_file", "Upload a CSV", accept=[".csv"]),
            ui.help_text(f"Columns: {columns} Until a file is chosen, the sliders below make "
                         "the schedule.")),
    ]


def _plot_card(prefix, title, table_title):
    """A schedule's plot, its line of measures and its table: the card keeps its own height
    whatever the controls beside it (app.input_page)."""
    return ui.card(ui.card_header(title),
                   ui.output_plot(f"{prefix}_plot", height="340px"),
                   ui.output_ui(f"{prefix}_readout"),
                   ui.h6(table_title, class_="mt-3"), ui.output_ui(f"{prefix}_table"),
                   fill=False)


def page(head=None):
    """The page: mortality, then migration, each its controls beside its plot and table."""
    mort = ui.layout_columns(
        ui.card(
            ui.card_header("Background mortality (deaths apart from HIV)"),
            *_source("sm", "age, mx_female, mx_male (deaths per person-year). Ages start at 0 "
                           "and are lower bounds of 1- or 5-year groups; the last row is the "
                           "open group."),
            ui.panel_conditional("output.sm_from === 'model'",
                                 *[_slider(i, MORT) for i in MORT],
                                 ui.help_text("SVD weights in standard deviations across WPP "
                                              "2024 country-years, as on Projection & "
                                              "forecast › Mortality.")),
            ui.download_button("sm_dl", "Download this schedule (CSV)",
                               class_="btn-sm btn-outline-secondary mb-2")),
        _plot_card("sm", "Background death rates by age", "Life tables (radix 1)"),
        col_widths=(3, 9))
    mig = ui.layout_columns(
        ui.card(
            ui.card_header("Migration"),
            *_source("sn", "age, out_female, out_male, in_female, in_male (migrants per "
                           "resident person-year). Ages start at 0. A file of net rates (age, "
                           "nu_female, nu_male) also works: positive values become "
                           "in-migration, negative ones out-migration."),
            ui.panel_conditional("output.sn_from === 'model'",
                                 *[_slider(i, MIG) for i in MIG],
                                 ui.help_text("Rogers-Castro model schedules, as on "
                                              "Projection & forecast › Migration.")),
            ui.panel_conditional("output.sn_from !== 'none'",
                                 ui.download_button("sn_dl", "Download this schedule (CSV)",
                                                    class_="btn-sm btn-outline-secondary mb-2"))),
        _plot_card("sn", "Migration rates by single years of age",
                   "Migration rates (per 1,000 a year)"),
        col_widths=(3, 9))
    used = ui.p("One run and Scenarios both use these rates, and each run's record lists them. "
                "They do not change over a run, and nothing on Projection & forecast changes "
                "them.", class_="text-muted mb-2", style="font-size:0.85rem")
    # padded like the main area of One run's and Scenarios' sidebar layouts (1.5rem), which
    # this page, having no sidebar, would otherwise lack: it ran to the window's edge
    return ui.div(head, used, mort, mig, class_="px-4 pt-4 pb-3")


def life(single):
    """The life table of each sex from death rates by single years of age (the last group
    open; an infinite rate, the Gwembe table's at 115+, as OPEN_RATE): {sex: demog.life_table's
    dict}."""
    single = np.asarray(single, float)
    single = np.where(np.isfinite(single), single, OPEN_RATE)
    return {s: demog.life_table(single[s], 1) for s in (FEMALE, MALE)}


def shown_mx(p):
    """The background death rates by single years of age that a run of `take()`'s dict `p`
    has: its schedule's, or the Gwembe table's (0 to 115+)."""
    return GW_SINGLE if p.get("mx") is None else np.asarray(p["mx"], float)


def source(made):
    """A schedule's source in a few words, from its record (`made_from[kind]`)."""
    src = dict(made).get("Schedule from")
    return f"my own file ({dict(made).get('File')})" if src == "my own file" else src


def uses(p):
    """The sidebar block of One run and Scenarios: what their runs take from this page.
    `p`: `take()`'s dict."""
    lt = life(shown_mx(p))
    made = p["made_from"]
    mort = (f"{source(made['mortality'])}; e₀ {lt[FEMALE]['ex'][0]:.1f} women, "
            f"{lt[MALE]['ex'][0]:.1f} men.")
    mig = (f"{source(made['migration'])}; {1000 * float(np.max(p['out'][1])):.1f} out and "
           f"{1000 * float(np.max(p['inr'][1])):.1f} in per 1,000 a year at men's peak age."
           if "out" in p else "none (a closed population).")
    return ui.div(ui.div(ui.strong("Background mortality:"), f" {mort}"),
                  ui.div(ui.strong("Migration:"), f" {mig}", class_="mt-1"), class_="cross-link")


def sidebar_block(prefix):
    """The sidebar block of One run ("ps") and Scenarios ("sc"): what their runs take from this
    page (`{prefix}_uses`, made by `block`), and a link here (`{prefix}_open`)."""
    return [ui.h6(PAGE, class_="mt-2"),
            ui.output_ui(f"{prefix}_uses"),
            ui.div(ui.input_action_link(f"{prefix}_open", f"Change them on {PAGE}"),
                   class_="cross-link")]


def block(take):
    """`uses` for the page's schedules now, or what is wrong with them (a file with a fault),
    briefly."""
    try:
        return uses(take())
    except Exception as e:  # noqa: BLE001 - the file's problem, not a stack trace
        return ui.div(f"Input problem on {WHERE}: {e}", class_="alert alert-warning",
                      style="font-size:0.8rem")


def engine(p):
    """The engine's arguments from `take()`'s dict: (background, migration), each None for
    the Gwembe table or no migration (spehs_rust.simulate)."""
    background = (1, np.asarray(p["mx"], float)) if "mx" in p else None
    migration = ((1, np.asarray(p["out"], float), np.asarray(p["inr"], float))
                 if "out" in p else None)
    return background, migration


def fingerprint(p):
    """The schedules of `take()`'s dict as bytes, to tell when results are out of date."""
    background, migration = engine(p)
    return (None if background is None else background[1].tobytes(),
            None if migration is None else (migration[1].tobytes(), migration[2].tobytes()))


def server(input, output):
    """Register the page's outputs; return `take()`, the schedules every SPEHS run takes from
    the page (see the module's text)."""

    def from_where(prefix):
        """Where the schedule comes from now: "gwembe" or "none" (no schedule), "file" (My own
        file, with a file there), or "model" (the sliders: also My own file until a file is
        chosen, as on Projection & forecast's pages)."""
        src = input[f"{prefix}_src"]()
        if src in ("gwembe", "none"):
            return src
        return "file" if src == "upload" and bool(input[f"{prefix}_file"]()) else "model"

    def upload(prefix):
        files = input[f"{prefix}_file"]()
        with open(files[0]["datapath"], encoding="utf-8") as fh:
            return inputs.read_upload(fh.read(), KIND[prefix], 1), files[0]["name"]

    for prefix in KIND:
        # shows the sliders while the model makes the schedule
        def says(prefix=prefix):
            return from_where(prefix)
        says.__name__ = f"{prefix}_from"
        output(suspend_when_hidden=False)(render.text(says))

    def model(spec):
        return [("Schedule from", "model (sliders)")] + \
            [(spec[i][0], float(input[i]())) for i in spec]

    @reactive.calc
    def mortality():
        """The death rates (2, ages) by single years, or None for the Gwembe table, and what
        made them."""
        at = from_where("sm")
        if at == "gwembe":
            return None, [("Schedule from", GWEMBE)]
        if at == "file":
            up, name = upload("sm")
            return np.vstack([up["mx_female"], up["mx_male"]]), \
                [("Schedule from", "my own file"), ("File", name)]
        return demog.svd_mx([float(input[i]()) for i in MORT], 1), model(MORT)

    @reactive.calc
    def migration():
        """The out- and in-migration rates, (2, ages) each, by single years, or None for no
        migration, and what made them."""
        at = from_where("sn")
        if at == "none":
            return None, None, [("Schedule from", "none (a closed population)")]
        if at == "file":
            up, name = upload("sn")
            return (np.vstack([up["out_female"], up["out_male"]]),
                    np.vstack([up["in_female"], up["in_male"]]),
                    [("Schedule from", "my own file"), ("File", name)])
        o, i = demog.migration_rates(*[float(input[k]()) for k in MIG], 1)
        return o, i, model(MIG)

    def take():
        """The schedules a run takes: n, ages, `mx` unless the Gwembe table, `out` and `inr`
        unless no migration, and `made_from` (provenance.schedule_rows reads it)."""
        width = [("Age groups of the rates (years)", 1)]
        out = dict(n=1, ages=AGES, made_from={"mystery": None})
        mx, made = mortality()
        if mx is not None:
            out["mx"] = mx
            made = made + width
        out["made_from"]["mortality"] = made
        o, i, made = migration()
        if o is not None:
            out["out"], out["inr"] = o, i
            made = made + width
        out["made_from"]["migration"] = made
        return out

    def problem(e):
        return ui.div(f"Input problem: {e}", class_="alert alert-warning",
                      style="font-size:0.85rem")

    def mort_shown():
        """What the page draws: (edges, rates (2, groups), single years, source)."""
        mx, made = mortality()
        if mx is None:
            return np.append(GW_STARTS, 120.0), GW_RATES, GW_SINGLE, "Gwembe table"
        return np.append(AGES, 105.0), mx, mx, source(made)

    @render.plot(alt="SPEHS's background death rates by age and sex")
    def sm_plot():
        e, mx, single, src = mort_shown()
        fig, ax = plt.subplots(figsize=(9, 3.6))
        for s, col, lab in ((FEMALE, COL_F, "Female"), (MALE, COL_M, "Male")):
            # the Gwembe table's 115+ (an infinite rate) is past the plot's last age
            ax.stairs(np.where(np.isfinite(mx[s]), mx[s], np.nan), e, color=col, lw=2.0,
                      baseline=None, label=lab)
        ax.set_yscale("log")
        ax.set_xlim(0, 105)
        ax.set_xticks(range(0, 106, 10))
        ax.set_xlabel("Age")
        ax.set_ylabel("Death rate per year (log scale)")
        ax.grid(alpha=0.25)
        ax.legend(frameon=False, loc="upper left", ncol=2)
        lt = life(single)
        ax.set_title(f"{src[0].upper()}{src[1:]}: e₀ {lt[FEMALE]['ex'][0]:.1f} F / "
                     f"{lt[MALE]['ex'][0]:.1f} M, before HIV's deaths")
        fig.subplots_adjust(left=AX_LEFT, right=AX_RIGHT, top=0.9, bottom=0.14)
        return fig

    @render.plot(alt="SPEHS's out- and in-migration rates by single years of age and sex")
    def sn_plot():
        o, i, _ = migration()
        fig, ax = plt.subplots(figsize=(9, 3.6))
        ax.set_xlim(0, 105)
        ax.set_xticks(range(0, 106, 10))
        ax.set_xlabel("Age")
        ax.set_ylabel("Migrants per 1,000 per year")
        ax.grid(alpha=0.25)
        fig.subplots_adjust(left=AX_LEFT, right=AX_RIGHT, top=0.9, bottom=0.14)
        if o is None:
            ax.set_yticks([])
            ax.text(52.5, 0.5, "No migration: a closed population", ha="center", va="center",
                    color="#6b7280", transform=ax.get_xaxis_transform())
            return fig
        e = np.append(AGES, 105.0)
        for s, col, lab in ((FEMALE, COL_F, "Female"), (MALE, COL_M, "Male")):
            ax.stairs(1000 * i[s], e, color=col, lw=2.0, baseline=None, label=f"{lab}, in")
            ax.stairs(-1000 * o[s], e, color=desaturate(col), lw=2.0, baseline=None,
                      label=f"{lab}, out")
        ax.axhline(0, color="#9ca3af", lw=0.8)
        lim = max(1000 * max(o.max(), i.max()), 1.0) * 1.15
        ax.set_ylim(-lim, lim)
        ax.legend(frameon=False, loc="upper right", ncol=2, fontsize=8)
        ax.set_title("Above zero: in-migration; below zero: out-migration (shown negative)")
        return fig

    @render.ui
    def sm_readout():
        try:
            lt = life(mort_shown()[2])
        except Exception as e:  # noqa: BLE001 - the file's problem, not a stack trace
            return problem(e)
        f, m = lt[FEMALE], lt[MALE]
        return ui.p(f"Life expectancy at birth {f['ex'][0]:.1f} (F), {m['ex'][0]:.1f} (M); "
                    f"probability of dying before age 5 {1 - f['lx'][5]:.3f} (F), "
                    f"{1 - m['lx'][5]:.3f} (M). HIV adds its deaths to these.",
                    class_="text-muted readout mt-2")

    @render.ui
    def sn_readout():
        try:
            o, i, _ = migration()
        except Exception as e:  # noqa: BLE001
            return problem(e)
        if o is None:
            return ui.p("No one leaves and no one arrives.", class_="text-muted readout mt-2")
        return ui.p(f"Men's peak: {1000 * o[MALE].max():.1f} out and {1000 * i[MALE].max():.1f} "
                    "in per 1,000 a year. Equal rates do not close the population: people "
                    "still leave and others arrive (the help says how).",
                    class_="text-muted readout mt-2")

    def scroll(headers, rows):
        return ui.div(html_table(headers, rows), style="max-height:380px; overflow-y:auto")

    @render.ui
    def sm_table():
        """The life table of each sex: by the Gwembe table's own age groups, or by single
        years."""
        try:
            e, mx, single, _ = mort_shown()
        except Exception:  # noqa: BLE001 - the readout says what is wrong
            return None
        lt = life(single)
        if mx is GW_RATES:
            # the life table by single years (0 to 115+) at the group's rate, read at the
            # groups' first ages; q over each group from l at the next group's first age
            at, labels = GW_STARTS, GW_LABELS
            nxt = np.r_[GW_STARTS[1:], -1]

            def q(s, k):
                return 1.0 if nxt[k] < 0 else 1 - lt[s]["lx"][nxt[k]] / lt[s]["lx"][at[k]]
        else:
            at, labels = np.arange(len(AGES)), age_labels(AGES, 1)

            def q(s, k):
                return lt[s]["qx"][k]
        def rate(x):  # the Gwembe table's 115+: all die within the month
            return f"{x:.5f}" if np.isfinite(x) else "∞"

        rows = [[lab] + [v for s in (FEMALE, MALE) for v in (
            rate(mx[s][k]), f"{q(s, k):.5f}", f"{lt[s]['lx'][a]:.5f}",
            f"{lt[s]['ex'][a]:.2f}")] for k, (a, lab) in enumerate(zip(at, labels))]
        return scroll(["Age", "F mx", "F qx", "F lx", "F ex", "M mx", "M qx", "M lx", "M ex"],
                      rows)

    @render.ui
    def sn_table():
        """Out- and in-migration by single years of age and sex, per 1,000 a year."""
        try:
            o, i, _ = migration()
        except Exception:  # noqa: BLE001
            return None
        if o is None:
            return ui.p("No migration: a closed population.", class_="text-muted")
        rows = [[lab, *(f"{1000 * v[s][k]:.2f}" for v in (o, i) for s in (FEMALE, MALE))]
                for k, lab in enumerate(age_labels(AGES, 1))]
        return scroll(["Age", "Out F", "Out M", "In F", "In M"], rows)

    def schedule_csv(kind):
        p = take()
        if kind == "mortality" and "mx" not in p:
            # the Gwembe table by single years 0 to 100+ (100+ at the rate of 100-104), in the
            # form the page's upload reads
            p = dict(p, mx=GW_SINGLE[:, :len(AGES)])
        return inputs.schedule_csv(kind, p)

    @render.download(filename="popsims_spehs_mortality_schedule.csv")
    def sm_dl():
        yield schedule_csv("mortality")

    @render.download(filename="popsims_spehs_migration_schedule.csv")
    def sn_dl():
        yield schedule_csv("migration")

    return take
