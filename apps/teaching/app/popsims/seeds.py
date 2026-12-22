"""Seeds: any text starts the random numbers (Sam, 2026-12-22).

A seed is what makes a run repeatable. It may be a number, a word, a phrase, an email address,
or any mix; `number` turns it into the whole number the simulators take:

- a whole number of up to 15 digits is itself, so every seed used before still gives its runs;
- anything else is hashed: the text is put in one form (Unicode NFKC, case folded, runs of white
  space made one space, the ends trimmed), and its SHA-256 digest, read as a number, is reduced
  to 15 digits. So "Lusaka 2026" and " lusaka  2026" are one seed, "Lusaka 2027" is another, and
  the number shown beside a text, typed instead of it, gives the same runs;
- blank is the default, 1.

The simulators take the number and the records keep both. 15 digits are the most that Excel
keeps exactly. Two given texts share a number with a chance of 1 in 10^15."""

import hashlib
import unicodedata

DEFAULT = 1
DIGITS = 15
LIMIT = 10**DIGITS          # a seed's number is below this
LENGTH = 200                # the characters of a seed that count


def text(seed=None):
    """`seed` (a number, any text or None) as the records keep it: one line of printable text,
    its spaces single, at most LENGTH characters; "1" when it is blank."""
    if isinstance(seed, float) and seed.is_integer():
        seed = int(seed)                     # a spreadsheet's 7.0 is 7
    s = "" if seed is None else str(seed)
    s = "".join(c for c in s if c.isprintable() or c.isspace())
    return " ".join(s.split())[:LENGTH].rstrip() or str(DEFAULT)


def number(seed=None):
    """The whole number, from 0 to 10^15 - 1, that `seed` stands for."""
    t = " ".join(unicodedata.normalize("NFKC", text(seed)).casefold().split())
    digits = t.lstrip("0")
    if t.isascii() and t.isdigit() and len(digits) <= DIGITS:
        return int(digits or 0)
    return int.from_bytes(hashlib.sha256(t.encode()).digest(), "big") % LIMIT


def is_number(seed):
    """Whether `seed` is a number that stands for itself, not a text that is hashed."""
    t = text(seed)
    return t.isascii() and t.isdigit() and len(t.lstrip("0")) <= DIGITS


def run_number(seed, r):
    """The number of run `r` (from 0) of several that start from `seed`, one after another."""
    return (number(seed) + r) % LIMIT


def describe(seed):
    """The seed in a sentence: 7, or “my phrase” (the number 123456789012345)."""
    return str(number(seed)) if is_number(seed) else f"“{text(seed)}” (the number {number(seed)})"


def rows(seed, name="Random seed"):
    """The seed's rows in a record of settings: the seed, and a text's number under it."""
    if is_number(seed):
        return [(name, number(seed))]
    return [(name, text(seed)), (f"{name}, as a number", number(seed))]
