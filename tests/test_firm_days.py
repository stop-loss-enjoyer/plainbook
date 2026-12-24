#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""The days of a prop firm where a clock change moves their start across the
midday of the journal: midnight in New York is noon in Bangkok in winter and
eleven in summer. Two days used to be counted as one there, short of the days
a firm asks for, and a loss with no hour stood in the daily limit twice."""
import os
import sys
import unittest
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from plainbook import store
from plainbook.balances import Journal
from plainbook.model import Account, Trade


def trade(n, opened, closed, pnl=-50.0, timed=True):
    return Trade(id=f"t{n}", account="a", pair="EURUSD", direction="long",
                 style="swing", opened=opened, opened_time=timed, closed=closed,
                 closed_time=timed, result="Lose", pnl=pnl)


@unittest.skipIf(store.zone("America/New_York") is None, "no time zones here")
class FirmDays(unittest.TestCase):
    def journal(self, *trades):
        a = Account(id="a", name="A", start_balance=10000, zone="America/New_York",
                    daily_loss_limit=500)
        return Journal({"a": a}, list(trades), [], clock="Asia/Bangkok")

    def test_two_days_around_the_clock_change_are_two(self):
        j = self.journal(*(trade(n, datetime(2026, 3, day, 20), datetime(2026, 3, day, 21))
                           for n, day in enumerate((8, 9))))
        self.assertEqual(j.prop("a", datetime(2026, 3, 12, 9)).days, 2)

    def test_a_loss_with_no_hour_is_in_one_day_only(self):
        for month in (3, 11):
            for day in range(1, 16):
                date = datetime(2026, month, day)
                j = self.journal(trade(1, date, date, timed=False))
                start = j.firm_day(j.accounts["a"], date.replace(hour=12))[0]
                looks = [datetime(2026, month, d, h) for d in range(max(1, day - 2), day + 3)
                         for h in range(0, 24)]
                held = {j.firm_day(j.accounts["a"], now)[0] for now in looks
                        if j.prop("a", now).today}
                self.assertEqual(held, {start}, date)


if __name__ == "__main__":
    unittest.main()
