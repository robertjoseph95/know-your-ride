"""Fuel-economy repair, part 14 (2026-12-13): tests for _repair_fuel_economy_empty_rows.py.

Rule under test (Robert, "Accept the rule"): a vehicle with no fuel-economy line takes the lines today's rules give
any row - every record EPA lists under its own names (part 9) and the versions of ruling (c) (part 10), one line per
distinct city / highway / combined / engine size / transmission / drive, from the first record in EPA's file that
holds them. Out: electric and fuel-cell records, chassis cabs, incomplete records, another vehicle's records,
special-purpose versions, and two held kinds - EPA's shared cargo-van / Grand Caravan name and long-wheelbase (LWB)
names. Yearly cost as item (d): the one cost of the EPA records behind the line, none when they differ. A row that
already holds a line is not touched. Fixtures are literals.

    python -I -m unittest discover -s tests -t . -p "test_fe_empty_rows.py"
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

MAN5 = ("Manual 5-spd", "Front-Wheel Drive")
A4F = ("Automatic 4-spd", "Front-Wheel Drive")
A44 = ("Automatic 4-spd", "4-Wheel or All-Wheel Drive")
A10R = ("Automatic (S10)", "Rear-Wheel Drive")
A1 = ("Automatic (A1)", "All-Wheel Drive")


def V(i, year, make, name, city, hwy, comb, displ, trans, drive, atv="", cost=2000, fuel="Regular"):
    return {"id": i, "year": year, "make": make, "name": name, "atv": atv, "city": city, "hwy": hwy, "comb": comb,
            "displ": displ, "trans": trans, "drive": drive, "range": None, "tcharger": "", "scharger": "",
            "eng_dscr": "", "vclass": "", "startstop": "", "trans_dscr": "", "engid": "",
            "cost": cost, "fuel": fuel, "displ_text": "%.1f" % displ if displ is not None else None}


EPA = {
    (1990, "honda"): [V(101, 1990, "Honda", "Civic", 28, 34, 30, 1.5, *MAN5, cost=900),
                      V(102, 1990, "Honda", "Civic Wagon", 28, 34, 30, 1.5, *MAN5, cost=950),     # 101's figures, other cost
                      V(103, 1990, "Honda", "Civic", 25, 31, 27, 1.6, *A4F, cost=1000),
                      V(104, 1990, "Honda", "Civic", 25, 31, 27, 1.6, *A4F, cost=1000, fuel="Premium"),
                      V(105, 1990, "Honda", "Accord", 22, 28, 24, 2.0, *A4F, cost=1100),
                      V(106, 1990, "Honda", "Accord", 21, 27, 23, 2.2, *A4F, cost=1150)],
    (1986, "volkswagen"): [V(201, 1986, "Volkswagen", "Jetta", 24, 30, 26, 1.8, *MAN5, cost=1000),
                           V(202, 1986, "Volkswagen", "Jetta GLI", 22, 28, 24, 1.8, *MAN5, cost=1150)],
    (1993, "dodge"): [V(301, 1993, "Dodge", "Caravan 2WD", 18, 24, 20, 3.0, *A4F, cost=1300),
                      V(302, 1993, "Dodge", "Caravan C/V/Grand Caravan 2WD", 17, 23, 19, 3.3, *A4F, cost=1350)],
    (1994, "land rover"): [V(401, 1994, "Land Rover", "Range Rover County LWB", 12, 15, 13, 4.2, *A44, cost=2100)],
    (1984, "chevrolet"): [V(501, 1984, "Chevrolet", "Camaro", 17, 24, 19, 5.0, "Automatic 4-spd", None, cost=1400)],
    (2020, "ford"): [V(601, 2020, "Ford", "F150 Pickup 2WD", 20, 26, 22, 2.7, *A10R, cost=1900),
                     V(602, 2020, "Ford", "F150 Lightning 4WD", None, None, 70, None, *A1, atv="EV", cost=800,
                       fuel="Electricity"),
                     V(603, 2020, "Ford", "F150 Regular Cab Chassis 2WD", 15, 20, 17, 5.0, *A10R, cost=2400),
                     V(604, 2020, "Ford", "F150 Police Responder", 17, 22, 19, 3.5, *A10R, cost=2200),
                     V(605, 2020, "Ford", "Mustang", 18, 26, 21, 5.0, *A10R, cost=2100)],
    (1990, "ford"): [V(701, 1990, "Ford", "Mustang", 18, 25, 20, 5.0, *A4F, cost=1300),
                     V(702, 1990, "Ford", "Tempo", 22, 29, 25, 2.3, *A4F, cost=1100)],
}
PLATES = {"Honda": {"Civic", "Accord"}, "Volkswagen": {"Jetta"}, "Dodge": {"Caravan"}, "Land Rover": {"Range Rover"},
          "Chevrolet": {"Camaro"}, "Ford": {"F-150", "Pinto", "Escort"}}
VEHICLES = [(1, 1990, "Honda", "Civic"), (2, 1986, "Volkswagen", "Jetta"), (3, 1993, "Dodge", "Caravan"),
            (4, 1994, "Land Rover", "Range Rover"), (5, 1984, "Chevrolet", "Camaro"), (6, 2020, "Ford", "F-150"),
            (7, 1990, "Honda", "Accord"), (8, 1990, "Ford", "Pinto"), (9, 1981, "Ford", "Escort")]
# (fe id, vehicle id, city, hwy, comb, cost, engine, trans, drive): only the Accord holds a line
LINES = [(9001, 7, 22, 28, 24, 1100, "2.0", *A4F)]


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


def _rule():
    import _repair_fuel_economy_empty_rows
    return _repair_fuel_economy_empty_rows


class TestDiscoverEmptyRows(unittest.TestCase):
    def setUp(self):
        self.rf = _rule()
        self.con = fleet()
        self.ops, self.held = self.rf.discover(self.con.cursor(), EPA, PLATES)
        self.by_id = {o["id"]: o for o in self.ops}

    def tearDown(self):
        self.con.close()

    def test_only_empty_rows_with_own_records_gain_lines(self):
        self.assertEqual(sorted(self.by_id), [1, 2, 3, 6])

    def test_operation_shape(self):
        self.assertEqual(self.by_id[1], {"id": 1, "year": 1990, "make": "Honda", "model": "Civic", "add": [101, 103]})

    def test_one_line_per_distinct_figures_first_record_wins(self):
        self.assertEqual(self.by_id[1]["add"], [101, 103])             # 102 and 104 repeat 101's and 103's figures

    def test_version_added_with_the_plain_car(self):
        self.assertEqual(self.by_id[2]["add"], [201, 202])

    def test_held_kinds_stay_out(self):
        self.assertEqual(self.by_id[3]["add"], [301])
        self.assertNotIn(4, self.by_id)
        self.assertEqual(self.held, [(3, 302, "cargo van / Grand Caravan shared name"), (4, 401, "long-wheelbase body")])

    def test_electric_chassis_cab_special_purpose_and_other_names_stay_out(self):
        self.assertEqual(self.by_id[6]["add"], [601])

    def test_incomplete_record_gives_no_line(self):
        self.assertNotIn(5, self.by_id)

    def test_a_row_that_holds_a_line_is_not_touched(self):
        self.assertNotIn(7, self.by_id)                                 # EPA's record 106 is not added here

    def test_no_related_name_or_no_epa_year_gives_nothing(self):
        self.assertNotIn(8, self.by_id)
        self.assertNotIn(9, self.by_id)

    def test_totals(self):
        self.assertEqual(self.rf.totals(self.ops), (4, 6))


class TestPlanEmptyRows(unittest.TestCase):
    def setUp(self):
        self.rf = _rule()
        self.con = fleet()
        self.cur = self.con.cursor()
        self.ops, _h = self.rf.discover(self.cur, EPA, PLATES)

    def tearDown(self):
        self.con.close()

    def test_inserted_lines_and_cost_rule(self):
        plan = {p["id"]: p for p in self.rf.plan_ops(self.cur, EPA, PLATES, self.ops)}
        self.assertEqual(plan[1]["insert"], [
            [28, 34, 30, None, "1.5", *MAN5, None, None, "Regular", None, None, None, None],    # two costs: none
            [25, 31, 27, 1000, "1.6", *A4F, None, None, "Regular", None, None, None, None]])    # one cost; first record's fuel
        self.assertEqual(plan[1]["sources"], [["Civic", 101, ""], ["Civic", 103, ""]])
        self.assertEqual((plan[1]["current"], plan[1]["remove"], plan[1]["cost_updates"]), ([], [], []))

    def test_kinds(self):
        plan = {p["id"]: p for p in self.rf.plan_ops(self.cur, EPA, PLATES, self.ops)}
        self.assertEqual(plan[2]["kinds"], ["own name", "performance version"])
        self.assertEqual(plan[6]["kinds"], ["own name"])

    def test_plan_refuses_an_op_that_is_not_the_rule(self):
        bad = [dict(o, add=o["add"] + [302]) if o["id"] == 3 else o for o in self.ops]
        with self.assertRaises(self.rf.PlanError):
            self.rf.plan_ops(self.cur, EPA, PLATES, bad)

    def test_plan_refuses_an_op_list_that_leaves_a_row_out(self):
        with self.assertRaises(self.rf.PlanError):
            self.rf.plan_ops(self.cur, EPA, PLATES, [o for o in self.ops if o["id"] != 6])

    def test_plan_refuses_a_row_that_is_no_longer_empty(self):
        self.cur.execute("INSERT INTO fuel_economy (vehicle_id, city_mpg, highway_mpg, combined_mpg, engine, transmission, "
                         "drive) VALUES (1, 28, 34, 30, '1.5', ?, ?)", MAN5)
        with self.assertRaises(self.rf.PlanError):
            self.rf.plan_ops(self.cur, EPA, PLATES, self.ops)


class TestAppliedEmptyRows(unittest.TestCase):
    """Apply with part 9's writer and the real label script, as the dry run and the write do."""

    def setUp(self):
        import _label_fuel_economy as lf
        import _repair_fuel_economy_versions as v9
        self.rf = _rule()
        self.con = fleet()
        self.cur = self.con.cursor()
        ops, _h = self.rf.discover(self.cur, EPA, PLATES)
        v9.apply_ops(self.cur, self.rf.plan_ops(self.cur, EPA, PLATES, ops))
        lf.ensure_columns(self.cur)
        lf.apply(self.cur, lf.plan_labels(self.cur, EPA, PLATES))

    def tearDown(self):
        self.con.close()

    def test_plain_line_first_and_versions_labelled(self):
        import fe_labels
        rows = self.cur.execute("SELECT combined_mpg, epa_label, epa_plain FROM fuel_economy WHERE vehicle_id=2 ORDER BY "
                                + fe_labels.SHIP_ORDER).fetchall()
        self.assertEqual(rows, [(26, "Jetta", 1), (24, "Jetta GLI", 0)])

    def test_every_new_line_is_labelled_and_names_its_records(self):
        rows = self.cur.execute("SELECT combined_mpg, epa_ids, epa_label FROM fuel_economy WHERE vehicle_id=1 "
                                "ORDER BY id").fetchall()
        self.assertEqual([(c, ids) for c, ids, _l in rows], [(30, "101,102"), (27, "103,104")])
        self.assertTrue(all(lbl for _c, _i, lbl in rows))

    def test_second_run_finds_nothing(self):
        ops, held = self.rf.discover(self.cur, EPA, PLATES)
        self.assertEqual(ops, [])
        self.assertEqual(held, [(4, 401, "long-wheelbase body")])      # the Range Rover row stays empty

    def test_yearly_cost_rule_would_change_nothing(self):
        import _repair_fuel_economy_cost as c12
        self.assertEqual(c12.discover(self.cur, c12.index(EPA)), [])

    def test_the_line_already_held_is_unchanged(self):
        self.assertEqual(self.cur.execute("SELECT city_mpg, highway_mpg, combined_mpg, annual_fuel_cost, engine FROM "
                                          "fuel_economy WHERE vehicle_id=7").fetchall(), [(22, 28, 24, 1100, "2.0")])


if __name__ == "__main__":
    unittest.main()
