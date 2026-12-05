#!/usr/bin/env bash
# Owner-approved server hardening (audit 2026-12-05). Run on EC2 as the owner, from an open SSH session:
#   sudo bash /home/ubuntu/internest/deploy/aws/owner_hardening.sh
# Idempotent: re-running changes nothing that is already in place. Each step prints its rollback.
#   1. Daily `check_api_health` in the ubuntu crontab (04:15 UTC; alerts go to ADMIN_ALERT_EMAIL only).
#   2. sshd: X11Forwarding no, PermitRootLogin no (key-only login and MaxAuthTries 3 are already set).
#   3. ufw: deny incoming except SSH 22, HTTP 80, HTTPS 443. A safety timer disables ufw after 10 minutes
#      unless you confirm from a NEW SSH session, so a mistake cannot lock you out.
#
# Network assumptions (see README.md "Cloudflare"):
#   - Cloudflare-only access to 80/443 is enforced by nginx ($from_cloudflare guard -> 444, ssl_reject_handshake on the
#     catch-all), and optionally by the AWS security group via lock_sg_to_cloudflare.sh (not applied as of 2026-12-05).
#   - ufw here allows 22/80/443 from ANY source. It adds a host-level deny for every other port; it does NOT restrict
#     80/443 to Cloudflare and does not replace or loosen any security-group rule. Port 22 exposure is whatever the
#     security group allows.
set -euo pipefail

APP=/home/ubuntu/internest
LOGS=/home/ubuntu/logs
BK=/home/ubuntu/backups
SSHD_DROPIN=/etc/ssh/sshd_config.d/10-internest-hardening.conf
AUTH_KEYS=/home/ubuntu/.ssh/authorized_keys
STAMP=$(date -u +%Y%m%d-%H%M%S)
CRON_LINE='15 4 * * * flock -n /home/ubuntu/logs/check_api_health.lock sh -c "cd /home/ubuntu/internest && venv/bin/python manage.py check_api_health" >> /home/ubuntu/logs/check_api_health.log 2>&1 # internest-founder'
SSH_WANT=("x11forwarding no" "permitrootlogin no" "passwordauthentication no" "maxauthtries 3")

die() { echo "ABORT: $*" >&2; exit 1; }

# ---------------------------------------------------------------- preflight (changes nothing)
echo "== 0. preflight"
[ "$(id -u)" -eq 0 ] || die "run with sudo"
for cmd in crontab flock sshd systemctl systemd-run ufw install mktemp; do
  command -v "$cmd" >/dev/null || die "missing command: $cmd"
done
UFW_BIN=$(command -v ufw)
id ubuntu >/dev/null 2>&1 || die "user ubuntu not found"
[ -x "$APP/venv/bin/python" ] || die "$APP/venv/bin/python missing"
[ -f "$APP/internest_core/management/commands/check_api_health.py" ] || die "check_api_health command missing (deploy first)"
[ -d "$BK" ] || die "$BK missing"
[ -w "$BK" ] || die "$BK not writable"
[ -f "$SSHD_DROPIN" ] || die "$SSHD_DROPIN missing"
[ -s "$AUTH_KEYS" ] || die "$AUTH_KEYS empty or missing: refusing to touch SSH"
sshd -t || die "current sshd config does not validate: fix it before running this"
SSHD_EFF=$(sshd -T)
grep -qx "pubkeyauthentication yes" <<<"$SSHD_EFF" || die "pubkeyauthentication is not yes: refusing to touch SSH"
echo "   ok"

# ---------------------------------------------------------------- 1. cron
echo "== 1. check_api_health cron"
if [ ! -d "$LOGS" ]; then
  install -d -o ubuntu -g ubuntu -m 750 "$LOGS"
  echo "   created $LOGS (rollback: rmdir $LOGS)"
fi
su -s /bin/sh ubuntu -c "test -w '$LOGS'" || die "$LOGS is not writable by ubuntu (log + lock files live there)"
CURRENT_CRON=$(crontab -u ubuntu -l 2>/dev/null || true)
if grep -qF "manage.py check_api_health" <<<"$CURRENT_CRON"; then
  echo "   already scheduled"
else
  CRON_BAK="$BK/crontab-ubuntu-$STAMP.bak"
  printf '%s\n' "$CURRENT_CRON" > "$CRON_BAK"
  chmod 600 "$CRON_BAK"
  { if [ -n "$CURRENT_CRON" ]; then printf '%s\n' "$CURRENT_CRON"; fi; printf '%s\n' "$CRON_LINE"; } | crontab -u ubuntu -
  [ "$(crontab -u ubuntu -l | grep -cF 'manage.py check_api_health')" -eq 1 ] \
    || { crontab -u ubuntu "$CRON_BAK"; die "crontab check failed: previous crontab restored"; }
  echo "   added: $CRON_LINE"
  echo "   rollback: sudo crontab -u ubuntu $CRON_BAK"
fi

# ---------------------------------------------------------------- 2. sshd
echo "== 2. sshd"
ssh_ok() { local eff w; eff=$(sshd -T) || return 1; for w in "${SSH_WANT[@]}"; do grep -qx "$w" <<<"$eff" || return 1; done; }
if ssh_ok; then
  echo "   already set"
else
  SSH_BAK="$BK/sshd-10-internest-hardening.conf.$STAMP.bak"
  cp -p "$SSHD_DROPIN" "$SSH_BAK"
  restore_ssh() {
    cat "$SSH_BAK" > "$SSHD_DROPIN"
    if sshd -t; then echo "   restored $SSHD_DROPIN from $SSH_BAK (ssh not reloaded)"
    else echo "   WARNING: restored $SSHD_DROPIN but sshd -t still fails; do NOT reload ssh, keep this session open" >&2; fi
  }
  TMP=$(mktemp)
  # Replace (not duplicate) the two directives: sshd keeps the FIRST value it reads.
  grep -viE '^[[:space:]]*(X11Forwarding|PermitRootLogin)[[:space:]]' "$SSHD_DROPIN" > "$TMP" || true
  printf '%s\n' "# 2026-12-05 audit (owner-approved): no X11 forwarding, no root login." "X11Forwarding no" "PermitRootLogin no" >> "$TMP"
  cat "$TMP" > "$SSHD_DROPIN"   # keeps the file's owner and mode
  rm -f "$TMP"
  sshd -t || { restore_ssh; die "sshd -t failed: change reverted"; }
  ssh_ok || { sshd -T | grep -iE "^(x11forwarding|permitrootlogin|passwordauthentication|maxauthtries) "; restore_ssh
              die "effective sshd values are not ${SSH_WANT[*]}: change reverted"; }
  systemctl reload ssh.service
  echo "   applied (existing sessions stay open; key login for ubuntu unchanged)"
  echo "   rollback: sudo cp $SSH_BAK $SSHD_DROPIN && sudo sshd -t && sudo systemctl reload ssh.service"
fi
sshd -T | grep -iE "^(x11forwarding|permitrootlogin|passwordauthentication|maxauthtries|pubkeyauthentication) "

# ---------------------------------------------------------------- 3. ufw
echo "== 3. ufw"
if grep -q "Status: active" <<<"$(ufw status)"; then
  ufw allow 22/tcp >/dev/null; ufw allow 80/tcp >/dev/null; ufw allow 443/tcp >/dev/null
  echo "   already active (made sure 22/80/443 are allowed); timer not touched"
else
  # Arm the safety timer BEFORE enabling; refuse to enable if it is not armed.
  systemctl stop ufw-safety.timer ufw-safety.service 2>/dev/null || true
  systemctl reset-failed ufw-safety.timer ufw-safety.service 2>/dev/null || true
  ufw default deny incoming >/dev/null
  ufw default allow outgoing >/dev/null
  ufw allow 22/tcp >/dev/null; ufw allow 80/tcp >/dev/null; ufw allow 443/tcp >/dev/null
  systemd-run --quiet --unit=ufw-safety --on-active=600 --timer-property=AccuracySec=1s "$UFW_BIN" --force disable
  systemctl is-active --quiet ufw-safety.timer || die "safety timer not armed: ufw NOT enabled (rules added, inactive)"
  ufw --force enable
  echo "   enabled. Safety timer (runs '$UFW_BIN --force disable'):"
  systemctl list-timers ufw-safety.timer --no-pager | sed -n 1,2p
  echo "   VERIFY from a NEW terminal within 10 minutes:"
  echo "     ssh -i <key> ubuntu@<server> 'echo ok'      and      curl -s https://internest.app/healthz/"
  echo "   Both work -> keep the firewall:   sudo systemctl stop ufw-safety.timer"
  echo "   Anything wrong -> do nothing: ufw disables itself when the timer fires."
  echo "   Manual rollback any time:         sudo ufw disable"
fi
ufw status verbose | sed -n 1,14p
