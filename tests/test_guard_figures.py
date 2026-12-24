#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Figures a trader would act on, at the edges where they go wrong: the first
day of a period, trades that close in another order than they opened, an
amount that lands exactly on a limit, the hour a firm's day turns."""
import os
import sys
import tempfile
import unittest
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from plainbook import reports, stats, store
from plainbook.balances import Journal
from plainbook.model import (Account, Adjustment, Card, Playbook, RecordError,
                             Rule, Setup, Trade)


def day(d, hour=0, minute=0, month=6):
    return datetime(2026, month, d, hour, minute)


MORNING = day(2, 9)


def account(**over):
    fields = dict(id="a", start_balance=10000.0)
    fields.update(over)
    return Account(**fields)


def prop(**over):
    return account(kind="prop", **over)


def trade(ident, opened, closed=None, pnl=None, **over):
    """A date with no hour is a date whose hour is unknown."""
    fields = dict(account="a", pair="EURUSD", direction="long", style="swing",
                  risk=1.0, opened=opened, closed=closed, pnl=pnl,
                  opened_time=bool(opened.hour or opened.minute),
                  closed_time=bool(closed and (closed.hour or closed.minute)),
                  result=None if pnl is None else "Win" if pnl > 0 else "Lose")
    fields.update(over)
    return Trade(id=ident, **fields)


def money(kind, amount, when, timed=False):
    return Adjustment(id=f"{kind}-{when:%m%d%H%M}", account="a", kind=kind,
                      amount=amount, day=when, day_time=timed)


def journal(trades=(), moves=(), of=None, **over):
    of = of or account()
    return Journal({of.id: of}, list(trades), list(moves), **over)


def crossed():
    """"long" opened first and closed last."""
    return journal([trade("long", day(1, 9), day(9, 9), -100.0),
                    trade("won", day(2, 9), day(3, 9), 200.0),
                    trade("lost", day(4, 9), day(5, 9), -100.0)])


class Balances(unittest.TestCase):
    def test_a_deposit_at_the_minute_of_the_entry_is_in(self):
        j = journal([trade("t", MORNING)], [money("deposit", 500, MORNING, True)])
        self.assertEqual(j.computed["t"].balance_at_entry, 10500)

    def test_the_balance_of_a_morning_leaves_out_the_evening(self):
        """R of a back-dated trade would be measured on money not there yet."""
        j = journal([], [money("deposit", 500, day(2, 18), True)])
        self.assertEqual(j.balance_at("a", MORNING), 10000)

    def test_a_fee_counts_in_the_day_of_the_firm(self):
        j = journal([], [money("fee", -30, day(2))], prop(daily_loss_limit=100.0))
        self.assertEqual(j.prop("a", day(2, 12)).today, -30)

    def test_the_hour_of_a_fee_puts_it_in_the_day_it_fell(self):
        j = journal([], [money("fee", -30, day(2, 18), True)],
                    prop(day_start="17:00", daily_loss_limit=100.0))
        self.assertEqual(j.prop("a", day(2, 20)).today, -30)

    def test_an_exit_at_midnight_belongs_to_the_new_day_only(self):
        """A loss counted in both days stops the owner twice."""
        j = journal([trade("t", MORNING, day(3), -50.0, closed_time=True)], (),
                    prop(daily_loss_limit=100.0))
        self.assertEqual(j.prop("a", day(2, 12)).today, 0)
        self.assertEqual(j.prop("a", day(3, 12)).today, -50)

    def test_money_of_the_first_day_is_the_base(self):
        """An account funded the day it was first traded has that funding."""
        j = journal([trade("t", MORNING)], [money("deposit", 5000, day(2))],
                    prop(start_balance=0.0))
        self.assertEqual(j.base("a"), 5000)

    def test_a_withdrawal_does_not_shrink_the_base(self):
        j = journal([trade("t", MORNING)], [money("withdrawal", -500, day(1))])
        self.assertEqual(j.base("a"), 10000)

    def test_exactly_the_max_loss_breaches(self):
        j = journal([trade("t", MORNING, day(2, 12), -1000.0)], (),
                    prop(max_loss=1000.0))
        self.assertTrue(j.prop("a", day(3, 12)).breached)

    def test_the_open_risk_is_taken_off_the_room_to_the_floor(self):
        j = journal([trade("t", MORNING)], (), prop(max_loss=1000.0))
        self.assertEqual(j.prop("a", day(2, 12)).floor_left_at_stops, 900)

    def test_a_deposit_is_not_made_toward_the_target(self):
        j = journal([trade("t", MORNING)], [money("deposit", 900, day(3))],
                    prop(profit_target=800.0))
        self.assertEqual(j.prop("a", day(4)).made, 0)

    def test_an_evening_and_the_date_after_it_are_one_day_of_the_firm(self):
        """Trading days counted twice pass a minimum the owner has not."""
        j = journal([trade("t", day(2, 18)), trade("u", day(3))], (),
                    prop(day_start="17:00", min_days=2))
        self.assertEqual(j.prop("a", day(3, 12)).days, 1)

    @unittest.skipUnless(store.zone("Europe/Prague") and store.zone("America/New_York"),
                         "no time zone data here: Python on Windows needs tzdata")
    def test_a_day_of_the_firm_is_23_hours_when_its_clock_jumps(self):
        firm = prop(zone="America/New_York")
        start, end, _ = journal(of=firm, clock="Europe/Prague").firm_day(
            firm, datetime(2026, 3, 8, 12))
        self.assertEqual((start, end),
                         (datetime(2026, 3, 8, 6), datetime(2026, 3, 9, 5)))


class Statistics(unittest.TestCase):
    def test_the_fall_and_the_streak_go_by_the_exit(self):
        """By the entry a losing run reads shorter and shallower."""
        j = crossed()
        self.assertEqual(round(stats.drawdown(j, j.trades).worst, 1), -2.0)
        self.assertEqual(stats.streaks(j, j.trades), (1, 2, ("Lose", 2)))
        self.assertEqual([round(x) for x in stats.cumulative_r(j, j.trades)],
                         [0, 2, 1, 0])

    def fall(self, *rs):
        class Figures:
            def r(self, ident):
                return rs[int(ident)]
        ts = [trade(str(i), day(1 + i, 9), day(1 + i, 12), r) for i, r in enumerate(rs)]
        return stats.drawdown(Figures(), ts)

    def test_a_high_touched_again_is_the_newer_high(self):
        """A hair of float error must not date the fall from the wrong week."""
        self.assertEqual(self.fall(1.0, -1.0, 1.0, -2.0).peak_at, day(3, 12))
        self.assertEqual(self.fall(0.3, -0.3, 0.1, 0.2 - 1e-12).back_at, day(4, 12))

    def test_a_target_hit_exactly_reads_as_reached(self):
        p = stats.prices(trade("t", MORNING, entry_price=1.1, stop_price=1.0,
                               target_price=1.3, exit_price=1.3))
        self.assertTrue(p.reached)

    def test_the_worst_of_a_trade_is_never_above_zero(self):
        p = stats.prices(trade("t", MORNING, entry_price=1.1, stop_price=1.0,
                               worst_price=1.15))
        self.assertEqual(p.worst, 0)

    def test_the_newest_period_is_listed_from_its_first_day(self):
        j = journal([trade("may", day(5, 9, month=5), day(6, month=5), 50.0),
                     trade("june", day(28, month=5), day(1), 50.0)])
        self.assertEqual([(k, s.trades) for k, s in stats.by_period(j, j.trades)],
                         [("2026-05", 1), ("2026-06", 1)])

    def test_the_curve_holds_the_first_day_of_its_period(self):
        j = journal([trade("t", day(28, month=5), day(1), 50.0)])
        self.assertEqual(stats.equity(j, "a", None, day(1))[-1], (day(1), 10050.0))

    def week_fuse(self, limit, opened, closed):
        j = journal([trade("t", opened, closed, -100.0, playbook="p")])
        book = Playbook(id="p", name="p", limits=[("weekly loss limit", limit)])
        (row,) = stats.frame(j, book, day(10, 12))
        return row

    def test_a_loss_closed_this_week_counts_in_this_week(self):
        self.assertEqual(round(self.week_fuse("2", day(5, 9), day(9, 9))[1], 2), -1)

    def test_a_loss_of_exactly_the_limit_lights_the_fuse(self):
        self.assertTrue(self.week_fuse("1", day(9, 9), day(9, 12))[3])

    def test_a_limit_reads_with_its_unit(self):
        """"3R" typed or written by hand is a fuse of 3, not no fuse."""
        for typed in ("3R", "3 r", "3,0 R", "-3R", "-3"):
            with self.subTest(typed):
                self.assertEqual(self.week_fuse(typed, day(9, 9), day(9, 12))[2], -3.0)
        self.assertEqual(stats._figure({"risk": "1 %"}, "risk"), 1.0)
        for key, typed in (("min rr", "1:2"), ("open at once", "2R"), ("risk", "0.5-1")):
            with self.subTest(typed):
                self.assertIsNone(stats._figure({key: typed}, key))


class Reports(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = tmp.name
        store.make_layout(self.root)

    def test_the_first_of_june_is_no_part_of_may(self):
        """Money of the 1st in both months, and they no longer add up."""
        j = journal([trade("t", day(28, month=5), day(1), 50.0)],
                    [money("deposit", 700, day(1))])
        for shelf in (None, reports.Shelf(self.root, j)):
            with self.subTest(shelf=bool(shelf)):
                r = reports.compose(self.root, j, "2026-05", shelf=shelf)
                self.assertEqual(r.balances, [("a", 10000.0, 10000.0)])

    def test_the_card_of_the_first_counts_in_its_own_month(self):
        store.save_card(self.root, Card(day=day(1), grade="A"))
        self.assertEqual(len(reports.compose(self.root, journal(), "2026-05").cards), 0)

    def test_the_tape_is_in_the_order_of_the_exits(self):
        r = reports.compose(self.root, crossed(), "2026-06")
        self.assertEqual([t.id for t in r.order], ["won", "lost", "long"])

    def test_an_archived_account_that_traded_keeps_its_line(self):
        j = journal([trade("t", MORNING, day(2, 12), 50.0)], (), account(archived=True))
        self.assertEqual([b[0] for b in reports.compose(self.root, j, "2026-06").balances],
                         ["a"])

    def test_the_shelf_counts_a_trade_where_the_report_does(self):
        """Invariant 12: the list of reports and the report must agree."""
        j = journal([trade("t", day(30, 9, month=5), day(2, 12), 50.0)])
        r = reports.compose(self.root, j, "2026-06", shelf=reports.Shelf(self.root, j))
        self.assertEqual([t.id for t in r.trades], ["t"])

    def playbook(self):
        store.save_playbook(self.root, Playbook(
            id="p", name="P", version="2",
            setups=[Setup("", rules=[Rule(1, "one"), Rule(2, "two")])]))

    def ticked(self, ident, pnl, broken, version="2"):
        return trade(ident, MORNING, day(2, 12), pnl, playbook="p",
                     playbook_version=version, deviations=[broken])

    def test_the_cost_of_a_rule_is_charged_to_the_version_it_was_ticked_at(self):
        """Rule 1 of an older version is another rule under the same number."""
        self.playbook()
        t = self.ticked("t", -100.0, 1, version="1")
        self.assertEqual(reports.discipline(self.root, journal([t]), [t]).rules, [])

    def test_the_dearest_rule_comes_first(self):
        self.playbook()
        ts = [self.ticked("lost", -300.0, 2), self.ticked("won", 100.0, 1)]
        rules = reports.discipline(self.root, journal(ts), ts).rules
        self.assertEqual([rule[1].number for rule in rules], [2, 1])

    def test_the_best_trade_is_the_best_in_r_and_not_in_money(self):
        ts = [trade("big", MORNING, day(2, 12), 300.0, risk=3.0),
              trade("small", day(2, 9, 1), day(2, 12), 200.0, risk=0.5),
              trade("lost", MORNING, day(2, 12), -10.0)]
        self.assertEqual(reports.extremes(journal(ts), ts)[0].id, "small")


if __name__ == "__main__":
    unittest.main()
