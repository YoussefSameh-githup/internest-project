#!/usr/bin/env bash
# Owner-approved server hardening (audit 2026-12-05). Run on EC2 as the owner, from an open SSH session:
#   sudo bash /home/ubuntu/internest/deploy/aws/owner_hardening.sh
# Idempotent: re-running changes nothing that is already in place. Each step prints its rollback.
#   1. Daily `check_api_health` in the ubuntu crontab (04:15 UTC; alerts go to ADMIN_ALERT_EMAIL only).
#   2. sshd: X11Forwarding no, PermitRootLogin no (key-only login and MaxAuthTries 3 are already set).
#   3. ufw: deny incoming except SSH 22, HTTP 80, HTTPS 443. A safety timer disables ufw after 10 minutes
#      unless you confirm from a NEW SSH session, so a mistake cannot lock you out.
set -euo pipefail
[ "$(id -u)" -eq 0 ] || { echo "run with sudo"; exit 1; }
APP=/home/ubuntu/internest
BK=/home/ubuntu/backups
STAMP=$(date -u +%Y%m%d-%H%M%S)

echo "== 1. check_api_health cron"
LINE='15 4 * * * flock -n /home/ubuntu/logs/check_api_health.lock sh -c "cd /home/ubuntu/internest && venv/bin/python manage.py check_api_health" >> /home/ubuntu/logs/check_api_health.log 2>&1 # internest-founder'
if crontab -u ubuntu -l 2>/dev/null | grep -q "manage.py check_api_health"; then
  echo "   already scheduled"
else
  crontab -u ubuntu -l > "$BK/crontab-ubuntu-$STAMP.bak" 2>/dev/null || true
  { crontab -u ubuntu -l 2>/dev/null; echo "$LINE"; } | crontab -u ubuntu -
  echo "   added. Rollback: crontab -u ubuntu $BK/crontab-ubuntu-$STAMP.bak"
fi

echo "== 2. sshd"
F=/etc/ssh/sshd_config.d/10-internest-hardening.conf
if grep -q "^X11Forwarding no" "$F" && grep -q "^PermitRootLogin no" "$F"; then
  echo "   already set"
else
  cp -p "$F" "$BK/sshd-10-internest-hardening.conf.$STAMP.bak"
  printf '%s\n' "# 2026-12-05 audit (owner-approved): no X11 forwarding, no root login." "X11Forwarding no" "PermitRootLogin no" >> "$F"
  if sshd -t; then
    systemctl reload ssh
    echo "   applied. Rollback: cp $BK/sshd-10-internest-hardening.conf.$STAMP.bak $F && sshd -t && systemctl reload ssh"
  else
    cp -p "$BK/sshd-10-internest-hardening.conf.$STAMP.bak" "$F"
    echo "   sshd -t failed: restored the previous file, nothing changed"; exit 1
  fi
fi
sshd -T | grep -iE "^(x11forwarding|permitrootlogin|passwordauthentication|maxauthtries) "

echo "== 3. ufw"
ufw allow 22/tcp >/dev/null
ufw allow 80/tcp >/dev/null
ufw allow 443/tcp >/dev/null
if ufw status | grep -q "Status: active"; then
  echo "   already active"
else
  systemctl stop ufw-safety.timer 2>/dev/null || true
  systemd-run --quiet --on-active=600 --unit=ufw-safety /usr/sbin/ufw disable
  ufw --force enable
  echo "   enabled with a 10-minute safety timer."
  echo "   NOW open a NEW terminal: ssh ubuntu@<server> 'echo ok' and check https://internest.app/healthz/"
  echo "   If both work, keep the firewall:  sudo systemctl stop ufw-safety.timer"
  echo "   If not, do nothing: ufw disables itself in 10 minutes. Manual rollback any time: sudo ufw disable"
fi
ufw status verbose | sed -n 1,12p
