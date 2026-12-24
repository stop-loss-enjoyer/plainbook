#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""A record opened and saved with nothing changed loses nothing and is not
refused: the pictures its text links to in an older spelling, and the words a
playbook's limits were written in before the form asked for numbers."""
import os
import sys
import unittest
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from formpost import form_fields
from plainbook import store
from plainbook.model import IdeaBlock, Note, Plan, Playbook, Rule, Setup, Trade
from test_audit_server import Base as _Base

PIXEL = b"\x89PNG\r\n\x1a\n"
DAY = datetime(2026, 3, 2)


class UntouchedSaves(_Base):
    def pictures(self, folder, *names):
        os.makedirs(os.path.join(folder, "shots"), exist_ok=True)
        for name in names:
            with open(os.path.join(folder, "shots", name), "wb") as f:
                f.write(PIXEL)

    def respell(self, path):
        """The links of the file as Windows and as a hand wrote them."""
        with open(path, encoding="utf-8") as f:
            text = f.read()
        text = text.replace("](shots/a", "](shots\\a").replace("](shots/b", "](./shots/b")
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)

    def saved(self, address, action=None):
        code, page = self.answer(address)
        self.assertEqual(code, 200)
        action = action or address
        return self.answer(action, form_fields(page, action))

    def kept(self, folder, record, count):
        """Every picture is on the disk and linked under the name it has."""
        names = os.listdir(os.path.join(folder, "shots"))
        self.assertEqual(len(names), count, names)
        with open(os.path.join(folder, record), encoding="utf-8") as f:
            text = f.read()
        for name in names:
            self.assertIn(f"![](shots/{name})", text)

    def test_a_trade_keeps_its_pictures(self):
        store.save_trade(self.root, Trade(
            id="2026-03-02-01-eurusd", account="broker", pair="EURUSD",
            direction="long", style="swing", opened=DAY, closed=DAY,
            result="Win", pnl=10.0, updates="moved\n![](shots/a1.png)",
            conclusions="held\n![](shots/a2.png)\n![](shots/b3.png)"))
        folder = store.trade_dir(self.root, "2026-03-02-01-eurusd")
        self.pictures(folder, "a1.png", "a2.png", "b3.png")
        self.respell(os.path.join(folder, "trade.md"))
        self.S.drop_cache()         # written behind the back of the server
        self.assertEqual(self.saved("/edit/2026-03-02-01-eurusd")[0], 200)
        self.kept(folder, "trade.md", 3)

    def test_a_plan_keeps_its_pictures(self):
        store.save_plan(self.root, Plan(
            id="2026-03-02-eurusd", pair="EURUSD", day=DAY,
            plan="buy\n![](shots/a1.png)", review="done\n![](shots/b2.png)"))
        folder = store.plan_dir(self.root, "2026-03-02-eurusd")
        self.pictures(folder, "a1.png", "b2.png")
        self.respell(os.path.join(folder, "plan.md"))
        self.assertEqual(self.saved("/plan/2026-03-02-eurusd/edit")[0], 200)
        self.kept(folder, "plan.md", 2)

    def test_a_note_keeps_its_pictures(self):
        store.save_note(self.root, Note(
            id="2026-03-02-range", title="Range", day=DAY,
            blocks=[IdeaBlock(tf="H4", text="top", images=["shots/a1.png",
                                                           "shots/b2.png"])]))
        folder = store.note_dir(self.root, "2026-03-02-range")
        self.pictures(folder, "a1.png", "b2.png")
        self.respell(os.path.join(folder, "note.md"))
        self.assertEqual(self.saved("/note/2026-03-02-range/edit")[0], 200)
        self.kept(folder, "note.md", 2)

    def playbook(self, ident, **kw):
        store.save_playbook(self.root, Playbook(
            id=ident, name=ident, setups=[Setup(rules=[Rule(1, "wait")])], **kw))
        return store.playbook_dir(self.root, ident)

    def test_the_review_of_a_playbook_keeps_its_pictures(self):
        folder = self.playbook("looks", review="**02.03.2026**: fine\n"
                               "![](shots/review-01.png)\n![](shots/review-02.png)")
        self.pictures(folder, "review-01.png", "review-02.png")
        path = os.path.join(folder, "playbook.md")
        with open(path, encoding="utf-8") as f:
            text = f.read().replace("shots/review-01", "shots\\review-01")
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(text.replace("(shots/review-02", "(./shots/review-02"))
        self.assertEqual(self.saved("/playbook/looks/edit")[0], 200)
        self.kept(folder, "playbook.md", 2)

    def test_a_trade_with_no_setup_is_given_none(self):
        """A trade tied to the playbook later names no setup. The form drew
        the first one as picked, and fixing a word put it into the trade and
        its R into the row of that setup."""
        store.save_playbook(self.root, Playbook(
            id="two", name="two", setups=[Setup(name="A", rules=[Rule(1, "wait")]),
                                          Setup(name="B", rules=[Rule(2, "look")])]))
        store.save_trade(self.root, Trade(
            id="2026-03-02-02-gbpusd", account="broker", pair="GBPUSD",
            direction="long", style="swing", opened=DAY, closed=DAY,
            result="Win", pnl=10.0, playbook="two"))
        self.S.drop_cache()
        address = "/edit/2026-03-02-02-gbpusd"
        self.assertEqual(self.saved(address)[0], 200)
        t = store.load_trade(self.root, "2026-03-02-02-gbpusd")
        self.assertEqual((t.playbook, t.setup, t.deviations), ("two", "", None))
        # picked and ticked, it is recorded as before
        fields = form_fields(self.answer(address)[1], address)
        fields.update(setup_two=["B"], ticked=["1"], met_two=["2"])
        self.assertEqual(self.answer(address, fields)[0], 200)
        t = store.load_trade(self.root, "2026-03-02-02-gbpusd")
        self.assertEqual((t.setup, t.deviations), ("B", []))
        # ticked with no setup picked is still asked for one
        store.save_trade(self.root, Trade(**{**t.__dict__, "setup": "",
                                             "deviations": None}))
        self.S.drop_cache()
        fields = form_fields(self.answer(address)[1], address)
        fields["ticked"] = ["1"]
        self.assertEqual(self.answer(address, fields)[0], 400)

    def test_a_setup_since_renamed_stays_with_the_trade(self):
        store.save_playbook(self.root, Playbook(
            id="two", name="two", setups=[Setup(name="A", rules=[Rule(1, "wait")]),
                                          Setup(name="C", rules=[Rule(2, "look")])]))
        store.save_trade(self.root, Trade(
            id="2026-03-02-03-usdjpy", account="broker", pair="USDJPY",
            direction="long", style="swing", opened=DAY, closed=DAY,
            result="Win", pnl=10.0, playbook="two", setup="B"))
        self.S.drop_cache()
        self.assertEqual(self.saved("/edit/2026-03-02-03-usdjpy")[0], 200)
        self.assertEqual(store.load_trade(self.root, "2026-03-02-03-usdjpy").setup, "B")

    def test_boxes_brought_back_without_the_mark_are_read(self):
        """Back after a refused save: the browser restores the boxes and not
        the hidden field that says the list was touched."""
        store.save_playbook(self.root, Playbook(
            id="two", name="two", setups=[Setup(name="A", rules=[Rule(1, "wait")]),
                                          Setup(name="B", rules=[Rule(2, "look")])],
            filters=[Rule(3, "no news")], management=[Rule(4, "hold"), Rule(5, "log")]))
        store.save_trade(self.root, Trade(
            id="2026-03-02-04-audusd", account="broker", pair="AUDUSD",
            direction="long", style="swing", opened=DAY, closed=DAY,
            result="Win", pnl=10.0, playbook="two"))
        self.S.drop_cache()
        address = "/edit/2026-03-02-04-audusd"
        fields = form_fields(self.answer(address)[1], address)
        fields["met_two"] = ["3"]
        self.assertEqual(self.answer(address, fields)[0], 400)   # no setup picked
        fields["setup_two"] = ["B"]
        fields["held_two"] = ["4"]
        self.assertEqual(self.answer(address, fields)[0], 200)
        t = store.load_trade(self.root, "2026-03-02-04-audusd")
        self.assertEqual((t.setup, t.deviations, t.exit_deviations), ("B", [2], [5]))

    def test_limits_written_in_words_do_not_stop_a_save(self):
        folder = self.playbook("words", limits=[("open at once", "1 per pair"),
                                                ("max per week", "2-3")])
        path = os.path.join(folder, "playbook.md")
        with open(path, "rb") as f:
            before = f.read()
        self.assertEqual(self.saved("/playbook/words/edit")[0], 200)
        with open(path, "rb") as f:
            self.assertEqual(f.read(), before)
        fields = form_fields(self.answer("/playbook/words/edit")[1], "/playbook/words/edit")
        fields["limit_value"] = [v.replace("1 per pair", "two per pair")
                                 for v in fields["limit_value"]]
        code, page = self.answer("/playbook/words/edit", fields)
        self.assertEqual(code, 400)
        self.assertIn("is not a number", page)


del _Base

if __name__ == "__main__":
    unittest.main()
