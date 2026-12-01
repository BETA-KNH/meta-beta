FILESEXTRAPATHS:prepend := "${THISDIR}/files:"

# BOOTDELAY is not a recipe variable; U-Boot options are applied via a
# Kconfig fragment. -2 = boot immediately and do not allow interrupting autoboot.
SRC_URI += "file://bootdelay.cfg"
