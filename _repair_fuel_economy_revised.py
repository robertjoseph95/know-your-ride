"""Fuel-economy repair, part 11: lines EPA has since revised (item e).

Rule (Robert, 2026-12-01, "Accept rule (e)" to the recon `_fe_revised_recon_2026-12-01.md`):
  REMOVE  a stored line that no current EPA record backs (no EPA record of the row's year and make has its figures).
          These are 2026 lines stored before EPA revised its figures, plus two lines holding another vehicle's figures.
  ADD     on the same row, EPA's current records with that engine size, transmission and drive, by the rules already
          in force (part 9: own names; part 10 / ruling (c): kept versions, same exclusions), unless the row already
          stores them. They are exactly the records parts 9 and 10 held back as revised twins. Records of any other
          engine, transmission or drive stay with parts 9 and 10.
  COST    on every row this repair touches, every remaining line with one EPA yearly cost takes it, so the row shows one
          fuel-price year (the part 9 practice). Other rows keep their cost: the fleet-wide refresh is item (d).
  LABELS  in the same transaction, _label_fuel_economy.py's own code labels the new lines and sets their plain flag.
Rows without such a line, and years or makes EPA does not list, are left alone.

Source: EPA fueleconomy.gov complete file vehicles.csv.zip (U.S. government), last modified by EPA 2026-11-20,
downloaded 2026-12-01 to C:\\Users\\Robert\\repos\\kyr-data-sources\\epa\\2026-11-20\\, SHA-256 pinned in
_label_fuel_economy.py. The file is untrusted data: its path is an argument, it is read into memory, it must hold
exactly one member, and that member is only parsed as CSV.

    python -I _repair_fuel_economy_revised.py <path to vehicles.csv.zip> [--print-ops]   DRY RUN (writes nothing)
    python -I _repair_fuel_economy_revised.py --write --sha <sha256 printed by the dry run>
"""
import collections
import datetime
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

import _repair_fuel_economy_versions as V9          # noqa: E402  (part 9: EPA loading, apply, labels, rehearsal)
import _repair_fuel_economy_versions_fill as F10    # noqa: E402  (part 10: the version rule)

LF, epa_name_rules, fe_labels = V9.LF, V9.epa_name_rules, V9.fe_labels
DB = V9.DB
PLAN_FILE = os.path.join(ROOT, "_repair_fuel_economy_revised_plan_cache.json")      # gitignored (*_cache.json)
BARE_FROZEN = V9.BARE_FROZEN
PlanError = V9.PlanError
say = V9.say
R = V9.R


OPS = [   # from the dry run's discovery (--print-ops) on 2026-12-01, read before pinning; the dry run requires equality
    R(9546, 2026, 'Ford', 'Ranger', [50107], [7012], 3),
    R(9575, 2026, 'Ford', 'Maverick', [50077, 50078, 50082, 50084, 50085], [6994, 6995, 6996, 6998, 6999], 2),
    R(9653, 2026, 'Cadillac', 'Escalade', [49898], [6913], 2),
    R(9720, 2026, 'Honda', 'Prelude', [50046], [7074], 0),
    R(9788, 2026, 'Nissan', 'Sentra', [50062], [7252, 7253], 1),
    R(9808, 2026, 'Mitsubishi', 'Outlander', [50130], [7228, 7229], 2),
    R(9812, 2026, 'Mitsubishi', 'Outlander Sport', [50129], [7231], 1),
    R(13164, 2026, 'Ford', 'F-150', [50103], [6993], 11),
    R(13173, 2026, 'Honda', 'Accord', [50056, 50071], [7056], 2),
    R(13176, 2026, 'Honda', 'Civic', [50069], [7064], 6),
    R(13178, 2026, 'Honda', 'Pilot', [50113], [7070], 3),
    R(13183, 2026, 'Jeep', 'Cherokee', [], [7130, 7135], 1),
    R(13184, 2026, 'Jeep', 'Grand Cherokee', [], [7140, 7145], 5),
    R(13199, 2026, 'Toyota', 'RAV4', [50133, 50134, 50135, 50136, 50137], [7377, 7378, 7379, 7380, 7381], 1),
]
EXPECT = (14, 21, 26, 40)          # (rows, records added, lines removed, yearly costs changed)


# ---------------------------------------------------------------- the rule
def _cfg_line(ln):
    return (LF._fnum(ln["engine"]), ln["transmission"], ln["drive"])


def _cfg_rec(r):
    return (r["displ"], r["trans"], r["drive"])


def kind_of(r, cls):
    return "own name" if cls == "own" else F10.kind_of(r, cls)


def assess_row(year, make, model, lines, recs, plates):
    """The rule applied to one row: (stale lines, records added, cost updates, cost left)."""
    if not recs:
        return [], [], [], []
    cls = epa_name_rules.name_classes(year, make, model, recs, plates)[0]
    assessed = []
    for ln in lines:
        hit = LF.match_line(ln, recs)
        assessed.append((ln, fe_labels.kept_records(hit, cls) if hit else []))
    stale = [ln for ln, kept in assessed if not kept]
    if not stale:
        return [], [], [], []
    rest = [ln for ln, kept in assessed if kept]
    a9, rm9, _u, _l, rev9, _t = V9.assess_row(year, make, model, rest, recs, plates)
    a10, _u, _l, rev10, _o = F10.assess_row(year, make, model, rest, recs, plates)
    if rm9 or rev9 or rev10:
        raise PlanError("%d %s %s: part 9 / part 10 work outstanding on this row" % (year, make, model))
    want = {_cfg_line(ln) for ln in stale}
    adds, seen = [], set()
    for r in sorted(a9 + a10, key=lambda x: x["id"]):
        k = V9.key_rec(r)
        if _cfg_rec(r) in want and k not in seen:
            seen.add(k)
            adds.append(r)
    updates, left = [], []
    for ln, kept in assessed:
        if not kept:
            continue
        cs = sorted({x["cost"] for x in kept if x["cost"] is not None})
        if len(cs) == 1 and ln["annual_fuel_cost"] != cs[0]:
            updates.append([ln["id"], ln["annual_fuel_cost"], cs[0]])
        elif len(cs) > 1 and ln["annual_fuel_cost"] not in cs:
            left.append([ln["id"], ln["annual_fuel_cost"], cs])
    return stale, adds, updates, left


def discover(cur, by_ym, plates):
    """The operations the rule gives for the whole fleet."""
    lines = V9.stored_lines(cur)
    ops = []
    for vid, year, make, model in cur.execute("SELECT id, year, make, model FROM vehicles ORDER BY id").fetchall():
        if vid not in lines:
            continue
        stale, adds, updates, _left = assess_row(year, make, model, lines[vid], by_ym.get((year, make.lower()), []), plates)
        if stale:
            ops.append(R(vid, year, make, model, [r["id"] for r in adds], sorted(ln["id"] for ln in stale), len(updates)))
    return ops


def plan_ops(cur, by_ym, plates, ops):
    """Detail for each operation, in part 9's plan shape; refuses operations that are not exactly the rule today."""
    want = discover(cur, by_ym, plates)
    if ops != want:
        a, b = {o["id"]: o for o in ops}, {o["id"]: o for o in want}
        diff = sorted(i for i in set(a) | set(b) if a.get(i) != b.get(i))
        raise PlanError("the operations differ from the rule on %d row(s), e.g. ids %s" % (len(diff), diff[:8]))
    lines = V9.stored_lines(cur)
    plan = []
    for op in ops:
        vid, year, make, model = op["id"], op["year"], op["make"], op["model"]
        row = cur.execute("SELECT year, make, model FROM vehicles WHERE id=?", (vid,)).fetchone()
        if not row or tuple(row) != (year, make, model):
            raise PlanError("target %d is %r, not %d %s %s" % (vid, row and tuple(row), year, make, model))
        recs = by_ym.get((year, make.lower()), [])
        cls = epa_name_rules.name_classes(year, make, model, recs, plates)[0]
        stale, adds, updates, left = assess_row(year, make, model, lines[vid], recs, plates)
        gone = {ln["id"] for ln in stale}
        current = V9.stored(cur, vid)
        plan.append({"id": vid, "year": year, "make": make, "model": model, "current": current,
                     "insert": [V9.line_row(r) for r in adds], "sources": [[r["name"], r["id"], r["atv"]] for r in adds],
                     "kinds": [kind_of(r, cls[r["name"]]) for r in adds], "remove": [r for r in current if r[0] in gone],
                     "cost_updates": updates, "cost_left": left, "revised_left": []})
    return plan


# ---------------------------------------------------------------- report
def write_report(path, plan, rh, verified, sha, names):
    out = []
    w = out.append
    rows, inn, rm, nc = V9.totals(plan)
    w("# Fuel-economy lines EPA has since revised (item e, part 11): dry run, %s" % datetime.date.today().isoformat())
    w("")
    w("Dry run: nothing was written to the database. Local only; not staged. Plan sha256 `%s`; EPA file sha256 `%s`."
      % (sha, LF.ZIP_SHA256))
    w("")
    w("| Rows | Lines removed | Records added | Yearly costs changed | Lines after | Vehicles that ship a change | Search cards that change |")
    w("|---|---|---|---|---|---|---|")
    w("| %d (%d verified) | %d | %d | %d | %d | %d | %d |" % (rows, sum(p["id"] in verified for p in plan), rm, inn, nc,
                                                            rh["lines_after"], rh["changed"], len(rh["cards"])))
    w("")
    w("## Rows")
    w("")
    w("| Vehicle | Verified | Removed (line: city / hwy / comb, cost, engine, transmission, drive) | Added (EPA name, id, kind: city / hwy / comb, cost) | Costs changed |")
    w("|---|---|---|---|---|")
    for p in plan:
        rem = "; ".join("fe#%d: %s / %s / %s, $%s, %s, %s, %s" % (r[0], r[1], r[2], r[3], r[4], r[5], r[6], r[7]) for r in p["remove"])
        add = "; ".join("%s (%d, %s): %s / %s / %s, $%s" % (s[0], s[1], k, x[0], x[1], x[2], x[3])
                        for s, k, x in zip(p["sources"], p["kinds"], p["insert"])) or "none"
        cst = "; ".join("fe#%d %s->%s" % (f, o, n) for f, o, n in p["cost_updates"])
        w("| %d %s %s (id %d) | %s | %s | %s | %s |" % (p["year"], p["make"], p["model"], p["id"],
                                                     "yes" if p["id"] in verified else "", rem, add.replace("|", "/"), cst))
    w("")
    w("## Search cards that change (first line before -> after)")
    w("")
    fmt = lambda f: "%s mpg, %s" % (f.get("comb") if f.get("comb") is not None else f.get("mpge"), f.get("lbl") or "(no label)")
    for vid, f0, f1 in rh["cards"]:
        w("- %s (id %d): %s -> %s" % (names.get(vid, "?"), vid, fmt(f0), fmt(f1)))
    if not rh["cards"]:
        w("None.")
    w("")
    left = [(p["id"], c) for p in plan for c in p["cost_left"]]
    w("Lines whose EPA records carry two different costs, cost left as stored: " +
      ("; ".join("id %d fe#%d %s (EPA %s)" % (v, c[0], c[1], c[2]) for v, c in left) or "none") + ".")
    io.open(path, "w", encoding="utf-8", newline="\n").write("\n".join(out) + "\n")


# ---------------------------------------------------------------- dry run and write
def dry_run(zip_path, print_ops=False):
    say("FUEL-ECONOMY LINES EPA HAS SINCE REVISED (ITEM E, PART 11) -- DRY RUN (nothing is written)  %s" %
        datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
    by_ym = V9.load_epa(zip_path)
    say("EPA file: %d records, sha256 %s (pinned)" % (sum(len(v) for v in by_ym.values()), LF.ZIP_SHA256))
    con = sqlite3.connect("file:%s?mode=ro" % DB.replace("\\", "/"), uri=True)
    try:
        cur = con.cursor()
        if V9.bare_count(cur) != BARE_FROZEN:
            raise PlanError("bare owner-manual rows are not %d" % BARE_FROZEN)
        plates = epa_name_rules.fleet_plates(cur)
        if print_ops:
            for o in discover(cur, by_ym, plates):
                say("    R(%d, %d, %r, %r, %r, %r, %d)," % (o["id"], o["year"], o["make"], o["model"], o["add"], o["remove"], o["cost"]))
            return
        plan = plan_ops(cur, by_ym, plates, OPS)
        verified = {r[0] for r in cur.execute("SELECT vehicle_id FROM oil_change WHERE source LIKE 'owner-manual-verified%' "
                                              "OR source LIKE 'service-manual-verified%'")}
        fleet = cur.execute("SELECT COUNT(*) FROM vehicles").fetchone()[0]
        n0 = cur.execute("SELECT COUNT(*) FROM fuel_economy").fetchone()[0]
        first_id = V9.next_line_id(cur)
        plates_sha = LF.plates_sha(plates)
        names = {vid: "%d %s %s" % (y, mk, md) for vid, y, mk, md in cur.execute("SELECT id, year, make, model FROM vehicles")}
    finally:
        con.close()
    if EXPECT is None or V9.totals(plan) != EXPECT:
        raise PlanError("totals %r, pinned %r" % (V9.totals(plan), EXPECT))
    mem = V9._mem_copy()
    try:
        first, new_ids, labels = V9.label_after(mem, plan, by_ym, plates)
        if discover(mem.cursor(), by_ym, plates):
            raise PlanError("a second run of the rule would still remove lines")
        unbacked = mem.execute("SELECT COUNT(*) FROM fuel_economy WHERE epa_ids = ''").fetchone()[0]
        if unbacked:
            raise PlanError("%d lines are still without an EPA record after the plan" % unbacked)
    finally:
        mem.close()
    if first != first_id:
        raise PlanError("the in-memory copy numbers new lines from %d, the database from %d" % (first, first_id))
    rows, inn, rm, nc = V9.totals(plan)
    kinds = collections.Counter(k for p in plan for k in p["kinds"])
    say("")
    say("SUMMARY")
    say("  rows %d (verified %d); lines removed %d; records added %d; yearly costs changed %d" % (
        rows, sum(p["id"] in verified for p in plan), rm, inn, nc))
    say("  added by kind: " + "; ".join("%s %d" % kv for kv in sorted(kinds.items())))
    say("  label plan: %d lines (labels and plain flags on %d new lines)" % (len(labels), len(new_ids)))
    rh = V9.rehearse(plan, labels, new_ids, by_ym, plates)
    if rh is None:
        raise PlanError("rehearsal failed")
    if rh["lines_after"] != n0 + inn - rm:
        raise PlanError("lines after %d, expected %d" % (rh["lines_after"], n0 + inn - rm))
    saved = {"script": os.path.basename(__file__), "epa_file_sha256": LF.ZIP_SHA256, "plates_sha256": plates_sha,
             "fleet": fleet, "lines_before": n0, "first_new_id": first_id, "new_ids": new_ids, "ops": plan, "labels": labels}
    sha = V9.plan_sha(saved)
    report = os.path.join(ROOT, "_fe_revised_dry_run_%s.md" % datetime.date.today().isoformat())
    write_report(report, plan, rh, verified, sha, names)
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
    if V9.plan_sha(body) != want or saved.get("sha256") != want or saved.get("epa_file_sha256") != LF.ZIP_SHA256:
        sys.exit("plan file hash does not match --sha %s: run the dry run again and get a fresh go" % want)
    plan, labels, new_ids = saved["ops"], saved["labels"], saved["new_ids"]
    if [(p["id"], p["year"]) for p in plan] != [(o["id"], o["year"]) for o in OPS]:
        sys.exit("the saved plan does not match this script's operations")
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
    bak = "%s.bak_fe_revised_%s" % (DB, datetime.datetime.now().strftime("%Y%m%d_%H%M%S"))
    shutil.copy2(DB, bak)
    say("backup ->", bak)
    rows, inn, rm, nc = V9.totals(plan)
    con = sqlite3.connect(DB, isolation_level=None)          # explicit transaction
    cur = con.cursor()
    cur.execute("BEGIN IMMEDIATE")
    try:
        got_ids = V9.apply_ops(cur, plan)
        if got_ids != new_ids:
            raise RuntimeError("new lines got ids %s..., the dry run planned %s..." % (got_ids[:3], new_ids[:3]))
        LF.ensure_columns(cur)
        LF.apply(cur, labels)
        if cur.execute("SELECT COUNT(*) FROM fuel_economy").fetchone()[0] != n0 + inn - rm or \
                cur.execute("SELECT COUNT(*) FROM vehicles").fetchone()[0] != fleet or V9.bare_count(cur) != BARE_FROZEN:
            raise RuntimeError("line count, fleet count or bare rows are off")
        open_lines = cur.execute("SELECT COUNT(*) FROM fuel_economy WHERE epa_ids IS NULL OR epa_plain IS NULL "
                                 "OR epa_ids = ''").fetchone()[0]
        if open_lines:
            raise RuntimeError("%d lines are unassessed or without an EPA record after the write" % open_lines)
        cur.execute("COMMIT")
    except Exception:
        cur.execute("ROLLBACK")
        con.close()
        raise
    con.close()
    say("WRITTEN: %d rows (%d lines removed, %d added, %d yearly costs changed); %d lines labelled or flagged; "
        "fuel-economy lines %d -> %d; fleet %d; bare rows %d" % (rows, rm, inn, nc, len(labels), n0, n0 + inn - rm,
                                                                 fleet, BARE_FROZEN))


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
