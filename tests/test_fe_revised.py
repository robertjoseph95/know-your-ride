"""Fuel-economy repair, part 11 (item e, rule accepted 2026-12-01): tests for _repair_fuel_economy_revised.py.

Rule under test (Robert, "Accept rule (e)"): a stored line that no current EPA record backs is removed. On the same
row, EPA's current records with that engine size, transmission and drive go in by the rules already in force (part 9:
own names; part 10 / ruling (c): kept versions, same exclusions) unless the row already stores them. A row the rule
touches takes EPA's current yearly cost on every remaining line with one EPA cost. Rows without such a line, and
years EPA does not list, are left alone. Fixtures are literals.

    python -I -m unittest discover -s tests -t . -p "test_fe_revised.py"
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

S10 = ("Automatic (S10)", "Part-time 4-Wheel Drive")
AV6 = ("Automatic (AV-S6)", "All-Wheel Drive")
AV6F = ("Automatic (AV-S6)", "Front-Wheel Drive")
CVT = ("Automatic (variable gear ratios)", "Front-Wheel Drive")
CVTA = ("Automatic (variable gear ratios)", "All-Wheel Drive")
A8A = ("Automatic 8-spd", "All-Wheel Drive")


def V(i, year, make, name, city, hwy, comb, displ, trans, drive, atv="", cost=2000, fuel="Regular"):
    return {"id": i, "year": year, "make": make, "name": name, "atv": atv, "city": city, "hwy": hwy, "comb": comb,
            "displ": displ, "trans": trans, "drive": drive, "range": None, "tcharger": "", "scharger": "",
            "eng_dscr": "", "vclass": "", "startstop": "", "trans_dscr": "", "engid": "",
            "cost": cost, "fuel": fuel, "displ_text": "%.1f" % displ if displ is not None else None}


EPA = {
    (2026, "ford"): [V(1, 2026, "Ford", "Ranger 4WD", 18, 23, 20, 2.7, *S10, cost=2850),          # revised own record
                     V(2, 2026, "Ford", "Ranger 2WD", 21, 26, 23, 2.3, *S10, cost=2400),          # stored, older cost
                     V(3, 2026, "Ford", "Ranger 4WD", 20, 24, 22, 2.3, *S10, cost=2500)],         # never stored: part 9's
    (2026, "toyota"): [V(11, 2026, "Toyota", "RAV4 FWD", 47, 40, 43, 2.5, *AV6F, atv="Hybrid", cost=1450),
                       V(12, 2026, "Toyota", "RAV4 Hybrid AWD Woodland Edition", 41, 35, 38, 2.5, *AV6, atv="Hybrid",
                         cost=1500)],
    (2026, "jeep"): [V(21, 2026, "Jeep", "Cherokee AWD", 39, 35, 37, 1.6, *CVTA, atv="Hybrid", cost=1200),
                     V(22, 2026, "Jeep", "Grand Cherokee 4WD", 19, 26, 22, 3.6, *A8A, cost=2600)],
    (2026, "honda"): [V(31, 2026, "Honda", "Accord", 29, 37, 32, 1.5, *CVT, cost=1800),
                      V(32, 2026, "Honda", "Accord Hybrid", 51, 44, 48, 2.0, *CVT, atv="Hybrid", cost=1200)],
    (2026, "nissan"): [V(41, 2026, "Nissan", "Sentra", 30, 38, 33, 2.0, *CVT, cost=1800),
                       V(42, 2026, "Nissan", "Sentra SL/SR", 29, 36, 32, 2.0, *CVT, cost=1800)],
    (2026, "chevrolet"): [V(51, 2026, "Chevrolet", "Colorado 2WD", 19, 25, 21, 2.7, *S10, cost=2700),
                          V(52, 2026, "Chevrolet", "Colorado 4WD", 18, 23, 20, 2.7, *S10, cost=2850)],
}
PLATES = {"Ford": {"Ranger"}, "Toyota": {"RAV4"}, "Jeep": {"Cherokee", "Grand Cherokee"}, "Honda": {"Accord"},
          "Nissan": {"Sentra"}, "Chevrolet": {"Colorado"}}
VEHICLES = [(1, 2026, "Ford", "Ranger"), (2, 2026, "Toyota", "RAV4"), (3, 2026, "Jeep", "Cherokee"),
            (4, 2026, "Honda", "Accord"), (5, 2026, "Nissan", "Sentra"), (6, 2026, "Chevrolet", "Colorado"),
            (7, 1983, "Ford", "Ranger")]
# (fe id, vehicle id, city, hwy, comb, cost, engine, trans, drive)
LINES = [(101, 1, 21, 26, 23, 2000, "2.3", *S10),          # Ranger 2WD at an older cost
         (102, 1, 18, 24, 20, 2200, "2.7", *S10),          # stale: EPA now lists 18/23/20
         (201, 2, 47, 40, 43, 1450, "2.5", *AV6F),
         (202, 2, 42, 35, 38, 1150, "2.5", *AV6),          # stale: the Woodland Edition before EPA revised it
         (301, 3, 39, 35, 37, 1100, "1.6", *CVTA),         # Cherokee hybrid at an older cost
         (302, 3, 19, 25, 21, 2100, "3.6", *A8A),          # stale: another vehicle's figures, nothing of its own
         (401, 4, 29, 37, 32, 1400, "1.5", *CVT),
         (402, 4, 48, 42, 45, 950, "2.0", *CVT),           # stale: Accord Hybrid before revision
         (501, 5, 30, 38, 33, 1800, "2.0", *CVT),          # Sentra, current
         (502, 5, 30, 37, 33, 1350, "2.0", *CVT),          # stale
         (503, 5, 31, 39, 34, 1300, "2.0", *CVT),          # stale, same engine / transmission / drive
         (601, 6, 19, 25, 21, 2700, "2.7", *S10),          # no stale line (Colorado 4WD unstored: part 9's business)
         (701, 7, 24, 29, 26, 1500, "2.0", "Manual 5-spd", "Rear-Wheel Drive")]   # a year EPA does not list


def fleet():
    con = sqlite3.connect(":memory:")
    con.execute("CREATE TABLE vehicles (id INTEGER PRIMARY KEY, year INTEGER, make TEXT, model TEXT)")
    con.execute("CREATE TABLE fuel_economy (id INTEGER PRIMARY KEY AUTOINCREMENT, vehicle_id INTEGER, city_mpg INTEGER, "
                "highway_mpg INTEGER, combined_mpg INTEGER, annual_fuel_cost INTEGER, engine TEXT, transmission TEXT, "
                "drive TEXT, range_miles INTEGER, mpge INTEGER, fuel_type TEXT, range_ev INTEGER, city_ev INTEGER, "
                "hwy_ev INTEGER, comb_ev INTEGER)")
    con.executemany("INSERT INTO vehicles VALUES (?,?,?,?)", VEHICLES)
    con.executemany("INSERT INTO fuel_economy (id, vehicle_id, city_mpg, highway_mpg, combined_mpg, annual_fuel_cost, engine, "
                    "transmission, drive) VALUES (?,?,?,?,?,?,?,?,?)", LINES)
    con.commit()
    return con


class TestDiscoverRevised(unittest.TestCase):
    def setUp(self):
        import _repair_fuel_economy_revised
        self.rf = _repair_fuel_economy_revised
        con = fleet()
        self.addCleanup(con.close)
        self.ops = self.rf.discover(con.cursor(), EPA, PLATES)
        self.by_id = {o["id"]: o for o in self.ops}

    def test_rows_with_a_stale_line(self):
        self.assertEqual(sorted(self.by_id), [1, 2, 3, 4, 5])

    def test_stale_line_replaced_by_the_current_own_record_only(self):
        self.assertEqual((self.by_id[1]["remove"], self.by_id[1]["add"]), ([102], [1]))     # not record 3: part 9's

    def test_stale_line_replaced_by_the_current_version(self):
        self.assertEqual((self.by_id[2]["remove"], self.by_id[2]["add"]), ([202], [12]))
        self.assertEqual((self.by_id[4]["remove"], self.by_id[4]["add"]), ([402], [32]))

    def test_another_vehicles_figures_removed_with_nothing_added(self):
        self.assertEqual((self.by_id[3]["remove"], self.by_id[3]["add"]), ([302], []))

    def test_record_already_stored_is_not_added_again(self):
        self.assertEqual((self.by_id[5]["remove"], self.by_id[5]["add"]), ([502, 503], [42]))

    def test_rows_without_a_stale_line_and_unlisted_years_left_alone(self):
        self.assertNotIn(6, self.by_id)
        self.assertNotIn(7, self.by_id)

    def test_touched_rows_take_the_current_cost(self):
        self.assertEqual([self.by_id[v]["cost"] for v in (1, 2, 3, 4, 5)], [1, 0, 1, 1, 0])


class TestPlanRevised(unittest.TestCase):
    def setUp(self):
        import _repair_fuel_economy_revised
        self.rf = _repair_fuel_economy_revised

    def test_plan_rows(self):
        con = fleet()
        self.addCleanup(con.close)
        cur = con.cursor()
        plan = {p["id"]: p for p in self.rf.plan_ops(cur, EPA, PLATES, self.rf.discover(cur, EPA, PLATES))}
        self.assertEqual([r[0] for r in plan[5]["remove"]], [502, 503])
        self.assertEqual(plan[1]["insert"][0][:7], [18, 23, 20, 2850, "2.7", *S10])
        self.assertEqual(plan[1]["cost_updates"], [[101, 2000, 2400]])
        self.assertEqual(plan[3]["cost_updates"], [[301, 1100, 1200]])
        self.assertEqual(plan[2]["kinds"], ["hybrid version"])
        self.assertEqual(plan[1]["kinds"], ["own name"])

    def test_plan_refuses_an_op_that_is_not_the_rule(self):
        con = fleet()
        self.addCleanup(con.close)
        cur = con.cursor()
        ops = self.rf.discover(cur, EPA, PLATES)
        bad = [dict(o, add=o["add"] + [3]) if o["id"] == 1 else o for o in ops]
        with self.assertRaises(self.rf.PlanError):
            self.rf.plan_ops(cur, EPA, PLATES, bad)

    def test_after_the_write_every_line_is_backed_and_a_second_run_finds_nothing(self):
        import _label_fuel_economy as lf
        import _repair_fuel_economy_versions as v9
        con = fleet()
        self.addCleanup(con.close)
        cur = con.cursor()
        v9.apply_ops(cur, self.rf.plan_ops(cur, EPA, PLATES, self.rf.discover(cur, EPA, PLATES)))
        lf.ensure_columns(cur)
        lf.apply(cur, lf.plan_labels(cur, EPA, PLATES))
        self.assertEqual(cur.execute("SELECT COUNT(*) FROM fuel_economy WHERE epa_ids = '' AND vehicle_id <> 7").fetchone()[0], 0)
        rows = {r[0]: r[1:] for r in cur.execute("SELECT combined_mpg, epa_label, epa_plain FROM fuel_economy WHERE vehicle_id=2")}
        self.assertEqual(rows[38][1], 0)                                  # the version ships after the plain car
        self.assertEqual(self.rf.discover(cur, EPA, PLATES), [])


if __name__ == "__main__":
    unittest.main()
