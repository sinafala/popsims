"""The licences of the program and of every third-party package it runs with.

`runtime_distributions` follows the requirements of the program's direct dependencies (`TOPS`)
through the installed packages' metadata, with the markers that apply on this computer, so that
the list is what the program runs with, not what else is in the environment (the build tools).
`third_party_text` writes, for each package, its name, version, licence and home page and the
full text of every licence and notice file it ships, then the licence of Python itself.

The installers carry that text as THIRD-PARTY-NOTICES.txt (made in the build environment by
tools/build_installer.py, since a frozen program has no package metadata); `popsims --licenses`
prints the program's licence and that text, or makes the text from the environment."""

from __future__ import annotations

import importlib.metadata as md
import re
import sys
import sysconfig
from pathlib import Path

from packaging.markers import default_environment
from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

from . import paths

# the program's direct dependencies (requirements.txt and the desktop's own); spehs_rs is
# popsims' own Rust extension, built from engines/rust
TOPS = ("shiny", "numpy", "matplotlib", "duckdb", "uvicorn", "pywebview", "platformdirs")
MIT = """\
MIT License

Copyright (c) {author}

Permission is hereby granted, free of charge, to any person obtaining a copy of this software and
associated documentation files (the "Software"), to deal in the Software without restriction,
including without limitation the rights to use, copy, modify, merge, publish, distribute,
sublicense, and/or sell copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all copies or
substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT
NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND
NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES
OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN
CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.
"""
_LICENCE_NAME = re.compile(r"^(LICEN[CS]E|COPYING|NOTICE|AUTHORS|COPYRIGHT|PATENTS)", flags=re.IGNORECASE)


def runtime_distributions(tops=TOPS) -> list[md.Distribution]:
    """The installed distributions the program needs on this computer: ``tops`` and what they
    require, by name.

    Raises
    ------
    importlib.metadata.PackageNotFoundError if a needed package is not installed.
    """
    env = default_environment()
    found: dict[str, md.Distribution] = {}
    todo: list[tuple[str, frozenset[str]]] = [(t, frozenset()) for t in tops]
    seen: set[tuple[str, frozenset[str]]] = set()
    while todo:
        name, extras = todo.pop()
        key = (canonicalize_name(name), extras)
        if key in seen:
            continue
        seen.add(key)
        dist = md.distribution(name)
        found[canonicalize_name(name)] = dist
        for line in dist.requires or []:
            req = Requirement(line)
            if req.marker is not None:
                applies = (req.marker.evaluate({**env, "extra": ""}) or
                           any(req.marker.evaluate({**env, "extra": e}) for e in extras))
                if not applies:
                    continue
            todo.append((req.name, frozenset(req.extras)))
    return sorted(found.values(), key=lambda d: canonicalize_name(d.metadata["Name"]))


def _licence(dist: md.Distribution) -> str:
    meta = dist.metadata
    expr = meta.get("License-Expression")
    if expr:
        return expr
    classifiers = [c.split(" :: ")[-1] for c in meta.get_all("Classifier") or [] if c.startswith("License ::")]
    text = (meta.get("License") or "").strip()
    if text and "\n" not in text and len(text) < 120:
        classifiers.append(text)
    return "; ".join(dict.fromkeys(classifiers)) or "see the licence text below"


def licence_files(dist: md.Distribution) -> list[tuple[str, str]]:
    """(path in the distribution, text) of every licence and notice file ``dist`` ships."""
    declared = set(dist.metadata.get_all("License-File") or [])
    out = []
    for f in dist.files or []:
        parts = f.parts
        if len(parts) < 2 or not parts[0].endswith(".dist-info"):
            continue
        rel = "/".join(parts[1:])
        if not (parts[1] == "licenses" or _LICENCE_NAME.match(parts[-1]) or rel in declared
                or rel.removeprefix("licenses/") in declared):
            continue
        path = Path(str(dist.locate_file(f)))
        if path.is_file():
            out.append((rel, path.read_text(encoding="utf-8", errors="replace")))
    return out


def python_licence() -> tuple[str, str] | None:
    """The licence of the Python that runs the program (its ``LICENSE.txt``), if it ships one."""
    for folder in (Path(sysconfig.get_paths()["stdlib"]), Path(sys.base_prefix)):
        path = folder / "LICENSE.txt"
        if path.is_file():
            return str(path), path.read_text(encoding="utf-8", errors="replace")
    return None


def vendored() -> list[tuple[str, str]]:
    """Files the program carries that are not Python packages (apps/teaching/desktop/vendor):
    (name and licence, licence texts). Read from the source tree, when the notices are written."""
    vendor = Path(__file__).resolve().parents[2] / "vendor"
    if not (vendor / "plotly-LICENSE.txt").is_file():
        return []
    text = "\n\n".join((vendor / f).read_text(encoding="utf-8").rstrip()
                       for f in ("plotly-LICENSE.txt", "plotly.min.js.LICENSE.txt")
                       if (vendor / f).is_file())
    return [("Plotly.js 2.35.2: MIT  <https://plotly.com/javascript/>", text)]


def third_party_text(dists: list[md.Distribution] | None = None, *, extra: str = "") -> str:
    """The notices of every third-party package (module docstring), as one text."""
    dists = runtime_distributions() if dists is None else dists
    third = list(dists)
    rule = "=" * 78
    lines = ["Third-party software in the popsims desktop program", "",
             "The popsims desktop program is built from the following packages, each under its own",
             "licence (a frozen program includes the parts of them it imports). For each: its name,",
             "version, licence and home page, then the full text of the licence and notice files it",
             "ships. popsims itself is licensed separately (LICENSE.md, NOTICE, LICENSES/).", ""]
    for d in third:
        meta = d.metadata
        url = meta.get("Home-page") or next((u.split(", ", 1)[-1] for u in meta.get_all("Project-URL") or []), "")
        lines.append(f"  {meta['Name']} {d.version}: {_licence(d)}" + (f"  <{url}>" if url else ""))
    for title, _ in vendored():
        lines.append("  " + title)
    if extra:
        lines += ["", extra.rstrip()]
    for d in third:
        lines += ["", rule, f"{d.metadata['Name']} {d.version}: {_licence(d)}", rule]
        files = licence_files(d)
        if not files and "MIT" in _licence(d).split("; ")[0]:
            # The MIT licence asks that its notice go with every copy; this package ships no text
            # of it, so the standard text is given with the authors its metadata names.
            author = d.metadata.get("Author") or d.metadata.get("Author-email") or "the authors"
            lines += ["", "(No licence file is shipped in this package; the standard MIT licence text follows,",
                      "with the authors named in its metadata.)", "", MIT.format(author=author).rstrip()]
        elif not files:
            lines.append("(No licence file is shipped in this package's metadata; its licence is named above.)")
        for name, text in files:
            lines += ["", f"--- {name} ---", "", text.rstrip()]
    for title, text_ in vendored():
        lines += ["", rule, title, rule, "", text_]
    py = python_licence()
    lines += ["", rule, f"Python {sys.version.split()[0]}", rule, ""]
    lines.append(py[1].rstrip() if py else "(The Python licence file was not found in this installation.)")
    return "\n".join(lines) + "\n"


def text() -> str:
    """The program's licence, its notices and the third-party notices."""
    res = paths.resources()
    parts = []
    for name in ("LICENSE.md", "NOTICE"):
        p = res / name
        if p.is_file():
            parts.append(p.read_text(encoding="utf-8"))
    shipped = res / "THIRD-PARTY-NOTICES.txt"
    parts.append(shipped.read_text(encoding="utf-8") if shipped.is_file() else third_party_text())
    return "\n\n".join(parts)
