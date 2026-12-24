#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
The local journal server. 127.0.0.1 only, no authentication.

Run:   python3 -m plainbook.server
Open:  http://localhost:8778

PLAINBOOK_PORT   the port, 8778 by default
PLAINBOOK_ROOT   the folder that holds journal/; next to the code by default,
                 ~/Plainbook for the downloaded file and the pipx package
PLAINBOOK_OPEN   1 opens the browser on start, 0 does not; the `plainbook`
                 command and the downloaded file open it, `-m` does not
"""
from bisect import bisect_left
import copy
import csv
from collections import defaultdict
from decimal import Decimal, ROUND_HALF_UP
import email.parser
import email.policy
import hashlib
import http.server
import io
import json
import math
import os
import re
import shutil
import textwrap
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import urllib.parse
import webbrowser
from datetime import datetime, timedelta

from . import html as H
from . import __version__, backup, flags, reports, share, stats, store
from .balances import Journal
from .model import (Trade, Account, Adjustment, IdeaBlock, Card, Week, Graded,
                    Playbook, Setup, Rule, PLAYBOOK_STATUSES, LIMITS,
                    Plan, Note, RecordError, DIRECTIONS, RESULTS, NARRATIVES,
                    CARD_SECTIONS, WEEK_SECTIONS, ASSESSMENT_ROWS, TRADE_KEYS,
                    PAIR_NOT_SET, ACCOUNT_KINDS, MAX_LOSS_MODES)

PORT = int(os.environ.get("PLAINBOOK_PORT") or 8778)


def default_root():
    """Where the records live when PLAINBOOK_ROOT is not set.

    Run from its source, the program keeps them in the project folder, next to
    the code. Run as a downloaded file or as an installed package, it has no
    folder of its own worth keeping anything in (the file unpacks itself into a
    temporary folder, the package sits in site-packages), so the records go to
    a Plainbook folder in the user's home, where a newer file finds them."""
    here = os.path.dirname(os.path.abspath(__file__))
    parts = here.replace("\\", "/").split("/")
    installed = (getattr(sys, "frozen", False) or "site-packages" in parts
                 or "dist-packages" in parts)
    if installed:
        return os.path.join(os.path.expanduser("~"), "Plainbook")
    return os.path.dirname(here)


# the journal root can be overridden; the tests and a split data folder use it
ROOT = os.path.abspath(os.environ.get("PLAINBOOK_ROOT") or default_root())
DRAFTS = os.path.join(ROOT, ".drafts")
# money moved by hand. A correction is not offered here: it has a form of its
# own, where the real balance is typed in and the difference is worked out.
MONEY_KINDS = ["deposit", "withdrawal", "fee"]
esc = H.esc
Safe = H.Safe


def js(x):
    """A value written into a <script>. JSON leaves `</script>` as it is, and
    the page would end the script there: a style word holding it cut the
    note form's script, and saving the note dropped every example."""
    return json.dumps(x).replace("<", "\\u003c")


def confirm_ask(text):
    """The confirm() call of a form's onsubmit. A record id may hold an
    apostrophe, which ended the quoted text early and left the button dead;
    JSON quotes it for the script and esc() for the attribute."""
    return f"return confirm({esc(js(text))})"


def amount(j, x, account=None, signed=False):
    """A sum of money with its currency: the account's own, or the one every
    account shares when the figure spans accounts. When they share none the
    number stands alone, because a sum of two currencies has no name."""
    if x is None:
        return "-"
    return f"{H.money(x, signed)} {H.sign(j.currency(account))}".rstrip()


WORDS_OF = {"styles": lambda t: [t.style], "timeframes": lambda t: [t.entry_tf],
            "execution": lambda t: t.execution}


def list_words(kind):
    """One of the lists of the trade form. A journal whose list was never
    edited has the starting words and, after them, the words its trades use:
    the starting words changed after 1.15.0, and a trader who had been picking
    an old one goes on finding it."""
    words = store.all_words(ROOT, kind)
    if store.words_written(ROOT, kind):
        return words
    used = {w for t in journal().trades for w in WORDS_OF[kind](t) if w}
    return words + sorted(used - set(words))


def offered(kind, *own):
    """A list of the trade form, plus what the trade being edited carries.

    A word the owner took out of a list must not vanish from a trade that has
    it: the form sends back what it shows, so a checkbox that is not drawn is a
    deletion."""
    words = list_words(kind)
    return words + [w for w in dict.fromkeys(own) if w and w not in words]

_cache = {"journal": None, "signature": None, "checked": 0.0, "drops": 0}

# One save at a time. The server answers every request on a thread of its own,
# and a save reads a record, changes it and writes it whole, so two at once
# lost one of the two: eight updates sent together left two in the file, and
# two new trades took the same id and one folder. Reading needs no lock.
_WRITES = threading.Lock()

# The forms that write a record, as they were last sent: a digest of the
# address and the body -> where the save led and what it wrote. The same bytes
# sent again, by a double click or by Back and Save, are the same save and not
# a second trade. A form is told from its twin by the token drawn into it, so
# a form with no token is never taken for a repeat.
_SENT = {}
_SENT_MAX = 200


def _sent_key(path, raw, data):
    if not one(data, "token"):
        return None
    return hashlib.sha256(path.encode("utf-8") + b"\0" + raw).digest()


def _remember(key, where, *records):
    """`records` are the paths of what the save wrote. A folder answers for as
    long as it stands, a file until it is changed: a form that adds to a
    record names the file, or an update taken out in Edit and sent again
    would be called saved and be nowhere."""
    if key is None:
        return
    _SENT[key] = (where, [(r, _mark(r)) for r in records])
    while len(_SENT) > _SENT_MAX:
        del _SENT[next(iter(_SENT))]


def _sent_before(key):
    """Where the same form led the last time, or None when it was not sent or
    when what it wrote does not stand any more."""
    where, records = _SENT.get(key) or (None, ())
    return where if all(m is not None and _mark(r) == m for r, m in records) else None


def _mark(path):
    """What tells a record from a later one under the same name: an id is
    freed by a deletion, and the next record takes it."""
    try:
        info = os.stat(path)
    except OSError:
        return None
    if os.path.isdir(path):
        return (info.st_ino,)
    return (info.st_ino, info.st_mtime_ns, info.st_size)


def _stamp(entry):
    """(name, mtime, size) of one directory entry, or None when it vanished
    between the listing and the stat."""
    try:
        st = entry.stat()
    except OSError:
        return None
    return (entry.name, st.st_mtime_ns, st.st_size)


def _signature(root):
    """What the files of the journal look like right now: the path, the
    modification time and the size of every record and owner's list the
    journal reads, and the names of the folders, so a record that was moved
    to the trash or renamed counts as a change as well as one that was edited.
    A scan of stats costs far less than parsing every file again."""
    base = os.path.join(root, store.JOURNAL)
    sig = []
    try:
        with os.scandir(os.path.join(base, store.TRADES)) as it:
            for d in sorted(it, key=lambda e: e.name):
                sig.append(("trades", d.name))
                try:
                    st = os.stat(os.path.join(d.path, store.TRADE_FILE))
                except OSError:
                    continue
                sig.append((st.st_mtime_ns, st.st_size))
    except OSError:
        sig.append(("trades", None))
    for folder in (store.ACCOUNTS, store.ADJUSTMENTS):
        try:
            with os.scandir(os.path.join(base, folder)) as it:
                for e in sorted(it, key=lambda e: e.name):
                    sig.append((folder, _stamp(e)))
        except OSError:
            sig.append((folder, None))
    for name in (store.SETTINGS_FILE, store.VOCABULARY_FILE, store.PAIRS_FILE):
        try:
            st = os.stat(os.path.join(base, name))
            sig.append((name, st.st_mtime_ns, st.st_size))
        except OSError:
            sig.append((name, None))
    return tuple(sig)


_CACHE_LOCK = threading.Lock()


def journal(fresh=False):
    """The journal, read again from disk when a file under it has changed
    (the files are the source of truth), when a handler dropped the cache, or
    when `fresh` asks for it. The same object comes back while nothing moved,
    so a page that asks twice does not parse the journal twice."""
    # one look for all four: a save on another thread drops the cache between
    # two looks, and a page would be drawn on None or keep what was dropped
    with _CACHE_LOCK:
        held, seen, checked, drops = (_cache["journal"], _cache["signature"],
                                      _cache["checked"], _cache["drops"])
    if not fresh and held is not None and time.monotonic() - checked < 0.5:
        return held
    sig = _signature(ROOT)
    now = time.monotonic()
    if fresh or held is None or sig != seen:
        # the signature is taken before the read: a file that changes during
        # it shows up as a difference on the next call
        held = Journal.load(ROOT)
    # a save that ended while this was read makes it old: it is good for the
    # page that asked and is not kept for the next one, which would answer
    # "no such trade" about a trade just opened
    with _CACHE_LOCK:
        if drops == _cache["drops"]:
            _cache.update(journal=held, signature=sig, checked=now)
    return held


def drop_cache():
    with _CACHE_LOCK:
        _cache.update(journal=None, checked=0.0, drops=_cache["drops"] + 1)


# Plainbook Lite hides, it never deletes or migrates: the tabs and the
# addresses below are left out of the nav and answer a short page, and every
# file behind them stays as it is. All the gating goes through lite() and
# these tuples, so "lite" is not compared anywhere else.
LITE_HIDDEN_TABS = ("playbooks", "plans", "notes", "cards", "reports")
LITE_HIDDEN_ROUTES = ("/playbooks", "/playbook/", "/playbook-shot/", "/plans",
                      "/plan/", "/plan-shot/", "/notes", "/note/", "/note-shot/",
                      "/cards", "/card/", "/week/", "/reports", "/report/",
                      "/share/plan/", "/share/report/")
LITE_TRASH_KINDS = ("trade", "account", "adjustment")   # the kinds Lite shows in the trash
LITE_OFF = threading.local()        # set while a POST at a hidden address runs


def lite():
    """True while the journal is the reduced edition."""
    return journal().edition == "lite"


def lite_route(path):
    return lite() and path.startswith(LITE_HIDDEN_ROUTES)


def routed_path(parts, path):
    """The address the routes see, built from the pieces they are matched on:
    a `%2F` that unquotes into a slash, or an empty piece between two, led to
    the same page as the plain address and past the prefixes of Lite."""
    return "/" + "/".join(parts) + ("/" if parts and path.endswith("/") else "")


# What the journal answers after a form: the word travels in the address of the
# redirect (`?said=`), the handler takes it out of the query before any page
# sees it, and every page draws it the same way. A thread of its own per
# request, which is what the server gives us.
SAID = threading.local()


def said_box():
    """The message, and the address cleaned of it.

    The word travels in the query, so a page reloaded an hour later would say
    "Trade opened" again. It is taken out of the address as the page appears,
    which is what history.replaceState is for; an anchor after it stays, the
    page still has to be scrolled to it."""
    text = getattr(SAID, "text", "")
    if not text:
        return ""
    return (f'<div class="toast" role="status">{esc(text)}</div>'
            f'<script>history.replaceState({{}}, "", '
            f'{js(getattr(SAID, "url", "/"))} + location.hash)</script>')


def page(title, body, tab="journal", header_right="", problems=(), home="/"):
    """A page with the journal's warnings on top of it.

    A record that failed to load is named on every page rather than in a log:
    the figures on the page are missing it, and the person has to know."""
    found = list(journal().problems) + list(problems)
    notice = ""
    if found:
        rows = "".join(f'<li><code>{esc(path)}</code>: {esc(why)}</li>'
                       for path, why in found)
        n = len(found)
        notice = (f'<div class="notice"><b>{n} record{"" if n == 1 else "s"} '
                  f'{"needs" if n == 1 else "need"} a look.</b> A file that '
                  f'could not be read is left out of every figure until it is '
                  f'fixed; the others are read and counted as each line says. '
                  f'<span class="caption">python3 tools/check_journal.py checks '
                  f'the whole journal the same way.</span><ul>{rows}</ul></div>')
    reduced = lite()
    return H.page(title, body, tab, header_right, notice, said_box(),
                  attention=tabs_asking(), home=home,
                  hidden=LITE_HIDDEN_TABS if reduced else (), lite=reduced)


def turned_off_page():
    body = ('<div class="card"><h2>Turned off in Plainbook Lite</h2>'
            '<p>This page belongs to the full Plainbook. Nothing is removed by '
            'Lite: the switch on the Accounts tab brings it back.</p>'
            '<p><a href="/accounts#edition">Open the switch</a> &middot; '
            '<a href="/">Back to the journal</a></p></div>')
    return page("Turned off", body, "accounts")


def broken_record(problems, tab, back):
    """The page of a record whose file does not read: the file and the reason
    on top, the way back under them. None when the list is empty, so that a
    route can tell a missing record (404) from a broken one."""
    if not problems:
        return None
    if lite_route(back):
        back = "/"                       # the list it belongs to is turned off
    body = (f'<div class="card"><h2>This record could not be read</h2>'
            f'<p>The file is named above with the reason. Fix it in an editor, '
            f'or move it out of the journal, and reload the page.</p>'
            f'<p><a href="{back}">Back</a></p></div>')
    return page("Not read", body, tab, problems=problems)


def tabs_asking():
    """The tabs drawn amber: the ones that wait for the owner.

    A journal with no playbook yet asks for one, because the rules are what
    the trade form will hold the trades against. A block that has run its
    course will ask for its review here as well, once trades carry a playbook.
    Lite has no such tab, so nothing waits there."""
    if lite():
        return set()
    books = store.all_playbooks(ROOT, [])
    if not books:
        return {"playbooks"}
    j = journal()
    if any(stats.review_due(p, len(playbook_trades(j, p.id))) for p in books):
        return {"playbooks"}
    return set()


# --- filters ---------------------------------------------------------------

# (form field name, object attribute, label in the interface)
FILTER_FIELDS = [("account", "account", "account"), ("pair", "pair", "pair"),
                 ("style", "style", "style"), ("direction", "direction", "direction"),
                 ("result", "result", "result")]


def apply_filters(j, q):
    trades = list(j.trades)
    for name, attr, _ in FILTER_FIELDS:
        value = (q.get(name) or [""])[0]
        if value:
            if name == "result" and value == "open":
                trades = [t for t in trades if t.is_open]
            else:
                trades = [t for t in trades if getattr(t, attr) == value]
    since = (q.get("from") or [""])[0]
    until = (q.get("to") or [""])[0]
    if since:
        trades = [t for t in trades if stats.month(t.opened) >= since]
    if until:
        trades = [t for t in trades if stats.month(t.opened) <= until]
    return trades


# what the front page is drawn by: the filters, the months and the grouping
SELECTION_FIELDS = [name for name, _, _ in FILTER_FIELDS] + ["from", "to", "group", "all"]


def selection(q):
    """The selection of the front page as a query, `?via=journal&account=..`,
    or nothing when the list stands as it opens.

    A trade opened from a filtered list carries the selection along, so that
    the trade page can offer the way back to it and its forms can land on it
    again. `via` says where the fields came from: the Statistics tab filters
    by the same names, and a cut of the statistics is another page."""
    params = {k: v[:] for k, v in q.items()
              if k in SELECTION_FIELDS and v and v[0]}
    if not params:
        return ""
    return "?" + urllib.parse.urlencode(dict(via="journal", **params), doseq=True)


def via_journal(q):
    return (q.get("via") or [""])[0] == "journal" and bool(selection(q))


def home_href(q):
    """Where the Journal tab and the sign lead from a page reached with a
    selection: the same list, drawn the same way."""
    if not via_journal(q):
        return "/"
    return "/" + selection(q).replace("?via=journal&", "?")


def back_to_journal(q):
    """The button back to the list a trade was opened from, named by what
    the list was filtered by."""
    if not via_journal(q):
        return ""
    words = [(q.get(name) or [""])[0] for name, _, _ in FILTER_FIELDS]
    words += [(q.get(name) or [""])[0] for name in ("from", "to")]
    words = [w for w in words if w]
    word = f": {esc(', '.join(words))}" if words else ""
    return f'<a class="btn" href="{home_href(q)}">← Journal{word}</a>'


def filter_form(j, q, where="/"):
    """The form of the filters, for the page it stands on: a form that posts
    to the journal and resets to the journal would throw you off any other
    tab, which is what Reset on the Statistics tab used to do."""
    values = {name: (q.get(name) or [""])[0] for name, _, _ in FILTER_FIELDS}
    choices = {
        "account": sorted(j.accounts),
        "pair": sorted({t.pair for t in j.trades}),
        "style": sorted({t.style for t in j.trades}),
        "direction": list(DIRECTIONS),
        "result": list(RESULTS) + ["open"],
    }
    parts = [f'<form class="filters" method="get" action="{where}">']
    # what the page is reading itself with rides along, or Show would quietly
    # put the curve back on the calendar and the picture back to months. The
    # period cut is the statistics' own and is written into the form, or the
    # badge would count a filter the form does not show
    period = (q.get("closed") or [""])[0] if where == "/stats" else ""
    grain = stats.grain_of(period)
    for name in ("group", "axis", "by", "count") + (("closed",) if grain else ()):
        carried = (q.get(name) or [""])[0]
        if carried:
            parts.append(f'<input type="hidden" name="{name}" '
                         f'value="{esc(carried)}">')
    if grain:
        parts.append(f'<div><label>closed in</label>'
                     f'<a class="btn" href="{cut_href(q, ("closed",))}" '
                     f'title="drop the period">{esc(period_name(period, grain))} '
                     f'×</a></div>')
    for name, _, label in FILTER_FIELDS:
        options = '<option value="">all</option>' + "".join(
            f'<option value="{esc(v)}"{" selected" if v == values[name] else ""}>'
            f'{esc(v)}</option>' for v in choices[name])
        parts.append(f'<div><label>{label}</label>'
                     f'<select name="{name}">{options}</select></div>')
    months = stats.months(j.trades)
    for name, label in (("from", "from month"), ("to", "to month")):
        current = (q.get(name) or [""])[0]
        options = '<option value="">-</option>' + "".join(
            f'<option value="{m}"{" selected" if m == current else ""}>{m}</option>'
            for m in months)
        parts.append(f'<div><label>{label}</label>'
                     f'<select name="{name}">{options}</select></div>')
    parts.append('<div><button class="btn primary">Show</button></div>')
    parts.append(f'<div><a class="btn" href="{where}">Reset</a></div>')
    parts.append("</form>")
    return "".join(parts)


# --- grouping by period ----------------------------------------------------

GROUPS = [("week", "Weeks"), ("month", "Months"), ("quarter", "Quarters")]


def group_key(date, group):
    if group == "week":
        return stats.week(date)
    if group == "quarter":
        return stats.quarter(date)
    return stats.month(date)


def group_label(key, group, sample):
    """(label, dates) for the total row. sample is any trade of the group: the
    calendar bounds of a week cannot be recovered from the key alone."""
    if group == "week":
        monday = sample.opened - timedelta(days=sample.opened.weekday())
        return key.split("-")[1], f"{monday:%d.%m} - {monday + timedelta(days=6):%d.%m.%Y}"
    if group == "quarter":
        year, q = key.split("-")
        return f"{q} {year}", ""
    year, month = key.split("-")
    return f"{reports.MONTH_NAMES[int(month) - 1]} {year}", ""


def switch(q, name, options, current, where="/"):
    """Segments inside one frame: one field of the query, its values, and the
    rest of the query kept. Three of these are read on two tabs."""
    parts = []
    for code, label in options:
        params = {k: v[:] for k, v in q.items()}
        params[name] = [code]
        href = where + "?" + urllib.parse.urlencode(params, doseq=True)
        parts.append(f'<a class="{"current" if code == current else ""}" '
                     f'href="{href}">{esc(label)}</a>')
    return '<div class="switch">' + "".join(parts) + "</div>"


def group_switch(q, current):
    return switch(q, "group", GROUPS, current)


FUNNEL = ('<svg viewBox="0 0 16 16" width="13" height="13" fill="none" '
          'stroke="currentColor" stroke-width="1.5" stroke-linejoin="round" '
          'aria-hidden="true"><path d="M2 3h12l-4.6 5.4v4.6l-2.8 1.5V8.4L2 3z"/>'
          '</svg>')


def active_filters(q):
    names = [name for name, _, _ in FILTER_FIELDS] + ["from", "to"]
    return (sum(1 for name in names if (q.get(name) or [""])[0])
            + (1 if stats.grain_of((q.get("closed") or [""])[0]) else 0))


def filters_box(j, q, where="/"):
    """The filters hide behind a button: the list matters on the front page,
    not the form.

    Since the form is out of sight, the button has to show that a filter is on,
    or it is a mystery why there are so few trades. Hence the accent and the
    count on the button."""
    count = active_filters(q)
    badge = f'<span class="badge">{count}</span>' if count else ""
    return (f'<details class="filters-box">'
            f'<summary class="btn icon{" active" if count else ""}" '
            f'title="Filters">{FUNNEL}{badge}</summary>'
            f'<div class="popover">{filter_form(j, q, where)}</div></details>')


# --- front page ------------------------------------------------------------

def result_class(t):
    # break-even wears the amber it has on the winrate tiles and the charts
    return {"Win": "win", "Lose": "lose", "BE": "be"}.get(t.result, "muted")


def link_cell(href, inner, cls=""):
    """A table cell that is entirely a link, padding included.

    The link fills the cell instead of sitting inside it, so a row is opened by
    clicking anywhere on it and not only on the few characters of the date."""
    return f'<td class="{("cell " + cls).strip()}"><a href="{href}">{inner}</a></td>'


def trade_cells(j, t):
    """Everything a trade shows in a list except the date it is read by.

    The lists read a trade by the entry and the trades of a period by the
    exit; from the account onwards the two say exactly the same things, and
    they have to keep saying them the same way."""
    r = j.r(t.id)
    return [(esc(t.account), ""),
            (H.pair(t.pair), ""), (esc(t.direction), ""), (esc(t.style), ""),
            (esc(t.entry_tf), ""), (risk_text(t.risk), "num"),
            (esc(t.result or "open"), result_class(t)),
            (H.money(t.pnl, signed=True), f"num {result_class(t)}"),
            ("-" if r is None else f"{r:+.2f}", "num")]


def trades_head(j, dates=("date",)):
    """The head of a list of trades. `dates` names the columns in front of
    the figures: one on a list read by the entry, two on the trades of a
    period, which lead with the exit they were counted by."""
    return ('<thead><tr>'
            + "".join(f'<th>{esc(name)}</th>' for name in dates)
            + '<th>account</th><th>pair</th><th>direction</th><th>style</th>'
            '<th>TF</th><th class="num">risk</th><th>result</th>'
            f'<th class="num">PnL {H.sign(j.currency())}</th>'
            '<th class="num">R</th></tr></thead>')


def trade_row(j, t, keep=""):
    """`keep` is the selection the row is opened with, see `selection`."""
    href = f"/trade/{U(t.id)}{keep}"
    cells = [(f"{t.opened:%d.%m.%Y}", "")] + trade_cells(j, t)
    return ("<tr>" + "".join(link_cell(href, inner, cls) for inner, cls in cells)
            + "</tr>")


def sum_class(x):
    return "win" if x > 0 else "lose" if x < 0 else "muted"


def sum_word(x):
    """A sum of trades said the way one trade says it, so that a bar of the
    tape is coloured by the same three words whether it is a trade or a
    period."""
    return "Win" if x > 0 else "Lose" if x < 0 else "BE"


def trades_table(j, trades, group="week", keep="", filtered=False):
    if not trades:
        # an empty journal is not a filter that matched nothing
        return ('<p class="muted">Nothing matches the filter.</p>' if filtered
                else '<p class="muted">No trades yet.</p>')
    rows = [f'<table>{trades_head(j)}<tbody>']
    buckets = {}
    for t in trades:
        buckets.setdefault(group_key(t.opened, group), []).append(t)
    for key in sorted(buckets, reverse=True):
        batch = sorted(buckets[key], key=lambda t: t.opened, reverse=True)
        s = stats.summary(j, batch)
        label, dates = group_label(key, group, batch[0])
        wr = (f'WR {s.wr:.0f}%<span class="dates">EV {s.average_r:+.2f}</span>'
              if s.decided else "-")
        rows.append(
            f'<tr class="group"><td colspan="7">'
            f'<span class="label">{esc(label)}</span>'
            f'<span class="dates">{esc(dates)}</span>'
            f'<span class="dates">{plural(len(batch), "trade")}</span></td>'
            f'<td>{wr}</td>'
            + (f'<td class="num {sum_class(s.sum_pnl)}">'
               f'{H.money(s.sum_pnl, signed=True)}</td>'
               f'<td class="num {sum_class(s.sum_r)}">{s.sum_r:+.2f}</td></tr>'
               # only open trades: no closed result yet, not a real zero
               if s.trades else
               '<td class="num muted">-</td><td class="num muted">-</td></tr>'))
        rows += [trade_row(j, t, keep) for t in batch]
    return "".join(rows) + "</tbody></table>"


# The rows the front page draws before it asks. A browser takes seconds over
# a table of a few thousand rows, each a row of links with two flags in it,
# and the list is read from the top: a journal this short draws every row.
FRONT_ROWS = 300


def newest_groups(trades, group, limit=None):
    """The trades of the newest weeks (months, quarters) that fit in `limit`
    rows, `FRONT_ROWS` unless said, whole groups only, so that the total of
    every group drawn is the total of the group. The newest group is drawn
    whatever its size."""
    limit = FRONT_ROWS if limit is None else limit
    if len(trades) <= limit:
        return trades
    buckets = {}
    for t in trades:
        buckets.setdefault(group_key(t.opened, group), []).append(t)
    shown = []
    for key in sorted(buckets, reverse=True):
        if shown and len(shown) + len(buckets[key]) > limit:
            break
        shown += buckets[key]
    return shown


def older_trades(q, shown, total):
    """The line under a list cut by `newest_groups`, and the way to the rest."""
    if shown >= total:
        return ""
    params = {k: v[:] for k, v in q.items()}
    params["all"] = ["1"]
    href = "/?" + urllib.parse.urlencode(params, doseq=True)
    return (f'<p class="caption">The newest {shown} of {total} trades. '
            f'<a href="{esc(href)}">Show all {total}</a></p>')


def period_tile(j, trades, group):
    """The total of the current week (month, quarter): what you look at first."""
    name = {"week": "this week", "month": "this month",
            "quarter": "this quarter"}[group]
    key = group_key(j.now(), group)
    # the trades that closed in the period, as a report counts a month and a
    # card counts a day; the list below groups by the entry
    inside = [t for t in trades if not t.is_open and t.closed
              and group_key(t.closed, group) == key]
    s = stats.summary(j, inside)
    if not inside:
        return (f'<div class="tile"><div class="name">{name}</div>'
                f'<div class="value muted">-</div>'
                f'<div class="sub">nothing closed yet</div></div>')
    # each figure keeps its unit in one unbreakable piece: a wrapped line
    # must not leave "R" or "%" alone at the start of the next one
    parts = [f"{len(inside)} closed"]
    if s.decided:
        parts += [f"WR {s.wr:.0f}%", f"EV {s.average_r:+.2f} R"]
    parts.append(amount(j, s.sum_pnl, signed=True))
    sub = " · ".join(f'<span class="rest">{esc(p)}</span>' for p in parts)
    return (f'<div class="tile"><div class="name">{name}</div>'
            f'<div class="value {sum_class(s.sum_r)}">{s.sum_r:+.2f} R</div>'
            f'<div class="sub">{sub}</div></div>')


def account_tiles(j):
    """Balances of the live accounts. Archived ones are not on the front page:
    the account is done with and there is nothing to watch, so it stays in the
    statistics and in the history."""
    parts = []
    for a in sorted(j.accounts):
        account = j.accounts[a]
        if account.archived:
            continue
        # Start balance, current balance and the difference in colour. Turning
        # the risk percent into dollars is done in the head, no line for it here.
        #
        # The difference is what the account earned, not simply balance minus
        # start: money paid out would otherwise read as a loss. The line adds
        # up exactly, start + result + added - cashed out is the balance.
        balance = j.balance(a)
        result = j.result(a)
        colour = H.GOOD if result >= 0 else H.BAD
        moved = ""
        if j.deposited(a):
            moved += f' · added {amount(j, j.deposited(a), a)}'
        if j.cashed_out(a):
            moved += f' · cashed out {amount(j, j.cashed_out(a), a)}'
        # the name is the way into the account: the statistics tab with this
        # account already chosen, its own equity curve and its own figures.
        # The rules of a prop firm are not here: the owner wants the balance
        # alone on the front page, and they stand on the Accounts tab
        parts.append(
            f'<div class="tile"><div class="name">'
            f'<a href="/stats?account={U(a)}" title="statistics of this account">'
            f'{esc(account.name or a)}</a></div>'
            f'<div class="value">{amount(j, balance, a)}</div>'
            f'<div class="sub">start {amount(j, account.start_balance, a)} · '
            f'<span style="color:{colour}">{amount(j, result, a, signed=True)}</span>'
            f'{moved}</div></div>')
    if not parts:
        return ('<div class="card"><p class="muted">No account yet. Create one on '
                'the <a href="/accounts">Accounts</a> tab: a short id, a name and '
                'the balance it has today.</p></div>')
    return '<div class="tiles narrow">' + "".join(parts) + "</div>"


def daily_limit_state(j, account, now=None):
    """How a prop account stands against the rules of its firm: (tile class,
    lines). A broker account has no rules and gets nothing.

    A firm closes the account for a day that loses more than the limit. What
    the day has used is `PropState.daily`, under the two switches of the
    account: the closed result, fees included, the risk still in the market,
    or both, the open risk then set against that result, so a profit closed
    today makes room for it. The day is the firm's, from its hour on its
    clock. Under it the floor of the most the account may lose, with the
    open risk taken off as well, the target, and the trading days. A tile
    turns amber at four fifths of a limit and red once one is reached."""
    worst, lines = rule_lines(j, account, now)
    cls = " over" if worst == 2 else " warn" if worst == 1 else ""
    rule = ("", " rule-warn", " rule-over")
    return cls, "".join(f'<div class="sub{rule[step]}">{esc(w)}</div>'
                        for step, w in lines)


def limit_notes(j, accounts):
    """The lines of the limits already reached, an account a block, for the
    form of a new trade: the script shows the one of the account picked.
    Nothing is refused, the trade may be one the firm allows."""
    notes = ""
    for a in accounts:
        reached = [w for step, w in rule_lines(j, j.accounts[a])[1] if step == 2]
        if reached:
            notes += (f'<div class="limit-note over" data-account="{esc(a)}" hidden>'
                      '<div>A limit of this account is reached:</div>'
                      + "".join(f'<div>{esc(w)}</div>' for w in reached)
                      + '</div>')
    return notes


def rule_lines(j, account, now=None):
    """(the worst step, [(step, line)]) of `daily_limit_state`: 2 for a limit
    reached, 1 for one near, 0 for the rest."""
    if not account.has_rules:
        return 0, []
    p = j.prop(account.id, now)
    a = account.id
    lines = []
    # each line wears the colour of its own rule, by its place in the list:
    # a daily limit reached does not paint the target and the days red
    near = {}

    def level(used, limit):
        return 2 if used >= limit else 1 if used >= 0.8 * limit else 0

    worst = 0
    # an account opened at 0 whose deposit is dated after its first trade: the
    # percent of nothing is no limit, and it used to go without a word
    unfunded = bool((account.daily_loss_percent or account.max_loss)
                    and j.base(a) <= 0)
    if unfunded:
        near[len(lines)] = 1
        lines.append("nothing to measure the rules from: no start balance, and "
                     "no deposit dated on or before the first trade")
        worst = 1
    d = p.daily
    if d.limit:
        parts = []
        if account.daily_counts_closed:
            parts.append(f"today {amount(j, p.today, a, signed=True)}")
        if account.daily_counts_open:
            if p.at_risk:
                parts.append(f"{amount(j, p.at_risk, a)} at risk in open trades")
            elif not account.daily_counts_closed:
                parts.append("nothing at risk in open trades")
            secured = len(j.at_breakeven(a))
            if secured:
                parts.append(f"{secured} at breakeven")
        words = (", ".join(parts) or "nothing counted") + f" · limit {amount(j, d.limit, a)}"
        if account.daily_loss_percent is not None:
            words += f" ({as_stored(account.daily_loss_percent)}%)"
        step = level(d.used, d.limit)
        worst = max(worst, step)
        if d.at_stops:
            words = "daily loss limit reached at the stops: " + words
        elif d.reached:
            words = "daily loss limit reached: " + words
        near[len(lines)] = step
        lines.append(words)
    # a plain trailing floor hangs from the highest balance and needs no base
    if p.floor is not None and (not unfunded or account.max_loss_mode == "trailing"):
        words = (f"floor {amount(j, p.floor, a)} ({account.max_loss_mode}), "
                 f"{amount(j, p.floor_left, a)} above it")
        if p.at_risk:
            words += f", {amount(j, p.floor_left_at_stops, a)} at the stops"
        step = level(account.max_loss - p.floor_left_at_stops, account.max_loss)
        worst = max(worst, step)
        if p.balance <= p.floor:
            words = "max loss reached: " + words
        elif step == 2:
            words = "max loss reached at the stops: " + words
        near[len(lines)] = step
        lines.append(words)
    if account.profit_target:
        share = 100.0 * max(0.0, p.made) / account.profit_target
        lines.append(f"target {amount(j, account.profit_target, a)}: "
                     f"{amount(j, p.made, a, signed=True)}, {share:.0f}%"
                     + (" · made" if p.target_left == 0 else ""))
    if account.min_days:
        lines.append(f"trading days {p.days} of {account.min_days}")
    if p.passed and not unfunded:
        lines.append("every rule met: the target is made")
    if not p.zone_found:
        lines.append(f"the clock {account.zone} is unknown here, the day is counted "
                     f"on the journal's clock")
    return worst, [(near.get(i, 0), w) for i, w in enumerate(lines)]


def breakeven_form(t, back="", keep=""):
    """The button that moves the stop of an open trade to the entry, or puts
    the risk back when it was pressed by mistake. `back` names the page the
    answer lands on; empty lands on the trade, with the selection `keep`."""
    undo = t.breakeven is not None
    return (f'<form method="post" action="/trade/{U(t.id)}/breakeven{keep}" '
            f'style="display:inline">'
            + (f'<input type="hidden" name="back" value="{esc(back)}">' if back else "")
            + ('<input type="hidden" name="undo" value="1">' if undo else "")
            + '<button class="btn" title="'
            + ("the stop is back where it was: the risk counts again"
               if undo else
               "the stop is at the entry: the risk of this trade is freed, "
               "the limits stop counting it")
            + f'">{"Undo breakeven" if undo else "Breakeven"}</button></form>')


def breakeven_chip(t):
    return (f'<span class="chip breakeven" title="stop at breakeven since '
            f'{t.breakeven:%d.%m.%Y %H:%M}">BE</span>')


def open_positions(j):
    """What is in the market now. A trade whose stop went to the entry
    carries a chip instead of its money at risk, since it can no longer
    lose it, and the count in the title says how many are held that way."""
    open_trades = j.open_trades()
    if not open_trades:
        return ""
    rows = ""
    for t in open_trades:
        secured = t.breakeven is not None
        cells = [(f"{t.opened:%d.%m.%Y %H:%M}" if t.opened_time
                  else f"{t.opened:%d.%m.%Y}", ""), (esc(t.account), ""),
                 (H.pair(t.pair), ""), (esc(t.direction), ""), (esc(t.style), ""),
                 (risk_text(t.risk), "num"),
                 (breakeven_chip(t) if secured
                  else amount(j, j.computed[t.id].risk_money, t.account), "num")]
        rows += ("<tr>" + "".join(link_cell(f"/trade/{U(t.id)}", inner, cls)
                                  for inner, cls in cells)
                 + f'<td style="white-space:nowrap"><span class="row-actions">'
                 f'{"" if secured else breakeven_form(t, "/")}'
                 f'<a class="btn" href="/close/{U(t.id)}?back=%2F">Close</a></span></td></tr>')
    secured = len(j.at_breakeven())
    title = f"Open positions: {len(open_trades)}"
    if secured:
        title += f", {secured} at breakeven"
    return (f'<div class="card is-open"><h2>{title}</h2>'
            f'<table><thead><tr><th>entry</th><th>account</th><th>pair</th>'
            f'<th>direction</th><th>style</th><th class="num">risk</th>'
            f'<th class="num">in money</th><th></th></tr></thead>'
            f'<tbody>{rows}</tbody></table></div>')


def expectancy(s):
    """The EV of a summary, with the arithmetic behind it in the tooltip.

    The tooltip splits the sum between wins, losses and break-evens, so it
    can be seen what the break-evens cost: the one thing the winrate beside
    it does not show."""
    parts = [f"{word} {total:+.2f}" for n, word, total in
             ((s.wins, "wins", s.sum_r_win), (s.losses, "losses", s.sum_r_lose),
              (s.be, "break-evens", s.sum_r_be)) if n]
    how = (f"{s.sum_r:+.2f} R over {s.measured} trades with a measured R: "
           + ", ".join(parts))
    return (f'<span class="ev {sum_class(s.average_r)}" title="{how}">'
            f'<span class="muted">EV</span> {s.average_r:+.2f} R</span>')


def winrate_tile(name, styles, j, trades):
    """Winrate over a subset of styles. An empty selection gets a dash, not 0%.

    To the right of the winrate stands the EV: what a closed trade brought on
    average, break-evens included. Under the two there are only three figures:
    wins, losses, break-evens. Which is which is told by colour, no labels
    needed."""
    s = stats.summary(j, [t for t in trades if styles is None or t.style in styles])
    if not s.trades:
        return (f'<div class="tile"><div class="name">{esc(name)}</div>'
                f'<div class="value muted">-</div>'
                f'<div class="sub muted">no trades</div></div>')
    sub = trades_breakdown(j, [t for t in trades
                               if styles is None or t.style in styles])
    value = f"{s.wr:.1f}% {expectancy(s)}" if s.decided else "-"
    return (f'<div class="tile"><div class="name">{esc(name)}</div>'
            f'<div class="value">{value}</div>'
            f'<div class="sub">{sub}</div></div>')


def export_csv(j, trades):
    """The selection as a table for a spreadsheet: every stored field and the
    figures worked out from them, one trade per line."""
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow([key for _, key in TRADE_KEYS if key != "notion id"]
               + ["R", "balance at entry", "risk in money", "currency"])
    for t in trades:
        c = j.computed[t.id]
        r = j.r(t.id)
        w.writerow([t.id, t.account, t.pair, t.direction, t.style, t.entry_tf,
                    "; ".join(t.execution), as_stored(t.risk),
                    store._date_to_text(t.opened, t.opened_time),
                    t.result or "", as_stored(t.pnl),
                    store._date_to_text(t.closed, t.closed_time),
                    store._date_to_text(t.breakeven, True),
                    t.note, t.plan,
                    t.playbook, t.playbook_version, t.setup,
                    "" if t.deviations is None else " ".join(map(str, t.deviations)),
                    "" if t.exit_deviations is None else " ".join(map(str, t.exit_deviations)),
                    "; ".join(f"{n}: {why}" for n, why in sorted(t.reasons.items())),
                    *(as_stored(getattr(t, a))
                      for a in ("entry_price", "stop_price", "target_price",
                                "exit_price", "best_price", "worst_price")),
                    "" if r is None else f"{r:.4f}",
                    f"{c.balance_at_entry:.2f}", f"{c.risk_money:.2f}",
                    j.currency(t.account)])
    return out.getvalue()


def home_page(q):
    j = journal()
    trades = apply_filters(j, q)
    group = (q.get("group") or [""])[0]
    if group not in dict(GROUPS):
        group = "week"
    s = stats.summary(j, trades)
    styles = list_words("styles")
    # a style of the list gets a tile once it has trades: a row of empty tiles
    # says nothing and pushes the ones that count off the screen
    traded = [name for name in styles if any(t.style == name for t in j.trades)]
    # the period of the tile is its exit, so the window of entry months is
    # left out of its trades; the other filters still scope it
    unbounded = apply_filters(j, {k: v for k, v in q.items()
                                  if k not in ("from", "to")})
    tiles = (f'<div class="tiles">'
             + period_tile(j, unbounded, group)
             + f'<div class="tile"><div class="name">selection</div>'
             f'<div class="value">{s.trades}</div>'
             f'<div class="sub">{"trade" if s.trades == 1 else "trades"}</div></div>'
             # the styles come from the list on the Accounts tab: one added
             # or dropped there is added or dropped here as well
             + winrate_tile("winrate overall", None, j, trades)
             + "".join(winrate_tile(f"winrate {name}", (name,), j, trades)
                       for name in traded)
             # There is deliberately no total in money here: it would add up the
             # dollars of a prop account and of your own, and those are different
             # kinds of money. The total of a selection is honestly said in R.
             + (f'<div class="tile"><div class="name">total R</div>'
                f'<div class="value">{s.sum_r:+.2f}</div>'
                f'<div class="sub">EV {s.average_r:+.2f} R</div></div>'
                if s.trades else
                '<div class="tile"><div class="name">total R</div>'
                '<div class="value muted">-</div>'
                '<div class="sub muted">no trades</div></div>')
             + '</div>')
    now = j.now()
    today = now.strftime("%Y-%m-%d")
    # Building a report belongs on the Reports tab, where the form for it is.
    # The header is for what is written before the market, not after it.
    right = '<a class="btn primary" href="/new">+ Trade</a>'
    if not lite():
        right += ('<a class="btn" href="/plan/new">+ Plan</a>'
                  f'<a class="btn" href="/card/{today}" title="the daily report card: '
                  f'the day reviewed">+ DRC</a>'
                  f'<a class="btn" href="/week/{stats.week(now)}" '
                  f'title="the weekly report card: the week reviewed">+ WRC</a>')
    # the same selection as a file: a spreadsheet gets the filtered list
    export = "/export.csv" + ("?" + urllib.parse.urlencode(
        {k: v for k, v in q.items() if k not in ("group", "all")}, doseq=True)
        if any(k not in ("group", "all") for k in q) else "")
    shown = trades if (q.get("all") or [""])[0] else newest_groups(trades, group)
    head = (f'<div class="card-head"><h2>Trades</h2>'
            f'<span class="right">{filters_box(j, q)}'
            f'{group_switch(q, group)}'
            f'<a class="btn" href="{esc(export)}" title="the selection as CSV">'
            f'CSV</a>'
            f'<a class="btn" href="{esc(share_href("/share/journal", q, group=None, all=None))}" '
            f'title="the selection as one file, to show another trader">'
            f'Share</a></span></div>')
    body = (account_tiles(j) + open_positions(j) + tiles +
            '<div class="card">' + head +
            trades_table(j, shown, group, selection(q),
                         filtered=bool(active_filters(q)))
            + older_trades(q, len(shown), len(trades)) + "</div>")
    return page("Journal", body, "journal", right)


# --- trade page ------------------------------------------------------------

def ticked_rules(p, t):
    """The rules the trade was held to, each marked met or not, or a line
    saying nobody ticked them."""
    rules = p.checklist(t.setup)
    head = (f'<p class="pb-meta"><a href="/playbook/{U(p.id)}">{esc(playbook_label(p))}</a>'
            f' <b>{esc(p.version)}</b>'
            + (f' · <b>{esc(t.setup)}</b>' if t.setup else "") + '</p>')
    if t.deviations is None:
        entry = ('<p class="muted">The rules were not ticked for this trade: '
                 'it was tied to the playbook later. Edit the trade to '
                 'tick them.</p>')
    elif not rules:
        entry = '<p class="muted">The playbook has no rules to hold it to.</p>'
    else:
        entry = marked_rules(rules, t.deviations, "met", t.reasons)
    return head + entry + management_rules(p, t)


def marked_rules(rules, broken, word, reasons=None):
    """The rules with a tick or a cross each, the reason given under a
    cross, and the count under them."""
    broken = set(broken)
    reasons = reasons or {}
    rows = "".join(
        f'<li class="{"no" if r.number in broken else "ok"}">'
        f'<span class="n">{r.number}</span><span>{esc(r.text)}'
        + (f'<span class="detail">{esc(r.detail)}</span>' if r.detail else "")
        + (f'<span class="reason">{esc(reasons[r.number])}</span>'
           if r.number in broken and r.number in reasons else "")
        + '</span></li>' for r in rules)
    count = len(broken)
    line = (f"every rule {word}" if not count else
            f"{count} rule{'s' if count != 1 else ''} not {word}")
    return f'<ol class="rules ticked">{rows}</ol><p class="caption">{line}</p>'


def management_rules(p, t):
    """The management part of the checklist: a plain list to keep in mind
    while the position is open, ticks and crosses once it is closed."""
    if not p.management:
        return ""
    head = '<h3>Management</h3>'
    if t.is_open:
        return (head + '<p class="caption">Ticked when the trade is closed.</p>'
                + rules_list(p.management))
    if t.exit_deviations is None:
        return head + ('<p class="muted">The management rules were not ticked at '
                       'the close. Edit the trade to tick them.</p>')
    return head + marked_rules(p.management, t.exit_deviations, "held", t.reasons)


def outcome_warning(t):
    """A result that disagrees with the sign of the PnL is nearly always a slip
    of the hand. It is said on the page and not refused by the form, because
    the owner may mean it: a win eaten by commission is one."""
    if t.is_open or t.pnl is None:
        return ""
    if (t.result == "Win" and t.pnl < 0) or (t.result == "Lose" and t.pnl > 0):
        return (f'<div class="notice"><b>{esc(t.result)} with a PnL of '
                f'{H.money(t.pnl, signed=True)}</b>: the result and the money '
                f'disagree. If one of them is a slip, Edit puts it right.</div>')
    return ""


def way_back(report):
    """The button back to the report a trade was opened from. The address is
    taken from the query and trusted only if it names a period, so a link
    cannot send the reader anywhere else."""
    if not report or not reports.is_period(report):
        return ""
    return (f'<a class="btn" href="/report/{U(report)}">'
            f'← {esc(reports.parse_period(report)[2])}</a>')


def report_query(data):
    """`?report=` for the address a saved card returns to, when it was opened
    from a report."""
    report = one(data, "report")
    return f"?report={U(report)}" if report and reports.is_period(report) else ""


def report_field(back, report):
    """The report a card was opened from, carried through its save so the way
    back is still there after it. Only a report `way_back` trusted."""
    return f'<input type="hidden" name="report" value="{esc(report)}">' if back else ""


def report_query_of(back, report):
    """`?report=` for a link that leads on from a card opened from a report:
    only when `way_back` trusted the report, as `report_field` does."""
    return f"?report={U(report)}" if back else ""


def back_to_note(note_id):
    """The button back to the note a trade is an example in."""
    if not note_id or not store.safe_dir_name(note_id):
        return ""
    n = store.load_note(ROOT, note_id, [])
    if n is None:
        return ""
    return f'<a class="btn" href="/note/{U(n.id)}">← {esc(n.title)}</a>'


def back_to_stats(q):
    """The button back to the cut a trade was opened from on the Statistics
    tab.

    The whole cut travels and not only its period: August, and August on
    EURUSD, are two pages under the same title with different figures, and a
    way back that dropped the pair would land on the wrong one. Only the
    fields the statistics filter by are carried, and the period only when it
    names one, so a query cannot send the reader anywhere else."""
    params = {k: v[:] for k, v in q.items() if k in CUT_FIELDS}
    period = (q.get("closed") or [""])[0]
    grain = stats.grain_of(period)
    if grain:
        params["closed"] = [period]
    if not params:
        return ""
    where = "/stats?" + urllib.parse.urlencode(params, doseq=True)
    word = f": {esc(period_name(period, grain))}" if grain else ""
    return f'<a class="btn" href="{where}">← Statistics{word}</a>'


def way_keep(q):
    """The query that carries the way back of a trade page through its forms
    (Edit, Close, Update, Breakeven, Share) and their landings. The first
    context the page trusts, in the order its back button is drawn: a report,
    a note, the front page selection, a Statistics cut. Each is checked again
    where it is drawn, so nothing untrusted gets through."""
    full = not lite()
    report = (q.get("report") or [""])[0]
    if full and report and reports.is_period(report):
        return "?report=" + U(report)
    note = (q.get("note") or [""])[0]
    if full and note and store.safe_dir_name(note) \
            and store.load_note(ROOT, note, []) is not None:
        return "?note=" + U(note)
    if via_journal(q):
        return selection(q)
    return cut_only(q, "")


def trade_page(trade_id, q):
    j = journal()
    t = next((x for x in j.trades if x.id == trade_id), None)
    if t is None:
        return None
    computed = j.computed[t.id]
    r = j.r(t.id)
    fields = [("account", j.accounts[t.account].name
               if t.account in j.accounts else t.account),
              ("pair", H.pair(t.pair)), ("direction", t.direction),
              ("style", t.style),
              ("entry TF", t.entry_tf), ("execution", ", ".join(t.execution) or "-"),
              ("risk", f"{risk_text(t.risk)} = {amount(j, computed.risk_money, t.account)}"),
              ("balance at entry", amount(j, computed.balance_at_entry, t.account)),
              ("entry", f"{t.opened:%d.%m.%Y %H:%M}" if t.opened_time
               else f"{t.opened:%d.%m.%Y}"),
              ("exit", ("-" if not t.closed else
                        f"{t.closed:%d.%m.%Y %H:%M}" if t.closed_time
                        else f"{t.closed:%d.%m.%Y}")),
              ("result", t.result or "position open"),
              ("PnL", amount(j, t.pnl, t.account, signed=True)),
              ("R", f"{r:+.2f}" if r is not None else "-")]
    typed = [(PRICE_FIELDS[n][0].replace(" price", ""), getattr(t, n))
             for n in PRICE_FIELDS if getattr(t, n) is not None]
    if typed:
        fields.append(("prices", " · ".join(f"{w} {v:.10g}" for w, v in typed)))
        p = stats.prices(t)
        if p is not None:
            said = [x for x in (
                f"RR planned {p.planned:.2f}" if p.planned is not None else "",
                f"exit {p.taken:+.2f} R" if p.taken is not None else "",
                f"best {p.best:+.2f} R" if p.best is not None else "",
                f"worst {p.worst:+.2f} R" if p.worst is not None else "",
                f"gave back {p.left:.2f} R from its best" if p.left else "") if x]
            if said:
                fields.append(("in R by price", " · ".join(said)))
    if t.breakeven is not None:
        # the risk is freed while it is open; closed, the line stays as the
        # history of the stop
        fields.insert(7, ("stop", f"at breakeven since {t.breakeven:%d.%m.%Y %H:%M}"
                          + (", the risk is freed" if t.is_open else "")))
    # the verdict and its money wear the colour of the result; R stays plain
    tone = {"result": result_class(t), "PnL": result_class(t)}
    def cell_class(k):
        return f' class="{tone[k]}"' if tone.get(k) else ""
    table = "".join(
        f'<tr><td class="muted">{esc(k)}</td><td{cell_class(k)}>{esc(v)}</td></tr>'
        for k, v in fields)
    full = not lite()
    if t.plan and full:
        table += (f'<tr><td class="muted">plan</td><td>'
                  f'<a href="/plan/{U(t.plan)}">{esc(plan_title(t.plan))}</a>'
                  f'</td></tr>')
    if t.playbook and full:
        words = [esc(playbook_title(t.playbook))]
        if t.playbook_version:
            words.append(esc(t.playbook_version))
        if t.setup:
            words.append(esc(t.setup))
        deviated = (" · rules not ticked" if t.deviations is None else
                    f' · rules not met: {", ".join(str(n) for n in t.deviations)}'
                    if t.deviations else " · every rule met")
        table += (f'<tr><td class="muted">playbook</td><td>'
                  f'<a href="/playbook/{U(t.playbook)}">{" · ".join(words)}</a>'
                  f'{deviated}</td></tr>')
    if t.note:
        table += f'<tr><td class="muted">note</td><td>{esc(t.note)}</td></tr>'
    shown_in = ([n for n in store.all_notes(ROOT, []) if t.id in n.trades]
                if full else [])
    if shown_in:
        links = ", ".join(f'<a href="/note/{U(n.id)}">{esc(n.title)}</a>'
                          for n in shown_in)
        table += (f'<tr><td class="muted">an example in</td>'
                  f'<td>{links}</td></tr>')
    checklist = ""
    if t.playbook and full:
        p = playbook_of_trade(t)
        if p is not None:
            checklist = f'<div class="card"><h2>Checklist</h2>{ticked_rules(p, t)}</div>'

    idea = ""
    for block in t.idea:
        images = "".join(f'<img src="/shot/{U(t.id)}/{U(os.path.basename(s))}" '
                         f'alt="idea screenshot">' for s in block.images)
        idea += (f'<div class="idea-block">'
                 f'{f"<h3>{esc(block.tf)}</h3>" if block.tf else ""}'
                 f'<div>{esc(block.text).replace(chr(10), "<br>")}</div>'
                 f'<div class="shots row">{images}</div></div>')
    exit_shots = "".join(
        f'<img src="/shot/{U(t.id)}/{U(os.path.basename(s))}" alt="exit screenshot">'
        for s in t.exit_images)
    conclusions = _IMAGE_IN_TEXT.sub(
        lambda m: f'<img src="/shot/{U(t.id)}/'
                  f'{U(os.path.basename(m.group(1)))}" alt="screenshot">',
        esc(t.conclusions)).replace("\n", "<br>")

    # the selection of the front page rides on every button, so that a form
    # answered from here lands back on the list the trade was opened from
    keep = way_keep(q)
    ask_delete = confirm_ask(f"Delete trade {t.id}? The folder moves to .trash."
                             + kept_for_full(t.id))
    ask_reopen = confirm_ask(f"Reopen trade {t.id}? The result and the PnL are "
                             f"cleared, and the trade is open again.")
    updates, scripts = updates_card(t, keep)
    buttons = (f'<a class="btn" href="/share/trade/{U(t.id)}{keep}" '
               f'title="the trade as one file, to show another trader">Share</a>'
               + (f'<a class="btn" href="/share/card/{U(t.id)}{keep}" '
                  f'title="the trade as one picture, to post: the pair, the '
                  f'side and the R">Card</a>' if share.card_ready(j, t) else "")
               + f'<a class="btn" href="/edit/{U(t.id)}{keep}">Edit</a>'
               f'<form method="post" action="/trade/{U(t.id)}/delete{keep}" '
               f'style="display:inline" onsubmit="{ask_delete}">'
               f'<button class="btn danger">Delete</button></form>')
    if not t.is_open:
        # the way back from a close made by mistake, as Undo breakeven is from
        # Breakeven: without it the trade had to be deleted and written again
        buttons = (f'<form method="post" action="/trade/{U(t.id)}/reopen{keep}" '
                   f'style="display:inline" onsubmit="{ask_reopen}">'
                   f'<button class="btn" title="a close made by mistake: the '
                   f'trade is open again">Reopen</button></form>' + buttons)
    if t.is_open:
        buttons = (f'<a class="btn primary" href="/close/{U(t.id)}{keep}">Close trade</a>'
                   + breakeven_form(t, keep=keep)
                   + '<a class="btn" href="#updates" title="a dated line under '
                     'the trade while it runs">Update</a>' + buttons)
    # a report names itself, a note names itself, a cut has no name of its
    # own, so those are asked first: a trade is never opened from two at once
    # a report or a note is not there in Lite, so a link back to one is not drawn
    buttons = ((full and way_back((q.get("report") or [""])[0]))
               or (full and back_to_note((q.get("note") or [""])[0]))
               or back_to_journal(q) or back_to_stats(q)) + buttons
    body = (f'<div class="card{" is-open" if t.is_open else ""}">'
            f'<h2>{esc(t.id)}</h2>{outcome_warning(t)}'
            f'<div class="trade-head"><table class="props">{table}</table>'
            f'{passport(j, t)}</div></div>'
            + checklist
            + (f'<div class="card"><h2>Idea</h2>{idea}</div>' if idea else "")
            + updates
            + (f'<div class="card"><h2>Exit moment</h2>'
               f'<div class="shots row">{exit_shots}</div></div>' if exit_shots else "")
            + (f'<div class="card"><h2>Conclusions</h2>'
               f'<div class="shots">{conclusions}</div>'
               f'</div>' if t.conclusions.strip() else "")
            + scripts)
    return page(t.id, body, "journal", buttons, home=home_href(q))


def kept_for_full(trade_id):
    """What Lite says before a trade is deleted: the notes and the cards of the
    full journal that name it are not shown here and not touched, so the
    owner knows what stays pointing at a trade in the trash. Nothing in the
    full journal, where those are on the page of the trade."""
    if not lite():
        return ""
    notes = sum(1 for n in store.all_notes(ROOT, []) if trade_id in n.trades)
    cards = sum(1 for k in store.all_cards(ROOT, []) + store.all_weeks(ROOT, [])
                if any(row.id == trade_id for row in k.assessment))
    parts = [f"{n} {word}{'' if n == 1 else 's'}"
             for n, word in ((notes, "note"), (cards, "card")) if n]
    if not parts:
        return ""
    return (f" It is also named in {' and '.join(parts)} kept for the full "
            f"journal; Restore brings it back.")


def held_words(hours):
    """A stretch of time the way a trader says it: hours under two days,
    days after."""
    if hours < 48:
        return f"{hours:.0f} h"
    return f"{hours / 24:.1f} days".replace(".0 days", " days")


def passport(j, t, now=None):
    """The right half of a trade: its result against the risk, its time in
    the market, and its place on the curve of its account. Every figure is
    worked out here from the journal; nothing of it is stored."""
    now = now or j.now()
    r = j.r(t.id)
    colour = (H.GOOD if r and r > 0 else H.BAD if r and r < 0 else
              H.WARN if r is not None else H.ACCENT)
    parts = []
    own = [x for x in j.trades if x.account == t.account and not x.is_open]
    if r is not None:
        # a trade whose R could not be measured is on neither side of it
        measured = [x for x in own if j.r(x.id) is not None]
        others = [(j.r(x.id), x.result) for x in measured if x.id != t.id]
        place = sorted((j.r(x.id) for x in measured), reverse=True).index(r) + 1
        p = stats.prices(t)
        marks = [] if p is None else [
            (v, word, colour) for v, word, colour in (
                (p.planned, "target", H.ACCENT), (p.best, "best", H.GOOD),
                (p.worst, "worst", H.BAD)) if v is not None]
        parts.append(f'<h3>Result against the risk <span class="muted">{place} of '
                     f'{len(measured)} on {esc(t.account)} by R</span></h3>'
                     + H.result_svg(r, others, j.stop_edge, marks)
                     + f'<p class="caption">The shaded band is the risk the trade was '
                       f'sized for, the ticks the other closed trades of the account.</p>')
    # the time line: exact where both ends carry an hour, by the day otherwise
    # a closed trade with no exit date has no time to draw (an old file loads)
    if t.is_open or t.closed:
        end = t.closed if not t.is_open else now
        timed = t.opened_time and (t.closed_time if not t.is_open else True)
        start = t.opened
        total = (end - start).total_seconds()
        if not timed:
            start = datetime(t.opened.year, t.opened.month, t.opened.day)
            end = datetime(end.year, end.month, end.day) + timedelta(days=1)
            total = (end - start).total_seconds()
        total = max(total, 60.0)
        at = lambda moment: min(1.0, max(0.0, (moment - start).total_seconds() / total))
        when = lambda moment, hour: f"{moment:%d.%m %H:%M}" if hour else f"{moment:%d.%m}"
        marks = [(0.0, "entry", when(t.opened, t.opened_time), H.INK)]
        spans = []
        if t.breakeven is not None:
            spans.append((0.0, at(t.breakeven), H.BAD))
            spans.append((at(t.breakeven), 1.0, H.WARN))
            marks.append((at(t.breakeven), "stop to entry", when(t.breakeven, True), H.WARN))
        else:
            spans.append((0.0, 1.0, H.BAD))
        marks.append((1.0, "now" if t.is_open else "exit",
                      when(end if t.is_open else t.closed, t.is_open or t.closed_time), colour))
        hours = total / 3600
        n = max(1, round(hours / 24))
        words = (f"{held_words(hours)} in the market" if timed
                 else f"{n} day{'' if n == 1 else 's'} in the market, the hours not written")
        if t.breakeven is not None and timed:
            words += f", {held_words((t.breakeven - t.opened).total_seconds() / 3600)} of it at risk"
        parts.append(f'<h3>{"In the market" if not t.is_open else "In the market so far"} '
                     f'<span class="muted">{esc(words)}</span></h3>' + H.hold_svg(marks, spans))
    # the curve of the account, drawn the way the Statistics tab draws it:
    # the scale of the balance, the dates, the wash against the start, the
    # tip under the pointer; the entry and the exit of this trade marked on it
    points = stats.equity_events(j, t.account)
    if len(points) >= 2:
        account = j.accounts.get(t.account)
        # an exit written without its hour stands at the start of its day,
        # and an entry later that day would be drawn after the exit
        entry = (min(t.opened, t.closed) if not t.is_open and t.closed
                 and not t.closed_time else t.opened)
        marks = [(entry, "entry", H.INK2)]
        if not t.is_open and t.closed:
            marks.append((t.closed, "exit", colour, True))
        chart = H.equity_svg(
            [(account.name or t.account if account else t.account,
              H.SERIES[sorted(j.accounts).index(t.account) % len(H.SERIES)]
              if t.account in j.accounts else H.SERIES[0], points)],
            width=560, height=220, cid="trade-equity",
            sign=H.sign(j.currency(t.account)),
            base=account.start_balance if account else None, marks=marks)
        parts.append(f'<h3>On the account <span class="muted">balance '
                     f'{amount(j, j.computed[t.id].balance_at_entry, t.account)} at the entry'
                     f'</span></h3>' + chart)
    return f'<div class="passport">{"".join(parts)}</div>'


def updates_card(t, keep=""):
    """What happened to the trade while it ran, a dated line at a time, and
    the form that adds one: it stands on the page of an open trade only,
    since a closed trade has its exit and its conclusions for the rest.
    Returns the card and the scripts the paste zone needs, and nothing at
    all for a closed trade without updates."""
    base = f"/shot/{U(t.id)}"
    lines = (f'<div class="shots">{with_shots(t.updates, base)}</div>'
             if t.updates.strip() else "")
    if not t.is_open:
        return ((f'<div class="card"><h2>Updates</h2>{lines}</div>' if lines
                 else ""), "")
    token = new_token()
    form = (f'<form method="post" action="/trade/{U(t.id)}/update{keep}" '
            f'style="margin-top:{12 if lines else 0}px">'
            f'<input type="hidden" name="token" value="{esc(token)}">'
            f'<label>add an update</label>'
            f'<input type="text" name="update" style="width:100%"'
            f' placeholder="what changed since the entry" required>'
            f'{dropzone("update", "click here and press Ctrl+V, drag a picture in or choose a file")}'
            f'<div class="actions"><button class="btn">Add</button></div>'
            f'</form>')
    card = f'<div class="card" id="updates"><h2>Updates</h2>{lines}{form}</div>'
    scripts = (f'<script>{FORM_SCRIPT}</script>'
               f'<script>document.body.dataset.token = {js(token)};'
               f'init_zones();</script>')
    return card, scripts


def add_trade_update(t, data):
    """A dated line at the end of the updates of an open trade: the stop
    moved, a partial taken, what the market did since the entry.

    The screenshots pasted with it are appended to the shots folder rather
    than rewritten into it: this form shows one zone, and a rewrite from a
    form that shows one zone would take every other picture of the trade."""
    if not t.is_open:
        raise RecordError(f"{t.id}: the trade is closed, its conclusions "
                          "are where the rest goes")
    text = one(data, "update")
    if not text:
        raise RecordError("an update without a word in it")
    token = one(data, "token")
    folder = store.trade_dir(ROOT, t.id)
    shots = add_shots(folder, "update",
                      zone_sources(data, "update", folder, token)) if token else []
    line = f"**{journal().now():%d.%m.%Y %H:%M}**: {text}"
    for name in shots:
        line += f"\n![]({name})"
    t.updates = (t.updates + "\n\n" + line) if t.updates.strip() else line
    store.save_trade(ROOT, t)
    if token:
        drop_draft(token)
    drop_cache()
    return t


# --- statistics ------------------------------------------------------------

def account_switch(j, q, selected):
    """The account picker above the curves, in the frame every other choice
    on the page is drawn in: All accounts, then each account. The choice is
    the account filter itself, so the whole page follows it.

    Archived accounts are not offered: the account is done with and there is
    nothing left to watch on its curve. One picked by hand through the filter
    still gets its segment, or the page would answer a choice it does not
    show. A journal of one account has nothing to switch and gets no frame."""
    shown = [a for a in sorted(j.accounts)
             if not j.accounts[a].archived or a == selected]
    if len(shown) < 2:
        return ""
    parts = []
    for code, name in [("", "All accounts")] + [(a, j.accounts[a].name or a)
                                                for a in shown]:
        params = {k: v[:] for k, v in q.items()}
        if code:
            params["account"] = [code]
        else:
            params.pop("account", None)
        href = "/stats" + ("?" + urllib.parse.urlencode(params, doseq=True)
                           if params else "")
        cls = ' class="current"' if code == selected else ""
        parts.append(f'<a{cls} href="{href}">{esc(name)}</a>')
    return '<div class="switch">' + "".join(parts) + "</div>"


def r_distribution(j, trades, way=lambda t: f"/trade/{U(t.id)}"):
    """Where the trades landed by the size of R, on one line: every closed
    trade a dot at its R, the dots of one R stacked, the buckets under them,
    and the two legends that count them, losses and wins. The two rings this
    replaced said the same with the two halves on two scales; on one axis a
    loss and a win of the same size stand the same distance from zero."""
    line = stats.r_line(j, trades)
    if not line:
        return ('<div class="card"><h2>R distribution</h2>'
                '<p class="muted">Nothing to plot yet.</p></div>')
    losses, wins, be = stats.r_split(j, trades)
    s = stats.summary(j, trades)
    head = (f'{s.trades} closed · {s.wins} won · {s.losses} lost'
            + (f' · {be} break-even' if be else ''))
    # a trade closed with no exit date written is still a dot; it is named by
    # its entry then
    dots = [(r, pile, bucket, way(t),
             f"{t.pair} {t.direction}, "
             f"{f'closed {t.closed:%d.%m.%Y}' if t.closed else f'opened {t.opened:%d.%m.%Y}'}"
             f"\n{r:+.2f} R · {t.result}")
            for t, r, pile, bucket in line]
    be_r = sum(r for _, r, pile, _ in line if pile == "BE")
    loss_tops = [top for _, top in stats.loss_buckets(j.stop_edge)]
    win_tops = [top for _, top in stats.WIN_BUCKETS]

    def legend(title, rows, steps):
        total = sum(n for _, n, _ in rows)
        if not total:
            return f'<div class="pile"><h3>{esc(title)}</h3><p class="muted">None yet.</p></div>'
        coloured = [(label, n, sum_r, steps[i % len(steps)])
                    for i, (label, n, sum_r) in enumerate(rows)]
        return (f'<div class="pile"><h3>{esc(title)} <span class="muted">{total}, '
                f'{sum(r for _, _, r in rows):+.1f} R</span></h3>'
                f'{H.bucket_legend(coloured, total)}</div>')
    flat = (f'<p class="caption">Break-even: {be}, {be_r:+.2f} R, the amber dots at zero.</p>'
            if be else "")
    return (f'<div class="card"><h2>R distribution</h2>'
            f'<p class="caption">{esc(head)}</p>'
            f'{H.r_line_svg(dots, loss_tops, win_tops)}'
            f'<div class="piles">{legend("Losses", losses, H.LOSS_STEPS)}'
            f'{legend("Wins", wins, H.WIN_STEPS)}</div>{flat}'
            f'<p class="caption">Every closed trade is a dot at its R, the same R '
            f'stacked; point at one for the trade, click to open it. The strip under '
            f'the dots is the buckets of the two tables; the dashed line is the stop.</p>'
            f'</div>')


def axis_switch(q, current):
    """The two readings of an equity curve: on the calendar, or one step per
    closed trade."""
    return switch(q, "axis", (("date", "By date"), ("trade", "By trade")),
                  current, "/stats")


def equity_chart(j, account, trades, since, until, axis, height, cid, width=980):
    """The curve of one account, from its start or from the day the cut
    begins, with the base the wash is coloured against."""
    points = stats.equity_events(j, account, trades, since, until)
    if not points:
        return ""
    base = points[0][1]
    return H.equity_svg([(j.accounts[account].name or account,
                          H.SERIES[sorted(j.accounts).index(account) % len(H.SERIES)],
                          points)],
                        width=width, height=height, cid=cid,
                        sign=H.sign(j.currency(account)),
                        base=base, axis=axis,
                        base_word="since the period began" if since else "from start")


# Kept out of the f-strings below: an expression part with a backslash in it
# is a syntax error before Python 3.12, and 3.10 is what the README promises.
NOTHING_TO_PLOT = "<p class='muted'>Nothing to plot yet.</p>"
EMPTY_CELL = "<span class='muted'>-</span>"


# --- the statistics -------------------------------------------------------

# Which filter of the journal a slice belongs to. A table of a report links
# out to the journal by it, a table of the statistics narrows the page itself.
SLICE_FIELDS = {"By style": "style", "By pair": "pair", "By account": "account",
                "By direction": "direction"}

# The fields that are the cut itself, as against the ones that only say how
# the page is being read (the grain of the picture, the axis of the curve).
CUT_FIELDS = [name for name, _, _ in FILTER_FIELDS] + ["from", "to"]


def cut_back(q):
    """The page one step back in the cut: the same query without the part
    added last. A row of a table appends its field to the end of the
    address, so the order of the query is the order the cut was built in,
    and the last field is the last click. The month window is one part.
    With nothing left to drop, the whole tab."""
    steps = [k for k in q if k in CUT_FIELDS or k == "closed"]
    steps = [k for k in steps if (q.get(k) or [""])[0]]
    if not steps:
        return "/stats"
    last = steps[-1]
    drop = ("from", "to") if last in ("from", "to") else (last,)
    return cut_href(q, drop)


def cut_words(j, q):
    """The cut in plain words, for a caption: the parts of the title
    without their links or flags."""
    words = []
    for name in ("pair", "style", "direction", "result", "account"):
        value = (q.get(name) or [""])[0]
        if value:
            account = j.accounts.get(value) if name == "account" else None
            words.append(account.name or value if account else
                         "still open" if name == "result" and value == "open"
                         else value)
    period = (q.get("closed") or [""])[0]
    if stats.grain_of(period):
        words.append(period_name(period, stats.grain_of(period)))
    since, until = (q.get("from") or [""])[0], (q.get("to") or [""])[0]
    if since or until:
        words.append(since if since == until else
                     f"{since} to {until}" if since and until else
                     f"from {since}" if since else f"to {until}")
    return " · ".join(words)


def cut_href(q, drop=(), where="/stats"):
    """The same page without those fields of the query."""
    params = {k: v[:] for k, v in q.items() if k not in drop}
    return where + ("?" + urllib.parse.urlencode(params, doseq=True)
                    if params else "")


def cut_only(q, where="/"):
    """The cut alone, carried to another page: what is filtered, never how
    this page happens to be drawn.

    A period cut is by the exit and travels as it is. It used to be turned
    into the months it covers so that the front page could take it, and that
    list was the entries of those months, which is a different set of trades
    from the one the figures were worked out on. The trades of a period are
    now listed on the page that counted them, so nothing has to be
    translated: the file of the selection cuts by the exit as well, and a
    trade carries the cut only to offer the way back to it."""
    params = {k: v[:] for k, v in q.items() if k in CUT_FIELDS}
    period = (q.get("closed") or [""])[0]
    if stats.grain_of(period):
        params["closed"] = [period]
    return where + ("?" + urllib.parse.urlencode(params, doseq=True)
                    if params else "")


def stats_way(q):
    """The address a trade of this page opens at: the cut rides along, so the
    trade page can offer the way back to it. The statistics' own `trade_way`,
    which does the same for a report."""
    return lambda t: cut_only(q, f"/trade/{U(t.id)}")


def cut_parts(j, q):
    """The filter written out, part by part, each with the fields it drops.

    In the order a trader says it: EURUSD swing long, on the broker, in
    August. The month window is one part, because dropping half of it leaves
    a window that was never asked for."""
    shown = []
    for name in ("pair", "style", "direction", "result", "account"):
        value = (q.get(name) or [""])[0]
        if not value:
            continue
        if name == "pair":
            word = H.pair(value)
        elif name == "account":
            account = j.accounts.get(value)
            word = esc(account.name or value if account else value)
        elif name == "result" and value == "open":
            word = "still open"
        else:
            word = esc(value)
        shown.append((word, (name,)))
    period = (q.get("closed") or [""])[0]
    grain = stats.grain_of(period)
    if grain:
        shown.append((esc(period_name(period, grain)), ("closed",)))
    since, until = (q.get("from") or [""])[0], (q.get("to") or [""])[0]
    if since and until:
        window = since if since == until else f"{since} to {until}"
    elif since:
        window = f"from {since}"
    elif until:
        window = f"to {until}"
    else:
        window = ""
    if window:
        shown.append((esc(window), ("from", "to")))
    return shown


def span_text(first, last):
    """Two dates as a span, the year written once when they share it and on
    both when they do not: 06.07 to 05.09.2026 reads as two months, and the
    whole journal is usually longer than a year."""
    if first.year != last.year:
        return f"{first:%d.%m.%Y} to {last:%d.%m.%Y}"
    return f"{first:%d.%m} to {last:%d.%m.%Y}"


def count_switch(q, twins, folded):
    """Trades or ideas: shown only when the selection holds a position taken
    on more than one account, with the number of copies it would fold."""
    if not twins:
        return ""
    word = "copy" if twins == 1 else "copies"
    return (f'<span title="{twins} {word} of a position taken on another account: '
            f'Ideas counts each position once, with the mean R of its copies; '
            f'the curves stay in money, every copy in them">'
            + switch(q, "count", [("", "Trades"), ("ideas", "Ideas")],
                     "ideas" if folded else "", "/stats") + "</span>")


def stats_head(j, q, trades, rest, count="", money=None):
    """What is being looked at, at reading size, and every part of it a way
    out of itself: the cut is the title of the page, and each word in it
    drops that one word from the filter."""
    parts = cut_parts(j, q)
    title = " · ".join(f'<a href="{cut_href(q, drop)}" title="drop this">'
                       f'{word}</a>' for word, drop in parts) or "Every closed trade"
    s = stats.summary(j, trades)
    live = [t for t in trades if t.is_open]
    closed = [t for t in trades if not t.is_open and t.closed]
    bits = [f"{s.trades} closed"]
    # the money only when every trade sits on one account: a sum of two
    # currencies has no name, and the front page refuses it the same way
    # (under Ideas the sum is read from the unfolded set, whose copies keep
    # their own accounts; a folded idea carries only the first copy's)
    accounts = {t.account for t in (money or trades) if not t.is_open}
    if s.trades and len(accounts) == 1:
        bits.append(f'<span class="{sum_class(s.sum_pnl)}">'
                    f'{amount(j, s.sum_pnl, accounts.pop(), signed=True)}</span>')
    if (q.get("count") or [""])[0] == "ideas" and count:
        word = "position" if s.trades == 1 else "positions"
        bits[0] = f"{s.trades} closed {word}, the copies on other accounts counted once"
    if live:
        bits.append(f"{len(live)} still open, not in the figures")
    if closed:
        bits.append(span_text(min(t.closed for t in closed),
                              max(t.closed for t in closed)))
    undated = s.trades - len(closed)
    if undated:
        bits.append(f"{undated} with no exit date, in the figures and not in "
                    f"the picture")
    if rest:
        word = "trade" if rest.trades == 1 else "trades"
        # the link drops the cut and opens the whole journal: no filter can
        # say "everything but this", so the words name the count and the
        # title names what opens
        bits.append(f'read against <a href="{cut_href(q, CUT_FIELDS + ["closed"])}" '
                    f'title="the whole journal">the other {rest.trades} closed '
                    f'{word}</a>')
    # under any cut the trades stand at the foot of this page, the very set
    # the figures were worked out on; with no cut the whole journal is the
    # list, and that is the Journal tab
    if active_filters(q):
        listed = '<a class="btn" href="#trades" title="the trades these ' \
                 'figures counted, at the foot of this page">The trades</a>'
    else:
        listed = f'<a class="btn" href="{cut_only(q)}" ' \
                 f'title="the same selection as a list">The trades</a>'
    # the way out stands beside the way in. Every part of the cut already
    # drops itself from the title and the form has a Reset of its own, but
    # both are easy to miss: the title reads as a heading and the form is
    # behind the funnel, so clicking a month was a door that locked. Back
    # takes one step: the cut without the part added last, so a pair and
    # then a month is left one click at a time, the way it was built. The
    # journal runs in a window with no browser buttons, which is why the
    # page carries its own
    back = (f'<a class="btn" href="{cut_back(q)}" title="one step back: the '
            f'cut without the part added last">← Back</a>'
            if active_filters(q) else "")
    reset = ('<a class="btn" href="/stats" title="drop the whole cut and read '
             'every closed trade">Reset</a>' if active_filters(q) else "")
    right = (count + back + filters_box(j, q, "/stats") + reset + listed
             + f'<a class="btn" href="{cut_only(q, "/export.csv")}" '
             f'title="the selection as CSV">CSV</a>'
             f'<a class="btn" href="{esc(cut_only(q, "/share/stats"))}" '
             f'title="these figures and their trades as one file, to show '
             f'another trader">Share</a>')
    return (f'<div class="page-head"><div><h2>Statistics</h2>'
            f'<h1 class="pb-name">{title}</h1>'
            f'<p class="pb-meta">{" · ".join(bits)}</p></div>'
            f'<span class="right">{right}</span></div>')


def rest_clause(rest, text):
    """What the trades the filter left out did, in grey. A filtered page has
    no period before it to be read against, but it always has a rest. Kept
    whole on one line, so a figure is never parted from its R."""
    return (f'<span class="muted rest">the rest: {text}</span>' if rest else "")


def ev_tile(s, rest):
    """What a closed trade of this selection brought, which is the one figure
    that stays comparable when the filter changes. The sum is under it: it
    grows with the size of the cut and says nothing between two cuts."""
    if not s.trades:
        return tile("ev per trade", "-", "no closed trades", "muted", lead=True)
    sub = " · ".join(x for x in (
        f'<span class="{sum_class(s.sum_r)} rest">Σ {r_text(s.sum_r)}</span> over '
        f'{s.measured} closed',
        rest_clause(rest, r_text(rest.average_r) if rest else "")) if x)
    return tile("ev per trade", r_text(s.average_r), sub,
                sum_class(s.average_r), lead=True)


def wr_tile(j, trades, s, rest):
    """The winrate, and beside it the winrate these trades would need to come
    out at zero. Over it they pay, under it they do not, which is what the EV
    says in one figure; the two agree because the break-evens are charged into
    both."""
    breakdown = trades_breakdown(j, trades, [t for t in trades if t.is_open])
    if not s.decided:
        return tile("winrate", "-", breakdown or "no closed trades", "muted")
    if s.thin:
        return tile("winrate", f"{s.wr:.1f}%", " · ".join(x for x in (
            breakdown, f'<span class="muted">{s.decided} decided, too few '
            f'for a rate</span>') if x), "muted")
    # the word grey and the figure in ink, the way the EV is written beside a
    # winrate everywhere else: grey on grey, this was read as decoration
    why = ("the winrate these trades need to come out at zero, with the "
           "break-evens counted in")
    if s.needed_wr is None or s.needed_wr < 0:
        needs = ""
    elif s.needed_wr > 100:
        # no winrate would do: either the break-evens cost more than a win
        # brings, or a win came back under zero after commission
        blame = ("the break-evens cost more than a win brings" if s.be
                 else "a win brought less than nothing on average")
        needs = (f'<span class="ev" title="{why}: {blame}">'
                 f'<span class="muted">needs over 100%</span></span>')
    else:
        needs = (f'<span class="ev" title="{why}">'
                 f'<span class="muted">needs</span> {s.needed_wr:.1f}%</span>')
    return tile("winrate", f"{s.wr:.1f}%{needs}", " · ".join(x for x in (
        breakdown,
        rest_clause(rest, f"{rest.wr:.1f}%" if rest and rest.decided else "-")) if x))


def payoff_tile(j, trades, s, rest, money=None):
    """How many R a win brings for every R a loss costs. A ratio carries no
    sign: whether it is enough is what the winrate needed beside it says."""
    if s.payoff is None:
        # a win closed under zero after commission is a real record, and a
        # ratio of it would carry the wrong sign; a win or a loss whose R
        # could not be measured has no average to name
        if s.average_win is not None and s.average_win <= 0:
            return tile("payoff", "-", f"a win came back at {s.average_win:+.2f} R "
                        f"on average", "muted")
        if s.average_loss is not None and s.average_loss >= 0:
            return tile("payoff", "-", f"a loss came back at {s.average_loss:+.2f} R "
                        f"on average", "muted")
        return tile("payoff", "-", "no win and loss to weigh", "muted")
    won = (f'<span class="win">{s.average_win:+.2f} R</span> won against '
           f'<span class="lose">{s.average_loss:+.2f} R</span> lost')
    if s.thin:
        return tile("payoff", f"{s.payoff:.1f} : 1",
                    f'{won} · <span class="muted">too few trades to '
                    f'weigh</span>', "muted")
    was = rest.payoff if rest else None
    # euros won against yen lost is no ratio at all, so the factor in money
    # is left out when the trades sit on accounts of different currencies.
    # `money` is the selection before Ideas folded it: a folded idea sums the
    # money of its copies under the account of the first one
    currencies = {j.currency(t.account) for t in (money or trades) if not t.is_open}
    factor = (f'profit factor {s.profit_factor:.2f} in money'
              if s.profit_factor is not None and len(currencies) == 1 else "")
    return tile("payoff", f"{s.payoff:.1f} : 1", " · ".join(x for x in (
        won, factor, rest_clause(rest, f"{was:.1f} : 1" if was else "-")) if x))


def fall_tile(j, trades, s, fall, ends_now, account=""):
    """How far the selection went under its own high, when, and whether it has
    come back. The figure is ink and never red: a fall is negative by
    definition, so painting it says nothing. `ends_now` says whether the
    selection runs to today: a cut to a month ended when the month did, and
    a hole still open at its end is not a hole open now."""
    if not s.trades:
        return tile("deepest fall from a high", "-", "no closed trades", "muted")
    _, run, _ = stats.streaks(j, trades)
    run = f"longest run of losses {run}" if run else ""
    if not fall.worst:
        return tile("deepest fall from a high", "0.00 R",
                    " · ".join(x for x in ("never below its high", run) if x))
    when = (span_text(fall.peak_at, fall.trough_at) if fall.peak_at
            else f"from the start to {fall.trough_at:%d.%m.%Y}")
    if fall.back_at:
        back = f"back on {fall.back_at:%d.%m.%Y}"
    elif fall.now < 0:
        back = (f'<span class="lose">{-fall.now:.2f} R</span> under the high '
                f'{"now" if ends_now else "at the end"}')
    else:
        back = ""
    # the account's own fall in money, when one account is looked at: the R
    # above is the selection's, this is what the balance went through
    money = ""
    if account in j.accounts:
        m = stats.money_fall(j, account)
        if m.worst:
            money = (f'the balance: {amount(j, m.worst, account, signed=True)}, '
                     f'{m.share:+.1f}% from its high')
    return tile("deepest fall from a high", r_text(fall.worst),
                " · ".join(x for x in (when, back, run, money) if x))


def stats_tiles(j, q, trades, rest, d, fall, ends_now, money=None):
    """The headline strip: six figures that say what this selection did, each
    read against the trades the filter left out. The last two are the
    report's own tiles, so the two pages are read the same way."""
    s = stats.summary(j, trades)
    best, worst = reports.extremes(j, trades)
    return ('<div class="tiles strip">'
            + ev_tile(s, rest) + wr_tile(j, trades, s, rest)
            + payoff_tile(j, trades, s, rest, money)
            + fall_tile(j, trades, s, fall, ends_now, (q.get("account") or [""])[0])
            + mistakes_tile(d, s, rules=not lite())
            + extremes_tile(j, best, worst, s.trades, stats_way(q))
            + "</div>")


# The picture of the selection over time, at four grains: one bar per trade
# while they can be told apart, else per week, month or quarter, the names the
# journal already groups by.
TAPE_TRADES = 30
GRAIN_NAMES = {"trade": "Trade by trade", "week": "Week by week",
               "month": "Month by month", "quarter": "Quarter by quarter"}
STATS_GRAINS = [("trade", "Trades")] + GROUPS


def period_grain(q, trades):
    """Which grain the picture opens on: the trades themselves while there
    are few enough to tell apart, weeks for a few months of trading, months
    up to three years, quarters past that. A history drawn at the wrong grain
    is either one column or three hundred, and a week cut by weeks is one
    bar."""
    chosen = (q.get("by") or [""])[0]
    if chosen in GRAIN_NAMES:
        return chosen
    closed = [t for t in trades if not t.is_open and t.closed]
    if len(closed) <= TAPE_TRADES or stats.grain_of((q.get("closed") or [""])[0]) == "week":
        return "trade"
    months = stats.closing_months(trades)
    span = ((int(months[-1][:4]) - int(months[0][:4])) * 12
            + int(months[-1][5:]) - int(months[0][5:]) + 1)
    return "week" if span < 4 else "month" if span <= 36 else "quarter"


def month_start(key):
    """The first day of a month written as 2026-08, None when it is neither.

    A month arrives from a select, but it also arrives from an address typed
    by hand, and a page may not fall over because of one."""
    try:
        return datetime.strptime(key + "-01", "%Y-%m-%d")
    except ValueError:
        return None


def period_monday(key):
    """The Monday of a week key, which the key alone does not carry."""
    return datetime.fromisocalendar(int(key[:4]), int(key[6:]), 1)


def period_name(key, group):
    """The period as it is read: W31 27.07, August 2026, Q3 2026. A week is
    numbered the way the front page numbers it, the zero kept."""
    if group == "week":
        return f"{key.split('-')[1]} {period_monday(key):%d.%m.%Y}"
    return reports.parse_period(key)[2]


def period_href(key, group, q):
    """A period narrows this page to itself, the way a pair or a style does,
    or None for a period that reaches outside the cut the page is on.

    By the exit, which is how the row was counted, so the figures after the
    click are the figures of the row. That promise cannot be kept by a week
    that straddles the edge of the month the page is cut to: the week's page
    would count its days outside the month too, so such a bar is drawn
    without a link and its title says why."""
    cut = (q.get("closed") or [""])[0]
    if stats.grain_of(cut) and not period_inside(key, cut):
        return None
    params = {k: v[:] for k, v in q.items()}
    params["closed"] = [key]
    return "/stats?" + urllib.parse.urlencode(params, doseq=True)


def period_inside(key, cut):
    """Whether one period lies wholly inside another."""
    start, end = stats.period_bounds(key)
    cut_start, cut_end = stats.period_bounds(cut)
    return cut_start <= start and end <= cut_end


def period_marks(rows, group):
    """Where the unit above the grain turns over: the months across a row of
    weeks, the years across months and quarters."""
    marks, last = [], None
    for i, (key, _) in enumerate(rows):
        if group == "week":
            monday = period_monday(key)
            unit, label = f"{monday:%Y-%m}", reports.MONTH_NAMES[monday.month - 1][:3]
            # a row of weeks can run over a new year, and two Januaries look
            # alike unless one of them says which it is
            if last and unit[:4] != last[:4]:
                label += f" {monday:%Y}"
        else:
            unit = label = key[:4]
        if unit != last:
            marks.append((i, label))
            last = unit
    return marks


def period_label(key, group):
    """The short name under a bar: W36, Aug, Q3."""
    if group == "week":
        return key.split("-")[1]
    if group == "quarter":
        return key[5:]
    return reports.MONTH_NAMES[int(key[5:]) - 1][:3]


def periods_card(j, q, trades, group):
    """The selection over time, one bar each, beside the R distribution the way the
    report stands its tape beside them. The card holds the picture and one
    sentence, so its height is a constant of the design and not of the
    journal; the same figures as a table stand among the tables below.

    The R of a period and not its money: the accounts are of different sizes,
    and a hundred dollars means one thing on a small account and another on a
    prop."""
    head = (f'<div class="card-head"><h2>{esc(GRAIN_NAMES[group])}</h2>'
            f'<span class="right">{switch(q, "by", STATS_GRAINS, group, "/stats")}'
            f'</span></div>')
    if group == "trade":
        order = sorted((t for t in trades if not t.is_open and t.closed),
                       key=lambda t: (t.closed, t.id))
        if not order:
            return f'<div class="card">{head}{NOTHING_TO_PLOT}</div>'
        # the marks name weeks over a couple of months and months past that
        short = (order[-1].closed - order[0].closed).days <= 70
        tape = trade_tape(j, order, "month" if short else "quarter",
                          stats_way(q), width=810, height=290)
        caption = (f'One bar per closed trade in the order of the exits, a line '
                   f'where a new {"week" if short else "month"} begins; the dashed '
                   f'line is the stop, -1 R. Each bar opens its trade.')
        return f'<div class="card">{head}{tape}<p class="caption">{caption}</p></div>'
    rows = stats.by_period(j, trades, group)
    if not rows:
        return f'<div class="card">{head}{NOTHING_TO_PLOT}</div>'
    cut = (q.get("closed") or [""])[0]
    bars = []
    for key, s in rows:
        if not s.trades:
            bars.append((None, "", "", ""))
            continue
        words = (f"{period_name(key, group)}: {s.sum_r:+.2f} R, {s.trades} "
                 f"trade{'' if s.trades == 1 else 's'}"
                 + (f", WR {s.wr:.1f}%" if s.decided else ""))
        href = period_href(key, group, q)
        if href is None:
            words += f", partly outside {period_name(cut, stats.grain_of(cut))}"
        bars.append((s.sum_r, sum_word(s.sum_r), href or "", words))
    # drawn at the width it is shown at: a picture stretched or squeezed
    # carries its labels with it
    tape = H.tape_svg(bars, period_marks(rows, group), width=810, height=290,
                      stop=None, bar_max=46.0,
                      labels=[period_label(key, group) for key, _ in rows])
    noun = group
    caption = (f'One bar per {noun}, the R of the trades that closed in it, '
               f'oldest on the left; a {noun} that closed nothing keeps its '
               f'place. A bar narrows this page to that {noun}, counted by '
               f'the exit.')
    return f'<div class="card">{head}{tape}<p class="caption">{caption}</p></div>'


PERIOD_TABLE_ROWS = 12


def periods_table(j, q, trades, group):
    """The periods as a table among the tables, newest first, the way the
    journal is read. The newest twelve stand open and the rest fold: sixty
    weeks are sixty rows only for the reader who asks for them, and a card
    of that height would push everything beside it out of reach."""
    group = "month" if group == "trade" else group
    rows = [(key, s) for key, s in reversed(stats.by_period(j, trades, group))
            if s.trades]
    if len(rows) < 2:
        return ""
    noun = group + "s"

    def link(_, key):
        return period_href(key, group, q)

    def first(key):
        return esc(period_name(key, group))
    shown, rest = rows[:PERIOD_TABLE_ROWS], rows[PERIOD_TABLE_ROWS:]
    table = slice_table(j, "By period", shown, link, first=first)
    if rest:
        table += (f'<details class="fold"><summary>{len(rest)} more {noun}</summary>'
                  f'{slice_table(j, "By period", rest, link, first=first)}</details>')
    caption = (f'By the exit, newest first; a row narrows this page to that '
               f'{group}.')
    return (f'<div class="card"><h2>By {group}</h2>{table}'
            f'<p class="caption">{caption}</p></div>')


# The trades of a period stand open until they stop being a list and start
# being an archive; the tail folds, the way the table of periods folds its own.
PERIOD_TRADES_ROWS = 30


def closed_row(j, t, way):
    """A row of a list read by the exit.

    The exit leads because it is what the period was counted by, and the
    entry stands beside it because the distance between the two dates is the
    whole difference between this list and the journal's."""
    href = way(t)
    cells = [(f"{t.closed:%d.%m.%Y}" if t.closed else "-", ""),
             (f"{t.opened:%d.%m.%Y}", "muted")] + trade_cells(j, t)
    return ("<tr>" + "".join(link_cell(href, inner, cls)
                             for inner, cls in cells) + "</tr>")


# Said under the list on the Statistics tab and under the same list on a
# report, so that the two never drift apart.
PERIOD_TRADES_WHY = (
    "The trades these figures counted, newest exit first. A period goes by "
    "the exit, so a trade entered before it and closed inside it stands here, "
    "where the journal listed over the same months would not have it. A row "
    "opens its trade, which carries the way back.")

# The same card under a cut with no period in it: the trades of a pair, a
# style or a month window, listed on the page whose figures they made
CUT_TRADES_WHY = (
    "The closed trades these figures counted, newest exit first, the entry "
    "beside it. A row opens its trade, which carries the way back to this cut.")


def period_trades_card(j, trades, name, way, title="Trades of this period",
                       why=PERIOD_TRADES_WHY):
    """The trades a period closed, newest exit first: the very set the figures
    of that period were worked out on.

    A report is a period and always has one; the Statistics tab has one only
    under a period cut, which is the one selection the journal's own list
    cannot express, since the filter there picks by the entry. `way` gives
    the address a row opens, and it is what carries the reader back: to the
    report on one page, to the cut on the other.

    Flat, with no groups: a group heading is built from the entry date, and
    a July heading inside an August card would say the opposite of what the
    card is for."""
    order = sorted(trades, key=lambda t: (t.closed or datetime.min, t.id),
                   reverse=True)
    if not order:
        return ""
    shown, rest = order[:PERIOD_TRADES_ROWS], order[PERIOD_TRADES_ROWS:]
    head = trades_head(j, ("closed", "entered"))
    body = "".join(closed_row(j, t, way) for t in shown)
    table = f'<div class="scroll"><table>{head}<tbody>{body}</tbody></table></div>'
    if rest:
        more = "".join(closed_row(j, t, way) for t in rest)
        table += (f'<details class="fold"><summary>{len(rest)} more '
                  f'{"trade" if len(rest) == 1 else "trades"}</summary>'
                  f'<div class="scroll"><table>{head}<tbody>{more}</tbody></table></div></details>')
    return (f'<div class="card" id="trades"><div class="card-head">'
            f'<h2>{esc(title)}</h2>'
            f'<span class="right caption">{len(order)} closed in '
            f'{esc(name)}</span></div>{table}'
            f'<p class="caption">{why}</p></div>')


def stats_url(q):
    """This page as it is drawn, filter and axis included: the address a form
    of the Statistics tab comes back to."""
    params = {k: v[:] for k, v in q.items()}
    return "/stats" + ("?" + urllib.parse.urlencode(params, doseq=True)
                       if params else "")


def stop_edge_slider(j, back):
    """The slider that sets where a stop ends and an overrun begins. It
    submits on release and comes back to the page it stood on, down to its
    card, and the figure beside it follows the thumb while it is dragged."""
    low, high = store.STOP_EDGE_RANGE
    return (f'<form method="post" action="/settings/stop-edge" class="edge" '
            f'title="up to this loss a stop is the stop as designed">'
            f'<input type="hidden" name="back" value="{esc(back)}">'
            f'<span>stop up to</span>'
            f'<input type="range" name="stop_edge" min="{low:g}" max="{high:g}" '
            f'step="0.1" value="{j.stop_edge:g}" '
            f'oninput="this.nextElementSibling.value = \'-\' + '
            f'Number(this.value).toFixed(1) + \' R\'" '
            f'onchange="this.form.submit()">'
            f'<output>-{j.stop_edge:.1f} R</output></form>')


def past_stop_card(j, q, trades):
    """The losses that went deeper than the risk allowed, worst first, each a
    way to its trade. Ten at most: on a report the list is a month's and
    every row is worth opening, on the whole history it is an archive.

    The card stands even when nothing went past the stop, because the slider
    that sets the stop edge lives in its head."""
    past = stats.past_stop(j, trades)
    slider = stop_edge_slider(j, stats_url(q))
    if not past:
        return (f'<div class="card" id="past-stop"><div class="card-head">'
                f'<h2>Past the stop</h2>{slider}</div>'
                f'<p class="muted">No loss in this selection went past '
                f'-{j.stop_edge:g} R.</p>'
                f'<p class="caption">{past_stop_why(j.stop_edge)}</p></div>')
    shown = past[:10]
    cut = f"The ten deepest of {len(past)}, and the total over them all. " \
        if len(past) > len(shown) else ""
    cost = stats.past_stop_cost(j, past)
    return (f'<div class="card" id="past-stop"><div class="card-head">'
            f'<h2>Past the stop</h2>{slider}<span class="right caption">'
            f'{len(past)} over the stop by '
            f'<span class="{sum_class(cost)}">{r_text(cost)}</span></span></div>'
            f'<table>{PAST_STOP_HEAD}'
            f'<tbody>{past_stop_rows(j, shown, stats_way(q))}'
            f'</tbody></table>'
            f'<p class="caption">{cut}{past_stop_why(j.stop_edge)}</p></div>')


def past_stop_tall():
    """The height Past the stop is dealt at: full, ten rows and the longest
    caption, however many losses it holds. Moving the slider changes the
    rows, and a card priced by them would jump to the other column under
    the hand that moves it."""
    # an edge with a tenth gives the longest caption
    return guess_height("<tr>" * 11 + '<td class="pair">' * 10
                        + '<p class="caption">The ten deepest of 99, and the '
                        f'total over them all. {past_stop_why(1.5)}</p>')


def breakeven_card(j, q, trades):
    """The stops moved to the entry against the ones that stayed: the same
    four figures as every table, how the moved ones ended, and how soon the
    stop was moved."""
    b = stats.breakeven_split(j, trades)
    if not b.moved.trades:
        return ""
    m = b.moved
    table = slice_table(j, "", [("stop moved to breakeven", m),
                                ("stop stayed", b.stayed)], None)
    ends = (f'<span class="win">{m.wins} won</span>, '
            f'<span class="be">{m.be} stopped at the entry</span>'
            + (f', <span class="lose">{m.losses} lost after it</span>' if m.losses else ""))
    body = f'<p class="pb-meta">After the move: {ends}.'
    if b.median_hours is not None:
        body += (f' Moved after <b>{esc(reports._hours(b.median_hours))}</b> in the '
                 f'middle case')
        if b.median_share is not None:
            body += f', at <b>{b.median_share * 100:.0f}%</b> of the hold'
        body += "."
    body += "</p>"
    return (f'<div class="card"><div class="card-head"><h2>Stop at breakeven</h2>'
            f'<span class="right caption">moved on {m.trades} of '
            f'{m.trades + b.stayed.trades}</span></div>{table}{body}</div>')


def stats_rules_card(j, d):
    """Which rules gave way and what it cost, over the ticked trades of the
    selection, the report's table. A rule is numbered inside its playbook,
    and the table says which playbook when more than one is in the cut."""
    if not d.ticked:
        return ""
    return f'<div class="card"><h2>What a rule costs</h2>{rules_table(j, d)}</div>'


def stats_link(q):
    """A row of a slice narrows this page to that value. The name of the cut
    at the top drops it again, which is why a row does not have to lead
    somewhere else to be a way back."""
    def link(heading, value):
        field = SLICE_FIELDS.get(heading)
        if not field or not value:
            return None
        params = {k: v[:] for k, v in q.items()}
        params[field] = [value]
        return "/stats?" + urllib.parse.urlencode(params, doseq=True)
    return link


def stats_slice(j, heading, rows, link, caption=""):
    """One slice table, or nothing when it has a single row: a page already
    cut to one style says nothing by printing a table of that one style."""
    if len(rows) < 2:
        return ""
    return slice_card(j, heading, rows, link, caption=caption)


def guess_height(card):
    """A card's height in pixels, estimated from what is in it: close enough
    to deal the cards of a zone into two columns that end together.

    Measured on the page: a row of a table is 33 px, a row that carries the
    coins of a pair 37, a caption 22 and 16 more per line of about 120
    characters, a heading inside a card 26, a folded table one line, a row of
    tiles about 100, and the head and padding of a card 86. The estimate is
    not the layout, so the columns are dealt on it and never trusted to the
    pixel; the smallest card of the zone is the bound on how far they can
    end apart."""
    shown = re.sub(r"<details.*?</details>", "<details>", card, flags=re.S)
    captions = re.findall(r'<p class="caption">(.*?)</p>', shown, re.S)
    lines = sum(-(-len(re.sub("<[^>]+>", "", c)) // 120) for c in captions)
    return (86 + 33 * shown.count("<tr") + 4 * shown.count('class="pair"')
            + 22 * len(captions) + 16 * lines + 26 * shown.count("<h3>")
            + 30 * shown.count("<details") + (100 if 'class="tile"' in shown else 0))


def deal(cards, pinned=0):
    """The cards of a zone in two columns that end together, whatever the
    journal put in them.

    Every card goes whole into one column; among all the ways to split them
    the one whose columns differ least is taken, and inside a column the
    cards keep the order they were given in, so the reading stays top to
    bottom. The first `pinned` cards are placed before the choice is made,
    the first at the top of the left column, the second at the top of the
    right, for the pair a reader expects to find side by side. One card
    stands alone across the page; none is nothing. A card given as a pair
    of the page and a height is dealt at that height."""
    cards = [c if isinstance(c, tuple) else (c, guess_height(c))
             for c in cards if c]
    if not cards:
        return ""
    if len(cards) == 1:
        return cards[0][0]
    left, right = cards[:1], cards[1:2] if pinned > 1 else []
    rest = cards[1 if pinned == 1 else 2 if pinned > 1 else 0:]
    if not pinned:
        left, right = [], []
    tall_left = sum(h for _, h in left)
    tall_right = sum(h for _, h in right)
    best, best_mask = None, 0
    # every split of a dozen cards is a few thousand sums; past that, each
    # card goes to the column that is shorter when its turn comes
    if len(rest) <= 12:
        for mask in range(1 << len(rest)):
            a = tall_left + sum(h for i, (_, h) in enumerate(rest) if not mask >> i & 1)
            b = tall_right + sum(h for i, (_, h) in enumerate(rest) if mask >> i & 1)
            if best is None or abs(a - b) < best:
                best, best_mask = abs(a - b), mask
        for i, card in enumerate(rest):
            (right if best_mask >> i & 1 else left).append(card)
    else:
        for card in rest:
            if tall_left <= tall_right:
                left.append(card)
                tall_left += card[1]
            else:
                right.append(card)
                tall_right += card[1]
    if not left or not right:
        return "".join(c for c, _ in left + right)
    return (f'<div class="twin"><div>{"".join(c for c, _ in left)}</div>'
            f'<div>{"".join(c for c, _ in right)}</div></div>')


def equity_card(j, q, trades, selected, axis, since, until):
    """The curves of the accounts across the page, one beside another: each
    on its own scale, drawn at the width of its cell, so a journal of one
    account and a journal of four fill the same card."""
    filtered = any((q.get(name) or [""])[0] for name, _, _ in FILTER_FIELDS
                   if name != "account") or since
    how = (' With a filter on, only the chosen trades move the line from the '
           'start of the cut, over the balance everything before them had '
           'built.' if filtered else '')
    legend = ('Each account on its own scale; the dashed line is the balance '
              'the curve starts from, a hollow dot money that moved outside a '
              'trade.')
    if selected in j.accounts:
        shown = [selected]
    else:
        shown = [a for a in sorted(j.accounts) if not j.accounts[a].archived]
    drawn = [a for a in shown if stats.equity_events(j, a, trades, since, until)]
    # rows of the same width: three across at most, four as two and two, so
    # that a last row is never one chart beside an empty cell
    n = len(drawn) if len(drawn) <= 3 else 2 if len(drawn) % 2 == 0 else 3
    width = (1368 - 16 * (n - 1)) // max(n, 1)
    height = 230 if n == 1 else 200
    def curve(i, a):
        def at(width, cid):
            return equity_chart(j, a, trades, since, until, axis, height, cid, width)
        if n > 1:
            return at(width, f"acc-{i}")
        # one curve is drawn as wide as the page, and on a narrow window its
        # figures shrank with it past reading: a second drawing stands in there
        return (f'<div class="chart-wide">{at(width, f"acc-{i}")}</div>'
                f'<div class="chart-narrow">{at(680, f"acc-{i}-narrow")}</div>')

    charts = "".join(
        f'<div><h3>{esc(j.accounts[a].name or a)}</h3>{curve(i, a)}</div>'
        for i, a in enumerate(drawn))
    if any(j.accounts[a].archived for a in j.accounts if a not in shown):
        legend += (' Archived accounts are not drawn; their trades stay in the '
                   'figures.')
    head = (f'<div class="card-head"><h2>Equity</h2>{account_switch(j, q, selected)}'
            f'<span class="right">{axis_switch(q, axis)}</span></div>')
    body = (f'<div class="charts" style="grid-template-columns:repeat({n},1fr)">'
            f'{charts}</div>' if charts else NOTHING_TO_PLOT)
    return f'<div class="card">{head}{body}<p class="caption">{legend}{how}</p></div>'


def stats_page(q):
    """The whole history, cut any way you like: what the cut did, when it did
    it, and where in it the money came from.

    A report answers one month and a playbook page answers one system. This
    tab is the only page with no period of its own and a free filter, so
    everything on it is written to be read against the trades the filter left
    out. The zones are the report's, in the report's order: the cut as the
    title, the strip, the tape beside the R distribution, then the page's own picture,
    the curves, then the playbooks and the rules and the tables."""
    j = journal()
    period = (q.get("closed") or [""])[0]
    grain_cut = stats.grain_of(period)
    # the months of the filter pick by the entry, a period picks by the exit:
    # a row of the picture must answer with the figures it was clicked on
    trades = stats.closed_in(apply_filters(j, q), period)
    # the trades the filter left out: what every grey figure of the strip is
    # read against. Nothing to compare with when nothing was filtered
    chosen = {t.id for t in trades}
    left_out = [t for t in j.trades if t.id not in chosen]
    # the curves are money and stay with every copy; the figures in R can
    # count a position held on two accounts once, see stats.Ideas
    money_j, money_trades = j, trades
    twins = stats.copies(trades)
    folded = twins and (q.get("count") or [""])[0] == "ideas"
    rest_j = j
    if folded:
        j, trades = stats.ideas(j, trades)
        # the rest is folded on its own journal view: its copies carry their
        # own mean R, which the folded selection's view does not know
        rest_j, left_out = stats.ideas(money_j, left_out)
    s = stats.summary(j, trades)
    rest = (stats.summary(rest_j, left_out)
            if active_filters(q) and any(not t.is_open for t in left_out) else None)
    count = count_switch(q, twins, folded)
    if not s.trades:
        body = (stats_head(j, q, trades, rest, count, money_trades)
                + '<p class="muted">No closed trade matches this selection, '
                'so there are no figures to show.</p>')
        return page("Statistics", body, "stats")

    axis = (q.get("axis") or ["date"])[0]
    if axis not in ("date", "trade"):
        axis = "date"
    # with a month filter or a period cut the curve begins at the balance the
    # account entered it with, not at the day the account was opened, and a
    # period ends it: the report of the month draws the same curve
    since, until = month_start((q.get("from") or [""])[0]), None
    if grain_cut:
        start, until = stats.period_bounds(period)
        since = max(since, start) if since else start
    ends_now = not grain_cut and not (q.get("to") or [""])[0]
    grain = period_grain(q, trades)
    link = stats_link(q)
    problems = []
    d = reports.discipline(ROOT, j, trades, problems,
                           playbooks=[] if lite() else None, rules=not lite())
    slices = {heading: stats.by_values(j, trades, key)
              for heading, key in reports.SLICES}
    if folded:
        # a folded idea sits on its first copy's account and would carry every
        # copy's money there: the account slice reads the unfolded set
        slices["By account"] = stats.by_values(
            money_j, money_trades, dict(reports.SLICES)["By account"])
    books = "" if lite() else by_playbook_card(j, trades)
    rules = "" if lite() else stats_rules_card(j, d)
    # the playbooks beside the rules, as on the report; everything after them
    # is dealt into the two columns by height
    cards = [books, rules, (past_stop_card(j, q, trades), past_stop_tall()),
             breakeven_card(j, q, trades),
             periods_table(j, q, trades, grain),
             stats_slice(j, "By pair", slices["By pair"], link),
             stats_slice(j, "By style", slices["By style"], link),
             stats_slice(j, "By account", slices["By account"], link),
             stats_slice(j, "By direction", slices["By direction"], link),
             weekday_card(j, trades),
             prices_card(trades),
             stats_slice(j, "By entry TF", slices["By entry TF"], link),
             stats_slice(j, "By execution", slices["By execution"], link,
                         caption="A trade entered on two formats stands in "
                                 "both rows."),
             stats_slice(j, "By time in the market", stats.by_hold(j, trades), link,
                         caption="Whole days between the entry and the exit: an "
                                 "exit is often written without an hour.")]
    body = (stats_head(j, q, trades, rest, count, money_trades)
            + stats_tiles(j, q, trades, rest, d, stats.drawdown(j, trades), ends_now,
                          money_trades)
            + f'<div class="pictures">{periods_card(j, q, trades, grain)}'
            f'{r_distribution(j, trades, stats_way(q))}</div>'
            + equity_card(money_j, q, money_trades, (q.get("account") or [""])[0],
                          axis, since, until)
            + deal(cards, pinned=2 if books and rules else 1 if books else 0)
            + '<p class="caption">A row of the pair, style, account, direction '
            'or period table narrows this page to that value, and the name of '
            'the cut at the top drops it again. WR is wins against wins and '
            'losses, EV is Σ R over every closed trade with a measured R, break-evens included; '
            'a winrate from fewer than five decided trades stands in grey. The '
            'winrate after "needs" is the one this selection would have to '
            'hold to come out at zero R. The months in the filter pick trades '
            'by the entry, a period of the picture by the exit, and the list '
            'of a period at the foot of this page goes by the exit throughout.'
            '</p>'
            # last and across the page: eleven columns do not fit half of it,
            # and guess_height would price thirty rows high enough to throw
            # the two columns above out of step
            + (period_trades_card(j, trades, period_name(period, grain_cut),
                                   stats_way(q)) if grain_cut else
               # a period cut holds closed trades only; a plain filter
               # carries the open ones too, and they are not in the figures
               period_trades_card(j, [t for t in trades if not t.is_open],
                                  cut_words(j, q), stats_way(q),
                                  "Trades of this cut", CUT_TRADES_WHY)
               if active_filters(q) else ""))
    return page("Statistics", body, "stats", problems=problems)


def by_playbook_card(j, trades):
    """The playbooks first: a row each with its setups under it, and the
    trades taken under none last. Nothing when no trade names a playbook."""
    rows = stats.by_playbook(j, trades)
    if not any(pid != stats.NO_PLAYBOOK for pid, _, _ in rows):
        return ""
    names = {b.id: playbook_label(b) for b in store.all_playbooks(ROOT, [])}
    body = ""
    for pid, s, c in rows:
        if pid == stats.NO_PLAYBOOK:
            body += (f'<tr><td class="muted">{stats.NO_PLAYBOOK}</td>{figures_cells(s)}'
                     f'<td class="num">{H.money(s.sum_pnl, signed=True)}</td>'
                     f'<td class="num">-</td><td class="num">-</td></tr>')
            continue
        body += (f'<tr><td><a href="/playbook/{U(pid)}">{esc(names.get(pid, pid))}</a></td>'
                 f'{figures_cells(s)}<td class="num">{H.money(s.sum_pnl, signed=True)}</td>'
                 f'{clean_cell(c)}{held_cell(c)}</tr>')
        own = [t for t in trades if t.playbook == pid]
        setups = stats.by_setup(j, own)
        if len(setups) > 1 or (setups and setups[0][0] != "-"):
            for name, ss, cc in setups:
                body += (f'<tr class="sub"><td>{esc(name)}</td>{figures_cells(ss)}'
                         f'<td class="num">{H.money(ss.sum_pnl, signed=True)}</td>'
                         f'{clean_cell(cc)}{held_cell(cc)}</tr>')
    return (f'<div class="card"><h2>By playbook</h2><table><thead><tr><th></th>'
            f'{figures_head()}<th class="num">Σ {H.sign(j.currency())}</th>'
            f'<th class="num">clean</th><th class="num">held</th></tr></thead>'
            f'<tbody>{body}</tbody></table>'
            f'<p class="caption">Closed trades by the playbook they were opened '
            f'under, its setups beneath it. Clean is the share of ticked trades '
            f'that met every rule at the entry, held the share that kept every '
            f'management rule to the close; a trade never ticked is counted and '
            f'says nothing about the rules.</p></div>')


# --- search ----------------------------------------------------------------

def _snippet(texts, needle, width=110):
    """The first place the word occurs, with a little of what surrounds it."""
    low = needle.lower()
    for text in texts:
        text = (text or "").replace("\n", " ")
        text = _BOLD.sub(r"\1", text)      # the markers are not what was looked for
        i = text.lower().find(low)
        if i < 0:
            continue
        start = max(0, i - width // 3)
        end = min(len(text), i + len(needle) + width * 2 // 3)
        return Safe(("…" if start else "") + esc(text[start:i])
                    + f"<mark>{esc(text[i:i + len(needle)])}</mark>"
                    + esc(text[i + len(needle):end]) + ("…" if end < len(text) else ""))
    return ""


def search_page(q):
    needle = (q.get("q") or [""])[0].strip()
    j = journal()
    reduced = lite()
    where = ("from an idea, a conclusion or a note of a trade" if reduced else
             "from an idea, a conclusion, a plan, a note, a playbook, a card or a report")
    form = (f'<form method="get" action="/search" class="filters">'
            f'<div style="flex:1"><label>a word or a phrase</label>'
            f'<input type="text" name="q" value="{esc(needle)}" style="width:100%" '
            f'autofocus placeholder="{where}">'
            f'</div><div><button class="btn primary">Find</button></div></form>')
    if not needle:
        looks = ("Looks through the text of every trade: the ideas, the "
                 "conclusions, the updates and the notes. " if reduced else
                 "Looks through the text of every trade, plan, note, playbook, card and report: "
                 "the ideas, the conclusions, the notes, the analysis, the rules, "
                 "the reviews. ")
        body = (f'<div class="card"><h2>Search</h2>{form}<p class="caption">'
                f'{looks}Case does not matter.</p></div>')
        return page("Search", body, "search")

    low = needle.lower()

    def hit(texts):
        return any(low in (x or "").lower() for x in texts)

    found = []
    for t in j.trades:
        texts = [t.id, t.pair, t.note, t.conclusions, t.updates, t.preamble,
                 t.exit_text] + [b.text for b in t.idea]
        if not reduced:
            texts += [str(v) for v in t.reasons.values()]
        if hit(texts):
            found.append(("trade", f"/trade/{U(t.id)}",
                          f"{t.opened:%d.%m.%Y} · {t.pair} {t.direction} · {t.style}"
                          + (f" · {t.result}" if t.result else " · open"),
                          _snippet(texts[2:], needle)))
    # Lite looks through the trades and stops there
    for k in ([] if reduced else store.all_plans(ROOT, [])):
        texts = [k.id, k.title, k.pair, k.plan, k.updates, k.review] \
            + [b.text for b in k.analysis]
        if hit(texts):
            found.append(("plan", f"/plan/{U(k.id)}", k.label,
                          _snippet(texts[3:] + texts[1:2], needle)))
    for n in ([] if reduced else store.all_notes(ROOT, [])):
        texts = [n.id, n.title, n.takeaway] + [b.tf + " " + b.text for b in n.blocks]
        if hit(texts):
            # the takeaway is what the note says, so it is the first place looked
            found.append(("note", f"/note/{U(n.id)}",
                          f"{n.day:%d.%m.%Y} · {n.title}"
                          + (" · outdated" if n.outdated else ""),
                          _snippet(texts[2:3] + texts[1:2] + texts[3:], needle)))
    for b in ([] if reduced else store.all_playbooks(ROOT, [])):
        texts = [b.id, b.name, b.intro, b.review] \
            + [r.text + " " + r.detail for r in b.rules] \
            + [x.name + " " + x.text for x in b.setups] \
            + [text for _, text in b.sections]
        if hit(texts):
            found.append(("playbook", f"/playbook/{U(b.id)}",
                          f"{playbook_label(b)} {b.version}".strip(),
                          _snippet(texts[2:], needle)))
    for c in ([] if reduced else store.all_cards(ROOT, [])):
        texts = [getattr(c, name) for name, _, _ in CARD_SECTIONS] \
            + [row.trade for row in c.assessment]
        if hit(texts):
            found.append(("daily card", f"/card/{U(c.id)}",
                          f"{c.day:%d.%m.%Y}" + (f" · grade {c.grade}" if c.grade else ""),
                          _snippet(texts, needle)))
    for c in ([] if reduced else store.all_weeks(ROOT, [])):
        texts = [getattr(c, name) for name, _, _ in WEEK_SECTIONS] \
            + [row.trade for row in c.assessment]
        if hit(texts):
            found.append(("weekly card", f"/week/{U(c.id)}",
                          f"week {c.number}, {week_dates(c)}"
                          + (f" · grade {c.grade}" if c.grade else ""),
                          _snippet(texts, needle)))
    for period in ([] if reduced else reports.existing(ROOT)):
        texts = [reports.previous_conclusions(ROOT, period)]
        if hit(texts):
            found.append(("report", f"/report/{U(period)}",
                          reports.parse_period(period)[2], _snippet(texts, needle)))
    rows = "".join(
        f'<tr><td class="muted">{kind}</td>'
        f'<td><a href="{href}">{esc(label)}</a></td>'
        f'<td class="caption">{snippet}</td></tr>'
        for kind, href, label, snippet in found)
    n = len(found)
    body = (f'<div class="card"><h2>Search</h2>{form}</div>'
            f'<div class="card"><h2>{n} {"record" if n == 1 else "records"} '
            f'with "{esc(needle)}"</h2>'
            + (f'<table><tbody>{rows}</tbody></table>' if found else
               '<p class="muted">Nothing carries that word.</p>')
            + '</div>')
    return page("Search", body, "search")


# --- forms -----------------------------------------------------------------

# \Z and not $, here and on the ids below: $ lets a newline at the end through
_FILE_NAME = re.compile(r"^[a-z0-9_-]+\.(png|jpg|jpeg|gif|webp)\Z")
_TOKEN = re.compile(r"^[0-9a-f]{16}\Z")

FORM_SCRIPT = """
// the token is set by a script further down the page, so read it when sending
const token = () => document.body.dataset.token || '';
// The pair field has no autocomplete only while it is typed in, or the
// browser's own list would lie over the pair list. A form sent with Enter from
// inside the field has no blur, and Back gives nothing back to a field that
// was off when its page was left.
document.addEventListener('submit', e => e.target.querySelectorAll('.picker input[name=pair]')
  .forEach(p => { p.autocomplete = 'on'; }));
// A screenshot is held in the form by its own hidden field: remove the node and
// the field never reaches the server, so the picture leaves the trade. No
// separate "delete" call is needed: the shots folder is rewritten whole from
// whatever the form sent.
function refresh_zone(zone){
  const hint = zone.querySelector('.hint');
  if (!hint) return;
  if (hint.dataset.empty === undefined) hint.dataset.empty = hint.textContent;
  if (zone._undo) {
    const undo = document.createElement('button');
    undo.type = 'button'; undo.className = 'undo'; undo.textContent = 'Undo';
    hint.replaceChildren('Screenshot removed · ', undo);
    return;
  }
  const n = zone.querySelectorAll('.shot').length;
  hint.textContent = n ? n + (n === 1 ? ' screenshot' : ' screenshots') +
                         ' · Ctrl+V, drag or choose to add another' : hint.dataset.empty;
}
// The second hidden field of a picture names it again in the order of the zone:
// the browser sends fields in page order, so dragging a thumbnail moves its
// place in the order along with it, and the server, which reads the kept
// pictures (have_) before the new ones (file_), puts them back in that order.
function make_shot(url, field, value){
  const s = document.createElement('span');
  s.className = 'shot';
  s.innerHTML = '<img alt="screenshot"><button type="button" class="remove" ' +
    'title="remove screenshot">&times;</button><input type="hidden">' +
    '<input type="hidden">';
  s.querySelector('img').src = url;
  const [input, order] = s.querySelectorAll('input');
  input.name = field;
  input.value = value;
  order.name = 'order_' + field.slice(5);
  order.value = field.slice(0, 4) + ':' + value;
  return s;
}
// The cross keeps the picture for a few seconds: the last one taken off a
// zone goes back to the place it stood in with Undo, hidden field and all.
function forget_removed(zone){
  if (zone._undo) clearTimeout(zone._undo.timer);
  zone._undo = null;
}
function remove_shot(zone, shot){
  forget_removed(zone);
  const was = typeof unsaved === 'undefined' ? null : unsaved;
  zone._undo = {shot, next: shot.nextElementSibling, was,
                timer: setTimeout(() => { zone._undo = null; refresh_zone(zone); }, 8000)};
  shot.remove();
  refresh_zone(zone);
  window.form_changed && window.form_changed(zone);
  if (typeof form_edits !== 'undefined') zone._undo.edits = form_edits;
}
function restore_shot(zone){
  const undo = zone._undo;
  if (!undo) return;
  forget_removed(zone);
  zone.insertBefore(undo.shot, undo.next && undo.next.parentNode === zone
                    ? undo.next : zone.querySelector('.pick'));
  refresh_zone(zone);
  // nothing else touched since the cross: the form is as it was before it,
  // and leaving it asks only if it asked before
  if (undo.edits !== undefined && undo.edits === form_edits) unsaved = undo.was;
  else window.form_changed && window.form_changed(zone);
}
// A thumbnail dragged inside its own zone. Kept here, not read off the drag,
// because a dragged picture can look like a file to the browser; a drag in
// from a folder never sets it, so the two paths stay apart.
let moving = null;
function drop_spot(zone, e){
  // the picture the dragged one goes before, none for the end of the zone
  for (const s of zone.querySelectorAll('.shot')) {
    if (s === moving) continue;
    const r = s.getBoundingClientRect();
    if (e.clientY < r.bottom && (e.clientY < r.top || e.clientX < r.left + r.width / 2))
      return s;
  }
  return null;
}
function clear_marks(){
  document.querySelectorAll('.drop-before, .drop-after')
    .forEach(s => s.classList.remove('drop-before', 'drop-after'));
}
function mark_spot(zone, e){
  clear_marks();
  const spot = drop_spot(zone, e);
  if (spot) return spot.classList.add('drop-before');
  const rest = [...zone.querySelectorAll('.shot')].filter(s => s !== moving);
  if (rest.length) rest[rest.length - 1].classList.add('drop-after');
}
function move_shot(zone, e){
  const was = [...zone.children].indexOf(moving);
  const spot = drop_spot(zone, e);
  if (spot) zone.insertBefore(moving, spot);
  else {
    const rest = [...zone.querySelectorAll('.shot')].filter(s => s !== moving);
    if (rest.length) rest[rest.length - 1].after(moving);
  }
  if ([...zone.children].indexOf(moving) === was) return;
  // the place a removed picture stood in has moved on with the rest
  forget_removed(zone);
  refresh_zone(zone);
  window.form_changed && window.form_changed(zone);
}
function init_zones(){
  document.querySelectorAll('.dropzone').forEach(zone => {
    if (zone.dataset.ready) return;
    zone.dataset.ready = '1';
    zone.tabIndex = 0;
    refresh_zone(zone);
    zone.addEventListener('click', e => {
      if (e.target.closest('.undo')) return restore_shot(zone);
      const button = e.target.closest('.remove');
      if (!button) return;
      remove_shot(zone, button.closest('.shot'));
    });
    zone.addEventListener('paste', e => {
      // the items go away once the handler yields, so take the files first
      upload_shots(zone, [...e.clipboardData.items]
        .filter(item => item.type.startsWith('image/')).map(item => item.getAsFile()));
    });
    // a picture dragged in from a folder, or picked with the button
    zone.addEventListener('dragstart', e => {
      const shot = e.target.closest && e.target.closest('.shot');
      if (!shot) return;
      // a zone whose pictures stand in a text has the text for its order, and
      // its thumbnails are not carried about at all
      if (zone.dataset.fixed) return e.preventDefault();
      moving = shot;
      e.dataTransfer.clearData();
      e.dataTransfer.effectAllowed = 'move';
      e.dataTransfer.setData('application/x-plainbook-shot', '1');
      shot.classList.add('dragging');
    });
    zone.addEventListener('dragover', e => {
      if (moving) {
        if (moving.parentNode !== zone) return;
        e.preventDefault(); e.dataTransfer.dropEffect = 'move';
        mark_spot(zone, e);
      } else if ([...e.dataTransfer.types].includes('Files')) {
        e.preventDefault(); zone.classList.add('over');
      }
    });
    zone.addEventListener('dragleave', () => { zone.classList.remove('over'); clear_marks(); });
    zone.addEventListener('dragend', () => {
      if (moving) moving.classList.remove('dragging');
      moving = null; clear_marks();
    });
    zone.addEventListener('drop', e => {
      e.preventDefault(); zone.classList.remove('over');
      if (moving) {
        if (moving.parentNode === zone) move_shot(zone, e);
        moving.classList.remove('dragging');
        moving = null; clear_marks();
        return;
      }
      upload_shots(zone, [...e.dataTransfer.files].filter(f => f.type.startsWith('image/')));
    });
    const pick = document.createElement('input');
    pick.type = 'file'; pick.accept = 'image/png,image/jpeg,image/gif,image/webp';
    pick.multiple = true; pick.hidden = true;
    const button = document.createElement('button');
    button.type = 'button'; button.className = 'btn small pick';
    button.textContent = 'Choose a file';
    button.addEventListener('click', e => { e.stopPropagation(); pick.click(); });
    pick.addEventListener('change', () => { upload_shots(zone, [...pick.files]); pick.value = ''; });
    zone.append(button, pick);
  });
}
async function upload_shots(zone, blobs){
  if (!blobs.length) return;
  // counted up front: between two pictures of one paste the count must not
  // touch zero, or a waiting save would go out without the second
  uploading += blobs.length;
  let failed = false;
  for (const blob of blobs) {
    try {
      if (!failed) {
        const answer = await fetch('/draft/upload?token=' + token() +
                                   '&zone=' + encodeURIComponent(zone.dataset.zone),
                                   {method:'POST', body: blob,
                                    headers:{'Content-Type': blob.type}});
        if (!answer.ok) throw new Error(answer.status);
        const data = await answer.json();
        forget_removed(zone);
        zone.insertBefore(make_shot(data.url, 'file_' + zone.dataset.zone, data.file),
                          zone.querySelector('.pick'));
        refresh_zone(zone);
        window.form_changed && window.form_changed(zone);
      }
    } catch (error) {
      failed = true;
    }
    uploading--;
  }
  if (failed) {
    // a save that was waiting stays with the owner: the picture is not in
    // the form, and going out without it would look like it was
    if (waiting) { const [, button, label] = waiting; if (button) button.textContent = label; }
    waiting = null;
    alert('Screenshot was not saved');
  }
  if (!uploading && waiting) {
    const [form, button, label] = waiting;
    waiting = null;
    if (button) button.textContent = label;
    form.requestSubmit(button && button.form === form ? button : undefined);
  }
}
function add_block(){
  const template = document.getElementById('block-template');
  const n = document.querySelectorAll('.form-block').length + 1;
  const div = document.createElement('div');
  div.className = 'form-block card';
  div.innerHTML = template.innerHTML.replaceAll('__N__', n);
  document.getElementById('blocks').appendChild(div);
  document.querySelector('[name=blocks]').value = n;
  init_zones();
}
// A form saved while a picture is still on its way would save without it: the
// picture has no field in the form until the upload answers. The save waits
// for the last one and goes out by itself.
let uploading = 0, waiting = null;
document.addEventListener('submit', e => {
  if (!uploading) return;
  e.preventDefault();
  // the page script let the form go as saved when the submit began; it is
  // not saved yet, and a failed upload leaves it with the owner
  window.form_changed && window.form_changed(e.target);
  const button = e.submitter || null;
  if (!waiting) waiting = [e.target, button, button ? button.textContent : ''];
  if (button) button.textContent = 'Waiting for the screenshot…';
});
document.addEventListener('DOMContentLoaded', () => { init_zones(); });
"""


def select(name, values, current="", empty=None, labels=None, style="",
           required=False, attrs=""):
    """A menu. `labels` gives a value a name of its own, as a plan id needs.

    A menu with no empty option arrives with its first value picked whether the
    person looked at it or not, so a field that has no sensible default asks
    for `empty` and `required` together."""
    options = f'<option value="">{esc(empty)}</option>' if empty else ""
    options += "".join(
        f'<option value="{esc(v)}"{" selected" if v == current else ""}>'
        f'{esc((labels or {}).get(v, v))}</option>' for v in values)
    where = f' style="{style}"' if style else ""
    must = " required" if required else ""
    return f'<select name="{name}"{where}{must}{attrs}>{options}</select>'


def shot_in_zone(base, path, field):
    """A thumbnail of an already saved screenshot, with a cross.

    `base` is where the pictures of this record are served from, `/shot/<id>`
    for a trade and `/plan-shot/<id>` for a plan. The cross simply removes the
    node from the form, and together with the hidden field that is what keeps
    the screenshot in the record. The second field is the picture's place in
    the order of its zone (see `zone_sources`)."""
    return (f'<span class="shot">'
            f'<img src="{base}/{U(os.path.basename(path))}" alt="screenshot">'
            f'<button type="button" class="remove" title="remove screenshot">'
            f'&times;</button>'
            f'<input type="hidden" name="{field}" value="{esc(path)}">'
            f'<input type="hidden" name="order_{field.split("_", 1)[1]}" '
            f'value="have:{esc(path)}"></span>')


def shots_base(trade_id):
    return f"/shot/{U(trade_id)}"


def plan_shots_base(plan_id):
    return f"/plan-shot/{U(plan_id)}"


def playbook_shots_base(playbook_id):
    return f"/playbook-shot/{U(playbook_id)}"


def note_shots_base(note_id):
    return f"/note-shot/{U(note_id)}"


def dropzone(name, hint, shots=(), fixed=False):
    """`fixed` is a zone whose pictures stand in a text: their order is the
    order of the links there, so the thumbnails are not dragged about."""
    mark = ' data-fixed="1"' if fixed else ""
    return (f'<div class="dropzone" data-zone="{esc(name)}"{mark}>{"".join(shots)}'
            f'<div class="hint">{esc(hint)}</div></div>')


def idea_form_block(n, tf="", text="", existing=(), base=None, label="idea text"):
    return ('<div class="form-block card">'
            + block_inside(n, tf, text, existing, base, label) + "</div>")


def block_inside(n, tf="", text="", existing=(), base=None, label="idea text"):
    """A block of the trade form, and of the plan form, where the same block
    holds the analysis of one timeframe and is labelled so."""
    old = [shot_in_zone(base, s, f"have_idea-{n}") for s in existing]
    return f"""<div class="fields"><div class="field"><label>timeframe</label>
<input type="text" name="idea_tf_{n}" value="{esc(tf)}" placeholder="H4" size="8"></div></div>
<label style="margin-top:8px">{label}</label>
<textarea name="idea_text_{n}">{esc(text)}</textarea>
{dropzone(f"idea-{n}", "click here and press Ctrl+V, drag a picture in or choose a file", old)}"""


def risk_bases(j, t=None):
    """What the hint under the risk field measures by: for each account its
    opening balance and the movements of money after it, the trade being
    edited left out. The script adds up the ones before the entry typed in
    the form, by the rule of `Journal.balance_at`, so the hint names the
    balance the server will convert by even for a trade of last week."""
    own = t.id if t is not None else None
    return {a: {"start": j._start(a), "events": j.history(a, own)}
            for a in j.accounts}


def last_risks(j):
    """The risk of the latest trade of each account, which is what the next
    one most likely carries: a prop account and one's own are run at different
    sizes, and the form should not ask for the figure every time."""
    return {t.account: t.risk for t in j.trades}     # sorted by entry: the last stays


# The risk field follows the account until a figure is typed into it by hand,
# and the risk of the duplicate follows its own account the same way.
RISK_SCRIPT = """
const risks = JSON.parse(document.querySelector('form[data-last-risk]').dataset.lastRisk || '{}');
function follow_account(selectName, inputName){
  const sel = document.querySelector('[name=' + selectName + ']');
  const input = document.querySelector('[name=' + inputName + ']');
  if (!sel || !input) return;
  input.dataset.auto = '1';
  input.addEventListener('input', () => { delete input.dataset.auto; });
  sel.addEventListener('change', () => {
    if (input.dataset.auto && risks[sel.value] !== undefined) input.value = risks[sel.value];
  });
}
follow_account('account', 'risk');
// Back after a refused save puts the account and the figures back once the
// scripts have run, and says nothing of it: what follows the account is drawn
// again, and a risk typed by hand stays typed by hand
window.addEventListener('pageshow', () => {
  const sel = document.querySelector('[name=account]');
  const input = document.querySelector('[name=risk]');
  if (input && input.value !== String(risks[sel.value] ?? input.defaultValue)) delete input.dataset.auto;
  show_limits();
});
function show_limits(){
  const own = document.querySelector('[name=account]').value;
  document.querySelectorAll('.limit-note').forEach(note => {
    note.hidden = note.dataset.account !== own;
  });
}
document.querySelector('[name=account]').addEventListener('change', show_limits);
show_limits();
"""

# the account of the trade itself is not offered a copy: its row goes away
# when it is picked above and comes back when another is
DUP_SCRIPT = """
function hide_own_row(){
  const own = document.querySelector('[name=account]').value;
  document.querySelectorAll('.dup-row').forEach(row => {
    row.hidden = row.dataset.account === own;
  });
}
document.querySelector('[name=account]').addEventListener('change', hide_own_row);
hide_own_row();
window.addEventListener('pageshow', hide_own_row);
"""


def twin_accounts(j, t):
    """The accounts that already hold this position: the same pair, side and
    entry on another account. A duplicate written there would be a third
    copy of a trade that has two."""
    return {x.account for x in j.trades
            if x.id != t.id and x.pair == t.pair and x.direction == t.direction
            and x.opened == t.opened}


def duplicate_block(accounts, risks, names, taken=(), editing=False):
    """The same position taken on several accounts is entered once. Every
    live account gets a row: tick it and the journal writes a copy there, with
    the idea and the screenshots of the trade and a risk of its own, which is
    the only thing that differs in real life too. The row of the account the
    trade itself is on is hidden by the script and ignored by the server.

    On the form of an open trade the block stands as well, for the copy
    forgotten at the entry: `taken` names the accounts that hold the
    position already, and their rows say so instead of offering a box."""
    rows = ""
    for a in accounts:
        if a in taken:
            rows += (f'<tr class="dup-row" data-account="{esc(a)}">'
                     f'<td>{esc(names.get(a) or a)}</td>'
                     f'<td class="muted" colspan="2">already holds this position</td></tr>')
            continue
        rows += (
            f'<tr class="dup-row" data-account="{esc(a)}"><td>'
            f'<label style="display:flex;align-items:center;gap:8px;margin:0;'
            f'text-transform:none;letter-spacing:0;font-size:13px;color:inherit">'
            f'<input type="checkbox" name="dup" value="{esc(a)}"> '
            f'{esc(names.get(a) or a)}</label></td>'
            f'<td class="num"><input type="text" name="dup_risk_{esc(a)}" inputmode="decimal" '
            f'style="width:110px" value="{risk_input(risks.get(a, 1.0))}"></td>'
            f'<td class="caption risk-hint"></td></tr>')
    verb = "Save writes" if editing else "the journal writes"
    return f"""
<details class="fold" style="margin-top:14px">
<summary>Duplicate on other accounts
<span class="caption">same idea and screenshots, a risk of its own on each</span></summary>
<table style="width:auto"><thead><tr><th>account</th><th class="num">risk, % or money as 150$</th><th></th></tr></thead>
<tbody>{rows}</tbody></table>
<p class="caption" style="margin:8px 0 0">Tick an account and {verb}
a copy of this trade there, with the risk set on its row. The risk starts at
that of your last trade on the account.</p>
</details>"""


def playbook_of_trade(t):
    """The playbook a trade was ticked against: the version it names when
    that version is kept, else the current one. None when it is gone."""
    if not t.playbook or not store.safe_dir_name(t.playbook):
        return None
    try:
        p = store.load_playbook(ROOT, t.playbook)
    except (OSError, ValueError):
        return None
    if t.playbook_version and t.playbook_version != p.version:
        for label in store.playbook_versions(ROOT, t.playbook):
            try:
                kept = store.load_playbook_version(ROOT, t.playbook, label)
            except (OSError, ValueError):
                continue
            if kept.version == t.playbook_version:
                return kept
    return p


def check_row(pid, r, met, field="met", reason=""):
    """One rule of the checklist: the box, the few words, the whole rule
    behind the question mark, and a line for why the rule was not met, shown
    when the box is empty. `field` is `met` at the entry, `held` at the
    close."""
    why = (f'<button type="button" class="why" title="the whole rule" '
           f'onclick="show_why(this)">?</button>'
           f'<div class="detail" hidden>{esc(r.detail)}</div>' if r.detail else "")
    return (f'<div class="check"><input type="checkbox" id="{field}-{esc(pid)}-{r.number}" '
            f'name="{field}_{esc(pid)}" value="{r.number}"{" checked" if met else ""}>'
            f'<label for="{field}-{esc(pid)}-{r.number}"><span class="n">{r.number}</span>'
            f'{esc(r.text)}</label>{why}'
            f'<input type="text" class="why-in" name="why_{esc(pid)}_{r.number}" '
            f'value="{esc(reason)}" placeholder="why not: the fact, not the verdict"'
            f'{" hidden" if met else ""}></div>')


def exit_checklist(t):
    """The management rules of the trade's playbook, ticked at the close, or
    nothing when there is no playbook or it has no such rules. The boxes of a
    closed trade stand as they were ticked."""
    p = playbook_of_trade(t) if t.playbook else None
    if p is None or not p.management:
        return ""
    met = (set() if t.exit_deviations is None else
           {r.number for r in p.management} - set(t.exit_deviations))
    rows = "".join(check_row(p.id, r, r.number in met, "held", t.reasons.get(r.number, ""))
                   for r in p.management)
    note = ("" if t.is_open or t.exit_deviations is not None else
            '<p class="caption">The management rules were not ticked when this '
            'trade was closed. Tick them now and the trade records them; leave '
            'them alone and it stays as it is.</p>')
    return (f'<div class="card" id="exit-checklist"><h2>Management</h2>'
            f'<input type="hidden" name="ticked_exit" value="0" id="ticked-exit">'
            f'<div class="checklist" data-playbook="{esc(p.id)}">'
            f'<h3>{esc(playbook_label(p))} {esc(p.version)}</h3>{note}'
            f'<p class="about caption">How the position was held, whatever the setup.</p>'
            f'{rows}<p class="caption tally"></p></div></div>')


# The close form and the form of a closed trade tick the management rules;
# the count under the list and the touch mark are the same as at the entry.
EXIT_SCRIPT = """
(function(){
  const card = document.getElementById('exit-checklist');
  if (!card) return;
  const block = card.querySelector('.checklist');
  function count(){
    const boxes = [...block.querySelectorAll('input[type=checkbox]')];
    const met = boxes.filter(b => b.checked).length;
    block.querySelector('.tally').textContent = met === boxes.length ? 'every rule held'
      : met + ' of ' + boxes.length + ' rules held, ' + (boxes.length - met) + ' not';
  }
  card.addEventListener('change', e => {
    document.getElementById('ticked-exit').value = '1';
    if (e.target.type === 'checkbox') {
      const why = e.target.closest('.check').querySelector('.why-in');
      why.hidden = e.target.checked;
      if (!why.hidden) why.focus();
    }
    count();
  });
  count();
})();
"""


def checklist_block(p, t=None):
    """The checklist of one playbook in the trade form, drawn hidden and shown
    by the script when the playbook is picked. For a trade being edited the
    boxes stand as they were ticked."""
    own = t is not None and t.playbook == p.id
    met = (set() if not own or t.deviations is None else
           {r.number for r in p.rules} - set(t.deviations))
    named = any(x.name for x in p.setups)
    chosen = t.setup if own else ""
    # a trade tied to the playbook later has no setup, and none is picked for
    # it: the first one drawn checked went into the trade on any save
    unknown = (own and t.deviations is None
               and t.setup not in [x.name for x in p.setups])
    if named and not unknown and chosen not in [x.name for x in p.setups]:
        chosen = p.setups[0].name
    setups = ""
    if named:
        radios = "".join(
            f'<label class="radio"><input type="radio" name="setup_{esc(p.id)}" '
            f'value="{esc(x.name)}"{" checked" if x.name == chosen else ""}> '
            f'{esc(x.name)}</label>' for x in p.setups)
        setups = f'<div class="setups">{radios}</div>'
    reasons = t.reasons if own else {}
    groups = ""
    for x in p.setups:
        rows = "".join(check_row(p.id, r, r.number in met, reason=reasons.get(r.number, ""))
                       for r in x.rules)
        shown = not named or x.name == chosen
        groups += (f'<div class="setup-rules" data-setup="{esc(x.name)}"'
                   f'{"" if shown else " hidden"}>{rows}</div>')
    if p.filters:
        rows = "".join(check_row(p.id, r, r.number in met, reason=reasons.get(r.number, ""))
                       for r in p.filters)
        groups += f'<div class="filter-rules"><h3>Filters</h3>{rows}</div>'
    note = ""
    if own and t.deviations is None:
        note = ('<p class="caption">The rules were not ticked for this trade. '
                + ('Pick the setup and tick them now' if named else 'Tick them now')
                + ' and the trade records them; leave them alone '
                'and it stays as it is.</p>')
    style = esc(p.styles[0]) if p.styles else ""
    frame = "" if t is not None else frame_html(p)
    return (f'<div class="checklist" data-playbook="{esc(p.id)}" data-style="{style}"'
            f'{"" if own else " hidden"}>'
            f'<h3>{esc(playbook_label(p))} {esc(p.version)}</h3>{frame}{note}{setups}{groups}'
            f'<p class="caption tally"></p></div>')


def frame_html(p):
    """The limits of the playbook against the journal now, in one line above
    the checklist: what the week and the month already hold, what is open,
    and the risk typed in the form against the cap. Red where the trade
    being opened would go past a limit; nothing is refused."""
    rows = stats.frame(journal(), p, now=journal().now())
    limits = dict(p.limits)
    cells = ""
    for what, value, limit, reached in rows:
        shown = f"{value:+.2f}" if what == "R this week" else f"{value:.0f}"
        cap = f"{limit:+g}" if what == "R this week" else f"{limit:.0f}"
        cells += (f'<span class="{"over" if reached else ""}">{esc(what)} '
                  f'<b>{shown}</b> of {cap}</span>')
    risk = stats._figure(limits, "risk")
    if risk is not None:
        cells += (f'<span data-risk="{risk:g}">risk <b class="risk-now">-</b> '
                  f'of {risk:g}%</span>')
    least = stats._figure(limits, "min rr")
    if least is not None:
        cells += (f'<span data-min-rr="{least:g}">RR <b class="rr-now">-</b> '
                  f'of at least {least:g}</span>')
    if not cells:
        return ""
    return f'<div class="frame">{cells}</div>'


def block_notice(p, count):
    """A line on the page when a block has run its course and waits for its
    review; the tab is amber for the same reason."""
    if not stats.review_due(p, count):
        return ""
    number = count // p.block
    return (f'<p class="pb-meta over">block {number} is complete: <b>write its '
            f'review</b> below, then revise the rules under a new number if '
            f'they change.</p>')


def trade_form(t=None, token="", keep=""):
    """One form for opening and for editing: the fields are the same. `keep`
    is the selection of the front page the trade was opened from."""
    j = journal()
    editing = t is not None
    accounts = [a for a in sorted(j.accounts) if not j.accounts[a].archived or
                (editing and t.account == a)]
    # an account that has gone (deleted while the trade sat in the trash, or a
    # file that stopped reading) stays the trade's: the menu keeps its id, or
    # a save would move the trade to the first account in the list
    gone = editing and t.account not in j.accounts
    if gone:
        accounts.append(t.account)
    risks = last_risks(j)
    risk = t.risk if editing else risks.get(accounts[0] if accounts else "", 1.0)
    now = journal().now().strftime("%Y-%m-%dT%H:%M")
    entry = (t.opened.strftime("%Y-%m-%dT%H:%M") if editing else now)
    chosen = t.execution if editing else []
    checkboxes = "".join(
        f'<label class="caption opt">'
        f'<input type="checkbox" name="execution" value="{esc(v)}"'
        f'{" checked" if v in chosen else ""}> {esc(v)}</label>'
        for v in offered("execution", *chosen))
    pair_options = pair_picker_options(j)

    # The plan menu offers the plans that cover the day the trade is opened
    # on, not today: a trade written in for last Tuesday sees Tuesday's plans,
    # and the script of the form redraws the menu when the date changes. Every
    # plan that could be offered rides in the page with its first and last
    # day. A voided plan covers nothing, so it is never in the data; the plan
    # a trade being edited already holds is kept in the menu whatever its
    # days, or a save would silently untie the trade (invariant 14).
    # Lite draws neither the plan nor the playbook nor the checklist, and
    # loads none of them: what the trade holds of them is left as it stands
    full = not lite()
    plans = store.all_plans(ROOT, []) if full else []
    own_plan = t.plan if editing else ""
    if full and own_plan and own_plan not in {k.id for k in plans}:
        plans = plans + [Plan(id=own_plan, day=t.opened)]
    plans = [k for k in plans if not k.voided or k.id == own_plan]
    trade_day = t.opened if editing else j.now()
    plan_ids = [k.id for k in plans
                if k.covers(trade_day) or k.id == own_plan]
    plan_names = {k.id: k.label for k in plans}
    plan_data = [{"id": k.id, "label": k.label, "from": f"{k.day:%Y-%m-%d}",
                  "to": f"{k.last_day:%Y-%m-%d}", "voided": bool(k.voided)}
                 for k in plans]

    # the playbooks offered are the ones in use; the one a trade being edited
    # was ticked against is drawn as it was then, retired or revised since
    books = ([b for b in store.all_playbooks(ROOT, []) if b.offered]
             if full else [])
    if full and editing and t.playbook:
        own = playbook_of_trade(t)
        if own is not None:
            books = [own] + [b for b in books if b.id != own.id]
    book_ids = [b.id for b in books]
    book_names = {b.id: f"{playbook_label(b)} {b.version}".strip() for b in books}
    # a playbook deleted since is still the trade's: the menu keeps its id,
    # or the form would post an empty choice and wipe the checklist
    if full and editing and t.playbook and t.playbook not in book_ids:
        book_ids.append(t.playbook)
        book_names[t.playbook] = f"{t.playbook} {t.playbook_version}".strip()
    # picking a playbook sets its first style, so the menu has to hold it
    book_styles = ([] if store.words_written(ROOT, "styles") else
                   [b.styles[0] for b in books if b.styles])
    checklists = "".join(checklist_block(b, t if editing else None) for b in books)

    if editing and t.idea:
        blocks = ""
        for i, b in enumerate(t.idea, 1):
            blocks += idea_form_block(i, b.tf, b.text, b.images, shots_base(t.id))
        count = len(t.idea)
    else:
        blocks = idea_form_block(1)
        count = 1

    plan_fields = checklist_card = ""
    if full:
        plan_fields = f"""<div class="field"><label>plan</label>
{select("plan", plan_ids, own_plan, empty="-" if plan_ids else NO_PLAN_THAT_DAY,
        labels=plan_names, style="max-width:min(460px,100%)",
        attrs=f' data-plans="{esc(json.dumps(plan_data))}" '
              f'data-own="{esc(own_plan)}"')}</div>
<div class="field"><label>playbook</label>
{select("playbook", book_ids, t.playbook if editing else "", empty="-",
        labels=book_names)}</div>
"""
        checklist_card = f"""<div class="card" id="checklist-card"{"" if editing and t.playbook else " hidden"}>
<h2>Checklist</h2>
<input type="hidden" name="ticked" value="0" id="ticked">
{checklists}
</div>
"""
    # the note of an imported trade (tools/import_csv.py) is the one header
    # field with no input of its own; it is drawn only where there is one to
    # correct or clear, so an ordinary trade's form stays as it was
    note_field = ""
    if editing and t.note:
        note_field = f"""<div class="field"><label>note</label>
<input type="text" name="note" value="{esc(t.note)}" style="max-width:min(460px,100%)"></div>
"""
    action = f"/edit/{U(t.id)}{keep}" if editing else "/new"
    title = "Edit trade" if editing else "New trade"
    # The same position taken on two accounts is entered once. The copy repeats
    # the idea and the screenshots and differs only in the account and the risk,
    # which is the only thing that differs in real life too.
    # An open trade can still be copied from its form, for the account
    # forgotten at the entry; a closed one cannot, its result and PnL are
    # its own and a copy would have neither.
    duplicate = ""
    if not editing or t.is_open:
        duplicate = duplicate_block(
            [a for a in accounts if a in j.accounts], risks,
            {a: j.accounts[a].name for a in accounts if a in j.accounts},
            taken=twin_accounts(j, t) if editing else (), editing=editing)
    # For a closed trade the exit and the conclusions are edited here too,
    # or editing the idea would wipe their screenshots: the shots folder is
    # rewritten from whatever the form sent.
    closing = ""
    if editing and not t.is_open:
        closing = f"""<input type="hidden" name="closed" value="1">
<div class="card"><h2>Outcome</h2>
{outcome_fields(t)}</div>
{exit_checklist(t) if full else ""}
<div class="card"><h2>Exit moment</h2>
{dropzone("exit", "click here and press Ctrl+V, drag a picture in or choose a file",
          [shot_in_zone(shots_base(t.id), s, "have_exit") for s in t.exit_images])}</div>
<div class="card"><h2>Conclusions</h2>
<textarea name="conclusions">{esc(conclusions_text(t.conclusions))}</textarea>
{dropzone("concl", "screenshots for conclusions, Ctrl+V here",
          [shot_in_zone(shots_base(t.id), s, "have_concl")
           for s in conclusion_images(t.conclusions)])}</div>"""
    # the updates are edited as they were written, pictures in their places:
    # the zone sends back what the text still shows (invariant 2). A new
    # update is added from the trade page, not here.
    updates = ""
    if editing and t.updates.strip():
        updates = f"""<div class="card"><h2>Updates</h2>
<textarea name="updates">{esc(t.updates)}</textarea>
{dropzone("update", "the screenshots of the updates",
          [shot_in_zone(shots_base(t.id), src, "have_update")
           for src in conclusion_images(t.updates)], fixed=True)}</div>"""
    return f"""<form method="post" action="{action}" data-last-risk="{esc(json.dumps({a: risk_input(x) for a, x in risks.items()}))}"
 data-balances="{esc(json.dumps(risk_bases(j, t)))}"
 data-signs="{esc(json.dumps({a: H.SIGNS.get(j.currency(a).upper(), j.currency(a)) for a in accounts}))}">
<input type="hidden" name="token" value="{esc(token)}">
{held_field(store.trade_dir(ROOT, t.id)) if editing else ""}
<input type="hidden" name="blocks" value="{count}">
<div class="card"><h2>{title}</h2>
<div class="fields">
<div class="field"><label>account</label>
{select("account", accounts, t.account if editing else "")}</div>
<div class="field"><label>pair</label>
<div class="picker">
<input type="text" name="pair" value="{esc(t.pair if editing else "")}"
 placeholder="EURUSD" required
 onfocus="this.autocomplete='off'" onblur="this.autocomplete='on'">
<div class="options" hidden>{pair_options}</div></div></div>
<div class="field"><label>direction</label>
{select("direction", DIRECTIONS, t.direction if editing else "")}</div>
<div class="field"><label>style</label>
{select("style", offered("styles", t.style if editing else "", *book_styles),
        t.style if editing else "")}</div>
<div class="field"><label>entry TF</label>
{select("entry_tf", offered("timeframes", t.entry_tf if editing else ""),
        t.entry_tf if editing else "", empty="-")}</div>
<div class="field"><label>risk, % or money as 150$</label>
<input type="text" name="risk" inputmode="decimal" style="width:110px"
 value="{risk_input(risk)}" placeholder="1 or 100$" required>
<div class="caption risk-hint"></div></div>
<div class="field"><label>entry</label>
<input type="datetime-local" name="entry" value="{entry}"
 onclick="this.showPicker && this.showPicker()">
{hour_unknown("entry", editing and not t.opened_time)}</div>
{plan_fields}{note_field}</div>
{"" if editing else limit_notes(j, accounts)}
<p class="caption" style="margin:8px 0 0">execution: {checkboxes}</p>
{price_fields(t, ("entry_price", "stop_price", "target_price"))}
{duplicate}
</div>
{checklist_card}<div id="blocks">{blocks}</div>
<template id="block-template">{block_inside("__N__")}</template>
<p><button type="button" class="btn" onclick="add_block()">+ idea block</button></p>
{updates}{closing}
<div class="actions"><button class="btn primary">{"Save" if editing else "Open trade"}</button>
<a class="btn" href="{f"/trade/{U(t.id)}{keep}" if editing else "/"}">Cancel</a></div>
</form>
<script>{FORM_SCRIPT}</script>
<script>document.body.dataset.token = {js(token)};
init_zones();</script>{"" if editing else f"<script>{RISK_SCRIPT}</script>"}{f"<script>{DUP_SCRIPT}</script>" if duplicate else ""}
<script>{RISK_HINT_SCRIPT}</script>
<script>{PRICE_SCRIPT}</script>
{f"<script>{PLAN_MENU_SCRIPT}</script><script>{CHECKLIST_SCRIPT}</script><script>{EXIT_SCRIPT}</script>" if full else ""}"""


NO_PLAN_THAT_DAY = "no plan covers this day"

# The plan menu follows the date of the entry: the page carries every plan
# that could be offered with its first and last day (`data-plans`), and a
# change of the date keeps the ones that cover it. The plan the trade being
# edited already holds stays whatever the date says (`data-own`), and a pick
# the new date no longer covers is dropped, so the form cannot post a plan the
# menu does not show. The days are ISO strings, which compare as dates do.
PLAN_MENU_SCRIPT = """
function offer_plans(){
  const menu = document.querySelector('select[name=plan]');
  const entry = document.querySelector('[name=entry]');
  if (!menu || !entry || !entry.value) return;
  const day = entry.value.slice(0, 10), own = menu.dataset.own || '';
  const plans = JSON.parse(menu.dataset.plans || '[]')
    .filter(k => k.id === own || (k.from <= day && day <= k.to));
  const picked = menu.value;
  menu.textContent = '';
  const add = (value, text) => {
    const o = document.createElement('option');
    o.value = value; o.textContent = text; menu.appendChild(o);
  };
  add('', plans.length ? '-' : %s);
  plans.forEach(k => add(k.id, k.label));
  menu.value = plans.some(k => k.id === picked) ? picked : '';
}
document.querySelector('[name=entry]').addEventListener('input', offer_plans);
document.querySelector('[name=entry]').addEventListener('change', offer_plans);
""" % json.dumps(NO_PLAN_THAT_DAY)

# The risk field takes a percent or a sum of money, and the line under it says
# what the other one is, against the balance the server will convert by. The
# parsing here mirrors `parse_risk`, and the checklist reads the percent
# through `risk_percent` so that a cap is compared to the right figure.
RISK_HINT_SCRIPT = """
const histories = JSON.parse(document.querySelector('form[data-balances]').dataset.balances || '{}');
// mirrors balances._before: anything with an hour counts from its moment when
// the entry has one; else money moved by hand from its day, a close from the
// next day
function balance_of(account){
  const h = histories[account];
  if (!h) return NaN;
  const entry = (document.querySelector('[name=entry]') || {}).value || '';
  // the server goes by the box when the form has one, so 00:00 with the box
  // left alone is an hour that is known
  const unknown = document.querySelector('[name=entry_unknown]');
  const day = entry.slice(0, 10), timed = entry !== '' &&
    (unknown ? !unknown.checked : !entry.endsWith('T00:00'));
  let b = h.start;
  for (const [moment, adjustment, hour, amount] of h.events) {
    const on = moment.slice(0, 10);
    const counts = !entry ? true
      : hour && timed ? moment <= entry
      : adjustment ? on <= day
      : on < day;
    if (counts) b += amount;
  }
  return b;
}
const balances = new Proxy({}, {get: (_, account) => balance_of(account)});
const signs = JSON.parse(document.querySelector('form[data-signs]').dataset.signs || '{}');
function risk_parts(text){
  const m = text.trim().replace(',', '.').replace(/\\s+/g, '')
    .match(/^([^\\d.]*)(\\d+(?:\\.\\d+)?|\\.\\d+)([^\\d.]*)$/);
  if (!m) return null;
  const unit = m[1] + m[3];
  if (/[-\u2212]/.test(unit)) return null;
  return {number: parseFloat(m[2]), money: unit !== '' && unit !== '%', bare: unit === ''};
}
function risk_percent(input, account){
  const p = risk_parts(input.value);
  if (!p) return NaN;
  if (!p.money) return p.number;
  return balances[account] > 0 ? money_percent(p.number, balances[account]) : NaN;
}
// mirrors money_to_percent: the fewest decimals, two at least, that bring the
// money back to the cent, the half rounded up on the decimal digits
function half_up(x, places){
  const f = 10 ** places;
  return Math.round(Number((x * f).toPrecision(15))) / f;
}
function money_percent(money, balance){
  const cents = half_up(money, 2), exact = money / balance * 100;
  let p = exact;
  for (let places = 2; places <= 10; places++) {
    p = half_up(exact, places);
    if (half_up(balance * p / 100, 2) === cents) break;
  }
  return p;
}
function round_percent(x){ return half_up(x, 10); }
function money_text(x, account){
  const digits = String(Math.round(x)).replace(/\\B(?=(\\d{3})+(?!\\d))/g, ' ');
  return (digits + ' ' + (signs[account] || '')).trim();
}
function percent_text(x){ return round_percent(x) + '%'; }
function show_risk(input, account){
  const out = input.closest('.field, tr').querySelector('.risk-hint');
  const p = risk_parts(input.value), b = balances[account];
  if (!p) { out.textContent = ''; return; }
  const typed = input.value.replace(/\\s+/g, '');
  if (/^\\D*[1-9]\\d{0,2},\\d{3}\\D*$/.test(typed) && (p.money || /,000\\D*$/.test(typed))) {
    out.textContent = 'type it with no separator of thousands'; return;
  }
  if (p.bare && p.number > 100) { out.textContent = 'above 100%: add $ for money'; return; }
  if (!(b > 0)) { out.textContent = 'the account has no balance to measure against'; return; }
  out.textContent = p.money
    ? '= ' + percent_text(risk_percent(input, account)) + ' of ' + money_text(b, account)
    : '= ' + money_text(b * p.number / 100, account) + ' of ' + money_text(b, account);
}
function show_risks(){
  const account = document.querySelector('[name=account]').value;
  show_risk(document.querySelector('[name=risk]'), account);
  document.querySelectorAll('[name^=dup_risk_]').forEach(input =>
    show_risk(input, input.closest('tr').dataset.account));
}
document.querySelector('[name=risk]').addEventListener('input', show_risks);
document.querySelector('[name=account]').addEventListener('change', show_risks);
document.querySelector('[name=entry]').addEventListener('input', show_risks);
const unknown_box = document.querySelector('[name=entry_unknown]');
if (unknown_box) unknown_box.addEventListener('change', show_risks);
document.querySelectorAll('[name^=dup_risk_]').forEach(input =>
  input.addEventListener('input', show_risks));
window.addEventListener('pageshow', show_risks);
show_risks();
"""

# The checklist follows the playbook picked in the form: one block per
# playbook is on the page, the chosen one is shown, and within it the rules
# of the chosen setup. The count under it says how many of the rules in
# sight are ticked, and any touch of the block marks the trade as ticked.
CHECKLIST_SCRIPT = """
function tally(block){
  const boxes = [...block.querySelectorAll('input[type=checkbox]')]
    .filter(b => !b.closest('[hidden]'));
  const met = boxes.filter(b => b.checked).length;
  const out = block.querySelector('.tally');
  if (block.querySelector('.setups') && !block.querySelector('.setups input:checked')) {
    out.textContent = 'no setup picked'; return;
  }
  if (!boxes.length) { out.textContent = ''; return; }
  out.textContent = met === boxes.length ? 'every rule met'
    : met + ' of ' + boxes.length + ' rules met, ' + (boxes.length - met) + ' not';
}
function show_playbook(){
  const sel = document.querySelector('[name=playbook]');
  const card = document.getElementById('checklist-card');
  card.hidden = !sel.value;
  document.querySelectorAll('#checklist-card .checklist').forEach(block => {
    block.hidden = block.dataset.playbook !== sel.value;
    if (!block.hidden) tally(block);
  });
  // the risk cell of the block just shown is filled at once, not on the next keystroke
  follow_risk();
}
function pick_playbook(){
  show_playbook();
  const block = document.querySelector('#checklist-card .checklist:not([hidden])');
  const style = document.querySelector('[name=style]');
  if (block && block.dataset.style && style &&
      [...style.options].some(o => o.value === block.dataset.style))
    style.value = block.dataset.style;
}
function show_why(button){
  const detail = button.nextElementSibling;
  detail.hidden = !detail.hidden;
}
function follow_risk(){
  const risk = risk_percent(document.querySelector('[name=risk]'),
                            document.querySelector('[name=account]').value);
  document.querySelectorAll('#checklist-card .checklist:not([hidden]) [data-risk]').forEach(cell => {
    const cap = parseFloat(cell.dataset.risk);
    cell.querySelector('.risk-now').textContent = isNaN(risk) ? '-' : percent_text(risk);
    cell.classList.toggle('over', !isNaN(risk) && risk > cap);
  });
}
document.querySelector('[name=risk]').addEventListener('input', follow_risk);
document.querySelector('[name=account]').addEventListener('change', follow_risk);
document.querySelector('[name=playbook]').addEventListener('change', pick_playbook);
document.getElementById('checklist-card').addEventListener('change', e => {
  document.getElementById('ticked').value = '1';
  if (e.target.type === 'checkbox') {
    const why = e.target.closest('.check').querySelector('.why-in');
    why.hidden = e.target.checked;
    if (!why.hidden) why.focus();
  }
  const block = e.target.closest('.checklist');
  if (e.target.type === 'radio')
    block.querySelectorAll('.setup-rules').forEach(g => {
      g.hidden = g.dataset.setup !== e.target.value;
    });
  tally(block);
});
show_playbook();
// Back after a refused save brings the radio back after the rules were drawn
window.addEventListener('pageshow', () => {
  document.querySelectorAll('#checklist-card .checklist').forEach(block => {
    const picked = block.querySelector('.setups input:checked');
    if (picked) block.querySelectorAll('.setup-rules').forEach(g => {
      g.hidden = g.dataset.setup !== picked.value;
    });
  });
  show_playbook();
});
"""


def hour_unknown(field, checked):
    """The box that says the hour of an entry or an exit is not known. Without
    it a time of 00:00 had to mean both midnight and "no hour"; with it, 00:00
    is midnight unless the box is ticked. The hidden field tells the server
    the form asked, so a form without the box keeps the old reading."""
    return (f'<input type="hidden" name="{field}_asked" value="1">'
            f'<label class="caption hour-unknown"><input type="checkbox" '
            f'name="{field}_unknown" value="1"{" checked" if checked else ""}> '
            f'hour not known</label>')


def hour_known(data, field, moment, known_before):
    """Whether the hour of an entry or an exit is known: what the box says
    when the form had one, and otherwise the reading the journal always had,
    that 00:00 is a date alone unless the hour was known already."""
    if one(data, f"{field}_asked"):
        return not one(data, f"{field}_unknown")
    # the entry kept an hour it once had; an exit was read afresh every time
    return bool(moment.hour or moment.minute) or (field == "entry" and known_before)


PRICE_FIELDS = {"entry_price": ("entry price", "planned"),
                "stop_price": ("stop price", "planned"),
                "target_price": ("target price", "planned"),
                "exit_price": ("exit price", "taken"),
                "best_price": ("best price", "while it ran"),
                "worst_price": ("worst price", "while it ran")}


def price_fields(t, names):
    """The prices of a trade, all optional, folded away until wanted: open
    already when the trade has any, so a price in the file is never hidden.
    Every form that edits a trade sends all of the ones it draws, and a
    field the owner empties is a price taken out."""
    shown = "".join(
        f'<div class="field"><label>'
        f'{"stop, as planned" if n == "stop_price" else PRICE_FIELDS[n][0]}</label>'
        f'<input type="text" name="{n}" inputmode="decimal" style="width:120px" '
        f'value="{"" if t is None else as_stored(getattr(t, n))}">'
        f'</div>' for n in names)
    has = t is not None and any(getattr(t, n) is not None for n in names)
    what = ("the entry, the stop and the target" if "entry_price" in names
            else "the exit, and the best and the worst price while it ran")
    # this is the plan, so a stop trailed during the trade does not go here;
    # a trade not yet opened and a closed one have neither the button nor the
    # update to point at
    moved = ('<p class="caption">Moved the stop? Press Breakeven or write an '
             'Update.</p>'
             if "stop_price" in names and t is not None and t.is_open else "")
    return (f'<details class="fold prices"{" open" if has else ""}><summary>Prices '
            f'<span class="caption">{what}, optional</span></summary>'
            f'<div class="fields">{shown}<div class="field"><label>in R</label>'
            f'<div class="rr-hint caption">-</div></div></div>'
            f'<p class="caption">The stop sets 1 R by price, so the target reads as the '
            f'RR planned, the best price as how far the trade went for you and the '
            f'worst as how far against it, whatever the pair.</p>{moved}</details>')


def read_prices(t, data, names):
    for n in names:
        if n in data:
            text = one(data, n)
            setattr(t, n, figure(text, PRICE_FIELDS[n][0]) if text else None)


# The line under the prices says what they are in R while they are typed:
# the RR of the target on the trade form, the exit, the best and the worst on
# the closing form, where the entry and the stop ride in hidden fields.
PRICE_SCRIPT = """
function price_of(name){
  // the closing form has no entry or stop to type: it carries them shown
  const el = document.querySelector('[name=' + name + ']') ||
             document.querySelector('[name=' + name + '_shown]');
  if (!el || !el.value.trim()) return null;
  const x = parseFloat(el.value.trim().replace(/\\s/g, '').replace(',', '.'));
  return isFinite(x) && x > 0 ? x : null;
}
function show_prices(){
  // the form of a closed trade holds both folds, each with its line
  const lines = [...document.querySelectorAll('.rr-hint')];
  if (!lines.length) return;
  const out = {set textContent(v){ lines.forEach(l => { l.textContent = v; }); }};
  const dir = (document.querySelector('[name=direction]') ||
               document.querySelector('[name=direction_shown]') || {}).value || 'long';
  const side = dir === 'short' ? -1 : 1;
  const entry = price_of('entry_price'), stop = price_of('stop_price');
  if (entry === null || stop === null || (entry - stop) * side <= 0) {
    out.textContent = entry !== null && stop !== null ? 'the stop is on the wrong side' : '-';
    return;
  }
  const r = p => p === null ? null : (p - entry) * side / ((entry - stop) * side);
  const bits = [];
  const target = r(price_of('target_price')), exit = r(price_of('exit_price'));
  const best = r(price_of('best_price')), worst = r(price_of('worst_price'));
  if (target !== null) bits.push('RR ' + target.toFixed(2));
  if (exit !== null) bits.push('exit ' + (exit >= 0 ? '+' : '') + exit.toFixed(2) + ' R');
  if (best !== null) bits.push('best ' + (best >= 0 ? '+' : '') + best.toFixed(2) + ' R');
  if (worst !== null) bits.push('worst ' + Math.min(0, worst).toFixed(2) + ' R');
  out.textContent = bits.join(' · ') || '-';
  const cap = document.querySelector('.checklist:not([hidden]) [data-min-rr]');
  if (cap) {
    cap.querySelector('.rr-now').textContent = target === null ? '-' : target.toFixed(2);
    cap.classList.toggle('over', target !== null && target < parseFloat(cap.dataset.minRr));
  }
}
document.addEventListener('input', e => { if (e.target.name && /_price$|^direction$/.test(e.target.name)) show_prices(); });
document.addEventListener('change', e => { if (e.target.name === 'direction' || e.target.name === 'playbook') show_prices(); });
show_prices();
// Back after a refused save fills the fields after the page is drawn folded,
// and a wrong price must not sit out of sight
window.addEventListener('pageshow', () => {
  document.querySelectorAll('details.prices').forEach(d => {
    if ([...d.querySelectorAll('input')].some(i => i.value.trim())) d.open = true;
  });
  show_prices();
});
"""


def outcome_fields(t):
    """What a trade ended with: asked when it is closed and editable afterwards,
    because a result picked by accident stays wrong otherwise.

    The exit carries the hour, and the balance of a trade opened later the same
    day counts the money this close returned. An exit left at midnight is an
    exit whose hour is not known, the same convention the entry follows."""
    exit_at = (t.closed or journal().now()).strftime("%Y-%m-%dT%H:%M")
    return f"""<div class="fields">
<div class="field"><label>result</label>
{select("result", RESULTS, t.result or "", empty="pick one", required=True)}</div>
<div class="field"><label>PnL, {H.sign(journal().currency(t.account))}</label>
<input type="text" name="pnl" inputmode="decimal" style="width:130px"
 value="{as_stored(t.pnl)}" required></div>
<div class="field"><label>exit</label>
<input type="datetime-local" name="exit" value="{exit_at}"
 onclick="this.showPicker && this.showPicker()">
{hour_unknown("exit", t.closed is not None and not t.closed_time)}</div>
</div>
<input type="hidden" name="direction_shown" value="{esc(t.direction)}">
<input type="hidden" name="entry_price_shown" value="{"" if t.entry_price is None else f"{t.entry_price:.10g}"}">
<input type="hidden" name="stop_price_shown" value="{"" if t.stop_price is None else f"{t.stop_price:.10g}"}">
{price_fields(t, ("exit_price", "best_price", "worst_price"))}"""


def close_form(t, token, keep="", back=""):
    exit_shots = [shot_in_zone(shots_base(t.id), s, "have_exit")
                  for s in t.exit_images]
    concl_shots = [shot_in_zone(shots_base(t.id), s, "have_concl")
                   for s in conclusion_images(t.conclusions)]
    return f"""<form method="post" action="/close/{U(t.id)}{keep}">
<input type="hidden" name="token" value="{esc(token)}">
{'<input type="hidden" name="back" value="/">' if back == "/" else ""}
<div class="card"><h2>Close trade {esc(t.id)}</h2>
{outcome_fields(t)}
<p class="caption">Risk was {risk_text(t.risk)} = {amount(journal(), journal().computed[t.id].risk_money, t.account)}.
R is calculated automatically.</p></div>
{"" if lite() else exit_checklist(t)}
<div class="card"><h2>Exit moment</h2>
{dropzone("exit", "click here and press Ctrl+V, drag a picture in or choose a file", exit_shots)}</div>
<div class="card"><h2>Conclusions</h2>
<textarea name="conclusions">{esc(conclusions_text(t.conclusions))}</textarea>
{dropzone("concl", "screenshots for conclusions, Ctrl+V here", concl_shots)}</div>
<div class="actions"><button class="btn primary">Close trade</button>
<a class="btn" href="{"/" if back == "/" else f"/trade/{U(t.id)}{keep}"}">Cancel</a></div>
</form>
<script>{FORM_SCRIPT}</script>
<script>document.body.dataset.token = {js(token)};init_zones();</script>
<script>{EXIT_SCRIPT}</script>
<script>{PRICE_SCRIPT}</script>"""


# --- screenshot drafts -----------------------------------------------------

SIGNATURES = [(b"\x89PNG", ".png"), (b"\xff\xd8\xff", ".jpg"),
              (b"GIF8", ".gif"), (b"RIFF", ".webp")]
SHOT_LIMIT = 32 * 1024 * 1024   # a chart screenshot is a few megabytes


def draft_dir(token):
    if not _TOKEN.match(token or ""):
        raise ValueError("bad token")
    return os.path.join(DRAFTS, token)


def save_draft(token, zone, data):
    if len(data) > SHOT_LIMIT:
        raise ValueError("image is too big")
    ext = next((e for sig, e in SIGNATURES if data.startswith(sig)), None)
    if ext is None:
        raise ValueError("not an image")
    zone = re.sub(r"[^a-z0-9-]", "", zone)
    folder = draft_dir(token)
    os.makedirs(folder, exist_ok=True)
    # a name is never used twice: a thumbnail Back left in a form that was
    # saved must not come to mean the next picture pasted there
    name = f"{zone}-{os.urandom(6).hex()}{ext}"
    with open(os.path.join(folder, name), "xb") as f:
        f.write(data)
    return name


def zone_sources(data, zone, folder, token):
    """Image paths for a zone: the old ones kept plus the new ones pasted.

    `folder` is the record's own directory, a trade's or a plan's. The kept
    and the new arrive in two lists, so a form that dragged a new picture
    between two old ones also sends `order_<zone>`, every picture named
    `have:<path>` or `file:<name>` in the order the owner left them. It only
    puts the pictures the lists already name in order, and one it does not
    name stays after the others; a form without it keeps the old order."""
    settle_shots(os.path.join(folder, store.SHOTS))
    removed = set(data.get("remove", []))
    paths = []
    inside = os.path.normpath(folder) + os.sep
    for s in data.get("have_" + zone, []):
        if s in removed:
            continue
        # a kept picture is named by the form, and the form is a request: a
        # path that leads out of the record's own folder is not a picture
        full = os.path.normpath(os.path.join(folder, s))
        if full.startswith(inside):
            paths.append((f"have:{s}", full))
    for name in data.get("file_" + zone, []):
        if _FILE_NAME.match(name):
            paths.append((f"file:{name}", os.path.join(draft_dir(token), name)))
    place = {}
    for i, key in enumerate(data.get("order_" + zone, [])):
        place.setdefault(key, i)
    paths.sort(key=lambda kp: place.get(kp[0], len(place)))
    return [p for _, p in paths if os.path.exists(p)]


# what a zone of a form is called on the disk
ZONE_PREFIX = {"exit": "exit", "concl": "conclusions", "review": "review",
               "plan": "plan", "update": "update", "note": "note"}


def apply_shots(record, zones, moved=None):
    """Rewrites the shots folder whole, so no leftovers from editing stay behind.

    `record` is the folder of the trade or of the plan; the pictures live in
    its `shots` subfolder. `moved`, when given, is filled with the new name
    of every source, for `place_shots`."""
    folder = os.path.join(record, store.SHOTS)
    fresh = folder + ".new"
    shutil.rmtree(fresh, ignore_errors=True)
    os.makedirs(fresh, exist_ok=True)
    result = {}
    for zone, sources in zones.items():
        prefix = (ZONE_PREFIX.get(zone)
                  or f"idea-{int(zone.split('-')[1]):02d}")
        names = []
        # a picture the record names and the disk no longer has is let go
        # here, not raised: the form that sent the rest must still save
        for i, src in enumerate((s for s in sources if os.path.isfile(s)), 1):
            name = f"{prefix}-{i:02d}{os.path.splitext(src)[1] or '.png'}"
            shutil.copyfile(src, os.path.join(fresh, name))
            names.append(store.record_path(name))
            if moved is not None:
                moved[os.path.normpath(src)] = names[-1]
        result[zone] = names
    keep_removed(record, folder, fresh)
    swap_folder(fresh, folder)
    return result


def settle_shots(folder):
    """Puts back the shots folder a crash left aside, before anything reads
    it: a save that found no folder took every picture for gone, and the swap
    then removed the only copy."""
    if os.path.isdir(folder + ".old") and not os.path.isdir(folder):
        store.replace(folder + ".old", folder)


# what the system itself drops into a folder of pictures
_SYSTEM_FILES = {"thumbs.db", "desktop.ini"}


def keep_removed(record, folder, fresh):
    """A copy in the trash of every picture the save is about to drop: one
    taken off the form, or one whose link the form did not know. Compared by
    what is in them, since the pictures that stay are given new numbers."""
    def digest(path):
        try:
            with open(path, "rb") as f:
                return hashlib.sha256(f.read()).digest()
        except OSError:
            return None         # it cannot be read, so it was not copied either
    if not os.path.isdir(folder):
        return
    kept = {digest(os.path.join(fresh, name)) for name in os.listdir(fresh)}
    for name in sorted(os.listdir(folder)):
        path = os.path.join(folder, name)
        if name.startswith(".") or name.lower() in _SYSTEM_FILES:
            continue
        if os.path.isfile(path) and digest(path) not in kept:
            store.trash_shot(ROOT, os.path.basename(record), path)


def drop_folder(path):
    """Removes a folder of pictures whole. Windows does not delete a file
    marked read-only, and a folder left behind for one such picture stood in
    the way of the next save of its record."""
    if os.name == "nt":
        for base, _, names in os.walk(path):
            for name in names:
                try:
                    os.chmod(os.path.join(base, name), 0o666)
                except OSError:
                    pass
    shutil.rmtree(path, ignore_errors=True)


def swap_folder(fresh, folder):
    """Puts `fresh` where `folder` stands. The old one steps aside before the
    new one comes in and is removed only after, so a crash or a file held
    open by a viewer on Windows leaves the pictures in one of the two names
    and never in neither; a folder left aside by such a crash is put back."""
    old = folder + ".old"
    settle_shots(folder)
    drop_folder(old)
    if os.path.isdir(folder):
        store.replace(folder, old)
    store.replace(fresh, folder)
    drop_folder(old)


def add_shots(record, prefix, sources):
    """Adds pictures to the shots folder without touching what is already there.

    `apply_shots` rewrites the folder whole from a form that shows every zone.
    An update is added from the plan page, where no such form stands, so its
    screenshots are appended under the first free numbers instead."""
    folder = os.path.join(record, store.SHOTS)
    os.makedirs(folder, exist_ok=True)
    taken = set(os.listdir(folder))
    names, n = [], 1
    for src in sources:
        ext = os.path.splitext(src)[1] or ".png"
        while f"{prefix}-{n:02d}{ext}" in taken:
            n += 1
        name = f"{prefix}-{n:02d}{ext}"
        shutil.copyfile(src, os.path.join(folder, name))
        taken.add(name)
        names.append(store.record_path(name))
    return names


def place_shots(text, images, folder, moved):
    """The new file names put back where the old ones stood, the rest at the end.

    A link is matched by the picture it names, not by its place among the
    links: with the first of two pictures removed, the second used to slide
    up under the line of the first. `folder` is where the links of the text
    lead from, `moved` what `apply_shots` renamed. A link whose picture was
    removed goes; a picture just pasted has no place yet, so it goes after
    the last line."""
    used = set()

    def swap(m):
        name = moved.get(os.path.normpath(os.path.join(folder, m.group(1))))
        if name is None:
            return ""
        used.add(name)
        return f"![]({name})"

    kept = _IMAGE_IN_TEXT.sub(swap, text or "").strip()
    rest = [s for s in images if s not in used]
    return "\n\n".join([kept] + [f"![]({s})" for s in rest]).strip()


def pictures_folder(parts):
    """The folder of the record whose edit form posts to these address parts,
    or None for any other form."""
    if len(parts) == 2 and parts[0] == "edit":
        where = store.trade_dir
    elif len(parts) == 3 and parts[2] == "edit":
        where = {"note": store.note_dir, "plan": store.plan_dir,
                 "playbook": store.playbook_dir}.get(parts[0])
    else:
        where = None
    return where(ROOT, parts[1]) if where and store.safe_dir_name(parts[1]) else None


def pictures_mark(folder):
    """What tells the pictures of a record from the ones it had before: their
    names and what is in them, since a save numbers them afresh and one name
    can come to stand for another picture."""
    shots = os.path.join(folder, store.SHOTS)
    if not os.path.isdir(shots):
        shots += ".old"             # see `settle_shots`
    seen = hashlib.sha256()
    for name in sorted(os.listdir(shots)) if os.path.isdir(shots) else []:
        try:
            with open(os.path.join(shots, name), "rb") as f:
                seen.update(name.encode("utf-8", "surrogateescape") + b"\0"
                            + hashlib.sha256(f.read()).digest())
        except OSError:
            continue                # a folder in there, or gone since the listing
    return seen.hexdigest()[:16]


def held_field(folder):
    """The mark an edit form is drawn with and sends back."""
    return f'<input type="hidden" name="held" value="{pictures_mark(folder)}">'


def check_pictures(data, parts):
    """Refuses a form that names pictures it can no longer mean. An edit form
    rewrites the shots folder from what it shows, so one drawn before another
    save, reached with Back or left in a second tab, took away without a word
    the picture that save had added."""
    folder, held = pictures_folder(parts), one(data, "held")
    if held and os.path.isdir(folder or "") and held != pictures_mark(folder):
        raise PicturesGone("the screenshots of this record have changed since this "
                           "form was opened. Copy what you typed here, open the "
                           "record again and press Edit")
    token, taken_off = one(data, "token"), data.get("remove", [])
    if _TOKEN.match(token) and any(
            v not in taken_off and _FILE_NAME.match(v)
            and not os.path.isfile(os.path.join(draft_dir(token), v))
            for k, vs in data.items() if k.startswith("file_") for v in vs):
        raise PicturesGone("a screenshot in this form is no longer kept by it: it "
                           "went into the record when the form was saved before, or "
                           "it waited for more than a day. To change that record, "
                           "open it and press Edit. To save this form, take the "
                           "screenshot out of it and paste it again")


def drop_draft(token):
    # a form saved without its token (a script that never ran, a hand-made
    # post) has no draft to sweep, and the record is already on the disk:
    # raising here answered "Not saved" over a saved record
    if _TOKEN.match(token or ""):
        shutil.rmtree(draft_dir(token), ignore_errors=True)


DRAFT_LIFETIME = 24 * 3600


def sweep_drafts(lifetime=DRAFT_LIFETIME):
    """An abandoned form keeps its pasted screenshots forever, so sweep them.

    Called when a new form is handed out: the drafts folder is small, and
    walking it on every form is cheaper than a timer of its own."""
    now = time.time()
    for name in os.listdir(DRAFTS) if os.path.isdir(DRAFTS) else []:
        path = os.path.join(DRAFTS, name)
        try:
            if os.path.isdir(path) and now - os.path.getmtime(path) > lifetime:
                shutil.rmtree(path, ignore_errors=True)
        except OSError:
            pass


def new_token():
    sweep_drafts()
    return os.urandom(8).hex()


# --- handling the forms ----------------------------------------------------

def one(data, key, default=""):
    return (data.get(key) or [default])[0].strip()


def apply_playbook(t, data, editing):
    """The playbook, the setup and the rules not met, from the form.

    A new trade records the checklist as it stands, ticked or not: the boxes
    left empty are the deviations, and leaving them all empty is a decision
    too. A trade being edited that was never ticked (tied to the playbook
    later) keeps that state unless the checklist was touched, so that fixing
    a screenshot does not turn "not ticked" into "every rule broken".

    A form that has no playbook field leaves all of it as it is (invariant
    14); the field sent blank is what unties the trade."""
    if "playbook" not in data:
        return
    pid = one(data, "playbook")
    if not pid:
        t.playbook = t.playbook_version = t.setup = ""
        t.deviations = t.exit_deviations = None
        t.reasons = {}
        return
    same = editing and t.playbook == pid
    if same:
        p = playbook_of_trade(t)
        if p is None:
            return                  # the playbook is gone: the trade keeps its record
    else:
        if not store.safe_dir_name(pid):
            raise RecordError(f"bad playbook {pid!r}")
        try:
            p = store.load_playbook(ROOT, pid)
        except (OSError, ValueError):
            p = None
        if p is None:
            raise RecordError(f"no playbook {pid!r}")
        # another playbook: what was ticked under the old one says nothing
        # about this one, at the entry or at the close
        t.exit_deviations = None
        t.reasons = {}
    t.playbook = pid
    picked = one(data, f"setup_{pid}")
    names = [x.name for x in p.setups if x.name]
    # Back after a refused save brings the boxes back and not the hidden mark;
    # the form drew every box of such a trade empty, so a ticked one is a touch
    untouched = (same and t.deviations is None and one(data, "ticked") != "1"
                 and not data.get(f"met_{pid}"))
    if untouched and not picked:
        return                      # no setup and no ticks: left as it was
    t.setup = picked
    if names and t.setup not in names:
        raise RecordError("pick the setup the trade is taken under: " + ", ".join(names))
    if untouched:
        return
    # the ticks are read against the rules the form drew, so the trade names
    # that version from now on: an attached trade ticked after a revision
    # moves to the version it was actually held to
    t.playbook_version = p.version
    met = set()
    for x in data.get(f"met_{pid}", []):
        try:
            met.add(int(x))
        except ValueError:
            pass
    t.deviations = [r.number for r in p.checklist(t.setup) if r.number not in met]
    keep_reasons(t, data, pid, t.deviations, {r.number for r in p.management})


def keep_reasons(t, data, pid, broken, others):
    """The reasons typed under the rules not met: rewritten for the list
    just read, kept for the other list (`others` are its rule numbers)."""
    kept = {n: why for n, why in t.reasons.items() if n in others}
    for n in broken:
        why = " ".join(one(data, f"why_{pid}_{n}").split())
        if why:
            kept[n] = why
    t.reasons = kept


def apply_management(t, data, editing):
    """The management rules ticked at the close. A trade closed with no box
    ticked records every rule as not held, the same as at the entry; a
    closed trade being edited keeps "not ticked" unless the list was
    touched."""
    if not t.playbook:
        t.exit_deviations = None
        return
    # before the playbook is looked up: a trade whose version file is gone
    # falls back to the current playbook, and a form that drew no rules has
    # no say over what was ticked against the old ones (invariant 14). A
    # playbook changed on the form has been reset by apply_playbook already.
    if "ticked_exit" not in data:
        return
    p = playbook_of_trade(t)
    if p is None:
        return                      # the playbook is gone: the trade keeps its record
    if not p.management:
        t.exit_deviations = None
        return
    # a ticked box is a touch too: Back after a refused save brings it back
    # without the hidden mark
    if (editing and t.exit_deviations is None and one(data, "ticked_exit") != "1"
            and not data.get(f"held_{p.id}")):
        return
    held = set()
    for x in data.get(f"held_{p.id}", []):
        try:
            held.add(int(x))
        except ValueError:
            pass
    t.exit_deviations = [r.number for r in p.management if r.number not in held]
    # the boxes were read against these rules, so the trade is ticked and
    # names the version (invariant 13); a version named at the entry stays
    t.playbook_version = t.playbook_version or p.version
    keep_reasons(t, data, p.id, t.exit_deviations,
                 {r.number for r in p.checklist(t.setup)})


def sane_year(day, what):
    """A date typed into a form, or RecordError naming the field. A year typed
    short is taken by the browser as 0026, and one such date took Statistics
    and Reports down; the window is the one of the Cards calendar. Only a form
    asks this: a file that holds such a date still loads and counts."""
    if not 1900 <= day.year <= 8999:
        raise RecordError(f"{what}: the year {day.year:04d} is outside "
                          f"1900 to 8999, check how it was typed")
    return day


def apply_fields(t, data, editing=False, j=None):
    """Reads the fields of the form into `t`. `j` is the journal the caller
    has just loaded: the account check and the risk base read it, so one save
    is one load and not two."""
    if j is None:
        j = journal(True)
    entry = sane_year(datetime.strptime(one(data, "entry"), "%Y-%m-%dT%H:%M"),
                      "entry date")
    was, t.account = t.account, one(data, "account")
    # EURUSD and eurusd are one pair, so the filters and the tables see one
    t.pair = one(data, "pair").upper() or PAIR_NOT_SET
    t.direction = one(data, "direction")
    t.style = one(data, "style")
    t.entry_tf = one(data, "entry_tf")
    # the boxes come back in the order of the list, not the trade's: the
    # formats it had keep their places, so an edit does not reorder them
    ticked = data.get("execution", [])
    t.execution = ([w for w in t.execution if w in ticked] +
                   [w for w in ticked if w not in t.execution])
    if "plan" in data:
        t.plan = one(data, "plan")
    # a form that does not draw the note leaves it (invariant 14); a header
    # holds one line, and a note cleared here leaves the file
    if "note" in data:
        t.note = " ".join(one(data, "note").split())
    apply_playbook(t, data, editing)
    if not t.account:
        raise RecordError("pick an account")
    if t.account not in j.accounts:
        raise RecordError(f"no account {t.account!r}")
    t.opened_time = hour_known(data, "entry", entry, t.opened_time)
    t.opened = entry
    read_prices(t, data, ("entry_price", "stop_price", "target_price"))
    risk = one(data, "risk")
    if not risk:
        raise RecordError("the risk is missing")
    t.risk = parse_risk(risk, risk_base(j, t, was))
    return t


def blocks_from_form(data):
    blocks = []
    for n in range(1, int(one(data, "blocks", "1")) + 1):
        text = one(data, f"idea_text_{n}")
        tf = one(data, f"idea_tf_{n}")
        blocks.append((n, IdeaBlock(tf=tf, text=text)))
    return blocks


# the largest amount a form takes: two of them add up to a balance that
# overflows to infinity and takes three pages with it
FIGURE_LIMIT = 1e15

# what a number is typed with besides its digits: the spaces a broker puts
# between thousands (MT5 copies "1 234.56" with a narrow one), the minus of a
# copied figure and the currency signs of the accounts
_GROUPING = str.maketrans("", "", " \u00a0\u202f\u2009'$€£¥₽")


def figure(text, what="the number"):
    """A number typed into a form, or RecordError saying which field.

    A comma alone is the decimal point, as in 12,5. A comma beside a point,
    1,234.56 or 1.234,56, is refused: the owner writes digits without
    separators, and guessing which of the two is the decimal point turned a
    figure of another locale into a wrong one without a word. nan and inf
    read as numbers to Python and would turn every sum of the journal into
    one of them, and a figure above FIGURE_LIMIT would make a balance one."""
    raw = str(text).strip().translate(_GROUPING).replace("\u2212", "-")
    if "," in raw and "." in raw:
        raise RecordError(f"{what}: {text!r} has a comma and a point; type the "
                          f"digits without separators of thousands, as 1234.56")
    raw = raw.replace(",", ".")
    try:
        x = float(raw)
    except ValueError:
        x = None
    if x is None or not math.isfinite(x) or not re.search(r"\d", raw):
        raise RecordError(f"{what}: {text!r} is not a number")
    if abs(x) > FIGURE_LIMIT:
        raise RecordError(f"{what}: {text!r} is too large to be an amount")
    return x


# 10,000 and 1,250 but not 0,125 or 12,5: a comma before exactly three digits
_THOUSANDS = re.compile(r"^\D*[1-9]\d{0,2},\d{3}\D*$")


def money_typed(text, what="the amount"):
    """A sum of money typed into a form. `10,000` is ten thousand to half of
    the world and ten to the other half, and no sum has three decimals, so it
    is refused by name instead of saved as 10. A price is read by `figure`:
    151,234 is an ordinary quote of a yen pair."""
    raw = str(text).strip().translate(_GROUPING)
    if _THOUSANDS.match(raw):
        raise RecordError(f"{what}: {text!r} can be read as {raw.replace(',', '')} "
                          f"or as {raw.replace(',', '.')}; type the digits with no "
                          f"separator of thousands")
    return figure(text, what)


def as_stored(x):
    """A stored number put back into an input or the CSV, as the file holds
    it. `:g` keeps six digits, and a form saved back untouched would write
    the rounded figure over the owner's: 12345.67 came back as 12345.7."""
    return store._number_to_text(x)


def risk_text(x):
    """A risk percent as the trade holds it, to its last decimal: rounded for
    the page, 0.02537 % of 100 000 would print beside a sum it is not."""
    return f"{as_stored(x)}%"


def risk_input(x):
    """A stored risk as the form offers it: past 100 with its %, since the
    bare number is refused there as money without a sign."""
    return as_stored(x) + ("%" if x is not None and x > 100 else "")


_RISK = re.compile(r"^([^\d.]*)(\d+(?:\.\d+)?|\.\d+)([^\d.]*)$")


def parse_risk(text, balance):
    """The risk typed in the form. A number alone is a percent; a number with
    a currency sign or a code beside it (150$, $150, 150 usd) is money, and
    it is turned into the percent of `balance`, since the percent is what
    a trade records and what R is measured by."""
    # \s covers U+00A0, U+202F and U+2009 too, as the JS hint does
    raw = re.sub(r'\s+', '', text.strip())
    if "," in raw and "." in raw:
        raise RecordError(f"the risk {text!r} has a comma and a point; type the "
                          f"digits without separators of thousands, as 1234.56")
    thousands = _THOUSANDS.match(raw)
    raw = raw.replace(',', '.')
    m = _RISK.match(raw)
    if not m:
        raise RecordError(f"the risk {text!r} is not a number")
    number, unit = float(m.group(2)), m.group(1) + m.group(3)
    # a minus is not a unit: taken as one, -1 was read as a sum of money and
    # saved as a tiny percent, and R came out a hundred times too large
    if "-" in unit or "\u2212" in unit:
        raise RecordError(f"the risk {text!r} is not a number above zero")
    # past this a percent is written as Infinity, a trade that never reads
    # again, and a sum has more digits than the percent is worked out in
    money = unit not in ("", "%")
    if thousands and (money or raw.rstrip("%").endswith(".000")):
        raise RecordError(f"the risk {text!r} can be read two ways; type the "
                          f"digits with no separator of thousands")
    if number > FIGURE_LIMIT or (money and 0 < balance
                                 and number / balance * 100 > FIGURE_LIMIT):
        raise RecordError("the risk is too large a number")
    # 150 meant as money and typed without its sign was a risk of 150 %
    if not unit and number > 100:
        raise RecordError(f"the risk {text!r} is above 100 percent; for money "
                          f"add the sign, as {text.strip()}$, and for a percent "
                          f"add %")
    if not money:
        return number
    if balance <= 0:
        raise RecordError("a risk in money needs a balance to be measured "
                          "against, and the account has none")
    return money_to_percent(number, balance)


RISK_PLACES = range(2, 11)


def money_to_percent(money, balance):
    """The percent a sum makes of a balance, in the fewest decimals, two at
    least, that bring the sum back to the cent, the half rounded up.

    Two decimals made 25 $ of 100 000 into 0.03 %, that is 30 $, and R came
    out 17 % off. A fixed count is either too short for a big account or
    noise in the file of a small one: four decimals hold the cent only up to
    a balance of 10 000. The search stops at ten, enough for any balance
    under ten billion. The built-in round goes to the even digit and works
    on the binary float, so the quantizing is decimal."""
    money, balance = Decimal(str(money)), Decimal(str(balance))
    cents = money.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    exact = money / balance * 100
    for places in RISK_PLACES:
        percent = exact.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP)
        back = (balance * percent / 100).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        if back == cents:
            break
    return float(percent)


def risk_base(j, t, was=""):
    """The balance a risk typed as money is measured against: the balance
    of the account at the entry the form names, which for a trade written
    as it is taken is the balance now, and for one written in a week later
    is the balance of that day. The trade itself is left out of it, so an
    edited trade is measured the way the replay measures it."""
    return j.balance_at(t.account, t.opened, t.opened_time, t.id)


def draft_trade(data, token, account="", risk=None, j=None):
    """One trade read from the new trade form and checked, nothing written.
    Returns the trade and the screenshot zones to write with it.

    The duplicate is read through here as well, with an account and a risk
    of its own; everything else it reads from the same form."""
    entry = datetime.strptime(one(data, "entry"), "%Y-%m-%dT%H:%M")
    pair = one(data, "pair").upper() or PAIR_NOT_SET
    t = Trade(id=store.new_id(ROOT, entry, pair), account="")
    apply_fields(t, data, j=j)
    if account:
        t.account = account
    if risk is not None:
        t.risk = risk
    zones, t.idea = {}, []
    for n, block in blocks_from_form(data):
        paths = [os.path.join(draft_dir(token), name)
                 for name in data.get(f"file_idea-{n}", []) if _FILE_NAME.match(name)]
        if not (block.text.strip() or paths):
            continue
        zones[f"idea-{len(t.idea)+1}"] = [p for p in paths if os.path.exists(p)]
        t.idea.append(block)
    t.check()
    return t, zones


def write_trade(t, zones):
    names = apply_shots(store.trade_dir(ROOT, t.id), zones)
    for i, block in enumerate(t.idea, 1):
        block.images = names.get(f"idea-{i}", [])
    store.save_trade(ROOT, t)
    return t


def build_trade(data, token, account="", risk=None, j=None):
    """Writes one trade from the new trade form."""
    return write_trade(*draft_trade(data, token, account, risk, j))


def vet_twins(data, t, twins, j):
    """The risk of every copy worked out and the copy checked, before the
    trade itself is written: a copy refused after the trade was saved left
    the owner looking at "Not saved" over a trade that was, and a second
    try wrote it twice. Returns the risk of each account."""
    risks = {a: dup_risk(data, a, t, j) for a in twins}
    for a, risk in risks.items():
        probe = copy.copy(t)
        probe.account, probe.risk = a, risk
        probe.check()
    return risks


def create_trade(data):
    """One trade, and a copy on every other account that was ticked.

    The copies are written before the drafts are swept, so every trade gets
    the screenshots that were pasted into the form. A tick on the account of
    the trade itself is ignored: that trade is already being written."""
    token = one(data, "token")
    # one load for the trade and its copies: they sit on other accounts, so a
    # copy written first does not move the balance the next one is sized on
    j = journal(True)
    twins = ticked_accounts(data, one(data, "account"))
    t, zones = draft_trade(data, token, j=j)
    risks = vet_twins(data, t, twins, j)
    write_trade(t, zones)
    for a in twins:
        build_trade(data, token, account=a, risk=risks[a], j=j)
    drop_draft(token)
    drop_cache()
    return t


def ticked_accounts(data, own, taken=()):
    """The accounts ticked for a copy, each once, the trade's own and the
    ones that hold the position already left out."""
    j = journal()
    twins = []
    for a in data.get("dup", []):
        if a == own or a in twins or a in taken:
            continue
        if a not in j.accounts:
            raise RecordError(f"no account {a} to duplicate on")
        twins.append(a)
    return twins


def dup_risk(data, account, t, j=None):
    """The risk of a copy, measured against the balance its own account had
    at the entry; without a figure of its own, the risk of `t`."""
    risk = one(data, f"dup_risk_{account}")
    if not risk:
        return t.risk
    return parse_risk(risk, (j or journal()).balance_at(account, t.opened, t.opened_time))


def copy_trade(t, account, risk):
    """A copy of an open trade on another account, the way a duplicate is
    written from the new trade form: the same everything, an account and a
    risk of its own, and its own copy of every screenshot, so that the two
    folders never share a file."""
    twin = copy.deepcopy(t)
    twin.id = store.new_id(ROOT, t.opened, t.pair)
    twin.account, twin.risk, twin.notion_id = account, risk, ""
    twin.check()
    own = os.path.join(store.trade_dir(ROOT, t.id), "{}")
    zones = {f"idea-{i}": [own.format(s) for s in b.images]
             for i, b in enumerate(t.idea, 1)}
    zones["exit"] = [own.format(s) for s in t.exit_images]
    zones["concl"] = [own.format(s) for s in conclusion_images(t.conclusions)]
    zones["update"] = [own.format(s) for s in conclusion_images(t.updates)]
    moved = {}
    names = apply_shots(store.trade_dir(ROOT, twin.id), zones, moved)
    for i, block in enumerate(twin.idea, 1):
        block.images = names.get(f"idea-{i}", [])
    twin.exit_images = names.get("exit", [])
    source = store.trade_dir(ROOT, t.id)
    twin.conclusions = place_shots(twin.conclusions, names.get("concl", []),
                                   source, moved)
    twin.updates = place_shots(twin.updates, names.get("update", []), source, moved)
    store.save_trade(ROOT, twin)
    return twin


def edit_trade(t, data, j=None):
    """The trade as the form sent it. Returns the copies written on the
    accounts ticked in the duplicate block, for the word the page says."""
    token = one(data, "token")
    # read before the fields change: the twins are told by the position as
    # it was, and the copy is refused for a trade that is closed, whose
    # form never showed the block
    twins = (ticked_accounts(data, one(data, "account"),
                             twin_accounts(j or journal(), t))
             if t.is_open else [])
    apply_fields(t, data, editing=True, j=j)
    editing_close = one(data, "closed") == "1"
    if editing_close:
        apply_outcome(t, data)
        apply_management(t, data, editing=True)
    # checked before anything on the disk moves: a folder renamed for a record
    # that is then refused would be a folder whose file names another id
    t.check()
    # a copy refused must be refused before the trade is written
    risks = vet_twins(data, t, twins, j or journal())
    # the folder is named after the day and the pair, so it follows them
    if not store.id_fits(t):
        old_id = t.id
        try:
            store.rename_trade(ROOT, t, store.new_id(ROOT, t.opened, t.pair,
                                                     keep=t.id))
        except OSError as e:
            raise RecordError(str(e))
        store.retarget_trade(ROOT, old_id, t.id)
    folder = store.trade_dir(ROOT, t.id)
    zones, kept = {}, []
    for n, block in blocks_from_form(data):
        paths = zone_sources(data, f"idea-{n}", folder, token)
        if not (block.text.strip() or paths):
            continue
        zones[f"idea-{len(kept)+1}"] = paths
        kept.append(block)
    # The exit and the conclusions only come from the form of a closed trade.
    # If they were not in the form, keep them as they are: empty zones would
    # wipe the screenshots off the disk.
    if editing_close:
        zones["exit"] = zone_sources(data, "exit", folder, token)
        zones["concl"] = zone_sources(data, "concl", folder, token)
    else:
        own = os.path.join(folder, "{}")
        zones["exit"] = [own.format(s) for s in t.exit_images]
        zones["concl"] = [own.format(s)
                          for s in conclusion_images(t.conclusions)]
    # the updates card stands on the form of a trade that has any; a form
    # without it sends nothing, and the pictures are kept as they are
    if "updates" in data:
        zones["update"] = zone_sources(data, "update", folder, token)
        t.updates = one(data, "updates")
    else:
        zones["update"] = [os.path.join(folder, src)
                           for src in conclusion_images(t.updates)]
    t.idea = kept
    moved = {}
    names = apply_shots(folder, zones, moved)
    for i, block in enumerate(t.idea, 1):
        block.images = names.get(f"idea-{i}", [])
    t.exit_images = names.get("exit", [])
    t.conclusions = (build_conclusions(one(data, "conclusions"),
                                       names.get("concl", []))
                     if editing_close
                     else place_shots(t.conclusions, names.get("concl", []),
                                      folder, moved))
    t.updates = place_shots(t.updates, names.get("update", []), folder, moved)
    store.save_trade(ROOT, t)
    copies = [copy_trade(t, a, risks[a]) for a in twins if t.is_open]
    drop_draft(token)
    drop_cache()
    return copies


# only a picture of the record: a line `![](http://...)` typed by the owner is
# text, and taken for a picture it left the file on the next save. Windows
# wrote the backslash before 1.7
_IMAGE_IN_TEXT = re.compile(r"!\[\]\((shots[/\\][^)]+)\)")


def conclusion_images(text):
    return _IMAGE_IN_TEXT.findall(text or "")


def conclusions_text(text):
    """The conclusions for the input field: the zone below owns the images."""
    without = _IMAGE_IN_TEXT.sub("", text or "")
    return re.sub(r"\n{3,}", "\n\n", without).strip()


def build_conclusions(text, images):
    return "\n\n".join([text.strip()] + [f"![]({s})" for s in images]).strip()


def apply_outcome(t, data):
    """The three fields of `outcome_fields`, read back the same way by the
    closing form and by the form of a closed trade."""
    result = one(data, "result")
    if result not in RESULTS:
        raise RecordError("pick how the trade ended: " + ", ".join(RESULTS))
    t.result = result
    t.pnl = money_typed(one(data, "pnl", "0"), "PnL")
    closed, _ = store._date(one(data, "exit"))
    if closed is None:
        raise RecordError("the exit date is missing")
    sane_year(closed, "exit date")
    t.closed_time = hour_known(data, "exit", closed, t.closed_time)
    t.closed = closed
    read_prices(t, data, ("exit_price", "best_price", "worst_price"))
    return t


def move_stop(t, undo=False, now=None):
    """The stop of an open trade goes to the entry, or comes back from it.

    The moment is written into the trade, so the page can say since when
    the risk has been free; the balances stop counting the trade's risk
    against the daily limit from the moment the file says so. Undo takes
    the line out whole: a stop moved by mistake was never at the entry."""
    if not t.is_open:
        raise RecordError(f"{t.id}: the trade is closed, its risk is settled")
    # on the clock the journal is written in, like every other stamp of a
    # trade: a computer in another zone must not put the stop before the entry
    t.breakeven = None if undo else (now or journal().now()).replace(
        second=0, microsecond=0)
    store.save_trade(ROOT, t)
    drop_cache()
    return t


def reopen_trade(t):
    """A trade closed by mistake is open again. The result, the PnL, the
    moment of the exit and the management rules ticked at the close go; the
    exit prices, the exit screenshots and the conclusions stay, since the
    close form draws them again when the trade is closed for real."""
    if t.is_open:
        raise RecordError(f"{t.id}: the trade is open already")
    t.result = t.pnl = t.closed = None
    t.closed_time = False
    # the close ticks the management rules afresh (invariant 13): a trade
    # that is open again has not been held to them yet
    t.exit_deviations = None
    p = playbook_of_trade(t) if t.playbook else None
    if p is not None:
        # the reasons typed under the management rules go with the ticks;
        # the ones under the rules of the entry stay
        entry = {r.number for r in p.checklist(t.setup)}
        t.reasons = {n: why for n, why in t.reasons.items() if n in entry}
    t.check()
    store.save_trade(ROOT, t)
    drop_cache()
    return t


def trade_file(t):
    return os.path.join(store.trade_dir(ROOT, t.id), store.TRADE_FILE)


def close_trade(t, data):
    if not t.is_open:
        # a close form left open in a tab and sent again would tick the
        # management rules afresh (invariant 13); a closed trade is edited
        raise RecordError(f"{t.id}: the trade is closed already, edit it instead")
    token = one(data, "token")
    apply_outcome(t, data)
    apply_management(t, data, editing=False)
    conclusions = one(data, "conclusions")
    folder = store.trade_dir(ROOT, t.id)
    zones = {f"idea-{i}": [os.path.join(folder, s) for s in b.images]
             for i, b in enumerate(t.idea, 1)}
    zones["exit"] = zone_sources(data, "exit", folder, token)
    zones["concl"] = zone_sources(data, "concl", folder, token)
    zones["update"] = [os.path.join(folder, src)
                       for src in conclusion_images(t.updates)]
    t.check()
    moved = {}
    names = apply_shots(folder, zones, moved)
    for i, block in enumerate(t.idea, 1):
        block.images = names.get(f"idea-{i}", [])
    t.exit_images = names.get("exit", [])
    t.conclusions = build_conclusions(conclusions, names.get("concl", []))
    t.updates = place_shots(t.updates, names.get("update", []), folder, moved)
    store.save_trade(ROOT, t)
    drop_draft(token)
    drop_cache()
    return t


# --- trading plans ---------------------------------------------------------
# A plan is written before the market opens and answers what a trade cannot:
# what was supposed to happen. It holds the analysis by timeframe, what will be
# done and what will not, the notes added while it runs and the review after. A
# trade points at the plan it followed, so the plan can be asked the only
# question that matters about a plan: what came out of it.


_BOLD = re.compile(r"\*\*(.+?)\*\*")


def inline(text):
    """Plain text with line breaks, and **bold** left readable.

    The updates of a plan are written as `**date**: what happened`, which reads
    as a list in the file and has to read as one on the page too."""
    return _BOLD.sub(r"<strong>\1</strong>", esc(text)).replace("\n", "<br>")


def with_shots(text, base):
    """Text of a record with its screenshots drawn where they stand in it.

    A picture is kept in the text as `![](shots/name.png)`, so a screenshot
    pasted into an update stays under the line it belongs to."""
    return _IMAGE_IN_TEXT.sub(
        lambda m: f'<img src="{base}/{U(os.path.basename(m.group(1)))}" '
                  f'alt="screenshot">', inline(text))


def plan_title(plan_id):
    """The name of a plan for a link. A plan deleted later leaves its id."""
    # the id comes out of a trade's header, and a path is built from it
    if not store.safe_dir_name(plan_id):
        return plan_id
    try:
        return store.load_plan(ROOT, plan_id).label
    except (OSError, ValueError):
        return plan_id


def plan_trades(j, plan_id):
    return [t for t in j.trades if t.plan == plan_id]


def plan_result(j, trades):
    """What the plan came to, in one line."""
    if not trades:
        return "no trades yet"
    s = stats.summary(j, trades)
    open_now = sum(1 for t in trades if t.is_open)
    bits = [f"{len(trades)} trades" if len(trades) != 1 else "1 trade"]
    if open_now:
        bits.append(f"{open_now} open")
    if s.trades:
        bits += ([f"WR {s.wr:.0f}%"] if s.decided else []) + \
                [f"{s.sum_r:+.2f} R", amount(j, s.sum_pnl, signed=True)]
    return " · ".join(bits)


# The Past table of the Plans tab draws this many plans, the newest, and says
# how to see the rest: the plans written over years would otherwise make the
# tab grow without end.
PAST_PLANS = 20


def plan_span(k):
    span = f"{k.day:%d.%m.%Y}"
    if k.until and k.until != k.day:
        span += f" - {k.until:%d.%m.%Y}"
    return span


def plan_time_left(k, today):
    """How long a current plan has to run, or when an ahead one starts."""
    if k.covers(today):
        days = (k.last_day.date() - today.date()).days
        return "today" if not days else plural(days, "day")
    return "starts in " + plural((k.day.date() - today.date()).days, "day")


def plan_trades_cell(j, closed, running):
    """The trades of a plan in a cell of the Plans tab: the count, then what
    they did in words, `5 · 3 won, 2 lost`; a plan with no trade reads 0."""
    split = breakdown_words(j, closed, running)
    count = len(closed) + len(running)
    return f"{count} · {split}" if split else str(count)


def current_plans_card(j, plans, today):
    """The plans that cover today, then the ones that start later: what is
    open for trading now and what is coming. A voided plan is neither."""
    now = [k for k in plans if k.covers(today)]
    ahead = sorted((k for k in plans if not k.voided
                    and k.day.date() > today.date()),
                   key=lambda k: (k.day, k.id))
    if not now and not ahead:
        return ('<div class="card"><h2>Current</h2>'
                '<p class="muted">No plan covers today.</p></div>')
    rows = ""
    for k in now + ahead:
        trades = plan_trades(j, k.id)
        s = stats.summary(j, trades)
        closed = [t for t in trades if not t.is_open]
        running = [t for t in trades if t.is_open]
        cells = [(esc(plan_span(k)), ""),
                 (esc(plan_time_left(k, today)), ""),
                 (H.pair(k.pair), ""),
                 (esc(k.narrative) or "-", ""),
                 (esc(k.title) or "-", ""),
                 (plan_trades_cell(j, closed, running), ""),
                 ("-" if not s.trades else f"{s.sum_r:+.2f}",
                  f"num {sum_class(s.sum_r)}")]
        rows += ("<tr>" + "".join(link_cell(f"/plan/{U(k.id)}", inner, cls)
                                  for inner, cls in cells) + "</tr>")
    return (f'<div class="card"><h2>Current</h2><div class="scroll"><table>'
            f'<thead><tr><th>dates</th><th>left</th><th>pair</th>'
            f'<th>narrative</th><th>title</th><th>trades</th>'
            f'<th class="num">Σ R</th></tr></thead><tbody>{rows}</tbody>'
            f'</table></div></div>')


def past_plans_card(j, plans, today, show_all):
    """The plans that ran their course and the voided ones, newest first,
    with the figures of each: they are read here without opening the plan.
    The line under the table is the total of every past plan, not only of
    the rows drawn."""
    past = [k for k in plans if k.voided or k.last_day.date() < today.date()]
    if not past:
        return ""
    rows = ""
    shown = past if show_all else past[:PAST_PLANS]
    for k in shown:
        trades = plan_trades(j, k.id)
        s = stats.summary(j, trades)
        closed = [t for t in trades if not t.is_open]
        running = [t for t in trades if t.is_open]
        outcome = ('<span class="state voided">voided</span>' if k.voided
                   else "")
        if not outcome and not trades:
            outcome = '<span class="muted">no trades</span>'
        followed = share.plan_followed_short(k, trades)
        long_form = share.plan_followed(j, k, trades)
        wr = f"{s.wr:.1f}%" if s.decided else "-"
        cells = [(esc(plan_span(k)), ""),
                 (H.pair(k.pair), ""),
                 (esc(k.narrative) or "-", ""),
                 (esc(k.title) or "-", ""),
                 (outcome, ""),
                 (plan_trades_cell(j, closed, running), ""),
                 (f'<span{thin_title(s)}>{wr}</span>',
                  "num hide-narrow" + (" muted" if s.thin else "")),
                 ("-" if not s.trades else f"{s.sum_r:+.2f}",
                  f"num {sum_class(s.sum_r)}"),
                 ("-" if not s.trades else amount(j, s.sum_pnl, signed=True),
                  f"num hide-narrow {sum_class(s.sum_pnl if s.trades else 0)}"),
                 (f'<span title="{esc(long_form)}">{esc(followed)}</span>'
                  if followed else "-", "hide-narrow")]
        rows += ("<tr>" + "".join(link_cell(f"/plan/{U(k.id)}", inner, cls)
                                  for inner, cls in cells) + "</tr>")
    every = [stats.summary(j, plan_trades(j, k.id)) for k in past]
    traded = [s for s in every if s.trades]
    total = sum(s.sum_r for s in traded)
    profitable = sum(1 for s in traded if s.sum_r > 0)
    line = (f'{plural(len(past), "past plan")}: {len(traded)} had trades, '
            f'{profitable} ended in profit, Σ R '
            f'<span class="{sum_class(total)}">{total:+.2f}</span>')
    more = ""
    if len(shown) < len(past):
        more = (f' The newest {len(shown)} are above. '
                f'<a href="/plans?all=1">Show all {len(past)}</a>')
    return (f'<div class="card"><h2>Past</h2><div class="scroll"><table>'
            f'<thead><tr><th>dates</th><th>pair</th><th>narrative</th>'
            f'<th>title</th><th>outcome</th><th>trades</th>'
            f'<th class="num hide-narrow">WR</th><th class="num">Σ R</th>'
            f'<th class="num hide-narrow">PnL</th><th class="hide-narrow">by narrative</th>'
            f'</tr></thead><tbody>{rows}</tbody></table></div>'
            f'<p class="caption">{line}.{more}</p></div>')


def plans_page(q=None):
    j = journal()
    problems = []
    plans = store.all_plans(ROOT, problems)
    right = '<a class="btn primary" href="/plan/new">+ Plan</a>'
    if not plans:
        body = ('<div class="card"><h2>Trading plans</h2>'
                '<p class="muted">No plans yet. The button above writes the '
                'first one: the analysis, and what you will do with it.</p></div>')
        return page("Plans", body, "plans", right, problems)
    today = j.now()
    show_all = bool((q or {}).get("all", [""])[0])
    # the explanation closes the last card on the page, as a caption does
    # everywhere else, and not a paragraph left between the cards and the foot
    note = ('<p class="caption">A plan is written before the market opens; a '
            'trade is tied to it in its own form, under the plans that cover '
            'the day of the entry. Σ R counts the trades tied to the plan, '
            'which is the only honest answer to whether the plan was any '
            'good. A voided plan is one the market went against: it is kept '
            'under Past, and read back later for where the analysis went '
            'wrong.</p>')
    cards = (current_plans_card(j, plans, today),
             past_plans_card(j, plans, today, show_all))
    last = cards[1] or cards[0]
    body = (cards[0] if cards[1] else "") + last[:-len("</div>")] + note + "</div>"
    return page("Plans", body, "plans", right, problems)


def plan_page(plan_id):
    if not store.safe_dir_name(plan_id):
        return None
    problems = []
    k = store.load_plan(ROOT, plan_id, problems)
    if k is None:
        return broken_record(problems, "plans", "/plans")
    j = journal()
    base = plan_shots_base(k.id)
    trades = plan_trades(j, k.id)
    fields = [("from", f"{k.day:%d.%m.%Y}"),
              ("until", f"{k.until:%d.%m.%Y}" if k.until and k.until != k.day
               else "the same day"),
              ("pair", H.pair(k.pair)),
              ("narrative", k.narrative or "-"),
              ("trades", plan_result(j, trades))]
    if k.voided:
        fields.append(("voided", f"{k.voided:%d.%m.%Y}, the reason is under "
                       "Updates"))
    followed = share.plan_followed(j, k, trades)
    if followed:
        fields.append(("plan against fact", followed))
    table = "".join(f'<tr><td class="muted">{esc(name)}</td><td>{esc(value)}</td></tr>'
                    for name, value in fields)

    analysis = ""
    for block in k.analysis:
        images = "".join(f'<img src="{base}/{U(os.path.basename(src))}" '
                         f'alt="analysis screenshot">' for src in block.images)
        analysis += (f'<div class="idea-block">'
                     f'{f"<h3>{esc(block.tf)}</h3>" if block.tf else ""}'
                     f'<div>{esc(block.text).replace(chr(10), "<br>")}</div>'
                     f'<div class="shots row">{images}</div></div>')
    review = with_shots(k.review, base)
    updates = (f'<div class="shots">{with_shots(k.updates, base)}</div>'
               if k.updates.strip() else
               '<p class="muted">Nothing has happened to the plan yet.</p>')
    token = new_token()
    update_form = (f'<form method="post" action="/plan/{U(k.id)}/update" '
                   f'style="margin-top:12px">'
                   f'<input type="hidden" name="token" value="{esc(token)}">'
                   f'<label>add an update</label>'
                   f'<input type="text" name="update" style="width:100%"'
                   f' placeholder="what changed since the plan was written" required>'
                   f'{dropzone("update", "click here and press Ctrl+V, drag a picture in or choose a file")}'
                   f'<div class="actions"><button class="btn">Add</button></div>'
                   f'</form>')

    rows = "".join(trade_row(j, t) for t in
                   sorted(trades, key=lambda t: t.opened, reverse=True))
    trades_card = (f'<div class="card"><h2>Trades of this plan</h2>'
                   f'<table>{trades_head(j)}'
                   f'<tbody>{rows}</tbody></table>'
                   f'<p class="caption">{esc(plan_result(j, trades))}</p></div>'
                   if trades else
                   '<div class="card"><h2>Trades of this plan</h2>'
                   '<p class="muted">Nothing has been tied to this plan yet. '
                   'The plan is picked in the form of a trade.</p></div>')

    # a plan the market went against is voided, not deleted: it stays on the
    # disk and on the list, so the mistake can be read back later. The void
    # form asks for the reason and writes it as a dated update, and Restore
    # undoes the whole thing, since the market may turn around again
    if k.voided:
        void_card = ""
        void_button = (f'<form method="post" action="/plan/{U(k.id)}/restore" '
                       f'style="display:inline">'
                       f'<button class="btn">Restore</button></form>')
    else:
        void_card = (f'<div class="card" id="void"><h2>Void the plan</h2>'
                     f'<p class="muted">The market went against it, the '
                     f'direction or the variables were wrong. A voided plan '
                     f'is not current any more, but it is kept whole, with '
                     f'its trades, so that the mistake can be found later. '
                     f'Restore brings it back.</p>'
                     f'<form method="post" action="/plan/{U(k.id)}/void">'
                     f'<label>why</label>'
                     f'<input type="text" name="reason" style="width:100%"'
                     f' placeholder="what went against the plan">'
                     f'<div class="actions"><button class="btn danger">'
                     f'Void</button></div></form></div>')
        void_button = f'<a class="btn danger" href="#void">Void</a>'
    ask_delete = confirm_ask(f"Delete plan {k.id}? The folder moves to .trash.")
    buttons = (f'<a class="btn" href="/share/plan/{U(k.id)}" '
               f'title="the plan as one file, to show another trader">Share</a>'
               f'<a class="btn" href="/plan/{U(k.id)}/edit">Edit</a>'
               f'{void_button}'
               f'<form method="post" action="/plan/{U(k.id)}/delete" '
               f'style="display:inline" onsubmit="{ask_delete}">'
               f'<button class="btn danger">Delete</button></form>')
    top = ("is-void" if k.voided else
           "is-open" if k.covers(journal().now()) else "")
    body = (f'<div class="card{" " + top if top else ""}">'
            f'<h2>{esc(k.label)}'
            f'{" <span class=badge>voided</span>" if k.voided else ""}</h2>'
            f'<table class="props">{table}</table></div>'
            + (f'<div class="card"><h2>Analysis</h2>{analysis}</div>'
               if analysis else "")
            + (f'<div class="card"><h2>Plan</h2>'
               f'<div class="shots">{with_shots(k.plan, base)}</div></div>'
               if k.plan.strip() else "")
            + f'<div class="card"><h2>Updates</h2>{updates}{update_form}</div>'
            + (f'<div class="card"><h2>Review</h2>'
               f'<div class="shots">{review}</div></div>'
               if k.review.strip() else "")
            + trades_card
            + void_card
            + f'<script>{FORM_SCRIPT}</script>'
            + f'<script>document.body.dataset.token = {js(token)};'
              f'init_zones();</script>')
    return page(k.label, body, "plans", buttons)


def pair_picker_options(j):
    """The options of the pair field in the trade and plan forms.

    A list of pairs drawn by the browser cannot carry the flags, and it does
    not close on a second click on the field. This one is ours: the same
    coins as everywhere else, and it opens and shuts on the field. The
    owner's pairs come first; after them the catalogue, which stays out of
    sight until a letter is typed, so a first trade on a fresh journal is
    suggested its pair too and a click on the empty field still shows only
    the owner's short list."""
    own = sorted(set(store.all_pairs(ROOT)) |
                 {x.pair for x in j.trades if x.pair != PAIR_NOT_SET})
    have = set(own)
    more = [s for _, symbols in flags.CATALOGUE for s in symbols if s not in have]
    return ("".join(f'<button type="button" class="option" data-value="{esc(p)}">'
                    f'{H.pair(p)}</button>' for p in own)
            + "".join(f'<button type="button" class="option" data-more '
                      f'data-value="{esc(p)}">{H.pair(p)}</button>'
                      for p in sorted(more)))


def plan_form(k=None, token=""):
    """One form for writing a plan and for editing it: the fields are the same."""
    editing = k is not None
    pair_options = pair_picker_options(journal())
    today = journal().now().strftime("%Y-%m-%d")
    base = plan_shots_base(k.id) if editing else None
    if editing and k.analysis:
        blocks = ""
        for i, b in enumerate(k.analysis, 1):
            blocks += idea_form_block(i, b.tf, b.text, b.images, base, "analysis")
        count = len(k.analysis)
    else:
        blocks = idea_form_block(1, label="analysis")
        count = 1
    action = f"/plan/{U(k.id)}/edit" if editing else "/plan/new"
    review = ""
    if editing:
        review = f"""<div class="card"><h2>Updates</h2>
<textarea name="updates">{esc(k.updates)}</textarea>
{dropzone("update", "screenshots of the updates, Ctrl+V here",
          [shot_in_zone(base, src, "have_update")
           for src in conclusion_images(k.updates)], fixed=True)}
<p class="caption">Written as the plan runs; the plan page adds a dated line to
this without opening the form. A screenshot keeps the line it was pasted
under.</p></div>
<div class="card"><h2>Review</h2>
<textarea name="review">{esc(conclusions_text(k.review))}</textarea>
{dropzone("review", "screenshots for the review, Ctrl+V here",
          [shot_in_zone(base, src, "have_review")
           for src in conclusion_images(k.review)])}</div>"""
    return f"""<form method="post" action="{action}">
<input type="hidden" name="token" value="{esc(token)}">
{held_field(store.plan_dir(ROOT, k.id)) if editing else ""}
<input type="hidden" name="blocks" value="{count}">
<div class="card"><h2>{"Edit plan" if editing else "New plan"}</h2>
<div class="fields">
<div class="field"><label>title</label>
<input type="text" name="title" value="{esc(k.title) if editing else ""}"
 placeholder="weekly" style="width:160px"></div>
<div class="field"><label>pair</label>
<div class="picker">
<input type="text" name="pair" value="{esc(k.pair) if editing and k.pair != PAIR_NOT_SET else ""}"
 placeholder="EURUSD"
 onfocus="this.autocomplete='off'" onblur="this.autocomplete='on'">
<div class="options" hidden>{pair_options}</div></div></div>
<div class="field"><label>narrative</label>
{select("narrative", NARRATIVES, k.narrative if editing else "", empty="-")}</div>
<div class="field"><label>from</label>
<input type="date" name="from" required
 value="{f"{k.day:%Y-%m-%d}" if editing else today}"
 onclick="this.showPicker && this.showPicker()"></div>
<div class="field"><label>until</label>
<input type="date" name="until"
 value="{f"{k.until:%Y-%m-%d}" if editing and k.until and k.until != k.day else ""}"
 onclick="this.showPicker && this.showPicker()"></div>
</div>
<p class="caption">Until is left empty for a plan that lives one day.</p>
</div>
<div id="blocks">{blocks}</div>
<template id="block-template">{block_inside("__N__", label="analysis")}</template>
<p><button type="button" class="btn" onclick="add_block()">+ analysis block</button></p>
<div class="card"><h2>Plan</h2>
<textarea name="plan_text" placeholder="what you will do, and what you will not">{esc(conclusions_text(k.plan)) if editing else ""}</textarea>
{dropzone("plan", "screenshots of the positions, Ctrl+V here",
          [shot_in_zone(base, src, "have_plan")
           for src in conclusion_images(k.plan)] if editing else ())}
</div>
{review}
<div class="actions"><button class="btn primary">{"Save" if editing else "Write the plan"}</button>
<a class="btn" href="{f"/plan/{U(k.id)}" if editing else "/plans"}">Cancel</a></div>
</form>
<script>{FORM_SCRIPT}</script>
<script>document.body.dataset.token = {js(token)};
init_zones();</script>"""


def plan_fields(k, data):
    k.title = one(data, "title")
    k.pair = one(data, "pair").upper() or PAIR_NOT_SET
    k.narrative = one(data, "narrative")
    k.day = sane_year(datetime.strptime(one(data, "from"), "%Y-%m-%d"), "from")
    until = one(data, "until")
    k.until = (sane_year(datetime.strptime(until, "%Y-%m-%d"), "until")
               if until else None)
    k.plan = one(data, "plan_text")
    return k


def plan_blocks(data, folder, token, k=None):
    """The analysis blocks of the form: the kept pictures plus the pasted ones."""
    zones, kept = {}, []
    for n, block in blocks_from_form(data):
        if k is None:
            paths = [os.path.join(draft_dir(token), name)
                     for name in data.get(f"file_idea-{n}", [])
                     if _FILE_NAME.match(name)]
            paths = [p for p in paths if os.path.exists(p)]
        else:
            paths = zone_sources(data, f"idea-{n}", folder, token)
        if not (block.text.strip() or paths):
            continue
        zones[f"idea-{len(kept) + 1}"] = paths
        kept.append(block)
    return zones, kept


def create_plan(data):
    token = one(data, "token")
    day = datetime.strptime(one(data, "from"), "%Y-%m-%d")
    pair = one(data, "pair").upper() or PAIR_NOT_SET
    k = Plan(id=store.new_plan_id(ROOT, day, pair))
    plan_fields(k, data)
    folder = store.plan_dir(ROOT, k.id)
    zones, k.analysis = plan_blocks(data, folder, token)
    zones["plan"] = zone_sources(data, "plan", folder, token)
    # a press of the button on an untouched form wrote a plan of nothing
    if (k.pair == PAIR_NOT_SET and not k.analysis and not zones["plan"]
            and not k.title.strip() and not k.plan.strip()):
        raise RecordError("the plan is empty: a pair, a title, a line of text "
                          "or a screenshot is enough")
    k.check()
    names = apply_shots(folder, zones)
    for i, block in enumerate(k.analysis, 1):
        block.images = names.get(f"idea-{i}", [])
    k.plan = build_conclusions(one(data, "plan_text"), names.get("plan", []))
    store.save_plan(ROOT, k)
    drop_draft(token)
    return k


def edit_plan(k, data):
    token = one(data, "token")
    plan_fields(k, data)
    folder = store.plan_dir(ROOT, k.id)
    zones, k.analysis = plan_blocks(data, folder, token, k)
    zones["review"] = zone_sources(data, "review", folder, token)
    zones["plan"] = zone_sources(data, "plan", folder, token)
    # the updates are edited as they are written, images and all: the zone sends
    # back what the text still shows, and the names are put back in its places
    zones["update"] = zone_sources(data, "update", folder, token)
    k.updates = one(data, "updates")
    k.check()
    moved = {}
    names = apply_shots(folder, zones, moved)
    for i, block in enumerate(k.analysis, 1):
        block.images = names.get(f"idea-{i}", [])
    k.review = build_conclusions(one(data, "review"), names.get("review", []))
    k.plan = build_conclusions(one(data, "plan_text"), names.get("plan", []))
    k.updates = place_shots(one(data, "updates"), names.get("update", []),
                            folder, moved)
    store.save_plan(ROOT, k)
    drop_draft(token)
    return k


def add_update(k, data):
    """A dated line at the end of the updates: the plan meets the week.

    The screenshots pasted with it are appended to the shots folder rather than
    rewritten into it: this form shows one zone, and a rewrite from a form that
    shows one zone would take every other picture of the plan with it."""
    text = one(data, "update")
    if not text:
        raise RecordError("an update without a word in it")
    token = one(data, "token")
    folder = store.plan_dir(ROOT, k.id)
    shots = add_shots(folder, "update",
                      zone_sources(data, "update", folder, token)) if token else []
    line = f"**{journal().now():%d.%m.%Y}**: {text}"
    for name in shots:
        line += f"\n![]({name})"
    k.updates = (k.updates + "\n\n" + line) if k.updates.strip() else line
    store.save_plan(ROOT, k)
    if token:
        drop_draft(token)
    return k


def note_update(k, text):
    """A dated line under the updates with no form behind it: what the
    journal itself says about the plan."""
    line = f"**{journal().now():%d.%m.%Y}**: {text}"
    k.updates = (k.updates + "\n\n" + line) if k.updates.strip() else line


def void_plan(k, data):
    """The plan is called off, not deleted: the day goes into the header, the
    reason into the updates, and nothing else of it is touched."""
    if k.voided:
        raise RecordError("the plan is voided already")
    k.voided = journal().now().replace(hour=0, minute=0, second=0, microsecond=0)
    reason = one(data, "reason")
    note_update(k, "voided: " + reason if reason else "voided")
    store.save_plan(ROOT, k)
    return k


def restore_plan(k):
    if not k.voided:
        raise RecordError("the plan is not voided")
    k.voided = None
    note_update(k, "restored")
    store.save_plan(ROOT, k)
    return k


# --- market notes ----------------------------------------------------------
# A page about the market rather than about one trade: what a pair does at a
# level, a pattern that keeps coming back, a lesson wider than a day. It holds
# text and screenshots, and the trades that show it are tied to it from its
# own page, so that a note is read with its examples a click away.

def example_label(t):
    """A trade as the list of a note offers it: the day, the pair, the side,
    the style and how it ended."""
    return (f"{t.opened:%d.%m.%Y} · {t.pair} {t.direction} · {t.style}"
            + (f" · {t.result}" if t.result else " · open"))


def note_examples(j, n):
    """The example trades of a note, in the order they were tied, the ids of
    trades gone since left out."""
    by_id = {t.id: t for t in j.trades}
    return [by_id[tid] for tid in n.trades if tid in by_id]


def example_picker(j, n):
    """The form that ties one more trade to the note: a list of every trade
    the note does not show yet, newest first."""
    taken = set(n.trades)
    offered_trades = [t for t in reversed(j.trades) if t.id not in taken]
    if not offered_trades:
        return '<p class="caption">Every trade of the journal is here already.</p>'
    options = "".join(f'<option value="{esc(t.id)}">{esc(example_label(t))}</option>'
                      for t in offered_trades)
    return (f'<form method="post" action="/note/{U(n.id)}/attach" class="filters" '
            f'style="margin-top:12px">'
            f'<div style="flex:1"><label>add an example</label>'
            f'<select name="trade" required style="width:100%;max-width:420px">'
            f'<option value="">a trade of the journal</option>{options}</select></div>'
            f'<div><button class="btn">Add</button></div></form>')


def note_pairs(examples, limit=4):
    """The flags of the pairs the examples were traded on, each once, in the
    order the examples were tied; derived, so a note keeps no field for them."""
    seen = []
    for t in examples:
        if t.pair not in seen:
            seen.append(t.pair)
    shown = " ".join(H.pair(name) for name in seen[:limit])
    more = f' <span class="muted">+{len(seen) - limit}</span>' if len(seen) > limit else ""
    return Safe(shown + more)


def note_sum_r(j, examples):
    """The total of the closed examples as a coloured figure, or nothing while
    none of them has closed. It is only the sum of the trades picked for the
    note, which are picked after the fact, not a verdict on the pattern."""
    s = stats.summary(j, examples)
    if not s.trades:
        return ""
    return f'<span class="{sum_class(s.sum_r)}">{s.sum_r:+.2f}</span>'


def note_tile(j, n):
    """One note of the list: its first screenshot whole, the title, the
    takeaway (or the first line of the text while it has none), and a line of
    facts. The whole tile is the link."""
    examples = note_examples(j, n)
    closed = [t for t in examples if not t.is_open]
    running = [t for t in examples if t.is_open]
    picture = next((src for b in n.blocks for src in b.images), None)
    pic = (f'<div class="note-pic"><img src="{note_shots_base(n.id)}/'
           f'{U(os.path.basename(picture))}" alt="" loading="lazy"></div>'
           if picture else "")
    if n.takeaway:
        lead = f'<div class="note-lead">{esc(n.takeaway)}</div>'
    else:
        opening = first_line(n.blocks[0].text, 160) if n.blocks else ""
        lead = f'<div class="note-lead muted">{esc(opening)}</div>' if opening else ""
    # two lines: when and on what, then what the examples did, in words, since
    # a tile has no caption to explain bare coloured figures
    when = ['<span class="chip">pinned</span>'] if n.pinned else []
    when.append(f"<span>{n.day:%d.%m.%Y}</span>")
    if examples:
        when.append(f"<span>{note_pairs(examples)}</span>")
    cells = (f'<div class="note-when">{"".join(when)}</div>'
             f'<div class="note-examples">{examples_line(j, examples)}</div>')
    outdated = " outdated" if n.outdated else ""
    return (f'<a class="note-tile{outdated}" href="/note/{U(n.id)}">{pic}'
            f'<div class="note-text"><div class="note-title">{esc(n.title)}</div>'
            f'{lead}</div><div class="note-facts">{cells}</div></a>')


def examples_line(j, examples):
    """What the examples of a note did, in one line of words: `2 examples: 1
    won, 1 lost · Σ R +0.50`, or `no examples yet`. The tile and the page of
    the note say it the same way."""
    if not examples:
        return '<span class="muted">no examples yet</span>'
    split = breakdown_words(j, [t for t in examples if not t.is_open],
                            [t for t in examples if t.is_open])
    total = note_sum_r(j, examples)
    return (plural(len(examples), "example") + (f": {split}" if split else "")
            + (f' · <span class="muted">Σ R</span> {total}' if total else ""))


def notes_page():
    j = journal()
    problems = []
    notes = store.all_notes(ROOT, problems)
    right = '<a class="btn primary" href="/note/new">+ Note</a>'
    if not notes:
        body = ('<div class="card"><h2>Market notes</h2>'
                '<p class="muted">No notes yet. The button above writes the '
                'first one: what you noticed about the market, with screenshots, '
                'and the trades that show it.</p></div>')
        return page("Notes", body, "notes", right, problems)
    # pinned first, then by date; what no longer holds goes below, folded
    current = [n for n in notes if not n.outdated]
    current = [n for n in current if n.pinned] + [n for n in current if not n.pinned]
    old = [n for n in notes if n.outdated]
    grid = "".join(note_tile(j, n) for n in current)
    tiles = (f'<div class="note-grid">{grid}</div>' if current else
             '<p class="muted">No current notes: every note is marked outdated.</p>')
    folded = ""
    if old:
        folded = (f'<details class="fold"><summary>Outdated '
                  f'<span class="caption">{plural(len(old), "note")}</span></summary>'
                  f'<div class="note-grid">{"".join(note_tile(j, n) for n in old)}'
                  f'</div></details>')
    body = (f'<h2>Market notes</h2>{tiles}{folded}'
            f'<p class="caption">A note is about the market, not about one trade: '
            f'a level, a pattern, a lesson wider than a day. Examples are the '
            f'trades tied to it, and their Σ R is only the total of those trades.'
            f'</p>')
    return page("Notes", body, "notes", right, problems)


def note_page(note_id):
    if not store.safe_dir_name(note_id):
        return None
    problems = []
    n = store.load_note(ROOT, note_id, problems)
    if n is None:
        return broken_record(problems, "notes", "/notes")
    j = journal()
    base = note_shots_base(n.id)
    examples = note_examples(j, n)
    # a trade opened from here says which note it is an example in, and
    # offers the way back to it
    keep = "?" + urllib.parse.urlencode({"note": n.id})
    rows = ""
    for t in examples:
        cells = [(f"{t.opened:%d.%m.%Y}", "")] + trade_cells(j, t)
        rows += ("<tr>" + "".join(link_cell(f"/trade/{U(t.id)}{keep}", inner, cls)
                                  for inner, cls in cells)
                 + f'<td><form method="post" action="/note/{U(n.id)}/detach" '
                 f'style="display:inline">'
                 f'<input type="hidden" name="trade" value="{esc(t.id)}">'
                 f'<button class="btn" title="the trade stays in the journal, '
                 f'it only leaves this note">Remove</button></form></td></tr>')
    table = (f'<div class="scroll"><table>{trades_head(j).replace("</tr></thead>", "<th></th></tr></thead>")}'
             f'<tbody>{rows}</tbody></table></div>' if examples else
             '<p class="muted">No trade shows this yet. Pick one below: the row '
             'opens the trade, and the trade page leads back here.</p>')
    text = ""
    for i, block in enumerate(n.blocks, 1):
        images = "".join(f'<img src="{base}/{U(os.path.basename(src))}" '
                         f'alt="screenshot">' for src in block.images)
        text += (f'<div class="idea-block" id="block-{i}">'
                 f'{f"<h3>{esc(block.tf)}</h3>" if block.tf else ""}'
                 f'<div>{inline(block.text)}</div>'
                 f'<div class="shots row">{images}</div></div>')
    text = text or '<p class="muted">Nothing written yet.</p>'
    # a long note is read in pieces: its headings, each a link to its block
    heads = [(i, b.tf) for i, b in enumerate(n.blocks, 1) if b.tf]
    contents = ""
    if len(heads) >= 3:
        links = " · ".join(f'<a href="#block-{i}">{esc(tf)}</a>' for i, tf in heads)
        contents = f'<p class="caption note-contents">Contents: {links}</p>'
    lead = f'<div class="note-takeaway">{esc(n.takeaway)}</div>' if n.takeaway else ""
    old = (f'<p class="muted">Marked outdated on {n.outdated:%d.%m.%Y}</p>'
           if n.outdated else "")
    # every piece is a date, a count or markup built here, so nothing is escaped twice
    facts = [f"{n.day:%d.%m.%Y}"]
    if examples:
        facts.append(str(note_pairs(examples)))
    facts_line = " · ".join(facts + [examples_line(j, examples)])
    pin = ("unpin", "Unpin") if n.pinned else ("pin", "Pin")
    ask_delete = confirm_ask(f"Delete note {n.id}? The folder moves to .trash.")
    dated = ("still-true", "Still true") if n.outdated else ("outdated", "Mark outdated")
    buttons = (f'<a class="btn" href="/note/{U(n.id)}/edit">Edit</a>'
               + "".join(f'<form method="post" action="/note/{U(n.id)}/{route}" '
                         f'style="display:inline"><button class="btn">{word}</button></form>'
                         for route, word in (pin, dated))
               + f'<form method="post" action="/note/{U(n.id)}/delete" '
               f'style="display:inline" onsubmit="{ask_delete}">'
               f'<button class="btn danger">Delete</button></form>')
    body = (f'<div class="card"><h2>{esc(n.title)}</h2>'
            f'<p class="caption">{facts_line}</p>{old}{lead}{contents}{text}</div>'
            f'<div class="card"><h2>Examples</h2>{table}{example_picker(j, n)}</div>')
    return page(n.title, body, "notes", buttons)


def note_block_inside(n, heading="", text="", existing=(), base=None):
    """A block of the note form: the same fields as an analysis block of a
    plan, under the names the plan's reader knows, with a heading of the
    owner's own in place of the timeframe."""
    old = [shot_in_zone(base, s, f"have_idea-{n}") for s in existing]
    return f"""<div class="fields"><div class="field"><label>heading</label>
<input type="text" name="idea_tf_{n}" value="{esc(heading)}" placeholder="optional" style="width:300px"></div></div>
<label style="margin-top:8px">text</label>
<textarea name="idea_text_{n}" style="min-height:120px">{esc(text)}</textarea>
{dropzone(f"idea-{n}", "click here and press Ctrl+V, drag a picture in or choose a file", old)}"""


# The examples of the form: a list of every trade, and the ones picked stand
# as rows above it, each with a hidden field that is what the server reads.
# Picking hides the option, Remove shows it again, so a trade is offered once.
EXAMPLES_SCRIPT = """
function add_example(id, label){
  const rows = document.getElementById('examples');
  if ([...rows.querySelectorAll('input')].some(i => i.value === id)) return;
  const sel = document.getElementById('example-pick');
  const opt = [...sel.options].find(o => o.value === id);
  // hidden alone is not enough: some browsers still list a hidden option
  if (opt) { opt.hidden = true; opt.disabled = true; }
  const row = document.createElement('div');
  row.className = 'example';
  row.innerHTML = '<input type="hidden" name="trade"><span></span>' +
    '<button type="button" class="btn" title="the trade stays in the journal, ' +
    'it only leaves this note">Remove</button>';
  row.querySelector('input').value = id;
  row.querySelector('span').textContent = label;
  row.querySelector('button').addEventListener('click', () => {
    if (opt) { opt.hidden = false; opt.disabled = false; }
    row.remove();
  });
  rows.appendChild(row);
}
function pick_example(sel){
  const opt = sel.options[sel.selectedIndex];
  if (!opt || !opt.value) return;
  add_example(opt.value, opt.textContent);
  sel.value = '';
}
"""


def examples_block(j, n=None):
    """The examples card of the note form."""
    options = "".join(f'<option value="{esc(t.id)}">{esc(example_label(t))}</option>'
                      for t in reversed(j.trades))
    picked = "".join(f"add_example({js(t.id)}, {js(example_label(t))});"
                     for t in (note_examples(j, n) if n is not None else []))
    # a trade in the trash is no row to pick or remove, but the note still
    # names it, and the form sends it back as it came
    gone = "".join(f'<input type="hidden" name="trade" value="{esc(tid)}">'
                   for tid in (n.trades if n is not None else [])
                   if tid not in {t.id for t in j.trades})
    return (f'<div class="card"><h2>Examples</h2>'
            f'<div id="examples">{gone}</div>'
            f'<select id="example-pick" onchange="pick_example(this)" '
            f'style="width:100%;max-width:420px;margin-top:8px">'
            f'<option value="">add a trade of the journal</option>{options}</select>'
            f'<p class="caption">The trades that show what the note says. A row '
            f'of the note page opens the trade, and the trade leads back here.</p>'
            f'</div><script>{EXAMPLES_SCRIPT}{picked}</script>')


def note_form(n=None, token=""):
    """One form for writing a note and for editing it: the blocks, and the
    trades that show them."""
    editing = n is not None
    today = journal().now().strftime("%Y-%m-%d")
    base = note_shots_base(n.id) if editing else None
    action = f"/note/{U(n.id)}/edit" if editing else "/note/new"
    if editing and n.blocks:
        blocks = "".join('<div class="form-block card">'
                         + note_block_inside(i, b.tf, b.text, b.images, base)
                         + "</div>" for i, b in enumerate(n.blocks, 1))
        count = len(n.blocks)
    else:
        blocks = '<div class="form-block card">' + note_block_inside(1) + "</div>"
        count = 1
    return f"""<form method="post" action="{action}">
<input type="hidden" name="token" value="{esc(token)}">
{held_field(store.note_dir(ROOT, n.id)) if editing else ""}
<input type="hidden" name="blocks" value="{count}">
<div class="card"><h2>{"Edit note" if editing else "New note"}</h2>
<div class="fields">
<div class="field"><label>title</label>
<input type="text" name="title" value="{esc(n.title) if editing else ""}"
 placeholder="what the note is about" style="width:360px" required></div>
<div class="field"><label>date</label>
<input type="date" name="date" required
 value="{f"{n.day:%Y-%m-%d}" if editing else today}"
 onclick="this.showPicker && this.showPicker()"></div>
</div>
<div class="field" style="margin-top:12px"><label>takeaway</label>
<textarea name="takeaway" rows="2" style="min-height:54px;max-width:560px"
 placeholder="what to remember, in a line or two">{esc(n.takeaway) if editing else ""}</textarea></div>
</div>
<div id="blocks">{blocks}</div>
<template id="block-template">{note_block_inside("__N__")}</template>
<p><button type="button" class="btn" onclick="add_block()">+ block</button>
<span class="caption" style="margin-left:8px">another heading, text and screenshots</span></p>
{examples_block(journal(), n)}
<div class="actions"><button class="btn primary">{"Save" if editing else "Write the note"}</button>
<a class="btn" href="{f"/note/{U(n.id)}" if editing else "/notes"}">Cancel</a></div>
</form>
<script>{FORM_SCRIPT}</script>
<script>document.body.dataset.token = {js(token)};
init_zones();</script>"""


def examples_from_form(data, held=()):
    """The trades the form picked, in its order, each once, only the ones the
    journal has and the ones the note already named: a trade in the trash is
    drawn as a kept hidden field, and a note saved without it would forget it
    for good, Restore or no Restore."""
    known = {t.id for t in journal().trades} | set(held)
    picked = []
    for tid in data.get("trade", []):
        tid = tid.strip()
        if tid in known and tid not in picked:
            picked.append(tid)
    return picked


def note_fields(n, data):
    n.title = one(data, "title")
    n.day = sane_year(datetime.strptime(one(data, "date"), "%Y-%m-%d"), "date")
    # a header holds one line; pinned and outdated are not in the form, so a
    # save leaves them as they stand (invariant 14)
    if "takeaway" in data:
        n.takeaway = " ".join(one(data, "takeaway").split())
    n.trades = examples_from_form(data, n.trades)
    return n


def write_note(n, data, editing):
    """The blocks of the form, their pictures and the examples, written into
    the note. The form shows every zone the note has, so the shots folder is
    rewritten whole from it, as a plan's is."""
    token = one(data, "token")
    note_fields(n, data)
    n.check()
    folder = store.note_dir(ROOT, n.id)
    zones, n.blocks = plan_blocks(data, folder, token, n if editing else None)
    names = apply_shots(folder, zones)
    for i, block in enumerate(n.blocks, 1):
        block.images = names.get(f"idea-{i}", [])
    store.save_note(ROOT, n)
    drop_draft(token)
    return n


def create_note(data):
    day = datetime.strptime(one(data, "date"), "%Y-%m-%d")
    n = Note(id=store.new_note_id(ROOT, day, one(data, "title")))
    return write_note(n, data, editing=False)


def edit_note(n, data):
    return write_note(n, data, editing=True)


def attach_example(n, data):
    trade_id = one(data, "trade")
    if not any(t.id == trade_id for t in journal().trades):
        raise RecordError("no such trade")
    if trade_id in n.trades:
        return "That trade is here already"
    n.trades.append(trade_id)
    store.save_note(ROOT, n)
    return "Example added"


def pin_note(n, pinned):
    n.pinned = pinned
    store.save_note(ROOT, n)
    return "Note pinned" if pinned else "Note unpinned"


def mark_outdated(n, outdated):
    """The day it was marked is kept, so the page can say since when; the
    note stays in the journal and in Search."""
    n.outdated = journal().now().replace(hour=0, minute=0, second=0,
                                         microsecond=0) if outdated else None
    store.save_note(ROOT, n)
    return "Marked outdated" if outdated else "Marked as still true"


def detach_example(n, data):
    trade_id = one(data, "trade")
    if trade_id not in n.trades:
        raise RecordError("that trade is not an example of this note")
    n.trades.remove(trade_id)
    store.save_note(ROOT, n)
    return "Example removed"


# --- playbooks -------------------------------------------------------------
# The standing rules of a way of trading, as a record. Written once, revised
# by version, and picked in the form of a trade later on.

def playbook_label(p):
    return p.name or p.id


def playbook_title(playbook_id):
    """The name of a playbook for a link. One deleted later leaves its id."""
    if not store.safe_dir_name(playbook_id):
        return playbook_id
    try:
        return playbook_label(store.load_playbook(ROOT, playbook_id))
    except (OSError, ValueError):
        return playbook_id


def status_chip(p):
    return f'<span class="chip {esc(p.status)}">{esc(p.status)}</span>'


def playbook_meta(p):
    """Version, first counted day and styles in one dim line."""
    bits = []
    if p.version:
        bits.append(f"version <b>{esc(p.version)}</b>")
    if p.since:
        bits.append(f"counts from <b>{p.since:%d.%m.%Y}</b>")
    if p.styles:
        bits.append("styles <b>" + esc(", ".join(p.styles)) + "</b>")
    return f'<p class="pb-meta">{" · ".join(bits)}</p>' if bits else ""


def block_bar(p, done):
    """How far the current block of trades has come: `done` of `p.block`.
    Nothing when the playbook has no block."""
    if not p.block:
        return ""
    within = done % p.block if done < p.block or done % p.block else p.block
    number = done // p.block + (1 if done % p.block or not done else 0)
    width = 100 * within / p.block
    total = (f' · <b>{done}</b> trades in all, next review at <b>{number * p.block}</b>'
             if done > p.block else "")
    return (f'<p class="pb-meta">block {number}: <b>{within} / {p.block}</b> trades{total}</p>'
            f'<div class="block-bar"><i style="width:{width:.0f}%"></i></div>')


def rules_list(rules):
    return ('<ol class="rules">' + "".join(
        f'<li><span class="n">{r.number}</span><span>{esc(r.text)}'
        + (f'<span class="detail">{esc(r.detail)}</span>' if r.detail else "")
        + '</span></li>' for r in rules) + '</ol>')


def playbook_rules(p):
    """The setups and the filters as they will be ticked in the trade form."""
    out = ""
    for s in p.setups:
        about = (f'<p class="about">{inline(" ".join(s.text.split()))}</p>'
                 if s.text.strip() else "")
        out += (f'<div class="setup">{f"<h3>{esc(s.name)}</h3>" if s.name else ""}'
                f'{about}{rules_list(s.rules)}</div>')
    if p.filters:
        out += (f'<div class="setup"><h3>Filters</h3>'
                f'<p class="about">Checked whatever the setup.</p>'
                f'{rules_list(p.filters)}</div>')
    if p.management:
        out += (f'<div class="setup"><h3>Management</h3>'
                f'<p class="about">Checked when the trade is closed.</p>'
                f'{rules_list(p.management)}</div>')
    return out or '<p class="muted">No rules written yet.</p>'


def paragraphs(text):
    """Prose from a file, where a line break is just where the line was
    wrapped: paragraphs are cut at blank lines, a `### ` line is a heading,
    lines starting with `- ` make a list."""
    out = []
    for chunk in re.split(r"\n\s*\n", text.strip()):
        lines = [x.strip() for x in chunk.split("\n") if x.strip()]
        if not lines:
            continue
        if all(x.startswith(("- ", "* ")) for x in lines):
            out.append("<ul>" + "".join(f"<li>{inline(x[2:])}</li>" for x in lines) + "</ul>")
        elif lines[0].startswith("### ") and len(lines) == 1:
            out.append(f"<h3>{esc(lines[0][4:])}</h3>")
        else:
            out.append(f"<p>{inline(' '.join(lines))}</p>")
    return "".join(out)


def playbooks_page():
    problems = []
    books = store.all_playbooks(ROOT, problems)
    right = '<a class="btn primary" href="/playbook/new">+ Playbook</a>'
    if not books:
        body = ('<div class="card"><h2>Playbooks</h2>'
                '<p class="pb-text">A playbook is one way of trading written '
                'down as rules: what has to be true before a trade is opened. '
                'When a trade is opened, the playbook is picked in its form and '
                'the rules are ticked one by one. A rule left unticked stays '
                'with the trade, and the statistics then say what every rule '
                'is worth in R.</p>'
                '<p class="muted">No playbooks yet. The button above writes '
                'the first one: the rules, a line each.</p></div>')
        return page("Playbooks", body, "playbooks", right, problems)
    j = journal()
    rows = ""
    for p in books:
        href = f"/playbook/{U(p.id)}"
        trades = playbook_trades(j, p.id)
        s = stats.summary(j, trades)
        running = [t for t in trades if t.is_open]
        closed = [t for t in trades if not t.is_open]
        cells = [(esc(playbook_label(p)), ""), (status_chip(p), ""),
                 (esc(p.version) or "-", "num"),
                 (esc(", ".join(p.styles)) or "-", ""),
                 (str(len(p.rules)), "num"),
                 (str(len(trades)), "num"),
                 (trades_breakdown(j, closed, running), ""),
                 ((f"{len(trades)} / {p.block}"
                   + (' <span class="over">review due</span>'
                      if stats.review_due(p, len(trades)) else ""))
                  if p.block else "-", "num"),
                 ("-" if not s.trades else f"{s.sum_r:+.2f}",
                  f"num {sum_class(s.sum_r)}"),
                 ("-" if not s.trades else f"{s.average_r:+.2f}", "num"),
                 (clean_cell(stats.compliance(trades))[len('<td class="num">'):-5], "num"),
                 (f"{p.since:%d.%m.%Y}" if p.since else "-", "")]
        rows += ("<tr>" + "".join(link_cell(href, inner, cls)
                                  for inner, cls in cells) + "</tr>")
    body = (f'<div class="card"><h2>Playbooks</h2>'
            f'<div class="scroll"><table><thead><tr><th>name</th><th>status</th>'
            f'<th class="num">version</th><th>styles</th><th class="num">rules</th>'
            f'<th class="num">trades</th><th></th><th class="num">block</th>'
            f'<th class="num">Σ R</th><th class="num">EV</th><th class="num">clean</th>'
            f'<th>counts from</th></tr></thead>'
            f'<tbody>{rows}</tbody></table></div>'
            f'<p class="caption">A playbook is picked in the form of a trade, '
            f'and its rules are ticked there. A rule left unticked stays with '
            f'the trade, so that the statistics can say what the rule is worth. '
            f'The coloured figures beside a count are won, lost, break-even and '
            f'the positions still open, in blue.</p></div>')
    return page("Playbooks", body, "playbooks", right, problems)


def playbook_trades(j, playbook_id):
    """Every trade opened under the playbook, whatever the version."""
    return [t for t in j.trades if t.playbook == playbook_id]


def playbook_trades_card(j, trades):
    if not trades:
        return ('<div class="card"><h2>Trades of this playbook</h2>'
                '<p class="muted">No trade has been opened under it yet. The '
                'playbook is picked in the form of a trade.</p></div>')
    rows = "".join(trade_row(j, t) for t in
                   sorted(trades, key=lambda t: t.opened, reverse=True))
    return (f'<div class="card"><h2>Trades of this playbook</h2>'
            f'<div class="scroll"><table>{trades_head(j)}'
            f'<tbody>{rows}</tbody></table></div>'
            f'<p class="caption">{esc(plan_result(j, trades))}</p></div>')


def thin_title(s):
    """The hover text of a grey winrate, which says why it is grey."""
    return (f' title="{esc(thin_reason(s))}"' if s.thin and s.decided else "")


def thin_reason(s):
    trades = "trade" if s.decided == 1 else "trades"
    return (f"{s.decided} {trades} won or lost, fewer than {stats.THIN}: too few "
            f"to read as a rate. Break-even trades are not counted")


def figures_head():
    return ('<th class="num">trades</th><th class="num">WR</th>'
            '<th class="num">Σ R</th><th class="num">EV</th>')


def figures_cells(s):
    """The four figures every table shares.

    A winrate worked out from fewer than five decided trades stands in grey:
    one trade is 100% or nothing, and a row like that beside a row of twenty
    has nothing to tell them apart otherwise. A selection with nothing decided
    in it gets a hyphen and not 0.0%, which would read as a run of losses."""
    wr = f"{s.wr:.1f}%" if s.decided else "-"
    return (f'<td class="num">{s.trades}</td>'
            f'<td class="num{" muted" if s.thin else ""}"{thin_title(s)}>{wr}</td>'
            f'<td class="num {sum_class(s.sum_r)}">{s.sum_r:+.2f}</td>'
            f'<td class="num">{s.average_r:+.2f}</td>')


def clean_cell(c):
    """The share of ticked trades that met every rule, '-' when none was
    ticked, and the count of unticked ones in grey after it."""
    share = "-" if c.clean_share is None else f"{c.clean_share:.0f}%"
    tail = (f' <span class="muted">({c.unticked} not ticked)</span>'
            if c.unticked else "")
    return f'<td class="num">{share}{tail}</td>'


def held_cell(c):
    """The share of closed trades that held every management rule."""
    share = "-" if c.held_share is None else f"{c.held_share:.0f}%"
    tail = (f' <span class="muted">({c.held_unticked} not ticked)</span>'
            if c.held_unticked and c.held_ticked else "")
    return f'<td class="num">{share}{tail}</td>'


def compliance_line(c):
    """One line in words: how many went through the checklists and how."""
    bits = []
    if c.ticked:
        bits.append(f"at the entry <b>{c.clean}</b> met every rule, <b>{c.deviated}</b> broke one or more")
    if c.unticked:
        bits.append(f"<b>{c.unticked}</b> not ticked")
    if c.held_ticked:
        bits.append(f"held to the end <b>{c.held}</b>, broke a management rule <b>{c.held_broken}</b>")
    return f'<p class="pb-meta">{" · ".join(bits)}</p>' if bits else ""


def setups_card(j, p, trades):
    rows = stats.by_setup(j, trades)
    if len(rows) < 2 and not (rows and rows[0][0] != "-"):
        return ""
    body = "".join(
        f'<tr><td>{esc(name)}</td>{figures_cells(s)}{clean_cell(c)}{held_cell(c)}</tr>'
        for name, s, c in rows)
    return (f'<div class="card"><h2>By setup</h2><table><thead><tr><th></th>'
            f'{figures_head()}<th class="num">clean</th><th class="num">held</th>'
            f'</tr></thead><tbody>{body}</tbody></table>'
            f'<p class="caption">Closed trades. Clean is the share of ticked '
            f'trades that met every rule at the entry; held, the share that '
            f'kept every management rule to the close.</p></div>')


def rule_costs_card(j, p, trades):
    """What each rule cost, against the trades that met every rule."""
    same = [t for t in trades if t.playbook_version == p.version]
    rows, clean = stats.rule_costs(j, same, p.rules)
    if not any(n for _, n, _ in rows) and not clean.trades:
        return ""
    body = "".join(
        f'<tr><td><span class="n muted">{r.number}</span> {esc(r.text)}</td>'
        f'<td class="num">{n}</td>'
        f'<td class="num {sum_class(s.sum_r)}">{s.sum_r:+.2f}</td>'
        f'<td class="num">{s.average_r:+.2f}</td></tr>'
        for r, n, s in rows if n)
    versus = (f'<tr class="total"><td>kept every rule</td>'
              f'<td class="num">{clean.trades}</td>'
              f'<td class="num {sum_class(clean.sum_r)}">{clean.sum_r:+.2f}</td>'
              f'<td class="num">{clean.average_r:+.2f}</td></tr>')
    given = ""
    for r in p.rules:
        told = [(t, t.reasons[r.number]) for t in same if r.number in t.reasons]
        if told:
            items = "".join(
                f'<li><a href="/trade/{U(t.id)}">{t.opened:%d.%m.%Y}</a> {esc(why)}</li>'
                for t, why in sorted(told, key=lambda x: x[0].opened, reverse=True))
            given += (f'<div class="reasons"><b>{r.number}</b> {esc(r.text)}'
                      f'<ul>{items}</ul></div>')
    if given:
        given = (f'<details class="fold" style="margin-top:12px"><summary>Reasons given '
                 f'<span class="caption">what stood behind each rule not met, in the '
                 f'trader\'s words</span></summary>{given}</details>')
    return (f'<div class="card"><h2>What a rule costs</h2><table><thead><tr>'
            f'<th>rule not met</th><th class="num">trades</th>'
            f'<th class="num">Σ R</th><th class="num">EV</th></tr></thead>'
            f'<tbody>{body}{versus}</tbody></table>{given}'
            f'<p class="caption">Ticked trades of version {esc(p.version)}, the '
            f'entry rules and the management rules in one table. A trade that '
            f'broke several rules stands in each of their rows; Σ R and EV are '
            f'over the closed ones. The last row is the measure: what the trades '
            f'that kept every rule, at the entry and to the close, brought.</p></div>')


def playbook_page(playbook_id):
    if not store.safe_dir_name(playbook_id):
        return None
    problems = []
    p = store.load_playbook(ROOT, playbook_id, problems)
    if p is None:
        return broken_record(problems, "playbooks", "/playbooks")
    j = journal()
    trades = playbook_trades(j, p.id)
    intro = paragraphs(p.intro)
    s = stats.summary(j, trades)
    figures = ""
    if s.trades:
        figures = (f'<p class="pb-meta">closed <b>{s.trades}</b>'
                   + (f' · WR <b>{s.wr:.0f}%</b>' if s.decided else "")
                   + f' · Σ R <b class="{sum_class(s.sum_r)}">{s.sum_r:+.2f}</b>'
                   f' · EV <b>{s.average_r:+.2f}</b> · {amount(j, s.sum_pnl, signed=True)}</p>')
    head = (f'<div class="card"><div class="card-head">'
            f'<h1 class="pb-name">{esc(playbook_label(p))}</h1>{status_chip(p)}'
            f'</div>{playbook_meta(p)}{block_bar(p, len(trades))}'
            f'{block_notice(p, len(trades))}{figures}'
            f'{compliance_line(stats.compliance(trades))}'
            + (f'<div class="pb-intro">{intro}</div>' if intro else "")
            + '</div>')
    rules = f'<div class="card"><h2>Rules</h2>{playbook_rules(p)}</div>'
    limits = ""
    if p.limits:
        items = "".join(f'<div>{esc(label)}<b>{esc(value)}</b></div>'
                        for label, value in limit_lines(p))
        limits = f'<div class="card"><h2>Limits</h2><div class="limits">{items}</div></div>'
    rest = "".join(
        f'<div class="card"><h2>{esc(heading)}</h2>'
        f'<div class="pb-text">{paragraphs(text)}</div></div>'
        for heading, text in p.sections)
    base = playbook_shots_base(p.id)
    token = new_token()
    entries = (f'<div class="shots">{with_shots(p.review, base)}</div>'
               if p.review.strip() else
               '<p class="muted">No review yet. A block is reviewed here: what '
               'the trades said, what changes for the next block, with the '
               'charts that show it.</p>')
    review_form = (f'<form method="post" action="/playbook/{U(p.id)}/review" '
                   f'style="margin-top:12px">'
                   f'<input type="hidden" name="token" value="{esc(token)}">'
                   f'<label>add a review</label>'
                   f'<textarea name="review" placeholder="the block in a few '
                   f'lines: what held, what leaked, what the next version changes" '
                   f'required></textarea>'
                   f'{dropzone("review", "click here and press Ctrl+V, drag a picture in or choose a file")}'
                   f'<div class="actions"><button class="btn">Add</button></div>'
                   f'</form>')
    review = (f'<div class="card"><h2>Review</h2>{entries}{review_form}</div>'
              f'<script>{FORM_SCRIPT}</script>'
              f'<script>document.body.dataset.token = {js(token)};'
              f'init_zones();</script>')
    kept = store.playbook_versions(ROOT, p.id)
    versions = ""
    if kept:
        items = "".join(
            f'<li><a href="/playbook/{U(p.id)}/version/{U(v)}">{esc(v)}</a></li>'
            for v in kept)
        versions = (f'<div class="card"><h2>Earlier versions</h2>'
                    f'<ul class="versions">{items}</ul>'
                    f'<p class="caption">The rules as they were before each '
                    f'revision. A trade opened under one of them is shown these, '
                    f'not the current ones.</p></div>')
    ask_delete = confirm_ask(f"Delete playbook {p.id}? The folder moves to .trash.")
    buttons = (f'<a class="btn" href="/playbook/{U(p.id)}/edit">Edit</a>'
               f'<form method="post" action="/playbook/{U(p.id)}/delete" '
               f'style="display:inline" onsubmit="{ask_delete}">'
               f'<button class="btn danger">Delete</button></form>')
    return page(playbook_label(p),
                head + setups_card(j, p, trades) + rule_costs_card(j, p, trades)
                + rules + limits + rest + playbook_trades_card(j, trades)
                + review + versions,
                "playbooks", buttons)


def playbook_version_page(playbook_id, label):
    """One frozen version, read only."""
    if not (store.safe_dir_name(playbook_id) and store.safe_dir_name(label)):
        return None
    problems = []
    p = store.load_playbook_version(ROOT, playbook_id, label, problems)
    if p is None:
        return broken_record(problems, "playbooks", f"/playbook/{U(playbook_id)}")
    head = (f'<div class="card"><div class="card-head">'
            f'<h1 class="pb-name">{esc(playbook_label(p))}</h1>'
            f'<span class="chip retired">version {esc(p.version or label)}, kept</span>'
            f'</div>{playbook_meta(p)}'
            f'<p class="caption">An earlier version. '
            f'<a href="/playbook/{U(playbook_id)}">The current one</a> is what '
            f'the trade form offers.</p></div>')
    rules = f'<div class="card"><h2>Rules</h2>{playbook_rules(p)}</div>'
    return page(f"{playbook_label(p)} {label}", head + rules, "playbooks")


# --- the playbook form -------------------------------------------------------
# Rules are typed a line each into one field per setup; that is faster than a
# field per rule, and it is the shape the file has anyway.

def rule_pairs(data, name):
    """The rule rows of a field -> [(few words, whole rule)]. A box or a dash
    in front is allowed, so that a rule pasted from the file reads the same;
    a line break inside becomes a space, a rule is one line in the file. A
    row with the words empty and the rule written takes the rule as its
    words; a row with nothing is dropped."""
    shorts = data.get(name, [])
    details = data.get(name + "_detail", [])
    details += [""] * (len(shorts) - len(details))

    def few_words(text):
        text = text.replace("**", "")       # the file marks the few words in bold
        return " ".join(re.sub(r"^\s*[-*]?\s*(\[[ xX]?\])?\s*", "", text).split())
    out = []
    for short, detail in zip(shorts, details):
        short, detail = few_words(short), " ".join(detail.split())
        if not short.strip("* ") and detail:
            short, detail = few_words(detail), ""
        # beside a detail the file wraps the words in ** and a star left at an
        # end of them would join the pair and be read as part of the markup on
        # the next load; words alone are written bare and keep their star
        if detail:
            short = short.strip("*").strip()
        if short:
            out.append((short, detail))
    return out


def rule_rows(name, rules):
    """A row per rule, numbered in the margin as on the page: the few words
    the checklist will show, then the whole rule. The numbers are put right
    by the script, through the whole form, once a rule is added or taken
    away. A row with nothing in it is dropped when the form is read."""
    rows = "".join(
        f'<div class="rule-row"><span class="n"></span>'
        f'<textarea name="{name}" rows="1" class="short" placeholder="in a few words">{esc(r.text)}</textarea>'
        f'<textarea name="{name}_detail" rows="1" placeholder="the whole rule, if the words need it">{esc(r.detail)}</textarea>'
        f'<button type="button" class="x" title="remove the rule" '
        f'onclick="drop_rule(this)">&times;</button></div>'
        for r in (rules or [Rule(0, "")]))
    return (f'<div class="rules-edit" data-name="{name}">{rows}'
            f'<button type="button" class="btn small" onclick="add_rule(this)">+ rule</button>'
            f'</div>')


def setup_form_block(n, name="", about="", rules=()):
    return f"""<div class="setup-form" data-n="{n}">
<div class="fields">
<div class="field"><label>setup</label>
<input type="text" name="setup_name_{n}" value="{esc(name)}" placeholder="A: reaction at a higher level" style="width:300px"></div>
<div class="field" style="flex:1;min-width:260px"><label>what it is</label>
<input type="text" name="setup_about_{n}" value="{esc(about)}" placeholder="a line on the idea behind it" style="width:100%"></div>
</div>
<label>rules: a few words for the checklist, then the whole rule</label>
{rule_rows(f"setup_rule_{n}", list(rules))}
</div>"""


def limit_row(what="", value=""):
    """One limit of the form: its kind from the list, or "other" with a name
    of its own, and the value."""
    kinds = {key for key, _, _ in LIMITS}
    other = bool(what) and what not in kinds
    options = "".join(
        f'<option value="{esc(key)}"{" selected" if key == what else ""}>{esc(label)}'
        f'{" (" + esc(unit) + ")" if unit else ""}</option>' for key, label, unit in LIMITS)
    options += f'<option value="other"{" selected" if other else ""}>other</option>'
    return (f'<div class="limit-row">'
            f'<select name="limit_kind" onchange="pick_limit_kind(this)">{options}</select>'
            f'<input type="text" name="limit_name" value="{esc(what if other else "")}" '
            f'placeholder="what is capped"{"" if other else " hidden"}>'
            f'<input type="text" name="limit_value" value="{esc(value)}" '
            f'placeholder="value" style="width:110px">'
            f'<button type="button" class="x" title="remove the limit" '
            f'onclick="drop_limit(this)">&times;</button></div>')


def limit_rows(p):
    rows = "".join(limit_row(what, value) for what, value in p.limits)
    return (f'<div class="limits-edit" id="limits">{rows}'
            f'<template id="limit-template">{limit_row()}</template>'
            f'<button type="button" class="btn small" onclick="add_limit()">+ limit</button>'
            f'</div>')


def limit_lines(p):
    """The limits for the page: a known one with its label and unit, another
    as written."""
    names = {key: (label, unit) for key, label, unit in LIMITS}
    out = []
    for what, value in p.limits:
        if what in names:
            label, unit = names[what]
            typed = value.lower().endswith(unit.lower())     # "3R", not "3R R"
            out.append((label, value if typed else f"{value} {unit}".strip()))
        else:
            out.append((what, value))
    return out


def notes_text(p):
    """The free sections back into one field: a `## heading` line starts each."""
    if len(p.sections) == 1 and p.sections[0][0] == "Notes":
        return p.sections[0][1]
    return "\n\n".join(f"## {h}\n\n{t}" for h, t in p.sections)


def playbook_form(p=None, token="", notice=""):
    editing = p is not None and p.id
    p = p or Playbook(id="", status="experiment", version="1.0", since=journal().now())
    styles = "".join(
        f'<label class="caption opt">'
        f'<input type="checkbox" name="styles" value="{esc(v)}"'
        f'{" checked" if v in p.styles else ""}> {esc(v)}</label>'
        for v in offered("styles", *p.styles))
    setups = "".join(
        setup_form_block(i, x.name, x.text, x.rules)
        for i, x in enumerate(p.setups, 1)) or setup_form_block(1)
    action = f"/playbook/{U(p.id)}/edit" if editing else "/playbook/new"
    warn = f'<div class="notice">{notice}</div>' if notice else ""
    # the entries already written are edited as they are written, pictures in
    # their places, the way the updates of a plan are: the zone sends back what
    # the text still shows. A new entry is added from the playbook page.
    review_card = ""
    if editing and p.review.strip():
        base = playbook_shots_base(p.id)
        review_card = f"""<div class="card"><h2>Review</h2>
<textarea name="review">{esc(p.review)}</textarea>
{dropzone("review", "screenshots of the review, Ctrl+V here",
          [shot_in_zone(base, src, "have_review")
           for src in conclusion_images(p.review)], fixed=True)}
<p class="caption">Each entry starts with its date in bold, <code>**dd.mm.yyyy**:</code>,
and one entry is counted for each block reviewed. A slip is put right here;
a new entry is added on the playbook page.</p>
</div>
"""
    return f"""{warn}<form method="post" action="{action}">
<input type="hidden" name="token" value="{esc(token)}">
{held_field(store.playbook_dir(ROOT, p.id)) if editing else ""}
<input type="hidden" name="setups" value="{max(1, len(p.setups))}" id="setups-count">
<div class="card"><h2>{"Edit playbook" if editing else "New playbook"}</h2>
<div class="fields">
<div class="field"><label>name</label>
<input type="text" name="name" value="{esc(p.name)}" placeholder="Pullback" style="width:200px" required></div>
<div class="field"><label>status</label>
{select("status", PLAYBOOK_STATUSES, p.status)}</div>
<div class="field"><label>version</label>
<input type="text" name="version" value="{esc(p.version)}" style="width:70px" required></div>
<div class="field"><label>counts from</label>
<input type="date" name="since" value="{f"{p.since:%Y-%m-%d}" if p.since else ""}"
 onclick="this.showPicker && this.showPicker()"></div>
<div class="field"><label>block, trades</label>
<input type="number" name="block" min="1" step="1" style="width:80px"
 value="{p.block or ""}" placeholder="40"></div>
</div>
<p class="caption" style="margin:8px 0 0">styles: {styles}</p>
<p class="caption">Experiment while the sample is being built, active once the
rules are trusted, retired when they are not offered any more. The block is
how many trades make one review; leave it empty if the rules are not reviewed
by blocks.</p>
<label style="margin-top:12px">what the playbook is</label>
<textarea name="intro" placeholder="a few lines: the idea behind the rules, and when they were written">{esc(p.intro)}</textarea>
</div>
<div class="card"><h2>Setups</h2>
<p class="caption" style="margin:0 0 12px">One way of entering per setup, with the
rules that have to be true for it. A playbook with one way of entering leaves
the setup name empty.</p>
<div id="setups">{setups}</div>
<template id="setup-template">{setup_form_block("__N__")}</template>
<p><button type="button" class="btn" onclick="add_setup()">+ setup</button></p>
</div>
<div class="card"><h2>Filters</h2>
<p class="caption" style="margin:0 0 8px">Checked before every trade, whatever the setup.</p>
{rule_rows("filter", p.filters)}
</div>
<div class="card"><h2>Management</h2>
<p class="caption" style="margin:0 0 8px">How the position is held: ticked when
the trade is closed, not when it is opened. Three to five is a list that gets
ticked; ten is one that gets skipped.</p>
{rule_rows("management", p.management)}
</div>
<div class="card"><h2>Limits</h2>
<p class="caption" style="margin:0 0 8px">What the playbook caps. A value is a
plain number, the unit is in the label, the loss per week is positive. The
first five kinds are counted above the checklist of a new trade; the longest
hold, the least RR and "other" are shown as written.</p>
{limit_rows(p)}
</div>
<div class="card"><h2>Notes</h2>
<textarea name="notes" placeholder="anything else: the markets, the math, what is still being decided">{esc(notes_text(p))}</textarea>
<p class="caption">Free text. A line starting with <code>## </code> begins a
section of its own on the page.</p>
</div>
{review_card}<div class="actions"><button class="btn primary">{"Save" if editing else "Write the playbook"}</button>
<a class="btn" href="{f"/playbook/{U(p.id)}" if editing else "/playbooks"}">Cancel</a></div>
</form>
<script>{PLAYBOOK_FORM_SCRIPT}</script>{(f"<script>{FORM_SCRIPT}</script>"
f"<script>document.body.dataset.token = {js(token)};init_zones();</script>")
if review_card else ""}"""


# The rule fields: one field per rule that grows with its text, Enter adds
# the next one, the numbers in the margin run through the whole form the way
# they run through the page.
PLAYBOOK_FORM_SCRIPT = """
function grow(t){ t.style.height = 'auto'; t.style.height = t.scrollHeight + 'px'; }
function renumber(){
  let n = 1;
  document.querySelectorAll('.rule-row .n').forEach(el => { el.textContent = n++; });
}
function rule_row(name){
  const div = document.createElement('div');
  div.className = 'rule-row';
  div.innerHTML = '<span class="n"></span>'
    + '<textarea name="' + name + '" rows="1" class="short" placeholder="in a few words"></textarea>'
    + '<textarea name="' + name + '_detail" rows="1" placeholder="the whole rule, if the words need it"></textarea>'
    + '<button type="button" class="x" title="remove the rule" onclick="drop_rule(this)">&times;</button>';
  return div;
}
function add_rule(button, after){
  const box = button.closest('.rules-edit');
  const row = rule_row(box.dataset.name);
  if (after) after.insertAdjacentElement('afterend', row);
  else box.insertBefore(row, button);
  renumber();
  row.querySelector('textarea').focus();
}
function drop_rule(x){
  const box = x.closest('.rules-edit'), row = x.closest('.rule-row');
  if (box.querySelectorAll('.rule-row').length === 1)
    row.querySelectorAll('textarea').forEach(t => { t.value = ''; grow(t); });
  else row.remove();
  renumber();
}
function pick_limit_kind(sel){
  const name = sel.parentElement.querySelector('[name="limit_name"]');
  name.hidden = sel.value !== 'other';
  if (!name.hidden) name.focus();
}
function add_limit(){
  const box = document.getElementById('limits');
  box.insertBefore(document.getElementById('limit-template').content.cloneNode(true),
                   box.querySelector('.btn'));
  const rows = box.querySelectorAll('.limit-row');
  rows[rows.length - 1].querySelector('select').focus();
}
function drop_limit(x){ x.closest('.limit-row').remove(); }
function add_setup(){
  const count = document.getElementById('setups-count');
  const n = parseInt(count.value, 10) + 1;
  count.value = n;
  const html = document.getElementById('setup-template').innerHTML.replaceAll('__N__', n);
  document.getElementById('setups').insertAdjacentHTML('beforeend', html);
  renumber();
  document.querySelector(`[name="setup_name_${n}"]`).focus();
}
document.addEventListener('input', e => {
  if (e.target.matches('.rule-row textarea')) grow(e.target);
});
document.addEventListener('keydown', e => {
  if (e.key !== 'Enter' || !e.target.matches('.rule-row textarea')) return;
  e.preventDefault();
  const row = e.target.closest('.rule-row');
  add_rule(row.closest('.rules-edit').querySelector('.btn'), row);
});
renumber();
document.querySelectorAll('.rule-row textarea').forEach(grow);
"""


class PicturesGone(RecordError):
    """The form names pictures that are not where it left them; the reason
    says what to do, so the page adds nothing about pasting them again."""


class RulesChanged(ValueError):
    """The rules were rewritten under the same version number."""


def playbook_from_form(data, p):
    """The form -> the playbook, rules numbered afresh."""
    p.name = one(data, "name").strip()
    p.styles = [v for v in data.get("styles", []) if v]
    p.status = one(data, "status") or "active"
    p.version = one(data, "version").strip()
    since = one(data, "since")
    p.since = datetime.strptime(since, "%Y-%m-%d") if since else None
    block = one(data, "block").strip()
    p.block = int(block) if block else None
    p.intro = one(data, "intro").replace("\r", "").strip()
    no_reserved_heading(p.intro, "intro")
    p.setups, number = [], 1
    for n in range(1, int(one(data, "setups", "1") or 1) + 1):
        name = one(data, f"setup_name_{n}").strip()
        about = one(data, f"setup_about_{n}").replace("\r", "").strip()
        # the description is written under the setup's heading, so a heading
        # or a checkbox in it would be read back as another setup or a rule
        for line in about.split("\n"):
            bare = line.lstrip()
            if bare.startswith(("## ", "### ")) or bare == "###" or store._RULE.match(line):
                raise RecordError(f"setup {n}: what it is takes no headings or checkboxes")
        pairs = rule_pairs(data, f"setup_rule_{n}")
        if not (name or about or pairs):
            continue
        rules = [Rule(number + i, text, detail) for i, (text, detail) in enumerate(pairs)]
        number += len(rules)
        p.setups.append(Setup(name=name, text=about, rules=rules))
    p.filters = [Rule(number + i, text, detail)
                 for i, (text, detail) in enumerate(rule_pairs(data, "filter"))]
    number += len(p.filters)
    p.management = [Rule(number + i, text, detail)
                    for i, (text, detail) in enumerate(rule_pairs(data, "management"))]
    held, p.limits = p.limits, []       # what the file already says is no news
    kinds, names, values = (data.get("limit_kind", []), data.get("limit_name", []),
                            data.get("limit_value", []))
    for i, kind in enumerate(kinds):
        what = (names[i] if kind == "other" and i < len(names) else kind).strip()
        value = (values[i] if i < len(values) else "").strip()
        if what and what != "other" and value:
            # the file reads a limit as name: value, so a colon in a name moves
            # its tail into the value on the next load
            if ":" in what:
                raise RecordError(f"limit {what!r}: a name takes no colon, "
                                  f"the colon stands between the name and the value")
            # a fuse the frame cannot read would stay dark without a word
            if ((what, value) not in held and what in stats.FUSES
                    and stats._figure({what: value}, what) is None):
                raise RecordError(f"limit {what!r}: {value!r} is not a number")
            p.limits.append((what, value))
    p.sections = []
    notes = one(data, "notes").replace("\r", "").strip()
    no_reserved_heading(notes, "notes")
    if notes:
        parts = store._split_sections(notes if notes.startswith("## ")
                                      else "## Notes\n" + notes)
        p.sections = [(h, t) for h, t in parts.items() if t.strip()]
    return p


def add_review(p, data):
    """A dated entry at the end of the review, with its screenshots appended
    to the shots folder, the way an update is added to a plan: this form
    shows one zone, so the folder is never rewritten from it."""
    text = one(data, "review").replace("\r", "").strip()
    if not text:
        raise RecordError("a review without a word in it")
    if any(line.startswith("## ") for line in text.split("\n")):
        raise RecordError("a review takes no headings")
    token = one(data, "token")
    folder = store.playbook_dir(ROOT, p.id)
    shots = add_shots(folder, "review",
                      zone_sources(data, "review", folder, token)) if token else []
    entry = f"**{journal().now():%d.%m.%Y}**: {text}"
    for name in shots:
        entry += f"\n![]({name})"
    p.review = (p.review + "\n\n" + entry) if p.review.strip() else entry
    store.save_playbook(ROOT, p)
    if token:
        drop_draft(token)
    return p


def review_text(data):
    text = one(data, "review").replace("\r", "").strip()
    if any(line.startswith("## ") for line in text.split("\n")):
        raise RecordError("a review takes no headings")
    return text


def edit_review(p, data):
    """The review as the form sent it. A picture that stays keeps its file and
    its name, because a frozen version of the playbook may link to it; one
    pasted is added under the first free number; one taken off goes."""
    folder = store.playbook_dir(ROOT, p.id)
    sources = zone_sources(data, "review", folder, one(data, "token"))
    shots = os.path.normpath(os.path.join(folder, store.SHOTS)) + os.sep
    moved, fresh = {}, []
    for src in sources:
        if os.path.normpath(src).startswith(shots):
            moved[os.path.normpath(src)] = store.record_path(os.path.basename(src))
        else:
            fresh.append(src)
    on_disk = os.path.join(folder, store.SHOTS)
    if os.path.isdir(on_disk):
        for name in os.listdir(on_disk):
            full = os.path.normpath(os.path.join(on_disk, name))
            if name.startswith("review-") and full not in moved:
                store.trash_shot(ROOT, p.id, full)
                os.remove(full)
    names = add_shots(folder, "review", fresh)
    if one(data, "token"):
        drop_draft(one(data, "token"))
    # a picture whose line was deleted from the text while its thumbnail stays
    # goes to the end, as on a plan: with no link the next form would not draw
    # it, and the save after that would take it away
    return place_shots(review_text(data), list(moved.values()) + names, folder, moved)


RESERVED = ("Setups", "Conditions", "Filters", "Management", "Limits", "Review")


def no_reserved_heading(text, where):
    """A `## ` line in free text that names one of the headings the file
    gives a meaning to would replace that part on the next load."""
    for line in text.split("\n"):
        if line.startswith("## ") and line[3:].strip() in RESERVED:
            raise RecordError(f"{where}: a heading cannot be called "
                              f"{line[3:].strip()}, that name belongs to the file")
        if where == "intro" and line.startswith("## "):
            raise RecordError("the introduction takes no headings; they go in the notes")


def rules_shape(p):
    return ([(x.name, [(r.text, r.detail) for r in x.rules]) for x in p.setups],
            [(r.text, r.detail) for r in p.filters],
            [(r.text, r.detail) for r in p.management])


def create_playbook(data):
    p = playbook_from_form(data, Playbook(id=""))
    p.id = store.new_playbook_id(ROOT, p.name)
    p.check()
    store.save_playbook(ROOT, p)
    return p


def trades_under(j, playbook_id, version):
    """The trades ticked against that version of the playbook, at the entry
    or at the close. A trade tied to it later, with no ticks, holds nothing:
    there was no checklist."""
    return [t for t in j.trades
            if t.playbook == playbook_id and t.playbook_version == version
            and stats.ticked(t)]


def edit_playbook(before, data):
    """Rules rewritten under the same number would leave every trade opened
    under that number pointing at rules it was never ticked against, so once
    such trades exist a change of the rules asks for a new number, and the
    old file is kept for them. Until the first trade the rules are a draft
    and are edited freely: nothing points at them yet. A trade tied to the
    playbook without a checklist does not count as pointing."""
    p = playbook_from_form(data, Playbook(id=before.id, extra=dict(before.extra),
                                          review=before.review,
                                          filters_text=before.filters_text,
                                          limits=list(before.limits),
                                          management_text=before.management_text,
                                          limits_text=before.limits_text))
    # the review is rewritten only when the form draws it (invariant 14)
    if "review" in data:
        p.review = review_text(data)
    p.check()
    held = trades_under(journal(True), before.id, before.version)
    if held and rules_shape(p) != rules_shape(before) and p.version == before.version:
        raise RulesChanged(p)
    # a new number with the rules untouched is frozen as well: the next
    # change of the rules will have no ticked trade under the new number to
    # stop it, and the old trades would be left looking at the new rules
    if held and p.version != before.version:
        store.freeze_playbook(ROOT, before.id)
    if "review" in data:
        p.review = edit_review(p, data)
    store.save_playbook(ROOT, p)
    return p




# --- daily card ------------------------------------------------------------
# The paper Daily Report Card carried over as it is: the same fields in the same
# order. One file per day in journal/cards, next to the trades, under git.

GRADES = ["A", "B", "C", "D", "F"]
# The progress of the current focus, 1 to 10, each number with the word that
# says what it means. The words are here so that the same number stands for the
# same week in January and in June: a scale nobody wrote down drifts. 10 is a
# focus worked through, one you can retire and take the next.
PROGRESS = [(1, "not moved"),
            (2, "slipped back"),
            (3, "barely moved"),
            (4, "moved on the easy days"),
            (5, "halfway"),
            (6, "more forward than back"),
            (7, "a clear step"),
            (8, "nearly there"),
            (9, "one more week"),
            (10, "done, take a new focus")]
# how tall a section field is, as on paper: the focus needs a line, the review does not
SECTION_HEIGHT = {"focus": 46, "learned": 62, "errors": 62}


def day_from_url(text):
    try:
        day = datetime.strptime(text, "%Y-%m-%d")
    except ValueError:
        raise RecordError(f"bad date {text!r}: expected YYYY-MM-DD")
    if day.year > 9998:       # the same limit as Week.check: day + 1 must exist
        raise RecordError(f"bad date {text!r}: out of range")
    return day


def day_trades(j, day):
    """The trades the day closed: what a new card is offered."""
    return [t for t in j.trades if not t.is_open and t.closed
            and t.closed.date() == day.date()]


def day_pnl(j, day):
    """What the day gave by closed trades, offered in a new card."""
    # to the cent: the card saves what is offered, float tail and all
    return round(sum(t.pnl or 0.0 for t in day_trades(j, day)), 2)


def running_trades(j, until):
    """The trades the period held but did not close: opened before it ended
    and still in the market then.

    A swing entered on Monday and closed a fortnight later was in the market
    all that week, and the week is reviewed with it in the market. The money
    of a daily card is measured by the exit; a weekly card counts the trades
    it entered, closed later or not, see `week_opened`."""
    return [t for t in j.trades if t.opened and t.opened < until
            and (t.is_open or not t.closed or t.closed >= until)]


CLOSED_FORMS = (lambda t: f"{t.pair} {t.direction}, {t.closed:%d.%m}",
                lambda t: f"{t.pair} {t.direction}, {t.closed:%d.%m}, {t.account}",
                lambda t: f"{t.pair} {t.direction}, {t.closed:%d.%m %H:%M}, {t.account}",
                lambda t: f"{t.pair} {t.direction}, {t.closed:%d.%m}, {t.id}")
# A trade the period did not close is offered by the day it was entered, and
# says so in words: the two sets of labels cannot collide, because only these
# carry "open since".
OPEN_FORMS = (lambda t: f"{t.pair} {t.direction}, open since {t.opened:%d.%m}",
              lambda t: f"{t.pair} {t.direction}, open since {t.opened:%d.%m}, {t.account}",
              lambda t: f"{t.pair} {t.direction}, open since {t.opened:%d.%m}, {t.id}")


def _labels(trades, forms):
    def label(t):
        for form in forms:
            if sum(form(x) == form(t) for x in trades) == 1:
                return form(t)
        return forms[-1](t)
    return {t.id: label(t) for t in trades}


def trade_labels(closed, running=()):
    """How the trades of a period are offered to the assessment, by trade id.

    Pair, direction and the day of the close, which is what a reader wants to
    see. The account is added only when two trades share all three, which is
    what a trade duplicated on a second account does; the hour when they share
    the account too, and the id itself when the exits carry no hour. The label
    has to be unique or the result column would be filled from the wrong
    trade. The ones the period did not close are offered by their entry."""
    labels = _labels(list(closed), CLOSED_FORMS)
    labels.update(_labels(list(running), OPEN_FORMS))
    return labels


def outcome_of(j, t, period=None):
    """How a trade ended, as the result column of a card says it.

    One still in the market says so, and that is the whole answer for it: what
    it is worth today is a price the journal does not have. One that closed
    outside the period the card reviews carries the day it closed, so a swing
    run through this week and closed a fortnight later reads as what it made
    and when, on the card of the week it was run."""
    if t.is_open or not t.closed:
        return "open"
    r = j.r(t.id)
    text = t.result + ("" if r is None else f" {r:+.2f} R")
    if period and not (period[0] <= t.closed < period[1]):
        text += f", {t.closed:%d.%m}"
    return text


def outcomes(j, closed, running=(), period=None):
    """What the journal knows for the result column, by what the trade field
    may hold: the label the trade was offered under, and the bare pair when
    that pair was traded once in the period, because a pair alone is what
    gets typed."""
    labels = trade_labels(closed, running)
    known = {labels[t.id]: outcome_of(j, t, period)
             for t in list(closed) + list(running)}
    by_pair = {}
    for t in closed:
        by_pair.setdefault(t.pair, []).append(t)
    known.update({pair: outcome_of(j, ts[0], period)
                  for pair, ts in by_pair.items() if len(ts) == 1})
    return known


def results_by_id(j, rows, period=None):
    """The journal's answer for the rows that name a trade it still has, by
    trade id. A row that carries one is drawn from this and stores nothing:
    the result of a trade is computed, and computed again when it changes."""
    have = {t.id: t for t in j.trades}
    return {row.id: outcome_of(j, have[row.id], period)
            for row in rows if row.id and row.id in have}


# The result of a picked trade is filled in as it is picked, so that the card
# is complete on the first save. A result the owner typed is never touched; one
# the script filled follows the trade field if that is changed again.
ASSESSMENT_SCRIPT = """
document.querySelectorAll('table.assessment').forEach(table => {
  const known = Object.assign(Object.create(null), JSON.parse(table.dataset.known || '{}'));
  const ids = Object.assign(Object.create(null), JSON.parse(table.dataset.ids || '{}'));
  table.addEventListener('input', e => {
    if (e.target.name === 'assess_result') { delete e.target.dataset.auto; return; }
    if (e.target.name !== 'assess_trade') return;
    const row = e.target.closest('tr');
    const result = row.querySelector('[name=assess_result]');
    const text = e.target.value.trim();
    const hit = known[text] || known[text.toUpperCase()];
    // the line keeps the trade it was picked from, and lets it go when the
    // text is changed to something the journal does not know
    row.querySelector('[name=assess_id]').value = ids[text] || ids[text.toUpperCase()] || '';
    if (hit && (!result.value || result.dataset.auto)) {
      result.value = hit; result.dataset.auto = '1';
    }
  });
  // lines come and go on the form; an empty one is dropped when it is saved
  const body = table.tBodies[0];
  const renumber = () => [...body.rows].forEach((row, n) => {
    row.querySelector('.n').textContent = (n + 1) + '.';
  });
  const clear = row => row.querySelectorAll('input').forEach(input => {
    input.value = ''; delete input.dataset.auto;
  });
  table.addEventListener('click', e => {
    const x = e.target.closest('.x');
    if (!x) return;
    const row = x.closest('tr');
    const next = row.nextElementSibling || row.previousElementSibling || row;
    if (body.rows.length === 1) clear(row); else row.remove();
    renumber();
    window.form_changed(table);
    next.querySelector('[name=assess_trade]').focus();
  });
  const add = table.nextElementSibling;
  if (add && add.classList.contains('add-line')) add.addEventListener('click', () => {
    const row = body.rows[body.rows.length - 1].cloneNode(true);
    clear(row);
    body.appendChild(row);
    renumber();
    window.form_changed(table);
    row.querySelector('[name=assess_trade]').focus();
  });
});
"""


# A trade of the period put into a text field, at the caret: the best trade is
# written in the owner's words, and what the journal can help with is the name,
# spelled the way the assessment spells it.
PICK_SCRIPT = """
document.querySelectorAll('.pick').forEach(pick => {
  pick.addEventListener('change', () => {
    const text = pick.value.trim();
    const box = document.querySelector('textarea[name="' + pick.dataset.into + '"]');
    if (!text || !box) return;
    const at = box.selectionStart === null ? box.value.length : box.selectionStart;
    box.value = box.value.slice(0, at) + text + ' ' + box.value.slice(at);
    pick.value = '';
    box.focus();
    box.setSelectionRange(at + text.length + 1, at + text.length + 1);
  });
});
"""


def trade_picker(j, field, hint, closed, running=(), period=None):
    """The list that offers the trades of the period to a text box.

    A drop-down and not a suggestion field: the trades of a week are few, and
    a list you can open is a list you can see. It writes nothing of its own,
    what you pick is inserted into the box named by `field` at the cursor and
    the picker goes back to empty, so the text stays one text.

    Each line says how its trade ended and wears the colour of it, the way the
    front page does, so the best trade is chosen by the result and not by
    memory. What goes into the box is the label alone: the result changes
    while a trade runs, the text should not."""
    labels = trade_labels(closed, running)
    options = ""
    for t in list(closed) + list(running):
        label = labels[t.id]
        live = t.is_open or not t.closed
        # an open trade's label already says it is open
        shown = label if live else f"{label} · {outcome_of(j, t, period)}"
        options += (f'<option class="{"live" if live else result_class(t)}" '
                    f'value="{esc(label)}">{esc(shown)}</option>')
    return (f'<select class="pick" data-into="{field}" '
            f'style="width:100%;max-width:360px;margin-bottom:8px">'
            f'<option value="">{esc(hint)}</option>{options}</select>'
            f'<script>{PICK_SCRIPT}</script>')


def assessment_rows(j, k, closed, running=(), period=None):
    """The table of the paper: numbered lines of a trade, the mark it earned
    and how it ended. It offers the same trades the best trade field does,
    here as suggestions under the field and there as a drop-down.

    A card written by hand may carry more than the paper's rows, so every row
    it has is drawn; a row left empty is dropped when the form comes back. A
    row that names a trade the journal knows and has no result yet is shown
    with the journal's result, the way a new card is shown with the day's P&L:
    offered, and saved only when the card is.

    The trades the period did not close are offered too, so a swing that was
    run all week can be graded in the week it was run. Its line says "open"
    while it is open and says what it made once it closes, because the line
    keeps the trade and not the answer."""
    known = outcomes(j, closed, running, period)
    labels = trade_labels(closed, running)
    # a line for every trade of the period, however busy it was, and never
    # fewer than the few a quiet day needs; more are added on the form
    rows = max(ASSESSMENT_ROWS, len(labels), len(k.assessment))
    listed = list(k.assessment) + [Graded() for _ in range(rows)]
    ids = {label: tid for tid, label in labels.items()}
    live = results_by_id(j, k.assessment, period)
    options = "".join(f'<option value="{esc(label)}">' for label in labels.values())

    def result_of(row):
        text = row.trade.strip()
        return (row.result or live.get(row.id) or known.get(text)
                or known.get(text.upper()) or "")
    body = "".join(
        f'<tr><td class="muted n">{n}.</td>'
        f'<td><input type="text" name="assess_trade" list="assesstrades" '
        f'autocomplete="off" style="width:100%" value="{esc(row.trade)}">'
        f'<input type="hidden" name="assess_id" value="{esc(row.id)}"></td>'
        f'<td><input type="text" name="assess_grade" list="grades" '
        f'autocomplete="off" style="width:90px" value="{esc(row.grade)}"></td>'
        f'<td><input type="text" name="assess_result" '
        f'autocomplete="off" style="width:100%" value="{esc(result_of(row))}"></td>'
        f'<td><button type="button" class="x" title="remove the line">&times;</button></td></tr>'
        for n, row in enumerate(listed[:rows], 1))
    return (f'<h3>trades assessment</h3>'
            f'<datalist id="assesstrades">{options}</datalist>'
            f'<table class="assessment" data-known="{esc(json.dumps(known))}" '
            f'data-ids="{esc(json.dumps(ids))}">'
            f'<thead><tr><th style="width:24px"></th><th>trade</th>'
            f'<th style="width:110px">grade</th><th style="width:150px">result</th>'
            f'<th style="width:28px"></th></tr></thead><tbody>{body}</tbody></table>'
            f'<button type="button" class="btn small add-line">+ line</button>'
            f'<script>{ASSESSMENT_SCRIPT}</script>')


def read_assessment(data):
    """The rows of the assessment table, the empty ones left out. A result
    without a trade is not a row: the result was offered for a trade that was
    then taken out."""
    grades = data.get("assess_grade", [])
    results = data.get("assess_result", [])
    ids = data.get("assess_id", [])
    rows = []
    for n, text in enumerate(data.get("assess_trade", [])):
        grade = grades[n] if n < len(grades) else ""
        result = results[n] if n < len(results) else ""
        tid = ids[n] if n < len(ids) else ""
        if text.strip() or grade.strip():
            rows.append(Graded(trade=text.strip(), grade=grade.strip(),
                               result=result.strip(), id=tid.strip()))
    return rows


def drop_computed(j, rows, period=None):
    """The result the journal would give anyway is not written into the card.

    The row keeps the trade it names, and the answer is worked out again every
    time the card is read, which is how a trade graded while it was open says
    what it made once it closes. A result the owner typed instead of the one
    offered is not touched, and stands."""
    live = results_by_id(j, rows, period)
    for row in rows:
        if row.id and row.result == live.get(row.id):
            row.result = ""


def plural(n, word):
    """`1 trade`, `2 trades`: a count that agrees with its noun."""
    return f"{n} {word}{'' if n == 1 else 's'}"


def trades_breakdown(j, closed, running=()):
    """The trades of a period as figures and colour, the way the winrate tile
    on the front page says its three: won, lost, flat, and the ones still in
    the market: for a card, when its period ended; for a report, open now.

    No labels, the colour is the word: green, red, amber, blue. A figure that
    is zero is left out, so an ordinary week reads `2 / 1` and not
    `2 / 1 / 0 / 0`; the tooltip spells it out for the one time it is needed."""
    s = stats.summary(j, list(closed))
    # `running` is the trades themselves or only their number: the cards tab
    # counts them for every row and has no use for the list
    live = running if isinstance(running, int) else len(running)
    counted = [(s.wins, "win", "won"), (s.losses, "lose", "lost"),
               (s.be, "be", "break-even"), (live, "live", "still open")]
    shown = [(n, cls, word) for n, cls, word in counted if n]
    if not shown:
        return ""
    how = ", ".join(f"{n} {word}" for n, _, word in shown)
    figures = " / ".join(f'<span class="{cls}">{n}</span>' for n, cls, _ in shown)
    return f'<span class="breakdown" title="{esc(how)}">{figures}</span>'


def breakdown_words(j, closed, running=()):
    """The same split as `trades_breakdown`, each figure with its word, `3 won,
    2 lost, 1 open`, for a list read with no caption to explain the colours:
    a note tile and the Plans tab. Empty when there is nothing to split."""
    s = stats.summary(j, list(closed))
    counted = [(s.wins, "win", "won"), (s.losses, "lose", "lost"),
               (s.be, "be", "break-even"), (len(running), "live", "open")]
    return ", ".join(f'<span class="{cls}">{n} {word}</span>'
                     for n, cls, word in counted if n)


def cards_page(q=None):
    """Both report cards on one tab, as a calendar of a quarter: thirteen weeks
    on one screen, a square a day with its daily card written on it, and the
    weekly card at the end of the row of its week.

    Where a card stands and where one is missing is seen before anything is
    read, the whole text of a card is under the pointer, and the tab is one
    screen however many cards there are: the year and the four quarters above
    choose which."""
    problems = []
    j = journal()
    cards = store.all_cards(ROOT, problems)
    weeks = store.all_weeks(ROOT, problems)

    # One pass over the journal for every square, where each used to scan it
    # three times: the trades each day and week closed, in the order of the
    # journal, and the two sorted lists that count the trades in the market
    # at an hour (opened before it, minus closed before it). A day asks for
    # a card when a trade was entered on it, the way the reports count the
    # days with cards; a position that closed on its own asks for none.
    by_day, by_week, by_entry = defaultdict(list), defaultdict(list), defaultdict(list)
    entered = set()
    for t in j.trades:
        if t.opened:
            entered.add(t.opened.date())
            by_entry[stats.week(t.opened)].append(t)
        if not t.is_open and t.closed:
            by_day[t.closed.date()].append(t)
            by_week[stats.week(t.closed)].append(t)
    opened = sorted(t.opened for t in j.trades if t.opened)
    closed_at = sorted(t.closed for t in j.trades
                       if t.opened and not t.is_open and t.closed)

    def running_count(until):
        return bisect_left(opened, until) - bisect_left(closed_at, until)

    now = j.now()
    today = now.date()
    running = stats.quarter(today)
    asked = (q or {}).get("quarter", [""])[0]
    # a quarter the calendar can turn both ways from; anything else, a typo
    # or a year no journal holds, opens the running one
    if not (re.fullmatch(r"(19\d\d|[2-8]\d\d\d)-Q[1-4]", asked)):
        asked = running
    start = reports.parse_period(asked)[0].date()
    after = (start + timedelta(days=100)).replace(day=1)
    by_date = {k.day.date(): k for k in cards}
    week_cards = {k.week: k for k in weeks}

    # the rows are the weeks whose Thursday falls in the quarter, so that a
    # week stands in one quarter only, the way ISO gives a week its year
    monday = start - timedelta(days=start.weekday())
    if (monday + timedelta(days=3)) < start:
        monday += timedelta(days=7)
    mondays = []
    while monday + timedelta(days=3) < after:
        mondays.append(monday)
        monday += timedelta(days=7)
    # Saturday and Sunday get their columns when a card was written or a
    # trade entered on one: a crypto account trades them
    seen = {mondays[0] + timedelta(days=n) for n in range(len(mondays) * 7)}
    weekend = any(d.weekday() > 4 for d in (set(by_date) | entered) & seen)
    columns = 7 if weekend else 5

    def tip_of(when, k, text, pnl):
        said = [when]
        if k.grade:
            said.append(f"process {k.grade}")
        if k.quality:
            said.append(f"opportunity {k.quality}")
        lines = [" · ".join(said)]
        if pnl is not None:
            lines.append(f"{H.money(pnl, signed=True)} {H.sign(j.currency())}")
        text = (text or "").strip()
        if text:
            lines += textwrap.wrap(text[:600], 64)
        return H.tip("\n".join(lines))

    def figures(pnl, counted):
        money = (f'<span class="{sum_class(pnl or 0)}">{H.money(pnl, signed=True)}</span>'
                 if pnl is not None else "")
        return money + counted

    def day_cell(d):
        k = by_date.get(d)
        cls = "cal-day" + ("" if start <= d < after else " other") + (
            " today" if d == today else "")
        num = f"{d.day}" if d.day > 1 else f"1 {d:%b}"
        if k:
            counted = trades_breakdown(j, by_day.get(d, ()),
                                       running_count(day_period(k.day)[1]))
            text = k.overview or k.focus
            return (f'<a class="{cls} written" href="/card/{U(k.id)}"'
                    f'{tip_of(f"{d:%a %d.%m}", k, text, k.pnl)}>'
                    f'<span class="cal-top"><span class="cal-num">{num}</span>'
                    f'<span class="cal-figs">{figures(k.pnl, counted)}</span>'
                    f'<span class="cal-grade">{esc(k.grade)}</span></span>'
                    f'<span class="cal-text">{esc(first_line(text, 160))}</span></a>')
        if d > today:
            return (f'<span class="{cls} later"><span class="cal-top">'
                    f'<span class="cal-num">{num}</span></span></span>')
        # a day traded and not reviewed says so; any past day opens its card
        missing = d in entered
        return (f'<a class="{cls}{" missing" if missing else ""}" href="/card/{d:%Y-%m-%d}">'
                f'<span class="cal-top"><span class="cal-num">{num}</span></span>'
                + ('<span class="cal-text">traded, no card</span>' if missing else "")
                + '</a>')

    def week_cell(monday):
        key = stats.week(monday)
        k = week_cards.get(key)
        num = f'<span class="cal-num">W{int(key.split("-W")[1])}</span>'
        if k:
            f = WeekFigures(j, k, by_entry.get(key, []), by_week.get(key, []))
            counted = trades_breakdown(j, f.done, f.running)
            if not counted and f.trades is not None:
                # a card from before the journal held those trades keeps the
                # count it was written with
                counted = f'<span>{f.trades}</span>'
            text = k.lesson or k.focus
            return (f'<a class="cal-week" href="/week/{U(key)}"'
                    f'{tip_of(f"Week {k.number}", k, text, f.pnl)}>'
                    f'<span class="cal-top">{num}'
                    f'<span class="cal-figs">{figures(f.pnl, counted)}</span>'
                    f'<span class="cal-grade">{esc(k.grade)}</span></span>'
                    f'<span class="cal-text">{esc(first_line(text, 160))}</span></a>')
        if monday > today:
            return (f'<span class="cal-week unwritten later"><span class="cal-top">'
                    f'{num}</span></span>')
        return (f'<a class="cal-week unwritten" href="/week/{U(key)}">'
                f'<span class="cal-top">{num}</span>'
                f'<span class="cal-text">+ weekly card</span></a>')

    names = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")[:columns]
    grid = '<span class="cal-head"></span>'
    grid += "".join(f'<span class="cal-head">{n}</span>' for n in names)
    grid += '<span class="cal-head">week</span>'
    month = None
    for monday in mondays:
        # the month is named in the margin at the first week that runs into it
        thursday = monday + timedelta(days=3)
        label = "" if thursday.month == month else f"{thursday:%b}"
        month = thursday.month
        grid += f'<span class="cal-side">{label}</span>'
        grid += "".join(day_cell(monday + timedelta(days=n)) for n in range(columns))
        grid += week_cell(monday)
    daily = sum(1 for d in by_date if start <= d < after)
    weekly = sum(1 for m in mondays if stats.week(m) in week_cards)
    # a card dated where no quarter of the calendar reaches, a year typed
    # wrong, is still named, or it could not be found again
    lost = [k for k in cards if not 1900 <= k.day.year <= 8999]
    # the same window for the week cards and the entries, or one mistyped
    # year of a trade draws a link for every year between it and today
    held = [k.day.date() for k in cards if k not in lost]
    held += [k.monday.date() for k in weeks] + list(entered)
    held = [d for d in held if 1900 <= d.year <= 8999]
    later = max([today] + held)

    # the years the journal holds a card or an entry in, then the four
    # quarters of the one shown: the quarter shown filled, the running one
    # underlined, the ones after anything written shut
    last = stats.quarter(later)

    def go(key, label, current, now):
        if key > last:
            return f'<span class="off">{label}</span>'
        cls = " ".join(name for name, on in (("current", current), ("now", now)) if on)
        attr = f' class="{cls}"' if cls else ""
        return f'<a{attr} href="/cards?quarter={key}">{label}</a>'
    # a year opens on the quarter of the same number, or on the last one
    # anything is written in
    years = "".join(go(min(f"{y}-Q{asked[-1]}", last), str(y),
                       y == start.year, y == today.year)
                    for y in range(min([today] + held).year, later.year + 1))
    quarters = "".join(go(f"{start.year}-Q{n}", f"Q{n}", f"{start.year}-Q{n}" == asked,
                          f"{start.year}-Q{n}" == running) for n in range(1, 5))
    how = ("A square a day: the daily card with its PnL, trades,\n"
           "process grade and the first line of the overview;\n"
           "point at it for the whole card. A dashed square is a day\n"
           "you entered a trade and wrote no card for. The weekly\n"
           "card ends the row of its week. A click opens a card,\n"
           "or starts one on a day that has none.")
    nav = (f'<div class="switch years">{years}</div>'
           f'<div class="switch">{quarters}</div>'
           f'<span class="caption">{plural(daily, "daily card")} · '
           f'{plural(weekly, "weekly card")}'
           + ("" if not lost else ' · dated outside the calendar: ' + ", ".join(
               f'<a href="/card/{U(k.id)}">{k.day:%d.%m.%Y}</a>' for k in lost))
           + f'<span class="cal-how"{H.tip(how)}>?</span></span>')
    right = (f'<a class="btn primary" href="/card/{today:%Y-%m-%d}" title="the daily '
             f'report card: the day reviewed">+ DRC</a>'
             f'<a class="btn" href="/week/{stats.week(now)}" '
             f'title="the weekly report card: the week reviewed">+ WRC</a>')
    body = (f'<div class="card cal-card"><div class="cal-nav">{nav}</div>'
            f'<div class="scroll"><div class="calendar" style="grid-template-columns:'
            f'34px repeat({columns},minmax(0,1fr)) minmax(0,1.3fr);grid-template-rows:'
            f'auto repeat({len(mondays)},minmax(0,1fr))">{grid}</div></div></div>')
    return page("Cards", body, "cards", right, problems)


def first_line(text, limit=90):
    line = (text or "").strip().split("\n")[0]
    return line if len(line) <= limit else line[:limit - 1] + "…"


# --- reading a card --------------------------------------------------------
# A card that is written opens to be read and Edit leads to the form, as a
# plan and a note do. The text is shown as it was typed, line breaks kept and
# nothing made of it: no markup, bold included (see `inline` for what plans
# do). A section left empty is not drawn.

def read_field(label, value, sub=""):
    under = f'<p class="caption">{sub}</p>' if sub else ""
    return (f'<div class="field"><label>{label}</label>'
            f'<div class="fig">{value}</div>{under}</div>')


def read_text(label, text):
    if not (text or "").strip():
        return ""
    return f'<h3>{esc(label)}</h3><div class="read-text">{esc(text.strip())}</div>'


def read_pnl(j, pnl):
    return f'<span class="{sum_class(pnl)}">{amount(j, pnl, signed=True)}</span>'


def read_edit(kind, k, report):
    """The header of a card read: the way back to the report it was opened
    from, if any, and Edit, which carries that report on to the form."""
    back = way_back(report)
    edit = (f'<a class="btn" href="/{kind}/{U(k.id)}/edit'
            f'{report_query_of(back, report)}">Edit</a>')
    return back + edit


def assessment_read(j, k, closed, running, period):
    """The trades assessment as a table to read: the same lines the form
    draws, with the result worked out the way the form fills it in."""
    rows = [r for r in k.assessment if r.trade.strip() or r.grade.strip()]
    if not rows:
        return ""
    known = outcomes(j, closed, running, period)
    live = results_by_id(j, rows, period)
    have = {t.id for t in j.trades}

    def result_of(row):
        text = row.trade.strip()
        return (row.result or live.get(row.id) or known.get(text)
                or known.get(text.upper()) or "")
    body = ""
    for n, row in enumerate(rows, 1):
        name = esc(row.trade)
        if row.id in have:
            name = f'<a href="/trade/{U(row.id)}">{name}</a>'
        result = result_of(row)
        word = {"Win": "win", "Lose": "lose", "BE": "be"}.get(result.split(" ")[0], "")
        body += (f'<tr><td class="muted n">{n}.</td><td>{name}</td>'
                 f'<td>{esc(row.grade)}</td><td class="{word}">{esc(result)}</td></tr>')
    return (f'<h3>trades assessment</h3><table class="read-assessment">'
            f'<thead><tr><th style="width:24px"></th><th>trade</th>'
            f'<th style="width:80px">grade</th><th style="width:150px">result</th>'
            f'</tr></thead><tbody>{body}</tbody></table>')


def card_read(j, k, report="", problems=()):
    closed = day_trades(j, k.day)
    period = day_period(k.day)
    running = running_trades(j, period[1])
    labels = {name: label for name, _, label in CARD_SECTIONS}
    facts = [read_field("date", f"{k.day:%a %d.%m.%Y}")]
    if k.grade:
        facts.append(read_field("process grade", esc(k.grade)))
    if k.pnl is not None:
        facts.append(read_field(f"PnL, {H.sign(j.currency())}", read_pnl(j, k.pnl)))
    if k.quality:
        facts.append(read_field("opportunity quality", esc(k.quality)))
    body = (f'<div class="card"><h2>Daily report card</h2>'
            f'<div class="fields read">{"".join(facts)}</div></div>')
    upper = "".join(read_text(labels[n], getattr(k, n))
                    for n in ("focus", "process", "learned", "errors"))
    if upper:
        body += f'<div class="card">{upper}</div>'
    # as the paper has it: the best trade beside the assessment
    best = read_text(labels["best"], k.best)
    graded = assessment_read(j, k, closed, running, period)
    if best and graded:
        body += f'<div class="card twin"><div>{best}</div><div>{graded}</div></div>'
    elif best or graded:
        body += f'<div class="card">{best}{graded}</div>'
    overview = read_text(labels["overview"], k.overview)
    if overview:
        body += f'<div class="card">{overview}</div>'
    return page(f"Card {k.day:%d.%m.%Y}", body, "cards", read_edit("card", k, report),
                problems)


def card_page(day, report="", edit=False):
    j = journal()
    problems = []
    k = store.load_card(ROOT, day, problems)
    if k is None and problems:
        return broken_record(problems, "cards", "/cards")
    if k is not None and not edit:
        return card_read(j, k, report, problems)
    closed = day_trades(j, day)
    period = day_period(day)
    running = running_trades(j, period[1])
    is_new = k is None
    if is_new:
        k = Card(day=day, pnl=day_pnl(j, day) if closed else None)
    options = "".join(f'<option value="{g}">' for g in GRADES)
    labels = {name: label for name, _, label in CARD_SECTIONS}

    def section(name):
        # the best trade of the day names a trade: the day's are offered to it
        pick = (trade_picker(j, name, "pick a trade of the day",
                             closed, running, period)
                if name == "best" and (closed or running) else "")
        return (f'<h3>{esc(labels[name])}</h3>{pick}'
                f'<textarea name="{name}" style="min-height:'
                f'{SECTION_HEIGHT.get(name, 84)}px">{esc(getattr(k, name))}</textarea>')
    # laid out as the paper is: the best trade and the assessment side by
    # side, the overview across the width under them
    upper = "".join(section(name) for name in ("focus", "process", "learned", "errors"))
    delete = "" if is_new else (
        f'<span class="right"><button class="btn danger" '
        f'formaction="/card/{U(k.id)}/delete" formnovalidate '
        f'onclick="return confirm(\'Delete the card for {k.day:%d.%m.%Y}? '
        f'It goes to .trash.\')">Delete</button></span>')
    back = way_back(report)
    cancel = "/cards" if is_new else f"/card/{k.id}{report_query_of(back, report)}"
    body = f"""<form method="post" action="/card/save">
<input type="hidden" name="previous" value="{k.day:%Y-%m-%d}">{report_field(back, report)}
<div class="card"><h2>Daily report card</h2>
<div class="fields">
<div class="field"><label>date</label>
<input type="date" name="date" value="{k.day:%Y-%m-%d}" required
 onclick="this.showPicker && this.showPicker()"></div>
<div class="field"><label>process grade</label>
<input type="text" name="grade" list="grades" value="{esc(k.grade)}"
 placeholder="A" style="width:110px"><datalist id="grades">{options}</datalist></div>
<div class="field"><label>PnL, {H.sign(j.currency())}</label>
<input type="text" name="pnl" inputmode="decimal" style="width:130px"
 value="{as_stored(k.pnl)}"></div>
<div class="field"><label>opportunity quality</label>
<input type="text" name="quality" list="grades" value="{esc(k.quality)}"
 placeholder="B" style="width:150px"></div>
</div>
<p class="caption">{(f"{plural(len(closed), 'trade')} closed on this day for "
                    f"{amount(j, day_pnl(j, day), signed=True)}") if closed
                   else "No trade closed on this day"}. The field is yours to override.</p>
</div>
<div class="card">{upper}</div>
<div class="card twin"><div>{section("best")}</div>
<div>{assessment_rows(j, k, closed, running, period)}</div></div>
<div class="card">{section("overview")}</div>
<div class="actions"><button class="btn primary">Save card</button>
<a class="btn" href="{cancel}">Cancel</a>{delete}</div>
</form>"""
    return page(f"Card {day:%d.%m.%Y}", body, "cards", back, problems)


def day_period(day):
    """The day a card reviews, from its first moment to the next day's."""
    start = datetime(day.year, day.month, day.day)
    return start, start + timedelta(days=1)


def save_card(data):
    day = sane_year(day_from_url(one(data, "date")), "date")
    previous = one(data, "previous")
    k = Card(day=day, grade=one(data, "grade"), quality=one(data, "quality"))
    pnl = one(data, "pnl")
    k.pnl = money_typed(pnl, "PnL") if pnl else None
    for name, _, _ in CARD_SECTIONS:
        setattr(k, name, one(data, name))
    k.assessment = read_assessment(data)
    drop_computed(journal(), k.assessment, day_period(day))
    old = store.load_card(ROOT, day)
    if old is not None and previous and previous != k.id:
        raise RecordError(f"there is a card for {k.id} already: open that one "
                          f"instead of moving this one onto it")
    # a rename carries what the form does not show from the card it moves
    src = old if old is not None else (
        store.load_card(ROOT, day_from_url(previous))
        if previous and previous != k.id else None)
    if src is not None:
        k.extra, k.preamble = src.extra, src.preamble
    store.save_card(ROOT, k)
    # the date was changed in the form, which is a rename, not a second card
    if previous and previous != k.id:
        store.delete_card(ROOT, day_from_url(previous))
    return k


# --- weekly card -----------------------------------------------------------
# The paper Weekly Report Card, next to the daily one: the same fields in the
# same order, plus the assessment of the week's trades. One file per ISO week,
# in journal/cards with the daily ones, keyed the way the journal groups its
# trades by week.

def week_from_url(text):
    key = (text or "").strip().upper()
    Week(week=key).check()          # the format is the id, so it is checked here
    return key


def week_trades(j, key):
    """The trades the week closed: the figures a new card is offered."""
    return [t for t in j.trades if not t.is_open and t.closed
            and stats.week(t.closed) == key]


def week_dates(k):
    return f"{k.monday:%d.%m} - {k.monday + timedelta(days=6):%d.%m.%Y}"


def week_period(key):
    """The week a card reviews: Monday to the Monday after it."""
    monday = Week(week=key).monday
    return monday, monday + timedelta(days=7)


def week_opened(j, key):
    """The trades entered in the week: the ones its card counts.

    A swing taken on Friday and closed on Monday is graded on the card of the
    week it was taken in, so its money goes there too, and the card agrees
    with its own assessment. The reports and the statistics still count a
    trade in the week it closed."""
    start, end = week_period(key)
    return [t for t in j.trades if t.opened and start <= t.opened < end]


class WeekFigures:
    """The PnL and the trade count a weekly card shows, worked out from the
    journal on every look, so that a trade closing later moves them.

    A figure written on the card that says otherwise is not lost and does not
    take their place: it is shown beside them as `written`. A card of a week
    the journal holds no trades of has only its written figures, and shows
    those."""

    def __init__(self, j, k, own=None, old=None):
        # `own` and `old`, the trades the week entered and closed, are given
        # by the calendar, which sorts the whole journal into weeks at once
        own = week_opened(j, k.week) if own is None else own
        self.done = [t for t in own if not t.is_open and t.closed]
        self.running = [t for t in own if t.is_open or not t.closed]
        self.live_pnl = (round(sum(t.pnl or 0.0 for t in self.done), 2)
                         if self.done else None)
        self.live_trades = len(own) or None
        # the form of before filled in what the week closed and saved it as
        # a figure; one still equal to that was never typed, and is not shown
        old = week_trades(j, k.week) if old is None else old
        old_pnl = round(sum(t.pnl or 0.0 for t in old), 2) if old else None
        entered = bool(own)
        self.pnl, self.written_pnl = self._pick(k.pnl, self.live_pnl, old_pnl, entered)
        self.trades, self.written_trades = self._pick(k.trades, self.live_trades,
                                                      len(old) or None, entered)

    @staticmethod
    def _pick(stored, live, before, entered):
        """The figure shown, and the one written on the card beside it."""
        if stored is None or same_figure(stored, live) or same_figure(stored, before):
            return live, None
        return (live, stored) if entered else (stored, None)


def same_figure(a, b):
    return a is not None and b is not None and abs(a - b) < 0.005


def figure_sent(data, name):
    """A figure the form was drawn with, sent back hidden; none if absent or
    not a number, since it only ever decides what is not kept."""
    try:
        return float(one(data, name))
    except (TypeError, ValueError):
        return None


def week_read(j, k, report="", problems=()):
    closed = week_trades(j, k.week)
    period = week_period(k.week)
    running = running_trades(j, period[1])
    f = WeekFigures(j, k)
    facts = [read_field("week", f"Week {k.number}", week_dates(k))]
    if k.grade:
        facts.append(read_field("process grade", esc(k.grade)))
    if f.pnl is not None or f.written_pnl is not None:
        facts.append(read_field(
            f"PnL, {H.sign(j.currency())}",
            read_pnl(j, f.pnl) if f.pnl is not None else "-",
            f"written on the card: {amount(j, f.written_pnl, signed=True)}"
            if f.written_pnl is not None else ""))
    if f.trades is not None:
        written = (f"<br>written on the card: {f.written_trades}"
                   if f.written_trades is not None else "")
        facts.append(read_field("trades", str(f.trades),
                                trades_breakdown(j, f.done, f.running) + written))
    if k.quality:
        facts.append(read_field("opportunity quality", esc(k.quality)))
    if k.progress is not None:
        word = dict(PROGRESS).get(k.progress, "")
        facts.append(read_field("progress", f"{k.progress}/10", esc(word)))
    body = (f'<div class="card"><h2>Weekly report card</h2>'
            f'<div class="fields read">{"".join(facts)}</div></div>')
    texts = "".join(read_text(label, getattr(k, name))
                    for name, _, label in WEEK_SECTIONS)
    if texts:
        body += f'<div class="card">{texts}</div>'
    graded = assessment_read(j, k, closed, running, period)
    if graded:
        body += f'<div class="card">{graded}</div>'
    return page(f"Week {k.number}", body, "cards", read_edit("week", k, report),
                problems)


def week_page(key, report="", edit=False):
    j = journal()
    problems = []
    k = store.load_week(ROOT, key, problems)
    if k is None and problems:
        return broken_record(problems, "cards", "/cards")
    if k is not None and not edit:
        return week_read(j, k, report, problems)
    closed = week_trades(j, key)
    period = week_period(key)
    running = running_trades(j, period[1])
    is_new = k is None
    if is_new:
        k = Week(week=key)
    f = WeekFigures(j, k)
    options = "".join(f'<option value="{g}">' for g in GRADES)
    progress = "".join(
        f'<option value="{n}"{" selected" if k.progress == n else ""}>'
        f'{n} · {esc(word)}</option>' for n, word in PROGRESS)
    sections = ""
    for name, _, label in WEEK_SECTIONS:
        # the best trade of the week names a trade: the week's are offered to it
        pick = (trade_picker(j, name, "pick a trade of the week",
                             closed, running, period)
                if name == "best" and (closed or running) else "")
        sections += (f'<h3>{esc(label)}</h3>{pick}'
                     f'<textarea name="{name}" style="min-height:'
                     f'{SECTION_HEIGHT.get(name, 84)}px">{esc(getattr(k, name))}'
                     f'</textarea>')
        if name == "focus":
            sections += (f'<div class="fields" style="margin-top:8px">'
                         f'<div class="field"><label>progress</label>'
                         f'<select name="progress" style="width:280px">'
                         f'<option value=""></option>{progress}</select>'
                         f'<p class="caption">How far the focus moved this week, '
                         f'out of 10. A 10 is a focus worked through: retire it '
                         f'and write the next one.</p>'
                         f'</div></div>')
    # the trades of the week under the field that counts them: won, lost and
    # the ones still in the market, by colour, the way the front page says it
    counted = trades_breakdown(j, f.done, f.running)
    delete = "" if is_new else (
        f'<span class="right"><button class="btn danger" '
        f'formaction="/week/{U(k.id)}/delete" formnovalidate '
        f'onclick="return confirm(\'Delete the card for week {k.number}? '
        f'It goes to .trash.\')">Delete</button></span>')
    back = way_back(report)
    cancel = "/cards" if is_new else f"/week/{k.id}{report_query_of(back, report)}"
    body = f"""<form method="post" action="/week/save">
<input type="hidden" name="previous" value="{k.week}">{report_field(back, report)}
<div class="card"><h2>Weekly report card</h2>
<div class="fields">
<div class="field"><label>week</label>
<input type="week" name="week" value="{k.week}" required
 onclick="this.showPicker && this.showPicker()" style="width:150px"></div>
<div class="field"><label>process grade</label>
<input type="text" name="grade" list="grades" value="{esc(k.grade)}"
 placeholder="A" style="width:110px"><datalist id="grades">{options}</datalist></div>
<div class="field"><label>PnL, {H.sign(j.currency())}</label>
<input type="text" name="pnl" inputmode="decimal" style="width:130px"
 value="{as_stored(f.pnl if f.written_pnl is None else f.written_pnl)}">
<input type="hidden" name="pnl_journal" value="{as_stored(f.live_pnl)}"></div>
<div class="field"><label>trades</label>
<input type="number" name="trades" step="1" min="0" style="width:90px"
 value="{"" if (f.trades if f.written_trades is None else f.written_trades) is None
         else (f.trades if f.written_trades is None else f.written_trades)}">
<input type="hidden" name="trades_journal" value="{"" if f.live_trades is None else f.live_trades}">
{counted and f'<p class="caption">{counted}</p>'}</div>
<div class="field"><label>opportunity quality</label>
<input type="text" name="quality" list="grades" value="{esc(k.quality)}"
 placeholder="B" style="width:150px"></div>
</div>
<p class="caption">{week_dates(k)}. {plural(f.live_trades or 0, "trade")} entered
this week{f", the closed ones for {amount(j, f.live_pnl, signed=True)}" if f.done else ""}.
The card shows these, worked out again as the trades close; a figure you
type in their place is kept and shown beside them.</p>
</div>
<div class="card">{sections}</div>
<div class="card">{assessment_rows(j, k, closed, running, period)}</div>
<div class="actions"><button class="btn primary">Save card</button>
<a class="btn" href="{cancel}">Cancel</a>{delete}</div>
</form>"""
    return page(f"Week {k.number}", body, "cards", back, problems)


def save_week(data):
    key = week_from_url(one(data, "week"))
    sane_year(Week(week=key).monday, "week")
    previous = one(data, "previous")
    k = Week(week=key, grade=one(data, "grade"), quality=one(data, "quality"))
    pnl = one(data, "pnl")
    k.pnl = money_typed(pnl, "PnL") if pnl else None
    trades = one(data, "trades")
    k.trades = int(figure(trades, "trades")) if trades else None
    # a figure the form offered from the journal and left alone is not kept,
    # so that it goes on following the trades as they close: the one the
    # journal gives now, and the one the form was drawn with, which differs
    # when a trade closed meanwhile or the card was moved to another week
    f = WeekFigures(journal(), Week(week=key))
    if same_figure(k.pnl, f.live_pnl) or same_figure(k.pnl, figure_sent(data, "pnl_journal")):
        k.pnl = None
    if (same_figure(k.trades, f.live_trades)
            or same_figure(k.trades, figure_sent(data, "trades_journal"))):
        k.trades = None
    progress = one(data, "progress")
    k.progress = int(progress) if progress else None
    for name, _, _ in WEEK_SECTIONS:
        setattr(k, name, one(data, name))
    k.assessment = read_assessment(data)
    drop_computed(journal(), k.assessment, week_period(key))
    old = store.load_week(ROOT, key)
    if old is not None and previous and previous != k.week:
        raise RecordError(f"there is a card for {k.week} already: open that one "
                          f"instead of moving this one onto it")
    src = old if old is not None else (
        store.load_week(ROOT, week_from_url(previous))
        if previous and previous != k.week else None)
    if src is not None:
        k.extra, k.preamble = src.extra, src.preamble
    store.save_week(ROOT, k)
    # the week was changed in the form, which is a rename, not a second card
    if previous and previous != k.week:
        store.delete_week(ROOT, week_from_url(previous))
    return k


# --- reports ---------------------------------------------------------------
# A report is drawn from the journal as it stands. The file is what build()
# writes, the archive and the home of the conclusions. The page
# answers what a review asks, in the order it asks: how the period ended, what
# stood behind it, where the rules gave way, which two trades are worth
# reopening, and only then the tables. Every shape on it is one the front page
# already has: a tile, a bar, a dot, a table. Nothing is graded and no
# surface is coloured.

def tile(name, value, sub="", cls="", lead=False):
    """One tile of a strip: a caption, a figure, a line under it."""
    kind = "tile lead" if lead else "tile"
    under = f'<div class="sub">{sub}</div>' if sub else ""
    return (f'<div class="{kind}"><div class="name">{name}</div>'
            f'<div class="value {cls}">{value}</div>{under}</div>')


def r_text(x):
    return "-" if x is None else f"{x:+.2f} R"


def report_tiles(j, r):
    """The headline strip: the rows of the old summary table, one tile each,
    the period before as the last clause of the sub line, so every figure is
    still read against something without a second column to cross-read."""
    s, was = r.total, r.was
    then = esc(r.earlier_name)
    money = (f'<span class="{sum_class(s.sum_pnl)}">{amount(j, s.sum_pnl, signed=True)}'
             f'</span>' if s.trades else "")
    result = tile("result", r_text(s.sum_r) if s.trades else "-",
                  " · ".join(x for x in (
                      money or "no closed trades",
                      f'<span class="muted">{then}: '
                      f'{r_text(was.sum_r) if was.trades else "-"}</span>') if x),
                  sum_class(s.sum_r) if s.trades else "muted", lead=True)
    winrate = tile("winrate",
                   f"{s.wr:.1f}% {expectancy(s)}" if s.decided else "-",
                   " · ".join(x for x in (
                       trades_breakdown(j, r.trades, r.held),
                       f'<span class="muted">{then}: '
                       f'{f"{was.wr:.1f}%" if was.decided else "-"}</span>') if x),
                   "" if s.decided else "muted")
    fall = tile("deepest fall from a high",
                r_text(r.fall) if r.fall else ("0.00 R" if s.trades else "-"),
                " · ".join(x for x in (
                    "" if r.fall or not s.trades else "never below its high",
                    f'<span class="muted">{then}: '
                    f'{r_text(r.was_fall) if was.trades else "-"}</span>') if x),
                "" if s.trades else "muted")
    return ('<div class="tiles report">' + result + winrate + fall + mistakes_tile(r, s)
            + process_tile(r)
            + extremes_tile(j, r.best, r.worst, len(r.trades), lambda t: trade_way(r, t))
            + "</div>")


def mistakes_tile(d, s, rules=True):
    """What the journal itself calls a mistake, counted and priced: a rule
    ticked as not met, at the entry or at the close, and a loss past the stop.
    The count stays ink, only the R under it carries colour: a number painted
    red is a grade, and a report does not grade. A trade never ticked says
    nothing either way, and the tile says so rather than reading as clean.

    The two prices say different things and both are named. What the losses
    ran past the stop by is the cost of the overruns themselves; what the
    mistake trades brought is everything they did, wins included, which is
    the figure a month is read by.

    `d` is the discipline of the trades, a report or the reading of a
    selection, and `s` their summary: the tile is the same on both pages.
    Without `rules` (Lite) the tile knows no checklist: only the losses past
    the stop are mistakes, and nothing is said about ticking."""
    if not rules:
        if not d.past_stop:
            if not s.trades:
                return tile("mistakes", "-", "no closed trades", "muted")
            return tile("mistakes", "-", "every loss stayed within the stop"
                        if s.losses else "no loss past the stop", "muted")
        n = len(d.past_stop)
        return tile("mistakes", str(n),
                    f'{n} past the stop, <span class="{sum_class(d.past_stop_cost)} rest">'
                    f'{r_text(d.past_stop_cost)}</span> over it · '
                    f'{"that trade" if n == 1 else "those trades"} '
                    f'<span class="{sum_class(d.mistakes_sum.sum_r)} rest">'
                    f'{r_text(d.mistakes_sum.sum_r)}</span>')
    if not d.ticked and not d.past_stop:
        if not s.trades:
            return tile("mistakes", "-", "no closed trades", "muted")
        within = " · every loss stayed within the stop" if s.losses else ""
        if d.unticked:
            return tile("mistakes", "-", f"{d.unticked} under a playbook, none ticked{within}", "muted")
        return tile("mistakes", "-", f"no checklist ticked{within}", "muted")
    n = len(d.mistakes)
    bits = []
    broke = len({t.id for t in d.mistakes if stats.broke(t)})
    if broke:
        bits.append(f"{broke} broke a rule")
    if d.past_stop:
        # the price of an overrun is what it cost past the stop, not the whole
        # of the loss: the stop was the attempt, and the attempt was allowed
        bits.append(f'{len(d.past_stop)} past the stop, '
                    f'<span class="{sum_class(d.past_stop_cost)} rest">'
                    f'{r_text(d.past_stop_cost)}</span> over it')
    if n:
        bits.append(f'{"that trade" if n == 1 else "those trades"} '
                    f'<span class="{sum_class(d.mistakes_sum.sum_r)} rest">'
                    f'{r_text(d.mistakes_sum.sum_r)}</span>')
    else:
        bits.append("every ticked trade kept every rule")
        if s.losses:
            bits.append("every loss stayed within the stop")
    if d.unticked:
        bits.append(f'<span class="muted">{d.unticked} not ticked</span>')
    return tile("mistakes", str(n), " · ".join(bits), "" if n else "muted")


def process_tile(r):
    """Cards written against the days an entry was taken, and the grades
    they carry. A day is counted by its entries: a position that closed on
    its own is not a day worked, and does not ask for a card."""
    if not r.cards and not r.days_traded:
        return tile("process", "-", "no entries, no cards", "muted")
    value = f"{len(r.cards)} / {r.days_traded}"
    if not r.cards:
        return tile("process", value, "no cards written on the days with entries", "muted")
    grades = " · ".join(f"{esc(g)} {n}" for g, n in r.grades)
    return tile("process", value, f"cards on days with entries · {grades}")


def extremes_tile(j, best, worst, count, way):
    """The two trades worth opening again, by R: a figure each, and the trade
    under it as the way in. `way` gives the address of a trade: from a report
    it carries the way back to the report, from the statistics the cut it was
    opened from."""
    if not best:
        return tile("best / worst trade", "-", "no closed trades", "muted")

    def named(t):
        # a trade can carry a result and no exit date; the page of the trade
        # prints a hyphen for it and so does this
        day = f"{t.closed:%d.%m}" if t.closed else "-"
        return f'<a href="{way(t)}">{esc(t.pair)} {esc(t.style)}, {day}</a>'
    top = j.r(best.id) or 0.0
    value = f'<span class="{sum_class(top)}">{r_text(top)}</span>'
    sub = named(best)
    if worst:
        low = j.r(worst.id) or 0.0
        value += f'<span class="ev {sum_class(low)}">{r_text(low)}</span>'
        sub += f" · {named(worst)}"
        name = "best / worst trade"
    else:
        name = "the only trade" if count == 1 else "every trade the same R"
    return tile(name, value, sub)


def report_head(r):
    """The period at reading size, with its edges under it."""
    last = r.end - timedelta(days=1)
    bits = [f"{r.start:%d.%m} to {last:%d.%m.%Y}",
            f"{r.total.trades} trade{'' if r.total.trades == 1 else 's'} closed",
            f"read against {esc(r.earlier_name)}"]
    return (f'<div class="page-head"><div><h2>{esc(r.kind)}ly report</h2>'
            f'<h1 class="pb-name">{esc(r.name)}</h1>'
            f'<p class="pb-meta">{" · ".join(bits)}</p></div></div>')


def report_nav(r, ready):
    """The reports beside this one: the period before, the one after, and for
    a month its quarter, each a button only when that report exists."""
    parts = []
    before, after = reports.previous_period(r.period), reports.next_period(r.period)
    if before in ready:
        parts.append(f'<a class="btn" href="/report/{U(before)}">'
                     f'← {esc(reports.parse_period(before)[2])}</a>')
    parts.append(f'<a class="btn" href="/share/report/{U(r.period)}" '
                 f'title="the report as one file, to show another trader">'
                 f'Share</a>')
    parts.append('<a class="btn" href="/reports">All reports</a>')
    # the page is long and the list is at the foot of it, so the head carries
    # the way down, the way the Statistics tab does over the same card
    if r.trades:
        parts.append('<a class="btn" href="#trades" title="the trades this '
                     'period closed, at the foot of this page">The trades</a>')
    if r.kind == "month":
        quarter = stats.quarter(r.start)
        if quarter in ready:
            parts.append(f'<a class="btn" href="/report/{U(quarter)}">'
                         f'{esc(reports.parse_period(quarter)[2])}</a>')
    if after in ready:
        parts.append(f'<a class="btn" href="/report/{U(after)}">'
                     f'{esc(reports.parse_period(after)[2])} →</a>')
    return "".join(parts)


def conclusions_card(r, text, stamp):
    """The owner's words, in one place whatever their state: written, they
    are read as text with the form behind Edit; not yet, the field is open."""
    form = (f'<form method="post" action="/report/{U(r.period)}">'
            f'<textarea name="conclusions" placeholder="What you learned this period: '
            f'what to keep, what to stop">{esc(text)}</textarea>'
            f'<p class="actions"><button class="btn primary">Save conclusions</button></p>'
            f'</form>')
    stamp = stamp if isinstance(stamp, str) else ""
    try:
        stamp = datetime.strptime(stamp, "%Y-%m-%d %H:%M").strftime("%d.%m.%Y %H:%M")
    except ValueError:
        pass
    when = f", last built {esc(stamp)}" if stamp else ""
    note = (f'<p class="caption">This page is drawn from the journal as it is now. '
            f'Saving writes these figures with your text into '
            f'<code>journal/reports/{esc(r.period)}.md</code>{when}; the text is '
            f'never overwritten by a rebuild.</p>')
    if text:
        return (f'<div class="card conclusions"><h2>Conclusions</h2>'
                f'<div class="pb-text">{paragraphs(text)}</div>'
                f'<details class="fold" style="margin-top:12px"><summary>Edit</summary>'
                f'{form}{note}</details></div>')
    return f'<div class="card"><h2>Conclusions</h2>{form}{note}</div>'


def trade_way(r, t):
    """The address of a trade opened from a report: the report rides along, so
    the trade page can offer the way back."""
    return f"/trade/{U(t.id)}?report={U(r.period)}"


def card_way(r, k, kind="card"):
    """The address of a card opened from a report, the report riding along
    the way it does for a trade."""
    return f"/{kind}/{U(k.id)}?report={U(r.period)}"


def trade_tape(j, order, kind, way, width=980, height=270):
    """The trades one bar each in the order of the exits, cut into weeks for
    a month and into months for a longer span. `way` gives the address a bar
    opens: from a report it carries the way back."""
    if not order:
        return NOTHING_TO_PLOT
    bars, marks, last = [], [], None
    for i, t in enumerate(order):
        key = stats.week(t.closed) if kind == "month" else stats.month(t.closed)
        if key != last:
            label = (f"W{int(key[6:])}" if kind == "month"
                     else reports.MONTH_NAMES[int(key[5:]) - 1][:3])
            marks.append((i, label))
            last = key
        r_now = j.r(t.id)
        rr = r_now or 0.0
        words = (f"{t.closed:%d.%m.%Y} {t.pair} {t.direction} · {t.style} · "
                 f"{t.result} {r_text(r_now)} · {amount(j, t.pnl, t.account, signed=True)}")
        bars.append((rr, t.result, way(t), words))
    return H.tape_svg(bars, marks, width=width, height=height)


def report_pictures(j, r):
    """The shape of the period: every trade by size, and the R distribution."""
    word = "week" if r.kind == "month" else "month"
    caption = (f'<p class="caption">One bar per closed trade, in the order of the '
               f'exits, a line where a new {word} begins. A break-even is the amber '
               f'tick on the zero line; the dashed line is the stop, -1 R. A bar past '
               f'it lost more than the risk allowed. Each bar opens its trade.</p>')
    tape = trade_tape(j, r.order, r.kind, lambda t: trade_way(r, t))
    left = (f'<div class="card"><h2>Trade by trade</h2>{tape}'
            f'{caption if r.order else ""}</div>')
    return f'<div class="pictures">{left}{r_distribution(j, r.trades, lambda t: trade_way(r, t))}</div>'


def day_tips(j, trades):
    """{date: (Σ R, words)} for the pictures that draw a day: what the day
    closed, by the exit, the way a report counts it, said in full under the
    pointer: the trades, the winrate, the R and the money."""
    out = {}
    for day, s in stats.by_exit_day(j, trades).items():
        words = [f"{day:%a %d.%m.%Y}",
                 f"{plural(s.trades, 'trade')} closed"
                 + (f" · {s.wins} won · {s.losses} lost" if s.decided else "")
                 + (f" · {s.be} break-even" if s.be else ""),
                 f"{s.sum_r:+.2f} R · {amount(j, s.sum_pnl, signed=True)}"]
        out[day] = (s.sum_r, "\n".join(words))
    return out


def days_card(j, r):
    """The period as a calendar lying on its back, a column a day as tall as
    the R the day closed: the month of a monthly report, the three months of
    a quarter side by side, on one scale."""
    days = day_tips(j, r.trades)
    if not days:
        return ""
    tallest = max(abs(v) for v, _ in days.values())
    months = []
    cursor = datetime(r.start.year, r.start.month, 1)
    while cursor < r.end:
        months.append(cursor)
        cursor = datetime(cursor.year + (cursor.month == 12), cursor.month % 12 + 1, 1)
    today = j.now().date()
    cells = "".join(
        f'<div><h3>{m:%B %Y}</h3>'
        f'{H.month_days_svg(m.year, m.month, days, tallest, today)}</div>'
        for m in months)
    return (f'<div class="card"><h2>Day by day</h2>'
            f'<div class="days-row" style="grid-template-columns:repeat({len(months)},minmax(0,460px))">'
            f'{cells}</div>'
            f'<p class="caption">A column on every day that closed a trade, as tall as '
            f'the R the day made or lost: green made R, red lost it, amber came out at '
            f'zero. Point at a day for its trades, its R and its money. The darker '
            f'tiles are the weekends.</p></div>')


def prices_card(trades):
    """What the prices of the closed trades say, for the ones written with an
    entry and a stop. Nothing when none is."""
    ps = stats.price_summary(trades)
    if not ps.trades:
        return ""
    closed = sum(1 for t in trades if not t.is_open)
    mean = ps.mean

    def row(word, value, note=""):
        return (f'<tr><td>{word}</td><td class="num">{value}</td>'
                f'<td class="caption">{note}</td></tr>')
    rows = row("closed trades with prices", f"{ps.trades} of {closed}")
    if ps.planned:
        rows += row("RR planned, on average", f"{mean(ps.planned):.2f}",
                    f"over {plural(len(ps.planned), 'trade')} with a target")
    if ps.judged:
        rows += row("the target reached", f"{ps.reached} of {ps.judged}",
                    "by the best price or the exit, taken or not")
    if ps.best:
        rows += row("went for you, on average", f"{mean(ps.best):+.2f} R",
                    "the best price, MFE")
    if ps.worst:
        rows += row("went against you, on average", f"{mean(ps.worst):+.2f} R",
                    "the worst price, MAE")
    if ps.left:
        rows += row("a winner gave back, on average", f"{mean(ps.left):.2f} R",
                    f"from its best to its exit, over {plural(len(ps.left), 'winner')}")
    return (f'<div class="card"><h2>Prices</h2><table><tbody>{rows}</tbody></table>'
            f'<p class="caption">The stop sets 1 R by price, so every price reads in '
            f'R on its own. A trade enters here with its entry and its stop; the rest '
            f'of the prices count where they are written.</p></div>')


def weekday_card(j, trades):
    """The EV of the trades by the weekday they were entered on, a tile a
    day with its count, dealt among the tables of the page."""
    week = stats.by_entry_weekday(j, trades)
    if not week:
        return ""
    days = sorted(set(week) | {0, 1, 2, 3, 4})
    cells = {}
    for d, s in week.items():
        words = (f"{H.WEEKDAYS[d]}, by the entry\n{plural(s.trades, 'trade')} · "
                 f"EV {s.average_r:+.2f} R" + (f" · WR {s.wr:.0f}%" if s.decided else "")
                 + f"\nΣ {s.sum_r:+.2f} R"
                 + ("\ntoo few trades to read as a figure" if s.trades < 3 else ""))
        cells[d] = (s.average_r, s.trades, words)
    return (f'<div class="card"><h2>By weekday</h2>{H.weekday_svg(cells, days)}'
            f'<p class="caption">The EV of the closed trades by the day they were '
            f'entered on, with how many there were; green above zero, red under it, '
            f'amber at zero, pale under three trades. Saturday and Sunday stand only when something '
            f'was entered on them.</p></div>')


def past_stop_why(edge):
    """Said on the report and on the Statistics tab, where the same trades
    are listed, so that the two never drift apart. The edge is the journal's:
    a stop with the fees on it costs up to this, past it the risk was overrun."""
    return (
        "1 R is the risk you wrote on the trade; a stop that worked costs -1 R, "
        f"with commission and swap up to -{edge:g} R. A loss deeper than that lost more "
        "than the risk allowed: the lot was too large, the stop was moved, or the "
        "price slipped past it. Open the trade to see which. "
        "The stop itself is the attempt and not the mistake, so over is what the "
        f"loss cost past -{edge:g} R, which is the part that was there to be kept.")


def rules_table(j, d):
    """Which rules gave way and what it cost, dearest first, against the
    trades that kept them all. `d` is the discipline of the trades, a
    report's or a selection's."""
    if not d.ticked:
        return ('<p class="muted">No trade of the period went through a checklist, '
                'so nothing can be said about the rules.</p>')
    books = {label for label, _, _, _ in d.rules}
    rows = "".join(
        f'<tr><td><span class="n muted">'
        f'{esc(label + " " if len(books) > 1 else "")}{rule.number}</span> '
        f'{esc(rule.text)}</td><td class="num">{n}</td>'
        f'<td class="num {sum_class(s.sum_r)}">{s.sum_r:+.2f}</td>'
        f'<td class="num">{s.average_r:+.2f}</td></tr>'
        for label, rule, n, s in d.rules)
    kept = (f'<tr class="total"><td>kept every rule</td>'
            f'<td class="num">{d.kept.trades}</td>'
            f'<td class="num {sum_class(d.kept.sum_r)}">{d.kept.sum_r:+.2f}</td>'
            f'<td class="num">{d.kept.average_r:+.2f}</td></tr>')
    return (f'<table><thead><tr><th>rule not met</th><th class="num">trades</th>'
            f'<th class="num">Σ R</th><th class="num">EV</th></tr></thead>'
            f'<tbody>{rows}{kept}</tbody></table>'
            f'<p class="caption">{d.ticked} ticked trade{"" if d.ticked == 1 else "s"}. '
            f'A trade that broke '
            f'several rules stands in each of their rows; the last row is the '
            f'measure, what the trades that kept every rule brought. Rules are '
            f'counted by number, so only trades ticked against the current version '
            f'of their playbook stand in the rows.</p>')


PAST_STOP_HEAD = ('<thead><tr><th>date</th><th>pair</th><th>style</th>'
                  '<th class="num">R</th><th class="num">over</th></tr></thead>')


def past_stop_rows(j, past, way):
    """The losses past the stop as rows, each a way to its trade.

    `over` is what the loss cost beyond the stop it was sized for. The stop
    is the attempt and not the mistake, so a trade back at -1.35 R overran
    the risk by 0.15 R and not by the whole of it."""
    lines = ""
    for t in past:
        # a trade can carry a result and no exit date, and the page of the
        # trade prints a hyphen for it rather than refusing to draw
        day = f"{t.closed:%d.%m.%Y}" if t.closed else "-"
        over = stats.past_stop_over(j, t)
        href = way(t)
        lines += (f'<tr>{link_cell(href, day)}'
                  f'{link_cell(href, H.pair(t.pair))}'
                  f'{link_cell(href, esc(t.style))}'
                  f'{link_cell(href, r_text(j.r(t.id)), "num lose")}'
                  f'{link_cell(href, r_text(over), "num " + sum_class(over))}</tr>')
    return lines


def rules_card(j, r):
    """Which rules gave way and what it cost, against the trades that kept them
    all; then the losses past the stop, each a way to its trade."""
    body = rules_table(j, r)
    if r.past_stop:
        lines = past_stop_rows(j, r.past_stop, lambda t: trade_way(r, t))
        body += (f'<h3>Past the stop</h3>'
                 f'<table>{PAST_STOP_HEAD}<tbody>{lines}</tbody></table>'
                 f'<p class="caption">{past_stop_why(j.stop_edge)} Together they cost '
                 f'{r_text(r.past_stop_cost)} beyond the stop. Rules ticked as '
                 f'not met stand in the table above.</p>')
    return f'<div class="card"><h2>What a rule costs</h2>{body}</div>'


def process_card(r):
    """The cards of the period: how many days were reviewed, what grades they
    got, and the errors written on them in the owner's own words. The days are
    the ones an entry was taken on."""
    # the stops moved to the entry are part of how the period was worked,
    # so they stand here and not among the figures
    moved = (f'<p class="pb-meta">{esc(reports.breakeven_words(r.breakeven))}</p>'
             if r.breakeven and r.breakeven.moved.trades else "")
    if not r.cards and not r.weeks:
        body = (f'<p class="muted">No cards written for this period, and '
                f'{r.days_traded} day{"" if r.days_traded == 1 else "s"} had entries.</p>')
        return f'<div class="card"><h2>Process</h2>{body}{moved}</div>'
    body = (f'<p class="pb-meta"><b>{len(r.cards)}</b> daily card'
            f'{"" if len(r.cards) == 1 else "s"} on <b>{r.days_traded}</b> day'
            f'{"" if r.days_traded == 1 else "s"} with entries'
            + (f', <b>{len(r.weeks)}</b> weekly' if r.weeks else "") + "</p>")
    if r.grades:
        body += ('<p class="grades">' + "".join(
            f'<span class="chip">{esc(g)} <b>{n}</b></span>' for g, n in r.grades) + "</p>")
    poor = [k for k in r.cards if k.grade in ("D", "F")]
    if poor:
        body += ('<p class="caption days">D and F days: ' + " · ".join(
            f'<a href="{card_way(r, k)}">{k.day:%d.%m}</a>' for k in poor) + "</p>")
    errors = [(card_way(r, k), f"{k.day:%d.%m}", k.errors) for k in r.cards
              if k.errors.strip()]
    errors += [(card_way(r, k, "week"), f"W{k.number}", k.errors) for k in r.weeks
               if k.errors.strip()]
    if errors:
        # the whole line is the way to its card, not only the date
        items = "".join(
            f'<li><a href="{href}"><span class="when">{esc(label)}</span>'
            f'{inline(text.strip())}</a></li>'
            for href, label, text in errors)
        body += f'<h3>Errors written on the cards</h3><ul class="errors">{items}</ul>'
    return f'<div class="card"><h2>Process</h2>{body}{moved}</div>'


def accounts_card(j, r, link):
    """Each account before and after the period, then the figures by account."""
    tiles = ""
    for account, before, after in r.balances:
        name = j.accounts[account].name or account
        change = after - before
        tiles += tile(f'<a href="{link("By account", account)}">{esc(name)}</a>',
                      amount(j, after, account),
                      f'from {amount(j, before, account)} · '
                      f'<span class="{sum_class(change)}">'
                      f'{amount(j, change, account, signed=True)}</span>')
    rows = dict(r.slices).get("By account", [])
    table = slice_table(j, "By account", rows, link) if rows else ""
    return (f'<div class="card"><h2>Accounts</h2>'
            f'<div class="tiles narrow">{tiles}</div>{table}</div>')


def slice_rows(j, heading, rows, link, first=None):
    """The rows of one slice table, in the order the Statistics tab keeps
    them; Σ R is the one coloured column."""
    out = ""
    for value, s in rows:
        shown = first(value) if first else (H.pair(value) if heading == "By pair" else esc(value))
        href = link(heading, value) if link else None
        cell = f'<a href="{href}">{shown}</a>' if href else shown
        out += (f'<tr><td>{cell}</td>{figures_cells(s)}'
                f'<td class="num">{H.money(s.sum_pnl, signed=True)}</td></tr>')
    return out


def slice_table(j, heading, rows, link, first=None, caption=""):
    return (f'<table><thead><tr><th></th>{figures_head()}'
            f'<th class="num">Σ {H.sign(j.currency())}</th></tr></thead>'
            f'<tbody>{slice_rows(j, heading, rows, link, first)}</tbody></table>'
            + (f'<p class="caption">{caption}</p>' if caption else ""))


def slice_card(j, heading, rows, link, caption=""):
    if not rows:
        return ""
    return (f'<div class="card"><h2>{esc(heading)}</h2>'
            f'{slice_table(j, heading, rows, link, caption=caption)}</div>')


def months_card(j, r, ready):
    """A quarter by its months, in order, each the way to its own report."""
    if r.kind != "quarter" or not r.trades:
        return ""
    rows = stats.by_values(j, r.trades, lambda t: [stats.month(t.closed)])
    rows.sort(key=lambda x: x[0])

    def link(_, key):
        if key in ready:
            return f"/report/{U(key)}"
        return f"/?from={U(key)}&to={U(key)}&group=week"
    table = slice_table(j, "By month", rows, link,
                        first=lambda key: esc(reports.parse_period(key)[2]),
                        caption="A month with a report of its own opens it; one "
                                "without opens its trades in the journal.")
    return f'<div class="card"><h2>By month</h2>{table}</div>'


def report_link(period):
    """A row of a report leads to the trades it was counted from: the same
    filter, narrowed to the months of the report."""
    since, until = reports.period_months(period)

    def link(section, value):
        field = SLICE_FIELDS.get(section)
        if not field or not value:
            return None
        return (f"/?{field}={U(value)}&from={U(since)}&to={U(until)}"
                f"&group={'month' if 'Q' in period else 'week'}")
    return link


def report_page(period):
    if not reports.is_period(period):
        return None
    problems = []
    head, body = reports.read(ROOT, period, problems)
    if body is None:
        return None
    j = journal()
    r = reports.compose(ROOT, j, period, problems)
    ready = set(reports.existing(ROOT))
    text = reports.conclusions_of(body)
    link = report_link(period)
    slices = dict(r.slices)
    # dealt into the two columns by height, so that neither runs out first;
    # the accounts stand first, the way they used to head the right column
    tables = deal([accounts_card(j, r, link), months_card(j, r, ready),
                   slice_card(j, "By pair", slices.get("By pair"), link),
                   slice_card(j, "By style", slices.get("By style"), link),
                   slice_card(j, "By direction", slices.get("By direction"), link),
                   slice_card(j, "By entry TF", slices.get("By entry TF"), link),
                   slice_card(j, "By execution", slices.get("By execution"), link,
                              caption="A trade entered on two formats stands in both rows.")])
    story = (report_head(r) + report_tiles(j, r) + report_pictures(j, r) + days_card(j, r)
             + (f'<div class="twin books">{by_playbook_card(j, r.trades)}{rules_card(j, r)}</div>'
                if r.playbooks else (rules_card(j, r) if r.past_stop else ""))
             + f'<div class="twin">{process_card(r)}'
             f'{conclusions_card(r, text, head.get("updated", ""))}</div>')
    appendix = (tables
                + '<p class="caption">A pair, a style, an account or a direction opens '
                'the journal filtered to it over the same months. A period counts the '
                'trades that closed inside '
                'it; WR is wins against wins and losses, EV is Σ R over every closed '
                'trade, break-evens included.</p>'
                # the month itself, trade by trade, under the figures it made:
                # the tape above says the shape of it, this says which trades
                + period_trades_card(j, r.trades, r.name,
                                     lambda t: trade_way(r, t)))
    return page(r.name, story + appendix, "reports", report_nav(r, ready), problems)


# --- the shelf of reports ---------------------------------------------------

def build_button(period, ready, lead=False):
    """Build, or rebuild, the file of a period: the same form as ever, one
    per row instead of two selects at the top."""
    kind = reports.kind_of(period)
    word = "rebuild" if period in ready else "Build"
    cls = "quiet" if period in ready else "btn small primary" if lead else "btn small"
    return (f'<form method="post" action="/report/build" class="inline">'
            f'<input type="hidden" name="what" value="{kind}">'
            f'<input type="hidden" name="period_{kind}" value="{esc(period)}">'
            f'<button class="{cls}">{word}</button></form>')


def shelf_cells(j, r):
    """The figures of one period on the shelf, live from the journal."""
    s = r.total
    if not s.trades:
        return ('<td class="num muted">-</td><td></td><td class="num muted">-</td>'
                '<td class="num muted">-</td><td class="num muted">-</td><td></td>'
                '<td class="num muted">-</td><td class="num muted">-</td>')
    cards = f"{len(r.cards)} / {r.days_traded}"
    return (f'<td class="num">{s.trades}</td><td>{trades_breakdown(j, r.trades, r.held)}</td>'
            f'<td class="num">{f"{s.wr:.1f}%" if s.decided else "-"}</td>'
            f'<td class="num {sum_class(s.sum_r)}">{s.sum_r:+.2f}</td>'
            f'<td class="num">{s.average_r:+.2f}</td>'
            f'<td class="path">{H.spark_svg(stats.cumulative_r(j, r.trades))}</td>'
            f'<td class="num">{amount(j, s.sum_pnl, signed=True)}</td>'
            f'<td class="num{"" if r.cards else " muted"}">{cards}</td>')


def report_cell(period, ready, lead, problems=None):
    """Whether the report stands: the way to it, or the button that makes it."""
    if period in ready:
        head, body = reports.read(ROOT, period, problems)
        written = bool(reports.conclusions_of(body))
        built = (head or {}).get("updated", "")
        built = built[:10] if isinstance(built, str) else ""
        try:
            built = datetime.strptime(built, "%Y-%m-%d").strftime("%d.%m.%Y")
        except ValueError:
            pass
        note = (f'<span class="caption">'
                + ('<span class="dot" title="conclusions written"></span>' if written else "")
                + f'built {esc(built)}</span>')
        return f'<td class="report">{note}{build_button(period, ready)}</td>'
    return f'<td class="report">{build_button(period, ready, lead)}</td>'


def reports_page():
    """Every month and quarter since the first closed trade, on one shelf,
    with its figures whether a report was built for it or not: the report
    that is missing is seen as clearly as the one that stands."""
    j = journal()
    now = j.now()
    ready = set(reports.existing(ROOT))
    months = set(reports.periods(j, "month", now)) | {p for p in ready if reports.kind_of(p) == "month"}
    if not months:
        body = ('<div class="card"><h2>Reports</h2><p class="muted">No closed trades '
                'yet, nothing to report.</p></div>')
        return page("Reports", body, "reports")
    quarters = set(reports.periods(j, "quarter", now)) | {p for p in ready if reports.kind_of(p) == "quarter"}
    # February of year 1 is a period and its quarter is not: nothing stands before it
    quarters |= {q for q in (stats.quarter(reports.parse_period(m)[0]) for m in months)
                 if reports.is_period(q)}
    # every period reads the same cards folder: a card that does not read is
    # named once, not once per period
    problems = []
    shelf = reports.Shelf(ROOT, j, problems)
    composed = {p: reports.compose(ROOT, j, p, problems, shelf) for p in months | quarters}
    problems = sorted(set(problems))
    this_month, this_quarter = reports.period_of(now, "month"), reports.period_of(now, "quarter")
    # the one Build that is primary: the newest finished period with trades
    # and no report, which is the report that is due. A quarter ends with its
    # last month; when both are due the month comes first, the quarter reads
    # its months
    due = max((p for p in months | quarters if p not in ready
               and p not in (this_month, this_quarter) and composed[p].trades),
              key=lambda p: (reports.parse_period(p)[1], reports.kind_of(p) == "month"),
              default=None)

    def name_cell(p, bold=False):
        title = reports.parse_period(p)[2]
        if p in ready:
            shown = f'<a href="/report/{U(p)}">{esc(title)}</a>'
        else:
            shown = f'<span class="{"" if composed[p].trades else "muted"}">{esc(title)}</span>'
        if p in (this_month, this_quarter):
            shown += ' <span class="chip">running</span>'
        return shown

    years = sorted({q[:4] for q in quarters}, reverse=True)
    # the months of each quarter, found once: asked of every month for every
    # quarter, it was most of the page on a journal of some years
    months_of = {}
    for m in months:
        months_of.setdefault(stats.quarter(reports.parse_period(m)[0]), []).append(m)
    rows = ""
    for year in years:
        if len(years) > 1:
            rows += (f'<tr class="group"><td colspan="10"><span class="label">{year}</span>'
                     f'</td></tr>')
        for q in sorted((q for q in quarters if q.startswith(year)), reverse=True):
            start, end, _ = reports.parse_period(q)
            span = (f"{reports.MONTH_NAMES[start.month - 1][:3]} to "
                    f"{reports.MONTH_NAMES[end.month - 2][:3]}")
            cell = (report_cell(q, ready, q == due, problems)
                    if composed[q].trades or q in ready else "<td></td>")
            rows += (f'<tr class="quarter"><td>{name_cell(q)}'
                     f'<span class="muted" style="margin-left:8px">{span}</span></td>'
                     f'{shelf_cells(j, composed[q])}{cell}</tr>')
            for m in sorted(months_of.get(q, ()), reverse=True):
                cell = (report_cell(m, ready, m == due, problems)
                        if composed[m].trades or m in ready else "<td></td>")
                rows += (f'<tr class="sub"><td>{name_cell(m)}</td>'
                         f'{shelf_cells(j, composed[m])}{cell}</tr>')
    table = (f'<div class="scroll"><table class="shelf"><thead><tr><th>period</th><th class="num">trades</th>'
             f'<th></th><th class="num">WR</th><th class="num">Σ R</th>'
             f'<th class="num">EV</th><th title="the running sum of R, trade by trade, '
             f'from the first exit of the period to the last">path of R</th>'
             f'<th class="num">Σ {H.sign(j.currency())}</th>'
             f'<th class="num">cards</th><th>report</th></tr></thead><tbody>{rows}</tbody>'
             f'</table></div>')
    body = (f'<div class="card"><h2>Reports</h2>{table}'
            f'<p class="caption">Every quarter and month since the first closed trade, '
            f'with the figures the journal holds for it now, whether a report was '
            f'built or not. A period counts the trades that closed inside it; the '
            f'coloured figures beside a count are won, lost, break-even and, on the '
            f'running period, the positions open now in blue; cards are the daily cards '
            f'written against the days an entry was taken on. Building a report writes the figures '
            f'into a file under <code>journal/reports</code> with a place for your '
            f'conclusions, marked with a dot here once written; rebuilding never '
            f'touches them. The path of R is the running sum of R trade by trade, '
            f'from the first exit of the period to its last.</p></div>')
    days = day_tips(j, j.trades)
    today = now.date()
    for year in sorted({d.year for d in days}, reverse=True):
        body += (f'<div class="card"><h2>{year} day by day</h2>'
                 f'{H.year_svg(year, days, today)}'
                 f'<p class="caption">A square a day, by the exit: green made R, red lost '
                 f'it, amber came out at zero, and the brighter the square the more. '
                 f'Point at a day for its trades, its R and its money.</p></div>')
    return page("Reports", body, "reports", problems=sorted(set(problems)))


# --- accounts and pairs ----------------------------------------------------

_ACCOUNT_ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,30}\Z")


# the parts of Accounts a form there leads back to: the page comes back on
# that part with its fold open, not at the top with every fold shut
ACCOUNT_PARTS = ("account-list", "archived", "clock", "edition", "money",
                 "corrections", "trash", "backup", "pairs", "pair-catalogue", "list-styles",
                 "list-timeframes", "list-execution")


def accounts_page(message="", bad=False, at=""):
    j = journal()
    reduced = lite()
    at = at if at in ACCOUNT_PARTS else ""
    if at == "archived" and not any(a.archived for a in j.accounts.values()):
        at = "account-list"          # the last one was unarchived, the fold is gone

    def back_to(part):
        return f'<input type="hidden" name="at" value="{part}">'

    def opened(part):
        return " open" if part == at else ""
    rows, shelved = [], []
    for a in sorted(j.accounts):
        account = j.accounts[a]
        trades = sum(1 for t in j.trades if t.account == a)
        adjustments = sum(1 for c in j.adjustments if c.account == a)
        used = trades + adjustments
        archive = ("Unarchive", "Archived") if account.archived else ("Archive", "Active")
        delete = (
            f'<form method="post" action="/account/delete" style="display:inline" '
            f'onsubmit="return confirm(this.dataset.ask)" '
            f'data-ask="{esc("Delete account " + (account.name or a) + "? It moves to .trash.")}">'
            f'<input type="hidden" name="id" value="{esc(a)}">'
            f'{back_to("archived" if account.archived else "account-list")}'
            f'<button class="btn danger">Delete</button></form>'
            if used == 0 else
            f'<span class="caption">has {plural(trades, "trade")} / '
            f'{plural(adjustments, "adjustment")}, archive instead</span>')
        out = j.cashed_out(a)
        (shelved if account.archived else rows).append(
            f'<tr><td>{esc(account.name or a)}<div class="caption">{esc(a)} · '
            f'{esc(account.currency)}</div></td>'
            f'<td class="num" data-label="start">{amount(j, account.start_balance, a)}</td>'
            f'<td class="num" data-label="current">{amount(j, j.balance(a), a)}</td>'
            f'<td class="num" data-label="cashed out">{amount(j, out, a) if out else "-"}</td>'
            f'<td class="num" data-label="trades">{trades}</td>'
            f'<td class="kind">{"prop" if account.is_prop else "broker"}'
            f'{" · " + esc(account.firm) if account.firm else ""}'
            f'<div class="caption">{esc(rules_summary(j, account)) if account.is_prop or account.has_rules else ""}</div>'
            f'{rules_state(j, account)}</td>'
            f'<td class="act"><a class="btn" href="/account/{U(a)}/rules">Rules</a></td>'
            f'<td class="act">{archive[1]}</td>'
            f'<td class="act"><form method="post" action="/account/archive" style="display:inline">'
            f'<input type="hidden" name="id" value="{esc(a)}">{back_to("archived")}'
            f'<button class="btn">{archive[0]}</button></form> {delete}</td></tr>')

    pairs = store.all_pairs(ROOT)
    from_trades = {t.pair for t in j.trades if t.pair != PAIR_NOT_SET}
    # A pair that comes from trades has no button: the suggestion list does not
    # hold it anyway, and "remove" would look like an action that changes nothing.
    pair_rows = "".join(
        f'<tr><td>{H.pair(p)}</td>'
        f'<td class="caption">{"used in trades" if p in from_trades else "manual"}</td>'
        f'<td>' + (
            f'<form method="post" action="/pair/delete" style="display:inline">'
            f'<input type="hidden" name="pair" value="{esc(p)}">{back_to("pairs")}'
            f'<button class="btn">Remove</button></form>'
            if p not in from_trades else '')
        + '</td></tr>'
        for p in sorted(set(pairs) | from_trades))
    # the instruments traders usually have, to tick instead of typing; the
    # ones the list holds already stand ticked and greyed
    have = set(pairs) | from_trades
    catalogue = "".join(
        f'<fieldset class="catalogue"><legend>{esc(group)}</legend>' + "".join(
            f'<label class="tick{" had" if s in have else ""}"><input type="checkbox" '
            f'name="pair" value="{esc(s)}"{" checked disabled" if s in have else ""}>'
            f'{H.pair(s)}</label>' for s in symbols) + '</fieldset>'
        for group, symbols in flags.CATALOGUE)
    offered = sum(len(symbols) for _, symbols in flags.CATALOGUE)
    suggested = "".join(f'<option value="{esc(s)}">' for _, symbols in flags.CATALOGUE
                        for s in symbols if s not in have)

    def times(n):
        return "not used yet" if not n else f"{n} trade" if n == 1 else f"{n} trades"

    def word_button(action, kind, word, label):
        return (f'<form method="post" action="/list/{action}" style="display:inline">'
                f'<input type="hidden" name="kind" value="{esc(kind)}">'
                f'<input type="hidden" name="word" value="{esc(word)}">'
                f'{back_to("list-" + kind)}'
                f'<button class="btn">{label}</button></form>')

    def word_rows(kind, used, boxes):
        """What the form offers, and below it what the trades carry beyond that.

        A word only the trades have is the way back for a style you retired:
        it says how many trades hold it, and Add puts it in the form again."""
        words = list_words(kind)
        # the boxes belong to the form under the table (the form attribute),
        # since a form cannot hold the forms of the buttons in each row
        rows = [(f'<tr><td class="pick"><input type="checkbox" name="word" '
                 f'value="{esc(w)}" form="drop-{kind}" aria-label="select {esc(w)}"></td>'
                 if boxes else '<tr><td class="pick"></td>')
                + f'<td>{esc(w)}</td>'
                f'<td class="caption">{times(used.get(w, 0))}</td>'
                f'<td>{word_button("delete", kind, w, "Remove")}</td></tr>'
                for w in words]
        rows += [f'<tr><td class="pick"></td><td>{esc(w)}</td>'
                 f'<td class="caption">{times(used[w])}, not offered</td>'
                 f'<td>{word_button("new", kind, w, "Add")}</td></tr>'
                 for w in sorted(set(used) - set(words))]
        return "".join(rows) or ('<tr><td colspan="4" class="caption">'
                                 'the list is empty</td></tr>')

    def counted(pick):
        used = {}
        for t in j.trades:
            for word in pick(t):
                if word:
                    used[word] = used.get(word, 0) + 1
        return used

    lists = ""
    for kind, label, hint in (
            ("styles", "Trading styles", "news"),
            ("timeframes", "Timeframes", "M5"),
            ("execution", "Execution formats", "OB retest")):
        used = counted(WORDS_OF[kind])
        n = len(list_words(kind))
        drop = (f'<form method="post" action="/list/delete" id="drop-{kind}" class="drop">'
                f'<input type="hidden" name="kind" value="{kind}">{back_to("list-" + kind)}'
                f'<button class="btn">Remove selected</button></form>' if n > 1 else "")
        lists += f"""<details class="fold" id="list-{kind}"{opened("list-" + kind)}><summary>{label}
<span class="caption">{n} in the list</span></summary>
<form method="post" action="/list/new" class="filters">
<input type="hidden" name="kind" value="{kind}">{back_to("list-" + kind)}
<div><label>add</label><input type="text" name="word" placeholder="{hint}"
 required style="width:160px"></div>
<div><button class="btn primary">Add</button></div>
</form>
<table class="words"><thead><tr><th class="pick"></th><th>{label.lower()}</th><th>trades</th><th></th></tr></thead>
<tbody>{word_rows(kind, used, n > 1)}</tbody></table>{drop}</details>
"""

    live = [a for a in sorted(j.accounts) if not j.accounts[a].archived]
    every = sorted(j.accounts)
    today = j.now().strftime("%Y-%m-%d")

    def move_rows(kinds, part):
        # newest first: a list of money movements is read from the last one
        return "".join(
        f'<tr><td>{c.day:%d.%m.%Y}{f" {c.day:%H:%M}" if c.day_time else ""}</td>'
        f'<td>{esc(j.accounts[c.account].name if c.account in j.accounts else c.account)}</td>'
        f'<td>{esc(c.kind)}</td>'
        f'<td class="num {"win" if c.amount > 0 else "lose"}">'
        f'{amount(j, c.amount, c.account, signed=True)}</td>'
        f'<td>{esc(c.comment) or EMPTY_CELL}</td>'
        f'<td><form method="post" action="/money/delete" style="display:inline" '
        f'onsubmit="return confirm(\'Delete this record? It moves to .trash.\')">'
        f'<input type="hidden" name="id" value="{esc(c.id)}">{back_to(part)}'
            f'<button class="btn danger">Delete</button></form></td></tr>'
            for c in reversed(j.adjustments) if c.kind in kinds)

    def move_table(kinds, empty, part):
        rows = move_rows(kinds, part)
        return (f'<table><thead><tr><th>date</th><th>account</th><th>what</th>'
                f'<th class="num">amount</th><th>comment</th><th></th></tr></thead>'
                f'<tbody>{rows}</tbody></table>' if rows else
                f'<p class="muted">{empty}</p>')

    def count(kinds):
        n = sum(1 for c in j.adjustments if c.kind in kinds)
        return f"{n} record" if n == 1 else f"{n} records"

    money = f"""<div class="card"><h2>Money and corrections</h2>
<details class="fold" id="money"{opened("money")}><summary>Money in and out
<span class="caption">{count(MONEY_KINDS)}</span></summary>
<form method="post" action="/money/new" class="filters">{back_to("money")}
<input type="hidden" name="token" value="{new_token()}">
<div><label>account</label>{select("account", live)}</div>
<div><label>what</label>{select("kind", MONEY_KINDS)}</div>
<div><label>amount</label><input type="text" name="amount" inputmode="decimal"
 placeholder="500" required style="width:120px"></div>
<div><label>date</label><input type="date" name="day" value="{today}"
 onclick="this.showPicker && this.showPicker()"></div>
<div><label>time, if known</label><input type="time" name="time"></div>
<div><label>comment</label><input type="text" name="comment"
 placeholder="payout" style="width:200px"></div>
<div><button class="btn primary">Record</button></div>
</form>
<p class="caption">The amount is always positive: what it does to the balance is
decided by what you picked. With a time, the money counts from that moment:
a deposit made in the evening stays out of the risk of a trade opened that
morning. Without one it counts from the start of its day. A withdrawal is also counted as a cashout, and the
total sits in the accounts table above.</p>
{move_table(MONEY_KINDS, "No money has been moved yet.", "money")}
<p class="caption">Deleting moves the record to <code>.trash</code>. Balances are
recomputed from what is left, nothing is stored as a number.</p>
</details>

<details class="fold" id="corrections"{opened("corrections")}><summary>Correct a balance
<span class="caption">{count(("reconciliation",))}</span></summary>
<form method="post" action="/money/correct" class="filters">{back_to("corrections")}
<div><label>account</label>{select("account", every)}</div>
<div><label>real balance now</label><input type="text" name="balance"
 inputmode="decimal" required style="width:150px"></div>
<div><label>date</label><input type="date" name="day" value="{today}"
 onclick="this.showPicker && this.showPicker()"></div>
<div><label>comment</label><input type="text" name="comment"
 placeholder="swap, commission, broker says otherwise" style="width:240px"></div>
<div><button class="btn">Correct</button></div>
</form>
<p class="caption">Type what the broker shows. The journal writes down the
difference as a correction and never touches the start balance or the trades:
that is what keeps the history honest. Today's correction counts from now, so
the trades you entered earlier today, with their hour, keep their R.</p>
{move_table(("reconciliation",), "Nothing has been corrected yet.", "corrections")}
</details>
<p class="caption">Both are kept in <code>journal/adjustments/</code>, and both
move the balance; they are apart here because one is money you moved and the
other is a difference you found.</p></div>"""

    every = store.trash_list(ROOT)
    trashed = [x for x in every if not reduced or x[1] in LITE_TRASH_KINDS]
    # the records of the full journal are in the trash all the same, and Lite
    # must not say the trash is empty when it is not
    waiting = len(every) - len(trashed)
    waiting_line = (f'<p class="muted">{waiting} more record{"" if waiting == 1 else "s"} '
                    f'of the full Plainbook (plans, notes, playbooks, cards) '
                    f'{"waits" if waiting == 1 else "wait"} in <code>.trash</code> '
                    f'and {"shows" if waiting == 1 else "show"} here when Lite is off.</p>'
                    if waiting else "")
    trash_rows = "".join(
        f'<tr><td class="muted">{kind}</td><td>{esc(record_id)}</td>'
        f'<td>{when:%d.%m.%Y %H:%M}</td>'
        f'<td><form method="post" action="/trash/restore" style="display:inline">'
        f'<input type="hidden" name="name" value="{esc(name)}">{back_to("trash")}'
        f'<button class="btn">Restore</button></form></td></tr>'
        for name, kind, record_id, when in trashed)
    # folded: the list grows with every deleted record and is wanted rarely,
    # so the card shows the count and opens on a click
    n = len(trashed)
    trash = (f'<div class="card"><h2>Trash</h2>'
             f'<details class="fold" id="trash"{opened("trash")}><summary>{n} record{"" if n == 1 else "s"}'
             f'<span class="caption">everything deleted, put back from here</span></summary>'
             + (f'<table><thead><tr><th>what</th><th>id</th><th>deleted</th>'
                f'<th></th></tr></thead><tbody>{trash_rows}</tbody></table>'
                if trashed else
                "" if waiting else '<p class="muted">Nothing has been deleted.</p>')
             + waiting_line
             + f'<p class="caption">Everything deleted lands in <code>.trash</code> '
             f'next to the journal and is put back from here, screenshots and '
             f'all. A record written again under the same id since is not '
             f'overwritten: the one in the trash stays there.</p></details></div>')

    def account_table(rows):
        return ('<table class="accounts"><thead><tr><th>account</th><th class="num">start</th>'
                '<th class="num">current</th><th class="num">cashed out</th>'
                '<th class="num">trades</th><th>kind</th><th></th><th>status</th><th></th>'
                f'</tr></thead><tbody>{"".join(rows)}</tbody></table>')

    # the archived ones fold away under the active: they are kept for the
    # history and looked at rarely, and mixed in they read as accounts in use
    archived = (f'<details class="fold" id="archived"{opened("archived")}><summary>Archived'
                f'<span class="caption">{plural(len(shelved), "account")}</span></summary>'
                f'{account_table(shelved)}</details>' if shelved else "")
    active = (account_table(rows) if rows else
              '<p class="muted">No account is active: unarchive one below or '
              'create a new one.</p>' if shelved else "")

    if message:
        # the address is cleaned as the page appears, so a reload does not
        # show the same message again
        top = ((f'<div class="notice"><b>Not saved</b>: {esc(message)}</div>' if bad
                else f'<div class="card"><p>{esc(message)}</p></div>')
               + "<script>history.replaceState({}, '', '/accounts')</script>")
    else:
        top = ""
    body = f"""{top}
<div class="card" id="account-list"><h2>Accounts</h2>
{active}{archived}
<p class="caption">An account with trades cannot be deleted, archive it instead.
Archived accounts stay in history and statistics but are not offered when opening
a trade. <b>Rules</b> makes an account a prop account and holds the rules of its
firm: the daily loss limit, the max loss, the profit target, the trading days and
the hour its day begins. With them set, the row of the account says where it
stands against each, in amber at four fifths of a limit and in red when one is
reached.</p></div>

<div class="card" id="clock"><h2>The journal's clock</h2>
<form method="post" action="/settings/clock" class="filters">{back_to("clock")}
<div><label>the times of the trades are written on the clock of</label>
<input type="text" name="clock" list="clocks" value="{esc(j.clock)}"
 placeholder="this computer" style="width:220px">
<datalist id="clocks">{"".join(f'<option value="{z}">' for z in ZONES)}</datalist></div>
<div><button class="btn">Save</button></div>
</form>
<p class="caption">Empty is this computer's clock, which is right when you write the
times you see on your own watch. A trader who copies the times from the
terminal of a broker whose server runs on another clock names that clock here,
so the day of a prop firm is cut in the right place.</p></div>

<div class="card" id="edition"><h2>Plainbook Lite</h2>
<form method="post" action="/settings/edition" id="edition-form">{back_to("edition")}
<div class="edition-row">
<label class="toggle"><input type="checkbox" role="switch" name="lite" value="1"
 {"checked" if reduced else ""} aria-label="Plainbook Lite">
<span class="track"></span><span class="knob"></span></label>
<div class="text"><div>{"On" if reduced else "Off"}. Lite keeps the trades, the statistics and the accounts, and hides the playbooks, plans, notes, cards and reports.</div>
<p class="caption" style="margin:4px 0 0">Their files stay in the journal and come back when
this is switched off.</p></div>
<button class="btn" id="edition-apply">Apply</button>
</div></form>
<script>
(function(){{
  var form = document.getElementById('edition-form');
  // .btn sets its own display, which the hidden attribute does not beat
  document.getElementById('edition-apply').style.display = 'none';
  form.querySelector('input[type=checkbox]').addEventListener('change', function(){{
    setTimeout(function(){{ form.submit(); }}, 200);
  }});
}})();
</script></div>

{money}

<div class="card" id="new-account"><h2>New account</h2>
<form method="post" action="/account/new" class="filters">{back_to("account-list")}
<input type="hidden" name="token" value="{new_token()}">
<div><label>id</label><input type="text" name="id" placeholder="broker-2"
 pattern="[a-z0-9][a-z0-9\\-]*" required style="width:130px"></div>
<div><label>name</label><input type="text" name="name" placeholder="Broker 2"
 style="width:160px"></div>
<div><label>start balance</label><input type="text" name="start" inputmode="decimal"
 value="10000" style="width:130px"></div>
<div><label>currency</label><input type="text" name="currency" value="USD"
 style="width:70px"></div>
<div><label>kind</label>{select("kind", list(ACCOUNT_KINDS), "broker")}</div>
<div><label>firm</label><input type="text" name="firm" placeholder="for a prop"
 style="width:140px"></div>
<div><button class="btn primary">Create account</button></div>
</form>
<p class="caption">id is used in file names: latin letters, digits and dashes.
The currency is shown next to every sum of this account; its sign is drawn for
the usual ones and the code is written for the rest. A prop account opens on its
rules next: the limits, the target and the day of its firm.</p></div>

{trash}

{backup_card(back_to)}

<div class="card" id="pairs"><h2>Trading pairs</h2>
<form method="post" action="/pair/new" class="filters">{back_to("pairs")}
<div><label>pair</label><input type="text" name="pair" placeholder="EURJPY"
 required style="width:130px" list="pair-suggestions" autocomplete="off"></div>
<div><button class="btn primary">Add pair</button></div>
</form>
<datalist id="pair-suggestions">{suggested}</datalist>
<details class="fold" id="pair-catalogue" style="margin-top:12px"{opened("pair-catalogue")}><summary>Add from the catalogue
<span class="caption">{offered} instruments: forex, metals, energy, commodities, indices, crypto</span></summary>
<form method="post" action="/pair/catalogue">{back_to("pair-catalogue")}
{catalogue}
<p><button class="btn primary">Add the ticked ones</button></p></form></details>
<table><thead><tr><th>pair</th><th>source</th><th></th></tr></thead>
<tbody>{pair_rows}</tbody></table>
<p class="caption">Removing a pair only takes it out of the suggestion list;
trades already recorded with it are not touched.</p></div>

<div class="card"><h2>The trade form</h2>
{lists}
<p class="caption">These are the lists the trade form offers: the styles, the entry
timeframes and the execution formats. A new one goes to the end of its list,
which is why the timeframes stay in the order you trade them. Removing a style,
a timeframe or a format only stops it being offered: the trades that carry it keep it, and it still
shows in the filters{" and the statistics" if reduced else ", the statistics and the reports"}. Every style in the list
gets a winrate tile of its own on the journal page.</p></div>"""
    if at and not message:
        # a message stands at the top of the page and has to be read there
        # the header is measured here: the observer that writes --head runs
        # only after the page has loaded, and a wrapped header is taller
        body += (f'<script>(function(){{var part = document.getElementById({js(at)}),'
                 f'head = document.querySelector("header"); if (!part) return;'
                 f'if (head) document.documentElement.style.setProperty("--head", head.offsetHeight + "px");'
                 f'part.scrollIntoView();}})()</script>')
    return page("Accounts", body, "accounts")


def account_currency(text):
    """The currency code of an account, upper case, or RecordError."""
    currency = (text or "USD").strip().upper() or "USD"
    if not re.fullmatch(r"[A-Z0-9]{2,6}", currency):
        raise RecordError("currency: letters and digits only, 2 to 6")
    return currency


def create_account(data):
    account_id = one(data, "id").lower()
    if not _ACCOUNT_ID.match(account_id):
        raise RecordError("account id: latin letters, digits and dashes only")
    if not store.safe_dir_name(account_id):
        raise RecordError("account id: that name is reserved on Windows")
    # a file made by hand may be FTMO.md, and it is the file of ftmo as well
    same = [a for a in journal(True).accounts if a.casefold() == account_id]
    if same:
        raise RecordError(f"account {same[0]} already exists")
    # a file that does not read is not among the accounts, and a save would
    # write over it
    if store.account_taken(ROOT, account_id):
        raise RecordError(f"account {account_id} already has a file that does "
                          f"not read; see the problem on the page")
    kind = one(data, "kind") or "broker"
    currency = account_currency(one(data, "currency", "USD"))
    store.save_account(ROOT, Account(
        id=account_id, name=one(data, "name") or account_id,
        kind=kind if kind in ACCOUNT_KINDS else "broker", firm=one(data, "firm"),
        start_balance=money_typed(one(data, "start", "0"), "start balance"),
        currency=currency).check())
    drop_cache()
    return (f"Account {account_id} created.",
            os.path.join(ROOT, store.JOURNAL, store.ACCOUNTS, account_id + ".md"))


# the clocks a trader is most likely to be asked for: the firms of Europe
# count their day in Prague or London, the ones of America in New York
ZONES = ["Europe/Prague", "Europe/London", "Europe/Moscow", "America/New_York",
         "America/Chicago", "Asia/Dubai", "Asia/Tokyo", "Australia/Sydney", "UTC"]


def rule_money(text, base, what):
    """A rule typed as money, or as a percent of the base the rules are
    measured from (`Journal.base`): `5%` of a 100 000 account is 5 000.
    Empty is no rule."""
    text = (text or "").strip()
    if not text:
        return None
    if text.endswith("%"):
        if base <= 0:
            raise RecordError(f"{what}: a percent needs a balance to be taken "
                              f"of; add the deposit first, or type the sum")
        return round(figure(text[:-1], what) * base / 100.0, 2)
    return money_typed(text, what)


def daily_rule(text):
    """The daily loss limit as typed: (money, percent), one of them None. A
    percent is kept as a percent, and its money is worked out on every load
    from the base, which a deposit before the first trade still moves."""
    text = (text or "").strip()
    if not text:
        return None, None
    if text.endswith("%"):
        return None, figure(text[:-1], "daily loss limit")
    return money_typed(text, "daily loss limit"), None


# what the daily loss limit leaves out, said after it in the line of rules
DAILY_COUNTS = {(True, False): "closed result only", (False, True): "open risk only",
                (False, False): "counts nothing"}


def rules_summary(j, account):
    """A prop account's rules in one line, for the table of accounts."""
    a = account.id
    bits = []
    limit = j.daily_limit(a)
    if account.daily_loss_limit or account.daily_loss_percent:
        bit = f"daily {amount(j, limit, a)}"
        if account.daily_loss_percent is not None:
            bit = f"daily {as_stored(account.daily_loss_percent)}%" + (
                f" = {amount(j, limit, a)}" if limit else "")
        left_out = DAILY_COUNTS.get((account.daily_counts_closed,
                                     account.daily_counts_open))
        bits.append(bit + (f" ({left_out})" if left_out else ""))
    if account.max_loss:
        bits.append(f"max loss {amount(j, account.max_loss, a)} {account.max_loss_mode}")
    if account.profit_target:
        bits.append(f"target {amount(j, account.profit_target, a)}")
    if account.min_days:
        bits.append(f"at least {account.min_days} trading days")
    return " · ".join(bits) or "no rules yet"


def rules_state(j, account):
    """Where a prop account stands against its rules now, under its rules in
    the table of accounts: the lines of `daily_limit_state`, the line of a
    limit in amber or red when it comes near or is reached."""
    cls, lines = daily_limit_state(j, account)
    if not lines:
        return ""
    colour = {" over": "lose", " warn": "warn"}.get(cls, "")
    return f'<div class="rules-state {colour}">{lines}</div>'


def rules_page(account_id):
    """The rules of one account: what kind it is, and for a prop account the
    rules of its firm, typed from the firm's own page."""
    j = journal()
    account = j.accounts.get(account_id)
    if account is None:
        return None
    a = account_id
    base = j.base(a)

    def money_field(name, label, value, hint, percent=None):
        shown = as_stored(value)
        share = (f' <span class="caption">{100.0 * value / base:.2f}% of the start</span>'
                 if value is not None and base > 0 else "")
        if percent is not None:
            shown = f"{as_stored(percent)}%"
            share = (f' <span class="caption">{amount(j, base * percent / 100.0, a)}</span>'
                     if base > 0 else "")
        return (f'<div class="field"><label>{label}</label><input type="text" '
                f'name="{name}" value="{shown}" placeholder="{hint}" '
                f'inputmode="decimal" style="width:150px">{share}</div>')

    def counts(name, on, words):
        return (f'<label class="caption opt"><input type="checkbox" name="{name}" '
                f'value="1"{" checked" if on else ""}> {words}</label>')
    start_words = ("the start balance" if base == account.start_balance else
                   "the start balance and the deposits up to the first trade")
    zones = "".join(f'<option value="{z}">' for z in ZONES)
    body = f"""<form method="post" action="/account/{U(a)}/rules">
<div class="card"><h2>{esc(account.name or a)}: the account and its rules</h2>
<div class="fields">
<div class="field"><label>name</label><input type="text" name="name"
 value="{esc(account.name)}" placeholder="{esc(a)}" style="width:200px"></div>
<div class="field"><label>currency</label><input type="text" name="currency"
 value="{esc(account.currency)}" maxlength="6" style="width:80px"></div>
<div class="field"><label>kind</label>{select("kind", list(ACCOUNT_KINDS), account.kind)}</div>
<div class="field"><label>firm</label><input type="text" name="firm"
 value="{esc(account.firm)}" placeholder="the name of the prop firm" style="width:200px"></div>
</div>
<p class="caption">A broker account holds your own money and has no rules. A prop
account is held against the rules of its firm below. Every firm writes its own,
and a challenge, a verification and a funded account of one firm often differ:
copy them from the firm's page for this account. A sum is money, or a percent of
{start_words} ({amount(j, base, a)}): <code>5%</code> is
{amount(j, base * 0.05, a)}. Leave a field empty for a rule the firm does not
have.</p></div>

<div class="card"><h2>Loss limits</h2>
<div class="fields">
{money_field("daily", "daily loss limit", account.daily_loss_limit, "5% or 5000",
             account.daily_loss_percent)}
{money_field("max", "max loss", account.max_loss, "10% or 10000")}
<div class="field"><label>max loss is measured</label>{select("mode", list(MAX_LOSS_MODES), account.max_loss_mode)}</div>
</div>
<p class="caption" style="margin:8px 0 0">the daily loss limit counts:
<input type="hidden" name="daily_counts" value="1">
{counts("daily_closed", account.daily_counts_closed, "the closed result of the day")}
{counts("daily_open", account.daily_counts_open, "the risk of open trades")}</p>
<p class="caption"><b>Daily loss limit</b>: the most one day of the firm may lose.
Ticked as both, it counts the trades closed that day and the fees charged on it,
with what the open trades still put at risk at their stops set against that
result: a profit closed today makes room for the open risk. Untick what your firm
does not count. A percent stays a percent and its money is worked out on every
look. <b>Max loss</b>: the most the account may lose at all.
<i>static</i> puts the floor at the start balance less the max loss, and it never
moves; <i>trailing</i> puts it under the highest balance the account has closed
at, so it follows every new high; <i>trailing to start</i> follows the highs
until the floor reaches the start balance and stays there.</p></div>

<div class="card"><h2>Target and days</h2>
<div class="fields">
{money_field("target", "profit target", account.profit_target, "10% or 10000")}
<div class="field"><label>min trading days</label><input type="number" name="days"
 min="1" step="1" value="{"" if account.min_days is None else account.min_days}"
 placeholder="none" style="width:110px"></div>
</div>
<p class="caption">The target is what the account has to make, money moved in and out
aside. A trading day is a day a trade was entered on.</p></div>

<div class="card"><h2>The firm's day</h2>
<div class="fields">
<div class="field"><label>the day starts at</label><input type="time" name="day_start"
 value="{esc(account.day_start or "00:00")}"></div>
<div class="field"><label>on the clock of</label><input type="text" name="zone"
 list="zones" value="{esc(account.zone)}" placeholder="the journal's clock"
 style="width:200px"><datalist id="zones">{zones}</datalist></div>
</div>
<p class="caption">When the firm's day turns over and on whose clock: many count
it from midnight in Prague or in New York. The daily loss limit counts the trades
closed inside that day. Empty is the clock of the journal, set on the Accounts
tab.</p></div>
<button class="btn primary">Save the rules</button>
<a class="btn" href="/accounts">Cancel</a>
</form>"""
    return page(f"{account.name or a}: rules", body, "accounts")


def save_rules(account_id, data):
    j = journal(True)
    account = j.accounts.get(account_id)
    if account is None:
        raise RecordError("no such account")
    base = j.base(account_id)
    # checked before anything is assigned: a refused form changes nothing
    currency = account_currency(one(data, "currency") or account.currency)
    daily = daily_rule(one(data, "daily"))
    # the boxes send nothing when unticked, so the marker says the form drew
    # them (invariant 14); a form without it leaves both as they are
    counts = (account.daily_counts_closed, account.daily_counts_open)
    if "daily_counts" in data:
        counts = (bool(one(data, "daily_closed")), bool(one(data, "daily_open")))
        if daily != (None, None) and not any(counts):
            raise RecordError("the daily loss limit counts the closed result, the "
                              "open risk or both: tick at least one")
    account.name = one(data, "name").strip() or account_id
    account.currency = currency
    account.kind = one(data, "kind") or "broker"
    account.firm = one(data, "firm")
    account.daily_loss_limit, account.daily_loss_percent = daily
    account.daily_counts_closed, account.daily_counts_open = counts
    account.max_loss = rule_money(one(data, "max"), base, "max loss")
    account.max_loss_mode = one(data, "mode") or "static"
    account.profit_target = rule_money(one(data, "target"), base, "profit target")
    days = one(data, "days")
    account.min_days = int(figure(days, "min trading days")) if days else None
    account.day_start = one(data, "day_start") or "00:00"
    zone = one(data, "zone")
    if zone and store.zone(zone) is None:
        raise RecordError(f"no time zone {zone!r} on this computer: a name like "
                          f"Europe/Prague or America/New_York")
    account.zone = zone
    account.check()
    store.save_account(ROOT, account)
    drop_cache()
    return account


def save_clock(data):
    name = store.save_clock(ROOT, one(data, "clock"))
    drop_cache()
    return f"The journal's clock: {name or 'this computer'}."


def save_edition(data):
    value = store.save_edition(ROOT, "lite" if one(data, "lite") else "")
    drop_cache()
    return "Plainbook Lite is on." if value else "Plainbook Lite is off."


def restore_record(data):
    name = one(data, "name")
    # the trash of Lite lists three kinds; a request for another is refused
    # rather than put back where Lite does not show it
    if lite() and not any(x[0] == name and x[1] in LITE_TRASH_KINDS
                          for x in store.trash_list(ROOT)):
        raise RecordError("that record is not in the trash of Plainbook Lite")
    try:
        kind, record_id = store.restore(ROOT, one(data, "name"))
    except (OSError, ValueError) as e:
        raise RecordError(str(e))
    drop_cache()
    return f"{kind} {record_id} is back in the journal."


def toggle_archive(data):
    account_id = one(data, "id")
    j = journal(True)
    if account_id not in j.accounts:
        raise RecordError("no such account")
    account = j.accounts[account_id]
    account.archived = not account.archived
    store.save_account(ROOT, account)
    drop_cache()
    return f"Account {account_id} {'archived' if account.archived else 'unarchived'}."


def delete_account(data):
    account_id = one(data, "id")
    j = journal(True)
    if account_id not in j.accounts:
        raise RecordError("no such account")
    used = (sum(1 for t in j.trades if t.account == account_id)
            + sum(1 for c in j.adjustments if c.account == account_id))
    if used:
        raise RecordError(f"account {account_id} has {used} records, "
                          f"archive it instead")
    store.delete_account(ROOT, account_id)
    drop_cache()
    return f"Account {account_id} moved to .trash."


def money_day(text, hour=""):
    """(the moment of a money movement, whether its hour was given): today
    when the date came back empty. The hour is optional; given, a deposit
    made in the evening stays out of the balance of a trade opened that
    morning."""
    try:
        day = datetime.strptime(text, "%Y-%m-%d") if text else \
            journal().now().replace(hour=0, minute=0, second=0, microsecond=0)
    except ValueError:
        raise RecordError(f"bad date {text!r}: expected YYYY-MM-DD")
    sane_year(day, "date")
    if not hour:
        return day, False
    try:
        at = datetime.strptime(hour, "%H:%M")
    except ValueError:
        raise RecordError(f"bad time {hour!r}: expected HH:MM")
    return day.replace(hour=at.hour, minute=at.minute), True


def record_money(data):
    """A deposit, a withdrawal or a fee, written down as an adjustment.

    The form always sends a positive amount; the sign belongs to the kind, so
    that a withdrawal cannot be typed in as a plus by accident."""
    j = journal(True)
    account = one(data, "account")
    if account not in j.accounts:
        raise RecordError("no such account")
    kind = one(data, "kind")
    if kind not in MONEY_KINDS:
        raise RecordError(f"bad kind {kind!r}")
    money = abs(money_typed(one(data, "amount", "0"), "amount"))
    if not money:
        raise RecordError("amount is zero")
    day, timed = money_day(one(data, "day"), one(data, "time"))
    c = Adjustment(id=store.new_adjustment_id(ROOT, day, kind, account),
                   account=account, kind=kind,
                   amount=money if kind == "deposit" else -money,
                   day=day, day_time=timed, comment=one(data, "comment"))
    store.save_adjustment(ROOT, c)
    drop_cache()
    word = {"deposit": "added to", "withdrawal": "taken off",
            "fee": "charged to"}[kind]
    return (f"{amount(j, money, account)} {word} {account}.",
            os.path.join(ROOT, store.JOURNAL, store.ADJUSTMENTS, c.id + ".md"))


def correct_balance(data):
    """The real balance is typed in; the journal stores the difference.

    History is never edited to make a number agree with the broker: the gap is
    a record of its own, with the day it was noticed and a comment saying why."""
    j = journal(True)
    account = one(data, "account")
    if account not in j.accounts:
        raise RecordError("no such account")
    real = money_typed(one(data, "balance", "0"), "balance")
    day, timed = money_day(one(data, "day"), one(data, "time"))
    # a date alone counts from the start of its day, before the trades already
    # entered today, and a correction made after them moved their R. With no
    # trade today it stays a date: a trade of this morning written in later
    # finds the balance the correction gave
    now = j.now()
    if not timed and day.date() == now.date() and any(
            t.account == account and t.opened and t.opened.date() == day.date()
            for t in j.trades):
        day, timed = now.replace(second=0, microsecond=0), True
    gap = round(real - j.balance(account), 2)
    if not gap:
        return f"{account} already stands at {amount(j, real, account)}, nothing to correct."
    c = Adjustment(id=store.new_adjustment_id(ROOT, day, "reconciliation", account),
                   account=account, kind="reconciliation", amount=gap, day=day,
                   day_time=timed, comment=one(data, "comment"))
    store.save_adjustment(ROOT, c)
    drop_cache()
    return (f"{account}: {amount(j, gap, account, signed=True)} written down as a "
            f"correction, the balance now reads {amount(j, real, account)}.")


def delete_money(data):
    adjustment_id = one(data, "id")
    if not store.safe_dir_name(adjustment_id):
        raise RecordError("bad id")
    if store.delete_adjustment(ROOT, adjustment_id) is None:
        raise RecordError("no such record")
    drop_cache()
    return f"Record {adjustment_id} moved to .trash."


# --- the backup --------------------------------------------------------------

def backup_card(back_to):
    rows = "".join(
        f'<tr><td>the journal replaced on {when:%d.%m.%Y %H:%M}</td>'
        f'<td class="num"><form method="post" action="/backup/put-back" style="display:inline" '
        f'onsubmit="if (!confirm(this.dataset.ask)) return false; this.querySelector(\'button\').disabled = true" '
        f'data-ask="{esc(f"Put back the journal replaced on {when:%d.%m.%Y %H:%M}? The journal you have now goes to the trash the same way.")}">'
        f'<input type="hidden" name="name" value="{esc(name)}">{back_to("backup")}'
        f'<button class="btn">Put back</button></form></td></tr>'
        for name, when in backup.replaced(ROOT))
    replaced = (f'<h3>Replaced by a restore</h3>'
                f'<table><tbody>{rows}</tbody></table>' if rows else "")
    return f"""<div class="card" id="backup"><h2>Backup</h2>
<div class="twin"><div><h3>Save</h3>
<p class="muted">The whole journal in one file: the trades and their
screenshots, the accounts and the money moved, the playbooks, plans, notes,
cards and reports, the lists, the settings and the trash. Keep a copy on a drive
of its own.</p>
<p><a class="btn primary" href="/backup{backup.SUFFIX}">Download backup</a></p></div>
<div><h3>Restore</h3>
<p class="muted">The journal comes back from such a file as it was. You see what
the file holds before anything changes, and the journal it replaces goes to the
trash whole.</p>
<form method="post" action="/backup/upload" enctype="multipart/form-data">
<p><input type="file" name="backup" accept="{backup.SUFFIX}" required>
<button class="btn">Restore</button></p></form></div></div>
{replaced}</div>"""


def restore_page(token):
    """What a backup file holds against the journal now, before it is taken."""
    try:
        reason = backup.refused(ROOT, token)
        info = None if reason else backup.staged(ROOT, token)
    except backup.BackupError:
        reason, info = None, None
    cancel = (f'<form method="post" action="/restore/{U(token)}/cancel" '
              f'style="display:inline"><button class="btn">{"Back" if reason else "Cancel"}</button></form>')
    if reason:
        body = (f'<div class="card"><h2>This file cannot be restored</h2>'
                f'<p>{esc(reason[0].upper() + reason[1:])}.</p>'
                f'<p class="muted">Nothing in the journal has changed.</p>{cancel}</div>')
        return page("Restore", body, "accounts")
    if info is None:
        return None
    manifest, then, problems = info
    now, _ = backup.counts(ROOT)
    made = manifest.get("made")
    made = made if isinstance(made, str) else ""
    try:
        made = datetime.fromisoformat(made).strftime("%d.%m.%Y %H:%M")
    except ValueError:
        pass
    if not isinstance(then, dict):
        then = {}
    skipped = manifest.get("skipped") if isinstance(manifest.get("skipped"), list) else []
    shown = (("trades", "trades"), ("accounts", "accounts"),
             ("money records", "adjustments"), ("playbooks", "playbooks"),
             ("plans", "plans"), ("notes", "notes"), ("daily cards", "cards"),
             ("weekly cards", "weeks"), ("screenshots", "screenshots"),
             ("records in the trash", "trash"))
    rows = "".join(f'<tr><td>{word}</td><td class="num">{now.get(key, 0)}</td>'
                   f'<td class="num">{then.get(key, 0)}</td></tr>' for word, key in shown)
    notes = []
    if backup.newer(manifest):
        notes.append(f'It was made by a newer Plainbook ({esc(manifest.get("version"))}) '
                     f'than this one ({esc(__version__)}): update this one first if you '
                     f'can, so that nothing in it goes unseen.')
    if then.get("trades", 0) < now.get("trades", 0):
        notes.append("It holds fewer trades than the journal now: the trades written "
                     "since it was made go to the trash with the journal it replaces.")
    if skipped:
        names = "".join(f"<li><code>{esc(str(n))}</code></li>" for n in skipped[:10])
        one = len(skipped) == 1
        notes.append(f'{len(skipped)} file{"" if one else "s"} of the journal '
                     f'could not be read when it was made, {"was a link" if one else "were links"} '
                     f'or had a name a backup cannot carry (a colon, a backslash, '
                     f'a twin differing only in capitals), and {"is" if one else "are"} '
                     f'not in it:<ul>{names}</ul>')
    if problems:
        names = "".join(f"<li><code>{esc(path)}</code>: {esc(why)}</li>"
                        for path, why in problems[:10])
        notes.append(f'{len(problems)} file{"" if len(problems) == 1 else "s"} in it '
                     f'{"does" if len(problems) == 1 else "do"} not read; '
                     f'{"it is" if len(problems) == 1 else "they are"} restored as '
                     f'{"it is" if len(problems) == 1 else "they are"} and named on every '
                     f'page, the way the journal names such a file:<ul>{names}</ul>')
    warn = "".join(f'<p class="notice">{n}</p>' for n in notes)
    body = f"""<div class="card"><h2>Restore a backup</h2>
<p>Made on {esc(made)} by Plainbook {esc(manifest.get("version") or "?")}.</p>
{warn}
<table><thead><tr><th></th><th class="num">the journal now</th>
<th class="num">the backup</th></tr></thead><tbody>{rows}</tbody></table>
<p><form method="post" action="/restore/{U(token)}" style="display:inline"
 onsubmit="this.querySelector('button').disabled = true">
<button class="btn primary">Restore this journal</button></form> {cancel}</p>
<p class="caption">The journal you have now is not deleted: it goes to the trash
whole, and Accounts, Backup puts it back.</p></div>"""
    return page("Restore", body, "accounts")


def multipart_file(path, kind, out):
    """Takes the one file a form sent out of the body saved at `path` into
    `out`. The backup form holds nothing but the file, so the body is one part;
    the manifest of the backup checks every byte of what comes out."""
    m = re.search(r'boundary="?([^";]+)"?', kind)
    if not m:
        raise backup.BackupError("the form did not send a file")
    mark = b"--" + m.group(1).encode("latin-1")
    with open(path, "rb") as f:
        head = f.read(16384)
        start = head.find(b"\r\n\r\n") + 4
        if not head.startswith(mark + b"\r\n") or start < 4:
            raise backup.BackupError("the form did not send a file")
        size = os.fstat(f.fileno()).st_size
        at = max(0, size - len(mark) - 1024)
        f.seek(at)
        close = f.read().rfind(b"\r\n" + mark + b"--")
        if close < 0 or at + close < start:
            raise backup.BackupError("the file did not arrive whole")
        f.seek(start)
        left = at + close - start
        with open(out, "wb") as target:
            while left:
                chunk = f.read(min(left, 1 << 20))
                if not chunk:
                    raise backup.BackupError("the file did not arrive whole")
                target.write(chunk)
                left -= len(chunk)


def put_back_journal(data):
    try:
        backup.put_back(ROOT, one(data, "name"))
    except backup.BackupError as e:
        raise RecordError(str(e))
    except OSError as e:
        raise RecordError(f"the journal could not be moved ({e.strerror or e})")
    drop_cache()
    return "Journal put back. The one it replaced is in the trash, and can be put back too."


def is_plainbook(port):
    """Whether what listens on the port answers as a Plainbook, by its Server
    header. HEAD is answered at once, with the header, where GET / would draw
    the front page, which a large journal may not finish in the time."""
    import http.client
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=2)
    try:
        conn.request("HEAD", "/", headers={"Host": f"localhost:{port}"})
        return (conn.getresponse().getheader("Server") or "").startswith("Plainbook")
    except (OSError, http.client.HTTPException):
        return False
    finally:
        conn.close()


def hand_over(url, path):
    """Sends a backup file the journal was opened with (a double click on it)
    to the journal running at url, and opens the page that shows it."""
    import http.client
    where = "/accounts"
    port = urllib.parse.urlsplit(url).port
    # a backup is every record of the owner: another program gets none of it
    if not is_plainbook(port):
        print(f"The program at port {port} is not Plainbook: {path} was not handed to it.")
        return
    try:
        with open(path, "rb") as f:
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=600)
            conn.request("POST", "/backup/upload", body=f, headers={
                "Host": f"localhost:{port}",
                "Content-Type": "application/octet-stream",
                "Content-Length": str(os.fstat(f.fileno()).st_size)})
            answer = conn.getresponse()
            if answer.status == 303 and (answer.getheader("Location") or "").startswith("/restore/"):
                where = answer.getheader("Location")
            else:
                print(f"The program at port {port} did not take {path}: "
                      f"is it an older Plainbook, or not Plainbook at all?")
    except OSError as e:
        print(f"Plainbook could not hand {path} to the journal: {e}")
    open_journal(url + where)


def add_pair(data):
    pair = one(data, "pair").upper()
    if not re.match(r"^[A-Z0-9.\-]{2,20}$", pair):
        raise RecordError("pair: latin letters, digits, dot or dash")
    store.save_pairs(ROOT, store.all_pairs(ROOT) + [pair])
    return f"Pair {pair} added."


def add_catalogue_pairs(data):
    known = {s for _, symbols in flags.CATALOGUE for s in symbols}
    ticked = [p for p in data.get("pair", []) if p in known]
    if not ticked:
        raise RecordError("nothing was ticked")
    had = set(store.all_pairs(ROOT))
    store.save_pairs(ROOT, store.all_pairs(ROOT) + ticked)
    n = len(set(ticked) - had)
    return f"{n} pair{'' if n == 1 else 's'} added."


def remove_pair(data):
    pair = one(data, "pair").upper()
    # a pair written by hand in the file may be in lower case
    store.save_pairs(ROOT, [p for p in store.all_pairs(ROOT) if p.strip().upper() != pair])
    return f"Pair {pair} removed from the suggestion list."


# a word of a list: no line breaks, no header trouble, short enough for a select
_WORD = re.compile(r"^[^\s][^\n\r:]{0,23}\Z")


# what each list of the trade form holds, one and several, for the answers
LIST_NOUNS = {"styles": ("style", "styles"), "timeframes": ("timeframe", "timeframes"),
              "execution": ("execution format", "execution formats")}


def _kind(data):
    kind = one(data, "kind")
    if kind not in store.VOCABULARY:
        raise RecordError("no such list")
    return kind


def set_stop_edge(data):
    """The stop edge from the slider. Every figure that hangs on it is
    worked out on the next look, the old months included, since nothing
    computable is stored."""
    edge = store.save_stop_edge(ROOT, one(data, "stop_edge"))
    drop_cache()
    return f"A stop is the stop up to -{edge:g} R now."


def add_word(data):
    kind, word = _kind(data), one(data, "word")
    if not _WORD.match(word):
        raise RecordError(f"a {LIST_NOUNS[kind][0]} of up to 24 characters, without a colon")
    words = list_words(kind)
    if word.lower() in {w.lower() for w in words}:
        raise RecordError(f"{word} is already in the list")
    store.save_words(ROOT, kind, words + [word])
    return f"{word} is offered in the trade form now."


def remove_word(data):
    """One entry off a list, or every entry ticked in it."""
    kind = _kind(data)
    picked = list(dict.fromkeys(w.strip() for w in data.get("word", []) if w.strip()))
    if not picked:
        raise RecordError("nothing was selected")
    words = list_words(kind)
    missing = [w for w in picked if w not in words]
    if missing:
        raise RecordError(f"{missing[0]} is not in the list")
    left = [w for w in words if w not in picked]
    if kind == "styles" and not left:
        raise RecordError("a trade needs a style: keep at least one in the list")
    store.save_words(ROOT, kind, left)
    if len(picked) == 1:
        return f"{picked[0]} is no longer offered in the trade form."
    return f"{len(picked)} {LIST_NOUNS[kind][1]} are no longer offered."


# --- sharing ---------------------------------------------------------------
# What a trader is shown is built in share.py, which holds no money at all.
# Here is only the way to it: the preview you look at before sending anything,
# and the file the button downloads.
#
# The preview and the file are the same document built twice. The preview
# points at the journal for its pictures, so it opens at once; the download
# carries them inside itself, so it opens on a machine that has no journal.


def share_href(where, q, **changes):
    """The same address with those fields changed. A field set to None goes."""
    params = {k: v[:] for k, v in q.items()}
    for name, value in changes.items():
        if value is None:
            params.pop(name, None)
        else:
            params[name] = [value]
    query = urllib.parse.urlencode(params, doseq=True)
    return where + ("?" + query if query else "")


def share_switch(where, q, shots):
    """Whether the screenshots go with the file.

    They are the reason to send a trade at all, and they are nearly all of the
    weight, so a long selection is offered without them: every trade still
    stands in the file and opens from the list, in text."""
    here = '<a class="on" href="{href}">{word}</a>'
    there = '<a href="{href}">{word}</a>'
    parts = []
    for value, word in (("1", "With screenshots"), ("0", "Without screenshots")):
        shape = here if (value == "1") == bool(shots) else there
        parts.append(shape.format(href=esc(share_href(where, q, shots=value)),
                                  word=word))
    return "".join(parts)


# The button that saves a document. A plain link would hand the whole wait to
# the browser, which shows nothing at all until the file has arrived: press it
# on a journal of fifty megabytes and the only sign of life is that nothing
# happens. So the file is fetched by the page instead, the button says how far
# it has got, and the browser is handed a finished file to save.
#
# It lives here and not in share.py because it belongs to the preview: the
# document that leaves the journal carries only the small script that opens a
# trade from its line of the list (GO_SCRIPT in share.py), nothing that reaches
# the network.
SHARE_SCRIPT = """
async function share_save(link){
  if (link.dataset.busy) return;
  if (!window.fetch || !window.URL || !URL.createObjectURL){
    location.href = link.href;                 // an old browser: the plain way
    return;
  }
  link.dataset.busy = "1";
  const said = link.textContent;
  link.classList.add("busy");
  link.textContent = "Building the file...";
  try {
    const answer = await fetch(link.href);
    if (!answer.ok) throw new Error(answer.status);
    const size = Number(answer.headers.get("Content-Length") || 0);
    let file;
    if (size && answer.body && answer.body.getReader){
      const reader = answer.body.getReader();
      const parts = [];
      let got = 0;
      for (;;){
        const step = await reader.read();
        if (step.done) break;
        parts.push(step.value);
        got += step.value.length;
        link.textContent = "Building the file... " +
                           Math.round(100 * got / size) + "%";
      }
      file = new Blob(parts, {type: "text/html"});
    } else {
      file = await answer.blob();
    }
    const url = URL.createObjectURL(file);
    const save = document.createElement("a");
    save.href = url;
    save.download = link.dataset.name || "plainbook.html";
    save.click();
    // the browser needs the address until it has written the file out
    setTimeout(() => URL.revokeObjectURL(url), 20000);
    link.textContent = "Saved";
  } catch (e) {
    link.textContent = "Could not build it";
  }
  setTimeout(() => { link.textContent = said; }, 2500);
  link.classList.remove("busy");
  delete link.dataset.busy;
}
"""


def share_bar(where, q, back, size, shots=None, name="", stretch=""):
    """The strip above a preview: what the file will weigh, whether the
    screenshots go with it, the button that saves it, and for a selection
    the stretch of the journal it is cut to.

    It is added to the preview by the server and never to the document, so
    what is sent carries no buttons and no addresses of this machine."""
    if size is None:
        word = "Nothing in this stretch: pick another one."
        save = ""
    else:
        word = (f'This is what leaves the journal, about '
                f'{esc(share.size_text(size))} as a file.')
        save = (f'<a class="primary" href="{esc(share_href(where, q, file="1"))}" '
                f'data-name="{esc(name)}" '
                f'onclick="share_save(this); return false">Download</a>')
    switch = share_switch(where, q, shots) if shots is not None else ""
    return (f'<script>{SHARE_SCRIPT}</script>'
            f'<div class="bar"><span class="word">{word}</span>{switch}{save}'
            f'<a href="{esc(back)}">Back</a>{stretch}</div>')


# The stretch a selection is cut to before it leaves, counted back from today.
# Pressed from the front page, Share would otherwise offer the whole journal,
# and what is shown to another trader is nearly always the last trades. The
# fields are the share's own: `from` and `to` of the front page are months and
# are read that way by every tab, so a day does not go into them.
STRETCH_FIELDS = ("start", "end", "last")
DAY = re.compile(r"\d{4}-\d{2}-\d{2}$")


def share_stretch(q):
    """The stretch read off the address: the first day, the last day, and
    the count of the latest trades, each empty when not asked for."""
    start = (q.get("start") or [""])[0]
    end = (q.get("end") or [""])[0]
    last = (q.get("last") or [""])[0]
    return (start if DAY.match(start) else "",
            end if DAY.match(end) else "",
            int(last) if last.isascii() and last.isdigit() and 0 < len(last) < 7
            and int(last) > 0 else 0)


def cut_to_stretch(trades, q, by_exit=False):
    """The trades of the stretch: by the entry, as the list goes, or by the
    exit, as the figures of the Statistics tab go (invariant 12)."""
    start, end, last = share_stretch(q)
    if by_exit:
        trades = [t for t in trades if t.closed]
    day = (lambda t: t.closed) if by_exit else (lambda t: t.opened)
    if start:
        trades = [t for t in trades if f"{day(t):%Y-%m-%d}" >= start]
    if end:
        trades = [t for t in trades if f"{day(t):%Y-%m-%d}" <= end]
    if last:
        trades = sorted(trades, key=day)[-last:]
    return trades


def stretch_row(q, where="/share/journal"):
    """The ways to cut the selection: the latest trades by count, the last
    days by the calendar, everything, and two dates of your own.

    A choice here replaces the months of the front page, a period of the
    Statistics tab and any other stretch; whether the screenshots go stays
    as it was set."""
    today = journal().now().date()
    def back(days):
        return (today - timedelta(days=days)).isoformat()
    clear = {name: None for name in
             STRETCH_FIELDS + ("from", "to", "closed", "file")}
    choices = [("Last 10 trades", {"last": "10"}),
               ("Last 25 trades", {"last": "25"}),
               ("Week", {"start": back(7)}),
               ("Month", {"start": back(30)}),
               ("3 months", {"start": back(91)}),
               ("Year", {"start": back(365)}),
               ("Everything", {})]
    start, end, last = share_stretch(q)
    now = {"last": str(last)} if last else {}
    if start and not end and not last:
        now = {"start": start}
    elif end:
        now = None
    whole = not (start or end or last or any(
        (q.get(name) or [""])[0] for name in ("from", "to", "closed")))
    links = ""
    for word, changes in choices:
        lit = ' class="on"' if changes == now and (changes or whole) else ""
        href = share_href(where, q, **{**clear, **changes})
        links += f'<a{lit} href="{esc(href)}">{word}</a>'
    kept = "".join(
        f'<input type="hidden" name="{esc(name)}" value="{esc(value)}">'
        for name, values in q.items() if name not in clear for value in values)
    return (f'<div class="stretch"><span class="word">Stretch</span>{links}'
            f'<form method="get" action="{where}">{kept}'
            f'<input type="date" name="start" value="{esc(start)}" '
            f'aria-label="from the day">'
            f'<span class="word">to</span>'
            f'<input type="date" name="end" value="{esc(end)}" '
            f'aria-label="to the day">'
            f'<button type="submit">Show</button></form></div>')


def share_wanted(q, trades=None):
    """The two things read off the address: the file itself, and the pictures.

    They go with every document unless the strip over the preview leaves
    them out: they are what a trade is shown for, and a selection that
    dropped them on its own past a count read as a file that had lost them.
    The weight is said in the strip, so a long stretch is a choice made with
    the figure in sight."""
    asked = (q.get("shots") or [""])[0]
    carry = (q.get("file") or [""])[0] == "1"
    return carry, asked != "0"


def share_books():
    """The playbook of a trade, read once each: a selection of forty trades
    would otherwise read the same file forty times."""
    seen = {}

    def book_of(t):
        if not t.playbook:
            return None
        if t.playbook not in seen:
            seen[t.playbook] = playbook_of_trade(t)
        return seen[t.playbook]
    return book_of


def share_name(stem):
    """The name the file is saved under. Ids are file names already, so this
    only keeps the header simple."""
    stem = re.sub(r"[^A-Za-z0-9._-]+", "-", stem).strip("-") or "journal"
    return f"plainbook-{stem}.html"


def share_trade(trade_id, q):
    """One trade whole, the way it is given to another trader."""
    j = journal()
    t = next((x for x in j.trades if x.id == trade_id), None)
    if t is None:
        return None
    carry, _ = share_wanted(q)
    name = share_name(t.id)
    note = ""
    if not carry:
        note = share_bar(f"/share/trade/{U(t.id)}", q,
                         f"/trade/{U(t.id)}{way_keep(q)}",
                         share.weigh(ROOT, [t]), name=name)
    # Lite has no checklist to give: the playbook is not even read
    book = playbook_of_trade(t) if t.playbook and not lite() else None
    return name, share.trade_document(ROOT, j, t, book, carry, note,
                                      rules=not lite())


# The card is one picture, made in the browser: the SVG of the page is drawn
# on a canvas and the canvas written out as a PNG. card_png is a function of
# its own so that tools/browser_check.mjs can call it and read what comes
# out. Nothing here reaches the network, and a canvas that has only ever
# held an SVG without foreignObject is not tainted, so toBlob works.
CARD_SCRIPT = """
// the server can only guess how wide the fonts of this machine draw the pair:
// here it is measured, and a name past its room is pressed back into it, so
// that it never reaches the candle and the code in it
function card_fit(){
  const name = document.getElementById("card-pair");
  const room = Number(name.dataset.room);
  if (name.getComputedTextLength() > room){
    name.setAttribute("textLength", room);
    name.setAttribute("lengthAdjust", "spacingAndGlyphs");
  }
}
document.addEventListener("DOMContentLoaded", card_fit);
// the chosen background may be far along its row: the row opens on it
document.addEventListener("DOMContentLoaded", function(){
  const on = document.querySelector(".rail .thumb.on");
  if (!on) return;
  const rail = on.closest(".rail");
  rail.scrollLeft = on.getBoundingClientRect().left - rail.getBoundingClientRect().left
    - (rail.clientWidth - on.offsetWidth) / 2;
});
// A picture of the owner's is only known to be one by its signature and its
// end, so before a file is made of the card it is opened here: a picture that
// does not decode would come out as a broken-image mark on the card.
const CARD_BROKEN = "This picture does not open";
function card_opens(){
  return new Promise(function(resolve, reject){
    const placed = document.querySelector("#card-svg image");
    if (!placed) { resolve(); return; }
    // decode(), not onload: a browser fires load as soon as the header of a
    // picture reads, and finds the rest wanting only when it draws it
    const probe = new Image();
    probe.src = placed.getAttribute("href");
    probe.decode().then(resolve, function(){ reject(new Error(CARD_BROKEN)); });
  });
}
document.addEventListener("DOMContentLoaded", function(){
  card_opens().catch(function(){
    document.querySelectorAll(".bar > button").forEach(function(b){
      b.textContent = CARD_BROKEN;
      b.disabled = true;
    });
  });
});
function card_png(){
  return card_opens().then(card_draw);
}
function card_draw(){
  return new Promise(function(resolve, reject){
    card_fit();
    const svg = document.getElementById("card-svg");
    const text = new XMLSerializer().serializeToString(svg);
    const img = new Image();
    img.onload = function(){
      const canvas = document.createElement("canvas");
      canvas.width = 1200;
      canvas.height = 675;
      canvas.getContext("2d").drawImage(img, 0, 0, 1200, 675);
      canvas.toBlob(function(blob){
        if (blob) resolve(blob); else reject(new Error("no picture"));
      }, "image/png");
    };
    img.onerror = function(){ reject(new Error("the card did not load")); };
    img.src = "data:image/svg+xml;charset=utf-8," + encodeURIComponent(text);
  });
}
function card_say(button, words){
  const said = button.dataset.said || button.textContent;
  button.dataset.said = said;
  button.textContent = words;
  clearTimeout(button.timer);
  button.timer = setTimeout(function(){ button.textContent = said; }, 2800);
}
async function card_copy(button){
  if (!navigator.clipboard || !window.ClipboardItem){
    card_say(button, "No copy here, use Download");
    return;
  }
  try {
    // the promise goes in unresolved: a browser keeps the click that asked
    // for the copy only until it has the picture
    await navigator.clipboard.write(
      [new ClipboardItem({"image/png": card_png()})]);
    card_say(button, "Copied");
  } catch (e) {
    card_say(button, e.message === CARD_BROKEN ? CARD_BROKEN
                                               : "Copy refused, use Download");
  }
}
async function card_save(button){
  try {
    const blob = await card_png();
    const url = URL.createObjectURL(blob);
    const save = document.createElement("a");
    save.href = url;
    save.download = button.dataset.name || "plainbook-card.png";
    save.click();
    // the browser needs the address until it has written the file out
    setTimeout(function(){ URL.revokeObjectURL(url); }, 20000);
    card_say(button, "Saved");
  } catch (e) {
    card_say(button, e.message === CARD_BROKEN ? CARD_BROKEN
                                               : "Could not make the picture");
  }
}
"""


def card_choice(q):
    """The background asked for in the address: "" for the standard one (the
    rocket), "plain", or the name of a picture of the owner's. A name that is
    not in the listing, a path included, is not read as one and gives the
    standard background."""
    asked = (q.get("bg") or [""])[0]
    if asked == "plain":
        return asked
    return asked if asked in store.card_pictures(ROOT) else ""


def card_href(trade_id, q, bg=""):
    """The address of the card of a trade, with the way back it was opened
    from kept and the background chosen."""
    keep = way_keep(q)
    more = f"bg={U(bg)}" if bg else ""
    return (f"/share/card/{U(trade_id)}{keep}"
            + (("&" if keep else "?") + more if more else ""))


def card_land(q, bg=""):
    """Where a form of the background row lands: the card it came from,
    on the background it names."""
    trade_id = (q.get("card") or [""])[0]
    if not store.safe_dir_name(trade_id):
        return "/"
    return card_href(trade_id, q, bg)


def card_form_action(what, trade_id, q):
    """Where a form of the background row posts to: the card it came from
    rides in the address, with its way back, as every form of a trade does."""
    keep = way_keep(q)
    return f"/card-picture/{what}?card={U(trade_id)}" + ("&" + keep[1:] if keep else "")


def card_backgrounds(t, r, q, chosen):
    """The row of backgrounds in the strip over the card: the standard one,
    the plain one and the owner's pictures, each a small link; the chosen one
    is marked. Adding and removing a picture are forms, so the row works
    with no script but the one that sends the file the moment it is picked."""
    def thumb(href, inner, word, on):
        current = ' aria-current="true"' if on else ""
        return (f'<a class="thumb{" on" if on else ""}" href="{esc(href)}" '
                f'title="{esc(word)}"{current}>{inner}</a>')

    def pic(href, inner, word, on, form=""):
        shown = word if len(word) <= 14 else word[:11] + "..."
        return (f'<span class="pic">{thumb(href, inner, word, on)}'
                f'<span class="cap">{esc(shown)}</span>{form}</span>')
    cells = [pic(card_href(t.id, q), share.card_thumb("rocket", t, r),
                 "Standard", not chosen),
             pic(card_href(t.id, q, "plain"), share.card_thumb("plain"),
                 "Plain", chosen == "plain")]
    for name in store.card_pictures(ROOT):
        image = f'<img src="/card-picture/{U(name)}" alt="" loading="lazy">'
        remove = (f'<form method="post" action="{esc(card_form_action("remove", t.id, q))}" '
                  f'onsubmit="return confirm(\'Remove this picture? The file moves to '
                  f'the .trash folder.\')">'
                  f'<input type="hidden" name="name" value="{esc(name)}">'
                  f'<input type="hidden" name="bg" value="{esc(chosen)}">'
                  f'<button class="x" title="Remove this picture" '
                  f'aria-label="Remove {esc(name)}">&times;</button></form>')
        cells.append(pic(card_href(t.id, q, name), image, name, chosen == name, remove))
    add = (f'<form class="up" method="post" action="{esc(card_form_action("add", t.id, q))}" '
           f'enctype="multipart/form-data"><label class="add">Add picture'
           f'<input type="file" name="picture" '
           f'accept="image/png,image/jpeg,image/gif,image/webp" '
           f'onchange="this.form.submit()"></label></form>')
    said = getattr(SAID, "text", "")
    if said:
        add += (f'<span class="word said" role="status">{esc(said)}</span>'
                f'<script>history.replaceState({{}}, "", '
                f'{js(getattr(SAID, "url", "/"))})</script>')
    return ('<div class="stretch bgs"><span class="word">Background</span>'
            f'<div class="rail">{"".join(cells)}</div>{add}</div>')


def share_card(trade_id, q):
    """The card of a closed trade, the page it is looked at on. None for a
    trade that is not there, one still open and one with no R, so that all
    three are answered alike."""
    j = journal()
    t = next((x for x in j.trades if x.id == trade_id), None)
    if t is None or not share.card_ready(j, t):
        return None
    r = j.r(t.id)
    chosen = card_choice(q)
    picture = ""
    if chosen not in ("", "plain"):
        picture = share.data_url(store.card_picture_path(ROOT, chosen))
        if not picture:
            chosen = ""
    # the title, the label and the name of the file are the card's own, made
    # in share.py: nothing about the trade is written here
    bar = (f'<script>{CARD_SCRIPT}</script>'
           f'<div class="bar"><span class="word">This is the picture that '
           f'leaves the journal: no money, no account.</span>'
           f'<button type="button" onclick="card_copy(this)">Copy image</button>'
           f'<button type="button" class="primary" '
           f'data-name="{esc(share.card_file_name(t))}" '
           f'onclick="card_save(this)">Download</button>'
           f'<a href="/trade/{U(t.id)}{esc(way_keep(q))}">Back</a>'
           f'{card_backgrounds(t, r, q, chosen)}</div>')
    return share.card_preview(share.card_title(t), bar,
                              share.trade_card_svg(t, r, picture, chosen == "plain"))


def share_plan(plan_id, q):
    """One plan whole: what was expected, what was done, and the trades
    taken under it, the way it is read back with another trader."""
    problems = []
    k = store.load_plan(ROOT, plan_id, problems)
    if k is None:
        return broken_record(problems, "plans", "/plans")
    j = journal()
    trades = plan_trades(j, k.id)
    carry, _ = share_wanted(q)
    name = share_name(k.id)
    note = ""
    if not carry:
        note = share_bar(f"/share/plan/{U(k.id)}", q, f"/plan/{U(k.id)}",
                         share.weigh_plan(ROOT, k), name=name)
    return name, share.plan_document(ROOT, j, k, trades, carry, note)


def share_filters(j, q):
    """The cut in words, for the line under the title of the document."""
    said = []
    for name, _, label in FILTER_FIELDS:
        value = (q.get(name) or [""])[0]
        if name == "account" and value:
            said.append(share.account_word(j.accounts.get(value)))
        elif value:
            said.append(f"{label} {value}")
    since = (q.get("from") or [""])[0]
    until = (q.get("to") or [""])[0]
    start, end, last = share_stretch(q)
    since, until = start or since, end or until
    if since and until:
        said.append(f"{since} to {until}")
    elif since:
        said.append(f"from {since}")
    elif until:
        said.append(f"to {until}")
    period = (q.get("closed") or [""])[0]
    if stats.grain_of(period):
        said.append(period_name(period, stats.grain_of(period)))
    if last:
        said.append(f"the last {last} trades")
    return " · ".join(said)


def share_selection(q, figures=False):
    """The journal as it is filtered right now: the figures, the list, and
    every trade under them.

    `figures` is the same file sent from the Statistics tab: the closed
    trades its figures count, a period of it and the stretch taken by the
    exit, and the way back is to the tab."""
    j = journal()
    if figures:
        where, back_to, title, word = ("/share/stats", "/stats", "Statistics",
                                       "statistics-")
        trades = [t for t in stats.closed_in(apply_filters(j, q),
                                             (q.get("closed") or [""])[0])
                  if not t.is_open]
    else:
        where, back_to, title, word = "/share/journal", "/", "Trades", "trades-"
        trades = apply_filters(j, q)
    trades = cut_to_stretch(trades, q, by_exit=figures)
    carry, shots = share_wanted(q, trades)
    said = share_filters(j, q)
    back = share_href(back_to, q, file=None, shots=None,
                      **{name: None for name in STRETCH_FIELDS})
    if not trades:
        # a selection with nothing in it keeps the strip, so that a stretch or
        # a filter can be changed; a file of nothing is not made. Only a file
        # carried to the browser has no strip to show
        if carry:
            return None
        note = share_bar(where, q, back, None, stretch=stretch_row(q, where))
        return "", share.document(title, esc(said), "", note)
    start, end, last = share_stretch(q)
    span = ([start or (q.get("from") or [""])[0], end or (q.get("to") or [""])[0]]
            if not last else [f"last-{last}"])
    stem = "-".join(x for x in span if x) or datetime.now().strftime("%Y-%m-%d")
    name = share_name(word + stem)
    note = ""
    if not carry:
        note = share_bar(where, q, back,
                         share.weigh(ROOT, trades, shots), shots, name,
                         stretch_row(q, where))
    return (name,
            share.selection_document(
                ROOT, j, trades, title,
                esc(said or "the whole journal"),
                None if lite() else share_books(), shots,
                carry, note, rules=not lite()))


def share_report(period, q):
    """A month or a quarter, with the conclusions written under it."""
    if not reports.is_period(period):
        return None
    head, body = reports.read(ROOT, period)
    if body is None:
        return None
    j = journal()
    r = reports.compose(ROOT, j, period, [])
    carry, shots = share_wanted(q, r.trades)
    name = share_name(period)
    note = ""
    if not carry:
        note = share_bar(f"/share/report/{U(period)}", q, f"/report/{U(period)}",
                         share.weigh(ROOT, r.trades, shots), shots, name)
    return (name,
            share.report_document(ROOT, j, r,
                                  reports.previous_conclusions(ROOT, period),
                                  share_books(), shots, carry, note))


# --- HTTP ------------------------------------------------------------------

def U(s):
    return urllib.parse.quote(str(s), safe="")


# the way back after a form: a path of this journal, no host, printable ASCII
# only (a Location header with other bytes cannot be sent: the redirect died
# half way and the connection answered twice)
_BACK = re.compile(r'/(?![/\\])[\x21-\x5b\x5d-\x7e]*')


class Handler(http.server.BaseHTTPRequestHandler):
    server_version = "Plainbook"
    protocol_version = "HTTP/1.1"
    timeout = 60          # a short body must not hold a thread for ever

    def log_message(self, fmt, *args):
        pass                                   # quiet: a server log is not needed

    # --- responses ---
    def _gone(self, what, tab="journal", back="/", problems=(), status=404):
        """A page for an address with nothing under it, instead of a bare
        phrase. With a problems list the record is there and does not read:
        the page names the file and the reason."""
        broken = broken_record(list(problems), tab, back)
        if broken:
            # looked at, the record is there and the page says why it is not
            # shown; a form posted at it is refused
            return self._send(broken, 200 if status == 404 else status)
        if lite_route(back):
            back = "/"                   # the list it belongs to is turned off
        body = (f'<div class="card"><h2>{esc(what[0].upper() + what[1:])}</h2>'
                f'<p>Nothing is here under that address: the record may have '
                f'been moved to the trash, or the address was mistyped.</p>'
                f'<p><a href="{back}">Back</a></p></div>')
        return self._send(page("Not found", body, tab), status)

    def _send(self, text, code=200, kind="text/html; charset=utf-8", headers=()):
        data = text.encode("utf-8") if isinstance(text, str) else text
        self._started = True
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("X-Content-Type-Options", "nosniff")
        # a page of another site may not load anything of the journal, a
        # missing record included: a picture that loads for a trade that
        # exists and fails for one that does not would tell it which days
        # and pairs were traded
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        if kind.startswith("text/html"):
            # no other site may frame the journal (clickjacking)
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Content-Security-Policy", "frame-ancestors 'none'")
        for name, value in headers:
            self.send_header(name, value)
        self.end_headers()
        try:
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _refuse(self, text, code, kind="text/plain; charset=utf-8"):
        """A refusal that was given before the body was read. The body is
        still on the connection, and a connection kept open would read it as
        the next request: with no Origin and a Host of the sender's choosing
        it would pass the checks above, so the connection is closed (a page
        of another site can put a whole request into the body of a form)."""
        self.close_connection = True
        return self._send(text, code, kind)

    def _go(self, where, said=""):
        """A redirect, and the word the next page says in the middle of itself."""
        if getattr(LITE_OFF, "hit", False):
            # the save of a hidden form went through, the owner's data is
            # written; the page it belonged to is not shown in Lite
            where = "/turned-off"
        if said:
            # the word goes into the query, before an anchor
            where, mark, anchor = where.partition("#")
            where += ("&" if "?" in where else "?") + "said=" + U(said) + mark + anchor
        if any(ord(c) < 0x20 or ord(c) >= 0x7f for c in where):
            where = "/"                        # no header splitting, no bytes a header cannot carry
        self._started = True
        self.send_response(303)
        self.send_header("Location", where)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _file(self, path):
        if not os.path.isfile(path):
            return self._send("no such file", 404, "text/plain; charset=utf-8")
        kind = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
                ".gif": "image/gif", ".webp": "image/webp"}.get(
                    os.path.splitext(path)[1].lower(), "application/octet-stream")
        # A screenshot keeps its name when the record is edited (idea-01.png
        # is whatever the first picture is now), so the browser may keep a
        # copy but asks every time; the answer is a few bytes when the file
        # has not changed, instead of megabytes on every look at a trade.
        info = os.stat(path)
        tag = f'"{info.st_mtime_ns:x}-{info.st_size:x}"'
        headers = [("ETag", tag), ("Cache-Control", "no-cache")]
        if self.headers.get("If-None-Match") == tag:
            self.send_response(304)
            for name, value in headers + [("Cross-Origin-Resource-Policy",
                                           "same-origin")]:
                self.send_header(name, value)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        with open(path, "rb") as f:
            self._send(f.read(), 200, kind, headers)

    def _other_site(self):
        """Whether a page of another site started this request: the browser
        says so in Sec-Fetch-Site, and a typed address or a bookmark says none."""
        return self.headers.get("Sec-Fetch-Site", "same-origin") not in ("same-origin", "none")

    def _share(self, parts, q):
        """The document of a record: the preview to look at, or the file
        itself when Download asks for it."""
        made = None
        tab, back = "journal", "/"
        if len(parts) == 3 and parts[1] == "trade" and store.safe_dir_name(parts[2]):
            made = share_trade(parts[2], q)
        elif len(parts) == 3 and parts[1] == "card" and store.safe_dir_name(parts[2]):
            # the card has no file form: its PNG is made in the browser, so
            # the page is the answer and `?file=1` changes nothing
            made = share_card(parts[2], q)
        elif len(parts) == 3 and parts[1] == "report" and store.safe_dir_name(parts[2]):
            made = share_report(parts[2], q)
            tab, back = "reports", "/reports"
        elif len(parts) == 3 and parts[1] == "plan" and store.safe_dir_name(parts[2]):
            made = share_plan(parts[2], q)
            tab, back = "plans", "/plans"
        elif len(parts) == 2 and parts[1] == "journal":
            made = share_selection(q)
        elif len(parts) == 2 and parts[1] == "stats":
            made = share_selection(q, figures=True)
            tab, back = "stats", "/stats"
        if made is None:
            return self._gone("nothing to share", tab, back)
        if isinstance(made, str):
            return self._send(made)         # the page of a file that does not read
        name, text = made
        if (q.get("file") or [""])[0] != "1":
            return self._send(text)
        if self._other_site():
            return self._send("foreign origin", 403, "text/plain; charset=utf-8")
        return self._send(text, 200, "text/html; charset=utf-8",
                          [("Content-Disposition",
                            f'attachment; filename="{name}"')])

    def _send_backup(self):
        """The backup, written to a nameless file next to the journal and sent
        from there: a journal of screenshots is too big to hold in memory."""
        # .restore, not the root: on Windows the file has a name, and a
        # journal killed while writing it would leave the whole of it there
        folder = os.path.join(ROOT, backup.STAGE)
        os.makedirs(folder, exist_ok=True)
        with tempfile.TemporaryFile(dir=folder) as f:
            with _WRITES:           # not between the pictures and the record
                backup.make(ROOT, f)
            size = f.tell()
            f.seek(0)
            self._started = True
            self.send_response(200)
            for name, value in (("Content-Type", "application/octet-stream"),
                                ("Content-Length", str(size)),
                                ("Content-Disposition",
                                 f'attachment; filename="{backup.file_name()}"'),
                                ("Cache-Control", "no-store"),
                                ("X-Content-Type-Options", "nosniff"),
                                ("Cross-Origin-Resource-Policy", "same-origin")):
                self.send_header(name, value)
            self.end_headers()
            try:
                shutil.copyfileobj(f, self.wfile, 1 << 20)
            except (BrokenPipeError, ConnectionResetError):
                pass

    def _receive_backup(self):
        """Saves an uploaded backup, unpacks it and leads to the page that
        shows it: the form of the Backup card sends it as a form, a double
        click on the file (hand_over) as the bare file."""
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if length <= 0:
            return self._refuse("bad length", 400)
        token, base = backup.new_stage(ROOT)
        upload, source = os.path.join(base, "upload"), os.path.join(base, "file")
        try:
            # the body, the file taken out of it, then the files unpacked
            if 2 * length + (64 << 20) > shutil.disk_usage(ROOT).free:
                self.close_connection = True       # the body is not read
                raise backup.BackupError("not enough free space to receive it")
            left = length
            with open(upload, "wb") as out:
                while left:
                    chunk = self.rfile.read(min(left, 1 << 20))
                    if not chunk:
                        raise backup.BackupError("the file did not arrive whole")
                    out.write(chunk)
                    left -= len(chunk)
            kind = self.headers.get("Content-Type") or ""
            if kind.startswith("multipart/form-data"):
                multipart_file(upload, kind, source)
                os.remove(upload)
            else:
                os.rename(upload, source)
            backup.unpack(ROOT, token, source)
        except backup.BackupError as e:
            self.close_connection = True       # the body may be left unread
            backup.refuse(ROOT, token, str(e))
        except OSError as e:
            self.close_connection = True
            backup.refuse(ROOT, token, f"the file could not be saved ({e.strerror or e})")
        finally:
            for path in (upload, source):
                if os.path.exists(path):
                    os.remove(path)
        return self._go(f"/restore/{U(token)}")

    def _add_card_picture(self, raw, kind, q):
        """A picture picked on the card page: the one file a multipart form
        sends, kept if its bytes are a picture, and the card shown on it."""
        try:
            if len(raw) > store.CARD_PICTURE_MAX + (64 << 10):
                # the most a picture can be, and what a form wraps round it:
                # said before anything is parsed
                raise RecordError(f"That picture is {len(raw) / 1048576:.1f} MB, and "
                                  f"{store.CARD_PICTURE_MAX >> 20} MB is the most a card takes.")
            head = b"Content-Type: " + kind.encode("latin-1") + b"\r\n\r\n"
            message = email.parser.BytesParser(policy=email.policy.HTTP).parsebytes(
                head + raw)
            part = next((p for p in message.iter_parts()
                         if p.get_param("name", header="content-disposition") == "picture"),
                        None) if message.is_multipart() else None
            if part is None:
                raise RecordError("The form did not send a picture.")
            name = part.get_filename() or "picture"
            kept = store.save_card_picture(ROOT, name, part.get_payload(decode=True) or b"")
        except (RecordError, ValueError) as e:
            return self._send(page("Error", refused_page(e, {})), 400)
        return self._go(card_land(q, kept), "Picture added")

    def _same_origin(self):
        """A simple guard against another page in the same browser."""
        origin = self.headers.get("Origin") or self.headers.get("Referer") or ""
        if not origin:
            return True
        return urllib.parse.urlsplit(origin).netloc in self._own_hosts()

    def _own_hosts(self):
        """The names this server answers to: the port it was bound to, which
        is PORT outside the tests."""
        port = self.server.server_address[1]
        return (f"127.0.0.1:{port}", f"localhost:{port}")

    def _own_host(self):
        """A guard against DNS rebinding. A page of another site can point its
        own name at 127.0.0.1 and then read this journal as a page of that
        site, since the browser sees one origin; the Host header it sends
        still carries the foreign name, and that is refused here."""
        return (self.headers.get("Host") or "") in self._own_hosts()

    # --- routes ---
    def _last_resort(self):
        """Whatever slipped past the handlers: the traceback goes to the
        terminal and the browser gets a page, not a dropped connection."""
        self.close_connection = True
        # an edit applied in place to the cached journal may not have reached
        # the disk, and the file signature would still match: read again
        drop_cache()
        traceback.print_exc()
        if not self._started:
            try:
                self._send(page("Error", '<div class="card"><h2>Error</h2>'
                                '<p>Something went wrong on this page.</p>'
                                '<p><a href="/">Back</a></p></div>'), 500)
            except Exception:
                pass

    def do_GET(self):
        self._started = False
        try:
            self._do_GET()
        except Exception:
            self._last_resort()

    def do_POST(self):
        self._started = False
        try:
            self._do_POST()
        except Exception:
            self._last_resort()

    def _do_GET(self):
        if not self._own_host():
            return self._refuse("foreign host", 403)
        parsed = urllib.parse.urlparse(self.path)
        path = urllib.parse.unquote(parsed.path)
        q = urllib.parse.parse_qs(parsed.query)
        parts = [c for c in path.split("/") if c]
        if self.headers.get("Sec-Fetch-Site", "same-origin") != "same-origin":
            # what the journal says after a form arrives by its own redirect;
            # a link from elsewhere must not put its sentence in the
            # journal's mouth
            for name in ("said", "m", "bad"):
                q.pop(name, None)
        # the word a form left in the address is taken out of the query here,
        # so that no page counts it as a filter of its own
        SAID.text = (q.pop("said", [""]) or [""])[0][:60]
        SAID.url = parsed.path + ("?" + urllib.parse.urlencode(q, doseq=True)
                                  if q else "")
        # the thread serves the whole connection: a hidden POST before this
        # GET must not send its redirects to the short page
        LITE_OFF.hit = False

        if path == "/turned-off" and not lite():
            # a tab left on the short page after Lite was switched off
            return self._go("/", SAID.text)
        if path == "/turned-off" or lite_route(routed_path(parts, path)):
            return self._send(turned_off_page())
        if path == "/":
            return self._send(home_page(q))
        if path == "/stats":
            return self._send(stats_page(q))
        if path == "/search":
            return self._send(search_page(q))
        if parts and parts[0] == "share":
            return self._share(parts, q)
        if len(parts) == 2 and parts[0] == "card-picture":
            # served only under a name the listing holds, as the thumbnails
            # of the background row ask for it
            shown = store.card_picture_path(ROOT, parts[1])
            return self._file(shown) if shown else self._gone("no such picture")
        if path == "/backup" + backup.SUFFIX:
            # a page of another site may not start a download of the journal
            if self._other_site():
                return self._send("foreign origin", 403, "text/plain; charset=utf-8")
            return self._send_backup()
        if len(parts) == 2 and parts[0] == "restore":
            shown = restore_page(parts[1])
            return self._send(shown) if shown else self._gone(
                "no such restore", "accounts", "/accounts")
        if path == "/export.csv":
            # the records as a file: no more for another site than the backup
            if self._other_site():
                return self._send("foreign origin", 403, "text/plain; charset=utf-8")
            j = journal()
            stamp = datetime.now().strftime("%Y-%m-%d")
            # a period cut is by the exit, as on the Statistics tab it was
            # counted: the file is the selection and not the months around it
            rows = stats.closed_in(apply_filters(j, q), (q.get("closed") or [""])[0])
            return self._send(export_csv(j, rows), 200,
                              "text/csv; charset=utf-8",
                              [("Content-Disposition",
                                f'attachment; filename="plainbook-{stamp}.csv"')])
        if path == "/reports":
            return self._send(reports_page())
        if path == "/cards":
            return self._send(cards_page(q))
        # a card is read, and /edit is its form; one with no file opens as the form
        if len(parts) in (2, 3) and parts[0] == "card" and parts[2:] in ([], ["edit"]):
            try:
                day = day_from_url(parts[1])
            except RecordError as e:
                return self._gone(str(e), "cards", "/cards")
            return self._send(card_page(day, (q.get("report") or [""])[0],
                                        len(parts) == 3))
        if len(parts) in (2, 3) and parts[0] == "week" and parts[2:] in ([], ["edit"]):
            try:
                key = week_from_url(parts[1])
            except RecordError as e:
                return self._gone(str(e), "cards", "/cards")
            return self._send(week_page(key, (q.get("report") or [""])[0],
                                        len(parts) == 3))
        if path == "/accounts":
            return self._send(accounts_page((q.get("m") or [""])[0],
                                            (q.get("bad") or [""])[0] == "1",
                                            (q.get("at") or [""])[0]))
        if len(parts) == 3 and parts[0] == "account" and parts[2] == "rules":
            shown = rules_page(parts[1]) if store.safe_dir_name(parts[1]) else None
            return self._send(shown) if shown else self._gone("no such account", "accounts", "/accounts")
        if path == "/playbooks":
            return self._send(playbooks_page())
        if path == "/playbook/new":
            return self._send(page("New playbook", playbook_form(None, new_token()),
                                   "playbooks"))
        if len(parts) == 2 and parts[0] == "playbook":
            shown = playbook_page(parts[1])
            return self._send(shown) if shown else self._gone("no such playbook", "playbooks", "/playbooks")
        if len(parts) == 3 and parts[0] == "playbook" and parts[2] == "edit":
            if not store.safe_dir_name(parts[1]):
                return self._gone("bad playbook id", status=400)
            problems = []
            p = store.load_playbook(ROOT, parts[1], problems)
            if p is None:
                return self._gone("no such playbook", "playbooks", "/playbooks", problems)
            return self._send(page("Edit playbook", playbook_form(p, new_token()),
                                   "playbooks"))
        if len(parts) == 3 and parts[0] == "playbook-shot":
            if not store.safe_dir_name(parts[1]):
                return self._send("bad playbook id", 400, "text/plain; charset=utf-8")
            return self._file(os.path.join(store.playbook_dir(ROOT, parts[1]),
                                           store.SHOTS, os.path.basename(parts[2])))
        if len(parts) == 4 and parts[0] == "playbook" and parts[2] == "version":
            shown = playbook_version_page(parts[1], parts[3])
            return self._send(shown) if shown else self._gone(
                "no such version", "playbooks",
                f"/playbook/{U(parts[1])}" if store.safe_dir_name(parts[1])
                and os.path.isdir(store.playbook_dir(ROOT, parts[1])) else "/playbooks")
        if path == "/plans":
            return self._send(plans_page(q))
        if path == "/plan/new":
            return self._send(page("New plan", plan_form(None, new_token()),
                                     "plans"))
        if len(parts) == 2 and parts[0] == "plan":
            shown = plan_page(parts[1])
            return self._send(shown) if shown else self._gone("no such plan", "plans", "/plans")
        if len(parts) == 3 and parts[0] == "plan" and parts[2] == "edit":
            if not store.safe_dir_name(parts[1]):
                return self._gone("bad plan id", status=400)
            problems = []
            k = store.load_plan(ROOT, parts[1], problems)
            if k is None:
                return self._gone("no such plan", "plans", "/plans", problems)
            return self._send(page("Edit plan", plan_form(k, new_token()), "plans"))
        if len(parts) == 3 and parts[0] == "plan-shot":
            if not store.safe_dir_name(parts[1]):
                return self._send("bad plan id", 400, "text/plain; charset=utf-8")
            return self._file(os.path.join(store.plan_dir(ROOT, parts[1]),
                                           store.SHOTS,
                                           os.path.basename(parts[2])))
        if path == "/open-count":
            return self._send(str(len(journal().open_trades())), 200,
                              "text/plain; charset=utf-8")
        if len(parts) == 2 and parts[0] == "trade":
            shown = trade_page(parts[1], q)
            return self._send(shown) if shown else self._gone("no such trade")
        if path == "/notes":
            return self._send(notes_page())
        if path == "/note/new":
            return self._send(page("New note", note_form(None, new_token()),
                                   "notes"))
        if len(parts) == 2 and parts[0] == "note":
            shown = note_page(parts[1])
            return self._send(shown) if shown else self._gone("no such note", "notes", "/notes")
        if len(parts) == 3 and parts[0] == "note" and parts[2] == "edit":
            if not store.safe_dir_name(parts[1]):
                return self._gone("bad note id", status=400)
            problems = []
            n = store.load_note(ROOT, parts[1], problems)
            if n is None:
                return self._gone("no such note", "notes", "/notes", problems)
            return self._send(page("Edit note", note_form(n, new_token()), "notes"))
        if len(parts) == 3 and parts[0] == "note-shot":
            if not store.safe_dir_name(parts[1]):
                return self._send("bad note id", 400, "text/plain; charset=utf-8")
            return self._file(os.path.join(store.note_dir(ROOT, parts[1]),
                                           store.SHOTS, os.path.basename(parts[2])))
        if len(parts) == 2 and parts[0] == "report":
            shown = report_page(parts[1])
            return self._send(shown) if shown else self._gone("no such report", "reports", "/reports")
        if path == "/new":
            # with no account to put it on, the form could only be refused,
            # after everything had been typed into it
            usable = any(not a.archived for a in journal().accounts.values())
            body = (trade_form(None, new_token()) if usable else
                    '<div class="card"><h2>Create an account first</h2>'
                    '<p>A trade is written on an account: add one on the '
                    '<a href="/accounts">Accounts</a> tab.</p></div>')
            return self._send(page("New trade", body, "journal"))
        if len(parts) == 2 and parts[0] in ("edit", "close"):
            t = next((x for x in journal().trades if x.id == parts[1]), None)
            if t is None:
                return self._gone("no such trade")
            token = new_token()
            keep = way_keep(q)
            if parts[0] == "close" and not t.is_open:
                return self._go(f"/edit/{U(t.id)}{keep}")
            body = (trade_form(t, token, keep) if parts[0] == "edit"
                    else close_form(t, token, keep, (q.get("back") or [""])[0]))
            return self._send(page("Edit trade" if parts[0] == "edit" else "Close trade",
                                   body, "journal", home=home_href(q)))
        if len(parts) == 3 and parts[0] == "shot":
            if not store.safe_dir_name(parts[1]):
                return self._send("bad trade id", 400, "text/plain; charset=utf-8")
            return self._file(os.path.join(store.shots_dir(ROOT, parts[1]),
                                           os.path.basename(parts[2])))
        if len(parts) == 3 and parts[0] == "draft":
            try:
                folder = draft_dir(parts[1])
            except ValueError:
                return self._send("bad token", 400)
            return self._file(os.path.join(folder, os.path.basename(parts[2])))
        return self._gone("no such page")

    def _do_POST(self):
        # the word of the last GET on this connection must not ride on the
        # error page of this form
        SAID.text = SAID.url = ""
        LITE_OFF.hit = False
        if not self._own_host() or not self._same_origin():
            return self._refuse("foreign origin", 403)
        if self.headers.get("Transfer-Encoding"):
            # a body of chunks is not read here, and would be read as requests
            return self._refuse("chunked bodies are not taken", 411)
        parsed = urllib.parse.urlparse(self.path)
        path = urllib.parse.unquote(parsed.path)
        # a stale tab may still post a hidden form: the save is the owner's
        # data and a pasted screenshot is not asked for twice, so it goes
        # through and only the page that follows is the short one
        q = urllib.parse.parse_qs(parsed.query)
        parts = [c for c in path.split("/") if c]
        LITE_OFF.hit = lite_route(routed_path(parts, path))
        if path == "/backup/upload":
            # a backup is the size of the journal, so it goes to the disk as
            # it arrives instead of into memory under the limit of a form
            return self._receive_backup()
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            return self._refuse("bad length", 400)
        if length < 0:
            return self._refuse("bad length", 400)
        if length > SHOT_LIMIT:
            if path == "/card-picture/add":
                return self._refuse(page("Error", refused_page(RecordError(
                    "That picture is bigger than a card takes: "
                    f"{store.CARD_PICTURE_MAX >> 20} MB is the most."), {})), 413,
                    "text/html; charset=utf-8")
            return self._refuse("body too large", 413)
        raw = self.rfile.read(length) if length else b""

        if path == "/card-picture/add":
            return self._one_at_a_time(self._add_card_picture, raw,
                                       self.headers.get("Content-Type") or "", q)

        if path == "/draft/upload":
            token = (q.get("token") or [""])[0]
            try:
                name = save_draft(token, (q.get("zone") or [""])[0], raw)
            except ValueError as e:
                return self._send(str(e), 400, "text/plain; charset=utf-8")
            return self._send(json.dumps(
                {"file": name, "url": f"/draft/{U(token)}/{U(name)}"}),
                200, "application/json")

        try:
            body = raw.decode("utf-8")
        except UnicodeDecodeError:
            return self._send("body is not UTF-8", 400, "text/plain; charset=utf-8")
        data = urllib.parse.parse_qs(body, keep_blank_values=True)
        # a form reached from a filtered front page lands back with the
        # selection, see `selection`
        keep = way_keep(q)
        self._one_at_a_time(self._save, path, parts, q, data, keep,
                            _sent_key(self.path, raw, data))

    def _one_at_a_time(self, save, *args):
        """Every write of a record goes through here (`_WRITES`). The answer is
        kept back until the lock is let go: written under it, a browser that
        does not read would hold every other save."""
        wire, self.wfile = self.wfile, io.BytesIO()
        try:
            with _WRITES:
                save(*args)
            answer = self.wfile.getvalue()
        except Exception:
            self._started = False       # nothing of the answer has gone out
            raise
        finally:
            self.wfile = wire
        try:
            self.wfile.write(answer)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _save(self, path, parts, q, data, keep, sent):
        """The forms of the journal. `sent` is the key of this one among the
        forms already sent."""
        before = _sent_before(sent)
        if before:
            return self._go(before, "Already saved, not written twice")
        try:
            check_pictures(data, parts)
            if path == "/new":
                t = create_trade(data)
                _remember(sent, f"/trade/{U(t.id)}", store.trade_dir(ROOT, t.id))
                return self._go(f"/trade/{U(t.id)}", "Trade opened")
            if path == "/card-picture/remove":
                name = one(data, "name")
                if store.trash_card_picture(ROOT, name) is None:
                    raise RecordError("There is no such picture to remove.")
                shown = one(data, "bg")
                return self._go(card_land(q, "" if shown == name else shown),
                                "Picture removed")
            if len(parts) == 2 and parts[0] == "edit":
                j = journal(True)
                t = next((x for x in j.trades if x.id == parts[1]), None)
                if t is None:
                    return self._gone("no such trade")
                copies = edit_trade(t, data, j)
                # the copies too: one deleted since is written again
                _remember(sent, f"/trade/{U(t.id)}{keep}", trade_file(t),
                          *(store.trade_dir(ROOT, c.id) for c in copies))
                said = ("Trade saved" if not copies else
                        f"Trade saved, a copy on {copies[0].account}" if len(copies) == 1
                        else f"Trade saved, copies on {len(copies)} accounts")
                return self._go(f"/trade/{U(t.id)}{keep}", said)
            if path == "/note/new":
                n = create_note(data)
                _remember(sent, f"/note/{U(n.id)}", store.note_dir(ROOT, n.id))
                return self._go(f"/note/{U(n.id)}", "Note written")
            if len(parts) == 3 and parts[0] == "note":
                if not store.safe_dir_name(parts[1]):
                    return self._gone("bad note id", status=400)
                if parts[2] == "delete":
                    if store.delete_note(ROOT, parts[1]) is None:
                        return self._gone("no such note", "notes", "/notes")
                    return self._go("/notes", "Note moved to the trash")
                problems = []
                n = store.load_note(ROOT, parts[1], problems)
                if n is None:
                    return self._gone("no such note", "notes", "/notes", problems,
                                      status=400)
                if parts[2] == "edit":
                    edit_note(n, data)
                    _remember(sent, f"/note/{U(n.id)}", os.path.join(
                        store.note_dir(ROOT, n.id), store.NOTE_FILE))
                    said = "Note saved"
                elif parts[2] == "attach":
                    said = attach_example(n, data)
                elif parts[2] == "detach":
                    said = detach_example(n, data)
                elif parts[2] in ("pin", "unpin"):
                    said = pin_note(n, parts[2] == "pin")
                elif parts[2] in ("outdated", "still-true"):
                    said = mark_outdated(n, parts[2] == "outdated")
                else:
                    return self._gone("no such page")
                return self._go(f"/note/{U(n.id)}", said)
            if path == "/playbook/new":
                p = create_playbook(data)
                _remember(sent, f"/playbook/{U(p.id)}", store.playbook_dir(ROOT, p.id))
                return self._go(f"/playbook/{U(p.id)}", "Playbook written")
            if len(parts) == 3 and parts[0] == "playbook":
                if not store.safe_dir_name(parts[1]):
                    return self._gone("bad playbook id", status=400)
                if parts[2] == "delete":
                    if store.delete_playbook(ROOT, parts[1]) is None:
                        return self._gone("no such playbook", "playbooks", "/playbooks")
                    return self._go("/playbooks", "Playbook moved to the trash")
                if parts[2] not in ("edit", "review"):
                    return self._gone("no such page")
                problems = []
                before = store.load_playbook(ROOT, parts[1], problems)
                if before is None:
                    return self._gone("no such playbook", "playbooks", "/playbooks", problems,
                                      status=400)
                if parts[2] == "review":
                    add_review(before, data)
                    _remember(sent, f"/playbook/{U(before.id)}", os.path.join(
                        store.playbook_dir(ROOT, before.id), store.PLAYBOOK_FILE))
                    return self._go(f"/playbook/{U(before.id)}", "Review added")
                try:
                    p = edit_playbook(before, data)
                except RulesChanged as e:
                    return self._send(page(
                        "Edit playbook",
                        playbook_form(e.args[0], new_token(),
                                      "The rules changed, and trades were opened "
                                      f"under version {esc(before.version) or 'this one'}. "
                                      "Give the new rules a new number: those "
                                      "trades keep the rules they were ticked "
                                      "against."
                                      + (" A screenshot pasted into the review "
                                         "is not kept: paste it again."
                                         if any(data.get("file_review", [])) else "")),
                        "playbooks"), 400)
                _remember(sent, f"/playbook/{U(p.id)}", os.path.join(
                    store.playbook_dir(ROOT, p.id), store.PLAYBOOK_FILE))
                return self._go(f"/playbook/{U(p.id)}", "Playbook saved")
            if path == "/plan/new":
                k = create_plan(data)
                _remember(sent, f"/plan/{U(k.id)}", store.plan_dir(ROOT, k.id))
                return self._go(f"/plan/{U(k.id)}", "Plan written")
            if path == "/settings/stop-edge":
                said = set_stop_edge(data)
                back = one(data, "back")
                # the way back is a path of this journal or nothing at all,
                # and it ends on the card the slider is in
                return self._go((back if _BACK.fullmatch(back) else "/stats")
                                + "#past-stop", said)
            if len(parts) == 3 and parts[0] == "plan":
                if not store.safe_dir_name(parts[1]):
                    return self._gone("bad plan id", status=400)
                if parts[2] == "delete":
                    if store.delete_plan(ROOT, parts[1]) is None:
                        return self._gone("no such plan", "plans", "/plans")
                    return self._go("/plans", "Plan moved to the trash")
                problems = []
                k = store.load_plan(ROOT, parts[1], problems)
                if k is None:
                    return self._gone("no such plan", "plans", "/plans", problems,
                                      status=400)
                if parts[2] == "edit":
                    edit_plan(k, data)
                    _remember(sent, f"/plan/{U(k.id)}", os.path.join(
                        store.plan_dir(ROOT, k.id), store.PLAN_FILE))
                    said = "Plan saved"
                elif parts[2] == "update":
                    add_update(k, data)
                    _remember(sent, f"/plan/{U(k.id)}", os.path.join(
                        store.plan_dir(ROOT, k.id), store.PLAN_FILE))
                    said = "Update added"
                elif parts[2] == "void":
                    void_plan(k, data)
                    said = "Plan voided"
                elif parts[2] == "restore":
                    restore_plan(k)
                    said = "Plan restored"
                else:
                    return self._gone("no such page")
                return self._go(f"/plan/{U(k.id)}", said)
            if path == "/card/save":
                k = save_card(data)
                return self._go(f"/card/{U(k.id)}{report_query(data)}", "Daily card saved")
            if len(parts) == 3 and parts[0] == "card" and parts[2] == "delete":
                if store.delete_card(ROOT, day_from_url(parts[1])) is None:
                    return self._gone("no such card", "cards", "/cards")
                return self._go("/cards", "Daily card moved to the trash")
            if path == "/week/save":
                k = save_week(data)
                return self._go(f"/week/{U(k.id)}{report_query(data)}", "Weekly card saved")
            if len(parts) == 3 and parts[0] == "week" and parts[2] == "delete":
                if store.delete_week(ROOT, week_from_url(parts[1])) is None:
                    return self._gone("no such weekly card", "cards", "/cards")
                return self._go("/cards", "Weekly card moved to the trash")
            if len(parts) == 3 and parts[0] == "trade" and parts[2] == "delete":
                if next((x for x in journal(True).trades if x.id == parts[1]),
                        None) is None:
                    return self._gone("no such trade")
                store.delete_trade(ROOT, parts[1])
                drop_cache()
                return self._go(home_href(q), "Trade moved to the trash")
            if len(parts) == 3 and parts[0] == "trade" and parts[2] == "update":
                t = next((x for x in journal(True).trades if x.id == parts[1]), None)
                if t is None:
                    return self._gone("no such trade")
                add_trade_update(t, data)
                _remember(sent, f"/trade/{U(t.id)}{keep}", trade_file(t))
                return self._go(f"/trade/{U(t.id)}{keep}", "Update added")
            if len(parts) == 3 and parts[0] == "trade" and parts[2] == "breakeven":
                t = next((x for x in journal(True).trades if x.id == parts[1]), None)
                if t is None:
                    return self._gone("no such trade")
                undo = one(data, "undo") == "1"
                move_stop(t, undo)
                # the button on the front page lands back on the front page,
                # the one on the trade stays on the trade
                back = "/" if one(data, "back") == "/" else f"/trade/{U(t.id)}{keep}"
                return self._go(back, "Risk put back" if undo
                                else f"Stop at breakeven, {risk_text(t.risk)} freed")
            if len(parts) == 3 and parts[0] == "trade" and parts[2] == "reopen":
                t = next((x for x in journal(True).trades if x.id == parts[1]), None)
                if t is None:
                    return self._gone("no such trade")
                reopen_trade(t)
                return self._go(f"/trade/{U(t.id)}{keep}", "Trade reopened")
            if len(parts) == 2 and parts[0] == "close":
                t = next((x for x in journal(True).trades if x.id == parts[1]), None)
                if t is None:
                    return self._gone("no such trade")
                close_trade(t, data)
                # closed from the list of open positions, back on the list
                back = "/" if one(data, "back") == "/" else f"/trade/{U(t.id)}{keep}"
                _remember(sent, back, trade_file(t))
                return self._go(back, "Trade closed")
            if len(parts) == 3 and parts[0] == "account" and parts[2] == "rules":
                account = save_rules(parts[1], data)
                return self._go("/accounts", f"{account.name or account.id}: rules saved")
            if path == "/account/new" and one(data, "kind") == "prop":
                try:
                    _, wrote = create_account(data)
                except (RecordError, ValueError) as e:
                    # a refused form may have changed a cached object before it failed; the next
                    # page must read the files again, not that half-applied copy
                    drop_cache()
                    return self._go("/accounts?m=" + U(str(e)) + "&bad=1")
                rules = f"/account/{U(one(data, 'id').lower())}/rules"
                _remember(sent, rules, wrote)
                return self._go(rules,
                                "Account created, now its rules")
            if path == "/settings/edition" and one(data, "back"):
                # the switch in the header leaves the reader where they were,
                # unless Lite has just turned that page off
                try:
                    message = save_edition(data)
                except (RecordError, ValueError) as e:
                    # the same standing refusal as the switch on Accounts, where the reason is read
                    drop_cache()
                    return self._go("/accounts?m=" + U(str(e)) + "&bad=1")
                back = one(data, "back")
                if not _BACK.fullmatch(back) or lite_route(back.split("?")[0]):
                    back = "/"
                return self._go(back, message.rstrip("."))
            if len(parts) in (2, 3) and parts[0] == "restore":
                try:
                    if len(parts) == 3:
                        if parts[2] != "cancel":
                            return self._gone("no such page")
                        backup.discard(ROOT, parts[1])
                        return self._go("/accounts?at=backup", "Restore cancelled")
                    backup.restore(ROOT, parts[1])
                except backup.BackupError as e:
                    drop_cache()
                    if backup.taken(parts[1]):
                        return self._go("/", "Journal restored")    # a second press
                    return self._go("/accounts?m=" + U(str(e)) + "&bad=1&at=backup")
                drop_cache()
                return self._go("/", "Journal restored")
            for route, action in (("/account/new", create_account),
                                  ("/settings/clock", save_clock),
                                  ("/settings/edition", save_edition),
                                  ("/account/archive", toggle_archive),
                                  ("/account/delete", delete_account),
                                  ("/trash/restore", restore_record),
                                  ("/backup/put-back", put_back_journal),
                                  ("/money/new", record_money),
                                  ("/money/correct", correct_balance),
                                  ("/money/delete", delete_money),
                                  ("/pair/new", add_pair),
                                  ("/pair/catalogue", add_catalogue_pairs),
                                  ("/pair/delete", remove_pair),
                                  ("/list/new", add_word),
                                  ("/list/delete", remove_word)):
                if path == route:
                    # Accounts and pairs report back on their own page rather
                    # than on a separate error page: you stay where you were,
                    # down to the part of the page the form was in.
                    at = one(data, "at")
                    at = "at=" + at if at in ACCOUNT_PARTS else ""
                    try:
                        message = action(data)
                    except (RecordError, ValueError) as e:
                        # a refused form may have changed a cached object before it failed; the next
                        # page must read the files again, not that half-applied copy
                        drop_cache()
                        # a refusal is not a toast that fades: it stands on the page
                        return self._go("/accounts?m=" + U(str(e)) + "&bad=1"
                                        + ("&" + at if at else ""))
                    # an action that writes a record names its file beside the word
                    message, wrote = (message if isinstance(message, tuple)
                                      else (message, None))
                    # a short word rides as the toast; a sentence the toast
                    # would cut stands in a card at the top of the page
                    short = len(message) <= 60
                    where = "/accounts" if short else "/accounts?m=" + U(message)
                    if at:
                        where += ("&" if "?" in where else "?") + at
                    if wrote:
                        _remember(sent, where, wrote)
                    return self._go(where, message.rstrip(".") if short else "")
            if path == "/report/build":
                what = one(data, "what", "month")
                period = one(data, f"period_{what}")
                if not period:
                    return self._go("/reports")
                reports.build(ROOT, journal(True), period, problems=[])
                return self._go(f"/report/{U(period)}", "Report built")
            if len(parts) == 2 and parts[0] == "report":
                # None keeps what the report holds (invariant 14)
                conclusions = (one(data, "conclusions")
                               if "conclusions" in data else None)
                had = bool(reports.previous_conclusions(ROOT, parts[1]))
                reports.build(ROOT, journal(True), parts[1], conclusions=conclusions,
                              problems=[])
                return self._go(f"/report/{U(parts[1])}",
                                "Conclusions saved" if conclusions
                                else "Conclusions cleared" if had and conclusions is not None
                                else "Report rebuilt")
        except (RecordError, ValueError) as e:
            # a refused form may have changed a cached object before it failed; the next
            # page must read the files again, not that half-applied copy
            drop_cache()
            return self._send(page("Error", refused_page(e, data)), 400)
        return self._gone("no such page")


def refused_page(reason, data):
    """A save the journal refused. Back in the browser brings the typed text
    back, but not the pictures the form's script put in: they stood in the
    form as fields of their own, and the owner has to know before saving
    again without them."""
    pasted = (not isinstance(reason, PicturesGone)
              and any(k.startswith("file_") and any(v) for k, v in data.items()))
    shots = ("<p>The pictures pasted into the form are not kept: "
             "paste them again after going back.</p>" if pasted else "")
    back = ('<a href="/" onclick="history.back(); return false">Back to the form</a>'
            ' · <a href="/">Back to journal</a>')
    return (f'<div class="card"><h2>Not saved</h2><div class="notice">{esc(reason)}</div>'
            f'{shots}<p>{back}</p></div>')


class Server(http.server.ThreadingHTTPServer):
    daemon_threads = True
    # on Windows the same option lets a second journal take a port the first
    # one holds, and a double-clicked backup would go to either of them
    allow_reuse_address = os.name != "nt"


# A Chromium-family browser opens the journal as a window of its own with
# --app, which is what a downloaded file is expected to look like. Any other
# browser gets a tab. The names are looked up on the PATH, the paths are where
# the installers of Windows and macOS put these browsers.
CHROMIUM_NAMES = ("brave", "brave-browser", "google-chrome", "google-chrome-stable",
                  "chromium", "chromium-browser", "chrome", "msedge")
CHROMIUM_PATHS = (
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files\BraveSoftware\Brave-Browser\Application\brave.exe",
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Brave Browser.app/Contents/MacOS/Brave Browser",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
    "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
)


def chromium():
    """The path of a Chromium-family browser on this machine, or None."""
    for name in CHROMIUM_NAMES:
        path = shutil.which(name)
        if path:
            return path
    local = os.environ.get("LOCALAPPDATA")
    paths = list(CHROMIUM_PATHS)
    if local:
        paths += [os.path.join(local, "Google", "Chrome", "Application", "chrome.exe"),
                  os.path.join(local, "BraveSoftware", "Brave-Browser", "Application", "brave.exe")]
    for path in paths:
        if os.path.isfile(path):
            return path
    return None


def open_journal(url):
    """Shows the journal: an app window of a Chromium-family browser when there
    is one, the default browser otherwise."""
    browser = chromium()
    if browser:
        try:
            subprocess.Popen([browser, "--app=" + url], stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL)
            return
        except OSError:
            pass
    webbrowser.open(url)


def wants_browser(default, env=os.environ):
    """Whether to open a browser on start. PLAINBOOK_OPEN overrides the
    default of the entry point: 0 keeps a service or a script quiet, 1 makes
    python3 -m plainbook.server open one."""
    flag = env.get("PLAINBOOK_OPEN", "").strip().lower()
    if flag in ("0", "no", "false"):
        return False
    if flag in ("1", "yes", "true"):
        return True
    return default


# the word an autostart entry starts the journal with (desktop/)
BACKGROUND = "--background"
# CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP, spelled out: subprocess has the
# names on Windows only
NO_WINDOW = 0x08000000 | 0x00000200


def detach(platform=os.name, env=os.environ, spawn=subprocess.Popen):
    """Hands the journal to a new process with no window, on Windows.

    The downloaded file is a console program there, so started by a login it
    would leave a console window on the screen for as long as it runs. Under
    BACKGROUND it starts itself again with no window and returns, and the
    login is left with nothing on the screen. True when it did. Elsewhere a
    service has no window to begin with, and nothing is done.

    PYINSTALLER_RESET_ENVIRONMENT makes the new copy of the downloaded file
    unpack itself afresh: without it, it would run from the folder of this
    one, which is deleted the moment this one returns."""
    if platform != "nt" or env.get("PLAINBOOK_DETACHED"):
        return False
    if getattr(sys, "frozen", False):
        args = [sys.executable, BACKGROUND]
    else:
        args = [sys.executable, "-m", "plainbook.server", BACKGROUND]
    child = dict(env, PLAINBOOK_DETACHED="1", PYINSTALLER_RESET_ENVIRONMENT="1")
    spawn(args, env=child, creationflags=NO_WINDOW, close_fds=True,
          stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
          stderr=subprocess.DEVNULL)
    return True


HELP = """usage: plainbook [--background] [BACKUP.plainbook]

Serves the journal at http://localhost:{port} until Ctrl+C.

  BACKUP.plainbook  show what a backup holds, to restore it
  --background      open no browser, as the autostart does
  --help            this text
  --version         the version

PLAINBOOK_PORT sets another port, PLAINBOOK_ROOT another folder of records."""


def main(open_browser=False, argv=None):
    """Serves the journal until Ctrl+C. `python3 -m plainbook.server` and the
    autostart units come here and open nothing; the `plainbook` command and the
    downloaded file come through `app` and open the browser. BACKGROUND opens
    nothing either, whatever the entry, and on Windows leaves no window.
    Returns the exit code of a start that could not serve, else None."""
    argv = sys.argv[1:] if argv is None else argv
    # answered before anything is written or a port is taken
    if "--help" in argv or "-h" in argv:
        print(HELP.format(port=PORT))
        return
    if "--version" in argv:
        print(__version__)
        return
    background = BACKGROUND in argv
    if background and detach():
        return
    if sys.stdout is None:            # a build without a console has nowhere to print
        sys.stdout = open(os.devnull, "w")
    url = f"http://localhost:{PORT}"
    show = False if background else wants_browser(open_browser)
    # a backup file the journal was opened with: a double click on it
    given = next((a for a in argv if a.lower().endswith(backup.SUFFIX)
                  and os.path.isfile(a)), None)
    os.makedirs(DRAFTS, exist_ok=True)
    store.make_layout(ROOT)
    backup.sweep(ROOT)
    try:
        server = Server(("127.0.0.1", PORT), Handler)
    except OSError as e:
        # the second double-click on the file should show the journal that is
        # already running, not a traceback
        if not is_plainbook(PORT):
            print(f"Plainbook could not take port {PORT} ({e.strerror or e}), and "
                  f"what holds it is not Plainbook: set PLAINBOOK_PORT to another "
                  f"number.")
            return 1
        print(f"Plainbook could not take port {PORT} ({e.strerror or e}): "
              f"it is probably already running at {url}")
        if given:
            hand_over(url, os.path.abspath(given))
        elif show:
            open_journal(url)
        return
    # flushed: into a file or a pipe they would sit in the buffer as long as
    # the server runs
    print(f"Plainbook: {url}  (Ctrl+C to stop)", flush=True)
    print(f"records: {ROOT}", flush=True)
    if given or show:
        t = (threading.Timer(0.5, hand_over, [url, os.path.abspath(given)]) if given
             else threading.Timer(0.5, open_journal, [url]))
        t.daemon = True
        t.start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nstopped")


def app():
    """The entry of the `plainbook` command and of the downloaded file: the
    same server, with the browser opened on it."""
    return main(open_browser=True)


if __name__ == "__main__":
    sys.exit(main())
