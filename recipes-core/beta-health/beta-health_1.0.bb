SUMMARY = "Mark a RAUC slot good only after the robot proved reachable; watchdog"
LICENSE = "MIT"
LIC_FILES_CHKSUM = "file://${COMMON_LICENSE_DIR}/MIT;md5=0835ade698e0bcf8506ecda2f7b4f302"

inherit allarch systemd

SRC_URI = " \
    file://beta_health.py \
    file://beta-health.service \
    file://90-beta-watchdog.conf \
    file://90-beta-panic.conf \
"

S = "${UNPACKDIR}"

SYSTEMD_SERVICE:${PN} = "beta-health.service"

do_install() {
    install -d ${D}${sbindir}
    install -m 0755 ${UNPACKDIR}/beta_health.py ${D}${sbindir}/beta-health

    install -d ${D}${systemd_system_unitdir}
    install -m 0644 ${UNPACKDIR}/beta-health.service ${D}${systemd_system_unitdir}/

    install -d ${D}${nonarch_libdir}/systemd/system.conf.d
    install -m 0644 ${UNPACKDIR}/90-beta-watchdog.conf ${D}${nonarch_libdir}/systemd/system.conf.d/

    install -d ${D}${nonarch_libdir}/sysctl.d
    install -m 0644 ${UNPACKDIR}/90-beta-panic.conf ${D}${nonarch_libdir}/sysctl.d/
}

FILES:${PN} += " \
    ${nonarch_libdir}/systemd/system.conf.d \
    ${nonarch_libdir}/sysctl.d \
"

RDEPENDS:${PN} = "python3-modules networkmanager-nmcli beta-netd"
