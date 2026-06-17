# Makefile - Real-Time Embedded Linux System (C drivers)
# Target: Raspberry Pi (Linux/ARM), also cross-compiles/checks on x86 Linux

CC      := gcc
CFLAGS  := -Wall -Wextra -O2 -std=gnu11
LDFLAGS := -lpthread -lm

TARGETS := gpio_driver i2c_driver uart_driver

.PHONY: all clean install

all: $(TARGETS)

gpio_driver: gpio_driver.c
	$(CC) $(CFLAGS) -o $@ $< -lpthread

i2c_driver: i2c_driver.c
	$(CC) $(CFLAGS) -o $@ $< -lm

uart_driver: uart_driver.c
	$(CC) $(CFLAGS) -o $@ $<

clean:
	rm -f $(TARGETS) *.o

install: all
	@echo "Copy binaries to target Raspberry Pi, e.g.:"
	@echo "  scp $(TARGETS) pi@raspberrypi.local:~/bin/"
