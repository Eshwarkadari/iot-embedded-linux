/*
 * i2c_driver.c - I2C driver for BMP280 temperature/pressure sensor
 *
 * Demonstrates: /dev/i2c-1 ioctl interface, register-level I2C read/write,
 * compensation formula from BMP280 datasheet, input validation, error handling.
 *
 * Build: gcc -Wall -Wextra -O2 -o i2c_driver i2c_driver.c
 */

#include <errno.h>
#include <fcntl.h>
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <time.h>
#include <unistd.h>
#include <linux/i2c-dev.h>

/* ---- BMP280 constants ---- */
#define BMP280_I2C_BUS      "/dev/i2c-1"
#define BMP280_ADDR         0x76          /* SDO low; 0x77 if SDO high */
#define BMP280_REG_ID       0xD0
#define BMP280_CHIP_ID      0x60
#define BMP280_REG_RESET    0xE0
#define BMP280_RESET_VALUE  0xB6
#define BMP280_REG_CTRL     0xF4
#define BMP280_REG_CONFIG   0xF5
#define BMP280_REG_PRESS    0xF7          /* 3 bytes: press MSB, LSB, XLSB */
#define BMP280_REG_TEMP     0xFA          /* 3 bytes: temp  MSB, LSB, XLSB */
#define BMP280_REG_CALIB    0x88          /* 24 bytes of calibration data   */

/* Normal mode, osrs_t=x2, osrs_p=x16 */
#define BMP280_CTRL_NORMAL  0xB7

/* ---- Calibration coefficients (from datasheet Section 4.2.2) ---- */
typedef struct {
    uint16_t dig_T1;
    int16_t  dig_T2, dig_T3;
    uint16_t dig_P1;
    int16_t  dig_P2, dig_P3, dig_P4, dig_P5;
    int16_t  dig_P6, dig_P7, dig_P8, dig_P9;
} bmp280_calib_t;

typedef struct {
    double temperature_c;
    double pressure_hpa;
    double altitude_m;
} bmp280_reading_t;

/* ---- Low-level I2C helpers ---- */
static int i2c_write_reg(int fd, uint8_t reg, uint8_t value)
{
    uint8_t buf[2] = {reg, value};
    if (write(fd, buf, 2) != 2) {
        perror("i2c write_reg");
        return -1;
    }
    return 0;
}

static int i2c_read_regs(int fd, uint8_t reg, uint8_t *buf, size_t len)
{
    if (write(fd, &reg, 1) != 1) {
        perror("i2c read_regs write");
        return -1;
    }
    ssize_t n = read(fd, buf, len);
    if (n < 0 || (size_t)n != len) {
        perror("i2c read_regs read");
        return -1;
    }
    return 0;
}

/* ---- BMP280 driver ---- */
static int bmp280_open(const char *bus, uint8_t addr)
{
    int fd = open(bus, O_RDWR);
    if (fd < 0) {
        fprintf(stderr, "Cannot open %s: %s\n", bus, strerror(errno));
        return -1;
    }
    if (ioctl(fd, I2C_SLAVE, addr) < 0) {
        fprintf(stderr, "ioctl I2C_SLAVE 0x%02X: %s\n", addr, strerror(errno));
        close(fd);
        return -1;
    }
    return fd;
}

static int bmp280_check_id(int fd)
{
    uint8_t id = 0;
    if (i2c_read_regs(fd, BMP280_REG_ID, &id, 1) != 0)
        return -1;
    if (id != BMP280_CHIP_ID) {
        fprintf(stderr, "BMP280 chip ID mismatch: got 0x%02X, expected 0x%02X\n",
                id, BMP280_CHIP_ID);
        return -1;
    }
    return 0;
}

static int bmp280_read_calib(int fd, bmp280_calib_t *cal)
{
    uint8_t buf[24];
    if (i2c_read_regs(fd, BMP280_REG_CALIB, buf, sizeof(buf)) != 0)
        return -1;

    /* Unpack little-endian calibration words */
    cal->dig_T1 = (uint16_t)(buf[1]  << 8 | buf[0]);
    cal->dig_T2 = (int16_t) (buf[3]  << 8 | buf[2]);
    cal->dig_T3 = (int16_t) (buf[5]  << 8 | buf[4]);
    cal->dig_P1 = (uint16_t)(buf[7]  << 8 | buf[6]);
    cal->dig_P2 = (int16_t) (buf[9]  << 8 | buf[8]);
    cal->dig_P3 = (int16_t) (buf[11] << 8 | buf[10]);
    cal->dig_P4 = (int16_t) (buf[13] << 8 | buf[12]);
    cal->dig_P5 = (int16_t) (buf[15] << 8 | buf[14]);
    cal->dig_P6 = (int16_t) (buf[17] << 8 | buf[16]);
    cal->dig_P7 = (int16_t) (buf[19] << 8 | buf[18]);
    cal->dig_P8 = (int16_t) (buf[21] << 8 | buf[20]);
    cal->dig_P9 = (int16_t) (buf[23] << 8 | buf[22]);
    return 0;
}

/* BMP280 compensation formulas from datasheet (integer 64-bit version) */
static int32_t bmp280_compensate_temp(int32_t adc_T, const bmp280_calib_t *cal,
                                       int32_t *t_fine)
{
    int32_t var1, var2;
    var1 = ((((adc_T >> 3) - ((int32_t)cal->dig_T1 << 1))) * cal->dig_T2) >> 11;
    var2 = (((((adc_T >> 4) - (int32_t)cal->dig_T1) *
              ((adc_T >> 4) - (int32_t)cal->dig_T1)) >> 12) * cal->dig_T3) >> 14;
    *t_fine = var1 + var2;
    return (*t_fine * 5 + 128) >> 8;   /* in units of 0.01 degC */
}

static uint32_t bmp280_compensate_press(int32_t adc_P, int32_t t_fine,
                                         const bmp280_calib_t *cal)
{
    int64_t var1, var2, p;
    var1 = (int64_t)t_fine - 128000;
    var2 = var1 * var1 * cal->dig_P6;
    var2 = var2 + ((var1 * cal->dig_P5) << 17);
    var2 = var2 + ((int64_t)cal->dig_P4 << 35);
    var1 = ((var1 * var1 * cal->dig_P3) >> 8) + ((var1 * cal->dig_P2) << 12);
    var1 = (((int64_t)1 << 47) + var1) * cal->dig_P1 >> 33;
    if (var1 == 0) return 0;
    p = 1048576 - adc_P;
    p = (((p << 31) - var2) * 3125) / var1;
    var1 = ((int64_t)cal->dig_P9 * (p >> 13) * (p >> 13)) >> 25;
    var2 = ((int64_t)cal->dig_P8 * p) >> 19;
    p = ((p + var1 + var2) >> 8) + ((int64_t)cal->dig_P7 << 4);
    return (uint32_t)p;  /* in units of Q24.8, i.e. Pa * 256 */
}

static int bmp280_read(int fd, const bmp280_calib_t *cal, bmp280_reading_t *out)
{
    uint8_t raw[6];
    int32_t adc_P, adc_T, t_fine, temp_raw;
    uint32_t press_raw;

    /* Burst read pressure (3 bytes) + temperature (3 bytes) from 0xF7 */
    if (i2c_read_regs(fd, BMP280_REG_PRESS, raw, 6) != 0)
        return -1;

    adc_P = ((int32_t)raw[0] << 12) | ((int32_t)raw[1] << 4) | (raw[2] >> 4);
    adc_T = ((int32_t)raw[3] << 12) | ((int32_t)raw[4] << 4) | (raw[5] >> 4);

    /* Sanity check: ADC values should be non-zero and within 20-bit range */
    if (adc_T == 0 || adc_T > 0xFFFFF || adc_P > 0xFFFFF) {
        fprintf(stderr, "BMP280: ADC values out of range (T=%d P=%d)\n", adc_T, adc_P);
        return -1;
    }

    temp_raw  = bmp280_compensate_temp(adc_T, cal, &t_fine);
    press_raw = bmp280_compensate_press(adc_P, t_fine, cal);

    out->temperature_c = temp_raw / 100.0;
    out->pressure_hpa  = (press_raw / 256.0) / 100.0;

    /* Altitude from barometric formula (ISA, sea-level = 1013.25 hPa) */
    out->altitude_m = 44330.0 * (1.0 - pow(out->pressure_hpa / 1013.25, 0.1903));

    return 0;
}

/* ---- Main ---- */
int main(void)
{
    int fd;
    bmp280_calib_t calib;
    bmp280_reading_t reading;

    printf("BMP280 I2C Driver — Raspberry Pi\n");

    fd = bmp280_open(BMP280_I2C_BUS, BMP280_ADDR);
    if (fd < 0) return EXIT_FAILURE;

    if (bmp280_check_id(fd) != 0) { close(fd); return EXIT_FAILURE; }
    if (bmp280_read_calib(fd, &calib) != 0) { close(fd); return EXIT_FAILURE; }

    /* Set normal mode */
    i2c_write_reg(fd, BMP280_REG_CTRL, BMP280_CTRL_NORMAL);
    usleep(300000);  /* 300 ms — standby + measurement time */

    printf("%-20s %-20s %-20s\n", "Temperature (C)", "Pressure (hPa)", "Altitude (m)");
    printf("%-20s %-20s %-20s\n", "---------------", "--------------", "------------");

    for (int i = 0; i < 10; i++) {
        if (bmp280_read(fd, &calib, &reading) == 0) {
            printf("%-20.2f %-20.2f %-20.2f\n",
                   reading.temperature_c,
                   reading.pressure_hpa,
                   reading.altitude_m);
        } else {
            fprintf(stderr, "Read failed on iteration %d\n", i);
        }
        sleep(2);
    }

    close(fd);
    return EXIT_SUCCESS;
}
