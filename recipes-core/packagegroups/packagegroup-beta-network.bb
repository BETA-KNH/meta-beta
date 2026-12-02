DESCRIPTION = "Network provisioning and offline update tooling for the robot"
LICENSE = "MIT"

inherit packagegroup

RDEPENDS:${PN} = "\
    beta-access \
    beta-netd \
"
