#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
The document a record is shown by: one file, with its pictures inside it and
no money in it.

The journal is private, so what leaves it is built here and nowhere else.
This module never imports `html.money` and never reads `pnl`, `risk_money` or
a balance: a field reaches the document only because a function below names
it. That is on purpose. A page of the journal shows everything and hides what
must not travel; this file shows nothing and adds what may. When a field is
added to a trade, the page gets it at once and the document does not, which
is the safe way round.

What a document is made of is what a trader can be asked about: the idea, the
screenshots, the rules that were ticked, the result in R, the conclusions.

The file is read in a browser and prints from one: the styles carry a print
block that turns the dark journal into ink on paper, so `Ctrl+P` is the way to
a PDF and no library is needed to make one.

The same rules hold for the other thing that leaves, the card of a closed trade
(the section near the end): one picture, the pair, the side, the R, the day
of the entry and the entry price when it was written, built here from the
fields it names and from nothing else, the title of its page and the name of
its file included.
"""
import base64
import os
import re
import unicodedata
from decimal import Decimal
from datetime import datetime, timedelta

from . import flags, stats, store
from .model import PAIR_NOT_SET
from .html import (ACCENT, AXIS, BAD, DIM, EDGE, FAVICON, GOOD, GRID, GROUND,
                   INK, INK2, MONO, RAISED, SURFACE, WARN, esc, mark, pair)

# what a screenshot may be. A file of any other kind is not drawn: a document
# carries pictures and nothing else that could be executed by whoever opens it
MIME = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
        ".gif": "image/gif", ".webp": "image/webp", ".avif": "image/avif"}

# base64 writes three bytes as four characters, so a picture carried inside the
# file weighs a third more than it does on disk
INFLATION = 4 / 3


def data_url(path):
    """One picture as text, or an empty string when it cannot be read.

    A picture that is missing or is not an image is left out: it must not kill
    the document, the rest of it is still worth reading."""
    mime = MIME.get(os.path.splitext(path)[1].lower())
    if not mime:
        return ""
    try:
        with open(path, "rb") as f:
            raw = f.read()
    except OSError:
        return ""
    return f"data:{mime};base64,{base64.b64encode(raw).decode('ascii')}"


class Shots:
    """Where the pictures of one record come from and how they reach the page.

    `carry` says which of the two documents this is: one that holds its
    pictures, which is what gets sent, or one that points at the journal
    serving them, which is what the preview draws. The preview stays light
    that way, and it is the same markup either way, so what is previewed is
    what is sent.

    `pictures` off leaves every picture out and keeps the rest: the trades of
    a long stretch still stand in full, so that the list leads to them, in a
    file light enough to send."""

    def __init__(self, folder, base, carry=True, pictures=True):
        self.folder = folder
        self.base = base.rstrip("/")
        self.carry = carry
        self.pictures = pictures

    def src(self, name):
        if not self.pictures:
            return ""
        name = os.path.basename(name)
        path = os.path.join(self.folder, name)
        # one gate for both modes, so that the preview draws exactly the
        # pictures the file will carry and not a broken one the file drops
        if (os.path.splitext(name)[1].lower() not in MIME
                or not os.path.isfile(path)):
            return ""
        if not self.carry:
            return f"{self.base}/{name}"
        return data_url(path)

    def img(self, name, alt="screenshot"):
        src = self.src(name)
        if not src:
            return ""
        return f'<img src="{src}" alt="{esc(alt)}" loading="lazy">'

    def weight(self, names):
        """What those pictures will add to the file, in bytes."""
        total = 0
        for name in names:
            try:
                total += os.path.getsize(os.path.join(self.folder,
                                                      os.path.basename(name)))
            except OSError:
                pass
        return int(total * INFLATION)


def trade_shots(root, trade_id, carry=True, pictures=True):
    return Shots(os.path.join(store.trade_dir(root, trade_id), store.SHOTS),
                 f"/shot/{trade_id}", carry, pictures)


# the pattern of server.py, which this module does not import: any other
# `![](...)` is a line the owner typed, and the document shows it as text
_IMAGE_IN_TEXT = re.compile(r"!\[\]\((shots[/\\][^)]+)\)")


def shot_names(t):
    """Every picture a trade holds, in the order the document draws them."""
    names = [n for block in t.idea for n in block.images]
    names += list(t.exit_images)
    names += _IMAGE_IN_TEXT.findall(t.updates)
    names += _IMAGE_IN_TEXT.findall(t.conclusions)
    return names


# a line of the list and a card of a trade, in bytes of markup. Measured on
# real trades: near enough for a figure that is read as "will this fit in a
# message or not"
LINE = 800
CARD = 2000
_EMPTY = None


def empty_weight():
    """What a document with nothing in it weighs: the styles, the flags and
    the shell around them. Worked out once, since it cannot change while the
    journal runs."""
    global _EMPTY
    if _EMPTY is None:
        _EMPTY = len(document("", "", "").encode("utf-8"))
    return _EMPTY


def weigh(root, trades, shots=True):
    """What the finished file will weigh, in bytes: the pictures plus the text
    around them. Said in the preview, because a file of five megabytes and one
    of a hundred are sent in different ways."""
    text = empty_weight() + (LINE + CARD) * len(trades)
    if not shots:
        return text
    return (text
            + sum(trade_shots(root, t.id).weight(shot_names(t))
                  for t in trades))


def size_text(n):
    if n >= 1024 * 1024:
        return f"{n / 1024 / 1024:.1f} MB"
    return f"{max(n // 1024, 1)} KB"


# --- the pieces of a document ----------------------------------------------

def r_or_dash(x):
    if x is None:
        return "-"
    # a figure that rounds to zero has no sign, as on the card of a trade
    return "0.00" if abs(x) < 0.005 else f"{x:+.2f}"


def r_class(x):
    if x is None or abs(x) < 0.005:
        return ""
    return "good" if x > 0 else "bad"


def day_text(when, with_time):
    if when is None:
        return "-"
    return f"{when:%d.%m.%Y %H:%M}" if with_time else f"{when:%d.%m.%Y}"


def prose(text):
    """Prose written by the owner: blank lines cut paragraphs, `- ` makes a
    list, `**bold**` stays bold. The same shape the journal reads it in."""
    out = []
    for chunk in re.split(r"\n\s*\n", (text or "").strip()):
        lines = [x.strip() for x in chunk.split("\n") if x.strip()]
        if not lines:
            continue
        if all(x.startswith(("- ", "* ")) for x in lines):
            out.append("<ul>" + "".join(f"<li>{bold(x[2:])}</li>"
                                        for x in lines) + "</ul>")
        else:
            out.append(f"<p>{bold(chr(10).join(lines))}</p>")
    return "".join(out)


_BOLD = re.compile(r"\*\*(.+?)\*\*", re.S)


def bold(text):
    return _BOLD.sub(r"<strong>\1</strong>", esc(text)).replace("\n", "<br>")


def doc_with_shots(text, shots):
    """Text that has pictures standing inside it, drawn where they stand."""
    def draw(m):
        return shots.img(m.group(1)) or ""
    return _BOLD.sub(r"<strong>\1</strong>",
                     _IMAGE_IN_TEXT.sub(draw, esc(text))).replace("\n", "<br>")


def doc_tile(name, value, sub="", cls=""):
    under = f'<div class="sub">{sub}</div>' if sub else ""
    return (f'<div class="tile"><div class="name">{esc(name)}</div>'
            f'<div class="value {cls}">{value}</div>{under}</div>')


def summary_tiles(s):
    """The figures of a selection, all of them in R.

    Money is not among them and not left out silently: the foot of the
    document says so, or a reader would take the absence for a journal that
    does not keep the figure."""
    if not s.trades:
        return '<p class="muted">No closed trade in this selection.</p>'
    wr = f"{s.wr:.1f}%" if s.decided else "-"
    payoff = f"{s.payoff:.2f}" if s.payoff is not None else "-"
    return (f'<div class="tiles">'
            + doc_tile("trades", str(s.trades),
                   f"{s.wins} won · {s.losses} lost · {s.be} break-even")
            + doc_tile("winrate", wr, "wins against wins and losses")
            + doc_tile("EV", r_or_dash(s.average_r),
                   f"over {s.measured} trade{'' if s.measured == 1 else 's'} "
                   f"with a measured R",
                   r_class(s.average_r))
            + doc_tile("Σ R", r_or_dash(s.sum_r), "the selection in risk units",
                   r_class(s.sum_r))
            + doc_tile("payoff", payoff, "R won for every R lost")
            + "</div>")


def anchor(t):
    """Where a trade stands in the file, so the list can point at it."""
    return "t-" + re.sub(r"[^A-Za-z0-9_-]", "-", t.id)


def latest_first(trades):
    """The order of a file: the latest exit on top, since the last trades are
    what is read first, and the pages turn in the same order as the list."""
    return sorted(trades, key=lambda x: (x.closed or x.opened, x.opened),
                  reverse=True)


def doc_trades_table(j, trades, linked=False):
    """The selection as a list: one line a trade, R the last word on it.
    When the trades stand in full further down the file, a line is the way
    to its trade: the pair is the link, and the whole line answers a click."""
    rows = ""
    for t in latest_first(trades):
        r = j.r(t.id)
        name = pair(t.pair)
        at = ""
        if linked:
            name = f'<a class="to" href="#{anchor(t)}">{name}</a>'
            at = f' class="go" data-to="{anchor(t)}"'
        rows += (f'<tr{at}><td class="dim">{day_text(t.opened, False)}</td>'
                 f'<td class="dim">{day_text(t.closed, False)}</td>'
                 f'<td>{name}</td><td>{esc(t.direction)}</td>'
                 f'<td>{esc(t.style)}</td>'
                 f'<td>{esc(t.result or "open")}</td>'
                 f'<td class="num {r_class(r)}">{r_or_dash(r)}</td></tr>')
    return (f'<div class="wide"><table class="list"><thead><tr><th>entry</th>'
            f'<th>exit</th><th>pair</th><th>side</th><th>style</th><th>result</th>'
            f'<th class="num">R</th></tr></thead><tbody>{rows}</tbody></table></div>'
            + (GO_SCRIPT if linked else ""))


# A line of the list opens its trade wherever it is pressed, not only on the
# pair. A link cannot be a table row, so this does it for the rows that carry
# one. Nothing here reaches the network: the file stays what it is.
GO_SCRIPT = ('<script>document.querySelectorAll("tr.go").forEach(function(r){'
             'r.addEventListener("click",function(e){if(!e.target.closest("a"))'
             'location.hash=r.dataset.to})})</script>')


def doc_rules_list(rules, broken, word, reasons=None):
    """The rules with a tick or a cross each, and the reason under a cross."""
    broken = set(broken or ())
    reasons = reasons or {}
    items = ""
    for rule in rules:
        why = ""
        if rule.number in broken and rule.number in reasons:
            why = f'<span class="why">{esc(reasons[rule.number])}</span>'
        detail = (f'<span class="detail">{esc(rule.detail)}</span>'
                  if rule.detail else "")
        items += (f'<li class="{"no" if rule.number in broken else "ok"}">'
                  f'<span class="n">{rule.number}</span>'
                  f'<span>{esc(rule.text)}{detail}{why}</span></li>')
    count = len(broken)
    line = (f"every rule {word}" if not count else
            f"{count} rule{'s' if count != 1 else ''} not {word}")
    return f'<ol class="rules">{items}</ol><p class="caption">{line}</p>'


def checklist_card(t, book):
    """What the trade was held to, when it was held to anything."""
    if book is None:
        return ""
    entry = book.checklist(t.setup)
    parts = [f'<p class="meta">{esc(book.name or book.id)}'
             + (f' · <b>{esc(book.version)}</b>' if book.version else "")
             + (f' · {esc(t.setup)}' if t.setup else "") + "</p>"]
    if t.deviations is None:
        parts.append('<p class="muted">The rules were not ticked for this '
                     'trade.</p>')
    elif entry:
        parts.append(doc_rules_list(entry, t.deviations, "met", t.reasons))
    if book.management and t.exit_deviations is not None:
        parts.append("<h3>Management</h3>"
                     + doc_rules_list(book.management, t.exit_deviations, "held",
                                  t.reasons))
    return f'<div class="card"><h2>Checklist</h2>{"".join(parts)}</div>'


def plan_named(root, t):
    """The plan a trade followed, in the one line a plan is named by. A plan
    deleted since leaves nothing, and the trade is shown without the row: a
    document says what it can stand behind."""
    if not t.plan or not store.safe_dir_name(t.plan):
        return ""
    try:
        return store.load_plan(root, t.plan).label
    except (OSError, ValueError):
        return ""


def trade_facts(root, j, t, rules=True):
    """The fields of a trade a reader is allowed to see, and only those.

    Risk stands in percent, which is what it is written as; what that percent
    was in money is the size of the account, and the account is not the
    subject here.

    `rules` is False in Plainbook Lite, which has no plan and no playbook: the
    rows that name them are not asked for, whatever the trade holds."""
    # the account is not named either: traders name accounts by their size
    r = j.r(t.id)
    rows = [("pair", pair(t.pair)),
            ("direction", esc(t.direction)),
            ("style", esc(t.style)),
            ("entry TF", esc(t.entry_tf)),
            ("execution", esc(", ".join(t.execution) or "-")),
            # the percent as it is kept, the way every page of the journal prints it
            ("risk", f"{store._number_to_text(t.risk)}%"),
            ("entry", esc(day_text(t.opened, t.opened_time))),
            ("exit", esc(day_text(t.closed, t.closed_time))),
            ("result", esc(t.result or "position open")),
            ("R", f'<b class="{r_class(r)}">{r_or_dash(r)}</b>')]
    plan = plan_named(root, t) if rules else ""
    if plan:
        rows.append(("plan", esc(plan)))
    if rules and t.playbook and (t.setup or t.playbook_version):
        rows.append(("setup", esc(" · ".join(x for x in (t.setup,
                                                         t.playbook_version) if x))))
    if t.note:
        rows.append(("note", esc(t.note)))
    return "".join(f'<tr><td class="dim">{esc(k)}</td><td>{v}</td></tr>'
                   for k, v in rows)


def account_word(account):
    """The account a selection was cut to, as it may leave the journal: its
    kind and nothing more. Its name and its id are the owner's words, and
    traders name accounts by their size, so neither goes."""
    if account is None:
        return "one account"
    return "one prop account" if account.is_prop else "one broker account"


def ways_strip(near, place):
    """The buttons of a trade page, the way the journal draws its own: back
    to the list on the left, the trades either side on the right with the
    place of this one between them. A neighbour that is not there is a
    button that cannot be pressed, so the row keeps its shape on the first
    page and the last."""
    before, after = near or (None, None)
    def button(t, word):
        if t is None:
            return f'<span class="btn off">{word}</span>'
        return f'<a class="btn" href="#{anchor(t)}">{word}</a>'
    n, of = place or (0, 0)
    counted = f'<span class="place">{n} of {of}</span>' if of else ""
    return ('<nav class="ways"><a class="btn" href="#trades">&larr; the list</a>'
            '<span class="turn">'
            + button(before, "&larr; previous") + counted
            + button(after, "next &rarr;") + "</span></nav>")


def trade_card(root, j, t, book=None, carry=True, heading=None, near=None,
               place=None, pictures=True, rules=True):
    """One trade whole: the facts, the checklist, the idea with its
    screenshots, the updates, the exit, the conclusions. In a file of many trades it is
    headed and stands as a page of its own, with the ways out above and
    below it: to the list, and to the trades on either side, `near` being
    the pair of them and `place` this trade's number and the count."""
    shots = trade_shots(root, t.id, carry, pictures)
    idea = ""
    for block in t.idea:
        pictures = "".join(shots.img(n, "idea screenshot") for n in block.images)
        idea += (f'<div class="block">'
                 + (f"<h3>{esc(block.tf)}</h3>" if block.tf else "")
                 + f'<div class="text">{bold(block.text)}</div>'
                 + (f'<div class="shots">{pictures}</div>' if pictures else "")
                 + "</div>")
    exits = "".join(shots.img(n, "exit screenshot") for n in t.exit_images)
    # a trade named by a heading stands in a list of trades: it takes the
    # anchor the list points at, and a way back to the list
    named = f'<h2>{esc(heading)}</h2>' if heading else ""
    ways = ways_strip(near, place) if heading else ""
    where = f' id="{anchor(t)}"' if heading else ""
    return (f'<section class="trade"{where}>{ways}'
            f'<div class="card">{named}'
            f'<p class="meta">{esc(t.id)}</p>'
            f'<table class="props">{trade_facts(root, j, t, rules)}</table></div>'
            + (checklist_card(t, book) if rules else "")
            + (f'<div class="card"><h2>Idea</h2>{idea}</div>' if idea else "")
            + (f'<div class="card"><h2>Updates</h2>'
               f'<div class="text shots">{doc_with_shots(t.updates, shots)}</div>'
               f'</div>' if t.updates.strip() else "")
            + (f'<div class="card"><h2>Exit moment</h2>'
               f'<div class="shots">{exits}</div></div>' if exits else "")
            + (f'<div class="card"><h2>Conclusions</h2>'
               f'<div class="text shots">{doc_with_shots(t.conclusions, shots)}</div>'
               f'</div>' if t.conclusions.strip() else "")
            + ways + "</section>")


# --- a plan ----------------------------------------------------------------
# A plan is written before the market opens and read back after: what was
# expected, what was to be done, what happened, and the trades taken under it.
# It carries no money either way; what its trades came to is said in R.

def plan_shots(root, plan_id, carry=True):
    return Shots(os.path.join(store.plan_dir(root, plan_id), store.SHOTS),
                 f"/plan-shot/{plan_id}", carry)


def plan_shot_names(k):
    """Every picture a plan holds, in the order the document draws them."""
    names = [n for block in k.analysis for n in block.images]
    for text in (k.plan, k.updates, k.review):
        names += _IMAGE_IN_TEXT.findall(text)
    return names


def weigh_plan(root, k):
    """What the file of a plan will weigh, in bytes."""
    return (empty_weight() + CARD
            + plan_shots(root, k.id).weight(plan_shot_names(k)))


def plan_outcome(j, trades):
    """What the trades tied to a plan came to, in one line and in R."""
    if not trades:
        return "no trade was tied to it"
    s = stats.summary(j, trades)
    open_now = sum(1 for t in trades if t.is_open)
    bits = [f"{len(trades)} trade" + ("" if len(trades) == 1 else "s")]
    if open_now:
        bits.append(f"{open_now} open")
    if s.trades:
        if s.decided:
            bits.append(f"WR {s.wr:.0f}%")
        bits.append(f"{r_or_dash(s.sum_r)} R")
    return " · ".join(bits)


def _plan_sides(k, trades):
    """The trades of a plan split by the narrative: (with it, against it), or
    None when the plan expected nothing in particular or has no trades. A
    plan that said "no trade" has no side, so all of its trades are against
    it. Both lines about it, the long and the short one, read the split from
    here."""
    side = {"bullish": "long", "bearish": "short"}.get(k.narrative)
    if not trades or not (side or k.narrative == "no trade"):
        return None
    if k.narrative == "no trade":
        return [], list(trades)
    return ([t for t in trades if t.direction == side],
            [t for t in trades if t.direction != side])


def plan_followed(j, k, trades):
    """Did the trades go the way the plan said? One line, or nothing when the
    plan expected nothing in particular. The page of a plan says the same
    line, and reads it from here so that the two cannot drift apart.

    A bullish plan is followed by a long and gone against by a short; a plan
    that said "no trade" is gone against by every trade taken under it."""
    sides = _plan_sides(k, trades)
    if sides is None:
        return ""
    with_it, against = sides

    def told(xs):
        if not xs:
            return "none"
        s = stats.summary(j, xs)
        words = f"{len(xs)} trade" if len(xs) == 1 else f"{len(xs)} trades"
        return words + (f" at {s.sum_r:+.2f} R" if s.trades else "")

    if k.narrative == "no trade":
        return f"the plan was not to trade; taken anyway: {told(trades)}"
    return f"with the narrative: {told(with_it)} · against it: {told(against)}"


def plan_followed_short(k, trades):
    """The same answer as `plan_followed` in a cell of a list: the counts and
    nothing else, `2 with · 1 against`, or `1 taken` for a plan that said no
    trade. Empty when there is nothing to say; a side with no trade is left
    out."""
    sides = _plan_sides(k, trades)
    if sides is None:
        return ""
    with_it, against = sides
    if k.narrative == "no trade":
        return f"{len(against)} taken"
    return " · ".join(f"{len(xs)} {word}" for xs, word in
                      ((with_it, "with"), (against, "against")) if xs)


def plan_facts(j, k, trades):
    """The fields of a plan a reader is shown: its days, the pair, what it
    expected, and what came of it."""
    until = (day_text(k.until, False) if k.until and k.until != k.day
             else "the same day")
    rows = [("from", esc(day_text(k.day, False))),
            ("until", esc(until)),
            ("pair", pair(k.pair)),
            ("narrative", esc(k.narrative or "-")),
            ("trades", esc(plan_outcome(j, trades)))]
    if k.voided:
        rows.append(("voided", esc(f"{day_text(k.voided, False)}, the reason "
                                   "is under Updates")))
    followed = plan_followed(j, k, trades)
    if followed:
        rows.append(("plan against fact", esc(followed)))
    return "".join(f'<tr><td class="dim">{esc(name)}</td><td>{value}</td></tr>'
                   for name, value in rows)


def plan_card(root, j, k, trades, carry=True):
    """One plan whole: the facts, the analysis with its screenshots, what
    was to be done, the updates written while it ran, the review, and the
    trades that were tied to it."""
    shots = plan_shots(root, k.id, carry)
    analysis = ""
    for block in k.analysis:
        pictures = "".join(shots.img(n, "analysis screenshot")
                           for n in block.images)
        analysis += (f'<div class="block">'
                     + (f"<h3>{esc(block.tf)}</h3>" if block.tf else "")
                     + f'<div class="text">{bold(block.text)}</div>'
                     + (f'<div class="shots">{pictures}</div>' if pictures else "")
                     + "</div>")

    def text_card(heading, text):
        if not text.strip():
            return ""
        return (f'<div class="card"><h2>{heading}</h2>'
                f'<div class="text shots">{doc_with_shots(text, shots)}</div></div>')

    tied = ""
    if trades:
        tied = (f'<div class="card"><h2>Trades of this plan</h2>'
                f'{doc_trades_table(j, trades)}'
                f'<p class="caption">{esc(plan_outcome(j, trades))}</p></div>')
    return (f'<section class="plan"><div class="card">'
            f'<p class="meta">{esc(k.id)}</p>'
            f'<table class="props">{plan_facts(j, k, trades)}</table></div>'
            + (f'<div class="card"><h2>Analysis</h2>{analysis}</div>'
               if analysis else "")
            + text_card("Plan", k.plan)
            + text_card("Updates", k.updates)
            + text_card("Review", k.review)
            + tied + "</section>")


def doc_slice_card(j, heading, rows):
    """A breakdown of the selection, in R. The column of money the journal
    prints here has no place in a document."""
    if not rows:
        return ""
    body, partial = "", False
    for value, s in rows:
        partial = partial or s.measured != s.trades
        shown = pair(value) if heading == "By pair" else esc(value)
        wr = f"{s.wr:.1f}%" if s.decided else "-"
        body += (f'<tr><td>{shown}</td><td class="num">{s.trades}</td>'
                 f'<td class="num">{wr}</td>'
                 f'<td class="num {r_class(s.sum_r)}">{r_or_dash(s.sum_r)}</td>'
                 f'<td class="num">{r_or_dash(s.average_r)}</td></tr>')
    # EV is worked out over the trades whose R could be measured (invariant 4),
    # so a card with a row that holds others says so under the table
    note = ('<p class="muted">EV is worked out over the trades with a measured R, '
            'which is not every closed trade here.</p>' if partial else "")
    return (f'<div class="card"><h2>{esc(heading)}</h2>'
            f'<table><thead><tr><th></th><th class="num">trades</th>'
            f'<th class="num">WR</th><th class="num">Σ R</th>'
            f'<th class="num">EV</th></tr></thead><tbody>{body}</tbody>'
            f'</table>{note}</div>')


def slices(j, trades):
    """The four breakdowns worth reading without the journal around them."""
    cuts = [("By pair", lambda t: [t.pair]),
            ("By style", lambda t: [t.style]),
            ("By direction", lambda t: [t.direction]),
            ("By entry TF", lambda t: [t.entry_tf or "not set"])]
    cards = ""
    for heading, key in cuts:
        cards += doc_slice_card(j, heading, stats.by_values(j, trades, key))
    return f'<div class="twin">{cards}</div>' if cards else ""


# --- the whole file ---------------------------------------------------------

def document(title, lead, body, note=""):
    """The file itself: one column, its own styles, nothing fetched from
    anywhere. It opens with no journal running and no network."""
    made = datetime.now().strftime("%d.%m.%Y")
    foot = ("Written in Plainbook, a plain-text trading journal. "
            f"Exported {made}. Sums of money, balances and account sizes are "
            "deliberately left out: the figures here are in R, the risk taken "
            "on the trade.")
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{esc(title)}</title>
<link rel="icon" href="{FAVICON}"><style>{CSS}</style></head><body>
{flags.SPRITE}
<div class="sheet">
{note}
<div class="doc-head"><div class="brand">{mark(17)}plainbook</div>
<h1>{esc(title)}</h1>
<p class="lead">{lead}</p></div>
{body}
<p class="foot">{foot}</p>
</div>
</body></html>"""


def trade_document(root, j, t, book=None, carry=True, note="", rules=True):
    lead = " · ".join(x for x in (day_text(t.opened, False), t.style,
                                  t.result or "position open") if x)
    return document(f"{t.pair} {t.direction}".strip(), esc(lead),
                    trade_card(root, j, t, book, carry, rules=rules), note)


def plan_document(root, j, k, trades, carry=True, note=""):
    span = day_text(k.day, False)
    if k.until and k.until != k.day:
        span += f" to {day_text(k.until, False)}"
    lead = " · ".join(x for x in (span, k.narrative,
                                  "voided" if k.voided else "") if x)
    title = k.title or ("Trading plan" if k.pair == PAIR_NOT_SET
                        else f"{k.pair} plan")
    return document(title, esc(lead), plan_card(root, j, k, trades, carry),
                    note)


def trade_pages(root, j, trades, book_of, carry, pictures=True, rules=True):
    """Every trade in full, each a page of its own that opens from the list:
    the file shows one at a time, and the heading of each leads to the list
    and to the trades on either side."""
    order = latest_first(trades)
    cards = ""
    for i, t in enumerate(order):
        near = (order[i - 1] if i else None,
                order[i + 1] if i + 1 < len(order) else None)
        cards += trade_card(root, j, t, book_of(t) if book_of else None, carry,
                            heading=f"{t.pair} {t.direction} · "
                                    f"{day_text(t.opened, False)}",
                            near=near, place=(i + 1, len(order)),
                            pictures=pictures, rules=rules)
    return f'<div class="trades">{cards}</div>'


# the line is of no use on paper, where nothing can be pressed
HOW_TO_OPEN = ' <span class="onscreen">Press a line to open the trade.</span>'


def selection_document(root, j, trades, title, lead, book_of=None,
                       shots=True, carry=True, note="", rules=True):
    """A stretch of the journal: the figures, the list, then every trade in
    full, a page each that opens from the list. `shots` says whether the
    pictures go with them."""
    closed = [t for t in trades if not t.is_open]
    s = stats.summary(j, closed)
    body = ('<div class="report">' + summary_tiles(s)
            + f'<div class="card" id="trades"><h2>The trades</h2>'
            f'{doc_trades_table(j, trades, linked=True)}'
            f'<p class="caption">{len(trades)} trade'
            f'{"" if len(trades) == 1 else "s"}, latest exit first.'
            f'{HOW_TO_OPEN}</p></div>'
            + slices(j, closed) + "</div>")
    body += trade_pages(root, j, trades, book_of, carry, shots, rules)
    return document(title, lead, body, note)


def report_document(root, j, r, text="", book_of=None, shots=False,
                    carry=True, note=""):
    """A month or a quarter as it is read in the journal, in R: the figures,
    the breakdowns, the trades, and the conclusions written under them."""
    closed = [t for t in r.trades if not t.is_open]
    # the period ends the moment the next one begins, so the day it is read
    # by is the one before that
    last = r.end - timedelta(days=1)
    lead = (f"{r.start:%d.%m.%Y} to {last:%d.%m.%Y} · "
            f"{r.total.trades} trade{'' if r.total.trades == 1 else 's'} closed")
    body = ('<div class="report">' + summary_tiles(r.total)
            + (f'<div class="card"><h2>Conclusions</h2>'
               f'<div class="text">{prose(text)}</div></div>' if text.strip() else "")
            + slices(j, closed)
            + f'<div class="card" id="trades"><h2>The trades</h2>'
            f'{doc_trades_table(j, r.trades, linked=bool(r.trades))}'
            f'<p class="caption">Every trade that closed inside the period, '
            f'latest exit first.{HOW_TO_OPEN if r.trades else ""}</p></div>'
            "</div>")
    body += trade_pages(root, j, r.trades, book_of, carry, shots)
    return document(r.name, esc(lead), body, note)


BAR_CSS = f"""/* The bar the journal shows above a preview. It is not part of the file that
   is sent: it is added by the server for the page you look at first. */
.bar{{position:sticky;top:0;z-index:5;display:flex;flex-wrap:wrap;gap:9px;
 align-items:center;background:{RAISED};border:1px solid {AXIS};
 border-radius:6px;padding:11px 14px;margin-bottom:22px}}
.bar .word{{color:{INK2};font-size:12px;margin-right:auto}}
.bar a{{display:inline-block;border:1px solid {AXIS};border-radius:4px;
 padding:5px 11px;color:{INK2};font-size:12px;text-decoration:none;
 white-space:nowrap}}
.bar a:hover{{border-color:{DIM};color:{INK}}}
.bar a.primary{{background:{ACCENT};border-color:{ACCENT};color:#07080c;
 font-weight:600}}
.bar a.on{{border-color:{ACCENT};color:{INK}}}
/* the stretch of a selection: a row of its own under the rest of the bar */
.bar .stretch{{flex-basis:100%;display:flex;flex-wrap:wrap;gap:9px;
 align-items:center;padding-top:9px;border-top:1px solid {AXIS}}}
.bar .stretch .word{{margin-right:2px}}
.bar form{{display:flex;flex-wrap:wrap;gap:7px;align-items:center;
 margin:0 0 0 auto}}
.bar input[type=date]{{background:{SURFACE};color:{INK};border:1px solid {AXIS};
 border-radius:4px;padding:4px 7px;font:12px {MONO};color-scheme:dark;
 box-sizing:border-box;height:28px}}
.bar input[type=date]:focus{{outline:none;border-color:{ACCENT}}}
.bar a:focus-visible,.bar button:focus-visible{{outline:2px solid {ACCENT};
 outline-offset:2px}}
.bar button{{background:transparent;border:1px solid {AXIS};border-radius:4px;
 padding:5px 11px;color:{INK2};font-size:12px;cursor:pointer;
 box-sizing:border-box;height:28px}}
.bar button:hover{{border-color:{DIM};color:{INK}}}
/* the button while the file is being built: still the button, visibly not
   waiting for another press */
.bar a.busy,.bar a.busy:hover{{background:{RAISED};border-color:{ACCENT};
 color:{INK2};cursor:progress;font-weight:400}}
"""


# --- the card: a trade as one picture ---------------------------------------
#
# A second way to share a trade, for a post or a message: one picture, the way
# a position card looks on an exchange. It is an SVG here and the page that
# shows it turns it into a PNG in the browser, because nothing here may need a
# library (invariant 6). Like the document above it, it asks the trade for
# each field it shows by name and holds no money: the pair, the side, the R,
# the day of the entry and, when the owner wrote it, the entry price. Nothing
# else is drawn, so a field added to a trade never reaches a card by itself.

REPO = "github.com/stop-loss-enjoyer/plainbook"

# The QR code of https://github.com/stop-loss-enjoyer/plainbook, 33 modules
# square, "#" dark and "." light, made once with
#   qrencode -l M -m 0 -t ASCII https://github.com/stop-loss-enjoyer/plainbook
# and kept as it came out. It is a constant because the address never changes
# and a QR encoder is a library, which invariant 6 does not allow; a test
# reads this very table back with zbarimg.
QR_ROWS = (
    "#######.##.#.#..#####..#..#######",
    "#.....#.#.##.#..#.#.#####.#.....#",
    "#.###.#.....#....#.##...#.#.###.#",
    "#.###.#.#####.#.#...#.#.#.#.###.#",
    "#.###.#....#..#.....#...#.#.###.#",
    "#.....#...##.##..######.#.#.....#",
    "#######.#.#.#.#.#.#.#.#.#.#######",
    "........##.......##.#...#........",
    "#.##.###..#.#.#.#########.#..#.##",
    "..#.##.#..#........##..#..##.####",
    "##.#.##.#.....#.##...#.#.#.###.##",
    "#......##..######.#......#.#.#..#",
    ".####.####.#...#..#..#.###.###.##",
    "...#...#..###...###..#..#..#.###.",
    "##...####.#.#####....#....#.##...",
    "....##..##.#....#.####.#####.##..",
    "..###.#...#..####..#.###.##.###..",
    "##......#.##...#.#..#######.##.##",
    "#######.#####.####..#.#.#..##.##.",
    "##.#.#..###.#..#...#.#.####.#....",
    ".##...##.###..#...#.#......#.####",
    "###.#..#..###..#.##..#.#..#..##.#",
    "..###.##.##.###.###..#.#.####..##",
    ".#####.#.###.##.#.##...##.##.#.##",
    "#..#.##.##.##..###....########.##",
    "........#####.####.##...#...##...",
    "#######.#####.#....##.###.#.#....",
    "#.....#.##....#.#...#####...###.#",
    "#.###.#..#.##.##.#.##..######.##.",
    "#.###.#.#.#.##...#####.#...#...##",
    "#.###.#.####..#....#..#...##.....",
    "#.....#..####..###.#..###..###..#",
    "#######.##..#######..#.#....#.#..",
)
QR_SIZE = len(QR_ROWS)
QR_QUIET = 4          # modules of white round it, the least a scanner wants
QR_PX = 7             # pixels a module takes on the card: a whole number, so
                      # that no module is cut by the rasteriser

CARD_W, CARD_H = 1200, 675
CARD_SANS = ("Inter,'Inter Variable',system-ui,-apple-system,'Segoe UI',Roboto,"
             "'Helvetica Neue',Arial,sans-serif")
# The card is the sign of the journal grown to a page: one candle with the
# code standing in it, on a rocket by default (the ruled lines of plain text
# are the Plain background). These tones are lighter than GOOD and BAD because
# the code is read off them: a phone needs the dark modules to stand well
# apart from the candle they are printed on.
CARD_UP, CARD_DOWN, CARD_FLAT = "#5ccb94", "#ea7a72", "#c9c9cf"
CARD_RULE, CARD_GHOST = "#191a1f", "#1d1f24"
CARD_LINE = 75        # the distance of the ruled lines; the text sits on them
CARD_LEFT = 72        # the left margin of the text
CARD_CANDLE_X = 950   # the middle of the candle
CARD_CANDLE_TOP = 118
CARD_LABEL = 78       # the part of the candle under the code, for the name


def qr_path():
    """The dark modules of the code as one path in module units: each run of
    dark modules in a row is a single bar, so a card carries a few hundred
    short strokes and not a thousand squares."""
    out = []
    for y, row in enumerate(QR_ROWS):
        x = 0
        while x < len(row):
            if row[x] != "#":
                x += 1
                continue
            start = x
            while x < len(row) and row[x] == "#":
                x += 1
            out.append(f"M{start} {y}h{x - start}v1h-{x - start}z")
    return "".join(out)


def card_qr(x, y, ink=GROUND):
    """The code alone, its first module at (x, y). What stands behind it is
    the candle's, which leaves the quiet zone round it."""
    return (f'<path transform="translate({x} {y}) scale({QR_PX})" '
            f'd="{qr_path()}" fill="{ink}" shape-rendering="crispEdges"/>')


def card_candle(tone):
    """The candle with the code in it and the name of the journal under the
    code. The body is as wide as the code and its quiet zone, so the quiet
    zone is the candle itself. The wicks end short of the edges: running off
    them, the thing reads as a sign on a pole."""
    side = (QR_SIZE + 2 * QR_QUIET) * QR_PX
    height = side + CARD_LABEL
    x, y = CARD_CANDLE_X - side // 2, CARD_CANDLE_TOP
    quiet = QR_QUIET * QR_PX
    word = y + side + 38
    return (f'<rect x="{CARD_CANDLE_X - 4}" y="38" width="8" height="{640 - 38}" '
            f'rx="4" fill="{tone}"/>'
            f'<rect x="{x}" y="{y}" width="{side}" height="{height}" rx="22" '
            f'fill="{tone}"/>'
            + card_qr(x + quiet, y + quiet)
            + f'<g transform="translate({CARD_CANDLE_X - 106} {y + side + 6})">'
              f'{mark(40, ink=GROUND, accent=GROUND)}</g>'
              f'<text x="{CARD_CANDLE_X - 56}" y="{word}" font-size="32" '
              f'font-weight="800" letter-spacing="-.4" fill="{GROUND}">Plainbook</text>')


def card_tint(tone, share_of):
    """The tone let down into the ground of the card by a share of 0 to 1."""
    ours = [int(tone[i:i + 2], 16) for i in (1, 3, 5)]
    ground = [int(GROUND[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(g + (o - g) * share_of):02x}"
                         for o, g in zip(ours, ground))


# the sky of the standard card, the same on every card so that it is one sign
CARD_STARS = ((90, 40), (250, 300), (480, 60), (610, 250), (700, 600), (1150, 60),
              (1160, 250), (380, 640), (560, 470), (30, 250), (1120, 630), (760, 110))


def card_rocket(direction, tone):
    """The standard background: a rocket going up for a long and coming down
    for a short, drawn here so that it is the journal's own. It takes the side
    from the trade and the colour from the result, and stays dark enough for
    the text to stand on it."""
    low, mid, deep = card_tint(tone, .17), card_tint(tone, .27), card_tint(tone, .09)
    place = ("translate(470 320) rotate(138) scale(1.18)" if direction == "short"
             else "translate(560 340) rotate(42) scale(1.18)")
    stars = "".join(f'<circle cx="{x}" cy="{y}" r="{2 + i % 3}" '
                    f'fill="{card_tint(tone, .35)}"/>'
                    for i, (x, y) in enumerate(CARD_STARS))
    return (f'{stars}<g transform="{place}">'
            f'<path d="M-56 158C-48 250 -20 330 0 420C20 330 48 250 56 158Z" fill="{low}"/>'
            f'<path d="M-28 158C-24 220 -10 270 0 320C10 270 24 220 28 158Z" fill="{mid}"/>'
            f'<path d="M-100 10L-196 176L-100 128ZM100 10L196 176L100 128Z" fill="{mid}"/>'
            f'<rect x="-60" y="120" width="120" height="34" rx="6" fill="{mid}"/>'
            f'<path d="M0 -320C92 -222 112 -80 100 120H-100C-112 -80 -92 -222 0 -320Z" '
            f'fill="{low}"/>'
            f'<path d="M0 -320C52 -265 80 -200 92 -130H-92C-80 -200 -52 -265 0 -320Z" '
            f'fill="{mid}"/>'
            f'<circle cy="-40" r="46" fill="{deep}"/>'
            f'<circle cy="-40" r="46" fill="none" stroke="{mid}" stroke-width="12"/></g>')


def card_small_candle(tone):
    """The code in the corner of a card with a picture: the same candle, cut
    down to what a scanner needs, so that the picture keeps the room."""
    px = 5
    side = (QR_SIZE + 2 * QR_QUIET) * px
    x, y = CARD_W - 28 - side, CARD_H - 28 - side
    middle = x + side // 2
    quiet = QR_QUIET * px
    return (f'<rect x="{middle - 3}" y="{y - 34}" width="6" height="{side + 60}" '
            f'rx="3" fill="{tone}"/>'
            f'<rect x="{x}" y="{y}" width="{side}" height="{side}" rx="16" fill="{tone}" '
            f'stroke="{GROUND}" stroke-width="10" paint-order="stroke"/>'
            f'<path transform="translate({x + quiet} {y + quiet}) scale({px})" '
            f'd="{qr_path()}" fill="{GROUND}" shape-rendering="crispEdges"/>')


def card_ghost(x, top, height, above, below):
    """A candle of the chart behind the card, there to be hardly seen."""
    return (f'<rect x="{x - 2}" y="{top - above}" width="4" '
            f'height="{height + above + below}" rx="2" fill="{CARD_GHOST}"/>'
            f'<rect x="{x - 28}" y="{top}" width="56" height="{height}" rx="6" '
            f'fill="{CARD_GHOST}"/>')


# what XML 1.0 will not carry in text: controls other than tab and line
# breaks, the surrogates, U+FFFE and U+FFFF. The pair is free text, and one
# of these in it makes the whole SVG unreadable to the browser that turns it
# into a PNG, so the card would come out as a broken picture
XML_REFUSED = re.compile("[^\x09\x0a\x0d\x20-\ud7ff\ue000-\ufffd"
                         "\U00010000-\U0010ffff]")

CARD_ROOM = 730       # the width the text may take, up to the candle
# the same beside a picture: the text ends at x = 512, where the fade (solid to
# x = 384, gone at x = 624) has about a third of its ground left under the text
CARD_PICTURE_ROOM = 440
CARD_PAIR_MAX, CARD_PAIR_MIN = 62, 22


def xml_clean(text):
    return XML_REFUSED.sub("", text or "")


def card_pair_name(t):
    """The pair as the card says it: the words the owner wrote, the way a
    trade with none is shown elsewhere, and nothing the picture cannot hold."""
    return xml_clean(t.pair).strip() or PAIR_NOT_SET


def card_width(text):
    """How many em a text takes, estimated on the wide side, since a name that
    comes out too small costs less than one that runs into the candle. The
    widths are of a bold sans: a pictograph 1.35 of an em, W and M 1.15, a wide
    or full width character (Chinese, Japanese, Korean, full width Latin) 1,
    m and w 0.95, any letter outside Latin 1.05 as a capital and 0.8 otherwise,
    another capital 0.72, everything else 0.62. It is a guess about fonts the
    page does not choose: `card_fit` in the page measures and has the last word."""
    em = 0.0
    for ch in text:
        if ord(ch) >= 0x1F000 or unicodedata.category(ch) == "So":
            em += 1.35
        elif ch in "WM":
            em += 1.15
        elif unicodedata.east_asian_width(ch) in ("W", "F"):
            em += 1.0
        elif ch in "mw":
            em += 0.95
        elif ord(ch) > 0x24F and ch.isalpha():
            em += 1.05 if ch.isupper() else 0.8
        elif ch.isupper():
            em += 0.72
        else:
            em += 0.62
    return em


def card_pair_size(name, room=CARD_ROOM):
    """The font size at which the estimated width of the pair (`card_width`)
    stands inside `room`, between a smallest and a largest size.

    A name that still does not fit at the smallest size is pressed by
    `card_pair_fence`, and `card_fit` in the page catches what the estimate
    missed."""
    em = max(card_width(name), 0.62)
    return max(CARD_PAIR_MIN, min(CARD_PAIR_MAX, int(room / em)))


def card_pair_fence(name, size, room=CARD_ROOM):
    """The textLength that pins a name to `room` when the estimate says it
    would pass it, and nothing when it fits."""
    if card_width(name) * size <= room:
        return ""
    return f' textLength="{room}" lengthAdjust="spacingAndGlyphs"'


def card_price(value):
    """The entry price as it was written, never in the form of an exponent:
    1e-05 would be read as a different kind of number on a picture. The
    shortest text that gives the same float back, then spelled out."""
    text = format(Decimal(repr(float(value))), "f")
    return text[:-2] if text.endswith(".0") else text


def card_r_size(figure, room=620, most=186):
    """The size of the figure, the R after it counted at about half its size."""
    return max(48, min(most, int(room / (len(figure) * 0.6 + 0.45))))


def card_r_text(r):
    """+2.40R, -1.00R; a break-even has no sign, as it has no side."""
    if abs(r) < 0.005:
        return "0.00R"
    return f"{r:+.2f}R"


def card_r_colour(r):
    """By the figure the card prints: +0.07R is a win, 0.00R is neither."""
    return {"good": CARD_UP, "bad": CARD_DOWN}.get(r_class(r), CARD_FLAT)


def card_title(t):
    """The title of the page of the card, which is also the tab's name."""
    return f"{card_pair_name(t)} {t.direction} card"


def card_label(t, r):
    """What a screen reader says of the picture: what it shows, in words."""
    return f"{card_pair_name(t)} {t.direction}, {card_r_text(r)}"


def card_file_name(t):
    """The name of the PNG when it is saved: the pair, the side and the day of
    the entry. The id of the trade is not in it, since the file goes where
    the owner sends it and the id is the journal's own."""
    pair = re.sub(r"[^A-Za-z0-9._-]+", "-", xml_clean(t.pair))[:40].strip("-")
    day = f"{t.opened:%Y-%m-%d}" if t.opened else ""
    return "plainbook-" + "-".join(x for x in (pair, t.direction, day) if x) + ".png"


def card_head(t, r):
    return (f'<svg xmlns="http://www.w3.org/2000/svg" id="card-svg" role="img" '
            f'aria-label="{esc(card_label(t, r))}" width="{CARD_W}" '
            f'height="{CARD_H}" viewBox="0 0 {CARD_W} {CARD_H}" '
            f'font-family="{CARD_SANS}">'
            f'<rect width="{CARD_W}" height="{CARD_H}" fill="{GROUND}"/>')


def card_pair_text(name, room):
    """The coins and the name on the second line. Returns the markup."""
    coins, coins_w = flags.standalone(name, CARD_LEFT, 92, 60)
    x = CARD_LEFT + coins_w + (18 if coins_w else 0)
    left = room - (x - CARD_LEFT)
    size = card_pair_size(name, left)
    return (f'{coins}<text id="card-pair" data-room="{left}" x="{x}" y="148" '
            f'font-size="{size}" font-weight="700" '
            f'letter-spacing="-1" fill="{INK}"{card_pair_fence(name, size, left)}>'
            f'{esc(name)}</text>')


def card_side_text(t):
    return (f'<text x="{CARD_LEFT + 2}" y="223" font-size="28" font-weight="700" '
            f'letter-spacing="6" fill="{INK2}">{esc((t.direction or "").upper())}</text>')


def card_figure(r, tone, y, room, most):
    figure = card_r_text(r)[:-1].replace("-", "\u2212")
    size = card_r_size(figure, room, most)
    return (f'<text x="{CARD_LEFT - 6}" y="{y}" font-size="{size}" font-weight="800" '
            f'letter-spacing="{-5 if size > 120 else -3}" fill="{tone}">{esc(figure)}'
            f'<tspan dx="10" font-size="{int(size * .56)}" font-weight="700" '
            f'letter-spacing="0">R</tspan></text>')


def card_fact(k, v, x, y, width):
    """A label and its value; the value is the one thing here of any length,
    so past `width` it is pressed, like the pair."""
    fence = (f' textLength="{width}" lengthAdjust="spacingAndGlyphs"'
             if card_width(v) * 30 > width else "")
    return (f'<text x="{x}" y="{y}" font-size="24" fill="{DIM}">{esc(k)}</text>'
            f'<text x="{x + (104 if k == "Opened" else 74)}" y="{y}" font-size="30" '
            f'font-weight="600" fill="{INK}"{fence}>{esc(v)}</text>')


def card_rows(t):
    rows = [("Opened", day_text(t.opened, False))]
    if t.entry_price is not None:
        rows.append(("Entry", card_price(t.entry_price)))
    return rows


def trade_card_svg(t, r, picture="", plain=False):
    """The card of a closed trade as one SVG, 1200 by 675 pixels.

    It is rasterised on its own from a data URL, so it may hold nothing that
    points outside itself: the coins bring their own drawings along
    (`flags.standalone`), a picture comes as a data URL, and there is no
    foreignObject and no font to fetch.

    `picture` is a data URL of the owner's and takes its own layout; `plain`
    is the ruled page with no rocket. Without either, the rocket of the side."""
    if picture:
        return card_with_picture(t, r, picture)
    name = card_pair_name(t)
    tone = card_r_colour(r)
    if plain:
        rules = "".join(f'<path d="M0 {y}H{CARD_W}" stroke="{CARD_RULE}" stroke-width="2"/>'
                        for y in range(CARD_LINE, CARD_H, CARD_LINE))
        back = rules + card_ghost(1146, 330, 170, 50, 44) + card_ghost(754, 380, 120, 46, 40)
    else:
        back = card_rocket(t.direction, tone)
    facts = "".join(card_fact(k, v, CARD_LEFT + 310 * i, 523, 330)
                    for i, (k, v) in enumerate(card_rows(t)))
    return (card_head(t, r) + back + card_candle(tone)
            + card_pair_text(name, CARD_ROOM) + card_side_text(t)
            + card_figure(r, tone, 448, 620, 186) + facts
            + f'<text x="{CARD_LEFT + 2}" y="598" font-size="23" fill="{INK2}">'
              f'{esc(REPO)}</text></svg>')


def card_with_picture(t, r, picture):
    """The card with a picture of the owner's. A picture usually says something
    across its whole width, a caption above all, so it is shown whole, against
    the right edge, and the text keeps to the left over a fade: the one
    gradient of the journal, which a picture cannot do without. The candle
    shrinks into the corner for the same reason."""
    name = card_pair_name(t)
    tone = card_r_colour(r)
    facts = "".join(card_fact(k, v, CARD_LEFT, 448 + 56 * i, 300)
                    for i, (k, v) in enumerate(card_rows(t)))
    fade = (f'<defs><linearGradient id="card-fade" x1="0" x2="1" y1="0" y2="0">'
            f'<stop offset=".32" stop-color="{GROUND}"/>'
            f'<stop offset=".52" stop-color="{GROUND}" stop-opacity="0"/>'
            f'</linearGradient></defs>'
            f'<rect width="{CARD_W}" height="{CARD_H}" fill="url(#card-fade)"/>')
    return (card_head(t, r)
            + f'<image href="{esc(picture)}" width="{CARD_W}" height="{CARD_H}" '
              f'preserveAspectRatio="xMaxYMid meet"/>' + fade
            + card_small_candle(tone)
            + card_pair_text(name, CARD_PICTURE_ROOM) + card_side_text(t)
            + card_figure(r, tone, 368, CARD_PICTURE_ROOM, 124) + facts
            + f'<g transform="translate({CARD_LEFT} 588)">{mark(32)}</g>'
              f'<text x="{CARD_LEFT + 42}" y="614" font-size="26" font-weight="700" '
              f'fill="{INK}">Plainbook</text>'
              f'<text x="{CARD_LEFT + 2}" y="646" font-size="17" fill="{INK2}">'
              f'{esc(REPO)}</text></svg>')


def card_thumb(kind, t=None, r=0.0):
    """The small picture of a background on the strip over the card: the
    rocket of this trade, or the ruled page, drawn from the card's own pieces
    so that what is pressed is what is got."""
    if kind == "plain":
        back = "".join(f'<path d="M0 {y}H{CARD_W}" stroke="{CARD_RULE}" stroke-width="4"/>'
                       for y in range(CARD_LINE, CARD_H, CARD_LINE))
    else:
        back = card_rocket(t.direction, card_r_colour(r))
    return (f'<svg viewBox="0 0 {CARD_W} {CARD_H}" width="96" height="54" '
            f'aria-hidden="true"><rect width="{CARD_W}" height="{CARD_H}" '
            f'fill="{GROUND}"/>{back}</svg>')


def card_ready(j, t):
    """A closed trade whose R could be worked out has a card; an open one does
    not, and neither does a close the journal cannot measure."""
    return not t.is_open and j.r(t.id) is not None


def card_preview(title, note, svg):
    """The page the card is looked at on: the strip of buttons above, the
    picture under it. The strip and its script are the server's; this only
    gives the picture room to be shown full width and to shrink on a phone."""
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{esc(title)}</title>
<link rel="icon" href="{FAVICON}"><style>{BAR_CSS}
body{{margin:0;background:{GROUND};color:{INK};
 font:13.5px/1.6 system-ui,-apple-system,"Segoe UI",sans-serif;
 -webkit-font-smoothing:antialiased}}
*{{box-sizing:border-box}}
:root{{color-scheme:dark}}
.sheet{{max-width:1200px;margin:0 auto;padding:22px 16px 40px}}
.bar a,.bar button{{line-height:18px;height:30px}}
.bar button.primary{{background:{ACCENT};border-color:{ACCENT};color:#07080c;
 font-weight:600}}
.cardpic > svg{{display:block;width:100%;height:auto}}
/* the row of backgrounds: part of the strip, never of the picture. It scrolls
   sideways, because the strip stays on screen and a row that wrapped would
   take the card from under it, however many pictures there are */
.bar .bgs{{gap:12px;min-width:0}}
.bar .rail{{flex:1 1 240px;min-width:0;display:flex;gap:12px;overflow-x:auto;
 padding:7px 8px 4px 0;scrollbar-width:thin;scrollbar-color:{AXIS} transparent}}
.bar .rail .pic{{flex:none}}
.bar .pic{{position:relative;display:inline-block}}
.bar a.thumb{{display:block;width:100px;height:auto;padding:2px;line-height:0;
 border:2px solid {AXIS};border-radius:5px;overflow:hidden}}
.bar a.thumb.on{{border-color:{ACCENT}}}
.bar a.thumb svg,.bar a.thumb img{{display:block;width:92px;height:52px;
 object-fit:cover;border-radius:3px}}
.bar .pic .cap{{display:block;color:{DIM};font-size:11px;line-height:1.4;
 margin-top:3px;text-align:center}}
.bar .pic form{{position:absolute;top:-6px;right:-6px;margin:0;display:block}}
.bar .pic button.x{{width:20px;height:20px;padding:0;line-height:16px;
 border-radius:50%;background:{RAISED};color:{INK2};font-size:14px}}
.bar .add{{display:inline-block;border:1px dashed {AXIS};border-radius:4px;
 padding:5px 11px;color:{INK2};font-size:12px;line-height:18px;cursor:pointer}}
.bar .add:hover{{border-color:{DIM};color:{INK}}}
.bar .add input{{position:absolute;width:1px;height:1px;opacity:0;
 overflow:hidden;pointer-events:none}}
.bar .add:focus-within{{outline:2px solid {ACCENT};outline-offset:2px}}
.bar .bgs form.up{{margin:0}}
.bar .said{{color:{ACCENT}}}
@media (max-width:760px){{.sheet{{padding:14px 12px 28px}}}}
</style></head><body>
<div class="sheet">
{note}
<div class="cardpic">{svg}</div>
</div>
</body></html>"""


CSS = f"""
*{{box-sizing:border-box}}
:root{{color-scheme:dark}}
body{{margin:0;background:{GROUND};color:{INK};
 font:13.5px/1.6 system-ui,-apple-system,"Segoe UI",sans-serif;
 -webkit-font-smoothing:antialiased}}
.sheet{{max-width:900px;margin:0 auto;padding:34px 22px 60px}}
h1{{font-size:26px;line-height:1.2;margin:0 0 6px;letter-spacing:-.01em}}
h2{{font-size:13px;font-weight:600;letter-spacing:.06em;text-transform:uppercase;
 color:{INK2};margin:0 0 12px}}
h3{{font-size:13px;margin:18px 0 8px;color:{INK}}}
p{{margin:0 0 10px}}
b,strong{{font-weight:600}}
.dim,.muted,.caption,.meta{{color:{DIM}}}
.caption{{font-size:12px;margin:10px 0 0}}
.meta{{font-size:12px;margin:0 0 12px}}
.good{{color:{GOOD}}}
.bad{{color:{BAD}}}
.num{{text-align:right;font-family:{MONO};font-variant-numeric:tabular-nums}}

.doc-head{{margin-bottom:22px;padding-bottom:18px;
 border-bottom:1px solid {AXIS}}}
.brand{{display:flex;align-items:center;gap:7px;color:{DIM};font-size:12px;
 letter-spacing:.04em;margin-bottom:14px}}
.brand .mark{{display:block}}
.lead{{color:{INK2};margin:0}}

.card{{background:{SURFACE};border:1px solid {EDGE};border-radius:6px;
 padding:16px 18px;margin-bottom:14px}}
.twin{{display:grid;grid-template-columns:1fr 1fr;gap:14px;align-items:start}}
.twin .card{{margin-bottom:0}}
.twin{{margin-bottom:14px}}

.tiles{{display:grid;grid-template-columns:repeat(auto-fit,minmax(158px,1fr));
 background:{SURFACE};border:1px solid {EDGE};border-radius:6px;
 overflow:hidden;margin-bottom:14px}}
.tile{{padding:12px 15px 13px;border-right:1px solid {EDGE};
 border-bottom:1px solid {EDGE};margin:0 -1px -1px 0}}
.tile .name{{color:{DIM};font-size:11px;letter-spacing:.06em;
 text-transform:uppercase}}
.tile .value{{font:600 21px/1.25 {MONO};margin-top:4px}}
.tile .sub{{color:{DIM};font-size:11.5px;margin-top:3px}}

table{{width:100%;border-collapse:collapse;font-size:12.5px}}
th{{text-align:left;font-weight:600;color:{DIM};font-size:11px;
 letter-spacing:.05em;text-transform:uppercase;padding:0 10px 7px 0;
 border-bottom:1px solid {AXIS}}}
td{{padding:7px 10px 7px 0;border-bottom:1px solid {GRID};vertical-align:top}}
tr:last-child td{{border-bottom:none}}
th.num,td.num{{padding-right:0}}
table.props td:first-child{{width:150px;white-space:nowrap}}
table.list td{{white-space:nowrap}}
/* A file of many trades reads as pages: the report is one, and each trade
   is one of its own, opened from a line of the list and closed by the way
   back in its heading. The address of the page is the hash, so the browser's
   own Back works, and a file opened fresh shows the report. */
a.to{{color:{INK};text-decoration:none;border-bottom:1px solid {AXIS}}}
tr.go{{cursor:pointer}}
tr.go:hover td{{background:{RAISED}}}
tr.go:hover a.to{{border-color:{DIM}}}
.trade[id]{{display:none;scroll-margin-top:190px}}
.trade[id]:target{{display:block}}
.sheet:has(.trade[id]:target) .report{{display:none}}
.ways{{display:flex;flex-wrap:wrap;gap:8px;align-items:center;
 justify-content:space-between;margin-bottom:14px}}
.ways .turn{{display:flex;gap:8px;align-items:center}}
.ways .place{{color:{DIM};font:12px/1 {MONO};font-variant-numeric:tabular-nums;
 padding:0 6px}}
.btn{{display:inline-block;background:transparent;border:1px solid {AXIS};
 color:{INK2};padding:5px 11px;border-radius:4px;cursor:pointer;
 font:12px/1.4 system-ui,sans-serif;letter-spacing:.01em;white-space:nowrap;
 text-decoration:none}}
.btn:hover{{border-color:{DIM};color:{INK}}}
.btn.off,.btn.off:hover{{color:{DIM};border-color:{GRID};cursor:default;
 opacity:.6}}
/* the strip under the trade is the one you reach after the pictures; the
   card above it has its own gap */
.trade>.ways:last-child{{margin:0 0 14px}}
.sprite{{position:absolute;width:0;height:0;overflow:hidden}}
.pair{{display:inline-flex;align-items:center;gap:7px;white-space:nowrap}}
.pair .pi{{flex:none;display:block}}
td .pair{{vertical-align:middle}}

.text{{white-space:normal;overflow-wrap:anywhere}}
.block{{margin-bottom:20px}}
.block:last-child{{margin-bottom:0}}
.shots{{display:flex;flex-direction:column;gap:12px;margin-top:12px}}
.shots img{{display:block;width:100%;height:auto;border:1px solid {AXIS};
 border-radius:5px;background:{GROUND}}}
/* a text with pictures standing inside it is a paragraph, not a column: in a
   flex column the bold date of an update and the words after it become two
   items and the line breaks at the colon */
.text.shots{{display:block}}
.text.shots img{{margin:12px 0}}

ol.rules{{list-style:none;margin:0;padding:0;counter-reset:none}}
ol.rules li{{display:flex;gap:10px;padding:7px 0;
 border-bottom:1px solid {GRID}}}
ol.rules li:last-child{{border-bottom:none}}
ol.rules .n{{flex:none;width:22px;height:22px;border-radius:50%;
 display:inline-flex;align-items:center;justify-content:center;
 font:600 11px/1 {MONO};border:1px solid {AXIS};color:{DIM}}}
ol.rules li.ok .n{{color:{GOOD};border-color:rgba(72,172,122,.45)}}
ol.rules li.no .n{{color:{BAD};border-color:rgba(208,92,85,.5)}}
ol.rules li.no{{color:{INK}}}
ol.rules .detail,ol.rules .why{{display:block;color:{DIM};font-size:12px;
 margin-top:2px}}
ol.rules .why{{color:{WARN}}}
ul{{margin:0 0 10px;padding-left:18px}}

.foot{{color:{DIM};font-size:11.5px;line-height:1.6;margin-top:26px;
 padding-top:14px;border-top:1px solid {AXIS}}}

{BAR_CSS}
@media (max-width:760px){{
 .twin{{grid-template-columns:1fr}}
 .sheet{{padding:20px 14px 40px}}
 table.list td,table.list th{{white-space:normal}}
 /* seven columns are wider than a phone even wrapped: the list scrolls
    inside its card, and the R column is not cut off at the page's edge */
 .wide{{overflow-x:auto}}
}}

/* Paper. The journal is dark because a screen at night is looked at for
   hours; a printer would spend a cartridge on that ground, and a PDF made
   from it is unreadable on paper. So print inverts the theme and drops
   everything that only helps on a screen. */
@media print{{
 :root{{color-scheme:light}}
 body{{background:#fff;color:#16161a;font-size:10.5pt}}
 .sheet{{max-width:none;padding:0}}
 .bar,.ways{{display:none}}
 a.to{{border:none}}
 .trade[id],.report{{display:block}}
 .sheet:has(.trade[id]:target) .report{{display:block}}
 /* each trade of a list starts a sheet, the way the report above it ends one */
 .report + .trades > .trade:first-child{{break-before:page;page-break-before:always}}
 .onscreen{{display:none}}
 h1{{font-size:20pt}}
 h2{{color:#5c5c66}}
 .dim,.muted,.caption,.meta,.tile .name,.tile .sub,.foot{{color:#5c5c66}}
 .good{{color:#1d7a4f}}
 .bad{{color:#a8342d}}
 h3,ol.rules li.no{{color:#16161a}}
 .card,.tiles{{background:#fff;border-color:#d5d5dc}}
 .tile{{border-color:#d5d5dc}}
 /* A card is not held together: one with three chart screenshots in it is
    taller than a sheet, and a card that refuses to be cut leaves the page
    before it empty. What must not be cut is a picture, a row and a rule. */
 tr,.tile,ol.rules li,.block h3{{break-inside:avoid;page-break-inside:avoid}}
 h1,h2,h3{{break-after:avoid;page-break-after:avoid}}
 th{{border-color:#c8c8d0}}
 td{{border-color:#e6e6ec}}
 ol.rules li{{border-color:#e6e6ec}}
 ol.rules .n{{border-color:#c8c8d0}}
 .shots img{{border-color:#d5d5dc;background:#fff;
  break-inside:avoid;page-break-inside:avoid}}
 .doc-head{{border-color:#c8c8d0}}
 .foot{{border-color:#c8c8d0}}
 /* a trade starts its own sheet, the way a folder of printed trades is read:
    one trade, one page. Written off what stands before it, so that a document
    of a single trade does not put a page break under its own title */
 .card + .trade,.twin + .trade,.trade + .trade{{
  break-before:page;page-break-before:always}}
 .trade .card{{border:none;padding:0 0 14px}}
}}
@page{{margin:14mm}}
"""
