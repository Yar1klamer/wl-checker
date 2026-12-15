#!/bin/bash
# Обёртка прогона WL-чекера: один экземпляр (flock), чек -> пуш.
set -u
export PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
export LC_ALL=C.UTF-8

CHECKER_DIR="${WL_CHECKER_DIR:-/opt/wl-checker}"
STATE_DIR="${WL_STATE_DIR:-/var/lib/wl-sub}"
LOG_DIR="${WL_LOG_DIR:-/var/log/wl-checker}"

mkdir -p "$LOG_DIR" "$STATE_DIR"

exec 9>/run/wl-sub-checker.lock
if ! flock -n 9; then
    echo "[SKIP] предыдущий прогон ещё идёт (flock занят)"
    exit 0
fi

echo "===== $(date -Is) start ====="
python3 "$CHECKER_DIR/checker.py"
rc=$?
echo "[i] checker exit=$rc"

if [ "$rc" -ne 0 ]; then
    echo "[!] чекер упал, пуш не выполняется"
    exit "$rc"
fi

python3 "$CHECKER_DIR/push.py"
prc=$?
echo "[i] push exit=$prc"
echo "===== $(date -Is) done ====="
exit "$prc"
