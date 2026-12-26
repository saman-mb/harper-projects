import json
import plistlib
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import install
import transport


class Installation(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.target = self.home / ".local/share/harper-projects"
        self.plugin = self.home / ".hermes/plugins/harper-projects"
        self.agent = self.home / "Library/LaunchAgents/local.harper.projects.plist"
        self.route = transport.Route(
            port=5001,
            host="example",
            alias="small",
            backend="local",
            model_id="example-model",
        )
        self.snapshot = {
            "children": {"cuttle-router": {"port": 5001}},
            "controller": {
                "models": {
                    "small": {
                        "placements": [
                            {
                                "host": "example",
                                "backend": "local",
                                "model_id": "example-model",
                            }
                        ]
                    }
                }
            },
        }

    def test_explicit_choice(self):
        self.assertEqual(install.choose(self.snapshot, "small", "example"), self.route)
        with self.assertRaises(ValueError):
            install.choose(self.snapshot, "auto", "example")
        self.snapshot["controller"]["models"]["small"]["placements"] *= 2
        with self.assertRaises(ValueError):
            install.choose(self.snapshot, "small", "example")

    def test_new_and_repeat_install(self):
        install.publish(self.home, self.route, Path(sys.executable))
        self.assertTrue((self.plugin / "__init__.py").is_file())
        self.assertEqual(
            json.loads((self.target / "route.json").read_text())["alias"], "small"
        )
        self.assertFalse((self.target / "private").exists())
        self.assertTrue((self.target / "roles/eden.md").exists())
        self.assertEqual(
            plistlib.loads(self.agent.read_bytes())["ProgramArguments"][-1],
            str(self.target / "runner.py"),
        )
        self.assertEqual(self.target.stat().st_mode & 0o077, 0)
        with self.assertRaises(FileExistsError):
            install.publish(self.home, self.route, Path(sys.executable))

    def test_no_overwrite(self):
        self.plugin.mkdir(parents=True)
        with self.assertRaises(FileExistsError):
            install.publish(self.home, self.route, Path(sys.executable))
        self.assertFalse(self.target.exists())

    def test_failed_install_rolls_back_only_new_paths(self):
        with patch("install.shutil.copyfile", side_effect=OSError):
            with self.assertRaises(OSError):
                install.publish(self.home, self.route, Path(sys.executable))
        self.assertFalse(
            any(x.exists() for x in (self.plugin, self.target, self.agent))
        )

    def test_unhealthy_route(self):
        with self.assertRaises(transport.Blocked):
            self.route.check(self.snapshot)
