#!/usr/bin/env bash
set -euo pipefail
root=$(cd "$(dirname "$0")/.." && pwd)
launcher=("${TEST_BASH:-bash}" "$root/run.sh")
check_invalid() {
    local expected=$1 message status=0
    shift
    message=$("${launcher[@]}" "$@" 2>&1) || status=$?
    [[ $status == 2 && $message == *"$expected"* ]]
}
unset MODAL_TOKEN_ID MODAL_TOKEN_SECRET
check_invalid 'Remove --harness' --model org/model --harness raw
check_invalid 'outside allowed range' --model org/model --temperature 3
check_invalid 'Supply Modal token' --model org/model
check_invalid 'Missing value' --model org/model --modal-token-secret
echo 'Launcher validation passed.'
