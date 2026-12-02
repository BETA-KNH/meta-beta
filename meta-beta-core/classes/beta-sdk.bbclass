# The SDK of a robot: a cross toolchain with the libraries of its image, so
# applications can be developed without bitbake (docs/sdk.md).
#
# Core adds what every robot needs (Qt host tools, ROS 2 build tooling, YARP).
# Robot fragments extend it with BETA_SDK_TARGET and BETA_SDK_HOST.

inherit populate_sdk_qt6_base

# ROS_SDK_*_PACKAGES come from meta-ros (conf/ros-distro/include/<distro>/ros-sdk.inc).
TOOLCHAIN_HOST_TASK:append = " ${ROS_SDK_HOST_PACKAGES} ${BETA_SDK_HOST}"
# YARP's CMake config requires YCM at the application's configure time.
TOOLCHAIN_TARGET_TASK:append = " ${ROS_SDK_TARGET_PACKAGES} ycm ycm-dev yarp-dev ${BETA_SDK_TARGET}"

TOOLCHAIN_OUTPUTNAME = "beta-sdk-${BETA_ROBOT}-${DISTRO_VERSION}"
