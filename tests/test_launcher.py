import errno
import os
from pathlib import Path
import pty
import select
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest


WORKER = r'''
import os
from pathlib import Path
import signal
import sys

if Path(sys.argv[1]).name != "worker.py":
    os.execv(sys.executable, [sys.executable, *sys.argv[1:]])
record = Path(os.environ["MOT_TEST_DIR"])
def stop(signum, frame):
    (record / "worker.closed").write_text("signal")
    raise SystemExit(0)
signal.signal(signal.SIGTERM, stop)
# Isolate EOF handling from the terminal hangup when its session leader dies.
signal.signal(signal.SIGHUP, signal.SIG_IGN)
(record / "worker.pid").write_text(str(os.getpid()))
scenario = os.environ["MOT_TEST_SCENARIO"]
if scenario == "before":
    raise SystemExit(3)
if scenario != "waiting":
    print("https://example.test", flush=True)
    if scenario == "partial":
        raise SystemExit(3)
    print("session-key", flush=True)
while os.read(0, 1):
    pass
(record / "worker.closed").write_text("eof")
'''

CLIENT = r'''
import os
from pathlib import Path
import signal
import time

assert os.isatty(0) and os.isatty(1)
assert "MODAL_TOKEN_ID" not in os.environ and "MODAL_TOKEN_SECRET" not in os.environ
assert os.environ["SESSION_INFERENCE_KEY"] == "session-key"
record = Path(os.environ["MOT_TEST_DIR"])
# Keep the mock client alive after a killed launcher to expose inherited writers.
signal.signal(signal.SIGHUP, signal.SIG_IGN)
(record / "client.pid").write_text(str(os.getpid()))
if os.environ["MOT_TEST_SCENARIO"] == "client-exit":
    raise SystemExit(9)
tick = 0
while True:
    (record / "client.heartbeat").write_text(str(tick))
    tick += 1
    time.sleep(0.05)
'''


class LauncherLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.shell = shutil.which(os.environ.get("TEST_BASH", "bash"))
        self.assertIsNotNone(self.shell, "The requested Bash executable is unavailable")
        temporary = tempfile.TemporaryDirectory(prefix="model-on-tap-test-")
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)
        (self.directory / "runtime").mkdir()
        for name, source in (("python3", WORKER), ("codex", CLIENT)):
            script = self.directory / (name + ".py")
            script.write_text(source)
            executable = self.directory / name
            executable.write_text("#!/bin/sh\nexec " + shlex.join([sys.executable, str(script)]) + ' "$@"\n')
            executable.chmod(0o755)

    def launch(self, scenario):
        root = Path(__file__).resolve().parents[1]
        environment = dict(os.environ, PATH=str(self.directory) + os.pathsep + os.environ["PATH"],
                           TMPDIR=str(self.directory / "runtime"), MOT_TEST_DIR=str(self.directory),
                           MOT_TEST_SCENARIO=scenario, MODAL_TOKEN_ID="test-id", MODAL_TOKEN_SECRET="test-secret")
        self.master, slave = pty.openpty()
        self.output = bytearray()
        self.process = subprocess.Popen(
            [self.shell, str(root / "run.sh"), "--harness", "codex", "--model", "org/model",
             "--system-prompt", "two words"],
            stdin=slave, stdout=slave, stderr=slave, env=environment, start_new_session=True,
        )
        os.close(slave)
        self.addCleanup(self.stop_processes)

    def stop_processes(self):
        try:
            os.killpg(self.process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        self.process.wait(timeout=5)
        os.close(self.master)

    def record(self, name):
        try:
            return (self.directory / name).read_text()
        except FileNotFoundError:
            return ""

    def wait_for(self, condition):
        deadline = time.monotonic() + 5
        while True:
            if select.select([self.master], [], [], 0.02)[0]:
                try:
                    self.output.extend(os.read(self.master, 4096))
                except OSError as error:
                    if error.errno != errno.EIO:
                        raise
            result = condition()
            if result:
                return result
            self.assertLess(time.monotonic(), deadline, self.output.decode(errors="replace"))

    def assert_exit(self, status):
        self.wait_for(lambda: self.process.poll() is not None)
        self.assertEqual(self.process.returncode, status, self.output.decode(errors="replace"))
        self.assertEqual(list((self.directory / "runtime").iterdir()), [])

    def test_worker_exits_before_readiness(self):
        self.launch("before")
        self.assert_exit(1)
        self.assertIn(b"Modal worker stopped before readiness.", self.output)
        self.assertFalse(self.record("client.pid"))

    def test_worker_exits_halfway_through_readiness(self):
        self.launch("partial")
        self.assert_exit(1)
        self.assertIn(b"Modal worker stopped before readiness.", self.output)
        self.assertFalse(self.record("client.pid"))

    def test_termination_while_waiting_for_readiness_stops_worker(self):
        self.launch("waiting")
        self.wait_for(lambda: self.record("worker.pid"))
        self.process.terminate()
        self.assert_exit(143)
        self.wait_for(lambda: self.record("worker.closed"))
        self.assertFalse(self.record("client.pid"))

    def test_killed_launcher_closes_worker_pipe_while_client_stays_alive(self):
        self.launch("running")
        self.wait_for(lambda: self.record("client.heartbeat"))
        self.process.kill()
        self.assert_exit(-signal.SIGKILL)
        self.wait_for(lambda: self.record("worker.closed") == "eof")
        previous = self.record("client.heartbeat")
        self.wait_for(lambda: self.record("client.heartbeat") not in ("", previous))

    def test_client_exit_preserves_status_and_stops_worker(self):
        self.launch("client-exit")
        self.assert_exit(9)
        self.wait_for(lambda: self.record("worker.closed"))
