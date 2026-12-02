SUMMARY = "Service that runs the deployed robot application"
DESCRIPTION = "The application itself is not part of the OS: beta-robot-sdk \
deploys releases to /home/beta-app and this unit runs the current one."
LICENSE = "MIT"
LIC_FILES_CHKSUM = "file://${COMMON_LICENSE_DIR}/MIT;md5=0835ade698e0bcf8506ecda2f7b4f302"

inherit allarch systemd

SRC_URI = "file://beta-app.service"
S = "${UNPACKDIR}"

SYSTEMD_SERVICE:${PN} = "beta-app.service"

do_install() {
    install -d ${D}${systemd_system_unitdir}
    install -m 0644 ${UNPACKDIR}/beta-app.service ${D}${systemd_system_unitdir}/
}

RDEPENDS:${PN} = "python3-modules"
