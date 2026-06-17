/*
 * gpio_driver.c - Interrupt-driven GPIO driver for Raspberry Pi (Linux sysfs)
 *
 * Demonstrates: sysfs GPIO export, edge-triggered interrupts via poll(),
 * signal handling, error checking, and structured logging.
 *
 * Target: Raspberry Pi 3B+/4B running Linux (ARM)
 * Build:  gcc -Wall -Wextra -O2 -o gpio_driver gpio_driver.c -lpthread
 */

#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <pthread.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

/* ---- Configuration ---- */
#define GPIO_SYSFS_BASE     "/sys/class/gpio"
#define GPIO_INTERRUPT_PIN  17   /* BCM GPIO17 — physical pin 11 */
#define GPIO_OUTPUT_PIN     27   /* BCM GPIO27 — physical pin 13 (LED/relay) */
#define POLL_TIMEOUT_MS     5000
#define MAX_LOG_MSG         256

/* ---- Logging ---- */
static void log_event(const char *level, const char *msg)
{
    struct timespec ts;
    clock_gettime(CLOCK_REALTIME, &ts);
    fprintf(stdout, "[%ld.%03ld] [%s] gpio_driver: %s\n",
            ts.tv_sec, ts.tv_nsec / 1000000L, level, msg);
    fflush(stdout);
}

#define LOG_INFO(msg)  log_event("INFO",  msg)
#define LOG_WARN(msg)  log_event("WARN",  msg)
#define LOG_ERROR(msg) log_event("ERROR", msg)

/* ---- GPIO sysfs helpers ---- */
static int gpio_export(int pin)
{
    char path[64], val[8];
    int fd, n;

    /* Already exported? */
    snprintf(path, sizeof(path), "%s/gpio%d", GPIO_SYSFS_BASE, pin);
    if (access(path, F_OK) == 0)
        return 0;

    fd = open(GPIO_SYSFS_BASE "/export", O_WRONLY);
    if (fd < 0) {
        perror("gpio export open");
        return -1;
    }
    n = snprintf(val, sizeof(val), "%d", pin);
    if (write(fd, val, n) != n) {
        perror("gpio export write");
        close(fd);
        return -1;
    }
    close(fd);
    usleep(100000);  /* 100 ms — allow udev to settle */
    return 0;
}

static int gpio_set_direction(int pin, const char *direction)
{
    char path[80];
    int fd;
    snprintf(path, sizeof(path), "%s/gpio%d/direction", GPIO_SYSFS_BASE, pin);
    fd = open(path, O_WRONLY);
    if (fd < 0) { perror("direction open"); return -1; }
    if (write(fd, direction, strlen(direction)) < 0) {
        perror("direction write"); close(fd); return -1;
    }
    close(fd);
    return 0;
}

static int gpio_set_edge(int pin, const char *edge)
{
    char path[80];
    int fd;
    snprintf(path, sizeof(path), "%s/gpio%d/edge", GPIO_SYSFS_BASE, pin);
    fd = open(path, O_WRONLY);
    if (fd < 0) { perror("edge open"); return -1; }
    if (write(fd, edge, strlen(edge)) < 0) {
        perror("edge write"); close(fd); return -1;
    }
    close(fd);
    return 0;
}

static int gpio_write(int pin, int value)
{
    char path[80], val[2] = {'0' + (value ? 1 : 0), '\0'};
    int fd;
    snprintf(path, sizeof(path), "%s/gpio%d/value", GPIO_SYSFS_BASE, pin);
    fd = open(path, O_WRONLY);
    if (fd < 0) { perror("value open"); return -1; }
    if (write(fd, val, 1) != 1) {
        perror("value write");
    }
    close(fd);
    return 0;
}

/* ---- Interrupt thread ---- */
static volatile sig_atomic_t g_running = 1;

static void signal_handler(int sig)
{
    (void)sig;
    g_running = 0;
}

typedef struct {
    int     gpio_pin;
    void  (*on_rising)(int pin);
    void  (*on_falling)(int pin);
} interrupt_ctx_t;

static void *interrupt_thread(void *arg)
{
    interrupt_ctx_t *ctx = (interrupt_ctx_t *)arg;
    char path[80], buf[4];
    int fd;
    struct pollfd pfd;
    int ret;
    char msg[MAX_LOG_MSG];

    snprintf(path, sizeof(path), "%s/gpio%d/value", GPIO_SYSFS_BASE, ctx->gpio_pin);
    fd = open(path, O_RDONLY | O_NONBLOCK);
    if (fd < 0) {
        LOG_ERROR("Failed to open GPIO value for interrupt monitoring");
        return NULL;
    }

    /* Initial read to clear pending interrupt */
    lseek(fd, 0, SEEK_SET);
    if (read(fd, buf, sizeof(buf)) < 0) {
        LOG_WARN("Initial GPIO value read failed (non-fatal)");
    }

    pfd.fd     = fd;
    pfd.events = POLLPRI | POLLERR;

    snprintf(msg, sizeof(msg), "Interrupt monitor started on GPIO%d", ctx->gpio_pin);
    LOG_INFO(msg);

    while (g_running) {
        ret = poll(&pfd, 1, POLL_TIMEOUT_MS);
        if (ret < 0) {
            if (errno == EINTR) continue;
            LOG_ERROR("poll() failed");
            break;
        }
        if (ret == 0) {
            LOG_INFO("Interrupt poll timeout — no edge detected");
            continue;
        }
        if (pfd.revents & POLLPRI) {
            lseek(fd, 0, SEEK_SET);
            memset(buf, 0, sizeof(buf));
            if (read(fd, buf, sizeof(buf)) < 0) {
                LOG_WARN("read() after interrupt failed");
                continue;
            }
            int level = (buf[0] == '1') ? 1 : 0;
            snprintf(msg, sizeof(msg), "Edge detected on GPIO%d — level=%d", ctx->gpio_pin, level);
            LOG_INFO(msg);

            if (level && ctx->on_rising)
                ctx->on_rising(ctx->gpio_pin);
            else if (!level && ctx->on_falling)
                ctx->on_falling(ctx->gpio_pin);
        }
    }

    close(fd);
    LOG_INFO("Interrupt thread exiting");
    return NULL;
}

/* ---- Application callbacks ---- */
static void on_rising_edge(int pin)
{
    char msg[MAX_LOG_MSG];
    snprintf(msg, sizeof(msg), "Rising edge on GPIO%d — asserting output GPIO%d", pin, GPIO_OUTPUT_PIN);
    LOG_INFO(msg);
    gpio_write(GPIO_OUTPUT_PIN, 1);
}

static void on_falling_edge(int pin)
{
    char msg[MAX_LOG_MSG];
    snprintf(msg, sizeof(msg), "Falling edge on GPIO%d — deasserting output GPIO%d", pin, GPIO_OUTPUT_PIN);
    LOG_INFO(msg);
    gpio_write(GPIO_OUTPUT_PIN, 0);
}

/* ---- Main ---- */
int main(void)
{
    pthread_t isr_thread;
    interrupt_ctx_t ctx;
    int rc;

    signal(SIGINT,  signal_handler);
    signal(SIGTERM, signal_handler);

    LOG_INFO("GPIO driver starting");

    /* Export and configure pins */
    if (gpio_export(GPIO_INTERRUPT_PIN) != 0 ||
        gpio_export(GPIO_OUTPUT_PIN)    != 0) {
        LOG_ERROR("GPIO export failed — run as root or add user to gpio group");
        return EXIT_FAILURE;
    }
    gpio_set_direction(GPIO_INTERRUPT_PIN, "in");
    gpio_set_edge(GPIO_INTERRUPT_PIN, "both");
    gpio_set_direction(GPIO_OUTPUT_PIN, "out");
    gpio_write(GPIO_OUTPUT_PIN, 0);

    /* Launch interrupt thread */
    ctx.gpio_pin   = GPIO_INTERRUPT_PIN;
    ctx.on_rising  = on_rising_edge;
    ctx.on_falling = on_falling_edge;

    rc = pthread_create(&isr_thread, NULL, interrupt_thread, &ctx);
    if (rc != 0) {
        fprintf(stderr, "pthread_create: %s\n", strerror(rc));
        return EXIT_FAILURE;
    }

    LOG_INFO("GPIO driver running — press Ctrl+C to stop");
    pthread_join(isr_thread, NULL);

    LOG_INFO("GPIO driver stopped");
    return EXIT_SUCCESS;
}
