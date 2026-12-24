#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""What a form refuses because it can be read two ways, what it says about a
limit already reached, the screenshots a save drops, and the words a new
journal starts with."""
import os
import shutil
import sys
import unittest
from datetime import datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from formpost import form_fields
from plainbook import store
from plainbook.balances import Journal
from plainbook.model import (Account, Adjustment, Playbook, RecordError, Rule,
                             Setup, Trade)
from test_audit_server import Base as _Base

DAY = datetime(2026, 3, 2)


class TypedAndKept(_Base):
    def trade(self, ident, **kw):
        t = Trade(**{**dict(id=ident, account="broker", pair="EURUSD",
                            direction="long", style="swing", opened=DAY,
                            closed=DAY, result="Win", pnl=10.0), **kw})
        store.save_trade(self.root, t)
        self.S.drop_cache()
        return store.trade_dir(self.root, ident)

    def setUp(self):
        super().setUp()
        for path in (store.vocabulary_file(self.root),):
            if os.path.exists(path):
                os.remove(path)
        for name in os.listdir(os.path.join(self.root, "journal", "trades")) if os.path.isdir(
                os.path.join(self.root, "journal", "trades")) else []:
            shutil.rmtree(store.trade_dir(self.root, name))
        self.S.drop_cache()
        self.S.drop_folder(os.path.join(self.root, store.TRASH))

    def trash(self):
        base = os.path.join(self.root, store.TRASH)
        return sorted(os.listdir(base)) if os.path.isdir(base) else []

    # --- money -------------------------------------------------------------
    def test_money_with_a_comma_of_thousands_is_refused(self):
        for text in ("10,000", "-1,250", "1,250$", "250,000"):
            with self.assertRaisesRegex(RecordError, "separator of thousands"):
                self.S.money_typed(text, "PnL")
        for text, value in (("12,5", 12.5), ("0,125", 0.125), ("1000", 1000),
                            ("1250,50", 1250.5), ("10.000", 10), ("-3,25", -3.25)):
            self.assertEqual(self.S.money_typed(text), value, text)

    def test_the_forms_of_money_refuse_it_and_a_price_does_not(self):
        page = self.answer("/account/new", {
            "id": ["ten"], "name": ["Ten"], "kind": ["broker"],
            "currency": ["USD"], "start": ["10,000"]})[1]
        self.assertIn("separator of thousands", page)
        self.assertNotIn("ten", Journal.load(self.root).accounts)
        self.assertRaises(RecordError, self.S.rule_money, "10,000", 1e5, "max loss")
        self.assertRaises(RecordError, self.S.daily_rule, "5,000")
        self.assertEqual(self.S.daily_rule("4,5%"), (None, 4.5))
        # a yen pair is quoted to three decimals
        self.assertEqual(self.S.figure("151,234"), 151.234)

    def test_every_form_of_money_reads_it_the_same(self):
        S = self.S
        with self.assertRaisesRegex(RecordError, r"as 1250 or as 1\.250"):
            S.money_typed("1,250")
        for save, data in (
                (S.record_money, {"account": ["broker"], "kind": ["deposit"],
                                  "amount": ["1,250"], "day": ["2026-03-02"]}),
                (S.correct_balance, {"account": ["broker"], "balance": ["1,250"],
                                     "day": ["2026-03-02"]}),
                (S.save_card, {"date": ["2026-03-02"], "pnl": ["1,250"]}),
                (S.save_week, {"week": ["2026-W10"], "pnl": ["1,250"]})):
            with self.assertRaisesRegex(RecordError, "separator of thousands", msg=save):
                save(data)
        self.trade("2026-03-02-01-eurusd")
        address = "/edit/2026-03-02-01-eurusd"
        fields = form_fields(self.answer(address)[1], address)
        fields["pnl"] = ["1,250"]
        code, page = self.answer(address, fields)
        self.assertEqual(code, 400)
        self.assertIn("separator of thousands", page)

    # --- risk --------------------------------------------------------------
    def test_a_bare_risk_above_a_hundred_is_refused(self):
        for text in ("150", "100.5", "1,000$", "10,000", "10,000%"):
            with self.assertRaises(RecordError, msg=text):
                self.S.parse_risk(text, 10000)
        for text, percent in (("100", 100), ("150%", 150), ("150$", 1.5),
                              ("1,125", 1.125), ("1,125%", 1.125), ("0,5", 0.5)):
            self.assertEqual(self.S.parse_risk(text, 10000), percent, text)

    def test_a_trade_that_holds_such_a_risk_still_saves(self):
        folder = self.trade("2026-03-02-01-eurusd", risk=150.0)
        address = "/edit/2026-03-02-01-eurusd"
        page = self.answer(address)[1]
        self.assertIn('value="150%"', page)
        self.assertEqual(self.answer(address, form_fields(page, address))[0], 200)
        self.assertEqual(store.load_trade(self.root, "2026-03-02-01-eurusd").risk, 150.0)
        self.assertTrue(os.path.isdir(folder))
        # and it is the last risk of its account, offered to the next trade
        page = self.answer("/new")[1]
        self.assertIn("&quot;broker&quot;: &quot;150%&quot;", page)
        self.assertIn('name="dup_risk_broker" inputmode="decimal" '
                      'style="width:110px" value="150%"', page)

    # --- screenshots -------------------------------------------------------
    def shots(self, folder, **files):
        os.makedirs(os.path.join(folder, "shots"), exist_ok=True)
        for name, raw in files.items():
            with open(os.path.join(folder, "shots", name.replace("_", "-") + ".png"), "wb") as f:
                f.write(raw)

    def test_a_screenshot_taken_off_goes_to_the_trash(self):
        folder = self.trade("2026-03-02-01-eurusd",
                            conclusions="a\n![](shots/concl-01.png)\n![](shots/concl-02.png)")
        self.shots(folder, concl_01=b"first", concl_02=b"second")
        address = "/edit/2026-03-02-01-eurusd"
        fields = form_fields(self.answer(address)[1], address)
        self.assertEqual(self.answer(address, fields)[0], 200)
        self.assertEqual(self.trash(), [])              # nothing left, nothing kept twice
        fields = form_fields(self.answer(address)[1], address)
        fields["have_concl"] = [v for v in fields["have_concl"] if "02" in v]
        self.assertEqual(len(fields["have_concl"]), 1)
        self.assertEqual(self.answer(address, fields)[0], 200)
        names = self.trash()
        self.assertEqual(len(names), 1, names)
        self.assertTrue(names[0].startswith("screenshot-2026-03-02-01-eurusd-"))
        with open(os.path.join(self.root, store.TRASH, names[0]), "rb") as f:
            self.assertEqual(f.read(), b"first")
        # it is a file and no record: the Trash card does not offer it
        self.assertEqual(store.trash_list(self.root), [])

    def test_a_screenshot_under_a_link_the_form_does_not_know_is_not_lost(self):
        folder = self.trade("2026-03-02-01-eurusd",
                            conclusions="a\n![the chart](shots/mine.png)")
        self.shots(folder, mine=b"mine")
        address = "/edit/2026-03-02-01-eurusd"
        fields = form_fields(self.answer(address)[1], address)
        self.assertEqual(self.answer(address, fields)[0], 200)
        left = os.listdir(os.path.join(folder, "shots"))
        self.assertTrue(left or self.trash())

    def untouched(self, ident="2026-03-02-01-eurusd"):
        address = "/edit/" + ident
        return self.answer(address, form_fields(self.answer(address)[1], address))[0]

    def test_a_stray_file_does_not_stop_a_save(self):
        folder = self.trade("2026-03-02-01-eurusd")
        self.shots(folder, **{"n" * 240: b"long", "locked": b"locked"})
        shots = os.path.join(folder, "shots")
        for name in ("noext", "notes.md", ".DS_Store", "Thumbs.db"):
            with open(os.path.join(shots, name), "wb") as f:
                f.write(name.encode())
        os.chmod(os.path.join(shots, "locked.png"), 0)
        self.assertEqual(self.untouched(), 200)
        self.assertEqual(len(self.trash()), 4, self.trash())    # not the two of the system
        self.assertEqual(store.trash_list(self.root), [])       # and none is a record
        # nothing is left aside to stand in the way of the next save
        self.assertFalse(os.path.exists(shots + ".old"))
        self.assertEqual(self.untouched(), 200)

    def test_pictures_left_aside_by_a_crash_come_back(self):
        folder = self.trade("2026-03-02-01-eurusd",
                            conclusions="a\n![](shots/conclusions-01.png)")
        self.shots(folder, conclusions_01=b"only copy")
        shots = os.path.join(folder, "shots")
        os.replace(shots, shots + ".old")
        self.assertEqual(self.untouched(), 200)
        with open(os.path.join(shots, "conclusions-01.png"), "rb") as f:
            self.assertEqual(f.read(), b"only copy")

    def test_a_picture_of_a_review_goes_to_the_trash(self):
        store.save_playbook(self.root, Playbook(
            id="looks", name="looks", setups=[Setup(rules=[Rule(1, "wait")])],
            review="fine\n![](shots/review-01.png)"))
        folder = store.playbook_dir(self.root, "looks")
        self.shots(folder, review_01=b"seen")
        address = "/playbook/looks/edit"
        fields = form_fields(self.answer(address)[1], address)
        fields.pop("have_review")
        fields["review"] = ["fine"]
        self.assertEqual(self.answer(address, fields)[0], 200)
        self.assertEqual(len(self.trash()), 1)

    # --- the limit in the form ---------------------------------------------
    def test_a_reached_limit_is_said_in_the_form_of_a_new_trade(self):
        now = datetime.now().replace(second=0, microsecond=0)
        for ident in ("hit", "fine"):
            store.save_account(self.root, Account(
                id=ident, name=ident, kind="prop", start_balance=10000,
                daily_loss_limit=500))
        self.trade(f"{now:%Y-%m-%d}-01-eurusd", account="hit", opened=now,
                   closed=now, opened_time=True, closed_time=True,
                   result="Lose", pnl=-600.0)
        page = self.answer("/new")[1]
        self.assertIn('class="limit-note over" data-account="hit" hidden', page)
        self.assertIn("daily loss limit reached", page)
        self.assertNotIn('data-account="fine" hidden', page)
        # a limit that is only near is no news here
        self.trade(f"{now:%Y-%m-%d}-02-eurusd", account="fine", opened=now,
                   closed=now, opened_time=True, closed_time=True,
                   result="Lose", pnl=-450.0)
        self.assertEqual(self.S.rule_lines(self.S.journal(), self.S.journal().accounts["fine"])[0], 1)
        self.assertNotIn('data-account="fine" hidden', self.answer("/new")[1])
        # the front page keeps to the balance alone
        self.assertNotIn("daily loss limit reached", self.answer("/")[1])

    # --- the lists ---------------------------------------------------------
    def test_a_new_journal_starts_with_plain_words(self):
        self.assertEqual(self.S.list_words("styles"), ["swing", "intraday", "scalp"])
        self.assertEqual(self.S.list_words("execution"), ["market", "limit", "stop"])

    def test_the_words_in_use_are_offered_until_the_list_is_edited(self):
        self.trade("2026-03-02-01-eurusd", style="EMT", execution=["SNR"])
        self.assertIn("EMT", self.S.list_words("styles"))
        self.assertIn("SNR", self.S.list_words("execution"))
        self.S.add_word({"kind": ["styles"], "word": ["news"]})
        self.assertEqual(self.S.list_words("styles"),
                         ["swing", "intraday", "scalp", "EMT", "news"])
        self.S.remove_word({"kind": ["styles"], "word": ["EMT"]})
        self.assertNotIn("EMT", self.S.list_words("styles"))


    def test_editing_one_list_leaves_the_words_in_use_in_the_others(self):
        self.trade("2026-03-02-01-eurusd", style="EMT", entry_tf="H8", execution=["SNR"])
        page = self.answer("/new")[1]
        for word in ("EMT", "H8", "SNR"):
            self.assertRegex(page, rf'value="{word}"|>{word}<')
        # its tile on the front page
        self.assertRegex(self.answer("/")[1], r'class="tile[^>]*>(?:(?!</div>).)*EMT')
        self.assertNotRegex(self.answer("/accounts")[1], r"\d+ \w+, not offered")
        self.assertRegex(self.answer("/accounts")[1],
                         r'(?s)id="list-styles"[^>]*><summary>[^<]*<span[^>]*>4 in the list')
        self.S.add_word({"kind": ["timeframes"], "word": ["M5"]})
        self.assertIn("EMT", self.S.list_words("styles"))
        self.assertIn("SNR", self.S.list_words("execution"))
        self.assertEqual(self.S.list_words("timeframes"),
                         ["M15", "H1", "H4", "D1", "H8", "M5"])

    def test_the_style_of_a_playbook_is_offered(self):
        store.save_playbook(self.root, Playbook(
            id="old", name="old", styles=["EMT prop"], setups=[Setup(rules=[Rule(1, "wait")])]))
        self.assertIn(">EMT prop<", self.answer("/new")[1])


class TrailingFloor(_Base):
    def test_a_payout_leaves_the_floor_and_a_deposit_lifts_it(self):
        """The floor hangs from the highest balance the account closed at. A
        payout lowers the balance and not that high; money added since makes a
        new one, or the account would seem to have room the firm never gave."""
        store.save_account(self.root, Account(
            id="trail", name="t", kind="prop", start_balance=100000,
            max_loss=10000, max_loss_mode="trailing"))
        store.save_trade(self.root, Trade(
            id="2026-03-02-01-eurusd", account="trail", pair="EURUSD",
            direction="long", style="swing", opened=DAY, closed=DAY,
            result="Win", pnl=8000.0))
        def floor():
            return Journal.load(self.root).prop("trail").floor
        self.assertEqual(floor(), 98000)
        for n, kind, amount, want in ((1, "withdrawal", -8000, 98000),
                                      (2, "deposit", 20000, 110000)):
            day = DAY + timedelta(days=n)
            store.save_adjustment(self.root, Adjustment(
                id=f"{day:%Y-%m-%d}-{kind}-trail", account="trail", kind=kind,
                amount=amount, day=day))
            self.assertEqual(floor(), want)


del _Base

if __name__ == "__main__":
    unittest.main()
