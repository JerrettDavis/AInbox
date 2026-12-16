import importlib.util
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


REPO_ROOT = Path(__file__).resolve().parents[1]
MODULE_PATH = REPO_ROOT / "scripts" / "release_prepare.py"
SPEC = importlib.util.spec_from_file_location("release_prepare", MODULE_PATH)
release_prepare = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
sys.modules[SPEC.name] = release_prepare
SPEC.loader.exec_module(release_prepare)


class ReleasePrepareTests(unittest.TestCase):
    def test_classify_commit(self):
        self.assertEqual(
            "minor",
            release_prepare.classify_commit("feat(cli): add release command", ""),
        )
        self.assertEqual(
            "patch",
            release_prepare.classify_commit("fix: handle missing config", ""),
        )
        self.assertEqual(
            "major",
            release_prepare.classify_commit("feat!: change protocol", ""),
        )
        self.assertEqual(
            "major",
            release_prepare.classify_commit("refactor: update API", "BREAKING CHANGE: old clients fail"),
        )
        self.assertIsNone(
            release_prepare.classify_commit("docs: update README", ""),
        )

    def test_calculate_next_version(self):
        self.assertEqual(
            "0.1.0",
            release_prepare.calculate_next_version("0.1.0", "minor", None),
        )
        self.assertEqual(
            "1.3.0",
            release_prepare.calculate_next_version("1.2.3", "minor", "v1.2.3"),
        )
        self.assertEqual(
            "1.2.4",
            release_prepare.calculate_next_version("1.2.3", "patch", "v1.2.3"),
        )
        self.assertEqual(
            "2.0.0",
            release_prepare.calculate_next_version("1.2.3", "major", "v1.2.3"),
        )

    def test_calculate_next_version_rejects_non_semver(self):
        with self.assertRaises(RuntimeError):
            release_prepare.calculate_next_version("1.2", "patch", "v1.2.0")

        with self.assertRaises(RuntimeError):
            release_prepare.calculate_next_version("1.2.0", "patch", "main")

    def test_latest_release_tag_includes_detached_tags_and_uses_semver_order(self):
        with patch.object(release_prepare, "git", return_value="v0.2.9\nv0.2.18\nv0.2.19-rc.1\n"):
            self.assertEqual("v0.2.18", release_prepare.last_release_tag())

    def test_next_version_advances_from_newer_published_tag(self):
        self.assertEqual(
            "0.2.19",
            release_prepare.calculate_next_version("0.2.17", "patch", "v0.2.18"),
        )
        self.assertEqual(
            "0.4.0",
            release_prepare.calculate_next_version("0.3.0", "minor", "v0.2.18"),
        )

    def test_detached_release_tag_excludes_already_released_commits(self):
        with tempfile.TemporaryDirectory() as directory:
            def git(*args):
                subprocess.run(
                    ["git", "-c", "user.name=Test", "-c", "user.email=test@example.com", *args],
                    cwd=directory,
                    check=True,
                    capture_output=True,
                )

            git("init", "--quiet")
            git("commit", "--allow-empty", "-m", "fix: first change", "--quiet")
            git("tag", "v0.2.17")
            git("commit", "--allow-empty", "-m", "chore(release): v0.2.18", "--quiet")
            git("tag", "v0.2.18")
            git("switch", "--quiet", "--detach", "HEAD^")
            git("commit", "--allow-empty", "-m", "fix: later change", "--quiet")

            with patch.object(release_prepare, "REPO_ROOT", Path(directory)):
                tag = release_prepare.last_release_tag()
                commits = release_prepare.collect_commits(tag)
            self.assertEqual("v0.2.18", tag)
            self.assertEqual(["fix: later change"], [commit.subject for commit in commits])
            self.assertEqual(
                "0.2.19",
                release_prepare.calculate_next_version(
                    "0.2.17", release_prepare.highest_release_type(commits), tag
                ),
            )

    def test_highest_release_type_defaults_normal_commits_to_patch(self):
        commits = release_prepare.parse_log_records("abc123\x1fdocs: update README\x1f\x1e")

        self.assertEqual("patch", release_prepare.highest_release_type(commits))

    def test_parse_log_records_handles_empty_commit_body(self):
        raw = "abc123\x1ffix: handle empty bodies\x1f\x1e"
        commits = release_prepare.parse_log_records(raw)

        self.assertEqual(1, len(commits))
        self.assertEqual("abc123", commits[0].sha)
        self.assertEqual("fix: handle empty bodies", commits[0].subject)
        self.assertEqual("", commits[0].body)
        self.assertEqual("patch", commits[0].release_type)

    def test_discovers_all_versioned_plugin_json_files(self):
        paths = {path.relative_to(REPO_ROOT).as_posix() for path in release_prepare.versioned_plugin_json_files()}

        self.assertIn(".claude-plugin/plugin.json", paths)
        self.assertIn(".claude-plugin/marketplace.json", paths)
        self.assertIn(".github/plugin/plugin.json", paths)
        self.assertIn(".github/plugin/marketplace.json", paths)
        self.assertIn("plugins/agent-poll/.claude-plugin/plugin.json", paths)
        self.assertIn("plugins/elections/.claude-plugin/plugin.json", paths)


if __name__ == "__main__":
    unittest.main()
