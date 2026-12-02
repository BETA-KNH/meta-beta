require recipes-core/images/core-image-base.bb

# No root password: root logs in over SSH with keys only (beta-access,
# dropbear_%.bbappend, docs/access.md). oe-core leaves root's password field
# as "*" unless the empty-root-password image feature is enabled. The SHA-512
# hash that used to be set here is public in git history: treat that password
# as compromised and never reuse it.

IMAGE_FEATURES += " \
    ssh-server-dropbear \
    package-management \
"

IMAGE_INSTALL += " \
    packagegroup-beta-essentials \
    packagegroup-beta-ota \
    packagegroup-beta-network \
    packagegroup-beta-display \
    packagegroup-beta-python \
    packagegroup-beta-robotics \
    packagegroup-beta-dev \
"

# Unique id per image build; beta-health counts failed boots per image.
ROOTFS_POSTPROCESS_COMMAND += "beta_build_id;"
beta_build_id() {
    echo "${DATETIME}" > ${IMAGE_ROOTFS}${sysconfdir}/beta-build-id
}
beta_build_id[vardepsexclude] = "DATETIME"

# ROOTFS_POSTPROCESS_COMMAND += "create_update_marker;"

# create_update_marker() {
#     echo "System updated on $(date)" > ${IMAGE_ROOTFS}/etc/update-marker
# }
