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

    def start_auto(self):
        card = self.propose()
        self.assertIn("Auto Mode", card)
        self.assertIn("until", card)
        self.assertNotIn("6 milestones", card)
        self.assertNotIn("24 hours", card)
        self.assertIn("queued", self.ask("yes"))
        return self.app.claim()

    def deliver(
        self,
        job,
        answer="NEXT\nDraft verified. Still needs the second sentence.",
        draft="Search offline.",
    ):
        worker.run(
            self.app,
            job,
            lambda role, ctx: {
                "plan": "Check the copy",
                "policy": "ALLOW",
                "report": draft,
                "review": answer,
            }[role],
        )
        return self.app.record("notes")

    def test_one_approval_through_reviewed_milestones(self):
        job = self.start_auto()
        self.assertIsNone(job["until"])
        r = self.deliver(job)
        self.assertEqual(r["state"], "queued")
        self.assertIn("2", self.ask("How's it going?"))
        self.assertEqual(
            self.app.db.execute("select count(*) from notices").fetchone()[0], 0
        )
        self.assertEqual(r["calls"], 4)
        self.assertFalse(self.app.live(job))
        self.app.recover()
        second = self.app.claim()
        self.assertEqual(second["until"], job["until"])
        self.assertEqual(second["spec"], job["spec"])

        def infer(role, ctx):
            self.assertIn("Search offline.", ctx["checkpoint"]["candidate"])
            self.assertIn("second sentence", ctx["checkpoint"]["review"])
            self.assertEqual(ctx["agreement"], job["spec"])
            return {
                "plan": "Add the commute example",
                "policy": "ALLOW",
                "report": "Search offline. Find notes on the train.",
                "review": "PASS\nBoth requirements met.",
            }[role]

        worker.run(self.app, second, infer)
        r = self.app.record("notes")
        self.assertEqual(r["state"], "ready")
        self.assertEqual(r["calls"], 8)
        self.assertIsNone(self.app.claim())
        self.assertEqual(
            self.app.db.execute("select count(*) from notices").fetchone()[0], 1
        )
        self.assertIn("on the train", self.ask("show me the result"))
        self.assertIn("accepted", self.ask("yes"))
        self.assertIsNone(self.app.claim())

    def test_changed_review_or_duplicate_output_holds(self):
        job = self.start_auto()
        self.deliver(job)
        r = self.deliver(self.app.claim())
        self.assertEqual(r["state"], "blocked")
        self.assertIn("progress", r["summary"])
        self.assertIsNone(self.app.claim())

    def test_pause_restart_cancel_and_stale_finish(self):
        first = self.start_auto()
        self.deliver(first)
        second = self.app.claim()
        self.app.recover()
        self.assertFalse(self.app.live(second))
        self.assertNotEqual(self.app.record("notes")["state"], "blocked")
        self.assertIn("paused", self.ask("pause that"))
        self.assertIsNone(self.app.claim())
        self.assertIn("queued", self.ask("resume it"))
        restarted = self.app.claim()
        self.assertEqual(restarted["calls"], 4)
        self.assertIn("cancelled", self.ask("cancel it"))
        self.deliver(restarted, "PASS")
        self.assertEqual(self.app.record("notes")["state"], "cancelled")
        self.assertIsNone(self.app.claim())

    def test_hold_is_not_a_retry_or_success(self):
        job = self.start_auto()
        r = self.deliver(job, "HOLD\nWho is the audience?")
        self.assertEqual(r["state"], "blocked")
        self.assertEqual(r["attempts"], 1)
        self.assertIn("audience", self.ask("How's it going?"))
        self.assertIsNone(self.app.claim())

    def test_source_or_route_change_stops_continuation(self):
        job = self.start_auto()
        self.deliver(job)
        self.route.write_text('{"alias":"different"}')
        r = self.deliver(self.app.claim(), "PASS")
        self.assertEqual(r["state"], "blocked")
        self.assertEqual(r["calls"], 4)

    def test_transient_delay_records_request_and_can_be_paused(self):
        job = self.start_auto()
        import transport

        self.model.side_effect = transport.Busy("No slot")
        worker.run(self.app, job)
        r = self.app.record("notes")
        self.assertEqual(r["state"], "queued")
        self.assertEqual(r["calls"], 1)
        self.assertIsNone(self.app.claim())
        self.assertIn("paused", self.ask("pause that"))
        with patch("time.time", return_value=time.time() + 3500):
            self.assertIsNone(self.app.claim())
            self.assertIn("queued", self.ask("resume it"))
            again = self.app.claim()
            self.assertEqual(again["calls"], 1)
            self.assertEqual(again["until"], job["until"])

    def test_keep_going_past_six_milestones_and_thirty_days(self):
        job = self.start_auto()
        now = time.time()
        for n in range(10):
            with patch("time.time", return_value=now + (n + 1) * 4 * 86400):
                self.assertTrue(self.app.live(job))
                self.assertIn("1 running", self.app.activity(names=True))
                r = self.deliver(job, draft=f"Verified increment {n}.")
                self.assertEqual("queued", r["state"])
                self.assertEqual(12, projects.calls_left(r))
                self.assertEqual(
                    0, self.app.db.execute("select count(*) from notices").fetchone()[0]
                )
                job = self.app.claim()
                self.assertIsNotNone(job)
        with patch("time.time", return_value=now + 41 * 86400):
            self.assertIn("paused", self.ask("pause that"))
        with patch("time.time", return_value=now + 80 * 86400):
            self.app.recover()
            self.assertIsNone(self.app.claim())
            self.assertIn("1 paused", self.app.activity(names=True))
            self.assertIn("queued", self.ask("resume it"))
            job = self.app.claim()
            self.assertEqual(40, job["calls"])
            self.assertEqual(10, len(job["auto"]["completed"]))
            self.assertIn("increment 9", self.app.checkpoint(job)["candidate"])
            self.assertEqual("ready", self.deliver(job, "PASS", "Complete.")["state"])
            self.assertIsNone(self.app.claim())
            self.assertEqual(
                1, self.app.db.execute("select count(*) from notices").fetchone()[0]
            )

    def test_explicit_eight_step_review_and_independent_request_timeouts(self):
        self.spec["milestones"] = [f"Check section {n}" for n in range(8)]
        card = self.ask(
            "Start Auto Mode on notes. Write a guide with eight separately reviewed stages."
        )
        self.assertIn("Check section 7", card)
        self.assertIn("queued", self.ask("yes"))

        def model(role, ctx, remaining, permit):
            self.assertGreater(remaining, 0)
            self.assertLessEqual(remaining, 180)
            return {
                "plan": "Review",
                "policy": "ALLOW",
                "report": ctx["required_step"],
                "review": "PASS\nStep checked.",
            }[role], 20

        self.model.side_effect = model
        for n in range(8):
            job = self.app.claim()
            self.assertIsNotNone(job)
            worker.run(self.app, job)
            self.assertEqual(
                self.app.record("notes")["state"], "ready" if n == 7 else "queued"
            )
        self.assertIsNone(self.app.claim())

    def test_restart_after_month_does_not_require_new_approval(self):
        job = self.start_auto()
        self.deliver(job)
        self.app.claim()
        now = time.time() + 31 * 86400
        with patch("time.time", return_value=now):
            self.app.recover()
            self.assertEqual("queued", self.app.record("notes")["state"])
        with patch("time.time", return_value=now + 901):
            self.assertEqual(
                "ready", self.deliver(self.app.claim(), "PASS", "Final.")["state"]
            )

    def test_busy_then_interrupted_worker_resumes_when_capacity_returns(self):
        import transport

        job = self.start_auto()
        now = time.time()
        self.model.side_effect = transport.Busy("No slot")
        for n in range(5):
            with patch("time.time", return_value=now + n * 3600):
                worker.run(self.app, job if not n else self.app.claim())
        with patch("time.time", return_value=now + 5 * 3600):
            self.assertIsNotNone(self.app.claim())
            self.app.recover()
            self.assertEqual("queued", self.app.record("notes")["state"])
        with patch("time.time", return_value=now + 6 * 3600):
            self.assertEqual(
                "ready",
                self.deliver(self.app.claim(), "PASS\nChecked.", "Final result.")[
                    "state"
                ],
            )

    def test_queued_project_goes_before_another_projects_next_step(self):
        job = self.start_auto()
        older = dict(job, name="other", state="queued", until=time.time() + 1200)
        older.pop("auto")
        self.app.save(older)
        self.deliver(job)
        self.assertEqual(self.app.claim()["name"], "other")
        self.assertEqual(self.app.claim()["name"], "notes")

    def test_continuous_work_until_done_is_not_external_monitoring(self):
        self.spec["goal"] = "Run continuously until the release notes are complete"
        self.assertIn(
            "Shall I start",
            self.ask("Start auto on notes, run continuously until complete"),
        )
        self.assertIn("queued", self.ask("yes"))
        self.assertIsNone(self.app.claim()["until"])

    def test_legacy_timed_job_never_upgraded(self):
        job = self.start_auto()
        deadline = time.time() + 100
        r = self.app.record("notes")
        r["until"] = deadline
        r["auto"]["policy"] = {"hours": 24, "milestones": 6, "calls": 12, "attempts": 2}
        self.app.save(r)
        with patch("time.time", return_value=deadline + 1):
            self.assertFalse(self.app.live(job))
            self.assertIsNone(self.app.claim())
            self.assertEqual(self.app.record("notes")["state"], "expired")

    def test_auto_code_tests_and_cumulative_patch(self):
        repo = self.app.dev / "notes"
        repo.mkdir(parents=True)
        f = repo / "index.py"
        f.write_text("a=0\nb=0\n")
        (repo / "test_index.py").write_text("import unittest")
        self.spec.update(
            files="index.py | - | test_index.py", goal="set a and b to 1", done="a=b=1"
        )
        self.assertIn(
            "index.py",
            self.ask("Start Auto Mode on notes. Fix the code in index.py and test it."),
        )
        self.ask("yes")
        versions = []

        def verify(folder, scope):
            versions.append((folder / "index.py").read_text())
            return True, "passed"

        def step(role, ctx):
            second = "checkpoint" in ctx
            if second:
                self.assertEqual(ctx["checkpoint"]["edits"]["index.py"], "a=1\nb=0\n")
            return {
                "plan": "Make changes",
                "policy": "ALLOW",
                "write": "a=1\nb=1" if second else "a=1\nb=0",
                "review": "PASS" if second else "NEXT\na verified. Set b too.",
            }[role]

        with patch("worker.verify", side_effect=verify):
            worker.run(self.app, self.app.claim(), step)
            worker.run(self.app, self.app.claim(), step)
        self.assertEqual(versions, ["a=1\nb=0\n", "a=1\nb=1\n"])
        self.assertIn("+a=1", self.ask("show me the patch"))
        self.assertIn("+b=1", self.last)
        self.assertEqual(f.read_text(), "a=0\nb=0\n")

    def test_unversioned_proposal_is_not_a_continuous_grant(self):
        self.propose()
        key = next(
            k
            for (k,) in self.app.db.execute(
                "select k from settings where k like 'dialogue:%'"
            )
        )
        legacy = json.loads(self.app.get(key))
        del legacy["policy"]
        self.app.put(key, json.dumps(legacy))
        self.assertIn("no longer", self.ask("yes"))
        self.assertFalse(self.app.all())

    def test_checkpoint_integrity(self):
        job = self.start_auto()
        self.deliver(job)
        path = next((self.app.root / job["job"]).glob("checkpoint-*.json"))
        path.write_text('{"candidate":"changed"}')
        r = self.deliver(self.app.claim(), "PASS")
        self.assertEqual(r["state"], "blocked")
        self.assertEqual(r["calls"], 4)
        self.assertIsNone(self.app.claim())

    def test_rejected_model_requests_do_not_spend_repairs(self):
        import transport

        job = self.start_auto()

        def call(role, *args):
            if role == "report":
                raise transport.Busy()
            return ("ALLOW", 10)

        self.model.side_effect = call
        worker.run(self.app, job)
        self.assertEqual(self.app.record("notes")["attempts"], 0)
        self.assertEqual(self.app.record("notes")["calls"], 3)
        self.assertIsNone(self.app.claim())

    def test_capacity_waits_indefinitely_without_burning_the_call_budget(self):
        import transport

        job = self.start_auto()
        self.model.side_effect = transport.Busy("No local slot")
        now = time.time()
        for n in range(18):
            with patch("time.time", return_value=now + n * 7200):
                if n:
                    job = self.app.claim()
                worker.run(self.app, job)
                self.assertIsNone(self.app.claim())
                r = self.app.record("notes")
                self.assertEqual("queued", r["state"])
                self.assertEqual(12, projects.calls_left(r))
                self.assertGreaterEqual(r["retry_at"] - time.time(), 60)
        self.assertEqual(
            0, self.app.db.execute("select count(*) from notices").fetchone()[0]
        )
        with patch("time.time", return_value=now + 3 * 86400):
            self.assertEqual(
                "ready", self.deliver(self.app.claim(), "PASS", "Ready now.")["state"]
            )

    def test_ordered_reviews_cannot_be_skipped_by_a_pass(self):
        stages = [
            "Draft the headline only",
            "Retain the headline and add two sentences",
        ]
        self.spec["milestones"] = stages
        card = self.ask(
            "Take over notes. I want two separately reviewed milestones for the release notes"
        )
        self.assertIn(stages[0], card)
        self.assertIn(stages[1], card)
        self.ask("go ahead")

        def work(role, c):
            i = c["milestone"] - 1
            self.assertEqual(c["required_step"], stages[i])
            self.assertEqual(c["more_required"], i == 0)
            return {
                "plan": "prepare",
                "policy": "ALLOW",
                "report": ["Search offline", "Search offline. On the train."][i],
                "review": "PASS\nVerified this step.",
            }[role]

        worker.run(self.app, self.app.claim(), work)
        self.assertEqual(self.app.record("notes")["state"], "queued")
        self.assertEqual(
            self.app.db.execute("select count(*) from notices").fetchone()[0], 0
        )
        worker.run(self.app, self.app.claim(), work)
        self.assertEqual(self.app.record("notes")["state"], "ready")
        self.assertIsNone(self.app.claim())

    def test_missing_or_invalid_review_sequence_holds(self):
        for steps in [[], ["one"], ["duplicate", "duplicate"], [42, "empty"]]:
            self.spec["milestones"] = steps
            self.assertNotIn(
                "Shall I start",
                self.ask(
                    "Take over notes. I want two separately reviewed milestones for the release notes"
                ),
            )
            self.ask("go ahead")
            self.assertFalse(self.app.all())

    def test_active_local_text_submission_with_sparse_hook(self):
        with closing(sqlite3.connect(self.root / "chat.db")) as db, db:
            db.execute(
                "create table session_admissions(admission_id, request_id,principal_id,target_session_id,payload_json,intent,status)"
            )
            db.execute(
                "insert into session_admissions values('m','s',?,'chat',?,'queue','started')",
                (
                    self.uid,
                    json.dumps(
                        {
                            "text": "Take over notes as a project in full auto mode and draft two sentences"
                        }
                    ),
                ),
            )

        def hook(text, previous="", **update):
            row = dict(role="user", content=text)
            row.update(update)
            result = adapter.before(
                text,
                session_id="chat",
                platform="local",
                sender_id=self.uid,
                conversation_history=[dict(role="assistant", content=previous), row],
            )
            return (result or {}).get("message", "")

        text = "Take over notes as a project in full auto mode and draft two sentences"
        self.assertNotIn("Shall", hook(text, display_kind="internal_notification"))
        self.assertNotIn("Shall", hook(text, platform_message_id="another"))
        self.assertNotIn(
            "Shall", hook(text, display_metadata={"submission_id": "wrong"})
        )
        self.assertNotIn("Shall", hook(text + " please"))
        card = hook(text)
        self.assertIn("Shall", card)
        self.assertNotIn("queued", hook("yes", card))
        with closing(sqlite3.connect(self.root / "chat.db")) as db, db:
            db.execute("update session_admissions set status='terminal'")
            db.execute(
                "insert into session_admissions values('m2','s2',?,'chat',?,'queue','started')",
                (self.uid, json.dumps({"text": "yes"})),
            )
        self.assertNotIn("Shall", hook(text))
        self.assertIn("queued", hook("yes", card))

    def test_no_card_for_unavailable_runtime(self):
        self.spec.update(goal="Monitor the service for a month and deploy daily")
        self.assertNotIn(
            "Shall",
            self.ask("Take over notes. Monitor for a month and redeploy every day."),
        )
        self.assertFalse(self.app.all())

    def test_named_takeover_uses_prior_intent_without_new_grant(self):
        self.app.put(
            "handoff:notes",
            "The required outcome is a release note. Preserve both examples.",
        )
        self.ask("Take over notes as a project in full auto mode")
        self.assertIn(
            "Preserve both examples", self.model.call_args.args[1]["owner_context"]
        )
        self.assertIsNone(self.app.claim())

    def test_name_only_collects_outcome_without_model(self):
        self.assertIn(
            "outcome", self.ask("Take over notes as a project in full auto mode")
        )
        self.assertFalse(self.model.called)
        self.assertIn(
            "Two sentences", self.ask("I want a short release note about the train.")
        )
        self.assertIsNone(self.app.claim())

    def test_any_project_from_a_description(self):
        prompt = self.ask("Auto on a new project")
        self.assertIn("GitHub", prompt)
        self.assertIn("website", prompt)
        self.assertFalse(self.model.called)
        original = self.spec
        self.spec = {
            "question": "Should we measure success by completed commutes or saved notes?"
        }
        self.assertIn(
            "completed commutes",
            self.ask("It helps commuters take notes without a signal."),
        )
        self.spec = original
        self.assertIn("Two sentences", self.ask("Saved notes. Draft the release note."))
        self.assertIn("without a signal", str(self.model.call_args.args[1]))
        self.assertFalse(self.app.all())
        self.ask("go ahead")
        self.assertIn("auto", self.app.record("notes"))

    def test_link_intake_passes_pinned_source_to_team(self):
        url = "https://product.example/notes"
        with patch(
            "intake.fetch",
            return_value=(
                "text/html",
                b"<title>Commuter Notes</title><p>All drafts stay offline.</p>",
            ),
        ) as fetch:
            self.ask("Auto on a new project")
            reply = self.ask(url)
            self.assertIn("Commuter Notes", reply)
            self.assertIn("?", reply)
            self.assertNotIn("Shall", reply)
            self.assertFalse(self.app.all())
            proposal = self.ask(
                "Draft a short release announcement. Two sentences, no speed claims."
            )
            self.assertIn(url, proposal)
            self.assertIn(
                "drafts stay offline",
                self.model.call_args.args[1]["reference"]["excerpt"],
            )
            self.ask("yes")
            job = self.app.claim()

            def infer(role, data):
                self.assertIn("drafts stay offline", data["reference"]["excerpt"])
                return {
                    "plan": "prepare",
                    "policy": "ALLOW",
                    "report": "Offline. On the train.",
                    "review": "PASS",
                }[role]

            worker.run(self.app, job, infer)
            self.assertEqual(self.app.record("notes")["state"], "ready")
            fetch.assert_called_once()

    def test_github_direct_with_outcome_and_replacement(self):
        with patch(
            "intake.fetch",
            return_value=("text/plain", b"# Journey\nWrite notes on trains."),
        ) as fetch:
            card = self.ask(
                "auto on https://github.com/sample/journey. Write the release note in two sentences."
            )
            self.assertIn("Shall", card)
            self.assertIn("github.com/sample/journey", card)
            self.assertIn(
                "Write notes", self.model.call_args.args[1]["reference"]["excerpt"]
            )
            self.assertFalse(self.app.all())
            fetch.return_value = ("text/html", b"<title>Atlas</title><p>City maps</p>")
            self.ask("Actually use https://atlas.example/ instead")
            self.assertNotIn(
                "Write notes", str(self.model.call_args.args[1]["reference"])
            )
            self.assertEqual(fetch.call_count, 2)

    def test_inaccessible_link_asks_for_alternative_without_forgetting_intent(self):
        with patch("intake.fetch", side_effect=OSError):
            msg = self.ask(
                "Start auto on github.com/sample/travel. Draft a release note for commuters."
            )
            self.assertIn("description", msg.lower())
            self.assertFalse(self.model.called)
            self.assertFalse(self.app.all())
            self.ask("It saves offline notes on the train.")
            self.assertIn("commuters", str(self.model.call_args.args[1]))
            self.assertFalse(self.app.all())

    def test_link_outside_intake_is_never_fetched(self):
        with patch("intake.fetch") as fetch:
            self.ask("Look at https://example.com")
            self.ask("How do I start Auto Mode with https://example.com?")
            self.ask(
                "auto on https://example.com", display_kind="internal_notification"
            )
            self.assertFalse(fetch.called)

    def test_source_question_grounded_before_drafting(self):
        self.spec = {
            "question": "Should we aim to increase the number of commuters who save a first note?"
        }
        with patch(
            "intake.fetch",
            return_value=(
                "text/html",
                b"<title>Rail notes</title><p>Save notes on the train</p>",
            ),
        ):
            question = self.ask("Auto on https://notes.example")
            self.assertIn("Rail notes", question)
            self.assertIn("commuters", question)
            self.assertIn(
                "Save notes", self.model.call_args.args[1]["reference"]["excerpt"]
            )
            self.assertFalse(self.app.all())

    def test_cannot_downgrade_requested_implementation(self):
        with patch(
            "intake.fetch",
            return_value=("text/html", b"<title>Rail notes</title><p>Welcome</p>"),
        ):
            msg = self.ask(
                "Auto on https://notes.example and implement the offline feature in the app."
            )
            self.assertIn("repo", msg.lower())
            self.assertNotIn("Shall", msg)
            self.ask("yes")
            self.assertFalse(self.app.all())

    def test_new_project_does_not_inherit_first_reference(self):
        with patch(
            "intake.fetch",
            return_value=("text/html", b"<title>Store</title><p>Buy fruit</p>"),
        ):
            self.ask("Auto on https://store.example")
            self.ask("Auto on a new project")
            self.ask("Write a release note for a commuting app.")
        self.assertIsNone(self.model.call_args.args[1].get("reference"))
        self.assertNotIn("store.example", str(self.model.call_args.args[1]))

    def test_plain_discovery_question_not_lost(self):
        self.model.side_effect = lambda *args: (
            "Should we measure first saves with a pass/fail check?",
            80,
        )
        with patch(
            "intake.fetch",
            return_value=("text/html", b"<title>Notes</title><p>Offline reading</p>"),
        ):
            question = self.ask("Auto on a new project https://notes.example")
            self.assertIn("first saves", question)
        self.assertFalse(self.app.all())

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
