import pathlib
import sys

HERE = pathlib.Path(__file__).resolve()
# the app's modules, then the Python the Rust replaced (tests/reference/)
sys.path.insert(0, str(HERE.parents[1] / "app"))
sys.path.insert(1, str(HERE.parent / "reference"))
