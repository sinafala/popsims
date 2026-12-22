"""The app's server: the Results page's figures and tables."""

import matplotlib.pyplot as plt
import numpy as np
from popsims.rust import demog
import surfaces
from shiny import reactive, render, req, ui
from common import (COL_DET, COL_F, COL_M, COL_STO, FEMALE, GREY, MALE, age_labels, constrained,
                    guarded, legend_cols, nan_to_none, plotly_frame, plural,
                    thousands)


def register(input, output, session, ctx):
    """Register the results outputs and reactives; take earlier ones from `ctx` and add
    this block's to it."""
    det = ctx.det
    hidden = ctx.hidden
    meas_det = ctx.meas_det
    meas_runs = ctx.meas_runs
    n_width = ctx.n_width
    params = ctx.params
    run_shown = ctx.run_shown        # Results' one forecast run (its four boxes share it)
    steps = ctx.steps
    stoch = ctx.stoch
    summ = ctx.summ
    # ---------------------------------------------------------------- results: time series

    def ts(ax, xd, yd, xs, ys, scale=1.0):
        R = ys.shape[0]
        for i in range(R):
            ax.plot(xs, ys[i] * scale, color=COL_STO, alpha=0.28, lw=0.9,
                    label="Forecast runs" if i == 0 else None)
        if R >= 10:
            lo, hi = np.nanpercentile(ys * scale, [5, 95], axis=0)
            ax.fill_between(xs, lo, hi, color=COL_STO, alpha=0.12, lw=0, label="Middle 90% of runs")
        if R > 1:
            ax.plot(xs, np.nanmean(ys * scale, axis=0), color=COL_STO, lw=1.8, ls="--",
                    label="Mean of runs")
        ax.plot(xd, yd * scale, color=COL_DET, lw=2.3, label="Projection")
        ax.grid(alpha=0.25)

    def axes_years():
        n, res = n_width(), stoch()
        ns = res["params"]["n"]
        return dict(pd=np.arange(steps() + 1) * n, ps=np.arange(res["steps"] + 1) * ns,
                    md=(np.arange(steps()) + 0.5) * n, ms=(np.arange(res["steps"]) + 0.5) * ns)

    def finish(fig, ax, ylabel, title=None):
        ax.set_xlabel("Years since start")
        ax.set_ylabel(ylabel)
        if title:
            ax.set_title(title)
        # the legend under the axes: inside them, "best" still covered the forecast runs (the
        # UI audit, PF-14: Dependency)
        handles, labels = ax.get_legend_handles_labels()
        if handles:
            fig.legend(handles, labels, loc="outside lower center", frameon=False,
                       ncol=min(len(handles), 3))
        return fig

    @render.plot(alt="Population size over time: the projection and the forecast runs")
    def plot_total():
        x, md, mr = axes_years(), meas_det(), meas_runs()
        fig, ax = plt.subplots(figsize=(9, 4.6), layout=constrained())
        ts(ax, x["pd"], md["total"], x["ps"], mr["total"])
        thousands(ax)
        if input.logy():
            ax.set_yscale("log")
        return finish(fig, ax, "Population")

    @render.ui
    def total_note():
        md, mr, res = meas_det(), meas_runs(), stoch()
        final_d = md["total"][-1]
        tot_s = mr["total"][:, -1]
        txt = f"After {steps() * n_width()} years the projection gives {final_d:,.0f} people. "
        done = tot_s[np.isfinite(tot_s)]
        if len(done) == 0:
            # every run stopped early (too many people alive): there is no final size
            txt += (f"None of the {plural(res['reps'], 'forecast run')} reached the end, so "
                    "there is no final size to compare: use a smaller starting population or "
                    "fewer steps")
        else:
            some = f" that reached the end ({len(done)} of {res['reps']})" \
                if len(done) < res["reps"] else ""
            txt += (f"The {plural(res['reps'], 'forecast run')}{some} give"
                    f"{'s' if len(done) == 1 else ''} an average of {done.mean():,.0f}")
            if len(done) > 1:
                txt += (f" (s.d. {done.std(ddof=1):,.0f}, range {done.min():,.0f}–"
                        f"{done.max():,.0f})")
        txt += "."
        extinct = int(np.sum(tot_s == 0))
        if extinct:
            txt += f" {plural(extinct, 'run')} died out."
        return ui.p(txt, class_="text-muted")

    @render.plot(alt="Growth rate over time: the projection and the forecast runs")
    def plot_growth():
        x, md, mr = axes_years(), meas_det(), meas_runs()
        fig, ax = plt.subplots(figsize=(9, 4.6), layout=constrained())
        ts(ax, x["md"], md["growth"], x["ms"], mr["growth"], scale=100)
        ps = ctx.path_summary()
        if not hidden() and ps is not None:
            # rates that change: the long-run growth of each step's own rates. Its distance
            # from the growth in that step is the population's momentum
            ax.plot(x["md"], 100 * ps["r_mig"], color=GREY, ls=":", lw=1.3,
                    drawstyle="steps-mid", label="Long-run r of each step's rates (with "
                    "migration)")
            if any(np.any(q["nu"] != 0) for q in ctx.path()):
                ax.plot(x["md"], 100 * ps["r"], color=GREY, ls="-.", lw=1.0,
                        drawstyle="steps-mid", label="Intrinsic r of each step's rates (no "
                        "migration)")
        elif not hidden():
            s = summ()
            ax.axhline(100 * s["r_mig"], color=GREY, ls=":", lw=1.3,
                       label="Long-run r (with migration)")
            if np.any(params()["nu"] != 0):
                ax.axhline(100 * s["r"], color=GREY, ls="-.", lw=1.0,
                           label="Intrinsic r (no migration)")
        ax.axhline(0, color="#9ca3af", lw=0.7)
        return finish(fig, ax, "Growth rate (% per year)", "Growth rate in each step")

    @render.plot(alt="Sex ratio over time: the projection and the forecast runs")
    def plot_sexratio():
        x, md, mr = axes_years(), meas_det(), meas_runs()
        fig, ax = plt.subplots(figsize=(9, 4.6), layout=constrained())
        ts(ax, x["pd"], md["sex_ratio"], x["ps"], mr["sex_ratio"])
        ax.axhline(100, color="#9ca3af", lw=0.7)
        return finish(fig, ax, "Males per 100 females", "Sex ratio of the population")

    @render.plot(alt="Dependency ratios over time: the projection and the forecast runs")
    def plot_dep():
        x, md, mr = axes_years(), meas_det(), meas_runs()
        fig, ax = plt.subplots(figsize=(9, 4.6), layout=constrained())
        ts(ax, x["pd"], md["dep_ratio"], x["ps"], mr["dep_ratio"])
        ax.plot(x["pd"], md["child_dep"], color=COL_DET, lw=1.2, ls=":",
                label="Child (0–14), projection")
        ax.plot(x["pd"], md["old_dep"], color=COL_DET, lw=1.2, ls="-.",
                label="Old age (65+), projection")
        return finish(fig, ax, "Dependents per 100 aged 15–64",
                      "Dependency ratio: (0–14 + 65+) / 15–64")

    @render.plot(alt="Crude birth, death and migration rates and the TFR over time")
    def plot_rates():
        x, md, mr = axes_years(), meas_det(), meas_runs()
        fig, axes = plt.subplots(4, 1, figsize=(9, 7.2), sharex=True, layout=constrained())
        panels = [("Crude birth rate\n(per 1,000)", "cbr"), ("Crude death rate\n(per 1,000)", "cdr"),
                  ("Net migration rate\n(per 1,000)", "cnmr"), ("Total fertility rate", "tfr")]
        for ax, (lab, key) in zip(axes, panels):
            if key == "tfr" and hidden():
                # a mystery population's fertility is hidden, and the TFR over time would
                # give its level away
                ax.text(0.5, 0.5, "Mystery population: the TFR is hidden", ha="center",
                        va="center", transform=ax.transAxes, color=GREY)
                ax.set_yticks([])
            else:
                ts(ax, x["md"], md[key], x["ms"], mr[key])
            ax.set_ylabel(lab)
        # with no migration the rate is 0 throughout: an axis of ±0.05 made it look measured
        if max(abs(v) for v in axes[2].get_ylim()) < 0.5:
            axes[2].set_ylim(-1, 1)
        fig.align_ylabels(axes)
        ps = ctx.path_summary()
        if not hidden() and ps is not None:
            axes[3].plot(x["md"], ps["tfr"], color=GREY, ls=":", lw=1.3, drawstyle="steps-mid",
                         label="Input TFR")
        elif not hidden():
            axes[3].axhline(summ()["tfr"], color=GREY, ls=":", lw=1.3, label="Input TFR")
        # one legend for the four panels, below them, so none covers a line
        handles, labels = (axes[0] if hidden() else axes[3]).get_legend_handles_labels()
        fig.legend(handles, labels, frameon=False, loc="outside lower center",
                   ncol=legend_cols(len(labels)))
        axes[3].set_xlabel("Years since start (step midpoints)")
        return fig

    # ---------------------------------------------------------------- results: pyramid

    @render.ui
    def time_slider():
        n = n_width()
        top = steps() * n
        return ui.input_slider("t_show", "Year", 0, top, top, step=n, animate=True, width="100%")

    @render.plot(alt="Age pyramid at the chosen year: the projection and one forecast run")
    def plot_pyramid():
        req(input.t_show() is not None)
        p, d, res = params(), det(), stoch()
        n = p["n"]
        k = max(0, min(int(round(input.t_show() / n)), d["K"].shape[0] - 1))
        r = max(1, min(run_shown(), res["reps"])) - 1
        Kd = d["K"][k]
        same = res["params"]["n"] == n and k < res["counts"].shape[1]
        Ks = res["counts"][r, k] if same else np.full_like(Kd, np.nan)
        share = input.pyr_scale() == "share"
        if share:
            Kd = Kd / max(Kd.sum(), 1e-12) * 100
            tot = np.nansum(Ks)
            Ks = Ks / tot * 100 if tot > 0 else Ks
        ages = p["ages"]
        y = np.arange(len(ages))
        fig, ax = plt.subplots(figsize=(9, 5.6), layout=constrained())
        h = 0.9
        ax.barh(y, -Ks[MALE], height=h, color=COL_M, alpha=0.55, label=f"Males, run {r + 1}")
        ax.barh(y, Ks[FEMALE], height=h, color=COL_F, alpha=0.55, label=f"Females, run {r + 1}")
        edges = np.append(y - 0.5, y[-1] + 0.5)
        ax.stairs(-Kd[MALE], edges, orientation="horizontal", color=COL_DET, lw=1.6,
                  baseline=None, label="Projection")
        ax.stairs(Kd[FEMALE], edges, orientation="horizontal", color=COL_DET, lw=1.6,
                  baseline=None)
        if input.show_stable() and not hidden():
            # of the rates of the step that starts at the time shown (the last step's at the
            # end), when they change
            pth = ctx.path()
            st = demog.stable(pth[min(k, len(pth) - 1)] if pth else p)["dist"]
            scale = 100 if share else Kd.sum()
            ax.stairs(-st[MALE] * scale, edges, orientation="horizontal", color=GREY, lw=1.2,
                      ls=":", baseline=None, label="Stable shape")
            ax.stairs(st[FEMALE] * scale, edges, orientation="horizontal", color=GREY, lw=1.2,
                      ls=":", baseline=None)
        # ages at the edges between the bars, every ten years
        ax.set_yticks(np.arange(0, 101, 10) / n - 0.5, np.arange(0, 101, 10))
        ax.set_ylim(-0.5, len(ages) - 0.5)
        lim = max(np.nanmax(np.abs(Ks)) if np.isfinite(Ks).any() else 0, np.max(Kd)) * 1.08
        lim = lim if lim > 0 else 1
        ax.set_xlim(-lim, lim)
        ticks = ax.get_xticks()
        ax.set_xticks(ticks)
        ax.set_xticklabels([f"{abs(t):,.0f}" if not share else f"{abs(t):.1f}" for t in ticks])
        ax.set_xlim(-lim, lim)
        ax.axvline(0, color="#9ca3af", lw=0.8)
        ax.set_xlabel("Percent of total" if share else "People")
        ax.set_ylabel("Age")
        ax.text(0.02, 0.97, "Males", transform=ax.transAxes, va="top", color=COL_M)
        ax.text(0.98, 0.97, "Females", transform=ax.transAxes, va="top", ha="right", color=COL_F)
        run_total = (f"forecast run {r + 1} total {np.nansum(res['counts'][r, k]):,.0f}" if same
                     else "the forecast is out of date (press Run the forecast)")
        ax.set_title(f"Year {k * n}: projection total {d['K'][k].sum():,.0f}, {run_total}")
        fig.legend(*ax.get_legend_handles_labels(), frameon=False, loc="outside lower center",
                   ncol=legend_cols(4))
        return fig

    # ---------------------------------------------------------------- results: surfaces

    def counts_for(src, run):
        """Counts (T+1, 2, G) for the chosen source, on the stochastic run's grid if needed."""
        if src == "ccpm":
            return det()["K"], n_width(), params()["ages"]
        res = stoch()
        p = res["params"]
        if src == "mean":
            return np.nanmean(res["counts"], axis=0), p["n"], p["ages"]
        r = max(1, min(int(run or 1), res["reps"])) - 1
        return res["counts"][r], p["n"], p["ages"]

    def sex_slice(K, sex):
        return K.sum(axis=1) if sex == "both" else K[:, FEMALE if sex == "female" else MALE]

    labels = {"ccpm": "Projection", "mean": "Mean of the forecast runs",
              "run": "Forecast run"}

    def register_surfaces(prefix, value, ztitle, what):
        """Push A, B and B − A to the panels of the Results sub-tab `prefix` (surfaces.py):
        `value(Z)` turns counts by year and age group (one sex or both) into the surface."""

        @reactive.effect
        @guarded
        async def _():
            run, sex = run_shown(), input[f"{prefix}_sex"]()
            sides = {}
            for side in ("a", "b"):
                src = input[f"{prefix}_{side}"]()
                K, n, ages = counts_for(src, run)
                Z = value(sex_slice(K, sex))
                # the run shown: the number asked for, or the last run if there are fewer
                shown = max(1, min(int(run or 1), stoch()["reps"])) if src == "run" else 0
                name = labels[src] + (f" {shown}" if src == "run" else "")
                sides[side] = (Z, np.arange(Z.shape[0]) * n, ages, n, name)
            hi = max(float(np.nanmax(sides[k][0])) for k in sides if np.isfinite(sides[k][0]).any())
            coh = bool(input[f"{prefix}_coh"]())
            for side in ("a", "b"):
                Z, years, ages, n, name = sides[side]
                data = [surfaces.surface(Z, years, ages, ztitle, zmin=0, zmax=hi,
                                         showscale=side == "b")]
                if coh:
                    data += surfaces.cohorts(Z, years, ages, n)
                await surfaces.send(session, f"{prefix}_p{side}", data,
                                    surfaces.layout(f"{side.upper()}: {name}", ztitle,
                                                    (0, hi)), group=prefix)
            (Za, ya, aa, na, _), (Zb, _, _, nb, _) = sides["a"], sides["b"]
            if Za.shape == Zb.shape and na == nb:
                D = Zb - Za
                m = float(np.nanmax(np.abs(D))) if np.isfinite(D).any() else 1.0
                m = m if m > 0 else 1.0
                data = [surfaces.surface(D, ya, aa, "B − A", colorscale="RdBu", zmin=-m, zmax=m,
                                         zmid=0)]
                title = f"B − A: {what} (red: B higher, blue: B lower)"
            else:
                data, title = [], "B − A: A and B are on different grids (run the forecast again)"
            await surfaces.send(session, f"{prefix}_pd", data,
                                surfaces.layout(title, "B − A"), group=prefix)

    def proportions(Z):
        tot = Z.sum(axis=1, keepdims=True)
        with np.errstate(divide="ignore", invalid="ignore"):
            return np.where(tot > 0, 100 * Z / tot, np.nan)

    register_surfaces("sf", lambda Z: Z, "People", "people by age and year")
    register_surfaces("sp", proportions, "Percent of population",
                      "percent of the population by age and year")

    @render.ui
    def heat_sexratio():
        src = input.sr_src()
        K, n, ages = counts_for(src, run_shown())
        shown = (f", forecast run {max(1, min(run_shown(), stoch()['reps']))}"
                 if src == "run" else f", {labels[src][0].lower() + labels[src][1:]}"
                 if src in labels else "")
        with np.errstate(divide="ignore", invalid="ignore"):
            SR = np.where(K[:, FEMALE] > 0, 100 * K[:, MALE] / K[:, FEMALE], np.nan)
        years = np.arange(SR.shape[0]) * n
        data = [{"type": "heatmap", "x": [float(v) for v in years],
                 "y": age_labels(ages, n), "z": nan_to_none(SR.T),
                 "colorscale": "RdBu", "reversescale": True, "zmid": 100, "zmin": 50,
                 "zmax": 150,
                 # the colours stop at 50 and 150: the scale says so
                 "colorbar": {"title": {"text": "Males per 100 females"},
                              "tickvals": [50, 75, 100, 125, 150],
                              "ticktext": ["≤ 50", "75", "100", "125", "≥ 150"]},
                 "hovertemplate": "Year %{x}<br>Age %{y}<br>Sex ratio %{z:.1f}<extra></extra>"}]
        layout = {"title": {"text": f"Sex ratio by age and year{shown} (blue = more males)",
                            "font": {"size": 14}},
                  "margin": {"l": 70, "r": 10, "t": 40, "b": 50},
                  "xaxis": {"title": {"text": "Year"}},
                  "yaxis": {"title": {"text": "Age group", "standoff": 12},
                            "automargin": True, "type": "category"}}
        return plotly_frame(data, layout, height=600)

