"""Fuel-economy repair, part 12: the yearly fuel cost (item d, cost half).

Rule (Robert, 2026-12-13, "lets keep going" to the recommendation on the recon `_fe_cost_recon_2026-12-01.md`):
  ONE COST   every stored line takes its yearly cost from the EPA records stored behind it (fuel_economy.epa_ids,
             written by _label_fuel_economy.py) in the pinned EPA file, so every cost on the site comes from one EPA
             fuel-price year. Lines stored from the May 2026 pull or the 2026-11-15 file carried older prices.
  TWO COSTS  a line whose EPA records carry two or more different costs (e.g. a regular- and a premium-fuel version with
             the same figures) holds no cost, also when the stored cost is one of them: which version the buyer has is
             not knowable from the line. The page already shows nothing when a line has no cost.
  STOP       an unassessed line, a line with no EPA record, a record missing from the file or of another year or make,
             or records without a cost stop the plan: each needs a ruling, not a guess.
Only annual_fuel_cost changes. The label reset triggers do not watch it, so labels and plain flags stay as they are.
The 1,432 empty rows EPA could fill, and any page wording about what the cost assumes, are not part of this rule.

Source: EPA fueleconomy.gov complete file vehicles.csv.zip (U.S. government), last modified by EPA 2026-11-20, kept in
C:\\Users\\Robert\\repos\\kyr-data-sources\\epa\\2026-11-20\\, SHA-256 pinned in _label_fuel_economy.py. The file is
untrusted data: its path is an argument, it is read into memory, it must hold exactly one member, and that member is
only parsed as CSV.

    python -I _repair_fuel_economy_cost.py <path to vehicles.csv.zip> [--print-ops]   DRY RUN (writes nothing)
    python -I _repair_fuel_economy_cost.py --write --sha <sha256 printed by the dry run>
"""
import collections
import datetime
import hashlib
import io
import json
import os
import shutil
import sqlite3
import statistics
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
for _p in (ROOT, os.path.join(ROOT, "files")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import _repair_fuel_economy_versions as V9          # noqa: E402  (part 9: EPA loading, apply, rehearsal)

LF, epa_name_rules = V9.LF, V9.epa_name_rules
DB = V9.DB
PLAN_FILE = os.path.join(ROOT, "_repair_fuel_economy_cost_plan_cache.json")      # gitignored (*_cache.json)
BARE_FROZEN = V9.BARE_FROZEN
PlanError = V9.PlanError
say = V9.say

# Pinned from the dry run's --print-ops after reading its report; the dry run requires equality. Too many rows to pin
# as a literal list (parts 9-11), so the operations are pinned by digest: the report lists every one of them.
OPS_SHA256 = '4c7e16c4085f962b8389c54417f8c14084d7555c63d011eacb9621d79368ac29'     # --print-ops, 2026-12-13
EXPECT = (1775, 8153, 66)          # (rows, lines changed, lines left without a cost)


# ---------------------------------------------------------------- the rule
def cost_for(costs):
    """The yearly cost a line holds, given the distinct costs of the EPA records behind it (never empty)."""
    return costs[0] if len(costs) == 1 else None


def index(by_ym):
    """EPA record id -> record, over the whole file."""
    return {r["id"]: r for recs in by_ym.values() for r in recs}


def epa_costs(fid, year, make, epa_ids, by_id):
    """The distinct yearly costs of the EPA records behind line fe#fid; stops on anything the rule cannot read."""
    if epa_ids is None:
        raise PlanError("fe#%d has not been assessed: run _label_fuel_economy.py first" % fid)
    if epa_ids == "":
        raise PlanError("fe#%d has no EPA record behind it" % fid)
    costs = set()
    for x in epa_ids.split(","):
        r = by_id.get(int(x))
        if r is None:
            raise PlanError("fe#%d: EPA record %s is not in the pinned file" % (fid, x))
        if r["year"] != year or r["make"].lower() != make.lower():
            raise PlanError("fe#%d (%d %s): EPA record %d is a %d %s" % (fid, year, make, r["id"], r["year"], r["make"]))
        if r["cost"] is not None:
            costs.add(r["cost"])
    if not costs:
        raise PlanError("fe#%d: EPA gives no yearly cost for records %s" % (fid, epa_ids))
    return sorted(costs)


def _lines(cur):
    return cur.execute("SELECT v.id, v.year, v.make, v.model, f.id, f.annual_fuel_cost, f.epa_ids FROM fuel_economy f "
                       "JOIN vehicles v ON v.id = f.vehicle_id ORDER BY v.id, f.id").fetchall()


def discover(cur, by_id):
    """The operations the rule gives for the whole fleet: per vehicle, [line id, stored cost, new cost]."""
    rows = {}
    for vid, year, make, model, fid, cost, ids in _lines(cur):
        new = cost_for(epa_costs(fid, year, make, ids, by_id))
        if new != cost:
            rows.setdefault(vid, {"id": vid, "year": year, "make": make, "model": model, "updates": []})["updates"].append(
                [fid, cost, new])
    return list(rows.values())


def totals(ops):
    ups = [u for o in ops for u in o["updates"]]
    return (len(ops), len(ups), sum(u[2] is None for u in ups))


def ops_sha(ops):
    return hashlib.sha256(json.dumps(ops, sort_keys=True, separators=(",", ":")).encode("ascii")).hexdigest()


def plan_ops(cur, by_id, ops):
    """Each operation in part 9's plan shape (cost updates only); refuses operations that are not exactly the rule today."""
    want = discover(cur, by_id)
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
        plan.append({"id": vid, "year": op["year"], "make": op["make"], "model": op["model"], "current": V9.stored(cur, vid),
                     "insert": [], "remove": [], "cost_updates": [list(u) for u in op["updates"]],
                     "sources": [], "kinds": [], "cost_left": [], "revised_left": []})
    return plan


# ---------------------------------------------------------------- report
def _money(c):
    return "none" if c is None else "$%s" % format(c, ",")


def write_report(path, ops, rh, verified, sha, detail, n0, orphans):
    out = []
    w = out.append
    rows, n, blank = totals(ops)
    ups = [u for o in ops for u in o["updates"]]
    deltas = [u[2] - u[1] for u in ups if u[1] is not None and u[2] is not None]
    w("# Yearly fuel cost from EPA's current file (item d, part 12): dry run, %s" % datetime.date.today().isoformat())
    w("")
    w("Dry run: nothing was written to the database. Local only; not staged. Plan sha256 `%s`; operations sha256 `%s`; "
      "EPA file sha256 `%s`." % (sha, ops_sha(ops), LF.ZIP_SHA256))
    w("")
    w("| Rows | Lines changed | Raised | Lowered | Left without a cost | Lines unchanged | Vehicles that ship a change | Search cards that change |")
    w("|---|---|---|---|---|---|---|---|")
    w("| %d (%d verified) | %d | %d | %d | %d | %d | %d | %d |" % (
        rows, sum(o["id"] in verified for o in ops), n, sum(d > 0 for d in deltas), sum(d < 0 for d in deltas), blank,
        n0 - n, rh["changed"], len(rh["cards"])))
    w("")
    if deltas:
        w("Change per line where both costs exist: median %+d, mean size %d, range %+d to %+d dollars a year." % (
            statistics.median(deltas), round(sum(abs(d) for d in deltas) / len(deltas)), min(deltas), max(deltas)))
    w("Lines not shipped (no vehicle row), not assessed: %d." % orphans)
    w("")
    w("## By model year")
    w("")
    w("| Year | Rows | Lines changed | Raised | Lowered | Left without a cost |")
    w("|---|---|---|---|---|---|")
    by_year = collections.defaultdict(lambda: [set(), 0, 0, 0, 0])
    for o in ops:
        for u in o["updates"]:
            y = by_year[o["year"]]
            y[0].add(o["id"])
            y[1] += 1
            if u[2] is None:
                y[4] += 1
            elif u[1] is not None:
                y[2 if u[2] > u[1] else 3] += 1
    for yr in sorted(by_year):
        y = by_year[yr]
        w("| %d | %d | %d | %d | %d | %d |" % (yr, len(y[0]), y[1], y[2], y[3], y[4]))
    w("")
    w("## Lines left without a cost (EPA's records behind them carry two or more costs)")
    w("")
    w("| Vehicle | Line | Label | Stored | EPA's costs |")
    w("|---|---|---|---|---|")
    for o in ops:
        for u in o["updates"]:
            if u[2] is None:
                costs, label = detail[u[0]]
                w("| %d %s %s (id %d) | fe#%d | %s | %s | %s |" % (o["year"], o["make"], o["model"], o["id"], u[0],
                                                                 (label or "").replace("|", "/"), _money(u[1]),
                                                                 ", ".join(_money(c) for c in costs)))
    w("")
    named = sorted(((u[2] - u[1], o, u) for o in ops for u in o["updates"] if u[1] is not None and u[2] is not None),
                   key=lambda t: t[0])
    for title, pick in (("Largest rises", named[::-1][:15]), ("Largest cuts", named[:15])):
        w("## %s" % title)
        w("")
        for d, o, u in pick:
            w("- %d %s %s (id %d) fe#%d %s: %s -> %s (%+d)" % (o["year"], o["make"], o["model"], o["id"], u[0],
                                                              detail[u[0]][1] or "", _money(u[1]), _money(u[2]), d))
        w("")
    w("## Every change, by row")
    w("")
    for o in ops:
        w("- %d %s %s (id %d)%s: %s" % (o["year"], o["make"], o["model"], o["id"], " [verified]" if o["id"] in verified else "",
                                        "; ".join("fe#%d %s -> %s" % (u[0], _money(u[1]), _money(u[2])) for u in o["updates"])))
    io.open(path, "w", encoding="utf-8", newline="\n").write("\n".join(out) + "\n")


# ---------------------------------------------------------------- dry run and write
def dry_run(zip_path, print_ops=False):
    say("YEARLY FUEL COST FROM EPA'S CURRENT FILE (ITEM D, PART 12) -- DRY RUN (nothing is written)  %s" %
        datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
    by_ym = V9.load_epa(zip_path)
    by_id = index(by_ym)
    say("EPA file: %d records, sha256 %s (pinned)" % (len(by_id), LF.ZIP_SHA256))
    con = sqlite3.connect("file:%s?mode=ro" % DB.replace("\\", "/"), uri=True)
    try:
        cur = con.cursor()
        if V9.bare_count(cur) != BARE_FROZEN:
            raise PlanError("bare owner-manual rows are not %d" % BARE_FROZEN)
        ops = discover(cur, by_id)
        if print_ops:
            say("    OPS_SHA256 = %r" % ops_sha(ops))
            say("    EXPECT = %r          # (rows, lines changed, lines left without a cost)" % (totals(ops),))
            return
        if ops_sha(ops) != OPS_SHA256 or totals(ops) != EXPECT:
            raise PlanError("operations %s / totals %r differ from the pinned %s / %r" % (
                ops_sha(ops)[:12], totals(ops), (OPS_SHA256 or "none")[:12], EXPECT))
        plan = plan_ops(cur, by_id, ops)
        plates = epa_name_rules.fleet_plates(cur)
        verified = {r[0] for r in cur.execute("SELECT vehicle_id FROM oil_change WHERE source LIKE 'owner-manual-verified%' "
                                              "OR source LIKE 'service-manual-verified%'")}
        fleet = cur.execute("SELECT COUNT(*) FROM vehicles").fetchone()[0]
        n0 = cur.execute("SELECT COUNT(*) FROM fuel_economy").fetchone()[0]
        orphans = cur.execute("SELECT COUNT(*) FROM fuel_economy WHERE vehicle_id NOT IN (SELECT id FROM vehicles)").fetchone()[0]
        labels = dict(cur.execute("SELECT id, epa_label FROM fuel_economy"))
        detail = {fid: (epa_costs(fid, y, mk, ids, by_id), labels[fid]) for _v, y, mk, _m, fid, _c, ids in _lines(cur)}
    finally:
        con.close()
    mem = V9._mem_copy()
    try:
        _first, new_ids, relabel = V9.label_after(mem, plan, by_ym, plates)
        if new_ids or relabel:
            raise PlanError("the plan would add lines (%d) or change labels (%d)" % (len(new_ids), len(relabel)))
        if discover(mem.cursor(), by_id):
            raise PlanError("a second run of the rule would still change costs")
    finally:
        mem.close()
    rows, n, blank = totals(ops)
    say("")
    say("SUMMARY")
    say("  rows %d (verified %d); lines changed %d (left without a cost %d); lines unchanged %d" % (
        rows, sum(o["id"] in verified for o in ops), n, blank, n0 - n))
    rh = V9.rehearse(plan, [], [], by_ym, plates)
    if rh is None:
        raise PlanError("rehearsal failed")
    if rh["lines_after"] != n0 or rh["cards"] or rh["reordered"]:
        raise PlanError("lines after %d (expected %d), search cards changed %d, rows reordered %d" % (
            rh["lines_after"], n0, len(rh["cards"]), rh["reordered"]))
    saved = {"script": os.path.basename(__file__), "epa_file_sha256": LF.ZIP_SHA256, "ops_sha256": ops_sha(ops),
             "fleet": fleet, "lines_before": n0, "ops": plan}
    sha = V9.plan_sha(saved)
    report = os.path.join(ROOT, "_fe_cost_dry_run_%s.md" % datetime.date.today().isoformat())
    write_report(report, ops, rh, verified, sha, detail, n0, orphans)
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
    con = sqlite3.connect("file:%s?mode=ro" % DB.replace("\\", "/"), uri=True)
    try:
        cur = con.cursor()
        bare, fleet, n0 = V9.bare_count(cur), cur.execute("SELECT COUNT(*) FROM vehicles").fetchone()[0], \
            cur.execute("SELECT COUNT(*) FROM fuel_economy").fetchone()[0]
    finally:
        con.close()
    if bare != BARE_FROZEN or fleet != saved["fleet"] or n0 != saved["lines_before"]:
        sys.exit("bare rows %d / fleet %d / lines %d differ from the dry run" % (bare, fleet, n0))
    bak = "%s.bak_fe_cost_%s" % (DB, datetime.datetime.now().strftime("%Y%m%d_%H%M%S"))
    shutil.copy2(DB, bak)
    say("backup ->", bak)
    rows, _ins, _rm, n = V9.totals(plan)
    blank = sum(u[2] is None for p in plan for u in p["cost_updates"])
    labels_sql = "SELECT id, vehicle_id, epa_ids, epa_label, epa_plain FROM fuel_economy ORDER BY id"
    con = sqlite3.connect(DB, isolation_level=None)          # explicit transaction
    cur = con.cursor()
    cur.execute("BEGIN IMMEDIATE")
    try:
        labels_before = cur.execute(labels_sql).fetchall()
        if V9.apply_ops(cur, plan):
            raise RuntimeError("the cost write added lines")
        if cur.execute(labels_sql).fetchall() != labels_before:
            raise RuntimeError("a label, plain flag or EPA id list changed")
        if cur.execute("SELECT COUNT(*) FROM fuel_economy").fetchone()[0] != n0 or \
                cur.execute("SELECT COUNT(*) FROM vehicles").fetchone()[0] != fleet or V9.bare_count(cur) != BARE_FROZEN:
            raise RuntimeError("line count, fleet count or bare rows are off")
        cur.execute("COMMIT")
    except Exception:
        cur.execute("ROLLBACK")
        con.close()
        raise
    con.close()
    say("WRITTEN: %d rows; %d yearly costs changed (%d left without a cost); fuel-economy lines %d; fleet %d; bare rows %d"
        % (rows, n, blank, n0, fleet, BARE_FROZEN))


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
