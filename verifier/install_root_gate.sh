#!/bin/sh
# Root gate for the verifier OCR worker setup. PREREQUISITE ARTIFACT ONLY:
# this script is reviewed, not executed with sudo during development.
# It must be run by root on the target host before installing system
# packages (tesseract). It changes nothing itself.
set -eu
if [ "$(id -u)" -ne 0 ]; then
    echo "install_root_gate: refusing to run as non-root (uid=$(id -u))" >&2
    exit 1
fi
for cmd in tesseract python3; do
    if ! command -v "$cmd" >/dev/null 2>&1; then
        echo "install_root_gate: missing prerequisite: $cmd" >&2
        exit 1
    fi
done
tesseract --version | head -n 1
echo "install_root_gate: prerequisites present; no system changes made"
