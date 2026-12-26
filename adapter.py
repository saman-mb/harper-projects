"""Harper's direct project commands. The model has no command or approval tool."""

import hashlib
import json
import os
import re
import sqlite3
import subprocess
from contextlib import closing
from pathlib import Path

# Only a single-user interactive Hermes session, never a messaging event,
# job, subagent, HTTP model request or shared room.
LOCAL = {"desktop", "tui", "cli", "webapp"}
SUMMARY = {
    "brief",
    "brief me",
    "what needs me",
    "what needs my decision",
    "what needs my input",
    "what's blocking this",
    "what's blocking this project",
    "project status",
}
DENIED = "Open the private default Bot Chat or a local session on your Mac."
UNAVAILABLE = (
    "Project view unavailable. Check the local installation. No automatic retry."
)


def _chief():
    from hermes_constants import get_hermes_home

    home = Path.home() / ".hermes"
    return not home.is_symlink() and get_hermes_home().resolve() == home


def _state_db():
    return Path.home() / ".hermes/state.db"


def _value(key):
    return str(getattr(key, "value", key) or "").lower()


def _gateway(session_id, source=None, sender=None, *, read_hook=False):
    """Only Hermes' registered, one-user interactive local sessions."""
    if source is not None:
        if (
            _value(getattr(source, "platform", "")) != "local"
            or getattr(source, "chat_type", None) != "dm"
            or getattr(source, "chat_id", None) != session_id
            or getattr(source, "profile", None) not in (None, "", "default")
            or getattr(source, "is_bot", True)
            or any(
                getattr(source, key, False)
                for key in (
                    "shared_session",
                    "delivered_via_upstream_relay",
                    "role_authorized",
                    "profile_route_rejected",
                    "guild_id",
                )
            )
        ):
            return False
        sender = getattr(source, "user_id", None)
    if sender != f"uid:{os.getuid()}":
        return False
    try:
        db = _state_db()
        if db.is_symlink() or not db.is_file():
            return False
        with closing(
            sqlite3.connect(db.as_uri() + "?mode=ro", uri=True, timeout=0.5)
        ) as con:
            row = con.execute(
                "SELECT source FROM sessions WHERE id=?", (session_id,)
            ).fetchone()
            if row in (("gui",), ("cli",), ("tui",)):
                return "interactive"
            # The gateway also labels the persistent bot chat local. Require
            # the canonical private owner row AND a separate mobile invitation.
            if row != ("local",) or (source is None and not read_hook):
                return False
            # Closing an idle viewer stamps ws_orphan_reap on the pinned
            # conversation. Slash commands do not reopen it like a model turn.
            record = con.execute(
                """SELECT origin_json FROM sessions WHERE id=? AND source='local'
                AND created_source='desktop' AND user_id=? AND profile_name='default'
                AND session_key=? AND hidden=1 AND archived=0
                AND (ended_at IS NULL OR end_reason='ws_orphan_reap')""",
                (session_id, sender, "agent:main:local:dm:" + session_id),
            ).fetchone()
            origin = json.loads(record[0]) if record else {}
            if (
                isinstance(origin, dict)
                and origin.get("platform") == "local"
                and origin.get("chat_type") == "dm"
                and origin.get("user_id") == sender
                and origin.get("chat_id") == session_id
                and not origin.get("thread_id")
            ):
                return "paired_chat"
            return False
    except (sqlite3.Error, OSError, TypeError, ValueError):
        return False


def _actor(platform, session_id, source, sender=None, *, read_hook=False):
    platform = _value(platform)
    if (
        not _chief()
        or not isinstance(session_id, str)
        or not session_id.strip()
        or len(session_id) > 512
    ):
        return None
    mobile = platform == "ios"
    if platform == "local":
        mode = _gateway(session_id, source, sender, read_hook=read_hook)
        if not mode:
            return None
        mobile = mode == "paired_chat"
    elif source is not None or platform not in LOCAL | {"ios"}:
        return None
    return {
        "mobile": mobile,
        "owner_chat": mobile and platform == "local",
        "actor": hashlib.sha256((platform + "\0" + session_id).encode()).hexdigest(),
    }


def _run(req):
    home = Path.home()
    live = home / ".local/share/harper-projects"
    env = {
        "HOME": str(home),
        "LANG": "en_US.UTF-8",
        "LC_ALL": "en_US.UTF-8",
        "PATH": f"{home}/.local/bin:/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin",
    }
    for k in ("TMPDIR", "USER", "LOGNAME"):
        if os.environ.get(k):
            env[k] = os.environ[k]
    try:
        p = subprocess.run(
            [str(live / "python"), "-IB", str(live / "channel.py")],
            check=False,
            input=json.dumps(req),
            text=True,
            capture_output=True,
            timeout=24,
            env=env,
            cwd=live,
        )
        return (
            p.stdout.strip() if p.returncode == 0 and p.stdout.strip() else UNAVAILABLE
        )
    except (OSError, subprocess.SubprocessError, ValueError):
        return UNAVAILABLE


def command(raw_args, *, platform="", source=None, session_id="", **_):
    who = _actor(platform, session_id, source)
    if not who or not isinstance(raw_args, str) or len(raw_args.encode()) > 14000:
        return DENIED
    if _.get("parent_session_id"):
        return DENIED
    return _run(dict(who, command=raw_args.strip()))


def activity_question(text):
    """Route questions about current workload separately from how-to or control requests."""
    text = re.sub(r"^(?:(?:ok(?:ay)?|hey|so|please|thanks)[, ]+)+", "", text)
    if text in {
        "automode status",
        "active projects",
        "automode activity",
        "automode projects",
        "automode enabled",
        "running projects",
        "projects in automode",
    }:
        return True
    if not re.search(r"\b(?:automode|projects?)\b", text):
        return False
    if not re.match(
        r"^(?:which|what(?:'s)?|how many|are|is|do|does|have|has|any|show|list|tell me|can (?:u|you) (?:show|list|tell|check))\b",
        text,
    ):
        return False
    if re.search(
        r"\b(?:enable|disable|start|stop|pause|resume|approve|cancel|draft|create|activate|how (?:do|can|to)|mean|definition)\b",
        text,
    ):
        return False
    if re.search(
        r"\b(?:active|currently running|running|enabled|queued|paused|in progress|working on|status|switched on|turned on)\b",
        text,
    ):
        return True
    return "automode" in text and bool(
        re.search(
            r"\bon(?:\s+(?:any|anything|right now|today))?$|\b(?:in|using) automode(?: right now)?$|\bprojects? (?:in|using|with|on) automode\b|\bautomode (?:on|for) (?:any|my|our|the) projects?\b",
            text,
        )
    )


def before(
    user_message="",
    session_id="",
    platform="",
    source=None,
    parent_session_id="",
    sender_id="",
    **_,
):
    if parent_session_id or not isinstance(user_message, str):
        return None
    text = " ".join(user_message.lower().replace("’", "'").split()).rstrip(" ?.!")
    text = re.sub(r"\bauto[ -]?mode\b", "automode", text)
    activity = activity_question(text)
    status = text in SUMMARY | {
        "projects",
        "my projects",
        "what projects do we have",
        "what's waiting on me",
    }
    if not (status or activity) and not re.search(
        r"\b(automode|projects?|/harper)\b", text
    ):
        return None
    # The Hermes pre-LLM hook supplies a sender ID without a source object.
    # Only constant read requests are allowed. A full mobile brief still needs pairing.
    who = _actor(platform, session_id, source, sender_id, read_hook=True)
    if not who:
        return None
    if activity:
        return {"action": "block", "message": _run(dict(who, command="activity"))}
    if status:
        return {"action": "block", "message": _run(dict(who, command="brief"))}
    about = _run(dict(who, command="automode"))
    if about == UNAVAILABLE:
        return None
    if (
        re.fullmatch(
            r"(?:what (?:is|are)|what's|explain|tell me about|do (?:you|u) (?:understand|know(?: about| what)?)|how (?:does|do)) "
            r"(?:(?:our|your|the) )?(?:projects? (?:and|or) )?automode(?: (?:and|or) projects?)?"
            r"(?: work| works| is| are)?(?: (?:here|in our setup))?",
            text,
        )
        or text == "automode"
    ):
        return {"action": "block", "message": about}
    return {"context": about + "\n" + COACH}


COACH = """This is the custom workflow on this installation. Distinguish it from native Hermes workspaces, scheduled jobs and tool permissions. Use these local facts for questions about our setup. Answer workload questions only from live activity. If live activity is unavailable suggest /harper activity. Do not guess status from history or use tools for project control.
For onboarding, take the user's brief in ordinary language. Reuse the conversation, propose a concrete definition of done and ask only for missing material decisions. When ready give ONE line the owner can send:
 /harper draft NAME :: GOAL :: FILES :: DONE :: LIMITS
Use a short lowercase name. FILES is none for a written answer with no sources, or EDIT | READ | TEST relative to ~/dev/NAME. Use - for empty groups. Edits require an existing test_*.py unittest. Do not invent files. The owner submits the proposal and approves it separately. Never generate a go code or claim a task was started."""


def register(ctx):
    ctx.register_command(
        "harper",
        command,
        description="Projects, Auto Mode and decisions",
        args_hint="activity | automode | draft | new NAME | use NAME | brief | help",
        argument_mode="text",
    )
    ctx.register_hook("pre_llm_call", before)
