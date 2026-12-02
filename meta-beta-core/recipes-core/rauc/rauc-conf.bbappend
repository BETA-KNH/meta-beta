FILESEXTRAPATHS:prepend := "${THISDIR}/files:"

# meta-rauc-raspberrypi uses the machine name; narrow it to the robot type so a
# bundle for another robot on the same board is refused.
do_install:append() {
    sed -i "s/^compatible=.*/compatible=${BETA_COMPATIBLE}/" ${D}${nonarch_libdir}/rauc/system.conf
    grep -qx "compatible=${BETA_COMPATIBLE}" ${D}${nonarch_libdir}/rauc/system.conf || bbfatal "could not set RAUC compatible"
}
