"""Series of a model's values over the projection (app/popsims/paths.py): the forms of a change, and
the values file the app writes and reads back."""

import numpy as np
import pytest

from popsims import paths

RANGES = {"s_tfr": (0.5, 8.0), "s_zf2": (-2.0, 2.0), "s_zf3": (-2.0, 2.0)}


def test_the_spline_is_natural_and_goes_through_its_points():
    """paths.spline: through every point, with slope and curvature continuous at the inner
    points and no curvature at the two ends (natural); two points give the straight line."""
    xs, ys = [10.0, 20.0, 35.0, 50.0], [6.0, 7.5, 3.0, 2.1]

    def s(x):
        return float(paths.spline(xs, ys, x))

    assert np.allclose(paths.spline(xs, ys, xs), ys, atol=1e-12)
    e = 1e-5
    for k in xs[1:-1]:
        assert (s(k) - s(k - e)) / e == pytest.approx((s(k + e) - s(k)) / e, abs=1e-4)
        curv = [(s(x + e) - 2 * s(x) + s(x - e)) / e ** 2 for x in (k - 4 * e, k + 4 * e)]
        assert curv[0] == pytest.approx(curv[1], abs=1e-2)
    for end, inward in ((10.0, 1), (50.0, -1)):
        h = 1e-3
        assert abs((s(end) - 2 * s(end + inward * h) + s(end + 2 * inward * h)) / h ** 2) < 1e-2
    x = np.linspace(0, 60, 61)
    np.testing.assert_allclose(paths.spline([10, 50], [6, 2.1], x),
                               np.interp(x, [10, 50], [6, 2.1]), atol=1e-12)
    # held at the ends' values outside the points
    assert s(0) == 6.0 and s(60) == 2.1


def test_a_curve_goes_through_its_knots_and_is_the_line_without_them():
    knots = ((0.25, 7.5), (0.625, 3.0))
    c = paths.curve(6.0, 2.1, 10, 50, knots, np.array([10.0, 20.0, 35.0, 50.0]))
    np.testing.assert_allclose(c, [6.0, 7.5, 3.0, 2.1], atol=1e-12)
    line = paths.series("line", 6.0, 2.1, 10, 50, 5, 12)
    assert np.array_equal(paths.series("curve", 6.0, 2.1, 10, 50, 5, 12), line)
    # kept within the range: a knot at the top, and the spline's overshoot clipped
    kn = ((0.2, 8.0), (0.5, 1.0))
    free = paths.curve(7.8, 2.0, 0, 40, kn, paths.middles(1, 40))
    assert free.max() > 8.0 and free.min() < 0.5                   # the spline overshoots
    v = paths.series("curve", 7.8, 2.0, 0, 40, 1, 40, knots=kn, lo=0.5, hi=8.0)
    assert v.max() == 8.0 and v.min() == 0.5
    # a swing: start and end the same, one knot away, and back
    sw = paths.series("curve", 3.5, 3.5, 10, 50, 5, 20, knots=((0.5, 6.0),))
    assert sw[0] == 3.5 and sw[-1] == 3.5 and 5.9 < sw.max() < 6.0   # steps at 27.5, 32.5


def test_knots_are_made_safe():
    k = paths.clean_knots([[0.5, 9], [0.51, 3], ["x", 1], [0.0, 2], [0.9, 1], [0.7, 2],
                           [float("nan"), 1]], 0.5, 8.0)
    assert k == ((paths.KNOT_GAP, 2.0), (0.5, 8.0), (0.7, 2.0))   # three, apart, in range
    assert paths.clean_knots(None, 0, 1) == () and paths.clean_knots("junk", 0, 1) == ()


def test_a_series_takes_the_line_at_each_steps_middle_year():
    v = paths.series("line", 6.0, 2.0, 10, 50, 5, 20)        # 5-year steps, 100 years
    assert len(v) == 20
    assert np.all(v[:2] == 6.0) and np.all(v[10:] == 2.0)    # before year 10, from year 50
    assert v[2] == pytest.approx(6.0 - 4.0 * (12.5 - 10) / 40)
    one = paths.series("line", 6.0, 2.0, 10, 50, 1, 100)
    assert one[30] == pytest.approx(6.0 - 4.0 * (30.5 - 10) / 40)
    # the same years: a jump there
    jump = paths.series("line", 6.0, 2.0, 20, 20, 5, 8)
    assert list(jump) == [6.0] * 4 + [2.0] * 4
    # nothing to change: the same value at every step, exactly
    assert np.all(paths.series("line", 3.5, 3.5, 10, 50, 5, 20) == 3.5)
    assert np.all(paths.series("curve", 3.5, 3.5, 10, 50, 5, 20) == 3.5)


def test_the_values_file_is_read_back_as_it_was_written():
    vals = {"s_tfr": paths.series("line", 6.0, 2.1, 10, 50, 5, 20),
            "s_zf2": paths.series("curve", -1.0, 1.5, 0, 100, 5, 20, knots=((0.3, 1.0),)),
            "s_zf3": np.full(20, 0.3)}
    text = paths.values_csv("fx", 5, vals)
    assert text.splitlines()[0] == "year,tfr,timing,spread"
    assert text.splitlines()[1].startswith("0,") and len(text.splitlines()) == 21
    back = paths.read_values(text, "fx", 5, 20, RANGES)
    for i in vals:
        np.testing.assert_allclose(back[i], vals[i], rtol=1e-5)


def test_a_rows_values_hold_until_the_next_rows():
    text = "year,tfr\n0,6\n20,4\n40,2.1\n"
    five = paths.read_values(text, "fx", 5, 12, RANGES)
    assert set(five) == {"s_tfr"}                            # timing and spread: the sliders'
    assert list(five["s_tfr"]) == [6] * 4 + [4] * 4 + [2.1] * 4
    one = paths.read_values(text, "fx", 1, 60, RANGES)       # the same file, 1-year steps
    assert list(one["s_tfr"][[0, 19, 20, 39, 40, 59]]) == [6, 6, 4, 4, 2.1, 2.1]
    # semicolons and decimal commas
    semi = paths.read_values("year;tfr\n0;6,5\n10;2,1\n", "fx", 5, 4, RANGES)
    assert list(semi["s_tfr"]) == [6.5, 6.5, 2.1, 2.1]


@pytest.mark.parametrize("text, says", [
    ("", "no rows"),
    ("age,fx\n0,1\n", "column year"),
    ("year,level\n0,1\n", "none of this page's columns"),
    ("year,tfr\n5,3\n", "first row's year must be 0"),
    ("year,tfr\n0,3\n10,3\n10,2\n", "years must increase"),
    ("year,tfr\n0,3\n10,abc\n", "row 2, column tfr: 'abc' is not a number"),
    ("year,tfr\n0,3\n10,\n", "row 2, column tfr: the cell is empty"),
    ("year,tfr\n0,3\n10,9.5\n", "row 2, column tfr: 9.5 is outside the model's range, 0.5 to 8"),
])
def test_a_values_file_with_a_fault_says_where(text, says):
    with pytest.raises(ValueError, match=says.replace("(", r"\(").replace(")", r"\)")):
        paths.read_values(text, "fx", 5, 10, RANGES)
