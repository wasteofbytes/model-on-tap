import errno
import json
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

if sys.argv[1:3] == ["-m", "venv"]:
    import shutil
    bindir = Path(sys.argv[3]) / "bin"
    bindir.mkdir(parents=True)
    shutil.copy2(__file__, bindir / "python")
    raise SystemExit(0)
if sys.argv[1:3] == ["-m", "pip"]:
    assert sys.argv[-2] == "-r" and Path(sys.argv[-1]).is_file()
    raise SystemExit(0)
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
assert os.environ["MODAL_TOKEN_ID"] == "flag-id"
assert os.environ["MODAL_TOKEN_SECRET"] == "test-secret"
assert "--enable-auto-tool-choice" in sys.argv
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
import json
import sys

print(json.dumps([sys.argv[1:], {k:v for k,v in os.environ.items()
                                if k.startswith(("ANTHROPIC_", "OPENAI_", "SESSION_"))}]))
'''


class LauncherLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.shell = shutil.which(os.environ.get("TEST_BASH", "bash"))
        self.assertIsNotNone(self.shell, "The requested Bash executable is unavailable")
        temporary = tempfile.TemporaryDirectory(prefix="model-on-tap-test-")
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)
        (self.directory / "runtime").mkdir()
        root = Path(__file__).resolve().parents[1]
        for name in ("run.sh", "client_commands.py", "requirements.txt"):
            shutil.copy(root / name, self.directory)
        executables = {"python3": WORKER, "claude": CLIENT, "codex": CLIENT, "vllm": CLIENT, "llm": CLIENT}
        for name, source in executables.items():
            executable = self.directory / name
            executable.write_text("#!" + sys.executable + "\n" + source)
            executable.chmod(0o755)
        self.prompt = """It's "quoted" $HOME; $(exit 4)"""

    def launch(self, scenario):
        environment = dict(os.environ, PATH=str(self.directory) + os.pathsep + os.environ["PATH"],
                           TMPDIR=str(self.directory / "runtime"), MOT_TEST_DIR=str(self.directory),
                           MOT_TEST_SCENARIO=scenario, MODAL_TOKEN_ID="test-id", MODAL_TOKEN_SECRET="test-secret")
        self.master, slave = pty.openpty()
        self.output = bytearray()
        command = [self.shell, str(self.directory / "run.sh"), "--modal-token-id", "flag-id",
                   "--model", "org/model"]
        if self.prompt:
            command.extend(["--system-prompt", self.prompt])
        self.process = subprocess.Popen(
            command,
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
        self.assertNotIn(b"session-key", self.output)

    def test_worker_exits_halfway_through_readiness(self):
        self.launch("partial")
        self.assert_exit(1)
        self.assertIn(b"Modal worker stopped before readiness.", self.output)
        self.assertNotIn(b"session-key", self.output)

    def test_termination_while_waiting_for_readiness_stops_worker(self):
        self.launch("waiting")
        self.wait_for(lambda: self.record("worker.pid"))
        self.process.terminate()
        self.assert_exit(143)
        self.wait_for(lambda: self.record("worker.closed"))
        self.assertNotIn(b"session-key", self.output)

    def ready(self):
        self.launch("running")
        self.wait_for(lambda: b"Ctrl-C to stop hosting" in self.output)

    def test_killed_launcher_closes_worker_pipe(self):
        self.ready()
        self.process.kill()
        self.assert_exit(-signal.SIGKILL)
        self.wait_for(lambda: self.record("worker.closed") == "eof")

    def test_default_chat_command_has_no_system_prompt(self):
        self.prompt = ""
        self.ready()
        line = next(s for s in self.output.decode().splitlines() if " vllm chat " in s)
        self.assertNotIn("--system-prompt", shlex.split(line))
        llm_line = next(s for s in self.output.decode().splitlines() if s.startswith("llm "))
        self.assertNotIn("--system", shlex.split(llm_line))
        self.process.terminate()
        self.assert_exit(143)

    def test_worker_failure_after_readiness(self):
        self.ready()
        os.kill(int(self.record("worker.pid")), signal.SIGKILL)
        self.assert_exit(137)
        self.assertIn(b"worker stopped unexpectedly", self.output)

    def test_terminal_hangup_stops_worker(self):
        self.ready()
        self.process.send_signal(signal.SIGHUP)
        self.assert_exit(129)
        self.assertTrue(self.record("worker.closed"))

    def test_portable_commands_and_reconnect(self):
        self.ready()
        commands = [s for s in self.output.decode().splitlines() if s.startswith(("env ", "llm "))]
        self.assertEqual(len(commands), 4)
        for credential in (b"flag-id", b"test-secret", b"test-id"):
            self.assertNotIn(credential, self.output)
        for shell in filter(None, (self.shell, shutil.which("zsh"))):
            env = {"PATH": str(self.directory) + os.pathsep + os.defpath}
            def run(command):
                return json.loads(subprocess.check_output([shell, "-c", command],
                                  env=env, cwd=self.directory / "runtime", text=True))
            args, settings = run(commands[0])
            self.assertIn("session-model", args)
            self.assertEqual(args[-2:], ["--append-system-prompt", self.prompt])
            self.assertEqual(settings["ANTHROPIC_BASE_URL"], "https://example.test")
            self.assertEqual(settings["ANTHROPIC_AUTH_TOKEN"], "session-key")
            args, settings = run(commands[1])
            self.assertIn('model_providers.model_on_tap.base_url="https://example.test/v1"', args)
            self.assertIn("developer_instructions=" + json.dumps(self.prompt), args)
            self.assertEqual(settings["SESSION_INFERENCE_KEY"], "session-key")
            for _ in range(2):
                args, settings = run(commands[2])
                self.assertEqual(args, ["chat", "--url", "https://example.test/v1",
                                 "--model-name", "session-model", "--system-prompt", self.prompt])
                self.assertEqual(settings["OPENAI_API_KEY"], "session-key")
            args, _ = run(commands[3])
            self.assertEqual(args, ["openai", "endpoint", "https://example.test/v1", "-m",
                                    "session-model", "--key", "session-key", "--chat",
                                    "--system", self.prompt])
        self.assertIsNone(self.process.poll())
        self.process.send_signal(signal.SIGINT)
        self.assert_exit(130)
        self.assertTrue(self.record("worker.closed"))
