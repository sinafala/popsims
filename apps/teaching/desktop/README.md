# popsims as a desktop program

The app of `apps/teaching/app` as a program of its own: it serves the app on a free port of
127.0.0.1 and shows it in a native window (pywebview: WebKit on macOS, Edge WebView2 on
Windows), or in the default browser when no window can be made. It runs offline, from its own
files. Students: see `STUDENT-GUIDE.md` at the top of the repository.

## Use

```text
popsims                  the app in its window; the program ends when it is closed
popsims --browser        in the default browser; ends 30 s (--grace) after the page is closed
popsims --no-window      serve only and print the address (Ctrl-C to stop)
popsims --self-test      check the program in-process: the page, a SPEHS run, the analyses
popsims --smoke-test     open the window, show every tab, report and close
popsims --licenses       the licences of the program and of every package in it
```

The log of the last start is `logs/popsims.log` in the user's data folder
(`~/Library/Application Support/popsims` on macOS, `%LOCALAPPDATA%\popsims` on Windows).
matplotlib's font cache is made at the first start (up to a minute) in the user's cache folder.

## Build

With Python 3.13 and Rust, from the repository's top folder:

```sh
python -m pip install -r requirements.txt -r apps/teaching/desktop/requirements.txt
(cd engines/rust/crates/py && maturin build --release --out dist && python -m pip install dist/*.whl)
python apps/teaching/desktop/tools/build_installer.py      # dist/ beside this README
```

`build_installer.py` writes the third-party notices, draws the icon, runs PyInstaller
(`packaging/popsims.spec`), checks what is shipped (the app's data file for file, no private
module, every macOS binary built for macOS 11 or earlier) and runs the frozen program's
self-test, then makes `popsims-<version>-macos-<arch>.dmg` on macOS, or the Windows setup
(Inno Setup, `packaging/windows/popsims.iss`) and portable zip, and `dist/build-report.json`.
On macOS, NumPy and orjson must be their macOS 11 wheels (the release workflow takes them).

**Signing on macOS.** With `APPLE_SIGN_IDENTITY` ("Developer ID Application: …" in the keychain)
every binary and the program are signed with the hardened runtime, a timestamp and
`packaging/macos/entitlements.plist`, and the `.dmg` is signed; with an App Store Connect API key
(`APPLE_API_KEY_PATH`, `APPLE_API_KEY_ID`, `APPLE_API_ISSUER`) the `.dmg` is notarized and
stapled. The release workflow (`.github/workflows/release.yml`) does this from the repository's
secrets. Windows builds are not signed.

## Tests

```sh
python -m pytest apps/teaching/desktop/tests
```
