import tempfile
import unittest
from pathlib import Path

from scripts.report_delivery import LIMIT, MARKER, NOTICE, byte_count, prepare, publish, report_parts


class TestReportDelivery(unittest.TestCase):
    def test_normal_report_unchanged(self):
        report = "- [owner/repo](https://github.com/owner/repo): v1 → v2\n"
        self.assertEqual(report_parts(report), (report, []))

    def test_links_are_never_compacted(self):
        line = "- [long-owner/long-repository](https://github.com/long-owner/long-repository): v1 → v2\n"
        body, comments = report_parts("## Overview\n<!-- weekly-report-comment: Metadata changes -->\n" + line * 850)
        self.assertIn("Metadata changes", body)
        self.assertTrue(comments)
        self.assertEqual(sum(p.count(line) for p in comments), 850)
        self.assertNotIn("<https://github.com/", "".join([body, *comments]))
        self.assertTrue(all(byte_count(p) <= LIMIT for p in [body, *comments]))

    def test_overflow_keeps_every_comparison_and_utf8_bound(self):
        rows = [f"- entry-{i:04}: before → after 🚀\n" for i in range(4000)]
        report = "## Release digest\n\n<!-- weekly-report-comment: Other latest-release changes (4000) -->\n" + "".join(rows)
        body, comments = report_parts(report)
        self.assertGreater(len(comments), 1)
        self.assertIn(NOTICE, body)
        all_parts = [body, *comments]
        self.assertTrue(all(byte_count(p) <= LIMIT for p in all_parts))
        self.assertNotIn("<details>", "".join(all_parts))
        self.assertIn("Other latest-release changes (4000)", "".join(all_parts))
        for row in rows:
            self.assertEqual(sum(p.count(row) for p in all_parts), 1)
        for index, comment in enumerate(comments, 1):
            self.assertTrue(comment.startswith(MARKER))
            self.assertIn(f"part {index}/{len(comments)}", comment)

    def test_indented_description_comparison_stays_together(self):
        record = "- owner/repo\n  - **Before:** " + "a" * 200 + "\n  - **After:** " + "b" * 200 + "\n"
        body, comments = report_parts(record * 10, limit=900)
        self.assertEqual(sum(p.count(record) for p in [body, *comments]), 10)

    def test_small_semantic_sections_still_follow_body(self):
        body, comments = report_parts("## Overview\n<!-- weekly-report-comment: Metadata changes -->\n- one\n<!-- weekly-report-comment: Other latest-release changes -->\n- two\n")
        self.assertIn("Metadata changes", body)
        self.assertIn("Other latest-release changes", body)
        self.assertNotIn("- one", body)
        self.assertEqual(len(comments), 2)
        self.assertIn("- one", comments[0])
        self.assertIn("- two", comments[1])
        self.assertNotIn("weekly-report-comment:", "".join(comments))

    def test_oversized_record_fails_explicitly(self):
        with self.assertRaisesRegex(ValueError, "One report entry"):
            report_parts("## Overview\n<!-- weekly-report-comment: Metadata changes -->\n- " + "🚀" * 300, limit=900)

    def test_prepare_and_publish_update_remove_only_marked_comments(self):
        calls = []
        def api(*args):
            calls.append(args)
            return "12\n34\n" if "--paginate" in args else ""
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp) / "parts"
            directory.mkdir()
            (directory / "part-000001.md").write_text("old")
            body = Path(temp) / "body.md"
            body.write_text("Small report")
            prepare(body, directory)
            self.assertEqual(list(directory.iterdir()), [])
            (directory / "part-000001.md").write_text("new")
            publish("owner/repo", 123, directory, api=api)
            self.assertIn("github-actions[bot]", calls[0][-1])
            self.assertIn(MARKER, calls[0][-1])
            self.assertEqual(calls[1][0], "repos/owner/repo/issues/comments/12")
            self.assertIn("PATCH", calls[1])
            self.assertEqual(calls[2], ("repos/owner/repo/issues/comments/34", "--method", "DELETE"))

    def test_publish_creates_missing_comment(self):
        calls = []
        def api(*args):
            calls.append(args)
            return ""
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            (directory / "part-000001.md").write_text("new")
            publish("owner/repo", 123, directory, api=api)
        self.assertEqual(calls[1][0], "repos/owner/repo/issues/123/comments")
        self.assertIn("POST", calls[1])
