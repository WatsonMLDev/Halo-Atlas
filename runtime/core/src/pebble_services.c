#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#include "pebble_internal.h"
#include "pebble_syscall_table_gen.h"

/* =========================================================================
 * Lightweight System & Locale Services (Battery, Vibes, i18n)
 * ========================================================================= */

typedef struct {
    uint8_t charge_percent;
    bool is_charging;
    bool is_plugged;
} pebble_battery_charge_state_t;

typedef void (*pebble_battery_state_handler_t)(pebble_battery_charge_state_t charge);

typedef struct {
    const uint32_t *durations;
    uint32_t num_segments;
} pebble_vibe_pattern_t;

_Static_assert(sizeof(pebble_battery_charge_state_t) == 3u, "BatteryChargeState must be 3 bytes");
_Static_assert(sizeof(pebble_vibe_pattern_t) == 8u, "VibePattern must be 8 bytes");

static pebble_battery_state_handler_t g_battery_handler;

static pebble_battery_charge_state_t shim_battery_state_service_peek(void) {
    pebble_rt_record_syscall(PEBBLE_SYS_BATTERY_STATE_SERVICE_PEEK, true);
    pebble_battery_charge_state_t st = {
        .charge_percent = 100u,
        .is_charging = false,
        .is_plugged = false,
    };
    return st;
}

static void shim_battery_state_service_subscribe(pebble_battery_state_handler_t handler) {
    pebble_rt_record_syscall(PEBBLE_SYS_BATTERY_STATE_SERVICE_SUBSCRIBE, true);
    g_battery_handler = handler;
}

static void shim_battery_state_service_unsubscribe(void) {
    pebble_rt_record_syscall(PEBBLE_SYS_BATTERY_STATE_SERVICE_UNSUBSCRIBE, true);
    if (g_battery_handler != NULL) {
        g_battery_handler = NULL;
    }
}

static void shim_vibes_cancel(void) {
    pebble_rt_record_syscall(PEBBLE_SYS_VIBES_CANCEL, true);
}

static void shim_vibes_short_pulse(void) {
    pebble_rt_record_syscall(PEBBLE_SYS_VIBES_SHORT_PULSE, true);
}

static void shim_vibes_long_pulse(void) {
    pebble_rt_record_syscall(PEBBLE_SYS_VIBES_LONG_PULSE, true);
}

static void shim_vibes_double_pulse(void) {
    pebble_rt_record_syscall(PEBBLE_SYS_VIBES_DOUBLE_PULSE, true);
}

static void shim_vibes_enqueue_custom_pattern(pebble_vibe_pattern_t pattern) {
    (void)pattern;
    pebble_rt_record_syscall(PEBBLE_SYS_VIBES_ENQUEUE_CUSTOM_PATTERN, true);
}

static const char *shim_i18n_get_system_locale(void) {
    pebble_rt_record_syscall(PEBBLE_SYS_I18N_GET_SYSTEM_LOCALE, true);
    return "en_US";
}

void pebble_services_reset(void) {
    g_battery_handler = NULL;
}

void pebble_services_register_syscalls(void **table) {
    table[PEBBLE_SYS_BATTERY_STATE_SERVICE_PEEK] = (void *)shim_battery_state_service_peek;
    table[PEBBLE_SYS_BATTERY_STATE_SERVICE_SUBSCRIBE] = (void *)shim_battery_state_service_subscribe;
    table[PEBBLE_SYS_BATTERY_STATE_SERVICE_UNSUBSCRIBE] = (void *)shim_battery_state_service_unsubscribe;

    table[PEBBLE_SYS_VIBES_CANCEL] = (void *)shim_vibes_cancel;
    table[PEBBLE_SYS_VIBES_SHORT_PULSE] = (void *)shim_vibes_short_pulse;
    table[PEBBLE_SYS_VIBES_LONG_PULSE] = (void *)shim_vibes_long_pulse;
    table[PEBBLE_SYS_VIBES_DOUBLE_PULSE] = (void *)shim_vibes_double_pulse;
    table[PEBBLE_SYS_VIBES_ENQUEUE_CUSTOM_PATTERN] = (void *)shim_vibes_enqueue_custom_pattern;

    table[PEBBLE_SYS_I18N_GET_SYSTEM_LOCALE] = (void *)shim_i18n_get_system_locale;
}
