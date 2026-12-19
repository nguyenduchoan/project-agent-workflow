#!/bin/sh
# Distribution entry point for Agile Agent Workflow. Keep the caller's working directory.
set -eu

script_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd -P)
exec python3 -I -B "$script_dir/plugins/agile-agent-workflow/skills/agile-agent-workflow/scripts/init.py" "$@"
