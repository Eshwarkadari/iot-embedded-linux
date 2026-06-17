/*
 * uart_driver.c - UART serial driver for Raspberry Pi (/dev/ttyS0 or /dev/ttyAMA0)
 *
 * Demonstrates: termios UART configuration, framed message protocol,
 * non-blocking reads, timeout handling, CRC checksum validation.
 *
 * Protocol: [0xAA][LEN][PAYLOAD...][CRC8]
 *
 * Build: gcc -Wall -Wextra -O2 -o uart_driver uart_driver.c
 */

#include <errno.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <termios.h>
#include <time.h>
#include <unistd.h>

#define UART_DEVICE     "/dev/ttyS0"
#define UART_BAUD       B9600
#define FRAME_SOF       0xAA          /* Start-of-frame byte */
#define MAX_PAYLOAD     64
#define READ_TIMEOUT_S  2

/* ---- CRC-8 (Dallas/Maxim) ---- */
static uint8_t crc8(const uint8_t *data, size_t len)
{
    uint8_t crc = 0x00;
    for (size_t i = 0; i < len; i++) {
        crc ^= data[i];
        for (int b = 0; b < 8; b++)
            crc = (crc & 0x80) ? (crc << 1) ^ 0x31 : (crc << 1);
    }
    return crc;
}

/* ---- Parsed sensor frame ---- */
typedef struct {
    uint8_t  sensor_id;
    float    temperature;
    float    humidity;
    uint32_t timestamp_ms;
} sensor_frame_t;

/* ---- UART setup ---- */
static int uart_open(const char *device)
{
    int fd = open(device, O_RDWR | O_NOCTTY | O_SYNC);
    if (fd < 0) {
        fprintf(stderr, "Cannot open %s: %s\n", device, strerror(errno));
        return -1;
    }

    struct termios tty;
    memset(&tty, 0, sizeof(tty));
    if (tcgetattr(fd, &tty) != 0) {
        perror("tcgetattr");
        close(fd);
        return -1;
    }

    cfsetospeed(&tty, UART_BAUD);
    cfsetispeed(&tty, UART_BAUD);

    /* 8N1: 8 data bits, no parity, 1 stop bit */
    tty.c_cflag  =  (tty.c_cflag & ~CSIZE) | CS8;
    tty.c_cflag &= ~(PARENB | PARODD | CSTOPB | CRTSCTS);
    tty.c_cflag |=  CLOCAL | CREAD;

    /* Raw input — no line processing */
    tty.c_iflag &= ~(IGNBRK | BRKINT | PARMRK | ISTRIP | INLCR | IGNCR | ICRNL | IXON);
    tty.c_lflag &= ~(ECHO | ECHONL | ICANON | ISIG | IEXTEN);
    tty.c_oflag &= ~OPOST;

    /* Blocking read with timeout: VMIN=0, VTIME=READ_TIMEOUT_S*10 */
    tty.c_cc[VMIN]  = 0;
    tty.c_cc[VTIME] = READ_TIMEOUT_S * 10;

    if (tcsetattr(fd, TCSANOW, &tty) != 0) {
        perror("tcsetattr");
        close(fd);
        return -1;
    }
    tcflush(fd, TCIOFLUSH);
    return fd;
}

/* ---- Framed read ---- */
static int uart_read_exact(int fd, uint8_t *buf, size_t n)
{
    size_t total = 0;
    time_t deadline = time(NULL) + READ_TIMEOUT_S + 1;
    while (total < n) {
        if (time(NULL) > deadline) return -1;
        ssize_t r = read(fd, buf + total, n - total);
        if (r < 0) {
            if (errno == EAGAIN || errno == EINTR) continue;
            perror("uart read");
            return -1;
        }
        total += r;
    }
    return 0;
}

static int uart_receive_frame(int fd, sensor_frame_t *out)
{
    uint8_t sof, len, payload[MAX_PAYLOAD], crc_rx, crc_calc;

    /* Wait for SOF */
    do {
        if (uart_read_exact(fd, &sof, 1) != 0) {
            fprintf(stderr, "UART: timeout waiting for SOF\n");
            return -1;
        }
    } while (sof != FRAME_SOF);

    /* Read length */
    if (uart_read_exact(fd, &len, 1) != 0) return -1;
    if (len == 0 || len > MAX_PAYLOAD) {
        fprintf(stderr, "UART: invalid frame length %u\n", len);
        return -1;
    }

    /* Read payload */
    if (uart_read_exact(fd, payload, len) != 0) return -1;

    /* Read and validate CRC */
    if (uart_read_exact(fd, &crc_rx, 1) != 0) return -1;
    crc_calc = crc8(payload, len);
    if (crc_rx != crc_calc) {
        fprintf(stderr, "UART: CRC mismatch (got 0x%02X, expected 0x%02X)\n",
                crc_rx, crc_calc);
        return -1;
    }

    /* Parse payload: [sensor_id(1)][temp_f(4)][hum_f(4)][ts_ms(4)] = 13 bytes */
    if (len < 13) {
        fprintf(stderr, "UART: payload too short (%u bytes)\n", len);
        return -1;
    }

    out->sensor_id = payload[0];
    memcpy(&out->temperature,  payload + 1, 4);
    memcpy(&out->humidity,     payload + 5, 4);
    memcpy(&out->timestamp_ms, payload + 9, 4);

    /* Validate sensor readings */
    if (out->temperature < -40.0f || out->temperature > 85.0f) {
        fprintf(stderr, "UART: temperature %.1f out of range\n", out->temperature);
        return -1;
    }
    if (out->humidity < 0.0f || out->humidity > 100.0f) {
        fprintf(stderr, "UART: humidity %.1f out of range\n", out->humidity);
        return -1;
    }

    return 0;
}

/* ---- Transmit command ---- */
static int uart_send_command(int fd, uint8_t cmd, const uint8_t *data, uint8_t data_len)
{
    uint8_t frame[4 + MAX_PAYLOAD];
    uint8_t payload[1 + MAX_PAYLOAD];
    uint8_t len = 1 + data_len;

    if (data_len > MAX_PAYLOAD - 1) return -1;

    payload[0] = cmd;
    if (data && data_len > 0)
        memcpy(payload + 1, data, data_len);

    frame[0] = FRAME_SOF;
    frame[1] = len;
    memcpy(frame + 2, payload, len);
    frame[2 + len] = crc8(payload, len);

    ssize_t total = 3 + len;
    if (write(fd, frame, total) != total) {
        perror("uart send");
        return -1;
    }
    return 0;
}

/* ---- Main ---- */
int main(void)
{
    int fd;
    sensor_frame_t frame;
    int received = 0;

    printf("UART Driver — Raspberry Pi (%s @ 9600 8N1)\n\n", UART_DEVICE);

    fd = uart_open(UART_DEVICE);
    if (fd < 0) {
        fprintf(stderr, "Note: Run on Raspberry Pi hardware with sensor connected.\n");
        return EXIT_FAILURE;
    }

    /* Send START command to remote sensor node */
    uint8_t cmd_start = 0x01;
    uart_send_command(fd, cmd_start, NULL, 0);
    printf("Sent START command to sensor node\n\n");

    printf("%-10s %-12s %-12s %-14s\n",
           "Sensor ID", "Temp (C)", "Humidity (%)", "Timestamp (ms)");
    printf("%-10s %-12s %-12s %-14s\n",
           "---------", "--------", "------------", "--------------");

    while (received < 20) {
        if (uart_receive_frame(fd, &frame) == 0) {
            printf("%-10u %-12.2f %-12.2f %-14u\n",
                   frame.sensor_id, frame.temperature,
                   frame.humidity, frame.timestamp_ms);
            received++;
        } else {
            fprintf(stderr, "Frame receive failed — retrying...\n");
        }
    }

    close(fd);
    return EXIT_SUCCESS;
}
