#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Reading and writing the journal: files <-> objects from model.py.

Layout, with `journal/` and its two service folders under the root the
server was given (PLAINBOOK_ROOT, or the project folder):

    journal/accounts/<id>.md
    journal/adjustments/<id>.md
    journal/trades/<id>/trade.md, shots/*.png
    journal/plans/<id>/plan.md, shots/*.png
    journal/playbooks/<id>/playbook.md, versions/<label>.md, shots/*.png
    journal/notes/<id>/note.md, shots/*.png
    journal/cards/YYYY-MM-DD.md, YYYY-Www.md
    journal/reports/<period>.md
    journal/card-pictures/<name>.png|jpg|gif|webp   the owner's backgrounds for a trade card
    journal/vocabulary.md, pairs.md, settings.md
    .trash/                deleted records, restorable from the Accounts tab
    .drafts/               pictures pasted into forms not yet submitted

A trade body has four sections: "Idea" (sub-sections per timeframe, text and
screenshots), "Exit" (screenshots), "Conclusions" and "Updates" (free
markdown, kept as is). Text written by hand above the first of them, or
under "Exit", is kept as it is too.
"""
import math
from decimal import Decimal
import os
import pickle
import re
import shutil
import threading
import time
import unicodedata
from datetime import datetime, timedelta

from . import mdfile
from .model import (Trade, Account, Adjustment, IdeaBlock, Card, Week, Graded,
                    Playbook, Setup, Rule, PLAYBOOK_KEYS,
                    Plan, Note, TRADE_KEYS, ACCOUNT_KEYS, ADJUSTMENT_KEYS, CARD_KEYS,
                    WEEK_KEYS, PLAN_KEYS, NOTE_KEYS, CARD_SECTIONS, WEEK_SECTIONS,
                    PAIR_NOT_SET, STYLES, TIMEFRAMES, EXECUTION, RecordError)

JOURNAL = "journal"
TRASH = ".trash"            # deleted records: outside git, but not gone
TRADES, ACCOUNTS, ADJUSTMENTS, REPORTS = "trades", "accounts", "adjustments", "reports"
CARDS = "cards"             # the reviews: a file per day, a file per week
PLANS = "plans"             # trading plans, a folder each, like a trade
PLAYBOOKS = "playbooks"     # the standing rules, a folder each
NOTES = "notes"             # market notes, a folder each, with their shots
TRADE_FILE = "trade.md"
PLAN_FILE = "plan.md"
PLAYBOOK_FILE = "playbook.md"
NOTE_FILE = "note.md"
SHOTS = "shots"
CARD_PICTURES = "card-pictures"   # the owner's own backgrounds of a trade card, a file each
CARD_PICTURE_MAX = 8 * 1024 * 1024


def record_path(name):
    """The path of a picture as a record writes it: `shots/<name>`, with the
    slash of markdown and of a URL, whatever the system. os.path.join would
    put a backslash in on Windows, and a record with a backslash in it stops
    showing its pictures the day the folder is copied to another system."""
    return SHOTS + "/" + name

_IMAGE = re.compile(r"^!\[(?P<alt>[^\]]*)\]\((?P<src>[^)]+)\)\s*$")
# a day and a week share the cards folder, and the name of the file says which
# one a file is: 2026-08-30.md against 2026-W36.md
_WEEK_FILE = re.compile(r"^\d{4}-W\d{2}\.md\Z")
_CARD_FILE = re.compile(r"^\d{4}-\d{2}-\d{2}\.md\Z")


# --- small conversions -----------------------------------------------------

def _date(s):
    """'2025-06-25' or '2025-06-25 14:30' -> (datetime, is the time known)."""
    if not s:
        return None, False
    s = str(s).strip().replace("T", " ")
    if " " in s:
        return datetime.strptime(s[:16], "%Y-%m-%d %H:%M"), True
    return datetime.strptime(s, "%Y-%m-%d"), False


def _date_to_text(dt, with_time=False):
    if dt is None:
        return ""
    if with_time:
        return dt.strftime("%Y-%m-%d %H:%M")
    return dt.strftime("%Y-%m-%d")


def _text(v):
    """A header value as a string.

    An empty key (`pnl $:` with nothing after it) parses into an empty LIST,
    that is how lists are written in a header. str() would turn it into "[]",
    which would show up in the interface and break number parsing."""
    if v is None or isinstance(v, (list, tuple)):
        return ""
    return str(v)


def _number(s):
    text = _text(s).replace(",", ".").replace("$", "").strip()
    if not text:
        return None
    x = float(text)
    # nan and inf parse, and one of them would take over every sum it joins
    if not math.isfinite(x):
        raise ValueError(f"{text!r} is not a number")
    return x


def _number_to_text(x):
    """Whole numbers are written without a .0 tail, so the file reads better.
    Anything else is the shortest repr, written without an exponent and
    rounded nowhere: a small figure such as 0.00004 must not become 0 on a
    save. Zero (and -0.0) is written as 0."""
    if x is None:
        return ""
    x = float(x)
    if x == 0:
        return "0"
    return str(int(x)) if x.is_integer() else format(Decimal(repr(x)), "f")


def _price_to_text(x):
    """A price as it was typed, to its last digit: 1.08452 and 0.00001234
    stay as they are, and so does a price of more than ten significant digits
    (a coin quoted in many decimals, a thin tick on a big number)."""
    return _number_to_text(float(x))


def _reasons(lines):
    """'6: closed at the news' lines -> {6: 'closed at the news'}."""
    out = {}
    for line in lines:
        number, _, why = str(line).partition(":")
        if number.strip().isdecimal() and why.strip():
            out[int(number)] = why.strip()
    return out


def _list(v):
    if not v:
        return []
    return list(v) if isinstance(v, (list, tuple)) else [v]


# --- trade: object <-> text ------------------------------------------------

def trade_to_text(t):
    head = {}
    head["id"] = t.id
    head["account"] = t.account
    head["pair"] = t.pair or PAIR_NOT_SET
    head["direction"] = t.direction
    head["style"] = t.style
    if t.entry_tf:                       # never an empty value in a header
        head["entry tf"] = t.entry_tf
    head["execution"] = _list(t.execution)
    head["risk %"] = _number_to_text(t.risk)
    head["entry"] = _date_to_text(t.opened, t.opened_time)
    if t.result is not None:
        head["result"] = t.result
        head["pnl $"] = _number_to_text(t.pnl)
    # the exit date is kept on a trade without a result too, or a save would
    # drop what the file says
    if t.closed is not None:
        head["exit"] = _date_to_text(t.closed, t.closed_time)
    if t.breakeven is not None:
        head["stop at breakeven"] = _date_to_text(t.breakeven, True)
    if t.note:
        head["note"] = t.note
    if t.plan:
        head["plan"] = t.plan
    if t.playbook:
        head["playbook"] = t.playbook
        if t.playbook_version:
            head["playbook version"] = t.playbook_version
        if t.setup:
            head["setup"] = t.setup
        # the key stands, empty, for a trade ticked against every rule; a trade
        # tied to the playbook later, never ticked, does not carry it
        if t.deviations is not None:
            head["deviations"] = [str(n) for n in t.deviations]
        if t.exit_deviations is not None:
            head["exit deviations"] = [str(n) for n in t.exit_deviations]
        if t.reasons:
            head["reasons"] = [f"{n}: {why}" for n, why in sorted(t.reasons.items())]
    for attr, key in (("entry_price", "entry price"), ("stop_price", "stop price"),
                      ("target_price", "target price"), ("exit_price", "exit price"),
                      ("best_price", "best price"), ("worst_price", "worst price")):
        value = getattr(t, attr)
        if value is not None:
            head[key] = _price_to_text(value)
    if t.notion_id:
        head["notion id"] = t.notion_id
    head.update(t.extra)

    known = TRADE_HEADINGS
    parts = []
    if t.preamble.strip():
        parts.append(_escape(t.preamble.strip(), known))
    if t.idea:
        parts.append("## Idea")
        for block in t.idea:
            parts.append(f"### {block.tf}" if block.tf else "###")
            if block.text.strip():
                parts.append(_escape_blocks(_escape(block.text.strip(), known)))
            parts.extend(f"![]({src})" for src in block.images)
    if t.updates.strip():
        parts.append("## Updates")
        parts.append(_escape(t.updates.strip(), known))
    if t.exit_images or t.exit_text.strip():
        parts.append("## Exit")
        if t.exit_text.strip():
            parts.append(_escape(t.exit_text.strip(), known))
        parts.extend(f"![]({src})" for src in t.exit_images)
    if t.conclusions.strip():
        parts.append("## Conclusions")
        parts.append(_escape(t.conclusions.strip(), known))
    return mdfile.dump(head, "\n\n".join(parts))


def text_to_trade(text):
    head, body = mdfile.parse(text)
    known = {key for _, key in TRADE_KEYS}
    opened, with_time = _date(head.get("entry"))
    closed, closed_with_time = _date(head.get("exit"))
    t = Trade(
        id=_text(head.get("id")),
        account=_text(head.get("account")),
        pair=_text(head.get("pair")) or PAIR_NOT_SET,
        direction=_text(head.get("direction")),
        style=_text(head.get("style")),
        entry_tf=_text(head.get("entry tf")),
        execution=_list(head.get("execution")),
        risk=_number(head.get("risk %")) or 0.0,
        opened=opened,
        opened_time=with_time,
        result=(_text(head.get("result")) or None),
        pnl=_number(head.get("pnl $")),
        closed=closed,
        closed_time=closed_with_time,
        breakeven=_date(head.get("stop at breakeven"))[0],
        note=_text(head.get("note")),
        plan=_text(head.get("plan")),
        playbook=_text(head.get("playbook")),
        playbook_version=_text(head.get("playbook version")),
        setup=_text(head.get("setup")),
        deviations=(None if "deviations" not in head else
                    [int(x) for x in _list(head.get("deviations")) if str(x).strip()]),
        exit_deviations=(None if "exit deviations" not in head else
                         [int(x) for x in _list(head.get("exit deviations"))
                          if str(x).strip()]),
        reasons=_reasons(_list(head.get("reasons"))),
        entry_price=_number(head.get("entry price")),
        stop_price=_number(head.get("stop price")),
        target_price=_number(head.get("target price")),
        exit_price=_number(head.get("exit price")),
        best_price=_number(head.get("best price")),
        worst_price=_number(head.get("worst price")),
        notion_id=_text(head.get("notion id")),
        extra={k: v for k, v in head.items() if k not in known},
    )
    t.preamble, sections = _cut(body, TRADE_HEADINGS)
    t.idea = _parse_idea(sections.get("Idea", ""))
    t.exit_text, t.exit_images = _text_and_images(sections.get("Exit", ""))
    t.conclusions = sections.get("Conclusions", "").strip()
    t.updates = sections.get("Updates", "").strip()
    return t


# The sections of a trade, a plan and the cards are typed in the interface,
# and a typed line starting with `## ` used to read back as a heading of its
# own: the text under it went into another section, or nowhere, and the next
# save wrote the loss to the disk. So such a record is cut only at the
# headings it writes itself, and any other `## ` line is text of the section
# it stands in. A typed line that is one of those very headings goes to the
# disk with a space in front, which markdown still draws as a heading and the
# reader takes off again.
TRADE_HEADINGS = ("Idea", "Updates", "Exit", "Conclusions")
PLAN_HEADINGS = ("Analysis", "Plan", "Updates", "Review")
CARD_HEADINGS = tuple(h for _, h, _ in CARD_SECTIONS) + ("Trades",)
WEEK_HEADINGS = tuple(h for _, h, _ in WEEK_SECTIONS) + ("Trades",)


def _is_heading(line, known):
    return line.startswith("## ") and line[3:].strip() in known


# Every line that is a heading behind any number of spaces gets one more on
# the way out and loses one on the way in, so a line typed with a space in
# front of it already comes back as it was typed.
def _escape(text, known):
    return "\n".join(" " + line if _is_heading(line.lstrip(" "), known) else line
                     for line in text.split("\n"))


def _unescape(text, known):
    return "\n".join(line[1:] if line[:1] == " " and _is_heading(line.lstrip(" "), known)
                     else line for line in text.split("\n"))


# Three hashes alone or followed by a space start a block of an idea, an
# analysis or a note, so the same line inside a block's text gets one space
# more on the way out and loses it on the way in.
def _is_block_line(line):
    return line.startswith("### ") or line.strip() == "###"


def _escape_blocks(text):
    return "\n".join(" " + line if _is_block_line(line.lstrip(" ")) else line
                     for line in text.split("\n"))


def _unescape_blocks(text):
    return "\n".join(line[1:] if line[:1] == " " and _is_block_line(line.lstrip(" "))
                     else line for line in text.split("\n"))


def _put(sections, name, text):
    """A heading met twice keeps both texts, the later one below."""
    sections[name] = (sections[name] + "\n\n" + text).strip() if sections.get(name) else text


def _own_links(body):
    """The links to the record's own pictures in the one spelling the code
    looks for, `shots/name`. Windows wrote a backslash before 1.7 and a hand
    may write `./shots/`: no file is found under either, and a save used to
    drop the picture such a link names."""
    return re.sub(r"!\[\]\((?:\.[/\\]+)?shots[/\\]+([^)]+)\)", r"![](shots/\1)", body)


def _cut(body, known):
    """Body -> (the text above the first heading, {heading: the text under
    it}), cut only at the `## ` lines named in `known`."""
    body = _own_links(body)
    sections, name, buf, preamble = {}, None, [], ""
    for line in body.split("\n"):
        if _is_heading(line, known):
            if name is None:
                preamble = "\n".join(buf).strip()
            else:
                _put(sections, name, "\n".join(buf).strip())
            name, buf = line[3:].strip(), []
        else:
            buf.append(line)
    if name is None:
        preamble = "\n".join(buf).strip()
    else:
        _put(sections, name, "\n".join(buf).strip())
    return (_unescape(preamble, known),
            {k: _unescape(v, known) for k, v in sections.items()})


def _split_sections(body):
    """Body -> {heading of '## X': the text under it}."""
    sections, name, buf = {}, None, []
    for line in body.split("\n"):
        if line.startswith("## "):
            if name is not None:
                _put(sections, name, "\n".join(buf).strip())
            name, buf = line[3:].strip(), []
        else:
            buf.append(line)
    if name is not None:
        _put(sections, name, "\n".join(buf).strip())
    return sections


def _parse_idea(text):
    blocks, tf, buf = [], None, []

    def close():
        if tf is None and not "".join(buf).strip():
            return
        body, images = _text_and_images(_unescape_blocks("\n".join(buf)))
        blocks.append(IdeaBlock(tf=tf or "", text=body, images=images))

    for line in text.split("\n"):
        if line.startswith("### ") or line.rstrip() == "###":
            close()
            tf, buf = line[4:].strip(), []
        else:
            buf.append(line)
    close()
    return blocks


def _text_and_images(chunk):
    """Split image lines from the text, keeping the order of the images.
    Only a picture of the record's own folder is an image here: a typed
    `![x](http://...)` is the owner's text, and the save writes images apart
    from the text, so one taken for an image would be gone on the next save."""
    lines, images = [], []
    for line in chunk.split("\n"):
        m = _IMAGE.match(line.strip())
        # records written on Windows before 1.7 carry a backslash;
        # read them as the same picture, and the next save writes them right
        src = m.group("src").replace("\\", "/") if m else ""
        if src.startswith(SHOTS + "/"):
            images.append(src)
        else:
            lines.append(line)
    return "\n".join(lines).strip(), images


# --- account and adjustment: object <-> text -------------------------------

def account_to_text(a):
    head = {"id": a.id, "name": a.name or a.id, "kind": a.kind,
            "start balance": _number_to_text(a.start_balance),
            "currency": a.currency, "archived": "yes" if a.archived else "no"}
    if a.firm:
        head["firm"] = a.firm
    # the rules are written only when set, so a broker account keeps the few
    # lines it always had
    for key, value in (("daily loss limit", a.daily_loss_limit),
                       ("daily loss limit %", a.daily_loss_percent),
                       ("max loss", a.max_loss), ("profit target", a.profit_target)):
        if value is not None:
            head[key] = _number_to_text(value)
    # both switches are on unless the file says no, so an account written
    # before they existed reads as it always did
    if not a.daily_counts_closed:
        head["daily limit counts closed"] = "no"
    if not a.daily_counts_open:
        head["daily limit counts open risk"] = "no"
    if a.max_loss is not None:
        head["max loss mode"] = a.max_loss_mode
    if a.min_days is not None:
        head["min trading days"] = str(a.min_days)
    if a.day_start and a.day_start != "00:00":
        head["day starts at"] = a.day_start
    if a.zone:
        head["time zone"] = a.zone
    if a.notion_id:
        head["notion id"] = a.notion_id
    head.update(a.extra)
    return mdfile.dump(head, a.note)


def text_to_account(text):
    head, body = mdfile.parse(text)
    known = {key for _, key in ACCOUNT_KEYS}
    limit = _number(head.get("daily loss limit"))
    percent = _number(head.get("daily loss limit %"))
    days = _number(head.get("min trading days"))
    # an account written before the kind existed and carrying a daily loss
    # limit was a prop account; that limit was the only prop rule there was
    kind = _text(head.get("kind")) or (
        "prop" if limit is not None or percent is not None else "broker")
    return Account(
        id=_text(head.get("id")),
        name=_text(head.get("name")),
        kind=kind,
        firm=_text(head.get("firm")),
        start_balance=_number(head.get("start balance")) or 0.0,
        currency=_text(head.get("currency")) or "USD",
        archived=_text(head.get("archived")).strip().lower() in ("yes", "true", "1"),
        daily_loss_limit=limit,
        daily_loss_percent=percent,
        daily_counts_closed=_switch(head.get("daily limit counts closed")),
        daily_counts_open=_switch(head.get("daily limit counts open risk")),
        max_loss=_number(head.get("max loss")),
        max_loss_mode=_text(head.get("max loss mode")) or "static",
        profit_target=_number(head.get("profit target")),
        min_days=int(days) if days is not None else None,
        day_start=_text(head.get("day starts at")) or "00:00",
        zone=_text(head.get("time zone")),
        notion_id=_text(head.get("notion id")),
        note=body.strip(),
        extra={k: v for k, v in head.items() if k not in known},
    )


def _switch(v):
    """A setting that is on unless the file says no."""
    return _text(v).strip().lower() not in ("no", "false", "0", "off")


def adjustment_to_text(c):
    head = {"id": c.id, "account": c.account, "kind": c.kind,
            "amount": _number_to_text(c.amount),
            "date": _date_to_text(c.day, getattr(c, "day_time", False))}
    head.update(c.extra)
    return mdfile.dump(head, c.comment)


def text_to_adjustment(text):
    head, body = mdfile.parse(text)
    known = {key for _, key in ADJUSTMENT_KEYS}
    day, timed = _date(head.get("date"))
    return Adjustment(
        id=_text(head.get("id")),
        account=_text(head.get("account")),
        kind=_text(head.get("kind")),
        amount=_number(head.get("amount")) or 0.0,
        day=day,
        day_time=timed,
        comment=body.strip(),
        extra={k: v for k, v in head.items() if k not in known},
    )


# --- trading plan: object <-> text -----------------------------------------

def plan_to_text(k):
    head = {"id": k.id}
    if k.title:
        head["title"] = k.title
    head["pair"] = k.pair or PAIR_NOT_SET
    if k.narrative:
        head["narrative"] = k.narrative
    head["from"] = _date_to_text(k.day)
    if k.until and k.until != k.day:
        head["until"] = _date_to_text(k.until)
    if k.voided:
        head["voided"] = _date_to_text(k.voided)
    head.update(k.extra)

    parts = [_escape(k.preamble.strip(), PLAN_HEADINGS)] if k.preamble.strip() else []
    if k.analysis:
        parts.append("## Analysis")
        for block in k.analysis:
            parts.append(f"### {block.tf}" if block.tf else "###")
            if block.text.strip():
                parts.append(_escape_blocks(_escape(block.text.strip(), PLAN_HEADINGS)))
            parts.extend(f"![]({src})" for src in block.images)
    for heading, text in (("Plan", k.plan), ("Updates", k.updates),
                          ("Review", k.review)):
        if text.strip():
            parts += [f"## {heading}", _escape(text.strip(), PLAN_HEADINGS)]
    return mdfile.dump(head, "\n\n".join(parts))


def text_to_plan(text):
    head, body = mdfile.parse(text)
    known = {key for _, key in PLAN_KEYS}
    day, _ = _date(head.get("from"))
    until, _ = _date(head.get("until"))
    voided, _ = _date(head.get("voided"))
    k = Plan(
        id=_text(head.get("id")),
        title=_text(head.get("title")),
        pair=_text(head.get("pair")) or PAIR_NOT_SET,
        narrative=_text(head.get("narrative")),
        day=day,
        until=until,
        voided=voided,
        extra={kk: v for kk, v in head.items() if kk not in known},
    )
    k.preamble, sections = _cut(body, PLAN_HEADINGS)
    k.analysis = _parse_idea(sections.get("Analysis", ""))
    k.plan = sections.get("Plan", "").strip()
    k.updates = sections.get("Updates", "").strip()
    k.review = sections.get("Review", "").strip()
    return k


# --- market note: object <-> text ------------------------------------------
# The file is the note itself: a header with the title, the day, the takeaway,
# the marks of pinned and outdated and the ids of the example trades, then
# the blocks, a `###` heading each, the way the analysis of a plan is written.
# A first block with no heading is written without the `###` line, so a note
# of one block reads as plain text.

def note_to_text(n):
    head = {"id": n.id, "title": n.title, "date": _date_to_text(n.day)}
    # a header holds one line, and a key with no value is a list (invariant 3),
    # so what is empty is left out of the file
    if n.takeaway.strip():
        head["takeaway"] = " ".join(n.takeaway.split())
    if n.pinned:
        head["pinned"] = "yes"
    if n.outdated:
        head["outdated"] = _date_to_text(n.outdated)
    if n.trades:
        head["trades"] = list(n.trades)
    head.update(n.extra)
    parts = []
    for i, block in enumerate(n.blocks):
        if block.tf or i:
            parts.append(f"### {block.tf}" if block.tf else "###")
        if block.text.strip():
            parts.append(_escape_blocks(block.text.strip()))
        parts.extend(f"![]({src})" for src in block.images)
    return mdfile.dump(head, "\n\n".join(parts))


def text_to_note(text):
    head, body = mdfile.parse(text)
    known = {key for _, key in NOTE_KEYS}
    day, _ = _date(head.get("date"))
    trades = head.get("trades") or []
    if isinstance(trades, str):
        trades = [trades]
    return Note(
        id=_text(head.get("id")),
        title=_text(head.get("title")),
        day=day,
        takeaway=" ".join(_text(head.get("takeaway")).split()),
        pinned=_text(head.get("pinned")).strip().lower() in ("yes", "true", "1"),
        outdated=_date(_text(head.get("outdated")))[0],
        blocks=_parse_idea(_own_links(body)),
        trades=[t for t in trades if t],
        extra={k: v for k, v in head.items() if k not in known},
    )


# --- playbook: object <-> text ---------------------------------------------
# The file reads as the rules would on paper: a heading per setup, a line per
# rule with a box in front of it. Only three headings mean anything to the
# code (Setups or Conditions, Filters, Limits); every other heading is kept as
# the owner wrote it and shown as text.

_RULE = re.compile(r"^\s*[-*]\s*\[[ xX]?\]\s*(.*)$")
_SHORT = re.compile(r"^\*\*(.+?)\*\*\s*(.*)$", re.S)
SETUPS, CONDITIONS, FILTERS, LIMITS = "Setups", "Conditions", "Filters", "Limits"
REVIEW = "Review"          # the block reviews, dated entries with screenshots
MANAGEMENT = "Management"  # the rules of holding a position, ticked at the close


def _rule(number, line):
    """`**the few words** the whole rule` -> Rule; a line with no bold part
    is the few words and nothing more."""
    m = _SHORT.match(line)
    if m:
        return Rule(number=number, text=m.group(1).strip(), detail=m.group(2).strip())
    return Rule(number=number, text=line, detail="")


def _rule_line(r):
    return f"- [ ] **{r.text}** {r.detail}" if r.detail else f"- [ ] {r.text}"


def _rules_and_text(chunk, start):
    """A section body -> (the prose above and between the rules, [Rule]).
    Numbering carries on from `start`, so a rule's number is unique in the
    whole playbook."""
    rules, prose = [], []
    for line in chunk.split("\n"):
        m = _RULE.match(line)
        if m and m.group(1).strip():
            rules.append(_rule(start + len(rules), m.group(1).strip()))
        elif not m:
            prose.append(line)
    return "\n".join(prose).strip(), rules


def _parse_setups(text, start):
    """The setups under `## Setups` -> ([Setup], the prose above the first
    `###`). That prose is nobody's setup: it goes back to the introduction."""
    setups, name, buf, lead = [], None, [], ""

    def close():
        nonlocal lead
        if name is None and not "".join(buf).strip():
            return
        prose, rules = _rules_and_text("\n".join(buf), start + sum(
            len(x.rules) for x in setups))
        if name is None and not rules:
            lead = prose
            return
        setups.append(Setup(name=name or "", text=prose, rules=rules))

    for line in text.split("\n"):
        if line.startswith("### "):
            close()
            name, buf = line[4:].strip(), []
        else:
            buf.append(line)
    close()
    return setups, lead


def playbook_to_text(p):
    head = {"id": p.id}
    if p.name:
        head["name"] = p.name
    if p.styles:
        head["styles"] = list(p.styles)
    head["status"] = p.status
    if p.version:
        head["version"] = p.version
    if p.since:
        head["since"] = _date_to_text(p.since)
    if p.block:
        head["block"] = str(int(p.block))
    head.update(p.extra)

    parts = []
    if p.intro.strip():
        parts.append(p.intro.strip())
    if p.setups:
        named = any(s.name for s in p.setups) or len(p.setups) > 1
        parts.append(f"## {SETUPS}" if named else f"## {CONDITIONS}")
        for s in p.setups:
            if named:
                parts.append(f"### {s.name}")
            if s.text.strip():
                parts.append(s.text.strip())
            parts.extend(_rule_line(r) for r in s.rules)
    # the prose of a section goes right after its heading, as a setup's does,
    # and a section with prose and no rules is still written
    if p.filters or p.filters_text.strip():
        parts.append(f"## {FILTERS}")
        if p.filters_text.strip():
            parts.append(p.filters_text.strip())
        parts.extend(_rule_line(r) for r in p.filters)
    if p.management or p.management_text.strip():
        parts.append(f"## {MANAGEMENT}")
        if p.management_text.strip():
            parts.append(p.management_text.strip())
        parts.extend(_rule_line(r) for r in p.management)
    if p.limits or p.limits_text.strip():
        parts.append(f"## {LIMITS}")
        if p.limits_text.strip():
            parts.append(p.limits_text.strip())
        parts.extend(f"- {what}: {value}" for what, value in p.limits)
    for heading, text in p.sections:
        if text.strip():
            parts += [f"## {heading}", text.strip()]
    if p.review.strip():
        parts += [f"## {REVIEW}", p.review.strip()]
    return mdfile.dump(head, "\n\n".join(parts))


def text_to_playbook(text):
    head, body = mdfile.parse(text)
    body = _own_links(body)
    known = {key for _, key in PLAYBOOK_KEYS}
    since, _ = _date(head.get("since"))
    block = _number(head.get("block"))
    p = Playbook(
        id=_text(head.get("id")),
        name=_text(head.get("name")),
        styles=_list(head.get("styles")),
        status=_text(head.get("status")) or "active",
        version=_text(head.get("version")),
        since=since,
        block=None if block is None else int(block),
        extra={kk: v for kk, v in head.items() if kk not in known},
    )
    # the text above the first heading is the introduction
    intro, _, rest = body.partition("\n## ")
    p.intro = intro.strip() if not body.startswith("## ") else ""
    sections = _split_sections(body if body.startswith("## ") else "## " + rest
                               if rest else "")
    setups = sections.pop(SETUPS, None)
    if setups is not None:
        p.setups, lead = _parse_setups(setups, 1)
        if lead:
            p.intro = (p.intro + "\n\n" + lead).strip()
    elif CONDITIONS in sections:
        prose, rules = _rules_and_text(sections.pop(CONDITIONS), 1)
        p.setups = [Setup(name="", text=prose, rules=rules)]
    if FILTERS in sections:
        p.filters_text, p.filters = _rules_and_text(sections.pop(FILTERS),
                                       1 + sum(len(s.rules) for s in p.setups))
    if MANAGEMENT in sections:
        p.management_text, p.management = _rules_and_text(
            sections.pop(MANAGEMENT),
            1 + sum(len(s.rules) for s in p.setups) + len(p.filters))
    limits_prose = []
    for line in sections.pop(LIMITS, "").split("\n"):
        line = line.strip().lstrip("-*").strip()
        if ":" in line:
            what, _, value = line.partition(":")
            p.limits.append((what.strip(), value.strip()))
        elif line:
            limits_prose.append(line)       # prose kept, not dropped on a save
    p.limits_text = "\n".join(limits_prose)
    p.review = sections.pop(REVIEW, "").strip()
    p.sections = [(h, t) for h, t in sections.items() if t.strip()]
    return p


# --- the trades assessment: object <-> text ---------------------------------
# Written the way the paper numbers it: "1. what was traded | grade | result".
# Empty cells at the end of a line are not written, so a line that has only a
# trade is just the trade, as it was before the result column existed.

_ROW = re.compile(r"^\s*\d+[.)]\s*")


def assessment_to_text(rows):
    """The table of a card: number, trade, grade, result, and last the id of
    the trade the line names, when it was picked from the ones offered. A row
    written before the fourth cell existed has three, and reads as it did."""
    lines = []
    for n, row in enumerate(rows, 1):
        # a bar in a cell would split it into two on the way back
        cells = [f"{n}. {row.trade}".replace("|", "/").rstrip(),
                 row.grade.replace("|", "/"), row.result.replace("|", "/"), row.id]
        while len(cells) > 1 and not cells[-1]:
            cells.pop()
        lines.append(" | ".join(cells))
    return "\n".join(lines)


def text_to_assessment(text):
    rows = []
    for line in text.split("\n"):
        line = _ROW.sub("", line).strip()
        if not line:
            continue
        cells = [c.strip() for c in line.split("|")]
        trade, grade, result, tid = (cells + ["", "", ""])[:4]
        rows.append(Graded(trade=trade, grade=grade, result=result, id=tid))
    return rows


# --- daily card: object <-> text -------------------------------------------

def card_to_text(k):
    # Empty values are not written into the header: `pnl $:` with nothing after
    # it parses back as an empty LIST, not an empty string, and the file stops
    # being readable.
    head = {"date": _date_to_text(k.day)}
    if k.grade:
        head["process grade"] = k.grade
    if k.pnl is not None:
        head["pnl $"] = _number_to_text(k.pnl)
    if k.quality:
        head["opportunity quality"] = k.quality
    head.update(k.extra)
    parts = [_escape(k.preamble.strip(), CARD_HEADINGS)] if k.preamble.strip() else []
    for name, heading, _ in CARD_SECTIONS:
        text = getattr(k, name).strip()
        if text:
            parts += [f"## {heading}", _escape(text, CARD_HEADINGS)]
    if k.assessment:
        parts += ["## Trades", assessment_to_text(k.assessment)]
    return mdfile.dump(head, "\n\n".join(parts))


def text_to_card(text):
    head, body = mdfile.parse(text)
    known = {key for _, key in CARD_KEYS}
    day, _ = _date(head.get("date"))
    k = Card(
        day=day,
        grade=_text(head.get("process grade")),
        pnl=_number(head.get("pnl $")),
        quality=_text(head.get("opportunity quality")),
        extra={kk: v for kk, v in head.items() if kk not in known},
    )
    k.preamble, sections = _cut(body, CARD_HEADINGS)
    for name, heading, _ in CARD_SECTIONS:
        setattr(k, name, sections.get(heading, "").strip())
    k.assessment = text_to_assessment(sections.get("Trades", ""))
    return k


# --- weekly card: object <-> text ------------------------------------------

def week_to_text(k):
    head = {"week": k.week}
    if k.grade:
        head["process grade"] = k.grade
    if k.pnl is not None:
        head["pnl $"] = _number_to_text(k.pnl)
    if k.trades is not None:
        head["trades"] = str(k.trades)
    if k.quality:
        head["opportunity quality"] = k.quality
    if k.progress is not None:
        head["progress"] = str(k.progress)
    head.update(k.extra)
    parts = [_escape(k.preamble.strip(), WEEK_HEADINGS)] if k.preamble.strip() else []
    for name, heading, _ in WEEK_SECTIONS:
        text = getattr(k, name).strip()
        if text:
            parts += [f"## {heading}", _escape(text, WEEK_HEADINGS)]
    if k.assessment:
        parts += ["## Trades", assessment_to_text(k.assessment)]
    return mdfile.dump(head, "\n\n".join(parts))


def text_to_week(text):
    head, body = mdfile.parse(text)
    known = {key for _, key in WEEK_KEYS}
    trades = _number(head.get("trades"))
    progress = _number(head.get("progress"))
    k = Week(
        week=_text(head.get("week")),
        grade=_text(head.get("process grade")),
        pnl=_number(head.get("pnl $")),
        trades=None if trades is None else int(trades),
        quality=_text(head.get("opportunity quality")),
        progress=None if progress is None else int(progress),
        extra={kk: v for kk, v in head.items() if kk not in known},
    )
    k.preamble, sections = _cut(body, WEEK_HEADINGS)
    for name, heading, _ in WEEK_SECTIONS:
        setattr(k, name, sections.get(heading, "").strip())
    k.assessment = text_to_assessment(sections.get("Trades", ""))
    return k


# --- files -----------------------------------------------------------------

def replace(src, dst):
    """`os.replace` that waits out a reader. Windows refuses to move a file or
    a folder while anybody has it open, a page being drawn or an antivirus
    for a few milliseconds, and the save stopped with an error over it. One
    held for longer is refused as before."""
    tries = 40 if os.name == "nt" else 1
    for left in range(tries - 1, -1, -1):
        try:
            return os.replace(src, dst)
        except PermissionError:
            if not left:
                raise
            time.sleep(0.05)


def _write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    # a name of its own per write, so a form sent twice at once does not
    # take the other's file away from under it
    tmp = f"{path}.{os.getpid()}-{threading.get_ident()}.tmp"
    text = text.replace("\r\n", "\n").replace("\r", "\n")   # same bytes on every OS
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
        # on the disk before the rename: a laptop that loses power right
        # after a save must not wake up with an empty record
        f.flush()
        os.fsync(f.fileno())
    replace(tmp, path)             # atomic: the server never reads a half file


def _read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


# Reading a record can fail: a date typed the wrong way round, a number with a
# letter in it, a header without its closing line. The files are edited by
# hand, so that is not a rare event, and one such file must not take the whole
# journal down with it. Every reader below takes a `problems` list: a record
# that does not load is written there as (path, reason) and skipped, and the
# interface shows the list. Without the list the error is raised, which is what
# the tests and the checking tool want.
BROKEN = (ValueError, TypeError, KeyError, AttributeError, OSError)


# Every trade as it was last parsed: path -> (stamp, convert, pickled record).
# The server reads the whole journal again after every save, and a few
# thousand trades parsed from scratch took most of a second each time; a file
# whose stamp has not moved is taken from here. The record comes back
# unpickled, a copy of its own, because a page may change the trades of the
# journal it holds, and that must not reach the next read.
_parsed = {}


def _parse(path, convert):
    st = os.stat(path)
    # a save replaces the file, so the inode moves even when the clock and
    # the size do not
    stamp = (st.st_mtime_ns, st.st_size, st.st_ino)
    hit = _parsed.get(path)
    if hit is not None and hit[0] == stamp and hit[1] is convert:
        return pickle.loads(hit[2])
    record = convert(_read(path))
    _parsed[path] = (stamp, convert, pickle.dumps(record, pickle.HIGHEST_PROTOCOL))
    return record


def _load(problems, path, convert, root=None, ident=None, report=False,
          cached=False):
    """Reads one record. `ident` is the folder name (the file stem for an
    account or an adjustment): the folder is the truth for the id, because
    the code addresses a record by its folder. A folder copied or renamed by
    hand keeps the old id in its header, and two records with one id would
    shadow each other. With `report` the mismatch is also written to the
    list; the file itself is never rewritten at load."""
    try:
        record = _parse(path, convert) if cached else convert(_read(path))
        header_id = record.id
        if ident is not None and header_id != ident:
            record.id = ident
            if report and problems is not None:
                shown = (os.path.relpath(path, root).replace(os.sep, "/")
                         if root else path)
                problems.append(
                    (shown, f"the id in the file is {header_id}, "
                            f"its folder is {ident}"))
        return record.check()
    except BROKEN as e:
        if problems is None:
            raise
        shown = os.path.relpath(path, root).replace(os.sep, "/") if root else path
        problems.append((shown, str(e) or type(e).__name__))
        return None


JOURNAL_DIRS = [TRADES, ACCOUNTS, ADJUSTMENTS, CARDS, PLANS, PLAYBOOKS, NOTES,
                REPORTS]


def make_layout(root):
    """Creates the empty journal directories if they are not there yet.

    Otherwise a section only appears when the first record is written, and you
    cannot see where your records will land. Returns the ones that were missing."""
    created = []
    for name in JOURNAL_DIRS:
        path = os.path.join(root, JOURNAL, name)
        if not os.path.isdir(path):
            os.makedirs(path, exist_ok=True)
            created.append(name)
        if not os.listdir(path):
            open(os.path.join(path, ".gitkeep"), "w").close()
    return created


# Names Windows will not make a file or a folder of, with any extension. It
# reserves COM and LPT with the superscript digits too (U+00B9, U+00B2, U+00B3),
# which are not the digits 1 to 3 and so need their own entries.
WINDOWS_RESERVED = frozenset(
    ["con", "prn", "aux", "nul"]
    + [f"com{i}" for i in range(1, 10)] + [f"lpt{i}" for i in range(1, 10)]
    + [f"{d}{sup}" for d in ("com", "lpt") for sup in "\u00b9\u00b2\u00b3"])


def safe_dir_name(name):
    """A trade id becomes a directory name: no path separators, no climbing
    up, no hidden names. Everything that arrives from a URL is checked."""
    return bool(name) and not name.startswith(".") and \
        "/" not in name and "\\" not in name and "\0" not in name and \
        ":" not in name and name.split(".")[0].lower() not in WINDOWS_RESERVED


def trade_dir(root, trade_id):
    return os.path.join(root, JOURNAL, TRADES, trade_id)


def plan_dir(root, plan_id):
    return os.path.join(root, JOURNAL, PLANS, plan_id)


def shots_dir(root, trade_id):
    return os.path.join(trade_dir(root, trade_id), SHOTS)


def save_trade(root, t):
    t.check()
    _write(os.path.join(trade_dir(root, t.id), TRADE_FILE), trade_to_text(t))
    return t


def load_trade(root, trade_id):
    t = text_to_trade(_read(os.path.join(trade_dir(root, trade_id), TRADE_FILE)))
    t.id = trade_id         # the folder is the truth, so a save lands in it
    return t


def save_account(root, a):
    a.check()
    _write(os.path.join(root, JOURNAL, ACCOUNTS, a.id + ".md"), account_to_text(a))
    return a


def save_adjustment(root, c):
    c.check()
    _write(os.path.join(root, JOURNAL, ADJUSTMENTS, c.id + ".md"),
           adjustment_to_text(c))
    return c


def all_trades(root, problems=None):
    """Every trade, sorted by entry date (then by id)."""
    base = os.path.join(root, JOURNAL, TRADES)
    trades, seen = [], set()
    for name in sorted(os.listdir(base)) if os.path.isdir(base) else []:
        path = os.path.join(base, name, TRADE_FILE)
        if os.path.isfile(path):
            seen.add(path)
            t = _load(problems, path, text_to_trade, root, name, True, cached=True)
            if t is not None:
                trades.append(t)
    # a trade moved to the trash or renamed leaves its old entry behind; the
    # keys are copied first, since another request may be reading the journal
    inside = os.path.join(base, "")
    for path in [p for p in list(_parsed) if p.startswith(inside) and p not in seen]:
        _parsed.pop(path, None)
    trades.sort(key=lambda t: (t.opened or datetime.max, t.id))
    return trades


_TRADE_ID = re.compile(r"^(\d{4}-\d{2}-\d{2})-\d{2}-(.+)$")


def pair_slug(pair):
    return re.sub(r"[^\w-]+", "-", (pair or PAIR_NOT_SET).lower().replace(" ", "-"))


def id_fits(trade):
    """Does the id still say the day and the pair of the trade?

    The id is the folder name, and the folder is what a person opens to find a
    trade; an id built from one day and pair while the record carries another
    is a folder that lies. An id of another shape, from a journal migrated in,
    is left alone: nothing about it can be checked."""
    m = _TRADE_ID.match(trade.id or "")
    if not m or trade.opened is None:
        return True
    return (m.group(1) == f"{trade.opened:%Y-%m-%d}"
            and m.group(2) == pair_slug(trade.pair))


def rename_trade(root, t, new_id):
    """Moves the folder of a trade under a new id. The pictures inside it are
    written as paths relative to the folder, so they need no touching."""
    if new_id == t.id:
        return t
    src, dst = trade_dir(root, t.id), trade_dir(root, new_id)
    if os.path.exists(dst):
        raise FileExistsError(f"a trade {new_id} already exists")
    replace(src, dst)
    t.id = new_id
    return t


def retarget_trade(root, old_id, new_id):
    """Points the notes and the cards that name a trade at its new id after
    `rename_trade`. They hold the id as text, and one left on the old id
    stops matching anything without a word: the example drops off the note,
    the line of a card loses its result. A note or a card that does not
    read is left as it is; the rename has already happened on the disk."""
    if old_id == new_id:
        return
    for n in all_notes(root, []):
        if old_id in n.trades:
            n.trades = [new_id if x == old_id else x for x in n.trades]
            save_note(root, n)
    for k, save in ([(c, save_card) for c in all_cards(root, [])]
                    + [(w, save_week) for w in all_weeks(root, [])]):
        rows = [row for row in k.assessment if row.id == old_id]
        for row in rows:
            row.id = new_id
        if rows:
            save(root, k)


def save_plan(root, k):
    k.check()
    _write(os.path.join(plan_dir(root, k.id), PLAN_FILE), plan_to_text(k))
    return k


def _load_one(problems, path, convert, root, ident=None):
    """One record by its id. With a problems list a missing file is None
    and nothing more (the route answers 404), a file that does not read is
    None with the reason in the list (the route names it); without the list
    both raise, which is what the tests and the tools want."""
    if problems is not None and not os.path.isfile(path):
        return None
    return _load(problems, path, convert, root, ident)


def load_plan(root, plan_id, problems=None):
    return _load_one(problems, os.path.join(plan_dir(root, plan_id), PLAN_FILE),
                     text_to_plan, root, plan_id)


def all_plans(root, problems=None):
    """Every plan, newest first: a plan is looked for near the day it was made."""
    base = os.path.join(root, JOURNAL, PLANS)
    plans = []
    for name in sorted(os.listdir(base)) if os.path.isdir(base) else []:
        path = os.path.join(base, name, PLAN_FILE)
        if os.path.isfile(path):
            k = _load(problems, path, text_to_plan, root, name, True)
            if k is not None:
                plans.append(k)
    plans.sort(key=lambda k: (k.day or datetime.min, k.id), reverse=True)
    return plans


def playbook_dir(root, playbook_id):
    return os.path.join(root, JOURNAL, PLAYBOOKS, playbook_id)


def save_playbook(root, p):
    p.check()
    _write(os.path.join(playbook_dir(root, p.id), PLAYBOOK_FILE), playbook_to_text(p))
    return p


def load_playbook(root, playbook_id, problems=None):
    return _load_one(problems, os.path.join(playbook_dir(root, playbook_id),
                                            PLAYBOOK_FILE), text_to_playbook, root,
                     playbook_id)


def all_playbooks(root, problems=None):
    """Every playbook: the ones in use first, retired ones last, by name."""
    base = os.path.join(root, JOURNAL, PLAYBOOKS)
    found = []
    for name in sorted(os.listdir(base)) if os.path.isdir(base) else []:
        path = os.path.join(base, name, PLAYBOOK_FILE)
        if os.path.isfile(path):
            p = _load(problems, path, text_to_playbook, root, name, True)
            if p is not None:
                found.append(p)
    found.sort(key=lambda p: (not p.offered, (p.name or p.id).lower()))
    return found


VERSIONS = "versions"       # the rules as they were before each revision


def new_playbook_id(root, name):
    """A playbook id from its name: 'EMT prop' -> emt-prop, with a counter when
    the name is taken. The id is the folder, and it does not change with the
    name later, because trades point at it."""
    stem = re.sub(r"-+", "-", re.sub(r"[^\w-]+", "-", (name or "playbook").lower())).strip("-")
    stem = stem or "playbook"
    if stem.split(".")[0] in WINDOWS_RESERVED:
        stem += "-1"
    base = os.path.join(root, JOURNAL, PLAYBOOKS)
    taken = set(os.listdir(base) if os.path.isdir(base) else [])
    if stem not in taken:
        return stem
    n = 2
    while f"{stem}-{n}" in taken:
        n += 1
    return f"{stem}-{n}"


def freeze_playbook(root, playbook_id):
    """Keeps the file as it is under versions/<version>.md before the rules
    are rewritten. A trade opened under the old rules will be shown them, not
    the new ones. Returns the name the version was kept under."""
    path = os.path.join(playbook_dir(root, playbook_id), PLAYBOOK_FILE)
    if not os.path.isfile(path):
        return None
    head, _ = mdfile.parse(_read(path))
    label = re.sub(r"[^\w.-]+", "-", _text(head.get("version"))) or "unversioned"
    target = os.path.join(playbook_dir(root, playbook_id), VERSIONS, label + ".md")
    if os.path.exists(target):          # the same number twice: keep both
        n = 2
        while os.path.exists(os.path.join(os.path.dirname(target), f"{label}-{n}.md")):
            n += 1
        target = os.path.join(os.path.dirname(target), f"{label}-{n}.md")
    _write(target, _read(path))
    return os.path.basename(target)[:-3]


def playbook_versions(root, playbook_id):
    """The frozen versions, oldest first, numbers in the name compared as
    numbers: 9 comes before 10."""
    base = os.path.join(playbook_dir(root, playbook_id), VERSIONS)
    labels = [name[:-3] for name in (os.listdir(base) if os.path.isdir(base) else [])
              if name.endswith(".md")]
    return sorted(labels, key=lambda s: [int(p) if p.isdecimal() else p
                                         for p in re.split(r"(\d+)", s)])


def load_playbook_version(root, playbook_id, label, problems=None):
    return _load_one(problems, os.path.join(playbook_dir(root, playbook_id),
                                            VERSIONS, label + ".md"),
                     text_to_playbook, root)


def delete_playbook(root, playbook_id):
    """To the trash with its versions, like a plan."""
    path = playbook_dir(root, playbook_id)
    if not os.path.isdir(path):
        return None
    target = _trash_target(root, f"playbook-{playbook_id}")
    os.makedirs(os.path.dirname(target), exist_ok=True)
    shutil.move(path, target)
    return target


def note_dir(root, note_id):
    return os.path.join(root, JOURNAL, NOTES, note_id)


def save_note(root, n):
    n.check()
    _write(os.path.join(note_dir(root, n.id), NOTE_FILE), note_to_text(n))
    return n


def load_note(root, note_id, problems=None):
    return _load_one(problems, os.path.join(note_dir(root, note_id), NOTE_FILE),
                     text_to_note, root, note_id)


def all_notes(root, problems=None):
    """Every note, newest first."""
    base = os.path.join(root, JOURNAL, NOTES)
    notes = []
    for name in sorted(os.listdir(base)) if os.path.isdir(base) else []:
        path = os.path.join(base, name, NOTE_FILE)
        if os.path.isfile(path):
            n = _load(problems, path, text_to_note, root, name, True)
            if n is not None:
                notes.append(n)
    notes.sort(key=lambda n: (n.day or datetime.min, n.id), reverse=True)
    return notes


def new_note_id(root, day, title):
    """A note id: YYYY-MM-DD-the-title, with a counter when the day already
    has one. The letters of the title are kept whatever alphabet they are in,
    so that the folder can be found by its name; a title with no letter at all
    is called a note."""
    slug = re.sub(r"[^\w]+", "-", (title or "").lower()).strip("-")[:40].strip("-")
    base = os.path.join(root, JOURNAL, NOTES)
    taken = set(os.listdir(base) if os.path.isdir(base) else [])
    stem = f"{day:%Y-%m-%d}-{slug or 'note'}"
    if stem not in taken:
        return stem
    n = 2
    while f"{stem}-{n:02d}" in taken:
        n += 1
    return f"{stem}-{n:02d}"


def delete_note(root, note_id):
    """To the trash with its screenshots, like a plan."""
    path = note_dir(root, note_id)
    if not os.path.isdir(path):
        return None
    target = _trash_target(root, f"note-{note_id}")
    os.makedirs(os.path.dirname(target), exist_ok=True)
    shutil.move(path, target)
    return target


def new_plan_id(root, day, pair):
    """A plan id: YYYY-MM-DD-pair, with a counter when the day already has one."""
    slug = pair_slug(pair)
    base = os.path.join(root, JOURNAL, PLANS)
    taken = set(os.listdir(base) if os.path.isdir(base) else [])
    stem = f"{day:%Y-%m-%d}-{slug}"
    if stem not in taken:
        return stem
    n = 2
    while f"{stem}-{n:02d}" in taken:
        n += 1
    return f"{stem}-{n:02d}"


def delete_plan(root, plan_id):
    """To the trash with its screenshots, like a trade."""
    path = plan_dir(root, plan_id)
    if not os.path.isdir(path):
        return None
    target = _trash_target(root, f"plan-{plan_id}")
    os.makedirs(os.path.dirname(target), exist_ok=True)
    shutil.move(path, target)
    return target


def all_accounts(root, problems=None):
    base = os.path.join(root, JOURNAL, ACCOUNTS)
    accounts = {}
    for name in sorted(os.listdir(base)) if os.path.isdir(base) else []:
        if name.endswith(".md"):
            a = _load(problems, os.path.join(base, name), text_to_account, root,
                      name[:-3], True)
            if a is not None:
                accounts[a.id] = a
    return accounts


def account_taken(root, account_id):
    """Whether a file of that account is on the disk, readable or not: a
    new account must not be written over one that does not read, since the
    save would take the owner's rules with it. Names that differ only in
    capitals or in the form of an accent count as one, as they do in a backup
    and on the disks of Windows and macOS. The id is only compared with the
    listing, never made into a path."""
    base = os.path.join(root, JOURNAL, ACCOUNTS)
    key = unicodedata.normalize("NFC", f"{account_id}.md").casefold()
    return any(unicodedata.normalize("NFC", name).casefold() == key
               for name in (os.listdir(base) if os.path.isdir(base) else []))


def all_adjustments(root, problems=None):
    base = os.path.join(root, JOURNAL, ADJUSTMENTS)
    items = []
    for name in sorted(os.listdir(base)) if os.path.isdir(base) else []:
        if name.endswith(".md"):
            c = _load(problems, os.path.join(base, name), text_to_adjustment, root,
                      name[:-3], True)
            if c is not None:
                items.append(c)
    items.sort(key=lambda c: (c.day or datetime.max, c.id))
    return items


def card_path(root, day):
    return os.path.join(root, JOURNAL, CARDS, f"{day:%Y-%m-%d}.md")


def save_card(root, k):
    k.check()
    _write(card_path(root, k.day), card_to_text(k))
    return k


def _shown(root, path):
    return os.path.relpath(path, root).replace(os.sep, "/")


def _card_of_file(problems, root, path):
    """A daily card read under the day its file is named for. The file name
    is the truth, as the folder is for a trade: a card copied by hand keeps
    the date of its original in the header, and read under that date it would
    shadow the original and be saved over it, with nothing in the trash. The
    card is kept whole and takes the day of its file, the next save writes
    the header right; a file not named for a day is named and left unread,
    since a save of it would land on a file of another day."""
    name = os.path.basename(path)
    try:
        if not _CARD_FILE.match(name):
            raise ValueError("the file name is not a day (YYYY-MM-DD.md)")
        day = datetime.strptime(name[:-3], "%Y-%m-%d")
    except ValueError as e:
        if problems is None:
            raise
        problems.append((_shown(root, path), str(e)))
        return None
    k = _load(problems, path, text_to_card, root)
    if k is not None and k.day.date() != day.date():
        if problems is not None:
            problems.append((_shown(root, path),
                             f"the date in the file is {k.day:%Y-%m-%d}, "
                             f"its file name is {name[:-3]}"))
        k.day = day
    return k


def load_card(root, day, problems=None):
    """The card of that day, or None if there is none yet."""
    path = card_path(root, day)
    if not os.path.isfile(path):
        return None
    return _card_of_file(problems, root, path)


def all_cards(root, problems=None):
    """Every daily card, newest first. The weekly ones are read by all_weeks."""
    base = os.path.join(root, JOURNAL, CARDS)
    items = []
    for name in sorted(os.listdir(base), reverse=True) if os.path.isdir(base) else []:
        if name.endswith(".md") and not _WEEK_FILE.match(name):
            k = _card_of_file(problems, root, os.path.join(base, name))
            if k is not None:
                items.append(k)
    return items


def delete_card(root, day):
    """The card goes to the trash; like a trade, there is nothing to shred."""
    path = card_path(root, day)
    if not os.path.isfile(path):
        return None
    target = _trash_target(root, f"card-{day:%Y-%m-%d}", ".md")
    os.makedirs(os.path.dirname(target), exist_ok=True)
    shutil.move(path, target)
    return target


def week_path(root, key):
    return os.path.join(root, JOURNAL, CARDS, f"{key}.md")


def save_week(root, k):
    k.check()
    _write(week_path(root, k.week), week_to_text(k))
    return k


def _week_of_file(problems, root, path):
    """A weekly card read under the week its file is named for, for the
    reason _card_of_file gives. A file name that is no week, 2026-W99, cannot
    hold the card and is named."""
    k = _load(problems, path, text_to_week, root)
    key = os.path.basename(path)[:-3]
    if k is None or k.week == key:
        return k
    header, k.week = k.week, key
    try:
        k.check()
    except BROKEN as e:
        if problems is None:
            raise
        problems.append((_shown(root, path), str(e)))
        return None
    if problems is not None:
        problems.append((_shown(root, path),
                         f"the week in the file is {header}, its file name is {key}"))
    return k


def load_week(root, key, problems=None):
    """The card of that week, or None if there is none yet."""
    path = week_path(root, key)
    if not os.path.isfile(path):
        return None
    return _week_of_file(problems, root, path)


def all_weeks(root, problems=None):
    """Every weekly card, newest first: the week files of the cards folder."""
    base = os.path.join(root, JOURNAL, CARDS)
    items = []
    for name in sorted(os.listdir(base), reverse=True) if os.path.isdir(base) else []:
        if _WEEK_FILE.match(name):
            k = _week_of_file(problems, root, os.path.join(base, name))
            if k is not None:
                items.append(k)
    return items


def delete_week(root, key):
    """To the trash, like the daily card."""
    path = week_path(root, key)
    if not os.path.isfile(path):
        return None
    target = _trash_target(root, f"week-{key}", ".md")
    os.makedirs(os.path.dirname(target), exist_ok=True)
    shutil.move(path, target)
    return target


def delete_trade(root, trade_id):
    """Moves the whole trade directory to the trash, screenshots and all.

    Not rm: the journal is kept by hand, and a mis-click should not cost a
    record. Returns the path in the trash, or None if there was no such trade.
    """
    path = trade_dir(root, trade_id)
    if not os.path.isdir(path):
        return None
    target = _trash_target(root, trade_id)
    os.makedirs(os.path.dirname(target), exist_ok=True)
    shutil.move(path, target)
    return target


# --- the pictures of a card -------------------------------------------------
# A card can stand on a picture of the owner's. They are theirs and live in
# their data, never in the repository, and they go out with every card made on
# them, which is why only what has the signature and the end of a picture is
# kept. The end is the one the format gives. A JPEG may have anything after its
# own end marker, because every phone writes something there (the video of a
# motion photo, a block of the maker's own), so it is found by walking the
# JPEG's own markers to its end and not by what the file closes with.

CARD_PICTURE_FORMATS = {".png": "PNG", ".jpg": "JPEG", ".gif": "GIF", ".webp": "WEBP"}


def card_picture_signature(raw):
    """The extension the first bytes of a picture say it has, or "" when they
    are the start of none of a PNG, a JPEG, a GIF or a WEBP. Nothing is said
    here about the rest of the file."""
    if raw.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if raw.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if raw[:6] in (b"GIF87a", b"GIF89a"):
        return ".gif"
    if raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
        return ".webp"
    return ""


def _jpeg_ends(raw):
    """Whether a JPEG ends where a picture does: the walk of its markers
    reaches the end marker of the first image, and whatever follows that is no
    matter.

    Phones write all sorts of things after the end marker (a video, a Samsung
    block, a watermark, fill), so what a file closes with says little. A marker
    anywhere is not enough either: the EXIF thumbnail is a JPEG and ends in
    one, so a photo cut at half, or cut right after the thumbnail, would pass,
    and a browser shows a cut JPEG in part instead of failing, so the page
    would not catch it either. The walk steps over the thumbnail with the APP1
    segment it sits in, and a photo cut anywhere runs off the end and is
    refused. Only a file whose markers the walk cannot follow at all, and not
    a file that stops short, may still pass by closing with the marker."""
    walked = _jpeg_walk(raw)
    if walked == "odd":
        return raw.rstrip(b"\x00").endswith(b"\xff\xd9")
    return walked == "end"


def _jpeg_walk(raw):
    """"end" when the markers lead to the end of the first image, "short" when
    the data stops before it, "odd" when they make no sense to follow."""
    size = len(raw)
    pos = 2                                   # after the start marker
    while True:
        if pos >= size:
            return "short"
        if raw[pos] != 0xFF:
            # a stray byte between segments, which decoders step over
            pos = raw.find(b"\xff", pos)
            if pos == -1:
                return "short"
        while pos < size and raw[pos] == 0xFF:        # fill before a marker
            pos += 1
        if pos >= size:
            return "short"
        marker = raw[pos]
        pos += 1
        if marker == 0xD9:
            return "end"
        if marker == 0x00:
            return "odd"
        if marker == 0x01 or 0xD0 <= marker <= 0xD7:  # no length follows
            continue
        if pos + 2 > size:
            return "short"
        length = int.from_bytes(raw[pos:pos + 2], "big")
        if length < 2:
            return "odd"
        if pos + length > size:
            return "short"
        pos += length
        if marker != 0xDA:
            continue
        # the scan: an 0xFF is data before a zero or a restart marker, fill
        # before another 0xFF, and the next marker before anything else (a
        # progressive JPEG has several scans). find() keeps 8 MB quick.
        while True:
            at = raw.find(b"\xff", pos)
            if at == -1 or at + 1 >= size:
                return "short"
            after = raw[at + 1]
            if after == 0x00 or 0xD0 <= after <= 0xD7:
                pos = at + 2
            elif after == 0xFF:
                pos = at + 1
            else:
                pos = at
                break


def _gif_ends(raw):
    """Whether a GIF ends where a picture does: the walk of its blocks reaches
    the trailer, and whatever follows it is no matter (some programs write the
    trailer twice). What the file closes with is not enough: a ";" and a zero
    before it are bytes of the picture's data now and then, so a GIF cut short
    would pass."""
    size = len(raw)
    if size < 13:
        return False
    pos = 13
    if raw[10] & 0x80:                        # a colour table for the whole file
        pos += 3 << ((raw[10] & 7) + 1)

    def blocks(at):
        # data sub-blocks, each with its length first, closed by a zero
        while at < size:
            length = raw[at]
            if length == 0:
                return at + 1
            at += 1 + length
        return -1

    while pos < size:
        kind = raw[pos]
        if kind == 0x3B:
            return True
        if kind == 0x21:                      # an extension: its label, then blocks
            pos = blocks(pos + 2)
        elif kind == 0x2C:                    # an image
            if pos + 10 > size:
                return False
            flags = raw[pos + 9]
            pos += 10
            if flags & 0x80:
                pos += 3 << ((flags & 7) + 1)
            pos = blocks(pos + 1)             # after the LZW code size
        else:
            return False
        if pos < 0:
            return False
    return False


def card_picture_kind(raw):
    """The extension a picture's bytes say it has, or "" when they do not look
    like a PNG, a JPEG, a GIF or a WEBP: the signature at the start and the
    end the format ends with (the IEND chunk, the end marker of the first
    image of a JPEG with anything after it, the trailer the blocks of a GIF
    lead to, the size the RIFF header gives), where zeros
    after it are no matter. That keeps out SVG and a page called .png,
    and a file that stopped half way; it does not decode the picture, which
    the page does before it makes a file of the card."""
    kind = card_picture_signature(raw)
    if kind == ".png":
        ends = raw.rstrip(b"\x00").endswith(b"\x00\x00\x00\x00IEND\xaeB`\x82")
    elif kind == ".jpg":
        ends = _jpeg_ends(raw)
    elif kind == ".gif":
        ends = _gif_ends(raw)
    elif kind == ".webp":
        size = int.from_bytes(raw[4:8], "little") + 8
        ends = size <= len(raw) and not raw[size:].strip(b"\x00")
    else:
        ends = False
    return kind if ends else ""


def card_pictures_dir(root):
    return os.path.join(root, JOURNAL, CARD_PICTURES)


def _is_text(name):
    try:
        name.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def card_pictures(root):
    """The names of the pictures, sorted. Only plain files with the name of a
    picture are listed, so that a name found here is one to be served. A name
    that is not text (bytes of an old code page put there by hand) is left
    out, as the backup leaves it: a page could not write it into an address."""
    base = card_pictures_dir(root)
    try:
        names = os.listdir(base)
    except OSError:
        return []
    return sorted(n for n in names
                  if _is_text(n)
                  and os.path.splitext(n)[1].lower() in (".png", ".jpg", ".gif", ".webp")
                  and not n.startswith(".") and os.path.isfile(os.path.join(base, n))
                  and not os.path.islink(os.path.join(base, n)))


def card_picture_path(root, name):
    """The file of a picture by its name, or None. The name must be one the
    listing holds, compared exactly: it is looked for, never built into a
    path. That is stricter than `safe_dir_name`, which only refuses what could
    climb out of a folder (invariant 8)."""
    for listed in card_pictures(root):
        if listed == name:
            return os.path.join(card_pictures_dir(root), listed)
    return None


def _clean_name(stem):
    """Letters of any alphabet, digits, . _ - and the combining marks that
    belong to letters (Hindi, Arabic with its vowel signs, Hebrew with its
    points) stay; a run of anything else becomes one hyphen. A regex \\w would
    cut the marks, and a word would come out in pieces. A mark with no letter
    before it is dropped: the selector after an emoji would be a name nobody
    can see."""
    out = []
    cut = letter = False
    for ch in stem:
        if ch.isalnum():
            out.append(ch)
            cut, letter = False, True
        elif unicodedata.category(ch).startswith("M"):
            if letter:
                out.append(ch)
        elif ch in "._-":
            out.append(ch)
            cut = letter = False
        elif not cut:
            out.append("-")
            cut, letter = True, False
    return "".join(out)


def save_card_picture(root, name, raw):
    """Keeps a picture and returns the name it was kept under.

    The kind is read from the bytes and so is the end of the file (a picture
    cut short is refused, and says so, apart from a file that is none), the
    size is capped, the name is cleaned to letters of any alphabet, digits
    and . _ - (a name Windows keeps for itself gets a suffix) and takes a
    free one when it is taken: a picture is never written over another."""
    kind = card_picture_kind(raw)
    if not kind:
        shape = card_picture_signature(raw)
        if shape:
            # the start is right, so the end is what was checked
            named = CARD_PICTURE_FORMATS[shape]
            raise RecordError(f"That {named} does not end the way a {named} does, "
                              "so it may be cut short: save it again or pick another.")
        raise RecordError("That is not a picture Plainbook can use: "
                          "PNG, JPEG, GIF or WEBP only.")
    if len(raw) > CARD_PICTURE_MAX:
        raise RecordError(f"That picture is {len(raw) / 1048576:.1f} MB, "
                          f"and {CARD_PICTURE_MAX >> 20} MB is the most a card takes.")
    stem = os.path.splitext(os.path.basename((name or "").replace("\\", "/")))[0]
    # a Mac may send a name with its accents apart (NFD), which would be cut
    stem = unicodedata.normalize("NFC", stem)
    stem = _clean_name(stem).strip("-.")[:60] or "picture"
    head, dot, tail = stem.partition(".")
    if head.lower() in WINDOWS_RESERVED:
        # Windows reads the name up to its first dot: con.tar is con
        stem = head + "-1" + dot + tail
    base = card_pictures_dir(root)
    os.makedirs(base, exist_ok=True)
    # a name that differs only in case is taken too: the backup keeps one of
    # two such names, and a Mac or a Windows disk makes them one file anyway
    taken = {unicodedata.normalize("NFC", n).casefold() for n in os.listdir(base)}
    n = 1
    while True:
        kept = f"{stem}{kind}" if n == 1 else f"{stem}-{n}{kind}"
        if kept.casefold() in taken:
            n += 1
            continue
        try:
            with open(os.path.join(base, kept), "xb") as f:     # never over another
                f.write(raw)
            return kept
        except FileExistsError:
            n += 1


def trash_card_picture(root, name):
    """Moves a picture to the trash, where it stays. Its place in the trash is
    named so that the Trash tab, which restores records, does not list it:
    a picture is put back by moving the file."""
    path = card_picture_path(root, name)
    if path is None:
        return None
    stem, ext = os.path.splitext(name)
    target = _trash_target(root, f"card-picture-{stem}", ext)
    os.makedirs(os.path.dirname(target), exist_ok=True)
    try:
        shutil.move(path, target)
    except FileNotFoundError:
        return None          # taken off by another press a moment ago
    return target


def trash_shot(root, record_id, path):
    """A copy of a screenshot in the trash before its record lets it go. Named
    as a card picture is, so the Trash tab, which restores records, does not
    list it: it is put back by hand. A file that cannot be copied is moved,
    and one that cannot be moved either is let go as it always was: the save
    is half done by now, and must not stop over a file it is dropping."""
    stem, ext = os.path.splitext(os.path.basename(path))
    if ext.lower() in ("", ".md"):
        ext += ".file"          # under its own name the trash reads it as a record
    # the prefix and the stamp must still fit in the longest name a disk takes
    target = _trash_target(root, f"screenshot-{record_id[:80]}-{stem[:40]}", ext[:20])
    try:
        os.makedirs(os.path.dirname(target), exist_ok=True)
        shutil.copy2(path, target)
    except OSError:
        try:
            os.replace(path, target)
        except OSError:
            return None
    return target


def new_adjustment_id(root, day, kind, account):
    """An adjustment id: YYYY-MM-DD-kind-account, with a counter when taken.

    Same shape as a trade id, so the folder sorts by date on its own."""
    base = os.path.join(root, JOURNAL, ADJUSTMENTS)
    taken = {name[:-3] for name in (os.listdir(base) if os.path.isdir(base) else [])
             if name.endswith(".md")}
    stem = f"{day:%Y-%m-%d}-{kind}-{account}"
    if stem not in taken:
        return stem
    n = 2
    while f"{stem}-{n:02d}" in taken:
        n += 1
    return f"{stem}-{n:02d}"


def delete_adjustment(root, adjustment_id):
    """To the trash, like everything else: money moves are records too."""
    path = os.path.join(root, JOURNAL, ADJUSTMENTS, adjustment_id + ".md")
    if not os.path.isfile(path):
        return None
    target = _trash_target(root, f"adjustment-{adjustment_id}", ".md")
    os.makedirs(os.path.dirname(target), exist_ok=True)
    shutil.move(path, target)
    return target


def new_id(root, day, pair, keep=None):
    """A trade id: YYYY-MM-DD-NN-pair, where NN counts trades within the day.

    `keep` is the id a trade has now: when only its pair changed, the number
    stays and the folder keeps its place in the day."""
    slug = pair_slug(pair)
    prefix = day.strftime("%Y-%m-%d")
    base = os.path.join(root, JOURNAL, TRADES)
    taken = [name for name in (os.listdir(base) if os.path.isdir(base) else [])
             if name.startswith(prefix + "-") and name != keep]
    # a trade in the trash keeps its id: given to a new trade, the notes and
    # the cards naming the old one would describe the new one, and Restore
    # would be refused. Only that exact id is barred, so the numbering of the
    # day is what it was
    trashed = {x[2] for x in trash_list(root) if x[1] == "trade"}
    if keep and keep.startswith(prefix + "-") and len(keep) > 13:
        same_number = f"{prefix}-{keep[11:13]}-{slug}"
        if same_number not in trashed and not any(
                name.startswith(f"{prefix}-{keep[11:13]}-") for name in taken):
            return same_number
    n = len(taken) + 1
    while f"{prefix}-{n:02d}-{slug}" in trashed or any(
            name.startswith(f"{prefix}-{n:02d}-") for name in taken):
        n += 1
    return f"{prefix}-{n:02d}-{slug}"


# --- pair list -------------------------------------------------------------
# Pairs the owner added by hand. In the form's suggestions they are merged with
# the pairs of the trades already recorded, so old pairs never disappear.
PAIRS_FILE = "pairs.md"


def pairs_file(root):
    return os.path.join(root, JOURNAL, PAIRS_FILE)


# The pairs, the vocabulary and the settings are read on every page, by the
# replay of every balance and by every form, so one of them that does not
# parse used to leave the server answering nothing at all. Such a file reads
# as empty, the journal's own lists and settings stand in for it, and
# `Journal.load` names it through `unread_lists`, so every page says which
# file it is. A save refuses such a file (`_writable`) instead of writing it
# anew: the defaults that stand in for it are not the owner's lists, and a
# rewrite from them would take every word the typo hid along with it.
def _owner_head(path, problems=None, root=None):
    if not os.path.isfile(path):
        return {}
    try:
        head, _ = mdfile.parse(_read(path))
        return head
    except BROKEN as e:
        if problems is not None:
            shown = os.path.relpath(path, root).replace(os.sep, "/") if root else path
            problems.append((shown, str(e) or type(e).__name__))
        return {}


def _owner_file(path):
    """(head, body) of one of the owner's files, ({}, '') when it is not
    there. A save starts from this, so a key or a note the owner wrote by
    hand survives it."""
    if not os.path.isfile(path):
        return {}, ""
    return mdfile.parse(_read(path))


def _writable(path):
    """Raises when the owner's file is there and does not parse."""
    if not os.path.isfile(path):
        return
    try:
        mdfile.parse(_read(path))
    except BROKEN as e:
        raise RecordError(f"{os.path.basename(path)} does not read "
                          f"({str(e) or type(e).__name__}); fix it by hand first, "
                          f"so the save does not write over it")


def unread_lists(root, problems):
    """Names in `problems` each of the owner's files that does not parse."""
    for path in (settings_file(root), vocabulary_file(root), pairs_file(root)):
        _owner_head(path, problems, root)
    return problems


def all_pairs(root):
    head = _owner_head(pairs_file(root))
    return [str(p) for p in _list(head.get("pairs"))]


def save_pairs(root, pairs):
    _writable(pairs_file(root))
    clean = sorted({str(p).strip().upper() for p in pairs if str(p).strip()})
    head, body = _owner_file(pairs_file(root))
    head["pairs"] = clean
    _write(pairs_file(root), mdfile.dump(head, body.strip() or
           "Pairs suggested in the trade form. Edited in the interface."))
    return clean


# --- the lists the trade form offers ---------------------------------------
# Styles, timeframes and execution formats, in one file. Order is the owner's:
# a new word goes to the end of its list, because M15, H1, H4, D1 is a sequence
# and not an alphabet. A word removed here is only taken out of the form; the
# trades that carry it keep it.
VOCABULARY_FILE = "vocabulary.md"
VOCABULARY = {"styles": list(STYLES), "timeframes": list(TIMEFRAMES),
              "execution": list(EXECUTION)}


def vocabulary_file(root):
    return os.path.join(root, JOURNAL, VOCABULARY_FILE)


def all_words(root, kind):
    """One of the lists: what the file says, or what the journal starts with.

    A list the owner emptied stays empty; only a key that was never written
    falls back to the defaults."""
    head = _owner_head(vocabulary_file(root))
    if kind not in head:
        return list(VOCABULARY[kind])
    return [str(w) for w in _list(head.get(kind))]


def words_written(root, kind):
    """Whether the owner's file holds that list, so it is theirs to the word."""
    return kind in _owner_head(vocabulary_file(root))


def save_words(root, kind, words):
    """Writes one list back, keeping the other two as they are: one never
    written stays unwritten, since written it would be taken for the owner's
    word on what the form offers."""
    if kind not in VOCABULARY:
        raise KeyError(kind)
    _writable(vocabulary_file(root))
    clean, seen = [], set()
    for word in words:
        word = str(word).strip()
        if word and word.lower() not in seen:
            seen.add(word.lower())
            clean.append(word)
    head, body = _owner_file(vocabulary_file(root))
    head[kind] = clean
    _write(vocabulary_file(root), mdfile.dump(
        head, body.strip() or "The lists the trade form offers. Edited in the interface."))
    return clean


# --- the owner's settings --------------------------------------------------
# One file, one key per setting, next to the vocabulary. The stop edge is the
# loss, in R, up to which a stop is the stop as designed: -1 R plus what
# commission and swap add on top of it. Everything past it is a risk overrun,
# and every figure that says so (the rings, Past the stop, the mistakes of a
# report) is worked out from this number on every look, so a change here
# rewrites the past as well as the future.
SETTINGS_FILE = "settings.md"
STOP_EDGE = 1.2
STOP_EDGE_RANGE = (1.0, 2.0)


def settings_file(root):
    return os.path.join(root, JOURNAL, SETTINGS_FILE)


def _settings(root):
    return _owner_head(settings_file(root))


def clean_stop_edge(value):
    """A stop edge as the slider offers it: one decimal, inside the range."""
    try:
        edge = round(float(str(value).strip().replace(",", ".")), 1)
    except ValueError:
        raise RecordError(f"{value} is not a stop edge")
    low, high = STOP_EDGE_RANGE
    if not low <= edge <= high:
        raise RecordError(f"the stop edge is set between {low:g} and {high:g} R")
    return edge


def stop_edge(root):
    """What the file says, or the journal's own figure."""
    value = _text(_settings(root).get("stop_edge"))
    try:
        return clean_stop_edge(value) if value else STOP_EDGE
    except RecordError:
        return STOP_EDGE


def save_stop_edge(root, value):
    _writable(settings_file(root))
    head, body = _owner_file(settings_file(root))
    head["stop_edge"] = f"{clean_stop_edge(value):g}"
    _write(settings_file(root), mdfile.dump(
        head, body.strip() or "The owner's settings. Edited in the interface."))
    return clean_stop_edge(value)


def zone(name):
    """The clock of a place, or None when the name is not one this computer
    knows. Python on Windows knows no place without the tzdata package, which
    the journal does not install; there every clock falls back to the local
    one and the page says so."""
    if not name:
        return None
    try:
        from zoneinfo import ZoneInfo
        return ZoneInfo(name)
    except Exception:            # an unknown name, or no zone data at all
        return None


def clock(root):
    """The name of the clock the times of the trades are written in, empty
    for the clock of this computer."""
    return _text(_settings(root).get("clock"))


def save_clock(root, name):
    name = (name or "").strip()
    if name and zone(name) is None:
        raise RecordError(f"no time zone {name!r} on this computer: "
                          f"a name like Europe/Prague or America/New_York")
    _writable(settings_file(root))
    head, body = _owner_file(settings_file(root))
    if name:
        head["clock"] = name
    else:
        head.pop("clock", None)
    _write(settings_file(root), mdfile.dump(
        head, body.strip() or "The owner's settings. Edited in the interface."))
    return name


# The reduced journal. Absent is the full Plainbook, so a journal that never
# met the key reads as it always did, and switching back removes the key
# instead of writing an empty value (invariant 3).
EDITIONS = ("lite",)


def edition(root):
    """"lite" or "" for the full journal. A value that is not an edition
    reads as the full journal."""
    value = _text(_settings(root).get("edition"))
    return value if value in EDITIONS else ""


def save_edition(root, value):
    value = (value or "").strip()
    if value and value not in EDITIONS:
        raise RecordError(f"{value!r} is not an edition of the journal")
    _writable(settings_file(root))
    if not value and not os.path.isfile(settings_file(root)):
        return value                # nothing was ever written, nothing to take out
    head, body = _owner_file(settings_file(root))
    if value:
        head["edition"] = value
    else:
        head.pop("edition", None)
    _write(settings_file(root), mdfile.dump(
        head, body.strip() or "The owner's settings. Edited in the interface."))
    return value


def delete_account(root, account_id):
    """To the trash, like every other record. Checking for trades is the
    caller's job."""
    path = os.path.join(root, JOURNAL, ACCOUNTS, account_id + ".md")
    if not os.path.isfile(path):
        return None
    target = _trash_target(root, f"account-{account_id}", ".md")
    os.makedirs(os.path.dirname(target), exist_ok=True)
    shutil.move(path, target)
    return target


# --- the trash --------------------------------------------------------------
# What was deleted, named by what it was and when it went: a trade keeps its
# id, the others carry their kind in front. The stamp at the end is what lets
# the same record be deleted twice.

_TRASHED = re.compile(r"^(?:(plan|playbook|note|card|week|adjustment|account)-)?(.+)-"
                      r"(\d{8}-\d{6})(\.md)?$")


def _trash_target(root, stem, suffix=""):
    """A free name in the trash: the stem, the second it went, the suffix.

    The stamp counts seconds, so a record deleted, written again and deleted
    within one second would land on its own earlier copy; it takes the next
    second instead."""
    when = datetime.now().replace(microsecond=0)
    while True:
        target = os.path.join(root, TRASH, f"{stem}-{when:%Y%m%d-%H%M%S}{suffix}")
        if not os.path.exists(target):
            return target
        when += timedelta(seconds=1)


def trashed(name):
    """(kind, id, deleted at) of a name in the trash, or None for a name the
    trash does not hold records under."""
    m = _TRASHED.match(name)
    if not m:
        return None
    kind, record_id = m.group(1) or "trade", m.group(2)
    if kind in ("card", "week", "adjustment", "account") and not m.group(4):
        # those are files: a folder is a trade whose own id starts that way
        kind, record_id = "trade", f"{kind}-{record_id}"
    if (kind in ("trade", "plan", "playbook", "note")) == bool(m.group(4)):
        return None                      # a folder record with .md, or the reverse
    try:
        when = datetime.strptime(m.group(3), "%Y%m%d-%H%M%S")
    except ValueError:
        return None                      # digits that are no date: put in by hand
    return kind, record_id, when


def trash_list(root, base=None):
    """[(name in the trash, kind, id, deleted at)], newest first. `base` is
    another folder laid out as the trash, such as the one of a backup being
    looked at before it is restored."""
    base = base or os.path.join(root, TRASH)
    items = []
    for name in os.listdir(base) if os.path.isdir(base) else []:
        found = trashed(name)
        if found:
            kind, record_id, when = found
            # a trade "plan-b" and a plan "b" go under one name: the file the
            # folder holds tells them apart
            if (kind in ("plan", "playbook", "note")
                    and os.path.isfile(os.path.join(base, name, TRADE_FILE))):
                kind, record_id = "trade", f"{kind}-{record_id}"
            items.append((name, kind, record_id, when))
    # within one second, by name: os.listdir has an order of its own on every
    # file system, and the trash should read the same on all of them
    items.sort(key=lambda x: x[0])
    items.sort(key=lambda x: x[3], reverse=True)
    return items


def _trash_home(root, kind, record_id):
    """Where a record of that kind lives when it is not in the trash."""
    if kind == "trade":
        return trade_dir(root, record_id)
    if kind == "plan":
        return plan_dir(root, record_id)
    if kind == "playbook":
        return playbook_dir(root, record_id)
    if kind == "note":
        return note_dir(root, record_id)
    folder = {"card": CARDS, "week": CARDS,
              "adjustment": ADJUSTMENTS, "account": ACCOUNTS}[kind]
    return os.path.join(root, JOURNAL, folder, record_id + ".md")


def restore(root, name):
    """Puts a record back where it came from. Returns (kind, id).

    A record that has been written again since, under the same id, stays in
    the trash: nothing is overwritten to bring something back."""
    if not safe_dir_name(name):
        raise ValueError("bad name")
    entry = next((x for x in trash_list(root) if x[0] == name), None)
    if entry is None:
        raise FileNotFoundError(f"nothing named {name} in the trash")
    _, kind, record_id, _ = entry
    home = _trash_home(root, kind, record_id)
    if os.path.exists(home):
        raise FileExistsError(f"{kind} {record_id} exists in the journal already")
    os.makedirs(os.path.dirname(home), exist_ok=True)
    shutil.move(os.path.join(root, TRASH, name), home)
    return kind, record_id
