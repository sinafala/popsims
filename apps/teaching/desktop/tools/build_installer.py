"""Build the desktop program and its installer on the system this runs on.

    python tools/build_installer.py [--out dist]        (from apps/teaching/desktop)

0. Refuses to build if the Rust engine installed here (spehs_rs) is older than its source: the
   program ships the installed one, whatever the source says.
1. Writes the third-party notices (popsims_desktop.notices) and matplotlib's list of its own
   fonts (popsims_desktop.fonts), and draws the icon (PNG, and the .icns or .ico the system
   needs).
2. Runs PyInstaller (packaging/popsims.spec): dist/popsims.app on macOS, dist/popsims/ elsewhere.
3. Checks what is shipped: the engine data and the SPEHR metadata are the app's, file for file;
   no file of the private development repository is in it (the same deny-list as the public
   tree's build); and the frozen program passes its own self-test.
4. Makes the installer:
   - macOS: popsims-<version>-macos-<arch>.dmg. With APPLE_SIGN_IDENTITY set ("Developer ID
     Application: …", in the keychain), every binary of the program and the program itself are
     signed with the hardened runtime, a timestamp and the entitlements, the .dmg is signed, and, with the notary's credentials (an App
     Store Connect API key: APPLE_API_KEY_PATH, APPLE_API_KEY_ID and APPLE_API_ISSUER; or an Apple
     ID with an app-specific password: APPLE_ID, APPLE_APP_PASSWORD and APPLE_TEAM_ID; or, on a
     Mac of one's own, a profile stored by `xcrun notarytool store-credentials`:
     APPLE_NOTARY_PROFILE), it is notarized and stapled. Without them the .dmg is unsigned.
   - Windows: popsims-<version>-windows-x64-setup.exe (Inno Setup, packaging/windows/popsims.iss;
     ISCC on the PATH or in its usual folder) and the portable popsims-<version>-windows-x64.zip.
5. Writes dist/build-report.json: what was built, its size, the self-test's report, and the
   SHA-256 of each installer."""

import argparse
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]               # apps/teaching/desktop
APP = HERE.parent / "app"
sys.path.insert(0, str(HERE / "src"))
import popsims_desktop  # noqa: E402
from popsims_desktop import fonts, notices  # noqa: E402

VERSION = popsims_desktop.__version__
PAPER = "popsims-simulators.pdf"
FORBIDDEN_NAMES = {"monthly.py", "continuous.py", "params.py", "run.py", "init.py",
                   "compare.py", "cli.py"}


def run(*cmd, **kw):
    print("+", " ".join(str(c) for c in cmd), flush=True)
    return subprocess.run([str(c) for c in cmd], check=True, **kw)


def arch():
    m = platform.machine().lower()
    return {"arm64": "arm64", "aarch64": "arm64", "x86_64": "x86_64", "amd64": "x64"}.get(m, m)


def icon(build):
    """A placeholder icon: a population pyramid (women orange, men blue) on a light square."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from PIL import Image

    png = build / "popsims.png"
    fig = plt.figure(figsize=(4, 4), dpi=256)
    ax = fig.add_axes([0, 0, 1, 1])
    ax.add_patch(plt.matplotlib.patches.FancyBboxPatch(
        (0.04, 0.04), 0.92, 0.92, boxstyle="round,pad=0,rounding_size=0.18",
        transform=ax.transAxes, color="#f8fafc", ec="#cbd5e1", lw=6))
    n = 9
    for i in range(n):
        w = 0.36 * (1 - i / n) ** 0.8 + 0.03
        y = 0.16 + i * 0.075
        ax.add_patch(plt.Rectangle((0.5 - w, y), w - 0.01, 0.06, color="#1d4ed8"))
        ax.add_patch(plt.Rectangle((0.51, y), w - 0.01, 0.06, color="#c2410c"))
    ax.set_xlim(0, 1)
    ax.set_ylim(0, 1)
    ax.axis("off")
    fig.savefig(png, transparent=True)
    plt.close(fig)
    img = Image.open(png).convert("RGBA")
    if sys.platform == "darwin":
        out = build / "popsims.icns"
        img.save(out)
    else:
        out = build / "popsims.ico"
        img.save(out, sizes=[(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    return out


def check(folder, resources):
    """What is shipped (module docstring, step 3); returns problems."""
    problems = []
    for p in folder.rglob("*"):
        if p.name in FORBIDDEN_NAMES and "spehs" in p.parts:
            problems.append(f"a private module is shipped: {p}")
        # the one document the program carries is the paper the Guide links to
        if p.suffix in (".pdf", ".accdb", ".mdb") and "mpl-data" not in p.parts \
                and (p.parent.name, p.name) != ("www", PAPER):
            problems.append(f"a document or database is shipped: {p}")
    for src_dir, name in ((APP / "engine_data", "engine_data"),
                          (APP / "spehs" / "data" / "spehr", "spehs/data/spehr")):
        found = [p for p in resources.rglob(name) if p.is_dir()]
        if not found:
            problems.append(f"{name} is missing")
            continue
        for f in src_dir.rglob("*"):
            if f.is_file() and "__pycache__" not in f.parts:
                g = found[0] / f.relative_to(src_dir)
                if not g.is_file() or g.read_bytes() != f.read_bytes():
                    problems.append(f"{name}: {f.relative_to(src_dir)} differs or is missing")
    return problems


def engine_is_current():
    """Stop if the installed Rust engine is older than its source (found 2026-12-08: a program
    built with the engine of the day before, because only the app's environment had been
    rebuilt). The program ships the engine this Python imports, not the one in engines/rust."""
    import spehs_rs
    rust = HERE.parents[2] / "engines" / "rust"
    built = max(p.stat().st_mtime for p in Path(spehs_rs.__file__).parent.iterdir()
                if p.suffix in (".so", ".pyd", ".dylib"))
    newer = sorted(str(p.relative_to(rust)) for p in rust.rglob("*")
                   if p.is_file() and "target" not in p.relative_to(rust).parts
                   and (p.suffix == ".rs" or p.name == "Cargo.toml")
                   and p.stat().st_mtime > built)
    if newer:
        raise SystemExit(
            "the Rust engine installed in this Python is older than its source ("
            + ", ".join(newer[:5]) + (", ..." if len(newer) > 5 else "")
            + "): build and install it first (README, Build: maturin build --release in "
            "engines/rust/crates/py, then install the wheel)")


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def macho(path):
    """Whether `path` is a Mach-O binary (an executable, a library or an extension module)."""
    with open(path, "rb") as f:
        head = f.read(4)
    return head in (b"\xcf\xfa\xed\xfe", b"\xce\xfa\xed\xfe", b"\xca\xfe\xba\xbe",
                    b"\xbe\xba\xfe\xca")


MIN_MACOS = (11, 0)            # packaging/popsims.spec: LSMinimumSystemVersion


def min_macos(app):
    """The newest macOS any binary of the bundle needs: (version, [files needing it])."""
    worst, files = (0, 0), []
    for p in app.rglob("*"):
        if not p.is_file() or p.is_symlink() or not macho(p):
            continue
        out = subprocess.run(["otool", "-l", str(p)], capture_output=True, text=True).stdout
        # the deployment target: LC_BUILD_VERSION's minos, or LC_VERSION_MIN_MACOSX's version
        found = re.findall(r"cmd LC_BUILD_VERSION\n.*?\n\s*minos (\d+)\.(\d+)", out, re.S)
        found += re.findall(r"cmd LC_VERSION_MIN_MACOSX\n.*?\n\s*version (\d+)\.(\d+)", out,
                            re.S)
        for v in {(int(a), int(b)) for a, b in found}:
            if v > worst:
                worst, files = v, [p.name]
            elif v == worst:
                files.append(p.name)
    return worst, sorted(set(files))


def sign_app(app, identity):
    """Sign every Mach-O file in the bundle, deepest first, then the bundle, with the hardened
    runtime, a secure timestamp and the entitlements (what notarization requires)."""
    ent = HERE / "packaging" / "macos" / "entitlements.plist"
    files = [p for p in app.rglob("*") if p.is_file() and not p.is_symlink() and macho(p)]
    files.sort(key=lambda p: len(p.parts), reverse=True)
    for f in files:
        run("codesign", "--force", "--timestamp", "--options", "runtime", "--entitlements", ent,
            "--sign", identity, f, stdout=subprocess.DEVNULL)
    run("codesign", "--force", "--timestamp", "--options", "runtime", "--entitlements", ent,
        "--sign", identity, app)
    run("codesign", "--verify", "--deep", "--strict", "--verbose=2", app)
    return len(files)


def sign_and_notarize_macos(app, dmg):
    identity = os.environ.get("APPLE_SIGN_IDENTITY")
    if not identity:
        return {"signed": False, "notarized": False}
    run("codesign", "--force", "--timestamp", "--sign", identity, dmg)
    key, kid, issuer = (os.environ.get(k) for k in
                        ("APPLE_API_KEY_PATH", "APPLE_API_KEY_ID", "APPLE_API_ISSUER"))
    apple_id, password, team = (os.environ.get(k) for k in
                                ("APPLE_ID", "APPLE_APP_PASSWORD", "APPLE_TEAM_ID"))
    profile = os.environ.get("APPLE_NOTARY_PROFILE")
    if profile:                             # a profile in the keychain (notarytool
        auth = ["--keychain-profile", profile]  # store-credentials): on a Mac of one's own
    elif key and kid and issuer:            # an App Store Connect API key
        auth = ["--key", key, "--key-id", kid, "--issuer", issuer]
    elif apple_id and password and team:    # or an Apple ID with an app-specific password
        auth = ["--apple-id", apple_id, "--password", password, "--team-id", team]
    else:
        return {"signed": True, "notarized": False}
    print("+ xcrun notarytool submit (credentials not shown)", flush=True)
    subprocess.run(["xcrun", "notarytool", "submit", str(dmg), *auth, "--wait", "--timeout",
                    "1h"], check=True)
    run("xcrun", "stapler", "staple", dmg)
    run("xcrun", "stapler", "validate", dmg)
    run("spctl", "--assess", "--type", "open", "--context", "context:primary-signature",
        "--verbose=2", dmg)
    return {"signed": True, "notarized": True}


def iscc():
    found = shutil.which("ISCC") or shutil.which("iscc")
    if found:
        return found
    for base in (os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramFiles")):
        if base and (Path(base) / "Inno Setup 6" / "ISCC.exe").is_file():
            return str(Path(base) / "Inno Setup 6" / "ISCC.exe")
    raise SystemExit("Inno Setup's ISCC was not found")


def main():
    a = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    a.add_argument("--out", type=Path, default=HERE / "dist")
    args = a.parse_args()
    engine_is_current()
    out, build = args.out.resolve(), (HERE / "build").resolve()
    shutil.rmtree(build, ignore_errors=True)
    build.mkdir(parents=True, exist_ok=True)       # Finder may write a .DS_Store meanwhile
    out.mkdir(parents=True, exist_ok=True)
    notice_file = build / "THIRD-PARTY-NOTICES.txt"
    notice_file.write_text(notices.third_party_text(), encoding="utf-8")
    # PyInstaller signs ad hoc only; sign_app signs the bundle with the Developer ID afterwards
    env = dict(os.environ, POPSIMS_NOTICES=str(notice_file), POPSIMS_ICON=str(icon(build)),
               POPSIMS_FONTS=str(fonts.write(build)), POPSIMS_SIGN_IDENTITY="")
    run(sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--distpath", out,
        "--workpath", build / "pyinstaller", HERE / "packaging" / "popsims.spec", env=env)
    a_ = arch()
    report = {"version": VERSION, "platform": sys.platform, "arch": a_,
              "python": sys.version.split()[0]}
    if sys.platform == "darwin":
        app = out / "popsims.app"
        exe = app / "Contents" / "MacOS" / "popsims"
        resources = app / "Contents" / "Frameworks"
        shipped = app
    else:
        app = out / "popsims"
        exe = app / ("popsims.exe" if sys.platform == "win32" else "popsims")
        resources = app / "_internal"
        shipped = app
    problems = check(shipped, resources)
    if sys.platform == "darwin":
        need, files = min_macos(app)
        report["min_macos"] = f"{need[0]}.{need[1]}"
        if need > MIN_MACOS:
            problems.append(f"needs macOS {need[0]}.{need[1]}, newer than "
                            f"{MIN_MACOS[0]}.{MIN_MACOS[1]}: {', '.join(files[:8])}")
        # signed before the self-test, so that it tests the program as shipped (the hardened
        # runtime can stop a frozen program loading its own libraries)
        identity = os.environ.get("APPLE_SIGN_IDENTITY")
        if identity:
            report["signed_binaries"] = sign_app(app, identity)
    selftest = build / "selftest.json"
    r = subprocess.run([str(exe), "--self-test", "--report", str(selftest), "--data-dir",
                        str(build / "data")], capture_output=True, text=True, timeout=900)
    report["self_test"] = json.loads(selftest.read_text()) if selftest.is_file() else {
        "error": (r.stdout + r.stderr)[-2000:]}
    if not report["self_test"].get("passed"):
        problems.append("the frozen program's self-test failed")
    if report["self_test"].get("app_import_s", 0) > 10:
        problems.append("the frozen program took more than 10 s to import the app")
    report["size_mb"] = round(sum(p.stat().st_size for p in shipped.rglob("*") if p.is_file())
                              / 2**20, 1)
    installers = []
    if sys.platform == "darwin":
        dmg = out / f"popsims-{VERSION}-macos-{a_}.dmg"
        dmg.unlink(missing_ok=True)
        stage = build / "dmg"
        stage.mkdir()
        run("ditto", app, stage / "popsims.app")
        os.symlink("/Applications", stage / "Applications")
        run("hdiutil", "create", "-volname", f"popsims {VERSION}", "-srcfolder", stage,
            "-ov", "-format", "UDZO", dmg)
        report |= sign_and_notarize_macos(app, dmg)
        installers.append(dmg)
    elif sys.platform == "win32":
        run(iscc(), f"/DAppVersion={VERSION}", f"/DSourceDir={app}", f"/DOutputDir={out}",
            f"/DIconFile={env['POPSIMS_ICON']}", f"/DArch={a_}",
            HERE / "packaging" / "windows" / "popsims.iss")
        installers.append(out / f"popsims-{VERSION}-windows-{a_}-setup.exe")
        z = out / f"popsims-{VERSION}-windows-{a_}.zip"
        with zipfile.ZipFile(z, "w", zipfile.ZIP_DEFLATED) as f:
            for p in app.rglob("*"):
                f.write(p, Path("popsims") / p.relative_to(app))
        installers.append(z)
    report["installers"] = {p.name: {"sha256": sha(p), "mb": round(p.stat().st_size / 2**20, 1)}
                            for p in installers}
    report["problems"] = problems
    (out / "build-report.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
    print(json.dumps(report, indent=1))
    if problems:
        raise SystemExit(f"{len(problems)} problems")


if __name__ == "__main__":
    main()
