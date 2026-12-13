# Model on Tap

Start a private terminal chat on a Modal GPU. You need Bash, Python 3.10+ and a Modal account with GPU access. From the project directory, set up the client once:

```bash
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install -r requirements.txt
python3 -m modal setup
```

With the virtual environment active, start a session:

```bash
./run.sh --model munekazu/Huihui-Qwen3.8-27B-abliterated-FP8
```

To customize a run:

```bash
./run.sh --model Qwen/Qwen2.5-1.5B-Instruct --gpu L4 \
  --temperature 0.7 --top-p 0.95 --max-tokens 1024 \
  --system-prompt "Answer concisely."
```

Run `./run.sh --help` for all options and defaults. Choose a publicly downloadable vLLM-compatible chat model that fits the selected GPU. The context window covers the formatted conversation and the reply budget together.

Wait for the ready prompt, then enter one message per line. Replies stream to the terminal and completed turns stay in memory for the session. The GPU stays allocated while you chat, including time between messages.

Type `/exit`, press Ctrl-D, or press Ctrl-C to finish. Closing the attached Modal app releases its worker and container-local weights. Each new session downloads the weights again. If the client disappears abruptly, cleanup follows Modal's disconnect detection. To check a run, look up its printed app ID in the Modal dashboard. Modal manages image caches and run logs separately. The launcher creates no volume or public endpoint.
