#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
TARGET_DIR="${OMNIBAR_WORKFLOW_DIR:-$HOME/Library/Application Support/OmniBar/workflows/chrome}"

mkdir -p "$TARGET_DIR"
cp "$SCRIPT_DIR/workflow.json" "$TARGET_DIR/workflow.json"
cp "$SCRIPT_DIR/chrome.py" "$TARGET_DIR/chrome.py"
chmod +x "$TARGET_DIR/chrome.py"

echo "Installed Google Chrome workflow to: $TARGET_DIR"
echo "Reload workflows in OmniBar Settings -> Extensions (or restart OmniBar)."
