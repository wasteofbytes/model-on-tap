"""Interactive client for the session's vLLM Messages endpoint."""

import json
import os
import sys
from http.client import HTTPException
from urllib.request import Request, urlopen


def stream_reply(url, key, payload):
    request = Request(
        f"{url}/v1/messages",
        data=json.dumps(payload).encode(),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {key}",
            "anthropic-version": "2023-06-01",
        },
    )
    with urlopen(request, timeout=300) as response:
        for line in response:
            if not line.startswith(b"data:"):
                continue
            event = json.loads(line[5:])
            if event["type"] == "message_stop":
                return
            if event["type"] == "error":
                raise ValueError("The inference server reported an error.")
            delta = event.get("delta", {})
            if delta.get("type") == "text_delta":
                yield delta["text"]
    raise ValueError("The stream closed before the reply finished.")


def chat(url, key, max_tokens, system_prompt):
    history = []
    print("Direct chat. Type /exit or press Ctrl-D to close.", flush=True)
    while True:
        prompt = input("You> ")
        if prompt == "/exit":
            return
        if prompt == "":
            continue
        messages = [*history, {"role": "user", "content": prompt}]
        payload = {"model": "session-model", "messages": messages, "max_tokens": max_tokens, "stream": True}
        if system_prompt:
            payload["system"] = system_prompt
        print("Model> ", end="", flush=True)
        parts = []
        try:
            for text in stream_reply(url, key, payload):
                print(text, end="", flush=True)
                parts.append(text)
        except (OSError, HTTPException, ValueError, KeyError) as error:
            print(f"\nRequest failed: {error}", file=sys.stderr)
            continue
        print()
        reply = "".join(parts)
        if not reply:
            print("The model returned no text. Try a larger --max-tokens budget.", file=sys.stderr)
            continue
        history = [*messages, {"role": "assistant", "content": reply}]


if __name__ == "__main__":
    try:
        chat(sys.argv[1], os.environ["SESSION_INFERENCE_KEY"], int(sys.argv[2]), sys.argv[3])
    except EOFError:
        print()
    except KeyboardInterrupt:
        print()
        sys.exit(130)
