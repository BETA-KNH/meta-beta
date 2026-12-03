# Flashing a robot

## Beta (Raspberry Pi 4B): SD card

Assumes the Pi 4B boots from an SD card. Build `beta1` (README), put the card in
the PC and run, with `/dev/sdX` checked with `lsblk`:

```sh
IMAGE=~/yocto/bitbake-builds/beta1/build/tmp/deploy/images/raspberrypi4-64/beta-image-raspberrypi4-64.rootfs.wic.bz2
bzcat "$IMAGE" | sudo dd of=/dev/sdX bs=4M iflag=fullblock conv=fsync status=progress
```

## Beta 2: Compute Module 5 (eMMC) on the CM5 IO Board

For the CM5 with eMMC (not the Lite). Needed once per robot, and again when
something outside the rootfs changes (firmware, `config.txt`, overlays,
U-Boot) or when the RAUC keyring changed. Everything else ships as a RAUC
bundle.

Flashing **erases the whole eMMC**, including saved WiFi networks, the hotspot
password and SSH host keys.

## You need

* CM5 seated flat on the CM5 IO Board.
* A jumper (or female-female wire) for header J2.
* A short, good USB-C cable from the IO board's USB-C port to the PC. That port
  also powers the board. Unplug what is not needed (M.2, USB devices, fan); if
  the PC port cannot supply enough, put a hub with its own power supply between.
* A built image: `tools/bb beta-image`.

## Steps

1. **Once:** `tools/flash-cm5 usbboot` builds Raspberry Pi's `rpiboot`
   (needs `libusb`, `pkgconf`, `base-devel` on Arch).
2. With the board **unpowered**, fit the jumper on **J2** at the pins labelled
   `nRPI_BOOT` ("disable eMMC boot"), not the EEPROM write protect next to it.
3. Start waiting for the board: `tools/flash-cm5 boot` (asks for sudo).
4. Connect the USB-C cable between the IO board and the PC. This also powers
   the board. If the PC port cannot supply enough current the board resets or
   is not detected: try a rear USB-C or USB 3 port, then a powered hub. A write
   cut short this way is simply repeated.
5. `rpiboot` finishes after a few seconds and `lsblk` shows a new USB disk of
   16, 32 or 64 GB. **Check the size and name carefully.**
6. `tools/flash-cm5 write /dev/sdX` and type the device name to confirm.
7. Unplug USB-C, **remove the J2 jumper**, then power the board from its normal
   supply (USB-C PD, 5 V / 5 A recommended).

## First start

The first boot takes a few minutes (the home partition grows to fill the eMMC).

1. Join `beta-robot-XXXX` (factory password `beta-robot`).
2. Open `http://beta.lan/`, change the hotspot password, add your WiFi.
3. `ssh root@10.42.0.1` on the hotspot, or `ssh root@beta-robot-xxxx.local` on
   your network. Only keys in the image work (docs/access.md).
4. `beta-health check` and `rauc status`.

## If it does not work

| Symptom | Check |
|---|---|
| `rpiboot` waits forever | jumper on the right pins, fitted before power; other cable/port, or a powered hub; `lsusb` should list a Broadcom device |
| No new disk | wait 10 s, `sudo dmesg -w` while reconnecting |
| Powered but no hotspot | jumper removed? give the first boot 3 minutes; connect a serial console (below) |
| Never boots without UART | known CM5 U-Boot autoboot issue, worked around with `CONFIG_BOOTDELAY=-2`; report it if it still happens |

A serial console is only needed to find out why a board does not come up:
115200 8N1, **3.3 V** USB-TTL adapter.

| Adapter | CM5 IO Board 40-pin header |
|---|---|
| RX | pin 8 (GPIO14, the robot's TX) |
| TX | pin 10 (GPIO15, the robot's RX) |
| GND | pin 6 |

Leave the adapter's supply pin unconnected. Beta 2 images send kernel and system
messages there; the earliest boot stages (firmware, U-Boot) are expected to stay
on the dedicated debug UART. Flash with `SERIAL_LOGIN=1` to also get a root shell
(docs/access.md). None of this is verified on hardware yet.

A monitor on HDMI shows kernel and systemd messages too. The eMMC can also be
exposed again with the jumper and `tools/flash-cm5 boot` and its partitions read
on the PC.

## Firmware note

The module's bootloader EEPROM is not touched by these steps. A factory CM5 is
expected to boot from eMMC as is.

Source: <https://www.raspberrypi.com/documentation/computers/compute-module.html>
and the usbboot README. These steps have not been run on this project's
hardware yet.
