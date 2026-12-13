# Model on Tap

Host a Hugging Face chat model on a temporary Modal GPU. One terminal owns the deployment. From another terminal, use Claude Code, Codex, or vLLM chat with the same model.

## Start hosting

On the hosting computer, install Bash 3.2+ and Python 3.10+ with venv and pip. Use a Modal workspace with GPU access. The launcher creates a project-local `.venv` and installs the pinned Modal SDK on first use.

Paste this block into Bash or zsh, then enter each value at its prompt. The secret stays hidden while you type or paste it; press Enter when finished. The values are exported in the current terminal without putting the secret in shell history:

```bash
{
    printf 'Modal token ID: '
    IFS= read -r MODAL_TOKEN_ID
    printf 'Modal token secret: '
    IFS= read -rs MODAL_TOKEN_SECRET
    printf '\n'
    export MODAL_TOKEN_ID MODAL_TOKEN_SECRET
}
```

Start the launcher in the project directory:

```bash
./run.sh --model munekazu/Huihui-Qwen3.8-27B-abliterated-FP8 \
  --modal-token-id "$MODAL_TOKEN_ID" --modal-token-secret "$MODAL_TOKEN_SECRET"
```

You can omit either token flag to use its corresponding environment variable. Explicit flags take precedence. Environment variables alone keep the Modal credentials out of the launcher's argument list.

## Connect from another terminal

Once the authenticated endpoint reports the model ready, the launcher prints three commands. Install your chosen CLI on the client computer, then paste its entire command into Bash or zsh. For a coding session, paste it from the repository you want to work in. The commands work from another computer with HTTPS access to the endpoint. Each contains a session inference key that grants access to the running model and may be saved by shell history.

| Client executable | Interaction |
| --- | --- |
| `claude` (Claude Code) | Coding agent using the Messages API |
| `codex` (Codex CLI) | Coding agent using the Responses API |
| `vllm chat` (vLLM CLI) | Streaming conversation using Chat Completions. Type at each `>` prompt. |

All three commands target the served alias `session-model`. vLLM chat starts with an empty conversation and adds a system message only when you supply `--system-prompt`. That flag supplies additional instructions to the coding clients.

Select a publicly downloadable chat model that fits your GPU. For agent tools, use a model with tool-calling support and a compatible vLLM parser. The example uses the default `qwen3_coder` tool parser and the Qwen reasoning parser. Set `--tool-call-parser` for other model families. Run `./run.sh --help` for GPU, context length, output length, and sampling options. Explicit client sampling values override server defaults.

## Stop hosting

You can exit or restart any client while the hosting terminal remains open. Press Ctrl-C in the hosting terminal or close that terminal to release the GPU. Billing includes startup and idle time. After a host or network failure, Modal cleans up after disconnect detection. Use the printed app ID to check shutdown in the Modal dashboard. Each new session downloads the weights again.

## Verification

Run `python3 -m unittest discover -s tests` and `bash tests/launcher.sh` for local checks. The lifecycle tests use a mock worker and execute the generated commands with stub clients.

For a live acceptance check, start the example deployment and use the printed vLLM command to send two messages in one conversation. Exit chat, then run each coding client and ask it to read the current repository’s README using a file tool. Close the hosting terminal and confirm the app stops in Modal.
