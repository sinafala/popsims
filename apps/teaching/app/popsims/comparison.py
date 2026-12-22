"""Two SPEHS scenarios compared, without the page (SPEHS › Scenarios; the API, api.py): the
levers of A and B and what they share, the runs, and the by-year file. scenarios.py makes one run
and combines them. Inputs come through one function, `v(id)`, as in projection.py."""

import time

from popsims import exporters, provenance, scenarios, seeds, spehs_schedules
from popsims.base import clamp

SIDES = ("a", "b")
FILE = "popsims_spehs_scenarios_by_year"
START_DATE = "2025-01-01"       # scenarios.run_one's


class Inputs:
    """What the two scenarios are set to. `v(id)`: an input's value; `take()`: the schedules
    both take (spehs_schedules.Schedules.take)."""

    def __init__(self, v, take):
        self.v, self.take = v, take

    def levers(self, side):
        return {k: float(self.v(f"sc_{side}_{k}")) for k, *_ in scenarios.LEVERS}

    def years(self):
        return clamp("sc_years", self.v("sc_years"))

    def reps(self):
        return max(1, min(int(self.v("sc_reps") or 3), 8))

    def scale(self):
        return int(self.v("sc_scale") or 1)

    def seed(self):
        return seeds.text(self.v("sc_seed"))

    def settings(self):
        """Everything a run depends on, as it is set now (to say when results are out of
        date)."""
        return (*(tuple(sorted(self.levers(s).items())) for s in SIDES), self.years(),
                self.reps(), seeds.number(self.seed()), self.scale(),
                *spehs_schedules.fingerprint(self.take()))

    def run(self, on_run=lambda side, r, reps: None):
        """Run A, then B: {"a" and "b": scenarios.combine's results, "wall", "reps", "years",
        "settings", and "made": what made them, for the file's record}. `on_run(side, r, reps)`
        is called before run `r` (from 0) of each."""
        # by single years of age; None: the Gwembe table, no migration
        p, settings = self.take(), self.settings()
        background, migration = spehs_schedules.engine(p)
        levers = {side: self.levers(side) for side in SIDES}
        years, reps, seed, scale = self.years(), self.reps(), self.seed(), self.scale()
        out, t = {}, time.time()
        for side in SIDES:
            runs = []
            for r in range(reps):
                on_run(side, r, reps)
                runs.append(scenarios.run_one(levers[side], years, seeds.run_number(seed, r),
                                              scale, migration, background=background))
            out[side] = scenarios.combine(runs)
        made = dict(levers=levers, years=years, reps=reps, seed=seed, scale=scale,
                    migration=migration is not None, background=background is not None,
                    made_from=p["made_from"])
        return dict(out, wall=time.time() - t, reps=reps, years=years, settings=settings,
                    made=made)


def table(results):
    """The by-year table of `Inputs.run`'s results, (columns, rows)."""
    return scenarios.by_year_table(results["a"], results["b"], results["made"]["levers"])


def file(results):
    """The by-year table as a CSV in a zip, with its README."""
    m = results["made"]
    rows = [("Scenarios", s, v) for s, v in (
        ("Years", m["years"]),
        ("Starting population (copies of the 2,524 people)", m["scale"]),
        ("Runs of each scenario", m["reps"]),
        *seeds.rows(m["seed"], "First seed"),
        ("Seeds of the runs (the same for A and B)",
         ", ".join(str(seeds.run_number(m["seed"], r)) for r in range(m["reps"]))),
        *provenance.spehs_schedule_settings(m["background"], m["migration"]),
        ("Calendar date of year 0", START_DATE))]
    for side in SIDES:
        rows += [(f"Scenario {side.upper()}: levers", label, m["levers"][side][k])
                 for k, label, *_ in scenarios.LEVERS]
    rows += provenance.schedule_rows(
        m["made_from"], True, (("mortality",) if m["background"] else ())
        + (("migration",) if m["migration"] else ()))
    rec = provenance.Record("Scenarios: A and B by year, the mean and range over the runs",
                            f"{FILE}_csv.zip", rows)
    t = table(results)
    return rec.zip({f"{FILE}.csv": exporters.to_csv(t)}, [(f"{FILE}.csv", "scenarios", t[0])])
