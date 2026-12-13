#!/usr/bin/env bash
set -euo pipefail

usage() {
    cat <<'HELP'
Usage: ./run.sh --model OWNER/MODEL [--harness raw|claude|codex] [options]

Provision a Modal GPU with MODAL_TOKEN_ID and MODAL_TOKEN_SECRET, then
open direct terminal chat by default. Type /exit to close raw chat.

  --gpu TYPE               Single Modal GPU (H100)
  --context-length N       Context window (16384)
  --max-tokens N           Maximum output tokens (4096)
  --temperature NUMBER     Sampling temperature (1.0, range 0 to 2)
  --top-p NUMBER           Nucleus sampling (1.0, range >0 to 1)
  --frequency-penalty N    Frequency penalty (0, range -2 to 2)
  --presence-penalty N     Presence penalty (0, range -2 to 2)
  --system-prompt TEXT     System message for raw chat or additional harness instructions
  --tool-call-parser NAME  vLLM tool parser (qwen3_coder)
  -h, --help               Show usage
HELP
}

die() { echo "run.sh: $*" >&2; exit 2; }

model='' harness=raw system_prompt=''
gpu=H100 context_length=16384 max_tokens=4096 temperature=1.0 top_p=1.0
frequency_penalty=0 presence_penalty=0 tool_call_parser=qwen3_coder
while (($#)); do
    case $1 in
        -h|--help) usage; exit 0 ;;
        --model|--harness|--system-prompt|--gpu|--context-length|--max-tokens|--temperature|--top-p|--frequency-penalty|--presence-penalty|--tool-call-parser)
            (($# >= 2)) && [[ -n $2 ]] || die "Missing value for $1"
            flag=${1#--}
            printf -v "${flag//-/_}" '%s' "$2"
            shift 2 ;;
        *) die "Unknown option: $1" ;;
    esac
done
[[ $harness == raw || $harness == claude || $harness == codex ]] || die 'Select --harness raw, claude or codex'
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
[[ -n ${MODAL_TOKEN_ID:-} && -n ${MODAL_TOKEN_SECRET:-} ]] || die 'Set MODAL_TOKEN_ID and MODAL_TOKEN_SECRET'
[[ -t 0 && -t 1 ]] || die 'An interactive session needs a terminal'
if [[ $harness != raw ]]; then
    command -v "$harness" >/dev/null || die "Install the $harness CLI first"
fi
root=$(cd -- "$(dirname -- "$0")" && pwd)
overrides=$(printf '{"temperature":%s,"top_p":%s,"max_new_tokens":%s}' \
    "$temperature" "$top_p" "$max_tokens")
penalties=$(printf '{"frequency_penalty":%s,"presence_penalty":%s}' "$frequency_penalty" "$presence_penalty")
engine_args=("$model" --served-model-name session-model --host 0.0.0.0 --port 8000
    --max-num-seqs 8 --max-model-len "$context_length" --generation-config vllm --override-generation-config "$overrides")
if [[ $harness != raw ]]; then
    engine_args+=(--enable-auto-tool-choice --tool-call-parser "$tool_call_parser")
fi
if [[ $model == munekazu/Huihui-Qwen3.8-27B-abliterated-FP8 ]]; then
    engine_args+=(--reasoning-parser qwen3)
fi

owner='' client='' session_dir=''
cleanup() {
    local status=$?
    trap - EXIT
    trap '' INT TERM HUP
    if [[ -n $client ]]; then kill -TERM "$client" 2>/dev/null || :; fi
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
python3 "$root/worker.py" "$gpu" "$penalties" "${engine_args[@]}" \
    <"$session_dir/lifetime" >"$session_dir/readiness" &
owner=$!
exec 3>"$session_dir/lifetime" 4<"$session_dir/readiness"
# Open descriptors keep the pipes alive after their private paths are removed.
rm -rf -- "$session_dir" 3>&- 4<&-
session_dir=''
unset MODAL_TOKEN_ID MODAL_TOKEN_SECRET
if ! IFS= read -r url <&4 || ! IFS= read -r key <&4; then
    echo 'Modal worker stopped before readiness.' >&2
    exit 1
fi
exec 4<&-
[[ $url == https://* && -n $key ]] || die 'Invalid worker readiness response'

executable=$harness
if [[ $harness == raw ]]; then
    executable=python3
    export SESSION_INFERENCE_KEY="$key"
    args=("$root/raw_chat.py" "$url" "$max_tokens" "$system_prompt")
elif [[ $harness == claude ]]; then
    export ANTHROPIC_BASE_URL="$url" ANTHROPIC_AUTH_TOKEN="$key" ANTHROPIC_MODEL=session-model
    unset ANTHROPIC_API_KEY CLAUDE_CODE_USE_BEDROCK CLAUDE_CODE_USE_VERTEX CLAUDE_CODE_USE_FOUNDRY
    export ANTHROPIC_DEFAULT_OPUS_MODEL=session-model ANTHROPIC_DEFAULT_SONNET_MODEL=session-model
    export ANTHROPIC_DEFAULT_HAIKU_MODEL=session-model ANTHROPIC_DEFAULT_FABLE_MODEL=session-model
    export CLAUDE_CODE_MAX_OUTPUT_TOKENS="$max_tokens"
    args=(--model session-model)
    if [[ -n $system_prompt ]]; then args+=(--append-system-prompt "$system_prompt"); fi
else
    export SESSION_INFERENCE_KEY="$key"
    args=(--model session-model -c 'model_provider="model_on_tap"'
        -c 'model_providers.model_on_tap.name="Modal session"'
        -c "model_providers.model_on_tap.base_url=\"$url/v1\""
        -c 'model_providers.model_on_tap.env_key="SESSION_INFERENCE_KEY"'
        -c 'model_providers.model_on_tap.wire_api="responses"'
        -c "model_context_window=$context_length")
    if [[ -n $system_prompt ]]; then
        quoted=$(exec 3>&-; python3 -c 'import json,sys; print(json.dumps(sys.argv[1], ensure_ascii=False))' "$system_prompt")
        args+=(-c "developer_instructions=$quoted")
    fi
fi
# Keep the client on the terminal without inheriting the worker's lifetime writer.
"$executable" "${args[@]}" <&0 3>&- &
client=$!
status=0
wait "$client" || status=$?
client=''
exit "$status"
