DESCRIPTION = "Robotics middleware common to all robots"
LICENSE = "MIT"
inherit packagegroup

RDEPENDS:${PN} = "\
    ros-base \
    python3-colcon-common-extensions \
    yarp \
"
