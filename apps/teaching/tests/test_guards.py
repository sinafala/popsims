"""The app's guards against user input and failing computations (common.py), found needed by
tools/explore.py on 2026-12-04: number boxes clamped to their ranges, and effects that do not end
the session when they fail."""

import asyncio

import pytest
from shiny.types import SilentException

from common import NUMBERS, guarded, num


class Inputs:
    """Shiny's input object, as num() reads it: input[id]() gives the value."""

    def __init__(self, **values):
        self.values = values

    def __getitem__(self, k):
        return lambda: self.values.get(k)


@pytest.mark.parametrize("typed, used", [(-1, 10), (5, 10), (1000, 1000), (250.6, 251),
                                         (10**9, 200_000), (None, 1000), ("", 1000),
                                         ("abc", 1000), (float("nan"), 1000),
                                         (float("inf"), 1000)])
def test_num_clamps_and_defaults(typed, used):
    assert num(Inputs(n0=typed), "n0") == used


def test_every_box_has_a_sensible_range():
    for k, (lo, hi, default, step) in NUMBERS.items():
        assert lo <= default <= hi and step > 0, k
    assert num(Inputs(seed=-5), "seed") == 0       # a negative seed ended the session


def test_guarded_effects_survive_errors_but_not_silence(capsys):
    @guarded
    def fails():
        raise ValueError("the database breaks its metadata's rules")

    @guarded
    async def fails_async():
        raise ValueError("async too")

    @guarded
    def silent():
        raise SilentException()

    assert fails() is None and asyncio.run(fails_async()) is None
    err = capsys.readouterr().err
    assert "guarded effect fails: ValueError" in err and "Traceback" in err
    assert "async too" in err
    with pytest.raises(SilentException):
        silent()


def test_a_database_too_large_is_refused_with_its_size():
    """A SPEHR database is built whole in memory: above the limit the app offers a note in
    place of the download button (review 2026-12-06: the largest sizes took 7 to 11 GB)."""
    import common
    # the default SPEHS run and the default projection are well inside the limit
    assert common.database_refused(43_000, "") is None
    assert common.database_refused(252_000, "") is None
    # the largest SPEHS run (8 copies, 60 years: 2.0 million person-years) is not
    note = common.database_refused(2_020_000, "Use fewer copies.")
    text = str(note)
    assert "too large" in text and "2,020,000 person-years" in text and "Use fewer copies." in text
    assert common.database_gb(2_020_000) > common.DB_LIMIT_GB >= common.database_gb(252_000)
    # the sizes allowed here (a desktop run from the source: not a browser)
    assert not common.IN_BROWSER and common.NUMBERS["n0"][1] == 200_000
    assert common.NUMBERS["ps_years"][1] == 60 and common.PS_SCALE_MAX == 8
