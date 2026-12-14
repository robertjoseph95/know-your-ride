"""Fuel-economy repair, part 12 (item d, yearly cost; rule accepted 2026-12-13): tests for _repair_fuel_economy_cost.py.

Rule under test (Robert, 2026-12-13, accepting the recommendation in `_fe_cost_recon_2026-12-01.md`): every stored line
takes its yearly cost from the EPA records stored behind it (fuel_economy.epa_ids) in the pinned EPA file.
  - The records carry one cost  -> the line holds that cost.
  - The records carry two or more different costs -> the line holds no cost (which version the buyer has is not
    knowable from the line), also when the stored cost is one of them.
  - Anything the rule cannot read (an unassessed line, a line with no EPA record, a record missing from the file or of
    another year or make, records with no cost) stops the plan: it needs a ruling, not a guess.
A cost change must not clear the line's label (the reset triggers watch the matched columns only). Fixtures are literals.

    python -I -m unittest discover -s tests -t . -p "test_fe_cost.py"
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


def E(i, year, make, cost):
    return {"id": i, "year": year, "make": make, "name": "x", "cost": cost}


EPA = {
    (2020, "honda"): [E(1, 2020, "Honda", 1350),
                      E(2, 2020, "Honda", 1750),           # same figures as 3, regular fuel
                      E(3, 2020, "Honda", 2200),           # same figures as 2, premium fuel
                      E(4, 2020, "Honda", None)],          # a record EPA gives no cost
    (2021, "toyota"): [E(11, 2021, "Toyota", 1500),
                       E(12, 2021, "Toyota", 1500),        # a twin with the same cost
                       E(13, 2021, "Toyota", 1000)],       # electric line, cost already current
    (2019, "honda"): [E(21, 2019, "Honda", 1300)],         # another model year
    (2020, "acura"): [E(31, 2020, "Acura", 1900)],         # another make
}
VEHICLES = [(1, 2020, "Honda", "Civic"), (2, 2021, "Toyota", "Corolla"), (3, 2021, "Toyota", "Camry")]
# (fe id, vehicle id, cost, epa_ids)
LINES = [(101, 1, 1000, "1"),            # one EPA cost, stored on an older price -> 1350
         (102, 1, 1350, "2,3"),          # two EPA costs, stored neither -> no cost
         (103, 1, 1750, "2,3"),          # two EPA costs, stored one of them -> no cost
         (104, 1, None, "2,3"),          # two EPA costs, already no cost -> unchanged
         (201, 2, 1500, "11,12"),        # twins with one cost, already current -> unchanged
         (202, 2, 1100, "13"),           # one EPA cost -> 1000
         (301, 3, 1500, "11")]           # current: the row is left out


def fleet():
    con = sqlite3.connect(":memory:")
    con.execute("CREATE TABLE vehicles (id INTEGER PRIMARY KEY, year INTEGER, make TEXT, model TEXT)")
    con.execute("CREATE TABLE fuel_economy (id INTEGER PRIMARY KEY AUTOINCREMENT, vehicle_id INTEGER, city_mpg INTEGER, "
                "highway_mpg INTEGER, combined_mpg INTEGER, annual_fuel_cost INTEGER, engine TEXT, transmission TEXT, "
                "drive TEXT, range_miles INTEGER, mpge INTEGER, fuel_type TEXT, range_ev INTEGER, city_ev INTEGER, "
                "hwy_ev INTEGER, comb_ev INTEGER, epa_ids TEXT, epa_label TEXT, epa_plain INTEGER)")
    con.executemany("INSERT INTO vehicles VALUES (?,?,?,?)", VEHICLES)
    con.executemany("INSERT INTO fuel_economy (id, vehicle_id, city_mpg, highway_mpg, combined_mpg, annual_fuel_cost, "
                    "engine, transmission, drive, epa_ids, epa_label, epa_plain) VALUES (?,?,30,38,33,?,'2.0',"
                    "'Automatic (variable gear ratios)','Front-Wheel Drive',?,'Label','1')", LINES)
    con.commit()
    return con


class TestCostFor(unittest.TestCase):
    def setUp(self):
        import _repair_fuel_economy_cost
        self.fc = _repair_fuel_economy_cost

    def test_one_cost_is_the_lines_cost(self):
        self.assertEqual(self.fc.cost_for([1350]), 1350)

    def test_two_costs_give_no_cost(self):
        self.assertIsNone(self.fc.cost_for([1750, 2200]))


class TestDiscoverCost(unittest.TestCase):
    def setUp(self):
        import _repair_fuel_economy_cost
        self.fc = _repair_fuel_economy_cost
        self.by_id = self.fc.index(EPA)
        con = fleet()
        self.addCleanup(con.close)
        self.cur = con.cursor()

    def test_operations(self):
        self.assertEqual(self.fc.discover(self.cur, self.by_id), [
            {"id": 1, "year": 2020, "make": "Honda", "model": "Civic",
             "updates": [[101, 1000, 1350], [102, 1350, None], [103, 1750, None]]},
            {"id": 2, "year": 2021, "make": "Toyota", "model": "Corolla", "updates": [[202, 1100, 1000]]}])

    def test_totals(self):
        self.assertEqual(self.fc.totals(self.fc.discover(self.cur, self.by_id)), (2, 4, 2))

    def _stops(self, sql, args):
        self.cur.execute(sql, args)
        with self.assertRaises(self.fc.PlanError):
            self.fc.discover(self.cur, self.by_id)

    def test_unassessed_line_stops(self):
        self._stops("UPDATE fuel_economy SET epa_ids = NULL WHERE id = ?", (301,))

    def test_line_without_an_epa_record_stops(self):
        self._stops("UPDATE fuel_economy SET epa_ids = '' WHERE id = ?", (301,))

    def test_record_missing_from_the_file_stops(self):
        self._stops("UPDATE fuel_economy SET epa_ids = ? WHERE id = ?", ("11,99", 301))

    def test_record_of_another_year_stops(self):
        self._stops("UPDATE fuel_economy SET epa_ids = ? WHERE id = ?", ("21", 101))

    def test_record_of_another_make_stops(self):
        self._stops("UPDATE fuel_economy SET epa_ids = ? WHERE id = ?", ("31", 101))

    def test_records_without_a_cost_stop(self):
        self._stops("UPDATE fuel_economy SET epa_ids = ? WHERE id = ?", ("4", 101))


class TestPlanCost(unittest.TestCase):
    def setUp(self):
        import _repair_fuel_economy_cost
        self.fc = _repair_fuel_economy_cost
        self.by_id = self.fc.index(EPA)
        con = fleet()
        self.addCleanup(con.close)
        self.cur = con.cursor()

    def test_plan_rows_carry_only_cost_updates(self):
        plan = self.fc.plan_ops(self.cur, self.by_id, self.fc.discover(self.cur, self.by_id))
        self.assertEqual([(p["id"], p["insert"], p["remove"]) for p in plan], [(1, [], []), (2, [], [])])
        self.assertEqual(plan[1]["cost_updates"], [[202, 1100, 1000]])

    def test_plan_refuses_operations_that_are_not_the_rule(self):
        ops = self.fc.discover(self.cur, self.by_id)
        bad = [dict(o, updates=o["updates"][:1]) if o["id"] == 1 else o for o in ops]
        with self.assertRaises(self.fc.PlanError):
            self.fc.plan_ops(self.cur, self.by_id, bad)

    def test_after_the_write_costs_are_current_labels_stay_and_a_second_run_finds_nothing(self):
        import _label_fuel_economy as lf
        import _repair_fuel_economy_versions as v9
        lf.ensure_columns(self.cur)                                     # the real reset triggers
        before = self.cur.execute("SELECT id, epa_ids, epa_label, epa_plain FROM fuel_economy ORDER BY id").fetchall()
        v9.apply_ops(self.cur, self.fc.plan_ops(self.cur, self.by_id, self.fc.discover(self.cur, self.by_id)))
        self.assertEqual(self.cur.execute("SELECT id, epa_ids, epa_label, epa_plain FROM fuel_economy ORDER BY id").fetchall(),
                         before)
        costs = dict(self.cur.execute("SELECT id, annual_fuel_cost FROM fuel_economy"))
        self.assertEqual(costs, {101: 1350, 102: None, 103: None, 104: None, 201: 1500, 202: 1000, 301: 1500})
        self.assertEqual(self.fc.discover(self.cur, self.by_id), [])


if __name__ == "__main__":
    unittest.main()
