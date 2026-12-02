FILESEXTRAPATHS:prepend := "${THISDIR}/files:"

# Workaround for a Compute Module 5 hanging in U-Boot's autoboot countdown when
# no serial console is attached. BOOTDELAY is not a recipe variable; U-Boot options are applied via a
# Kconfig fragment. -2 = boot immediately and do not allow interrupting autoboot.
SRC_URI:append:raspberrypi5 = " file://bootdelay.cfg"
