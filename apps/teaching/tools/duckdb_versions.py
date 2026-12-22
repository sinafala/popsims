"""Does the SPEHR analysis SQL run in another version of DuckDB, and give the same tables?

The browser build runs Pyodide's DuckDB (1.1.2 in Pyodide 0.27.7), not the desktop program's
(2.0.1), and the tests only run the desktop's. Until 2026-12-07 three statements of
spehs/spehr_sql.py could not be bound by 1.1.2, so every DuckDB download in a browser failed.
Run this after a change to the SQL, or to Shinylive's Pyodide. Two steps, in two Pythons:

    # 1. with the app's venv: a small observed database as Parquet files, and the SQL
    ~/.venvs/ccpm-teach/bin/python apps/teaching/tools/duckdb_versions.py export DIR
    # 2. with a Python that has the other DuckDB: run the SQL, hash every table
    uv venv DIR/venv && uv pip install --python DIR/venv/bin/python duckdb==1.1.2 pyarrow
    DIR/venv/bin/python apps/teaching/tools/duckdb_versions.py check DIR
    ~/.venvs/ccpm-teach/bin/python apps/teaching/tools/duckdb_versions.py check DIR
    # 3. compare the two
    python3 apps/teaching/tools/duckdb_versions.py compare DIR

DIR is a scratch folder (not in the repository). `check` lists the statements that fail and
writes DIR/sums_<version>.json; `compare` lists the tables and views whose rows differ between
the versions. Row_ID (an arbitrary row number) differs in tmp_Influences,
Select_Person_Event_Kinds and tmp_Other_Persons, and nowhere else.
"""

import hashlib
import json
import sys
from pathlib import Path


def export(out):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
    import duckdb
    from popsims import spehs_hdss as RH
    from popsims import spehs_rust as SR
    from popsims import spehs_spehr as RS
    from spehs import spehr, spehr_sql, study

    pop = SR.simulate(model="v0.3", years=5, seed=1, seed_prevalence=0.1)
    rec = RS.record(pop)
    tabs = RS.build_observed(pop, RH.observe(pop, seed=11, rec=rec), "2025-01-01", rec=rec)[0]
    base = {k: v for k, v in tabs.items()
            if not k.startswith("AD_") and k not in spehr.ANALYSIS_TABLES}
    con = duckdb.connect()
    spehr._write(con, base)
    spehr_sql.set_ad_tables(con, *study.ad(tabs, 0, "standard"))
    names = [r[0] for r in con.execute("SELECT table_name FROM information_schema.tables "
                                       "WHERE table_type = 'BASE TABLE'").fetchall()]
    for n in names:
        con.execute(f"COPY \"{n}\" TO '{out / (n + '.parquet')}' (FORMAT PARQUET)")
    stmts = [("macros", "MACROS", spehr_sql.MACROS)]
    stmts += [("check view", n, f'CREATE OR REPLACE VIEW "{n}" AS {s}')
              for n, s in spehr_sql.CHECKS.items()]
    stmts += [(f"chain {k}", n, f'CREATE OR REPLACE {k.upper()} "{n}" AS {s}')
              for k, n, s in spehr_sql.CHAIN]
    stmts += [("view", n, f'CREATE OR REPLACE VIEW "{n}" AS {s}')
              for n, s in spehr.VIEWS.items()]
    (out / "statements.json").write_text(json.dumps({"tables": names, "statements": stmts}))
    print(f"DuckDB {duckdb.__version__}: {len(names)} tables, {len(stmts)} statements")


def check(d):
    import duckdb

    spec = json.loads((d / "statements.json").read_text())
    con = duckdb.connect()
    for n in spec["tables"]:
        con.execute(f"CREATE TABLE \"{n}\" AS "
                    f"SELECT * FROM read_parquet('{d / (n + '.parquet')}')")
    bad = 0
    for kind, name, sql in spec["statements"]:
        try:
            con.execute(sql)
        except Exception as e:  # noqa: BLE001 - every failure is listed
            bad += 1
            print(f"FAILS {kind} {name}: {' '.join(str(e).split())[:300]}")
    sums = {}
    for (n,) in con.execute("SELECT table_name FROM information_schema.tables "
                            "ORDER BY 1").fetchall():
        rows = sorted(repr(r) for r in con.execute(f'SELECT * FROM "{n}"').fetchall())
        sums[n] = [len(rows), hashlib.md5("\n".join(rows).encode()).hexdigest()]
    (d / f"sums_{duckdb.__version__}.json").write_text(json.dumps(sums, indent=0))
    print(f"DuckDB {duckdb.__version__}: {bad} of {len(spec['statements'])} statements fail; "
          f"{len(sums)} tables and views hashed")
    return 1 if bad else 0


def compare(d):
    files = sorted(d.glob("sums_*.json"))
    if len(files) != 2:
        sys.exit(f"need two sums_<version>.json in {d}, found {len(files)}")
    a, b = (json.loads(f.read_text()) for f in files)
    differ = sorted(set(a) ^ set(b)) + [n for n in sorted(set(a) & set(b)) if a[n] != b[n]]
    print(f"{files[0].stem[5:]} and {files[1].stem[5:]}: {len(a)} and {len(b)} tables and "
          f"views; differing: {differ or 'none'}")
    return 1 if any(n.startswith("A_") for n in differ) else 0


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] not in ("export", "check", "compare"):
        sys.exit(__doc__)
    sys.exit({"export": export, "check": check, "compare": compare}[sys.argv[1]](
        Path(sys.argv[2]).resolve()))
