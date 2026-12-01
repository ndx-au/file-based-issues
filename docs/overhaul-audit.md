# Project Overhaul Audit — file-based-issues

- **Audited UTC:** 2026-12-01T06:37:13Z · **Revision:** `80fadd19bf05e46ea2a9672399170e7be1a9edaf` (`main`)
- **Working tree:** uncommitted `ndx-dev` normalization (workflow files only; `.issues/do.py` and the tests match that revision)
- **Viability verdict:** `Pivot / Narrow Scope`

## Executive critique

This repository is a copy-in Markdown kanban: one file per issue, the folder is the status, and `python3 .issues/do.py` is the only mutator. It is for a project that wants issues in the same commits as the code and will not take a package, a database, or a hosted tracker.

That constraint is the product. It is also the only reason to keep writing this instead of adopting a mature tracker. [Beads](https://github.com/gastownhall/beads) (29,269 stars, MIT, pushed 2026-12-01) is the agent-oriented tracker with a dependency graph, and its maintainer has closed the idea of a Markdown storage backend. [Backlog.md](https://github.com/MrLesk/Backlog.md) (7,540 stars, MIT, pushed 2026-11-30) already does Markdown tasks, acceptance criteria, search, a terminal board, and a local web UI. [git-bug](https://github.com/git-bug/git-bug) (10,894 stars, GPL-3.0, pushed 2026-12-01) is a full distributed bug tracker inside Git. Racing any of them on features would produce a worse wheel.

Keep the tool, and keep it small. The roadmap should harden the adoption contract (stdlib-only, Python 3.9+, `--check` clean on a fresh copy, bounded archives) and should exclude a UI, a sync protocol, a GitHub bridge, and a second planning system beside NDX GitHub workslices. Inside an NDX repository that already uses GitHub issues, this board is optional local capture, not the execution tracker.

The code at this revision is in better shape than the delivery wiring. Nineteen unit tests pass on Python 3.13.5 and 3.11. The reference board's `--check` exits 0. Nothing in GitHub Actions runs those tests. Archive reads have no size cap, and a crashed archive write can leave a temp file that fails every later command while rolling archive is enabled.

## Required fixes (prioritized)

- **Major — tests never run in CI.** [`.github/workflows/ci.yml`](../.github/workflows/ci.yml) is the template runner check: `workflow_dispatch` only, and the single step echoes `$RUNNER_NAME`. It does not check out the repo or run `python3 -m unittest discover -s tests -v`. Local result on 2026-12-01: 19 tests, `OK`, 0.454s on Python 3.13.5 and again on Python 3.11. A pull request can break `do.py` with no red check. Add a push/PR workflow on `ubuntu-latest` that runs the suite. Include Python 3.9, because [README.md](../README.md) promises 3.9+ and this machine has no 3.9 interpreter to prove it.

- **Major — every command fully decompresses every archived issue, with no size cap.** `read_archive` does `extracted.read()` for each member ([`.issues/do.py`](../.issues/do.py) lines 517–521) and does not consult `member.size`. `scan_archives` calls that on every bundle (line 573). With the shipped rolling settings ([`.issues/options.json`](../.issues/options.json) lines 2–6), `apply_rolling_archive` runs that scan before the command (lines 797–798) and aborts on the first archive error (lines 725–727). A probe against `read_archive` in a temp directory loaded 2,097,152 bytes out of a 127-byte bz2. A hostile or accidental `_archive/YYYY-MM.bz2` in a pull request therefore expands on `--list` and `--check`, not only on `--restore`. Reject members above a documented byte limit before reading the body, and add a test that an oversize member fails `--check` without allocating the payload.

- **Minor — a leftover archive temp file disables the shipped board.** `write_archive` creates `_archive/.YYYY-MM.bz2.tmp` and deletes it in a `finally` (lines 548–553). A kill during that window leaves the temp name in place. `scan_archives` treats any name other than `YYYY-MM.bz2` as `bad archive name` (line 569). Reproduced with the shipped `options.json`: `do.py --list` exited 1 and printed `bad archive name: _archive/.2026-11.bz2.tmp`. Ignore dotfile temps in the scan, or delete a stale temp while the board lock is held, and test both.

- **Minor — restoring issues from two monthly bundles is not one transaction.** The second loop in `restore_issues` (lines 696–713) commits each bundle before starting the next, and the `except` only unlinks files written for the bundle that failed. Reproduced with `write_archive` raising `OSError` on the second bundle: `nov-item` was restored and removed from `_archive/2026-11.bz2`, `dec-item` stayed archived, and the command raised `disk full`. Callers see a failure after a prefix of the request has already landed. Stage every restore, then publish the bundles, or document and test the partial outcome so it is deliberate.

## Viability & external ecosystem research

Live GitHub metadata retrieved 2026-12-01. This repository: [ndx-au/file-based-issues](https://github.com/ndx-au/file-based-issues), 0 stars, 0 forks, 0 issues, Apache-2.0, last push 2026-11-24. Its description already states the niche: a tiny file-and-folder tracker for projects that are not using GitHub and do not want anything elaborate.

| Product | What it does better | Maturity (2026-12-01) | License | Why it does not replace this repo |
| --- | --- | --- | --- | --- |
| [Beads](https://github.com/gastownhall/beads) | Dependency graph, ready-work query, agent claim/close, Dolt history | 29,269 stars, pushed 2026-12-01 | MIT | Go binary and a database. A Markdown backend was [rejected](https://github.com/steveyegge/beads/issues/158). |
| [Backlog.md](https://github.com/MrLesk/Backlog.md) | Markdown tasks plus acceptance criteria, milestones, search, terminal and web boards, MCP | 7,540 stars, pushed 2026-11-30 | MIT | Requires Node, Bun, or a package install. Breaks the copy-a-directory rule. |
| [git-bug](https://github.com/git-bug/git-bug) | Offline distributed bugs, CLI/TUI/web, bridges to GitHub, GitLab, and Jira | 10,894 stars, pushed 2026-12-01 | GPL-3.0 | Bugs are Git objects, not reviewable Markdown in the project tree. GPL is a poor fit for an Apache-2.0 snippet people copy. |
| [git-issue](https://github.com/dspinellis/git-issue) | Closest ancestor: text issues under `.issues`, no server | 888 stars, pushed 2025-10-17 | GPL-3.0 | Separate Git repository; the project documents gitignoring `.issues` when it sits beside code. Shell, and quieter maintenance. |
| [Skald](https://github.com/Vitund-AI/skald) | Same shape (Markdown in-repo, stdlib Python, agent CLI) plus a local board and git trailers | 5 stars, pushed 2026-11-22 | MIT | Python 3.10+, and a larger product. Useful as a design reference, not as a dependency to wrap. |
| [mdboard](https://github.com/Patrik-Stas/mdboard) | Stdlib Python kanban with a small web UI | 2 stars, pushed 2026-02-15 | none stated | Inactive and not licensed for reuse. |

**Recommendation:** do not wrap or archive in favor of Beads, Backlog.md, or git-bug. Adopt one of those in a product that can accept an install and does not need issues to appear in the same diff as the code. Continue file-based-issues only as the zero-install board. Do not import their UIs, databases, or bridges into this tree.

Opportunities worth stealing as behavior, not as dependencies:

- Backlog.md's acceptance-criteria section is a better default body than a freeform Outcome when an agent must know when to stop. The template can grow a section without a new parser. [Backlog.md](https://github.com/MrLesk/Backlog.md).
- Beads' `bd ready` is the useful query this board does not have: "what is unblocked?" `blocked_by` is stored and checked, then ignored on `--move` ([`.issues/AGENTS.md`](../.issues/AGENTS.md)). A read-only `--ready` that lists issues whose `blocked_by` IDs are all in `done/` or `_archive/` would match how agents actually pick work. [Beads commands](https://github.com/gastownhall/beads).
- git-issue's import/export is explicitly out of scope here. The differentiator versus git-issue is that these files are committed with the project, which [git-issue's layout](https://github.com/dspinellis/git-issue) avoids.

## Capability & quality gaps

- **Functionality.** No search, no ready/blocked query, no comments, no milestones. Enough for a copy-in board. Not enough to be a team's only tracker once more than one person is filing bugs. That gap should stay, with the exception of a read-only ready list if agents are the user.
- **Architecture.** The design matches the README: stages are directories, IDs are filenames, archive is a monthly bz2 tar, rolling archive is opt-out via `options.json`. The hand-rolled front matter (lines 195–239) accepts the template's shape and will not parse arbitrary YAML. That is consistent with "no packages" and should be stated as a non-goal so adopters do not paste PyYAML habits into issues.
- **Reliability.** Create, archive, and restore are careful about symlink stages, exclusive create, and a failed unlink mid-archive (covered by `test_archive_unlink_failure_keeps_remaining_issues_live`). The remaining holes are the temp-file name, the multi-bundle restore prefix, and unbounded reads, all cited above.
- **Security.** No secrets are stored by the tool. The public-repo rule in [AGENTS.md](../AGENTS.md) is the control. The archive reader is the concrete hole: untrusted bz2 members are decompressed fully on ordinary commands.
- **Testing.** The suite covers collisions, symlink stages, rolling archive, concurrent `--archive`, and both archive failure paths. It does not cover member size, a leftover temp name, or a two-bundle restore that fails on the second bundle. There is no coverage tool installed here, and no formatter or linter configuration; `ruff` and `pylint` are not on `PATH`. That is a missing gate, not a failed run.
- **UX/DX.** Adoption is a manual copy list in [README.md](../README.md). Nothing checks that the list still matches `.issues/`. `--list` and `--check` mutate `done/` when rolling archive is on. The README says so; it still surprises anyone who treats `--check` as read-only.
- **Ops/CI.** No test workflow, as cited. The installed runner check is manual and does not protect `main`.

## Low-hanging fruit (highest ROI first)

1. **Push/PR unittest workflow, including 3.9** — small workflow file, protects every later change, and proves the support claim the README already makes. Affects `.github/workflows/`.
2. **Byte cap in `read_archive`, with a test** — one guard before `extracted.read()`, plus a fixture tar. Removes the expansion footgun from `--list` and `--check`.
3. **Treat `._archive/.*tmp` as scratch, and delete stale temps under the board lock** — stops a crashed `write_archive` from failing every later command. Test with the shipped rolling options.
4. **State the non-goals in the README** — no UI, no database, no GitHub sync, and front matter is not full YAML. Stops the next contributor from turning this into a weak Backlog.md.
5. **Optional `--ready`** — print issues whose `blocked_by` entries are done or archived. Uses data the checker already understands. Ship only after the three safety items.

## Proposed upgrade themes (for roadmap planning)

- **M0 — Contract holds.** CI on 3.9 and a current 3.x, archive size limit, temp-file recovery, two-bundle restore behavior locked by a test. Exit: a clean tree passes `--check`, the suite fails if a member over the cap is introduced, and a killed archive write does not wedge the next command.
- **M1 — Agent pickup.** Document non-goals. Add `--ready` if still wanted. Add an acceptance-criteria heading to `_template.md`. Exit: an agent can create, list unblocked work, move, and check using only `do.py`, on a copy of `.issues/` in an empty directory.
- **Out of scope unless the verdict changes:** web or terminal UI, MCP server, Dolt or SQLite, GitHub/GitLab import, labels as a query language, and using this board as the store for NDX workslices.
