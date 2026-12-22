**New in 1.3.0**

- **HIV at the start of a SPEHS run is like the model's own epidemic.** The people infected when
  a run starts now have the ages, and the times since infection, of the infected people in the
  model's settled epidemic. Before, too many of them had been infected for a long time, so too
  many died of AIDS in the first year. **Every SPEHS run with HIV at the start gives somewhat
  different numbers from 1.2.0 with the same seed**; at the starting settings, for example, life
  expectancy is lower by less than a year. Runs with no HIV at the start, and Projection &
  forecast, are unchanged.
- **A seed can be any text:** a number, a phrase, an email address, or a mix. Whole numbers give
  the runs they always gave.
- **popsims from your own programs:** a Python package and a command, `popsims`, run the same
  simulators as the app and write the same files (see `API.md`).
- **Clearer SPEHS figures:** each on one axis, with HIV, rates and pyramids on true age axes.
- **More to download:** every analysis the SPEHS views draw, and the results by year, as CSV or
  JSON.
- **Safer large runs:** a forecast whose rates would make the population explode is stopped
  before it fills the computer's memory, and impossible rates in a file are refused, with the row
  that is wrong.
- **A clearer top menu:** the sections' names are larger than the pages' and controls' under them.
- **Fixes:** two guided examples no longer stop at "…"; settings files keep their "Years of
  change" when loaded over a shorter projection; settings in Excel or CSV name each control.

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
