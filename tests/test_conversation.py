import json
import os
import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import adapter
import channel
import projects
import worker


class Conversation(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.app = projects.Projects(root / "state", root / "dev")
        self.addCleanup(self.app.close)
        self.route = root / "route.json"
        self.route.write_text('{"alias":"fixture"}')
        self.home = root / ".hermes"
        for rel, name in [
            (".", "Robin"),
            ("profiles/remy", "Sky"),
            ("profiles/eden", "Ellis"),
        ]:
            folder = self.home / rel
            folder.mkdir(parents=True)
            (folder / "profile.yaml").write_text(
                f"ui_meta:\n  bot:\n    title: {name} · Role\n"
            )
        for mock in [
            patch("projects.PROFILES", self.home, create=True),
            patch("projects.ROUTE", self.route),
            patch("worker.ROUTE", self.route),
            patch("adapter._chief", return_value=True),
            patch(
                "adapter._run", side_effect=lambda req: channel.dispatch(self.app, req)
            ),
        ]:
            mock.start()
            self.addCleanup(mock.stop)

    def ask(self, text, **kwargs):
        return adapter.before(
            user_message=text, session_id="desk", platform="cli", **kwargs
        )

    def cmd(self, text):
        return adapter.command(text, session_id="desk", platform="cli")

    def test_local_concept(self):
        for text in (
            "Do u understand automode and projects ?",
            "do you understand projects and auto mode",
            "what is auto mode?",
            "Do you know about Projects and Automode?",
            "how does auto-mode work?",
            "What are projects and auto mode in our setup?",
        ):
            response = self.ask(text)
            self.assertEqual(response["action"], "block")
            for word in ("Auto Mode", "Robin", "Sky", "Ellis", "Say yes", "patch"):
                self.assertIn(word, response["message"])
        self.assertIn("Auto Mode", self.cmd("automode"))
        self.assertIsNone(self.ask("Fix the automatic layout"))
        self.assertIsNone(self.ask("what is automode?", parent_session_id="other"))
        self.assertEqual(self.app.all(), [])

    def test_coach_never_grants(self):
        result = self.ask("Start a new project called notes for offline search.")
        self.assertIn("ordinary language", result["context"])
        self.assertIsNone(self.app.claim())
        self.assertEqual(self.app.all(), [])
        self.assertIn("context", self.ask("Can you run Auto Mode for a new project?"))
        self.assertNotIn(
            "action", self.ask("Compare the official Hermes docs with our Auto Mode.")
        )
        self.assertIsNone(
            adapter.before("what is automode?", platform="slack", session_id="team")
        )

    def test_one_message_proposal(self):
        proposal = self.cmd(
            "draft notes :: Draft release notes :: none :: Two lines :: No publishing"
        )
        self.assertIn("/harper go ", proposal)
        self.assertEqual(self.app.record("notes")["state"], "proposed")
        self.assertIsNone(self.app.claim())
        self.assertNotIn(
            "/harper go ", self.cmd("draft notes :: Other goal :: none :: x :: y")
        )
        self.assertIn("Queued", self.cmd("go " + proposal.split("/harper go ")[1]))
        job = self.app.claim()
        self.assertEqual(job["spec"]["goal"], "Draft release notes")

        def fake(role, ctx):
            return {
                "plan": "Prepare",
                "policy": "ALLOW",
                "report": "One\nTwo",
                "review": "PASS",
            }[role]

        worker.run(self.app, job, fake)
        evidence = self.cmd("evidence")
        self.assertIn("Sky", evidence)
        self.assertIn("Ellis", evidence)

    def test_atomic_intake(self):
        for arg in (
            "draft bad :: Goal :: none ::  :: constraints",
            "draft bad :: Goal :: calc.py | - | - :: passes :: none",
            "draft bad :: Goal :: none :: ok :: password=fictional",
        ):
            self.assertNotIn("/harper go", self.cmd(arg))
            self.assertEqual(self.app.all(), [])
        repo = self.app.dev / "tool"
        repo.mkdir(parents=True)
        (repo / "test_tool.py").write_text("import unittest")
        text = self.cmd(
            "draft tool :: Fix addition :: calc.py | - | test_tool.py :: Pass tests :: Keep API"
        )
        self.assertIn("/harper go", text)
        self.assertIsNone(self.app.claim())

    def test_pre_hook_without_source_has_no_write_authority(self):
        uid = f"uid:{os.getuid()}"
        sid = "pinned"
        db = self.home / "state.db"
        with closing(sqlite3.connect(db)) as c, c:
            c.execute(
                "create table sessions(id,source,created_source,profile_name,user_id,session_key,origin_json,hidden,ended_at,end_reason,archived)"
            )
            origin = json.dumps(
                dict(platform="local", chat_id=sid, chat_type="dm", user_id=uid)
            )
            c.execute(
                "insert into sessions values(?,?,?,?,?,?,?,1,null,null,0)",
                (
                    sid,
                    "local",
                    "desktop",
                    "default",
                    uid,
                    "agent:main:local:dm:" + sid,
                    origin,
                ),
            )
        with patch("adapter._state_db", return_value=db):
            args = dict(platform="local", session_id=sid, sender_id=uid)
            self.assertIn(
                "Auto Mode", adapter.before("what is automode?", **args)["message"]
            )
            self.assertEqual(adapter.command("new private", **args), adapter.DENIED)
            question = "Ok do u have any active projects automode is enabled on?"

            def answer(text):
                response = adapter.before(text, **args)
                self.assertEqual(response["action"], "block")
                return response["message"]

            self.assertIn("No projects", answer(question))
            self.assertIn("No projects", answer("is automode running?"))
            self.assertIn("harper-pair", answer("brief"))
            self.assertIsNone(
                adapter.before(
                    question, platform="local", session_id=sid, sender_id="foreign"
                )
            )
            self.assertIsNone(
                adapter.before(
                    question, platform="local", session_id="other", sender_id=uid
                )
            )
            self.assertIsNone(
                adapter.before(
                    "brief", platform="local", session_id=sid, sender_id="foreign"
                )
            )
            self.assertIsNone(
                adapter.before(
                    "brief", platform="local", session_id="other", sender_id=uid
                )
            )
            self.assertEqual(self.app.all(), [])

            proposal = self.cmd(
                "draft orchid :: sensitive goal :: none :: one paragraph :: private"
            )
            self.cmd("go " + proposal.split("/harper go ")[1])
            result = answer(question)
            self.assertIn("1 queued", result)
            self.assertNotIn("orchid", result)
            self.assertNotIn("sensitive", result)
            self.assertIn("harper-pair", result)
            self.assertNotIn(
                "queued",
                adapter.command("activity", platform="ios", session_id="unverified"),
            )
            self.assertEqual(self.app.record("orchid")["state"], "queued")

    def test_activity_from_live_state(self):
        queries = [
            "What projects have Auto Mode enabled?",
            "Are there any active projects?",
            "what's running in auto-mode right now?",
            "Which projects is automode on?",
            "How many projects are currently running?",
            "Do you have any projects in Auto Mode?",
            "What projects are you working on?",
            "ok, is auto mode active on anything?",
            "show my active projects",
            "Is automode enabled?",
        ]
        for text in queries:
            with self.subTest(text=text):
                self.assertIn("No projects", self.ask(text)["message"])
        for text in (
            "How do I enable Auto Mode on a project?",
            "Start a new project in Auto Mode",
            "Can you enable Auto Mode on my active projects?",
            "Write about active projects",
            "How does Auto Mode work?",
        ):
            with self.subTest(text=text):
                self.assertNotIn("No projects", self.ask(text).get("message", ""))
        proposal = self.cmd(
            "draft orchid :: Private goal :: none :: one paragraph :: private"
        )
        self.assertNotIn("orchid", self.ask(queries[0])["message"])
        self.cmd("go " + proposal.split("/harper go ")[1])
        self.assertIn("1 queued", self.ask(queries[0])["message"])
        self.app.claim()
        result = self.ask(queries[0])["message"]
        self.assertIn("1 running", result)
        self.assertIn("orchid", result)
        self.assertNotIn("Private goal", result)
        self.cmd("pause")
        self.assertIn("1 paused", self.ask(queries[0])["message"])
        with patch(
            "projects.time.time", return_value=self.app.record("orchid")["until"] + 1
        ):
            self.assertNotIn("1 paused", self.ask(queries[0])["message"])
        self.cmd("cancel")
        self.assertNotIn("orchid", self.ask(queries[0])["message"])

    def test_permission_prompt_knows_local_roles(self):
        with patch("transport.Route"), patch("transport.Local") as local:
            local.return_value.return_value = ("HOLD", {"total_tokens": 10})
            worker.model_call("policy", {}, 30, None)
            prompt = local.return_value.call_args.kwargs["instruction"]
        self.assertIn("Sky", prompt)
        self.assertIn("Ellis", prompt)
        self.assertIn("local roles", prompt)
        self.assertIn("No external actions", prompt)
