# Debugging Guide

This project was built and debugged using GDB, strace, and structured log analysis
to resolve race conditions and peripheral communication faults — core skills for
production embedded systems.

## GDB — Debugging C Drivers

Build with debug symbols:
```bash
gcc -g -Wall -Wextra -O0 -o gpio_driver_debug gpio_driver.c -lpthread
```

Run under GDB:
```bash
gdb ./gpio_driver_debug
(gdb) break interrupt_thread
(gdb) run
(gdb) bt              # backtrace on crash
(gdb) info threads    # list all threads
(gdb) thread 2        # switch to thread 2
(gdb) print ctx->gpio_pin
```

Common race condition check — watch for use of `g_running` across threads:
```bash
(gdb) watch g_running
(gdb) continue
```

## strace — Tracing System Calls

Trace all GPIO sysfs file operations:
```bash
strace -f -e trace=open,read,write,close,poll -o trace.log ./gpio_driver
```

Look for:
- `EAGAIN` on non-blocking reads (expected, not an error)
- `EACCES` / `EPERM` — permission issues (add user to `gpio` group)
- Repeated `open()`/`close()` on the same path — possible fd leak

Trace I2C transactions:
```bash
strace -f -e trace=ioctl,read,write ./i2c_driver
```

## Common Peripheral Communication Faults

### I2C: "Remote I/O error" / ioctl fails
- Check wiring (SDA/SCL not swapped)
- Confirm pull-up resistors are present (Pi's internal pull-ups are often enough, but breakout boards may need external 4.7kΩ)
- Run `i2cdetect -y 1` to confirm the device address

### UART: CRC mismatches
- Verify baud rate matches on both ends (9600 in this project)
- Check for ground loop / noisy power supply — add a flyback or use shielded cable
- Confirm `raspi-config` disabled the serial console (it competes with our driver for `/dev/ttyS0`)

### GPIO: Missed interrupts
- `poll()` with `POLLPRI` requires the `edge` sysfs file to be set (`both`, `rising`, or `falling`) — verify with `cat /sys/class/gpio/gpioN/edge`
- Debounce in software if a mechanical switch is bouncing (multiple spurious edges)

## Python-Side Debugging

Enable debug-level logging:
```python
logging.basicConfig(level=logging.DEBUG)
```

For race conditions in the multi-threaded poller, use `faulthandler` to dump all thread stacks on SIGUSR1:
```python
import faulthandler, signal
faulthandler.register(signal.SIGUSR1)
```
```bash
kill -USR1 <pid>   # dumps all thread stacks to stderr
```

## Log Analysis

All services emit structured logs (`%(asctime)s [%(levelname)s] %(name)s: %(message)s`).
Quick filtering for errors during a 24-hour soak test:
```bash
grep -E "ERROR|CRITICAL" service.log | less
awk -F'[][]' '{print $3}' service.log | sort | uniq -c   # count by level
```
