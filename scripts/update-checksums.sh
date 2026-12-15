#!/bin/bash
# Пересчитать контрольные суммы исходников.
set -euo pipefail
cd "$(dirname "$0")/.."
sha256sum wl_checker/*.py checker/*.py checker/run.sh receiver/*.py systemd/* > scripts/CHECKSUMS.sha256
echo "written scripts/CHECKSUMS.sha256"
