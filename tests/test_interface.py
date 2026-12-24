#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Small faults of the screen and of the start found on a new trader's first
day (24.12.2026): the forms and pages over HTTP, and the start of the server
beside a program that is not a journal."""
import contextlib
import http.server
import io
import os
import socket
import subprocess
import sys
import threading
import unittest
from datetime import datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from plainbook import __version__, store
from plainbook.balances import Journal
from plainbook.model import Account, Trade
from test_audit_server import Base

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class Forms(Base):
    def test_the_risk_says_how_money_is_typed(self):
        _, page = self.answer("/new")
        self.assertIn(">risk, % or money as 150$</label>", page)
        self.assertIn('<th class="num">risk, % or money as 150$</th>', page)
        t = self.trade("2026-04-01-01-eurusd")
        _, page = self.answer(f"/edit/{t.id}")
        self.assertIn(">risk, % or money as 150$</label>", page)

    def test_the_stop_is_the_planned_one(self):
        line = "Moved the stop? Press Breakeven or write an Update."
        _, page = self.answer("/new")
        self.assertIn(">stop, as planned</label>", page)
        self.assertNotIn(line, page)        # nothing to move yet
        t = self.trade("2026-04-02-01-eurusd")
        self.assertIn(line, self.answer(f"/edit/{t.id}")[1])
        # a closed trade has neither the button nor the update
        t = self.trade("2026-04-02-02-eurusd", result="Win", pnl=10.0,
                       closed=datetime(2026, 4, 3))
        self.assertNotIn(line, self.answer(f"/edit/{t.id}")[1])

    def test_the_pair_fields_leave_autocomplete_to_the_script(self):
        for path in ("/new", "/plan/new"):
            _, page = self.answer(path)
            start = page.index('<input type="text" name="pair"')
            tag = page[start:page.index(">", start)]
            self.assertNotIn(' autocomplete="off"', tag, path)
            self.assertIn("""onfocus="this.autocomplete='off'\"""", tag, path)

    def test_the_way_back_from_breakeven_is_named(self):
        t = self.trade("2026-04-04-01-eurusd", breakeven=datetime(2026, 4, 4, 12))
        _, page = self.answer(f"/trade/{t.id}")
        self.assertIn(">Undo breakeven</button>", page)

    def test_one_trade_is_said_in_the_singular(self):
        self.trade("2026-05-05-01-nzdusd", pair="NZDUSD", result="Win", pnl=10.0,
                   closed=datetime(2026, 5, 6))
        _, page = self.answer("/?pair=NZDUSD")
        self.assertIn('<div class="value">1</div><div class="sub">trade</div>', page)

    def test_a_lone_equity_curve_has_a_drawing_for_a_narrow_window(self):
        for day, account in ((1, "broker"), (2, "second")):
            self.trade(f"2026-06-0{day}-01-audusd", account=account, pair="AUDUSD",
                       result="Win", pnl=10.0, closed=datetime(2026, 6, 5))
        _, page = self.answer("/stats?account=broker")
        self.assertIn('<svg id="acc-0-narrow" viewBox="0 0 680 ', page)
        # several curves are each as wide as their cell already
        self.assertNotIn('-narrow" viewBox', self.answer("/stats")[1])

    def test_an_empty_plan_is_refused_and_nothing_is_written(self):
        form = {"blocks": "1", "title": " ", "pair": "", "from": "2026-04-06",
                "plan_text": " \r\n", "idea_text_1": "", "idea_tf_1": ""}
        before = [k.id for k in store.all_plans(self.root, [])]
        code, page = self.answer("/plan/new", form)
        self.assertEqual(code, 400)
        self.assertIn("the plan is empty", page)
        self.assertEqual([k.id for k in store.all_plans(self.root, [])], before)
        for n, part in enumerate(({"title": "weekly"}, {"pair": "eurusd"},
                                  {"plan_text": "wait"}, {"idea_text_1": "up"}), 1):
            code, _ = self.answer("/plan/new", dict(form, **part))
            self.assertEqual(code, 200, part)
            self.assertEqual(len(store.all_plans(self.root, [])), len(before) + n)


class NoAccount(Base):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        for name in ("broker", "second", "empty"):
            os.remove(os.path.join(cls.root, "journal", "accounts", name + ".md"))
        cls.S.drop_cache()

    def test_a_trade_asks_for_an_account_first(self):
        code, page = self.answer("/new")
        self.assertEqual(code, 200)
        self.assertIn("Create an account first", page)
        self.assertIn('href="/accounts"', page)
        self.assertNotIn('name="risk"', page)

    def test_an_empty_account_is_asked_for_by_name(self):
        code, page = self.answer("/new", self.trade_form(account=""))
        self.assertEqual(code, 400)
        self.assertIn("pick an account", page)


class RuleColours(unittest.TestCase):
    def test_only_the_rule_reached_is_red(self):
        import plainbook.server as S
        now = datetime(2026, 8, 20, 15)
        a = Account(id="prop", kind="prop", start_balance=10000,
                    daily_loss_limit=500, max_loss=5000, profit_target=800,
                    min_days=4)
        t = Trade(id="2026-08-20-01-eurusd", account="prop", pair="EURUSD",
                  direction="long", style="swing", entry_tf="H4", risk=1.0,
                  opened=now - timedelta(hours=2), opened_time=True,
                  result="Lose", pnl=-500.0, closed=now - timedelta(hours=1),
                  closed_time=True)
        cls, html = S.daily_limit_state(Journal({"prop": a}, [t], []), a, now)
        self.assertEqual(cls, " over")          # the tile is still red
        lines = html.split("</div>")[:-1]
        self.assertIn('class="sub rule-over">daily loss limit reached', lines[0])
        for line in lines[1:]:
            self.assertIn('<div class="sub">', line)


class Foreign(http.server.BaseHTTPRequestHandler):
    """A program that is not Plainbook, noting what it is sent."""
    seen = []

    def do_GET(self):
        self.seen.append((self.command, self.path))
        self.send_response(200)
        self.send_header("Content-Length", "0")
        self.end_headers()

    do_HEAD = do_POST = do_GET

    def log_message(self, *args):
        pass


class Start(unittest.TestCase):
    def setUp(self):
        import tempfile
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.backup = os.path.join(self.tmp.name, "given.plainbook")
        with open(self.backup, "wb") as f:
            f.write(b"every record of the owner")
        Foreign.seen = []
        self.foreign = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Foreign)
        threading.Thread(target=self.foreign.serve_forever, daemon=True).start()
        self.addCleanup(self.foreign.server_close)
        self.addCleanup(self.foreign.shutdown)
        self.port = self.foreign.server_address[1]

    def run_module(self, *args, port=None):
        env = dict(os.environ, PLAINBOOK_PORT=str(port or self.port),
                   PLAINBOOK_ROOT=os.path.join(self.tmp.name, "records"),
                   PLAINBOOK_OPEN="0")
        return subprocess.run([sys.executable, "-m", "plainbook", *args], cwd=REPO,
                              env=env, capture_output=True, text=True, timeout=30)

    def test_another_program_on_the_port_is_given_nothing(self):
        done = self.run_module(self.backup)
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertIn("is not Plainbook", done.stdout)
        self.assertIn("PLAINBOOK_PORT", done.stdout)
        self.assertNotIn("already running", done.stdout)
        self.assertNotIn("POST", [method for method, _ in Foreign.seen])

    def test_hand_over_asks_before_it_sends(self):
        import plainbook.server as S
        opened = []
        real, S.open_journal = S.open_journal, opened.append
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                S.hand_over(f"http://localhost:{self.port}", self.backup)
        finally:
            S.open_journal = real
        self.assertEqual(opened, [])
        self.assertNotIn("POST", [method for method, _ in Foreign.seen])

    def test_a_port_nobody_speaks_on_is_not_a_journal(self):
        import plainbook.server as S
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        self.assertFalse(S.is_plainbook(port))

    def test_help_and_version_print_and_write_nothing(self):
        for word, said in (("--help", "usage: plainbook"), ("-h", "usage: plainbook"),
                           ("--version", __version__)):
            done = self.run_module(word)
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertIn(said, done.stdout)
            self.assertNotIn("records:", done.stdout)
        self.assertFalse(os.path.exists(os.path.join(self.tmp.name, "records")))

    def test_the_address_is_out_before_the_journal_is_served(self):
        import plainbook.server as S

        class Out(io.StringIO):
            flushed = ""

            def flush(self):
                self.flushed = self.getvalue()

        out, served = Out(), []

        class Stub:
            def __init__(self, *args):
                pass

            def serve_forever(self):
                served.append(out.flushed)

        old = S.Server, S.ROOT, S.DRAFTS
        S.Server, S.ROOT = Stub, self.tmp.name
        S.DRAFTS = os.path.join(self.tmp.name, ".drafts")
        os.environ["PLAINBOOK_OPEN"] = "0"
        try:
            with contextlib.redirect_stdout(out):
                S.main(argv=[])
        finally:
            S.Server, S.ROOT, S.DRAFTS = old
            os.environ.pop("PLAINBOOK_OPEN", None)
        self.assertIn("Plainbook: http://localhost:", served[0])
        self.assertIn("records: ", served[0])


if __name__ == "__main__":
    unittest.main()
