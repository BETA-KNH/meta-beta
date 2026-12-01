SUMMARY = "Beta robot network daemon: hotspot, WiFi provisioning and update upload"
DESCRIPTION = "Raises a per-device WPA2 hotspot when no known WiFi network is \
available (or on demand), offers a small web UI to add WiFi networks and upload \
signed RAUC bundles, and installs bundles from USB sticks. See \
docs/spec-network-and-updates.md."
LICENSE = "MIT"
LIC_FILES_CHKSUM = "file://${COMMON_LICENSE_DIR}/MIT;md5=0835ade698e0bcf8506ecda2f7b4f302"

# files/ap-salt is gitignored: a private, per-product secret that makes the
# per-device hotspot passwords unguessable. Without it a public default is used.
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
    install -d ${D}${sbindir}
    install -m 0755 ${UNPACKDIR}/beta_netd.py ${D}${sbindir}/beta-netd

    install -d ${D}${datadir}/beta-netd
    install -m 0644 ${UNPACKDIR}/index.html ${D}${datadir}/beta-netd/index.html

    install -d ${D}${sysconfdir}/beta-netd
    install -m 0644 ${UNPACKDIR}/beta-netd.conf ${D}${sysconfdir}/beta-netd.conf
    if [ -f ${UNPACKDIR}/ap-salt ]; then
        install -m 0600 ${UNPACKDIR}/ap-salt ${D}${sysconfdir}/beta-netd/salt
    else
        bbwarn "beta-netd: files/ap-salt missing, hotspot passwords derive from a PUBLIC default salt"
    fi

    install -d ${D}${systemd_system_unitdir}
    install -m 0644 ${UNPACKDIR}/beta-netd.service ${D}${systemd_system_unitdir}/
    install -m 0644 ${UNPACKDIR}/beta-usb-update@.service ${D}${systemd_system_unitdir}/

    install -d ${D}${libexecdir}
    install -m 0755 ${UNPACKDIR}/beta-usb-update ${D}${libexecdir}/beta-usb-update

    install -d ${D}${nonarch_base_libdir}/udev/rules.d
    install -m 0644 ${UNPACKDIR}/90-beta-usb-update.rules ${D}${nonarch_base_libdir}/udev/rules.d/

    # Uploaded bundles live on the persistent data partition.
    install -d ${D}${nonarch_libdir}/tmpfiles.d
    echo 'd /data/beta-update 0700 root root -' > ${D}${nonarch_libdir}/tmpfiles.d/beta-netd.conf
}

FILES:${PN} += " \
    ${datadir}/beta-netd \
    ${libexecdir}/beta-usb-update \
    ${nonarch_base_libdir}/udev/rules.d/90-beta-usb-update.rules \
    ${nonarch_libdir}/tmpfiles.d/beta-netd.conf \
"
CONFFILES:${PN} = "${sysconfdir}/beta-netd.conf"

RDEPENDS:${PN} = " \
    python3-modules \
    networkmanager \
    networkmanager-nmcli \
    iw \
    iproute2 \
    wireless-regdb-static \
    rauc \
    util-linux-flock \
    util-linux-mount \
"
