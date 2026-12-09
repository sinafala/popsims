**New in 1.1.0**

- **A clearer layout:** a section for each simulator (Projection & forecast, SPEHS), a row of
  pages in each, and a **Guide** with a first session ("Start here"), every control and view,
  and how each simulator works. **Save & load** keeps every setting in one small file.
- **Rates that change over time:** each schedule page can change over the projection, as a
  straight line, a curve you draw, or values for each step from a file.
- **SPEHS has inputs of its own** (SPEHS › Mortality & migration inputs) and no longer moves
  with Projection & forecast's sliders.
- **The forecast follows each person's exact age:** every birth, death and move happens at a
  time the run draws, and rates by exact age match the inputs. For the same seed, forecast
  runs, their Observation records and their exports differ from 1.0.5's. The projection is
  the forecast's expected value up to its own small approximation (0.2% after a century at
  the defaults).
- **The paper,** [*The popsims simulators*](https://github.com/sinafala/popsims/blob/main/popsims-simulators.pdf)
  (PDF): the equations and algorithms of each simulator. The Guide links to it.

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
