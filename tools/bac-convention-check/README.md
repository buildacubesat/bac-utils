# bac-convention-check v0.4.0

Build a CubeSat – scans a repository for drift from the BAC conventions and prints a report that can go straight into a review or an LLM session. It is the linter this monorepo runs in CI on itself.

Rules are data, not code: two sets ship with the tool. `guide` encodes the BAC Project & Tooling Guide and the BAC Interface Design Guide (typography, naming, licensing, packaging, versioning, README structure, URLs, terminology, American spelling, Title Case headings, status labels). `firmware` carries the review heuristics of the flight software and hardware repositories (stale part references, addressing, CAN configuration, buffer patterns); those encode decisions of bac-software and bac-hardware, not of the guides, and are theirs to own. Any other set is a TOML file you point the tool at.

## 1. Install

```sh
uv tool install ./tools/bac-convention-check     # from the bac-utils checkout
bac-convention-check ~/repos/some-repo
```

No `--init`: the tool has no persistent settings of its own. A repository may carry a `bac-convention-check.toml` at its root (§4).

## 2. Usage

```
bac-convention-check [ROOT] [--rules SET]... [--only IDS] [--severity all|blocking]
                     [--max-hits N] [--format terminal|report|tsv] [--config PATH] [-l] [-v]
```

`ROOT` defaults to the current directory. Files come from `git ls-files` when the root is a git checkout (so `.gitignore` is honored and untracked files are included), otherwise from a directory walk that skips build, cache and dependency directories. Binary files (a NUL byte in the first 8 KiB) and files over 5 MiB are never scanned.

The output format is `terminal` when stdout is a terminal and `report` when it is piped, so `bac-convention-check > scan.txt` gives the plain, delimited form without asking:

```
=== Build a CubeSat – bac-convention-check v0.2.0
run_utc: 2026-09-02T14:05:00Z
root: /home/user/repos/bac-utils
files: 64 (git ls-files)
rules: guide
...
--- CHECK A1 | blocking | Em dash present (only the en dash is permitted)
hits: 2
docs/intro.md:14:The board — a 1U frame — ships bare.
note: output truncated at 1 hits (1 more)
--- END A1
...
=== SUMMARY
ID   SEVERITY  HITS   TITLE
A1   blocking  2      Em dash present (only the en dash is permitted)
...
verdict: 2 blocking finding(s)
=== END
```

`hits:` is always the full count; `--max-hits` (default 40, 0 for unlimited) only limits how many lines are printed. `tsv` gives one row per finding: id, severity, path, line, text. Exit codes: `0` clean, `1` blocking findings or a rule that failed to run, `2` bad arguments.

## 3. Rules

Run `bac-convention-check -l` for the selected sets. The `guide` set:

| Id | Severity | Rule |
| :-- | :-- | :-- |
| `A1` | blocking | Em dash present (only the en dash is permitted) |
| `A2` | blocking | Lowercase x used for multiplication or dimensions |
| `A3` | blocking | Decorative emoji (semantic glyphs ✓ ✗ ! → · are exempt) |
| `A4` | blocking | Curly apostrophe or single quote |
| `A5` | advisory | Curly double quotes |
| `A6` | advisory | ß in German text (use ss) |
| `A7` | advisory | Comma thousands separator on a CHF or metric value |
| `B1` | blocking | Mixed-case BAC (always fully capitalized in prose; lowercase bac in code) |
| `B2` | blocking | buildacubesat used as a display name |
| `B3` | blocking | Mixed-case bac in a file or directory name |
| `F1` | blocking | Retired guide or token names |
| `H1` | blocking | Possible hardcoded secret |
| `H2` | advisory | YAML outside framework-required paths |
| `L1` | blocking | Source file without an SPDX MIT header in its first lines |
| `L2` | blocking | pyproject.toml without an MIT license field |
| `L3` | advisory | pyproject.toml license not in the guide's table form |
| `P1` | blocking | pyproject.toml requires-python below 3.11 or missing |
| `P2` | advisory | pyproject.toml build backend is not hatchling |
| `P3` | advisory | Dependency with an upper bound, exact pin, or no minimum |
| `P4` | blocking | Project name without the bac- prefix |
| `P5` | advisory | Script entry point not shaped bac-toolname = bac_toolname.cli:main |
| `V1` | blocking | CLI module without a --version flag |
| `V2` | advisory | Version number encoded in a file name |
| `R1` | blocking | README without a version history section |
| `R2` | advisory | README that never names Build a CubeSat |
| `U1` | advisory | GitHub URL for a BAC repository that is hosted on Codeberg |
| `U2` | blocking | Relative link in a text that is published outside its repository (off until a repository names its paths, §3.2) |
| `S1` | advisory | Master/slave terminology |
| `S2` | advisory | British spelling (American everywhere, identifiers included) |
| `T1` | advisory | Heading not in Title Case |
| `T2` | advisory | Status that is not one of the status labels |

The `firmware` set (`--rules guide --rules firmware`):

| Id | Severity | Rule |
| :-- | :-- | :-- |
| `B9` | blocking | Mixed-case Roci |
| `C1` | advisory | BAC_ vs ROCI_ prefix inventory (unsettled decision) |
| `D1` | advisory | Hardcoded 31 or 0x1F near addressing (broadcast is netmask-derived) |
| `D2` | blocking | aliveNodes narrower than U64 |
| `E1` | blocking | ADS1113 reference (the part is ADS1115) |
| `E2` | blocking | ADS1113 symbol or devicetree node |
| `E3` | advisory | Wrong CAN controller family (carrier part is MCP251863) |
| `E4` | blocking | CAN FD enabled (small nodes are bxCAN, CAN 2.0B only) |
| `E5` | blocking | Stale 'no CAN hardware' or 'CAN planned' status |
| `E6` | blocking | STM32F4 variant other than F405 |
| `E7` | advisory | BNO055 reference outside history and driver context (the part is BNO086) |
| `E8` | advisory | More than one CAN transceiver family named |
| `E9` | advisory | Part named in docs but absent from devicetree, Kconfig and sources |
| `G1` | advisory | GPIO return value ignored |
| `G2` | advisory | csp_send call sites (check for use-after-free) |
| `G3` | advisory | Static global buffers (check for races) |

### 3.1 Spelling, Headings and Status Labels

S2, T1 and T2 read Markdown as Markdown: fenced blocks, YAML front matter and HTML comments hold no headings and no status tables, and an inline code span or a link target is never judged, because it quotes something verbatim.

- **S2** looks for the words in `data/spelling.toml` – stems such as `colour` and `centre`, whole words such as `grey`, `cancelled` and `licence`, and the `-ise` verbs with their nouns – in prose, comments, strings and identifiers. Names are split at underscores, digits and camelCase humps, so `centre_hz` is found. Only words that are British in every use are listed: `raise`, `noise`, `precise` and `otherwise` never match. The finding names the American spelling. The rule's `allow` list holds third-party names that keep theirs – Blender's `CANCELLED`, asyncio's `CancelledError`; an entry with a capital in it matches as written, a lowercase entry in any case, and an entry may be a whole identifier such as `grey50`.
- **T1** checks every ATX heading against `title_case()` from `bac_common.titlecase`, which is the rule: every word takes a capital except articles, conjunctions and prepositions of up to three letters, and those take one too when they open the heading, follow a dash or a colon, or close the heading. `in`, `on`, `up`, `off`, `out`, `as`, `if`, `so` and `yet` stand in either case in the middle of a heading (Log In, Power On). Left alone: code spans, `{{ placeholders }}` of a template, anything with a digit, dot, slash or underscore (versions, file names, paths), mixed-case names (bacBus, kHz, openEMS), single letters, the prefix `bac` and names starting with `bac-`, and units and command names – a built-in list that the rule's `allow` option adds to. A command or subcommand in a heading is set as inline code. The finding prints the corrected heading.
- **T2** reads the cells under a `Status` table header, the value of a `Status` row in a key-value table, and `**Status**:` lines. A status is one of `DEVELOPMENT`, `TESTING`, `RELEASED`, `DEPRECATED`, `DO NOT USE`, `ARCHIVED` and `EXTERNAL`, uppercase and set as inline code (Project & Tooling Guide, Section 2.11); text may follow it. A label in another form, an uppercase code word that is not a label, and a legacy word (`available`, `stable`, `beta`, `wip`, …) are findings. Once one cell of a column carries a label, every cell of that column needs one; a `Status` column of another kind (the state of a task, a content plan) is left alone.

### 3.2 Links in Published Texts

U2 is for Markdown that is also read outside its repository: a release note in bac-hardware is the text of the Codeberg release and is pulled into the docs site, and a relative link leads nowhere in either. Which files those are differs per repository, so the rule checks nothing until `[options.U2]` names them in `paths` (§4). It reports links, images, reference definitions and HTML `href` and `src` values without a full URL, a path from the root (`/docs`) included. A link to a heading of the same text (`#known-limitations`), code and comments are left alone.

### 3.3 Writing a Rule Set

```toml
[[rules]]
id = "X1"                       # unique across all loaded sets
severity = "blocking"           # or advisory
title = "What went wrong, in one line"
kind = "regex"                  # regex | require | path | builtin
pattern = "—"                   # Python regex
include = ["*.md", "**/docs/**"]  # globs; omitted = every text file
exclude = ["CHANGELOG.md"]
drop = "0x[0-9a-f]"             # lines matching this are discarded
keep = "addr|node"              # only lines matching this survive
mask = 'https?://\S+'           # spans blanked before pattern, drop and keep are tried
ignore_case = true
note = "How to fix it."         # shown under the findings

[rules.options]                 # settings a builtin reads; a project adds to them (§4)
allow = ["mm", "uv"]
```

`regex` reports every matching line; `mask` blanks spans first, so A2 reads prose and skips inline code, link targets, a link text that is a file name, reference definitions, HTML `href` and `src` values and URLs (case aside, like `drop` and `keep`). `require` reports every selected file that lacks the pattern (within the first `head_lines` lines when set). `path` matches the repo-relative path. `builtin` names an analysis in `builtins.py` for checks that need structure, such as parsing `pyproject.toml` or reading Markdown headings; its settings are the rule's `options` table (`allow` for S2; `small`, `flexible` and `allow` for T1; `labels` and `legacy` for T2; `paths` for U2). A pattern without `/` matches file names; one with `/` matches the whole relative path, `**` included.

## 4. Adapting for Your Own Project

Put a `bac-convention-check.toml` at the repository root (or pass `--config PATH`):

```toml
# bac-convention-check.toml
# Build a CubeSat – bac-convention-check configuration for this repository
rules = ["guide", "rules/house.toml"]   # bundled names or paths relative to this file
max_hits = 40

[exclude]                       # paths a rule must skip; "*" applies to every rule
"*" = ["vendor/**"]
A1 = ["src/parser.py"]          # the parser tolerates em dashes on purpose

[options.S2]                    # per rule id; a list adds to the rule's own list, anything else replaces it
allow = ["grey50"]              # a third-party name that keeps its spelling

[options.T1]
allow = ["molab"]               # a product name that is lowercase by nature

[options.U2]
paths = ["**/releases/*.md"]    # texts published elsewhere too: full URLs only

[severity]                      # this repository's severity for a rule
S2 = "blocking"                 # the tree is clean here, so a British spelling fails the run
```

A single line opts out with a marker in a comment: `# convention-check: allow A1` (several ids comma-separated, or `all`). A project with its own conventions replaces `guide` with its own set; the bundled sets are plain TOML to copy from.

## 5. Version History

| Version | Date | Change |
| :-- | :-- | :-- |
| 0.4.0 | 2026-12-30 | New rule U2: a relative link in a text that is published outside its repository, such as a release note. It checks the files a repository names under `[options.U2]` and nothing by default. Two gaps in A2 closed: `[2x2.5]` no longer passes as a file name, because a file extension opens with a letter (`3mf` and `7z` aside), and `href` and `src` values in single quotes are skipped like those in double quotes. |
| 0.3.2 | 2026-11-30 | A2 no longer fires on `5x5` inside a file name: a regex rule takes a `mask`, whose spans are blanked before `pattern`, `drop` and `keep` are tried, and A2 masks inline code, link targets, a link text that is a file name, reference definitions (not footnotes), HTML `href` and `src` values and URLs. |
| 0.3.1 | 2026-11-28 | T1: `{{ placeholders }}` of a template are left alone, like inline code; section numbering is only read where a heading opens (a slot heading with "1 to 2 cell" keeps its lowercase "to"); the prefix `bac` stays lowercase. The rule itself, `title_case()`, lives in `bac_common.titlecase`; units and command names are built in, and the rule's `allow` option adds to them. |
| 0.3.0 | 2026-11-28 | Three rules from the Project & Tooling Guide, Sections 6 and 2.11, advisory in the bundled set: S2 (British spellings, in prose and in identifiers, from the word data in `data/spelling.toml`), T1 (Markdown headings in Title Case; the finding prints the corrected heading) and T2 (status values that are not one of the seven uppercase inline-code labels). A rule can carry an `options` table that its builtin reads, and a project adds to it under `[options.<ID>]` in `bac-convention-check.toml`; `[severity]` there sets a rule's severity for one repository, so a tree that is clean promotes a rule to blocking. The tool's own headings and spelling follow the two rules. |
| 0.2.3 | 2026-10-29 | U1 allows `buildacubesat/bac-design` (on GitHub since 2026-10-27) and `buildacubesat/bac-ops` (moving to GitHub, decided 2026-10-29). |
| 0.2.2 | 2026-10-24 | U1 (GitHub URL for a Codeberg-hosted repository) allows `buildacubesat/bac-page`, the Pages repository's name since 2026-10-21, beside the old `bac.page`. |
| 0.2.1 | 2026-10-02 | P2 (build backend) no longer fires on a pyproject under `notebooks/`, or one with `[tool.uv] package = false`, that has neither a `[build-system]` nor `[project.scripts]`: a marimo notebook is not built, so it has no backend to check. A library that lost its build system is still flagged. |
| 0.2.0 | 2026-09-02 | Ported from shell to Python on `bac-common`. Rules moved into TOML sets; the 16 firmware heuristics split into `firmware`, the guide conventions into `guide` with new rules for curly quotes, ß, thousands separators, mixed-case file names, SPDX headers, pyproject fields (license, requires-python, backend, pins, name, scripts), `--version` presence, versions in file names, README version history and first reference, GitHub URLs for Codeberg-hosted repositories, and master/slave terminology. One deterministic file walk (git-aware, binary sniff) replaces the rg/grep split; HTML, CSS, JSON and extension-less files are scanned. Counts are taken before truncation; unknown `--only` ids and a missing option value are usage errors; the amber check matches whole words; E9 orphan parts are findings, not notes. Added `terminal` output, project config with per-rule excludes, inline allow markers, custom rule sets. 22 tests. |
| 0.1.0 | – | Shell script with 23 checks, `report` and `tsv` output. |
