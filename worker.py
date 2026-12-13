"""Private Modal worker. vLLM listens only inside the GPU container."""

import os
import subprocess
import time

import modal


class ChatWorker:
    @modal.enter()
    def start(self):
        import httpx
        from openai import OpenAI

        self.model = os.environ["CHAT_MODEL"]
        self.server = subprocess.Popen([
            "vllm", "serve", self.model, "--host", "127.0.0.1", "--port", "8000",
            "--max-model-len", os.environ["CHAT_CONTEXT_LENGTH"],
            "--generation-config", "vllm",
        ])
        self.client = OpenAI(base_url="http://127.0.0.1:8000/v1", api_key="local", max_retries=0)
        with httpx.Client(base_url="http://127.0.0.1:8000") as probe:
            while self.server.poll() is None:
                try:
                    if probe.get("/health").is_success:
                        return
                except httpx.TransportError:
                    pass
                time.sleep(1)
        raise RuntimeError(f"vLLM startup failed (exit {self.server.returncode}). See container logs.")

    @modal.method()
    def ready(self):
        pass

    @modal.method()
    def reply(self, messages, sampling):
        from openai import BadRequestError

        try:
            with self.client.chat.completions.create(
                model=self.model, messages=messages, stream=True, **sampling
            ) as response:
                for chunk in response:
                    if chunk.choices and chunk.choices[0].delta.content:
                        yield "text", chunk.choices[0].delta.content
        except BadRequestError as error:
            message = str(error).lower()
            if "context length" in message or "context_length_exceeded" in message or "maximum context" in message:
                yield "context_error", "Context limit exceeded. Shorten this turn or restart with a larger --context-length."
            else:
                raise


def create_app(args):
    app = modal.App("model-on-tap")
    image = (
        modal.Image.from_registry("vllm/vllm-openai:v0.24.0")
        .entrypoint([])
        .env({"CHAT_MODEL": args.model, "CHAT_CONTEXT_LENGTH": str(args.context_length)})
    )
    worker = app.cls(
        image=image, gpu=args.gpu, min_containers=1, max_containers=1,
        startup_timeout=1800, timeout=1800,
    )(ChatWorker)
    return app, worker
