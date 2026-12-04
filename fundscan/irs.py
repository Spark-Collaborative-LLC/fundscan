#!/usr/bin/env python3
"""
irs.py -- retrieve and parse IRS Form 990-PF filings.

Two responsibilities, kept separate on purpose:

  FETCH    needs the internet. Downloads filing indexes and XML into
           ./cache. Run this on a machine with network access.
  PARSE    needs nothing but the cache. Deterministic, free, repeatable.

That split matters. Analysis can be re-run a hundred times against a
cache that was gathered once, and a re-run costs nothing and can't be
affected by a network hiccup halfway through.

Data sources, both anonymous HTTPS, no API key:
  Foundations  : IRS Business Master File, https://www.irs.gov/pub/irs-soi/
  Filing index : https://apps.irs.gov/pub/epostcard/990/xml/
  Filing XML   : GivingTuesday's public IRS e-file mirror on S3

Everything here is standard library.
"""

import csv
import hashlib
import io
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from xml.etree import ElementTree

IRS_INDEX = "https://apps.irs.gov/pub/epostcard/990/xml/%s/index_%s.csv"
S3_XML = ("https://gt990datalake-rawdata.s3.amazonaws.com"
          "/EfileData/XmlFiles/%s_public.xml")
PROPUBLICA = "https://projects.propublica.org/nonprofits"
PP_API = PROPUBLICA + "/api/v2"

UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")

EMPTY = "__EMPTY__"

# The IRS republishes its exempt-organization list and adds new filings to
# its yearly indexes all the time. A saved copy older than this is
# re-downloaded by the fetch step, so a nonprofit that comes back a year
# later sees foundations and filings that are new since its last search.
MAX_AGE_DAYS = 365


class NoNetwork(Exception):
    """Raised when the machine simply cannot reach the data sources."""


# ==========================================================================
# HTTP with an on-disk cache
# ==========================================================================
def cache_path(cache_dir, key):
    safe = re.sub(r"[^A-Za-z0-9_.-]", "_", key)[:180]
    return os.path.join(cache_dir, safe)


def cached(cache_dir, url):
    """Return cached text for a URL, or None if not cached."""
    cp = cache_path(cache_dir, url)
    if not os.path.exists(cp):
        return None
    with open(cp, "r", encoding="utf-8", errors="replace") as fh:
        data = fh.read()
    return None if data == EMPTY else data


def age_days(path):
    """Days since a cached file was written, or None if it doesn't exist."""
    if not os.path.exists(path):
        return None
    return (time.time() - os.path.getmtime(path)) / 86400.0


def is_stale(path, max_age_days):
    """True if the file exists and is older than max_age_days.

    max_age_days=None means "never stale"; 0 means "always stale" (used by
    --refresh).
    """
    if max_age_days is None:
        return False
    a = age_days(path)
    return a is not None and a >= max_age_days


def fetch(url, cache_dir, delay=0.5, offline=False, max_age_days=None,
          retry_empty=False):
    """Fetch a URL, caching on disk. Returns text or None.

    offline=True means never touch the network -- return whatever is in
    the cache and nothing more. That is how the analysis phase runs.

    max_age_days: a cached copy at least this old is downloaded again.
    If that download fails, the old copy is used and a warning printed,
    so a flaky connection never turns into "no data".

    retry_empty: a recorded miss is tried again (online only). Filings
    submitted recently are often not in the public mirror yet; without
    this, the first miss would be remembered forever.
    """
    cp = cache_path(cache_dir, url)
    stale_data = None
    if os.path.exists(cp):
        with open(cp, "r", encoding="utf-8", errors="replace") as fh:
            data = fh.read()
        if data == EMPTY and retry_empty and not offline:
            return _download(url, cp, delay)
        if offline or not is_stale(cp, max_age_days):
            return None if data == EMPTY else data
        stale_data = data

    if offline:
        return None

    try:
        return _download(url, cp, delay, keep_existing=stale_data is not None)
    except NoNetwork as e:
        if stale_data is None:
            raise
        sys.stderr.write(
            "   could not refresh %s (%s); using the copy saved %d days ago\n"
            % (url, e, int(age_days(cp))))
        return None if stale_data == EMPTY else stale_data


def _download(url, cp, delay, keep_existing=False):
    """Download url into cache file cp. Returns text or None.

    A permanent miss (403/404/410) is recorded as EMPTY so it is never
    asked again -- unless keep_existing is set, which a refresh uses so a
    temporary 404 can't wipe out a good saved copy.
    """
    req = urllib.request.Request(url, headers={
        "User-Agent": UA,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
    })
    last_err = None
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=90) as resp:
                text = resp.read().decode("utf-8", errors="replace")
            if keep_existing and not text.strip():
                raise NoNetwork("server returned an empty file")
            with open(cp, "w", encoding="utf-8") as fh:
                fh.write(text if text.strip() else EMPTY)
            time.sleep(delay)
            return text if text.strip() else None
        except urllib.error.HTTPError as e:
            if e.code in (403, 404, 410):
                if keep_existing:
                    raise NoNetwork("HTTP %d" % e.code)
                # Permanent. Record the miss so we never ask again.
                with open(cp, "w", encoding="utf-8") as fh:
                    fh.write(EMPTY)
                return None
            last_err = e
            time.sleep((attempt + 1) * 4)
        except NoNetwork:
            raise
        except Exception as e:
            last_err = e
            time.sleep((attempt + 1) * 4)
    raise NoNetwork(str(last_err))


def check_network(cache_dir, delay=0.2):
    """Confirm the data sources are reachable. Returns (ok, message)."""
    probe = IRS_INDEX % (2023, 2023)
    req = urllib.request.Request(probe, headers={"User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=25) as resp:
            resp.read(64)
        return True, "IRS filing index is reachable."
    except Exception as e:
        return False, (
            "Cannot reach the IRS filing index (%s: %s).\n"
            "\n"
            "This machine has no route to the data sources, so no NEW "
            "filings can be downloaded. Analysis of already-cached filings "
            "still works normally.\n"
            "\n"
            "To gather new data, run the fetch step on your Mac. Open "
            "Terminal and run:\n"
            "\n"
            "    cd \"%s\"\n"
            "    python3 -m fundscan.irs fetch profiles/<your-profile>.yaml\n"
            "\n"
            "That fills ./cache, after which the analysis will run anywhere."
            % (type(e).__name__, e, os.path.dirname(os.path.abspath(cache_dir))))


# ==========================================================================
# Discovering candidate foundations
# ==========================================================================
IRS_BMF = "https://www.irs.gov/pub/irs-soi/eo_%s.csv"

# BMF FOUNDATION codes that mean "private foundation":
#   02 private operating foundation exempt from excise tax
#   03 private operating foundation (other)
#   04 private non-operating foundation  <- most grantmakers
PF_CODES = {"02", "03", "04"}

# Asset amounts below this in the BMF are placeholders, not real figures.
BMF_PLACEHOLDER_ASSETS = 1000


def parse_bmf(text, assets_min=0, assets_max=0):
    """Pick private foundations out of an IRS Business Master File extract.

    Returns a list of dicts: ein, name, city, state, assets.

    A row counts as a private foundation if its FOUNDATION code is 02/03/04
    or its PF_FILING_REQ_CD is 1 (it is required to file a 990-PF).
    Rows with no reported assets are KEPT -- the scan re-reads assets from
    the filing itself, and dropping them here would hide foundations whose
    BMF record is merely incomplete.
    """
    out, seen = [], set()
    if not text:
        return out
    rdr = csv.reader(io.StringIO(text.lstrip("\ufeff")))
    idx = None
    for rec in rdr:
        if idx is None:
            idx = {c.strip().upper(): i for i, c in enumerate(rec)}
            if "EIN" not in idx:
                return out
            continue

        def col(name):
            i = idx.get(name)
            return rec[i].strip() if i is not None and i < len(rec) else ""

        found = col("FOUNDATION").zfill(2) if col("FOUNDATION") else ""
        if found not in PF_CODES and col("PF_FILING_REQ_CD") != "1":
            continue
        try:
            ein = str(int(col("EIN")))
        except ValueError:
            continue
        if ein in seen:
            continue
        seen.add(ein)
        try:
            assets = float(col("ASSET_AMT") or 0)
        except ValueError:
            assets = 0.0
        if 0 < assets < BMF_PLACEHOLDER_ASSETS:
            # The BMF carries placeholder amounts like $1 for some large
            # trusts (H.A. & Mary K. Chapman Charitable Trust shows $1).
            # Treat them as unknown so the filing's own figure decides.
            assets = 0.0
        if assets and assets_min and assets < assets_min:
            continue
        if assets and assets_max and assets > assets_max:
            continue
        out.append({"ein": ein, "name": col("NAME"), "city": col("CITY"),
                    "state": col("STATE"), "assets": assets})
    return out


def discover_foundations(states, assets_min, assets_max, cache_dir,
                         delay=0.5, offline=False, max_age_days=None):
    """Find private foundations in the given states within an asset range.

    Source: the IRS Exempt Organizations Business Master File, one CSV per
    state (https://www.irs.gov/pub/irs-soi/eo_XX.csv). It lists every
    exempt organization the IRS recognises, with a code that identifies
    private foundations.

    (An earlier version used ProPublica's search API with an NTEE filter.
    That filter value was invalid and the API answered HTTP 500, so the
    discovery step never worked live. The BMF is the IRS's own list and
    needs no API.)

    The asset figure is indicative only. The scan re-reads assets from
    the actual filing, and that number is the one reported.
    """
    out, seen = [], set()
    for st in states:
        body = fetch(IRS_BMF % st.strip().lower(), cache_dir, delay,
                     offline=offline, max_age_days=max_age_days)
        for c in parse_bmf(body, assets_min, assets_max):
            if c["ein"] not in seen:
                seen.add(c["ein"])
                out.append(c)
    return out


def bmf_age_days(states, cache_dir):
    """Age in days of the oldest saved IRS list among these states.

    None if no list is saved for any of them.
    """
    ages = [age_days(cache_path(cache_dir, IRS_BMF % st.strip().lower()))
            for st in states]
    ages = [a for a in ages if a is not None]
    return max(ages) if ages else None


# ==========================================================================
# Filing index
# ==========================================================================
def _index_is_final(cp, yr):
    """An index year is final once it was saved after that year ended.

    The IRS index for year Y lists returns submitted during Y, so a copy
    saved in Y+1 or later already holds everything and never needs a
    re-download, however old it is.
    """
    try:
        saved_year = time.localtime(os.path.getmtime(cp)).tm_year
        return saved_year > int(yr)
    except (OSError, ValueError):
        return False


def build_index(eins, index_years, cache_dir, delay=0.5, offline=False,
                max_age_days=None):
    """Stream IRS index CSVs, keeping only 990-PF rows for our EINs.

    Returns {ein: [(tax_period, object_id), ...]} newest first.
    """
    want = {str(int(e)) for e in eins if str(e).strip().isdigit()}
    found = {}

    # The cached index contains only rows matching THIS set of EINs, so
    # the set must be part of the cache key. Without this, an index built
    # during a small test run silently starves the full run afterwards --
    # a bug that cost real time the first time around.
    fingerprint = hashlib.md5(
        ",".join(sorted(want)).encode("utf-8")).hexdigest()[:10]

    for yr in index_years:
        cp = cache_path(cache_dir, "irsindex_%s_%s.json" % (yr, fingerprint))
        refresh = (not offline and is_stale(cp, max_age_days)
                   and not _index_is_final(cp, yr))
        if os.path.exists(cp) and not refresh:
            with open(cp, encoding="utf-8") as fh:
                rows = json.load(fh)
            print("   index %s: %d matching 990-PF filings (cached)"
                  % (yr, len(rows)))
        elif offline:
            print("   index %s: not cached, and running offline -- skipped" % yr)
            rows = []
        else:
            url = IRS_INDEX % (yr, yr)
            print("   index %s: streaming (large file, please wait)..." % yr)
            rows = []
            try:
                req = urllib.request.Request(url, headers={"User-Agent": UA})
                with urllib.request.urlopen(req, timeout=300) as resp:
                    buf = io.TextIOWrapper(resp, encoding="utf-8",
                                           errors="replace", newline="")
                    idx, seen_header = {}, False
                    for rec in csv.reader(buf):
                        if not seen_header:
                            hdr = [c.strip().upper().lstrip("﻿") for c in rec]
                            idx = {c: i for i, c in enumerate(hdr)}
                            seen_header = True
                            missing = [c for c in ("EIN", "RETURN_TYPE",
                                                   "TAX_PERIOD", "OBJECT_ID")
                                       if c not in idx]
                            if missing:
                                sys.stderr.write(
                                    "   index %s: missing columns %s\n"
                                    % (yr, missing))
                                break
                            continue
                        try:
                            ein = str(int(rec[idx["EIN"]]))
                        except (ValueError, IndexError):
                            continue
                        if ein not in want:
                            continue
                        if "990PF" not in rec[idx["RETURN_TYPE"]].upper().replace("-", ""):
                            continue
                        rows.append([
                            ein,
                            rec[idx["TAX_PERIOD"]],
                            rec[idx["OBJECT_ID"]],
                            rec[idx["SUB_DATE"]] if "SUB_DATE" in idx else "",
                        ])
                print("   index %s: %d matching 990-PF filings" % (yr, len(rows)))
            except Exception as e:
                sys.stderr.write("   index %s FAILED: %s\n" % (yr, e))
                rows = None
            if rows is None and os.path.exists(cp):
                # A failed refresh keeps the copy we already had.
                with open(cp, encoding="utf-8") as fh:
                    rows = json.load(fh)
                print("   index %s: kept the saved copy (%d filings)"
                      % (yr, len(rows)))
            else:
                rows = rows or []
                with open(cp, "w", encoding="utf-8") as fh:
                    json.dump(rows, fh)
            time.sleep(delay)

        for ein, period, oid, sub in rows:
            found.setdefault(ein, []).append((period, oid, sub))

    # One filing per tax period; the latest submission wins, so that an
    # amended return supersedes the original rather than double-counting.
    for ein, lst in found.items():
        best = {}
        for period, oid, sub in lst:
            if period not in best or sub > best[period][1]:
                best[period] = (oid, sub)
        found[ein] = sorted(((p, o) for p, (o, s) in best.items()), reverse=True)
    return found


# ==========================================================================
# Parsing 990-PF XML
# ==========================================================================
def localname(tag):
    """Strip the XML namespace. Form versions vary; local names don't."""
    return tag.split("}")[-1] if "}" in tag else tag


def text_of(elem, *names):
    for node in elem.iter():
        if localname(node.tag) in names and node.text and node.text.strip():
            return node.text.strip()
    return ""


def address_of(elem):
    parts = []
    for node in elem.iter():
        if localname(node.tag) in (
                "AddressLine1Txt", "AddressLine2Txt", "CityNm",
                "StateAbbreviationCd", "ZIPCd", "ProvinceOrStateNm",
                "CountryCd", "ForeignPostalCd"):
            if node.text and node.text.strip():
                parts.append(node.text.strip())
    return ", ".join(parts)


# Match the parent group name EXACTLY. Loose matching double-counts money
# merely APPROVED for future payment as money actually PAID, which inflates
# every total in the report.
PAID_GROUPS = {"GrantOrContributionPdDurYrGrp", "GrantOrContriPdDurYrGrp"}
FUTURE_GROUPS = {"GrantOrContributionApprovedForFutGrp",
                 "GrantOrContributionApprvFutPmtGrp",
                 "GrantOrContriApprvFutPmtGrp"}


def recipient_name(node):
    line1 = text_of(node, "BusinessNameLine1Txt", "BusinessNameLine1")
    line2 = text_of(node, "BusinessNameLine2Txt", "BusinessNameLine2")
    name = " ".join(p for p in (line1, line2) if p).strip()
    if not name:
        name = text_of(node, "RecipientPersonNm", "PersonNm", "RecipientNameTxt")
    return name


def parse_filing(xml_text):
    """Parse one 990-PF. Returns a dict with metadata and grants.

    The declared_total is Part XV's own figure for total grants paid.
    Comparing it against the sum of the grants we extracted is the single
    most valuable check in this whole tool -- it catches parsing failures
    that would otherwise look like clean, plausible, wrong data.
    """
    try:
        root = ElementTree.fromstring(xml_text)
    except Exception as e:
        return {"ok": False, "error": "XML would not parse: %s" % e,
                "grants": []}

    return_type = ""
    for node in root.iter():
        if localname(node.tag) in ("ReturnTypeCd", "ReturnType") and node.text:
            return_type = node.text.strip()
            break

    declared = text_of(root, "TotalGrantOrContriPdDurYrAmt")

    # Tax year straight from the filing is authoritative; the index's
    # tax_period is a fallback.
    tax_year = ""
    end = text_of(root, "TaxPeriodEndDt", "TaxPeriodEndDate")
    if end and len(end) >= 4:
        tax_year = end[:4]
    if not tax_year:
        tax_year = text_of(root, "TaxYr", "TaxYear")
    if not tax_year:
        begin = text_of(root, "TaxPeriodBeginDt", "TaxPeriodBeginDate")
        if begin and len(begin) >= 4:
            tax_year = begin[:4]

    assets = text_of(root, "TotalAssetsEOYAmt", "FMVAssetsEOYAmt",
                     "TotalAssetsEOY")

    filer_name = ""
    for node in root.iter():
        if localname(node.tag) == "Filer":
            filer_name = recipient_name(node) or text_of(
                node, "BusinessNameLine1Txt")
            break

    grants = []
    for node in root.iter():
        ln = localname(node.tag)
        if ln in PAID_GROUPS:
            future = False
        elif ln in FUTURE_GROUPS:
            future = True
        else:
            continue
        name = recipient_name(node)
        amount = text_of(node, "Amt", "AmountTxt", "GrantOrContributionAmt")
        if not (name or amount):
            continue
        grants.append({
            "recipient": name,
            "address": address_of(node),
            "recipient_status": text_of(node, "RecipientFoundationStatusTxt",
                                        "RecipientFoundationStatusCd"),
            "purpose": text_of(node, "GrantOrContributionPurposeTxt",
                               "PurposeOfGrantTxt", "GrantOrContriPurposeTxt"),
            "amount": amount,
            "approved_future": "Y" if future else "N",
        })

    return {
        "ok": True,
        "error": "",
        "return_type": return_type or "990PF",
        "tax_year": tax_year,
        "filer_name": filer_name,
        "assets_eoy": assets,
        "declared_total_paid": declared,
        "grants": grants,
    }


def get_filing(object_id, cache_dir, delay=0.5, offline=False):
    """Fetch and parse one filing by object id."""
    xml_text = fetch(S3_XML % object_id, cache_dir, delay, offline=offline,
                     retry_empty=True)
    if not xml_text:
        return {"ok": False, "error": "not in cache" if offline
                else "not yet in the public mirror", "grants": []}
    # Newer IRS e-files begin with a UTF-8 byte-order mark, which str.lstrip()
    # does not remove. Before this was handled ~1,700 filings (most of tax
    # year 2024) were rejected as "not XML" and silently left out.
    if not xml_text.lstrip("\ufeff \t\r\n").startswith("<"):
        return {"ok": False, "error": "response was not XML", "grants": []}
    return parse_filing(xml_text)


# ==========================================================================
# CLI: the fetch phase
# ==========================================================================
def _fetch_main(profile_path, cache_dir="cache", delay=0.5, refresh=False):
    """Download everything a profile needs, so the scan can run offline."""
    from . import profile as profile_mod

    prof = profile_mod.load(profile_path)
    os.makedirs(cache_dir, exist_ok=True)

    ok, msg = check_network(cache_dir)
    print(msg)
    if not ok:
        return 2

    geo = prof.get("geography") or {}
    f = prof.get("funders") or {}

    # Saved IRS lists and indexes older than MAX_AGE_DAYS are downloaded
    # again; --refresh does it regardless of age. Filings themselves never
    # change once filed, so they are never re-downloaded.
    max_age = 0 if refresh else MAX_AGE_DAYS
    age = bmf_age_days(geo.get("funder_states") or [], cache_dir)
    if age is not None:
        if refresh:
            print("Refreshing the saved IRS data (--refresh).")
        elif age >= MAX_AGE_DAYS:
            print("The saved IRS list is %d days old -- downloading a fresh "
                  "copy." % age)
        else:
            print("The saved IRS list is %d days old; it is re-checked once "
                  "it passes %d days. Use --refresh to update it now."
                  % (age, MAX_AGE_DAYS))

    cf = (f.get("candidates_file") or "").strip()
    if cf:
        # Same candidate list the scan will use, so the index cache key
        # (built from the EIN set) matches between fetch and scan.
        from . import scan as scan_mod
        root = os.path.dirname(os.path.dirname(os.path.abspath(scan_mod.__file__)))
        cands, how = scan_mod.load_candidates(prof, root, cache_dir)
        print("\nUsing %s" % how)
    else:
        print("\nDiscovering foundations in %s (IRS Business Master File) ..."
              % ", ".join(geo.get("funder_states") or []))
        cands = discover_foundations(
            geo.get("funder_states") or [],
            f.get("assets_min") or 0,
            f.get("assets_max") or 0,
            cache_dir, delay, max_age_days=max_age)
    print("Found %d candidate foundations." % len(cands))
    if not cands:
        print("No candidates -- nothing to fetch. Check funder_states, the "
              "asset range, or candidates_file.")
        return 2

    years = f.get("filing_years") or []
    # Submission years run about a year after the tax year, and a filing
    # can be submitted late, so cast a wider net than the tax years asked for.
    index_years = sorted({y + off for y in years for off in (0, 1, 2, 3)})

    print("\nBuilding filing index ...")
    idx = build_index([c["ein"] for c in cands],
                      [str(y) for y in index_years], cache_dir, delay,
                      max_age_days=max_age)
    print("Index covers %d of %d foundations." % (len(idx), len(cands)))

    total = sum(len(v) for v in idx.values())
    print("\nDownloading %d filings (cached ones are skipped) ..." % total)
    done = 0
    for ein, filings in idx.items():
        for period, oid in filings:
            get_filing(oid, cache_dir, delay)
            done += 1
            if done % 25 == 0:
                print("   %d / %d" % (done, total))

    print("\nDone. Cache is at %s" % os.path.abspath(cache_dir))
    print("You can now run the scan on any machine:")
    print("    python3 -m fundscan.scan %s" % profile_path)
    return 0


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    flags = [a for a in sys.argv[1:] if a.startswith("--")]
    if len(args) >= 2 and args[0] == "fetch" and set(flags) <= {"--refresh"}:
        sys.exit(_fetch_main(args[1], refresh="--refresh" in flags))
    print(__doc__)
    print("usage: python3 -m fundscan.irs fetch <profile.yaml> [--refresh]")
