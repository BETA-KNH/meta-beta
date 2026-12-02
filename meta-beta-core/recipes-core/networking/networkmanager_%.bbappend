FILESEXTRAPATHS:prepend := "${THISDIR}/files:"

# WiFi connection profiles contain credentials, so *.nmconnection files are
# gitignored (see README). Every profile present in files/ at parse time is
# installed; building without any profile is fine.
#
# Baked-in profiles go to the read-only vendor directory so they are replaced
# by every OTA update. Profiles created at runtime (WiFi provisioning, nmtui)
# land in /etc/NetworkManager/system-connections, which is redirected to the
# persistent /data partition so they survive A/B slot switches.
BETA_NM_FILES := "${THISDIR}/files"
NM_PROFILES = "${@' '.join(sorted(f for f in os.listdir(d.getVar('BETA_NM_FILES')) if f.endswith('.nmconnection')))}"
SRC_URI += "${@' '.join('file://' + f for f in d.getVar('NM_PROFILES').split())}"

# Enable nmtui text interface and systemd integration
PACKAGECONFIG:append = " nmcli nmtui systemd"

do_install:append() {
    # Install globally managed devices config
    install -d ${D}${sysconfdir}/NetworkManager/conf.d
    cat > ${D}${sysconfdir}/NetworkManager/conf.d/10-globally-managed-devices.conf <<EOF2
[keyfile]
unmanaged-devices=none
EOF2

    # Baked-in WiFi profiles (NetworkManager requires mode 0600)
    install -d ${D}${nonarch_libdir}/NetworkManager/system-connections
    for profile in ${NM_PROFILES}; do
        install -m 0600 ${UNPACKDIR}/$profile ${D}${nonarch_libdir}/NetworkManager/system-connections/$profile
    done

    # Additional NetworkManager configuration for WiFi stability
    cat > ${D}${sysconfdir}/NetworkManager/conf.d/20-wifi.conf <<EOF2
[device]
wifi.scan-rand-mac-address=no

[connection]
wifi.powersave=2
# Default is 4 attempts, after which NetworkManager stops trying until the
# next manual activation. 0 = retry forever, which matters for a headless robot.
connection.autoconnect-retries=0
EOF2

    # Runtime-created profiles live on the persistent data partition.
    rm -rf ${D}${sysconfdir}/NetworkManager/system-connections
    install -d ${D}${nonarch_libdir}/tmpfiles.d
    cat > ${D}${nonarch_libdir}/tmpfiles.d/beta-networkmanager.conf <<EOF2
d /data/NetworkManager/system-connections 0700 root root -
L+ /etc/NetworkManager/system-connections - - - - /data/NetworkManager/system-connections
EOF2
}

FILES:${PN} += " \
    ${nonarch_libdir}/NetworkManager/system-connections \
    ${sysconfdir}/NetworkManager/conf.d/10-globally-managed-devices.conf \
    ${sysconfdir}/NetworkManager/conf.d/20-wifi.conf \
    ${nonarch_libdir}/tmpfiles.d/beta-networkmanager.conf \
"
