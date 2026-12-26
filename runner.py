"""A local background runner with an exclusive queue lease."""

import fcntl
import json
import os
import re
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import worker
from projects import HERE, ROOT, Projects


def notify(*args):
    try:
        proc = subprocess.run(
            [str(HERE / "hermes-python"), "-BI", str(HERE / "notify.py")],
            check=False,
            input=json.dumps(args),
            capture_output=True,
            text=True,
            timeout=40,
            cwd=HERE,
        )
        status = re.search("^delivery=([a-z_]+)$", proc.stdout, re.M)
        return status[1] if status else "unknown"
    except (OSError, subprocess.SubprocessError):
        return "unknown"


def deliver(app, send=notify):
    with app.tx():
        item = app.db.execute(
            """select id,name,revision,state,stamp,sent from notices
          where sent is null or (sent like 'retry:%' and cast(substr(sent,7) as real) <= ?)
          order by stamp limit 1""",
            (time.time(),),
        ).fetchone()
        if not item:
            return
        ident, name, revision, state, stamp, previous = item
        r = app.record(name)
        actor = app.get("paired")
        eligible = (
            actor
            and app.get("alerts", "on") == "on"
            and r
            and r["state"] == state
            and r["revision"] == revision
            and time.time() - stamp < 86400
        )
        app.db.execute(
            "update notices set sent=? where id=?",
            ("sending" if eligible else "inbox", ident),
        )
    if eligible:
        result = send(actor, ident, name, state)
        with app.tx():
            # Retry once only when there was no recipient and no handoff.
            status = (
                "retry:" + str(time.time() + 300)
                if result == "offline" and previous is None
                else result
            )
            app.db.execute("update notices set sent=? where id=?", (status, ident))
            app.log(r, "Project notification", result)


def run_job(job, root, dev):
    app = Projects(root, dev)
    try:
        worker.run(app, job)
    finally:
        app.close()


def dispatch(app, pool, running):
    for name, task in list(running.items()):
        if task.done():
            task.result()
            del running[name]
    while len(running) < 2:
        job = app.claim(exclude=running)
        if not job:
            break
        running[job["name"]] = pool.submit(run_job, job, app.root, app.dev)


def main():
    os.umask(0o077)
    ROOT.mkdir(mode=0o700, exist_ok=True)
    with (ROOT / "runner.lock").open("a+") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        app = Projects()
        app.recover()
        running = {}
        with ThreadPoolExecutor(max_workers=2) as pool:
            while True:
                dispatch(app, pool, running)
                deliver(app)
                time.sleep(3 if running else 8)


if __name__ == "__main__":
    main()
