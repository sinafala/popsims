---
title: "Vendored files of the desktop program"
author: "Samuel J. Clark"
date: 2026-12-07
date-format: "long"
---

Files the desktop program carries so that it works without the internet. They are not the
project's own work; each keeps its licence.

| File | What | From | SHA-256 |
|---|---|---|---|
| `plotly-2.35.2.min.js` | Plotly.js 2.35.2 (the rotatable 3D views), MIT | `https://cdn.plot.ly/plotly-2.35.2.min.js`, identical to npm `plotly.js-dist-min@2.35.2` | `6d21266ce1bd7d9e5ab4e115989c70c20de0382fd973a8f26ab58619eba4d603` |
| `plotly-LICENSE.txt` | Its licence | the `v2.35.2` tag of `plotly/plotly.js` | |
| `plotly.min.js.LICENSE.txt` | The notices of the libraries bundled in it | npm `plotly.js@2.35.2`, `dist/` | |

The packaging (`packaging/popsims.spec`) puts the script in the program's `www/` folder, and the
app (`app/common.py`) uses it when it is there. The browser version and a run from the source
load the same version from Plotly's CDN, so the browser build stays small.
