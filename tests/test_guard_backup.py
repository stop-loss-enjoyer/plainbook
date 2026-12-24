#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""The swaps of a backup, where a slip costs the only copy of the journal:
the locks, the way back when a step fails, and what a file is refused for."""
import collections
import hashlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
import zipfile
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from plainbook import backup, store
from plainbook.model import Account


class Backup(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = tmp.name
        store.make_layout(self.root)
        self.file = os.path.join(self.root, "f.plainbook")

    def account(self, name, ident="a"):
        store.save_account(self.root, Account(id=ident, name=name, start_balance=1.0))

    def make(self):
        with open(self.file, "wb") as out:
            backup.make(self.root, out)

    def staged(self):
        token, _ = backup.new_stage(self.root)
        backup.unpack(self.root, token, self.file)
        return token

    def two_states(self):
        """A backup of "mine" with a record in the trash, and a journal that
        has moved on to "newer" since."""
        self.account("mine")
        self.account("gone", "z")
        store.delete_account(self.root, "z")
        self.make()
        token = self.staged()
        self.account("newer")
        return token

    def test_a_folder_put_aside_that_holds_anything_is_left(self):
        """After a failed swap it can be the only journal there is: it is
        removed once empty and never otherwise (invariant 16)."""
        folder = os.path.join(self.root, "aside")
        os.makedirs(os.path.join(folder, "trash"))
        kept = [os.path.join(folder, "trash", "a.md"), os.path.join(folder, "journal")]
        for path in kept:
            with open(path, "w", encoding="utf-8"):
                pass
        backup._drop_empty(folder)
        self.assertEqual([os.path.exists(p) for p in kept], [True, True])

    def test_a_restore_that_fails_at_its_last_step_puts_the_journal_back(self):
        """Taken back in the wrong order, the journal stays in the trash."""
        token = self.two_states()
        rename = os.rename

        def held(source, target):
            if ".restore" in str(source) and "account-z" in str(source):
                raise OSError("held by another program")
            return rename(source, target)

        with mock.patch("os.rename", held), self.assertRaises(backup.BackupError):
            backup.restore(self.root, token)
        self.assertEqual(store.all_accounts(self.root)["a"].name, "newer")

    def test_a_backup_and_a_restore_run_under_the_lock(self):
        """Two presses must not move folders under each other, and a backup
        must not be read off a journal halfway through a swap."""
        held = []

        def watched(real):
            def call(*args):
                held.append(backup._LOCK.locked())
                return real(*args)
            return call

        with mock.patch.object(backup, "_make", watched(backup._make)):
            self.make()
        token = self.staged()
        with mock.patch.object(backup, "_swap", watched(backup._swap)):
            backup.restore(self.root, token)
        self.assertEqual(held, [True, True])

    def test_an_unpacked_file_is_on_the_disk(self):
        """A power cut after the swap would leave empty records."""
        self.account("mine")
        self.make()
        with mock.patch("os.fsync") as sync:
            self.staged()
        self.assertTrue(sync.called)

    def test_a_restore_waiting_to_be_taken_is_not_swept(self):
        """It may be waiting in another tab."""
        _, path = backup.new_stage(self.root)
        backup.sweep(self.root)
        self.assertTrue(os.path.isdir(path))

    def test_a_link_in_a_made_up_file_is_refused(self):
        """Its target would be taken for the text of a record."""
        name, body = "journal/trades/l", b"/etc/passwd"
        member = zipfile.ZipInfo(name)
        member.external_attr = 0o120777 << 16
        with zipfile.ZipFile(self.file, "w") as z:
            z.writestr(member, body)
            z.writestr("manifest.json", json.dumps(dict(
                app="plainbook", format=1, files={name: dict(
                    sha256=hashlib.sha256(body).hexdigest(), size=len(body))})))
        with self.assertRaises(backup.BackupError):
            self.staged()

    def test_the_folders_of_the_journal_stand_after_a_restore(self):
        """A missing one makes the first save of its kind fail."""
        self.account("mine")
        folders = [os.path.join(self.root, "journal", n) for n in ("notes", "plans")]
        for folder in folders:
            shutil.rmtree(folder)
        self.make()
        backup.restore(self.root, self.staged())
        self.assertEqual([os.path.isdir(f) for f in folders], [True, True])

    def test_a_disk_without_room_is_refused_before_it_starts(self):
        """Better than a restore that dies halfway."""
        self.make()
        usage = collections.namedtuple("usage", "total used free")(1, 1, 1)
        with mock.patch("shutil.disk_usage", return_value=usage), \
                self.assertRaises(backup.BackupError):
            self.staged()


if __name__ == "__main__":
    unittest.main()
