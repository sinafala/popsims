**New in 1.3.1**

This version corrects faults that an audit of 1.3.0 found. **No simulation changes:** the same
settings and seed give the same people, events and rates as in 1.3.0.

- **A faulty file no longer ends the session.** A mortality, migration or settings file that
  popsims cannot read, or a full disk, now gives a message and leaves everything else working.
- **SPEHS runs only when you press Run SPEHS.** It ran once by itself when the page opened.
- **Children whose mother has died** (SPEHS › One run › Structure): the complete history now
  includes the deaths of mothers who died before the record began. The chart started at 0%; it now
  starts at 4%. A SPEHR database of the complete history holds these deaths too (metadata version
  SPEHS-6).
- **Life expectancy of SPEHS's background mortality** is worked out by the simulator's own rule:
  52.9 years for women and 49.5 for men in the Gwembe table (it said 52.4 and 48.9). The mortality
  in a run is unchanged.
- **Large downloads follow the fieldwork:** after you change it, a database prepared before is no
  longer offered as the present one.
- **popsims from your own programs:** clearer errors for a run whose people were not kept, for a
  table too long for Excel, and for values the app's page would not accept.
- **The Guide, the help and the paper are corrected** in about twenty places. Among them:
  the shares of people away and of returners depend on the number of copies of the
  starting population, so compare SPEHS runs with the same number; in Scenarios, more runs
  make each mean steadier but do not narrow the bands; and SPEHS's transmission of HIV per act is about
  ten times the rate measured in couples in Rakai, Uganda.

What came with 1.3.0 is in [its notes](https://github.com/sinafala/popsims/releases/tag/v1.3.0).

**Use it in your browser** (nothing to install): <https://sinafala.github.io/popsims/>

**Or install it.** Download the file for your computer from the list below:

| Computer | File |
|---|---|
| Mac with Apple silicon (M1 and later; Apple menu › About This Mac says "Chip: Apple …") | `popsims-…-macos-arm64.dmg` |
| Mac with an Intel processor ("Processor: … Intel …") | `popsims-…-macos-x86_64.dmg` |
| Windows 10 or 11 (64-bit) | `popsims-…-windows-x64-setup.exe` (or the portable `…-windows-x64.zip`) |

The [student guide](https://github.com/sinafala/popsims/blob/main/STUDENT-GUIDE.md) says how to
install and start it, step by step.

**On Windows, the browser version is the easiest way in.** The Windows program is here too, but
it is not yet signed: when Windows says "Windows protected your PC", click **More info**, then
**Run anyway**. On computers where Smart App Control blocks it, use the browser version.

`build-report-*.json` record each build: its self-test and the SHA-256 of each file.
