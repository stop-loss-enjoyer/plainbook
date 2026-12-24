#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Bring old trades in from a table: the CSV that Notion exports, or any other
spreadsheet saved as CSV. Every row becomes one trade, written the way the
interface writes it, so afterwards they are ordinary trades.

    python3 tools/import_csv.py trades.csv --root ~/plainbook-data \\
        --account broker --pair Pair --direction Direction --style Style \\
        --entry "Entry date" --exit "Exit date" --result Result --pnl PnL \\
        --risk "Risk %" --idea Idea --id "Notion id" --dry-run

Each option after the file names the column of the table that holds the field.
Only --account, --pair, --direction, --style and --entry have to be there; the
rest are optional. --account takes a fixed account id, or with --account-column
the column that names the account and --accounts to translate its words:
"Bybit=broker,FTMO 100k=prop-100k". Every account must already exist in the
journal (the Accounts tab), with the balance it had before the first trade
being imported, and NOT its balance today: the journal replays the trades from
that figure, and the difference to today's real balance is written afterwards
as a reconciliation on the Accounts tab.

Nothing is written until every row has been read and checked: a row that does
not read is named with its number and the reason, and the run stops with the
journal untouched. --dry-run does the same reading and prints the summary
without writing. The run is safe to repeat: a row whose id (the --id column)
is already in the journal is skipped, and without an id column as many rows
are skipped as the journal holds trades with the same account, entry date, pair
and PnL. A row equal to an earlier one in everything it gives is a repeat and is
written once. The numbers of the skipped rows are printed.

Pictures: --pictures names a column with file names, one or several separated
by commas (Notion writes "name.png (https://...)", the address is dropped), and
--pictures-dir the folder to look for them in, any depth. Every picture found
is copied into the trade's shots folder and shown under its idea; the names
not found are counted and named in the summary.

Dates: a day and month written with slashes are read in one order for the
whole table. A value with a part above 12 settles it (13/01/2026 is day first,
01/13/2026 month first); a table where every such date could be read both ways
is refused until --date-order dmy or mdy says which, and a table that mixes the
two orders is refused. Dates with dots or dashes are never in doubt.

Numbers: the PnL is read as digits without separators (1234.50, -300). A PnL
with a comma in it is refused with its row number, because 1,234 is a thousand
to one spreadsheet and a decimal to another; when the comma of the table is the
decimal point (3,5 or 1.234,50), --decimal-comma says so. A table like that
groups thousands by a point, so under it 1.234 alone is refused with its row
number: it could be either.

The summary prints only figures: how many rows, how many written, per account
the count and the sum of PnL, and the first and the last entry date. Nothing
from the rows themselves is printed.
"""
import argparse
import csv
import os
import re
import shutil
import sys
from collections import Counter
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from plainbook import store
from plainbook.model import (PAIR_NOT_SET, IdeaBlock, RecordError, Trade)

RESULT_WORDS = {
    "win": "Win", "won": "Win", "profit": "Win", "tp": "Win", "w": "Win",
    "lose": "Lose", "loss": "Lose", "lost": "Lose", "sl": "Lose", "l": "Lose",
    "be": "BE", "b/e": "BE", "break even": "BE", "break-even": "BE",
    "breakeven": "BE", "0": "BE", "flat": "BE",
}
DIRECTION_WORDS = {"long": "long", "buy": "long", "l": "long",
                   "short": "short", "sell": "short", "s": "short"}
DATE_FORMATS = ["%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M", "%Y-%m-%d",
                "%B %d, %Y %I:%M %p", "%B %d, %Y",
                "%d.%m.%Y %H:%M", "%d.%m.%Y"]
# the two orders of a date with slashes: a table is read in one of them, because
# trying day first and then month first on every row swapped the day and the
# month of whatever row happened to fit both, without a word
DMY_FORMATS = ["%d/%m/%Y %H:%M", "%d/%m/%Y %I:%M %p", "%d/%m/%Y"]
MDY_FORMATS = ["%m/%d/%Y %H:%M", "%m/%d/%Y %I:%M %p", "%m/%d/%Y"]
TIMED = {f for f in DATE_FORMATS + DMY_FORMATS + MDY_FORMATS
         if "%H" in f or "%I" in f}
SLASH_DATE = re.compile(r"(?<!\d)(\d{1,2})/(\d{1,2})/\d{4}(?!\d)")


class RowError(Exception):
    pass


def slash_order(values, forced=None):
    """The order of the dates with slashes in a table: "dmy", "mdy", or None
    when there are none to read. A part above 12 decides it; a table that
    stays ambiguous, or mixes the two orders, is refused unless `forced`."""
    day_first = month_first = ambiguous = False
    for text in values:
        for part in (text or "").split("→"):
            for a, b in SLASH_DATE.findall(part):
                a, b = int(a), int(b)
                if a > 12:
                    day_first = True
                elif b > 12:
                    month_first = True
                elif a != b:
                    ambiguous = True
    if forced:
        return forced
    if day_first and month_first:
        raise SystemExit("the dates with slashes are day first in some rows and "
                         "month first in others; fix the table, or give "
                         "--date-order to read them all one way")
    if day_first or month_first:
        return "dmy" if day_first else "mdy"
    if ambiguous:
        raise SystemExit("the dates with slashes could be day/month or "
                         "month/day, and no row has a part above 12 to say; "
                         "give --date-order dmy or --date-order mdy")
    return None


def parse_date(text, order=None):
    """A date from the table, and whether it carried an hour.

    `order` is the settled order of the slash dates ("dmy" or "mdy"); with
    none given a slash date is read only when it cannot mean two days.
    Notion writes a range as "start → end"; the start is taken, the end is
    read by the caller from the same cell when the exit column is this one."""
    text = (text or "").strip()
    if not text:
        return None, False
    if "→" in text:
        text = text.split("→")[0].strip()
    formats = DATE_FORMATS + (DMY_FORMATS if order in (None, "dmy") else []) \
        + (MDY_FORMATS if order in (None, "mdy") else [])
    found = SLASH_DATE.match(text)
    if order is None and found and found.group(1) != found.group(2) \
            and int(found.group(1)) <= 12 and int(found.group(2)) <= 12:
        raise RowError(f"the date {text!r} could be day/month or month/day")
    for fmt in formats:
        try:
            return datetime.strptime(text, fmt), fmt in TIMED
        except ValueError:
            continue
    raise RowError(f"cannot read the date {text!r}")


def parse_range_end(text, order=None):
    """The end of a Notion range "start → end", or None when there is none."""
    text = (text or "").strip()
    if "→" not in text:
        return None, False
    return parse_date(text.split("→", 1)[1], order)


def parse_money(text, decimal_comma=None):
    """A number out of "1 234,50 $", "-$120", "+3.2" and the like.

    `decimal_comma` says what a comma is. None guesses from the shape, which
    is for a risk in percent; for a PnL a comma is refused (False), because
    "1,234" is a thousand to one table and a decimal to another, or is the
    decimal point (True), the group separator then being a point or a space."""
    text = (text or "").strip()
    if not text:
        return None
    # a typographic minus and accounting brackets are negatives too
    text = text.replace("\u2212", "-")
    bracket = re.fullmatch(r"\(([^()]*)\)", re.sub(r"\s", "", text))
    if bracket:
        text = "-" + bracket.group(1)
    clean = re.sub(r"[^\d,.\-+]", "", text)
    if decimal_comma is False and "," in clean:
        raise RowError(f"the number {text!r} has a comma in it; write the digits "
                       f"without separators, or give --decimal-comma when the "
                       f"comma is the decimal point")
    if decimal_comma and "," in clean:
        # the points are thousands only where thousands stand: 1,234.50 of
        # the other kind of table was read as 1.2345
        if not re.fullmatch(r"[-+]?(\d{1,3}(\.\d{3})+,\d+|\d*,\d*)", clean):
            raise RowError(f"cannot read the number {text!r} with the comma as "
                           f"the decimal point")
        clean = clean.replace(".", "").replace(",", ".")
    elif decimal_comma:
        # 3.5: a point alone is a point, unless it stands where thousands do
        if re.fullmatch(r"[-+]?[1-9]\d{0,2}(\.\d{3})+", clean):
            raise RowError(f"the number {text!r} could be thousands or a "
                           f"decimal; write it without the point, or with the "
                           f"decimal comma")
    elif "," in clean and "." in clean:
        # the separator that comes last is the decimal, the other one groups
        if clean.rfind(",") > clean.rfind("."):
            clean = clean.replace(".", "").replace(",", ".")
        else:
            clean = clean.replace(",", "")
    elif "," in clean:
        # a group of thousands starts with a digit that is not 0: "0,250" is a
        # quarter, not two hundred and fifty
        if re.fullmatch(r"[-+]?[1-9]\d{0,2}(,\d{3})+", clean):
            clean = clean.replace(",", "")            # thousands: 12,345,678
        elif clean.count(",") == 1:
            clean = clean.replace(",", ".")           # a decimal comma: 3,5
        else:
            raise RowError(f"cannot read the number {text!r}")
    try:
        return float(clean)
    except ValueError:
        raise RowError(f"cannot read the number {text!r}")


def word(table, text, what):
    key = (text or "").strip().lower()
    if key not in table:
        raise RowError(f"cannot read the {what} {text!r}")
    return table[key]


def picture_names(text):
    """The file names in a Notion files cell: "a.png (https://...), b.png"."""
    names = []
    for part in (text or "").split(","):
        part = re.sub(r"\(https?://[^)]*\)", "", part).strip()
        if part:
            names.append(os.path.basename(part))
    return names


def find_file(folder, name):
    for base, _, files in os.walk(folder):
        if name in files:
            return os.path.join(base, name)
    return None


def read_rows(args):
    """Every row as a Trade that passed its checks, plus its pictures.

    Returns [(row number, Trade, [picture paths], [names not found])]."""
    with open(args.csv, newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        header = reader.fieldnames or []
        for option in ("pair", "direction", "style", "entry", "exit", "result",
                       "pnl", "risk", "entry_tf", "idea", "conclusions", "note",
                       "id", "pictures", "account_column"):
            column = getattr(args, option)
            if column and column not in header:
                raise SystemExit(f"no column {column!r} in the table; "
                                 f"the columns are: {', '.join(header)}")
        rows = list(reader)

    # one order for every date of the table, settled before the first row is
    # built, so that a row cannot be read differently from its neighbours
    dates = [row.get(column) for column in {args.entry, args.exit} if column
             for row in rows]
    args.date_order = slash_order(dates, getattr(args, "date_order", None))

    accounts = {}
    for pair in (args.accounts or "").split(","):
        if "=" in pair:
            k, v = pair.split("=", 1)
            accounts[k.strip().lower()] = v.strip()

    out, problems = [], []
    for n, row in enumerate(rows, 2):            # 1 is the header line
        try:
            out.append((n,) + build(row, args, accounts, n))
        except (RowError, RecordError, ValueError) as e:
            problems.append((n, str(e)))
    if problems:
        for n, why in problems:
            print(f"row {n}: {why}")
        raise SystemExit(f"{len(problems)} row(s) could not be read, "
                         f"nothing was written")
    return out


def build(row, args, accounts, n=None):
    if args.account_column:
        name = (row.get(args.account_column) or "").strip()
        account = accounts.get(name.lower(), name)
    else:
        account = args.account
    if not account:
        raise RowError("no account")
    order = getattr(args, "date_order", None)
    opened, opened_time = parse_date(row.get(args.entry), order)
    if opened is None:
        raise RowError("no entry date")
    closed, closed_time = None, False
    if args.exit:
        if args.exit == args.entry:
            closed, closed_time = parse_range_end(row.get(args.entry), order)
        else:
            closed, closed_time = parse_date(row.get(args.exit), order)
    result = (word(RESULT_WORDS, row.get(args.result), "result")
              if args.result and (row.get(args.result) or "").strip() else None)
    # a comma in a PnL is refused unless the table is said to use it as the
    # decimal point: the risk in percent keeps the lenient reading
    pnl = (parse_money(row.get(args.pnl), bool(getattr(args, "decimal_comma", False)))
           if args.pnl else None)
    if result is not None and pnl is None:
        pnl = 0.0 if result == "BE" else None
    if result is not None and closed is None:
        closed, closed_time = opened, opened_time
    if result == "Lose" and pnl is not None and pnl > 0:
        # a lost trade with a gain is a flipped sign or a wrong column
        raise RowError("the result is Lose but the PnL is positive"
                       + (f" (row {n})" if n else ""))
    risk = parse_money(row.get(args.risk)) if args.risk else None
    pair = (row.get(args.pair) or "").strip().upper().replace("/", "") or PAIR_NOT_SET
    t = Trade(
        id="pending", account=account, pair=pair,
        direction=word(DIRECTION_WORDS, row.get(args.direction), "direction"),
        style=(row.get(args.style) or "").strip(),
        entry_tf=(row.get(args.entry_tf) or "").strip() if args.entry_tf else "",
        risk=risk if risk else args.risk_default,
        opened=opened, opened_time=opened_time,
        result=result, pnl=pnl, closed=closed, closed_time=closed_time,
        note=(row.get(args.note) or "").strip() if args.note else "",
        conclusions=(row.get(args.conclusions) or "").strip() if args.conclusions else "",
        notion_id=(row.get(args.id) or "").strip() if args.id else "")
    idea = (row.get(args.idea) or "").strip() if args.idea else ""
    if idea:
        t.idea.append(IdeaBlock(tf=t.entry_tf, text=idea))
    t.check()
    pictures, missing = [], []
    if args.pictures:
        for name in picture_names(row.get(args.pictures)):
            path = find_file(args.pictures_dir, name) if args.pictures_dir else None
            (pictures if path else missing).append(path or name)
    return t, pictures, missing


def day_key(t):
    return t.account, t.opened.date(), t.pair, t.pnl


def hour_key(t):
    return day_key(t) + (t.opened, t.direction)


def to_skip(rows, old):
    """The numbers of the rows not to write: (those already in the journal,
    those that repeat an earlier row of the table).

    Inside the table only a row equal in everything it gives is a repeat: two
    stops of one size on one pair and day are two trades. Without an id the
    journal is asked by the account, day, pair and PnL, and as many rows are
    skipped as it holds of them, so a trade added to the table later comes in.
    The rows of the same hour and direction are matched first, or the new one
    would be left out in place of the old."""
    there, repeats, seen, without_id = [], [], set(), []
    ids = {t.notion_id for t in old if t.notion_id}
    held = {key: Counter(key(t) for t in old) for key in (hour_key, day_key)}

    def take(n, t):
        there.append(n)
        for key, count in held.items():
            if count[key(t)] > 0:
                count[key(t)] -= 1

    for n, t, pictures, lost in rows:
        mark = t.notion_id or repr((t, pictures, lost))
        if mark in seen:
            repeats.append(n)
        elif t.notion_id in ids:
            take(n, t)
        elif not t.notion_id:
            without_id.append((n, t))
        seen.add(mark)
    for key, count in held.items():
        for n, t in without_id:
            if n not in there and count[key(t)] > 0 and held[day_key][day_key(t)] > 0:
                take(n, t)
    return sorted(there), sorted(repeats)


def write(root, t, pictures):
    """The trade as the interface would write it: an id of the day, the
    pictures under its first idea block."""
    t.id = store.new_id(root, t.opened, t.pair)
    if pictures:
        if not t.idea:
            t.idea.append(IdeaBlock(tf=t.entry_tf, text=""))
        folder = store.shots_dir(root, t.id)
        os.makedirs(folder, exist_ok=True)
        t.idea[0].images = []
        for i, src in enumerate(pictures, 1):
            ext = os.path.splitext(src)[1].lower() or ".png"
            name = f"idea-01-{i:02d}{ext}"
            shutil.copyfile(src, os.path.join(folder, name))
            t.idea[0].images.append(f"{store.SHOTS}/{name}")
    store.save_trade(root, t)
    return t


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0],
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("csv", help="the table, a CSV file")
    p.add_argument("--root", default=os.environ.get("PLAINBOOK_ROOT") or ".",
                   help="the journal folder (PLAINBOOK_ROOT, or the current one)")
    p.add_argument("--account", help="the account id every row goes to")
    p.add_argument("--account-column", help="the column that names the account")
    p.add_argument("--accounts", help='words of that column to ids: "Bybit=broker,Prop=prop-100k"')
    for option, text in (("pair", "the pair"), ("direction", "long or short"),
                         ("style", "the style"), ("entry", "the entry date"),
                         ("exit", "the exit date (the entry column, for a Notion range)"),
                         ("result", "Win, Lose or BE"), ("pnl", "the PnL in money"),
                         ("risk", "the risk in percent"), ("entry-tf", "the entry timeframe"),
                         ("idea", "the idea text"),
                         ("conclusions", "the conclusions written after the exit"),
                         ("note", "a note"),
                         ("id", "an id of the row, kept as the notion id"),
                         ("pictures", "file names of the screenshots")):
        p.add_argument(f"--{option}", metavar="COLUMN", help=text)
    p.add_argument("--pictures-dir", help="where the screenshot files are")
    p.add_argument("--risk-default", type=float, default=1.0,
                   help="the risk of a row without one (default 1)")
    p.add_argument("--date-order", choices=("dmy", "mdy"),
                   help="how the dates with slashes read, day first (dmy) or month "
                        "first (mdy); needed only when the table does not settle it")
    p.add_argument("--decimal-comma", action="store_true",
                   help="the comma of the PnL column is the decimal point (3,5); "
                        "without it a PnL with a comma is refused")
    p.add_argument("--dry-run", action="store_true", help="read and report, write nothing")
    args = p.parse_args(argv)
    for must in ("pair", "direction", "style", "entry"):
        if not getattr(args, must):
            p.error(f"--{must} is required")
    if not args.account and not args.account_column:
        p.error("--account or --account-column is required")

    root = os.path.abspath(args.root)
    known = set(store.all_accounts(root))
    rows = read_rows(args)
    unknown = sorted({t.account for _, t, _, _ in rows} - known)
    if unknown:
        raise SystemExit(f"no such account in the journal: {', '.join(unknown)}; "
                         f"create it on the Accounts tab first")

    old = store.all_trades(root)
    rows.sort(key=lambda r: (r[1].opened, r[0]))
    there, repeats = to_skip(rows, old)
    written, pictures_in, missing = 0, 0, []
    per_account = {}
    dates = []
    for n, t, pictures, lost in rows:
        if n in there or n in repeats:
            continue
        if not args.dry_run:
            write(root, t, pictures)
        written += 1
        pictures_in += len(pictures)
        missing.extend(lost)
        count, total = per_account.get(t.account, (0, 0.0))
        per_account[t.account] = (count + 1, total + (t.pnl or 0.0))
        dates.append(t.opened)

    if not args.dry_run and written:
        styles = store.all_words(root, "styles")
        new_styles = {t.style for _, t, _, _ in rows} - set(styles)
        if new_styles:
            if not store.words_written(root, "styles"):
                # writing the list makes it the owner's word: what the trades
                # of the journal carry goes in, or the form stops offering it
                new_styles |= {t.style for t in store.all_trades(root, []) if t.style}
            store.save_words(root, "styles", styles + sorted(new_styles - set(styles)))
        pairs = set(store.all_pairs(root)) | {t.pair for _, t, _, _ in rows
                                              if t.pair != PAIR_NOT_SET}
        store.save_pairs(root, pairs)

    verb = "would write" if args.dry_run else "written"
    print(f"{len(rows)} rows read, {written} {verb}, {len(there)} already in the "
          f"journal, {len(repeats)} repeated in the table")
    for what, numbers in (("already in the journal", there),
                          ("repeated in the table", repeats)):
        if numbers:
            print(f"  {what}, not written: row{'' if len(numbers) == 1 else 's'} "
                  f"{', '.join(map(str, numbers))}")
    for account, (count, total) in sorted(per_account.items()):
        figure = f"{total:+,.2f}".replace(",", " ")
        print(f"  {account}: {count} trades, PnL {figure}")
    if dates:
        print(f"  from {min(dates):%d.%m.%Y} to {max(dates):%d.%m.%Y}")
    if args.pictures:
        print(f"  {pictures_in} pictures attached, {len(missing)} not found")
        for name in missing[:20]:
            print(f"    missing: {name}")
    if not args.dry_run and written:
        print("now: python3 tools/check_journal.py, then correct the balance on the "
              "Accounts tab if it differs from the real one")
    return 0


if __name__ == "__main__":
    sys.exit(main())
