#!/bin/bash
# Claude Code Starter — Migration payload
# Version: 6.4.1
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd -P)"
source "$SCRIPT_DIR/lib/install_common.sh"
project_install migrate "$@"
