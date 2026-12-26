"""One coordinator record per project. Only the private command adapter grants work."""

import contextlib
import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import stat
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE / "private"
ROUTE = HERE / "route.json"
SLUG = r"[a-z][a-z0-9-]{0,39}"
STEPS = {
    "goal": "What outcome do you want? Include the facts you want used.",
    "files": 'Choose the scope. For a written result send "none". For code, choose files in ~/dev/{name}.\nEDIT | READ ONLY | TEST\nExample: calc.py | README.md | test_calc.py\nUse commas between files and - for an empty group. Only approved inputs are read.',
    "done": "How will you recognise success? Include a concrete example or a near miss.",
    "limits": 'What should stay unchanged? Use "none" for the standard limits.',
}
LEGACY_POLICY = {"milestones": 6, "hours": 24, "calls": 12, "attempts": 2}
GOAL_POLICY = {"duration": "until_done", "calls": 12, "attempts": 2}
GOAL_TERMS = (
    "Auto Mode · no project deadline or milestone cap. "
    f"Up to {GOAL_POLICY['calls']} local calls and one repair per milestone. "
    "I’ll continue after each verified step until the goal is verified, you stop me or I need your decision. "
    "Nothing will be applied, published or sent externally."
)
RULES = "Local model only · 30 min · 12 model calls · 1 repair. Private copies only. No repo writes, network from tests, publishing or paid fallback. Decision notices in the paired chat."
HELP = """/harper activity\n/harper automode
/harper draft NAME :: GOAL :: FILES :: DONE :: LIMITS
/harper projects
/harper new NAME
/harper use NAME
/harper brief
/harper show
/harper note TEXT
/harper next GOAL
/harper history · memory · version NUMBER
/harper pause · resume · cancel
/harper diff · evidence · result · path
/harper alerts on or off
/harper archive NAME
Project names are lowercase. Only a fresh go command starts work."""


PROFILES = Path.home() / ".hermes"


def team_names():
    """Resolve simple Hermes display names. Profile IDs and command names stay stable."""
    names = {}
    for key, folder in (
        ("Harper", "."),
        ("Remy", "profiles/remy"),
        ("Eden", "profiles/eden"),
    ):
        names[key] = key
        try:
            metadata = (PROFILES / folder / "profile.yaml").read_text()
        except (OSError, UnicodeError):
            continue
        # Read just the UI title. Ignore unrelated config, YAML tags and control text.
        section = re.search(r"(?m)^ui_meta:[ \t]*\n((?:[ \t]+[^\n]*\n?)+)", metadata)
        if section:
            title = re.search(r"(?m)^[ \t]+title:[ \t]*(.*)$", section[1])
            if title:
                first = title[1].strip().strip("\"'").split("·", 1)[0].strip()
                if re.fullmatch(r"[^\W\d_][\w'-]{0,31}", first):
                    names[key] = first
    return names


def team_text(template):
    names = team_names()
    return re.sub(r"\b(Harper|Remy|Eden)\b", lambda m: names[m[0]], template)


def automode():
    return team_text(
        "Auto Mode lets you give the team a goal in ordinary language. Harper coordinates, Remy drafts a report or patch, and Eden checks it against your definition of done.\n\n"
        "In your linked private chat, tell me what you want. I’ll suggest what success looks like and ask about any important gaps. Say yes to the goal once or tell me what to change. I’ll pick the next step after each review and bring you the finished work or a decision.\n\n"
        "Once approved, I keep working until the goal is verified, you stop me or I need your decision. Ask for progress, pause or resume whenever you like. Edits stay in a private copy. You decide what to apply."
    )


class Stop(ValueError):
    pass


def require(ok, msg):
    if not ok:
        raise Stop(msg)


def digest(v):
    return hashlib.sha256(
        json.dumps(v, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()


def route_id():
    return digest(json.loads(ROUTE.read_bytes()))


def secret(s):
    return re.search(
        r"(?im)-----BEGIN [^\n]*PRIVATE KEY|(?:sk-|ghp_|github_pat_|AKIA|xox[baprs]-)[\w-]{15,}|\b(?:access_token|password|secret|api[_-]?key)\s*[:=]\s*[\x22\x27]?[^\s]{6,}",
        s,
    )


def path_ok(s):
    return bool(
        re.fullmatch(
            r"[A-Za-z0-9_][a-zA-Z0-9._-]*(?:/[A-Za-z0-9_][a-zA-Z0-9._-]*){0,6}", s
        )
        and len(s) < 180
        and s.lower().endswith(
            (
                ".py",
                ".js",
                ".ts",
                ".jsx",
                ".tsx",
                ".css",
                ".html",
                ".md",
                ".txt",
                ".rs",
                ".swift",
                ".go",
                ".toml",
                ".json",
                ".yaml",
                ".yml",
                ".dart",
                ".kt",
                ".vue",
                ".sh",
                ".java",
                ".c",
                ".cpp",
                ".h",
            )
        )
        and not re.search(
            r"(?i)(credentials?|secret|password|private[_-]?key|token|auth\.json|id_rsa|\.env)",
            s,
        )
    )


def parse_files(arg):
    if arg.lower() == "none":
        return {"edit": [], "read": [], "test": []}
    parts = arg.split("|")
    require(len(parts) == 3, "Use EDIT | READ ONLY | TEST, or none.")
    scope = {
        k: [] if v.strip() == "-" else [x.strip() for x in v.split(",")]
        for k, v in zip(("edit", "read", "test"), parts)
    }
    flat = sum(scope.values(), [])
    require(
        0 < len(flat) <= 12
        and len(flat) == len(set(x.casefold() for x in flat))
        and all(map(path_ok, flat)),
        "Choose up to 12 distinct relative source files. No secret files, paths outside the repo, or hidden files.",
    )
    require(
        len(scope["edit"]) <= 4 and len(scope["test"]) <= 1,
        "Use up to four edit targets and one test module.",
    )
    require(
        not scope["edit"] or scope["test"],
        "For edits, choose a test_*.py file in the last field. For review only put source files in the middle field.",
    )
    for f in scope["edit"]:
        require(
            not re.search(r"(?i)(^|/)(tests?/|test_)|[_.](test|spec)[_.]", f),
            "Tests must stay independent. Put the test in the third field.",
        )
    for f in scope["test"]:
        require(
            re.fullmatch(r"(?:[\w-]+/)*test_[\w]+\.py", f),
            "Choose an existing Python unittest module named test_*.py.",
        )
    return scope


def inputs(dev, name, scope):
    result = {}
    paths = sum(scope.values(), [])
    if not paths:
        return result
    repo = dev / name
    require(
        re.fullmatch(SLUG, name)
        and repo.is_dir()
        and not repo.is_symlink()
        and repo.resolve().parent == dev.resolve(),
        "Use a folder directly inside ~/dev with the same name as the project.",
    )
    for rel in paths:
        require(path_ok(rel), "Invalid file.")
        f = repo / rel
        require(
            f.resolve() == repo.resolve() / rel and not f.is_symlink(),
            "Links are excluded.",
        )
        if not f.exists() and rel in scope["edit"]:
            result[rel] = None
            continue
        require(f.is_file(), f"Missing file: {rel}")
        with f.open("rb") as stream:
            st = os.fstat(stream.fileno())
            require(
                stat.S_ISREG(st.st_mode) and st.st_nlink == 1 and st.st_size <= 48000,
                "Choose smaller, independent source files.",
            )
            text = stream.read(48001).decode("utf-8")
        require(
            not secret(text) and "\0" not in text,
            "A file looks sensitive or binary. Remove it from scope.",
        )
        result[rel] = text
    require(
        sum(len(v.encode()) for v in result.values() if v) <= 80000,
        "Limit this task to 80 KB of source.",
    )
    return result


def scope_line(s):
    if not sum(s.values(), []):
        return "written result from your brief"
    return " | ".join(
        ", ".join(v) or "-" for v in (s[k] for k in ("edit", "read", "test"))
    )


def progress(r):
    if not r.get("auto"):
        return ""
    return f"Step {len(r['auto']['completed']) + 1} · "


def grant_open(r, now):
    deadline = r["until"]
    if deadline is None:
        return r.get("auto", {}).get("policy") == GOAL_POLICY
    return deadline > now


def calls_left(r):
    auto = r.get("auto")
    if not auto:
        return 12 - r["calls"]
    return auto["policy"]["calls"] - (
        r["calls"] - auto["start_calls"] - auto.get("refusals", 0)
    )


def budget_left(r):
    return r.get("attempts", 0) < GOAL_POLICY["attempts"] and calls_left(r) > 0


def action(r, actor, op):
    return digest([actor, r["name"], r["revision"], r["nonce"], r["state"], op])[:12]


def prompt(r):
    for k, v in STEPS.items():
        if k not in r["spec"]:
            return v.format(name=r["name"]) + "\n/harper " + k + " YOUR ANSWER"
    return "/harper show"


def render(r, actor, full=True):
    spec = r["spec"]
    state = r["state"]
    title = r["name"] + " · " + state + " · v" + str(r["revision"])
    lines = [title]
    if full:
        for m in r.get("memory", []):
            lines.append(m)
        for k, v in spec.items():
            lines.append(k.title() + " · " + (scope_line(v) if k == "files" else v))
        for note in r["notes"]:
            lines.append("Memory · " + note)
    if r.get("summary"):
        lines.append(r["summary"])
    if state == "draft":
        lines.append(prompt(r))
    elif state == "proposed":
        lines.extend(
            [
                RULES,
                "To change a field use /harper goal, files, done or limits with your new answer.",
                "Approve this version within 30 minutes",
                "/harper go " + action(r, actor, "go"),
            ]
        )
    elif state == "ready":
        lines += [
            "Review /harper result and /harper evidence before accepting. Acceptance keeps the local result only.",
            "/harper accept " + action(r, actor, "accept"),
        ]
    elif state in ("running", "queued"):
        lines += ["/harper pause · /harper cancel"]
    elif state == "paused":
        lines.append("/harper resume · /harper cancel")
    elif state in ("expired", "blocked"):
        lines += ["/harper evidence · /harper revise"]
    else:
        lines.append("/harper next GOAL")
    return "\n".join(lines)


class Projects:
    def __init__(self, root=ROOT, dev=Path.home() / "dev"):
        self.root = Path(root)
        self.dev = Path(dev)
        self.root.mkdir(mode=0o700, exist_ok=True)
        require(
            not self.root.is_symlink()
            and self.root.stat().st_uid == os.getuid()
            and not self.root.stat().st_mode & 0o077,
            "Private storage unavailable.",
        )
        self.db = sqlite3.connect(
            self.root / "work.db", isolation_level=None, timeout=5
        )
        self.db.executescript("""
        CREATE TABLE IF NOT EXISTS projects(name TEXT PRIMARY KEY, body TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS settings(k TEXT PRIMARY KEY,v TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS history(id INTEGER PRIMARY KEY,name TEXT,revision INTEGER,stamp REAL,kind TEXT,detail TEXT);
        CREATE TABLE IF NOT EXISTS runs(name TEXT, revision INTEGER, job TEXT, proof TEXT, PRIMARY KEY(name,revision));
        CREATE TABLE IF NOT EXISTS notices(id TEXT PRIMARY KEY,name TEXT,revision INTEGER,state TEXT,stamp REAL,sent TEXT);
        """)

    def close(self):
        self.db.close()

    @contextlib.contextmanager
    def tx(self):
        self.db.execute("BEGIN IMMEDIATE")
        try:
            yield
        except BaseException:
            self.db.rollback()
            raise
        else:
            self.db.commit()

    def record(self, name):
        row = self.db.execute(
            "select body from projects where name=?", (name,)
        ).fetchone()
        return json.loads(row[0]) if row else None

    def all(self):
        return [
            json.loads(v)
            for (v,) in self.db.execute("select body from projects order by name")
        ]

    def get(self, key, default=""):
        row = self.db.execute("select v from settings where k=?", (key,)).fetchone()
        return row[0] if row else default

    def put(self, k, v):
        self.db.execute("insert or replace into settings values(?,?)", (k, v))

    def log(self, r, kind, text):
        self.db.execute(
            "insert into history(name,revision,stamp,kind,detail) values(?,?,?,?,?)",
            (r["name"], r["revision"], time.time(), kind, text),
        )

    def save(self, r, kind="", notice=False):
        # Return to the back of the queue after each verified step.
        if r["state"] == "queued":
            r["queued_at"] = time.time()
        self.db.execute(
            "insert or replace into projects values(?,?)", (r["name"], json.dumps(r))
        )
        if kind:
            self.log(r, kind, r["summary"])
        if notice:
            self.db.execute(
                "insert into notices values(?,?,?,?,?,NULL)",
                (
                    secrets.token_hex(16),
                    r["name"],
                    r["revision"],
                    r["state"],
                    time.time(),
                ),
            )

    def activity(self, *, names, pairing_hint=""):
        """Active approvals from the queue. Never include briefs or approval codes."""
        now = time.time()
        groups = {"running": [], "queued": [], "paused": []}
        tracked = False
        for record in self.all():
            state = record["state"]
            if state == "archived":
                continue
            tracked = True
            if state in groups and grant_open(record, now):
                groups[state].append(record["name"])
        if not tracked:
            return "No projects are tracked. Auto Mode is idle."
        if not any(groups.values()):
            return "Auto Mode is idle. No projects are running, queued or paused."
        lines = []
        for state, items in groups.items():
            if items:
                line = f"{len(items)} {state}"
                if names:
                    line += " · " + ", ".join(items)
                lines.append(line)
        heading = (
            "Auto Mode"
            if groups["running"] or groups["queued"]
            else "Auto Mode is paused"
        )
        return heading + "\n" + "\n".join(lines) + pairing_hint

    def brief(self):
        waiting = []
        others = []
        for r in self.all():
            s = r["state"]
            if s == "archived":
                continue
            msg = (
                r["name"]
                + " · "
                + s
                + " · "
                + progress(r)
                + (r.get("summary") or prompt(r).splitlines()[0])[:155]
            )
            (
                waiting
                if s in ("ready", "blocked", "expired", "draft", "proposed", "paused")
                else others
            ).append(msg)
        if not waiting and not others:
            return "No projects tracked.\n/harper new NAME"
        return "\n".join(
            (["Waiting on you"] + waiting if waiting else [])
            + others
            + ["/harper use NAME"]
        )

    def command(self, actor, line):
        op, _, arg = line.strip().partition(" ")
        op = op.lower()
        arg = arg.strip()
        try:
            with self.tx():
                return self._command(actor, op, arg)
        except Stop as exc:
            return str(exc)
        except (OSError, UnicodeError, ValueError):
            return "Check the selected files and configuration. No new work authorised."

    def _command(
        self, actor, op, arg, *, continuous=False, milestones=(), reference=None
    ):
        require(
            len(arg.encode()) <= 5000
            and all(c.isprintable() or c in "\n\t" for c in arg),
            "Use a shorter plain-text answer.",
        )
        if op == "activity" or (op == "automode" and arg.lower() == "status"):
            return self.activity(names=True)
        if op in ("", "brief", "status", "inbox", "projects"):
            return self.brief()
        if op in ("automode", "auto-mode") or (op == "auto" and arg.lower() == "mode"):
            return automode()
        if op == "draft":
            fields = [v.strip() for v in arg.split("::")]
            require(
                len(fields) == 5 and all(fields),
                "Use /harper draft NAME :: GOAL :: FILES :: DONE :: LIMITS. Use none for a written result without files.",
            )
            # Reuse intake validation inside this transaction. The user must still approve.
            self._command(actor, "new", fields[0])
            for field, value in zip(STEPS, fields[1:]):
                result = self._command(actor, field, value)
            return result
        if op == "help":
            return HELP
        if op == "alerts":
            require(arg in ("on", "off"), "Use /harper alerts on or off.")
            self.put("alerts", arg)
            return "Project decision notices " + arg
        key = "focus:" + actor
        if op in ("new", "use", "archive"):
            name = arg.lower()
            require(
                re.fullmatch(SLUG, name),
                "Use a short lowercase name, e.g. /harper new sample",
            )
            r = self.record(name)
            if op == "archive":
                require(
                    r and r["state"] not in ("running", "queued", "paused"),
                    "Cancel active work first.",
                )
                r.update(state="archived", summary="Archived.")
                self.save(r, "archived")
                return self.brief()
            if op == "new":
                require(not r, "Already registered. Use /harper use " + name)
                r = dict(
                    name=name,
                    revision=1,
                    state="draft",
                    nonce=secrets.token_hex(16),
                    notes=[],
                    spec={},
                    summary="",
                )
                self.save(r, "created")
            require(r is not None, "Unknown project. Use /harper projects.")
            self.put(key, name)
            return render(r, actor)
        r = self.record(self.get(key))
        require(r, "Choose a project with /harper use NAME or /harper new NAME.")
        s = r["state"]
        spec = r["spec"]
        name = r["name"]
        if op == "show":
            return render(r, actor)
        if op in ("history", "evidence"):
            query = "select revision,kind,detail from history where name=?"
            args = [name]
            if op == "evidence":
                query += " and revision=?"
                args.append(r["revision"])
            logs = self.db.execute(
                query + " order by id desc limit 25", args
            ).fetchall()
            return (
                name
                + "\n"
                + "\n".join(
                    f"v{v} · {k} · {text[:400]}" for v, k, text in reversed(logs)
                )
            )
        if op == "memory":
            return (
                name
                + " · accepted outcomes and notes\n"
                + "\n".join(r.get("memory", []) + r["notes"])[:3200]
            )
        if op == "path":
            require(
                r.get("job") and (self.root / r["job"]).is_dir(),
                "No local artifacts yet.",
            )
            return str(self.root / r["job"])
        if op == "version":
            require(arg.isdigit() and len(arg) <= 7, "Use /harper version NUMBER")
            row = self.db.execute(
                "select job,proof from runs where name=? and revision=?",
                (name, int(arg)),
            ).fetchone()
            require(
                row and row[1] and self.proof({"job": row[0]}) == row[1],
                "No verified artifact for this revision.",
            )
            return (
                f"{name} · v{arg}\n"
                + (self.root / row[0] / "result.md").read_text()[:3500]
            )
        if op in ("diff", "result", "plan"):
            require(r.get("job"), "No run yet.")
            path = (
                self.root
                / r["job"]
                / (
                    {"diff": "changes.patch", "result": "result.md", "plan": "plan.md"}[
                        op
                    ]
                )
            )
            require(path.is_file(), "No such artifact yet.")
            text = path.read_text()
            require(not arg or (arg.isdigit() and len(arg) < 5), "Use a page number.")
            n = max(1, int(arg or 1))
            return (
                f"{name} · {op} · {n}/{max(1, (len(text) + 2799) // 2800)}\n"
                + text[2800 * (n - 1) : 2800 * n]
            )
        if op == "go":
            require(
                s == "proposed"
                and hmac.compare_digest(arg.encode(), action(r, actor, op).encode()),
                "Stale or wrong approval. Use /harper show.",
            )
            require(time.time() < r["until"], "Proposal expired. Use /harper revise.")
            require(
                digest(inputs(self.dev, name, spec["files"])) == r["snapshot"]
                and route_id() == r["placement"],
                "Source or route changed. Use /harper revise.",
            )
            r.update(
                job=secrets.token_hex(12),
                state="queued",
                until=time.time() + 1800,
                summary="Awaiting local worker",
                calls=0,
                attempts=0,
            )
            # Only a new chat agreement can opt into project-wide authority.
            # Legacy grants and manual one-off runs keep their original limits.
            if continuous:
                r["until"] = None
                r["auto"] = dict(
                    completed=[],
                    start_calls=0,
                    retries=0,
                    policy=GOAL_POLICY.copy(),
                    milestones=list(milestones),
                    reference=reference,
                )
            self.db.execute(
                "insert into runs values(?,?,?,NULL)", (name, r["revision"], r["job"])
            )
            self.save(r, "owner approved")
            return "Queued " + name + ". /harper brief"
        if op == "accept":
            require(
                s == "ready"
                and hmac.compare_digest(arg.encode(), action(r, actor, op).encode()),
                "Review the current version first. /harper show",
            )
            require(self.proof(r) == r["proof"], "Artifact changed. Hold for review.")
            require(
                digest(inputs(self.dev, name, spec["files"])) == r["snapshot"],
                "Source changed. Use /harper revise.",
            )
            r.update(
                state="accepted",
                summary="Owner accepted local result. Nothing was applied or sent.",
            )
            r["memory"] = (
                r.get("memory", [])
                + [f"v{r['revision']} accepted for review only · {spec['goal'][:260]}"]
            )[-10:]
            self.save(r, "accepted")
            return render(r, actor, False)
        if op in ("pause", "cancel", "resume"):
            if op == "resume":
                require(
                    s == "paused" and grant_open(r, time.time()),
                    "No valid pause. Use /harper revise.",
                )
                require(
                    budget_left(r),
                    "Budget spent. Cancel and revise for a new grant.",
                )
                r.pop("retry_at", None)
                r.update(state="queued", summary="Resuming under original limits")
                self.save(r, "resumed")
                return "Queued " + name
            if op == "pause":
                require(s in ("queued", "running"), "No active work.")
            else:
                require(
                    s not in ("archived", "cancelled", "accepted"), "Already closed."
                )
            r.update(
                state="paused" if op == "pause" else "cancelled",
                summary="New steps stopped. Late results will be ignored.",
                epoch=secrets.token_hex(10),
            )
            self.save(r, op)
            return render(r, actor, False)
        if op not in (*STEPS, "revise", "note", "next"):
            return HELP
        require(
            s not in ("queued", "running", "paused", "archived"),
            "Stop current work before changing its scope.",
        )
        require(not secret(arg), "Remove any credentials and retry.")
        if s in ("cancelled", "accepted"):
            require(
                op in ("next", "revise"),
                "Use /harper next GOAL for a fresh assignment.",
            )
        if op in (*STEPS, "note", "next"):
            require(arg, "Include an answer.")
        if op == "next":
            spec = {"goal": arg}
        elif op == "note":
            require(
                len(r["notes"]) < 20 and len(arg) <= 500,
                "Use up to 20 short decisions per project.",
            )
            r["notes"].append(arg)
        elif op == "files":
            scope = parse_files(arg)
            inputs(self.dev, name, scope)
            spec["files"] = scope
        elif op in STEPS:
            spec[op] = arg
        if s != "draft" or op == "next":
            r["revision"] += 1
        for k in ("job", "proof", "epoch", "auto", "retry_at"):
            r.pop(k, None)
        r.update(state="draft", spec=spec, summary="", nonce=secrets.token_hex(16))
        if all(k in spec for k in STEPS):
            r.update(
                state="proposed",
                snapshot=digest(inputs(self.dev, name, spec["files"])),
                placement=route_id(),
                until=time.time() + 1800,
                summary="Review goal, scope and checks.",
            )
            self.log(r, "agreement", json.dumps(spec, ensure_ascii=False))
        self.save(r, "updated " + op)
        return render(r, actor)

    def proof(self, r):
        folder = self.root / r["job"]
        return digest(
            {
                str(f.relative_to(folder)): hashlib.sha256(f.read_bytes()).hexdigest()
                for f in sorted(folder.rglob("*"))
                if f.is_file()
            }
        )

    def checkpoint(self, job):
        """Read only the last reviewed candidate. Never trust a partial attempt."""
        history = job["auto"]["completed"]
        if not history:
            return None
        last = history[-1]
        path = self.root / job["job"] / ("checkpoint-" + last["epoch"] + ".json")
        require(
            not path.is_symlink() and path.is_file(),
            "Missing reviewed work. Please review.",
        )
        payload = json.loads(path.read_bytes())
        require(
            digest(payload) == last["proof"], "Reviewed work changed. Please review."
        )
        return payload

    def advance(self, job, candidate, edits, review):
        """Commit one verified increment and queue its successor in one transaction."""
        with self.tx():
            require(self.live(job), "Grant stopped.")
            r = self.record(job["name"])
            auto = r["auto"]
            history = auto["completed"]
            if auto["policy"] == LEGACY_POLICY:
                require(
                    len(history) + 1 < LEGACY_POLICY["milestones"],
                    "Milestone limit reached. Review the progress before continuing.",
                )
            fingerprint = digest(candidate.strip())
            require(
                all(item["result"] != fingerprint for item in history),
                "No new progress. The team repeated a previous result.",
            )
            payload = dict(candidate=candidate, edits=edits, review=review)
            path = self.root / r["job"] / ("checkpoint-" + job["epoch"] + ".json")
            with path.open("x") as file:
                json.dump(payload, file)
            history.append(
                dict(epoch=job["epoch"], result=fingerprint, proof=digest(payload))
            )
            auto.update(start_calls=r["calls"], retries=0, refusals=0)
            r.update(
                state="queued",
                attempts=0,
                summary="Previous step verified. Planning the next step.",
            )
            self.log(r, "Milestone verified", review[:900])
            self.save(r, "continuing")

    def _retry(self, r, reason, *, capacity=False):
        if not r.get("auto") or not budget_left(r):
            return False
        auto = r["auto"]
        delays = (60, 300, 900)
        # Capacity waits do not consume recovery attempts after a restart.
        index = auto["refusals"] - 1 if capacity else auto["retries"]
        if index >= len(delays) and not capacity:
            return False
        when = time.time() + delays[min(index, len(delays) - 1)]
        if r["until"] is not None and when >= r["until"]:
            return False
        if not capacity:
            auto["retries"] += 1
        r.update(
            state="queued", retry_at=when, summary=reason + " I’ll retry automatically."
        )
        self.save(r, "retry scheduled")
        return True

    def busy(self, job, drafting):
        with self.tx():
            if not self.live(job):
                return
            r = self.record(job["name"])
            # Keep the request count for audit. A refused request ran no inference.
            capacity = r["until"] is None
            if capacity:
                auto = r["auto"]
                auto["refusals"] = auto.get("refusals", 0) + 1
            if drafting and r.get("auto"):
                r["attempts"] -= 1
            if not self._retry(r, "Waiting for local capacity.", capacity=capacity):
                r.update(
                    state="blocked",
                    summary="Local capacity still unavailable. Please review.",
                )
                self.save(r, "blocked", True)

    def recover(self):
        with self.tx():
            for r in self.all():
                if r["state"] == "running":
                    if self._retry(r, "Worker restarted."):
                        continue
                    r.update(
                        state="blocked",
                        summary="Interrupted worker. Review evidence before starting a fresh attempt.",
                    )
                    self.save(r, "held on restart", True)

    def claim(self, exclude=()):
        with self.tx():
            now = time.time()
            for r in self.all():
                if r["state"] in (
                    "queued",
                    "running",
                    "paused",
                    "proposed",
                ) and not grant_open(r, now):
                    r.update(
                        state="expired",
                        summary="Approval expired. Review again before continuing.",
                    )
                    self.save(r, "expired", True)
            for r in sorted(self.all(), key=lambda v: v.get("queued_at", 0)):
                if (
                    r["state"] != "queued"
                    or r["name"] in exclude
                    or r.get("retry_at", 0) > now
                ):
                    continue
                r.pop("retry_at", None)
                expected = GOAL_POLICY if r["until"] is None else LEGACY_POLICY
                if r.get("auto") and r["auto"]["policy"] != expected:
                    r.update(
                        state="blocked",
                        summary="Auto Mode limits changed. Please review.",
                    )
                    self.save(r, "blocked", True)
                    continue
                r.update(
                    state="running",
                    epoch=secrets.token_hex(10),
                    summary="Coordinator starting",
                )
                self.save(r, "started")
                return r

    def live(self, j):
        r = self.record(j["name"])
        return bool(
            r
            and r["state"] == "running"
            and r.get("epoch") == j["epoch"]
            and grant_open(r, time.time())
        )

    def attempt(self, j):
        with self.tx():
            require(self.live(j), "Grant stopped.")
            r = self.record(j["name"])
            require(r["attempts"] < 2, "Repair allowance already spent.")
            r["attempts"] += 1
            self.save(r, "candidate " + str(r["attempts"]))
            return r["attempts"]

    def step(self, j, kind, detail="", *, call=False):
        with self.tx():
            require(self.live(j), "Work stopped.")
            r = self.record(j["name"])
            if call:
                require(calls_left(r) > 0, "Call limit reached.")
                r["calls"] += 1
            r["summary"] = kind
            self.save(r)
            self.log(r, kind, detail)

    def finish(self, j, state, msg):
        with self.tx():
            if not self.live(j):
                return False
            r = self.record(j["name"])
            r.update(state=state, summary=msg)
            if state == "ready":
                r["proof"] = self.proof(r)
                self.log(r, "result digest", r["proof"])
                self.db.execute(
                    "update runs set proof=? where name=? and revision=?",
                    (r["proof"], r["name"], r["revision"]),
                )
            self.save(r, state, True)
            return True
