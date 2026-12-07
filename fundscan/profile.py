#!/usr/bin/env python3
"""
profile.py -- load and validate a funder search profile.

The profile is the entire interface to this tool. Everything the scan
does is determined by the YAML file the researcher fills out; no research
question is hardcoded anywhere in the codebase.

Validation is deliberately strict and deliberately verbose. Every error
message names the field, says what is wrong, and shows what a correct
value looks like. A profile that passes validate() cannot produce the
silent-wrong-answer failures that cost us time on the first project:
empty term lists that match nothing, categories referring to signals that
don't exist, or filing years that aren't public yet.
"""

import datetime
import os
import re
import sys

try:
    import yaml
except ImportError:
    sys.exit(
        "PyYAML is not installed.\n"
        "On a Mac, run this once in Terminal:\n"
        "    python3 -m pip install --user pyyaml\n"
    )


# Terms shorter than this over-match badly. "art" hits "Bartlesville",
# "aa" hits half the alphabet. Learned the hard way.
MIN_TERM_LEN = 4

# Terms we allow through the length check because they are real and common.
SHORT_TERM_ALLOW = {
    "ame", "cme", "amez", "ymca", "ywca", "naacp", "hbcu", "dei",
    "art", "law", "gis",
}

VALID_MATCH_ON = {"recipient", "purpose", "both"}


class ProfileError(Exception):
    """Raised when a profile cannot be used. Message is user-facing."""


def _fail(errors):
    raise ProfileError(
        "This profile has %d problem%s that must be fixed before the scan "
        "can run:\n\n%s\n"
        % (len(errors), "" if len(errors) == 1 else "s",
           "\n\n".join("  %d. %s" % (i, e) for i, e in enumerate(errors, 1)))
    )


def load(path):
    """Read a profile from disk and validate it. Returns a dict."""
    if not os.path.exists(path):
        raise ProfileError("No profile file at: %s" % path)

    with open(path, "r", encoding="utf-8") as fh:
        raw = fh.read()

    try:
        data = yaml.safe_load(raw)
    except yaml.YAMLError as e:
        raise ProfileError(
            "That file isn't valid YAML, so it can't be read.\n"
            "Most often this is a missing quote, a stray tab character "
            "(use spaces, never tabs), or a colon inside an unquoted value.\n\n"
            "The YAML reader said:\n%s" % e)

    if not isinstance(data, dict):
        raise ProfileError(
            "The profile is empty or malformed. Start from "
            "profiles/TEMPLATE.yaml and fill it in.")

    validate(data, path)
    return data


def validate(p, path="profile"):
    """Check a loaded profile. Raises ProfileError listing every problem."""
    errors = []
    warnings = []

    # ---- 1. identity ------------------------------------------------
    name = (p.get("profile_name") or "").strip()
    if not name:
        errors.append(
            "profile_name is empty. Give this search a short label with no "
            "spaces -- it names the output folder.\n"
            '     Example:  profile_name: "church-operating-support"')
    elif not re.match(r"^[A-Za-z0-9._-]+$", name):
        errors.append(
            "profile_name %r contains characters that can't go in a folder "
            "name. Use letters, numbers, hyphens and underscores only." % name)

    if not (p.get("research_question") or "").strip():
        errors.append(
            "research_question is empty. Write one sentence describing what "
            "you are trying to find out. It gets printed at the top of the "
            "report so the findings stay tied to the question.")

    # ---- 2. geography -----------------------------------------------
    geo = p.get("geography") or {}
    if not isinstance(geo, dict):
        errors.append("geography must be a block of settings, not a single value.")
        geo = {}

    states = geo.get("funder_states") or []
    if not states:
        errors.append(
            "geography.funder_states is empty. Name at least one state whose "
            'foundations you want to scan.\n     Example:  funder_states: ["OK", "AR"]')
    else:
        bad = [s for s in states
               if not (isinstance(s, str) and re.match(r"^[A-Za-z]{2}$", s))]
        if bad:
            errors.append(
                "geography.funder_states must be two-letter state codes. "
                "These don't look right: %s" % ", ".join(repr(b) for b in bad))

    # ---- 3. funders -------------------------------------------------
    f = p.get("funders") or {}
    if not isinstance(f, dict):
        errors.append("funders must be a block of settings, not a single value.")
        f = {}

    lo, hi = f.get("assets_min", 0), f.get("assets_max", 0)
    for label, v in (("assets_min", lo), ("assets_max", hi)):
        if not isinstance(v, (int, float)):
            errors.append(
                "funders.%s must be a plain number with no commas or dollar "
                "sign. Write 1000000, not $1,000,000." % label)
    if isinstance(lo, (int, float)) and isinstance(hi, (int, float)):
        if hi and lo and hi <= lo:
            errors.append(
                "funders.assets_max (%s) must be larger than assets_min (%s)."
                % (hi, lo))

    years = f.get("filing_years") or []
    if not years:
        errors.append(
            "funders.filing_years is empty. Name the tax years to examine.\n"
            "     Example:  filing_years: [2021, 2022, 2023]")
    else:
        bad = [y for y in years if not (isinstance(y, int) and 1990 < y < 2100)]
        if bad:
            errors.append(
                "funders.filing_years must be four-digit years as numbers. "
                "These don't look right: %s" % ", ".join(repr(b) for b in bad))
        else:
            # IRS filings run 12-24 months behind. Asking for a year that
            # isn't public yet returns an empty result that LOOKS like a
            # finding. Warn loudly rather than let that happen.
            newest_public = datetime.date.today().year - 2
            too_new = [y for y in years if y > newest_public]
            if too_new:
                warnings.append(
                    "You asked for tax year(s) %s. IRS filings become public "
                    "roughly 12-24 months after the tax year ends, so those "
                    "are probably not available yet and will come back empty. "
                    "The newest year likely to have good coverage is %d."
                    % (", ".join(str(y) for y in sorted(too_new)), newest_public))

    cf = (f.get("candidates_file") or "").strip()
    if cf:
        cand_path = cf if os.path.isabs(cf) else os.path.join(
            os.path.dirname(os.path.abspath(path)), "..", cf)
        if not os.path.exists(os.path.normpath(cand_path)) and not os.path.exists(cf):
            errors.append(
                "funders.candidates_file points to %r, which doesn't exist. "
                "Either fix the path or leave it blank to discover "
                "foundations automatically." % cf)

    excl = f.get("exclude") or {}
    if excl and not isinstance(excl, dict):
        errors.append(
            'funders.exclude must be pairs of "EIN": "reason", so the report '
            "can say what was left out and why.")
    elif isinstance(excl, dict):
        for ein, reason in excl.items():
            if not str(reason).strip():
                warnings.append(
                    "funders.exclude lists EIN %s with no reason given. The "
                    "report will show it as excluded without explanation."
                    % ein)

    # ---- 4. signals -------------------------------------------------
    signals = p.get("signals") or []
    signals = [s for s in signals if isinstance(s, dict)
               and (s.get("name") or "").strip()]
    if not signals:
        errors.append(
            "No signals are defined. A signal is one yes/no test applied to "
            "every grant, and the scan needs at least one to look for. See "
            "the commented examples in profiles/TEMPLATE.yaml.")

    seen = set()
    for i, s in enumerate(signals, 1):
        sname = (s.get("name") or "").strip()
        where = "signal %d (%s)" % (i, sname or "unnamed")

        if sname in seen:
            errors.append(
                "Two signals are both named %r. Signal names must be unique, "
                "because categories refer to them by name." % sname)
        seen.add(sname)

        mo = (s.get("match_on") or "").strip().lower()
        if mo not in VALID_MATCH_ON:
            errors.append(
                "%s has match_on: %r. It must be one of: recipient, purpose, "
                "both.\n"
                "     recipient = test the grantee's name\n"
                "     purpose   = test what the money was for\n"
                "     both      = test them together"
                % (where, s.get("match_on")))

        inc = s.get("include") or []
        if not inc:
            errors.append(
                "%s has an empty include list, so it can never match "
                "anything. Either give it terms or delete the signal."
                % where)
        else:
            short = [t for t in inc
                     if isinstance(t, str)
                     and len(t.rstrip("*")) < MIN_TERM_LEN
                     and t.rstrip("*").lower() not in SHORT_TERM_ALLOW]
            if short:
                errors.append(
                    "%s includes very short terms: %s\n"
                    "     Terms under %d characters match far too much -- "
                    '"art" matches "Bartlesville". Either lengthen them, or '
                    "add them to SHORT_TERM_ALLOW in fundscan/profile.py if "
                    "they really are meaningful abbreviations."
                    % (where, ", ".join(repr(t) for t in short), MIN_TERM_LEN))

        for t in list(inc) + list(s.get("exclude") or []):
            if not isinstance(t, str):
                errors.append(
                    "%s has a term that isn't text: %r. Quote it." % (where, t))

        if not (s.get("note") or "").strip():
            warnings.append(
                "%s has no note. The note explains why the signal exists and "
                "is printed in the report -- worth writing." % where)

    # ---- 5. categories ----------------------------------------------
    cats = p.get("categories") or []
    cats = [c for c in cats if isinstance(c, dict)
            and (c.get("name") or "").strip()]
    if not cats:
        errors.append(
            "No categories are defined. A category combines signals into the "
            "finding you actually want. See profiles/TEMPLATE.yaml.")

    for i, c in enumerate(cats, 1):
        cname = (c.get("name") or "").strip()
        where = "category %d (%s)" % (i, cname or "unnamed")
        req = c.get("requires") or []
        forb = c.get("forbids") or []

        if not req and not forb:
            errors.append(
                "%s neither requires nor forbids any signal, so it would "
                "match every grant. Give it at least one condition." % where)

        for ref in list(req) + list(forb):
            if ref not in seen:
                errors.append(
                    "%s refers to a signal named %r, but no such signal is "
                    "defined. Signals present: %s"
                    % (where, ref, ", ".join(sorted(seen)) or "(none)"))

        overlap = set(req) & set(forb)
        if overlap:
            errors.append(
                "%s both requires and forbids %s, so it can never match."
                % (where, ", ".join(sorted(overlap))))

        if c.get("local_only") and not (geo.get("recipient_cities") or []):
            errors.append(
                "%s sets local_only: true, but geography.recipient_cities is "
                "empty, so nothing counts as local and the category will "
                "always be empty. Either list the cities or set "
                "local_only: false." % where)

        if not (c.get("description") or "").strip():
            warnings.append(
                "%s has no description. That text is printed in the report as "
                "the definition of the category -- a board member reading it "
                "needs to know what the label means." % where)

    # ---- 6. ranking -------------------------------------------------
    r = p.get("ranking") or {}
    w = r.get("weights") or {}
    if isinstance(w, dict):
        for k in w:
            if k not in seen:
                warnings.append(
                    "ranking.weights gives a score to %r, which is not a "
                    "defined signal. It will be ignored." % k)
    else:
        errors.append("ranking.weights must be pairs of  SIGNAL_NAME: number")

    if errors:
        _fail(errors)

    p["_warnings"] = warnings
    p["_signals"] = signals
    p["_categories"] = cats
    p["_path"] = os.path.abspath(path)
    return p


def is_approved(p):
    """Has a human signed off on this question?"""
    return bool(((p.get("sign_off") or {}).get("approved")) is True)


def preflight(p):
    """Read the profile back in plain English, before any data is touched.

    The point is to make a half-specified question obvious to a person who
    has never seen the YAML. If this text doesn't describe what you meant
    to ask, the profile is wrong -- and finding that out here costs
    seconds, where finding it out in a finished report costs a rewrite.
    """
    geo = p.get("geography") or {}
    f = p.get("funders") or {}
    r = p.get("ranking") or {}
    out = p.get("output") or {}
    sigs = p.get("_signals", [])
    cats = p.get("_categories", [])
    L, add = [], None
    L = []
    add = L.append

    add("=" * 70)
    add("PREFLIGHT -- what this scan will actually do")
    add("=" * 70)
    add("")
    add("THE QUESTION BEING ASKED")
    add("  %s" % " ".join((p.get("research_question") or "").split()))
    add("")

    add("WHERE IT WILL LOOK")
    add("  Private foundations filing a 990-PF in: %s"
        % ", ".join(geo.get("funder_states") or []))
    add("  Holding assets between $%s and $%s"
        % (format(int(f.get("assets_min") or 0), ","),
           format(int(f.get("assets_max") or 0), ",")))
    add("  Tax years %s"
        % ", ".join(str(y) for y in (f.get("filing_years") or [])))
    cities = geo.get("recipient_cities") or []
    if cities:
        add("  Grants counted as LOCAL if the recipient is in: %s"
            % ", ".join(cities))
    else:
        add("  No local-recipient filter -- every grantee counts as local.")
    excl = f.get("exclude") or {}
    if excl:
        add("")
        add("  Deliberately left out:")
        for ein, why in excl.items():
            add("    EIN %-12s %s" % (ein, " ".join(str(why).split())[:90]))
    add("")

    add("WHAT IT WILL TREAT AS A SIGNAL")
    for s in sigs:
        mo = (s.get("match_on") or "both").lower()
        target = {"recipient": "the grantee's NAME",
                  "purpose": "what the money was FOR",
                  "both": "name and purpose together"}[mo]
        add("  %s -- looks at %s" % (s["name"], target))
        inc = s.get("include") or []
        add("     matches: %s" % ", ".join(inc[:12])
            + (" ... (%d more)" % (len(inc) - 12) if len(inc) > 12 else ""))
        exc = s.get("exclude") or []
        if exc:
            add("     but NOT: %s" % ", ".join(exc))
        else:
            add("     but NOT: (nothing excluded -- expect false positives)")
    add("")

    add("WHAT IT WILL COUNT AS A FINDING")
    for c in cats:
        bits = []
        if c.get("requires"):
            bits.append("has " + " AND ".join(c["requires"]))
        if c.get("forbids"):
            bits.append("does NOT have " + " or ".join(c["forbids"]))
        if c.get("local_only"):
            bits.append("recipient is local")
        add("  %s" % c["name"])
        add("     a grant counts if it: %s" % "; ".join(bits))
        if (c.get("description") or "").strip():
            add("     meaning: %s"
                % " ".join(c["description"].split())[:150])
    add("")

    add("HOW IT WILL RANK FUNDERS")
    w = r.get("weights") or {}
    if w:
        add("  Points per signal: %s"
            % ", ".join("%s=%s" % kv for kv in sorted(w.items())))
    else:
        add("  Every signal worth 1 point (no weights set).")
    if r.get("require_recent"):
        add("  ONLY signals appearing in a funder's most recent year count.")
    else:
        add("  Signals count from any year in range.")
    if r.get("grant_ceiling"):
        add("  Grants above $%s ignored when judging 'our scale'."
            % format(int(r["grant_ceiling"]), ","))
    add("  Fewer than %s matching grants is flagged as too thin to be a "
        "pattern." % (out.get("min_grants_to_rank") or 1))
    add("")

    add("WHAT THIS CANNOT TELL YOU")
    add("  IRS filings become public 12-24 months after the tax year ends,")
    add("  so nothing here describes what a funder is doing right now.")
    add("  Keyword matches are candidates, not conclusions -- every hit")
    add("  must be read before it is quoted.")
    add("  A ranking reflects the weights above. Change them and the order")
    add("  changes; it is not an objective measure of fit.")
    add("")

    for warn in p.get("_warnings", []):
        add("  NOTE: %s" % " ".join(warn.split()))
    if p.get("_warnings"):
        add("")

    so = p.get("sign_off") or {}
    add("=" * 70)
    if is_approved(p):
        add("APPROVED by %s on %s -- the scan will run."
            % (so.get("approved_by") or "(unnamed)",
               so.get("approved_date") or "(undated)"))
    else:
        add("NOT YET APPROVED -- the scan will refuse to run.")
        add("")
        add("If the above describes the question you meant to ask, approve")
        add("it from Terminal. You will be asked to confirm and give your name:")
        add("    python3 -m fundscan.approve %s"
            % os.path.relpath(p["_path"]) if p.get("_path")
            else "    python3 -m fundscan.approve profiles/<name>.yaml")
    add("=" * 70)
    return "\n".join(L)


def describe(p):
    """A short human-readable summary of what a profile will do."""
    geo = p.get("geography") or {}
    f = p.get("funders") or {}
    lines = [
        "Profile:  %s" % p.get("profile_name"),
        "Question: %s" % p.get("research_question"),
        "",
        "Scanning private foundations in: %s"
        % ", ".join(geo.get("funder_states") or []),
        "Assets between $%s and $%s"
        % (format(int(f.get("assets_min") or 0), ","),
           format(int(f.get("assets_max") or 0), ",")),
        "Tax years: %s"
        % ", ".join(str(y) for y in (f.get("filing_years") or [])),
    ]
    cities = geo.get("recipient_cities") or []
    lines.append("Local recipients: %s"
                 % (", ".join(cities) if cities else "(anywhere)"))
    lines.append("")
    lines.append("Signals: %s"
                 % ", ".join(s["name"] for s in p.get("_signals", [])))
    for c in p.get("_categories", []):
        bits = []
        if c.get("requires"):
            bits.append("requires " + " + ".join(c["requires"]))
        if c.get("forbids"):
            bits.append("forbids " + " + ".join(c["forbids"]))
        if c.get("local_only"):
            bits.append("local recipients only")
        lines.append("  %-24s %s" % (c["name"], "; ".join(bits)))
    return "\n".join(lines)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: python3 profile.py <profile.yaml>")
    try:
        prof = load(sys.argv[1])
    except ProfileError as e:
        sys.exit("\nPROFILE NOT USABLE\n\n%s" % e)
    print(describe(prof))
    for warn in prof.get("_warnings", []):
        print("\nNOTE: %s" % warn)
    print("\nProfile is valid.")
