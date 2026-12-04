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

## The record it scans

Every private foundation in the United States files IRS Form 990-PF each
year. The form lists each grant the foundation paid: the recipient, the
recipient's address, the amount, and the purpose. These filings are public.

fundscan reads three public sources:

- the IRS Exempt Organizations Business Master File, which lists every
  private foundation in a state;
- the IRS e-file index, which lists every filing a foundation has submitted;
- the filings themselves, as XML, from the GivingTuesday public mirror of
  IRS e-file data.

It needs no account, no subscription and no API key.

## The logic it uses

1. It takes every private foundation in the states you name, within the
   asset range you set.
2. It reads every grant those foundations paid in the tax years you choose.
   Pledges for future years are kept out.
3. It checks each filing against its own declared grant total. A filing
   whose grants do not add up is flagged.
4. It tests each grant against your signals. A signal is a named list of
   keywords, such as THEATRE or OPERATING, matched against the recipient's
   name, the grant purpose, or both. Each signal also has a list of terms
   that cancel a match.
5. It sorts matching grants into your categories. A category says which
   signals a grant must have, which it must not have, and whether the
   recipient must be local. "Local theatre, operating support, not capital"
   is one category.
6. It ranks foundations by their weighted signal hits, using the weights
   you set, and reports each foundation's grant count and median grant.

Nothing about a research question is written into the code. The question
lives in one profile file, so a new question means a new profile.

## How it works

1. **Profile.** Each research question is a YAML file: geography,
   foundation asset range, tax years, keyword signals with include and
   exclude lists, the categories that count as findings, and ranking
   weights. A new question means a new profile, never a code change.
2. **Approval gate.** The scan refuses to run until you set
   `approved: true` in the profile. A dry run first prints the question
   back in plain English so you can check it.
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
git clone https://github.com/chimchim237/fundscan.git
cd fundscan
python3 -m pip install -r requirements.txt
```

## Configure: write a profile

A profile is one YAML file in `profiles/`. It holds the whole question.

```bash
cp profiles/sample.yaml profiles/my-question.yaml
```

`profiles/sample.yaml` is a filled-in example. `profiles/TEMPLATE.yaml` is
the blank form, with a note explaining every field.

Your own profiles are ignored by git (see `.gitignore`), so your research
questions stay on your machine.

| Section | What it sets |
|---|---|
| `sign_off` | The approval gate. The scan refuses to run until `approved: true`. |
| `profile_name`, `research_question` | A short label (names the output folder) and the question in one sentence. |
| `applicant` | Who is asking, and the range of grant size you would request. |
| `geography` | `funder_states`: where the foundations are based. `recipient_cities`: which recipients count as local. The two are independent. |
| `funders` | Asset range, tax years to read, an optional `candidates_file` (a CSV of specific foundations by EIN), and foundations to exclude. |
| `signals` | Named keyword lists. Each has `include` terms, `exclude` terms, and `match_on`: `recipient` (the grantee's name), `purpose` (what the grant was for), or `both`. End a term with `*` for a prefix match. |
| `categories` | What counts as a finding: the signals a grant must have (`requires`), must not have (`forbids`), and whether the recipient must be local. |
| `ranking` | The weight each signal carries when foundations are ranked. |
| `output` | How many foundations to list, and the fewest grants a foundation needs to be ranked. |

## Run

Run every command from the repository folder.

**1. Check the profile.**

```bash
python3 -m fundscan.profile profiles/my-question.yaml
```

**2. Read the preflight.** It prints, in plain English and without touching
any data, what will be searched, what each signal matches, and what the
data cannot show.

```bash
python3 -m fundscan.scan --dry-run profiles/my-question.yaml
```

**3. Approve.** When the preflight describes the question you meant, set
`approved: true` under `sign_off` in your profile.

**4. Download the filings.** This step needs the internet. Everything is
saved in `cache/`, so an interrupted run picks up where it stopped and a
filing is never downloaded twice.

```bash
python3 -m fundscan.irs fetch profiles/my-question.yaml
```

Add `--refresh` to re-check the IRS lists for new foundations and filings.
Without it, saved lists are re-checked once they are a year old.

**5. Scan.** This step works offline and takes the same input to the same
output every time, so you can adjust a profile and run it again freely.

```bash
python3 -m fundscan.scan profiles/my-question.yaml
```

**6. Read the results** in `out/<profile_name>/`:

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

**7. Read `category_hits.csv` before trusting the ranking.** Keyword
matches are candidates. A search for faith-based publishing once matched a
children's hospital on the words "saint" and "research". Add false matches
to the signal's `exclude` list and scan again.

If you change the question itself (geography, asset range, what a signal
means), read the preflight again before running.

## Test

```bash
python3 -m fundscan.verify
```

This runs the unit tests and audits the most recent scan output. Run it
after any change to the code.

`setup/` holds an optional Claude Code hook that runs the tests before a
task can be marked complete. Copy `setup/settings.json` to
`.claude/settings.json` and `setup/test-before-complete.sh` to
`.claude/hooks/` to use it.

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
fundscan/irs.py         download filings and parse the 990-PF XML
fundscan/scan.py        signals, categories, ranking, reports
fundscan/verify.py      the test suite
profiles/TEMPLATE.yaml  the blank profile, with notes on every field
profiles/sample.yaml    a filled-in example
setup/                  optional Claude Code test hook
```
