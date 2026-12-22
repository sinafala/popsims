"""Mystery populations: hidden parameters drawn reproducibly from a short code.

Each code picks one real country-year from WPP 2024 and uses its three-component SVD
approximation, so mystery schedules look like real ones and TFR and mortality go together.
"""

import hashlib

import numpy as np

from popsims import svd_components as C


def mystery_pick(code):
    """Same code -> same population, on every machine."""
    digest = hashlib.sha256(code.strip().lower().encode("utf-8")).digest()
    k = int.from_bytes(digest[:8], "little")
    entry = C.MYSTERY_POOL[k % len(C.MYSTERY_POOL)]
    rng = np.random.Generator(np.random.Philox(k))
    srb = float(np.round(rng.uniform(1.03, 1.07), 3))
    spec = dict(tfr=entry["tfr"], zf2=entry["zf"][0], zf3=entry["zf"][1], zm1=entry["zm"][0],
                zm2=entry["zm"][1], zm3=entry["zm"][2], srb=srb)
    return spec, f"{entry['name']}, {entry['year']}"


def mystery_spec(code):
    return mystery_pick(code)[0]
