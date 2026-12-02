# Boot health gate and watchdog

`rauc-mark-good` (meta-rauc) runs after `boot-complete.target`.
`beta-health.service` is required by that target, so a slot is marked good only
after the robot proved reachable.

| Situation | Behaviour |
|---|---|
| New flash or update, all checks pass (and still pass 20 s later) | `/var/lib/beta-health/verified` is written, slot marked good |
| New image, checks fail for 150 s | reboot; after 3 attempts U-Boot falls back to the other slot |
| Both slots unproven and failing | stops rebooting after 6 failed boots, stays up for debugging |
| Image that already passed once | never blocked or rolled back |

Checks: NetworkManager, `dropbear.socket`, `beta-netd`, the panel answering on
loopback, `wlan0` present. Run them by hand with `beta-health check`; logs with
`journalctl -u beta-health`. `touch /data/beta-health/disable` turns the gate off.

Watchdog: systemd feeds the hardware watchdog (15 s); a kernel panic reboots
after 10 s. A kernel that hangs before systemd starts is not covered.

## Testing on hardware

1. Install a good bundle: `rauc status` shows the new slot `good`.
2. Install a deliberately broken bundle (for example with `beta-netd.service`
   masked): expect 3 reboots and a return to the previous slot.
3. `echo c > /proc/sysrq-trigger`: the board reboots by itself.
