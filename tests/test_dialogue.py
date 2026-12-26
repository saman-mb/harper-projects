"""The owner can run a whole project from a private conversation, without a command."""

import json
import os
import sqlite3
import sys
import tempfile
import time
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import adapter
import channel
import projects
import worker


class Dialogue(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.app = self.enterContext(
            closing(projects.Projects(self.root / "state", self.root / "dev"))
        )
        self.uid = f"uid:{os.getuid()}"
        db = self.root / "chat.db"
        with closing(sqlite3.connect(db)) as c, c:
            c.execute(
                "create table sessions(id,source,created_source,profile_name,user_id,session_key,origin_json,hidden,ended_at,end_reason,archived)"
            )
            origin = json.dumps(
                dict(platform="local", chat_id="chat", chat_type="dm", user_id=self.uid)
            )
            c.execute(
                "insert into sessions values('chat','local','desktop','default',?,'agent:main:local:dm:chat',?,1,null,null,0)",
                (self.uid, origin),
            )
        self.route = self.root / "route.json"
        self.route.write_text('{"alias":"fictional"}')
        for mock in (
            patch("projects.ROUTE", self.route),
            patch("worker.ROUTE", self.route),
            patch("adapter._chief", return_value=True),
            patch("adapter._state_db", return_value=db),
            patch(
                "adapter._run", side_effect=lambda req: channel.dispatch(self.app, req)
            ),
        ):
            self.enterContext(mock)
        self.spec = {
            "name": "notes",
            "goal": "Draft release notes for offline search",
            "files": "none",
            "done": "Two sentences about commuting",
            "limits": "No unsupported claims",
        }
        self.model = self.enterContext(
            patch(
                "worker.model_call",
                side_effect=lambda *args: (json.dumps(self.spec), 100),
            )
        )
        self.actor = adapter._actor("local", "chat", None, self.uid, read_hook=True)
        invite = channel.dispatch(
            self.app, dict(actor="a" * 64, mobile=False, command="pair")
        )
        self.assertIn(
            "linked",
            channel.dispatch(
                self.app, dict(self.actor, command="link " + invite.split("link ")[-1])
            ),
        )
        self.last = ""
        self.count = 0

    def ask(self, message, **custom):
        self.count += 1
        row = dict(
            role="user",
            content=message,
            platform_message_id=f"message-{self.count}",
            timestamp=time.time(),
            display_metadata={
                "gateway_input_owner": "admitted",
                "submission_id": f"submission-{self.count}",
            },
        )
        row.update(custom)
        result = adapter.before(
            message,
            session_id="chat",
            platform="local",
            sender_id=self.uid,
            conversation_history=[dict(role="assistant", content=self.last), row],
        )
        self.last = (result or {}).get("message", "")
        self.assertNotIn("/harper", self.last)
        return self.last

    def propose(self):
        text = self.ask(
            "I want you to manage a new project called notes. Write a two sentence release note for offline search."
        )
        self.assertIn("Two sentences", text)
        self.assertIn("notes", text)
        self.assertIsNone(self.app.claim())
        return text

    def test_speech(self):
        chief = projects.team_names()["Harper"]
        self.assertIn(
            "Two sentences",
            self.ask(f"{chief}, can you take care of the notes for the release?"),
        )
        self.assertIn("queued", self.ask(f"Yes, go ahead, {chief}."))
        self.assertIn("notes", self.ask("How's it going?"))
        self.assertIn("paused", self.ask(f"Hey {chief}, pause that."))
        self.assertIn("notes", self.ask("Any updates?"))
        self.assertIn("queued", self.ask("Can you resume work on notes?"))

    def test_name_before_activity_question(self):
        chief = projects.team_names()["Harper"]
        self.assertIn(
            "No projects",
            self.ask(f"Hey {chief}, which projects have Auto Mode enabled?"),
        )
        self.assertFalse(self.model.called)
        self.propose()
        self.ask("Yes")
        self.assertIn("notes", self.ask(f"{chief}, are any projects active?"))
        self.assertIn("notes", self.ask(f"{chief}, what projects do we have?"))

    def test_expiry_and_duplicate_turn(self):
        self.propose()
        with patch("time.time", return_value=time.time() + 2000):
            self.assertIn("proposal", self.ask("yes"))
        self.assertFalse(self.app.all())
        card = self.propose()
        reply = self.ask("Yes")
        self.last = card
        self.count -= 1
        self.assertEqual(reply, self.ask("Yes"))
        self.assertEqual(len(self.app.all()), 1)
        self.assertEqual(self.app.record("notes")["revision"], 1)

    def test_changed_source_holds_approval(self):
        repo = self.app.dev / "notes"
        repo.mkdir(parents=True)
        file = repo / "index.py"
        file.write_text("def hello(): return 'world'")
        (repo / "test_index.py").write_text("import unittest")
        self.spec.update(files="index.py | - | test_index.py")
        self.assertIn(
            "index.py",
            self.ask(
                "Start a project called notes to fix a bug in index.py and test it."
            ),
        )
        file.write_text("def hello(): return 'changed'")
        self.ask("go ahead")
        self.assertFalse(self.app.all())
        self.assertIsNone(self.app.claim())

    def test_whole_conversation(self):
        self.propose()
        self.assertIn("notes", self.ask("Yes, go ahead."))
        self.assertEqual(self.app.record("notes")["state"], "queued")
        self.ask("pause that")
        self.assertEqual(self.app.record("notes")["state"], "paused")
        self.ask("resume it")
        job = self.app.claim()
        worker.run(
            self.app,
            job,
            lambda role, ctx: {
                "plan": "Review",
                "policy": "ALLOW",
                "report": "Offline works. Good on trains.",
                "review": "PASS",
            }[role],
        )
        self.assertIn("Good on trains", self.ask("show me the result"))
        self.assertIn("accepted", self.ask("Looks good, accept it").lower())
        self.assertEqual(self.app.record("notes")["state"], "accepted")

    def test_no_guessing_or_replay(self):
        old = self.propose()
        self.last = "Something unrelated"
        self.ask("yes")
        self.assertIsNone(self.app.claim())
        self.last = old
        self.ask("yes", display_kind="internal_notification")
        self.assertIsNone(self.app.claim())
        self.last = old
        self.ask("yes", display_metadata={})
        self.assertIsNone(self.app.claim())
        self.last = old
        self.ask("yes", content="unrelated")
        self.assertIsNone(self.app.claim())
        self.last = old
        self.route.write_text('{"alias":"different"}')
        self.ask("yes")
        self.assertIsNone(self.app.claim())

    def test_clarification_and_revision(self):
        spec = self.spec.copy()
        self.spec = {"question": "What should the release note cover?"}
        self.assertIn("release note", self.ask("Start a new project called notes"))
        self.spec = spec
        first = self.ask("Offline search on the train")
        self.assertIn("Two sentences", first)
        self.spec = dict(spec, done="One sentence")
        self.assertIn("One sentence", self.ask("Actually make that one sentence"))
        self.last = first
        self.ask("go ahead")
        self.assertIsNone(self.app.claim())

    def test_no_ambient_actions(self):
        for question in [
            "hello",
            "yes",
            "what is auto mode?",
            "how do I start a project?",
            "tell me about my projects",
        ]:
            self.ask(question)
        self.assertFalse(self.model.called)
        self.assertFalse(self.app.all())
        self.app.put("paired", "")
        self.ask("Start a project called notes")
        self.assertFalse(self.app.all())
        self.assertFalse(self.model.called)

    def test_multiple_projects_and_stopped_scope(self):
        self.propose()
        self.ask("go ahead")
        self.spec = dict(self.spec, name="second")
        self.ask("Start a new project called second for release notes")
        self.ask("go ahead")
        self.assertIn("Which", self.ask("pause"))
        self.ask("Pause notes")
        self.assertEqual(self.app.record("notes")["state"], "paused")
        self.assertEqual(self.app.record("second")["state"], "queued")
        self.ask("cancel second")
        self.assertEqual(self.app.record("second")["state"], "cancelled")
        self.ask("resume second")
        self.assertEqual(self.app.record("second")["state"], "cancelled")
