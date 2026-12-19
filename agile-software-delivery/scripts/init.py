#!/usr/bin/env python3
"""Keep the pre-2.0 source checkout command working. Installed copies stay independent."""

import os
from pathlib import Path
import sys

if __name__ == "__main__":
    directory = Path(__file__).resolve().parents[2] / "plugins/agile-agent-workflow/skills/agile-agent-workflow/scripts"
    os.execv(sys.executable, [sys.executable, "-I", "-B", str(directory / Path(__file__).name), *sys.argv[1:]])
