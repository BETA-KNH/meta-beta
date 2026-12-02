# Key-only SSH (files/dropbear.default replaces oe-core's, which has "-w" =
# no root login at all) and host keys that survive A/B updates.
FILESEXTRAPATHS:prepend := "${THISDIR}/files:"

do_install:append() {
    # /etc lives in the rootfs slot, so a generated host key would be lost on
    # every RAUC update and clients would see "REMOTE HOST IDENTIFICATION HAS
    # CHANGED" (training people to ignore it). Keep host keys on /data.
    rm -rf ${D}${sysconfdir}/dropbear
    install -d ${D}${nonarch_libdir}/tmpfiles.d
    cat > ${D}${nonarch_libdir}/tmpfiles.d/beta-dropbear.conf <<EOF2
d /data/dropbear 0700 root root -
L+ /etc/dropbear - - - - /data/dropbear
EOF2
}

FILES:${PN} += "${nonarch_libdir}/tmpfiles.d/beta-dropbear.conf"
