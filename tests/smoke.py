import contextlib
import pathlib
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import argparse

import projects
import worker
from projects import Projects
from worker import run

parser = argparse.ArgumentParser(
    description="Run a real local example with one isolated temporary project"
)
parser.add_argument(
    "--route",
    type=pathlib.Path,
    default=pathlib.Path.home() / ".local/share/harper-projects/route.json",
)
route = parser.parse_args().route
if not route.is_file():
    parser.error("Install Harper first or specify a local --route file.")
projects.ROUTE = worker.ROUTE = route

with tempfile.TemporaryDirectory() as td:
    root = pathlib.Path(td).resolve()
    src = root / "dev" / "demo"
    src.mkdir(parents=True)
    (src / "demo.py").write_text("def total(left, right):\n    return left - right\n")
    (src / "test_demo.py").write_text("""from unittest import TestCase
from demo import total
class Totals(TestCase):
    def test_cases(self):
        for a,b in [(4,3),(1,-2),(0,5)]:
            self.assertEqual(total(a,b),a+b)
""")
    with contextlib.closing(Projects(root / "private", root / "dev")) as app:

        def send(msg):
            return app.command("8" * 64, msg)

        for line in (
            "new demo",
            "goal Repair total to return the sum of two integers.",
            "files demo.py | - | test_demo.py",
            "done All 3 examples pass. Keep the function name and parameters.",
            "limits Change only the arithmetic operator.",
        ):
            result = send(line)
        assert "Queued" in send("go " + result.split("/harper go ")[1])
        run(app, app.claim())
        print(send("evidence")[-950:])
        print(send("brief"))
        assert app.record("demo")["state"] == "ready"
        assert "left + right" in send("diff")
        assert "left - right" in (src / "demo.py").read_text()
        assert "accepted" in send("accept " + send("show").split("/harper accept ")[1])
