#!/bin/sh
# Checks the site's settings before nginx starts, and writes its two address lists as nginx lines. A wrong setting
# stops the gateway here, with a sentence, instead of starting something that protects nothing.
set -eu

fail() {
  echo "netra-gateway: $1" >&2
  exit 1
}

case "${SITE:-}" in
  "") fail "SITE is empty. Give the site a short name, for example my-shop (see sites/example.env)." ;;
  *[!a-z0-9-]*) fail "SITE may hold only small letters, digits and dashes, not: $SITE" ;;
esac

case "${SITE_ADDRESS:-}" in
  http://?* | https://?*) ;;
  *) fail "SITE_ADDRESS must be where the site itself runs, starting with http:// or https://" ;;
esac
case "${SITE_ADDRESS#*://}" in
  *[!A-Za-z0-9.:_-]*) fail "SITE_ADDRESS takes a name and a port only, with nothing after it, not: $SITE_ADDRESS" ;;
esac

echo "$SLOW_RATE" | grep -Eq '^[1-9][0-9]*r/[sm]$' || fail "SLOW_RATE must look like 30r/m or 2r/s, not: $SLOW_RATE"
echo "$NETRA_EVERY" | grep -Eq '^[1-9][0-9]*s$' || fail "NETRA_EVERY must look like 2s, not: $NETRA_EVERY"
echo "$LOG_MAX_MB" | grep -Eq '^[1-9][0-9]*$' || fail "LOG_MAX_MB must be a whole number, not: $LOG_MAX_MB"

# "203.0.113.7, 198.51.100.0/24" -> one address per line
addresses() {
  for a in $(echo "$2" | tr ',' ' '); do
    case "$a" in
      *[!0-9a-fA-F.:/]*) fail "$1 takes addresses like 203.0.113.7 or 203.0.113.0/24, not: $a" ;;
    esac
    echo "$a"
  done
}
never=$(addresses NEVER_TOUCH "$NEVER_TOUCH")
trusted=$(addresses TRUSTED_PROXIES "$TRUSTED_PROXIES")

# Docker's own address, read from this container's routes, is never touched either. Docker Desktop (Windows, Mac)
# gives it to every visitor from outside, so one block would stop everybody.
route=$(awk '$2 == "00000000" { print $3; exit }' /proc/net/route | sed 's/\(..\)\(..\)\(..\)\(..\)/0x\4 0x\3 0x\2 0x\1/')
if [ -n "$route" ]; then never="$never $(printf '%d.%d.%d.%d' $route)"; fi

mkdir -p /etc/nginx/netra
for a in $never; do echo "$a 1;"; done > /etc/nginx/netra/never-touch.conf
for a in $trusted; do echo "set_real_ip_from $a;"; done > /etc/nginx/netra/trusted-proxies.conf

# The request log stays small: over LOG_MAX_MB it is set aside (one old file is kept) and nginx starts a new one.
mkdir -p /var/log/netra
(
  log=/var/log/netra/netra-$SITE.json
  while sleep 30; do
    size=$(stat -c %s "$log" 2>/dev/null || echo 0)
    if [ "$size" -gt $((LOG_MAX_MB * 1048576)) ]; then mv "$log" "$log.1" && nginx -s reopen; fi
  done
) &

echo "netra-gateway: in front of $SITE_ADDRESS as \"$SITE\"; sign-ins at ${SIGN_IN_PATH:-(none set)}; asks ${NETRA_URL:-nobody (NETRA_URL is empty: it only passes requests on)}"
