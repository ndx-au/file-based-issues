"""File-based issue board: create, move, list, check, and archive."""

import bz2
import contextlib
import importlib.util
import io
import json
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest import mock


REPO = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("issues_do", REPO / ".issues" / "do.py")
do = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(do)


def _declared_size_archive(size, name="done/capped-item.md"):
    """Bzip2 tar whose header records `size` and whose body is not allocated."""
    info = tarfile.TarInfo(name)
    info.size = size
    info.mtime = 0
    info.uid = 0
    info.gid = 0
    info.mode = 0o644
    header = info.tobuf()
    if len(header) != 512:
        raise AssertionError(f"tar header is {len(header)} bytes")
    return bz2.compress(header)


class _EofPad:
    """Answer tar's one-byte end probe without materializing a declared body.

    A header-only member of exactly 1,048,576 bytes is a valid size. tarfile
    still seeks one byte past that declared body before it will finish the
    archive. This wrapper supplies that probe from the real stream when the
    stream has bytes left, and at most one 512-byte zero block past the end.
    """

    def __init__(self, raw):
        self.raw = raw

    def __getattr__(self, name):
        return getattr(self.raw, name)

    def read(self, size=-1):
        data = self.raw.read(size)
        if data:
            return data
        if size is None or size < 0:
            return b"\0" * 512
        return b"\0" * min(size, 512)


class IssueBoardTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        shutil.copy(REPO / ".issues" / "_template.md", self.root / "_template.md")
        for stage in ("inbox", "backlog", "doing", "done"):
            directory = self.root / stage
            directory.mkdir()
            (directory / ".keep").write_text("\n", encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def test_new_fills_template(self):
        created = do.create_issue(
            self.root,
            "backlog/story-schema",
            'Say "hello"',
            now="2026-11-09T12:42:00Z",
        )
        self.assertEqual(created, "backlog/story-schema.md")
        text = (self.root / created).read_text(encoding="utf-8")
        self.assertIn("id: story-schema\n", text)
        self.assertIn('title: "Say \\"hello\\""\n', text)
        self.assertIn("status: backlog\n", text)
        self.assertIn("created: 2026-11-09T12:42:00Z\n", text)
        self.assertIn("updated: 2026-11-09T12:42:00Z\n", text)
        self.assertIn('# Say "hello"\n', text)
        self.assertIn("## Outcome\n", text)
        self.assertIn("## Acceptance criteria\n", text)
        self.assertIn("- 2026-11-09T12:42:00Z created\n", text)
        self.assertEqual(do.check_board(self.root), [])

    def test_new_cli_copies_acceptance_criteria(self):
        board, run = self._copied_board()
        created = run("--new", "inbox/example-issue", "--title", "Example")
        self.assertEqual(created.returncode, 0, created.stderr)
        self.assertEqual(created.stdout, "inbox/example-issue.md\n")
        text = (board / "inbox" / "example-issue.md").read_text(encoding="utf-8")
        self.assertIn("## Acceptance criteria\n", text)

    def test_collision_across_stages(self):
        do.create_issue(self.root, "doing/story-schema", "Tighten the story schema")
        with self.assertRaises(do.BoardError) as caught:
            do.create_issue(self.root, "backlog/story-schema.md", "Again")
        self.assertEqual(str(caught.exception), "issue already exists: doing/story-schema.md")
        self.assertFalse((self.root / "backlog" / "story-schema.md").exists())

    def test_bad_slug_and_unknown_stage(self):
        with self.assertRaises(do.BoardError) as bad_id:
            do.create_issue(self.root, "backlog/Story_Schema", "Title")
        self.assertIn("bad issue id", str(bad_id.exception))
        with self.assertRaises(do.BoardError) as too_long:
            do.create_issue(self.root, "backlog/" + ("a" * 49), "Title")
        self.assertIn("bad issue id", str(too_long.exception))
        with self.assertRaises(do.BoardError) as escaped:
            do.create_issue(self.root, "backlog/../escape", "Title")
        self.assertIn("expected STAGE/ID", str(escaped.exception))
        with self.assertRaises(do.BoardError) as missing:
            do.create_issue(self.root, "no-such/ok-id", "Title")
        self.assertIn("unknown stage: no-such (stages: backlog, doing, done, inbox)", str(missing.exception))
        self.assertFalse((self.root / "no-such").exists())

    def test_move_updates_status_and_keeps_extra_keys(self):
        do.create_issue(
            self.root, "backlog/story-schema", "Tighten the story schema", now="2026-11-09T00:00:00Z"
        )
        path = self.root / "backlog" / "story-schema.md"
        path.write_text(
            path.read_text(encoding="utf-8").replace(
                "updated:", 'owner: "@ada"\npriority: high\nupdated:', 1
            ),
            encoding="utf-8",
        )
        moved = do.move_issue(self.root, "story-schema", "doing", now="2026-11-09T01:00:00Z")
        self.assertEqual(moved, "doing/story-schema.md")
        self.assertFalse(path.exists())
        text = (self.root / moved).read_text(encoding="utf-8")
        self.assertIn("id: story-schema\n", text)
        self.assertIn("status: doing\n", text)
        self.assertIn("created: 2026-11-09T00:00:00Z\n", text)
        self.assertIn("updated: 2026-11-09T01:00:00Z\n", text)
        self.assertIn('owner: "@ada"\n', text)
        self.assertIn("priority: high\n", text)
        self.assertEqual(do.check_board(self.root), [])
        returned = do.move_issue(self.root, "story-schema", "done", now="2026-11-09T02:00:00Z")
        self.assertEqual(returned, "done/story-schema.md")
        back = do.move_issue(self.root, "story-schema", "doing", now="2026-11-09T03:00:00Z")
        self.assertEqual(back, "doing/story-schema.md")

    def test_list_order(self):
        do.create_issue(self.root, "inbox/zeta-item", "Zeta")
        do.create_issue(self.root, "doing/alpha-item", "Alpha")
        do.create_issue(self.root, "backlog/middle-item", "Middle")
        self.assertEqual(
            do.list_issues(self.root),
            ["backlog/middle-item", "doing/alpha-item", "inbox/zeta-item"],
        )
        self.assertEqual(do.list_issues(self.root, "doing"), ["doing/alpha-item"])

    def test_check_failures(self):
        do.create_issue(self.root, "backlog/story-schema", "Tighten the story schema")
        issue = self.root / "backlog" / "story-schema.md"
        issue.write_text(
            issue.read_text(encoding="utf-8").replace("status: backlog", "status: doing", 1),
            encoding="utf-8",
        )
        self.assertIn(
            "status does not match folder: backlog/story-schema.md has doing",
            do.check_board(self.root),
        )
        issue.write_text(
            issue.read_text(encoding="utf-8").replace("status: doing", "status: backlog", 1),
            encoding="utf-8",
        )
        issue.write_text(
            issue.read_text(encoding="utf-8").replace(
                "updated:", "blocked_by:\n  - missing-issue\nupdated:", 1
            ),
            encoding="utf-8",
        )
        self.assertIn(
            "blocked_by is not on the board: missing-issue in backlog/story-schema.md",
            do.check_board(self.root),
        )
        doing = self.root / "doing" / "story-schema.md"
        doing.write_text(
            issue.read_text(encoding="utf-8")
            .replace("status: backlog", "status: doing", 1)
            .replace("blocked_by:\n  - missing-issue\n", ""),
            encoding="utf-8",
        )
        self.assertIn(
            "duplicate issue id story-schema: backlog/story-schema.md, doing/story-schema.md",
            do.check_board(self.root),
        )
        title_line = next(line for line in issue.read_text(encoding="utf-8").splitlines(True) if line.startswith("title:"))
        issue.write_text(issue.read_text(encoding="utf-8").replace(title_line, ""), encoding="utf-8")
        self.assertIn(
            "missing front matter key: title in backlog/story-schema.md",
            do.check_board(self.root),
        )
        (self.root / "notes.md").write_text("# Loose note\n", encoding="utf-8")
        self.assertIn(
            "markdown file is in the wrong place: notes.md",
            do.check_board(self.root),
        )

    def test_mentions_and_people(self):
        do.create_issue(self.root, "inbox/ask-ada", "Ask Ada")
        issue = self.root / "inbox" / "ask-ada.md"
        issue.write_text(
            issue.read_text(encoding="utf-8") + "\nSee @ada for the recording.\n",
            encoding="utf-8",
        )
        self.assertEqual(do.check_board(self.root), [])
        people = self.root / "_people"
        people.mkdir()
        (people / "ada.md").write_text("---\nnickname: someone-else\n---\n\n", encoding="utf-8")
        self.assertIn(
            "nickname does not match filename: _people/ada.md has someone-else",
            do.check_board(self.root),
        )

    def test_cli_exit_codes(self):
        out = io.StringIO()
        err = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = do.main(
                ["--new", "backlog/cli-issue", "--title", "CLI issue"],
                root=self.root,
            )
        self.assertEqual(code, 0)
        self.assertEqual(out.getvalue().strip(), "backlog/cli-issue.md")
        self.assertEqual(err.getvalue(), "")
        out.seek(0)
        out.truncate()
        err.seek(0)
        err.truncate()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = do.main(
                ["--new", "doing/cli-issue", "--title", "Again"],
                root=self.root,
            )
        self.assertEqual(code, 1)
        self.assertIn("issue already exists: backlog/cli-issue.md", err.getvalue())
        err.seek(0)
        err.truncate()
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
            code = do.main(["--check"], root=self.root)
        self.assertEqual(code, 0)
        self.assertEqual(err.getvalue(), "")

    def write_options(self, enabled=True, keep=1, max_per_run=20, stage="done"):
        payload = {
            "rolling_archive": {
                "enabled": enabled,
                "stage": stage,
                "keep": keep,
                "max_per_run": max_per_run,
            }
        }
        (self.root / "options.json").write_text(json.dumps(payload) + "\n", encoding="utf-8")

    def test_archive_restore_and_reuse(self):
        do.create_issue(self.root, "done/alpha-item", "Alpha", now="2026-11-01T00:00:00Z")
        do.create_issue(self.root, "doing/beta-item", "Beta", now="2026-11-02T00:00:00Z")
        original = (self.root / "done" / "alpha-item.md").read_bytes()
        lines = do.archive_issues(
            self.root, "beta-item, alpha-item", now="2026-11-09T00:00:00Z"
        )
        self.assertEqual(
            lines,
            [
                "doing/beta-item.md -> _archive/2026-11.bz2",
                "done/alpha-item.md -> _archive/2026-11.bz2",
            ],
        )
        self.assertFalse((self.root / "done" / "alpha-item.md").exists())
        self.assertFalse((self.root / "doing" / "beta-item.md").exists())
        with tarfile.open(self.root / "_archive" / "2026-11.bz2", "r:bz2") as bundle:
            self.assertEqual(
                sorted(bundle.getnames()),
                ["doing/beta-item.md", "done/alpha-item.md"],
            )
        do.create_issue(self.root, "backlog/gamma-item", "Gamma", now="2026-12-01T00:00:00Z")
        december = do.archive_issues(self.root, "gamma-item", now="2026-12-02T00:00:00Z")
        self.assertEqual(december, ["backlog/gamma-item.md -> _archive/2026-12.bz2"])
        with self.assertRaises(do.BoardError) as reused:
            do.create_issue(self.root, "inbox/alpha-item", "Alpha again")
        self.assertEqual(str(reused.exception), "issue already exists: _archive/2026-11.bz2")
        with self.assertRaises(do.BoardError) as again:
            do.archive_issues(self.root, "alpha-item", now="2026-11-09T00:00:00Z")
        self.assertEqual(str(again.exception), "issue already archived: _archive/2026-11.bz2")
        restored = do.restore_issues(self.root, "alpha-item")
        self.assertEqual(restored, ["_archive/2026-11.bz2 -> done/alpha-item.md"])
        self.assertEqual((self.root / "done" / "alpha-item.md").read_bytes(), original)
        with tarfile.open(self.root / "_archive" / "2026-11.bz2", "r:bz2") as bundle:
            self.assertEqual(bundle.getnames(), ["doing/beta-item.md"])
        do.restore_issues(self.root, "beta-item")
        self.assertFalse((self.root / "_archive" / "2026-11.bz2").exists())
        do.create_issue(self.root, "backlog/needs-alpha", "Needs alpha", now="2026-11-03T00:00:00Z")
        do.archive_issues(self.root, "alpha-item", now="2026-11-09T00:00:00Z")
        blocked = self.root / "backlog" / "needs-alpha.md"
        blocked.write_text(
            blocked.read_text(encoding="utf-8").replace(
                "updated:", "blocked_by:\n  - alpha-item\nupdated:", 1
            ),
            encoding="utf-8",
        )
        self.assertEqual(do.check_board(self.root), [])

    def test_archive_refuses_the_whole_list(self):
        do.create_issue(self.root, "done/keep-me", "Keep me")
        with self.assertRaises(do.BoardError) as missing:
            do.archive_issues(self.root, "keep-me,missing-id")
        self.assertEqual(str(missing.exception), "issue not found: missing-id")
        self.assertTrue((self.root / "done" / "keep-me.md").exists())
        self.assertFalse((self.root / "_archive").exists())
        with self.assertRaises(do.BoardError) as repeated:
            do.archive_issues(self.root, "keep-me,keep-me")
        self.assertIn("duplicate issue id in list", str(repeated.exception))
        too_many = ",".join(f"item-{number:02d}" for number in range(21))
        with self.assertRaises(do.BoardError) as limited:
            do.archive_issues(self.root, too_many)
        self.assertEqual(str(limited.exception), "limit is 20 issues")
        self.assertTrue((self.root / "done" / "keep-me.md").exists())

    def test_rolling_archive_keeps_newest_done_issues(self):
        self.write_options(keep=1, max_per_run=2)
        for name, stamp in (
            ("older-item", "2026-11-01T00:00:00Z"),
            ("middle-item", "2026-11-02T00:00:00Z"),
            ("newer-item", "2026-11-03T00:00:00Z"),
        ):
            do.create_issue(self.root, f"done/{name}", name, now=stamp)
        do.create_issue(self.root, "doing/active-item", "Active", now="2026-10-01T00:00:00Z")
        lines = do.apply_rolling_archive(self.root, now="2026-11-09T00:00:00Z")
        self.assertEqual(
            lines,
            [
                "done/older-item.md -> _archive/2026-11.bz2",
                "done/middle-item.md -> _archive/2026-11.bz2",
            ],
        )
        self.assertEqual(
            do.list_issues(self.root),
            ["doing/active-item", "done/newer-item"],
        )
        self.assertEqual(do.apply_rolling_archive(self.root, now="2026-11-09T00:00:00Z"), [])
        self.write_options(enabled=False, keep=0)
        self.assertEqual(do.apply_rolling_archive(self.root), [])
        self.assertTrue((self.root / "done" / "newer-item.md").exists())

    def test_rolling_archive_runs_before_the_command(self):
        self.write_options(keep=0, max_per_run=20)
        do.create_issue(self.root, "done/old-item", "Old", now="2026-11-01T00:00:00Z")
        out = io.StringIO()
        err = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = do.main(["--list"], root=self.root, now="2026-11-09T00:00:00Z")
        self.assertEqual(code, 0)
        self.assertEqual(out.getvalue(), "")
        self.assertEqual(err.getvalue(), "done/old-item.md -> _archive/2026-11.bz2\n")
        (self.root / "options.json").write_text("{", encoding="utf-8")
        self.assertTrue(
            any(line.startswith("bad options.json:") for line in do.check_board(self.root))
        )

    def test_rolling_archive_leaves_invalid_issues_visible(self):
        self.write_options(keep=0)
        path = self.root / do.create_issue(self.root, "done/invalid", "Invalid")
        path.write_text(path.read_text().replace("title:", "summary:"), encoding="utf-8")
        with contextlib.redirect_stderr(io.StringIO()) as errors:
            self.assertEqual(do.main(["--check"], root=self.root), 1)
        self.assertIn("missing front matter key: title", errors.getvalue())
        self.assertTrue(path.exists())

    def test_validation_edges(self):
        fields, errors = do.parse_fields("blocked_by:\n  - first\n\nowner: @ada")
        self.assertEqual(errors, [])
        self.assertEqual(fields["owner"], "@ada")
        self.assertFalse(do.valid_timestamp("2026-02-31T00:00:00Z"))
        for action in ("--new", "--archive", "--restore"):
            with self.subTest(action=action), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(do.main([action, ""], root=self.root), 1)
        with self.assertRaises(do.BoardError):
            do.create_issue(self.root, "inbox/line", "First\u2028Second")

    def test_linked_stage_is_refused(self):
        with tempfile.TemporaryDirectory() as outside:
            try:
                (self.root / "linked").symlink_to(outside, target_is_directory=True)
            except OSError as exc:
                self.skipTest(f"symbolic links unavailable: {exc}")
            with contextlib.redirect_stderr(io.StringIO()) as errors:
                self.assertEqual(do.main(["--new", "linked/item", "--title", "Item"],
                                         root=self.root), 1)
            self.assertIn("stage is a symbolic link", errors.getvalue())
            self.assertEqual(list(Path(outside).iterdir()), [])

    def test_restore_failure_preserves_archive(self):
        for name in ("one", "two"):
            do.create_issue(self.root, f"done/{name}", name)
        do.archive_issues(self.root, "one,two")
        with mock.patch.object(do, "write_archive", side_effect=OSError("write failed")):
            with self.assertRaises(OSError):
                do.restore_issues(self.root, "one,two")
        self.assertEqual(do.list_issues(self.root), [])
        self.assertEqual(len(do.restore_issues(self.root, "one,two")), 2)

    def _archive_two_months(self):
        do.create_issue(self.root, "done/id-a", "Issue A", now="2026-11-01T00:00:00Z")
        do.create_issue(self.root, "backlog/id-b", "Issue B", now="2026-12-01T00:00:00Z")
        original = {
            "id-a": (self.root / "done" / "id-a.md").read_bytes(),
            "id-b": (self.root / "backlog" / "id-b.md").read_bytes(),
        }
        do.archive_issues(self.root, "id-a", now="2026-11-09T00:00:00Z")
        do.archive_issues(self.root, "id-b", now="2026-12-02T00:00:00Z")
        bundles = {
            "id-a": self.root / "_archive" / "2026-11.bz2",
            "id-b": self.root / "_archive" / "2026-12.bz2",
        }
        before = {issue_id: path.read_bytes() for issue_id, path in bundles.items()}
        return original, bundles, before

    def _fail_second_write_archive(self):
        real = do.write_archive
        calls = {"n": 0}

        def wrapped(path, members):
            calls["n"] += 1
            if calls["n"] >= 2:
                raise OSError("disk full")
            return real(path, members)

        return calls, wrapped

    def test_multi_bundle_restore_rolls_back_second_publish_failure(self):
        original, bundles, before = self._archive_two_months()
        calls, wrapped = self._fail_second_write_archive()
        with mock.patch.object(do, "write_archive", wrapped):
            with self.assertRaises(OSError) as caught:
                do.restore_issues(self.root, "id-a,id-b")
        self.assertEqual(str(caught.exception), "disk full")
        self.assertEqual(calls["n"], 2)
        self.assertFalse((self.root / "done" / "id-a.md").exists())
        self.assertFalse((self.root / "backlog" / "id-b.md").exists())
        self.assertEqual(bundles["id-a"].read_bytes(), before["id-a"])
        self.assertEqual(bundles["id-b"].read_bytes(), before["id-b"])
        index, errors = do.scan_archives(self.root)
        self.assertEqual(errors, [])
        self.assertEqual(
            index,
            {"id-a": "_archive/2026-11.bz2", "id-b": "_archive/2026-12.bz2"},
        )
        restored = do.restore_issues(self.root, "id-a,id-b")
        self.assertEqual(
            restored,
            [
                "_archive/2026-11.bz2 -> done/id-a.md",
                "_archive/2026-12.bz2 -> backlog/id-b.md",
            ],
        )
        self.assertEqual((self.root / "done" / "id-a.md").read_bytes(), original["id-a"])
        self.assertEqual((self.root / "backlog" / "id-b.md").read_bytes(), original["id-b"])
        self.assertFalse(bundles["id-a"].exists())
        self.assertFalse(bundles["id-b"].exists())

    def test_restore_cli_second_bundle_failure_keeps_both_archived(self):
        original, bundles, before = self._archive_two_months()
        calls, wrapped = self._fail_second_write_archive()
        out = io.StringIO()
        err = io.StringIO()
        with mock.patch.object(do, "write_archive", wrapped):
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = do.main(["--restore", "id-a,id-b"], root=self.root)
        self.assertEqual(code, 1)
        self.assertEqual(out.getvalue(), "")
        self.assertEqual(err.getvalue(), "disk full\n")
        self.assertEqual(calls["n"], 2)
        self.assertFalse((self.root / "done" / "id-a.md").exists())
        self.assertFalse((self.root / "backlog" / "id-b.md").exists())
        self.assertEqual(bundles["id-a"].read_bytes(), before["id-a"])
        self.assertEqual(bundles["id-b"].read_bytes(), before["id-b"])
        index, errors = do.scan_archives(self.root)
        self.assertEqual(errors, [])
        self.assertEqual(index["id-a"], "_archive/2026-11.bz2")
        self.assertEqual(index["id-b"], "_archive/2026-12.bz2")
        out = io.StringIO()
        err = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = do.main(["--restore", "id-a,id-b"], root=self.root)
        self.assertEqual(code, 0, err.getvalue())
        self.assertEqual(err.getvalue(), "")
        self.assertEqual(
            out.getvalue(),
            "_archive/2026-11.bz2 -> done/id-a.md\n"
            "_archive/2026-12.bz2 -> backlog/id-b.md\n",
        )
        self.assertEqual((self.root / "done" / "id-a.md").read_bytes(), original["id-a"])
        self.assertEqual((self.root / "backlog" / "id-b.md").read_bytes(), original["id-b"])
        self.assertFalse(bundles["id-a"].exists())
        self.assertFalse(bundles["id-b"].exists())

    def test_archive_unlink_failure_keeps_remaining_issues_live(self):
        for name in ("one", "two"):
            do.create_issue(self.root, f"done/{name}", name)
        original = Path.unlink

        def refuse_second(path, *args, **kwargs):
            if path.name == "two.md":
                raise PermissionError("read-only")
            return original(path, *args, **kwargs)

        with mock.patch.object(Path, "unlink", refuse_second):
            with self.assertRaises(do.BoardError):
                do.archive_issues(self.root, "one,two")
        self.assertEqual(do.list_issues(self.root), ["done/two"])
        self.assertEqual(set(do.scan_archives(self.root)[0]), {"one"})
        self.assertEqual(do.check_board(self.root), [])

    def test_concurrent_archive_commands_keep_every_issue(self):
        script = shutil.copy(REPO / ".issues" / "do.py", self.root)
        names = [f"item-{number}" for number in range(8)]
        for name in names:
            do.create_issue(self.root, f"done/{name}", name)
        processes = [
            subprocess.Popen([sys.executable, script, "--archive", name],
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            for name in names
        ]
        results = [process.communicate(timeout=30) for process in processes]
        self.assertEqual([p.returncode for p in processes], [0] * len(names), results)
        index, errors = do.scan_archives(self.root)
        self.assertEqual(errors, [])
        self.assertEqual(set(index), set(names))
        self.assertEqual(do.list_issues(self.root), [])

    def test_shipped_rolling_options(self):
        settings, errors = do.parse_rolling_options(REPO / ".issues")
        self.assertEqual(errors, [])
        self.assertEqual(settings["stage"], "done")
        self.assertEqual(settings["keep"], 40)
        self.assertEqual(settings["max_per_run"], 20)

    def test_read_archive_refuses_member_above_one_mib_before_the_body(self):
        label = "_archive/2026-12.bz2"
        path = self.root / "oversized.bz2"
        blob = _declared_size_archive(1048577)
        self.assertLess(len(blob), 4096)
        path.write_bytes(blob)
        calls = []

        def spy(bundle, member):
            calls.append(member.size)
            reader = mock.Mock()
            reader.read.return_value = b"x"
            return reader

        with mock.patch.object(tarfile.TarFile, "extractfile", spy):
            with self.assertRaises(do.BoardError) as caught:
                do.read_archive(path, label)
        message = str(caught.exception)
        self.assertIn(label, message)
        self.assertIn("exceeds 1048576 bytes", message)
        self.assertNotIn("bad archive member", message)
        self.assertNotIn("unreadable archive", message)
        self.assertEqual(calls, [])

    def test_read_archive_accepts_exact_one_mib_member(self):
        label = "_archive/2026-12.bz2"
        path = self.root / "exact-cap.bz2"
        blob = _declared_size_archive(1048576)
        self.assertLess(len(blob), 4096)
        path.write_bytes(blob)
        calls = []

        def spy(bundle, member):
            calls.append(member.size)
            reader = mock.Mock()
            reader.read.return_value = b"x"
            return reader

        real_open = tarfile.open

        def open_padded(name, mode="r", **kwargs):
            bundle = real_open(name, mode, **kwargs)
            bundle.fileobj = _EofPad(bundle.fileobj)
            return bundle

        with mock.patch("tarfile.open", open_padded):
            with mock.patch.object(tarfile.TarFile, "extractfile", spy):
                members = do.read_archive(path, label)
        self.assertEqual(calls, [1048576])
        self.assertEqual(members["capped-item"], ("done", b"x"))
        self.assertLess(len(members["capped-item"][1]), 1048576)

    def test_check_and_list_reject_oversized_archive_member(self):
        board_tmp = tempfile.TemporaryDirectory()
        self.addCleanup(board_tmp.cleanup)
        board = Path(board_tmp.name) / ".issues"
        shutil.copytree(REPO / ".issues", board, ignore=shutil.ignore_patterns("__pycache__"))
        script = board / "do.py"

        def run(*args):
            return subprocess.run(
                [sys.executable, str(script), *args],
                capture_output=True,
                text=True,
                check=False,
            )

        created = run("--new", "done/tiny-item", "--title", "Tiny")
        self.assertEqual(created.returncode, 0, created.stderr)
        archived = run("--archive", "tiny-item")
        self.assertEqual(archived.returncode, 0, archived.stderr)
        bundles = list((board / "_archive").glob("*.bz2"))
        self.assertEqual(len(bundles), 1)
        bundle = bundles[0]
        label = f"_archive/{bundle.name}"
        self.assertLess(bundle.stat().st_size, 4096)

        checked = run("--check")
        self.assertEqual(checked.returncode, 0, checked.stderr)
        self.assertEqual(checked.stdout, "")
        self.assertNotIn("exceeds 1048576 bytes", checked.stderr)

        blob = _declared_size_archive(1048577, name="done/tiny-item.md")
        self.assertLess(len(blob), 4096)
        bundle.write_bytes(blob)

        checked = run("--check")
        self.assertEqual(checked.returncode, 1)
        self.assertIn(label, checked.stderr)
        self.assertIn("exceeds 1048576 bytes", checked.stderr)
        self.assertEqual(checked.stdout, "")

        listed = run("--list")
        self.assertEqual(listed.returncode, 1)
        self.assertIn(label, listed.stderr)
        self.assertIn("exceeds 1048576 bytes", listed.stderr)
        self.assertEqual(listed.stdout, "")

    def test_locked_list_deletes_regular_archive_scratch_temps(self):
        shutil.copy(REPO / ".issues" / "options.json", self.root / "options.json")
        archive = self.root / "_archive"
        archive.mkdir()
        november = archive / ".2026-11.bz2.tmp"
        december = archive / ".2026-12.bz2.tmp"
        november.write_bytes(b"not a bzip2 archive")
        december.write_bytes(b"also not a bzip2 archive")
        opened = []
        real_open = tarfile.open

        def spy(name, mode="r", *args, **kwargs):
            opened.append(str(name))
            return real_open(name, mode, *args, **kwargs)

        out = io.StringIO()
        err = io.StringIO()
        with mock.patch("tarfile.open", spy):
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = do.main(["--list"], root=self.root)
        self.assertEqual(code, 0, err.getvalue())
        self.assertFalse(november.exists())
        self.assertFalse(december.exists())
        self.assertNotIn("bad archive name: _archive/.2026-11.bz2.tmp", err.getvalue())
        self.assertNotIn("bad archive name: _archive/.2026-12.bz2.tmp", err.getvalue())
        self.assertEqual(opened, [])
        notes = archive / "notes.txt"
        notes.write_text("notes\n", encoding="utf-8")
        _index, errors = do.scan_archives(self.root)
        self.assertIn("bad archive name: _archive/notes.txt", errors)
        self.assertTrue(notes.is_file())

    def test_locked_list_leaves_archive_scratch_symlink(self):
        shutil.copy(REPO / ".issues" / "options.json", self.root / "options.json")
        outside = self.root / "kept-bytes"
        outside.write_bytes(b"keep me")
        archive = self.root / "_archive"
        archive.mkdir()
        link = archive / ".2026-11.bz2.tmp"
        link.symlink_to(outside)
        out = io.StringIO()
        err = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = do.main(["--list"], root=self.root)
        self.assertEqual(code, 1)
        self.assertTrue(link.is_symlink())
        self.assertEqual(outside.read_bytes(), b"keep me")
        self.assertIn("bad archive name: _archive/.2026-11.bz2.tmp", err.getvalue())
        _index, errors = do.scan_archives(self.root)
        self.assertIn("bad archive name: _archive/.2026-11.bz2.tmp", errors)
        self.assertEqual(link.resolve(), outside.resolve())

    def test_locked_list_still_rejects_other_archive_names(self):
        shutil.copy(REPO / ".issues" / "options.json", self.root / "options.json")
        archive = self.root / "_archive"
        archive.mkdir()
        names = ["notes.txt", "foo.tmp", ".notes.tmp", "2026-11.bz2.tmp"]
        for name in names:
            (archive / name).write_text("leave me\n", encoding="utf-8")
        nested = archive / "nested"
        nested.mkdir()
        outside = self.root / ".2026-11.bz2.tmp"
        outside.write_bytes(b"not under _archive")
        err = io.StringIO()
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
            code = do.main(["--list"], root=self.root)
        self.assertEqual(code, 1)
        self.assertIn("bad archive name:", err.getvalue())
        for name in names:
            self.assertEqual((archive / name).read_text(encoding="utf-8"), "leave me\n")
        self.assertTrue(nested.is_dir())
        self.assertEqual(outside.read_bytes(), b"not under _archive")
        _index, errors = do.scan_archives(self.root)
        for name in names + ["nested"]:
            self.assertIn(f"bad archive name: _archive/{name}", errors)

    def _copied_board(self):
        board_tmp = tempfile.TemporaryDirectory()
        self.addCleanup(board_tmp.cleanup)
        board = Path(board_tmp.name) / ".issues"
        shutil.copytree(REPO / ".issues", board, ignore=shutil.ignore_patterns("__pycache__"))
        script = board / "do.py"

        def run(*args):
            return subprocess.run(
                [sys.executable, str(script), *args],
                capture_output=True,
                text=True,
                check=False,
            )

        return board, run

    def test_list_cli_drops_stale_archive_temp_and_prints_live_issue(self):
        board, run = self._copied_board()
        created = run("--new", "inbox/visible-item", "--title", "Visible")
        self.assertEqual(created.returncode, 0, created.stderr)
        scratch = board / "_archive" / ".2026-11.bz2.tmp"
        scratch.parent.mkdir()
        scratch.write_bytes(b"not a bzip2 archive")
        listed = run("--list")
        self.assertEqual(listed.returncode, 0, listed.stderr)
        self.assertIn("inbox/visible-item\n", listed.stdout)
        self.assertNotIn("bad archive name: _archive/.2026-11.bz2.tmp", listed.stderr)
        self.assertFalse(scratch.exists())

    def _set_blocked_by(self, path, ids):
        if not ids:
            block = "blocked_by: []\n"
        else:
            block = "blocked_by:\n" + "".join(f"  - {item}\n" for item in ids)
        path.write_text(
            path.read_text(encoding="utf-8").replace("updated:", block + "updated:", 1),
            encoding="utf-8",
        )

    def _stage_bytes(self, board):
        found = {}
        for path in sorted(board.rglob("*.md")):
            if path.parent.name.startswith((".", "_")) or path.parent == board:
                continue
            found[f"{path.parent.name}/{path.name}"] = path.read_bytes()
        archives = {}
        folder = board / "_archive"
        if folder.is_dir():
            for path in sorted(folder.iterdir()):
                if path.is_file():
                    archives[path.name] = path.read_bytes()
        return found, archives

    def test_ready_lists_unblocked_work(self):
        board, run = self._copied_board()
        (board / "review").mkdir()
        (board / "review" / ".keep").write_text("\n", encoding="utf-8")
        created = [
            ("inbox/plain-item", "Plain"),
            ("backlog/empty-block", "Empty block"),
            ("doing/active-item", "Active"),
            ("backlog/done-waiter", "Waits on done"),
            ("backlog/archive-waiter", "Waits on archive"),
            ("backlog/doing-waiter", "Waits on doing"),
            ("backlog/mixed-waiter", "Waits on both"),
            ("backlog/review-waiter", "Waits on review"),
            ("backlog/inbox-waiter", "Waits on inbox"),
            ("done/finished-item", "Finished"),
            ("review/held-item", "Held"),
            ("backlog/old-block", "Old block"),
        ]
        for spec, title in created:
            result = run("--new", spec, "--title", title)
            self.assertEqual(result.returncode, 0, result.stderr)
        self._set_blocked_by(board / "done" / "finished-item.md", ["active-item"])
        self._set_blocked_by(board / "backlog" / "empty-block.md", [])
        self._set_blocked_by(board / "backlog" / "done-waiter.md", ["finished-item"])
        self._set_blocked_by(board / "backlog" / "archive-waiter.md", ["old-block"])
        self._set_blocked_by(board / "backlog" / "doing-waiter.md", ["active-item"])
        self._set_blocked_by(board / "backlog" / "mixed-waiter.md", ["finished-item", "active-item"])
        self._set_blocked_by(board / "backlog" / "review-waiter.md", ["held-item"])
        self._set_blocked_by(board / "backlog" / "inbox-waiter.md", ["plain-item"])
        checked = run("--check")
        self.assertEqual(checked.returncode, 0, checked.stderr)
        self.assertEqual(checked.stdout, "")
        archived = run("--archive", "old-block")
        self.assertEqual(archived.returncode, 0, archived.stderr)
        self.assertIn("backlog/old-block.md -> _archive/", archived.stdout)
        before_issues, before_archives = self._stage_bytes(board)
        ready = run("--ready")
        self.assertEqual(ready.returncode, 0, ready.stderr)
        self.assertEqual(ready.stderr, "")
        self.assertEqual(
            ready.stdout,
            "\n".join(
                [
                    "backlog/archive-waiter",
                    "backlog/done-waiter",
                    "backlog/empty-block",
                    "doing/active-item",
                    "inbox/plain-item",
                ]
            )
            + "\n",
        )
        self.assertNotIn("doing-waiter", ready.stdout)
        self.assertNotIn("mixed-waiter", ready.stdout)
        self.assertNotIn("review-waiter", ready.stdout)
        self.assertNotIn("inbox-waiter", ready.stdout)
        self.assertNotIn("finished-item", ready.stdout)
        self.assertNotIn("held-item", ready.stdout)
        self.assertNotIn("old-block", ready.stdout)
        self.assertEqual(self._stage_bytes(board), (before_issues, before_archives))

    def test_ready_empty_list_exits_zero(self):
        board, run = self._copied_board()
        created = run("--new", "done/finished-only", "--title", "Finished only")
        self.assertEqual(created.returncode, 0, created.stderr)
        ready = run("--ready")
        self.assertEqual(ready.returncode, 0, ready.stderr)
        self.assertEqual(ready.stdout, "")
        self.assertEqual(ready.stderr, "")

    def test_ready_check_error_exits_one_with_empty_stdout(self):
        board, run = self._copied_board()
        created = run("--new", "backlog/bad-wait", "--title", "Bad wait")
        self.assertEqual(created.returncode, 0, created.stderr)
        self._set_blocked_by(board / "backlog" / "bad-wait.md", ["missing-issue"])
        checked = run("--check")
        ready = run("--ready")
        self.assertEqual(checked.returncode, 1)
        self.assertEqual(ready.returncode, 1)
        self.assertEqual(ready.stdout, "")
        self.assertEqual(ready.stderr, checked.stderr)
        self.assertIn(
            "blocked_by is not on the board: missing-issue in backlog/bad-wait.md",
            ready.stderr,
        )

    def test_ready_exit_gate_and_known_bad_move(self):
        board, run = self._copied_board()
        for spec, title in (
            ("backlog/open-work", "Open work"),
            ("backlog/waiting-work", "Waiting work"),
            ("backlog/archive-work", "Archive work"),
            ("backlog/parked-work", "Parked work"),
            ("doing/other", "Other"),
            ("done/finished-work", "Finished work"),
        ):
            result = run("--new", spec, "--title", title)
            self.assertEqual(result.returncode, 0, result.stderr)
        self._set_blocked_by(board / "backlog" / "waiting-work.md", ["other"])
        self._set_blocked_by(board / "backlog" / "archive-work.md", ["parked-work"])
        checked = run("--check")
        self.assertEqual(checked.returncode, 0, checked.stderr)
        archived = run("--archive", "parked-work")
        self.assertEqual(archived.returncode, 0, archived.stderr)
        self.assertFalse((board / "backlog" / "parked-work.md").exists())
        hidden = run("--ready")
        self.assertEqual(hidden.returncode, 0, hidden.stderr)
        self.assertEqual(
            hidden.stdout,
            "backlog/archive-work\nbacklog/open-work\ndoing/other\n",
        )
        self.assertNotIn("waiting-work", hidden.stdout)
        self.assertNotIn("finished-work", hidden.stdout)
        moved_done = run("--move", "other", "done")
        self.assertEqual(moved_done.returncode, 0, moved_done.stderr)
        self.assertEqual(moved_done.stdout, "done/other.md\n")
        shown = run("--ready")
        self.assertEqual(shown.returncode, 0, shown.stderr)
        self.assertEqual(
            shown.stdout,
            "backlog/archive-work\nbacklog/open-work\nbacklog/waiting-work\n",
        )
        self.assertNotIn("doing/other", shown.stdout)
        self.assertNotIn("done/other", shown.stdout)
        self.assertNotEqual(shown.stdout, hidden.stdout)
        moved_doing = run("--move", "other", "doing")
        self.assertEqual(moved_doing.returncode, 0, moved_doing.stderr)
        self.assertEqual(moved_doing.stdout, "doing/other.md\n")
        hidden_again = run("--ready")
        self.assertEqual(hidden_again.returncode, 0, hidden_again.stderr)
        self.assertEqual(
            hidden_again.stdout,
            "backlog/archive-work\nbacklog/open-work\ndoing/other\n",
        )
        self.assertNotIn("waiting-work", hidden_again.stdout)
        self.assertNotEqual(hidden_again.stdout, shown.stdout)

        empty_board, empty_run = self._copied_board()
        only_done = empty_run("--new", "done/finished-only", "--title", "Finished only")
        self.assertEqual(only_done.returncode, 0, only_done.stderr)
        empty = empty_run("--ready")
        self.assertEqual(empty.returncode, 0, empty.stderr)
        self.assertEqual(empty.stdout, "")
        self.assertEqual(empty.stderr, "")

        bad_board, bad_run = self._copied_board()
        bad_created = bad_run("--new", "backlog/bad-wait", "--title", "Bad wait")
        self.assertEqual(bad_created.returncode, 0, bad_created.stderr)
        self._set_blocked_by(bad_board / "backlog" / "bad-wait.md", ["missing-issue"])
        bad_check = bad_run("--check")
        bad_ready = bad_run("--ready")
        self.assertEqual(bad_check.returncode, 1)
        self.assertEqual(bad_ready.returncode, 1)
        self.assertEqual(bad_ready.stdout, "")
        self.assertEqual(bad_ready.stderr, bad_check.stderr)
        self.assertIn(
            "blocked_by is not on the board: missing-issue in backlog/bad-wait.md",
            bad_ready.stderr,
        )

    def test_ready_rolling_notice_stays_on_stderr(self):
        board, run = self._copied_board()
        options = json.loads((board / "options.json").read_text(encoding="utf-8"))
        options["rolling_archive"]["keep"] = 0
        (board / "options.json").write_text(json.dumps(options) + "\n", encoding="utf-8")
        opened = run("--new", "backlog/still-open", "--title", "Still open")
        self.assertEqual(opened.returncode, 0, opened.stderr)
        finished = run("--new", "done/old-done", "--title", "Old done")
        self.assertEqual(finished.returncode, 0, finished.stderr)
        issue = (board / "backlog" / "still-open.md").read_bytes()
        ready = run("--ready")
        self.assertEqual(ready.returncode, 0, ready.stderr)
        self.assertEqual(ready.stdout, "backlog/still-open\n")
        self.assertIn("done/old-done.md -> _archive/", ready.stderr)
        self.assertEqual((board / "backlog" / "still-open.md").read_bytes(), issue)
        self.assertFalse((board / "done" / "old-done.md").exists())

    def test_list_cli_rejects_notes_txt_in_archive(self):
        board, run = self._copied_board()
        notes = board / "_archive" / "notes.txt"
        notes.parent.mkdir()
        notes.write_text("notes\n", encoding="utf-8")
        listed = run("--list")
        self.assertEqual(listed.returncode, 1)
        self.assertIn("bad archive name: _archive/notes.txt", listed.stderr)
        self.assertEqual(notes.read_text(encoding="utf-8"), "notes\n")


if __name__ == "__main__":
    unittest.main()
