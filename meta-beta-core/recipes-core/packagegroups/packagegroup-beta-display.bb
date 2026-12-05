DESCRIPTION = "Package group for display related packages"
LICENSE = "MIT"
# Its members include libraries that get renamed when packaged (wpebackend-fdo),
# which a package group for all architectures must not depend on.
PACKAGE_ARCH = "${TUNE_PKGARCH}"

inherit packagegroup

RDEPENDS:${PN} = "\
    packagegroup-qt6-essentials \
    qtwayland \
    weston \
    weston-init \
    cage \
    cog \
    wpewebkit \
    wpebackend-fdo \
    gstreamer1.0-plugins-base \
    gstreamer1.0-plugins-good \
    gstreamer1.0-plugins-bad \
"
