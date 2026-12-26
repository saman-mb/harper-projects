import contextlib
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import projects as p
import worker as w


class Test(unittest.TestCase):
    def setUp(self):
        temp_route = tempfile.TemporaryDirectory()
        self.addCleanup(temp_route.cleanup)
        route = Path(temp_route.name) / "route.json"
        route.write_text('{"alias":"fixture"}')
        for module in ("worker", "projects"):
            mock = patch(module + ".ROUTE", route)
            mock.start()
            self.addCleanup(mock.stop)

        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        self.repo = self.root / "dev" / "demo"
        self.repo.mkdir(parents=True)
        (self.repo / "calc.py").write_text("def add(a,b): return a-b\n")
        (self.repo / "test_calc.py").write_text(
            "import unittest, calc\nclass Test(unittest.TestCase):\n def test_add(self):self.assertEqual(calc.add(3,2),5)\n"
        )
        self.proj = p.Projects(self.root / "state", self.root / "dev")
        self.addCleanup(self.proj.close)
        self.cmd = lambda s: self.proj.command("a" * 64, s)

    def prepare(self):
        for s in [
            "new demo",
            "goal Fix addition",
            "files calc.py | - | test_calc.py",
            "done Correct 3+2 and preserve signature",
            "limits No other edits",
        ]:
            result = self.cmd(s)
        self.assertIn("/harper go ", result)
        return result.split("/harper go ")[1].split()[0]

    def test_grants(self):
        key = self.prepare()
        self.assertIn("Waiting", self.cmd("brief"))
        self.assertIn("draft", self.cmd("new other"))
        self.assertNotIn("Queued", self.cmd("go " + key))
        self.cmd("use demo")
        self.proj.command("b" * 64, "use demo")
        self.assertNotIn("Queued", self.proj.command("b" * 64, "go " + key))
        (self.repo / "calc.py").write_text("different")
        self.assertNotIn("Queued", self.cmd("go " + key))
        self.assertIsNone(self.proj.claim())

    def test_resume(self):
        key = self.prepare()
        self.assertIn("Queued", self.cmd("go " + key))
        self.assertNotIn("Queued", self.cmd("go " + key))
        self.assertIn("paused", self.cmd("pause"))
        self.assertIsNone(self.proj.claim())
        self.assertIn("Queued", self.cmd("resume"))
        j = self.proj.claim()
        self.assertIsNone(self.proj.claim())
        self.cmd("cancel")
        self.assertFalse(self.proj.live(j))
        self.assertFalse(self.proj.finish(j, "ready", "late"))
        self.assertNotIn("late", self.cmd("show"))

    def test_files(self):
        self.cmd("new demo")
        self.cmd("goal test")
        (self.repo / "bad.py").symlink_to(self.repo / "calc.py")
        for f in [
            "../calc.py",
            ".env",
            "bad.py",
            "calc.py | calc.py | -",
            "calc.py | - | calc.py",
            ";id",
            "test_calc.py",
        ]:
            self.assertNotIn("success", self.cmd("files " + f))
            self.assertEqual(self.proj.record("demo")["state"], "draft")
            self.assertNotIn("files", self.proj.record("demo")["spec"])

    def test_memory(self):
        self.cmd("new demo")
        self.cmd("goal first")
        self.cmd("files none")
        self.cmd("done exact facts")
        self.cmd("limits no sending")
        self.cmd("note Friday is a holiday")
        self.assertIn("Friday", self.cmd("show"))
        self.cmd("new second")
        self.assertNotIn("Friday", self.cmd("show"))
        with contextlib.closing(
            p.Projects(self.root / "state", self.root / "dev")
        ) as other:
            self.assertIn("Friday", other.command("a" * 64, "use demo"))

    def test_engine(self):
        self.cmd("go " + self.prepare())
        j = self.proj.claim()
        calls = []

        def ask(role, context):
            calls.append(role)
            return {
                "policy": "ALLOW",
                "plan": "Fix the operator",
                "write": "def add(a,b): return a+b\n",
                "review": "PASS\nThe operator is correct.",
            }[role]

        w.run(self.proj, j, ask)
        self.assertEqual(self.proj.record("demo")["state"], "ready")
        self.assertIn("review", calls)
        self.assertIn("return a-b", (self.repo / "calc.py").read_text())
        self.assertIn("return a+b", self.cmd("diff"))
        self.assertIn(
            "accepted",
            self.cmd(
                "accept " + self.cmd("show").split("/harper accept ")[1].split()[0]
            ),
        )

    def test_verification(self):
        self.cmd("go " + self.prepare())
        j = self.proj.claim()
        with patch.object(w, "verify", return_value=(False, "test failed")):
            w.run(
                self.proj,
                j,
                lambda role, c: "ALLOW" if role == "policy" else "PASS\nwrong",
            )
        self.assertEqual(self.proj.record("demo")["state"], "blocked")
        self.assertNotIn("/harper accept", self.cmd("show"))

    def test_sandbox(self):
        outside = self.root / "private"
        outside.write_text("private")
        (self.repo / "test_calc.py").write_text(f"""import unittest,socket,os
class Test(unittest.TestCase):
 def test_security(self):
  with self.assertRaises(OSError):open({str(outside)!r})
  with self.assertRaises(OSError):open('write','w')
  with self.assertRaises(OSError):socket.create_connection(('127.0.0.1',9120))
  with self.assertRaises(OSError):os.fork()
""")
        ok, msg = w.sandbox(self.repo, "test_calc.py")
        self.assertTrue(ok, msg)

    def test_no_grant_without_test(self):
        self.cmd("new demo")
        self.cmd("goal fix")
        self.assertIn("test", self.cmd("files calc.py | - | -").lower())
        self.assertNotIn("files", self.proj.record("demo")["spec"])

    def test_pause_on_repair(self):
        self.cmd("go " + self.prepare())
        count = []

        def ask(role, c):
            if role == "write":
                count.append(1)
                if len(count) == 2:
                    self.cmd("pause")
                return "def add(a,b): return 10"
            return "ALLOW" if role == "policy" else "test"

        w.run(self.proj, self.proj.claim(), ask)
        self.assertEqual(self.proj.record("demo")["state"], "paused")
        self.assertNotIn("Queued", self.cmd("resume"))
        self.assertEqual(len(count), 2)

    def test_history(self):
        self.cmd("go " + self.prepare())
        job = self.proj.claim()
        w.run(
            self.proj,
            job,
            lambda role, _: (
                "def add(a,b): return a+b"
                if role == "write"
                else ("ALLOW" if role == "policy" else "PASS")
            ),
        )
        self.cmd("accept " + self.cmd("show").split("/harper accept ")[1].strip())
        self.cmd("next other goal")
        self.assertIn("a+b", self.cmd("version 1"))
        self.assertNotIn("a+b", self.cmd("version 2"))
        self.assertIn("Fix addition", self.cmd("memory"))

    def test_policy_hold(self):
        self.cmd("go " + self.prepare())
        j = self.proj.claim()
        roles = []

        def call(role, ctx):
            roles.append(role)
            return "HOLD" if role == "policy" else "Blocked action requested"

        w.run(self.proj, j, call)
        self.assertEqual(roles, ["plan", "policy"])
        self.assertEqual(self.proj.record("demo")["state"], "blocked")

    def test_project_parallel(self):
        self.cmd("go " + self.prepare())
        active = self.proj.claim()
        for step in [
            "new memo",
            "goal Draft a letter",
            "files none",
            "done short",
            "limits local only",
        ]:
            result = self.cmd(step)
        self.cmd("go " + result.split("/harper go ")[1])
        second = self.proj.claim()
        self.assertNotEqual(active["name"], second["name"])
        self.cmd("pause")
        self.assertTrue(self.proj.live(active))
        self.assertFalse(self.proj.live(second))

    def test_recovery(self):
        self.cmd("go " + self.prepare())
        j = self.proj.claim()
        self.proj.recover()
        self.assertFalse(self.proj.live(j))
        self.assertIsNone(self.proj.claim())
        self.assertIn("interrupted", self.cmd("brief").lower())


if __name__ == "__main__":
    unittest.main()
