import contextlib
import io
import tempfile
import unittest
from pathlib import Path

from scripts.repo_state import compare, load, report, save_snapshot, snapshot


def repo(id=1, **kwargs):
    return {"id": id, "full_name": "example/repo", "private": False,
            "archived": False, "disabled": False, "fork": False,
            "default_branch": "main", "language": "Go", "mirror_url": None,
            **kwargs}


class TestRepoState(unittest.TestCase):
    def test_archive_owned_and_starred_only_once(self):
        before = snapshot([repo()], [repo()])
        after = snapshot([repo(archived=True)], [repo(archived=True)])
        self.assertEqual(compare(before, after), {
            "Archived": ["[example/repo](https://github.com/example/repo)"]})
        self.assertEqual(compare(after, before), {
            "Unarchived": ["[example/repo](https://github.com/example/repo)"]})

    def test_archive_starred_repo(self):
        self.assertIn("Archived", compare(snapshot([], [repo()]),
                                          snapshot([], [repo(archived=True)])))

    def test_rename_keeps_identity_and_tracks_other_changes(self):
        old = snapshot([repo()], [])
        new = snapshot([repo(full_name="other/new", default_branch="trunk",
                             disabled=True, language="Rust", mirror_url="https://example.org")], [])
        changes = compare(old, new)
        self.assertEqual(set(changes), {"Default branch", "Disabled",
                                        "Primary language", "Mirror URL",
                                        "Renamed or transferred (by repository ID)"})
        self.assertIn("other/new", changes["Default branch"][0])
        self.assertIn("Re-enabled", compare(new, old))

    def test_repository_settings_and_nullable_fields(self):
        old = snapshot([repo(is_template=False, has_issues=True,
                             has_discussions=False, has_wiki=True)], [])
        new = snapshot([repo(fork=True, is_template=True, has_issues=False,
                             has_discussions=True, has_wiki=False,
                             language=None)], [])
        self.assertEqual(set(compare(old, new)), {
            "Fork status", "Template status", "Issues enabled",
            "Discussions enabled", "Wiki enabled", "Primary language"})
        self.assertEqual(compare(old, old), {})

    def test_disappearance_is_not_deletion_or_archive(self):
        changes = compare(snapshot([], [repo()]), {})
        self.assertEqual(set(changes), {"No longer observed"})

    def test_lifecycle_includes_current_and_last_known_context(self):
        old = snapshot([repo()], [])
        new = snapshot([repo(archived=True)], [])
        meta = {"example/repo": {"stargazers_count": 500, "description": "Public project"}}
        self.assertIn("★ 500 — Public project", compare(old, new, meta)["Archived"][0])
        historical = {"example/repo": {"description": "Previously published description"}}
        line = compare(old, {}, {}, historical)["No longer observed"][0]
        self.assertIn("Go — Previously published description", line)
        self.assertNotIn("★ 0", line)

    def test_membership_change_while_still_observed(self):
        self.assertEqual(set(compare(snapshot([repo()], [repo()]),
                                     snapshot([repo()], []))),
                         {"Starred-list membership changes"})

    def test_missing_field_is_not_false(self):
        old = repo()
        del old["archived"]
        self.assertEqual(compare(snapshot([old], []),
                                 snapshot([repo(archived=True)], [])), {})

    def test_private_and_internal_excluded(self):
        self.assertEqual(snapshot([repo(private=True), repo(2, visibility="internal")], []), {})

    def test_snapshot_round_trip_is_deterministic(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "state.json"
            first = snapshot([repo(2), repo(1)], [])
            save_snapshot(first, path)
            initial = path.read_bytes()
            save_snapshot(snapshot([repo(1), repo(2)], []), path)
            self.assertEqual(path.read_bytes(), initial)
            self.assertEqual(load(path), first)

    def test_initial_report_has_no_fabricated_history(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            report(snapshot([repo()], []))
        self.assertIn("Initial public repository-state baseline", out.getvalue())
        self.assertNotIn("Archived", out.getvalue())


if __name__ == "__main__":
    unittest.main()
