#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Saves that arrive together, and the same form sent twice.

The server answers each request on a thread of its own. Before the lock on
the saves, eight new trades sent at once left four on the disk while seven
pages said "Trade opened", and eight updates of one trade left two."""
import glob
import json
import os
import re
import shutil
import socket
import sys
import threading
import time
import unittest
import urllib.parse
from datetime import datetime
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from formpost import form_fields
from plainbook import server, store
from plainbook.model import (Account, IdeaBlock, Note, Plan, Playbook, Rule,
                             Setup)
from test_audit_server import Base as _Base

PNG = b"\x89PNG\r\n\x1a\n" + b"\0" * 32
SAID = "Already saved, not written twice"


class SavesAtOnce(_Base):
    def together(self, jobs):
        """Every (path, fields) posted at the same moment -> the answers."""
        gate, out = threading.Barrier(len(jobs)), []

        def go(path, fields):
            gate.wait()
            out.append(self.answer(path, fields))
        threads = [threading.Thread(target=go, args=job) for job in jobs]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        return out

    def new_trade(self, pair):
        fields = form_fields(self.answer("/new")[1], "/new")
        fields.update(account=["broker"], pair=[pair], direction=["long"],
                      style=["swing"], risk=["1"])
        return fields

    def trades(self, pair):
        return glob.glob(os.path.join(self.root, "journal", "trades",
                                      f"*-{pair.lower()}"))

    def test_new_trades_sent_at_once_are_all_kept(self):
        out = self.together([("/new", self.new_trade("AUDUSD")) for _ in range(8)])
        self.assertEqual([code for code, _ in out], [200] * 8)
        self.assertEqual(len(self.trades("AUDUSD")), 8)

    def test_updates_sent_at_once_are_all_kept(self):
        self.answer("/new", self.new_trade("NZDUSD"))
        folder = self.trades("NZDUSD")[0]
        trade = "/trade/" + os.path.basename(folder)
        jobs = []
        for i in range(8):
            fields = form_fields(self.answer(trade)[1], trade + "/update")
            fields["update"] = [f"line-{i}"]
            jobs.append((trade + "/update", fields))
        self.together(jobs)
        with open(os.path.join(folder, "trade.md"), encoding="utf-8") as f:
            self.assertEqual(sorted(re.findall(r"line-\d", f.read())),
                             [f"line-{i}" for i in range(8)])

    def test_the_same_form_twice_is_one_trade(self):
        fields = self.new_trade("USDJPY")
        self.assertIn("Trade opened", self.answer("/new", fields)[1])
        code, page = self.answer("/new", fields)
        self.assertEqual(code, 200)
        self.assertIn("Already saved, not written twice", page)
        self.assertEqual(len(self.trades("USDJPY")), 1)

    def test_a_double_click_is_one_trade(self):
        fields = self.new_trade("USDCAD")
        self.together([("/new", fields)] * 2)
        self.assertEqual(len(self.trades("USDCAD")), 1)

    def test_a_form_changed_after_back_is_a_trade_of_its_own(self):
        fields = self.new_trade("EURJPY")
        self.answer("/new", fields)
        self.answer("/new", dict(fields, risk=["2"]))
        self.assertEqual(len(self.trades("EURJPY")), 2)

    def test_a_trade_deleted_since_is_written_again(self):
        fields = self.new_trade("GBPJPY")
        self.answer("/new", fields)
        name = os.path.basename(self.trades("GBPJPY")[0])
        self.answer(f"/trade/{name}/delete", {"x": "1"})
        self.assertEqual(self.trades("GBPJPY"), [])
        self.answer("/new", fields)
        self.assertEqual(len(self.trades("GBPJPY")), 1)

    def test_a_deposit_clicked_twice_is_counted_once(self):
        def deposits():
            return len(glob.glob(os.path.join(self.root, "journal", "adjustments",
                                              "*-deposit-second*.md")))
        fields = form_fields(self.answer("/accounts")[1], "/money/new")
        fields.update(account=["second"], kind=["deposit"], amount=["500"])
        self.together([("/money/new", fields)] * 2)
        self.assertEqual(deposits(), 1)
        # one after the other as well: two at once may take the same id and
        # leave one record by luck
        self.assertIn(SAID, self.answer("/money/new", fields)[1])
        self.assertEqual(deposits(), 1)
        # the page drawn afterwards records the same sum again when asked to
        again = form_fields(self.answer("/accounts")[1], "/money/new")
        again.update(account=["second"], kind=["deposit"], amount=["500"])
        self.answer("/money/new", again)
        self.assertEqual(deposits(), 2)

    # what the first save wrote is gone or changed: the form is a new save

    def test_a_deposit_whose_name_another_took_is_written_again(self):
        def form(amount):
            fields = form_fields(self.answer("/accounts")[1], "/money/new")
            fields.update(account=["empty"], kind=["deposit"], amount=[amount],
                          day=["2026-03-02"])
            return fields

        def standing():
            return sorted((c.amount, c.id) for c in store.all_adjustments(self.root)
                          if c.account == "empty")
        first = form("500")
        self.answer("/money/new", first)
        [(_, name)] = standing()
        self.answer("/money/delete", {"id": name})
        self.answer("/money/new", form("700"))
        self.assertEqual(standing(), [(700, name)])         # the freed id
        self.assertNotIn(SAID, self.answer("/money/new", first)[1])
        self.assertEqual([a for a, _ in standing()], [500, 700])

    def test_a_note_whose_name_another_took_is_written_again(self):
        def form(text):
            fields = form_fields(self.answer("/note/new")[1], "/note/new")
            fields.update(title=["Same title"], date=["2026-03-02"],
                          idea_text_1=[text])
            return fields

        def standing():
            return sorted((n.blocks[0].text, n.id) for n in store.all_notes(self.root)
                          if n.title == "Same title")
        first = form("the first")
        self.answer("/note/new", first)
        [(_, name)] = standing()
        self.answer(f"/note/{name}/delete", {"x": "1"})
        self.answer("/note/new", form("another"))
        self.assertEqual(standing(), [("another", name)])
        self.assertNotIn(SAID, self.answer("/note/new", first)[1])
        self.assertEqual([t for t, _ in standing()], ["another", "the first"])

    def adding(self, page, action, field, file):
        """The form of a record's page that adds a line to it: sent twice it is
        one line, and sent again after the line was taken out it is written."""
        fields = form_fields(self.answer(page)[1], page + action)
        fields[field] = ["a line of its own"]

        def lines():
            with open(file, encoding="utf-8") as f:
                return f.read().count("a line of its own")
        with open(file, encoding="utf-8") as f:
            before = f.read()
        self.answer(page + action, fields)
        self.assertEqual(lines(), 1)
        self.assertIn(SAID, self.answer(page + action, fields)[1])
        self.assertEqual(lines(), 1)
        with open(file, "w", encoding="utf-8", newline="\n") as f:
            f.write(before)
        self.assertNotIn(SAID, self.answer(page + action, fields)[1])
        self.assertEqual(lines(), 1)

    def test_an_update_of_a_trade_taken_out_is_written_again(self):
        t = self.trade("2026-03-03-01-eurchf", pair="EURCHF")
        self.adding(f"/trade/{t.id}", "/update", "update",
                    os.path.join(store.trade_dir(self.root, t.id), "trade.md"))

    def test_an_update_of_a_plan_taken_out_is_written_again(self):
        store.save_plan(self.root, Plan(id="2026-03-03-eurchf", title="Range",
                                        pair="EURCHF", day=datetime(2026, 3, 3)))
        self.adding("/plan/2026-03-03-eurchf", "/update", "update",
                    os.path.join(store.plan_dir(self.root, "2026-03-03-eurchf"), "plan.md"))

    def test_a_review_of_a_playbook_taken_out_is_written_again(self):
        store.save_playbook(self.root, Playbook(
            id="pull", name="Pull", styles=["swing"], version="1.0",
            setups=[Setup(rules=[Rule(1, "one")])]))
        self.adding("/playbook/pull", "/review", "review",
                    os.path.join(store.playbook_dir(self.root, "pull"), "playbook.md"))

    # the second click of a form that would be refused on its own answer

    def test_a_close_clicked_twice_ends_on_the_trade_and_not_on_an_error(self):
        t = self.trade("2026-03-04-01-eurnzd", pair="EURNZD")
        fields = form_fields(self.answer(f"/close/{t.id}")[1], f"/close/{t.id}")
        fields.update(result=["Lose"], pnl=["-10"], exit=["2026-03-04T12:00"])
        self.assertEqual(self.answer(f"/close/{t.id}", fields)[0], 200)
        code, page = self.answer(f"/close/{t.id}", fields)
        self.assertEqual(code, 200)
        self.assertIn(SAID, page)
        # opened again, the trade is closed by the same form
        self.answer(f"/trade/{t.id}/reopen", {"x": "1"})
        self.assertNotIn(SAID, self.answer(f"/close/{t.id}", fields)[1])
        self.assertFalse(store.load_trade(self.root, t.id).is_open)

    def test_an_edit_that_moves_the_trade_clicked_twice(self):
        t = self.trade("2026-03-05-01-eursek", pair="EURSEK")
        fields = form_fields(self.answer(f"/edit/{t.id}")[1], f"/edit/{t.id}")
        fields["pair"] = ["EURNOK"]
        self.assertEqual(self.answer(f"/edit/{t.id}", fields)[0], 200)
        code, page = self.answer(f"/edit/{t.id}", fields)
        self.assertEqual(code, 200)
        self.assertIn(SAID, page)
        self.assertEqual(len(self.trades("EURNOK")), 1)

    def test_a_copy_deleted_since_is_written_again_by_the_same_edit(self):
        t = self.trade("2026-03-06-01-gbpchf", pair="GBPCHF")
        fields = form_fields(self.answer(f"/edit/{t.id}")[1], f"/edit/{t.id}")
        fields.update(dup=["second"], dup_risk_second=["1"])

        def copies():
            return [x.id for x in store.all_trades(self.root)
                    if x.pair == "GBPCHF" and x.account == "second"]
        self.answer(f"/edit/{t.id}", fields)
        self.answer(f"/edit/{t.id}", fields)
        [copy] = copies()
        self.answer(f"/trade/{copy}/delete", {"x": "1"})
        self.answer(f"/edit/{t.id}", fields)
        self.assertEqual(len(copies()), 1)

    def test_an_account_created_twice_is_said_to_be_saved(self):
        for kind, lands in (("broker", "/accounts"), ("prop", "/account/twice-prop/rules")):
            with self.subTest(kind=kind):
                fields = form_fields(self.answer("/accounts")[1], "/account/new")
                fields.update(id=["twice-" + kind], kind=[kind])
                body = urllib.parse.urlencode(fields, doseq=True)
                for said in ("Account", "Already"):
                    code, head, _ = self.raw("POST", "/account/new", body)
                    self.assertEqual(code, 303)
                    self.assertTrue(head["Location"].startswith(lands), head["Location"])
                    self.assertIn("said=" + said, head["Location"])

    def test_a_form_cannot_name_what_the_guard_remembers(self):
        fields = form_fields(self.answer("/accounts")[1], "/pair/new")
        fields.update(pair=["EURPLN"], token=["0" * 16], wrote=[self.root])
        self.answer("/pair/new", fields)
        self.assertNotIn(SAID, self.answer("/pair/new", fields)[1])

    # the pictures of a form sent twice

    def paste(self, token, zone, mark):
        code, _, body = self.raw("POST", f"/draft/upload?token={token}&zone={zone}",
                                 PNG + mark, {"Content-Type": "image/png"})
        self.assertEqual(code, 200)
        return json.loads(body)["file"]

    def shots(self, folder):
        """The marks of the pictures a record holds, by their names."""
        out = []
        for path in sorted(glob.glob(os.path.join(folder, "shots", "*"))):
            with open(path, "rb") as f:
                out.append(f.read()[len(PNG):])
        return out

    def records(self):
        """(name, address of the edit form, zone, folder) of a note, a plan, a
        playbook and a trade."""
        store.save_note(self.root, Note(id="2026-03-01-a-note", title="A note",
                                        day=datetime(2026, 3, 1),
                                        blocks=[IdeaBlock("H4", "a text")]))
        store.save_plan(self.root, Plan(id="2026-03-01-eurusd", title="Range",
                                        pair="EURUSD", day=datetime(2026, 3, 1),
                                        analysis=[IdeaBlock("H4", "a text")]))
        # a record saved anew by the next test takes no pictures of the last one
        shutil.rmtree(os.path.join(store.playbook_dir(self.root, "pictures"), "shots"),
                      ignore_errors=True)
        store.save_playbook(self.root, Playbook(
            id="pictures", name="Pictures", version="1.0", review="a word",
            setups=[Setup(rules=[Rule(1, "one")])]))
        t = self.trade("2026-03-01-01-eurcad", pair="EURCAD")
        return [("note", "/note/2026-03-01-a-note/edit", "idea-1",
                 store.note_dir(self.root, "2026-03-01-a-note")),
                ("plan", "/plan/2026-03-01-eurusd/edit", "idea-1",
                 store.plan_dir(self.root, "2026-03-01-eurusd")),
                ("playbook", "/playbook/pictures/edit", "review",
                 store.playbook_dir(self.root, "pictures")),
                ("trade", f"/edit/{t.id}", "idea-1", store.trade_dir(self.root, t.id))]

    def test_an_edit_clicked_twice_keeps_the_pasted_picture(self):
        for name, path, zone, folder in self.records():
            with self.subTest(record=name):
                fields = form_fields(self.answer(path)[1], path)
                fields["file_" + zone] = [self.paste(fields["token"][0], zone, b"1")]
                self.assertEqual(self.answer(path, fields)[0], 200)
                self.assertIn(SAID, self.answer(path, fields)[1])
                self.assertEqual(self.shots(folder), [b"1"])

    def test_back_and_a_changed_word_does_not_drop_the_pasted_picture(self):
        for name, path, zone, folder in self.records():
            with self.subTest(record=name):
                fields = form_fields(self.answer(path)[1], path)
                fields["file_" + zone] = [self.paste(fields["token"][0], zone, b"1")]
                self.answer(path, fields)
                fields["blocks" if zone == "review" else "idea_text_1"] = ["another word"]
                code, page = self.answer(path, fields)
                self.assertEqual(code, 400)
                self.assertIn("open the record again", page)
                self.assertNotIn("paste them again", page)
                self.assertEqual(self.shots(folder), [b"1"])
                # a form opened afresh saves
                fresh = form_fields(self.answer(path)[1], path)
                self.assertEqual(self.answer(path, fresh)[0], 200)
                self.assertEqual(self.shots(folder), [b"1"])

    def test_back_after_the_first_picture_was_taken_off(self):
        """The two left were numbered afresh, so the form names one that is
        gone and one that is now another."""
        for name, path, zone, folder in self.records():
            if name == "playbook":
                continue        # its pictures keep their names
            with self.subTest(record=name):
                fields = form_fields(self.answer(path)[1], path)
                fields["file_" + zone] = [self.paste(fields["token"][0], zone, m)
                                          for m in (b"1", b"2", b"3")]
                self.answer(path, fields)
                fields = form_fields(self.answer(path)[1], path)
                for key in ("have_" + zone, "order_" + zone):
                    fields[key] = fields[key][1:]
                self.assertEqual(self.answer(path, fields)[0], 200)
                self.assertEqual(self.shots(folder), [b"2", b"3"])
                fields["idea_text_1"] = ["another word"]
                self.assertEqual(self.answer(path, fields)[0], 400)
                self.assertEqual(self.shots(folder), [b"2", b"3"])

    def test_a_form_whose_pictures_kept_their_names_is_sent_again(self):
        for name, path, zone, folder in self.records():
            with self.subTest(record=name):
                fields = form_fields(self.answer(path)[1], path)
                fields["file_" + zone] = [self.paste(fields["token"][0], zone, b"1")]
                self.answer(path, fields)
                fields = form_fields(self.answer(path)[1], path)
                for word in ("one word", "another word"):
                    fields["review" if zone == "review" else "idea_text_1"] = [word]
                    self.assertEqual(self.answer(path, fields)[0], 200)
                self.assertEqual(self.shots(folder), [b"1"])

    def test_back_writes_a_second_trade_with_a_picture_of_its_own(self):
        """The old thumbnail taken out, another picture pasted: a new trade."""
        fields = self.new_trade("EURHUF")
        token = fields["token"][0]
        fields["file_idea-1"] = [self.paste(token, "idea-1", b"1")]
        self.assertEqual(self.answer("/new", fields)[0], 200)
        old = fields["file_idea-1"]
        fields.update(pair=["EURDKK"], **{"file_idea-1": [self.paste(token, "idea-1", b"2")]})
        self.assertNotEqual(fields["file_idea-1"], old)
        self.assertEqual(self.answer("/new", fields)[0], 200)
        [folder] = self.trades("EURDKK")
        self.assertEqual(self.shots(folder), [b"2"])
        [folder] = self.trades("EURHUF")
        self.assertEqual(self.shots(folder), [b"1"])

    def test_a_form_left_open_in_another_tab(self):
        """The other tab pasted a picture, or took one off: a form drawn before
        it is refused, whatever the names are now, and one drawn after saves."""
        for name, path, zone, folder in self.records():
            for what, left in (("paste", [b"1", b"2", b"3"]), ("take off", [b"2", b"3"])):
                with self.subTest(record=name, what=what):
                    if what == "paste":
                        fields = form_fields(self.answer(path)[1], path)
                        fields["file_" + zone] = [
                            self.paste(fields["token"][0], zone, m) for m in (b"1", b"2")]
                        self.assertEqual(self.answer(path, fields)[0], 200)
                    one, other = (form_fields(self.answer(path)[1], path) for _ in range(2))
                    if what == "paste":
                        one["file_" + zone] = [self.paste(one["token"][0], zone, b"3")]
                    else:
                        for key in ("have_" + zone, "order_" + zone):
                            one[key] = one[key][1:]
                    self.assertEqual(self.answer(path, one)[0], 200)
                    other["review" if zone == "review" else "idea_text_1"] = ["another word"]
                    code, page = self.answer(path, other)
                    self.assertEqual(code, 400)
                    self.assertIn("open the record again", page)
                    self.assertEqual(self.shots(folder), left)
            # taken off the disk by hand: the record is not held for it
            os.remove(sorted(glob.glob(os.path.join(folder, "shots", "*")))[0])
            os.mkdir(os.path.join(folder, "shots", "a folder"))
            fields = form_fields(self.answer(path)[1], path)
            self.assertEqual(self.answer(path, fields)[0], 200)
            self.assertEqual(self.answer(path)[0], 200)
            shutil.rmtree(os.path.join(folder, "shots"))

    def test_a_review_line_deleted_with_its_thumbnail_kept(self):
        name, path, zone, folder = self.records()[2]
        fields = form_fields(self.answer(path)[1], path)
        fields["file_review"] = [self.paste(fields["token"][0], zone, b"1")]
        self.answer(path, fields)
        fields = form_fields(self.answer(path)[1], path)
        fields["review"] = ["no line for it"]
        self.answer(path, fields)
        for _ in range(2):
            fields = form_fields(self.answer(path)[1], path)
            self.assertEqual(self.answer(path, fields)[0], 200)
        self.assertEqual(self.shots(folder), [b"1"])

    def test_a_pasted_picture_swept_since_is_said_and_not_dropped(self):
        fields = self.new_trade("EURSGD")
        name = self.paste(fields["token"][0], "idea-1", b"1")
        server.drop_draft("0" * 16)         # of another form, touches nothing
        shutil.rmtree(server.draft_dir(fields["token"][0]))
        fields["file_idea-1"] = [name]
        code, page = self.answer("/new", fields)
        self.assertEqual(code, 400)
        self.assertIn("no longer kept", page)
        self.assertEqual(self.trades("EURSGD"), [])

    # the lock and the cache

    def test_a_client_that_does_not_read_holds_nobody(self):
        """Refused forms sent down one connection and no answer read: the
        server stands in the writing of them, and the next save must not."""
        body = b"pair=X&pad=" + b"x" * 64
        one = (f"POST /new HTTP/1.1\r\nHost: 127.0.0.1:{self.port}\r\n"
               f"Content-Length: {len(body)}\r\n\r\n").encode() + body
        s = socket.socket()
        self.addCleanup(s.close)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4096)
        s.connect(("127.0.0.1", self.port))
        s.sendall(one * 200)
        time.sleep(0.5)
        done = threading.Event()

        def save():
            self.answer("/new", self.new_trade("CADJPY"))
            done.set()
        threading.Thread(target=save, daemon=True).start()
        self.assertTrue(done.wait(10), "the save waits for a client that does not read")
        self.assertEqual(len(self.trades("CADJPY")), 1)

    def test_a_picture_for_the_card_goes_through_the_same_door(self):
        """The one form read apart from the others is answered after the lock
        is let go as well."""
        held = []

        def add(handler, raw, kind, q):
            held.append((self.S._WRITES.locked(), type(handler.wfile).__name__))
            handler._go("/")
        with mock.patch.object(self.S.Handler, "_add_card_picture", add):
            self.raw("POST", "/card-picture/add", "x")
        self.assertEqual(held, [(True, "BytesIO")])

    def test_a_save_that_fails_says_so_and_lets_the_next_one_in(self):
        def half(handler, *args):
            handler._go("/")                    # an answer begun and never sent
            raise OSError("disk")
        with mock.patch.object(self.S.Handler, "_save", half), \
                mock.patch.object(self.S.traceback, "print_exc"):
            self.assertEqual(self.answer("/note/new", {"title": "x"})[0], 500)
        self.answer("/new", self.new_trade("CHFJPY"))
        self.assertEqual(len(self.trades("CHFJPY")), 1)

    def test_a_journal_read_before_a_save_is_not_kept_after_it(self):
        """A page that began to read before a save ended used to put its old
        copy back, and for half a second the new trade was not there."""
        load, S = self.S.Journal.load, self.S

        def slow(root):
            old = load(root)
            store.save_account(self.root, Account(id="late", start_balance=1))
            S.drop_cache()
            S._cache["checked"] = time.monotonic()      # a third page, just now
            return old
        self.addCleanup(lambda: (os.remove(os.path.join(
            self.root, "journal", "accounts", "late.md")), S.drop_cache()))
        S.drop_cache()
        with mock.patch.object(S.Journal, "load", side_effect=slow):
            self.assertNotIn("late", S.journal().accounts)
        self.assertIn("late", S.journal().accounts)

    def test_an_old_journal_is_not_kept_under_a_newer_signature(self):
        """Two pages at once after a file changed on the disk: the first took
        the signature the second had just stored for its own and put the old
        journal under it, stale until the next change."""
        S, look = self.S, self.S._signature
        S.drop_cache()
        S.journal()
        S._cache["checked"] = 0.0
        store.save_account(self.root, Account(id="late", start_balance=1))
        self.addCleanup(lambda: (os.remove(os.path.join(
            self.root, "journal", "accounts", "late.md")), S.drop_cache()))
        inner = []

        def signature(root):
            if not inner:
                inner.append(1)
                self.assertIn("late", S.journal().accounts)
            return look(root)
        with mock.patch.object(S, "_signature", signature):
            self.assertIn("late", S.journal().accounts)


del _Base

if __name__ == "__main__":
    unittest.main()
