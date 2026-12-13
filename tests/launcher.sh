#!/usr/bin/env bash
set -euo pipefail
root=$(cd "$(dirname "$0")/.." && pwd)
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
export PATH="$tmp:$PATH" record="$tmp/record" launcher="$root/run.sh"
trap 'printf "Launcher test failed at line %s\n" "$LINENO" >&2; if [[ -f $record.output ]]; then cat "$record.output" >&2; fi' ERR
export MODAL_TOKEN_ID=id MODAL_TOKEN_SECRET=secret
if [[ -n ${TEST_BASH:-} ]]; then ln -s "$TEST_BASH" "$tmp/bash"; fi
cat > "$tmp/python3" <<'STUB'
#!/usr/bin/env bash
set -eu
if [[ $1 == */raw_chat.py ]]; then
    [[ -z ${MODAL_TOKEN_ID+x} && -z ${MODAL_TOKEN_SECRET+x} && $SESSION_INFERENCE_KEY == session-key ]]
fi
if [[ $1 != */worker.py ]]; then exec /usr/bin/python3 "$@"; fi
[[ $MODAL_TOKEN_ID == id && $MODAL_TOKEN_SECRET == secret ]]
printf '%s\n' "$@" > "$record.worker"
[[ ${scenario:-} != startup ]] || exit 3
trap 'echo closed >> "$record"' EXIT
trap 'exit 0' TERM
printf '%s\n' https://example.test session-key
while IFS= read -r unused; do :; done
STUB
cat > "$tmp/claude" <<'STUB'
#!/usr/bin/env bash
set -eu
[[ -t 0 && -t 1 && -z ${MODAL_TOKEN_ID+x} && -z ${MODAL_TOKEN_SECRET+x} ]]
case "${0##*/}" in
    claude) [[ $ANTHROPIC_AUTH_TOKEN == session-key && $ANTHROPIC_BASE_URL == https://example.test ]] ;;
    codex) [[ $SESSION_INFERENCE_KEY == session-key ]] ;;
esac
printf '%s\n' "$@" > "$record.client"
if [[ ${scenario:-} == interrupt ]]; then kill -TERM "$PPID"; sleep 1; fi
exit "${client_status:-0}"
STUB
chmod +x "$tmp/python3" "$tmp/claude"
ln -s claude "$tmp/codex"
cd "$tmp"
for mode in '' '--harness raw'; do
    export mode
    printf '/exit\n' | script -qec '"$launcher" --model org/model $mode' /dev/null > "$record.output"
    grep -q 'Direct chat' "$record.output"
    grep -q closed "$record"
    if grep -Eq 'session-key|secret' "$record.output" || grep -q -- '--tool-call-parser' "$record.worker"; then exit 1; fi
    : > "$record"
done
for harness in claude codex; do
    export harness
    script -qec '"$launcher" --harness "$harness" --model org/model --temperature 0.4 --presence-penalty 1 --system-prompt "two words"' /dev/null
    grep -q 'closed' "$record"
    grep -q '"temperature":0.4' "$record.worker"
    grep -q '"presence_penalty":1' "$record.worker"
    grep -q 'two words' "$record.client"
    grep -q 'session-model' "$record.client"
    if [[ $harness == codex ]]; then grep -q 'https://example.test/v1' "$record.client"; fi
    : > "$record"
done
check_exit() {
    local expected=$1 status=0
    shift
    "$@" || status=$?
    [[ $status -eq $expected ]] || { echo "Expected $expected, got $status" >&2; exit 1; }
}
cmd='"$launcher" --harness codex --model org/model'
check_exit 9 env client_status=9 script -qec "$cmd" /dev/null
check_exit 1 env scenario=startup script -qec "$cmd" /dev/null
check_exit 143 env scenario=interrupt script -qec "$cmd" /dev/null
grep -q closed "$record"
check_exit 2 "$launcher" --harness unknown --model org/model
check_exit 2 "$launcher" --harness claude --model org/model --temperature nan
check_exit 2 env -u MODAL_TOKEN_SECRET "$launcher" --harness codex --model org/model
echo 'Launcher tests passed.'
