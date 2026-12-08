"""matplotlib's list of fonts in the frozen program: its own, ready-made.

At its first import matplotlib looks at every font on the computer and keeps the list in its
cache folder (`fontlist-v<version>.json`); on a Mac with many fonts that takes 15 to 20 seconds.
The app draws with matplotlib's own font only (DejaVu Sans, the default), so the program carries
a list of matplotlib's own fonts, written when the program is built (`write`), and puts it in
the cache folder before matplotlib is imported (`install`): no start looks at the computer's
fonts. matplotlib writes its own fonts' paths relative to its data folder, so the list holds
wherever the program is installed.

Until version 1.1.0 the frozen program made the full list at every start: PyInstaller's
start-up hook points MPLCONFIGDIR at a temporary folder, which paths.prepare did not replace."""

import copy
import shutil
from pathlib import Path


def _own(entry, data):
    try:
        Path(entry.fname).relative_to(data)
        return True
    except ValueError:
        return False


def write(folder):
    """Write the list of matplotlib's own fonts to `folder` (when the program is built; this
    imports matplotlib.font_manager, which may make the full list first). Returns the file."""
    import matplotlib as mpl
    from matplotlib import font_manager as fm

    data = mpl.get_data_path()
    own = copy.copy(fm.fontManager)
    own.ttflist = [e for e in fm.fontManager.ttflist if _own(e, data)]
    own.afmlist = [e for e in fm.fontManager.afmlist if _own(e, data)]
    if not any(e.name == "DejaVu Sans" for e in own.ttflist):
        raise RuntimeError("matplotlib's own fonts were not found in its font list")
    path = Path(folder) / f"fontlist-v{fm.FontManager.__version__}.json"
    fm.json_dump(own, path)
    return path


def install(resources, cache):
    """Copy the program's font lists (`resources`/fontlist-*.json) into matplotlib's cache folder,
    unless the same file is already there. Call before matplotlib is imported. Returns the
    names copied."""
    copied = []
    for src in sorted(Path(resources).glob("fontlist-*.json")):
        dst = Path(cache) / src.name
        if not dst.is_file() or dst.read_bytes() != src.read_bytes():
            shutil.copyfile(src, dst)
            copied.append(src.name)
    return copied


def all_own():
    """True when every font matplotlib knows is one of its own (the self-test: the list above
    was used, and the computer's fonts were not looked at)."""
    import matplotlib as mpl
    from matplotlib import font_manager as fm

    data = mpl.get_data_path()
    return all(_own(e, data) for e in fm.fontManager.ttflist + fm.fontManager.afmlist)
