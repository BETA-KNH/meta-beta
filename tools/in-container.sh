#!/usr/bin/env bash
# Run a command inside the Yocto build container (see tools/Containerfile).
#   tools/in-container.sh bitbake-setup ...
#   tools/in-container.sh bash -lc 'cd $YOCTO_ROOT/beta-os && ...'
# Build the image first:  podman build -t beta-yocto:trixie -f tools/Containerfile tools
set -euo pipefail

YOCTO_ROOT=${YOCTO_ROOT:-$HOME/yocto}
LAYER_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
IMAGE=${BETA_YOCTO_IMAGE:-beta-yocto:trixie}

mkdir -p "$YOCTO_ROOT/downloads" "$YOCTO_ROOT/sstate-cache" "$YOCTO_ROOT/home"

tty_args=()
[ -t 0 ] && [ -t 1 ] && tty_args=(-it)

# Pass selected variables through only when they are set.
env_args=()
for v in BETA_SETUP BB_CMD; do
    [ -n "${!v:-}" ] && env_args+=(-e "$v=${!v}")
done

# seccomp=unconfined: bitbake needs user/network namespaces for sandboxed tasks.
exec podman run --rm "${tty_args[@]}" \
    --userns=keep-id --user "$(id -u):$(id -g)" \
    --security-opt seccomp=unconfined \
    -e HOME="$YOCTO_ROOT/home" \
    -e YOCTO_ROOT="$YOCTO_ROOT" \
    -e DL_DIR="${DL_DIR:-$YOCTO_ROOT/downloads}" \
    -e SSTATE_DIR="${SSTATE_DIR:-$YOCTO_ROOT/sstate-cache}" \
    "${env_args[@]}" \
    -e PATH="$YOCTO_ROOT/bitbake/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin" \
    -v "$YOCTO_ROOT:$YOCTO_ROOT" \
    -v "$LAYER_DIR:$LAYER_DIR" \
    -w "${PWD}" \
    "$IMAGE" "$@"
