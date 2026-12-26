#!/bin/sh
# Install timers only after a complete, independently staged application release.
set -eu
if [ "$(id -u)" -ne 0 ]; then
    echo "Run as root on the provisioned Linux host." >&2
    exit 1
fi
cd "$(dirname "$0")/../.."
if [ "$(pwd -P)" != "$(cd /opt/quantbet && pwd -P)" ]; then
    echo "Stage the reviewed checkout at /opt/quantbet first." >&2
    exit 1
fi
id quantbet >/dev/null
for path in /var/lib/quantdata/var/quantdata.sqlite /etc/quantbet/source.sql /var/lib/quantbet-feed /var/lib/quantbet/scores; do
    if [ ! -r "$path" ]; then
        echo "Missing required feed or service path $path" >&2
        exit 1
    fi
done
/usr/bin/python3 -B -m quantbet.release
cd deploy/azure
cmp source.sql /etc/quantbet/source.sql
install -o root -g root -m 0644 quantbet-paper.service quantbet-paper.timer \
    quantbet-results.service quantbet-results.timer quantbet-learn.service quantbet-learn.timer /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now quantbet-results.timer quantbet-paper.timer quantbet-learn.timer
