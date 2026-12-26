"""Bind project decisions to one local owner and one paired phone chat."""

import contextlib
import hmac
import json
import os
import re
import secrets
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from projects import Projects, automode, digest

PAIR = "Run ~/.local/bin/harper-pair in a private terminal on your Mac. Paste its command here within five minutes."


def dispatch(app, req):
    actor = req["actor"]
    if not re.fullmatch("[0-9a-f]{64}", actor) or not isinstance(
        req.get("mobile"), bool
    ):
        return "Private chat required."
    text = req["command"].strip()
    op, _, arg = text.partition(" ")
    op = op.lower()
    # A general explanation contains no project or pairing state.
    if op in ("automode", "auto-mode") or (op == "auto" and arg.lower() == "mode"):
        return automode()
    chat = op == "conversation"
    if chat and not (
        req.get("owner_chat") is True
        and req.get("mobile") is True
        and req.get("submission")
    ):
        return "[pass]"
    with app.tx():
        if req["mobile"]:
            # Only the verified local owner conversation can see aggregate
            # activity before linking. A raw "ios" platform is insufficient.
            if (
                req.get("owner_chat") is True
                and app.get("paired") != actor
                and (
                    (op == "activity" and not arg)
                    or (op == "automode" and arg.lower() == "status")
                )
            ):
                return app.activity(
                    names=False,
                    pairing_hint="\nFor project names, link this chat. " + PAIR,
                )
            if op == "link":
                if time.time() >= float(
                    app.get("expires") or 0
                ) or not hmac.compare_digest(app.get("invite"), digest(arg.strip())):
                    return "Invalid or expired invitation. " + PAIR
                app.put("invite", "")
                app.put("expires", "0")
                app.put("paired", actor)
                app.put("generation", secrets.token_hex(20))
                return "Private chat linked. /harper projects"
            if app.get("paired") != actor or op in ("pair", "revoke"):
                return "[pass]" if chat else PAIR
            actor = digest([actor, app.get("generation")])
        elif op == "pair" and not arg:
            code = secrets.token_hex(10)
            app.put("invite", digest(code))
            app.put("expires", str(time.time() + 300))
            return (
                "Paste this in the pinned private coordinator conversation within five minutes.\n/harper link "
                + code
            )
        elif op == "revoke" and not arg:
            for key in ("paired", "generation", "invite", "expires"):
                app.put(key, "")
            return "Phone access revoked. Active work is unchanged."
    if chat:
        from dialogue import respond

        return respond(app, actor, req) or "[pass]"
    return app.command(actor, text)


if __name__ == "__main__":
    os.umask(0o077)
    with contextlib.closing(Projects()) as app:
        print(dispatch(app, json.load(sys.stdin)))
