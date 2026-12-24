#!/bin/sh
# Starts every VPinOS log empty at boot (vpinos-logs.service). The logs
# are for the session in front of you, not a history: nothing rotates
# or keeps them, and a log that grew without limit once filled a disk
# (616 GB of /var/log/vpinos-launch.log, see vpinos-log-cap). Each log
# is capped at vpinos-log-cap's limit within a boot, and cleared here
# at the next.
#
# Truncated in place rather than deleted: the same file, owner and
# mode, so the vpinos-owned files the menu and launcher append to stay
# appendable (a non-root process can't create a file in /var/log).
# Created here if missing, which also covers a log removed by hand.
# vpinos-wivrn.log too, though only VR writes it: an empty file costs
# nothing, and the server's unit bind-mounts it writable (ReadWritePaths)
# only if it exists.
for log in vpinos-launch vpinos-hyprland vpinos-menu vpinos-tables vpinos-wivrn; do
    f="/var/log/$log.log"
    : >"$f" || continue
    chown vpinos:vpinos "$f" 2>/dev/null || true
    chmod 0644 "$f"
done
