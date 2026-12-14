"""Fuel-economy repair, part 14: vehicles with no fuel-economy line.

Rule (Robert, 2026-12-13, "Accept the rule" to the recon `_fe_empty_rows_recon_2026-12-13.md`):
  ADD   a vehicle with no fuel-economy line takes the lines today's rules give any row: every record EPA lists under
        its own names (part 9, `_candidate`) and the versions of ruling (c) (part 10, `excluded`), one line per distinct
        city / highway / combined / engine size / transmission / drive, from the first record in EPA's file that
        holds them.
  OUT   electric and fuel-cell records, chassis cabs, incomplete records (no drive type, for instance), another
        vehicle's records, special-purpose versions and the kinds already ruled out, plus two held kinds that today's
        code would take: EPA's shared `Caravan C/V/Grand Caravan` name (cargo van and the longer Grand Caravan) and
        long-wheelbase (`LWB`) names.
  COST  as item (d) (part 12): the one yearly cost of the EPA records behind the line; none when they differ.
  LABELS in the same transaction, _label_fuel_economy.py labels the new lines and sets the plain flags (plain lines
        ship first, so a new search card shows the plain car).
A row that already holds a line is not touched; no existing line changes.

Source: EPA fueleconomy.gov complete file vehicles.csv.zip (U.S. government), SHA-256 pinned in _label_fuel_economy.py.
The file is untrusted data: its path is an argument, it is read into memory, and it is only parsed as CSV.

    python -I _repair_fuel_economy_empty_rows.py <path to vehicles.csv.zip> [--print-ops]   DRY RUN (writes nothing)
    python -I _repair_fuel_economy_empty_rows.py --write --sha <sha256 printed by the dry run>
"""
import collections
import datetime
import hashlib
import io
import json
import os
import re
import shutil
import sqlite3
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
for _p in (ROOT, os.path.join(ROOT, "files")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import _repair_fuel_economy_versions as V9          # noqa: E402  (part 9: own-name rule, EPA loading, apply, rehearsal)
import _repair_fuel_economy_versions_fill as F10    # noqa: E402  (part 10: version classes and exclusions)
import _repair_fuel_economy_cost as C12             # noqa: E402  (part 12: the yearly-cost rule)

LF, epa_name_rules, fe_labels = V9.LF, V9.epa_name_rules, V9.fe_labels
DB = V9.DB
PLAN_FILE = os.path.join(ROOT, "_repair_fuel_economy_empty_rows_plan_cache.json")      # gitignored (*_cache.json)
BARE_FROZEN = V9.BARE_FROZEN
PlanError = V9.PlanError
say = V9.say

HOLD = [   # (EPA name as a full regular-expression match, group): kinds already ruled out that today's code would take
    (r"Caravan C/V/Grand Caravan.*", "cargo van / Grand Caravan shared name"),
    (r".*\bLWB\b.*", "long-wheelbase body"),
]

# Pinned from the dry run's --print-ops after reading its report; the dry run requires equality.
OPS_SHA256 = '7a945188659616e1348fea0f97c908cb22938895150ca86518f0063b9ef4f137'
EXPECT = (1398, 5730)    # (rows, lines added); the recon's 5,715 missed 15 own-name lines that share a held record's figures


# ---------------------------------------------------------------- the rule
def hold_group(r):
    for rx, grp in HOLD:
        if re.fullmatch(rx, r["name"]):
            return grp
    return None


def _taken(make, model, r, c):
    """A record today's rules put on a row (part 9's own names, part 10's versions)."""
    if c == "own":
        return V9._candidate(make, model, r, c)
    return c in F10.VERSION_CLASSES and not F10.excluded(r, c)


def row_records(year, make, model, recs, plates):
    """(records to add, in EPA's file order, one per distinct figures; held records) for one empty row."""
    cls = epa_name_rules.name_classes(year, make, model, recs, plates)[0] if recs else {}
    adds, held, seen = [], [], set()
    for r in recs:
        if not _taken(make, model, r, cls.get(r["name"], "unrelated")):
            continue
        grp = hold_group(r)
        if grp:
            held.append((r, grp))
            continue
        k = V9.key_rec(r)
        if k in seen:
            continue
        seen.add(k)
        adds.append(r)
    return adds, held, cls


def discover(cur, by_ym, plates):
    """The operations the rule gives for the whole fleet, and the held records [(vehicle id, EPA id, group)]."""
    has = {r[0] for r in cur.execute("SELECT DISTINCT vehicle_id FROM fuel_economy")}
    ops, held = [], []
    for vid, year, make, model in cur.execute("SELECT id, year, make, model FROM vehicles ORDER BY id").fetchall():
        if vid in has:
            continue
        adds, hd, _cls = row_records(year, make, model, by_ym.get((year, make.lower()), []), plates)
        held += [(vid, r["id"], grp) for r, grp in hd]
        if adds:
            ops.append({"id": vid, "year": year, "make": make, "model": model, "add": sorted(r["id"] for r in adds)})
    return ops, held


def totals(ops):
    return (len(ops), sum(len(o["add"]) for o in ops))


def ops_sha(ops):
    return hashlib.sha256(json.dumps(ops, sort_keys=True, separators=(",", ":")).encode("ascii")).hexdigest()


def line_cost(r, recs, cls):
    """Item (d): the one yearly cost of the EPA records behind the line (as the label script will list them)."""
    kept = fe_labels.kept_records([x for x in recs if V9.key_rec(x) == V9.key_rec(r)], cls)
    costs = sorted({x["cost"] for x in kept if x["cost"] is not None})
    if not costs:
        raise PlanError("EPA gives no yearly cost for records %s" % [x["id"] for x in kept])
    return C12.cost_for(costs)


def kind(r, c):
    return "own name" if c == "own" else F10.kind_of(r, c)


def plan_ops(cur, by_ym, plates, ops):
    """Each operation in part 9's plan shape (inserts only); refuses operations that are not exactly the rule today."""
    want, _held = discover(cur, by_ym, plates)
    if ops != want:
        a, b = {o["id"]: o for o in ops}, {o["id"]: o for o in want}
        diff = sorted(i for i in set(a) | set(b) if a.get(i) != b.get(i))
        raise PlanError("the operations differ from the rule on %d row(s), e.g. ids %s" % (len(diff), diff[:8]))
    plan = []
    for op in ops:
        vid, year, make, model = op["id"], op["year"], op["make"], op["model"]
        row = cur.execute("SELECT year, make, model FROM vehicles WHERE id=?", (vid,)).fetchone()
        if not row or tuple(row) != (year, make, model):
            raise PlanError("target %d is %r, not %d %s %s" % (vid, row and tuple(row), year, make, model))
        current = V9.stored(cur, vid)
        if current:
            raise PlanError("target %d holds %d fuel-economy line(s)" % (vid, len(current)))
        recs = by_ym.get((year, make.lower()), [])
        adds, _hd, cls = row_records(year, make, model, recs, plates)
        adds = sorted(adds, key=lambda x: x["id"])
        if [r["id"] for r in adds] != op["add"]:
            raise PlanError("target %d: records %s, the operation names %s" % (vid, [r["id"] for r in adds], op["add"]))
        insert = []
        for r in adds:
            x = V9.line_row(r)
            x[V9.COST] = line_cost(r, recs, cls)
            insert.append(x)
        plan.append({"id": vid, "year": year, "make": make, "model": model, "current": [], "insert": insert,
                     "sources": [[r["name"], r["id"], r["atv"]] for r in adds],
                     "kinds": [kind(r, cls[r["name"]]) for r in adds], "remove": [], "cost_updates": [],
                     "cost_left": [], "revised_left": []})
    return plan


# ---------------------------------------------------------------- report
def write_report(path, ops, plan, held, rh, verified, sha, n0, empty0, label_of, new_ids, version_cards, recname):
    out = []
    w = out.append
    rows, inn = totals(ops)
    w("# Vehicles with no fuel economy (part 14): dry run, %s" % datetime.date.today().isoformat())
    w("")
    w("Dry run: nothing was written to the database. Local only; not staged. Plan sha256 `%s`; operations sha256 `%s`; "
      "EPA file sha256 `%s`." % (sha, ops_sha(ops), LF.ZIP_SHA256))
    w("")
    w("| Rows without a line | Rows that gain lines | Lines added | Lines after | Two-cost lines (no cost) | "
      "Search cards showing a version |")
    w("|---|---|---|---|---|---|")
    two = sum(1 for p in plan for x in p["insert"] if x[V9.COST] is None)
    w("| %d | %d (%d verified) | %d | %d | %d | %d |" % (empty0, rows, sum(o["id"] in verified for o in ops), inn,
                                                        n0 + inn, two, version_cards))
    w("")
    w("Rehearsal: %d vehicles ship a change (fuel economy only); %d search cards appear; %d rows reordered; "
      "owner's-manual-verified count unchanged." % (rh["changed"], len(rh["cards"]), rh["reordered"]))
    w("")
    w("Kinds of line added: " + "; ".join("%s %d" % kv for kv in collections.Counter(
        k for p in plan for k in p["kinds"]).most_common()) + ".")
    w("Fuel types: " + "; ".join("%s %d" % kv for kv in collections.Counter(
        x[V9.FTYPE] for p in plan for x in p["insert"]).most_common()) + ".")
    w("")
    w("## By decade")
    w("")
    w("| Decade | Rows | Lines |")
    w("|---|---|---|")
    dd = collections.defaultdict(lambda: [0, 0])
    for o in ops:
        dd[o["year"] // 10 * 10][0] += 1
        dd[o["year"] // 10 * 10][1] += len(o["add"])
    for d in sorted(dd):
        w("| %ds | %d | %d |" % (d, dd[d][0], dd[d][1]))
    w("")
    w("By make (rows): " + "; ".join("%s %d" % kv for kv in collections.Counter(o["make"] for o in ops).most_common()) + ".")
    w("")
    w("## Held records (not added)")
    w("")
    for vid, rid, grp in held:
        w("- vehicle %d: EPA %d `%s` (%s)" % (vid, rid, recname.get(rid, "?"), grp))
    w("")
    w("## Every row (new line: label - city / hwy / comb, engine, transmission, drive, fuel, yearly cost)")
    w("")
    ids = iter(new_ids)
    for p in plan:
        parts = []
        for x in p["insert"]:
            f = next(ids)
            parts.append("%s - %s/%s/%s, %s L, %s, %s, %s, %s" % (
                label_of.get(f) or "(no label)", x[V9.CITY], x[V9.HWY], x[V9.COMB], x[V9.ENG], x[V9.TRANS], x[V9.DRIVE],
                x[V9.FTYPE], "$%d" % x[V9.COST] if x[V9.COST] is not None else "no cost"))
        w("- %d %s %s (id %d)%s: %d lines; %s" % (p["year"], p["make"], p["model"], p["id"],
                                                   " [verified]" if p["id"] in verified else "", len(parts), "; ".join(parts)))
    io.open(path, "w", encoding="utf-8", newline="\n").write("\n".join(out) + "\n")


# ---------------------------------------------------------------- dry run and write
def dry_run(zip_path, print_ops=False):
    say("VEHICLES WITH NO FUEL ECONOMY (PART 14) -- DRY RUN (nothing is written)  %s" %
        datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
    by_ym = V9.load_epa(zip_path)
    say("EPA file: %d records, sha256 %s (pinned)" % (sum(len(v) for v in by_ym.values()), LF.ZIP_SHA256))
    con = sqlite3.connect("file:%s?mode=ro" % DB.replace("\\", "/"), uri=True)
    try:
        cur = con.cursor()
        if V9.bare_count(cur) != BARE_FROZEN:
            raise PlanError("bare owner-manual rows are not %d" % BARE_FROZEN)
        plates = epa_name_rules.fleet_plates(cur)
        ops, held = discover(cur, by_ym, plates)
        if print_ops:
            say("    OPS_SHA256 = %r" % ops_sha(ops))
            say("    EXPECT = %r    # (rows, lines added)" % (totals(ops),))
            return
        if ops_sha(ops) != OPS_SHA256 or totals(ops) != EXPECT:
            raise PlanError("operations %s / totals %r differ from the pinned %s / %r" % (
                ops_sha(ops)[:12], totals(ops), (OPS_SHA256 or "none")[:12], EXPECT))
        plan = plan_ops(cur, by_ym, plates, ops)
        verified = {r[0] for r in cur.execute("SELECT vehicle_id FROM oil_change WHERE source LIKE 'owner-manual-verified%' "
                                              "OR source LIKE 'service-manual-verified%'")}
        fleet = cur.execute("SELECT COUNT(*) FROM vehicles").fetchone()[0]
        n0 = cur.execute("SELECT COUNT(*) FROM fuel_economy").fetchone()[0]
        empty0 = cur.execute("SELECT COUNT(*) FROM vehicles WHERE id NOT IN (SELECT vehicle_id FROM fuel_economy)").fetchone()[0]
        first_id = V9.next_line_id(cur)
        plates_sha = LF.plates_sha(plates)
    finally:
        con.close()
    rows, inn = totals(ops)
    mem = V9._mem_copy()
    try:
        first, new_ids, labels = V9.label_after(mem, plan, by_ym, plates)
        mc = mem.cursor()
        new = set(new_ids)
        if any(x["fe_id"] not in new for x in labels):
            raise PlanError("the label plan would touch %d existing line(s)" % sum(x["fe_id"] not in new for x in labels))
        if discover(mc, by_ym, plates)[0]:
            raise PlanError("a second run of the rule would still add lines")
        if C12.discover(mc, C12.index(by_ym)):
            raise PlanError("the yearly-cost rule (part 12) would change costs after the fill")
        planned = {p["id"] for p in plan}
        version_cards = 0
        for vid in planned:
            first_line = mc.execute("SELECT epa_plain FROM fuel_economy WHERE vehicle_id=? ORDER BY " + fe_labels.SHIP_ORDER
                                    + " LIMIT 1", (vid,)).fetchone()
            version_cards += first_line[0] != 1
        label_of = dict(mc.execute("SELECT id, epa_label FROM fuel_economy WHERE id >= ?", (first_id,)))
    finally:
        mem.close()
    if first != first_id:
        raise PlanError("the in-memory copy numbers new lines from %d, the database from %d" % (first, first_id))
    say("")
    say("SUMMARY")
    say("  rows without a line %d; rows that gain lines %d (verified %d); lines added %d; held records %d" % (
        empty0, rows, sum(o["id"] in verified for o in ops), inn, len(held)))
    say("  kinds: %s" % dict(collections.Counter(k for p in plan for k in p["kinds"])))
    say("  two-cost lines (no yearly cost) %d; search cards showing a version %d" % (
        sum(1 for p in plan for x in p["insert"] if x[V9.COST] is None), version_cards))
    rh = V9.rehearse(plan, labels, new_ids, by_ym, plates)
    if rh is None:
        raise PlanError("rehearsal failed")
    if rh["lines_after"] != n0 + inn or rh["changed"] != rows or len(rh["cards"]) != rows or rh["reordered"]:
        raise PlanError("lines after %d (expected %d), vehicles changed %d, cards %d (expected %d), reordered %d" % (
            rh["lines_after"], n0 + inn, rh["changed"], len(rh["cards"]), rows, rh["reordered"]))
    saved = {"script": os.path.basename(__file__), "epa_file_sha256": LF.ZIP_SHA256, "ops_sha256": ops_sha(ops),
             "plates_sha256": plates_sha, "fleet": fleet, "lines_before": n0, "first_new_id": first_id,
             "new_ids": new_ids, "ops": plan, "labels": labels}
    sha = V9.plan_sha(saved)
    recname = {r["id"]: r["name"] for recs in by_ym.values() for r in recs}
    report = os.path.join(ROOT, "_fe_empty_rows_dry_run_%s.md" % datetime.date.today().isoformat())
    write_report(report, ops, plan, held, rh, verified, sha, n0, empty0, label_of, new_ids, version_cards, recname)
    with io.open(PLAN_FILE, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(dict(saved, sha256=sha), fh, sort_keys=True, indent=1)
    say("  report: %s" % report)
    say("")
    say("plan saved: %s" % PLAN_FILE)
    say("plan sha256: %s" % sha)
    say("to write exactly this plan (only on Robert's go):  python -I %s --write --sha %s" % (os.path.basename(__file__), sha))


def write(want):
    with io.open(PLAN_FILE, encoding="utf-8") as fh:
        saved = json.load(fh)
    body = {k: v for k, v in saved.items() if k != "sha256"}
    if V9.plan_sha(body) != want or saved.get("sha256") != want or saved.get("epa_file_sha256") != LF.ZIP_SHA256 \
            or saved.get("ops_sha256") != OPS_SHA256:
        sys.exit("plan file hash does not match --sha %s or the pinned operations: run the dry run again and get a fresh go"
                 % want)
    plan, labels, new_ids = saved["ops"], saved["labels"], saved["new_ids"]
    con = sqlite3.connect("file:%s?mode=ro" % DB.replace("\\", "/"), uri=True)
    try:
        cur = con.cursor()
        bare, fleet, n0 = V9.bare_count(cur), cur.execute("SELECT COUNT(*) FROM vehicles").fetchone()[0], \
            cur.execute("SELECT COUNT(*) FROM fuel_economy").fetchone()[0]
        plates_now = LF.plates_sha(epa_name_rules.fleet_plates(cur))
        first_now = V9.next_line_id(cur)
    finally:
        con.close()
    if bare != BARE_FROZEN or fleet != saved["fleet"] or n0 != saved["lines_before"]:
        sys.exit("bare rows %d / fleet %d / lines %d differ from the dry run" % (bare, fleet, n0))
    if plates_now != saved["plates_sha256"] or first_now != saved["first_new_id"]:
        sys.exit("the fleet's nameplates or the next line id changed since the dry run: run it again and get a fresh go")
    bak = "%s.bak_fe_empty_rows_%s" % (DB, datetime.datetime.now().strftime("%Y%m%d_%H%M%S"))
    shutil.copy2(DB, bak)
    say("backup ->", bak)
    rows, inn, _rm, _c = V9.totals(plan)
    con = sqlite3.connect(DB, isolation_level=None)          # explicit transaction
    cur = con.cursor()
    cur.execute("BEGIN IMMEDIATE")
    try:
        before = cur.execute("SELECT * FROM fuel_economy ORDER BY id").fetchall()
        got_ids = V9.apply_ops(cur, plan)
        if got_ids != new_ids:
            raise RuntimeError("new lines got ids %s..., the dry run planned %s..." % (got_ids[:3], new_ids[:3]))
        LF.ensure_columns(cur)
        LF.apply(cur, labels)
        if cur.execute("SELECT * FROM fuel_economy WHERE id < ? ORDER BY id", (saved["first_new_id"],)).fetchall() != before:
            raise RuntimeError("an existing line changed")
        if cur.execute("SELECT COUNT(*) FROM fuel_economy").fetchone()[0] != n0 + inn or \
                cur.execute("SELECT COUNT(*) FROM vehicles").fetchone()[0] != fleet or V9.bare_count(cur) != BARE_FROZEN:
            raise RuntimeError("line count, fleet count or bare rows are off")
        open_lines = cur.execute("SELECT COUNT(*) FROM fuel_economy WHERE epa_ids IS NULL OR epa_plain IS NULL").fetchone()[0]
        if open_lines:
            raise RuntimeError("%d lines are unassessed after the write" % open_lines)
        cur.execute("COMMIT")
    except Exception:
        cur.execute("ROLLBACK")
        con.close()
        raise
    con.close()
    say("WRITTEN: %d rows gained %d lines; %d lines labelled and flagged; fuel-economy lines %d -> %d; fleet %d; "
        "bare rows %d" % (rows, inn, len(labels), n0, n0 + inn, fleet, BARE_FROZEN))


if __name__ == "__main__":
    if "--write" in sys.argv:
        i = sys.argv.index("--sha") if "--sha" in sys.argv else -1
        if i < 0 or i + 1 >= len(sys.argv):
            sys.exit("--write needs --sha <the sha256 a dry run printed>")
        write(sys.argv[i + 1])
    else:
        args = [a for a in sys.argv[1:] if a != "--print-ops"]
        if len(args) != 1:
            sys.exit("usage: python -I %s <path to vehicles.csv.zip> [--print-ops]" % os.path.basename(__file__))
        try:
            dry_run(args[0], print_ops="--print-ops" in sys.argv)
        except (PlanError, LF.PlanError, C12.PlanError) as e:
            say("")
            say("STOPPED -- a check did not come back clean, so no plan was saved:")
            say("   ", e)
            sys.exit(2)
