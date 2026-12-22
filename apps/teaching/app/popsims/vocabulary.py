"""The names a program uses for the app's inputs (api.py, cli.py): for each kind of run, a word
for the input's id. The id itself (as a settings file writes it) is always accepted too.

A name may also set the choice it needs to have an effect: `tfr_end` sets Fertility to change
over the projection, `mortality_level` of a SPEHS run sets its mortality to the model's
(`IMPLIES`)."""

from popsims import paths, scenarios

FERTILITY = {"tfr": "s_tfr", "fertility_timing": "s_zf2", "fertility_spread": "s_zf3"}
MORTALITY = {"mortality_level": "s_zm1", "mortality_child": "s_zm2", "mortality_young": "s_zm3"}
MIGRATION = {"out_migration": "g_out", "in_migration": "g_in"}
MIGRATION_SHAPE = {"migration_peak_age": "g_peak", "migration_child": "g_child",
                   "migration_female": "g_ratio"}
CHANGING = FERTILITY | MORTALITY | MIGRATION
PAGES = {"fertility": "fx", "mortality": "mx", "migration": "nu"}

#: a projection or a forecast
FORECAST = {
    "years": "years", "population": "n0", "age_structure": "init", "age_width": "width",
    "runs": "reps", "seed": "seed", "srb": "srb",
    **CHANGING, **MIGRATION_SHAPE,
    **{f"{name}_end": paths.end_id(i) for name, i in CHANGING.items()},
    **{f"{name}_knots": paths.knots_id(i) for name, i in CHANGING.items()},
    **{f"{page}_change": f"{p}_form" for page, p in PAGES.items()},
    **{f"{page}_change_years": f"{p}_span" for page, p in PAGES.items()},
    **{f"{page}_file": f"{p}_file" for page, p in PAGES.items()},
    **{f"{page}_values": f"{p}_values" for page, p in PAGES.items()},
    "mystery": "mystery", "mystery_code": "code", "reveal": "reveal",
    "rounds_per_year": "ob_rpy", "round_months": "ob_months", "found": "ob_found",
    "start_date": "ob_start"}

#: SPEHS's own schedules, which One run and Scenarios both take
SCHEDULES = {
    "mortality": "sm_src", "mortality_file": "sm_file",
    **{name: i.replace("s_", "sm_") for name, i in MORTALITY.items()},
    "migration": "sn_src", "migration_file": "sn_file",
    **{name: i.replace("g_", "sn_") for name, i in (MIGRATION | MIGRATION_SHAPE).items()}}

#: one SPEHS run, its fieldwork and its analyses
SPEHS = {
    "years": "ps_years", "copies": "ps_scale", "seed": "ps_seed", "hiv_start": "ps_seedprev",
    "hiv_outside": "ps_outside", **SCHEDULES,
    "rounds_per_year": "ps_rpy", "round_months": "ps_months", "found": "ps_found",
    "start_date": "ps_start", "serosurvey_every": "ps_sero", "consent": "ps_consent",
    "verbal_autopsy": "ps_va", "va_sensitivity": "ps_va_sens", "va_specificity": "ps_va_spec",
    "period": "ps_period", "age_groups": "ps_ages"}

#: two SPEHS scenarios; each scenario's own levers are LEVERS
SCENARIOS = {"years": "sc_years", "copies": "sc_scale", "runs": "sc_reps", "seed": "sc_seed",
             **SCHEDULES}
LEVERS = tuple(k for k, *_ in scenarios.LEVERS)

KINDS = {"forecast": FORECAST, "spehs": SPEHS, "scenarios": SCENARIOS}


def _implies():
    """{input id: {input id: value}}: the choices that setting an input makes with it."""
    out = {}
    for page, p in PAGES.items():
        cols = [i for i, _ in paths.SERIES[p]]
        made = [*cols,
                *(MIGRATION_SHAPE.values() if page == "migration" else ())]
        for i in made:
            out[i] = {f"{p}_src": "model"}
        for i in cols:
            out[paths.end_id(i)] = {f"{p}_src": "model", f"{p}_time": "changes"}
            out[paths.knots_id(i)] = {f"{p}_src": "model", f"{p}_time": "changes",
                                      f"{p}_form": "curve"}
        for k in ("form", "span"):
            out[f"{p}_{k}"] = {f"{p}_time": "changes"}
        out[f"{p}_file"] = {f"{p}_src": "upload"}
        out[f"{p}_values"] = {f"{p}_time": "changes", f"{p}_form": "file"}
    for p in ("sm", "sn"):
        out[f"{p}_file"] = {f"{p}_src": "upload"}
        for i in SCHEDULES.values():
            if i.startswith(f"{p}_") and i not in (f"{p}_src", f"{p}_file"):
                out[i] = {f"{p}_src": "model"}
    out["code"] = {"mystery": True}
    return out


IMPLIES = _implies()
