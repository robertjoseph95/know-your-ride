"""Fuel-economy repair, part 13: identical copies of a line on the same row.

Rule (Robert, 2026-12-13, "Accept the rule" to the recon `_fe_duplicates_recon_2026-12-13.md`):
  REMOVE  on every row, a fuel-economy line that is identical in EVERY stored column to an earlier line of the same row
          (ship order, fe_labels.SHIP_ORDER: plain lines first, then id). The first stays.
  KEEP    every line that differs from the others in any stored column (figures, cost, engine, transmission, drive,
          range, MPGe, fuel type, EPA ids, label, plain flag), and every line of a row without copies.
The copies come from the third-party May 2026 pulls, which wrote one line per EPA record even where records share every
figure; what told those records apart never shipped. The kept line lists every EPA record behind it (epa_ids) and names
them in its label, so no record stops being represented. Every repair since (parts 8-12) adds one line per distinct
figures / engine size / transmission / drive. Nothing else changes: no figure, cost, label, plain flag, line order or
search card of a kept line.

The rule reads only the database. The EPA file (pinned in _label_fuel_economy.py) is read for the rehearsal: the label
script's plan must stay empty after the removal, and the real build is run on in-memory copies.

    python -I _repair_fuel_economy_copies.py <path to vehicles.csv.zip> [--print-ops]   DRY RUN (writes nothing)
    python -I _repair_fuel_economy_copies.py --write --sha <sha256 printed by the dry run>
"""
import collections
import datetime
import hashlib
import io
import json
import os
import shutil
import sqlite3
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
for _p in (ROOT, os.path.join(ROOT, "files")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import _repair_fuel_economy_versions as V9          # noqa: E402  (part 9: EPA loading, apply, rehearsal)

LF, epa_name_rules, fe_labels = V9.LF, V9.epa_name_rules, V9.fe_labels
DB = V9.DB
PLAN_FILE = os.path.join(ROOT, "_repair_fuel_economy_copies_plan_cache.json")      # gitignored (*_cache.json)
BARE_FROZEN = V9.BARE_FROZEN
PlanError = V9.PlanError
say = V9.say

# Pinned from the dry run's --print-ops after reading its report; the dry run requires equality (the report lists
# every operation).
OPS_SHA256 = '3442686a65ceb035d3b352576717b84767a05ff0aae031ec6a8602a5c7c63d1c'
EXPECT = (251, 603)    # (rows, lines removed)


# ---------------------------------------------------------------- the rule
def discover(cur):
    """The operations the rule gives for the whole fleet: per vehicle, the ids of the lines that are later copies."""
    veh = {r[0]: r[1:] for r in cur.execute("SELECT id, year, make, model FROM vehicles")}
    cols = [r[1] for r in cur.execute("PRAGMA table_info(fuel_economy)")]
    i_id, i_vid = cols.index("id"), cols.index("vehicle_id")
    ops, seen = {}, set()
    for row in cur.execute("SELECT * FROM fuel_economy ORDER BY " + fe_labels.SHIP_ORDER).fetchall():
        vid = row[i_vid]
        if vid not in veh:
            continue
        key = tuple(v for i, v in enumerate(row) if i != i_id)          # every stored column but the id (incl. the row)
        if key in seen:
            y, mk, md = veh[vid]
            ops.setdefault(vid, {"id": vid, "year": y, "make": mk, "model": md, "remove": []})["remove"].append(row[i_id])
        else:
            seen.add(key)
    for o in ops.values():
        o["remove"].sort()
    return [ops[v] for v in sorted(ops)]


def totals(ops):
    return (len(ops), sum(len(o["remove"]) for o in ops))


def ops_sha(ops):
    return hashlib.sha256(json.dumps(ops, sort_keys=True, separators=(",", ":")).encode("ascii")).hexdigest()


def plan_ops(cur, ops):
    """Each operation in part 9's plan shape (removals only); refuses operations that are not exactly the rule today."""
    want = discover(cur)
    if ops != want:
        a, b = {o["id"]: o for o in ops}, {o["id"]: o for o in want}
        diff = sorted(i for i in set(a) | set(b) if a.get(i) != b.get(i))
        raise PlanError("the operations differ from the rule on %d row(s), e.g. ids %s" % (len(diff), diff[:8]))
    plan = []
    for op in ops:
        vid = op["id"]
        row = cur.execute("SELECT year, make, model FROM vehicles WHERE id=?", (vid,)).fetchone()
        if not row or tuple(row) != (op["year"], op["make"], op["model"]):
            raise PlanError("target %d is %r, not %d %s %s" % (vid, row and tuple(row), op["year"], op["make"], op["model"]))
        current = V9.stored(cur, vid)
        gone = set(op["remove"])
        remove = [r for r in current if r[0] in gone]
        if len(remove) != len(gone):
            raise PlanError("target %d does not hold lines %s" % (vid, sorted(gone - {r[0] for r in remove})))
        plan.append({"id": vid, "year": op["year"], "make": op["make"], "model": op["model"], "current": current,
                     "insert": [], "remove": remove, "cost_updates": [], "sources": [], "kinds": [], "cost_left": [],
                     "revised_left": []})
    return plan


def epa_ids_by_row(cur):
    out = collections.defaultdict(set)
    for vid, ids in cur.execute("SELECT vehicle_id, epa_ids FROM fuel_economy"):
        out[vid] |= {int(x) for x in (ids or "").split(",") if x}
    return out


# ---------------------------------------------------------------- report
def write_report(path, ops, plan, rh, verified, sha, n0, labels):
    out = []
    w = out.append
    rows, rm = totals(ops)
    w("# Identical fuel-economy copies (part 13): dry run, %s" % datetime.date.today().isoformat())
    w("")
    w("Dry run: nothing was written to the database. Local only; not staged. Plan sha256 `%s`; operations sha256 `%s`; "
      "EPA file sha256 `%s` (rehearsal only)." % (sha, ops_sha(ops), LF.ZIP_SHA256))
    w("")
    w("| Rows | Lines removed | Lines after | Vehicles that ship a change | Search cards that change | Lines reordered |")
    w("|---|---|---|---|---|---|")
    w("| %d (%d verified) | %d | %d | %d | %d | %d |" % (rows, sum(o["id"] in verified for o in ops), rm, n0 - rm,
                                                       rh["changed"], len(rh["cards"]), rh["reordered"]))
    w("")
    w("## By model year")
    w("")
    w("| Year | Rows | Lines removed |")
    w("|---|---|---|")
    by_y = collections.defaultdict(lambda: [0, 0])
    for o in ops:
        by_y[o["year"]][0] += 1
        by_y[o["year"]][1] += len(o["remove"])
    for y in sorted(by_y):
        w("| %d | %d | %d |" % (y, by_y[y][0], by_y[y][1]))
    w("")
    bm = collections.Counter()
    for o in ops:
        bm[o["make"]] += len(o["remove"])
    w("By make (lines removed): " + "; ".join("%s %d" % kv for kv in bm.most_common()) + ".")
    w("")
    w("## Every row (removed line: city / hwy / comb, cost, engine, transmission, drive, label)")
    w("")
    for p in plan:
        w("- %d %s %s (id %d)%s: %d lines -> %d; removed %s" % (
            p["year"], p["make"], p["model"], p["id"], " [verified]" if p["id"] in verified else "", len(p["current"]),
            len(p["current"]) - len(p["remove"]),
            "; ".join("fe#%d %s/%s/%s, %s, %s, %s, %s, %s" % (r[0], r[1], r[2], r[3], "$%s" % r[4] if r[4] is not None else
                                                              "no cost", r[5], r[6], r[7], labels.get(r[0]) or "(no label)")
                      for r in p["remove"])))
    io.open(path, "w", encoding="utf-8", newline="\n").write("\n".join(out) + "\n")


# ---------------------------------------------------------------- dry run and write
def dry_run(zip_path, print_ops=False):
    say("IDENTICAL FUEL-ECONOMY COPIES (PART 13) -- DRY RUN (nothing is written)  %s" %
        datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
    by_ym = V9.load_epa(zip_path)
    say("EPA file: %d records, sha256 %s (pinned; rehearsal only)" % (sum(len(v) for v in by_ym.values()), LF.ZIP_SHA256))
    con = sqlite3.connect("file:%s?mode=ro" % DB.replace("\\", "/"), uri=True)
    try:
        cur = con.cursor()
        if V9.bare_count(cur) != BARE_FROZEN:
            raise PlanError("bare owner-manual rows are not %d" % BARE_FROZEN)
        ops = discover(cur)
        if print_ops:
            say("    OPS_SHA256 = %r" % ops_sha(ops))
            say("    EXPECT = %r          # (rows, lines removed)" % (totals(ops),))
            return
        if ops_sha(ops) != OPS_SHA256 or totals(ops) != EXPECT:
            raise PlanError("operations %s / totals %r differ from the pinned %s / %r" % (
                ops_sha(ops)[:12], totals(ops), (OPS_SHA256 or "none")[:12], EXPECT))
        plan = plan_ops(cur, ops)
        plates = epa_name_rules.fleet_plates(cur)
        verified = {r[0] for r in cur.execute("SELECT vehicle_id FROM oil_change WHERE source LIKE 'owner-manual-verified%' "
                                              "OR source LIKE 'service-manual-verified%'")}
        fleet = cur.execute("SELECT COUNT(*) FROM vehicles").fetchone()[0]
        n0 = cur.execute("SELECT COUNT(*) FROM fuel_economy").fetchone()[0]
        labels = dict(cur.execute("SELECT id, epa_label FROM fuel_economy"))
        ids_before = epa_ids_by_row(cur)
    finally:
        con.close()
    mem = V9._mem_copy()
    try:
        _first, new_ids, relabel = V9.label_after(mem, plan, by_ym, plates)
        if new_ids or relabel:
            raise PlanError("the plan would add lines (%d) or change labels / plain flags (%d)" % (len(new_ids), len(relabel)))
        if discover(mem.cursor()):
            raise PlanError("a second run of the rule would still find copies")
        if epa_ids_by_row(mem.cursor()) != ids_before:
            raise PlanError("a row would stop listing one of its EPA records")
    finally:
        mem.close()
    rows, rm = totals(ops)
    say("")
    say("SUMMARY")
    say("  rows %d (verified %d); lines removed %d; fuel-economy lines %d -> %d" % (
        rows, sum(o["id"] in verified for o in ops), rm, n0, n0 - rm))
    rh = V9.rehearse(plan, [], [], by_ym, plates)
    if rh is None:
        raise PlanError("rehearsal failed")
    if rh["lines_after"] != n0 - rm or rh["cards"] or rh["reordered"]:
        raise PlanError("lines after %d (expected %d), search cards changed %d, rows reordered %d" % (
            rh["lines_after"], n0 - rm, len(rh["cards"]), rh["reordered"]))
    saved = {"script": os.path.basename(__file__), "epa_file_sha256": LF.ZIP_SHA256, "ops_sha256": ops_sha(ops),
             "fleet": fleet, "lines_before": n0, "ops": plan}
    sha = V9.plan_sha(saved)
    report = os.path.join(ROOT, "_fe_copies_dry_run_%s.md" % datetime.date.today().isoformat())
    write_report(report, ops, plan, rh, verified, sha, n0, labels)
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
    plan = saved["ops"]
    gone = {r[0] for p in plan for r in p["remove"]}
    con = sqlite3.connect("file:%s?mode=ro" % DB.replace("\\", "/"), uri=True)
    try:
        cur = con.cursor()
        bare, fleet, n0 = V9.bare_count(cur), cur.execute("SELECT COUNT(*) FROM vehicles").fetchone()[0], \
            cur.execute("SELECT COUNT(*) FROM fuel_economy").fetchone()[0]
    finally:
        con.close()
    if bare != BARE_FROZEN or fleet != saved["fleet"] or n0 != saved["lines_before"]:
        sys.exit("bare rows %d / fleet %d / lines %d differ from the dry run" % (bare, fleet, n0))
    bak = "%s.bak_fe_copies_%s" % (DB, datetime.datetime.now().strftime("%Y%m%d_%H%M%S"))
    shutil.copy2(DB, bak)
    say("backup ->", bak)
    rows, _ins, rm, _c = V9.totals(plan)
    con = sqlite3.connect(DB, isolation_level=None)          # explicit transaction
    cur = con.cursor()
    cur.execute("BEGIN IMMEDIATE")
    try:
        kept_before = [r for r in cur.execute("SELECT * FROM fuel_economy ORDER BY id").fetchall() if r[0] not in gone]
        ids_before = epa_ids_by_row(cur)
        if V9.apply_ops(cur, plan):
            raise RuntimeError("the removal added lines")
        if cur.execute("SELECT * FROM fuel_economy ORDER BY id").fetchall() != kept_before:
            raise RuntimeError("a kept line changed, or a planned line is still there")
        if epa_ids_by_row(cur) != ids_before:
            raise RuntimeError("a row stopped listing one of its EPA records")
        if cur.execute("SELECT COUNT(*) FROM fuel_economy").fetchone()[0] != n0 - rm or \
                cur.execute("SELECT COUNT(*) FROM vehicles").fetchone()[0] != fleet or V9.bare_count(cur) != BARE_FROZEN:
            raise RuntimeError("line count, fleet count or bare rows are off")
        cur.execute("COMMIT")
    except Exception:
        cur.execute("ROLLBACK")
        con.close()
        raise
    con.close()
    say("WRITTEN: %d rows; %d identical copies removed; fuel-economy lines %d -> %d; fleet %d; bare rows %d"
        % (rows, rm, n0, n0 - rm, fleet, BARE_FROZEN))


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
        except (PlanError, LF.PlanError) as e:
            say("")
            say("STOPPED -- a check did not come back clean, so no plan was saved:")
            say("   ", e)
            sys.exit(2)
