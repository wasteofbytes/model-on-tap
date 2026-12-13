"""Print portable shell commands for a ready model session."""

import json
import shlex
import sys


def print_commands(url, key, max_tokens, context_length, prompt):
    print("Paste a command into Bash or zsh on any computer with the client installed.")
    print("Each command contains a temporary inference credential. Keep it private.")
    model = "session-model"
    claude = ["env"]
    for name in ("ANTHROPIC_API_KEY", "CLAUDE_CODE_USE_BEDROCK", "CLAUDE_CODE_USE_VERTEX",
                 "CLAUDE_CODE_USE_FOUNDRY"):
        claude.extend(["-u", name])
    claude.extend([f"ANTHROPIC_BASE_URL={url}", f"ANTHROPIC_AUTH_TOKEN={key}",
                   f"ANTHROPIC_MODEL={model}", f"CLAUDE_CODE_MAX_OUTPUT_TOKENS={max_tokens}"])
    for family in ("OPUS", "SONNET", "HAIKU", "FABLE"):
        claude.append(f"ANTHROPIC_DEFAULT_{family}_MODEL={model}")
    claude.extend(["claude", "--model", model])
    codex = ["env", f"SESSION_INFERENCE_KEY={key}", "codex", "--model", model,
             "-c", 'model_provider="model_on_tap"',
             "-c", 'model_providers.model_on_tap.name="Modal session"',
             "-c", f"model_providers.model_on_tap.base_url={json.dumps(url + '/v1')}",
             "-c", 'model_providers.model_on_tap.env_key="SESSION_INFERENCE_KEY"',
             "-c", 'model_providers.model_on_tap.wire_api="responses"',
             "-c", f"model_context_window={context_length}"]
    vllm = ["env", f"OPENAI_API_KEY={key}", "vllm", "chat", "--url", url + "/v1",
            "--model-name", model]
    llm = ["llm", "openai", "endpoint", url + "/v1", "-m", model, "--key", key, "--chat"]
    if prompt:
        claude.extend(["--append-system-prompt", prompt])
        codex.extend(["-c", "developer_instructions=" + json.dumps(prompt, ensure_ascii=False)])
        vllm.extend(["--system-prompt", prompt])
        llm.extend(["--system", prompt])
    for label, command in (("Claude Code", claude), ("Codex", codex), ("vLLM chat", vllm), ("LLM chat", llm)):
        print(f"\n{label}\n{shlex.join(command)}")


if __name__ == "__main__":
    url, max_tokens, context_length, prompt = sys.argv[1:]
    print_commands(url, sys.stdin.readline().rstrip("\n"), max_tokens, context_length, prompt)
