"""A whole study in a few calls: simulate, observe with the HDSS, build the two SPEHR
databases, run the analysis queries, write the outputs.

    pop = study.simulate(params.corrected(), engine="continuous", years=20, seed=1)
    ob = study.observe(pop, study.Fieldwork(), seed=1)
    dbs = study.databases(pop, ob)                      # {"truth": tables, "observed": ...}
    res = study.analyse(dbs["observed"], periods=5)     # A_ tables
    study.write("run1", dbs, formats=("duckdb", "csv"), periods=5)
"""

from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from . import hdss, output, spehr

__all__ = ["simulate", "observe", "databases", "analyse", "write", "Fieldwork"]


def simulate(*args, **kwargs):
    """`run.simulate`. Imported when called, so that a user of the HDSS and the SPEHR output
    alone (the teaching app, whose runs are the Rust engine's) does not load the Python
    engines."""
    from .run import simulate as run_simulate
    return run_simulate(*args, **kwargs)

KEY_TABLES = {
    "episodes": "A_Observed_Episodes",
    "intervals": "A_Observed_Intervals",
    "histories": "A_Observed_Event_Histories",
    "rates": "A_Time_Sex_Age_Rates",
    "event_rates": "A_Time_Sex_Age_Event_Rates",
    "hiv_prevalence": "A_HIV_Prevalence",
    "hiv_incidence": "A_HIV_Incidence",
    "relations": "A_Relations",
    "kin": "A_Kin",
    "partners": "A_Partners",
    "networks": "A_Partner_Networks",
    "population": "A_Time_Sex_Age_Population",
    "marital": "A_Time_Sex_Age_Marital_Status",
    "households": "A_Time_Household_Sizes",
    "mothers": "A_Time_Age_Mothers",
    "sources": "A_Time_Sex_Age_Infection_Sources",
}


@dataclass
class Fieldwork:
    rounds_per_year: int = 2
    round_months: float = 3.0
    found: tuple = (0.90, 0.98)
    start_date: str = "2025-01-01"
    sero: hdss.Serosurvey = field(default_factory=hdss.Serosurvey)
    va: hdss.VerbalAutopsy = field(default_factory=hdss.VerbalAutopsy)


def observe(pop, fw=None, seed=1, run_id=0):
    fw = fw or Fieldwork()
    rng = np.random.Generator(np.random.Philox(np.random.SeedSequence(
        int(seed), spawn_key=(int(run_id), 12))))
    ob = hdss.observe(pop, rng, fw.rounds_per_year, fw.round_months, tuple(fw.found),
                      fw.sero, fw.va)
    ob["start_date"] = fw.start_date
    return ob


def databases(pop, ob, start_date=None):
    start_date = start_date or ob.get("start_date", "2025-01-01")
    return {"truth": output.build_truth(pop, start_date)[0],
            "observed": output.build_observed(pop, ob, start_date)[0]}


def ad(tables, periods=0, ages="standard"):
    return spehr.default_ad(tables, periods, ages)


def analyse(tables, periods=0, ages="standard"):
    return spehr.analyse(tables, ad(tables, periods, ages))


def write(out_dir, dbs, formats=("duckdb",), periods=0, ages="standard", tables=KEY_TABLES):
    """Write each database in the given formats, and its key tables as CSV and JSON."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    written = []
    for name, tabs in dbs.items():
        a = ad(tabs, periods, ages)
        res = spehr.analyse(tabs, a)
        for fmt in formats:
            if fmt == "duckdb":
                f = out / f"hdss_{name}.duckdb"
                spehr.to_duckdb(tabs, str(f), ad=a)
            elif fmt == "json":
                f = out / f"hdss_{name}.json"
                f.write_text(spehr.to_json(dict(tabs, **res)))
            else:
                f = out / f"hdss_{name}_csv.zip"
                f.write_bytes(spehr.to_csv_zip(dict(tabs, **res)))
            written.append(f)
        for short, table in tables.items():
            for ext, fn in (("csv", spehr.table_csv), ("json", spehr.table_json)):
                f = out / f"hdss_{name}_{short}.{ext}"
                f.write_text(fn(res[table]))
                written.append(f)
    return written
