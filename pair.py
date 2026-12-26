"""Mint an invitation only in the owner's interactive terminal."""

import os
import sys
from contextlib import closing
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from channel import dispatch
from projects import Projects, digest

if __name__ == "__main__":
    if not (sys.stdin.isatty() and sys.stdout.isatty()) or sys.argv[1:] not in (
        [],
        ["revoke"],
    ):
        sys.exit("Run harper-pair or harper-pair revoke in a private terminal.")
    os.umask(0o077)
    with closing(Projects()) as app:
        print(
            dispatch(
                app,
                {
                    "actor": digest(["terminal", os.getuid()]),
                    "mobile": False,
                    "command": "revoke" if sys.argv[1:] else "pair",
                },
            )
        )
