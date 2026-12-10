**New in 1.2.0**

- **Longer SPEHS runs:** SPEHS › One run records up to 200 years in the desktop program (30 in
  the browser). A run of more than 60 years asks twice first, and starts only if your computer
  appears to have the memory for it (200 years of one copy of the base population needs about
  9 GB). A progress bar counts its years, and the program stops a run before the computer runs
  out of memory.
- **Larger downloads, where your computer can make them:** a SPEHR database or network past its
  usual size can still be downloaded in the desktop program, after two warnings.
- **Settings in JSON, Excel or CSV:** **Save settings** writes any of the three, and **Load
  settings** reads any of them, edited by hand or not.
- **Lexis diagrams at 45 degrees:** time and age are drawn to the same scale, so every life is
  a diagonal.
- **Progress windows** while large results are computed, and the Help panels in a faint green.
- **Fixes:** a table longer than an Excel sheet (1,048,575 rows) is no longer offered in Excel
  (CSV, JSON and text have no limit); the text format writes numbers of a million or more in
  full; the paper's page references to Clark (2001) are checked against the dissertation.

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
