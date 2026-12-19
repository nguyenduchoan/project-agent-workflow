#!/bin/sh
# Distribution entry point for Coding Agent Workflow. Keep the caller's working directory.
set -eu

script_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd -P)
exec python3 -I -B "$script_dir/agile-software-delivery/scripts/init.py" "$@"
