#!/bin/bash
# picadmin installer for a Picade running RetroPie.
# Run from the project folder as the RetroPie user:   sudo bash install.sh
# Options:
#   --no-password   skip the admin password prompt (set it later with sudo picadmin-passwd)
#   --no-ssh-lock   leave SSH password login on
# A Picade set up with pi-marquee or piz-marquee (--display=picade) moves across: its config,
# password and tokens come with it, and its old services are removed.
set -euo pipefail

APP=/opt/picadmin
OLD=/opt/pi-marquee
SRC="$(cd "$(dirname "$0")" && pwd)"
ASK_PASSWORD=1
LOCK_SSH=1

for arg in "$@"; do
  case "$arg" in
    --no-password) ASK_PASSWORD=0 ;;
    --no-ssh-lock) LOCK_SSH=0 ;;
    *) echo "Unknown option: $arg"; exit 2 ;;
  esac
done

[ "$(id -u)" -eq 0 ] || { echo "Run with sudo: sudo bash install.sh"; exit 1; }
USER_NAME="${SUDO_USER:-}"
[ -n "$USER_NAME" ] && [ "$USER_NAME" != root ] || { echo "Run as your normal user with sudo, not as root."; exit 1; }
USER_HOME=$(getent passwd "$USER_NAME" | cut -d: -f6)

step() { printf '\n\033[1;33m==> %s\033[0m\n' "$*"; }

step "Installing packages (python, ALSA tools)"
export DEBIAN_FRONTEND=noninteractive
apt-get update -q
apt-get install -y -q --no-install-recommends \
  python3 python3-flask python3-waitress python3-yaml alsa-utils curl git rsync ca-certificates

step "Copying the app to $APP"
mkdir -p "$APP"
if [ "$SRC" != "$APP" ]; then
  rsync -a --delete --exclude config/ "$SRC"/ "$APP"/
fi

if [ -f /etc/default/pi-marquee ] && grep -q '^MARQUEE_DEVICE=picade' /etc/default/pi-marquee; then
  step "Moving the pi-marquee Picade install to picadmin"
  systemctl disable --now pi-marquee-web 2>/dev/null || true
  if [ -d "$OLD/config" ] && [ ! -d "$APP/config" ]; then
    cp -a "$OLD/config" "$APP/config"
    rm -f "$APP/config/settings.yaml" "$APP/config/sources.yaml"
  fi
  [ -f /etc/default/picadmin ] || install -m 0644 "$APP/system/default-picadmin" /etc/default/picadmin
  grep -E '^PICADE_' /etc/default/pi-marquee >> /etc/default/picadmin || true
  [ -f /etc/ssh/sshd_config.d/10-pi-marquee.conf ] && \
    mv /etc/ssh/sshd_config.d/10-pi-marquee.conf /etc/ssh/sshd_config.d/10-picadmin.conf
  rm -f /etc/systemd/system/pi-marquee-web.service /etc/default/pi-marquee /etc/sudoers.d/pi-marquee \
    /etc/systemd/journald.conf.d/pi-marquee.conf /usr/local/sbin/pi-marquee-maint \
    /usr/local/bin/pi-marquee-passwd /usr/local/bin/pi-marquee-token
  [ -d "$OLD" ] && mv "$OLD" "$OLD.old"
  systemctl daemon-reload
  echo "Moved. The old files are in $OLD.old: delete them once picadmin works."
fi

mkdir -p "$APP/config"
chown -R "$USER_NAME:$USER_NAME" "$APP"
chmod 700 "$APP/config"

step "Installing the service, helper and permissions"
install -m 0755 -o root -g root "$APP/bin/picadmin-maint" /usr/local/sbin/picadmin-maint
install -m 0755 -o root -g root "$APP/bin/picadmin-passwd" /usr/local/bin/picadmin-passwd
install -m 0755 -o root -g root "$APP/bin/picadmin-token" /usr/local/bin/picadmin-token
install -m 0755 -o root -g root "$APP/bin/picade-setup" /usr/local/sbin/picade-setup
[ -f /etc/default/picadmin ] || install -m 0644 "$APP/system/default-picadmin" /etc/default/picadmin
mkdir -p /etc/systemd/journald.conf.d
install -m 0644 "$APP/system/journald-picadmin.conf" /etc/systemd/journald.conf.d/picadmin.conf
sed "s/__USER__/$USER_NAME/g" "$APP/system/picadmin.service" > /etc/systemd/system/picadmin.service
SUDOERS=/etc/sudoers.d/picadmin
echo "$USER_NAME ALL=(root) NOPASSWD: /usr/local/sbin/picadmin-maint" > "$SUDOERS.tmp"
chmod 0440 "$SUDOERS.tmp"
visudo -cf "$SUDOERS.tmp" >/dev/null && mv "$SUDOERS.tmp" "$SUDOERS"

step "Sound, saves folder and EmulationStation volume"
usermod -aG audio "$USER_NAME"
/usr/local/sbin/picade-setup "$USER_NAME" || echo "Picade setup didn't finish; run it again later: sudo picade-setup $USER_NAME"

if [ "$LOCK_SSH" = 1 ]; then
  step "Locking SSH to key-only login"
  if [ -s "$USER_HOME/.ssh/authorized_keys" ]; then
    install -m 0644 "$APP/system/sshd-picadmin.conf" /etc/ssh/sshd_config.d/10-picadmin.conf
    sshd -t && systemctl reload ssh
    echo "Password logins over SSH are now off."
  else
    echo "WARNING: $USER_HOME/.ssh/authorized_keys is empty, so SSH passwords stay ON."
    echo "Copy your key first (ssh-copy-id), then re-run this script."
  fi
fi

if [ "$ASK_PASSWORD" = 1 ] && [ ! -f "$APP/config/.admin_password" ] && [ -t 0 ]; then
  step "Admin page password (user: admin)"
  PICADMIN_CONFIG="$APP/config" /usr/local/bin/picadmin-passwd || echo "Skipped; run: sudo picadmin-passwd"
fi

step "Starting picadmin"
systemctl daemon-reload
systemctl restart systemd-journald || true
systemctl enable picadmin >/dev/null
systemctl restart picadmin

IP=$(hostname -I | awk '{print $1}')
cat <<EOM

  picadmin is installed.
  Admin page:  http://$IP:8080/admin   (or http://$(hostname).local:8080/admin)
  Logs:        journalctl -u picadmin -f
  Backups:     set PICADE_PIBACKUP_URL in /etc/default/picadmin to back up before each update

EOM
