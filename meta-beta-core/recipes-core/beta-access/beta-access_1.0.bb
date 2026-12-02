SUMMARY = "SSH key management and first-access provisioning for Beta robots"
DESCRIPTION = "Keeps root's authorized_keys in sync with the team keys of the \
image (rotated by OTA updates), removes revoked keys and imports per-device \
provisioning (hotspot password, SSH keys) from the boot partition or, for the \
hotspot password only, from a USB stick. See docs/access.md."
LICENSE = "MIT"
LIC_FILES_CHKSUM = "file://${COMMON_LICENSE_DIR}/MIT;md5=0835ade698e0bcf8506ecda2f7b4f302"

SRC_URI = " \
    file://beta_access.py \
    file://beta-access.service \
    file://beta-serial-getty \
    file://serial-login.conf \
    file://authorized_keys \
    file://revoked_keys \
"

S = "${UNPACKDIR}"

inherit allarch systemd

SYSTEMD_SERVICE:${PN} = "beta-access.service"
SYSTEMD_AUTO_ENABLE = "enable"

do_install() {
    install -d ${D}${sbindir}
    install -m 0755 ${UNPACKDIR}/beta_access.py ${D}${sbindir}/beta-access
    sed -i 's/^BASE_HOSTNAME = .*/BASE_HOSTNAME = "${BETA_HOSTNAME}"/' ${D}${sbindir}/beta-access

    install -d ${D}${datadir}/beta-access
    install -m 0644 ${UNPACKDIR}/authorized_keys ${D}${datadir}/beta-access/authorized_keys
    install -m 0644 ${UNPACKDIR}/revoked_keys ${D}${datadir}/beta-access/revoked_keys

    install -d ${D}${systemd_system_unitdir}
    install -m 0644 ${UNPACKDIR}/beta-access.service ${D}${systemd_system_unitdir}/

    install -m 0755 ${UNPACKDIR}/beta-serial-getty ${D}${sbindir}/
    install -d ${D}${systemd_system_unitdir}/serial-getty@.service.d
    install -m 0644 ${UNPACKDIR}/serial-login.conf ${D}${systemd_system_unitdir}/serial-getty@.service.d/50-beta.conf

    if ! grep -qE '^[[:space:]]*[^#[:space:]]' ${UNPACKDIR}/authorized_keys; then
        bbwarn "beta-access: files/authorized_keys has no keys. Robots running this image accept SSH only with keys provisioned per device (docs/access.md)."
    fi
}

FILES:${PN} += "${datadir}/beta-access ${systemd_system_unitdir}/serial-getty@.service.d"

RDEPENDS:${PN} = "python3-modules util-linux-agetty"
