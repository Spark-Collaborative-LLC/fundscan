#!/usr/bin/env python3
"""
scan.py -- apply a profile to cached 990-PF filings and rank the funders.

Runs entirely from ./cache. No network, no API key, fully deterministic:
the same cache and the same profile always produce the same numbers.

Outputs land in  out/<profile_name>/  :

    grants_all.csv        every grant extracted, with signals and categories
    grants_local.csv      only grants to recipients in your local cities
    foundations.csv       one row per foundation, scored and ranked
    category_hits.csv     grants matching a category -- REVIEW THESE BY HAND
    top_recipients.csv    who receives the most money, and from how many
    data_quality.csv      every filing, with its reconciliation result
    run_summary.json      machine-readable results, read by verify.py
    report.txt            readable summary including all caveats

Every grant row carries the foundation's EIN and the filing's object_id,
so any number in any report is one URL away from the source document:

    https://projects.propublica.org/nonprofits/organizations/{EIN}/{OBJECT_ID}/full
"""

import argparse
import csv
import json
import os
import re
import sys
from collections import defaultdict

if __package__ in (None, ""):
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from fundscan import irs, profile as profile_mod
else:
    from . import irs, profile as profile_mod


SOURCE_URL = ("https://projects.propublica.org/nonprofits/organizations"
              "/%s/%s/full")

# A filing whose extracted grant total differs from its own declared
# Part XV total by more than this fraction is suspect.
RECONCILE_TOLERANCE = 0.02


# ==========================================================================
# Term matching
# ==========================================================================
_RX_CACHE = {}


def _rx(term):
    """Whole-word matcher. A trailing * means prefix match."""
    if term in _RX_CACHE:
        return _RX_CACHE[term]
    prefix = term.endswith("*")
    core = term[:-1] if prefix else term
    pat = r"(?<![a-z0-9])" + re.escape(core).replace(r"\ ", r"[\s\-]+")
    pat += r"[a-z]*" if prefix else r"(?![a-z0-9])"
    rx = re.compile(pat, re.IGNORECASE)
    _RX_CACHE[term] = rx
    return rx


def hits(text, terms):
    t = (text or "").lower().replace("’", "'")
    return [w for w in terms if _rx(w).search(t)]


def money(s):
    try:
        return float(re.sub(r"[^0-9.\-]", "", str(s)) or 0)
    except ValueError:
        return 0.0


# ==========================================================================
# Applying the profile
# ==========================================================================
def field_for(grant, match_on):
    if match_on == "recipient":
        return grant.get("recipient", "")
    if match_on == "purpose":
        return grant.get("purpose", "")
    return "%s %s" % (grant.get("recipient", ""), grant.get("purpose", ""))


def apply_signals(grant, signals):
    """Returns {signal_name: [matched terms]} for signals that fired."""
    fired = {}
    for s in signals:
        text = field_for(grant, (s.get("match_on") or "both").lower())
        inc = hits(text, s.get("include") or [])
        if not inc:
            continue
        if hits(text, s.get("exclude") or []):
            continue          # the false-positive guard
        fired[s["name"]] = inc
    return fired


def is_local(grant, cities, states):
    if not cities and not states:
        return True
    blob = ("%s %s" % (grant.get("address", ""),
                       grant.get("recipient", ""))).upper()
    if cities and any(c.upper() in blob for c in cities):
        return True
    if states:
        for st in states:
            if re.search(r"(?<![A-Z])%s(?![A-Z])" % re.escape(st.upper()), blob):
                return True
    return False


def apply_categories(fired, local, categories):
    out = []
    for c in categories:
        req = c.get("requires") or []
        forb = c.get("forbids") or []
        if any(r not in fired for r in req):
            continue
        if any(f in fired for f in forb):
            continue
        if c.get("local_only") and not local:
            continue
        out.append(c["name"])
    return out


# ==========================================================================
# Candidate list
# ==========================================================================
def load_candidates(prof, root, cache_dir):
    f = prof.get("funders") or {}
    cf = (f.get("candidates_file") or "").strip()
    if cf:
        path = cf if os.path.isabs(cf) else os.path.join(root, cf)
        if not os.path.exists(path):
            sys.exit("candidates_file not found: %s" % path)
        with open(path, newline="", encoding="utf-8") as fh:
            rows = list(csv.DictReader(fh))
        out = []
        for r in rows:
            low = {k.lower().strip(): (v or "").strip() for k, v in r.items()}
            ein = low.get("ein", "")
            if not ein:
                continue
            out.append({"ein": ein, "name": low.get("name", ""),
                        "assets": money(low.get("assets", "")),
                        "city": low.get("city", ""),
                        "state": low.get("state", "")})
        return out, "candidates_file: %s" % cf

    geo = prof.get("geography") or {}
    cands = irs.discover_foundations(
        geo.get("funder_states") or [],
        f.get("assets_min") or 0, f.get("assets_max") or 0,
        cache_dir, offline=True)
    return cands, "auto-discovered from cache"


# ==========================================================================
# Main
# ==========================================================================
class NotApproved(Exception):
    """The profile has not been signed off by a person."""


def run(profile_path, cache_dir="cache", outroot="out", force=False):
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    prof = profile_mod.load(profile_path)

    # The approval gate.
    #
    # A scan is only as good as the question behind it, and a
    # half-specified question produces a confident, well-formatted, wrong
    # answer. Asking Claude to "check the profile first" is an instruction,
    # and instructions get skipped. This is code, so it doesn't.
    if not force and not profile_mod.is_approved(prof):
        raise NotApproved(
            profile_mod.preflight(prof)
            + "\n\nThis profile has not been approved, so nothing was run.\n"
              "Read the preflight above with whoever is asking the question.\n"
              "When it describes what they actually meant, approve it in\n"
              "Terminal and run again:\n"
              "    python3 -m fundscan.approve %s" % profile_path)

    signals = prof["_signals"]
    cats = prof["_categories"]
    geo = prof.get("geography") or {}
    fset = prof.get("funders") or {}
    rank = prof.get("ranking") or {}
    outcfg = prof.get("output") or {}

    cities = geo.get("recipient_cities") or []
    rstates = geo.get("recipient_states") or []
    years = set(fset.get("filing_years") or [])
    excluded = {str(k).strip(): str(v) for k, v in
                (fset.get("exclude") or {}).items()}
    ceiling = money(rank.get("grant_ceiling") or 0)
    weights = rank.get("weights") or {}
    min_grants = int(outcfg.get("min_grants_to_rank") or 1)
    top_n = int(outcfg.get("top_n") or 25)

    outdir = os.path.join(outroot, prof["profile_name"])
    os.makedirs(outdir, exist_ok=True)

    all_cands, cand_source = load_candidates(prof, root, cache_dir)
    if not all_cands:
        sys.exit(
            "No candidate foundations found.\n"
            "The cache has probably not been built yet. Run the fetch step:\n"
            "    python3 -m fundscan.irs fetch %s" % profile_path)

    if not (fset.get("candidates_file") or "").strip():
        age = irs.bmf_age_days(geo.get("funder_states") or [], cache_dir)
        if age is not None and age >= irs.MAX_AGE_DAYS:
            print("NOTE: the saved IRS list of foundations is %d days old. "
                  "New foundations and filings since then are missing.\n"
                  "      Refresh it with:  python3 -m fundscan.irs fetch %s\n"
                  % (age, profile_path))

    index_years = sorted({y + off for y in years for off in (0, 1, 2, 3)})

    # Build the index from the FULL candidate list, before exclusions.
    #
    # The index cache is keyed on a fingerprint of the EIN set it was built
    # from, so that a partial run can never starve a later full one. That
    # protection cuts both ways: dropping an excluded foundation here would
    # change the fingerprint, miss the cache, and -- offline -- silently
    # return an empty index that looks exactly like "this funder gave
    # nothing". Exclusion is an analysis decision, so it belongs after the
    # data is assembled, not before.
    idx = irs.build_index([c["ein"] for c in all_cands],
                          [str(y) for y in index_years],
                          cache_dir, offline=True)

    cands = [c for c in all_cands if str(c["ein"]).strip() not in excluded]
    if not cands:
        sys.exit("Every candidate foundation was excluded by funders.exclude.")

    grant_rows = []
    fnd_rows = []
    quality = []
    no_grant_funders = []
    missing_filings = 0

    for c in cands:
        ein_raw = str(c["ein"]).strip()
        key = str(int(ein_raw)) if ein_raw.isdigit() else ein_raw
        available = idx.get(key, [])

        seen_years, fgrants, assets_seen = set(), [], money(c.get("assets"))
        filings_read = 0

        for period, oid in available:
            filing = irs.get_filing(oid, cache_dir, offline=True)
            if not filing.get("ok"):
                missing_filings += 1
                continue

            ty = filing.get("tax_year") or (period[:4] if period else "")
            if years and (not ty.isdigit() or int(ty) not in years):
                continue

            filings_read += 1
            seen_years.add(ty)
            if money(filing.get("assets_eoy")):
                assets_seen = money(filing.get("assets_eoy"))

            paid = [g for g in filing["grants"] if g["approved_future"] == "N"]
            extracted = sum(money(g["amount"]) for g in paid)
            declared = money(filing.get("declared_total_paid"))
            if declared > 0:
                delta = abs(extracted - declared) / declared
                verdict = "OK" if delta <= RECONCILE_TOLERANCE else "MISMATCH"
            else:
                delta = 0.0
                verdict = "NO_DECLARED_TOTAL"

            quality.append({
                "foundation_ein": ein_raw,
                "foundation": c["name"] or filing.get("filer_name", ""),
                "tax_year": ty,
                "object_id": oid,
                "grants_extracted": len(paid),
                "sum_extracted": round(extracted, 2),
                "declared_part_xv": round(declared, 2),
                "delta_pct": round(delta * 100, 2),
                "reconciliation": verdict,
                "source_url": SOURCE_URL % (ein_raw, oid),
            })

            for g in paid:
                amt = money(g["amount"])
                fired = apply_signals(g, signals)
                local = is_local(g, cities, rstates)
                matched = apply_categories(fired, local, cats)
                row = {
                    "foundation_ein": ein_raw,
                    "foundation": c["name"] or filing.get("filer_name", ""),
                    "foundation_assets": int(assets_seen),
                    "tax_year": ty,
                    "recipient": g["recipient"],
                    "recipient_address": g["address"],
                    "amount": amt,
                    "purpose": g["purpose"],
                    "recipient_status": g["recipient_status"],
                    "local_recipient": "Y" if local else "",
                    "signals": "|".join(sorted(fired)),
                    "matched_terms": "; ".join(
                        "%s:%s" % (k, ",".join(v)) for k, v in sorted(fired.items())),
                    "categories": "|".join(matched),
                    "object_id": oid,
                    "source_url": SOURCE_URL % (ein_raw, oid),
                }
                grant_rows.append(row)
                fgrants.append(row)

        if filings_read == 0:
            continue

        if not fgrants:
            no_grant_funders.append({
                "ein": ein_raw, "name": c["name"],
                "assets": int(assets_seen), "filings_read": filings_read,
            })

        # ---- score the foundation ----------------------------------
        amounts = sorted(g["amount"] for g in fgrants if g["amount"] > 0)
        in_scale = [a for a in amounts if not ceiling or a <= ceiling]
        newest = max(seen_years) if seen_years else ""

        sig_counts = defaultdict(int)
        sig_recent = defaultdict(int)
        for g in fgrants:
            for s in (g["signals"].split("|") if g["signals"] else []):
                sig_counts[s] += 1
                if g["tax_year"] == newest:
                    sig_recent[s] += 1

        counted = sig_recent if rank.get("require_recent") else sig_counts
        score = sum(int(weights.get(s, 1)) * min(n, 10)
                    for s, n in counted.items())

        cat_counts = defaultdict(int)
        for g in fgrants:
            for cn in (g["categories"].split("|") if g["categories"] else []):
                cat_counts[cn] += 1

        row = {
            "ein": ein_raw,
            "foundation": c["name"],
            "assets": int(assets_seen),
            "city": c.get("city", ""),
            "state": c.get("state", ""),
            "filings_read": filings_read,
            "tax_years": ",".join(sorted(seen_years)),
            "total_grants": len(fgrants),
            "total_paid": int(sum(amounts)),
            "median_grant": int(amounts[len(amounts) // 2]) if amounts else 0,
            "pct_at_or_below_ceiling": (
                round(100.0 * len(in_scale) / len(amounts), 1)
                if amounts and ceiling else ""),
            "score": score,
            "too_thin_to_rank": "Y" if len(fgrants) < min_grants else "",
            "source_url": SOURCE_URL % (ein_raw, available[0][1]) if available else "",
        }
        for s in signals:
            row["sig_" + s["name"]] = sig_counts.get(s["name"], 0)
            row["recent_" + s["name"]] = sig_recent.get(s["name"], 0)
        for cat in cats:
            row["cat_" + cat["name"]] = cat_counts.get(cat["name"], 0)
        fnd_rows.append(row)

    fnd_rows.sort(key=lambda r: (-r["score"], -r["total_grants"]))

    # ---- recipients -------------------------------------------------
    recip = defaultdict(lambda: {"total": 0.0, "n": 0, "funders": set(),
                                 "years": set(), "cats": set()})
    for g in grant_rows:
        k = g["recipient"].strip().upper()
        if not k:
            continue
        r = recip[k]
        r["total"] += g["amount"]
        r["n"] += 1
        r["funders"].add(g["foundation"])
        r["years"].add(g["tax_year"])
        for cn in (g["categories"].split("|") if g["categories"] else []):
            r["cats"].add(cn)
    recip_rows = sorted(
        ({"recipient": k, "total_received": int(v["total"]), "grants": v["n"],
          "distinct_funders": len(v["funders"]),
          "years": ",".join(sorted(v["years"])),
          "categories": "|".join(sorted(v["cats"]))}
         for k, v in recip.items()),
        key=lambda r: -r["total_received"])

    # ---- write ------------------------------------------------------
    def write(fname, rows, cols=None):
        path = os.path.join(outdir, fname)
        if not rows:
            with open(path, "w", encoding="utf-8") as fh:
                fh.write("")
            return path
        cols = cols or list(rows[0].keys())
        with open(path, "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=cols, extrasaction="ignore")
            w.writeheader()
            w.writerows(rows)
        return path

    cat_hits = [g for g in grant_rows if g["categories"]]
    write("grants_all.csv", grant_rows)
    write("grants_local.csv", [g for g in grant_rows if g["local_recipient"]])
    write("foundations.csv", fnd_rows)
    write("category_hits.csv", cat_hits)
    write("top_recipients.csv", recip_rows[:300])
    write("data_quality.csv", quality)

    mismatches = [q for q in quality if q["reconciliation"] == "MISMATCH"]
    latest_year = max((q["tax_year"] for q in quality if q["tax_year"]),
                      default="")

    summary = {
        "profile": prof["profile_name"],
        "profile_path": prof["_path"],
        "research_question": prof["research_question"],
        "candidate_source": cand_source,
        "foundations_considered": len(cands),
        "foundations_with_data": len(fnd_rows),
        "foundations_excluded": len(excluded),
        "filings_read": len(quality),
        "filings_missing_from_cache": missing_filings,
        "grants_extracted": len(grant_rows),
        "grants_local": sum(1 for g in grant_rows if g["local_recipient"]),
        "category_hits": len(cat_hits),
        "category_hit_counts": {
            c["name"]: sum(1 for g in grant_rows if c["name"] in g["categories"].split("|"))
            for c in cats},
        "signal_hit_counts": {
            s["name"]: sum(1 for g in grant_rows if s["name"] in g["signals"].split("|"))
            for s in signals},
        "reconciliation_mismatches": len(mismatches),
        "reconciliation_checked": sum(
            1 for q in quality if q["reconciliation"] != "NO_DECLARED_TOTAL"),
        "funders_reporting_no_grants": no_grant_funders,
        "latest_tax_year_in_data": latest_year,
        "tax_years_requested": sorted(years),
        "profile_warnings": prof.get("_warnings", []),
        "outdir": os.path.abspath(outdir),
    }
    with open(os.path.join(outdir, "run_summary.json"), "w", encoding="utf-8") as fh:
        json.dump(summary, fh, indent=2)

    _write_report(os.path.join(outdir, "report.txt"), prof, summary,
                  fnd_rows, recip_rows, cat_hits, mismatches,
                  no_grant_funders, top_n)
    return summary


def _write_report(path, prof, s, fnd, recip, cat_hits, mismatches,
                  no_grants, top_n):
    L = []
    add = L.append
    bar = "=" * 74

    add(bar)
    add("FUNDER SCAN -- %s" % prof["profile_name"])
    add(bar)
    add("")
    add("QUESTION")
    add("  %s" % prof["research_question"])
    if prof.get("prepared_by"):
        add("  Prepared by %s  %s"
            % (prof["prepared_by"], prof.get("prepared_date", "")))
    add("")
    add(profile_mod.describe(prof))
    add("")

    add(bar)
    add("WHAT WAS READ")
    add(bar)
    add("  Foundations considered      %d  (%s)"
        % (s["foundations_considered"], s["candidate_source"]))
    add("  Foundations with usable data %d" % s["foundations_with_data"])
    add("  Foundations excluded by you  %d" % s["foundations_excluded"])
    add("  Filings read                 %d" % s["filings_read"])
    add("  Grants extracted             %d" % s["grants_extracted"])
    add("  Grants to local recipients   %d" % s["grants_local"])
    add("")

    add("  Signal hits:")
    for k, v in sorted(s["signal_hit_counts"].items(), key=lambda x: -x[1]):
        add("    %-28s %6d" % (k, v))
    add("")
    add("  Category hits:")
    for k, v in sorted(s["category_hit_counts"].items(), key=lambda x: -x[1]):
        add("    %-28s %6d" % (k, v))
    add("")

    add(bar)
    add("HOW FAR TO TRUST THIS")
    add(bar)
    add("")
    add("  Newest tax year present in the data: %s"
        % (s["latest_tax_year_in_data"] or "none"))
    add("  IRS filings become public 12-24 months after the tax year ends.")
    add("  Nothing in this report can speak to what a funder is doing today;")
    add("  it describes what they did through %s."
        % (s["latest_tax_year_in_data"] or "the years shown"))
    add("")
    add("  Total reconciliation: %d of %d filings checked against their own"
        % (s["reconciliation_checked"] - len(mismatches),
           s["reconciliation_checked"]))
    add("  Part XV declared total agreed within 2%.")
    if mismatches:
        add("")
        add("  %d FILINGS DID NOT RECONCILE -- treat their numbers as suspect:"
            % len(mismatches))
        for m in mismatches[:15]:
            add("    %-40s %s  extracted $%s vs declared $%s (%.1f%% off)"
                % (m["foundation"][:40], m["tax_year"],
                   format(int(m["sum_extracted"]), ","),
                   format(int(m["declared_part_xv"]), ","), m["delta_pct"]))
        if len(mismatches) > 15:
            add("    ... and %d more, see data_quality.csv"
                % (len(mismatches) - 15))
    add("")

    if no_grants:
        add("  %d FOUNDATIONS FILED BUT REPORTED NO GRANTS." % len(no_grants))
        add("  This is normal for a dormant foundation and unusual for a large")
        add("  one. Any of these holding real assets deserves a manual look")
        add("  before you conclude they don't give:")
        for n in sorted(no_grants, key=lambda x: -x["assets"])[:15]:
            add("    %-46s $%s"
                % (n["name"][:46], format(n["assets"], ",")))
        add("")

    if s["filings_missing_from_cache"]:
        add("  %d filings listed in the IRS index were not in the local cache."
            % s["filings_missing_from_cache"])
        add("  Usually they are too recent for the public mirror. Re-run the")
        add("  fetch step later to pick them up.")
        add("")

    for w in s.get("profile_warnings", []):
        add("  NOTE: %s" % w)
    if s.get("profile_warnings"):
        add("")

    add(bar)
    add("TOP FOUNDATIONS")
    add(bar)
    add("  Ranked by weighted signal hits. This ranking reflects what a")
    add("  foundation has funded before -- it is not a prediction that they")
    add("  will say yes.")
    add("")
    for i, r in enumerate(fnd[:top_n], 1):
        flag = "  [too few grants to be a pattern]" if r["too_thin_to_rank"] else ""
        add("%3d. %-44s  score %d%s" % (i, r["foundation"][:44], r["score"], flag))
        add("     EIN %-11s assets $%-14s %d grants, median $%s"
            % (r["ein"], format(r["assets"], ","), r["total_grants"],
               format(r["median_grant"], ",")))
        sig = ", ".join("%s=%d" % (k[4:], v) for k, v in r.items()
                        if k.startswith("sig_") and v)
        if sig:
            add("     signals: %s" % sig)
        cat = ", ".join("%s=%d" % (k[4:], v) for k, v in r.items()
                        if k.startswith("cat_") and v)
        if cat:
            add("     categories: %s" % cat)
        add("     %s" % r["source_url"])
        add("")

    add(bar)
    add("CATEGORY HITS -- READ THESE BEFORE QUOTING THEM")
    add(bar)
    add("  Keyword matching finds candidates, not conclusions. Each hit below")
    add("  shows the grant purpose in full so you can see for yourself whether")
    add("  it means what the category name claims. Expect some to be wrong.")
    add("")
    by_cat = defaultdict(list)
    for g in cat_hits:
        for cn in g["categories"].split("|"):
            by_cat[cn].append(g)
    for cn, gs in sorted(by_cat.items(), key=lambda x: -len(x[1])):
        add("  %s  (%d)" % (cn, len(gs)))
        for g in sorted(gs, key=lambda x: -x["amount"])[:20]:
            add("    $%-11s %s  %s"
                % (format(int(g["amount"]), ","), g["tax_year"],
                   g["recipient"][:52]))
            add("        from: %s" % g["foundation"][:60])
            if g["purpose"]:
                add("        for : %s" % g["purpose"][:100])
            add("        %s" % g["source_url"])
        if len(gs) > 20:
            add("    ... and %d more, see category_hits.csv" % (len(gs) - 20))
        add("")

    add(bar)
    add("MOST-FUNDED RECIPIENTS")
    add(bar)
    for r in recip[:30]:
        add("  $%-12s %-46s %d grants / %d funders"
            % (format(r["total_received"], ","), r["recipient"][:46],
               r["grants"], r["distinct_funders"]))
    add("")

    add(bar)
    add("VERIFY ANY NUMBER HERE")
    add(bar)
    add("  Every row in every CSV carries the foundation's EIN and the")
    add("  filing's object_id. Open the source document at:")
    add("    https://projects.propublica.org/nonprofits/organizations/{EIN}/{OBJECT_ID}/full")
    add("")
    add("  Source: IRS Form 990-PF e-file records, retrieved from the IRS")
    add("  filing index and the GivingTuesday public IRS data mirror.")
    add("")

    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(L))


def main():
    ap = argparse.ArgumentParser(
        description="Scan cached 990-PF filings against a funder profile.")
    ap.add_argument("profile")
    ap.add_argument("--cache", default="cache")
    ap.add_argument("--out", default="out")
    ap.add_argument("--dry-run", action="store_true",
                    help="Print the preflight -- what will be searched, in "
                         "plain English -- and stop without touching data.")
    ap.add_argument("--force", action="store_true",
                    help="Run even though the profile is unapproved. Only "
                         "for testing the tool itself, never for research "
                         "anyone will act on.")
    args = ap.parse_args()

    if args.dry_run:
        try:
            prof = profile_mod.load(args.profile)
        except profile_mod.ProfileError as e:
            sys.exit("\nPROFILE NOT USABLE\n\n%s" % e)
        print(profile_mod.preflight(prof))
        return

    try:
        s = run(args.profile, args.cache, args.out, force=args.force)
    except profile_mod.ProfileError as e:
        sys.exit("\nPROFILE NOT USABLE\n\n%s" % e)
    except NotApproved as e:
        sys.exit("\n%s" % e)

    print("\n%s" % ("=" * 60))
    print("Read %d filings from %d foundations, extracted %d grants."
          % (s["filings_read"], s["foundations_with_data"],
             s["grants_extracted"]))
    print("Category hits: %s"
          % ", ".join("%s=%d" % kv for kv in s["category_hit_counts"].items()))
    if s["reconciliation_mismatches"]:
        print("WARNING: %d filings failed total reconciliation."
              % s["reconciliation_mismatches"])
    if s["funders_reporting_no_grants"]:
        print("NOTE: %d foundations filed but reported no grants."
              % len(s["funders_reporting_no_grants"]))
    print("Newest tax year in data: %s" % s["latest_tax_year_in_data"])
    print("\nWritten to %s" % s["outdir"])
    print("Read report.txt first.")


if __name__ == "__main__":
    main()
