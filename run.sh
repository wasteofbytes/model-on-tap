#!/usr/bin/env bash
set -euo pipefail

usage() {
    cat <<'HELP'
Usage: ./run.sh --model OWNER/MODEL [--modal-token-id ID] [--modal-token-secret SECRET] [options]

Host a model on Modal and print commands for Claude Code, Codex, vLLM chat, and LLM chat.
Keep this terminal open while using the model. Press Ctrl-C to stop hosting.

  --modal-token-id ID      Modal token ID (default: MODAL_TOKEN_ID)
  --modal-token-secret S   Modal token secret (default: MODAL_TOKEN_SECRET)

  --gpu TYPE               Single Modal GPU (H100)
  --context-length N       Context window (16384)
  --max-tokens N           Maximum output tokens (4096)
  --temperature NUMBER     Sampling temperature (1.0, range 0 to 2)
  --top-p NUMBER           Nucleus sampling (1.0, range >0 to 1)
  --frequency-penalty N    Frequency penalty (0, range -2 to 2)
  --presence-penalty N     Presence penalty (0, range -2 to 2)
  --system-prompt TEXT     System prompt for vLLM/LLM chat or additional agent instructions
  --tool-call-parser NAME  vLLM tool parser (qwen3_coder)
  -h, --help               Show usage
HELP
}

die() { echo "run.sh: $*" >&2; exit 2; }

model='' system_prompt=''
modal_token_id=${MODAL_TOKEN_ID:-} modal_token_secret=${MODAL_TOKEN_SECRET:-}
gpu=H100 context_length=16384 max_tokens=4096 temperature=1.0 top_p=1.0
frequency_penalty=0 presence_penalty=0 tool_call_parser=qwen3_coder
while (($#)); do
    case $1 in
        -h|--help) usage; exit 0 ;;
        --harness|--harness=*) die 'Remove --harness: each session now prints all four client commands.' ;;
        --model|--modal-token-id|--modal-token-secret|--system-prompt|--gpu|--context-length|--max-tokens|--temperature|--top-p|--frequency-penalty|--presence-penalty|--tool-call-parser)
            (($# >= 2)) && [[ -n $2 ]] || die "Missing value for $1"
            flag=${1#--}
            printf -v "${flag//-/_}" '%s' "$2"
            shift 2 ;;
        *) die "Unknown option: $1" ;;
    esac
done
segment='[[:alnum:]_]+([.-][[:alnum:]_]+)*'
model_pattern="^($segment/)?$segment$"
[[ $model =~ $model_pattern ]] || die 'Expected a Hugging Face model ID'
[[ $gpu =~ ^[[:alnum:]][[:alnum:]_-]*$ && $tool_call_parser =~ ^[[:alnum:]_]+$ ]] || die 'Invalid GPU or parser'
[[ $context_length =~ ^[1-9][0-9]{0,8}$ && $max_tokens =~ ^[1-9][0-9]{0,8}$ ]] &&
    ((max_tokens < context_length)) || die 'Token counts must be positive and max-tokens smaller than context-length'
# Accept JSON numbers so validated values can go directly into vLLM's overrides.
number='^-?(0|[1-9][0-9]*)(\.[0-9]+)?([eE][+-]?[0-9]+)?$'
for value in "$temperature" "$top_p" "$frequency_penalty" "$presence_penalty"; do
    [[ $value =~ $number ]] || die "Invalid sampling value: $value"
done
LC_ALL=C awk -v t="$temperature" -v p="$top_p" -v f="$frequency_penalty" -v a="$presence_penalty" \
    'BEGIN {exit !(t>=0 && t<=2 && p>0 && p<=1 && f>=-2 && f<=2 && a>=-2 && a<=2)}' ||
    die 'Sampling values outside allowed range (see --help)'
[[ -n $modal_token_id && -n $modal_token_secret ]] || die 'Supply Modal token flags or set MODAL_TOKEN_ID and MODAL_TOKEN_SECRET'
[[ -t 0 && -t 1 ]] || die 'Run the launcher in a terminal'
root=$(cd -- "$(dirname -- "$0")" && pwd)
python="$root/.venv/bin/python"
if [[ ! -x $python ]]; then
    python3 -m venv "$root/.venv"
fi
"$python" -m pip --disable-pip-version-check install -r "$root/requirements.txt"
overrides=$(printf '{"temperature":%s,"top_p":%s,"max_new_tokens":%s}' \
    "$temperature" "$top_p" "$max_tokens")
penalties=$(printf '{"frequency_penalty":%s,"presence_penalty":%s}' "$frequency_penalty" "$presence_penalty")
engine_args=("$model" --served-model-name session-model --host 0.0.0.0 --port 8000
    --max-num-seqs 8 --max-model-len "$context_length" --generation-config vllm --override-generation-config "$overrides")
engine_args+=(--enable-auto-tool-choice --tool-call-parser "$tool_call_parser")
if [[ $model == munekazu/Huihui-Qwen3.8-27B-abliterated-FP8 ]]; then
    engine_args+=(--reasoning-parser qwen3)
fi

owner='' session_dir=''
cleanup() {
    local status=$?
    trap - EXIT
    trap '' INT TERM HUP
    # Keep EOF from sending a second shutdown signal while TERM cleanup runs.
    if [[ -n $owner ]]; then kill -TERM "$owner" 2>/dev/null || :; wait "$owner" || :; fi
    exec 3>&- 4<&-
    if [[ -n $session_dir ]]; then rm -rf -- "$session_dir"; fi
    exit "$status"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
trap 'exit 129' HUP
# Bash 3.2 has no coproc. Open the two FIFOs in matching order so the worker
# owns only the lifetime reader and the launcher alone keeps its writer open.
session_dir=$(mktemp -d "${TMPDIR:-/tmp}/model-on-tap.XXXXXX")
mkfifo "$session_dir/lifetime" "$session_dir/readiness"
MODAL_TOKEN_ID="$modal_token_id" MODAL_TOKEN_SECRET="$modal_token_secret" "$python" "$root/worker.py" "$gpu" "$penalties" "${engine_args[@]}" \
    <"$session_dir/lifetime" >"$session_dir/readiness" &
owner=$!
exec 3>"$session_dir/lifetime" 4<"$session_dir/readiness"
# Open descriptors keep the pipes alive after their private paths are removed.
rm -rf -- "$session_dir" 3>&- 4<&-
session_dir=''
unset MODAL_TOKEN_ID MODAL_TOKEN_SECRET modal_token_id modal_token_secret
if ! IFS= read -r url <&4 || ! IFS= read -r key <&4; then
    echo 'Modal worker stopped before readiness.' >&2
    exit 1
fi
exec 4<&-
[[ $url == https://* && -n $key ]] || die 'Invalid worker readiness response'

# Only the launcher owns the lifetime writer. Pass the inference key over stdin.
"$python" "$root/client_commands.py" "$url" "$max_tokens" "$context_length" "$system_prompt" 3>&- <<<"$key"
echo 'Keep this terminal open. GPU billing continues while idle. Press Ctrl-C to stop hosting.'
status=0
wait "$owner" || status=$?
owner=''
echo 'Modal worker stopped unexpectedly; this session has ended.' >&2
if ((status == 0)); then status=1; fi
exit "$status"
