# fundscan

fundscan shows a nonprofit which private foundations have paid for work
like theirs, using the grant records every private foundation files with
the IRS.

## What it does for a local nonprofit

A small organization usually looks for funders by reading foundation
websites, asking around, or paying for a grants database. Those sources
say what a foundation is interested in. fundscan reports what a foundation
paid for: which organizations received money, how much, in which year, and
for what stated purpose.

With it, a nonprofit can answer questions such as:

- Which foundations in our state have funded organizations like ours?
- Who funds general operations, and who only funds buildings?
- What size of grant does each foundation usually write?
- Which foundations have funded our peers every year, and which did so once?
- Has anyone already funded us?

The result is a ranked list of foundations with the evidence beside each
one, so a board or a grant writer can decide where to spend their time.

## Scanning IRS Form 990-PF 

Every private foundation in the United States files IRS Form 990-PF each
year. The form lists each grant the foundation paid: the recipient, the
recipient's address, the amount, and the purpose. These filings are public.

fundscan reads three public sources:

- the IRS Exempt Organizations Business Master File, which lists every
  private foundation in a state;
- the IRS e-file index, which lists every filing a foundation has submitted;
- the filings themselves, as XML, from the GivingTuesday public mirror of
  IRS e-file data.

## The logic it uses

1. It takes every private foundation in the state(s) you name, within the
   asset range you set.
2. It reads every grant those foundations paid in the tax years you choose.
3. It checks each filing against its own declared grant total. A filing
   whose grants do not add up is flagged.
4. It tests each grant it finds against your signals. A signal is a named list of
   keywords, such as THEATRE, CONSERVATION, or OPERATIONS, matched against the recipient's
   name, the grant purpose, or both. Each signal also has a list of terms
   that cancel a match.
5. It sorts matching grants into your categories. A category says which
   signals a grant must have, which it must not have, and whether the
   recipient must be local. "Local theatre, operating support, not capital"
   is one category.
6. It ranks foundations by their weighted signal hits, using the weights
   you set, and reports each foundation's grant count and median grant.

## How it works

1. **Profile.** Each research question is a YAML file: geography,
   foundation asset range, tax years, keyword signals with include and
   exclude lists, the categories that count as findings, and ranking
   weights. A new question means a new profile, never a code change.
2. **Approval gate.** The scan refuses to run until a person approves
   the profile. `python3 -m fundscan.approve` prints the question back in
   plain English, asks whether to approve it, and records the approver's
   name and the time.
3. **Fetch** (`irs.py`, needs internet). It lists every private foundation
   in the chosen states from the IRS Business Master File, finds their
   filings in the IRS index, and downloads each Form 990-PF as XML from the
   GivingTuesday mirror into `cache/`. Filings are downloaded once and
   never again.
4. **Scan** (`scan.py`, offline). It extracts every grant paid (pledges are
   kept separate), checks each filing's grants against the filing's own
   declared total, applies the signals to recipient names and grant
   purposes, and ranks foundations by weighted hits.
5. **Output.** `report.txt`, `foundations.csv`, `category_hits.csv` (every
   hit with the words that matched and the full grant purpose), plus the
   raw grant lists. Each number traces to its source filing on ProPublica.
6. **Tests** (`verify.py`). A suite of unit tests, each confirmed to fail
   when the code is deliberately broken, plus an audit of the latest scan
   output.

## What you need

- Python 3.10 or later
- PyYAML
- An internet connection for the download step

```bash
git clone https://github.com/Spark-Collaborative-LLC/fundscan.git
cd fundscan
python3 -m pip install -r requirements.txt
```

## Files you provide and files it creates

**You provide** (none of these are tracked by git):

| File | Required | What it is |
|---|---|---|
| `profiles/<name>.yaml` | Yes | Your research question. Copy `profiles/sample.yaml`, fill in `profiles/TEMPLATE.yaml`, or generate one with the intake form in `intake/`. |
| A candidates CSV | No | A fixed list of foundations to scan, with columns `ein`, `name`, `assets`, `city`, `state`. Name it in the profile's `candidates_file`. Leave that blank to scan every private foundation in your states. |

**The software creates:**

| Folder | Created by | Contents |
|---|---|---|
| `cache/` | The fetch step | The IRS foundation list for each state, the filing index for each year, and one XML file per filing. A full state can run to thousands of files. Keep it: it is what lets the scan run offline. |
| `out/<profile_name>/` | The scan step | `report.txt`, `category_hits.csv`, `foundations.csv`, `grants_local.csv`, `grants_all.csv`, `top_recipients.csv`, `data_quality.csv`, `run_summary.json`. Each scan overwrites the folder for that profile, so copy it first if you want to compare runs. |

## Configure: write a profile

A profile is one YAML file in `profiles/`. It holds the whole question.

```bash
cp profiles/sample.yaml profiles/my-question.yaml
```

`profiles/sample.yaml` is a filled-in example. `profiles/TEMPLATE.yaml` is
the blank form, with a note explaining every field. If you would like to
answer plain questions instead of editing YAML, use the intake form
described below.

Your own profiles are ignored by git (see `.gitignore`), so your research
questions stay on your machine.

| Section | What it sets |
|---|---|
| `sign_off` | The approval gate. The scan refuses to run until `approved: true`. Set it with `python3 -m fundscan.approve`. |
| `profile_name`, `research_question` | A short label (names the output folder) and the question in one sentence. |
| `applicant` | Who is asking, and the range of grant size you would request. |
| `geography` | `funder_states`: where the foundations are based. `recipient_cities`: which recipients count as local. The two are independent. |
| `funders` | Asset range, tax years to read, an optional `candidates_file` (a CSV of specific foundations by EIN), and foundations to exclude. |
| `signals` | Named keyword lists. Each has `include` terms, `exclude` terms, and `match_on`: `recipient` (the grantee's name), `purpose` (what the grant was for), or `both`. End a term with `*` for a prefix match. |
| `categories` | What counts as a finding: the signals a grant must have (`requires`), must not have (`forbids`), and whether the recipient must be local. |
| `ranking` | The weight each signal carries when foundations are ranked. |
| `output` | How many foundations to list, and the fewest grants a foundation needs to be ranked. |

## The intake form

`intake/funder-scan-intake.html` is a one-page form that writes a profile
from plain questions. Use it when the person with the research question is
not the person who will run the software, or to get a first draft of a
profile without editing YAML by hand.

1. Open `intake/funder-scan-intake.html` in a web browser. It is a single
   self-contained file, so you can also upload it to any web host and send
   people the link.
2. Answer the questions: who is asking, the fields of work a funder should
   have paid for, the kind of support you need, organizations like yours,
   the cities that count as local, and the states whose foundations to
   scan. "Fill in an example" shows a completed form.
3. Click "Make my search file". The page shows the search in plain words
   under "Check that this asks the right question". Read it.
4. Click "Download the file" and move the downloaded `.yaml` file into
   `profiles/`. Or click "Copy the text" and paste it into a new file
   there, named after the profile and ending in `.yaml`.
5. Continue with "Run" below.

**Where your answers go.** The page itself sends nothing; your answers
stay in your browser until you copy them. The form was built as the intake
for Earthseed Technology, the consultancy that wrote fundscan, and its
on-screen text asks you to send the finished file to Earthseed so they can
run the scan for you. If you do that, the file you send contains your
organization's name, contact name, email address and everything else you
typed. If you are running fundscan yourself, save the file in `profiles/`
and send it to no one.

**What it needs.** Any current web browser. The page loads its two fonts
from Google Fonts and falls back to the browser's own fonts when offline.
Opened inside the Claude app, the download button uses that app's save
prompt and saves a `.txt` file; rename it to end in `.yaml`.

**Adapting the form.** It ships with one metro area's city list and
Earthseed's wording. To make it yours, edit the `TULSA_METRO` city list,
the text in the page header, intro and footer, and the `SECTORS`,
`POPULATIONS` and `MONEY` lists (each entry is a label plus the keywords
that become a signal). `intake/gen.js` holds the same profile generator as
a standalone JavaScript module for testing or for use from Node; if you
change the keyword lists in the HTML file, make the same change there.

## Run

Run every command from the repository folder.

**1. Check the profile.**

```bash
python3 -m fundscan.profile profiles/my-question.yaml
```

**2. Read the preflight and approve.**

```bash
python3 -m fundscan.approve profiles/my-question.yaml
```

This prints the preflight: in plain English and without touching any data,
what will be searched, what each signal matches, and what the data cannot
show. Then it asks whether to approve the profile.

- Answer `yes` and it shows the time and asks for your name. Both are
  written to the profile's `sign_off` block, for example
  `approved_by: "Ada Reyes"` and `approved_date: "2026-12-07 15:31 CST"`.
  Nothing else in the file changes, comments included.
- Any other answer, or a blank name, leaves the profile unapproved and the
  file untouched.
- A profile that is already approved shows who approved it and when, and
  asks nothing.

The question is asked only when a person is typing at a terminal. Run from
a script or by an AI assistant, the command prints the preflight and
approves nothing. You can also approve by hand, by setting
`approved: true` under `sign_off` in the profile.

To read the preflight without being asked anything:

```bash
python3 -m fundscan.scan --dry-run profiles/my-question.yaml
```

**3. Download the filings.** This step needs the internet. Everything is
saved in `cache/`, so an interrupted run picks up where it stopped and a
filing is never downloaded twice.

```bash
python3 -m fundscan.irs fetch profiles/my-question.yaml
```

Add `--refresh` to re-check the IRS lists for new foundations and filings.
Without it, saved lists are re-checked once they are a year old.

**4. Scan.** This step works offline and takes the same input to the same
output every time, so you can adjust a profile and run it again freely.

```bash
python3 -m fundscan.scan profiles/my-question.yaml
```

**5. Read the results** in `out/<profile_name>/`:

| File | Contents |
|---|---|
| `report.txt` | The summary: what was read, how far to trust it, and the ranked foundations. Start here. |
| `category_hits.csv` | Every grant that matched a category, with the words that matched, the full grant purpose, and a link to the filing. |
| `foundations.csv` | One row per foundation, scored. |
| `grants_local.csv` | Every grant to a local recipient. |
| `grants_all.csv` | Every grant read. |
| `top_recipients.csv` | The organizations that received the most. |
| `data_quality.csv` | One row per filing: whether its grants add up to its own declared total. |
| `run_summary.json` | The counts for the run. |

**6. Read `category_hits.csv` before trusting the ranking.** Keyword
matches are candidates. A search for faith-based publishing once matched a
children's hospital on the words "saint" and "research". Add false matches
to the signal's `exclude` list and scan again.

If you change the question itself (geography, asset range, what a signal
means), read the preflight again before running. Editing an approved
profile does not clear its approval.

## Test

```bash
python3 -m fundscan.verify
```

This runs the unit tests and audits the most recent scan output. Run it
after any change to the code.

### Optional: run the tests automatically in Claude Code

If you work on fundscan with Claude Code, `setup/` holds a sample hook that
runs the test suite before any task that changed the code or a profile can
be marked complete. An instruction such as "run the tests before you
finish" can be skipped; a hook is code and runs every time. A hook runs
shell commands on your computer, so you install it yourself, from the
repository folder:

```bash
mkdir -p .claude/hooks
cp setup/test-before-complete.sh .claude/hooks/
cp setup/settings.json .claude/
chmod +x .claude/hooks/test-before-complete.sh
```

If you already have a `.claude/settings.json`, copy the `TaskCompleted`
block from `setup/settings.json` into it instead of replacing the file.
Check the hook with this command, which should end in `0 failed`:

```bash
FUNDSCAN_ALWAYS_TEST=1 .claude/hooks/test-before-complete.sh < /dev/null && echo "PASS"
```

When a task completes, the hook checks whether any `.py` file under
`fundscan/` or `.yaml` file under `profiles/` has changed since it was
installed. If so, it runs the tests: a pass lets the task complete and a
failure blocks it. If nothing changed it does nothing. Set
`FUNDSCAN_ALWAYS_TEST=1` to run the tests every time.

## What the data can and cannot show

- **It is 12 to 24 months old.** Filings become public long after the tax
  year ends. Results describe what a foundation did, and say nothing about
  what it is doing now.
- **Private foundations only.** Community foundations, donor-advised funds
  and other public charities file Form 990, which this tool does not read.
- **Paid grants only.** Pledges approved for future payment are kept out
  of the totals.
- **Each filing is checked** against its own declared grant total. A gap
  over 2% is flagged in `data_quality.csv`.
- **A foundation reporting no grants is a flag.** Large ones are listed in
  the report for a manual look.
- **Rankings depend on the weights in your profile.** Change the weights
  and the order changes.
- **One or two grants is not a pattern.**

## Design notes

Why fundscan is built the way it is, for anyone who adapts it or changes
the code.

**Download and analysis are separate steps.** `irs.py fetch` needs the
internet and fills `cache/`. `scan.py` reads only the cache, so the
analysis gives the same answer every time and can be repeated freely. The
download can run on one machine and the analysis on another.

**The profile is the whole interface.** If a new question seems to need a
code change, extend the profile format instead of adding a special case.

**`match_on` separates the recipient from the purpose.** "Gave to a
church" and "gave to a church for publishing" are different findings.

**Keyword matches are candidates.** On the first project, nine grants
appeared to match a search for faith-based scholarly work, and one was
real. A children's research hospital matched on "saint" and "research", a
museum on "library", a recording studio on "church", and tuition aid on
"scholarships". That is why every signal has an `exclude` list, and why
every reported hit carries the words that matched and the full grant
purpose. A search that finds almost nothing is also a finding: it can mean
you are asking funders to do something they have not recently done.

**The approval gate is code.** A half-specified question produces a
confident, well-formatted, wrong answer. The scan writes nothing until a
person approves the profile. Approval is the researcher's signature on
the question, so an assistant or a script should never give it: the
approve command asks only when a person is typing at a terminal, and it
records that person's name and the time. Tightening
an exclude list does not need new approval. Changing the question does.

**Tests must be able to fail.** Deliberate bugs were introduced to see
whether the tests caught them. Two tests passed against broken code: one
never exercised the exclusion logic it was meant to guard, and nothing
tested negative amounts (returned grants), which inflate totals if the
minus sign is dropped. When you add a feature, write the test, then break
the code on purpose and confirm the test fails.

**Run the fetch step again after changing which foundations are scanned.**
The filing index is cached under a key made from the set of foundations it
was built for. Change the states, the asset range or the candidates file
and the scan will find no index until the fetch step rebuilds it.

**Paid and approved grants are separate groups in the filing.** They are
matched by exact name, because loose matching counts pledges as payments
and inflates every total without an error.

**Foundation lists come from the IRS Business Master File,** one CSV per
state, keeping organizations the IRS classifies as private foundations or
requires to file a 990-PF. The list changes: a foundation present in one
download can be absent from the next. If results shrink after a refresh,
compare the foundation counts in `run_summary.json` between runs, and use
a `candidates_file` to pin specific foundations by EIN.

**The asset range is applied to the IRS list's asset figure,** which can
differ from the figure in the foundation's own filing. A floor set too
high drops small family foundations that write small grants.

**About half the filings begin with a byte-order mark.** They are read
correctly; an early version rejected them as "not XML" and lost the most
recent years.

**Saved IRS lists are refreshed once they are a year old,** or at once
with `fetch --refresh`. Filings never change and are never downloaded
twice. A failed refresh keeps the saved copy.

**A one-year spike may be an anniversary or a campaign.** Check how grants
are spread across years before calling anything a trend.

**Community foundations can still appear as recipients.** Large transfers
into one are worth noticing: it may be how money for a cause travels in
your city.

## Where the data comes from

- Foundation lists: IRS Exempt Organizations Business Master File
  (`https://www.irs.gov/pub/irs-soi/`)
- Filing index: IRS Form 990 series e-file index
  (`https://apps.irs.gov/pub/epostcard/990/xml/`)
- Filings: the GivingTuesday public mirror of IRS e-file XML
  (`https://gt990datalake-rawdata.s3.amazonaws.com/`)
- Result links open the filing on ProPublica Nonprofit Explorer
  (`https://projects.propublica.org/nonprofits/`)

## Layout

```
fundscan/profile.py     load and validate a profile; preflight; approval check
fundscan/approve.py     show the preflight, ask a person to approve, record it
fundscan/irs.py         download filings and parse the 990-PF XML
fundscan/scan.py        signals, categories, ranking, reports
fundscan/verify.py      the test suite
profiles/TEMPLATE.yaml  the blank profile, with notes on every field
profiles/sample.yaml    a filled-in example
intake/                 the intake form and its profile generator
setup/                  sample Claude Code test hook
```

## License

MIT. See `LICENSE`.
