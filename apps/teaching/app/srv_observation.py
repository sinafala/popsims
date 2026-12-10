"""The app's server: observation (moved verbatim from app.py's server())."""

import matplotlib.pyplot as plt
import numpy as np
import observation
import resources
from rust import demog
from shiny import reactive, render, req, ui
from common import (COL_DET, COL_F, COL_M, COL_STO, FEMALE, GREY, MALE, OB_FOUND, constrained,
                    fmt, grid, html_table, legend_cols, lexis_figure, lexis_layout, link,
                    narrow, num, observation_refused, plural,
                    run_person_years)


def register(input, output, session, ctx):
    """Register the observation outputs and reactives; take earlier ones from `ctx` and add
    this block's to it."""
    hidden = ctx.hidden
    hidden_fig = ctx.hidden_fig
    stair_edges = ctx.stair_edges
    stoch = ctx.stoch
    # ---------------------------------------------------------------- observation (HDSS)

    times_cache, obs_cache = {}, {}

    @reactive.calc
    def ob_settings():
        lo, hi = input.ob_found() or OB_FOUND
        rpy = max(1, min(num(input, "ob_rpy"), 12))
        return rpy, float(input.ob_months() or 3.0), lo / 100.0, hi / 100.0

    def ob_start():
        d = input.ob_start()
        return str(d) if d else "2025-01-01"

    def times_for(run):
        res = stoch()
        req(run in res["micro"])
        key = (res["token"], run)
        if key not in times_cache:
            if len(times_cache) > 8:
                times_cache.clear()
            p = res["params"]
            horizon = observation.horizon_years(res["counts"][run], p["n"])
            # the run's own exact times
            times_cache[key] = dict(
                times=observation.event_times(res["micro"][run]),
                micro=res["micro"][run], params=p, last=(res.get("path") or [None])[-1],
                horizon=horizon)
        return times_cache[key]

    def too_large(run):
        """The note for a run too large to observe here (common.OB_LIMIT_PY), or None."""
        return observation_refused(run_person_years(stoch(), run))

    def observed(run):
        req(too_large(run) is None)       # the note below stands in for every output
        d = times_for(run)
        res, st = stoch(), ob_settings()
        key = (res["token"], run, st)
        if key not in obs_cache:
            if len(obs_cache) > 8:
                obs_cache.clear()
            r_o = observation.fieldwork_seed(res["seed"], run)
            with resources.busy("Observing the run with the HDSS", f"forecast run {run + 1}",
                                show=(run_person_years(res, run) or 0) >= resources.BUSY_OBSERVE_PY):
                ob = observation.observe(d["times"], d["micro"], d["horizon"], r_o,
                                         rounds_per_year=st[0], round_months=st[1],
                                         found=(st[2], st[3]))
            obs_cache[key] = dict(d, obs=ob)
        return obs_cache[key]

    # One choice of run for this page and for Export's one-run tables and SPEHR database,
    # which give "what the Observation page's HDSS recorded": each page has a box for it, and
    # the two are one value (until 2026-12-08 they were two, so Export could give another run
    # than the one studied here; the audit of inputs).
    run_shown = reactive.value(0)

    def cur_run():
        """The run observed and exported: the one chosen, or the first kept."""
        kept = stoch()["micro"]
        r = run_shown()
        return r if r in kept else min(kept, default=0)

    def run_select(id, label):
        kept = sorted(stoch()["micro"].keys())
        with reactive.isolate():
            r = cur_run()
        return ui.input_select(id, label, {str(i): f"Run {i + 1}" for i in kept},
                               selected=str(r))

    link(input, run_shown, ("ob_run", "ex_run"), lambda i: int(input[i]() or 0),
         lambda i, r: ui.update_select(i, selected=str(r)))

    @render.ui
    def ob_run_ui():
        return run_select("ob_run", "Forecast run")

    @render.ui
    def ob_refused():
        return too_large(cur_run())

    @reactive.calc
    def ob_cur():
        return observed(cur_run())

    @reactive.calc
    def ob_rates():
        d = ob_cur()
        with resources.busy("Computing the rates", "from the HDSS record and the complete "
                            "history", show=(run_person_years(stoch(), cur_run()) or 0)
                            >= resources.BUSY_OBSERVE_PY):
            return observation.rates(d["times"], d["obs"], d["micro"], d["params"],
                                     d["horizon"])

    @render.ui
    def ob_window_ui():
        H = ob_cur()["horizon"]
        return ui.input_slider("ob_window", "Years shown", 0.0, float(H),
                               (0.0, float(min(H, 20.0))), step=1.0)

    # equal scales, lives at 45 degrees: the figure's size comes from the diagram
    # (common.lexis_layout), so the output's height is "auto"
    @render.plot(alt="Lexis diagram of one person's observation by the HDSS", width=0, height=0)
    def ob_lexis():
        d = ob_cur()
        t, ob, micro, H = d["times"], d["obs"], d["micro"], d["horizon"]
        D = observation.DAYS
        w0, w1 = input.ob_window() or (0.0, min(H, 20.0))
        ext = np.where(np.isfinite(t["exit"]), t["exit"], H)
        cand = np.flatnonzero((t["entry"] <= w1) & (ext >= w0))
        fig, ax = lexis_figure()
        if not len(cand):
            ax.text(0.5, 0.5, "Nobody lived here in these years", transform=ax.transAxes,
                    ha="center", color=GREY)
            return fig
        k = max(1, min(num(input, "ob_npeople"), 200, len(cand)))
        rng = np.random.default_rng([num(input, "ob_draw"), cur_run()])
        pick = np.sort(rng.choice(cand, k, replace=False))
        b = t["birth"]
        for i in pick:
            x0, x1 = t["entry"][i], ext[i]
            ax.plot([x0, x1], [x0 - b[i], x1 - b[i]], color="#cbd5e1", lw=1.2, zorder=1)
            if ob["registered"][i]:
                s0, s1 = ob["obs_start"][i] / D, ob["obs_end"][i] / D
                ax.plot([s0, s1], [s0 - b[i], s1 - b[i]], color=COL_STO, lw=2.6, zorder=2,
                        solid_capstyle="butt")
        a = ob["attempts"]
        sel = np.isin(a["pid"], pick) & ~a["dead"] & ~a["gone"]
        xs = a["day"][sel] / D
        ys = xs - b[a["pid"][sel]]
        hit = a["hit"][sel]
        ax.scatter(xs[hit], ys[hit], s=9, color=COL_STO, zorder=3, lw=0)
        # a missed visit in grey, as everything the HDSS missed (red is HIV's on SPEHS's diagram)
        ax.scatter(xs[~hit], ys[~hit], s=14, facecolors="white", edgecolors="#9ca3af", lw=0.9,
                   zorder=3)
        died = pick[micro["exit"][pick] == demog.DIED]
        rec = ob["death_known"][died]
        ax.scatter(t["exit"][died[rec]], t["exit"][died[rec]] - b[died[rec]], marker="x",
                   s=36, color="#111827", zorder=4)
        ax.scatter(t["exit"][died[~rec]], t["exit"][died[~rec]] - b[died[~rec]], marker="x",
                   s=36, color="#9ca3af", zorder=4)
        mo = pick[micro["exit"][pick] == demog.EMIGRATED]
        mrec = ob["move_known"][mo]
        ax.scatter(t["exit"][mo[mrec]], t["exit"][mo[mrec]] - b[mo[mrec]], marker=">", s=30,
                   color="#111827", zorder=4)
        ax.scatter(t["exit"][mo[~mrec]], t["exit"][mo[~mrec]] - b[mo[~mrec]], marker=">", s=30,
                   color="#9ca3af", zorder=4)
        im = pick[micro["entry"][pick] == demog.IMMIGRATED]
        ax.scatter(t["entry"][im], t["entry"][im] - b[im], marker=">", s=30, color="#059669",
                   zorder=4)
        for r in range(int(np.ceil(w1 / (ob["cycle"] / D))) + 1):
            r0 = r * ob["cycle"] / D
            if r0 > w1:
                break
            ax.axvspan(r0, r0 + ob["fieldwork"] / D, color="#f1f5f9", zorder=0, lw=0)
        from matplotlib.lines import Line2D
        handles = [
            Line2D([], [], color="#cbd5e1", lw=1.2, label="Living in the area (complete history)"),
            Line2D([], [], color=COL_STO, lw=2.6, label="Observed interval"),
            Line2D([], [], marker="o", ls="", color=COL_STO, ms=4, label="Visit: found"),
            Line2D([], [], marker="o", ls="", mfc="white", mec="#9ca3af", ms=5,
                   label="Visit: not found"),
            Line2D([], [], marker="x", ls="", color="#111827", label="Death, recorded"),
            Line2D([], [], marker="x", ls="", color="#9ca3af", label="Death, not recorded"),
            Line2D([], [], marker=">", ls="", color="#059669", label="Moved in"),
            Line2D([], [], marker=">", ls="", color="#111827", label="Moved out, recorded"),
            Line2D([], [], marker=">", ls="", color="#9ca3af", label="Moved out, not recorded"),
        ]
        ax.set_xlim(w0, w1)
        ax.set_xlabel("Years since the start; shaded = fieldwork" if narrow() else
                      f"Years since the start ({ob_start()}); shaded = fieldwork")
        ax.set_ylabel("Age")
        ax.set_title(f"Lexis diagram: {k} people from forecast run "
                     f"{cur_run() + 1}")
        ax.grid(alpha=0.2)
        # three columns below: four ran past the plot's right edge (2026-12-09)
        lexis_layout(fig, ax, handles, legend_cols(3))
        return fig

    @render.plot(alt="People living in the area and people under observation over time, and the share found by round")
    def ob_coverage():
        d = ob_cur()
        ob, D = d["obs"], observation.DAYS
        tg, true, obsn = observation.population_over_time(d["times"], ob, d["horizon"])
        fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(9, 5.4), sharex=True, layout=constrained(),
                                       gridspec_kw={"height_ratios": [2.2, 1]})
        ax1.plot(tg, true, color="#9ca3af", lw=4, label="Living in the area (complete history)")
        ax1.plot(tg, obsn, color=COL_STO, lw=1.3, label="Under observation")
        ax1.set_ylabel("People")
        ax1.set_title("People living in the area and people under observation")
        ax1.legend(frameon=False, loc="upper left")
        ax1.grid(alpha=0.25)
        r = ob["rounds"]
        ax2.plot(r["start_day"] / D, 100 * r["found_rate"], color=GREY, lw=0.8, marker=".",
                 ms=4, label="Chance of being found, set for the round")
        with np.errstate(divide="ignore", invalid="ignore"):
            share = np.where(r["visited"] > 0, 100 * r["found"] / r["visited"], np.nan)
        ax2.plot(r["start_day"] / D, share, color=COL_STO, lw=1.0, label="Share actually found")
        ax2.set_ylabel("% found")
        ax2.set_xlabel("Years since the start")
        # the legend sits in a band kept clear under the lines, whatever the share found
        low = min(100 * ob_settings()[2], np.nanmin(share))
        ax2.legend(frameon=False, loc="lower left", ncol=2)
        ax2.set_ylim(low - max(4.0, 0.3 * (101 - low)), 101)
        ax2.grid(alpha=0.25)
        return fig

    @render.ui
    def ob_summary():
        d = ob_cur()
        ob, micro, rt = d["obs"], d["micro"], ob_rates()
        N = len(micro["sex"])
        reg = ob["registered"]
        died = micro["exit"] == demog.DIED
        left = micro["exit"] == demog.EMIGRATED
        born = micro["entry"] == demog.BORN
        never = ~reg
        rows = [
            ["People who ever lived in the area", f"{N:,}"],
            ["Registered (enrolled or registered at birth)",
             f"{reg.sum():,} ({100 * reg.mean():.1f}%)"],
            ["… of whom registered from birth", f"{ob['from_birth'].sum():,}"],
            ["Never registered (left or died before being found)", f"{never.sum():,}"],
            ["Person-years lived in the area", f"{rt['true']['E'].sum():,.0f}"],
            ["Person-years observed", f"{rt['obs']['E'].sum():,.0f} "
             f"({100 * rt['obs']['E'].sum() / max(rt['true']['E'].sum(), 1e-9):.1f}%)"],
            ["Deaths in the area", f"{died.sum():,}"],
            ["Deaths recorded", f"{ob['death_known'].sum():,} "
             f"({100 * ob['death_known'].sum() / max(died.sum(), 1):.1f}%)"],
            ["Departures from the area", f"{left.sum():,}"],
            ["Departures recorded", f"{ob['move_known'].sum():,} "
             f"({100 * ob['move_known'].sum() / max(left.sum(), 1):.1f}%)"],
            ["Births in the area", f"{born.sum():,}"],
            ["Rounds", f"{len(ob['rounds']['round']):,}, one every "
             f"{ob['cycle']:.0f} days, fieldwork {ob['fieldwork']:.0f} days"],
        ]
        return ui.div(
            ui.p("Observed counts rise during the census round (the team needs the whole "
                 "fieldwork period to reach everyone) and fall at the end (after their last "
                 "visit, people's status is unknown). In between, the two lines stay close: the "
                 "record misses a person's time before they are first found, and after they "
                 "are last found unless their death or departure is recorded later. Fewer "
                 "rounds or a lower share found widen the gap. It is an amount of time for "
                 "each person, so it is a larger share of a shorter record (Years to "
                 "project).", class_="text-muted",
                 style="font-size:0.85rem"),
            html_table(["", "This run"], rows), class_="mt-2")

    def rate_stairs(ax, ages, n, y, **kw):
        e = stair_edges(ages)
        ax.stairs(np.where(np.isfinite(y) & (y > 0), y, np.nan), e, baseline=None, **kw)

    @render.plot(alt="Death rates by age and sex: input, complete history and HDSS record")
    def ob_mx():
        if hidden():
            return hidden_fig("Mystery population: rates are hidden.\n"
                              "Estimate them from the exported HDSS record.")
        d, rt = ob_cur(), ob_rates()
        p = d["params"]
        ages, n = p["ages"], p["n"]
        fig, axes = grid(1, 2, figsize=(10, 4.4), sharey=True)
        for s, ax, name, col in ((FEMALE, axes[0], "Females", COL_F),
                                 (MALE, axes[1], "Males", COL_M)):
            rate_stairs(ax, ages, n, p["mx"][s], color=COL_DET, lw=2.6,
                        label="Input (first step)" if d["last"] else "Input")
            if d["last"]:
                rate_stairs(ax, ages, n, d["last"]["mx"][s], color=COL_DET, lw=1.8, ls=":",
                            label="Input (last step)")
            rate_stairs(ax, ages, n, rt["true"]["mx"][s], color="#9ca3af", lw=1.3, ls="--",
                        label="Complete history")
            rate_stairs(ax, ages, n, rt["obs"]["mx"][s], color=col, lw=1.4,
                        label="Recorded")
            ax.set_yscale("log")
            ax.set_xlim(0, 105)
            ax.set_title(name)
            ax.set_xlabel("Age")
            ax.grid(alpha=0.25, which="major")
        axes[0].set_ylabel("Deaths per person-year")
        axes[0].legend(frameon=False, loc="upper left")
        return fig

    @render.ui
    def ob_rates_note():
        rt = ob_rates()
        Dt, Do = rt["true"]["D"].sum(), rt["obs"]["D"].sum()
        Et, Eo = rt["true"]["E"].sum(), rt["obs"]["E"].sum()
        return ui.p(
            f"Occurrence/exposure rates from this run. Complete history: {Dt:,.0f} deaths in "
            f"{Et:,.0f} person-years (crude rate {1000 * Dt / max(Et, 1e-9):.2f} per 1,000). "
            f"HDSS record: {Do:,.0f} deaths in {Eo:,.0f} person-years "
            f"({1000 * Do / max(Eo, 1e-9):.2f} per 1,000). Empty steps mean no deaths."
            + (" The inputs change over the run. The history and the record pool all its "
               "years, so their rates lie between the first step's and the last's."
               if ob_cur()["last"] else ""),
            class_="text-muted mt-2", style="font-size:0.85rem")

    @render.plot(alt="Fertility rates by age: input, complete history and HDSS record")
    def ob_fx():
        if hidden():
            return hidden_fig("Mystery population: rates are hidden.\n"
                              "Estimate them from the exported HDSS record.")
        d, rt = ob_cur(), ob_rates()
        p = d["params"]
        ages, n = p["ages"], p["n"]
        fig, ax = plt.subplots(figsize=(9, 4), layout=constrained())
        e = stair_edges(ages)
        ax.stairs(p["fx"], e, color=COL_DET, lw=2.6,
                  label="Input (first step)" if d["last"] else "Input")
        if d["last"]:
            ax.stairs(d["last"]["fx"], e, color=COL_DET, lw=1.8, ls=":",
                      label="Input (last step)")
        ax.stairs(np.nan_to_num(rt["true"]["fx"]), e, color="#9ca3af", lw=1.3, ls="--",
                  label="Complete history")
        ax.stairs(np.nan_to_num(rt["obs"]["fx"]), e, color=COL_F, lw=1.4,
                  label="Recorded")
        ax.set_xlim(10, 55)
        ax.set_xlabel("Mother's age at the birth")
        ax.set_ylabel("Births per woman-year")
        tt, to = n * np.nansum(rt["true"]["fx"]), n * np.nansum(rt["obs"]["fx"])
        tin = f"{n * p['fx'].sum():.2f}" + (f" to {n * d['last']['fx'].sum():.2f}"
                                            if d["last"] else "")
        ax.set_title(f"TFR: input {tin}, complete history {tt:.2f}, recorded {to:.2f}")
        ax.legend(frameon=False)
        ax.grid(alpha=0.25)
        return fig

    @render.ui
    def ob_person():
        d = ob_cur()
        t, ob, micro = d["times"], d["obs"], d["micro"]
        N = len(micro["sex"])
        i = num(input, "ob_pid")
        if not 0 <= i < N:
            return ui.p(f"Person ids in this run go from 0 to {N - 1:,}.", class_="text-muted")
        start = ob_start()
        cols, rows = observation.event_history_table(
            {k: v[i:i + 1] for k, v in t.items()},
            {k: v[i:i + 1] for k, v in micro.items()},
            d["horizon"], start)
        ev_rows = [[r[2], r[3], fmt(r[4], 2), fmt(r[5], 2)] for r in rows]
        if micro["mother"][i] >= 0:
            ev_rows[0][0] += f" (mother {int(micro['mother'][i])})"
        kids = np.flatnonzero(micro["mother"] == i)
        out = [ui.h6("Complete history"),
               html_table(["Event", "Date", "Years since start", "Age"], ev_rows)]
        if len(kids):
            out.append(ui.p(f"Children born here: {', '.join(str(int(k)) for k in kids[:30])}"
                            + (" …" if len(kids) > 30 else ""), class_="text-muted"))
        out.append(ui.h6("HDSS record", class_="mt-3"))
        if not ob["registered"][i]:
            out.append(ui.p("Never registered: this person died or moved out before the team "
                            "found them, or was not yet found when the run ended.",
                            class_="text-muted"))
            return ui.div(*out)
        dates = observation.iso_dates
        D = observation.DAYS
        end_how = ("death recorded" if ob["death_known"][i] else
                   "departure recorded" if ob["move_known"][i] else "last seen alive")
        info = [["Registered", dates(ob["enroll"][i:i + 1], start)[0]],
                ["Observed from", f"{dates(ob['obs_start'][i:i + 1], start)[0]} "
                 f"({'birth' if ob['from_birth'][i] else 'enrollment'})"],
                ["Observed to", f"{dates(ob['obs_end'][i:i + 1], start)[0]} "
                 f"({end_how})"],
                ["Observed years", fmt((ob["obs_end"][i] - ob["obs_start"][i]) / D, 2)]]
        out.append(html_table(["", ""], info))
        v = ob["visits"]
        sel = v["pid"] == i
        vr = [[int(np.floor(dd / ob["cycle"])), dates(np.array([dd]), start)[0],
               observation.VISIT_LABELS[r]] for dd, r in zip(v["day"][sel], v["result"][sel])]
        a = ob["attempts"]
        miss = (a["pid"] == i) & ~a["hit"] & ~a["dead"] & ~a["gone"]
        out.append(ui.p(f"{plural(len(vr), 'observation date')}; not found on "
                        f"{plural(int(miss.sum()), 'visit')} while living here.",
                        class_="text-muted"))
        out.append(ui.div(html_table(["Round", "Date", "Result"], vr),
                          class_="scroll-box", style="max-height:480px"))
        return ui.div(*out)

    @render.ui
    def ob_rounds():
        cols, rows = observation.rounds_table(ob_cur()["obs"], ob_start())
        # the chance set for the round beside the share found: one column, "Found rate", was
        # the chance and read as the result (the UI audit, PF-10: 76.6% set in round 0, when
        # 757 of 999, 75.8%, were found)
        show = [[r[0], r[1], r[2], f"{100 * r[3]:.1f}%", f"{r[4]:,}", f"{r[5]:,}",
                 f"{100 * r[5] / r[4]:.1f}%" if r[4] else "–", f"{r[6]:,}", f"{r[7]:,}"]
                for r in rows]
        return ui.div(
            ui.p("A round's people to visit are those living in the area on their visit day. "
                 "Deaths and departures recorded are counted in the round in which they were "
                 "recorded.",
                 class_="text-muted"),
            ui.div(html_table(["Round", "Starts", "Fieldwork ends", "Chance of being found",
                               "To visit", "Found", "Found (%)", "Deaths recorded",
                               "Departures recorded"], show),
                   class_="scroll-box", style="max-height:560px"))

    ctx.ob_coverage = ob_coverage
    ctx.ob_cur = ob_cur
    ctx.ob_fx = ob_fx
    ctx.ob_lexis = ob_lexis
    ctx.ob_mx = ob_mx
    ctx.ob_person = ob_person
    ctx.ob_rates = ob_rates
    ctx.ob_rates_note = ob_rates_note
    ctx.ob_rounds = ob_rounds
    ctx.ob_run_ui = ob_run_ui
    ctx.cur_run = cur_run
    ctx.run_select = run_select
    ctx.ob_settings = ob_settings
    ctx.ob_start = ob_start
    ctx.ob_summary = ob_summary
    ctx.ob_window_ui = ob_window_ui
    ctx.obs_cache = obs_cache
    ctx.observed = observed
    ctx.rate_stairs = rate_stairs
    ctx.times_cache = times_cache
    ctx.times_for = times_for
