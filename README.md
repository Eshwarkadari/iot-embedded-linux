# Real-Time Embedded Linux System — IoT Monitoring

A production-grade embedded application for Raspberry Pi running Linux. Collects sensor data in real time over UART, I2C, and GPIO peripherals, processes it with multi-threaded Python services, and dispatches alerts over the network.

## Features

- **Interrupt-driven C drivers**: UART, I2C, GPIO with interrupt handling
- **Multi-threaded Python services**: Concurrent sensor polling, data processing, and network transmission
- **Secure coding**: Input validation, error handling, structured logging for 24/7 operation
- **Debugging**: GDB scripts, strace traces, log analysis utilities
- **Alert dispatch**: Threshold-based alerts sent over HTTP/MQTT

## Hardware Targets

- Raspberry Pi 3B+ / 4B (Linux, ARM)
- Sensors: DHT22 (temperature/humidity), BMP280 (pressure), HC-SR04 (ultrasonic distance)
- Interfaces: GPIO (interrupts), I2C (BMP280), UART (serial sensor)

## Project Structure

```
iot-embedded-linux/
├── src/
│   ├── c_drivers/
│   │   ├── gpio_driver.c       # GPIO interrupt handler
│   │   ├── i2c_driver.c        # I2C read/write (BMP280)
│   │   ├── uart_driver.c       # UART framed serial comms
│   │   └── Makefile
│   └── python_services/
│       ├── sensor_poller.py    # Multi-threaded polling
│       ├── data_processor.py   # Filtering, calibration, thresholds
│       ├── alert_dispatcher.py # HTTP / MQTT alert sending
│       ├── data_store.py       # Thread-safe ring buffer + SQLite
│       └── main.py             # Service orchestrator
├── tests/
│   ├── test_data_processor.py
│   └── test_data_store.py
├── docs/
│   ├── hardware_setup.md
│   └── debugging_guide.md
└── requirements.txt
```

## Setup

```bash
# On Raspberry Pi
sudo apt install python3-pip python3-smbus gcc
pip install -r requirements.txt
# Build C drivers
cd src/c_drivers && make
# Run services
python3 src/python_services/main.py
```

## Run Tests

```bash
python -m pytest tests/ -v
```

## Skills Demonstrated

- Embedded C (interrupt-driven, peripheral interfacing)
- Linux kernel interfaces (sysfs GPIO, I2C dev, UART termios)
- Python threading (concurrent sensor polling)
- Secure coding (input validation, error recovery, structured logging)
- GDB / strace debugging
- MQTT / REST network integration
