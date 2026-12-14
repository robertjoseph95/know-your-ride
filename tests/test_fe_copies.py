"""Fuel-economy repair, part 13 (identical copies; rule accepted 2026-12-13): tests for _repair_fuel_economy_copies.py.

Rule under test (Robert, "Accept the rule" to `_fe_duplicates_recon_2026-12-13.md`): on every row, a fuel-economy line that
is identical in every stored column to an earlier line of the same row (ship order: plain lines first, then id) is
removed; the first stays. Lines that differ in any stored column, and lines on different rows, stay. Nothing else
changes. Fixtures are literals.

    python -I -m unittest discover -s tests -t . -p "test_fe_copies.py"
"""
import os
import sqlite3
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
for p in (ROOT, os.path.join(ROOT, "files")):
    if p not in sys.path:
        sys.path.insert(0, p)

VEHICLES = [(1, 2026, "Toyota", "Tundra"), (2, 2020, "Chevrolet", "Tahoe"), (3, 2021, "Honda", "Civic"),
            (4, 2022, "Ford", "Ranger"), (5, 2021, "Honda", "Civic Hatchback")]
CVT = ("Automatic (variable gear ratios)", "Front-Wheel Drive")
S10 = ("Automatic (S10)", "Rear-Wheel Drive")
# (fe id, vehicle id, city, hwy, comb, cost, engine, trans, drive, range, fuel type, epa_ids, label, plain)
LINES = [
    (12, 1, 18, 23, 20, None, "3.4", *S10, None, None, "1,2,3", "Tundra 2WD", 1),     # copies, out of id order
    (10, 1, 18, 23, 20, None, "3.4", *S10, None, None, "1,2,3", "Tundra 2WD", 1),     # the first copy: stays
    (11, 1, 18, 23, 20, None, "3.4", *S10, None, None, "1,2,3", "Tundra 2WD", 1),
    (13, 1, 20, 24, 22, 2400, "3.4", *S10, None, None, "4,5", "Tundra Hybrid 2WD", 0),
    (14, 1, 20, 24, 22, 2400, "3.4", *S10, None, None, "4,5", "Tundra Hybrid 2WD", 0),   # a second group on the row
    (20, 2, 16, 22, 18, 3000, "5.3", "Automatic 10-spd", "Rear-Wheel Drive", None, None, "7,8", "Tahoe C1500 2WD", 1),
    (21, 2, 16, 22, 18, 3050, "5.3", "Automatic 10-spd", "Rear-Wheel Drive", None, None, "7,8", "Tahoe C1500 2WD", 1),  # cost differs
    (22, 2, 15, 20, 17, 3200, "6.2", "Automatic 10-spd", "Rear-Wheel Drive", None, None, "9", "Tahoe", 1),
    (23, 2, 15, 20, 17, 3200, "6.2", "Automatic 10-spd", "Rear-Wheel Drive", None, "Premium", "9", "Tahoe", 1),  # fuel type differs
    (30, 3, 31, 40, 35, 1500, "2.0", *CVT, None, None, "20", "Civic 4Dr", 1),         # no copies: row left out
    (40, 4, 21, 26, 23, 2400, "2.3", "Automatic (S10)", "4-Wheel Drive", None, None, "30", "Ranger 2WD", 1),
    (41, 4, 21, 26, 23, 2400, "2.3", "Automatic (S10)", "4-Wheel Drive", None, None, "30", "Ranger 2WD", 0),   # plain flag differs
    (50, 5, 31, 40, 35, 1500, "2.0", *CVT, None, None, "20", "Civic 4Dr", 1),         # equals line 30 on another row: stays
    (99, 9, 31, 40, 35, 1500, "2.0", *CVT, None, None, "20", "Civic 4Dr", 1),         # no vehicle row: not shipped, left alone
    (98, 9, 31, 40, 35, 1500, "2.0", *CVT, None, None, "20", "Civic 4Dr", 1),
]


def fleet():
    con = sqlite3.connect(":memory:")
    con.execute("CREATE TABLE vehicles (id INTEGER PRIMARY KEY, year INTEGER, make TEXT, model TEXT)")
    con.execute("CREATE TABLE fuel_economy (id INTEGER PRIMARY KEY AUTOINCREMENT, vehicle_id INTEGER, city_mpg INTEGER, "
                "highway_mpg INTEGER, combined_mpg INTEGER, annual_fuel_cost INTEGER, engine TEXT, transmission TEXT, "
                "drive TEXT, range_miles INTEGER, mpge INTEGER, fuel_type TEXT, range_ev INTEGER, city_ev INTEGER, "
                "hwy_ev INTEGER, comb_ev INTEGER, epa_ids TEXT, epa_label TEXT, epa_plain INTEGER)")
    con.executemany("INSERT INTO vehicles VALUES (?,?,?,?)", VEHICLES)
    con.executemany("INSERT INTO fuel_economy (id, vehicle_id, city_mpg, highway_mpg, combined_mpg, annual_fuel_cost, engine, "
                    "transmission, drive, range_miles, fuel_type, epa_ids, epa_label, epa_plain) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)", LINES)
    con.commit()
    return con


class TestDiscoverCopies(unittest.TestCase):
    def setUp(self):
        import _repair_fuel_economy_copies
        self.fc = _repair_fuel_economy_copies
        con = fleet()
        self.addCleanup(con.close)
        self.cur = con.cursor()

    def test_operations(self):
        self.assertEqual(self.fc.discover(self.cur), [
            {"id": 1, "year": 2026, "make": "Toyota", "model": "Tundra", "remove": [11, 12, 14]}])

    def test_the_first_copy_in_ship_order_stays(self):
        self.assertNotIn(10, self.fc.discover(self.cur)[0]["remove"])

    def test_lines_differing_in_any_stored_column_stay(self):
        self.assertNotIn(2, [o["id"] for o in self.fc.discover(self.cur)])          # cost, fuel type differ
        self.assertNotIn(4, [o["id"] for o in self.fc.discover(self.cur)])          # plain flag differs

    def test_identical_lines_on_different_rows_stay(self):
        ids = [o["id"] for o in self.fc.discover(self.cur)]
        self.assertNotIn(3, ids)
        self.assertNotIn(5, ids)

    def test_lines_without_a_vehicle_row_are_left_alone(self):
        self.assertNotIn(9, [o["id"] for o in self.fc.discover(self.cur)])

    def test_totals(self):
        self.assertEqual(self.fc.totals(self.fc.discover(self.cur)), (1, 3))


class TestPlanCopies(unittest.TestCase):
    def setUp(self):
        import _repair_fuel_economy_copies
        self.fc = _repair_fuel_economy_copies
        con = fleet()
        self.addCleanup(con.close)
        self.cur = con.cursor()

    def test_plan_rows_carry_only_removals(self):
        plan = self.fc.plan_ops(self.cur, self.fc.discover(self.cur))
        self.assertEqual([(p["id"], p["insert"], p["cost_updates"], [r[0] for r in p["remove"]]) for p in plan],
                         [(1, [], [], [11, 12, 14])])

    def test_plan_refuses_operations_that_are_not_the_rule(self):
        ops = [dict(o, remove=o["remove"] + [10]) for o in self.fc.discover(self.cur)]
        with self.assertRaises(self.fc.PlanError):
            self.fc.plan_ops(self.cur, ops)

    def test_after_the_write_kept_lines_are_unchanged_and_a_second_run_finds_nothing(self):
        import _label_fuel_economy as lf
        import _repair_fuel_economy_versions as v9
        lf.ensure_columns(self.cur)                                     # the real reset triggers
        before = {r[0]: r for r in self.cur.execute("SELECT * FROM fuel_economy")}
        v9.apply_ops(self.cur, self.fc.plan_ops(self.cur, self.fc.discover(self.cur)))
        after = {r[0]: r for r in self.cur.execute("SELECT * FROM fuel_economy")}
        self.assertEqual(sorted(set(before) - set(after)), [11, 12, 14])
        self.assertEqual({k: before[k] for k in after}, after)
        self.assertEqual(self.fc.discover(self.cur), [])



class TestVerifierNoRepeats(unittest.TestCase):
    """S1.17: no vehicle ships two mpg entries equal in every shipped key (the page would show identical cards)."""

    def setUp(self):
        import types
        import _verify_shipped
        self.vs = _verify_shipped
        self.ns = types.SimpleNamespace

    def check(self, *vehicles):
        return self.vs.s1_17_mpg_no_repeats(self.ns(D={"v": [{"id": i, "mpg": m} for i, m in vehicles]}))

    A = {"city": 18, "hwy": 23, "comb": 20, "cost": 2850, "eng": "3.4", "lbl": "Tundra 2WD"}

    def test_distinct_entries_pass(self):
        self.assertEqual(self.check((1, [self.A, dict(self.A, lbl="Tundra 2WD TRD Perf")])), [])

    def test_identical_entries_fail_naming_the_vehicle(self):
        out = self.check((1, [self.A]), (7, [self.A, dict(self.A, city=17), dict(self.A)]))
        self.assertEqual(len(out), 1)
        self.assertIn("vehicle 7", out[0])

    def test_entries_differing_in_one_key_pass(self):
        self.assertEqual(self.check((1, [self.A, dict(self.A, cost=3000)])), [])
        self.assertEqual(self.check((1, [self.A, {k: v for k, v in self.A.items() if k != "cost"}])), [])

    def test_key_order_does_not_hide_a_repeat(self):
        flipped = dict(reversed(list(self.A.items())))
        self.assertEqual(len(self.check((1, [self.A, flipped]))), 1)

    def test_the_same_entry_on_two_vehicles_passes(self):
        self.assertEqual(self.check((1, [self.A]), (2, [self.A])), [])

    def test_vehicles_without_fuel_economy_pass(self):
        self.assertEqual(self.vs.s1_17_mpg_no_repeats(self.ns(D={"v": [{"id": 1}, {"id": 2, "mpg": None}, {"id": 3, "mpg": []}]})), [])

    def test_registered_as_a_ci_failing_check(self):
        self.assertIn(("S1.17-mpg-no-repeats", "FAIL", "CI", self.vs.s1_17_mpg_no_repeats), self.vs.CHECKS)


if __name__ == "__main__":
    unittest.main()
