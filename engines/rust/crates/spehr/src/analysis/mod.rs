//! # The SPEHR analyses
//!
//! From a SPEHR database and the analysis parameters, the twenty-one tables the teaching app
//! shows and exports (`docs/spec/spehr-analysis.md`): the parameters (`AD_Time_Intervals`,
//! `AD_Age_Groups`), the observed intervals, the event histories, the observed event history
//! by episode ([`episodes`]), the rates of births, deaths,
//! events, HIV prevalence and HIV incidence by period, sex and age group, the influence rows
//! the analyses could not use, and the graph extracts ([`graph`]: relations, kin, partners and
//! partner networks).
//!
//! **The reference.** This module is the reference implementation (Sam, 2026-12-03). The SQL
//! (`spehr_sql.py`, run by DuckDB) keeps an equivalent of every extract, and the app's test
//! (`apps/teaching/tests/test_spehr_analysis.py`) keeps the two equal.
//!
//! **History.** Phase 1 of the audit wrote this module from the specification of what the SQL
//! computed and showed the two equal. Phase 2 applied Sam's decisions on the specification's
//! questions Q1–Q24 (`docs/reviews/2026-12-03_spehr-sql-audit.md`, sections 2–3;
//! `docs/decisions.md`, 2026-12-03 late) to both, and Sam's choices on what phase 2 left open
//! (`docs/decisions.md`, 2026-12-04). Each rule lives in one place:
//!
//! | Q | Rule | Where |
//! |---|---|---|
//! | Q1 | An in-migration counts at its first observation, over observed person-time | [`intervals::attach_in_migrations`], [`rates::event_counts`] |
//! | Q2 | Mother-to-child infections (transmitted by the person's mother) reported apart from incidence and the event rates | [`hiv::Mothers`], [`hiv::recorded`], [`hiv::mother_to_child`], [`rates::event_counts`] |
//! | Q3, Q4 | Serosurvey spells only while observed; stop at the first positive | [`hiv::serosurvey`] |
//! | Q5, Q6 | One definition of a birth (each parent, by sex) and of a death | [`rates::concept_counts`] |
//! | Q7 | One person-year rule, in whole seconds | [`exposure::Grid::split`], [`exposure::years`] |
//! | Q8 | Every rate missing at zero person-years | [`rates::per_1000`], [`rates::ratio`] |
//! | Q9 | `Other_Person_ID`: the counterpart | [`events::OtherPersons`] |
//! | Q10, Q11 | Observation read in order; a lone observation is [t, t]; no merging | [`intervals::observe`] |
//! | Q12, Q13 | Calendar periods to the end of the record, breaking at multiples of their width; a last period under a week folded | [`params::default_periods`], [`params::period_label`] |
//! | Q14 | Units year, month, week, day; fractional ages | [`time::AgeUnit::parse`], [`time::age_at`] |
//! | Q15, Q22 | Every kind and source listed, with zeros | [`events::DeathKinds`], [`rates::event_counts`], [`analyse`] |
//! | Q16 | One value per attribute, the latest by observation | [`persons::Persons::build`] |
//! | Q17 | Everything by ID; "End of record" by its event type | [`db::Codes`], [`intervals::observed`] |
//! | Q18 | Unusable influence rows reported | [`db::qualified_influences`] |
//! | Q19 | Ties broken by rule | [`events::histories`], [`events::EventTexts`], [`hiv::serosurvey`] |
//! | Q20 | One precision: the second | [`time::to_second`], [`hiv::midpoint`] |
//! | Q21 | Events and tests count only within observation | [`intervals::PersonIntervals::covers`] |
//! | Q23 | A move at an interval's boundary counts | [`intervals::attach_in_migrations`] |
//! | Q24 | `Starts_Interval` and `Stops_Interval` alike | [`events::starts_interval`] |
//!
//! Timestamps are microseconds since 1970, whole seconds ([`time`]); text columns hold
//! [`Sym`]s, indices into the result's [`Strings`].

use std::collections::HashMap;

pub mod db;
pub mod episodes;
pub mod events;
pub mod exposure;
pub mod graph;
pub mod hiv;
pub mod intervals;
pub mod params;
pub mod persons;
pub mod rates;
pub mod structure;
pub mod time;

pub use db::Database;
pub use params::{AgeGroup, AgeScheme, Params, TimeInterval};
use time::Ts;

// ---------------------------------------------------------------------------------- strings

/// A text value: an index into [`Strings`].
#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash, PartialOrd, Ord)]
pub struct Sym(pub u32);

/// The distinct texts of a result, each once.
#[derive(Clone, Debug, Default)]
pub struct Strings {
    /// The texts; a [`Sym`] is a position here.
    pub list: Vec<String>,
    map: HashMap<String, Sym>,
}

impl Strings {
    /// The symbol of `s`, added if new.
    pub fn intern(&mut self, s: &str) -> Sym {
        if let Some(&k) = self.map.get(s) {
            return k;
        }
        let k = Sym(self.list.len() as u32);
        self.list.push(s.to_string());
        self.map.insert(s.to_string(), k);
        k
    }

    /// The text of `k`.
    pub fn get(&self, k: Sym) -> &str {
        &self.list[k.0 as usize]
    }
}

// ---------------------------------------------------------------------------------- output

/// `A_State_Coalesced_Observed_Intervals` (spec 4.1).
#[derive(Clone, Debug, Default)]
pub struct CoalescedTable {
    /// `State_ID`.
    pub state: Vec<i64>,
    /// `Start`.
    pub start: Vec<Ts>,
    /// `Stop`.
    pub stop: Vec<Ts>,
}

/// `A_Person_Name_Sex_Observed_Intervals` (spec 4.2).
#[derive(Clone, Debug, Default)]
pub struct PersonIntervalsTable {
    /// `Person_ID`.
    pub person: Vec<i64>,
    /// `Person_Name`.
    pub name: Vec<Option<Sym>>,
    /// `Person_Sex`.
    pub sex: Vec<Sym>,
    /// `DOB`.
    pub dob: Vec<Option<Ts>>,
    /// `DOD`.
    pub dod: Vec<Option<Ts>>,
    /// `Start`.
    pub start: Vec<Ts>,
    /// `Stop`.
    pub stop: Vec<Ts>,
}

/// `A_Observed_Intervals` (spec 4.3).
#[derive(Clone, Debug, Default)]
pub struct ObservedIntervalsTable {
    /// `Person_ID`.
    pub person: Vec<i64>,
    /// `Person_Key`.
    pub key: Vec<Option<i64>>,
    /// `Person_Name`.
    pub name: Vec<Option<Sym>>,
    /// `Person_Sex`.
    pub sex: Vec<Sym>,
    /// `DOB`.
    pub dob: Vec<Option<Ts>>,
    /// `DOD`.
    pub dod: Vec<Option<Ts>>,
    /// `Mother_ID`.
    pub mother: Vec<Option<i64>>,
    /// `Interval`.
    pub interval: Vec<i64>,
    /// `Start`.
    pub start: Vec<Ts>,
    /// `Start_Type`.
    pub start_type: Vec<Sym>,
    /// `Stop`.
    pub stop: Vec<Ts>,
    /// `Stop_Type`.
    pub stop_type: Vec<Sym>,
    /// `Years`.
    pub years: Vec<f64>,
}

/// `A_Observed_Episodes` (spec 4.19): the observed event history.
#[derive(Clone, Debug, Default)]
pub struct EpisodesTable {
    /// `Person_ID`.
    pub person: Vec<i64>,
    /// `Person_Key`.
    pub key: Vec<Option<i64>>,
    /// `Sex`.
    pub sex: Vec<Sym>,
    /// `DOB`.
    pub dob: Vec<Option<Ts>>,
    /// `Mother_ID`: the person's mother (4.3's, on every row).
    pub mother: Vec<Option<i64>>,
    /// `Interval`.
    pub interval: Vec<i64>,
    /// `Episode`.
    pub episode: Vec<i64>,
    /// `Start`.
    pub start: Vec<Ts>,
    /// `Start_Event`.
    pub start_event: Vec<Sym>,
    /// `Stop`.
    pub stop: Vec<Ts>,
    /// `Stop_Event`.
    pub stop_event: Vec<Sym>,
    /// `Other_Person_ID`.
    pub other: Vec<Option<i64>>,
    /// `Age_Start`.
    pub age_start: Vec<Option<f64>>,
    /// `Age_Stop`.
    pub age_stop: Vec<Option<f64>>,
    /// `Years`.
    pub years: Vec<f64>,
}

/// `A_Observed_Event_Histories` (spec 4.4).
#[derive(Clone, Debug, Default)]
pub struct HistoriesTable {
    /// `Person_ID`.
    pub person: Vec<i64>,
    /// `Person_Key`.
    pub key: Vec<Option<i64>>,
    /// `Interval`.
    pub interval: Vec<i64>,
    /// `Seq`.
    pub seq: Vec<i64>,
    /// `Event_Timestamp`.
    pub timestamp: Vec<Ts>,
    /// `Event`.
    pub event: Vec<Option<Sym>>,
    /// `Influence_Name`.
    pub influence: Vec<Sym>,
    /// `Observation_Action`.
    pub action: Vec<Option<Sym>>,
    /// `Kind`.
    pub kind: Vec<Option<Sym>>,
    /// `Detail`.
    pub detail: Vec<Option<Sym>>,
    /// `Other_Person_ID`.
    pub other: Vec<Option<i64>>,
    /// `Recorded_Timestamp`.
    pub recorded: Vec<Option<Ts>>,
    /// `Event_ID`.
    pub event_id: Vec<i64>,
    /// `In_Interval`.
    pub in_interval: Vec<bool>,
    /// `Starts_Interval`.
    pub starts: Vec<bool>,
    /// `Stops_Interval`.
    pub stops: Vec<bool>,
    /// `Start_Type`.
    pub start_type: Vec<Sym>,
    /// `Stop_Type`.
    pub stop_type: Vec<Sym>,
}

/// The cell labels of a grid table: `Time_Interval`, `Sex`, `Age_Group`.
#[derive(Clone, Debug, Default)]
pub struct CellLabels {
    /// `Time_Interval`.
    pub time: Vec<Sym>,
    /// `Sex`.
    pub sex: Vec<Sym>,
    /// `Age_Group`.
    pub age: Vec<Sym>,
}

/// `A_Time_Sex_Age_Rates` (spec 4.5).
#[derive(Clone, Debug, Default)]
pub struct RatesTable {
    /// The cells.
    pub cells: CellLabels,
    /// `Births_Observed`.
    pub births: Vec<i64>,
    /// `Deaths_Observed`.
    pub deaths: Vec<i64>,
    /// `Person_Years_Observed`.
    pub person_years: Vec<f64>,
    /// `Fx_per_1000`.
    pub fx: Vec<Option<f64>>,
    /// `Mx_per_1000`.
    pub mx: Vec<Option<f64>>,
}

/// `A_Time_Sex_Age_Event_Rates` (spec 4.6).
#[derive(Clone, Debug, Default)]
pub struct EventRatesTable {
    /// The cells.
    pub cells: CellLabels,
    /// `Event_Kind`.
    pub kind: Vec<Sym>,
    /// `Events`.
    pub events: Vec<i64>,
    /// `Person_Years`.
    pub person_years: Vec<f64>,
    /// `Rate_per_1000`.
    pub rate: Vec<Option<f64>>,
}

/// `A_HIV_Prevalence` (spec 4.7).
#[derive(Clone, Debug, Default)]
pub struct PrevalenceTable {
    /// The cells.
    pub cells: CellLabels,
    /// `Tests_Offered`.
    pub offered: Vec<i64>,
    /// `Refused`.
    pub refused: Vec<i64>,
    /// `Tested`.
    pub tested: Vec<i64>,
    /// `Positive`.
    pub positive: Vec<i64>,
    /// `Prevalence_Tested`.
    pub prevalence_tested: Vec<Option<f64>>,
    /// `Person_Years`.
    pub person_years: Vec<f64>,
    /// `Positive_Person_Years`.
    pub positive_person_years: Vec<f64>,
    /// `Prevalence_Person_Time`.
    pub prevalence_person_time: Vec<Option<f64>>,
}

/// `A_HIV_Incidence` (spec 4.8).
#[derive(Clone, Debug, Default)]
pub struct IncidenceTable {
    /// The cells.
    pub cells: CellLabels,
    /// `Source`.
    pub source: Vec<Sym>,
    /// `New_Infections`.
    pub new_infections: Vec<i64>,
    /// `Person_Years_At_Risk`.
    pub person_years: Vec<f64>,
    /// `Incidence_per_1000`.
    pub incidence: Vec<Option<f64>>,
}

/// `A_Dropped_Influences` (spec 4.9) [Q18].
#[derive(Clone, Debug, Default)]
pub struct DroppedTable {
    /// `Event_ID`.
    pub event: Vec<i64>,
    /// `State_ID`.
    pub state: Vec<i64>,
    /// `Influence_Type_ID`.
    pub itype: Vec<i64>,
    /// `Observation_Action_ID`.
    pub action: Vec<i64>,
    /// `Problem`.
    pub problem: Vec<Sym>,
}

/// The twenty-one tables of the analyses (spec section 1).
#[derive(Clone, Debug)]
pub struct Analysis {
    /// The texts the [`Sym`]s name.
    pub strings: Strings,
    /// `AD_Time_Intervals` and `AD_Age_Groups`.
    pub params: Params,
    /// `A_State_Coalesced_Observed_Intervals`.
    pub coalesced: CoalescedTable,
    /// `A_Person_Name_Sex_Observed_Intervals`.
    pub person_intervals: PersonIntervalsTable,
    /// `A_Observed_Intervals`.
    pub observed_intervals: ObservedIntervalsTable,
    /// `A_Observed_Event_Histories`.
    pub histories: HistoriesTable,
    /// `A_Observed_Episodes` (spec 4.19).
    pub episodes: EpisodesTable,
    /// `A_Time_Sex_Age_Rates`.
    pub rates: RatesTable,
    /// `A_Time_Sex_Age_Event_Rates`.
    pub event_rates: EventRatesTable,
    /// `A_HIV_Prevalence`.
    pub prevalence: PrevalenceTable,
    /// `A_HIV_Incidence`.
    pub incidence: IncidenceTable,
    /// `A_Dropped_Influences`.
    pub dropped: DroppedTable,
    /// `A_Relations` (spec 4.10).
    pub relations: graph::RelationsTable,
    /// `A_Kin` (spec 4.11).
    pub kin: graph::KinTable,
    /// `A_Partners` (spec 4.12).
    pub partners: graph::PartnersTable,
    /// `A_Partner_Networks` (spec 4.13).
    pub networks: graph::NetworksTable,
    /// `A_Time_Sex_Age_Population` (spec 4.14).
    pub population: PopulationTable,
    /// `A_Time_Household_Sizes` (spec 4.15).
    pub household_sizes: HouseholdSizesTable,
    /// `A_Time_Age_Mothers` (spec 4.16).
    pub mothers: MothersTable,
    /// `A_Time_Sex_Age_Infection_Sources` (spec 4.17).
    pub infection_sources: InfectionSourcesTable,
    /// `A_Time_Sex_Age_Marital_Status` (spec 4.18).
    pub marital: MaritalTable,
}

/// `A_Time_Sex_Age_Marital_Status` (spec 4.18).
#[derive(Clone, Debug, Default)]
pub struct MaritalTable {
    /// The cells.
    pub cells: CellLabels,
    /// `Status`.
    pub status: Vec<Sym>,
    /// `Persons`.
    pub persons: Vec<i64>,
}

/// `A_Time_Sex_Age_Infection_Sources` (spec 4.17).
#[derive(Clone, Debug, Default)]
pub struct InfectionSourcesTable {
    /// The cells.
    pub cells: CellLabels,
    /// `Source`.
    pub source: Vec<Sym>,
    /// `Infections`.
    pub infections: Vec<i64>,
}

/// `A_Time_Sex_Age_Population` (spec 4.14).
#[derive(Clone, Debug, Default)]
pub struct PopulationTable {
    /// The cells.
    pub cells: CellLabels,
    /// `Persons`: counted at the period's start.
    pub persons: Vec<i64>,
}

/// `A_Time_Household_Sizes` (spec 4.15).
#[derive(Clone, Debug, Default)]
pub struct HouseholdSizesTable {
    /// `Time_Interval`.
    pub time: Vec<Sym>,
    /// `Household_Size`.
    pub size: Vec<i64>,
    /// `Households`.
    pub households: Vec<i64>,
    /// `Persons`: size × households.
    pub persons: Vec<i64>,
}

/// `A_Time_Age_Mothers` (spec 4.16).
#[derive(Clone, Debug, Default)]
pub struct MothersTable {
    /// `Time_Interval`.
    pub time: Vec<Sym>,
    /// `Age_Group`.
    pub age: Vec<Sym>,
    /// `Persons`, `Mother_Here`, `Mother_Elsewhere`, `Mother_Dead`, `Mother_Unknown`.
    pub counts: [Vec<i64>; 5],
}

// ---------------------------------------------------------------------------------- grid order

/// The grid tables' cells in output order (spec 2.9): by the period's `Start_Date`, then its
/// `ID` [Q19], then sex (byte order), then the age group's `ID`.
struct Order {
    periods: Vec<usize>,
    ages: Vec<usize>,
    sexes: usize,
    time_labels: Vec<Sym>,
    sex_labels: Vec<Sym>,
    age_labels: Vec<Sym>,
}

impl Order {
    fn new(params: &Params, sexes: &[Sym], strings: &mut Strings) -> Order {
        let mut periods: Vec<usize> = (0..params.periods.len()).collect();
        periods.sort_by_key(|&p| (params.periods[p].start, params.periods[p].id, p));
        let mut ages: Vec<usize> = (0..params.ages.len()).collect();
        ages.sort_by_key(|&a| (params.ages[a].id, a));
        Order {
            periods,
            ages,
            sexes: sexes.len(),
            time_labels: params
                .periods
                .iter()
                .map(|p| strings.intern(&p.label))
                .collect(),
            sex_labels: sexes.to_vec(),
            age_labels: params
                .ages
                .iter()
                .map(|a| strings.intern(&a.label))
                .collect(),
        }
    }

    /// The cells of period `p` in order.
    fn cells(&self, p: usize) -> impl Iterator<Item = (usize, usize, usize)> + '_ {
        (0..self.sexes).flat_map(move |s| self.ages.iter().map(move |&a| (p, s, a)))
    }

    /// Every cell in order.
    fn all(&self) -> impl Iterator<Item = (usize, usize, usize)> + '_ {
        self.periods.iter().flat_map(|&p| self.cells(p))
    }

    fn label(&self, c: &mut CellLabels, (p, s, a): (usize, usize, usize)) {
        c.time.push(self.time_labels[p]);
        c.sex.push(self.sex_labels[s]);
        c.age.push(self.age_labels[a]);
    }
}

// ---------------------------------------------------------------------------------- analyse

/// The default parameters (spec 3): periods of `periods` whole years (0: one period) and the
/// age groups of `ages`.
pub fn default_params(db: &Database, periods: u32, ages: AgeScheme) -> Result<Params, String> {
    Ok(Params {
        periods: params::default_periods(db, periods)?,
        ages: params::default_ages(ages),
    })
}

/// The analyses of `db` with the default parameters ([`default_params`]).
pub fn analyse_default(db: &Database, periods: u32, ages: AgeScheme) -> Result<Analysis, String> {
    analyse(db, default_params(db, periods, ages)?)
}

/// The incidence sources (spec 4.8), in byte order, every one listed [Q22].
pub const SOURCES: [&str; 3] = ["infections", "mother-to-child", "serosurvey"];

/// The twenty-one tables of the analyses of `db` with the parameters `params` (spec 4).
pub fn analyse(db: &Database, params: Params) -> Result<Analysis, String> {
    db.check()?;
    params.check()?;
    let mut strings = Strings::default();
    let codes = db::Codes::resolve(db);
    let events = db::IdIndex::new(&db.events.id);
    let (inf, dropped) = db::qualified_influences(db, &codes, &events);
    let persons = persons::Persons::build(db, &codes, &events, &inf, &mut strings);
    let texts = events::EventTexts::build(db, &codes, &events, &mut strings);
    let timelines = intervals::Timelines::new(db, &inf);
    let others = events::OtherPersons::build(&codes, &inf);
    let mothers = hiv::Mothers::build(&codes, &inf, &persons, &others);

    // 4.1, 4.2, the in-migrations' intervals, 4.3
    let observed_states = intervals::observe(&inf, &timelines);
    let pint = intervals::PersonIntervals::new(&observed_states, &persons);
    let moves = intervals::attach_in_migrations(&codes, &inf, &persons, &pint);
    let cx = intervals::Context {
        db,
        codes: &codes,
        inf: &inf,
        timelines: &timelines,
        moves: &moves,
        others: &others,
    };
    let observed = intervals::observed(&cx, &persons, &pint);

    // 4.4
    let hist = events::histories(&events::HistoryInput {
        db,
        codes: &codes,
        inf: &inf,
        timelines: &timelines,
        pint: &pint,
        observed: &observed,
        moves: &moves,
    });

    // 4.19
    let eps = episodes::episodes(
        &episodes::EpisodeInput {
            db,
            codes: &codes,
            inf: &inf,
            timelines: &timelines,
            pint: &pint,
            observed: &observed,
            moves: &moves,
            others: &others,
            mothers: &mothers,
        },
        &mut strings,
    );

    // the grid tables
    let grid = exposure::Grid::new(&params, persons.sexes.len())?;
    let order = Order::new(&params, &persons.sexes, &mut strings);
    let secs = rates::observed_seconds(&grid, &persons, &pint);
    let py = |(p, s, a)| exposure::years(secs.get(p, s, a));

    // 4.5
    let bc = rates::birth_counts(&grid, &codes, &inf, &persons, &pint);
    let dc = rates::death_counts(&grid, &codes, &inf, &persons, &pint);
    let mut rt = RatesTable::default();
    for c in order.all() {
        order.label(&mut rt.cells, c);
        let (b, d, y) = (bc.get(c.0, c.1, c.2), dc.get(c.0, c.1, c.2), py(c));
        rt.births.push(b);
        rt.deaths.push(d);
        rt.person_years.push(y);
        rt.fx.push(rates::per_1000(b as f64, y));
        rt.mx.push(rates::per_1000(d as f64, y));
    }

    // 4.6
    let deaths = events::DeathKinds::build(&codes, &inf, &persons, &texts);
    let counts = rates::event_counts(&rates::EventInput {
        grid: &grid,
        codes: &codes,
        inf: &inf,
        persons: &persons,
        pint: &pint,
        moves: &moves,
        texts: &texts,
        deaths: &deaths,
        others: &others,
        mothers: &mothers,
    });
    let kinds: Vec<(Sym, &exposure::Cells<i64>)> =
        counts.iter().map(|(k, c)| (strings.intern(k), c)).collect();
    let mut er = EventRatesTable::default();
    for &p in &order.periods {
        for &(k, n) in &kinds {
            for c in order.cells(p) {
                order.label(&mut er.cells, c);
                let (n, y) = (n.get(c.0, c.1, c.2), py(c));
                er.kind.push(k);
                er.events.push(n);
                er.person_years.push(y);
                er.rate.push(rates::per_1000(n as f64, y));
            }
        }
    }

    // 4.7
    let tests = hiv::tests(db, &codes, &inf, &persons, &pint, &texts);
    let tc = hiv::test_counts(&grid, &persons, &tests);
    let doi = hiv::infections(&codes, &inf, &persons, &mothers, &others);
    let pos = hiv::positive_seconds(&grid, &persons, &pint, &doi);
    let hiv_known = hiv::status_known(db, &doi);
    let mut pv = PrevalenceTable::default();
    for c in order.all() {
        let (p, s, a) = c;
        order.label(&mut pv.cells, c);
        let (tested, positive) = (tc.tested.get(p, s, a), tc.positive.get(p, s, a));
        let (y, yp) = (py(c), exposure::years(pos.get(p, s, a)));
        pv.offered.push(tc.offered.get(p, s, a));
        pv.refused.push(tc.refused.get(p, s, a));
        pv.tested.push(tested);
        pv.positive.push(positive);
        pv.prevalence_tested
            .push(rates::ratio(positive as f64, tested as f64));
        pv.person_years.push(y);
        pv.positive_person_years.push(yp);
        // missing also when the database does not know its people's HIV status [Q2]
        pv.prevalence_person_time
            .push(if hiv_known { rates::ratio(yp, y) } else { None });
    }

    // 4.10–4.13, the graph extracts
    let relations = graph::relations(db, &codes, &inf, &persons);
    let kin = graph::kin(
        &graph::parents(&codes, &relations),
        &persons,
        graph::GENERATIONS,
        &mut strings,
    );
    let before = graph::stopped_before_record(db, &codes, &inf);
    let partners = graph::partners(db, &persons, &before);
    let networks = graph::networks(&partners);

    // 4.17, the sources of infection: each infection observed (as an event, 2.8), at its time
    let mut by_source: Vec<exposure::Cells<i64>> = (0..hiv::INFECTION_SOURCES.len())
        .map(|_| exposure::Cells::new(&grid))
        .collect();
    for (k, src) in hiv::infection_sources(db, &codes, &inf, &persons, &others, &mothers, &partners)
    {
        let r = &inf[k];
        if pint.covers(r.state, r.ts) {
            let p = &persons.rows[persons.get(r.state).unwrap_or(0)];
            grid.place(r.ts, p.dob, |q, a| {
                *by_source[src].get_mut(q, p.sex_ix, a) += 1
            });
        }
    }
    let mut infection_sources = InfectionSourcesTable::default();
    for (src, name) in hiv::INFECTION_SOURCES.iter().enumerate() {
        let sym = strings.intern(name);
        for c in order.all() {
            order.label(&mut infection_sources.cells, c);
            infection_sources.source.push(sym);
            infection_sources
                .infections
                .push(by_source[src].get(c.0, c.1, c.2));
        }
    }

    // 4.14–4.16, the structure on each period's first instant
    let st = structure::structure(
        db,
        &codes,
        &inf,
        &persons,
        &pint,
        &observed_states,
        &grid,
        &params,
        &mothers,
    );
    let mut population = PopulationTable::default();
    for c in order.all() {
        order.label(&mut population.cells, c);
        population.persons.push(st.population.get(c.0, c.1, c.2));
    }
    let mut marital = MaritalTable::default();
    for (k, name) in structure::MARITAL.iter().enumerate() {
        let sym = strings.intern(name);
        for c in order.all() {
            order.label(&mut marital.cells, c);
            marital.status.push(sym);
            marital.persons.push(st.marital[k].get(c.0, c.1, c.2));
        }
    }
    let mut household_sizes = HouseholdSizesTable::default();
    let mut mothers_t = MothersTable::default();
    for &p in &order.periods {
        for (&size, &n) in &st.households[p] {
            household_sizes.time.push(order.time_labels[p]);
            household_sizes.size.push(size);
            household_sizes.households.push(n);
            household_sizes.persons.push(size * n);
        }
        for &a in &order.ages {
            mothers_t.time.push(order.time_labels[p]);
            mothers_t.age.push(order.age_labels[a]);
            for (k, col) in mothers_t.counts.iter_mut().enumerate() {
                col.push(st.mothers[p][a][k]);
            }
        }
    }

    // 4.8, every source [Q22]
    let sources = [
        hiv::recorded(&grid, &persons, &pint, &doi, hiv_known),
        hiv::mother_to_child(&grid, &persons, &pint, &doi),
        hiv::serosurvey(&grid, &persons, &pint, &tests),
    ];
    let mut it = IncidenceTable::default();
    for (name, inc) in SOURCES.iter().zip(&sources) {
        let k = strings.intern(name);
        for c in order.all() {
            let (p, s, a) = c;
            order.label(&mut it.cells, c);
            let (n, y) = (
                inc.infections.get(p, s, a),
                exposure::years(inc.seconds.get(p, s, a)),
            );
            it.source.push(k);
            it.new_infections.push(n);
            it.person_years.push(y);
            it.incidence.push(rates::per_1000(n as f64, y));
        }
    }

    // the interval and history tables
    let (start_labels, stop_labels) = intervals::type_labels(&mut strings);
    let start_ix = |t: intervals::StartType| start_labels[t as usize];
    let stop_ix = |t: intervals::StopType| stop_labels[t as usize];
    let ct = CoalescedTable {
        state: observed_states.iter().map(|i| i.state).collect(),
        start: observed_states.iter().map(|i| i.start).collect(),
        stop: observed_states.iter().map(|i| i.stop).collect(),
    };
    let mut pt = PersonIntervalsTable::default();
    for r in &pint.rows {
        let p = &persons.rows[r.p];
        pt.person.push(r.id);
        pt.name.push(p.name);
        pt.sex.push(p.sex);
        pt.dob.push(p.dob);
        pt.dod.push(p.dod);
        pt.start.push(r.start);
        pt.stop.push(r.stop);
    }
    let mut ot = ObservedIntervalsTable::default();
    for o in &observed {
        let r = &pint.rows[o.pi];
        let p = &persons.rows[r.p];
        ot.person.push(r.id);
        ot.key.push(p.key);
        ot.name.push(p.name);
        ot.sex.push(p.sex);
        ot.dob.push(p.dob);
        ot.dod.push(p.dod);
        ot.mother.push(o.mother);
        ot.interval.push(o.number);
        ot.start.push(r.start);
        ot.start_type.push(start_ix(o.start_type));
        ot.stop.push(r.stop);
        ot.stop_type.push(stop_ix(o.stop_type));
        ot.years.push(o.years);
    }
    let syms = |m: &db::IdMap<String>, strings: &mut Strings| -> db::IdMap<Sym> {
        m.iter().map(|(&k, v)| (k, strings.intern(v))).collect()
    };
    let kind_syms = syms(&codes.kind_names, &mut strings);
    let event_syms = syms(&codes.event_names, &mut strings);
    let action_syms = syms(&codes.action_names, &mut strings);
    let itype_syms: Vec<Sym> = codes
        .itypes
        .iter()
        .map(|t| strings.intern(&t.name))
        .collect();
    let mut ht = HistoriesTable::default();
    for h in &hist {
        let o = &observed[h.interval];
        let r = &pint.rows[o.pi];
        let f = &inf[h.inf as usize];
        let ev = f.event as usize;
        let it = &codes.itypes[f.itype as usize];
        ht.person.push(r.id);
        ht.key.push(persons.rows[r.p].key);
        ht.interval.push(o.number);
        ht.seq.push(h.seq);
        ht.timestamp.push(f.ts);
        ht.event
            .push(event_syms.get(&db.events.type_id[ev]).copied());
        ht.influence.push(itype_syms[f.itype as usize]);
        ht.action.push(action_syms.get(&f.action).copied());
        ht.kind
            .push(it.kind.and_then(|k| kind_syms.get(&k).copied()));
        ht.detail.push(texts.detail[ev]);
        ht.other.push(others.of(ev, r.id, f.itype));
        // the recording event, missing if it is not in Events [Q18]
        ht.recorded.push(
            events
                .get(db.events.obs_event[ev])
                .and_then(|k| db.events.timestamp[k])
                .map(time::to_second),
        );
        ht.event_id.push(db.events.id[ev]);
        ht.in_interval.push(h.in_interval);
        ht.starts.push(h.starts);
        ht.stops.push(h.stops);
        ht.start_type.push(start_ix(o.start_type));
        ht.stop_type.push(stop_ix(o.stop_type));
    }
    let mut et = EpisodesTable::default();
    let mother_of: Vec<Option<i64>> = {
        // 4.3's Mother_ID, which interval 1 carries, for every interval of the person
        let mut m = vec![None; observed.len()];
        let mut cur = None;
        for (k, o) in observed.iter().enumerate() {
            if o.number == 1 {
                cur = o.mother;
            }
            m[k] = cur;
        }
        m
    };
    for x in &eps {
        let o = &observed[x.interval];
        let r = &pint.rows[o.pi];
        let p = &persons.rows[r.p];
        et.person.push(r.id);
        et.key.push(p.key);
        et.sex.push(p.sex);
        et.dob.push(p.dob);
        et.mother.push(mother_of[x.interval]);
        et.interval.push(o.number);
        et.episode.push(x.episode);
        et.start.push(x.start);
        et.start_event.push(x.start_event);
        et.stop.push(x.stop);
        et.stop_event.push(x.stop_event);
        et.other.push(x.other);
        et.age_start
            .push(p.dob.map(|b| time::years_between(b, x.start)));
        et.age_stop
            .push(p.dob.map(|b| time::years_between(b, x.stop)));
        et.years.push(time::years_between(x.start, x.stop));
    }
    let mut dt = DroppedTable::default();
    for d in &dropped {
        dt.event.push(d.event);
        dt.state.push(d.state);
        dt.itype.push(d.itype);
        dt.action.push(d.action);
        dt.problem.push(strings.intern(d.problem.label()));
    }

    Ok(Analysis {
        strings,
        params,
        coalesced: ct,
        person_intervals: pt,
        observed_intervals: ot,
        histories: ht,
        episodes: et,
        rates: rt,
        event_rates: er,
        prevalence: pv,
        incidence: it,
        dropped: dt,
        relations,
        kin,
        partners,
        networks,
        population,
        household_sizes,
        mothers: mothers_t,
        infection_sources,
        marital,
    })
}

#[cfg(test)]
mod tests;
