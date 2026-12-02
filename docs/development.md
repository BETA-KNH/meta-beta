# Development loop: change code, run it on a robot

No image build or reboot is needed to try a change. Files deployed this way
land in the running rootfs slot and are **gone after the next RAUC update**;
ship a bundle for anything that should stay.

The robot must be reachable by IP from this machine (the build container does
not resolve `.local` names) and your SSH key must be loaded (`ssh-add -L`) and
allowed on the robot (docs/access.md). Do not join the robot's hotspot from a
machine that needs internet for the build.

## One recipe, from its source (devtool)

```sh
export BB_CMD=devtool
tools/bb modify servo-sensei          # sources in build/workspace/sources/servo-sensei
$EDITOR ~/yocto/bitbake-builds/beta2/build/workspace/sources/servo-sensei
tools/bb build servo-sensei

BETA_SSH=1 tools/bb deploy-target -n servo-sensei root@192.168.1.50   # list files only
BETA_SSH=1 tools/bb deploy-target servo-sensei root@192.168.1.50
BETA_SSH=1 tools/bb undeploy-target servo-sensei root@192.168.1.50    # restore

tools/bb finish servo-sensei <layer dir>   # write commits back as patches/recipe
tools/bb reset servo-sensei                # or drop the workspace entry
```

`BETA_SSH=1` forwards the SSH agent into the container; no private key is
copied. The first connection must accept the robot's host key:
`BETA_SSH=1 tools/in-container.sh ssh root@192.168.1.50 true`.

A new program: `tools/bb add <name> <source dir or git URL>`.

## Python services (beta-netd, beta-access, beta-health)

These are single files, so copying is enough:

```sh
scp -O meta-beta-core/recipes-networking/beta-netd/files/beta_netd.py root@<robot>:/usr/sbin/beta-netd
ssh root@<robot> systemctl restart beta-netd
```

A change that breaks `beta-netd` on an already verified image is not rolled
back (docs/boot-health.md). Keep a UART console at hand when editing network
code on a robot you reach over WiFi.

## Cross-compiling without bitbake (SDK)

```sh
tools/bb beta-image -c populate_sdk
ls ~/yocto/bitbake-builds/beta2/build/tmp/deploy/sdk/
sh <installer>.sh -d ~/beta-sdk        # on a Linux x86_64 machine
. ~/beta-sdk/environment-setup-*
```
