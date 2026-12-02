DESCRIPTION = "OTA update packages for Beta OS"
LICENSE = "MIT"

inherit packagegroup

# rauc, rauc-conf, rauc-service and rauc-mark-good come in through the "rauc"
# distro feature. The grow service enlarges the (last) home partition to the
# whole disk on first boot; uploaded update bundles are staged there.
RDEPENDS:${PN} = "\
    rauc-grow-data-part \
    beta-health \
    beta-app \
"
