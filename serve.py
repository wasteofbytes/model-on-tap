"""Start the pinned vLLM HTTP server with per-session request defaults."""

import json
import os
import runpy
import secrets
import sys


async def session_routes(request, call_next):
    from starlette.responses import Response

    # vLLM's built-in key protects /v1. Limit the entire tunnel to inference.
    if request.url.path not in {
        "/health", "/v1/models", "/v1/chat/completions", "/v1/responses", "/v1/messages", "/v1/messages/count_tokens",
    }:
        return Response(status_code=404)
    expected = ("Bearer " + os.environ["VLLM_API_KEY"]).encode()
    if not secrets.compare_digest(request.headers.get("authorization", "").encode(), expected):
        return Response(status_code=401)
    return await call_next(request)


def main():
    from vllm.entrypoints.openai.chat_completion.protocol import ChatCompletionRequest
    from vllm.entrypoints.openai.responses.protocol import ResponsesRequest

    # vLLM 0.24 filters penalties out of --override-generation-config.
    # Anthropic Messages is translated to ChatCompletionRequest internally.
    # Set defaults before FastAPI builds its request validators.
    for schema in (ChatCompletionRequest, ResponsesRequest):
        for name, value in json.loads(os.environ["PENALTY_DEFAULTS"]).items():
            schema.model_fields[name].default = value
        schema.model_rebuild(force=True)
    sys.argv[1:] = ["--model", *json.loads(os.environ["ENGINE_ARGS"]), "--middleware", "serve.session_routes"]
    runpy.run_module("vllm.entrypoints.openai.api_server", run_name="__main__")


if __name__ == "__main__":
    main()
