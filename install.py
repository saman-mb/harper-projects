"""Install a fresh Harper runtime, without mutating existing projects or profiles."""

import argparse
import json
import os
import plistlib
import shutil
import subprocess
import sys
from contextlib import ExitStack
from dataclasses import asdict
from pathlib import Path

SOURCE = Path(__file__).resolve().parent
sys.path.insert(0, str(SOURCE))
import transport  # noqa: E402


def choices(snapshot):
    for alias, model in snapshot["controller"]["models"].items():
        if alias == "auto":
            continue
        for placement in model.get("placements", []):
            yield alias, placement


def choose(snapshot, alias, host):
    matches = [
        p for name, p in choices(snapshot) if name == alias and p["host"] == host
    ]
    if len(matches) != 1:
        raise ValueError("Select exactly one local placement with --alias and --host.")
    placement = matches[0]
    return transport.Route(
        snapshot["children"]["cuttle-router"]["port"],
        host,
        placement["backend"],
        alias,
        placement["model_id"],
    )


def publish(home, route, hermes_python):
    target = home / ".local/share/harper-projects"
    plugin = home / ".hermes/plugins/harper-projects"
    agent = home / "Library/LaunchAgents/local.harper.projects.plist"
    pair = home / ".local/bin/harper-pair"
    cuttle = shutil.which("cuttle")
    path = [str(Path(cuttle).parent)] if cuttle else []
    path += [
        str(home / ".local/bin"),
        "/opt/homebrew/bin",
        "/usr/local/bin",
        "/usr/bin",
        "/bin",
        "/usr/sbin",
        "/sbin",
    ]
    launch = {
        "Label": "local.harper.projects",
        "ProgramArguments": [str(target / "python"), "-IB", str(target / "runner.py")],
        "WorkingDirectory": str(target),
        "RunAtLoad": True,
        "KeepAlive": True,
        "ThrottleInterval": 15,
        "Umask": 0o077,
        "StandardErrorPath": str(target / "runner.log"),
        "EnvironmentVariables": {
            "HOME": str(home),
            "PATH": os.pathsep.join(path),
            "LANG": "en_US.UTF-8",
            "LC_ALL": "en_US.UTF-8",
            "USER": home.name,
            "LOGNAME": home.name,
        },
    }
    for item in (target, plugin, agent, pair):
        if os.path.lexists(item):
            raise FileExistsError(f"Already exists. Nothing installed. Check {item}")
    with ExitStack() as rollback:
        for directory in (target, plugin):
            directory.mkdir(mode=0o700, parents=True)
            rollback.callback(shutil.rmtree, directory)
        for name in (
            "projects.py",
            "worker.py",
            "channel.py",
            "dialogue.py",
            "intake.py",
            "notify.py",
            "runner.py",
            "transport.py",
            "pair.py",
        ):
            shutil.copyfile(SOURCE / name, target / name)
        (target / "roles").mkdir()
        for name in ("harper.md", "remy.md", "eden.md"):
            shutil.copyfile(SOURCE / "roles" / name, target / "roles" / name)
        (target / "route.json").write_text(json.dumps(asdict(route), indent=2) + "\n")
        (target / "python").symlink_to(sys.executable)
        (target / "hermes-python").symlink_to(hermes_python)
        shutil.copyfile(SOURCE / "plugin.yaml", plugin / "plugin.yaml")
        shutil.copyfile(SOURCE / "adapter.py", plugin / "__init__.py")
        for item, content in [
            (pair, (SOURCE / "harper-pair").read_bytes()),
            (agent, plistlib.dumps(launch)),
        ]:
            item.parent.mkdir(parents=True, exist_ok=True)
            with item.open("xb") as stream:
                rollback.callback(item.unlink, missing_ok=True)
                stream.write(content)
        pair.chmod(0o700)
        rollback.pop_all()


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--list", action="store_true", help="Show local Cuttle placements"
    )
    parser.add_argument("--alias")
    parser.add_argument("--host")
    parser.add_argument(
        "--hermes-python", type=Path, help="Python interpreter used by Hermes Agent"
    )
    parser.add_argument(
        "--check", action="store_true", help="Preflight without installing"
    )
    args = parser.parse_args()
    home = Path.home()
    snapshot = transport.status()
    if args.list:
        for alias, p in choices(snapshot):
            print(f"{alias}  {p['host']}  {p['backend']}  {p['model_id']}")
        return
    if sys.platform != "darwin" or not Path("/usr/bin/sandbox-exec").is_file():
        sys.exit("The worker requires macOS with sandbox-exec.")
    if sys.version_info[:2] != (3, 14):
        sys.exit(
            "Use uv run --no-project --managed-python --python 3.14 as described in SETUP.md."
        )
    if not (home / ".cuttle/master.key").is_file():
        sys.exit("Configure the local Cuttle router first.")
    route = choose(snapshot, args.alias, args.host)
    route.check(snapshot)
    source = home / ".hermes/hermes-agent"
    if not (source / "hermes_bootstrap.py").is_file():
        sys.exit("Install Hermes Agent under ~/.hermes/hermes-agent first.")
    candidates = (
        [args.hermes_python.expanduser()]
        if args.hermes_python
        else [
            source / "venv/bin/python",
            source / ".venv/bin/python",
            *sorted(
                (home / ".hermes/tools").glob("python-*/bin/python3"), reverse=True
            ),
        ]
    )
    check = "import sys; sys.path.insert(0,sys.argv[1]); import hermes_bootstrap; from tools.bot_live_delivery import find_canonical_live_owner, deliver_to_live_owner"
    for python in candidates:
        if (
            python.is_file()
            and subprocess.run(
                [str(python.absolute()), "-IB", "-c", check, str(source)],
                capture_output=True,
                timeout=25,
                check=False,
            ).returncode
            == 0
        ):
            break
    else:
        sys.exit(
            "Choose a compatible Hermes interpreter with --hermes-python. See SETUP.md."
        )
    import tempfile

    from worker import sandbox

    with tempfile.TemporaryDirectory() as td:
        test = Path(td).resolve() / "test_runtime.py"
        test.write_text(
            "import unittest\nclass Runtime(unittest.TestCase):\n def test_launch(self): self.assertTrue(True)\n"
        )
        if not sandbox(test.parent, test.name)[0]:
            sys.exit("The test sandbox could not run. Check the Python installation.")
    if args.check:
        print("Route, Hermes imports and test sandbox passed. No files installed.")
        return
    publish(home, route, python.absolute())
    print(
        "Installed. Enable the Hermes plugin and start the LaunchAgent as described in SETUP.md."
    )


if __name__ == "__main__":
    try:
        main()
    except (
        OSError,
        transport.Blocked,
        ValueError,
        KeyError,
        subprocess.SubprocessError,
    ) as exc:
        sys.exit(str(exc))
