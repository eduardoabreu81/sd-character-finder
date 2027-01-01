"""The WebUI imports every file in scripts/ at startup: none may touch the server's streams or logging."""
from __future__ import annotations

import subprocess
import sys
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"

# A fresh interpreter per script: a module already imported, or the stream capture of
# pytest, would hide the change.
PROBE = """
import importlib.util, logging, os, sys
root = logging.getLogger()
def state():
    return {
        "stdout": id(sys.stdout), "stderr": id(sys.stderr), "stdin": id(sys.stdin),
        "log level": root.level, "log handlers": list(map(id, root.handlers)), "cwd": os.getcwd(),
    }
kept = (sys.stdout, sys.stderr, sys.stdin)
before = state()
# As the WebUI does: the module is named after the file, ".py" included
spec = importlib.util.spec_from_file_location(os.path.basename(sys.argv[1]), sys.argv[1])
spec.loader.exec_module(importlib.util.module_from_spec(spec))
after = state()
changed = [name for name in before if before[name] != after[name]]
if changed:
    sys.__stderr__.write("changed on import: " + ", ".join(changed))
    sys.exit(3)
"""


class ScriptsImportTests(unittest.TestCase):
    def test_importing_a_script_leaves_the_server_process_alone(self) -> None:
        # wildcard_creator.py is the extension itself and needs the WebUI to be imported.
        scripts = [path for path in sorted(SCRIPTS.glob("*.py")) if path.name != "wildcard_creator.py"]
        self.assertTrue(scripts)
        for path in scripts:
            with self.subTest(script=path.name):
                result = subprocess.run(
                    [sys.executable, "-c", PROBE, str(path)],
                    cwd=SCRIPTS.parent, capture_output=True, text=True, encoding="utf-8", errors="replace",
                )
                self.assertEqual(result.returncode, 0, result.stderr[-2000:])


if __name__ == "__main__":
    unittest.main()
