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

# BETA_DETACH=1 runs the container in the background (survives the calling
# shell; follow with "podman logs -f beta-build-<setup>"). One name per setup,
# so a build of one robot never replaces a running build of another. Long builds should use this:
# a foreground "podman run" owns the container's network, so killing it breaks
# downloads even though the container keeps running.
run_args=(--rm "${tty_args[@]}")
if [ "${BETA_DETACH:-}" = 1 ]; then
    name=${BETA_CONTAINER_NAME:-beta-build-${BETA_SETUP:-beta2}}
    if [ "$(podman inspect --format '{{.State.Running}}' "$name" 2>/dev/null)" = true ]; then
        echo "$name is still running; wait for it or: podman stop $name" >&2
        exit 1
    fi
    run_args=(-d --replace --name "$name")
fi

# Pass selected variables through only when they are set.
env_args=()
# The meta-beta revision is fixed when the container starts: committing while a
# build runs must not change task hashes underneath it.
BETA_GIT_REV=${BETA_GIT_REV:-$(git -C "$LAYER_DIR" describe --always --dirty --abbrev=12 2>/dev/null || echo unknown)}
env_args+=(-e "BETA_GIT_REV=$BETA_GIT_REV")
for v in BETA_SETUP BB_CMD; do
    [ -n "${!v:-}" ] && env_args+=(-e "$v=${!v}")
done

# BETA_SSH=1 lets the container reach a robot (devtool deploy-target): forwards
# the SSH agent (no private key enters the container) and known_hosts.
ssh_args=()
if [ "${BETA_SSH:-}" = 1 ]; then
    [ -S "${SSH_AUTH_SOCK:-}" ] || { echo "BETA_SSH=1 needs a running ssh-agent" >&2; exit 1; }
    mkdir -p "$YOCTO_ROOT/home/.ssh"
    chmod 700 "$YOCTO_ROOT/home/.ssh"
    # OpenSSH takes ~ from the passwd entry, not from $HOME.
    ssh_args=(--passwd-entry "builder:*:$(id -u):$(id -g)::$YOCTO_ROOT/home:/bin/sh"
        -v "$SSH_AUTH_SOCK:/run/ssh-agent.sock" -e SSH_AUTH_SOCK=/run/ssh-agent.sock)
fi

# seccomp=unconfined: bitbake needs user/network namespaces for sandboxed tasks.
exec podman run "${run_args[@]}" \
    --userns=keep-id --user "$(id -u):$(id -g)" \
    --security-opt seccomp=unconfined \
    -e HOME="$YOCTO_ROOT/home" \
    -e YOCTO_ROOT="$YOCTO_ROOT" \
    -e DL_DIR="${DL_DIR:-$YOCTO_ROOT/downloads}" \
    -e SSTATE_DIR="${SSTATE_DIR:-$YOCTO_ROOT/sstate-cache}" \
    "${env_args[@]}" "${ssh_args[@]}" \
    -e PATH="$YOCTO_ROOT/bitbake/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin" \
    -v "$YOCTO_ROOT:$YOCTO_ROOT" \
    -v "$LAYER_DIR:$LAYER_DIR" \
    -w "${PWD}" \
    "$IMAGE" "$@"
