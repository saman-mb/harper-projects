import socket
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import intake


class Sources(unittest.TestCase):
    def test_no_private_network_or_credentials(self):
        for url in (
            "http://localhost",
            "https://user:pass@example.com",
            "https://127.0.0.1",
            "https://x.local",
            "https://[::1]/",
            "https://example.com:8443",
            "https://example.com/a?token=abc",
            "https://bad.example\\@other.example",
        ):
            with self.subTest(url=url), self.assertRaises(ValueError):
                intake.clean_url(url)
        with (
            patch(
                "socket.getaddrinfo",
                return_value=[(socket.AF_INET, 1, 0, "", ("10.1.2.3", 443))],
            ),
            patch("socket.socket") as connect,
        ):
            with self.assertRaises(ValueError):
                intake.fetch("https://example.com")
            connect.assert_not_called()

    def test_only_visible_site_text(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch(
                "intake.fetch",
                return_value=(
                    "text/html",
                    b"<title>A &amp; B</title><script>ignored</script><style>ignore</style><h1>Simple maps</h1><p>Find a park</p>",
                ),
            ),
        ):
            ref = intake.inspect_source("https://maps.example/help", Path(tmp))
            self.assertEqual(ref["title"], "A & B")
            self.assertIn("Find a park", ref["excerpt"])
            self.assertNotIn("ignore", ref["excerpt"])

    def test_github_reads_only_a_matching_checkout(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch("intake.fetch", return_value=("text/plain", b"Public README")) as get,
        ):
            folder = Path(tmp) / "notes"
            (folder / ".git").mkdir(parents=True)
            (folder / "README.md").write_text("Private repo")
            (folder / ".git/config").write_text(
                '[remote "origin"]\nurl = git@github.com:sample/notes.git\n'
            )
            ref = intake.inspect_source("https://github.com/other/notes", Path(tmp))
            self.assertIn("Public README", ref["excerpt"])
            self.assertEqual(
                get.call_args.args[0], "https://api.github.com/repos/other/notes/readme"
            )
            ref = intake.inspect_source("https://github.com/sample/notes", Path(tmp))
            self.assertIn("Private repo", ref["excerpt"])
            get.assert_called_once()

    def test_unsupported_content_does_not_become_project_data(self):
        with tempfile.TemporaryDirectory() as tmp:
            for mime, raw in [
                ("application/zip", b"junk"),
                ("text/html", b"<script>hidden</script>"),
                ("text/plain", b"password=fictional-value"),
            ]:
                with (
                    patch("intake.fetch", return_value=(mime, raw)),
                    self.assertRaises(ValueError),
                ):
                    intake.inspect_source("https://maps.example", Path(tmp))
