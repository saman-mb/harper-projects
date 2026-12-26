"""Only a fixed decision notice to the paired owner's existing Bot Chat."""

import hashlib
import json
import os
import sys
from pathlib import Path

home = Path.home() / ".hermes"
os.environ["HERMES_HOME"] = str(home)
sys.path.insert(0, str(home / "hermes-agent"))
import hermes_bootstrap  # noqa: E402,F401 - sets up Hermes runtime paths
from tools.bot_live_delivery import deliver_to_live_owner, find_canonical_live_owner  # noqa: E402


def send():
    actor, ident, name, state = json.load(sys.stdin)
    owner = find_canonical_live_owner(home)
    if not owner or not owner.get("session_id"):
        return "offline"
    expected = hashlib.sha256(("local\0" + owner["session_id"]).encode()).hexdigest()
    if actor != expected:
        return "unlinked"
    message = (
        f"Local project update. Tell the owner in one sentence that {name} is {state}. "
        f"Invite them to say ‘show me the result for {name}’ if ready, or ‘show me the evidence for {name}’ otherwise. No commands, tools or follow-up actions."
    )
    receipt = deliver_to_live_owner(home, owner, message, delivery_id=ident)
    return receipt.get("status", "unknown")


if __name__ == "__main__":
    try:
        print("delivery=" + send())
    except Exception:
        print("delivery=unknown")
