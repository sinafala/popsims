"""The frozen program's entry point (PyInstaller): the `popsims` command."""

import multiprocessing

from popsims_desktop.launcher import main

if __name__ == "__main__":
    # a frozen program must hand any worker process it starts back to multiprocessing first
    multiprocessing.freeze_support()
    raise SystemExit(main())
