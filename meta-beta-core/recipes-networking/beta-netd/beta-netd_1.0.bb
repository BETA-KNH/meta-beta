SUMMARY = "Beta robot network daemon: hotspot, WiFi provisioning and update upload"
DESCRIPTION = "Raises a per-device WPA2 hotspot when no known WiFi network is \
available (or on demand), offers a small web UI to add WiFi networks and upload \
signed RAUC bundles, and installs bundles from USB sticks. See \
docs/spec-network-and-updates.md."
LICENSE = "MIT"
LIC_FILES_CHKSUM = "file://${COMMON_LICENSE_DIR}/MIT;md5=0835ade698e0bcf8506ecda2f7b4f302"

# Hotspot password: normally provisioned per robot (tools/beta-credentials
# provision -> /data/beta-netd/hotspot-psk, see docs/access.md). Otherwise it is
# derived from the serial and a salt: files/ap-salt (gitignored, legacy, NOT
# recommended: it ends up in every image, bundle and package feed and unlocks
# every robot's hotspot) or a random per-device secret created on first boot.
BETA_NETD_FILES := "${THISDIR}/files"

SRC_URI = " \
    file://beta_netd.py \
    file://index.html \
    file://beta-netd.conf \
    file://beta-netd.service \
    file://beta-usb-update \
    file://beta-usb-update@.service \
    file://90-beta-usb-update.rules \
    ${@'file://ap-salt' if os.path.exists(d.getVar('BETA_NETD_FILES') + '/ap-salt') else ''} \
"

S = "${UNPACKDIR}"

inherit allarch systemd

SYSTEMD_SERVICE:${PN} = "beta-netd.service"
SYSTEMD_AUTO_ENABLE = "enable"

do_install() {
    # Friendly name for clients of the hotspot (NM's shared-mode dnsmasq answers it)
    install -d ${D}${sysconfdir}/NetworkManager/dnsmasq-shared.d
    echo "address=/beta.lan/10.42.0.1" > ${D}${sysconfdir}/NetworkManager/dnsmasq-shared.d/beta.conf

    install -d ${D}${sbindir}
    install -m 0755 ${UNPACKDIR}/beta_netd.py ${D}${sbindir}/beta-netd

    install -d ${D}${datadir}/beta-netd
    install -m 0644 ${UNPACKDIR}/index.html ${D}${datadir}/beta-netd/index.html

    install -d ${D}${sysconfdir}/beta-netd
    install -m 0644 ${UNPACKDIR}/beta-netd.conf ${D}${sysconfdir}/beta-netd.conf
    # hotspot SSID prefix follows the robot's hostname (BETA_HOSTNAME)
    printf '\nssid_prefix = %s\n' "${BETA_HOSTNAME}" >> ${D}${sysconfdir}/beta-netd.conf
    if [ -f ${UNPACKDIR}/ap-salt ]; then
        install -m 0600 ${UNPACKDIR}/ap-salt ${D}${sysconfdir}/beta-netd/salt
    else
        bbnote "beta-netd: no files/ap-salt, hotspot secret is generated per device on first boot"
    fi

    install -d ${D}${systemd_system_unitdir}
    install -m 0644 ${UNPACKDIR}/beta-netd.service ${D}${systemd_system_unitdir}/
    install -m 0644 ${UNPACKDIR}/beta-usb-update@.service ${D}${systemd_system_unitdir}/

    install -d ${D}${libexecdir}
    install -m 0755 ${UNPACKDIR}/beta-usb-update ${D}${libexecdir}/beta-usb-update

    install -d ${D}${nonarch_base_libdir}/udev/rules.d
    install -m 0644 ${UNPACKDIR}/90-beta-usb-update.rules ${D}${nonarch_base_libdir}/udev/rules.d/

    # Uploaded bundles are staged on /home (grown to the whole disk on first boot).
    install -d ${D}${nonarch_libdir}/tmpfiles.d
    echo 'd /home/.beta-update 0700 root root -' > ${D}${nonarch_libdir}/tmpfiles.d/beta-netd.conf
}

FILES:${PN} += " \
    ${datadir}/beta-netd \
    ${sysconfdir}/NetworkManager/dnsmasq-shared.d/beta.conf \
    ${systemd_system_unitdir}/beta-usb-update@.service \
    ${libexecdir}/beta-usb-update \
    ${nonarch_base_libdir}/udev/rules.d/90-beta-usb-update.rules \
    ${nonarch_libdir}/tmpfiles.d/beta-netd.conf \
"
CONFFILES:${PN} = "${sysconfdir}/beta-netd.conf"

RDEPENDS:${PN} = " \
    dnsmasq \
    python3-modules \
    networkmanager \
    networkmanager-nmcli \
    iw \
    iproute2 \
    wireless-regdb-static \
    rauc \
    beta-access \
    util-linux-flock \
    util-linux-mount \
"
