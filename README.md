# Model on Tap

Run Claude Code or Codex interactively in your current directory with inference on a temporary Modal GPU. Provisioning runs headlessly. The terminal, tools and file edits belong to the local harness.

## Setup

Install Bash 4+, Python 3.10+ and the CLI you want to use (`claude` or `codex`). In the project directory:

```bash
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install -r requirements.txt
```

Create a Modal API token for a workspace that can run GPUs and inject its ID and secret as `MODAL_TOKEN_ID` and `MODAL_TOKEN_SECRET` on the machine running the launcher. For a local terminal, you can enter them without putting the secret in shell history:

```bash
read -rp 'Modal token ID: ' MODAL_TOKEN_ID
read -rsp 'Modal token secret: ' MODAL_TOKEN_SECRET; echo
export MODAL_TOKEN_ID MODAL_TOKEN_SECRET
```

The launcher uses these credentials to create an attached Modal app. It gives the harness a separate, temporary inference key. [Modal authentication](https://modal.com/docs/sdk/py/latest/config)

## Run

```bash
./run.sh --harness claude --model munekazu/Huihui-Qwen3.8-27B-abliterated-FP8
./run.sh --harness codex --model munekazu/Huihui-Qwen3.8-27B-abliterated-FP8
```

Run either command in a terminal. To work on another repository, switch to its directory and invoke this project's launcher by absolute path. It starts the harness after verifying the model over the authenticated HTTPS inference route. Claude Code uses Anthropic Messages and Codex uses the Responses API. Each uses the served alias `session-model` for the Hugging Face model you selected.

Use `./run.sh --help` for defaults and limits. Select a publicly downloadable model that fits the GPU and supports the harness's tool protocol. The example uses the `qwen3_coder` tool parser and the Qwen reasoning parser. For other model families, select their vLLM parser with `--tool-call-parser`. Sampling flags supply server defaults. Explicit sampling values sent by a harness take precedence. The output cap also applies at the server. Larger tool definitions and long sessions may require a larger `--context-length`.

Exit the harness normally to end the session. GPU billing includes startup and idle time while the harness is open. The app closes its inference tunnel and releases its worker and container-local weights. On a lost connection, Modal cleans up after disconnect detection. Check the printed app ID in the Modal dashboard. Each new session downloads the weights again.

## Verification

Run `bash tests/launcher.sh` on Linux with util-linux `script` for terminal-based launcher tests. For a live check, launch each harness, ask it to read the current repository's README using a file tool, exit, and verify that the app stops in Modal. Repeat with an interrupted run.
