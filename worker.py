"""Own the attached Modal app while the launcher's control pipe stays open."""

import json
import os
from pathlib import Path
import secrets
import signal
import subprocess
import sys
import threading
import time
from urllib.error import URLError
from urllib.request import Request, urlopen

import modal


class Engine:
    @modal.enter()
    def start(self):
        # The pinned vLLM image installs its dependencies in the system Python.
        self.server = subprocess.Popen(["/usr/bin/python3", "/opt/model-on-tap/serve.py"])
        headers = {"Authorization": f"Bearer {os.environ['VLLM_API_KEY']}"}
        probe = Request("http://127.0.0.1:8000/health", headers=headers)
        while self.server.poll() is None:
            try:
                with urlopen(probe, timeout=5):
                    break
            except (URLError, TimeoutError):
                time.sleep(1)
        else:
            raise RuntimeError(f"vLLM exited during startup ({self.server.returncode})")
        self.forward = modal.forward(8000)
        self.url = self.forward.__enter__().url

    @modal.method()
    def endpoint(self):
        return self.url

    @modal.exit()
    def close(self):
        if hasattr(self, "forward"):
            self.forward.__exit__(None, None, None)
        if hasattr(self, "server"):
            self.server.terminate()


def shutdown_on_eof():
    # Bash alone owns the pipe's write end, including while the GPU is starting.
    while os.read(0, 1):
        pass
    os.kill(os.getpid(), signal.SIGTERM)


def stop(signum, frame):
    raise SystemExit(128 + signum)


def main():
    # The launcher handles terminal hangup and requests orderly app teardown.
    signal.signal(signal.SIGHUP, signal.SIG_IGN)
    signal.signal(signal.SIGTERM, stop)
    threading.Thread(target=shutdown_on_eof, daemon=True).start()
    gpu, penalties, *args = sys.argv[1:]
    key = secrets.token_hex(32)
    image = modal.Image.from_registry("vllm/vllm-openai:v0.24.0", add_python="3.11").entrypoint([])
    image = image.add_local_file(Path(__file__).with_name("serve.py"), "/opt/model-on-tap/serve.py")
    app = modal.App("model-on-tap")
    engine = app.cls(
        image=image, gpu=gpu, min_containers=1, max_containers=1,
        startup_timeout=1800,
        env={
            "ENGINE_ARGS": json.dumps(args),
            "PENALTY_DEFAULTS": penalties,
            # Compile FP8 kernels as needed for this short-lived session.
            "VLLM_DEEP_GEMM_WARMUP": "skip",
        },
        secrets=[modal.Secret.from_dict({"VLLM_API_KEY": key})],
    )(Engine)
    # Reserve the original stdout exclusively for the two-line readiness protocol.
    with os.fdopen(os.dup(1), "w") as control:
        os.dup2(2, 1)
        with app.run():
            print(f"Starting Modal app {app.app_id}", file=sys.stderr, flush=True)
            url = engine().endpoint.remote()
            request = Request(f"{url}/v1/models", headers={"Authorization": f"Bearer {key}"})
            with urlopen(request, timeout=30) as response:
                if not any(model["id"] == "session-model" for model in json.load(response)["data"]):
                    raise RuntimeError("The session model is missing from the inference endpoint")
            print(url, key, sep="\n", file=control, flush=True)
            while True:
                signal.pause()


if __name__ == "__main__":
    main()
