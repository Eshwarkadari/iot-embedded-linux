# Hardware Setup Guide

## Bill of Materials

| Component | Purpose | Interface |
|-----------|---------|-----------|
| Raspberry Pi 3B+ / 4B | Main compute, runs Linux | — |
| DHT22 | Temperature + humidity | GPIO (1-wire-like protocol) or UART bridge |
| BMP280 | Barometric pressure + temperature | I2C (address 0x76/0x77) |
| HC-SR04 | Ultrasonic distance | GPIO (trigger/echo, interrupt-driven) |
| Pull-up resistor (4.7kΩ) | I2C bus stability | — |
| Breadboard + jumper wires | Prototyping | — |

## Wiring

### I2C (BMP280)
```
BMP280 VCC  -> Pi 3.3V (pin 1)
BMP280 GND  -> Pi GND  (pin 6)
BMP280 SDA  -> Pi GPIO2 / SDA1 (pin 3)
BMP280 SCL  -> Pi GPIO3 / SCL1 (pin 5)
```

### GPIO Interrupt Pin (button / motion sensor / HC-SR04 echo)
```
Sensor signal -> Pi GPIO17 (pin 11)
Sensor GND    -> Pi GND
```

### UART (external sensor node, e.g. Arduino acting as a sensor hub)
```
TX (sensor node) -> Pi RX (GPIO15 / pin 10)
RX (sensor node) -> Pi TX (GPIO14 / pin 8)
GND               -> Pi GND
```

## Enable Interfaces on Raspberry Pi OS

```bash
sudo raspi-config
# Interface Options -> I2C -> Enable
# Interface Options -> Serial Port -> disable login shell, enable hardware
sudo reboot
```

Verify I2C device is visible:
```bash
sudo i2cdetect -y 1
# Should show device at 0x76 or 0x77
```

## Permissions

Add your user to the relevant groups so the drivers can run without root:
```bash
sudo usermod -aG gpio,i2c,dialout $USER
# log out and back in for group changes to take effect
```

## Building and Running the C Drivers

```bash
cd src/c_drivers
make
sudo ./gpio_driver     # interrupt-driven GPIO monitor
./i2c_driver           # BMP280 readings
./uart_driver           # UART framed sensor protocol
```

## Running the Python Services

```bash
pip install -r requirements.txt
cd src/python_services
python3 main.py --duration 60
```

By default, sensors run in simulation mode (no hardware attached) so the
pipeline can be developed and tested off-device. Swap `SensorSource.read_fn`
with a call into the C drivers (via `ctypes` or `subprocess`) to use real hardware.
