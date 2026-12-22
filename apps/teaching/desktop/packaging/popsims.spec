# PyInstaller spec of the popsims desktop program: one folder (a .app bundle on macOS) holding
# Python, the packages the program imports, the app's modules and its data.
#
# Run it through tools/build_installer.py (apps/teaching/desktop), which first writes the
# third-party notices, the icon and matplotlib's font list and passes their paths in
# POPSIMS_NOTICES, POPSIMS_ICON and POPSIMS_FONTS, and on macOS the signing identity in POPSIMS_SIGN_IDENTITY (empty: unsigned).
#
# - The app's modules (apps/teaching/app/*.py) are top-level modules of the program, found on
#   `pathex` and named in `hiddenimports` (the launcher imports `app` by name at run time);
#   popsims/ is the package they share with the API.
# - Their data go beside them, where they look for it: engine_data/ (spehs_rust.py),
#   spehs/data/spehr/ (the SPEHR metadata, spehs/spehr.py) and www/ (Plotly, common.py; the
#   paper, guide.py).
# - Shiny and htmltools are data folders read at run time (the page's JavaScript and CSS);
#   uvicorn picks its protocol modules by name, and matplotlib its backends.
# - Tk, the test tools and the build tools are left out.

import os
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules, copy_metadata

HERE = Path(SPECPATH)
DESKTOP = HERE.parent
APP = DESKTOP.parent / "app"
# the licences: at the top of the public repository; here, in apps/teaching/release
TOP = next(d for d in (DESKTOP.parents[2], DESKTOP.parent / "release")
           if (d / "LICENSE.md").is_file())
sys.path.insert(0, str(DESKTOP / "src"))
import popsims_desktop  # noqa: E402

NAME = "popsims"
VERSION = popsims_desktop.__version__
NOTICES = Path(os.environ["POPSIMS_NOTICES"])
ICON = os.environ.get("POPSIMS_ICON") or None
SIGN = os.environ.get("POPSIMS_SIGN_IDENTITY") or None

app_modules = sorted(p.stem for p in APP.glob("*.py"))
# the package the app shares with the API (popsims/); its data files go with it
app_modules += ["popsims"] + ["popsims." + p.stem for p in sorted((APP / "popsims").glob("*.py"))
                              if p.stem != "__init__"]
spehs_modules = ["spehs." + m for m in ("hdss", "history", "output", "population", "spehr",
                                        "spehr_sql", "study")]

datas = []
datas += [(str(APP / "engine_data"), "engine_data")]
datas += [(str(p), "popsims") for p in sorted((APP / "popsims").glob("*.json"))]
datas += [(str(APP / "spehs" / "data" / "spehr"), "spehs/data/spehr")]
# Plotly, for the 3D views without the internet (vendor/README.md): app/common.py looks in www/
datas += [(str(DESKTOP / "vendor" / "plotly-2.35.2.min.js"), "www")]
# the paper the Guide links to (docs/simulators; `make paper` puts it in the app's www/)
datas += [(str(APP / "www" / "popsims-simulators.pdf"), "www")]
datas += [(str(TOP / name), "popsims_resources") for name in ("LICENSE.md", "NOTICE")
          if (TOP / name).is_file()]
if (TOP / "LICENSES").is_dir():
    datas += [(str(TOP / "LICENSES"), "popsims_resources/LICENSES")]
datas += [(str(NOTICES), "popsims_resources")]
# matplotlib's list of its own fonts (popsims_desktop/fonts.py): no start looks at the computer's
datas += [(os.environ["POPSIMS_FONTS"], "popsims_resources")]
datas += collect_data_files("shiny")
datas += collect_data_files("htmltools")
datas += collect_data_files("shinychat")       # imported by shiny.ui
datas += copy_metadata("shiny")

hiddenimports = app_modules + ["spehs"] + spehs_modules + ["spehs_rs"]
hiddenimports += collect_submodules("uvicorn")
hiddenimports += ["matplotlib.backends.backend_agg", "matplotlib.backends.backend_pdf",
                  "matplotlib.backends.backend_svg"]

excludes = ["tkinter", "_tkinter", "IPython", "pytest", "_pytest", "PyInstaller", "PyQt5",
            "PyQt6", "PySide2", "PySide6", "qtpy", "gi", "shinylive", "maturin"]

a = Analysis(
    [str(HERE / "entry.py")],
    pathex=[str(APP), str(DESKTOP / "src")],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
    optimize=0,
)
a.datas = [d for d in a.datas if "tests" not in Path(d[0]).parts]
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name=NAME,
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=SIGN,
    entitlements_file=str(HERE / "macos" / "entitlements.plist") if SIGN else None,
    icon=ICON,
)
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name=NAME)

if sys.platform == "darwin":
    app = BUNDLE(
        coll,
        name=f"{NAME}.app",
        icon=ICON,
        bundle_identifier="net.samclark.popsims",
        version=VERSION,
        codesign_identity=SIGN,
        entitlements_file=str(HERE / "macos" / "entitlements.plist") if SIGN else None,
        info_plist={
            "CFBundleName": NAME,
            "CFBundleDisplayName": NAME,
            "CFBundleShortVersionString": VERSION,
            "CFBundleVersion": VERSION,
            "NSHighResolutionCapable": True,
            "LSMinimumSystemVersion": "11.0",
            "LSApplicationCategoryType": "public.app-category.education",
            "NSHumanReadableCopyright": ("Copyright Samuel J. Clark. Code: PolyForm "
                                         "Noncommercial 1.0.0; data and documents: CC BY-NC 4.0."),
        },
    )
