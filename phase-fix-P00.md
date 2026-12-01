# Phase Fix Ledger — P00

- **Phase:** `P00` — CI runs the suite on Python 3.9 and a current 3.x
- **Pass:** 1
- **Reviewed UTC:** 2026-12-01T07:30:50Z
- **Reviewed revision:** `1f3b9bf53a5de0f6b38944ad8c02a167dfb60f03` (`main`)
- **Verdict:** `NEEDS_FIXES`
- **Summary:** 1 open · 0 verified fixed · 0 regressed

## Slice audit

| Slice | Issue | GitHub state | Tested rev | Status | Notes |
| --- | --- | --- | --- | --- | --- |
| `P00-S01` | [#1](https://github.com/ndx-au/file-based-issues/issues/1) | OPEN | `48c117a1872a88b0d36d2da9b77dfe334b0750cd` | FAIL | Workflow matches the acceptance criteria. Closure known-bad is not reproducible (F01). Reopened. |
| `P00-S02` | [#2](https://github.com/ndx-au/file-based-issues/issues/2) | CLOSED | `48c117a1872a88b0d36d2da9b77dfe334b0750cd` | PASS | Green run on 3.9.25 and 3.13.18. Local discovered failing test exits 1. Workflow unchanged at HEAD; tip run also green. |

## Open findings

- [ ] **F01** (`Minor`) — **Slice:** `P00-S01` (`#1`) · **Ref:** `.github/workflows/tests.yml:16` and [verification comment](https://github.com/ndx-au/file-based-issues/issues/1#issuecomment-7304012390)
  - **First seen:** Pass `1` (`1f3b9bf53a5de0f6b38944ad8c02a167dfb60f03`) · **Last checked:** Pass `1` (`1f3b9bf53a5de0f6b38944ad8c02a167dfb60f03`)
  - **Defect:** The closure says that deleting the `"3.9"` matrix entry makes `assert "3.9" in test` exit 1. At the tested workflow text, comments and the setup-python mirror expression still contain `3.9`, so that deletion leaves the assertion true.
  - **Reproduce:** Archive `48c117a1872a88b0d36d2da9b77dfe334b0750cd` (`.github/workflows/tests.yml` is identical at HEAD). Remove the matrix token with `text.replace('"3.9", ', "")`. Run the issue's render assert `assert "3.9" in test` against that copy.
  - **Expected vs observed:** Expected exit 1 and `AssertionError` because 3.9 is missing. Observed exit 0. Remaining lines include `CPython 3.9` and `matrix.python-version == '3.9'`.
  - **Required to close:** Record a known-bad that fails because the matrix entry is gone. Assert the line `python-version: ["3.9", "3.13"]`, delete that entry in a scratch copy, and post the non-zero result on `#1`. Leave the committed workflow unchanged. No product code change is required for this finding.

## Verified fixed (awaiting full phase clearance)

None.

## Exit gate & known-bad control log (Pass 1)

| Gate | Passing check | Known-bad control | Expected vs observed failure | Result |
| --- | --- | --- | --- | --- |
| Workflow triggers | `.github/workflows/tests.yml` contains `push` and `pull_request`. Render script exit 0. | Not the phase control. | — | PASS |
| Local rendering lists 3.9, 3.13, and the unittest command | Stdlib render printed both versions and `python3 -m unittest discover -s tests -v`. | Removing only the matrix token does not make `assert "3.9" in test` fail (F01). | Expected non-zero. Observed exit 0. | FAIL |
| Remote run green on 3.9 and 3.13 | Run [46597764755](https://github.com/ndx-au/file-based-issues/actions/runs/46597764755) for `48c117a` and tip run [46598176264](https://github.com/ndx-au/file-based-issues/actions/runs/46598176264) for `1f3b9bf`: both jobs success on `ubuntu-26.04`. 3.9.25 from `python-3.9.25-linux-24.04-x64.tar.gz` via `actions/setup-python`; 3.13.18 from the official manifest. Each leg `Ran 19 tests` / `OK`. Token `Contents: read`. Test step has no `continue-on-error`. | Earlier push [46596592540](https://github.com/ndx-au/file-based-issues/actions/runs/46596592540) failed 3.9 setup before the manifest existed. 3.13 succeeded. | Expected 3.9 setup failure on that commit. Observed failure: version 3.9 was not found for Ubuntu 26.04. | PASS |
| Local failing test, and no `continue-on-error` on the test step | Clean archive of HEAD: `python3 -m unittest discover -s tests -v` exit 0, 19 tests. `python3 .issues/do.py --check` exit 0. Workflow has no `continue-on-error`. | Scratch `tests/test_p00_known_bad.py` with `self.fail("p00 known-bad")`, then the same command. Injecting `continue-on-error: true` into a copy makes the absence assert fail. The issue sample `tests/_p00_known_bad.py` is not discovered. | Expected non-zero and `p00 known-bad`. Observed exit 1, `FAIL: test_fail`, `AssertionError: p00 known-bad`, `Ran 20 tests`, `FAILED (failures=1)`. After deleting the file, the suite exits 0 with 19 tests. Underscore filename exits 0 (`Ran 19 tests`, `OK`), which matches the S02 note. | PASS |
| `do.py` unchanged | `git diff 80fadd19..1f3b9bf -- .issues tests` is empty. | — | — | PASS |
| Runner check stays manual | `.github/workflows/ci.yml` is `workflow_dispatch` only, echoes the runner, does not run unittest, `permissions: {}`. | — | — | PASS |
