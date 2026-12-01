FILESEXTRAPATHS:prepend := "${THISDIR}/files:"

# WiFi connection profiles contain credentials, so *.nmconnection files are
# gitignored (see README). Every profile present in files/ at parse time is
# installed; building without any profile is fine.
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

    # Install WiFi connection profiles (NetworkManager requires mode 0600)
    install -d ${D}${sysconfdir}/NetworkManager/system-connections
    for profile in ${NM_PROFILES}; do
        install -m 0600 ${UNPACKDIR}/$profile ${D}${sysconfdir}/NetworkManager/system-connections/$profile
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
}

FILES:${PN} += " \
    ${sysconfdir}/NetworkManager/system-connections \
    ${sysconfdir}/NetworkManager/conf.d/10-globally-managed-devices.conf \
    ${sysconfdir}/NetworkManager/conf.d/20-wifi.conf \
"
