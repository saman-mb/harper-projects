import json
import os
import sqlite3
import sys
import tempfile
import threading
import time
import unittest
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import adapter
import channel
import runner
from projects import Projects


class Phone(unittest.TestCase):
    def setUp(self):
        temp_route = tempfile.TemporaryDirectory()
        self.addCleanup(temp_route.cleanup)
        route = Path(temp_route.name) / "route.json"
        route.write_text('{"alias":"fixture"}')
        for module in ("worker", "projects"):
            mock = patch(module + ".ROUTE", route)
            mock.start()
            self.addCleanup(mock.stop)

        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.app = Projects(Path(t.name) / "state")
        self.addCleanup(self.app.close)
        self.phone = lambda x: channel.dispatch(
            self.app, dict(actor="1" * 64, command=x, mobile=True)
        )
        self.mac = lambda x: channel.dispatch(
            self.app, dict(actor="0" * 64, command=x, mobile=False)
        )

    def link(self):
        text = self.mac("pair")
        invite = text.split("/harper ")[1].strip()
        self.assertIn("linked", self.phone(invite))
        self.assertNotIn("linked", self.phone(invite))

    def test_access(self):
        self.assertNotIn("draft", self.phone("new demo"))
        self.assertNotIn("/harper link", self.phone("pair"))
        self.link()
        self.assertIn("draft", self.phone("new demo"))
        self.assertIn("demo", self.phone("brief"))
        self.mac("revoke")
        self.assertNotIn("demo", self.phone("brief"))
        self.assertNotIn("linked", self.phone("link test"))

    def test_sources(self):
        with (
            patch("adapter._chief", return_value=True),
            patch("adapter._run", side_effect=AssertionError),
        ):
            for platform in ("local", "telegram", "cron", "slack", "api_server"):
                self.assertEqual(
                    adapter.command("brief", platform=platform, session_id="x"),
                    adapter.DENIED,
                )
            src = SimpleNamespace(
                platform="local", is_bot=True, chat_type="dm", chat_id="x"
            )
            self.assertEqual(
                adapter.command("pair", platform="local", session_id="x", source=src),
                adapter.DENIED,
            )

    def test_notice(self):
        self.link()
        for x in [
            "new demo",
            "goal Private company memo",
            "files none",
            "done 100 words",
            "limits No names",
        ]:
            r = self.phone(x)
        self.phone("go " + r.split("/harper go ")[1])
        job = self.app.claim()
        self.app.finish(job, "blocked", "private error")
        results = []
        for _ in range(2):
            runner.deliver(self.app, lambda *args: results.append(args) or "queued")
        self.assertEqual(len(results), 1)
        self.assertNotIn("private", str(results))
        self.assertIn("demo", str(results))

    def test_held(self):
        self.link()
        self.phone("alerts off")
        self.phone("new demo")
        r = self.app.record("demo")
        self.app.save(r, notice=True)
        runner.deliver(self.app, lambda *args: self.fail("unexpected alert"))

    def test_interrupted(self):
        self.link()
        self.phone("new demo")
        r = self.app.record("demo")
        self.app.save(r, notice=True)
        runner.deliver(self.app, lambda *args: "unknown")
        runner.deliver(self.app, lambda *args: self.fail("replayed ambiguous delivery"))

    def test_private_local_bot_requires_pairing(self):
        owner = f"uid:{os.getuid()}"
        db = self.app.root / "bot.db"
        with closing(sqlite3.connect(db)) as c, c:
            c.execute(
                "create table sessions(id,source,created_source,profile_name,user_id,session_key,origin_json,hidden,ended_at,end_reason,archived)"
            )
            for sid, uid in [("local-main", owner), ("local-other", "foreign")]:
                origin = dict(
                    platform="local", chat_id=sid, chat_type="dm", user_id=uid
                )
                c.execute(
                    "insert into sessions values(?,?,?,?,?,?,?,?,?,NULL,0)",
                    (
                        sid,
                        "local",
                        "desktop",
                        "default",
                        uid,
                        "agent:main:local:dm:" + sid,
                        json.dumps(origin),
                        1,
                        None,
                    ),
                )

        def call(text, sid="local-main", **extra):
            base = dict(
                platform="local",
                chat_id=sid,
                chat_type="dm",
                profile="default",
                user_id=owner,
                is_bot=False,
            )
            return adapter.command(
                text,
                session_id=sid,
                platform="local",
                source=SimpleNamespace(**(base | extra)),
            )

        with (
            patch("adapter._state_db", return_value=db),
            patch("adapter._chief", return_value=True),
            patch(
                "adapter._run", side_effect=lambda req: channel.dispatch(self.app, req)
            ),
        ):
            self.assertIn("~/.local/bin/harper-pair", call("brief"))
            self.assertNotIn("/harper link ", call("pair"))
            self.mac("new south")
            invite = self.mac("pair").split("/harper ")[1]
            for bad in [
                dict(sid="local-other"),
                dict(chat_type="group"),
                dict(shared_session=True),
                dict(is_bot=True),
                dict(profile="otto"),
                dict(user_id="foreign"),
                dict(delivered_via_upstream_relay=True),
            ]:
                self.assertNotIn("linked", call(invite, **bad))

            def end(reason, archived=0):
                with closing(sqlite3.connect(db)) as c, c:
                    c.execute(
                        "update sessions set ended_at=1,end_reason=?,archived=? where id='local-main'",
                        (reason, archived),
                    )

            end("ws_orphan_reap")
            self.assertIn("~/.local/bin/harper-pair", call("brief"))
            self.assertIn("linked", call(invite))
            self.assertIn("south", call("use south"))
            self.assertNotIn("south", call("show", shared_session=True))
            end("ws_orphan_reap", 1)
            self.assertNotIn("south", call("show"))

    def test_two_worker_isolation(self):
        for name in ("alpha", "bravo", "charlie"):
            for cmd in (
                "new " + name,
                "goal Memo for " + name,
                "files none",
                "done Two lines",
                "limits none",
            ):
                answer = self.mac(cmd)
            self.mac("go " + answer.split("/harper go ")[1])
        barrier = threading.Barrier(2)

        def run(app, job):
            barrier.wait(timeout=4)
            self.assertTrue(app.live(job))
            self.assertIn(job["name"], job["spec"]["goal"])
            app.finish(job, "blocked", "Test complete")

        running = {}
        with (
            patch("runner.worker.run", side_effect=run),
            runner.ThreadPoolExecutor(max_workers=2) as pool,
        ):
            runner.dispatch(self.app, pool, running)
            self.assertEqual(len(running), 2)
            for task in running.values():
                task.result(timeout=5)
        self.assertEqual(
            sorted(r["state"] for r in self.app.all()), ["blocked", "blocked", "queued"]
        )

    def test_retry_only_offline(self):
        self.link()
        self.phone("new waiting")
        self.app.save(self.app.record("waiting"), notice=True)
        calls = []

        def send(*args):
            calls.append(args[1])
            return "offline" if len(calls) == 1 else "queued"

        runner.deliver(self.app, send)
        runner.deliver(self.app, send)
        self.assertEqual(len(calls), 1)
        with patch("runner.time.time", return_value=time.time() + 620):
            runner.deliver(self.app, send)
            runner.deliver(self.app, send)
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0], calls[1])


if __name__ == "__main__":
    unittest.main()
