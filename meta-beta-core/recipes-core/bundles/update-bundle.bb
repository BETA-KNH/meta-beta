inherit bundle

RAUC_BUNDLE_COMPATIBLE ?= "${BETA_COMPATIBLE}"
RAUC_BUNDLE_VERSION = "${DISTRO_VERSION}"
RAUC_BUNDLE_DESCRIPTION = "Beta OS ${DISTRO_VERSION}"
RAUC_BUNDLE_SLOTS ?= "rootfs"
RAUC_BUNDLE_FORMAT ?= "verity"
RAUC_SLOT_rootfs ?= "beta-image"

# Signing key and certificate (issued by the root CA in
# recipes-core/rauc/files/ca.cert.pem, see tools/rauc-keys and docs/access.md).
# Not tracked in git. Override both, e.g. in a local fragment, to keep the
# key outside the layer (the path must be visible inside the build container).
RAUC_KEY_FILE ?= "${THISDIR}/../../../files/rauc-keys/signing.key.pem"
RAUC_CERT_FILE ?= "${THISDIR}/../../../files/rauc-keys/signing.cert.pem"
