"""The inputs of the app's page, read from its HTML: each input's kind, its default, its range and
step (sliders and number boxes) or its choices (selects and radio buttons), and each navset's
tabs. The guides use it to set an input with the right `ui.update_*` and to put a guide's inputs
back to their defaults; the tests, to check every guide's steps and to give Shiny's test server
the values a browser would send at the start; the Guide, to name every control as the app does.
Inputs drawn later by the server (a `ui.output_ui`) are not on the page and not here."""

import datetime
from dataclasses import dataclass, field
from html.parser import HTMLParser


@dataclass
class Input:
    """One input: its `kind` (slider, range, numeric, select, radio, checkbox, checkbox_group,
    date, text, file or action) and its `value` at the start; `lo`, `hi` and `step` for sliders
    and number boxes; `choices` for selects, radio buttons and checkbox groups. `label` is the
    text the page shows for it, `labels` the text of each choice, in the order of `choices`,
    and `post` what a slider writes after its value ("%"). `accept`: the files a file input
    takes (".csv")."""

    kind: str
    value: object = None
    lo: float | None = None
    hi: float | None = None
    step: float | None = None
    choices: list = field(default_factory=list)
    label: str = ""
    labels: list = field(default_factory=list)
    post: str = ""
    accept: str = ""


def _num(x):
    v = float(x)
    return int(v) if v.is_integer() and "." not in str(x) else v


class _Reader(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.inputs, self.navsets, self.labels = {}, {}, {}
        self.select = self.nav = self.date = None
        # the text being read: (the tag that ends it, what it names, its pieces); and what the
        # next <span> names (a checkbox's or a button's label, a radio button's choice)
        self.text = self.span = None

    def _texts(self, tag, a, cls, i):
        """Start reading a label: a <label for>, the <span> after a checkbox, a radio button or
        a button, or an <option>."""
        if tag == "label" and a.get("for"):
            self.text = ("label", ("label", a["for"]), [])
        elif tag == "span" and self.span is not None:
            self.text, self.span = ("span", self.span, []), None
        elif tag == "option" and self.select is not None:
            self.text = ("option", ("choice", self.select), [])
        elif tag == "input" and "shiny-input-checkbox" in cls:
            self.span = ("label", i)
        elif tag == "input" and a.get("type") in ("radio", "checkbox") and a.get("name") in \
                self.inputs:
            self.span = ("choice", a["name"])
        elif tag == "button" and i and "action-button" in cls:
            self.span = ("label", i)

    def handle_data(self, data):
        if self.text is not None:
            self.text[2].append(data)

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        cls = (a.get("class") or "").split()
        i = a.get("id")
        self._texts(tag, a, cls, i)
        if tag == "input" and "js-range-slider" in cls:
            lo, hi, step = (_num(a[k]) for k in ("data-min", "data-max", "data-step"))
            v = _num(a["data-from"])
            if a.get("data-type") == "double":
                self.inputs[i] = Input("range", (v, _num(a["data-to"])), lo, hi, step)
            else:
                self.inputs[i] = Input("slider", v, lo, hi, step)
            self.inputs[i].post = a.get("data-postfix", "")
        elif tag == "input" and a.get("type") == "number" and i:
            self.inputs[i] = Input("numeric", _num(a["value"]), _num(a["min"]), _num(a["max"]),
                                   _num(a["step"]))
        elif tag == "input" and "shiny-input-checkbox" in cls:
            self.inputs[i] = Input("checkbox", "checked" in a)
        elif tag == "input" and "shiny-input-text" in cls:
            self.inputs[i] = Input("text", a.get("value", ""))
        elif tag == "input" and a.get("type") == "file" and i:
            self.inputs[i] = Input("file", accept=a.get("accept") or "")
        elif tag == "input" and a.get("type") in ("radio", "checkbox") and a.get("name") in \
                self.inputs:
            group = self.inputs[a["name"]]
            group.choices.append(a["value"])
            if "checked" in a:
                if group.kind == "radio":
                    group.value = a["value"]
                else:
                    group.value.append(a["value"])
        elif tag == "input" and self.date is not None:
            self.inputs[self.date].value = a.get("data-initial-date")
            self.date = None
        elif tag == "div" and i and "shiny-input-radiogroup" in cls:
            self.inputs[i] = Input("radio")
        elif tag == "div" and i and "shiny-input-checkboxgroup" in cls:
            self.inputs[i] = Input("checkbox_group", [])
        elif tag == "div" and i and "shiny-date-input" in cls:
            self.inputs[i] = Input("date")
            self.date = i
        elif tag == "select" and i:
            self.inputs[i] = Input("select")
            self.select = i
        elif tag == "option" and self.select is not None:
            s = self.inputs[self.select]
            s.choices.append(a.get("value"))
            if "selected" in a or s.value is None:
                s.value = a.get("value")
        elif tag == "button" and i and "action-button" in cls:
            self.inputs[i] = Input("action", 0)
        elif tag == "ul" and i and "shiny-tab-input" in cls:
            self.navsets[i] = []
            self.nav = i
        elif tag == "a" and self.nav is not None and "data-value" in a:
            self.navsets[self.nav].append(a["data-value"])

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)

    def handle_endtag(self, tag):
        if self.text is not None and tag == self.text[0]:
            (what, i), words = self.text[1], " ".join("".join(self.text[2]).split())
            if what == "label":
                self.labels[i] = words
            else:
                self.inputs[i].labels.append(words)
            self.text = None
        if tag == "select":
            self.select = None
        elif tag == "ul":
            self.nav = None


@dataclass
class Page:
    """The page's inputs ({id: Input}) and navsets ({id: [tab titles]})."""

    inputs: dict
    navsets: dict
    #: {id: its name in the Guide} for the inputs the page shows without a label
    names: dict = field(default_factory=dict)

    def defaults(self, ids):
        """{id: its value at the start} for `ids`."""
        return {i: self.inputs[i].value for i in ids}


def read(page):
    """The inputs and navsets of `page` (a Shiny UI object, or its HTML)."""
    r = _Reader()
    r.feed(str(page))
    for i, label in r.labels.items():
        if i in r.inputs:
            r.inputs[i].label = label
    return Page(r.inputs, r.navsets)


def valid(inp, value):
    """Whether `value` is one `inp` can hold: in its range and on its step, or among its
    choices. Raises TypeError or ValueError for a value of another kind."""
    try:
        return _valid(inp, value)
    except OverflowError:      # a whole number too large for a float
        return False


def _valid(inp, value):
    if inp.kind == "numeric":
        # a box takes any number in its range (its step guides only its arrows); whole
        # numbers where the step is whole
        v = float(value)
        return inp.lo <= v <= inp.hi and (v.is_integer() or not float(inp.step).is_integer())
    if inp.kind == "slider":
        v = float(value)
        k = (v - inp.lo) / inp.step
        return inp.lo <= v <= inp.hi and abs(k - round(k)) < 1e-6
    if inp.kind == "range":
        lo, hi = value
        return lo <= hi and all(valid(Input("slider", None, inp.lo, inp.hi, inp.step), v)
                                for v in value)
    if inp.kind in ("select", "radio"):
        return str(value) in inp.choices
    if inp.kind == "checkbox_group":
        return all(str(v) in inp.choices for v in value)
    if inp.kind == "checkbox":
        return isinstance(value, bool)
    if inp.kind == "date":
        # as the page writes a date (2025-01-01), and not another spelling of one, such as the
        # 1/1/2025 of a CSV saved again by a spreadsheet (2026-12-10)
        try:
            return datetime.date.fromisoformat(value).isoformat() == value
        except (TypeError, ValueError):
            return False
    return inp.kind == "text" and isinstance(value, str)


def same(kind, a, b):
    """Whether the browser's value `a` of an input of `kind` is the value `b` set."""
    if a is None:
        return False
    if kind in ("slider", "numeric"):
        try:
            return abs(float(a) - float(b)) <= 1e-9 * max(1.0, abs(float(b)))
        except (TypeError, ValueError):
            return False
    if kind == "range":
        return len(a) == 2 and all(same("slider", x, y) for x, y in zip(a, b))
    if kind == "checkbox":
        return bool(a) == bool(b)
    if kind == "checkbox_group":
        return sorted(map(str, a)) == sorted(map(str, b))
    return str(a) == str(b)
