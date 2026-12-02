require recipes-core/images/core-image-base.bb

inherit beta-sdk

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
    ${BETA_PLATFORM_INSTALL} \
    ${BETA_ROBOT_INSTALL} \
"

# /etc/beta-release: which release and which meta-beta commit this rootfs is.
# Re-evaluated on every parse so a new commit is never hidden by the cache.
BB_DONT_CACHE = "1"
# tools/bb passes the revision in; the fallback serves plain bitbake.
BETA_GIT_REV ??= "${@bb.process.run('git describe --always --dirty --abbrev=12 2>/dev/null || echo unknown', cwd=d.getVar('BETA_LAYERDIR'))[0].strip()}"
ROOTFS_POSTPROCESS_COMMAND += "beta_release_file;"
beta_release_file() {
    printf 'VERSION=%s\nGIT=%s\nROBOT=%s\nMACHINE=%s\n' "${DISTRO_VERSION}" "${BETA_GIT_REV}" "${BETA_ROBOT}" "${MACHINE}" > ${IMAGE_ROOTFS}${sysconfdir}/beta-release
}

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
