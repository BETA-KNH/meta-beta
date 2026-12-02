DESCRIPTION = "Essential packages for Humanoid Robot"

LICENSE = "MIT"
inherit packagegroup

RDEPENDS:${PN} = "\
    networkmanager \
    avahi-daemon \
    i2c-tools \
    tmux \
    espeak \
    ncurses-terminfo-base \
    git \
    tailscale \
    flatpak \
    chrony \
    tzdata \
"
