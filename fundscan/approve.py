#!/usr/bin/env python3
"""
approve.py -- read a profile back in plain English, then sign it off.

    python3 -m fundscan.approve profiles/<name>.yaml

Prints the preflight (the same text as  scan --dry-run), then asks whether
to approve the profile. On "yes" it shows the time, asks for the approver's
name, and records both in the profile's sign_off block. Everything else in
the file, comments included, is left exactly as it was.

The approval gate exists so that a person, not a script and not Claude,
decides that a profile asks the right question. So this command only asks
when a person is typing at a terminal. Run from a script, a pipe or an AI
assistant's shell, it prints the preflight and approves nothing.
"""

import datetime
import json
import os
import re
import sys

if __package__ in (None, ""):
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from fundscan import profile as profile_mod
else:
    from . import profile as profile_mod

try:
    import yaml
except ImportError:                      # profile.py already explains this
    yaml = None

YES = {"y", "yes"}
KEYS = ("approved", "approved_by", "approved_date")


def timestamp(now=None):
    """Local date, time and time zone, e.g. '2026-12-07 15:31 CST'."""
    now = now or datetime.datetime.now().astimezone()
    return now.strftime("%Y-%m-%d %H:%M %Z").strip()


def set_sign_off(text, name, stamp):
    """Return the profile text with its sign_off block set to approved.

    Works on the text, line by line, rather than re-writing the YAML from
    parsed data, because re-writing would throw away every comment in the
    file -- and the comments are where the researcher's reasoning lives.
    """
    nl = "\r\n" if "\r\n" in text else "\n"
    lines = text.split(nl)
    values = {
        "approved": "true",
        "approved_by": json.dumps(name, ensure_ascii=False),
        "approved_date": json.dumps(stamp, ensure_ascii=False),
    }

    start = None
    for i, line in enumerate(lines):
        if re.match(r"^sign_off\s*:", line):
            start = i
            break

    if start is None:
        # No block at all: put one above the first real line of the file.
        at = 0
        for i, line in enumerate(lines):
            if line.strip() and not line.lstrip().startswith("#"):
                at = i
                break
        block = ["sign_off:"] + ["  %s: %s" % (k, values[k]) for k in KEYS] + [""]
        return nl.join(lines[:at] + block + lines[at:])

    # "sign_off: {}" or "sign_off: null" on one line -- normalise it.
    lines[start] = "sign_off:"

    end = start + 1
    while end < len(lines):
        line = lines[end]
        if line.strip() and not line.startswith((" ", "\t")) \
                and not line.lstrip().startswith("#"):
            break
        end += 1

    indent = "  "
    found = {}
    for i in range(start + 1, end):
        m = re.match(r"^(\s+)(approved|approved_by|approved_date)\s*:", lines[i])
        if m:
            indent = m.group(1)
            found[m.group(2)] = i
    for k, i in found.items():
        lines[i] = "%s%s: %s" % (indent, k, values[k])
    missing = [k for k in KEYS if k not in found]
    if missing:
        lines[start + 1:start + 1] = ["%s%s: %s" % (indent, k, values[k])
                                      for k in missing]
    return nl.join(lines)


def _without_sign_off(text):
    data = yaml.safe_load(text) or {}
    if isinstance(data, dict):
        data.pop("sign_off", None)
    return data


def approve_file(path, name, stamp):
    """Record an approval in the profile at `path`.

    Refuses, and leaves the file untouched, unless the result is a valid
    profile that is approved, carries the name and time given, and is
    otherwise identical to what was there before.
    """
    name = " ".join((name or "").split())
    if not name:
        raise profile_mod.ProfileError(
            "No name was given, so the profile was not approved. An approval "
            "has to say who gave it.")

    with open(path, "r", encoding="utf-8", newline="") as fh:
        before = fh.read()
    after = set_sign_off(before, name, stamp)

    try:
        ok = _without_sign_off(after) == _without_sign_off(before)
        so = (yaml.safe_load(after) or {}).get("sign_off") or {}
        ok = ok and so.get("approved") is True \
            and so.get("approved_by") == name \
            and so.get("approved_date") == stamp
    except yaml.YAMLError:
        ok = False
    if not ok:
        raise profile_mod.ProfileError(
            "Could not record the approval in %s without changing the rest "
            "of the file, so nothing was written. Open the file and set the "
            "sign_off block by hand:\n"
            "    sign_off:\n      approved: true\n"
            "      approved_by: %s\n      approved_date: %s"
            % (path, json.dumps(name), json.dumps(stamp)))

    with open(path, "w", encoding="utf-8", newline="") as fh:
        fh.write(after)
    return profile_mod.load(path)


def interactive(path, ask=input, say=print, is_terminal=None, now=None):
    """Show the preflight and, if a person is there, offer to approve.

    Returns 0 when the profile is approved at the end, 1 otherwise.
    """
    prof = profile_mod.load(path)
    say(profile_mod.preflight(prof))

    if profile_mod.is_approved(prof):
        return 0

    if is_terminal is None:
        is_terminal = sys.stdin.isatty() and sys.stdout.isatty()
    if not is_terminal:
        say("\nNothing was approved. Approval is asked for only when a "
            "person is typing at a terminal.\nRun this yourself, in "
            "Terminal:\n    python3 -m fundscan.approve %s" % path)
        return 1

    say("")
    try:
        answer = ask("Does the above describe the question you meant to "
                     "ask? Approve this profile? [yes/no]: ")
        if answer.strip().lower() not in YES:
            say("\nNot approved. Nothing was changed.")
            return 1
        stamp = timestamp(now)
        say("\nApproval time: %s" % stamp)
        name = ask("Your name: ")
    except (EOFError, KeyboardInterrupt):
        say("\n\nNot approved. Nothing was changed.")
        return 1

    if not name.strip():
        say("\nNo name given. Not approved. Nothing was changed.")
        return 1

    prof = approve_file(path, name, stamp)
    so = prof.get("sign_off") or {}
    say("\nAPPROVED by %s on %s." % (so.get("approved_by"),
                                    so.get("approved_date")))
    say("Recorded in %s" % prof["_path"])
    say("\nNext:\n    python3 -m fundscan.irs fetch %s\n"
        "    python3 -m fundscan.scan %s" % (path, path))
    return 0


def main():
    if len(sys.argv) != 2 or sys.argv[1] in ("-h", "--help"):
        sys.exit("usage: python3 -m fundscan.approve profiles/<name>.yaml\n\n"
                 "Prints what the profile will search for, in plain English, "
                 "then asks whether to approve it.")
    try:
        return interactive(sys.argv[1])
    except profile_mod.ProfileError as e:
        sys.exit("\nPROFILE NOT USABLE\n\n%s" % e)


if __name__ == "__main__":
    sys.exit(main())
