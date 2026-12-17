import subprocess
import sys
import unittest

import tmux_janitor as tool


class Checks(unittest.TestCase):
    def test_help(self):
        out = subprocess.check_output([sys.executable, tool.__file__, "--help"])
        self.assertIn(b"--help", out)

    def test_isolated_server(self):
        import shutil
        import uuid

        if not shutil.which("tmux"):
            self.skipTest("需要 tmux")
        name = "check-" + uuid.uuid4().hex
        args = ["tmux", "-L", name]
        subprocess.run(
            [*args, "-f", "/dev/null", "new-session", "-d", "sleep 30"], check=True
        )
        try:
            rows = list(tool.report(0, name))
            self.assertEqual(len(rows), 1)
            self.assertFalse(rows[0]["review"])
            self.assertTrue(rows[0]["keep"])
            subprocess.run([*args, "has-session"], check=True)
        finally:
            subprocess.run([*args, "kill-server"], check=True)
