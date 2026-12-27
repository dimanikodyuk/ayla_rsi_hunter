#!/usr/bin/env bash
set -euo pipefail
if [[ "$(id -u)" == 0 ]]; then
  echo "Запустіть цей скрипт від звичайного користувача, не sudo; sudo буде запитано для systemd."
  exit 1
fi
cd "$(dirname "$0")"
ROOT="$(pwd -P)"
PY="$(command -v python3)"
USER_NAME="$(id -un)"
if [[ "$ROOT" == *'"'* || "$PY" == *'"'* ]]; then echo "Шлях не повинен містити подвійні лапки"; exit 1; fi
tmp="$(mktemp)"
trap 'rm -f "$tmp"' EXIT
cat > "$tmp" <<EOF
[Unit]
Description=Ayla RSI Hunter (paper trading)
Wants=network-online.target
After=network-online.target

[Service]
Type=simple
User=$USER_NAME
WorkingDirectory="$ROOT"
ExecStart="$PY" "$ROOT/app.py"
Restart=on-failure
RestartSec=15
TimeoutStopSec=50
Environment=PYTHONUNBUFFERED=1

[Install]
WantedBy=multi-user.target
EOF
echo "Буде встановлено ayla-rsi-hunter.service для $USER_NAME у $ROOT. Реальні ордери неможливі."
read -r -p "Продовжити? [y/N] " answer
[[ "$answer" == y || "$answer" == Y ]] || exit 0
sudo install -m 644 "$tmp" /etc/systemd/system/ayla-rsi-hunter.service
sudo systemctl daemon-reload
sudo systemctl enable --now ayla-rsi-hunter.service
sudo systemctl status ayla-rsi-hunter.service --no-pager
