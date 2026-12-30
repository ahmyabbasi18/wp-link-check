"""Run with python -m unittest; no network access required."""
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import Mock, patch

import linkcheck


class ReportTests(unittest.TestCase):
    def run_report(self, *args):
        site = "https://example.com"
        pages = [f"{site}/post-{i}" for i in range(1, 16)]
        target = "https://example.org/a|b"
        body = f'<a href="{target}">old</a><a href="{target}">again</a>'

        def page(url, timeout):
            return Mock(url=url, text=body, status_code=200, headers={"content-type": "text/html"})

        output = io.StringIO()
        with patch.object(sys, "argv", ["linkcheck.py", site, *args]), \
                patch.object(linkcheck, "sitemap_urls", return_value=pages), \
                patch.object(linkcheck.s, "get", side_effect=page), \
                patch.object(linkcheck, "check", return_value=(404, target, "")), \
                redirect_stdout(output):
            linkcheck.main()
        self.assertEqual(json.loads(output.getvalue())["broken_count"], 1)

    def test_markdown_groups_all_pages_in_one_row(self):
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder) / "reports" / "links.md"
            self.run_report("--format", "md", "--out", str(out))
            rows = [s for s in out.read_text(encoding="utf-8").splitlines() if s.startswith("|")]
            self.assertEqual(len(rows), 3)
            self.assertIn("404", rows[2])
            self.assertIn("https://example.org/a&#124;b", rows[2])
            self.assertEqual(rows[2].count("https://example.com/"), 16)

    def test_json_keeps_its_page_limit(self):
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder) / "links.json"
            self.run_report("--out", str(out))
            broken = json.loads(out.read_text())["broken"]
            self.assertEqual(len(broken), 1)
            self.assertEqual(len(broken[0]["pages"]), 15)
            self.assertEqual(broken[0]["page_count"], 16)

    def test_no_broken_links(self):
        self.assertEqual(linkcheck.markdown_report([]), "No broken links found.\n")
