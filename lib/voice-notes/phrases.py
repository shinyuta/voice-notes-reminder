"""What people say about reminders: their dates and times, types and words.

For voice-notes. find_reminders() reads a transcript, understand() a typed line, and
read_fields() the panel's date and time boxes.
"""
import calendar
import contextlib
import datetime
import re


class Problem(Exception):
    """Something to tell the user."""


def capital(text):
    """text with a capital letter in front."""
    return text[:1].upper() + text[1:]


# Types of reminder, by a whole word (or its plural) in the text. With several,
# the first in this list counts. Work is last, as it is often just a verb ("work on
# the assignment"), and has no plural ("see if it works").
KINDS = {k: re.compile(rf"\b{k}{'' if k == 'work' else 's?'}\b", re.I) for k in ("exam", "assignment", "game", "work")}


def kind_of(text):
    """One of KINDS, or "" for a default reminder."""
    return next((k for k, word in KINDS.items() if word.search(text)), "")


# ---- dates and times, as people say them ------------------------------------------
#
# The only place where dates and times are understood. "now" is always passed in,
# as local time. read_when() finds the parts of a phrase, resolve() turns them
# into a moment, and understand() / read_field() do both for a sentence / for the
# panel's date box.
#
# What is missing is filled in: no date is today, no year this year, no month this
# month, no day the 1st; without AM or PM it is whichever comes next. If that has
# already passed, it moves on to the next time it comes round and "moved" says so.
# Only what cannot be moved (a full date in the past) or does not exist (February
# 30) is a problem. A date without a time is for the whole day.

MONTHS = {}
for _n, _names in enumerate(("january jan", "february feb", "march mar", "april apr", "may", "june jun",
                             "july jul", "august aug", "september sept sep", "october oct",
                             "november nov", "december dec"), 1):
    for _name in _names.split():
        MONTHS[_name] = _n
MONTH_NAMES = "January February March April May June July August September October November December".split()
WEEKDAYS = "monday tuesday wednesday thursday friday saturday sunday".split()
WEEKDAY = {w: i for i, w in enumerate(WEEKDAYS)}
WEEKDAY.update(mon=0, tue=1, tues=1, wed=2, weds=2, thu=3, thur=3, thurs=3, fri=4, sat=5, sun=6)
DAYS = {"today": 0, "tonight": 0, "yesterday": -1}
DAYS.update(dict.fromkeys("tomorrow tomorow tommorow tommorrow tmrw tmr tmw".split(), 1))
UNITS = {w: i for i, w in enumerate("one two three four five six seven eight nine ten eleven twelve thirteen "
                                    "fourteen fifteen sixteen seventeen eighteen nineteen".split(), 1)}
ORDINALS = {w: i for i, w in enumerate("first second third fourth fifth sixth seventh eighth ninth tenth "
                                       "eleventh twelfth thirteenth fourteenth fifteenth sixteenth "
                                       "seventeenth eighteenth nineteenth twentieth".split(), 1)}
ORDINALS["thirtieth"] = 30
UNITS.update({w: n for w, n in ORDINALS.items() if n < 20})
TENS = {"twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80,
        "ninety": 90}
WHOLE_TENS = {"twentieth": 20, "thirtieth": 30}
SPANS = {}                                  # unit: (seconds, days, months)
for _names, _span in (("second seconds sec secs", (1, 0, 0)), ("minute minutes min mins", (60, 0, 0)),
                      ("hour hours hr hrs", (3600, 0, 0)), ("day days", (0, 1, 0)), ("week weeks wk wks", (0, 7, 0)),
                      ("month months", (0, 0, 1)), ("year years", (0, 0, 12))):
    SPANS.update(dict.fromkeys(_names.split(), _span))
SHORT_SPANS = {"m": (60, 0, 0), "h": (3600, 0, 0), "d": (0, 1, 0), "w": (0, 7, 0)}      # "2h", "30m"
PARTS = {"morning": (9, 12), "afternoon": (15, 18), "evening": (18, 24), "night": (20, 24)}   # default hour, end
AT = {"at", "by", "around"}
GLUE = {"on", "the", "for", "um", "uh", "er", "date"}
# After these, a date or time belongs to the text: "until 5pm", "my Friday shift"
BLOCK = set("until till til since from before after than between to through the a an my our your his her their its "
            "last about of or".split())
# After a bare number, these show that it was a time: "at 8 with Bob", not "at 8 Main Street"
FOLLOW = {*"with for to in and about before after if when on because sharp at by this next".split(), *DAYS, *WEEKDAY}
NOT_A_DATE = set("inch inches in cup cups mile miles teaspoon teaspoons tsp tablespoon tablespoons tbsp pound pounds "
                 "lb lbs of ton full empty scale size".split())          # "3/4 inch"
NOT_A_DAY = set("grade grader floor time place one anniversary birthday street avenue ave century edition round "
                "day week month quarter period inning attempt draft version chapter amendment".split())    # "the 5th grade"
TOKEN = re.compile(r"(?<!\d)[12],\d{3}(?!\d)|\d+|[a-z]+", re.I)
GAP = re.compile(r"[\s,.:/'’@–—-]*\Z")       # what may stand between the parts of a date
EXAMPLES = 'Try "tomorrow 8:30am", "friday at noon" or "in 20 minutes".'


class Words:
    """The words and numbers of a text, with their positions."""

    def __init__(self, text, start=0):
        self.text, self.start = text, start
        self.base = -1                      # the word a phrase starts at: anything may stand before it
        # "5th": the ending belongs to the number
        out = []
        for m in TOKEN.finditer(text, start):
            tok = (m.group().lower().replace(",", ""), m.start(), m.end())
            if tok[0] in ("st", "nd", "rd", "th") and out and out[-1][0].isdigit() and out[-1][2] == tok[1]:
                out[-1] = (out[-1][0], out[-1][1], tok[2])
            else:
                out.append(tok)
        self.t = out

    def word(self, i):
        """Word i, or "" at the end or when other characters come before it."""
        return self.t[i][0] if 0 <= i < len(self.t) and (i == self.base or GAP.match(self.gap(i))) else ""

    def gap(self, i):
        """The characters before word i (or after the last one)."""
        return self.text[self.t[i - 1][2] if i else self.start:self.t[i][1] if i < len(self.t) else None]

    def end(self, i):
        """Text position after the first i words."""
        return self.t[i - 1][2] if i else self.start

    def joined(self, i):
        """Word i follows the previous one with only spaces or a hyphen between."""
        return bool(self.word(i)) and not self.gap(i).strip(" -\n")

    def attached(self, i):
        return bool(self.word(i)) and self.gap(i) == ""

    def possessive(self, i):
        """Word i is followed by 's: "Friday's game"."""
        return bool(re.match(r"['’]s\b", self.text[self.t[i][2]:], re.I))

    def last(self, i):
        return i >= len(self.t)

    def closed(self, i):
        """The phrase may end before word i: at the end, at punctuation, or before a word
        that does not count things ("8 with Bob", unlike "8 people")."""
        if self.last(i) or re.search(r"[,;!?\n–—:]|\.(?=\s|$)", self.gap(i)):
            return True
        w = self.t[i][0]
        return w in FOLLOW and not (w == "to" and self.number(i + 1))

    def ordinal(self, i):
        w = self.word(i)
        return w in ORDINALS or w.isdigit() and not self.text[self.t[i][1]:self.t[i][2]][-1].isdigit()

    def number(self, i):
        """(value, next i) of the number at i ("5", "fifth", "twenty-six", "oh five"), or None."""
        w = self.word(i)
        if w.isdigit():
            return int(w), i + 1
        if w in ("oh", "o", "zero") and self.word(i + 1) in UNITS and UNITS[self.word(i + 1)] < 10:
            return UNITS[self.word(i + 1)], i + 2
        if w in UNITS:
            return UNITS[w], i + 1
        if w in WHOLE_TENS:
            return WHOLE_TENS[w], i + 1
        if w in TENS:
            if self.joined(i + 1) and UNITS.get(self.word(i + 1), 10) < 10:
                return TENS[w] + UNITS[self.word(i + 1)], i + 2
            return TENS[w], i + 1
        return None

    def year(self, i, numeric=False):
        """(year, next i) at i, or None. A two-digit year counts only as '26 or in 3/5/26:
        "March 5th 26 ..." could just as well start the reminder's text."""
        if self.word(i) in ("of", "in"):
            i += 1
        w = self.word(i)
        if w.isdigit() and len(w) == 4 and not re.match(r"\s*[ap]\.?m\b", self.text[self.t[i][2]:], re.I):
            return (int(w), i + 1) if 1900 <= int(w) <= 2199 else None
        if w.isdigit() and len(w) == 2 and (self.gap(i)[-1:] in ("'", "’") or numeric and
                                            self.gap(i).strip() in ("/", "-", ".")):
            return 2000 + int(w), i + 1
        if w in ("two", "2") and self.word(i + 1) == "thousand":
            i += 2
            if self.word(i) == "and" and self.number(i + 1):
                i += 1
            rest = self.number(i) if self.joined(i) else None
            return (2000 + rest[0], rest[1]) if rest and rest[0] < 100 else (2000, i)
        if w in ("20", "19", "twenty", "nineteen"):
            rest = self.number(i + 1) if self.joined(i + 1) else None
            if rest and (10 <= rest[0] <= 99 or self.word(i + 1) in ("oh", "o") or
                         len(self.word(i + 1)) == 2 and rest[0] < 10 and self.word(i + 1).isdigit()):
                return (20 if w in ("20", "twenty") else 19) * 100 + rest[0], rest[1]
        return None


def spell(month, day, year=None):
    return f"{MONTH_NAMES[month - 1]} {day}" + (f", {year}" if year else "")


def clock(hour, minute):
    return f"{hour % 12 or 12}:{minute:02} {'PM' if hour >= 12 else 'AM'}"


# Each read_ function looks at word i and gives (parts found, next i) or None.
# place: "field" (the text is nothing but a date), "lead" (right after "reminder
# for") or "inner" (within the sentence, where more is needed to be sure).

def read_numbers(w, i):
    """A date with its year, in numbers: 3/5/2026, 03052026, 2026-03-05, three five twenty twenty-six."""
    word = w.word(i)
    if word.isdigit() and len(word) == 8 and 1900 <= int(word[4:]) <= 2199:       # 03052026
        return int(word[:2]), int(word[2:4]), int(word[4:]), i + 1
    if word.isdigit() and len(word) == 4 and w.number(i + 1) and w.number(w.number(i + 1)[1]) \
            and w.gap(i + 1).strip() in ("-", "/"):                              # 2026-03-05
        month, j = w.number(i + 1)
        day, j = w.number(j)
        return month, day, int(word), j
    if word.isdigit() and len(word) == 4 and w.year(i + 1):                      # 0305 2026
        year, j = w.year(i + 1)
        return int(word[:2]), int(word[2:]), year, j
    if a := w.number(i):                                                         # 3 5 2026, three five ...
        b = w.number(a[1]) if ":" not in w.gap(a[1]) else None
        found = b and w.year(b[1], numeric=w.gap(b[1] - 1).strip() in ("/", "-", "."))
        if found:
            return a[0], b[0], found[0], found[1]
    return None


def read_date(w, i, place, sure, prep):
    """sure: it stands next to a time; prep: "on", "by" ... came before it."""
    word, inner = w.word(i), place == "inner"
    if not word:
        return None
    the = i > 0 and w.word(i - 1) == "the"

    if n := read_numbers(w, i):
        month, day, year, j = n
        if not inner or "/" in w.gap(i + 1) or "-" in w.gap(i + 1):
            return {"month": month, "day": day, "year": year}, j

    if word in ("day",) and w.word(i + 1) == "after" and DAYS.get(w.word(i + 2)) == 1:
        return {"offset": 2}, i + 3
    if word in DAYS and not w.possessive(i) and not (inner and the):
        if word == "yesterday" and inner:
            return None
        return {"offset": DAYS[word], **({"part": "night"} if word == "tonight" else {})}, i + 1

    # Friday, this Friday, next Friday, every Friday; next week; this weekend
    j, which = i, ""
    if word in ("this", "next", "coming", "every", "each"):
        which, j = word, i + 1
        if which == "this" and w.word(j) == "coming":
            j += 1
    target = w.word(j)
    if target in WEEKDAY and not w.possessive(j):
        full = target in WEEKDAYS or target in ("tues", "weds", "thur", "thurs")
        known = which or sure or prep and not the or place == "field" or \
            (w.last(j + 1) or not inner if full else w.closed(j + 1) and not inner)
        if known and not (inner and the):
            out = {"weekday": WEEKDAY[target], "next": which == "next"}
            if which in ("every", "each"):
                out["repeats"] = True
            return out, j + 1
    if which == "next" and target in ("week", "month", "year") and not w.possessive(j):
        return {"days": 7 * (target == "week"), "months": {"month": 1, "year": 12}.get(target, 0),
                "week": target == "week"}, j + 1
    if target == "weekend" and (which in ("this", "next") or the and w.closed(j + 1)) and not w.possessive(j):
        return {"weekday": 5, "next": which == "next"}, j + 1
    if which in ("every", "each") and target == "day":
        return {"repeats": True}, j + 1

    if word in MONTHS:                                                           # March (the) 5th (2026)
        if inner and the or w.possessive(i):
            return None
        j = i + 1 + (w.word(i + 1) == "the")
        year = w.year(i + 1)
        if not year and (day := w.number(j)) and not re.match(r"\s*(?:[:.]\d|[ap]\.?m\b)", w.text[w.end(day[1]):], re.I):
            year = w.year(day[1])
            return {"month": MONTHS[word], "day": day[0], "year": year and year[0]}, year[1] if year else day[1]
        if not inner and (year or place == "field" or w.closed(i + 1)):          # March (2026)
            return {"month": MONTHS[word], "day": None, "year": year and year[0]}, year[1] if year else i + 1
        return None

    if a := w.number(i):
        j = a[1] + (w.word(a[1]) == "of")
        if w.word(j) in MONTHS and (w.joined(j) or a[1] != j):                   # 5th (of) March (2026)
            year = w.year(j + 1)
            return {"month": MONTHS[w.word(j)], "day": a[0], "year": year and year[0]}, year[1] if year else j + 1
        b, sep = w.number(a[1]), w.gap(a[1]).strip() if not w.last(a[1]) else ""
        if b and word.isdigit() and w.word(a[1]).isdigit() and (sep == "/" or place == "field" and sep in ("-", "")):
            after = "" if w.last(b[1]) else w.t[b[1]][0]
            good = 1 <= a[0] <= 12 and 1 <= b[0] <= 31
            if after not in NOT_A_DATE and a != (24, i + 1) and (good and (prep or sure or w.last(b[1])) if inner else True) \
                    and not re.match(r"[/%]", w.text[w.end(b[1]):]) and not meridiem(w, b[1]):             # 3/5
                return {"month": a[0], "day": b[0], "year": None}, b[1]
        if w.ordinal(a[1] - 1) and 1 <= a[0] <= 31:                              # the 15th
            after = "" if w.last(a[1]) else w.t[a[1]][0]
            digits = word.isdigit()
            if w.closed(a[1]) and (not inner or prep) or sure and digits or \
                    digits and not inner and the and after not in NOT_A_DAY:
                return {"day": a[0], "month": None, "year": None}, a[1]
    return None


def meridiem(w, i):
    """("am" or "pm", next i) at i, or None."""
    x = w.word(i)
    if x in ("am", "pm"):
        return x, i + 1
    if x in ("a", "p") and w.word(i + 1) == "m" and w.gap(i + 1).strip(" .") == "":
        return x + "m", i + 2
    if x in ("a", "p") and w.attached(i) and w.closed(i + 1):                    # 8p
        return x + "m", i + 1
    return None


def read_time(w, i, place, sure, at):
    """sure: it stands next to a date; at: "at", "by" ... came before it."""
    word, inner = w.word(i), place == "inner"
    if word in ("noon", "midday", "midnight"):
        if at or sure or w.closed(i + 1):
            return {"time": (0, 0, "midnight") if word == "midnight" else (12, 0, "24")}, i + 1
        return None

    j = i + (word == "a")                                                        # half past 8, ten to 9
    minutes = {"half": 30, "quarter": 15}.get(w.word(j))
    j = j + 1 if minutes else 0
    if not minutes and (n := w.number(i)) and 1 <= n[0] <= 59 and (at or sure or not inner):
        minutes, j = n[0], n[1] + (w.word(n[1]) in ("minutes", "minute"))
    if minutes and w.word(j) in ("past", "after", "to", "till", "til") and (h := w.number(j + 1)) \
            and 1 <= h[0] <= 12 and (word in ("half", "quarter", "a") or w.word(j) == "past" or w.closed(h[1])):
        before = w.word(j) in ("to", "till", "til")
        hour, end = (h[0] - 2) % 12 + 1 if before else h[0], h[1]
        m = meridiem(w, end)
        half = m[0] if m else None
        if m and before and h[0] == 12:                                          # quarter to 12 pm is 11:45 am
            half = "am" if half == "pm" else "pm"
        return {"time": (hour, 60 - minutes if before else minutes, half)}, m[1] if m else end

    if not (n := w.number(i)) or w.ordinal(n[1] - 1):
        return None
    if re.search(r"[$€£#]\s?$|\d[-.:/]$", w.text[:w.t[i][1]]):                   # $8, #8, 5-8
        return None
    hour, j = n
    minute, exact, short = 0, word.isdigit() and len(word) == 2 and word[0] == "0", False
    colon = False
    if word.isdigit() and len(word) in (3, 4):                                   # 830pm, at 1430
        if not (at or meridiem(w, j) or place == "field"):
            return None
        hour, minute, colon = int(word[:-2]), int(word[-2:]), True
        exact = word[0] == "0"
    elif not w.last(j):
        nxt, gap = w.word(j), w.gap(j)
        if nxt.isdigit() and len(nxt) == 2 and gap.strip() == ":" or \
                nxt.isdigit() and len(nxt) == 2 and gap == "." and w.t[j][2] - w.t[j][1] == 2:
            minute, colon, short, j = int(nxt), gap.strip() == ":", gap == ".", j + 1
        elif w.joined(j) and "-" not in gap and (b := w.number(j)) and b[0] < 60 and not w.ordinal(b[1] - 1) and \
                (len(nxt) == 2 if nxt.isdigit() else b[0] >= 10 or nxt in ("oh", "o", "zero")) and \
                (meridiem(w, b[1]) or at and w.closed(b[1])):                    # 8 30 pm, at eight thirty
            minute, colon, j = b[0], True, b[1]
    half = meridiem(w, j)
    if half:
        j = half[1]
    clocked = w.word(j) == "oclock" or w.word(j) == "o" and w.word(j + 1) == "clock"
    if clocked:
        j += 1 if w.word(j) == "oclock" else 2
        half = half or meridiem(w, j)
        j = half[1] if half and half[1] > j else j
    if re.match(r"\s*[%°$€£]|\s?[-–/:]\s?\d|\.\d|['’]s\b", w.text[w.end(j):]):
        return None
    if half or clocked:
        pass
    elif colon:
        if inner and not (at or sure or w.last(j)):
            return None
    elif short:
        if not (at or sure or not inner and w.closed(j)):
            return None
    elif at:
        if inner and not w.closed(j):
            return None
    elif not (place == "field" or (sure or not inner) and word.isdigit() and w.closed(j)):
        return None
    if hour > 24 or minute > 59 or hour == 24 and minute:
        if colon and (not inner or at):
            return {"bad": f"{w.text[w.t[i][1]:w.end(j)]} is not a time"}, j
        return None
    if hour == 24:
        return {"time": (0, 0, "midnight")}, j
    if hour > 12 or hour == 0 and not half or exact and not half:
        return {"time": (hour, minute, "24")}, j
    return {"time": (hour, minute, half and half[0])}, j


def read_part(w, i, has):
    """morning, afternoon, evening, night: after a date or time, or as "this morning", "in the morning"."""
    word = w.word(i)
    if word == "this" and w.word(i + 1) in PARTS:
        return {"part": w.word(i + 1), **({} if "offset" in has else {"offset": 0})}, i + 2
    if word == "in" and w.word(i + 1) == "the" and w.word(i + 2) in PARTS:
        return {"part": w.word(i + 2)}, i + 3
    if word in ("every", "each") and w.word(i + 1) in PARTS:
        return {"part": w.word(i + 1), "repeats": True}, i + 2
    if word in PARTS and has and not w.possessive(i):
        return {"part": word}, i + 1
    return None


def read_span(w, i, place):
    """in 20 minutes, in an hour and a half, 2 days from now, a week from Friday."""
    start = i
    lead_in = w.word(i) == "in"
    i += lead_in
    seconds = days = months = 0
    count = 0
    while True:
        j = i + (count > 0 and w.word(i) == "and")
        x = w.word(j)
        amount = None
        if x == "half" and w.word(j + 1) in ("a", "an"):
            amount, j = 0.5, j + 2
        elif x == "a" and w.word(j + 1) == "half" and count and last[0] | last[1]:     # an hour and a half
            seconds, days, i = seconds + last[0] / 2, days + last[1] / 2, j + 2
            continue
        elif x == "a" and w.word(j + 1) in ("couple", "few"):
            amount, j = 2 if w.word(j + 1) == "couple" else 3, j + 2
            j += w.word(j) == "of"
        elif x in ("a", "an"):
            amount, j = 1, j + 1
        elif (n := w.number(j)) and not (w.ordinal(n[1] - 1)):
            amount, j = n
            if w.word(j).isdigit() and w.gap(j) == "." and x.isdigit():          # 1.5 hours
                amount, j = float(f"{amount}.{w.word(j)}"), j + 1
            elif w.word(j) == "and" and w.word(j + 1) == "a" and w.word(j + 2) == "half":
                amount, j = amount + 0.5, j + 3
        unit = w.word(j)
        span = SPANS.get(unit) or (SHORT_SPANS.get(unit) if w.attached(j) or place == "field" else None)
        if amount is None or span is None or w.possessive(j):
            break
        last = span
        seconds, days, months = seconds + amount * span[0], days + amount * span[1], months + amount * span[2]
        count, i = count + 1, j + 1
    if not count:
        return None
    base = None
    if w.word(i) == "from":
        if w.word(i + 1) == "now" or w.word(i + 1) == "today":
            i, lead_in = i + 2, True
        elif not seconds and (base := read_date(w, i + 1, "lead", True, True)):
            base, i = base
            lead_in = True
    if not lead_in and place != "field":
        return None
    if seconds or days % 1 or months % 1:
        if months:
            return None
        return {"seconds": seconds + days * 86400}, i
    out = {"days": int(days), "months": int(months)}
    if base:
        out["base"] = base
    return out, i


DATE_KEYS = {"offset", "weekday", "month", "days", "seconds"}


def dated_so_far(p):
    return bool((DATE_KEYS | {"day"}) & p.keys())


def read_when(w, i, place):
    """The date and time phrase that starts at word i, its parts in any order:
    a dict with what was found and "start" and "end" (text positions), or None."""
    w.base = i
    p, j, end = {}, i, None
    while not w.last(j):
        k, at, prep, the = j, False, False, False
        while True:
            x = w.word(k)
            at = at or bool(x) and "@" in w.gap(k)
            if x in AT or x == "about" and at:
                at = prep = True
            elif x == "t" and dated_so_far(p) and w.attached(k):                 # 2026-03-05T09:15
                at = True
            elif x in GLUE:
                prep, the = prep or x in ("on", "for"), x == "the"
            else:
                break
            k += 1
        dated, timed = dated_so_far(p), "time" in p or "bad" in p
        no_time = timed or the and place == "inner"                              # "the 5pm meeting"
        got = None
        if not dated and not timed:
            got = read_span(w, k, place)
        elif not dated and (s := read_span(w, k, place)) and "seconds" not in s[0]:     # at 5 in 2 days
            got = s
        if not got and at and not no_time:
            got = read_time(w, k, place, dated, True)
        if not got and not dated:
            # the time after it makes a date sure, too
            got = read_date(w, k, place, timed, prep)
            if not got and place == "inner" and (d := read_date(w, k, place, True, prep)) and not w.last(d[1]):
                t = d[1] + (w.word(d[1]) in AT)
                got = d if read_time(w, t, place, True, t > d[1]) else None
        elif not got and "weekday" in p and "month" not in p:                    # Friday, March 5th
            d = read_date(w, k, place, True, True)
            after = "" if not d or w.last(d[1]) else w.t[d[1]][0]
            if d and d[0].get("month") and d[0].get("day") or d and d[0].get("week") or \
                    d and d[0].get("day") and the and after not in NOT_A_DAY:            # Sunday the 14th
                got = d
                if d[0].get("week"):
                    got = {"next": True}, d[1]
        elif not got and ("month" in p or p.get("week")) and "weekday" not in p:  # March 5th, Friday
            d = read_date(w, k, place, True, True)
            if d and "weekday" in d[0]:
                if p.get("week"):
                    p = {x: v for x, v in p.items() if x not in ("days", "months", "week")}
                    got = {**d[0], "next": True}, d[1]
                elif w.closed(d[1]):
                    got = d
        if not got and not no_time and "seconds" not in p:
            got = read_time(w, k, place, dated, at)
        if not got and "part" not in p and "seconds" not in p:
            got = read_part(w, k, p)
        if not got:
            break
        p.update(got[0])
        j = end = got[1]
        if "seconds" in p:
            break
    w.base = -1
    if end is None:
        return None
    p["start"], p["end"] = w.t[i][1] - len(re.search(r"[\s@]*\Z", w.gap(i)).group()), w.end(end)
    if re.match(r"\.(?!\s+[A-Z])", w.text[p["end"]:]) and re.search(r"[ap]\.\s?m$", w.text[:p["end"]], re.I):
        p["end"] += 1                                                            # the dot of "p.m."
    return p


def add_months(date, n):
    """The same day n months on, or the last one if that month is shorter."""
    years, month = divmod(date.month - 1 + n, 12)
    return date.replace(year=date.year + years, month=month + 1,
                        day=min(date.day, calendar.monthrange(date.year + years, month + 1)[1]))


def moment(date, hour, minute, now):
    """That local time as a real one. A time skipped when the clocks go forward is an
    hour later; one that happens twice when they go back is the next to come."""
    d = datetime.datetime.combine(date, datetime.time(hour, minute))
    if d.timestamp() <= now.timestamp() < d.replace(fold=1).timestamp():
        d = d.replace(fold=1)
    return datetime.datetime.fromtimestamp(d.timestamp())


def possible_days(p, today):
    """The days that the date in p may mean, the most likely first."""
    if "base" in p:
        base = next(iter(possible_days(p["base"], today)))
        return [add_months(base, p["months"]) + datetime.timedelta(p["days"])]
    if "days" in p:
        return [add_months(today, p["months"]) + datetime.timedelta(p["days"])]
    if p.get("month") or p.get("day"):
        month, day, year = p.get("month"), p.get("day"), p.get("year")
        out = []
        if month is None:                                                        # the 15th
            for n in range(13):
                first = add_months(today.replace(day=1), n)
                if day <= calendar.monthrange(first.year, first.month)[1]:
                    out.append(first.replace(day=day))
        elif day is None:                                                        # March
            for y in [year] if year else [today.year, today.year + 1]:
                first = datetime.date(y, month, 1)
                out.append(today if (y, month) == (today.year, today.month) else first)
        elif year:
            return [datetime.date(year, month, day)]
        else:
            for y in range(today.year, today.year + 9):                          # 9: for February 29th
                with contextlib.suppress(ValueError):
                    out.append(datetime.date(y, month, day))
            if not out:
                raise ValueError
        if out[0] == today:                     # its time may have passed: then tomorrow, not next year
            out.insert(1, today + datetime.timedelta(1))
        return out
    if "weekday" in p:
        if p.get("next"):                                                        # in the next week, from Monday
            return [today + datetime.timedelta(7 - today.weekday() + p["weekday"])]
        first = today + datetime.timedelta((p["weekday"] - today.weekday()) % 7)
        return [first, first + datetime.timedelta(7)]
    first = today + datetime.timedelta(p.get("offset", 0))
    return [first] if p.get("offset") else [first, first + datetime.timedelta(1)]


def possible_times(p, later):
    """[(hour, minute, days on)] that the time in p may mean, earliest first; [None] without one."""
    part = p.get("part")
    if "time" not in p:
        return [(PARTS[part][0], 0, 0)] if part else [None]
    hour, minute, half = p["time"]
    if half == "midnight":                                                       # the end of that day
        return [(0, 0, 1)]
    if half == "24":
        return [(hour, minute, 0)]
    am, pm = (hour % 12, minute, 0), (hour % 12 + 12, minute, 0)
    if half:
        return [am if half == "am" else pm]
    if part == "morning":
        return [pm if hour == 12 else am]
    if part == "night" and hour in (12, 1, 2, 3, 4) or part == "evening" and hour == 12:
        return [(hour % 12, minute, 1)]
    if part or later and hour == 12:                                             # "tomorrow at 12" is noon
        return [pm]
    return [am, pm]


def resolve(p, now):
    """The moment that the parts found by read_when mean:
    {date, time, problem, moved} and fold: 1 for the second 1:30 when clocks go back."""
    today = now.date()

    def result(date=None, at=None, problem=None, moved=""):
        if p.get("repeats") and not problem:
            moved = "; ".join(filter(None, (moved, "reminders do not repeat, this is the next one")))
        return {"date": date and date.isoformat(), "time": at and at.strftime("%H:%M"), "problem": problem,
                "moved": moved, **({"fold": 1} if at and at.fold else {})}

    if "bad" in p:
        return result(problem=p["bad"])
    month, day, year = p.get("month"), p.get("day"), p.get("year")
    try:
        if "seconds" in p:
            d = datetime.datetime.fromtimestamp(now.timestamp() + p["seconds"])
            if d.replace(second=0, microsecond=0).timestamp() <= now.timestamp():
                d = datetime.datetime.fromtimestamp(d.timestamp() + 60)
            if d.year > 2199:
                raise OverflowError
            return result(d.date(), d)
        if month and not 1 <= month <= 12:
            return result(problem=f"there is no month {month} (dates are month/day/year)")
        days = possible_days(p, today)
        if day and not month and "weekday" in p:                                 # Sunday the 14th: this month or next
            days = [d for d in days[:3] if d.weekday() == p["weekday"]] or days
        if days[0].year > 2199:
            raise OverflowError
    except OverflowError:
        return result(problem="that is too far away")
    except ValueError:
        return result(problem="that is too far away" if not month else f"{spell(month, day, year)} does not exist")

    dated = dated_so_far(p)
    # "this evening" said during the evening: still today, but its usual hour is gone
    if p.get("offset") == 0 and "part" in p and "time" not in p:
        usual, end = PARTS[p["part"]]
        if usual <= now.hour < end:
            return result(today, moved=f"{clock(usual, 0)} has passed, so it is for the whole day")

    chosen = at = None
    for d in days:
        for t in possible_times(p, dated and d > today):
            if t is None:
                if d < today:
                    continue
            else:
                at = moment(d + datetime.timedelta(t[2]), t[0], t[1], now)
                if at.timestamp() <= now.timestamp():
                    continue
            chosen = d
            break
        if chosen:
            break
    first = days[0]
    if not chosen:
        said = "yesterday" if p.get("offset") == -1 else spell(first.month, first.day, first.year)
        if first == today:
            said = f"{said}, {clock(at.hour, at.minute)}"
        return result(problem=f"{said} is in the past")
    if (month or day) and "weekday" in p and chosen.weekday() != p["weekday"]:
        return result(problem=f"{spell(chosen.month, chosen.day, chosen.year)} is a "
                              f"{WEEKDAYS[chosen.weekday()].title()}, not a {WEEKDAYS[p['weekday']].title()}")
    moved = ""
    if chosen != first and dated:
        if first == today:
            moved = "that time has already passed today"
        elif month:
            moved = f"{spell(first.month, first.day) if day else MONTH_NAMES[month - 1]} has already passed this year"
        else:
            moved = "that day has already passed this month"
    elif month == 2 and day == 29 and not year and chosen.year != today.year:
        moved = "the next February 29"
    return result(at.date() if at else chosen, at, moved=moved)


SENTENCE = re.compile(r"(?<![ap]\.m)(?<!\b[ap])[.!?]+(?=\s|$)|\n", re.I)


def split_when(body, lead):
    """What a reminder's words say about when, beyond the phrase at their start (lead, may be
    None): (all parts, the words without those phrases, the phrases). Only the first
    sentence is looked at, and only for what lead does not say."""
    p = {k: v for k, v in (lead or {}).items() if k not in ("start", "end")}
    skip = len(body) - len(LEADING.sub("", body))
    m = SENTENCE.search(body, skip)
    w = Words(body[:m.start()] if m else body, skip)
    found, i = [], 0
    while not w.last(i):
        before = w.t[i - 1][0] if i else ""
        blocked = before in BLOCK or before.isdigit() and re.fullmatch(r"\s?[-–]\s?", w.gap(i))
        q = None if blocked or w.word(i) == "for" and w.word(i + 1) == "the" else read_when(w, i, "inner")
        if q:
            found.append(q)
            while not w.last(i) and w.t[i][1] < q["end"]:
                i += 1
        else:
            i += 1

    def has_date(x):
        return bool((DATE_KEYS | {"day", "repeats"}) & x.keys())

    def has_time(x):
        return bool({"time", "seconds", "bad"} & x.keys())
    used = []
    if not has_date(p) and not has_time(p):
        used = [q for q in found if has_date(q) and has_time(q)][:1]
    if not used:
        if not has_date(p):
            # with a time given, a phrase with another time is about something else
            used += [q for q in found if has_date(q) and not (has_time(p) and has_time(q))][:1]
        if not has_time(p) and "seconds" not in p and not any(has_time(q) for q in used):
            used += [q for q in found if has_time(q) and not has_date(q)][:1]
    heard = []
    for q in sorted(used, key=lambda q: q["start"]):
        heard.append(body[q["start"]:q["end"]].strip(" @"))
        p = {**q, **p}
    p.pop("start", None), p.pop("end", None)
    for q in sorted(used, key=lambda q: -q["start"]):
        left, right = body[:q["start"]].rstrip(), body[q["end"]:].lstrip()
        body = left + ("" if not left or right[:1] in tuple(",.;:!?") else " ") + right
    return p, body, heard


def complete(p):
    """A month, day and year were all given (even if they are no good)."""
    return bool(p and p.get("month") and p.get("day") and p.get("year"))


HOUR = r"(\d{1,2})(:\d\d)?(?:\s*([ap])(?:\.\s?m\b\.?|m\b))?"
RANGE = re.compile(rf"(?<![\d/:.$#-])\b(from\s+|at\s+|between\s+)?{HOUR}\s*(?:\b(?:to|until|till|til|and)\b|[-–—])\s*"
                   rf"{HOUR}(?![\d/:%]|\.\d)", re.I)


# What is left of a range when its start was in the phrase before: "Sunday at 8am | to 4pm, work"
RANGE_END = re.compile(rf"\s*(?:(?:to|until|till|til)\b|[-–—])\s*{HOUR}(?![\d/:%]|\.\d)", re.I)


def range_start(h1, m1, half1, h2, m2, half2):
    """The start of a range, with AM or PM: without one, the closest before the end, or in the daytime."""
    start = f"{h1}{m1 or ''}"
    if half1:
        return f"{start}{half1}m"
    if not 1 <= h1 <= 12 or h2 > 12:
        return start
    half = "p" if h1 in (12, 1, 2, 3, 4, 5) else "a"
    if half2:
        def long(x):                                                             # minutes from h1 to h2
            a, b = ((h % 12 + 12 * (k.lower() == "p")) * 60 + int((n or ":0")[1:]) for h, n, k in
                    ((h1, m1, x), (h2, m2, half2)))
            return (b - a) % 1440 or 1440
        half = min("ap", key=long)
    return f"{start}{half}m"


def range_end(start, hour, minutes, half):
    """The end of a range as "16:00", for its start "08:00": without AM or PM, the next one. None if it is no time."""
    hour, minute = int(hour), int((minutes or ":0")[1:])
    if minute > 59 or hour > 24 or half and not 1 <= hour <= 12:
        return None
    if half:
        hours = [hour % 12 + 12 * (half.lower() == "p")]
    else:
        hours = [hour % 24] if hour > 12 or not hour else [hour % 12, hour % 12 + 12]
    begin = int(start[:2]) * 60 + int(start[3:])
    end = min((h * 60 + minute for h in hours), key=lambda x: (x - begin) % 1440 or 1440)
    return f"{end // 60:02}:{end % 60:02}"


def time_range(text):
    """"8am to 4pm" in the first sentence as "at 8am until 4pm", for split_when to find the start:
    (the text, "until 4pm", the parts of the end), or (text, "", None).
    Bare numbers ("8 to 4") are times only after "work" or in "from 8 to 4" with a type."""
    end = SENTENCE.search(text, len(text) - len(LEADING.sub("", text)))
    m = RANGE.search(text, 0, end.start() if end else len(text))
    if not m:
        return text, "", None
    word, h1, m1, half1, h2, m2, half2 = m.groups()
    word, h1, h2 = (word or "").strip().lower(), int(h1), int(h2)
    if h1 > 24 or h2 > 24 or ("and" in m.group()[len(word):].lower()) != (word == "between"):
        return text, "", None
    after_work = re.search(r"\bwork(?: shift)?[\s,:]*\Z", text[:m.start()], re.I)
    if not (half1 or half2 or m1 and m2) and not (after_work or word in ("from", "between") and kind_of(text)):
        return text, "", None
    until = f"until {text[m.start(5):m.end()]}"
    return (f"{text[:m.start()]}at {range_start(h1, m1, half1, h2, m2, half2)} {until}{text[m.end():]}",
            until, (h2, m2, half2))


def finish(body, lead, heard, now):
    """The reminder for its words after the phrase lead: {date, time, end, text, problem, heard, moved}."""
    m = RANGE_END.match(body) if lead and "time" in lead else None
    if m and (m[2] or m[3] or re.match(r"\s*(?:[,.;]|$)", body[m.end():])):
        until, parts = m.group(), m.groups()
    else:
        body, until, parts = time_range(body)
    p, body, more = split_when(body, lead)
    d = resolve(p, now)
    d["end"] = range_end(d["time"], *parts) if parts and d["time"] else None
    if d["end"]:                                             # else it stays in the text
        before, _, after = body.partition(until)
        body = f"{before.rstrip()}{'' if re.match(r'[,.;:!?]', after) else ' '}{after.lstrip()}"
    body = clean(body)
    if not any(c.isalnum() for c in body):
        body = ""
    if not body:
        nothing = "nothing was said to be reminded of"
        d["problem"] = f"{d['problem']}, and {nothing}" if d["problem"] else nothing
    return {**d, "text": body, "heard": " ".join(filter(None, [heard, *more]))}


def read_field(text, now):
    """The date and time in text, which holds nothing else."""
    if not text.strip():
        raise Problem(f"Type when. {EXAMPLES}")
    w = Words(text)
    p = read_when(w, 0, "field")
    if not p or text[p["end"]:].strip(" .,;!") or text[:p["start"]].strip(" .,;!@"):
        rest = text[p["end"]:].strip(" .,;!") if p else text.strip()
        raise Problem(f'"{rest or text.strip()}" was not understood as a date or time. {EXAMPLES}')
    d = resolve(p, now)
    if d["problem"]:
        raise Problem(f"{capital(d['problem'])}. {EXAMPLES}")
    return d


def read_fields(date, time, now):
    """The panel's date box and time box ("8:30 PM", "8am to 4pm"). No time: all day, unless it
    stands in the date box."""
    time = time.strip()
    if m := re.fullmatch(rf"(?:from\s+)?{HOUR}\s*(?:\b(?:to|until|till|til)\b|[-–—])\s*{HOUR}", time, re.I):
        h1, m1, half1, *parts = m.groups()
        d = read_fields(date, range_start(int(h1), m1, half1, int(parts[0]), *parts[1:]), now)
        d["end"] = range_end(d["time"], *parts)
        if not d["end"]:
            raise Problem(f'"{time}" is not a time. Type it like 8:00 AM to 4:00 PM.')
        return d
    if not time:
        return read_field(date, now)
    w = Words(f"at {time}")                    # "at": a lone 8 is a time, not a day
    p = read_when(w, 0, "field")
    if not p or dated_so_far(p) or not ("time" in p or "bad" in p) or w.text[p["end"]:].strip(" .,;!"):
        raise Problem(f'"{time}" is not a time. Type it like 8:30 PM, or leave it empty for all day.')
    d = read_when(Words(date), 0, "field")
    if d and {"time", "bad", "part", "seconds"} & d.keys():
        raise Problem("There is a time in both boxes. Leave it in one of them.")
    return read_field(f"{date.strip()} at {time}".strip(), now)


# "reminder for", and the ways it gets misheard. Anything but the plain form
# must be followed by a date, or start a sentence and go on like a reminder.
TRIGGER = re.compile(r"\b(?:(reminders?)|remainder|remind her|(remind me))\b[\s,:;.-]*"
                     r"(?:(for)\b|(four|4)\b|(to|that)\b)?", re.I)
OPENING = re.compile(r"(?:^|[.!?,;:\n])\s*(?:(?:okay|ok|so|um|uh|and|also|then|next|another|new|a|the|set|"
                     r"add|create|make|please|hey|second|first|one|more)\b[\s,]*)*\Z", re.I)
NEW_SENTENCE = re.compile(OPENING.pattern.replace(",;:", "", 1), re.I)
JOINING = re.compile(r"[\s,;.:-]*(?:\b(?:and|also|then|next|another|set|add|create|make|a|new|plus|second|"
                     r"um|uh|okay|ok)\b[\s,;.:-]*)+\Z", re.I)
LEADING = re.compile(r"^(?:[\s,;.:–—-]+|(?:to|that|um|uh)\b(?=\s))+", re.I)


ABOUT = re.compile(r"(?:(?:about|of)\b\s*)?", re.I)


def clean(text):
    text = LEADING.sub("", " ".join(text.split())).strip(" ,;:-–—")
    text = re.sub(r"(?<!\.\w)\.$", "", text)               # but keep "3 p.m."
    return capital(text)


def read_lead(text, start):
    """(the phrase right at text[start:] or None, where the rest begins, the phrase's words)."""
    p = read_when(Words(text, start), 0, "lead") if Words(text, start).t else None
    if not p or text[start:p["start"]].strip(" \n,.:;-–—@"):
        return None, start, ""
    return p, p["end"], re.sub(r"^(?:(?:the|on|for|at|um|uh)\s+)+", "", text[p["start"]:p["end"]].strip(" @\n"), flags=re.I)


def kind_with_day(text):
    """The first sentence of text names a game, exam, assignment or work, and a day."""
    m = SENTENCE.search(text)
    text = text[:m.start()] if m else text
    return bool(kind_of(text) and (DATE_KEYS | {"day"}) & split_when(text, None)[0].keys())


# A sentence that is a reminder without saying so names its type early on, after some of
# these and, but for "work" (also a verb), up to four more words ...
FILLER = r"(?:(?:okay|ok|so|um|uh|and|also|then|hey|oh|well|plus|now)\b[\s,]*)*"
PLAIN = re.compile(FILLER + r"(?:(?:the|a|an|my|our|i|we|i['’]m|i['’]ve|we['’]ve|have|got|going|go|need|to|there|there['’]s|"
                   r"is|new|next|another)\b[\s,:]*)*(?:work\b|(?:[\w'’&-]+[\s,:]+){0,4}?(?:exam|assignment|game)s?\b)", re.I)
# ... and is not about something over, called off or only wondered about.
NOT_PLAIN = re.compile(r"\b(?:was|were|had|did|been|went|won|lost|missed|took|told|said|talked|finished|cancell?ed|"
                       r"yesterday|ago|no|not|never|if|last\s+(?:night|week|weekend|month|year|"
                       + "|".join(WEEKDAYS) + r"))\b|n['’]t\b", re.I)


def plain(sentence, now):
    """The reminder in a sentence like "Work on November 9th at 9 a.m.", or None."""
    if TRIGGER.search(sentence) or NOT_PLAIN.search(sentence) or not kind_with_day(sentence):
        return None
    if not PLAIN.match(split_when(time_range(sentence)[0], None)[1].strip()):
        return None
    r = finish(re.sub(rf"^\s*{FILLER}", "", sentence, flags=re.I), None, "", now)
    if (r["problem"] or "").endswith("in the past"):
        return None
    r["text"] = re.sub(r"\s+(?:is|are|will be)$", "", r["text"])
    return r


def find_reminders(text, now):
    """Every "reminder for ..." in a transcript, as finish() gives them.
    now: when it was recorded."""
    found = []
    pos = 0
    while m := TRIGGER.search(text, pos):
        name, me, for_, four, to = m.groups()
        lead, end, heard = read_lead(text, m.end())
        if four and not complete(lead):                 # "reminder 4/3/2027", "reminder 4:30"
            other = read_lead(text, m.start(4))
            if complete(other[0]) or other[0] and (not lead or re.match(r"[:.]\d", text[m.end():])):
                lead, end, heard = other
        # Without anything like a date, "the reminder for my team" is just talk,
        # unless a sentence starts with it.
        before = text[:m.start()]
        wanted = complete(lead) or name and for_ and (lead or OPENING.search(before)) or \
            (name or me) and (lead or to) and NEW_SENTENCE.search(before) and \
            not (found and not re.search(r"\w", text[found[-1][2]:m.start()]))
        if not wanted and not for_ and NEW_SENTENCE.search(before):       # "remind me about the exam on Friday"
            other = TRIGGER.search(text, m.end())
            if kind_with_day(text[m.end():other.start() if other else None]):
                wanted, end = True, m.end() + ABOUT.match(text[m.end():]).end()
        pos = max(m.end(), end) if wanted else m.end()
        if wanted:
            found.append((m.start(), lead, pos, heard))
    # What comes after "reminder for ..." is its text; before the first one, plain sentences count.
    out, pos = [], 0
    limit = found[0][0] if found else len(text)
    while pos < limit:
        m = SENTENCE.search(text, pos)
        end = m.end() if m else len(text)
        if end <= limit and "?" not in (m.group() if m else "") and (r := plain(text[pos:end], now)):
            out.append(r)
        pos = end
    for n, (_, lead, start, heard) in enumerate(found):
        last = n + 1 == len(found)
        body = text[start:None if last else found[n + 1][0]]
        out.append(finish(body if last else JOINING.sub("", body), lead, heard, now))
    return out


ASKING = re.compile(r"\s*(?:(?:please|can you|could you|hey)\s+)*(?:(?:set|add|create|make)\s+)?(?:(?:a|an|the|new|me)\s+)*"
                    r"(?:reminders?|remind me)\b[\s,:;.-]*(?:(?:for|to|that)\b)?", re.I)


def understand(text, now):
    """The reminder in a typed line, with or without "reminder for" in front."""
    m = ASKING.match(text)
    lead, end, heard = read_lead(text, m.end() if m else 0)
    return finish(text[end:], lead, heard, now)
