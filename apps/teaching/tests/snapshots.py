"""Regression snapshots for the tests of the SPEHS tab's Rust HDSS and SPEHR tables: a stable
hash of nested dicts of arrays, and the layout of a snapshot's summary for pasting back into a
test file when the snapshots are regenerated deliberately."""

import hashlib
import textwrap

import numpy as np


def digest(x, skip=("sero", "va_settings")):
    """A stable hash of nested dicts of arrays and numbers: keys in sorted order (those in
    `skip` left out); integers as int64, booleans as bytes, doubles as float64, timestamps as
    int64 seconds, text as UTF-8."""
    h = hashlib.sha256()

    def add(path, v):
        if isinstance(v, dict):
            for k in sorted(v):
                if k not in skip:
                    add(f"{path}.{k}", v[k])
            return
        a = np.asarray(v)
        if a.dtype.kind in "OU":
            b = "\x1f".join(map(str, a.ravel().tolist())).encode()
        elif a.dtype.kind in "iu":
            b = a.astype(np.int64).tobytes()
        elif a.dtype.kind == "b":
            b = a.astype(np.uint8).tobytes()
        elif a.dtype.kind == "M":
            b = a.view(np.int64).tobytes()
        else:
            b = a.astype(np.float64).tobytes()
        h.update(f"{path}:{a.shape}:".encode() + b)

    add("", x)
    return h.hexdigest()[:16]


def fmt(summary):
    """A summary dict as `dict(k=v, …)`, wrapped to sit in a SNAPSHOTS entry."""
    s = "dict(" + ", ".join(f"{k}={v}" for k, v in summary.items()) + ")"
    return textwrap.fill(s, width=96, initial_indent=" " * 8,
                         subsequent_indent=" " * 13).strip()
