import os
from pathlib import Path
import pty
import re
import select
import shlex
import shutil
import subprocess
import sys
import termios
import time
import unittest


class TokenPromptTests(unittest.TestCase):
    def check_prompt(self, shell):
        readme = Path(__file__).resolve().parents[1].joinpath("README.md").read_text()
        snippet = next(block for block in re.findall(r"```bash\n(.*?)\n```", readme, re.S)
                       if "Modal token ID: " in block)
        token_id = "  id\\with\\backslashes  "
        token_secret = "  private-secret\\with\\backslashes  "
        verifier = (
            "import os; "
            f"assert os.environ['MODAL_TOKEN_ID'] == {token_id!r}; "
            f"assert os.environ['MODAL_TOKEN_SECRET'] == {token_secret!r}; "
            "print('Tokens exported correctly.')"
        )
        command = snippet + "\n" + shlex.join([sys.executable, "-c", verifier])
        master, slave = pty.openpty()
        process = subprocess.Popen([shell, "-c", command], stdin=slave, stdout=slave, stderr=slave)
        os.close(slave)
        output = bytearray()

        def wait_until(predicate):
            deadline = time.monotonic() + 5
            while not predicate():
                self.assertLess(time.monotonic(), deadline, output.decode(errors="replace"))
                if select.select([master], [], [], 0.05)[0]:
                    try:
                        chunk = os.read(master, 4096)
                    except OSError:
                        chunk = b""
                    if not chunk:
                        self.fail(f"Shell stopped before the prompt completed: {output!r}")
                    output.extend(chunk)

        try:
            wait_until(lambda: b"Modal token ID: " in output)
            os.write(master, (token_id + "\n").encode())
            wait_until(lambda: b"Modal token secret: " in output)
            # Wait until read has disabled terminal echo before supplying the secret.
            wait_until(lambda: not termios.tcgetattr(master)[3] & termios.ECHO)
            os.write(master, (token_secret + "\n").encode())
            wait_until(lambda: b"Tokens exported correctly." in output)
            self.assertEqual(process.wait(timeout=5), 0)
            self.assertNotIn(token_secret.encode(), output)
        finally:
            if process.poll() is None:
                process.kill()
            process.wait()
            os.close(master)

    def test_bash_prompt(self):
        shell = shutil.which(os.environ.get("TEST_BASH", "bash"))
        self.assertIsNotNone(shell, "The requested Bash executable is unavailable")
        self.check_prompt(shell)

    def test_zsh_prompt(self):
        shell = shutil.which("zsh")
        if shell is None:
            self.skipTest("zsh is unavailable")
        self.check_prompt(shell)
