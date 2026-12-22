"""popsims without its page: the simulators, their inputs, tables and files.

The app (app.py) and other programs run this same code. For a program, `import popsims` gives
the functions of api.py: `project`, `forecast`, `spehs`, `compare`, `names` and `Settings`; from
a terminal, `python -m popsims` (cli.py). Nothing here needs Shiny."""

_API = ("Comparison", "Forecast", "Projection", "Settings", "SettingsError", "SpehsRun",
        "Stopped", "Table", "TooLarge", "compare", "forecast", "names", "project", "spehs")
__all__ = [*_API, "__version__"]


def __getattr__(name):
    # read when first used: the app imports this package's modules and not the API
    if name in _API:
        from popsims import api
        return getattr(api, name)
    if name == "__version__":
        from popsims.provenance import VERSION
        return VERSION
    raise AttributeError(f"module 'popsims' has no attribute {name!r}")


def __dir__():
    return sorted([*globals(), *__all__])
