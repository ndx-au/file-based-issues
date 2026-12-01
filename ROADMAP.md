# Roadmap

- **Plan revision:** 2026-12-01
- **Product intent:** [README.md](README.md). There is no separate PRD. The audit that narrowed this plan is [docs/overhaul-audit.md](docs/overhaul-audit.md).
- **Verdict carried forward:** `Pivot / Narrow Scope`. This repository stays a copy-in Markdown board with a Python 3.9+ standard-library CLI.

GitHub issues in `ndx-au/file-based-issues` are the execution record for these phases. The `.issues/` tree remains the product sample, not the workslice store.

## Exclusions

These are out of scope for every phase below:

- A web UI, terminal UI, MCP server, or hosted tracker.
- A database, including SQLite or Dolt, and any third-party package.
- GitHub, GitLab, or other tracker import/export.
- Using this board as the store for NDX workslices. NDX delivery stays on GitHub issues.
- Search, comments, milestones, labels-as-a-query-language, or a general YAML parser.

## Milestones

### M0 — The copy-in contract holds

Someone who copies `.issues/` into a project can run `python3 .issues/do.py --check` on a fresh board and can trust that GitHub Actions runs the suite, that an oversized archive member is refused, and that a crashed archive write or a multi-bundle restore does not leave the board half-updated.

- **Phases:** P00, P01, P02, P03
- **Depends on:** nothing
- **Release criteria:** P00–P03 exit gates pass, and the reference board still exits 0 from `python3 .issues/do.py --check`.
- **External qualification:** Python 3.9 is not installed on the audit host. P00 qualifies that floor on a GitHub-hosted `ubuntu-latest` runner via `actions/setup-python`. The evidence is the workflow run URL on the P00 slice that owns the gate.

### M1 — An agent can see how to finish and what is unblocked

An adopter reading the copied files sees the non-goals and an acceptance section on every new issue. `python3 .issues/do.py --ready` prints the issues whose blockers are done or archived.

- **Phases:** P04, P05
- **Depends on:** M0, so `--ready` is not added on top of an unbounded archive reader
- **Release criteria:** P04 and P05 exit gates pass
- **External qualification:** none

## Phases

### P00 — CI runs the suite on Python 3.9 and a current 3.x

- **Milestone and entry conditions** — M0. No predecessor phase. GitHub Actions is available on `ndx-au/file-based-issues`.
- **Outcome and scope** — A push and a pull request run `python3 -m unittest discover -s tests -v` on Python 3.9 and on Python 3.13, on `ubuntu-latest`, with `contents: read` and `persist-credentials: false`. Keep the existing manual runner-check workflow. Covers the audit's missing CI finding. Does not change `do.py` behavior.
- **Exit gates** — The workflow file triggers on `push` and `pull_request`. A local rendering of the workflow lists those two versions and the unittest command. After the workflow is on the remote default branch's history (a push of the implementation commit is enough for `push`), the GitHub Actions run for that commit is green on both versions. **Known-bad control:** a temporary test that always fails makes the same command exit non-zero locally, and the workflow contains no `continue-on-error` on the test step. Record the local failure and the green remote run URL.
- **Workslice mappings** — composed 2026-12-01. P00-S02 depends on P00-S01. No cycles.

| ID | Outcome | Depends on | Issue |
| --- | --- | --- | --- |
| P00-S01 | Push and pull request run the suite on Python 3.9 and 3.13; the manual runner check stays manual | — | [#1](https://github.com/ndx-au/file-based-issues/issues/1) |
| P00-S02 | Default-branch Actions run is green on both versions, with the local failing-test control and the 3.9 qualification URL | P00-S01 | [#2](https://github.com/ndx-au/file-based-issues/issues/2) |

### P01 — Archive reads refuse oversized members

- **Milestone and entry conditions** — M0. No code dependency on P00. Schedule after P00 so the new tests run in CI once P00 has landed.
- **Outcome and scope** — `do.py` refuses an archive member larger than 1 MiB (1,048,576 bytes) before it reads the member body. `--check` reports the bundle and exits 1. `--list` and other commands that scan archives fail with that error instead of allocating the body. Document the limit next to the archive section in `.issues/README.md`. Covers the audit's unbounded `read_archive` finding.
- **Exit gates** — From a temp copy of the board, `--check` exits 0 for a normal archived issue and exits 1 for a member whose tar `size` is 1,048,577 without the test having to allocate that many bytes. **Known-bad control:** a member of exactly 1,048,576 bytes is accepted by the size check (or a 1-byte member is accepted), and a member of cap+1 is rejected. The rejection test asserts the body reader is not called.
- **Workslice mappings** — composed 2026-12-01. P01-S02 depends on P01-S01. No cycles. P00 is already on origin/main and is not a code dependency.

| ID | Outcome | Depends on | Issue |
| --- | --- | --- | --- |
| P01-S01 | `read_archive` refuses a member larger than 1,048,576 bytes before the body is read; the Archive section states that limit | — | [#3](https://github.com/ndx-au/file-based-issues/issues/3) |
| P01-S02 | Temp-board `--check` exits 0 for a normal archive and exits 1 for a 1,048,577-byte member; `--list` fails the same way | P01-S01 | [#4](https://github.com/ndx-au/file-based-issues/issues/4) |

### P02 — A stale archive temp file does not wedge the board

- **Milestone and entry conditions** — M0. Depends on P01 because both change archive scanning in `.issues/do.py`.
- **Outcome and scope** — A leftover `_archive/.YYYY-MM.bz2.tmp` is scratch. With the shipped rolling options, `--list` still prints live issues and exits 0. The command may delete that scratch file while it holds the board lock. Any other unexpected name under `_archive/` still fails the command. Covers the audit's temp-file finding.
- **Exit gates** — Reproduce today's failure first: with rolling archive enabled, a junk temp name currently makes `--list` exit 1 with `bad archive name`. After the change, that invocation exits 0 and the temp file is gone. **Known-bad control:** `_archive/notes.txt` still makes `--list` exit 1 with `bad archive name`, so scratch cleanup does not ignore every unexpected file.
- **Workslice mappings** — composed 2026-12-01. P02-S02 depends on P02-S01. No cycles. P01 is already closed on origin/main and is not an open blocker.

| ID | Outcome | Depends on | Issue |
| --- | --- | --- | --- |
| P02-S01 | A locked command deletes `_archive/.YYYY-MM.bz2.tmp` scratch files and still rejects every other unexpected archive name | — | [#5](https://github.com/ndx-au/file-based-issues/issues/5) |
| P02-S02 | With the shipped rolling options, `--list` exits 0 and the temp file is gone; `_archive/notes.txt` still exits 1 | P02-S01 | [#6](https://github.com/ndx-au/file-based-issues/issues/6) |

### P03 — Multi-bundle restore is all-or-nothing

- **Milestone and entry conditions** — M0. Depends on P02 so archive publishing changes land in order in `.issues/do.py`.
- **Outcome and scope** — `python3 .issues/do.py --restore id-a,id-b` either restores every requested ID or leaves the board and the bundles as they were when the command started. A failure while publishing the second monthly bundle must not leave the first ID live and removed from its bundle. Covers the audit's partial-restore finding.
- **Exit gates** — Archive two issues into two different `YYYY-MM.bz2` bundles, then force the second publish to fail. Both issues stay archived, neither file is in a stage folder, and the command exits 1. A second, unmodified restore returns both issues to their original stages and removes them from the bundles. **Known-bad control:** the forced second-publish failure is the control. If the first issue is live after that failure, the gate fails.
- **Workslice mappings** — composed 2026-12-01. P03-S02 depends on P03-S01. No cycles. P02 is already closed on origin/main at `103e4899942b77604f50b09653569a60e1ac4970` and is not an open blocker.

| ID | Outcome | Depends on | Issue |
| --- | --- | --- | --- |
| P03-S01 | A failed second-bundle publish leaves both issues archived and neither file in a stage folder | — | [#7](https://github.com/ndx-au/file-based-issues/issues/7) |
| P03-S02 | `--restore` exits 1 on that failure; a later restore returns both issues and removes them from the bundles | P03-S01 | [#8](https://github.com/ndx-au/file-based-issues/issues/8) |

### P04 — The copied files state the non-goals and the acceptance section

- **Milestone and entry conditions** — M1. Depends on M0 exit (P03). Documentation and the issue template only.
- **Outcome and scope** — Root [README.md](README.md) states the exclusions in this roadmap in product language: no UI, no database, no tracker sync, and front matter is the small subset `do.py` parses rather than full YAML. `.issues/_template.md` includes an `## Acceptance criteria` section, and `--new` copies it into the issue. Covers the audit's non-goals and template recommendation.
- **Exit gates** — `python3 .issues/do.py --new inbox/example-issue --title "Example"` in a temp board writes a file that contains `## Acceptance criteria`. The root README contains a short non-goals section a new reader can find without opening the roadmap. **Known-bad control:** a template fixture with that heading removed fails the assertion that `--new` output contains it.
- **Workslice mappings** — composed 2026-12-01. P04-S01 and P04-S02 have no slice dependency on each other. No cycles. P03 is already closed on origin/main at `5c3baaa6e5cf2f047ab47cc393086495046a8bbe` and is not an open blocker.

| ID | Outcome | Depends on | Issue |
| --- | --- | --- | --- |
| P04-S01 | Root README states the roadmap exclusions, including no UI, no database, no tracker sync, and front matter that is not full YAML | — | [#9](https://github.com/ndx-au/file-based-issues/issues/9) |
| P04-S02 | `--new` copies an `## Acceptance criteria` section; a template without that heading fails the same assertion | — | [#10](https://github.com/ndx-au/file-based-issues/issues/10) |

### P05 — `--ready` lists issues that are not blocked

- **Milestone and entry conditions** — M1. Depends on P04 only for schedule. The command depends on M0's bounded archive scan because `--ready` must be safe to run on a board that has archives.
- **Outcome and scope** — `python3 .issues/do.py --ready` prints `stage/id` lines, sorted, for issues in `inbox`, `backlog`, and `doing` whose `blocked_by` list is empty or names only IDs that are in `done/` or in `_archive/`. Issues in `done/` are omitted. A `blocked_by` ID that is still in `inbox`, `backlog`, or `doing` omits the waiting issue. The command is read-only aside from the existing rolling-archive pass. Document it in `.issues/README.md` and `.issues/AGENTS.md`.
- **Exit gates** — On a temp board: an unblocked `backlog` issue is listed; an issue blocked by `doing/other` is not; an issue blocked only by an archived ID is listed; a `done` issue is not. **Known-bad control:** move the blocker to `done` and show that the waiting issue appears; move that blocker back to `doing` and show that the waiting issue disappears. Exit code is 1 when the board has a `--check` error other than an empty ready list.
- **Workslice mappings** — composed 2026-12-01. P05-S02 depends on P05-S01. No cycles. P04 is already closed on origin/main at `64e28bd66e2217c24bae825d6a5eccacb80bb0af` and is not an open blocker. P04 is a schedule predecessor only.

| ID | Outcome | Depends on | Issue |
| --- | --- | --- | --- |
| P05-S01 | `--ready` prints sorted unblocked `inbox`, `backlog`, and `doing` issues, exits 1 on a check error, and the command is documented | — | [#11](https://github.com/ndx-au/file-based-issues/issues/11) |
| P05-S02 | Temp-board gate: unblocked backlog is listed, a `doing` blocker hides it, an archived blocker does not, `done` is omitted, and moving the blocker reverses that | P05-S01 | [#12](https://github.com/ndx-au/file-based-issues/issues/12) |
