# Changelog

The release number lives in `VERSION`; it ends up in `/etc/os-release`,
`/etc/beta-release`, the RAUC bundle and the web panel. Raise it and add an
entry here before building a bundle you hand to a robot.

## 0.1.0 (unreleased, not yet run on hardware)

* Yocto 6.0 "wrynose" built with bitbake-setup.
* ROS 2 Lyrical Luth (LTS).
* Robot hotspot, WiFi provisioning, updates by upload or USB (`beta-netd`).
* Key-only SSH, unique hostname, new RAUC keyring (existing robots need a reflash).
* Health gate before a slot is marked good, hardware watchdog.
* Panel: system status and log download.
