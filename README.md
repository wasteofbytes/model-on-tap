# Model on Tap

Chat directly with a model on a temporary Modal GPU, or use Claude Code or Codex for coding tools. Provisioning runs headlessly.

## Setup

Use Bash 3.2+ (including the Bash supplied with macOS) and Python 3.10+. For an agent session, also install the selected CLI (`claude` or `codex`). In the project directory:

```bash
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install -r requirements.txt
```

Create a Modal API token for a workspace that can run GPUs and inject its ID and secret as `MODAL_TOKEN_ID` and `MODAL_TOKEN_SECRET` on the machine running the launcher. Paste this block into Bash or zsh, then enter each value at its prompt. The secret stays hidden while you type or paste it; press Enter when finished. The values are exported in the current terminal without putting the secret in shell history:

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

The launcher uses these credentials to create an attached Modal app. It gives the local client a separate, temporary inference key. [Modal authentication](https://modal.com/docs/sdk/py/latest/config)

## Run

Start direct chat in a terminal:

```bash
./run.sh --model munekazu/Huihui-Qwen3.8-27B-abliterated-FP8
```

Omitting `--harness` selects `raw`. Enter one message per line. The client sends the text as a user message and streams the model's reply. Completed turns stay in memory until you exit. Use `--system-prompt` to supply a system message. Type `/exit`, press Ctrl-D, or press Ctrl-C to close the session and release the GPU.

For coding tools, select a harness:

```bash
./run.sh --harness claude --model munekazu/Huihui-Qwen3.8-27B-abliterated-FP8
./run.sh --harness codex --model munekazu/Huihui-Qwen3.8-27B-abliterated-FP8
```

Run either command in a terminal. To work on another repository, switch to its directory and invoke this project's launcher by absolute path. It starts the harness after verifying the model over the authenticated HTTPS inference route. Claude Code uses Anthropic Messages and Codex uses the Responses API. Each uses the served alias `session-model` for the Hugging Face model you selected.

Use `./run.sh --help` for defaults and limits. Select a publicly downloadable chat model that fits the GPU. Agent sessions also require model support for the harness's tool protocol. With Claude Code or Codex, the example uses the `qwen3_coder` tool parser and the Qwen reasoning parser. For other model families, select their vLLM parser with `--tool-call-parser`. Sampling flags supply server defaults. Explicit sampling values sent by a harness take precedence. The output cap also applies at the server. Larger tool definitions and long sessions may require a larger `--context-length`.

Exit the harness normally to end the session. GPU billing includes startup and idle time while the harness is open. The app closes its inference tunnel and releases its worker and container-local weights. On a lost connection, Modal cleans up after disconnect detection. Check the printed app ID in the Modal dashboard. Each new session downloads the weights again.

## Verification

Run `python3 -m unittest discover -s tests` for direct-chat protocol, token-entry, and launcher-lifecycle tests. These run locally with a mock worker. The prompt tests use Bash and, when available, zsh; set `TEST_BASH` to test a specific Bash executable. Run `bash tests/launcher.sh` on Linux with util-linux `script` for terminal-based launcher tests; this also honors `TEST_BASH`. For a live check, launch each harness, ask it to read the current repository's README using a file tool, exit, and verify that the app stops in Modal. Repeat with an interrupted run.
