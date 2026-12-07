#!/usr/bin/env python3
"""
verify.py -- the test suite. This is what the TaskCompleted hook runs.

Two layers, both of which must pass:

  UNIT TESTS    Exercise the parsing and matching logic against fixtures
                built into this file. Fast, need no data, always run.
                Every test here exists because something in this family
                of failures actually happened, or would silently produce
                a wrong answer if it did.

  OUTPUT AUDIT  If a scan has been run, inspect its results for the
                failure modes that look like clean data but aren't:
                totals that don't reconcile, rows with no provenance,
                signals that never fire, categories so loose they match
                everything.

Run directly:
    python3 -m fundscan.verify              # unit tests + audit newest run
    python3 -m fundscan.verify out/jpp      # audit a specific run

Exit code 0 = everything passed. Non-zero = something is wrong, and the
message says what. The hook turns a non-zero exit into a hard block, so
a task cannot be marked complete on top of a failing suite.
"""

import glob
import json
import os
import sys

if __package__ in (None, ""):
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from fundscan import irs, scan, approve, profile as profile_mod
else:
    from . import irs, scan, approve, profile as profile_mod


# ==========================================================================
# Tiny test harness -- no pytest needed
# ==========================================================================
_RESULTS = []


def check(name, condition, detail=""):
    _RESULTS.append((name, bool(condition), detail))
    return bool(condition)


def eq(name, got, want, detail=""):
    ok = got == want
    return check(name, ok,
                 detail or ("got %r, expected %r" % (got, want) if not ok else ""))


# ==========================================================================
# Fixtures
# ==========================================================================
NS = 'xmlns="http://www.irs.gov/efile"'

FILING_XML = """<?xml version="1.0" encoding="UTF-8"?>
<Return %s returnVersion="2021v4.1">
  <ReturnHeader>
    <TaxPeriodEndDt>2022-12-31</TaxPeriodEndDt>
    <ReturnTypeCd>990PF</ReturnTypeCd>
    <Filer>
      <BusinessName><BusinessNameLine1Txt>EXAMPLE FAMILY FOUNDATION</BusinessNameLine1Txt></BusinessName>
    </Filer>
  </ReturnHeader>
  <ReturnData>
    <IRS990PF>
      <TotalAssetsEOYAmt>16100000</TotalAssetsEOYAmt>
      <SupplementaryInformationGrp>
        <TotalGrantOrContriPdDurYrAmt>35000</TotalGrantOrContriPdDurYrAmt>
        <GrantOrContributionPdDurYrGrp>
          <RecipientBusinessName>
            <BusinessNameLine1Txt>VERNON AME CHURCH</BusinessNameLine1Txt>
          </RecipientBusinessName>
          <RecipientUSAddress>
            <AddressLine1Txt>311 N GREENWOOD AVE</AddressLine1Txt>
            <CityNm>TULSA</CityNm>
            <StateAbbreviationCd>OK</StateAbbreviationCd>
            <ZIPCd>74120</ZIPCd>
          </RecipientUSAddress>
          <RecipientFoundationStatusTxt>PC</RecipientFoundationStatusTxt>
          <GrantOrContributionPurposeTxt>General operating support</GrantOrContributionPurposeTxt>
          <Amt>10000</Amt>
        </GrantOrContributionPdDurYrGrp>
        <GrantOrContributionPdDurYrGrp>
          <RecipientBusinessName>
            <BusinessNameLine1Txt>ST JUDE CHILDRENS RESEARCH HOSPITAL</BusinessNameLine1Txt>
          </RecipientBusinessName>
          <RecipientUSAddress>
            <CityNm>MEMPHIS</CityNm>
            <StateAbbreviationCd>TN</StateAbbreviationCd>
          </RecipientUSAddress>
          <GrantOrContributionPurposeTxt>Pediatric cancer research</GrantOrContributionPurposeTxt>
          <Amt>25000</Amt>
        </GrantOrContributionPdDurYrGrp>
        <GrantOrContributionApprovedForFutGrp>
          <RecipientBusinessName>
            <BusinessNameLine1Txt>FUTURE PLEDGE ACADEMY</BusinessNameLine1Txt>
          </RecipientBusinessName>
          <GrantOrContributionPurposeTxt>Pledged for next year</GrantOrContributionPurposeTxt>
          <Amt>500000</Amt>
        </GrantOrContributionApprovedForFutGrp>
      </SupplementaryInformationGrp>
    </IRS990PF>
  </ReturnData>
</Return>
""" % NS

# Same filing with no namespace at all -- older form versions do this.
FILING_XML_NO_NS = FILING_XML.replace(" " + NS, "")

SIGNALS = [
    {"name": "FAITH", "match_on": "recipient",
     "include": ["church", "minist*", "congregation", "diocese"],
     "exclude": ["st jude", "billy graham"]},
    {"name": "SCHOLARLY", "match_on": "purpose",
     "include": ["research", "publication", "archive*", "curriculum"],
     "exclude": []},
    {"name": "OPERATING", "match_on": "purpose",
     "include": ["general operat*", "unrestricted", "operating support"],
     "exclude": []},
]

CATEGORIES = [
    {"name": "FAITH_OPERATING", "requires": ["FAITH", "OPERATING"],
     "forbids": [], "local_only": False},
    {"name": "FAITH_SCHOLARLY", "requires": ["FAITH", "SCHOLARLY"],
     "forbids": [], "local_only": False},
    {"name": "LOCAL_FAITH", "requires": ["FAITH"], "forbids": [],
     "local_only": True},
]


# ==========================================================================
# UNIT TESTS
# ==========================================================================
def test_bom_filing_from_cache():
    """Newer e-files start with a byte-order mark; get_filing must accept them."""
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        oid = "202520139349100000"
        with open(irs.cache_path(d, irs.S3_XML % oid), "w", encoding="utf-8") as fh:
            fh.write("\ufeff" + FILING_XML)
        f = irs.get_filing(oid, d, offline=True)
        check("bom: a cached filing with a byte-order mark is read",
              f.get("ok"), f.get("error", ""))
        eq("bom: ...and its grants extracted",
           len([g for g in f.get("grants", []) if g["approved_future"] == "N"]), 2)


def test_missing_filing_retried():
    """A filing missing from the mirror is retried on the next online fetch."""
    import io, tempfile
    real = irs.urllib.request.urlopen
    try:
        with tempfile.TemporaryDirectory() as d:
            oid = "202620139349100001"
            with open(irs.cache_path(d, irs.S3_XML % oid), "w") as fh:
                fh.write(irs.EMPTY)
            irs.urllib.request.urlopen = lambda req, timeout=None: io.BytesIO(
                FILING_XML.encode("utf-8"))
            off = irs.get_filing(oid, d, offline=True)
            check("retry: offline, a recorded miss stays a miss", not off.get("ok"))
            on = irs.get_filing(oid, d, delay=0)
            check("retry: online, a recorded miss is downloaded again",
                  on.get("ok"), on.get("error", ""))
    finally:
        irs.urllib.request.urlopen = real


def test_xml_parsing():
    for label, xml in (("namespaced", FILING_XML), ("bare", FILING_XML_NO_NS),
                       ("byte-order mark", "\ufeff" + FILING_XML)):
        f = irs.parse_filing(xml)
        check("parse/%s: filing parses" % label, f["ok"], f.get("error", ""))
        eq("parse/%s: tax year from filing" % label, f["tax_year"], "2022")
        eq("parse/%s: assets read" % label, f["assets_eoy"], "16100000")
        eq("parse/%s: declared total read" % label,
           f["declared_total_paid"], "35000")

        paid = [g for g in f["grants"] if g["approved_future"] == "N"]
        future = [g for g in f["grants"] if g["approved_future"] == "Y"]

        # The double-count bug: money merely APPROVED for a future year
        # must never be counted as money PAID. If these two ever merge,
        # every dollar figure in every report inflates silently.
        eq("parse/%s: 2 grants actually paid" % label, len(paid), 2)
        eq("parse/%s: 1 grant approved for future" % label, len(future), 1)
        check("parse/%s: future pledge excluded from paid" % label,
              all("FUTURE PLEDGE" not in g["recipient"] for g in paid))

        eq("parse/%s: recipient name" % label,
           paid[0]["recipient"], "VERNON AME CHURCH")
        eq("parse/%s: purpose captured" % label,
           paid[0]["purpose"], "General operating support")
        check("parse/%s: address captured" % label,
              "TULSA" in paid[0]["address"] and "OK" in paid[0]["address"],
              paid[0]["address"])

    check("parse: broken XML fails cleanly rather than raising",
          irs.parse_filing("<not xml")["ok"] is False)
    check("parse: empty string fails cleanly",
          irs.parse_filing("")["ok"] is False)


def test_reconciliation():
    f = irs.parse_filing(FILING_XML)
    paid = [g for g in f["grants"] if g["approved_future"] == "N"]
    extracted = sum(scan.money(g["amount"]) for g in paid)
    declared = scan.money(f["declared_total_paid"])
    eq("reconcile: extracted sum", extracted, 35000.0)
    eq("reconcile: declared total", declared, 35000.0)
    check("reconcile: filing balances", abs(extracted - declared) <= 1)

    # And confirm it FAILS when it should -- a check that can't fail is
    # not a check.
    bad = FILING_XML.replace(
        "<TotalGrantOrContriPdDurYrAmt>35000<",
        "<TotalGrantOrContriPdDurYrAmt>99000<")
    fb = irs.parse_filing(bad)
    dec_b = scan.money(fb["declared_total_paid"])
    ext_b = sum(scan.money(g["amount"]) for g in fb["grants"]
                if g["approved_future"] == "N")
    delta = abs(ext_b - dec_b) / dec_b
    check("reconcile: detects a mismatch when one exists",
          delta > scan.RECONCILE_TOLERANCE,
          "delta was %.3f" % delta)


def test_term_matching():
    eq("match: whole word only -- 'art' must not hit 'Bartlesville'",
       scan.hits("BARTLESVILLE COMMUNITY TRUST", ["art"]), [])
    eq("match: whole word does hit",
       scan.hits("TULSA ARTS COMMISSION", ["arts"]), ["arts"])
    eq("match: prefix wildcard",
       scan.hits("CATHOLIC MINISTRIES INC", ["minist*"]), ["minist*"])
    eq("match: prefix wildcard singular",
       scan.hits("YOUTH MINISTRY", ["minist*"]), ["minist*"])
    eq("match: multi-word term tolerates a hyphen",
       scan.hits("GENERAL-OPERATING SUPPORT", ["general operat*"]),
       ["general operat*"])
    eq("match: case insensitive",
       scan.hits("first baptist church", ["Church"]), ["Church"])
    eq("match: curly apostrophe normalised",
       scan.hits("ST MARY’S CHURCH", ["church"]), ["church"])
    eq("match: no false hit on substring",
       scan.hits("RESEARCHER TRAINING", ["research"]), [])


def test_signals_and_false_positives():
    f = irs.parse_filing(FILING_XML)
    paid = [g for g in f["grants"] if g["approved_future"] == "N"]
    vernon, stjude = paid[0], paid[1]

    fired_v = scan.apply_signals(vernon, SIGNALS)
    check("signal: church recognised as FAITH", "FAITH" in fired_v, str(fired_v))
    check("signal: operating support recognised", "OPERATING" in fired_v,
          str(fired_v))
    check("signal: operating grant is not SCHOLARLY",
          "SCHOLARLY" not in fired_v, str(fired_v))

    fired_s = scan.apply_signals(stjude, SIGNALS)
    check("signal: a hospital is not FAITH on these terms",
          "FAITH" not in fired_s, str(fired_s))
    check("signal: the hospital still matches SCHOLARLY on its own merits",
          "SCHOLARLY" in fired_s, str(fired_s))

    # ---- the marquee test ------------------------------------------
    # On the first project, a search for faith-affiliated organisations
    # doing scholarly work returned St. Jude Children's Research Hospital
    # and the Billy Graham Library. Both were noise: "saint" and "graham"
    # looked religious, "research" and "library" looked scholarly.
    #
    # The exclude list exists to kill exactly that, and the guard is only
    # meaningful if the include list WOULD otherwise have fired. So this
    # test uses terms that genuinely match, then proves the exclusion
    # overrides them -- and proves in the same breath that exclusion
    # isn't just suppressing everything.
    guard = [{"name": "FAITH", "match_on": "recipient",
              "include": ["saint*", "church", "graham"],
              "exclude": ["saint francis health", "graham library"]}]

    hospital = {"recipient": "SAINT FRANCIS HEALTH SYSTEM",
                "purpose": "Medical research"}
    library = {"recipient": "BILLY GRAHAM LIBRARY",
               "purpose": "Archive project"}
    real_church = {"recipient": "SAINT PAULS EPISCOPAL CHURCH",
                   "purpose": "Archive project"}

    check("guard: include term 'saint*' really does match the hospital",
          scan.hits(hospital["recipient"], ["saint*"]) == ["saint*"],
          "if this fails the guard test below proves nothing")
    check("guard: exclusion overrides a matching include (hospital)",
          "FAITH" not in scan.apply_signals(hospital, guard),
          str(scan.apply_signals(hospital, guard)))
    check("guard: exclusion overrides a matching include (library)",
          "FAITH" not in scan.apply_signals(library, guard),
          str(scan.apply_signals(library, guard)))
    check("guard: a genuine church still matches despite the exclusions",
          "FAITH" in scan.apply_signals(real_church, guard),
          str(scan.apply_signals(real_church, guard)))

    # match_on separation: a church grant FOR research is a different
    # thing from a church grant for a roof, and the tool must tell them apart.
    made_up = {"recipient": "FIRST BAPTIST CHURCH",
               "purpose": "Publication of congregational history"}
    fired_m = scan.apply_signals(made_up, SIGNALS)
    check("signal: recipient and purpose tested separately",
          "FAITH" in fired_m and "SCHOLARLY" in fired_m, str(fired_m))


BMF_FIXTURE = (
    "\ufeffEIN,NAME,CITY,STATE,SUBSECTION,FOUNDATION,PF_FILING_REQ_CD,ASSET_AMT\n"
    "731111111,HARDESTY STYLE FAMILY FOUNDATION,TULSA,OK,03,04,1,25000000\n"
    "732222222,TULSA THEATRE COMPANY,TULSA,OK,03,15,0,5000000\n"
    "733333333,OPERATING FOUNDATION,TULSA,OK,03,03,1,5000000\n"
    "734444444,BLANK CODE BUT FILES 990PF,OKLAHOMA CITY,OK,03,,1,2000000\n"
    "735555555,TINY FAMILY FOUNDATION,TULSA,OK,03,04,1,50000\n"
    "736666666,NO ASSETS ON RECORD FOUNDATION,TULSA,OK,03,04,1,\n"
    "731111111,HARDESTY STYLE FAMILY FOUNDATION,TULSA,OK,03,04,1,25000000\n"
    "737777777,HUGE FOUNDATION,TULSA,OK,03,04,1,900000000\n"
    "738888888,PLACEHOLDER ASSETS CHARITABLE TRUST,TULSA,OK,03,04,1,1\n"
)


def test_bmf_discovery():
    import tempfile
    got = {c["ein"]: c for c in irs.parse_bmf(BMF_FIXTURE, 1000000, 0)}
    check("bmf: private non-operating foundation (04) found",
          "731111111" in got, str(sorted(got)))
    check("bmf: public charity (15) is not a foundation",
          "732222222" not in got)
    check("bmf: private operating foundation (03) found", "733333333" in got)
    check("bmf: PF_FILING_REQ_CD=1 counts even with a blank code",
          "734444444" in got)
    check("bmf: below assets_min dropped", "735555555" not in got)
    check("bmf: blank assets kept for re-check from the filing",
          "736666666" in got)
    check("bmf: assets_max=0 means no ceiling", "737777777" in got)
    check("bmf: a $1 placeholder asset amount is treated as unknown, not tiny",
          "738888888" in got)
    eq("bmf: duplicate EIN appears once",
       len([c for c in irs.parse_bmf(BMF_FIXTURE) if c["ein"] == "731111111"]), 1)
    capped = {c["ein"] for c in irs.parse_bmf(BMF_FIXTURE, 1000000, 100000000)}
    check("bmf: assets_max enforced when set", "737777777" not in capped)
    eq("bmf: BOM on the header does not hide the EIN column",
       got.get("731111111", {}).get("name"), "HARDESTY STYLE FAMILY FOUNDATION")
    eq("bmf: empty text gives no candidates", irs.parse_bmf(""), [])

    # The scan discovers OFFLINE from the cache the fetch filled. If the two
    # disagree on the URL, the scan silently finds no foundations.
    with tempfile.TemporaryDirectory() as d:
        with open(irs.cache_path(d, irs.IRS_BMF % "ok"), "w") as fh:
            fh.write(BMF_FIXTURE)
        off = irs.discover_foundations(["OK"], 1000000, 0, d, offline=True)
        eq("bmf: offline discovery reads the cached state file",
           sorted(c["ein"] for c in off), sorted(got))


def test_refresh_stale_data():
    """Saved IRS lists and indexes older than a year are re-downloaded;
    filings never are; a failed refresh keeps the old copy."""
    import io, tempfile, time as _t, urllib.error
    real_urlopen = irs.urllib.request.urlopen
    calls = []

    def fake(body=None, error=None):
        def _open(req, timeout=None):
            calls.append(getattr(req, "full_url", req))
            if error:
                raise error
            return io.BytesIO(body.encode("utf-8"))
        return _open

    def age_file(path, days):
        t = _t.time() - days * 86400
        os.utime(path, (t, t))

    try:
        with tempfile.TemporaryDirectory() as d:
            url = irs.IRS_BMF % "ok"
            cp = irs.cache_path(d, url)
            with open(cp, "w") as fh:
                fh.write("OLD")

            irs.urllib.request.urlopen = fake(error=AssertionError("network used"))
            eq("refresh: a fresh saved list is used as is",
               irs.fetch(url, d, 0, max_age_days=365), "OLD")
            check("refresh: ...without touching the network", not calls)

            age_file(cp, 400)
            irs.urllib.request.urlopen = fake("NEW")
            eq("refresh: a list over a year old is downloaded again",
               irs.fetch(url, d, 0, max_age_days=365), "NEW")
            eq("refresh: the new copy replaces the saved one",
               open(cp).read(), "NEW")

            age_file(cp, 400)
            calls[:] = []
            irs.urllib.request.urlopen = fake(error=AssertionError("network used"))
            eq("refresh: offline runs use the old copy",
               irs.fetch(url, d, 0, offline=True, max_age_days=365), "NEW")
            check("refresh: offline never touches the network", not calls)
            eq("refresh: no max age means never stale (filings)",
               irs.fetch(url, d, 0), "NEW")

            irs.urllib.request.urlopen = fake(error=urllib.error.HTTPError(
                url, 404, "gone", {}, None))
            eq("refresh: a failed refresh falls back to the saved copy",
               irs.fetch(url, d, 0, max_age_days=365), "NEW")
            eq("refresh: a 404 during refresh does not erase the saved copy",
               open(cp).read(), "NEW")

            fresh = os.path.join(d, "fresh.txt")
            with open(fresh, "w") as fh:
                fh.write("x")
            eq("refresh: max age 0 (--refresh) treats a fresh file as stale",
               irs.is_stale(fresh, 0), True)
            eq("refresh: a fresh file is not stale at 365 days",
               irs.is_stale(fresh, 365), False)
            age = irs.bmf_age_days(["OK"], d)
            check("refresh: bmf_age_days reports the saved list's age",
                  age is not None and 399 < age < 401, str(age))
            eq("refresh: bmf_age_days is None when nothing is saved",
               irs.bmf_age_days(["TX"], d), None)

            # Index years
            this_year = _t.localtime().tm_year
            last = this_year - 1
            fp_eins = ["731111111"]
            import hashlib
            fpr = hashlib.md5("731111111".encode()).hexdigest()[:10]
            icp = irs.cache_path(d, "irsindex_%s_%s.json" % (last, fpr))
            with open(icp, "w") as fh:
                json.dump([["731111111", "%s12" % (last - 1), "OLDOID", "x"]], fh)
            # saved during that same year and over a year ago -> refresh
            t = _t.mktime((last, 1, 15, 12, 0, 0, 0, 0, -1))
            os.utime(icp, (t, t))
            csv_body = ("EIN,RETURN_TYPE,TAX_PERIOD,OBJECT_ID,SUB_DATE\n"
                        "731111111,990PF,%s12,NEWOID,%s-06-01\n" % (last - 1, last))
            irs.urllib.request.urlopen = fake(csv_body)
            got = irs.build_index(fp_eins, [str(last)], d, 0, max_age_days=365)
            eq("refresh: an unfinished index over a year old is re-streamed",
               got.get("731111111", [(None, None)])[0][1], "NEWOID")

            # saved after the year ended -> final, never re-streamed
            t = _t.mktime((last + 1, 1, 2, 12, 0, 0, 0, 0, -1)) if last + 1 <= this_year else _t.time()
            os.utime(icp, (t, t))
            calls[:] = []
            irs.urllib.request.urlopen = fake(error=AssertionError("network used"))
            got = irs.build_index(fp_eins, [str(last)], d, 0, max_age_days=0)
            check("refresh: a finished index year is never re-downloaded",
                  not calls and got.get("731111111", [(None, None)])[0][1] == "NEWOID",
                  str(calls))

            # unfinished + stale + network fails -> keep saved rows
            t = _t.mktime((last, 1, 15, 12, 0, 0, 0, 0, -1))
            os.utime(icp, (t, t))
            irs.urllib.request.urlopen = fake(error=OSError("offline"))
            got = irs.build_index(fp_eins, [str(last)], d, 0, max_age_days=365)
            eq("refresh: a failed index refresh keeps the saved rows",
               got.get("731111111", [(None, None)])[0][1], "NEWOID")
    finally:
        irs.urllib.request.urlopen = real_urlopen


def test_categories():
    f = irs.parse_filing(FILING_XML)
    paid = [g for g in f["grants"] if g["approved_future"] == "N"]
    vernon, stjude = paid[0], paid[1]
    cities = ["TULSA", "BROKEN ARROW"]

    fv = scan.apply_signals(vernon, SIGNALS)
    lv = scan.is_local(vernon, cities, [])
    cv = scan.apply_categories(fv, lv, CATEGORIES)
    check("category: FAITH_OPERATING matches the church grant",
          "FAITH_OPERATING" in cv, str(cv))
    check("category: FAITH_SCHOLARLY does not",
          "FAITH_SCHOLARLY" not in cv, str(cv))
    check("category: local_only satisfied for a Tulsa recipient",
          "LOCAL_FAITH" in cv, str(cv))

    fs = scan.apply_signals(stjude, SIGNALS)
    ls = scan.is_local(stjude, cities, [])
    cs = scan.apply_categories(fs, ls, CATEGORIES)
    eq("category: Memphis recipient is not local", ls, False)
    eq("category: excluded grant matches nothing", cs, [])

    forbid = [{"name": "X", "requires": ["FAITH"], "forbids": ["OPERATING"],
               "local_only": False}]
    eq("category: forbids blocks a match",
       scan.apply_categories(fv, lv, forbid), [])

    # local_only must actually exclude something. A grant that fires every
    # required signal but lands outside the local cities has to be kept
    # out of a local-only category, while still counting everywhere else.
    far_church = {"recipient": "FIRST BAPTIST CHURCH",
                  "purpose": "General operating support",
                  "address": "200 MAIN ST, MEMPHIS, TN 38103"}
    ff = scan.apply_signals(far_church, SIGNALS)
    lf = scan.is_local(far_church, cities, [])
    cf = scan.apply_categories(ff, lf, CATEGORIES)
    eq("category: the far church is correctly seen as non-local", lf, False)
    check("category: local_only keeps out a matching but non-local grant",
          "LOCAL_FAITH" not in cf, str(cf))
    check("category: that same grant still matches the non-local categories",
          "FAITH_OPERATING" in cf, str(cf))


def test_money_and_locality():
    eq("money: plain integer", scan.money("10000"), 10000.0)
    eq("money: dollar sign and commas", scan.money("$1,234,567"), 1234567.0)
    eq("money: empty is zero", scan.money(""), 0.0)
    eq("money: None is zero", scan.money(None), 0.0)
    eq("money: junk is zero", scan.money("n/a"), 0.0)
    # Negative amounts are real -- a returned or rescinded grant shows up
    # as a negative figure, and dropping the sign inflates the total.
    eq("money: a negative amount keeps its sign", scan.money("-5000"), -5000.0)
    eq("money: negative with formatting", scan.money("-$1,500"), -1500.0)

    g = {"address": "311 N GREENWOOD AVE, TULSA, OK, 74120",
         "recipient": "VERNON AME CHURCH"}
    eq("local: city match", scan.is_local(g, ["TULSA"], []), True)
    eq("local: wrong city", scan.is_local(g, ["MEMPHIS"], []), False)
    eq("local: state match", scan.is_local(g, [], ["OK"]), True)
    eq("local: no filter means everything is local",
       scan.is_local(g, [], []), True)
    # State codes must match as words, not as letters inside other words.
    g2 = {"address": "BROOKLYN, NY", "recipient": "OKRA COLLECTIVE"}
    eq("local: state code does not match inside a word",
       scan.is_local(g2, [], ["OK"]), False)


def test_profile_validation():
    """Every one of these mistakes is easy to make and expensive to miss."""
    base = {
        "profile_name": "t", "research_question": "q",
        "geography": {"funder_states": ["OK"], "recipient_cities": ["TULSA"]},
        "funders": {"assets_min": 1000000, "assets_max": 100000000,
                    "filing_years": [2021, 2022]},
        "signals": [{"name": "FAITH", "match_on": "recipient",
                     "include": ["church"], "exclude": [], "note": "n"}],
        "categories": [{"name": "C", "requires": ["FAITH"], "forbids": [],
                        "local_only": False, "description": "d"}],
        "ranking": {"weights": {"FAITH": 3}},
        "output": {},
    }

    def rejects(name, mutate):
        import copy
        p = copy.deepcopy(base)
        mutate(p)
        try:
            profile_mod.validate(p)
            check("validate: rejects %s" % name, False, "it was accepted")
        except profile_mod.ProfileError:
            check("validate: rejects %s" % name, True)

    import copy
    try:
        profile_mod.validate(copy.deepcopy(base))
        check("validate: accepts a good profile", True)
    except profile_mod.ProfileError as e:
        check("validate: accepts a good profile", False, str(e))

    rejects("a missing profile_name",
            lambda p: p.update(profile_name=""))
    rejects("a missing research_question",
            lambda p: p.update(research_question=""))
    rejects("no funder states",
            lambda p: p["geography"].update(funder_states=[]))
    rejects("a bad state code",
            lambda p: p["geography"].update(funder_states=["Oklahoma"]))
    rejects("no filing years",
            lambda p: p["funders"].update(filing_years=[]))
    rejects("assets_max below assets_min",
            lambda p: p["funders"].update(assets_min=5, assets_max=1))
    rejects("a signal with an empty include list",
            lambda p: p["signals"][0].update(include=[]))
    rejects("a signal with a bad match_on",
            lambda p: p["signals"][0].update(match_on="reciepient"))
    rejects("dangerously short search terms",
            lambda p: p["signals"][0].update(include=["art", "aa"]))
    rejects("two signals with the same name",
            lambda p: p["signals"].append(dict(p["signals"][0])))
    rejects("a category naming a signal that doesn't exist",
            lambda p: p["categories"][0].update(requires=["TYPO"]))
    rejects("a category that both requires and forbids a signal",
            lambda p: p["categories"][0].update(requires=["FAITH"],
                                                forbids=["FAITH"]))
    rejects("a category with no conditions at all",
            lambda p: p["categories"][0].update(requires=[], forbids=[]))
    rejects("local_only with no cities defined",
            lambda p: (p["categories"][0].update(local_only=True),
                       p["geography"].update(recipient_cities=[])))
    rejects("no signals at all", lambda p: p.update(signals=[]))
    rejects("no categories at all", lambda p: p.update(categories=[]))

    # A future tax year should warn, not fail -- it is a legitimate thing
    # to ask for, it just won't return anything yet.
    p = copy.deepcopy(base)
    p["funders"]["filing_years"] = [2098]
    try:
        out = profile_mod.validate(p)
        check("validate: warns about a tax year that isn't public yet",
              any("not be available" in w or "12-24" in w
                  for w in out["_warnings"]), str(out["_warnings"]))
    except profile_mod.ProfileError as e:
        check("validate: warns rather than fails on a future tax year",
              False, str(e))


# ==========================================================================
# OUTPUT AUDIT
# ==========================================================================
def audit_run(outdir):
    sfile = os.path.join(outdir, "run_summary.json")
    if not os.path.exists(sfile):
        check("audit: run_summary.json exists in %s" % outdir, False,
              "no completed scan found there")
        return
    with open(sfile, encoding="utf-8") as fh:
        s = json.load(fh)

    label = s.get("profile", os.path.basename(outdir))

    check("audit[%s]: the scan found some filings" % label,
          s["filings_read"] > 0,
          "no filings were read -- the cache is probably empty for these "
          "foundations, or filing_years asks for years that aren't public")

    check("audit[%s]: the scan extracted some grants" % label,
          s["grants_extracted"] > 0,
          "filings were read but no grants came out, which usually means a "
          "parsing failure rather than genuinely grant-free foundations")

    # Reconciliation: the strongest evidence that parsing is correct.
    checked = s.get("reconciliation_checked", 0)
    bad = s.get("reconciliation_mismatches", 0)
    if checked:
        rate = bad / float(checked)
        check("audit[%s]: filing totals reconcile (%d/%d failed)"
              % (label, bad, checked), rate <= 0.10,
              "more than 10%% of filings disagree with their own Part XV "
              "declared total -- see data_quality.csv")

    # Provenance on every row. Without it a number cannot be checked, and
    # an unverifiable number should not reach a board.
    gpath = os.path.join(outdir, "grants_all.csv")
    if os.path.exists(gpath) and os.path.getsize(gpath) > 0:
        import csv as _csv
        with open(gpath, newline="", encoding="utf-8") as fh:
            rows = list(_csv.DictReader(fh))
        missing = [r for r in rows
                   if not r.get("foundation_ein") or not r.get("object_id")
                   or not r.get("source_url")]
        check("audit[%s]: every grant row carries EIN, object_id and a "
              "source URL" % label, not missing,
              "%d of %d rows cannot be traced to a filing"
              % (len(missing), len(rows)))

        cat_rows = [r for r in rows if r.get("categories")]
        no_terms = [r for r in cat_rows if not r.get("matched_terms")]
        check("audit[%s]: every category hit records which terms matched"
              % label, not no_terms,
              "%d hits give no reason for matching, so they can't be "
              "reviewed" % len(no_terms))

        if rows:
            frac = len(cat_rows) / float(len(rows))
            check("audit[%s]: categories are selective (%.0f%% of grants "
                  "matched)" % (label, frac * 100), frac < 0.90,
                  "almost every grant matched a category, which means the "
                  "category definition is too loose to mean anything")

    # A signal that never fires is usually a typo in the term list, not a
    # finding about the world.
    dead = [k for k, v in (s.get("signal_hit_counts") or {}).items() if v == 0]
    check("audit[%s]: every signal matched at least one grant" % label,
          not dead,
          "these signals never fired, check their spelling: %s"
          % ", ".join(dead))

    check("audit[%s]: the data has a datable newest year" % label,
          bool(s.get("latest_tax_year_in_data")),
          "no tax year could be read, so recency cannot be stated")

    # Not a failure, but the reader must be told.
    if s.get("funders_reporting_no_grants"):
        big = [f for f in s["funders_reporting_no_grants"]
               if f.get("assets", 0) > 25000000]
        if big:
            print("  NOTE: %d foundations over $25M filed but reported no "
                  "grants. Worth a manual look:" % len(big))
            for f in big[:5]:
                print("        %s  $%s" % (f["name"], format(f["assets"], ",")))


def test_approval_gate():
    """An unapproved profile must not be scannable.

    This is the same idea as the TaskCompleted hook, applied one level up:
    the hook stops broken code from being called finished, and this stops
    a half-specified question from being called research. Both work because
    they are code rather than an instruction someone has to remember.
    """
    import copy
    base = {
        "sign_off": {"approved": False, "approved_by": "", "approved_date": ""},
        "profile_name": "gate-test", "research_question": "q",
        "geography": {"funder_states": ["OK"], "recipient_cities": ["TULSA"]},
        "funders": {"assets_min": 1000000, "assets_max": 100000000,
                    "filing_years": [2021]},
        "signals": [{"name": "FAITH", "match_on": "recipient",
                     "include": ["church"], "exclude": [], "note": "n"}],
        "categories": [{"name": "C", "requires": ["FAITH"], "forbids": [],
                        "local_only": False, "description": "d"}],
        "ranking": {"weights": {}}, "output": {},
    }

    p = profile_mod.validate(copy.deepcopy(base))
    eq("gate: a profile defaults to not approved",
       profile_mod.is_approved(p), False)

    for bad in (False, "true", "yes", 1, None, ""):
        q = copy.deepcopy(base)
        q["sign_off"]["approved"] = bad
        q = profile_mod.validate(q)
        check("gate: approved=%r does not count as approval" % (bad,),
              profile_mod.is_approved(q) is False)

    q = copy.deepcopy(base)
    q["sign_off"]["approved"] = True
    q = profile_mod.validate(q)
    check("gate: approved=True is the only thing that opens the gate",
          profile_mod.is_approved(q) is True)

    q = copy.deepcopy(base)
    del q["sign_off"]
    q = profile_mod.validate(q)
    eq("gate: a profile with no sign_off block at all is not approved",
       profile_mod.is_approved(q), False)

    # The preflight must be readable and must say which way the gate is set.
    pf = profile_mod.preflight(p)
    check("gate: preflight states the profile is not approved",
          "NOT YET APPROVED" in pf)
    check("gate: preflight names the signal's include terms",
          "church" in pf, pf[:200])
    check("gate: preflight warns when a signal has no exclusions",
          "expect false positives" in pf)
    check("gate: preflight states the recency limit",
          "12-24 months" in pf)
    pf_ok = profile_mod.preflight(
        profile_mod.validate(dict(copy.deepcopy(base),
                                  sign_off={"approved": True,
                                            "approved_by": "C",
                                            "approved_date": "2026-01-01"})))
    check("gate: preflight confirms approval when it is granted",
          "APPROVED by C" in pf_ok)


def test_command_line_approval():
    """`python3 -m fundscan.approve` must record a person's sign-off, and
    must do nothing at all in every other case.

    The gate is only worth having if it cannot be opened by accident or by
    a script. So: no terminal, no approval; anything but "yes", no
    approval; no name, no approval -- and in each of those the file on
    disk must be byte-for-byte what it was.
    """
    import tempfile
    import yaml

    original = (
        "# A researcher's note that must survive approval.\n"
        "sign_off:\n"
        "  approved: false          # set to true only after the preflight\n"
        "  approved_by: \"\"\n"
        "  approved_date: \"\"\n"
        "\n"
        "profile_name: \"approve-test\"\n"
        "research_question: \"q\"   # inline note\n"
        "geography:\n"
        "  funder_states: [\"OK\"]\n"
        "funders:\n"
        "  assets_min: 1000000\n"
        "  assets_max: 100000000\n"
        "  filing_years: [2021]\n"
        "signals:\n"
        "  - name: \"FAITH\"\n"
        "    match_on: \"recipient\"\n"
        "    include: [\"church\"]   # approved: false -- a decoy in a comment\n"
        "    exclude: []\n"
        "    note: \"n\"\n"
        "categories:\n"
        "  - name: \"C\"\n"
        "    requires: [\"FAITH\"]\n"
        "    description: \"d\"\n"
    )
    stamp = "2026-12-07 15:31 CST"

    def fresh(text=original):
        fd, path = tempfile.mkstemp(suffix=".yaml")
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as fh:
            fh.write(text)
        return path

    def read(path):
        with open(path, "r", encoding="utf-8", newline="") as fh:
            return fh.read()

    def session(path, answers, is_terminal=True):
        """Run the prompt with scripted keystrokes. Returns (code, output)."""
        answers = list(answers)
        said = []

        def ask(prompt):
            said.append(prompt)
            if not answers:
                raise EOFError
            return answers.pop(0)

        code = approve.interactive(
            path, ask=ask, say=lambda *a: said.append(" ".join(map(str, a))),
            is_terminal=is_terminal,
            now=__import__("datetime").datetime(
                2026, 12, 7, 15, 31,
                tzinfo=__import__("datetime").timezone(
                    __import__("datetime").timedelta(hours=-6), "CST")))
        return code, "\n".join(said)

    # ---- the cases that must change nothing --------------------------
    for label, answers, tty in (
            ("no terminal", ["yes", "Carlos Moreno"], False),
            ("answer 'no'", ["no"], True),
            ("answer blank", [""], True),
            ("answer 'true'", ["true", "Carlos Moreno"], True),
            ("yes, then a blank name", ["yes", "   "], True),
            ("yes, then input ends", ["yes"], True),
            ("input ends at once", [], True)):
        path = fresh()
        code, out = session(path, answers, tty)
        eq("approve: %s -- exit code says not approved" % label, code, 1)
        check("approve: %s -- file is untouched" % label,
              read(path) == original)
        check("approve: %s -- the preflight was still shown" % label,
              "THE QUESTION BEING ASKED" in out)
        os.remove(path)

    # ---- the one case that approves ----------------------------------
    path = fresh()
    code, out = session(path, ["  YES ", "  Carlos   Moreno "])
    eq("approve: yes + name -- exit code says approved", code, 0)
    prof = profile_mod.load(path)
    check("approve: yes + name opens the gate", profile_mod.is_approved(prof))
    eq("approve: the name is recorded, tidied",
       prof["sign_off"]["approved_by"], "Carlos Moreno")
    eq("approve: the time shown is the time recorded",
       prof["sign_off"]["approved_date"], stamp)
    check("approve: the time was shown before the name was asked for",
          out.find("Approval time: " + stamp) != -1
          and out.find("Approval time: " + stamp) < out.find("Your name"))
    check("approve: the result is reported back",
          "APPROVED by Carlos Moreno on " + stamp in out)
    after = read(path)
    check("approve: the researcher's comments survive",
          "# A researcher's note that must survive approval." in after
          and "# inline note" in after)
    check("approve: a decoy 'approved: false' outside sign_off is untouched",
          "# approved: false -- a decoy in a comment" in after)
    changed = [(a, b) for a, b in zip(original.split("\n"), after.split("\n"))
               if a != b]
    eq("approve: exactly the three sign_off lines changed, nothing else",
       (len(changed), len(after.split("\n"))),
       (3, len(original.split("\n"))))

    # Approving twice asks nothing the second time.
    code, out = session(path, [])
    eq("approve: an approved profile is reported, not re-asked", code, 0)
    check("approve: second run shows who approved it",
          "APPROVED by Carlos Moreno" in out and "Your name" not in out)
    os.remove(path)

    # ---- awkward names and awkward files -----------------------------
    for name in ('Dr. "Jay" O\'Neal', "José Núñez: director #1", "x: {y}"):
        path = fresh()
        approve.approve_file(path, name, stamp)
        eq("approve: name %r is stored exactly" % name,
           profile_mod.load(path)["sign_off"]["approved_by"], name)
        os.remove(path)

    no_block = original.split("\n", 5)[5]          # sign_off block removed
    path = fresh("# header\n" + no_block)
    approve.approve_file(path, "C", stamp)
    check("approve: a profile with no sign_off block gets one",
          profile_mod.is_approved(profile_mod.load(path))
          and read(path).startswith("# header\n"))
    os.remove(path)

    partial = original.replace('  approved_by: ""\n  approved_date: ""\n', "")
    path = fresh(partial)
    approve.approve_file(path, "C", stamp)
    so = profile_mod.load(path)["sign_off"]
    eq("approve: missing sign_off fields are added",
       (so.get("approved"), so.get("approved_by"), so.get("approved_date")),
       (True, "C", stamp))
    os.remove(path)

    crlf = original.replace("\n", "\r\n")
    path = fresh(crlf)
    approve.approve_file(path, "C", stamp)
    check("approve: Windows line endings are kept",
          read(path).count("\r\n") == crlf.count("\r\n")
          and "\n" not in read(path).replace("\r\n", ""))
    os.remove(path)

    path = fresh()
    try:
        approve.approve_file(path, "  ", stamp)
        refused = False
    except profile_mod.ProfileError:
        refused = True
    check("approve: approve_file itself refuses an empty name",
          refused and read(path) == original)
    os.remove(path)

    check("approve: the timestamp carries date, time and zone",
          bool(__import__("re").match(
              r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}( \S+)?$", approve.timestamp())))


def test_regression_against_known_run(outroot="out"):
    """Compare the jpp-tulsa run against results verified by hand.

    This is the strongest test in the suite. The jpp-tulsa profile
    reproduces a piece of research whose findings were checked record by
    record and taken to a board. If a change to this code moves those
    numbers, the change is wrong until proven otherwise -- and the single
    $400 Diocese grant is the canary, because it is the one true positive
    that survived every false-positive filter.
    """
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    expected_path = os.path.join(root, "profiles", "jpp-tulsa.expected.json")
    actual_path = os.path.join(root, outroot, "jpp-tulsa", "run_summary.json")

    if not os.path.exists(expected_path) or not os.path.exists(actual_path):
        return          # nothing to compare; not a failure

    with open(expected_path, encoding="utf-8") as fh:
        exp = json.load(fh)
    with open(actual_path, encoding="utf-8") as fh:
        got = json.load(fh)

    for key in ("grants_extracted", "filings_read", "foundations_with_data",
                "latest_tax_year_in_data", "reconciliation_mismatches"):
        eq("regression: %s" % key, got.get(key), exp.get(key))

    for cat, n in (exp.get("category_hit_counts") or {}).items():
        eq("regression: category %s hit count" % cat,
           (got.get("category_hit_counts") or {}).get(cat), n)

    tp = exp.get("known_true_positive") or {}
    hits_path = os.path.join(root, outroot, "jpp-tulsa", "category_hits.csv")
    if tp and os.path.exists(hits_path) and os.path.getsize(hits_path) > 0:
        import csv as _csv
        with open(hits_path, newline="", encoding="utf-8") as fh:
            rows = list(_csv.DictReader(fh))
        found = [r for r in rows
                 if tp["recipient"] in r.get("recipient", "")
                 and tp["category"] in r.get("categories", "")
                 and abs(scan.money(r.get("amount")) - tp["amount"]) < 1]
        check("regression: the known true positive is still found "
              "(%s, $%d)" % (tp["recipient"], tp["amount"]),
              len(found) == 1,
              "expected exactly 1 matching row, found %d. %s"
              % (len(found), tp.get("note", "")))


def newest_run(outroot="out"):
    runs = [d for d in glob.glob(os.path.join(outroot, "*"))
            if os.path.exists(os.path.join(d, "run_summary.json"))]
    if not runs:
        return None
    return max(runs, key=lambda d: os.path.getmtime(
        os.path.join(d, "run_summary.json")))


# ==========================================================================
# Entry point
# ==========================================================================
def main():
    print("=" * 70)
    print("UNIT TESTS")
    print("=" * 70)
    for fn in (test_xml_parsing, test_bom_filing_from_cache,
               test_missing_filing_retried, test_reconciliation, test_term_matching,
               test_signals_and_false_positives, test_categories,
               test_money_and_locality, test_profile_validation,
               test_bmf_discovery, test_refresh_stale_data,
               test_approval_gate, test_command_line_approval,
               test_regression_against_known_run):
        try:
            fn()
        except Exception as e:
            check("%s raised %s" % (fn.__name__, type(e).__name__), False, str(e))

    target = sys.argv[1] if len(sys.argv) > 1 else newest_run()
    if target:
        print()
        print("=" * 70)
        print("OUTPUT AUDIT -- %s" % target)
        print("=" * 70)
        try:
            audit_run(target)
        except Exception as e:
            check("audit raised %s" % type(e).__name__, False, str(e))
    else:
        print("\n(No completed scan found, so only unit tests ran.)")

    passed = [r for r in _RESULTS if r[1]]
    failed = [r for r in _RESULTS if not r[1]]

    print()
    for name, ok, detail in _RESULTS:
        if not ok:
            print("  FAIL  %s" % name)
            if detail:
                print("        %s" % detail)
    print("=" * 70)
    print("%d passed, %d failed, %d total"
          % (len(passed), len(failed), len(_RESULTS)))
    print("=" * 70)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
