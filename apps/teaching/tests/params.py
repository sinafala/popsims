"""Parameter dicts for the tests, in the shape the app's server builds (srv_core.params_model)."""

import schedules  # tests/reference: the Siler/Brass and beta schedules, a test-only generator

from popsims.rust import demog


def base_params(n=5, **kw):
    """Schedules from the reference generator: TFR 3, mean age 29, e0 65 (F) and 61 (M)."""
    spec = dict(tfr=3.0, mac=29.0, sd=6.0, srb=1.05, e0_f=65.0, e0_m=61.0)
    spec.update(kw)
    return schedules.make_params(n, **spec)


def with_migration(p, level=10.0, peak=23.0, child=0.3, ratio=1.0):
    q = dict(p)
    q["nu"] = demog.migration_schedule(level, peak, child, ratio, p["n"])
    return q


def svd_params(n, tfr, zf2, zf3, zm1, zm2, zm3, srb, label="svd"):
    """Schedules from the SVD component models, as the app makes them."""
    mx = demog.svd_mx([zm1, zm2, zm3], n)
    return dict(n=n, ages=demog.age_groups(n), mx=mx, fx=demog.svd_fx(tfr, zf2, zf3, n),
                srb=float(srb), nu=0.0 * mx, label=label)
