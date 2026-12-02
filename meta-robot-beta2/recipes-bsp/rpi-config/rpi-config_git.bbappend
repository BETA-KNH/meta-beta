# DFR0550 5" DSI panel + FT5406 touch (CM5 MIPI0)
RPI_EXTRA_CONFIG:append = "\n\
dtoverlay=vc4-kms-dsi-7inch,dsi0\n\
dtparam=i2c_vc=on\n\
dtoverlay=ft5406-polling\n\
dtparam=i2c_arm=on\n\
dtoverlay=i2c2-pi5\n\
dtoverlay=i2c3-pi5\n\
"

# Serial console on GPIO14/15 (see conf/fragments/robot/beta2.conf)
RPI_EXTRA_CONFIG:append = "\ndtparam=uart0_console\n"
