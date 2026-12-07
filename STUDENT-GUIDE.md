# popsims: getting started

popsims is an app for learning how populations change and how we observe them. Use it in your
browser, or install it on a Mac or Windows computer. Both are the same app. **On Windows, the
browser version is the easiest way in;** the Windows program is there too, if you would rather
install it.

## In your browser (nothing to install)

Open **<https://sinafala.github.io/popsims/>** in Chrome, Edge, Firefox or Safari, on a laptop or
desktop. The first start takes a minute or two while the app loads; later starts are faster. The
app runs inside your browser: nothing you do is sent anywhere.

## On a Mac

1. Find your Mac's chip: Apple menu › **About This Mac**. "Chip: Apple M…" is Apple silicon;
   "Processor: … Intel …" is Intel. popsims needs macOS 11 (Big Sur) or later.
2. Go to **<https://github.com/sinafala/popsims/releases/latest>** and download
   `popsims-…-macos-arm64.dmg` (Apple silicon) or `popsims-…-macos-x86_64.dmg` (Intel).
3. Open the `.dmg` and drag **popsims** into **Applications**.
4. Open popsims from Applications (or Launchpad). The first start takes up to a minute; later
   starts take a few seconds. If macOS asks whether to open an app downloaded from the
   internet, click **Open**.

## On Windows (10 or 11, 64-bit)

We suggest the browser version on Windows: it is the same app, with nothing to install and no
security warnings. The Windows program is available too. It runs without the internet, but it
is not yet signed, so Windows warns about it once, and some computers block it.

1. Go to **<https://github.com/sinafala/popsims/releases/latest>** and download
   `popsims-…-windows-x64-setup.exe`. If your browser warns that the file "isn't commonly
   downloaded", keep it (in Edge: **···** › **Keep**, then **Show more** › **Keep anyway**).
2. Run it. Windows may say "Windows protected your PC": click **More info**, then
   **Run anyway**. It installs for you alone (no administrator password).
3. Start **popsims** from the Start menu. The first start takes up to a minute.

No installation allowed? Download `popsims-…-windows-x64.zip` instead, unzip it anywhere, and run
`popsims\popsims.exe`.

If Windows says **"Smart App Control blocked"** popsims (on some new Windows 11 computers), there
is no way to run it: use the browser version. Likewise if your antivirus program removes it, or
a computer managed by your university or employer refuses it.

## First steps

- Every tab has a green **▶ Guided example** button. Start with the one on the **Fertility**
  tab, then go through the tabs from left to right. **Next** and **Back** move through a
  guide; **Leave the guide** keeps its settings so you can explore from there.
- Every tab has a **Help** panel under its title: what the tab does, how to use it, how to read
  it, and its limits. **About** explains the models.
- A guided example changes the settings on its tab and the input tabs. To start afresh, reload
  the page (browser) or restart the program.

## If something goes wrong

- The program can't open a window: it opens the app in your web browser instead.
- It stops or shows an error: close it and start it again. Tell your instructor what you were
  doing, and send the log file: on a Mac `~/Library/Application Support/popsims/logs/popsims.log`
  (in Finder: Go › Go to Folder…), on Windows `%LOCALAPPDATA%\popsims\logs\popsims.log` (paste
  it into File Explorer's address bar).
- Downloads: a table arrives as a small zip holding the CSV and a `README.txt`, which gives
  the settings and seed that made it and what each column means. Keep them together.
- To remove popsims: on a Mac, drag it from Applications to the Bin; on Windows, use
  Settings › Apps. The program also keeps a log and small caches (a few megabytes). To remove
  them too, on a Mac delete these folders if they exist (in Finder: Go › Go to Folder…):
  `~/Library/Application Support/popsims`, `~/Library/Caches/popsims`,
  `~/Library/Caches/net.samclark.popsims` and `~/Library/WebKit/net.samclark.popsims`. On
  Windows the uninstaller removes `%LOCALAPPDATA%\popsims`.
