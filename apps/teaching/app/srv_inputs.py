"""The app's server: inputs (moved verbatim from app.py's server())."""

import inputs
import knots
import matplotlib.pyplot as plt
import numpy as np
import paths
from rust import demog
from shiny import reactive, render, ui
from common import (AX_LEFT, AX_RIGHT, COL_F, COL_M, FEMALE, GREY, MALE, age_labels, desaturate,
                    html_table, num)


def register(input, output, session, ctx):
    """Register the inputs outputs and reactives; take earlier ones from `ctx` and add
    this block's to it."""
    hidden = ctx.hidden
    params = ctx.params
    params_model = ctx.params_model
    summ = ctx.summ
    summ_model = ctx.summ_model
    # ---------------------------------------------------------------- input pages

    def hidden_fig(text):
        fig, ax = plt.subplots(figsize=(9, 4))
        ax.text(0.5, 0.5, text, ha="center", va="center", fontsize=12, color=GREY,
                transform=ax.transAxes)
        ax.set_axis_off()
        return fig

    def stair_edges(ages):
        return np.append(ages, 105.0)

    # ------------------------------------------- a page that changes over the projection

    BETWEEN = 5      # steps drawn between the first and the last, at most

    def later(prefix):
        """The schedules to draw beside the first step's while the page changes: `between`,
        a few steps' used schedules, and `last`, the last step's (model, used). None when
        the page does not change (or its series cannot be made: the page's note says why)."""
        if not ctx.changing(prefix):
            return None
        try:
            pm, pu = ctx.path_model(), ctx.path()
        except Exception:  # noqa: BLE001 - a values file with a fault: the note says what
            return None
        firsts = [t for t in range(1, len(pu) - 1) if pu[t] is not pu[t - 1] and
                  pu[t] is not pu[-1]]
        pick = sorted({firsts[int(round(j))] for j in np.linspace(0, len(firsts) - 1, BETWEEN)}
                      ) if firsts else []
        return dict(between=[pu[t] for t in pick], last=(pm[-1], pu[-1]))

    # the legends' names for the lines (until 2026-12-09 the card header explained thick and
    # thin, and the legend said "Model or file (first step)", though a schedule that changes
    # has no file)
    SOURCE = {"fx": "Sliders", "mx": "sliders", "nu": "sliders"}

    def source(prefix, lab=""):
        """The thick line's name: from the sliders or a file; the sliders' first step while
        the page changes."""
        if ctx.changing(prefix):
            return f"{lab}{SOURCE[prefix]}, first step"
        return f"{lab}{'from the sliders or a file' if lab else 'From the sliders or a file'}"

    def used(prefix, lab=""):
        """The thin line's name: used, after the ▲▼ nudges; the first step's while the page
        changes."""
        first = ", first step" if ctx.changing(prefix) else ""
        return f"{lab}{'used' if lab else 'Used'} (after ▲▼ nudges){first}"

    def values_now(prefix):
        """The page's parameters by step, as its values file holds them: the series while
        the page changes, else the sliders' values at every step."""
        sr = ctx.series().get(prefix)
        if sr is None:
            sr = {i: np.full(ctx.steps(), float(input[i]())) for i, _ in paths.SERIES[prefix]}
        return paths.values_csv(prefix, ctx.n_width(), sr)

    VALUES_FILE = {"fx": "popsims_fertility_values.csv", "mx": "popsims_mortality_values.csv",
                   "nu": "popsims_migration_values.csv"}

    def named(fn, name):
        """`fn` under the output's id (a render function is registered by its name)."""
        fn.__name__ = name
        return fn

    def register_series(prefix):
        def values_dl():
            yield values_now(prefix)

        def series_note():
            if not ctx.changing(prefix):
                return None
            try:
                sr = ctx.series()[prefix]
            except Exception as e:  # noqa: BLE001 - show the file's problem, not a stack trace
                return ui.div(f"Input problem: {e}", class_="alert alert-warning",
                              style="font-size:0.8rem")
            if input[f"{prefix}_form"]() != "file":
                return None
            files = input[f"{prefix}_values"]()
            if not files:
                return ui.help_text("No file yet: the values stay the start's.")
            moved = [c for i, c in paths.SERIES[prefix] if np.ptp(sr[i]) > 0]
            return ui.help_text(f"Read “{files[0]['name']}”: " + (
                "it changes " + ", ".join(moved) + "." if moved else "its values do not "
                "change over the projection."))

        @reactive.effect
        async def _frames():
            """Each curve editor's frame: the years of change, its two ends, the steps
            (knots.py). Sent whenever one changes, while the page changes."""
            if not ctx.changing(prefix) or input[f"{prefix}_form"]() == "file":
                return
            a, b = input[f"{prefix}_span"]()
            n, st = ctx.n_width(), ctx.steps()
            for i, _ in paths.SERIES[prefix]:
                await session.send_custom_message("knot-frame", knots.frame(
                    i, a, b, input[i](), input[paths.end_id(i)](), n, st))

        render.download(filename=VALUES_FILE[prefix])(named(values_dl, f"{prefix}_values_dl"))
        render.ui(named(series_note, f"{prefix}_series_note"))

    for prefix in paths.SERIES:
        register_series(prefix)

    # ------------------------------------- the step a page's table shows, while it changes

    def step_label(t, n, st):
        """'years 0–5 (the first step)', … for step t of st, n years wide."""
        end = " (the first step)" if t == 0 else " (the last step)" if t == st - 1 else ""
        return f"years {t * n}–{(t + 1) * n}{end}"

    def step_shown(prefix):
        """The step the page's table shows: the one chosen beside its title (0 until one is,
        and within the steps there are)."""
        key = f"{prefix}_step"
        v = input[key]() if key in input else None
        try:
            t = int(v)
        except (TypeError, ValueError):
            t = 0
        return min(max(t, 0), ctx.steps() - 1)

    def shown(prefix):
        """(model, used) schedules of the step the page's table shows: the step chosen while
        the page changes over the projection, else the page's own."""
        if ctx.changing(prefix):
            try:
                pm, pu = ctx.path_model(), ctx.path()
            except Exception:  # noqa: BLE001 - a values file with a fault: the note says what
                pm = pu = None
            if pu is not None:
                t = min(step_shown(prefix), len(pu) - 1)
                return pm[t], pu[t]
        return params_model(), params()

    def register_step(prefix):
        def step_ui():
            """The choice of the step the table shows, beside its title, while the page
            changes over the projection (not a setting: a view, as a year or a period)."""
            if not ctx.changing(prefix) or (prefix != "nu" and hidden()):
                return None
            n, st = ctx.n_width(), ctx.steps()
            with reactive.isolate():
                now = str(step_shown(prefix))
            return ui.div(
                ui.span("Step", class_="text-muted me-2", style="font-size:0.8rem"),
                ui.input_select(f"{prefix}_step", None,
                                {str(t): step_label(t, n, st) for t in range(st)},
                                selected=now, width="15rem"),
                class_="d-flex align-items-center step-choice")

        render.ui(named(step_ui, f"{prefix}_step_ui"))

    for prefix in paths.SERIES:
        register_step(prefix)

    @reactive.effect
    def _span_to_the_years():
        """The years between which a page changes go up to the years projected."""
        years = num(input, "years")
        for prefix in paths.SERIES:
            ui.update_slider(f"{prefix}_span", max=years)

    @render.plot(alt="Fertility schedule by age: from the model or file, and after nudges")
    def fx_plot():
        if hidden():
            return hidden_fig("Mystery population: fertility is hidden")
        pm, p = params_model(), params()
        e = stair_edges(p["ages"])
        fig, ax = plt.subplots(figsize=(9, 4))
        lt, top = later("fx"), max(pm["fx"].max(), p["fx"].max(), 0.01)
        if lt:
            for j, q in enumerate(lt["between"]):
                ax.stairs(q["fx"], e, color=COL_F, lw=0.7, alpha=0.45,
                          label="Used, steps between" if j == 0 else None)
            ax.stairs(lt["last"][0]["fx"], e, color=COL_F, lw=2.2, ls="--",
                      label=f"{SOURCE['fx']}, last step")
            ax.stairs(lt["last"][1]["fx"], e, color=GREY, lw=1.4, ls="--",
                      label="Used, last step")
            top = max(top, *(q["fx"].max() for q in (*lt["between"], *lt["last"])))
        ax.stairs(pm["fx"], e, color=COL_F, lw=2.6, label=source("fx"))
        ax.stairs(p["fx"], e, color=GREY, lw=1.6, label=used("fx"))
        ax.set_xlim(10, 55)
        ax.set_ylim(0, top * 1.12)
        ax.set_xlabel("Age of mother")
        ax.set_ylabel("Births per woman per year")
        ax.set_xticks(range(10, 56, 5))
        ax.grid(alpha=0.25)
        ax.legend(frameon=False, loc="upper right")
        if lt:
            ax.set_title(f"TFR used: {p['n'] * p['fx'].sum():.2f} in the first step, "
                         f"{p['n'] * lt['last'][1]['fx'].sum():.2f} in the last")
        else:
            ax.set_title(f"TFR {pm['n'] * pm['fx'].sum():.2f} (model) → "
                         f"{p['n'] * p['fx'].sum():.2f} (used)")
        fig.subplots_adjust(left=AX_LEFT, right=AX_RIGHT, top=0.9, bottom=0.13)
        return fig

    @render.plot(alt="Death rates by age and sex: from the model or file, and after nudges")
    def mx_plot():
        if hidden():
            return hidden_fig("Mystery population: mortality is hidden")
        pm, p = params_model(), params()
        e = stair_edges(p["ages"])
        fig, ax = plt.subplots(figsize=(9, 4))
        lt = later("mx")
        if lt:
            for s, col in ((FEMALE, COL_F), (MALE, COL_M)):
                for j, q in enumerate(lt["between"]):
                    ax.stairs(q["mx"][s], e, color=col, lw=0.7, alpha=0.4,
                              label="Used, steps between" if j == 0 and s == FEMALE else None)
        for s, col, lab in ((FEMALE, COL_F, "Female"), (MALE, COL_M, "Male")):
            ax.stairs(pm["mx"][s], e, color=col, lw=2.6, label=source("mx", f"{lab}, "))
        for s, col, lab in ((FEMALE, COL_F, "Female"), (MALE, COL_M, "Male")):
            ax.stairs(p["mx"][s], e, color=desaturate(col), lw=1.6, label=used("mx", f"{lab}, "))
        if lt:
            for s, col, lab in ((FEMALE, COL_F, "Female"), (MALE, COL_M, "Male")):
                ax.stairs(lt["last"][1]["mx"][s], e, color=col, lw=2.0, ls="--",
                          label=f"{lab}, used in the last step")
        ax.set_yscale("log")
        ax.set_xlim(0, 105)
        ax.set_xticks(range(0, 106, 10))
        ax.set_xlabel("Age")
        ax.set_ylabel(f"Death rate {p['n']}Mx (log scale)")
        ax.grid(alpha=0.25)
        ax.legend(frameon=False, loc="upper left", ncol=2)
        sm, s = summ_model(), summ()
        if lt:
            se = ctx.summ_end()
            ax.set_title(f"e0 used: {s['e0_f']:.1f} F / {s['e0_m']:.1f} M in the first step, "
                         f"{se['e0_f']:.1f} F / {se['e0_m']:.1f} M in the last")
        else:
            ax.set_title(f"e0 {sm['e0_f']:.1f} F / {sm['e0_m']:.1f} M (model) → "
                         f"{s['e0_f']:.1f} F / {s['e0_m']:.1f} M (used)")
        fig.subplots_adjust(left=AX_LEFT, right=AX_RIGHT, top=0.9, bottom=0.13)
        return fig

    @render.plot(alt="Migration rates by age and sex: out- and in-migration")
    def nu_plot():
        # the net, the only rate the projection and the forecast use, is the headline: thick
        # black, and named in the title; out (below zero) and in (above) are pale (Sam,
        # 2026-12-09, the UI audit's decision 4: by default out and in are equal, and the
        # plot showed two flows while the net, zero, was hidden under the zero line)
        pm, p = params_model(), params()
        e = stair_edges(p["ages"])
        fig, ax = plt.subplots(figsize=(9, 4))
        ax.axhline(0, color="#9ca3af", lw=0.8)
        nudged = any(not np.allclose(pm[k], p[k]) for k in ("inr", "out"))
        for s, col, lab in ((FEMALE, COL_F, "Female"), (MALE, COL_M, "Male")):
            if nudged:       # the sliders' or the file's, pale, only when the ▲▼ moved them
                ax.stairs(1000 * pm["inr"][s], e, color=col, lw=2.6, alpha=0.2, baseline=None)
                ax.stairs(-1000 * pm["out"][s], e, color=col, lw=2.6, alpha=0.2, baseline=None)
            ax.stairs(1000 * p["inr"][s], e, color=desaturate(col), lw=1.2, alpha=0.8,
                      baseline=None, label=f"{lab}: in (above 0), out (below)")
            ax.stairs(-1000 * p["out"][s], e, color=desaturate(col), lw=1.2, alpha=0.8,
                      baseline=None)
        if nudged:
            ax.plot([], [], color=GREY, lw=2.6, alpha=0.3, label="Before the ▲▼ nudges")
        lt, top = later("nu"), max(pm["inr"].max(), pm["out"].max(), p["inr"].max(),
                                   p["out"].max(), np.abs(p["nu"]).max())
        if lt:
            q = lt["last"][1]
            for s, ls in ((FEMALE, ":"), (MALE, "-.")):     # one entry: six at most, two rows
                ax.stairs(1000 * q["nu"][s], e, color="#6b7280", lw=1.8, ls=ls, baseline=None,
                          label="Net, last step (grey)" if s == FEMALE else None)
            top = max(top, q["inr"].max(), q["out"].max(), np.abs(q["nu"]).max())
        for s, ls, lab in ((FEMALE, "-", "female"), (MALE, "--", "male")):
            ax.stairs(1000 * p["nu"][s], e, color="#111827", lw=2.4, ls=ls, baseline=None,
                      label=f"Net used, {lab}")
        lim = max(1000 * top, 1.0) * 1.15
        ax.set_ylim(-lim, lim)
        ax.set_xlim(0, 105)
        ax.set_xticks(range(0, 106, 10))
        ax.set_xlabel("Age")
        ax.set_ylabel("Migrants per 1,000 a year")
        ax.grid(alpha=0.25)
        # under the axes, so no entry covers a line (the audit, PF-14)
        ax.legend(frameon=False, loc="upper center", bbox_to_anchor=(0.5, -0.17), ncol=3,
                  fontsize=8)
        closed = not np.any(np.abs(p["nu"]) > 1e-12)
        ax.set_title("Net migration used: zero at every age (in and out cancel: a closed "
                     "population)" if closed and not lt else
                     "Net migration used (black; in the first step) = in (above zero) − out "
                     "(below zero)" if lt else
                     "Net migration used (black) = in (above zero) − out (below zero)")
        fig.subplots_adjust(left=AX_LEFT, right=AX_RIGHT, top=0.9, bottom=0.3)
        return fig

    @render.ui
    def fx_readout():
        if hidden():
            return None
        sm, s = summ_model(), summ()
        if ctx.changing("fx"):
            se = ctx.summ_end()
            return ui.p(f"Used in the first step: TFR {s['tfr']:.2f}, mean age {s['mac']:.1f}, "
                        f"NRR {s['nrr']:.2f}. In the last step: TFR {se['tfr']:.2f}, mean age "
                        f"{se['mac']:.1f}, NRR {se['nrr']:.2f}. Thin lines: steps between. The "
                        "table below shows the step chosen beside its title.",
                        class_="text-muted readout mt-2")
        return ui.p(f"Model: TFR {sm['tfr']:.2f}, mean age {sm['mac']:.1f}, NRR {sm['nrr']:.2f}. "
                    f"Used: TFR {s['tfr']:.2f}, mean age {s['mac']:.1f}, NRR {s['nrr']:.2f}.",
                    class_="text-muted readout mt-2")

    @render.ui
    def mx_readout():
        if hidden():
            return None
        pm, p = params_model(), params()
        cm, cu = demog.components(pm), demog.components(p)
        q = lambda c, s: 1 - c["lt"][s]["lx"][min(len(c["lt"][s]["lx"]) - 1, 5 // p["n"])]
        if ctx.changing("mx"):
            ce = demog.components(ctx.path()[-1])
            return ui.p(f"Probability of dying before age 5, used: {q(cu, 0):.3f} F / "
                        f"{q(cu, 1):.3f} M in the first step, {q(ce, 0):.3f} F / {q(ce, 1):.3f} "
                        "M in the last. Thin lines: steps between. The life tables below show "
                        "the step chosen beside their title.", class_="text-muted readout mt-2")
        return ui.p(f"Probability of dying before age 5: model {q(cm, 0):.3f} F / {q(cm, 1):.3f} M; "
                    f"used {q(cu, 0):.3f} F / {q(cu, 1):.3f} M.", class_="text-muted readout mt-2")

    @render.ui
    def nu_readout():
        if hidden():        # the growth rates would give a hidden population's rates away
            return ui.p("The ▲▼ buttons change the out- or in-migration rate, as chosen. (The "
                        "long-run growth rates are hidden with the mystery population.)",
                        class_="text-muted readout mt-2")
        s, se = summ(), ctx.summ_end()
        if se is not None:
            # the table's step is chosen only while this page changes (not when another does)
            table = (" The table below shows the step chosen beside its title."
                     if ctx.changing("nu") else "")
            return ui.p(f"Long-run growth rate of the first step's rates: {100 * s['r']:.2f}% "
                        f"per year without migration, {100 * s['r_mig']:.2f}% with the net "
                        f"rate; of the last step's: {100 * se['r']:.2f}% and "
                        f"{100 * se['r_mig']:.2f}%. The ▲▼ buttons change the out- or "
                        f"in-migration rate, as chosen, at every step.{table}",
                        class_="text-muted readout mt-2")
        return ui.p(f"Long-run growth rate: {100 * s['r']:.2f}% per year without migration, "
                    f"{100 * s['r_mig']:.2f}% with the net rate. The ▲▼ buttons change the "
                    "out- or in-migration rate, as chosen.", class_="text-muted readout mt-2")

    @render.ui
    def lt_table():
        if hidden():
            return ui.p("Hidden in mystery mode.", class_="text-muted")
        _, p = shown("mx")
        c = demog.components(p)
        labs = age_labels(p["ages"], p["n"])
        rows = []
        for i, lab in enumerate(labs):
            f, m = c["lt"][FEMALE], c["lt"][MALE]
            rows.append([lab, f"{f['mx'][i]:.5f}", f"{f['qx'][i]:.5f}", f"{f['lx'][i]:.5f}",
                         f"{f['ex'][i]:.2f}", f"{m['mx'][i]:.5f}", f"{m['qx'][i]:.5f}",
                         f"{m['lx'][i]:.5f}", f"{m['ex'][i]:.2f}"])
        return ui.div(html_table(["Age", "F mx", "F qx", "F lx", "F ex", "M mx", "M qx", "M lx",
                                  "M ex"], rows), style="max-height:380px; overflow-y:auto")

    def scroll_table(headers, rows):
        return ui.div(html_table(headers, rows), style="max-height:380px; overflow-y:auto")

    @render.ui
    def fx_table():
        """The fertility rates used (after nudges), by age group, with the model's or the
        file's beside them: the ages that can bear children, and the TFR."""
        if hidden():
            return ui.p("Hidden in mystery mode.", class_="text-muted")
        pm, p = shown("fx")
        a, n = p["ages"], p["n"]
        labs = age_labels(a, n)
        keep = [i for i, x in enumerate(a) if 10 <= x < 55]
        used = n * float(np.sum(p["fx"]))

        def f4(x):  # the model's edge ages can be a hair below 0: show "0.0000", not "-0.0000"
            return f"{x:.4f}".replace("-0.0000", "0.0000")

        rows = [[labs[i], f4(pm["fx"][i]), f4(p["fx"][i]),
                 f"{100 * n * p['fx'][i] / used:.1f}" if used > 0 else "—"] for i in keep]
        rows.append(["TFR", f"{n * float(np.sum(pm['fx'])):.3f}", f"{used:.3f}",
                     "100.0" if used > 0 else "—"])
        return scroll_table(["Age", "Model or file", "Used (after nudges)", "Share of the TFR (%)"],
                            rows)

    @render.ui
    def nu_table():
        """The migration rates used (after nudges), per 1,000 a year, by age group and sex:
        out, in, and the net rate the projection and the forecast use."""
        _, p = shown("nu")
        labs = age_labels(p["ages"], p["n"])
        o, i, nu = (1000 * np.asarray(p[k]) for k in ("out", "inr", "nu"))
        # the net first: it is what the projection and the forecast use (the audit's decision 4)
        rows = [[lab, *(f"{v[s][k]:.2f}" for v in (nu, o, i) for s in (FEMALE, MALE))]
                for k, lab in enumerate(labs)]
        return scroll_table(["Age", "Net F (used)", "Net M (used)", "Out F", "Out M", "In F",
                             "In M"], rows)

    def schedule_download(kind):
        p = params()
        if hidden() and kind != "migration":
            return "hidden\n"
        return inputs.schedule_csv(kind, p)

    @render.download(filename="popsims_fertility_schedule.csv")
    def fx_dl():
        yield schedule_download("fertility")

    @render.download(filename="popsims_mortality_schedule.csv")
    def mx_dl():
        yield schedule_download("mortality")

    @render.download(filename="popsims_migration_schedule.csv")
    def nu_dl():
        yield schedule_download("migration")

    ctx.fx_dl = fx_dl
    ctx.fx_plot = fx_plot
    ctx.fx_readout = fx_readout
    ctx.fx_table = fx_table
    ctx.nu_table = nu_table
    ctx.hidden_fig = hidden_fig
    ctx.lt_table = lt_table
    ctx.mx_dl = mx_dl
    ctx.mx_plot = mx_plot
    ctx.mx_readout = mx_readout
    ctx.nu_dl = nu_dl
    ctx.nu_plot = nu_plot
    ctx.nu_readout = nu_readout
    ctx.schedule_download = schedule_download
    ctx.stair_edges = stair_edges
