#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""What the files keep: a record written whole or not at all, a hand-added
key left alone, an emptied list staying empty, a deleted trade coming back to
where trades live."""
import os
import sys
import tempfile
import threading
import unittest
from datetime import datetime
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from plainbook import reports, store
from plainbook.balances import Journal
from plainbook.model import (Account, Adjustment, Plan, Playbook, Note, RecordError,
                             Trade)

WHEN = datetime(2026, 6, 2, 9)


def account(**over):
    fields = dict(id="a", start_balance=10000.0)
    fields.update(over)
    return Account(**fields)


def trade(ident="t", **over):
    fields = dict(account="a", pair="EURUSD", direction="long", style="swing",
                  risk=1.0, opened=WHEN, opened_time=True)
    fields.update(over)
    return Trade(id=ident, **fields)


class _Root(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = tmp.name
        store.make_layout(self.root)


class Writing(_Root):
    def test_a_record_is_on_the_disk_before_it_takes_its_name(self):
        """A power cut would leave an empty record."""
        calls = []
        with mock.patch("os.fsync", lambda fd: calls.append("fsync")), \
                mock.patch("os.replace", lambda a, b: calls.append("replace")):
            store.save_account(self.root, account())
        self.assertEqual(calls, ["fsync", "replace"])

    def test_a_save_that_fails_leaves_the_old_record(self):
        """A full disk must not leave half a record."""
        store.save_account(self.root, account(name="old"))
        with mock.patch("os.fsync", side_effect=OSError("disk full")), \
                self.assertRaises(OSError):
            store.save_account(self.root, account(name="new"))
        self.assertEqual(store.all_accounts(self.root)["a"].name, "old")

    def test_two_saves_at_once_do_not_share_a_temporary_file(self):
        """One would take the other's half-written file for its own."""
        seen = []
        both = threading.Barrier(2, timeout=10)

        def save():
            store.save_account(self.root, account())
            both.wait()         # both threads alive, so their names are their own

        with mock.patch("os.replace", lambda a, b: seen.append(a)):
            threads = [threading.Thread(target=save) for _ in range(2)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
        self.assertEqual(len(set(seen)), 2)

    def test_a_save_on_windows_waits_for_a_reader(self):
        """A file somebody is reading cannot be replaced there: one let go in
        time is written, one held on is an error as before, and elsewhere the
        first refusal is a real one."""
        for system, refusals, written in (("nt", 3, True), ("nt", 1000, False),
                                          ("posix", 1, False)):
            with self.subTest(system=system, refusals=refusals):
                asked = []

                def held(a, b):
                    asked.append(a)
                    if len(asked) <= refusals:
                        raise PermissionError(5, "Access is denied")
                with mock.patch("os.replace", held), mock.patch("os.name", system), \
                        mock.patch.object(store.time, "sleep"):
                    if written:
                        store.replace("a", "b")
                    else:
                        self.assertRaises(PermissionError, store.replace, "a", "b")
                self.assertEqual(len(asked), {3: 4, 1000: 40, 1: 1}[refusals])

    def test_a_report_that_fails_to_build_keeps_its_conclusions(self):
        """They are the one thing in the file that cannot be worked out again."""
        j = Journal({"a": account()}, [], [])
        reports.build(self.root, j, "2026-06", conclusions="mine")
        with mock.patch("plainbook.mdfile.dump", side_effect=RuntimeError), \
                self.assertRaises(RuntimeError):
            reports.build(self.root, j, "2026-06")
        self.assertEqual(reports.previous_conclusions(self.root, "2026-06"), "mine")

    def test_a_report_in_another_code_page_is_copied_before_it_is_rewritten(self):
        """Its bad bytes are read replaced: the rebuild would be for good."""
        raw = "---\nperiod: 2026-06\n---\n\n## Conclusions\n\n\u043f\u0440\u0438\u0432\u0435\u0442".encode("cp1251")
        path = reports.path(self.root, "2026-06")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            f.write(raw)
        reports.build(self.root, Journal({"a": account()}, [], []), "2026-06")
        self.assertTrue(os.path.isfile(path + ".bak"))
        with open(path + ".bak", "rb") as f:
            self.assertEqual(f.read(), raw)


class Keeping(_Root):
    def test_keys_added_by_hand_survive_a_save(self):
        a = account(extra={"broker login": "7"})
        self.assertEqual(store.text_to_account(store.account_to_text(a)).extra,
                         {"broker login": "7"})
        fee = Adjustment(id="c", account="a", kind="fee", amount=-1.0, day=WHEN)
        fee.extra = {"ref": "7"}
        self.assertEqual(store.text_to_adjustment(store.adjustment_to_text(fee)).extra,
                         {"ref": "7"})

    def test_an_emptied_list_stays_empty(self):
        """The defaults coming back would undo what the owner removed."""
        store.save_words(self.root, "styles", [])
        self.assertEqual(store.all_words(self.root, "styles"), [])

    def test_a_stop_at_the_entry_is_refused(self):
        """It divides every R of the prices by zero."""
        with self.assertRaises(RecordError):
            trade(entry_price=1.1, stop_price=1.1).check()

    def test_a_price_below_zero_is_refused(self):
        with self.assertRaises(RecordError):
            trade(best_price=-1.1).check()


class TheTrash(_Root):
    def back(self, kind, ident):
        (name,) = [x[0] for x in store.trash_list(self.root)
                   if x[1:3] == (kind, ident)]
        self.assertEqual(store.restore(self.root, name), (kind, ident))

    def test_a_trade_named_like_another_kind_comes_back_as_a_trade(self):
        """A hand-made folder "plan-b" was restored among the plans, where no
        page reads a trade, and "card-b" was not listed at all."""
        for kind in ("plan", "playbook", "note", "card", "week", "adjustment",
                     "account"):
            with self.subTest(kind):
                ident = f"{kind}-b"
                store.save_trade(self.root, trade(ident))
                store.delete_trade(self.root, ident)
                self.back("trade", ident)
                self.assertEqual(store.load_trade(self.root, ident).pair, "EURUSD")

    def test_the_other_folder_records_still_come_back_as_themselves(self):
        store.save_plan(self.root, Plan(id="b", pair="EURUSD", day=WHEN.date()))
        store.save_playbook(self.root, Playbook(id="b", name="B"))
        store.save_note(self.root, Note(id="b", title="t", day=WHEN))
        for kind, delete in (("plan", store.delete_plan),
                             ("playbook", store.delete_playbook),
                             ("note", store.delete_note)):
            with self.subTest(kind):
                delete(self.root, "b")
                self.back(kind, "b")


if __name__ == "__main__":
    unittest.main()
