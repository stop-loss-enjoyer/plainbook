#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""What the server must not let happen to the owner's journal, each on a
journal of its own: a door open to the network, an address that walks out of
a record's folder, a form that wipes pictures or prices on a save, and a page
that asks another host for anything."""
import contextlib
import importlib
import io
import os
import re
import shutil
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime
from html.parser import HTMLParser
from unittest import mock

TESTS = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(TESTS))
sys.path.insert(0, TESTS)

from formpost import form_fields
from plainbook import stats, store
from plainbook.model import (Account, Adjustment, Note, Plan, Playbook, Rule,
                             Setup, Trade)

PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d494844520000000100000001080600000"
    "01f15c4890000000a49444154789c6360000002000100ffff0300000600"
    "05572bd6a20000000049454e44ae426082")

TID = "2026-06-02-01-eurusd"
SHOTS = ("conclusions-01.png", "exit-01.png", "update-01.png")
CLOSED = dict(result="Win", pnl=50.0, closed=datetime(2026, 6, 3, 12),
              closed_time=True)


class _Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.root = cls.tmp.name
        cls.env = mock.patch.dict(os.environ, {"PLAINBOOK_ROOT": cls.root,
                                               "PLAINBOOK_OPEN": "0"})
        cls.env.start()
        import plainbook.server
        cls.S = importlib.reload(plainbook.server)
        cls.server = cls.S.Server(("127.0.0.1", 0), cls.S.Handler)
        cls.port = cls.server.server_address[1]
        threading.Thread(target=cls.server.serve_forever,
                         kwargs={"poll_interval": 0.02}, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.env.stop()
        cls.tmp.cleanup()

    def setUp(self):
        for name in ("journal", ".trash", ".drafts"):
            shutil.rmtree(os.path.join(self.root, name), ignore_errors=True)
        store.make_layout(self.root)
        store.save_account(self.root, Account(id="a", name="A", start_balance=10000.0))
        store.save_account(self.root, Account(id="b", name="B", start_balance=1000.0))
        self.S.drop_cache()

    def answer(self, path, fields=None, headers={}):
        data = (None if fields is None else
                urllib.parse.urlencode(fields, doseq=True).encode("utf-8"))
        request = urllib.request.Request(
            f"http://127.0.0.1:{self.port}{path}", data=data, headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=20) as r:
                return r.status, r.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            with e:
                return e.code, e.read().decode("utf-8", "replace")

    def page(self, path):
        code, html = self.answer(path)
        self.assertEqual(code, 200, path)
        return html

    def drawn(self, path, action=None):
        return form_fields(self.page(path), action or path)

    def saved(self, path, fields):
        code, html = self.answer(path, fields)
        self.assertEqual(code, 200, f"{path}: {html[-600:]}")

    def trade(self, trade_id=TID, pictures=SHOTS, **over):
        fields = dict(account="a", pair="EURUSD", direction="long", style="swing",
                      risk=1.0, opened=datetime(2026, 6, 2, 9), opened_time=True)
        fields.update(over)
        os.makedirs(store.shots_dir(self.root, trade_id), exist_ok=True)
        for name in pictures:
            with open(os.path.join(store.shots_dir(self.root, trade_id), name), "wb") as f:
                f.write(PNG)
        store.save_trade(self.root, Trade(id=trade_id, **fields))
        self.S.drop_cache()

    def load(self, trade_id=TID):
        return store.load_trade(self.root, trade_id)

    def shots(self, trade_id=TID):
        return sorted(os.listdir(store.shots_dir(self.root, trade_id)))

    def record(self, *parts):
        return os.path.join(self.root, "journal", *parts)


class TheDoor(_Base):
    def test_the_server_listens_on_this_machine_only(self):
        """A journal with no password bound to every interface is a journal
        anyone in the same cafe can read and delete (invariant 5)."""
        asked = []

        class Recorder:
            def __init__(self, address, handler):
                asked.append(address)

            def serve_forever(self):
                pass

        with mock.patch.object(self.S, "Server", Recorder), \
                mock.patch.object(self.S, "PORT", 8941), \
                contextlib.redirect_stdout(io.StringIO()):
            self.S.main(argv=[])
        self.assertEqual([host for host, _ in asked], ["127.0.0.1"])


class WalkingOut(_Base):
    def test_a_delete_of_dot_dot_moves_nothing(self):
        """The owner would find the whole of journal/ in the trash."""
        for kind in ("note", "plan", "playbook"):
            with self.subTest(kind):
                code, _ = self.answer(f"/{kind}/%2e%2e/delete", {})
                self.assertEqual(code, 400)
                self.assertTrue(os.path.isfile(self.record("accounts", "a.md")))

    def test_a_money_record_cannot_be_named_by_a_path(self):
        """Deleting a fee must not be a way to delete an account."""
        self.answer("/money/delete", {"id": "../accounts/a"})
        self.assertTrue(os.path.isfile(self.record("accounts", "a.md")))

    def test_the_picture_routes_refuse_dot_dot(self):
        """An id is a file name: an address may not climb out of its folder."""
        os.makedirs(self.record("shots"), exist_ok=True)
        with open(self.record("shots", "x.png"), "wb") as f:
            f.write(PNG)
        for route in ("shot", "note-shot", "plan-shot", "playbook-shot"):
            with self.subTest(route):
                self.assertEqual(self.answer(f"/{route}/%2e%2e/x.png")[0], 400)

    def test_a_form_cannot_take_any_file_as_its_picture(self):
        """A made-up field would copy a file of the journal, or of the disk,
        into a trade, and from there into what the trade is shared as."""
        self.trade(**CLOSED)
        fields = self.drawn(f"/edit/{TID}")
        fields["have_exit"] = ["../../accounts/a.md"]
        self.saved(f"/edit/{TID}", fields)
        self.assertEqual(self.load().exit_images, [])


class Pictures(_Base):
    def test_closing_keeps_the_pictures_of_the_conclusions(self):
        """A reopened trade closed again would lose them off the disk
        (invariant 2, the trap that already happened)."""
        self.trade(pictures=("conclusions-01.png",),
                   conclusions="c\n\n![](shots/conclusions-01.png)")
        fields = self.drawn(f"/close/{TID}")
        fields.update(result="Win", pnl="5", exit="2026-06-03T12:00")
        self.saved(f"/close/{TID}", fields)
        self.assertEqual(self.load().result, "Win")
        self.assertEqual(self.shots(), ["conclusions-01.png"])

    def test_an_edit_that_does_not_draw_the_updates_keeps_their_pictures(self):
        """Fixing a typo must not take the pictures of the running trade."""
        self.trade(pictures=("update-01.png",), updates="u\n![](shots/update-01.png)")
        fields = self.drawn(f"/edit/{TID}")
        fields = {k: v for k, v in fields.items() if "update" not in k}
        self.saved(f"/edit/{TID}", fields)
        self.assertEqual(self.shots(), ["update-01.png"])

    def test_a_new_picture_of_a_text_is_linked_at_its_end(self):
        """Without the link the picture lies on the disk and no page shows it."""
        self.assertEqual(self.S.place_shots("t", ["shots/n.png"], "/f", {}),
                         "t\n\n![](shots/n.png)")

    def test_a_swap_that_fails_twice_still_holds_the_pictures(self):
        """The pictures of a trade left in neither folder are gone."""
        folder = tempfile.mkdtemp(dir=self.root)
        for name in ("shots.old", "shots.new"):
            os.mkdir(os.path.join(folder, name))
        with open(os.path.join(folder, "shots.old", "a.png"), "wb") as f:
            f.write(PNG)
        replace = os.replace

        def held(source, target):
            if str(source).endswith(".new"):
                raise OSError("held by another program")
            return replace(source, target)

        with mock.patch("os.replace", held), self.assertRaises(OSError):
            self.S.swap_folder(os.path.join(folder, "shots.new"),
                               os.path.join(folder, "shots"))
        self.assertTrue(any(os.path.isfile(os.path.join(folder, n, "a.png"))
                            for n in ("shots", "shots.old")))

    def test_drafts_left_behind_expire(self):
        """Pictures pasted into a form never sent would pile up for ever."""
        old = os.path.join(self.root, ".drafts", "0" * 16)
        os.makedirs(old)
        with open(os.path.join(old, "exit-01.png"), "wb") as f:
            f.write(PNG)
        then = time.time() - 2 * 86400
        os.utime(old, (then, then))
        self.page("/new")
        self.assertFalse(os.path.isdir(old))


class Saves(_Base):
    def _playbook(self):
        store.save_playbook(self.root, Playbook(
            id="p", name="P", version="1",
            setups=[Setup("", rules=[Rule(1, "x")])], management=[Rule(2, "hold")]))

    def test_a_form_with_no_price_fields_keeps_the_prices(self):
        """A screen that draws no prices must not wipe them (invariant 14)."""
        self.trade(entry_price=1.1, stop_price=1.0)
        fields = self.drawn(f"/edit/{TID}")
        fields = {k: v for k, v in fields.items() if not k.endswith("_price")}
        self.saved(f"/edit/{TID}", fields)
        self.assertEqual((self.load().entry_price, self.load().stop_price), (1.1, 1.0))

    def test_an_untouched_save_keeps_every_digit_of_a_price(self):
        """A coin quoted in many decimals came back rounded, on every screen
        that carried it back to the file."""
        self.trade(entry_price=123456.78901, stop_price=123000.12345,
                   target_price=130000.98765, exit_price=129999.99999,
                   best_price=131000.11111, worst_price=123111.22222, **CLOSED)
        path = self.record("trades", TID, "trade.md")
        with open(path, "rb") as f:
            before = f.read()
        self.saved(f"/edit/{TID}", self.drawn(f"/edit/{TID}"))
        with open(path, "rb") as f:
            self.assertEqual(f.read(), before)
        self.assertIn("123456.78901", self.page("/export.csv"))

    def test_an_edit_does_not_tick_the_management_of_a_trade_never_ticked(self):
        """"Not ticked" turning into "every rule broken" charges the playbook
        with a cost nobody incurred (invariant 13)."""
        self._playbook()
        self.trade(playbook="p", playbook_version="1", deviations=[], **CLOSED)
        fields = self.drawn(f"/edit/{TID}")
        self.assertIn("ticked_exit", fields)
        self.saved(f"/edit/{TID}", fields)
        self.assertIsNone(self.load().exit_deviations)

    def test_reopening_forgets_the_ticks_of_the_close(self):
        """An open trade cannot have been managed wrong already."""
        self._playbook()
        self.trade(playbook="p", playbook_version="1", deviations=[],
                   exit_deviations=[2], **CLOSED)
        self.saved(f"/trade/{TID}/reopen", {})
        self.assertIsNone(self.load().result)
        self.assertIsNone(self.load().exit_deviations)

    def test_a_report_posted_without_conclusions_keeps_them(self):
        """A key not sent is left as it is (invariant 14)."""
        self.saved("/report/2026-06", {"conclusions": "my words"})
        self.saved("/report/2026-06", {"x": "1"})
        with open(self.record("reports", "2026-06.md"), encoding="utf-8") as f:
            self.assertIn("my words", f.read())
        self.saved("/report/2026-06", {"conclusions": ""})
        with open(self.record("reports", "2026-06.md"), encoding="utf-8") as f:
            self.assertNotIn("my words", f.read())

    def test_a_new_daily_card_offers_the_day_to_the_cent(self):
        """0.1 and 0.2 saved as 0.30000000000000004 sit in the file for good."""
        for n, pnl in ((1, 0.1), (2, 0.2)):
            self.trade(f"2026-06-02-0{n}-eurusd", result="Win", pnl=pnl,
                       closed=datetime(2026, 6, 3, 12), closed_time=True)
        self.assertEqual(self.drawn("/card/2026-06-03", "/card/save")["pnl"], ["0.3"])

    def test_a_loss_limit_typed_with_its_unit_is_on(self):
        """The fuse of "3R" was off without a word, and the page read 3R R."""
        fields = dict(name="Fuse", status="active", version="1", setups="1",
                      limit_kind=["weekly loss limit"], limit_name=[""],
                      limit_value=["3R"])
        self.saved("/playbook/new", fields)
        rows = stats.frame(self.S.journal(True),
                           store.load_playbook(self.root, "fuse"),
                           datetime(2026, 6, 10, 12))
        self.assertEqual([(r[0], r[2]) for r in rows], [("R this week", -3.0)])
        self.assertIn(">3R<", self.page("/playbook/fuse"))

    def test_a_limit_that_is_no_number_is_refused(self):
        """Saved, it would look like a fuse and never light."""
        fields = dict(name="Fuse", status="active", version="1", setups="1",
                      limit_kind=["weekly loss limit"], limit_name=[""],
                      limit_value=["three"])
        code, html = self.answer("/playbook/new", fields)
        self.assertEqual(code, 400)
        self.assertIn("weekly loss limit", html)
        self.assertFalse(os.path.exists(self.record("playbooks", "fuse")))


class Money(_Base):
    def money(self, kind, amount):
        self.saved("/money/new", dict(account="a", kind=kind, amount=amount,
                                      day="2026-06-02"))

    def test_a_fee_is_taken_and_not_added(self):
        """The balance would grow by every cost the owner wrote down."""
        self.money("fee", "30")
        self.assertEqual([c.amount for c in store.all_adjustments(self.root)], [-30.0])

    def test_an_account_with_money_records_is_not_deleted(self):
        """Its deposits and fees would point at nothing."""
        self.money("fee", "30")
        self.answer("/account/delete", {"id": "a"})
        self.assertTrue(os.path.isfile(self.record("accounts", "a.md")))

    def test_the_money_at_risk_is_measured_at_the_entry(self):
        """A back-dated risk typed in money would be turned into a percent of
        a balance the account did not have yet."""
        self.trade(**CLOSED)
        later = Trade(id="x", account="a", opened=datetime(2026, 6, 2, 8),
                      opened_time=True)
        self.assertEqual(self.S.risk_base(self.S.journal(True), later), 10000.0)

    def test_open_risk_counts_against_the_floor_of_the_tile(self):
        """The stops already past the max loss must not read as room left."""
        firm = Account(id="f", kind="prop", start_balance=10000.0, max_loss=100.0)
        store.save_account(self.root, firm)
        self.trade(account="f")
        self.assertEqual(self.S.daily_limit_state(self.S.journal(True), firm)[0], " over")


class Figures(_Base):
    def test_the_csv_holds_the_period_the_page_shows(self):
        """A file with more rows than the screen is summed up wrong."""
        self.trade(**CLOSED)
        self.trade("2026-06-08-01-eurusd", opened=datetime(2026, 6, 8, 9),
                   result="Win", pnl=1.0, closed=datetime(2026, 6, 9, 9),
                   closed_time=True)
        rows = self.page("/export.csv?closed=2026-W23").strip().split("\n")
        self.assertEqual(len(rows), 2)
        self.assertIn(TID, rows[1])

    def test_the_ev_caption_counts_the_measured_trades(self):
        """Invariant 4: an EV over 2 trades captioned as over 3 is another number."""
        s = stats.Summary(trades=3, wins=2, losses=1, measured=2, measured_wins=1,
                          measured_losses=1, sum_r=1.0, sum_r_win=2.0,
                          sum_r_lose=-1.0)
        self.assertRegex(self.S.expectancy(s), r"\b2 trades\b")


class Lite(_Base):
    def test_every_hidden_address_answers_the_short_page(self):
        """Written out here and not read from the module: a route dropped from
        the list would show a page of the full journal in Lite."""
        store.save_edition(self.root, "lite")
        self.S.drop_cache()
        for path in ("/", "/accounts", "/stats"):     # what Lite keeps
            self.assertNotIn('href="/accounts#edition"', self.page(path))
        for path in ("/plans", "/plan/x", "/plan-shot/x/y.png", "/playbooks",
                     "/playbook/x", "/playbook-shot/x/y.png", "/notes", "/note/x",
                     "/note-shot/x/y.png", "/cards", "/card/2026-06-02",
                     "/week/2026-W23", "/reports", "/report/2026-06",
                     "/share/plan/x", "/share/report/2026-06"):
            with self.subTest(path):
                self.assertIn('href="/accounts#edition"', self.answer(path)[1])


class _Page(HTMLParser):
    """What a page fetches, and the handlers of each form beside its fields."""

    FETCHING = ("link", "script", "img", "source", "iframe", "video", "audio",
                "object", "embed")

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.fetched, self.forms, self.scripts, self.styles = [], [], [], []
        self.form = self.inside = None

    def handle_starttag(self, tag, attrs):
        a = {k: v or "" for k, v in attrs}
        if tag in self.FETCHING:
            self.fetched += [a[k] for k in ("src", "href", "data", "srcset", "poster")
                             if k in a]
        if tag in ("script", "style"):
            self.inside = tag
        if "style" in a:
            self.styles.append(a["style"])
        if tag == "form":
            self.form = (set(), [])
            self.forms.append(self.form)
        if self.form:
            if tag in ("input", "select", "textarea", "button"):
                self.form[0].update(a[k] for k in ("name", "id") if a.get(k))
            self.form[1].extend(v for k, v in a.items() if k.startswith("on"))

    def handle_endtag(self, tag):
        if tag == "form":
            self.form = None
        if tag in ("script", "style"):
            self.inside = None

    def handle_data(self, data):
        if self.inside == "script":
            self.scripts.append(data)
        elif self.inside == "style":
            self.styles.append(data)


class Pages(_Base):
    def walk(self):
        store.save_playbook(self.root, Playbook(
            id="p", name="P", version="1", setups=[Setup("", rules=[Rule(1, "x")])],
            limits=[("risk", "1")]))
        store.save_plan(self.root, Plan(id="plan-x", pair="EURUSD",
                                        day=date(2026, 6, 2)))
        store.save_note(self.root, Note(id="n", title="t", day=datetime(2026, 6, 2)))
        store.save_adjustment(self.root, Adjustment(
            id="c", account="a", kind="fee", amount=-1.0, day=datetime(2026, 6, 2)))
        self.trade(**CLOSED)
        self.trade("2026-06-04-01-eurusd", pictures=(), opened=datetime(2026, 6, 4, 9))
        self.saved("/report/2026-06", {"conclusions": "c"})
        for path in ("/", "/new", f"/edit/{TID}", "/close/2026-06-04-01-eurusd",
                     f"/trade/{TID}", "/trade/2026-06-04-01-eurusd", "/accounts",
                     "/stats", "/reports", "/report/2026-06", "/cards",
                     "/card/2026-06-02", "/week/2026-W23", "/plans", "/plan/new",
                     "/plan/plan-x", "/playbooks", "/playbook/new", "/playbook/p",
                     "/playbook/p/edit", "/notes", "/note/new", "/note/n",
                     "/search?q=x", "/share/report/2026-06",
                     f"/share/trade/{TID}"):
            html = self.page(path)
            page = _Page()
            page.feed(html)
            page.close()
            yield path, page

    def test_no_page_fetches_from_another_host(self):
        """The journal is offline (invariant 7): a web font or a tracker would
        tell a stranger each time the owner opened their trades."""
        far = re.compile(r"^\s*(https?:)?//", re.I)
        for path, page in self.walk():
            self.assertEqual([u for u in page.fetched if far.match(u)], [], path)
            for css in page.styles:
                self.assertIsNone(re.search(
                    r"url\(\s*['\"]?\s*(https?:)?//|@import", css, re.I), path)

    def test_the_token_is_read_when_it_is_needed(self):
        """Read as the script parses it is not there yet, and every pasted
        screenshot goes out as token=undefined."""
        read = re.compile(r"(\(\) => )?document\.body\.dataset\.token\b(?!\s*=[^=])")
        found = [m.group(1) for _, page in self.walk()
                 for script in page.scripts for m in read.finditer(script)]
        self.assertTrue(found)
        self.assertNotIn(None, found)

    def test_no_handler_is_named_like_a_field_of_its_form(self):
        """Inside a form the field wins the name, and the handler does nothing."""
        call = re.compile(r"(?<![\w.$])([A-Za-z_$][\w$]*)\s*\(")
        handlers = 0
        for path, page in self.walk():
            for fields, attrs in page.forms:
                called = {name for code in attrs for name in call.findall(code)}
                handlers += len(called)
                self.assertEqual(called & fields, set(), path)
        self.assertTrue(handlers)


if __name__ == "__main__":
    unittest.main()
