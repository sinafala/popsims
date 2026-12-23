# popsims from other programs

The popsims app's simulators as a Python package and a command. They run the same code as the app:
the same settings and seed give the same numbers, and the same files byte for byte (but the date,
and DuckDB's own layout of a database).

- `popsims.project`: a cohort-component projection.
- `popsims.forecast`: the stochastic forecast, individual by individual, with a simulated HDSS that
  observes a run.
- `popsims.spehs`: one run of SPEHS: households, marriage and affairs, births, HIV, deaths and
  migration, with the HDSS's record of it.
- `popsims.compare`: two SPEHS scenarios, A and B, over several runs.

## Install

popsims needs Python 3.11 or later, numpy and duckdb; pandas is optional. Install the wheel for
your computer:

```sh
python -m pip install popsims-1.3.1-cp311-abi3-<your system>.whl
```

## A first run

```python
import popsims

f = popsims.forecast(tfr=4.2, years=50, runs=20, seed="my phrase")

t = f.table("summary_runs")      # a table: t["population"], len(t), t.to_pandas()
f.counts().shape                 # an array: (run, time, sex, age group)
f.projection.summary()           # the TFR, life expectancy, growth rates
f.save("results/")               # the file that the app's Export page gives
```

```python
s = popsims.spehs(years=20, hiv_start=5, seed="lab 3, group B")
s.table("rates", db="observed").to_csv("rates.csv")
s.save_database("run.duckdb", db="truth")

c = popsims.compare(years=20, runs=3, b={"affairs": 0.5})
c.table().to_csv("scenarios.csv")
```

## Inputs

Give inputs by name. Any left out has the app's starting value.

- **`compare` starts both scenarios at the model's values:** a lever left out is the model's
  own. (On the app's page, B opens with half of A's affairs.)
- `popsims.names("forecast")`, `("spehs")` and `("scenarios")` list the names, what each is, the
  values it takes and its starting value. `project` and `forecast` share the first list.
- **A wrong name or value is an error** (`SettingsError`) that says what is allowed. Nothing is
  corrected silently.
- **A slider takes any number in its range,** not only those on the app's steps.
- **Some names bring the choice they need.** `tfr_end=2` makes fertility change over the
  projection. `mortality_level=0.5` makes a SPEHS run take the model's mortality, not the Gwembe
  table.

### Seeds

A seed can be a number, a phrase, an email address, or any mix. Letter case and extra spaces do
not count. A text stands for a number (`f.seed`), and that number gives the same runs. The seed is
written, as you give it, in every file that records its settings.

### Inputs that change over the projection

```python
popsims.forecast(tfr=5, tfr_end=2.1, fertility_change_years=(10, 40))    # a straight line
popsims.forecast(tfr=5, tfr_end=2.1, tfr_knots=[(20, 4.5), (35, 2.5)])   # a curve: (year, value)
popsims.forecast(fertility_values="tfr_by_step.csv")                     # a value for each step
```

Without `..._change_years`, the change runs from year 10 to year 50, or to the end of a shorter
projection.

### Your own schedules

`fertility_file`, `mortality_file` and `migration_file` take a CSV file's path, or its columns as
a dict or a pandas DataFrame. The columns are the ones the app's upload takes:

- fertility: `age`, `fx`;
- mortality: `age`, `mx_female`, `mx_male`;
- migration: `age`, `out_female`, `out_male`, `in_female`, `in_male`.

```python
popsims.project(fertility_file={"age": ages, "fx": rates})
```

### Settings files

A `Settings` holds every input of the app. It reads and writes the app's settings files (Save &
load), so you can set up a run in the app and repeat it from a program, or the reverse.

```python
s = popsims.Settings.load("popsims_settings.json")
s.notes                                    # what could not be read, if anything
s.set("forecast", tfr=3.1).nudge("fertility", age=27, clicks=2)
popsims.forecast(s, seed=12)               # s itself does not change
s.save("mine.xlsx")                        # .json, .xlsx or .csv
```

Two things to know:

- A settings file does not hold your own files: give them again, as in
  `Settings.load("s.json", fertility_file="fx.csv")`.
- The app leaves out a slider's value that is between its steps, and says so. `Settings.load`
  takes it.

## Results

| Object | From | Tables | Files |
|---|---|---|---|
| `Projection` | `project` | `.table(name)`, `.tables`, `.counts()`, `.summary()` | `.save(path, table, fmt)` |
| `Forecast` | `forecast` | the same, with `run=`; `.database(db, run)`; `.projection` | `.save(…)`, `.save_database(path, db, fmt, run)` |
| `SpehsRun` | `spehs` | `.table(name, db)`, `.tables`, `.series()`, `.database(db)` | `.save(path, table, db, fmt)`, `.save_database(path, db, fmt)` |
| `Comparison` | `compare` | `.table()` | `.save(path)` |

- `.tables` lists the names of the tables and what each holds.
- `db` is `"truth"`, the complete history, or `"observed"`, what the HDSS recorded. The
  `save` methods of SPEHS and every `save_database` also take `"both"`.
- **Runs are numbered from 1.** The forecast keeps the people of its first 20 runs.
- `.observe(rounds_per_year=1, found=(60, 80))` observes the same run with other fieldwork. For
  SPEHS it also changes `period` (0: the whole record, 5 or 1 years) and `age_groups`. Nothing is
  simulated again.
- A saved CSV is a zip: the data, and a `README.txt` with the settings and what each column means.
  Excel, JSON and DuckDB files hold both as tables (`Run_Settings`, `Data_Dictionary`). For a bare
  CSV, use `.table(…).to_csv(path)`.

## Large runs

popsims checks the computer's memory before a SPEHS run or a database, and watches it while a
SPEHS run goes.

- `TooLarge`: the run or database was refused before it started.
- `Stopped`: a run was stopped because memory was running out, or it was far slower than expected.
- SPEHS runs of more than 60 years, and databases past the usual limit, need `large=True`. The
  memory checks still apply.

`popsims.spehs(…, on_year=f)` calls `f(year, residents)` after each year, and `popsims.compare(…,
on_run=f)` calls `f(side, run, runs)` before each run, to show progress.

## The command

```sh
popsims names forecast
popsims forecast --set tfr=4.2 years=50 runs=20 --seed "my phrase" --out results/
popsims project popsims_settings.json --table lifetables --format xlsx --out results/
popsims spehs --set years=20 hiv_start=5 --table rates --db observed --out results/
popsims spehs --set years=20 --database both --format duckdb --out results/
popsims compare --set years=20 runs=3 --b affairs=0.5 --out results/
popsims settings --set tfr=4.2 --out mine.json
```

It prints the path of the file it wrote. `python -m popsims` is the same command, and
`popsims forecast --help` lists the options.

## The same results later

A new version of popsims can change the results for the same seed. Every file records the version
that made it (`popsims.__version__`), so use one version for one piece of work.
