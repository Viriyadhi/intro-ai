#!/bin/bash
set -euo pipefail

repo_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$repo_dir"
python="$repo_dir/.venv/bin/python"
if [[ ! -x "$python" ]]; then
    printf 'Set up the project virtual environment using README.md first.\n' >&2
    exit 1
fi

export LMSTUDIO_MODEL="${LMSTUDIO_MODEL:-qwen/qwen3.5-9b}"

printf '%s\n' '1. Full demo (iClass and sample PDF)' '2. Sample PDF only'
read -r -p 'Choose 1 or 2 [1]: ' choice
case "${choice:-1}" in
    1)
        watcher_dir="$(mktemp -d "${TMPDIR:-/tmp}/intro-ai-demo.XXXXXXXX")"
        trap 'rm -rf -- "$watcher_dir"' EXIT
        printf '\nChecking iClass with a fresh demo history.\n'
        (cd "$watcher_dir" && "$python" "$repo_dir/watch.py" --live --once)
        printf '\nChoose a real assignment to plan and review.\n'
        "$python" main.py --iclass
        ;;
    2) ;;
    *)
        printf 'Choose 1 or 2.\n' >&2
        exit 2
        ;;
esac

printf '\nRunning the sample PDF demo.\n'
output_dir="$repo_dir/artifacts/m4-demo"
"$python" main.py --lm-studio --output-dir "$output_dir"
open "$output_dir/demo-001.pdf"
