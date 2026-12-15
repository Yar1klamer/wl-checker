#!/bin/bash
# Проверить контрольные суммы исходников.
set -euo pipefail
cd "$(dirname "$0")/.."
sha256sum -c scripts/CHECKSUMS.sha256
