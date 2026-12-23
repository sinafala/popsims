//! What the builders read: a run's [`Record`] (what the Python reads from a simulation object
//! `sim`) and an [`Observed`] household HDSS (the dict `hdss.observe` returns).
//!
//! Indices are 0-based, -1 for none, and follow numpy's rules where the Python indexes with
//! them: a negative index counts from the end. The checks ([`Record::check`],
//! [`Observed::check`]) make sure every index the builders use is one numpy would accept, so
//! the builders never panic; where numpy would raise, they return an error instead.

use hdss::households::{self, HouseholdObservation};

use crate::codes::*;

/// A run's record as plain arrays: the household HDSS's ([`households::Record`]: people's
/// mother, birth, sex, infection and cause of death; households; the record's start; the event
/// log, moves and roles) and the rest the SPEHR tables need.
#[derive(Clone, Copy, Debug)]
pub struct Record<'a> {
    /// What the household HDSS reads (with its `roles`).
    pub base: households::Record<'a>,
    /// Sex-drive class (`P.sex_drive`).
    pub sex_drive: &'a [i64],
    /// Circumcised, 0 or 1 (`P.circ`).
    pub circ: &'a [i64],
    /// Each person's father, -1 if none (`P.father`).
    pub father: &'a [i64],
    /// How each person entered: initial, born or [`NEWCOMER`] (`P.entry`).
    pub entry: &'a [i64],
    /// The event that emptied each household, -1 if none in the record (`H.end_ev`).
    pub h_end_ev: &'a [i64],
    /// Each union's woman (`U.female`).
    pub u_female: &'a [i64],
    /// Each union's man (`U.male`).
    pub u_male: &'a [i64],
    /// [`MARRIAGE`] or [`AFFAIR`] (`U.type`).
    pub u_type: &'a [i64],
    /// When it began (`U.start`).
    pub u_start: &'a [f64],
    /// When it ended, NaN if it had not (`U.end`).
    pub u_end: &'a [f64],
    /// How it ended: [`SEPARATED`], [`FEMALE_DIED`], [`MALE_DIED`], …, -1 if it had not
    /// (`U.end_type`).
    pub u_end_type: &'a [i64],
    /// The event that began it, -1 if before the record (`U.start_ev`).
    pub u_start_ev: &'a [i64],
    /// The number of pregnancies (`G.n`).
    pub pregnancies: usize,
    /// Union events `(event, union, 0 start / 1 during / 2 stop)` (`sim.uevents`).
    pub uevents: &'a [[i64; 3]],
    /// True causes of death `(death event, cause)`, [`C_OTHER`] or [`C_AIDS`] (`sim.ev_cause`,
    /// in any order).
    pub ev_cause: &'a [[i64; 2]],
    /// Pregnancy events `(event, pregnancy, 0 start / 2 stop)` (`sim.ev_pregnancy`).
    pub ev_pregnancy: &'a [[i64; 3]],
    /// People in the simulation at the record's start, dead or alive (`rec0["n_persons"]`).
    pub n_persons0: usize,
    /// Unions current at the start (`rec0["unions"]`).
    pub unions0: &'a [i64],
    /// Pregnancies in progress at the start (`rec0["pregnancies"]`).
    pub pregnancies0: &'a [i64],
    /// People infected at the start (`rec0["hiv"]`).
    pub hiv0: &'a [i64],
    /// Earlier marriages that are not rows of the unions (`sim.earlier`; none from the Python
    /// engine): each ended before the record began, and its other partner died before the run
    /// began, so is not among the people. The partner who is.
    pub e_person: &'a [i64],
    /// The run's own ID of the other partner (any number that tells the dead apart: two
    /// marriages ended by one death share it).
    pub e_partner_id: &'a [i64],
    /// When it began (before the record: negative).
    pub e_start: &'a [f64],
    /// When it ended.
    pub e_end: &'a [f64],
    /// How it ended: [`SEPARATED`], [`FEMALE_DIED`] or [`MALE_DIED`].
    pub e_end_type: &'a [i64],
    /// Mothers who died before the record began (`sim.lost_mothers`; none from the Python
    /// engine). The child, a person of the run.
    pub m_child: &'a [i64],
    /// The mother, a person of the run; -1 if she died before the run began.
    pub m_mother: &'a [i64],
    /// The run's own ID of the mother (as `e_partner_id`).
    pub m_mother_id: &'a [i64],
    /// When she died (before the record: negative).
    pub m_died: &'a [f64],
}

/// Whether `i` is an index numpy accepts for an array of `n`.
pub(crate) fn ok_index(i: i64, n: usize) -> bool {
    let n = n as i64;
    -n <= i && i < n
}

/// numpy's `a[i]` for an index `i` it accepts.
pub(crate) fn at<T: Copy>(a: &[T], i: i64) -> T {
    let n = a.len() as i64;
    a[(if i < 0 { i + n } else { i }) as usize]
}

/// An error unless every value in `idx` is an index into an array of `n`.
fn indices(name: &str, idx: impl IntoIterator<Item = i64>, n: usize) -> Result<(), String> {
    match idx.into_iter().find(|&i| !ok_index(i, n)) {
        Some(i) => Err(format!("{name}: index {i} is out of range for {n}")),
        None => Ok(()),
    }
}

/// An error unless `cols` all have length `n`.
fn lengths(what: &str, cols: &[usize], n: usize) -> Result<(), String> {
    if cols.iter().all(|&l| l == n) {
        Ok(())
    } else {
        Err(format!("{what}: the columns differ in length"))
    }
}

impl Record<'_> {
    /// People.
    pub fn people(&self) -> usize {
        self.base.mother.len()
    }

    /// Households.
    pub fn households(&self) -> usize {
        self.base.h_pos.len()
    }

    /// Unions.
    pub fn unions(&self) -> usize {
        self.u_female.len()
    }

    /// Events in the log.
    pub fn events(&self) -> usize {
        self.base.ev_type.len()
    }

    /// Checks that the arrays agree in length and every index is one the builders can use.
    pub fn check(&self) -> Result<(), String> {
        let b = &self.base;
        b.check()?;
        let (n, h, u, e) = (
            self.people(),
            self.households(),
            self.unions(),
            self.events(),
        );
        let p = [
            self.sex_drive.len(),
            self.circ.len(),
            self.father.len(),
            self.entry.len(),
        ];
        lengths("people", &p, n)?;
        lengths("households", &[self.h_end_ev.len()], h)?;
        let uc = [
            self.u_male.len(),
            self.u_type.len(),
            self.u_start.len(),
            self.u_end.len(),
            self.u_end_type.len(),
            self.u_start_ev.len(),
        ];
        lengths("unions", &uc, u)?;
        let ec = [
            self.e_partner_id.len(),
            self.e_start.len(),
            self.e_end.len(),
            self.e_end_type.len(),
        ];
        lengths("earlier marriages", &ec, self.e_person.len())?;
        let mc = [
            self.m_mother.len(),
            self.m_mother_id.len(),
            self.m_died.len(),
        ];
        lengths("lost mothers", &mc, self.m_child.len())?;
        if self
            .e_end_type
            .iter()
            .any(|&t| ![SEPARATED, FEMALE_DIED, MALE_DIED].contains(&t))
        {
            return Err("an earlier marriage ended neither in separation nor in a death".into());
        }
        if b.ev_type.iter().any(|&t| !(0..=EV_END).contains(&t)) {
            return Err("an event type is not one of the log's".into());
        }
        if self.u_type.iter().any(|&t| t != MARRIAGE && t != AFFAIR) {
            return Err("a union type is neither marriage nor affair".into());
        }
        let person = |name: &str, v: &[i64]| indices(name, v.iter().copied(), n);
        person("union women", self.u_female)?;
        person("union men", self.u_male)?;
        person("infected at the start", self.hiv0)?;
        person("earlier marriages' partners", self.e_person)?;
        person("children of lost mothers", self.m_child)?;
        indices("lost mothers", self.m_mother.iter().map(|&m| m.max(0)), n)?;
        indices("fathers", self.father.iter().map(|&f| f.max(0)), n)?;
        indices("household ends", self.h_end_ev.iter().map(|&x| x.max(0)), e)?;
        indices("union starts", self.u_start_ev.iter().map(|&x| x.max(0)), e)?;
        indices("unions at the start", self.unions0.iter().copied(), u)?;
        let g = self.pregnancies.max(1);
        indices(
            "pregnancies at the start",
            self.pregnancies0.iter().copied(),
            g,
        )?;
        indices("union events", self.uevents.iter().map(|r| r[0]), e)?;
        indices("union events' unions", self.uevents.iter().map(|r| r[1]), u)?;
        indices("deaths' causes", self.ev_cause.iter().map(|r| r[0]), e)?;
        if self
            .ev_cause
            .iter()
            .any(|r| r[1] != C_OTHER && r[1] != C_AIDS)
        {
            return Err("a cause of death is neither AIDS nor other".into());
        }
        indices(
            "pregnancy events",
            self.ev_pregnancy.iter().map(|r| r[0]),
            e,
        )?;
        indices(
            "pregnancy events' pregnancies",
            self.ev_pregnancy.iter().map(|r| r[1]),
            g,
        )?;
        // the Python reads H.end_ev and H.start_ev at max(household, 0) for every move
        if !b.moves.is_empty() && h == 0 {
            return Err("moves, but no households".into());
        }
        Ok(())
    }
}

/// Household visits (`ob["visits"]`).
#[derive(Clone, Copy, Debug)]
pub struct Visits<'a> {
    /// The household.
    pub hh: &'a [i64],
    /// The round.
    pub round: &'a [i64],
    /// The time.
    pub t: &'a [f64],
    /// Whether the household was found.
    pub found: &'a [bool],
}

/// People observed (`ob["obs"]`), sorted by person and time.
#[derive(Clone, Copy, Debug)]
pub struct Observations<'a> {
    /// The person.
    pub pid: &'a [i64],
    /// The visit.
    pub visit: &'a [i64],
    /// The time.
    pub t: &'a [f64],
    /// The period in the area (index into the episodes).
    pub ep: &'a [i64],
    /// The residence (index into the residences).
    pub res: &'a [i64],
}

/// Periods in the area (`ob["episodes"]`): the columns the builder reads.
#[derive(Clone, Copy, Debug)]
pub struct Episodes<'a> {
    /// Entered the area.
    pub start: &'a [f64],
    /// Visit of the first observation.
    pub first_v: &'a [i64],
    /// The visit that reported the birth (babies observed from birth).
    pub report_v: &'a [i64],
    /// The observed period it belongs to.
    pub period: &'a [i64],
}

/// Observed periods (`ob["periods"]`), sorted by person and start.
#[derive(Clone, Copy, Debug)]
pub struct Periods<'a> {
    /// The person.
    pub pid: &'a [i64],
    /// End: a recorded death or departure, or the last observation.
    pub end: &'a [f64],
    /// Ends in a recorded death.
    pub death: &'a [bool],
    /// Ends in a recorded out-migration.
    pub out: &'a [bool],
    /// [`EV_DEATH`], [`EV_OUT`] or [`EV_OBS`].
    pub stop_kind: &'a [i64],
    /// The visit that recorded the end.
    pub stop_v: &'a [i64],
    /// Observed from birth.
    pub from_birth: &'a [bool],
    /// How its first period in the area began (an event type; [`EV_IN`] for an arrival).
    pub start_kind: &'a [i64],
    /// Its first period in the area.
    pub first_ep: &'a [i64],
}

/// Tests offered by the serosurvey (`ob["tests"]`).
#[derive(Clone, Copy, Debug)]
pub struct Tests<'a> {
    /// The person.
    pub pid: &'a [i64],
    /// The visit.
    pub visit: &'a [i64],
    /// The time.
    pub t: &'a [f64],
    /// 1 positive, 0 negative, -1 refused.
    pub result: &'a [i8],
}

/// Verbal autopsies (`ob["va"]`), one per observed period that ends in a recorded death.
#[derive(Clone, Copy, Debug)]
pub struct Autopsies<'a> {
    /// Whether the interview was done.
    pub done: &'a [bool],
    /// [`households::VA_NONE`], [`households::VA_AIDS`] or [`households::VA_OTHER`].
    pub cause: &'a [u8],
}

/// Household residences (`ob["residences"]`): the columns the builder reads.
#[derive(Clone, Copy, Debug)]
pub struct Residences<'a> {
    /// The person.
    pub pid: &'a [i64],
    /// The household.
    pub hh: &'a [i64],
}

/// What the household HDSS observed: the parts of `hdss.observe`'s dict the builder reads.
#[derive(Clone, Copy, Debug)]
pub struct Observed<'a> {
    /// Years recorded.
    pub horizon: f64,
    /// Years between rounds.
    pub cycle: f64,
    /// Years of fieldwork per round.
    pub fieldwork: f64,
    /// Each round's found rate.
    pub p_round: &'a [f64],
    /// Household visits.
    pub visits: Visits<'a>,
    /// People observed.
    pub obs: Observations<'a>,
    /// Periods in the area.
    pub episodes: Episodes<'a>,
    /// Observed periods.
    pub periods: Periods<'a>,
    /// Tests.
    pub tests: Tests<'a>,
    /// Verbal autopsies.
    pub va: Autopsies<'a>,
    /// Household residences.
    pub residences: Residences<'a>,
}

impl<'a> Observed<'a> {
    /// The view of an observation by the `hdss` crate.
    pub fn from_households(ob: &'a HouseholdObservation) -> Self {
        Observed {
            horizon: ob.horizon,
            cycle: ob.cycle,
            fieldwork: ob.fieldwork,
            p_round: &ob.p_round,
            visits: Visits {
                hh: &ob.visits.hh,
                round: &ob.visits.round,
                t: &ob.visits.t,
                found: &ob.visits.found,
            },
            obs: Observations {
                pid: &ob.obs.pid,
                visit: &ob.obs.visit,
                t: &ob.obs.t,
                ep: &ob.obs.ep,
                res: &ob.obs.res,
            },
            episodes: Episodes {
                start: &ob.episodes.start,
                first_v: &ob.episode_obs.first_v,
                report_v: &ob.episode_obs.report_v,
                period: &ob.episode_obs.period,
            },
            periods: Periods {
                pid: &ob.periods.pid,
                end: &ob.periods.end,
                death: &ob.periods.death,
                out: &ob.periods.out,
                stop_kind: &ob.periods.stop_kind,
                stop_v: &ob.periods.stop_v,
                from_birth: &ob.periods.from_birth,
                start_kind: &ob.periods.start_kind,
                first_ep: &ob.periods.first_ep,
            },
            tests: Tests {
                pid: &ob.tests.pid,
                visit: &ob.tests.visit,
                t: &ob.tests.t,
                result: &ob.tests.result,
            },
            va: Autopsies {
                done: &ob.va.done,
                cause: &ob.va.cause,
            },
            residences: Residences {
                pid: &ob.residences.pid,
                hh: &ob.residences.hh,
            },
        }
    }

    /// Checks the columns' lengths and that every index the builder uses is one numpy would
    /// accept, against the run's `rec`.
    pub fn check(&self, rec: &Record) -> Result<(), String> {
        let (n, h) = (rec.people(), rec.households());
        let v = &self.visits;
        let nv = v.hh.len();
        lengths("visits", &[v.round.len(), v.t.len(), v.found.len()], nv)?;
        let o = &self.obs;
        let no = o.pid.len();
        lengths(
            "observations",
            &[o.visit.len(), o.t.len(), o.ep.len(), o.res.len()],
            no,
        )?;
        let e = &self.episodes;
        let ne = e.start.len();
        lengths(
            "episodes",
            &[e.first_v.len(), e.report_v.len(), e.period.len()],
            ne,
        )?;
        let p = &self.periods;
        let np_ = p.pid.len();
        let pc = [
            p.end.len(),
            p.death.len(),
            p.out.len(),
            p.stop_kind.len(),
            p.stop_v.len(),
            p.from_birth.len(),
            p.start_kind.len(),
            p.first_ep.len(),
        ];
        lengths("periods", &pc, np_)?;
        let t = &self.tests;
        let nt = t.pid.len();
        lengths("tests", &[t.visit.len(), t.t.len(), t.result.len()], nt)?;
        if t.result.iter().any(|&r| !(-1..=1).contains(&r)) {
            return Err("a test result is not 1, 0 or -1".into());
        }
        lengths("autopsies", &[self.va.cause.len()], self.va.done.len())?;
        if self.va.done.len() != p.death.iter().filter(|&&d| d).count() {
            return Err("there must be one autopsy per recorded death".into());
        }
        if self.va.cause.iter().any(|&c| c > households::VA_OTHER) {
            return Err("an autopsy's cause is not none, AIDS or other".into());
        }
        let r = &self.residences;
        lengths("residences", &[r.hh.len()], r.pid.len())?;

        indices("visits' households", v.hh.iter().copied(), h)?;
        if v.round.iter().any(|&x| x < 0) {
            return Err("a visit's round is negative".into());
        }
        indices("observations' people", o.pid.iter().copied(), n)?;
        indices("observations' visits", o.visit.iter().copied(), nv)?;
        indices("observations' periods", o.ep.iter().copied(), ne)?;
        indices(
            "observations' residences",
            o.res.iter().copied(),
            r.pid.len(),
        )?;
        indices("periods' people", p.pid.iter().copied(), n)?;
        indices("periods' episodes", p.first_ep.iter().copied(), ne)?;
        let ends = (0..np_).filter(|&k| p.death[k] || p.out[k]);
        indices("periods' stop visits", ends.map(|k| p.stop_v[k]), nv)?;
        let fe = |k: usize| at(e.first_v, p.first_ep[k]);
        let firsts = (0..np_).filter(|&k| k == 0 || p.pid[k] != p.pid[k - 1]);
        indices(
            "first visits",
            firsts.map(|k| {
                if p.from_birth[k] {
                    at(e.report_v, p.first_ep[k])
                } else {
                    fe(k)
                }
            }),
            nv,
        )?;
        let arrivals = (0..np_).filter(|&k| p.start_kind[k] == EV_IN && !p.from_birth[k]);
        indices("arrivals' visits", arrivals.map(fe), nv)?;
        if e.period.iter().any(|&x| x < 0) {
            return Err("an episode's period is negative".into());
        }
        let n_all = e.period.iter().max().map_or(0, |&m| m as usize + 1);
        if no > 0 && n_all == 0 {
            return Err("observations without periods".into());
        }
        indices("tests' people", t.pid.iter().copied(), n)?;
        indices("tests' visits", t.visit.iter().copied(), nv)?;
        indices("residences' people", r.pid.iter().copied(), n)?;
        indices("residences' households", r.hh.iter().copied(), h)?;
        Ok(())
    }
}
