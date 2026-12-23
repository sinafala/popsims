# Licence

Copyright (c) 2001–2026 Samuel J. Clark.

popsims is free to use, change and share for **any noncommercial purpose**: research, teaching,
study, personal projects, and use by educational, charitable, public research, public health and
government organizations, whatever their funding. **Commercial use needs a separate licence**
from the author (work@samclark.net; <https://samclark.net>).

Two licences apply, by what you use:

| What | Licence | Full text |
|---|---|---|
| **Software**: everything in `apps/teaching/` (but `apps/teaching/app/engine_data/` and `apps/teaching/app/spehs/data/`) and `engines/`, and the workflows in `.github/` | PolyForm Noncommercial License 1.0.0 | [`LICENSES/PolyForm-Noncommercial-1.0.0.md`](LICENSES/PolyForm-Noncommercial-1.0.0.md) |
| **Data and documents**: the SPEHS parameters and base population (`apps/teaching/app/engine_data/`), the SPEHR metadata tables (`python/spehs/spehs/data/spehr/`, `apps/teaching/app/spehs/data/spehr/`), and the documents (`README.md`, `STUDENT-GUIDE.md`, `popsims-simulators.pdf` (the paper), and the app's Guide, help and guided examples as text) | Creative Commons Attribution-NonCommercial 4.0 International (CC BY-NC 4.0) | [`LICENSES/CC-BY-NC-4.0.txt`](LICENSES/CC-BY-NC-4.0.txt) |

## Credit

The file [`NOTICE`](NOTICE) holds the required notices. Under the PolyForm licence, anyone who
receives a copy of any part of the software must also receive them; under CC BY-NC 4.0, anyone
who shares the data or documents must credit the author. Please cite the dissertation and this
repository ([`CITATION.cff`](CITATION.cff)):

> Clark, Samuel J. (2001). *An investigation into the impact of HIV on population dynamics in
> Africa.* PhD dissertation, University of Pennsylvania. Code: <https://github.com/sinafala/popsims>

## Third-party data and software

- **World Population Prospects 2024** (United Nations, DESA, Population Division): the app's model
  fertility and mortality schedules (SVD components) and its mystery populations are derived
  from it. Licensed by the United Nations under CC BY 3.0 IGO
  (<https://creativecommons.org/licenses/by/3.0/igo/>). The app's use of it is not endorsed by the
  United Nations.
- **The packages the app uses** (Shiny, NumPy, Matplotlib, DuckDB, PyO3 and others) keep their own
  licences. The desktop program and the browser version carry them; the desktop program lists
  them with `--licenses`.
