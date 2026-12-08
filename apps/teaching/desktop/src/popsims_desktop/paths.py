"""Where the program's files are, and the settings that must come before the app is imported.

From the source, the app is the repository's `apps/teaching/app`; in the frozen program
(PyInstaller) its modules are inside the program and its data beside them, in `sys._MEIPASS`
(packaging/popsims.spec). The user's folders: the log (`<data folder>/logs`) and matplotlib's
cache (`<cache folder>/matplotlib`), made at the first start; in the frozen program the cache
holds the program's own list of fonts (fonts.py)."""

import os
import sys
from pathlib import Path

import platformdirs

NAME = "popsims"
FROZEN = getattr(sys, "frozen", False)
HERE = Path(__file__).resolve().parent


def app_dir():
    """The folder of the app's modules (from the source: apps/teaching/app)."""
    if FROZEN:
        return Path(sys._MEIPASS)
    return HERE.parents[2] / "app"


def resources():
    """The program's own files: the licences (in the frozen program; from the source, the
    repository's top folder)."""
    if FROZEN:
        return Path(sys._MEIPASS) / "popsims_resources"
    top = HERE.parents[4]            # the public repository's top folder, or this repository's
    return top if (top / "LICENSE.md").is_file() else HERE.parents[2] / "release"


def data_dir(override=None):
    return Path(override) if override else Path(platformdirs.user_data_dir(NAME, appauthor=False))


def prepare(data=None):
    """Point matplotlib at a cache of its own and draw to memory only, and make the app
    importable. Call before importing the app."""
    os.environ.setdefault("MPLBACKEND", "Agg")
    cache = Path(platformdirs.user_cache_dir(NAME, appauthor=False)) / "matplotlib"
    cache.mkdir(parents=True, exist_ok=True)
    if FROZEN:
        # PyInstaller's start-up hook has already pointed MPLCONFIGDIR at a temporary folder,
        # deleted at exit, so that every start made matplotlib's font list again (15 to 20 s).
        # The program keeps its own folder, with its own ready-made list (fonts.py).
        from . import fonts
        os.environ["MPLCONFIGDIR"] = str(cache)
        fonts.install(resources(), cache)
    else:
        os.environ.setdefault("MPLCONFIGDIR", str(cache))
    folder = str(app_dir())
    if folder not in sys.path:
        sys.path.insert(0, folder)
    return data_dir(data)
