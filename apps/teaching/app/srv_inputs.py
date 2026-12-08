"""The app's server: inputs (moved verbatim from app.py's server())."""

import inputs
import matplotlib.pyplot as plt
import numpy as np
from rust import demog
from shiny import render, ui
from common import AX_LEFT, AX_RIGHT, COL_F, COL_M, FEMALE, GREY, MALE, age_labels, desaturate, html_table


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

    @render.plot(alt="Fertility schedule by age: from the model or file, and after nudges")
    def fx_plot():
        if hidden():
            return hidden_fig("Mystery population: fertility is hidden")
        pm, p = params_model(), params()
        e = stair_edges(p["ages"])
        fig, ax = plt.subplots(figsize=(9, 4))
        ax.stairs(pm["fx"], e, color=COL_F, lw=2.6, label="Model or file")
        ax.stairs(p["fx"], e, color=GREY, lw=1.6, label="After nudges")
        ax.set_xlim(10, 55)
        ax.set_ylim(0, max(pm["fx"].max(), p["fx"].max(), 0.01) * 1.12)
        ax.set_xlabel("Age of mother")
        ax.set_ylabel("Births per woman per year")
        ax.set_xticks(range(10, 56, 5))
        ax.grid(alpha=0.25)
        ax.legend(frameon=False, loc="upper right")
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
        for s, col, lab in ((FEMALE, COL_F, "Female"), (MALE, COL_M, "Male")):
            ax.stairs(pm["mx"][s], e, color=col, lw=2.6, label=f"{lab}, model or file")
        for s, col, lab in ((FEMALE, COL_F, "Female"), (MALE, COL_M, "Male")):
            ax.stairs(p["mx"][s], e, color=desaturate(col), lw=1.6,
                      label=f"{lab}, after nudges")
        ax.set_yscale("log")
        ax.set_xlim(0, 105)
        ax.set_xticks(range(0, 106, 10))
        ax.set_xlabel("Age")
        ax.set_ylabel(f"Death rate {p['n']}Mx (log scale)")
        ax.grid(alpha=0.25)
        ax.legend(frameon=False, loc="upper left", ncol=2)
        sm, s = summ_model(), summ()
        ax.set_title(f"e0 {sm['e0_f']:.1f} F / {sm['e0_m']:.1f} M (model) → "
                     f"{s['e0_f']:.1f} F / {s['e0_m']:.1f} M (used)")
        fig.subplots_adjust(left=AX_LEFT, right=AX_RIGHT, top=0.9, bottom=0.13)
        return fig

    @render.plot(alt="Migration rates by age and sex: out- and in-migration")
    def nu_plot():
        pm, p = params_model(), params()
        e = stair_edges(p["ages"])
        fig, ax = plt.subplots(figsize=(9, 4))
        for src, lw, cf in ((pm, 2.6, lambda c: c), (p, 1.6, desaturate)):
            for s, col, lab in ((FEMALE, COL_F, "Female"), (MALE, COL_M, "Male")):
                tag = "model or file" if src is pm else "after nudges"
                ax.stairs(1000 * src["inr"][s], e, color=cf(col), lw=lw, baseline=None,
                          label=f"{lab}, {tag}")
                ax.stairs(-1000 * src["out"][s], e, color=cf(col), lw=lw, baseline=None)
        for s, ls in ((FEMALE, "-"), (MALE, "--")):
            ax.stairs(1000 * p["nu"][s], e, color="#111827", lw=0.9, ls=ls, baseline=None,
                      label="Net (in − out), " + ("female" if s == FEMALE else "male"))
        ax.axhline(0, color="#9ca3af", lw=0.8)
        lim = max(1000 * max(pm["inr"].max(), pm["out"].max(), p["inr"].max(), p["out"].max()),
                  1.0) * 1.15
        ax.set_ylim(-lim, lim)
        ax.set_xlim(0, 105)
        ax.set_xticks(range(0, 106, 10))
        ax.set_xlabel("Age")
        ax.set_ylabel("Migrants per 1,000 per year")
        ax.grid(alpha=0.25)
        ax.legend(frameon=False, loc="upper right", ncol=3, fontsize=8)
        ax.set_title("Above zero: in-migration; below zero: out-migration (shown negative)")
        fig.subplots_adjust(left=AX_LEFT, right=AX_RIGHT, top=0.9, bottom=0.13)
        return fig

    @render.ui
    def fx_readout():
        if hidden():
            return None
        sm, s = summ_model(), summ()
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
        return ui.p(f"Probability of dying before age 5: model {q(cm, 0):.3f} F / {q(cm, 1):.3f} M; "
                    f"used {q(cu, 0):.3f} F / {q(cu, 1):.3f} M.", class_="text-muted readout mt-2")

    @render.ui
    def nu_readout():
        if hidden():        # the growth rates would give a hidden population's rates away
            return ui.p("The ▲▼ buttons change the out- or in-migration rate, as chosen. (The "
                        "long-run growth rates are hidden with the mystery population.)",
                        class_="text-muted readout mt-2")
        s = summ()
        return ui.p(f"Long-run growth rate: {100 * s['r']:.2f}% per year without migration, "
                    f"{100 * s['r_mig']:.2f}% with the net rate. The ▲▼ buttons change the "
                    "out- or in-migration rate, as chosen.", class_="text-muted readout mt-2")

    @render.ui
    def lt_table():
        if hidden():
            return ui.p("Hidden in mystery mode.", class_="text-muted")
        p = params()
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

    def schedule_download(kind):
        p = params()
        if hidden() and kind != "migration":
            return "hidden\n"
        return inputs.schedule_csv(kind, p)

    @render.download(filename="fertility_schedule.csv")
    def fx_dl():
        yield schedule_download("fertility")

    @render.download(filename="mortality_schedule.csv")
    def mx_dl():
        yield schedule_download("mortality")

    @render.download(filename="migration_schedule.csv")
    def nu_dl():
        yield schedule_download("migration")

    ctx.fx_dl = fx_dl
    ctx.fx_plot = fx_plot
    ctx.fx_readout = fx_readout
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
