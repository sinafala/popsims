//! The run (contract 8.1), founders mode (6.5) and the monthly step (8.2–8.7), with every draw
//! in the order and number of section 9. The v0.2 flags change them as
//! `engines/CONTRACT-v0.2.md` says; with every flag off the step is v0.0's.

use std::collections::{BTreeMap, BTreeSet, HashSet};
use std::hash::{BuildHasherDefault, Hasher};

use crate::addon::AddOn;
use crate::error::Error;
use crate::model::{Flag, Model};
use crate::params::Params;
use crate::prob;
use crate::rng::{Rng, uniform_from_raw};
use crate::seed::{Epidemic, SeedRule};
use crate::state::{
    MONTH_LIMIT, NewLife, Pregnancy, Sex, State, UnionKind, check_month, event, hiv_duration,
};
use crate::trace::{DrawRecord, Step, TraceRow};

/// Settings of a run that are not parameters.
#[derive(Clone, Debug, Default, PartialEq, Eq)]
pub struct Options {
    /// The first simulated month, `T0`. It must be the month of the start state
    /// ([`State::month`]).
    pub t0: i64,
    /// Random HIV incidence from this month on (`--random-hiv-from`); `None` for off (8.1).
    pub random_hiv_from: Option<i64>,
    /// Months whose every draw is logged (`--trace-month`, 10.4).
    pub trace_months: BTreeSet<i64>,
}

/// The arguments of founders mode, in `subMakeT0`'s order (6.5). The four birth months must be
/// within ±[`MONTH_LIMIT`]; a range may be reversed, and a count of 0 or less makes no one, as
/// in Access.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Founders {
    /// Earliest birth month of the founding men (`MLOW`).
    pub male_low: i64,
    /// Latest birth month of the founding men (`MHIGH`).
    pub male_high: i64,
    /// Earliest birth month of the founding women (`FLOW`).
    pub female_low: i64,
    /// Latest birth month of the founding women (`FHIGH`).
    pub female_high: i64,
    /// Number of men (`NM`); none if not positive.
    pub males: i64,
    /// Number of women (`NF`); none if not positive.
    pub females: i64,
}

/// The age groups of the pools (8.2, 8.3): lower bounds 120, 180, … months.
const POOL_LOW: i64 = 120;
const POOL_WIDTH: i64 = 60;
/// The pools' groups from 120 months to the oldest age in a cell list: 11 for Access's
/// marriage cells (to 720), 12 for its affair cells (to 780), 14 for v0.3's marriage cells (to
/// 900).
fn groups_for(ages: impl Iterator<Item = i64>) -> usize {
    let high = ages.max().unwrap_or(POOL_LOW).max(POOL_LOW);
    ((high - POOL_LOW) / POOL_WIDTH) as usize + 1
}

/// `pool_group(a, lo, hi)` (8.2): the `g` in `lo, lo+60, …, hi` with `g ≤ a < g + 59`, or
/// `None`. Ages ≡ 59 (mod 60) are in no group (section 15).
pub fn pool_group(a: i64, lo: i64, hi: i64) -> Option<i64> {
    pool_group_with(a, lo, hi, false)
}

/// `pool_group` with A10 (`whole`, `CONTRACT-v0.2.md` 3.8): `g ≤ a < g + 60`, so every age
/// from `lo` to `hi + 59` is in a group.
pub fn pool_group_with(a: i64, lo: i64, hi: i64, whole: bool) -> Option<i64> {
    if a < lo {
        return None;
    }
    let g = lo + (a - lo).div_euclid(POOL_WIDTH) * POOL_WIDTH;
    let width = if whole { POOL_WIDTH } else { POOL_WIDTH - 1 };
    (g <= hi && a < g + width).then_some(g)
}

/// The slot of the pool group of age `a`, among `groups` groups from 120 months.
#[inline]
fn pool_slot(a: i64, groups: usize, whole: bool) -> Option<usize> {
    let hi = POOL_LOW + POOL_WIDTH * (groups as i64 - 1);
    pool_group_with(a, POOL_LOW, hi, whole).map(|g| ((g - POOL_LOW) / POOL_WIDTH) as usize)
}

/// The model's flags as the step reads them, with the ramps' knots (`CONTRACT-v0.2.md`).
#[derive(Clone, Copy, Debug, Default)]
struct Rules {
    deaths_first: bool,
    no_repeat_partners: bool,
    no_kin_unions: bool,
    wives_are_marriages: bool,
    paternity_by_acts: bool,
    whole_age_groups: bool,
    sx: prob::SxRules,
    /// B2's knots, if on.
    fecund_ramp: Option<(i64, i64)>,
    /// B3's knots, if on.
    debut_ramp: Option<(i64, i64)>,
    /// The number of marriage and affair pool groups (from the cell lists).
    marriage_groups: usize,
    affair_groups: usize,
    /// v0.3's affairs module (`tblAffairs.csv`), if any of N2–N4 is on.
    affairs: Option<crate::params::Affairs>,
    affair_marital_status: bool,
    affair_age_curve: bool,
    affair_age_ridge: bool,
    affair_activity_by_sex: bool,
}

impl Rules {
    /// The rules of `model`, with the knots of `params.demography`, which
    /// [`Params::for_model`] has checked is there if a flag needs it.
    fn new(model: &Model, params: &Params) -> Rules {
        let d = params.demography;
        Rules {
            deaths_first: model.has(Flag::DeathsFirst),
            no_repeat_partners: model.has(Flag::NoRepeatPartners),
            no_kin_unions: model.has(Flag::NoKinUnions),
            wives_are_marriages: model.has(Flag::WivesAreMarriages),
            paternity_by_acts: model.has(Flag::PaternityByActs),
            whole_age_groups: model.has(Flag::WholeAgeGroups),
            sx: prob::SxRules {
                hiv_by_partner: model.has(Flag::SeparationHivByPartner),
                marriage_floor_removed: model.has(Flag::MarriageFloorRemoved),
                affair_floor_removed: model.has(Flag::AffairFloorRemoved),
                affair_types: params
                    .affairs
                    .filter(|_| model.has(Flag::AffairTypes))
                    .map(|a| (a.casual_share, a.casual_end, a.regular_end)),
            },
            fecund_ramp: d
                .filter(|_| model.has(Flag::AdolescentFecundability))
                .map(|d| (d.fecund_start, d.fecund_full)),
            debut_ramp: d
                .filter(|_| model.has(Flag::SexualDebut))
                .map(|d| (d.debut_start, d.debut_full)),
            marriage_groups: groups_for(
                params
                    .nx_cells
                    .iter()
                    .flat_map(|c| [c.male_age, c.female_age]),
            ),
            affair_groups: groups_for(
                params
                    .ax_cells
                    .iter()
                    .flat_map(|c| [c.male_age, c.female_age]),
            ),
            affairs: params.affairs,
            affair_marital_status: model.has(Flag::AffairMaritalStatus),
            affair_age_curve: model.has(Flag::AffairAgeCurve),
            affair_age_ridge: model.has(Flag::AffairAgeRidge),
            affair_activity_by_sex: model.has(Flag::AffairActivityBySex),
        }
    }
}

/// A hasher for the keys of [`PairSet`]: one multiply and a fold, enough for keys made of two
/// row positions.
#[derive(Default)]
struct PairHasher(u64);

impl Hasher for PairHasher {
    fn write(&mut self, bytes: &[u8]) {
        for &b in bytes {
            self.write_u64(self.0 ^ u64::from(b));
        }
    }

    fn write_u64(&mut self, x: u64) {
        let x = (x ^ (x >> 29)).wrapping_mul(0x9E37_79B9_7F4A_7C15);
        self.0 = x ^ (x >> 32);
    }

    fn finish(&self) -> u64 {
        self.0
    }
}

/// The couples (man, woman) with an open union (A2, `CONTRACT-v0.2.md` 3.2).
type PairSet = HashSet<u64, BuildHasherDefault<PairHasher>>;

/// The key of the couple at row positions `m` and `f`.
#[inline]
fn pair_key(m: usize, f: usize) -> u64 {
    ((m as u64) << 32) ^ f as u64
}

/// The slot of the pool whose lower bound is a cell's age, if there is such a pool.
#[inline]
fn cell_slot(age: i64, groups: usize) -> Option<usize> {
    let k = (age - POOL_LOW).div_euclid(POOL_WIDTH);
    let exact = age >= POOL_LOW && (age - POOL_LOW) % POOL_WIDTH == 0;
    (exact && (k as usize) < groups).then_some(k as usize)
}

/// A shuffle key (53 bits, from [`Draws::key`]) and the row position it was drawn for.
type Keyed = (u64, usize);

/// Buffers for [`KeySorter::sort_prefix`].
#[derive(Debug, Default)]
struct KeySorter {
    scattered: Vec<Keyed>,
    bounds: Vec<u32>,
}

impl KeySorter {
    /// Puts the `k` smallest elements of `v` first, in ascending (key, position) order, and
    /// leaves the rest in no particular order.
    ///
    /// A shuffled list is only read up to the number of pairs tested, so this gives the same
    /// pairs as sorting the whole list (3.4). Positions increase with IDs, so ties between keys
    /// are broken by ID. The keys are uniform, so one counting pass on their top bits leaves
    /// almost every element in a bucket of its own, and only the buckets up to position `k`
    /// are then sorted.
    fn sort_prefix(&mut self, v: &mut [Keyed], k: usize) {
        let n = v.len();
        if k == 0 {
            return;
        }
        if n <= 32 {
            if k < n {
                v.select_nth_unstable(k - 1);
            }
            v[..k].sort_unstable();
            return;
        }
        let bits = n.next_power_of_two().trailing_zeros();
        let shift = 53 - bits;
        let bucket = |key: u64| {
            debug_assert!(key < 1 << 53);
            (key >> shift) as usize
        };
        // bounds[b + 1] counts bucket b, then (prefix sums) bounds[b] is where bucket b starts.
        self.bounds.clear();
        self.bounds.resize((1 << bits) + 1, 0);
        for &(key, _) in v.iter() {
            self.bounds[bucket(key) + 1] += 1;
        }
        for b in 1..self.bounds.len() {
            self.bounds[b] += self.bounds[b - 1];
        }
        self.scattered.clear();
        self.scattered.resize(n, (0, 0));
        for &x in v.iter() {
            let b = bucket(x.0);
            self.scattered[self.bounds[b] as usize] = x;
            self.bounds[b] += 1; // now the end of the part of bucket b filled so far
        }
        v.copy_from_slice(&self.scattered);
        let mut start = 0;
        for &end in &self.bounds[..1 << bits] {
            let end = end as usize;
            if end - start > 1 {
                v[start..end].sort_unstable();
            }
            if end >= k {
                break;
            }
            start = end;
        }
    }
}

/// The draw stream: the generator, and the log of the traced month, if any.
#[derive(Clone, Debug)]
struct Draws {
    rng: Rng,
    log: Option<(i64, Vec<DrawRecord>)>,
}

impl Draws {
    #[inline(always)]
    fn raw(&mut self, step: Step, ids: impl FnOnce() -> (i64, Option<i64>)) -> u64 {
        let raw = self.rng.next_u64();
        if let Some((_, log)) = &mut self.log {
            let (id1, id2) = ids();
            log.push(DrawRecord {
                step,
                id1,
                id2,
                raw,
            });
        }
        raw
    }

    /// `uniform()`. `ids` gives the draw log's `id1` and `id2`; it is called only when the
    /// month is logged, so an unlogged draw never reads a row for them.
    #[inline(always)]
    fn uniform(&mut self, step: Step, ids: impl FnOnce() -> (i64, Option<i64>)) -> f64 {
        uniform_from_raw(self.raw(step, ids))
    }

    /// A shuffle key: ordered as `uniform()` is (see [`crate::rng::shuffle`]).
    #[inline(always)]
    fn key(&mut self, step: Step, ids: impl FnOnce() -> (i64, Option<i64>)) -> u64 {
        self.raw(step, ids) >> 11
    }

    fn count(&self) -> u64 {
        self.rng.draws()
    }
}

/// A row of `CMP`, the month's coupling pairs (8.5.1).
#[derive(Clone, Copy, Debug)]
struct Coupling {
    union_id: i64,
    acts: i64,
    male: usize,
    female: usize,
    female_age: i64,
}

/// One woman's conception tests (8.5.3, 8.5.4): her candidate rows are tested with these
/// inputs, and a conception is recorded for `union_id`, or, with A6, for a union drawn from
/// her rows `rows` of `Scratch::fathers`.
#[derive(Clone, Copy, Debug)]
struct ConceptionTest {
    /// `conception1.*` or `conceptionN.*`.
    steps: (Step, Step),
    /// With A6, the woman's (union ID, acts) rows in `Scratch::fathers`: start and end.
    rows: Option<(usize, usize)>,
    /// The draw log's `id1`: the union's ID (one union) or the woman's (several).
    id1: i64,
    female: usize,
    union_id: i64,
    acts: i64,
    female_age: i64,
}

/// Buffers reused from month to month. Nothing here outlives a step (8.1).
#[derive(Debug, Default)]
struct Scratch {
    /// Unions current at the start of the month, ascending (unchanged until 8.6).
    current: Vec<usize>,
    /// Per life: current unions (men), in a current marriage (women), taken this step.
    wives: Vec<u32>,
    in_marriage: Vec<bool>,
    /// Per life: in a marriage at the start of the month, either sex (for N2).
    married: Vec<bool>,
    taken: Vec<bool>,
    /// Per life: rows of `CMP`.
    couplings_of: Vec<u32>,
    marriage_men: [Vec<Vec<usize>>; 3],
    marriage_women: Vec<Vec<usize>>,
    affair_men: Vec<Vec<usize>>,
    affair_women: Vec<Vec<usize>>,
    cells: Vec<Keyed>,
    men: Vec<Keyed>,
    women: Vec<Keyed>,
    sorter: KeySorter,
    chosen: Vec<usize>,
    cmp: Vec<Coupling>,
    multi: Vec<(usize, usize)>,
    multi_women: Vec<ConceptionTest>,
    /// A6: each several-union woman's CMP rows, (union ID, acts), and their acts alone.
    fathers: Vec<(i64, i64)>,
    acts: Vec<i64>,
    /// A2: the couples with an open union, from the start of the marriage step.
    open_pairs: PairSet,
    sources: Vec<(usize, usize)>,
    candidates: Vec<Option<usize>>,
    infected_men: Vec<(usize, usize)>,
    infected_women: Vec<(usize, usize)>,
    susceptible: Vec<bool>,
}

/// The population at the start of a month ([`Simulation::snapshot`]).
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub struct Snapshot {
    /// The month.
    pub month: i64,
    /// Living residents (everyone living without the households add-on).
    pub residents: u64,
    /// Living people away.
    pub away: u64,
    /// Households with members (0 without the add-on).
    pub households: u64,
    /// Resident women aged 15–49.
    pub women_15_49: u64,
    /// Of them, in a current marriage.
    pub married_women_15_49: u64,
    /// Resident men in a current marriage.
    pub married_men: u64,
    /// Resident men in two or more current marriages.
    pub polygynous_men: u64,
    /// Residents aged 15–49 in a current affair.
    pub in_affair_15_49: u64,
    /// Residents aged 15–49.
    pub adults_15_49: u64,
    /// Residents aged 15–49 infected with HIV.
    pub hiv_15_49: u64,
    /// Residents infected with HIV.
    pub hiv_all: u64,
    /// Current marriages.
    pub current_marriages: u64,
    /// Current affairs.
    pub current_affairs: u64,
}

/// A simulation: the model, parameters, state, the one generator, and the trace so far.
#[derive(Debug)]
pub struct Simulation {
    model: Model,
    /// The parameters as the model reads them ([`Params::for_model`]).
    params: Params,
    rules: Rules,
    state: State,
    draws: Draws,
    options: Options,
    t: i64,
    trace: Vec<TraceRow>,
    draw_logs: BTreeMap<i64, Vec<DrawRecord>>,
    /// Pregnancies and lives present before the run and dated `≥ T0` (founders mode only), for
    /// the `lngDOE = t` and `lngDOB = t` scans of 8.5.7 and 8.5.8.
    early_pregnancies: Vec<usize>,
    early_lives: Vec<usize>,
    scratch: Scratch,
    /// The month in which a step failed, if one did. The state is then incomplete, and no
    /// further step is taken.
    failed: Option<i64>,
    /// The run's seed (the households add-on seeds its own stream from it).
    seed: u64,
    /// The households and migration add-on (H1–H3), from the first month on.
    addon: Option<AddOn>,
}

impl Simulation {
    /// A simulation of `model` that starts from `state`, with the generator seeded from `seed`.
    ///
    /// Fails if `options.t0` is not the state's month ([`State::month`]: the `t0` it was
    /// loaded or validated for), or if a parameter is out of range ([`Params::validate`]).
    pub fn new(
        model: Model,
        params: Params,
        state: State,
        seed: u64,
        options: Options,
    ) -> Result<Simulation, Error> {
        if options.t0 != state.month() {
            return Err(Error::Usage(format!(
                "options.t0 is {}, but the state is the state at the start of month {}",
                options.t0,
                state.month()
            )));
        }
        params.validate()?;
        let params = params.for_model(&model)?;
        params.validate()?;
        let rules = Rules::new(&model, &params);
        let t = options.t0;
        let mut sim = Simulation {
            model,
            params,
            rules,
            state,
            draws: Draws {
                rng: Rng::new(seed),
                log: None,
            },
            options,
            t,
            trace: Vec::new(),
            draw_logs: BTreeMap::new(),
            early_pregnancies: Vec::new(),
            early_lives: Vec::new(),
            scratch: Scratch::default(),
            failed: None,
            seed,
            addon: None,
        };
        sim.note_early_rows();
        sim.start_addon();
        Ok(sim)
    }

    /// The households add-on (H1), formed from the state as it stands; its draws come from its
    /// own fresh stream, so forming it here or at the first month gives the same households.
    fn start_addon(&mut self) {
        if self.model.has(Flag::Households) {
            self.addon = Some(AddOn::new(
                &self.state,
                self.seed,
                self.model.has(Flag::EventTimes),
                self.model.has(Flag::DeathsFirst),
                self.t,
            ));
        }
    }

    /// A simulation that starts from empty tables at the start of `options.t0` and makes the
    /// founders first (6.5); their draws are the first of the stream.
    ///
    /// Fails if a parameter is out of range, or if `options.t0` or a founders' birth month is
    /// beyond ±[`MONTH_LIMIT`].
    pub fn with_founders(
        model: Model,
        params: Params,
        founders: Founders,
        seed: u64,
        options: Options,
    ) -> Result<Simulation, Error> {
        for (what, t) in [
            ("founders: MLOW", founders.male_low),
            ("founders: MHIGH", founders.male_high),
            ("founders: FLOW", founders.female_low),
            ("founders: FHIGH", founders.female_high),
        ] {
            check_month(what, t)?;
        }
        let state = State::empty(options.t0)?;
        let mut sim = Simulation::new(model, params, state, seed, options)?;
        if sim.options.trace_months.contains(&sim.t) {
            sim.draws.log = Some((sim.t, Vec::new()));
        }
        sim.make_founders(founders)?;
        sim.note_early_rows();
        sim.start_addon();
        Ok(sim)
    }

    /// Simulates `months` months; stops at the first month that fails (see [`Self::step`]).
    pub fn run(&mut self, months: u64) -> Result<(), Error> {
        for _ in 0..months {
            self.step()?;
        }
        Ok(())
    }

    /// Simulates the next month (8.1) and returns its trace row.
    ///
    /// Fails if the month would pass [`MONTH_LIMIT`], or if a table runs out of IDs during the
    /// month. After a failure the state is incomplete, and every later call fails.
    pub fn step(&mut self) -> Result<TraceRow, Error> {
        let t = self.t;
        if let Some(m) = self.failed {
            return Err(Error::Usage(format!(
                "the simulation failed in month {m} and cannot continue"
            )));
        }
        if t >= MONTH_LIMIT {
            return Err(Error::Limit(format!(
                "month {t} cannot be simulated: the state's month would pass {MONTH_LIMIT} (2^40)"
            )));
        }
        if self.options.trace_months.contains(&t)
            && self.draws.log.as_ref().map(|(m, _)| *m) != Some(t)
        {
            self.draws.log = Some((t, Vec::new()));
        }
        let row = match self.month(t) {
            Ok(row) => row,
            Err(e) => {
                self.failed = Some(t);
                return Err(match e {
                    Error::Limit(m) => Error::Limit(format!("month {t}: {m}")),
                    e => e,
                });
            }
        };
        if let Some((m, log)) = self.draws.log.take() {
            self.draw_logs.insert(m, log);
        }
        self.trace.push(row);
        self.t += 1;
        self.state.month = self.t;
        Ok(row)
    }

    /// The next month to simulate.
    pub fn next_month(&self) -> i64 {
        self.t
    }

    /// The model.
    pub fn model(&self) -> &Model {
        &self.model
    }

    /// The parameters, as the model reads them ([`Params::for_model`]).
    pub fn params(&self) -> &Params {
        &self.params
    }

    /// The state.
    pub fn state(&self) -> &State {
        &self.state
    }

    /// The generator (its draw count and state words).
    pub fn rng(&self) -> &Rng {
        &self.draws.rng
    }

    /// The households and migration add-on's state, if the model has it (H1).
    pub fn addon(&self) -> Option<&AddOn> {
        self.addon.as_ref()
    }

    /// One trace row per simulated month (10.3).
    pub fn trace(&self) -> &[TraceRow] {
        &self.trace
    }

    /// Every draw of month `t`, if `t` was traced and has been simulated (10.4).
    pub fn draw_log(&self, t: i64) -> Option<&[DrawRecord]> {
        self.draw_logs.get(&t).map(Vec::as_slice)
    }

    /// The state, consuming the simulation.
    pub fn into_state(self) -> State {
        self.state
    }

    /// HIV at the start of the record (the teaching app's seed prevalence, as the Python
    /// engine's `seed_infections`). Of the living aged 180 to 599 months at the current month
    /// `t`, resident if the households add-on is on and not yet infected, about the share
    /// `share` is infected, each by chance; `rule` gives each person's chance and month of
    /// infection. That month is before `t`, so the infection is prevalent at `t`, and not before
    /// age 15 (but for people in their first month of age 15). With `SeedRule::Epidemic` a chance
    /// stops at 1, which shares under 0.4 do not reach. Two draws a person, from a third stream
    /// (`seed XOR "SEEDHIV0"`), so the model's and the add-on's streams are unchanged. Returns the
    /// number infected.
    pub fn seed_hiv(&mut self, share: f64, seed: u64, rule: SeedRule) -> u64 {
        let t = self.t;
        let epidemic = Epidemic::new(&self.params);
        // the people, each with the months since their 15th birthday and a relative chance
        let mut people = Vec::new();
        for &p in &self.state.ix.living {
            let life = &self.state.tables.lives[p];
            let age = t - life.dob;
            let resident = self.addon.as_ref().is_none_or(|a| !a.away(p));
            if (180..600).contains(&age) && resident && life.doi.is_none() {
                let since_15 = (age - 180) as usize;
                let chance = match rule {
                    SeedRule::Epidemic => epidemic.prevalence(life.sex, since_15),
                    SeedRule::Even => 1.0,
                };
                people.push((p, life.sex, since_15, chance));
            }
        }
        let mean = people.iter().map(|x| x.3).sum::<f64>() / people.len().max(1) as f64;
        let mut rng = Rng::new(seed ^ 0x5345_4544_4849_5630);
        let mut infected = 0;
        for (p, sex, since_15, chance) in people {
            let (u, back) = (rng.uniform(), rng.uniform());
            if u < share * (chance / mean) {
                let months = match rule {
                    SeedRule::Epidemic => epidemic.months(sex, since_15, back),
                    SeedRule::Even => (1 + (back * 120.0).floor() as i64)
                        .min(since_15 as i64)
                        .max(1),
                };
                self.state.infect(p, t - months, None);
                infected += 1;
            }
        }
        infected
    }

    /// The population now (the start of the next month): residents (everyone living without the
    /// households add-on), away, households with members, and the counts the SPEHS tab plots
    /// (`python/spehs/spehs/population.py`'s `snapshot`).
    pub fn snapshot(&self) -> Snapshot {
        let t = self.t;
        let tables = &self.state.tables;
        let n = tables.lives.len();
        let (mut marriages, mut affairs) = (vec![0u32; n], vec![0u32; n]);
        let (mut current_marriages, mut current_affairs) = (0, 0);
        for &u in &self.state.ix.open {
            let (m, f) = (self.state.ix.union_male[u], self.state.ix.union_female[u]);
            let count = match tables.unions[u].kind {
                UnionKind::Marriage => {
                    current_marriages += 1;
                    &mut marriages
                }
                UnionKind::Affair => {
                    current_affairs += 1;
                    &mut affairs
                }
            };
            count[m] += 1;
            count[f] += 1;
        }
        let mut s = Snapshot {
            month: t,
            current_marriages,
            current_affairs,
            ..Snapshot::default()
        };
        for &p in &self.state.ix.living {
            let life = &tables.lives[p];
            if self.addon.as_ref().is_some_and(|a| a.away(p)) {
                s.away += 1;
                continue;
            }
            s.residents += 1;
            let age = t - life.dob;
            let adult = (180..600).contains(&age);
            let hiv = life.doi.is_some_and(|d| d < t);
            s.hiv_all += hiv as u64;
            if adult {
                s.adults_15_49 += 1;
                s.hiv_15_49 += hiv as u64;
                s.in_affair_15_49 += (affairs[p] > 0) as u64;
                if life.sex == Sex::Female {
                    s.women_15_49 += 1;
                    s.married_women_15_49 += (marriages[p] > 0) as u64;
                }
            }
            if life.sex == Sex::Male {
                s.married_men += (marriages[p] > 0) as u64;
                s.polygynous_men += (marriages[p] > 1) as u64;
            }
        }
        if let Some(a) = &self.addon {
            s.households = a.households.iter().filter(|h| h.size > 0).count() as u64;
        }
        s
    }

    fn note_early_rows(&mut self) {
        let t0 = self.t;
        let tables = &self.state.tables;
        self.early_pregnancies = (0..tables.pregnancies.len())
            .filter(|&i| tables.pregnancies[i].doe.is_some_and(|d| d >= t0))
            .collect();
        self.early_lives = (0..tables.lives.len())
            .filter(|&i| tables.lives[i].dob >= t0)
            .collect();
    }

    // ---------------------------------------------------------------- 6.5 founders

    fn make_founders(&mut self, f: Founders) -> Result<(), Error> {
        let groups = [
            (Sex::Male, f.male_low, f.male_high, f.males),
            (Sex::Female, f.female_low, f.female_high, f.females),
        ];
        for (sex, low, high, n) in groups {
            for _ in 0..n.max(0) {
                let id = self.state.next.life;
                let dob = prob::founder_dob(
                    low,
                    high,
                    self.draws.uniform(Step::FounderDob, || (id, None)),
                );
                let pregnancy = self.state.append_pregnancy(Pregnancy {
                    id: 0,
                    union: Some(0),
                    female: Some(0),
                    end_event: Some(0),
                    doc: Some(0),
                    doe: Some(dob),
                    end_type: Some(1),
                    original: true,
                })?;
                let sex_drive =
                    prob::sex_drive(self.draws.uniform(Step::FounderSexDrive, || (id, None)));
                let life = self.state.append_life(NewLife {
                    sex,
                    pregnancy,
                    dob,
                    doi: None,
                    sex_drive,
                    original: true,
                })?;
                if sex == Sex::Female {
                    self.state
                        .append_event(None, life, event::START, dob, true)?;
                }
            }
        }
        Ok(())
    }

    // ---------------------------------------------------------------- 8.1 one month

    fn month(&mut self, t: i64) -> Result<TraceRow, Error> {
        let rate = match self.options.random_hiv_from {
            Some(from) if t >= from => self.params.random_incidence,
            _ => 0.0,
        };
        let mut row = TraceRow {
            t,
            ..TraceRow::default()
        };
        let sc = &mut self.scratch;
        let tables = &self.state.tables;
        sc.current.clear();
        sc.current.extend(
            self.state
                .ix
                .open
                .iter()
                .copied()
                .filter(|&u| tables.unions[u].dou < t),
        );

        // The households add-on (CONTRACT-households.md): formed at the first month; migration
        // runs first, before every other step.
        if self.model.has(Flag::Households) && self.addon.is_none() {
            self.addon = Some(AddOn::new(
                &self.state,
                self.seed,
                self.model.has(Flag::EventTimes),
                self.model.has(Flag::DeathsFirst),
                t,
            ));
        }
        if self.model.has(Flag::Migration)
            && let (Some(a), Some(mig)) = (self.addon.as_mut(), self.params.migration.as_ref())
        {
            a.migrate(&mut self.state, mig, t)?;
        }
        let first_union = self.state.tables.unions.len();

        // v0.0's order, or deaths first (A1, CONTRACT-v0.2.md 3.1). Each step's draws are
        // counted wherever it runs.
        let deaths_first = self.rules.deaths_first;
        if deaths_first {
            let d = self.draws.count();
            row.deaths = self.kill(t);
            row.draws_death = self.draws.count() - d;
        }
        let d0 = self.draws.count();
        row.marriages = self.marry(t)?;
        let after_marriages = self.state.tables.unions.len();
        if let Some(a) = self.addon.as_mut() {
            for u in first_union..after_marriages {
                if self.state.tables.unions[u].kind == UnionKind::Marriage {
                    a.wedding(&self.state, u, t);
                }
            }
        }
        let d1 = self.draws.count();
        row.affairs = self.form_affairs(t)?;
        if let Some(a) = self.addon.as_mut() {
            for u in after_marriages..self.state.tables.unions.len() {
                a.affair(&self.state, u, t);
            }
        }
        let d2 = self.draws.count();
        row.separations = self.separate(t);
        let d3 = self.draws.count();
        if !deaths_first {
            row.deaths = self.kill(t);
            row.draws_death = self.draws.count() - d3;
        }
        let d4 = self.draws.count();
        let (first_event, first_pregnancy, first_life) = (
            self.state.tables.events.len(),
            self.state.tables.pregnancies.len(),
            self.state.tables.lives.len(),
        );
        let (conceptions, miscarriages, births) = self.fertility(t)?;
        if let Some(a) = self.addon.as_mut() {
            let tables = &self.state.tables;
            for (e, row) in tables.events.iter().enumerate().skip(first_event) {
                if row.code == event::CONCEPTION_BIRTH || row.code == event::CONCEPTION_MISCARRIAGE
                {
                    a.conception(&self.state, e, t);
                }
            }
            for (i, row) in tables.pregnancies.iter().enumerate().skip(first_pregnancy) {
                if row.end_type == Some(0) {
                    a.miscarriage(&self.state, i, t);
                }
            }
            for c in first_life..tables.lives.len() {
                a.birth(&self.state, c, t);
            }
        }
        let d5 = self.draws.count();
        let first_hiv = self.state.tables.hiv.len();
        let (hiv_rows, hiv_random) = self.spread_hiv(t, rate)?;
        if let Some(a) = self.addon.as_mut() {
            for i in first_hiv..self.state.tables.hiv.len() {
                a.transmission(&self.state, i, t);
            }
            for &p in &self.scratch.chosen {
                a.random_infection(&self.state, p, t);
            }
            a.end_month(t);
        }
        let d6 = self.draws.count();

        row.draws_marriage = d1 - d0;
        row.draws_affairs = d2 - d1;
        row.draws_separation = d3 - d2;
        row.draws_fertility = d5 - d4;
        row.draws_hiv = d6 - d5;
        row.conceptions = conceptions;
        row.miscarriages = miscarriages;
        row.births = births;
        row.hiv_rows = hiv_rows;
        row.hiv_random = hiv_random;
        row.alive = self.state.ix.living.len() as u64;
        Ok(row)
    }

    // ---------------------------------------------------------------- 8.2 marriage

    fn marry(&mut self, t: i64) -> Result<u64, Error> {
        let Simulation {
            params,
            state,
            draws,
            scratch: sc,
            rules,
            addon,
            ..
        } = self;
        let n = state.tables.lives.len();

        // wives(m, t) and in_marriage(f, t), from the unions current at the start of the month
        // (`S`). With A4, wives are marriages only.
        sc.wives.clear();
        sc.wives.resize(n, 0);
        sc.in_marriage.clear();
        sc.in_marriage.resize(n, false);
        sc.married.clear();
        sc.married.resize(n, false);
        for &u in &sc.current {
            let marriage = state.tables.unions[u].kind == UnionKind::Marriage;
            if marriage || !rules.wives_are_marriages {
                sc.wives[state.ix.union_male[u]] += 1;
            }
            if marriage {
                sc.in_marriage[state.ix.union_female[u]] = true;
                sc.married[state.ix.union_female[u]] = true;
                sc.married[state.ix.union_male[u]] = true;
            }
        }

        // A2: the couples with an open union now.
        sc.open_pairs.clear();
        if rules.no_repeat_partners {
            for &u in &state.ix.open {
                sc.open_pairs
                    .insert(pair_key(state.ix.union_male[u], state.ix.union_female[u]));
            }
        }

        // Pools (qrySimSelectEligibleMen, …Women). alive(p, t) here is dob < t, dod Null: no
        // one has died yet this month, or, with A1, the dead have left `living`.
        let groups = rules.marriage_groups;
        for pools in sc.marriage_men.iter_mut() {
            pools.resize_with(groups, Vec::new);
            pools.iter_mut().for_each(Vec::clear);
        }
        sc.marriage_women.resize_with(groups, Vec::new);
        sc.marriage_women.iter_mut().for_each(Vec::clear);
        for &p in &state.ix.living {
            let life = &state.tables.lives[p];
            let age = t - life.dob;
            // H2: people away are in no pool (CONTRACT-households.md 5.3)
            if life.dob >= t || age < POOL_LOW || addon.as_ref().is_some_and(|a| a.away(p)) {
                continue;
            }
            let Some(g) = pool_slot(age, groups, rules.whole_age_groups) else {
                continue;
            };
            match life.sex {
                Sex::Male => {
                    let w = sc.wives[p].min(2) as usize;
                    sc.marriage_men[w][g].push(p);
                }
                Sex::Female => {
                    if !sc.in_marriage[p] {
                        sc.marriage_women[g].push(p);
                    }
                }
            }
        }

        // Cells and pairs.
        sc.taken.clear();
        sc.taken.resize(n, false);
        sc.cells.clear();
        for (i, cell) in params.nx_cells.iter().enumerate() {
            sc.cells
                .push((draws.key(Step::MarriageCellKey, || (cell.id, None)), i));
        }
        let all = sc.cells.len();
        sc.sorter.sort_prefix(&mut sc.cells, all);
        let mut formed = 0;
        for k in 0..sc.cells.len() {
            let cell = params.nx_cells[sc.cells[k].1];
            sc.men.clear();
            if let Some(g) = cell_slot(cell.male_age, groups) {
                for &m in &sc.marriage_men[cell.wives][g] {
                    if !sc.taken[m] {
                        sc.men.push((
                            draws.key(Step::MarriageManKey, || {
                                (state.tables.lives[m].id, Some(cell.id))
                            }),
                            m,
                        ));
                    }
                }
            }
            sc.women.clear();
            if let Some(g) = cell_slot(cell.female_age, groups) {
                for &f in &sc.marriage_women[g] {
                    if !sc.taken[f] {
                        sc.women.push((
                            draws.key(Step::MarriageWomanKey, || {
                                (state.tables.lives[f].id, Some(cell.id))
                            }),
                            f,
                        ));
                    }
                }
            }
            let pairs = sc.men.len().min(sc.women.len());
            sc.sorter.sort_prefix(&mut sc.men, pairs);
            sc.sorter.sort_prefix(&mut sc.women, pairs);
            for i in 0..pairs {
                let (m, f) = (sc.men[i].1, sc.women[i].1);
                let (man, woman) = (&state.tables.lives[m], &state.tables.lives[f]);
                let p = prob::nx_prob(
                    params,
                    cell.wives,
                    cell.female_age,
                    cell.male_age,
                    hiv_duration(woman, t),
                    hiv_duration(man, t),
                );
                let u = draws.uniform(Step::MarriageTest, || (man.id, Some(woman.id)));
                if u < p && !(rules.no_kin_unions && state.kin(m, f)) {
                    state.append_union(UnionKind::Marriage, m, f, t)?;
                    if rules.no_repeat_partners && !sc.open_pairs.insert(pair_key(m, f)) {
                        // A2: the couple's open affairs end as they marry.
                        state.end_affairs_between(m, f, t);
                    }
                    sc.taken[m] = true;
                    sc.taken[f] = true;
                    formed += 1;
                }
            }
        }
        Ok(formed)
    }

    // ---------------------------------------------------------------- 8.3 affairs

    fn form_affairs(&mut self, t: i64) -> Result<u64, Error> {
        let Simulation {
            params,
            state,
            draws,
            scratch: sc,
            rules,
            addon,
            ..
        } = self;
        let n = state.tables.lives.len();

        // Eligibility: one draw per living person aged 120 months or more, men first. With N5,
        // by sex (index 0 women, 1 men).
        let eligibility: [[f64; 5]; 2] = std::array::from_fn(|s| {
            std::array::from_fn(|i| match rules.affairs {
                Some(a) if rules.affair_activity_by_sex => {
                    a.eligibility(params.eligible_sd_max, i as i64 + 1, s == 1)
                }
                _ => prob::affair_eligibility(params, i as i64 + 1),
            })
        });
        let groups = rules.affair_groups;
        sc.affair_men.resize_with(groups, Vec::new);
        sc.affair_men.iter_mut().for_each(Vec::clear);
        sc.affair_women.resize_with(groups, Vec::new);
        sc.affair_women.iter_mut().for_each(Vec::clear);
        for sex in [Sex::Male, Sex::Female] {
            for &p in &state.ix.living {
                let life = &state.tables.lives[p];
                let age = t - life.dob;
                if life.sex != sex
                    || life.dob >= t
                    || age < POOL_LOW
                    || addon.as_ref().is_some_and(|a| a.away(p))
                {
                    continue;
                }
                let u = draws.uniform(Step::AffairEligible, || (life.id, None));
                let threshold = match life.sex_drive {
                    sd @ 1..=5 => eligibility[usize::from(sex == Sex::Male)][sd as usize - 1],
                    sd => prob::affair_eligibility(params, sd),
                };
                // B3: times the share who have begun sex (prob::affair_threshold).
                let threshold = match rules.debut_ramp {
                    Some((lo, hi)) => threshold * prob::ramp(age, lo, hi),
                    None => threshold,
                };
                // N2, N3 (v0.3): times the marital multiplier and the age curve.
                let threshold = match rules.affairs {
                    Some(a) => {
                        let male = sex == Sex::Male;
                        let marital = if rules.affair_marital_status && sc.married[p] {
                            if male { a.married_men } else { a.married_women }
                        } else {
                            1.0
                        };
                        let curve = if rules.affair_age_curve {
                            a.age_curve(age, male)
                        } else {
                            1.0
                        };
                        (threshold * marital) * curve
                    }
                    None => threshold,
                };
                if u < threshold
                    && let Some(g) = pool_slot(age, groups, rules.whole_age_groups)
                {
                    match sex {
                        Sex::Male => sc.affair_men[g].push(p),
                        Sex::Female => sc.affair_women[g].push(p),
                    }
                }
            }
        }

        // Cells and pairs.
        sc.taken.clear();
        sc.taken.resize(n, false);
        sc.cells.clear();
        for (i, cell) in params.ax_cells.iter().enumerate() {
            sc.cells
                .push((draws.key(Step::AffairCellKey, || (cell.id, None)), i));
        }
        let all = sc.cells.len();
        sc.sorter.sort_prefix(&mut sc.cells, all);
        let mut formed = 0;
        for k in 0..sc.cells.len() {
            let cell = params.ax_cells[sc.cells[k].1];
            sc.men.clear();
            if let Some(g) = cell_slot(cell.male_age, groups) {
                for &m in &sc.affair_men[g] {
                    if !sc.taken[m] {
                        sc.men.push((
                            draws.key(Step::AffairManKey, || {
                                (state.tables.lives[m].id, Some(cell.id))
                            }),
                            m,
                        ));
                    }
                }
            }
            sc.women.clear();
            if let Some(g) = cell_slot(cell.female_age, groups) {
                for &f in &sc.affair_women[g] {
                    if !sc.taken[f] {
                        sc.women.push((
                            draws.key(Step::AffairWomanKey, || {
                                (state.tables.lives[f].id, Some(cell.id))
                            }),
                            f,
                        ));
                    }
                }
            }
            let pairs = sc.men.len().min(sc.women.len());
            sc.sorter.sort_prefix(&mut sc.men, pairs);
            sc.sorter.sort_prefix(&mut sc.women, pairs);
            for i in 0..pairs {
                let (m, f) = (sc.men[i].1, sc.women[i].1);
                let (man, woman) = (&state.tables.lives[m], &state.tables.lives[f]);
                // N4 (v0.3): the partners' own ages in place of the cell's.
                let (fage, mage) = if rules.affair_age_ridge {
                    (t - woman.dob, t - man.dob)
                } else {
                    (cell.female_age, cell.male_age)
                };
                let p = prob::affair_prob(
                    params,
                    fage,
                    mage,
                    hiv_duration(woman, t),
                    hiv_duration(man, t),
                    woman.sex_drive,
                    man.sex_drive,
                );
                let u = draws.uniform(Step::AffairTest, || (man.id, Some(woman.id)));
                let key = pair_key(m, f);
                if u < p
                    && !(rules.no_repeat_partners && sc.open_pairs.contains(&key))
                    && !(rules.no_kin_unions && state.kin(m, f))
                {
                    state.append_union(UnionKind::Affair, m, f, t)?;
                    if rules.no_repeat_partners {
                        sc.open_pairs.insert(key);
                    }
                    sc.taken[m] = true;
                    sc.taken[f] = true;
                    formed += 1;
                }
            }
        }
        Ok(formed)
    }

    // ---------------------------------------------------------------- 8.4 separation, death

    /// Tests the unions of `S` still open when the step begins (`CONTRACT-v0.2.md` 4.1): in
    /// v0.0 every current union; with A1 not those a death ended, with A2 not affairs ended by
    /// a marriage this month.
    fn separate(&mut self, t: i64) -> u64 {
        let Simulation {
            params,
            state,
            draws,
            scratch: sc,
            rules,
            addon,
            ..
        } = self;
        sc.chosen.clear();
        for &u in &sc.current {
            let union = &state.tables.unions[u];
            if union.dos.is_some() {
                continue;
            }
            let woman = &state.tables.lives[state.ix.union_female[u]];
            let man = &state.tables.lives[state.ix.union_male[u]];
            let p = prob::sx_prob_with(
                params,
                rules.sx,
                state.kids(u, t),
                t - union.dou,
                t - woman.dob,
                t - man.dob,
                hiv_duration(woman, t),
                hiv_duration(man, t),
                union.kind,
            );
            if draws.uniform(Step::Separation, || (union.id, None)) < p {
                sc.chosen.push(u);
            }
        }
        state.separate(&sc.chosen, t);
        if let Some(a) = addon.as_mut() {
            for &u in &sc.chosen {
                a.separation(state, u, t);
            }
        }
        sc.chosen.len() as u64
    }

    fn kill(&mut self, t: i64) -> u64 {
        let Simulation {
            params,
            state,
            draws,
            scratch: sc,
            addon,
            ..
        } = self;
        sc.chosen.clear();
        let mut causes = Vec::new();
        for &p in &state.ix.living {
            let life = &state.tables.lives[p];
            if life.dob < t {
                let d = hiv_duration(life, t);
                let q = prob::mortality(params, t - life.dob, life.sex, d);
                let u = draws.uniform(Step::Death, || (life.id, None));
                if u < q {
                    sc.chosen.push(p);
                    if addon.is_some() {
                        // CONTRACT-households.md section 6: the cause from the same draw
                        let (qb, v) = prob::mortality_parts(params, t - life.dob, life.sex, d);
                        let aids = v * (1.0 - qb) + qb * v / 2.0;
                        causes.push(if u < aids {
                            crate::addon::CAUSE_AIDS
                        } else {
                            crate::addon::CAUSE_OTHER
                        });
                    }
                }
            }
        }
        // the partners of the unions each death ends, before the deaths close them
        let partners: Vec<Vec<usize>> = match addon {
            Some(_) => sc
                .chosen
                .iter()
                .map(|&p| {
                    state
                        .ix
                        .open
                        .iter()
                        .filter_map(|&u| {
                            let (m, f) = (state.ix.union_male[u], state.ix.union_female[u]);
                            (state.tables.unions[u].dos.is_none() && (m == p || f == p))
                                .then_some(if m == p { f } else { m })
                        })
                        .collect()
                })
                .collect(),
            None => Vec::new(),
        };
        state.kill(&sc.chosen, t);
        if let Some(a) = addon.as_mut() {
            for (i, &p) in sc.chosen.iter().enumerate() {
                a.death(state, p, partners[i].clone(), causes[i], t);
            }
        }
        sc.chosen.len() as u64
    }

    // ---------------------------------------------------------------- 8.5 fertility

    /// Returns (conceptions, miscarriages, births).
    fn fertility(&mut self, t: i64) -> Result<(u64, u64, u64), Error> {
        let first_pregnancy = self.state.tables.pregnancies.len();
        let first_life = self.state.tables.lives.len();
        self.couple(t);
        let mut conceptions = self.conceive_in_one_union(t)?;
        conceptions += self.conceive_in_several_unions(t)?;
        self.recover(t, event::MISCARRIAGE, event::RECOVERY, false)?;
        self.recover(t, event::BIRTH, event::END_POSTPARTUM, true)?;
        let miscarriages = self.end_pregnancies(t, event::CONCEPTION_MISCARRIAGE, 2, 0)?;
        self.end_pregnancies(t, event::CONCEPTION_BIRTH, 9, 1)?;
        let births = self.newborns(t, first_pregnancy)?;
        self.start_histories(t, first_life)?;
        Ok((conceptions, miscarriages, births))
    }

    /// 8.5.1: `CMP`, 26 draws per union of `S`; with A1, not the unions of the dead.
    fn couple(&mut self, t: i64) {
        let Simulation {
            params,
            state,
            draws,
            scratch: sc,
            rules,
            addon,
            ..
        } = self;
        sc.couplings_of.clear();
        sc.couplings_of.resize(state.tables.lives.len(), 0);
        sc.cmp.clear();
        for &u in &sc.current {
            let union = &state.tables.unions[u];
            let (m, f) = (state.ix.union_male[u], state.ix.union_female[u]);
            let (man, woman) = (&state.tables.lives[m], &state.tables.lives[f]);
            if rules.deaths_first && (man.dod == Some(t) || woman.dod == Some(t)) {
                continue;
            }
            // H2: a union with a partner away has no row in CMP (CONTRACT-households.md 5.3)
            if addon.as_ref().is_some_and(|a| a.away(m) || a.away(f)) {
                continue;
            }
            let female_age = t - woman.dob;
            let x = prob::coital_daily(
                params,
                female_age,
                t - man.dob,
                hiv_duration(woman, t),
                hiv_duration(man, t),
                union.kind,
                woman.sex_drive,
                man.sex_drive,
            );
            let mut acts = 0;
            for day in 1..=26 {
                let v = draws.uniform(Step::Coitus, || (union.id, Some(day)));
                if x.is_some_and(|x| v < x) {
                    acts += 1;
                }
            }
            sc.cmp.push(Coupling {
                union_id: union.id,
                acts,
                male: m,
                female: f,
                female_age,
            });
            sc.couplings_of[f] += 1;
        }
    }

    /// `candidates(f)` (8.5.2), as the events table stands: `None` is `NULL_ROW`.
    fn candidates(state: &State, f: usize, out: &mut Vec<Option<usize>>) {
        out.clear();
        let events = &state.tables.events;
        let mine = &state.ix.events_of[f];
        let can_conceive = |e: usize| {
            matches!(
                events[e].code,
                event::END_POSTPARTUM | event::RECOVERY | event::START
            )
        };
        if mine.is_empty() {
            out.push(None);
        } else if state.tables.lives[f].dod.is_none() {
            // Living: her events at latest(f).
            out.extend(
                state.ix.latest[f]
                    .events()
                    .filter(|&e| can_conceive(e))
                    .map(Some),
            );
        } else {
            // Dead: latest(f) is Null, so every event 4, 5 or 7 qualifies.
            out.extend(mine.iter().copied().filter(|&e| can_conceive(e)).map(Some));
        }
    }

    /// One conception test per candidate row: two draws, and with A6 (`test.rows`) a third
    /// for the father (`CONTRACT-v0.2.md` 3.6). Appends events 2 or 3.
    #[expect(
        clippy::too_many_arguments,
        reason = "the step's state, borrowed apart"
    )]
    fn test_conceptions(
        params: &Params,
        rules: &Rules,
        state: &mut State,
        draws: &mut Draws,
        candidates: &[Option<usize>],
        fathers: &[(i64, i64)],
        acts: &[i64],
        test: ConceptionTest,
        t: i64,
    ) -> Result<u64, Error> {
        let mut conceived = 0;
        for &c in candidates {
            let event_id = c.map(|e| state.tables.events[e].id);
            let u1 = draws.uniform(test.steps.0, || (test.id1, event_id));
            let u2 = draws.uniform(test.steps.1, || (test.id1, event_id));
            let union_id = match test.rows {
                Some((start, end)) => {
                    let u3 = draws.uniform(Step::ConceptionNFather, || (test.id1, event_id));
                    fathers[start + prob::father_row(&acts[start..end], u3)].0
                }
                None => test.union_id,
            };
            let df = hiv_duration(&state.tables.lives[test.female], t);
            let fec = prob::fecundability_ramped(
                params,
                test.acts,
                df,
                test.female_age,
                rules.fecund_ramp,
            );
            if u1 < fec {
                let code = if u2 < prob::miscarriage_prob(params, df) {
                    event::CONCEPTION_MISCARRIAGE
                } else {
                    event::CONCEPTION_BIRTH
                };
                state.append_event(Some(union_id), test.female, code, t, false)?;
                conceived += 1;
            }
        }
        Ok(conceived)
    }

    /// 8.5.3: women in one current union, in ascending union ID.
    fn conceive_in_one_union(&mut self, t: i64) -> Result<u64, Error> {
        let Simulation {
            params,
            state,
            draws,
            scratch: sc,
            rules,
            ..
        } = self;
        let mut conceived = 0;
        for r in 0..sc.cmp.len() {
            let row = sc.cmp[r];
            if sc.couplings_of[row.female] != 1 {
                continue;
            }
            Self::candidates(state, row.female, &mut sc.candidates);
            let test = ConceptionTest {
                steps: (Step::Conception1Test, Step::Conception1Outcome),
                rows: None,
                id1: row.union_id,
                female: row.female,
                union_id: row.union_id,
                acts: row.acts,
                female_age: row.female_age,
            };
            conceived += Self::test_conceptions(
                params,
                rules,
                state,
                draws,
                &sc.candidates,
                &[],
                &[],
                test,
                t,
            )?;
        }
        Ok(conceived)
    }

    /// 8.5.4: women in several current unions, in ascending woman ID. The union is the
    /// lowest-numbered one with an act this month, else the lowest-numbered; the acts are summed.
    /// With A6 the union is drawn for each test, in proportion to its acts.
    fn conceive_in_several_unions(&mut self, t: i64) -> Result<u64, Error> {
        let Simulation {
            params,
            state,
            draws,
            scratch: sc,
            rules,
            ..
        } = self;
        sc.fathers.clear();
        sc.acts.clear();
        sc.multi.clear();
        for (r, row) in sc.cmp.iter().enumerate() {
            if sc.couplings_of[row.female] > 1 {
                sc.multi.push((row.female, r));
            }
        }
        sc.multi.sort_unstable(); // by woman, then by CMP row (ascending union)
        sc.multi_women.clear();
        for group in sc.multi.chunk_by(|a, b| a.0 == b.0) {
            let rows = group.iter().map(|&(_, r)| &sc.cmp[r]);
            let acts = rows.clone().map(|r| r.acts).sum();
            let chosen = rows
                .clone()
                .find(|r| r.acts > 0)
                .unwrap_or(&sc.cmp[group[0].1]);
            let female = group[0].0;
            let rows = rules.paternity_by_acts.then(|| {
                let start = sc.fathers.len();
                for &(_, r) in group {
                    sc.fathers.push((sc.cmp[r].union_id, sc.cmp[r].acts));
                    sc.acts.push(sc.cmp[r].acts);
                }
                (start, sc.fathers.len())
            });
            sc.multi_women.push(ConceptionTest {
                steps: (Step::ConceptionNTest, Step::ConceptionNOutcome),
                rows,
                id1: state.tables.lives[female].id,
                female,
                union_id: chosen.union_id,
                acts,
                female_age: chosen.female_age,
            });
        }
        let mut conceived = 0;
        for w in 0..sc.multi_women.len() {
            let test = sc.multi_women[w];
            Self::candidates(state, test.female, &mut sc.candidates);
            conceived += Self::test_conceptions(
                params,
                rules,
                state,
                draws,
                &sc.candidates,
                &sc.fathers,
                &sc.acts,
                test,
                t,
            )?;
        }
        Ok(conceived)
    }

    /// The source events of a recovery, miscarriage or birth sub-step: each living life's
    /// events at its latest `lngDOE` with code `code` (and dated `dated`, if given), as
    /// (event, life) positions in ascending event ID.
    fn latest_events_with(
        state: &State,
        code: i64,
        dated: Option<i64>,
        out: &mut Vec<(usize, usize)>,
    ) {
        out.clear();
        let events = &state.tables.events;
        for &p in &state.ix.living {
            let latest = &state.ix.latest[p];
            let Some(doe) = latest.doe else { continue };
            if dated.is_some_and(|d| d != doe) {
                continue; // every event in `latest` is dated `doe`
            }
            if latest.first_code == code {
                out.push((latest.first, p));
            }
            for &e in &latest.more {
                if events[e].code == code {
                    out.push((e, p));
                }
            }
        }
        out.sort_unstable();
    }

    /// 8.5.5: recovery after a miscarriage (`birth` false) or the end of postpartum
    /// infecundity (`birth` true), one draw per source event.
    fn recover(&mut self, t: i64, code_in: i64, code_out: i64, birth: bool) -> Result<(), Error> {
        let Simulation {
            params,
            state,
            draws,
            scratch: sc,
            ..
        } = self;
        let step = if birth {
            Step::Postpartum
        } else {
            Step::Recovery
        };
        Self::latest_events_with(state, code_in, None, &mut sc.sources);
        for &(e, f) in &sc.sources {
            let source = &state.tables.events[e];
            let (id, union, doe) = (source.id, source.union, source.doe);
            if draws.uniform(step, || (id, None)) < prob::logistic(params, t - doe, birth) {
                state.append_event(union, f, code_out, t, false)?;
            }
        }
        Ok(())
    }

    /// 8.5.6: miscarriages (`end_type` 0, after 2 months) or births (1, after 9), then their
    /// pregnancy rows. No draws. Returns the number of events appended.
    fn end_pregnancies(
        &mut self,
        t: i64,
        code_in: i64,
        gap: i64,
        end_type: i64,
    ) -> Result<u64, Error> {
        let state = &mut self.state;
        let sc = &mut self.scratch;
        let code_out = if end_type == 0 {
            event::MISCARRIAGE
        } else {
            event::BIRTH
        };
        Self::latest_events_with(state, code_in, Some(t - gap), &mut sc.sources);
        let first_new = state.tables.events.len();
        for &(e, f) in &sc.sources {
            let union = state.tables.events[e].union;
            state.append_event(union, f, code_out, t, false)?;
        }
        // Pregnancy rows for every event dated t with code_out. Only events appended this month
        // are dated t (start-state dates are before T0; founders' events have code 7), and of
        // those only the ones just appended have code_out.
        for e in first_new..state.tables.events.len() {
            let ev = &state.tables.events[e];
            debug_assert!(ev.doe == t && ev.code == code_out);
            let pregnancy = Pregnancy {
                id: 0,
                union: ev.union,
                female: Some(ev.female),
                end_event: Some(ev.id),
                doc: Some(t - gap),
                doe: Some(t),
                end_type: Some(end_type),
                original: false,
            };
            state.append_pregnancy(pregnancy)?;
        }
        Ok(sc.sources.len() as u64)
    }

    /// 8.5.7: a newborn for each birth pregnancy dated `t`, three draws each. Returns the
    /// number of lives appended.
    fn newborns(&mut self, t: i64, first_pregnancy: usize) -> Result<u64, Error> {
        let Simulation {
            params,
            state,
            draws,
            scratch: sc,
            early_pregnancies,
            ..
        } = self;
        // Pregnancies dated t: any from before the run (founders mode), then this month's.
        sc.chosen.clear();
        let pregnancies = &state.tables.pregnancies;
        sc.chosen.extend(
            early_pregnancies
                .iter()
                .copied()
                .filter(|&i| pregnancies[i].doe == Some(t)),
        );
        sc.chosen.extend(first_pregnancy..pregnancies.len());
        let mut born = 0;
        for &i in &sc.chosen {
            let pregnancy = &state.tables.pregnancies[i];
            if pregnancy.doe != Some(t) || pregnancy.end_type != Some(1) {
                continue;
            }
            // The mother is found through the union's links; with no such union the query
            // (qrySimRecordNewLife) yields no row, so no life and no draws.
            let Some(u) = pregnancy.union.and_then(|id| state.union_index(id)) else {
                continue;
            };
            let pid = pregnancy.id;
            let mother = &state.tables.lives[state.ix.union_female[u]];
            let u_sex = draws.uniform(Step::BirthSex, || (pid, None));
            let u_vt = draws.uniform(Step::BirthVertical, || (pid, None));
            let u_sd = draws.uniform(Step::BirthSexDrive, || (pid, None));
            let sex = if u_sex < params.prop_male {
                Sex::Male
            } else {
                Sex::Female
            };
            let dm = hiv_duration(mother, t);
            let doi = (dm > 0 && u_vt < prob::vertical_prob(params, dm)).then_some(t);
            state.append_life(NewLife {
                sex,
                pregnancy: pid,
                dob: t,
                doi,
                sex_drive: prob::sex_drive(u_sd),
                original: false,
            })?;
            born += 1;
        }
        Ok(born)
    }

    /// 8.5.8: infants' infector, then start-of-history events for girls born at `t`.
    fn start_histories(&mut self, t: i64, first_life: usize) -> Result<(), Error> {
        let state = &mut self.state;
        state.attribute_vertical_infections();
        // qrySimRecordStartFertilityEvents: girls with lngDOB = t, in ascending ID.
        let lives = &state.tables.lives;
        let girls: Vec<usize> = self
            .early_lives
            .iter()
            .copied()
            .chain(first_life..lives.len())
            .filter(|&p| lives[p].dob == t && lives[p].sex == Sex::Female)
            .collect();
        for p in girls {
            state.append_event(None, p, event::START, t, false)?;
        }
        Ok(())
    }

    // ---------------------------------------------------------------- 8.6, 8.7 HIV

    /// Returns (rows appended to `tblAHIVInfections`, random infections).
    fn spread_hiv(&mut self, t: i64, rate: f64) -> Result<(u64, u64), Error> {
        let Simulation {
            model,
            params,
            state,
            draws,
            scratch: sc,
            ..
        } = self;

        // The sex whose per-act maximum applies to an infected man: Tf in v0.0, as Access
        // passes sex 0 both ways; Tm from v0.1 (F16). Women's always use Tf.
        let man = if model.transmission_by_direction() {
            Sex::Male
        } else {
            Sex::Female
        };

        // 8.6: both lists are made before either is applied.
        sc.infected_men.clear();
        for r in &sc.cmp {
            if let Some(doi) = state.tables.lives[r.female].doi
                && doi < t
                && draws.uniform(Step::HivFm, || (r.union_id, None))
                    < prob::transmission_from(params, Sex::Female, r.acts, t - doi)
            {
                sc.infected_men.push((r.male, r.female));
            }
        }
        sc.infected_women.clear();
        for r in &sc.cmp {
            if let Some(doi) = state.tables.lives[r.male].doi
                && doi < t
                && draws.uniform(Step::HivMf, || (r.union_id, None))
                    < prob::transmission_from(params, man, r.acts, t - doi)
            {
                sc.infected_women.push((r.female, r.male));
            }
        }
        // Each update filters on lngDOI Null before it changes anything; the last row wins.
        for list in [&sc.infected_men, &sc.infected_women] {
            sc.susceptible.clear();
            sc.susceptible.extend(
                list.iter()
                    .map(|&(p, _)| state.tables.lives[p].doi.is_none()),
            );
            for (&(p, by), &susceptible) in list.iter().zip(&sc.susceptible) {
                if susceptible {
                    let by = state.tables.lives[by].id;
                    state.infect(p, t, Some(by));
                }
            }
        }
        // Every row, infected or not: F→M first, then M→F.
        for &(p, by) in sc.infected_men.iter().chain(&sc.infected_women) {
            let (id, by) = (state.tables.lives[p].id, state.tables.lives[by].id);
            state.append_hiv(id, t, by)?;
        }
        let hiv_rows = (sc.infected_men.len() + sc.infected_women.len()) as u64;

        // 8.7: a draw for every eligible life, even when the rate is 0. Living here is dod Null,
        // so it excludes everyone who died this month.
        sc.chosen.clear();
        for &p in &state.ix.living {
            let life = &state.tables.lives[p];
            let age = t - life.dob;
            if life.dob < t
                && (180..588).contains(&age)
                && life.doi.is_none()
                && draws.uniform(Step::HivRandom, || (life.id, None)) < rate
            {
                sc.chosen.push(p);
            }
        }
        for &p in &sc.chosen {
            state.infect(p, t, None);
        }
        Ok((hiv_rows, sc.chosen.len() as u64))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    /// The contract's loop, for comparison with the closed form.
    fn pool_group_loop(a: i64, lo: i64, hi: i64) -> Option<i64> {
        (lo..=hi).step_by(60).find(|&g| g <= a && a < g + 59)
    }

    #[test]
    fn pool_group_matches_the_loop() {
        for a in -100..1000 {
            for hi in [720, 780] {
                assert_eq!(
                    pool_group(a, 120, hi),
                    pool_group_loop(a, 120, hi),
                    "a = {a}"
                );
            }
        }
        assert_eq!(pool_group(179, 120, 720), None);
        assert_eq!(pool_group(178, 120, 720), Some(120));
        assert_eq!(pool_group(779, 120, 720), None);
        assert_eq!(pool_group(838, 120, 780), Some(780));
    }

    #[test]
    fn sort_prefix_gives_the_sorted_prefix() {
        let mut rng = Rng::new(9);
        let mut sorter = KeySorter::default();
        for len in (0..80).chain([255, 256, 257, 1000]) {
            // Full 53-bit keys, and keys from a few values only, so that ties occur.
            for spread in [53, 2] {
                let v: Vec<Keyed> = (0..len)
                    .map(|i| ((rng.next_u64() >> 11) >> (53 - spread) << (53 - spread), i))
                    .collect();
                let mut sorted = v.clone();
                sorted.sort_unstable();
                for k in (0..=len).step_by(1 + len / 20).chain([len]) {
                    let mut w = v.clone();
                    sorter.sort_prefix(&mut w, k);
                    assert_eq!(w[..k], sorted[..k], "len {len}, k {k}, spread {spread}");
                    let mut rest = w.clone();
                    rest.sort_unstable();
                    assert_eq!(rest, sorted, "a permutation");
                }
            }
        }
    }

    #[test]
    fn cell_slots() {
        let (marriage, affair) = (11, 12);
        assert_eq!(groups_for([120, 720, 600].into_iter()), marriage);
        assert_eq!(groups_for([780, 120].into_iter()), affair);
        assert_eq!(groups_for([900].into_iter()), 14);
        assert_eq!(cell_slot(120, marriage), Some(0));
        assert_eq!(cell_slot(720, marriage), Some(10));
        assert_eq!(cell_slot(780, marriage), None);
        assert_eq!(cell_slot(780, affair), Some(11));
        assert_eq!(cell_slot(150, affair), None);
        assert_eq!(cell_slot(60, affair), None);
    }
}
