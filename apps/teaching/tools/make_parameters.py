"""Write app/popsims/parameters.json: the app's inputs, their ranges, choices, starting values and
labels, read from its page. The API (popsims/api.py) uses the file, so it needs neither Shiny nor
the page. `make parameters` runs this; tests/test_api.py fails when the page has changed since.

    ~/.venvs/ccpm-teach/bin/python tools/make_parameters.py"""

import dataclasses
import json
import pathlib
import sys

APP = pathlib.Path(__file__).resolve().parents[1] / "app"
FILE = APP / "popsims" / "parameters.json"


def text(page):
    """The file's text, from the app's page (page_inputs.Page)."""
    blank = {f.name: f.default if f.default is not dataclasses.MISSING else f.default_factory()
             for f in dataclasses.fields(next(iter(page.inputs.values()))) if f.name != "kind"}
    inputs = {i: {k: v for k, v in dataclasses.asdict(x).items()
                  if k not in blank or v != blank[k]}
              for i, x in page.inputs.items() if x.kind != "action"}
    rows = ",\n".join(f"  {json.dumps(i)}: {json.dumps(x, ensure_ascii=False)}"
                      for i, x in inputs.items())
    names = json.dumps(page.names, indent=1, ensure_ascii=False)
    return f'{{"inputs": {{\n{rows}\n}},\n"names": {names}}}\n'


if __name__ == "__main__":
    sys.path.insert(0, str(APP))
    import app
    FILE.write_text(text(app.PAGE), encoding="utf-8")
    print(f"wrote {FILE.name}: {len(app.PAGE.inputs)} inputs on the page")
