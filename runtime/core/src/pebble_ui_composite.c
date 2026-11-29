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

/* =========================================================================
 * StatusBarLayer & window_set_status_bar_icon (8 syscalls)
 * ========================================================================= */

#define PEBBLE_STATUS_BAR_HEIGHT 16

enum {
    PEBBLE_STATUS_BAR_SEP_NONE = 0u,
    PEBBLE_STATUS_BAR_SEP_DOTTED = 1u,
};

typedef struct pebble_status_bar_data {
    pebble_gcolor8_t bg_color;
    pebble_gcolor8_t fg_color;
    uint8_t separator_mode;
} pebble_status_bar_data_t;

typedef struct pebble_layer pebble_status_bar_layer_t;

static void status_bar_update_proc(pebble_layer_t *layer, pebble_gcontext_t *ctx) {
    const pebble_status_bar_data_t *sb =
        (const pebble_status_bar_data_t *)pebble_layer_get_data_internal(layer);
    if (sb == NULL || ctx == NULL) {
        return;
    }

    pebble_gcontext_state_t saved;
    pebble_gfx_save_state(ctx, &saved);

    pebble_grect_t bounds = pebble_layer_get_bounds_internal(layer);
    if (bounds.size.w <= 0 || bounds.size.h <= 0) {
        pebble_gfx_restore_state(ctx, &saved);
        return;
    }

    if (pebble_gcolor8_alpha(sb->bg_color) != 0u) {
        pebble_gfx_fill_box_internal(
            ctx,
            (pebble_grect_t){.origin = {0, 0}, .size = bounds.size},
            sb->bg_color);
    }

    pebble_tm_t now_tm;
    pebble_rt_epoch_to_tm(pebble_rt_current_epoch(), &now_tm);
    char time_buf[16];
    const char *fmt = pebble_clock_is_24h_style_internal() ? "%H:%M" : "%I:%M";
    (void)pebble_strftime_internal(time_buf, sizeof(time_buf), fmt, &now_tm);

    int16_t text_y = (bounds.size.h > 8) ? (int16_t)((bounds.size.h - 8) / 2) : 0;
    pebble_grect_t text_box = {
        .origin = {.x = 0, .y = text_y},
        .size = {.w = bounds.size.w, .h = (int16_t)(bounds.size.h - text_y)},
    };
    pebble_gfx_set_text_color_internal(ctx, sb->fg_color);
    pebble_font_draw_text(
        ctx,
        time_buf,
        (pebble_gfont_t)(uintptr_t)PEBBLE_FONT_SCALE_1X,
        text_box,
        PEBBLE_TEXT_OVERFLOW_FILL,
        PEBBLE_TEXT_ALIGN_CENTER);

    if (sb->separator_mode == PEBBLE_STATUS_BAR_SEP_DOTTED &&
        pebble_gcolor8_alpha(sb->fg_color) != 0u) {
        int32_t sep_y = (int32_t)bounds.size.h - 1;
        for (int32_t x = 0; x < (int32_t)bounds.size.w; x += 2) {
            pebble_gfx_plot_local(ctx, x, sep_y, sb->fg_color.argb);
        }
    }

    pebble_gfx_restore_state(ctx, &saved);
}

static pebble_status_bar_layer_t *shim_status_bar_layer_create(void) {
    pebble_rt_record_syscall(PEBBLE_SYS_STATUS_BAR_LAYER_CREATE, true);
    int16_t disp_w = 144;
    int16_t disp_h = 168;
    pebble_gfx_get_display_size(&disp_w, &disp_h);
    (void)disp_h;
    pebble_grect_t frame = {
        .origin = {.x = 0, .y = 0},
        .size = {.w = disp_w, .h = PEBBLE_STATUS_BAR_HEIGHT},
    };
    pebble_layer_t *layer =
        pebble_layer_create_with_data_internal(frame, sizeof(pebble_status_bar_data_t));
    if (layer == NULL) {
        return NULL;
    }
    pebble_status_bar_data_t *sb =
        (pebble_status_bar_data_t *)pebble_layer_get_data_internal(layer);
    sb->bg_color.argb = PEBBLE_GCOLOR_WHITE;
    sb->fg_color.argb = PEBBLE_GCOLOR_BLACK;
    sb->separator_mode = PEBBLE_STATUS_BAR_SEP_NONE;
    pebble_layer_set_update_proc_internal(layer, status_bar_update_proc);
    return layer;
}

static void shim_status_bar_layer_destroy(pebble_status_bar_layer_t *sb) {
    pebble_rt_record_syscall(PEBBLE_SYS_STATUS_BAR_LAYER_DESTROY, true);
    pebble_layer_destroy_internal(sb);
}

static pebble_layer_t *shim_status_bar_layer_get_layer(pebble_status_bar_layer_t *sb) {
    pebble_rt_record_syscall(PEBBLE_SYS_STATUS_BAR_LAYER_GET_LAYER, true);
    return sb;
}

static pebble_gcolor8_t shim_status_bar_layer_get_background_color(
    const pebble_status_bar_layer_t *sb) {
    pebble_rt_record_syscall(PEBBLE_SYS_STATUS_BAR_LAYER_GET_BACKGROUND_COLOR, true);
    const pebble_status_bar_data_t *d =
        (const pebble_status_bar_data_t *)pebble_layer_get_data_internal(sb);
    return (d != NULL) ? d->bg_color : (pebble_gcolor8_t){.argb = PEBBLE_GCOLOR_WHITE};
}

static pebble_gcolor8_t shim_status_bar_layer_get_foreground_color(
    const pebble_status_bar_layer_t *sb) {
    pebble_rt_record_syscall(PEBBLE_SYS_STATUS_BAR_LAYER_GET_FOREGROUND_COLOR, true);
    const pebble_status_bar_data_t *d =
        (const pebble_status_bar_data_t *)pebble_layer_get_data_internal(sb);
    return (d != NULL) ? d->fg_color : (pebble_gcolor8_t){.argb = PEBBLE_GCOLOR_BLACK};
}

static void shim_status_bar_layer_set_colors(
    pebble_status_bar_layer_t *sb,
    pebble_gcolor8_t background,
    pebble_gcolor8_t foreground) {
    pebble_rt_record_syscall(PEBBLE_SYS_STATUS_BAR_LAYER_SET_COLORS, true);
    pebble_status_bar_data_t *d = (pebble_status_bar_data_t *)pebble_layer_get_data_internal(sb);
    if (d != NULL) {
        d->bg_color = background;
        d->fg_color = foreground;
        pebble_ui_mark_dirty();
    }
}

static void shim_status_bar_layer_set_separator_mode(
    pebble_status_bar_layer_t *sb,
    uint8_t mode) {
    pebble_rt_record_syscall(PEBBLE_SYS_STATUS_BAR_LAYER_SET_SEPARATOR_MODE, true);
    pebble_status_bar_data_t *d = (pebble_status_bar_data_t *)pebble_layer_get_data_internal(sb);
    if (d != NULL) {
        d->separator_mode = mode;
        pebble_ui_mark_dirty();
    }
}

static void shim_window_set_status_bar_icon(
    pebble_window_t *window,
    const pebble_gbitmap_t *icon) {
    pebble_rt_record_syscall(PEBBLE_SYS_WINDOW_SET_STATUS_BAR_ICON, true);
    pebble_window_set_status_bar_icon_internal(window, icon);
}

/* =========================================================================
 * ActionBarLayer (12 syscalls)
 * ========================================================================= */

#define PEBBLE_ACTION_BAR_WIDTH 30

typedef struct pebble_action_bar_data {
    pebble_window_t *window;
    pebble_click_config_provider_t click_config_provider;
    void *context;
    const pebble_gbitmap_t *icons[3]; /* 0: UP, 1: SELECT, 2: DOWN */
    uint8_t press_anim[3];
    pebble_gcolor8_t bg_color;
} pebble_action_bar_data_t;

typedef struct pebble_layer pebble_action_bar_layer_t;

static int32_t action_bar_button_slot(uint8_t button_id) {
    if (button_id == PEBBLE_BUTTON_ID_UP) return 0;
    if (button_id == PEBBLE_BUTTON_ID_SELECT) return 1;
    if (button_id == PEBBLE_BUTTON_ID_DOWN) return 2;
    return -1;
}

static void action_bar_sync_window_clicks(pebble_action_bar_layer_t *ab) {
    pebble_action_bar_data_t *d = (pebble_action_bar_data_t *)pebble_layer_get_data_internal(ab);
    if (d == NULL || d->window == NULL) {
        return;
    }
    void *ctx = (d->context != NULL) ? d->context : (void *)ab;
    pebble_window_set_click_config_provider_internal(
        d->window, d->click_config_provider, ctx, true);
}

static void action_bar_detach_from_window(pebble_action_bar_layer_t *ab) {
    pebble_action_bar_data_t *d = (pebble_action_bar_data_t *)pebble_layer_get_data_internal(ab);
    if (d == NULL || d->window == NULL) {
        return;
    }
    pebble_window_t *win = d->window;
    d->window = NULL;
    pebble_layer_remove_from_parent_internal(ab);
    if (pebble_window_get_click_config_provider_internal(win) == d->click_config_provider) {
        pebble_window_set_click_config_provider_internal(win, NULL, NULL, false);
    }
    pebble_ui_mark_dirty();
}

static void action_bar_update_proc(pebble_layer_t *layer, pebble_gcontext_t *ctx) {
    const pebble_action_bar_data_t *d =
        (const pebble_action_bar_data_t *)pebble_layer_get_data_internal(layer);
    if (d == NULL || ctx == NULL) {
        return;
    }

    pebble_gcontext_state_t saved;
    pebble_gfx_save_state(ctx, &saved);

    pebble_grect_t bounds = pebble_layer_get_bounds_internal(layer);
    if (bounds.size.w <= 0 || bounds.size.h <= 0) {
        pebble_gfx_restore_state(ctx, &saved);
        return;
    }

    if (pebble_gcolor8_alpha(d->bg_color) != 0u) {
        pebble_gfx_fill_box_internal(
            ctx,
            (pebble_grect_t){.origin = {0, 0}, .size = bounds.size},
            d->bg_color);
    }

    uint32_t bg_luma = (uint32_t)pebble_gcolor8_r8(d->bg_color) +
                       (uint32_t)pebble_gcolor8_g8(d->bg_color) +
                       (uint32_t)pebble_gcolor8_b8(d->bg_color);
    bool dark_bg = (bg_luma < 384u);

    int16_t slot_h = (int16_t)(bounds.size.h / 3);
    for (int32_t i = 0; i < 3; ++i) {
        const pebble_gbitmap_t *icon = d->icons[i];
        if (icon == NULL || icon->bounds.size.w <= 0 || icon->bounds.size.h <= 0) {
            continue;
        }
        int16_t sy = (int16_t)(i * slot_h);
        int16_t sh = (i == 2) ? (int16_t)(bounds.size.h - sy) : slot_h;
        pebble_grect_t slot_rect = {
            .origin = {.x = 0, .y = sy},
            .size = {.w = bounds.size.w, .h = sh},
        };
        pebble_grect_t icon_rect = {
            .origin = {.x = 0, .y = 0},
            .size = icon->bounds.size,
        };
        pebble_grect_align_internal(&icon_rect, &slot_rect, PEBBLE_GALIGN_CENTER, false);
        uint8_t fmt = pebble_gbitmap_get_format_internal(icon);
        uint8_t comp = PEBBLE_GCOMP_OP_SET;
        if (fmt == PEBBLE_GBITMAP_FORMAT_1BIT) {
            comp = dark_bg ? PEBBLE_GCOMP_OP_SET : PEBBLE_GCOMP_OP_AND;
        }
        pebble_gfx_set_compositing_mode_internal(ctx, comp);
        pebble_bitmap_draw_in_rect(ctx, icon, icon_rect);
    }

    pebble_gfx_restore_state(ctx, &saved);
}

static pebble_action_bar_layer_t *shim_action_bar_layer_create(void) {
    pebble_rt_record_syscall(PEBBLE_SYS_ACTION_BAR_LAYER_CREATE, true);
    int16_t disp_w = 144;
    int16_t disp_h = 168;
    pebble_gfx_get_display_size(&disp_w, &disp_h);
    pebble_grect_t frame = {
        .origin = {.x = (int16_t)(disp_w - PEBBLE_ACTION_BAR_WIDTH), .y = 0},
        .size = {.w = PEBBLE_ACTION_BAR_WIDTH, .h = disp_h},
    };
    pebble_layer_t *layer =
        pebble_layer_create_with_data_internal(frame, sizeof(pebble_action_bar_data_t));
    if (layer == NULL) {
        return NULL;
    }
    pebble_action_bar_data_t *d =
        (pebble_action_bar_data_t *)pebble_layer_get_data_internal(layer);
    d->bg_color.argb = PEBBLE_GCOLOR_BLACK;
    pebble_layer_set_update_proc_internal(layer, action_bar_update_proc);
    return layer;
}

static void shim_action_bar_layer_destroy(pebble_action_bar_layer_t *ab) {
    pebble_rt_record_syscall(PEBBLE_SYS_ACTION_BAR_LAYER_DESTROY, true);
    if (ab == NULL) {
        return;
    }
    action_bar_detach_from_window(ab);
    pebble_layer_destroy_internal(ab);
}

static pebble_layer_t *shim_action_bar_layer_get_layer(pebble_action_bar_layer_t *ab) {
    pebble_rt_record_syscall(PEBBLE_SYS_ACTION_BAR_LAYER_GET_LAYER, true);
    return ab;
}

static void shim_action_bar_layer_set_context(pebble_action_bar_layer_t *ab, void *context) {
    pebble_rt_record_syscall(PEBBLE_SYS_ACTION_BAR_LAYER_SET_CONTEXT, true);
    pebble_action_bar_data_t *d = (pebble_action_bar_data_t *)pebble_layer_get_data_internal(ab);
    if (d != NULL) {
        d->context = context;
        action_bar_sync_window_clicks(ab);
    }
}

static void shim_action_bar_layer_set_click_config_provider(
    pebble_action_bar_layer_t *ab,
    pebble_click_config_provider_t provider) {
    pebble_rt_record_syscall(PEBBLE_SYS_ACTION_BAR_LAYER_SET_CLICK_CONFIG_PROVIDER, true);
    pebble_action_bar_data_t *d = (pebble_action_bar_data_t *)pebble_layer_get_data_internal(ab);
    if (d != NULL) {
        d->click_config_provider = provider;
        action_bar_sync_window_clicks(ab);
    }
}

static void action_bar_set_icon_common(
    pebble_action_bar_layer_t *ab,
    uint8_t button_id,
    const pebble_gbitmap_t *icon) {
    pebble_action_bar_data_t *d = (pebble_action_bar_data_t *)pebble_layer_get_data_internal(ab);
    int32_t slot = action_bar_button_slot(button_id);
    if (d == NULL || slot < 0) {
        return;
    }
    d->icons[slot] = icon;
    pebble_ui_mark_dirty();
}

static void shim_action_bar_layer_set_icon(
    pebble_action_bar_layer_t *ab,
    uint8_t button_id,
    const pebble_gbitmap_t *icon) {
    pebble_rt_record_syscall(PEBBLE_SYS_ACTION_BAR_LAYER_SET_ICON, true);
    action_bar_set_icon_common(ab, button_id, icon);
}

static void shim_action_bar_layer_set_icon_animated(
    pebble_action_bar_layer_t *ab,
    uint8_t button_id,
    const pebble_gbitmap_t *icon,
    bool animated) {
    (void)animated;
    pebble_rt_record_syscall(PEBBLE_SYS_ACTION_BAR_LAYER_SET_ICON_ANIMATED, true);
    action_bar_set_icon_common(ab, button_id, icon);
}

static void shim_action_bar_layer_clear_icon(
    pebble_action_bar_layer_t *ab,
    uint8_t button_id) {
    pebble_rt_record_syscall(PEBBLE_SYS_ACTION_BAR_LAYER_CLEAR_ICON, true);
    action_bar_set_icon_common(ab, button_id, NULL);
}

static void shim_action_bar_layer_add_to_window(
    pebble_action_bar_layer_t *ab,
    pebble_window_t *window) {
    pebble_rt_record_syscall(PEBBLE_SYS_ACTION_BAR_LAYER_ADD_TO_WINDOW, true);
    pebble_action_bar_data_t *d = (pebble_action_bar_data_t *)pebble_layer_get_data_internal(ab);
    if (d == NULL || window == NULL) {
        return;
    }
    if (d->window != NULL && d->window != window) {
        action_bar_detach_from_window(ab);
    }
    d->window = window;
    pebble_layer_t *root = pebble_window_get_root_layer_internal(window);
    if (root != NULL) {
        pebble_grect_t rb = pebble_layer_get_bounds_internal(root);
        pebble_grect_t fr = {
            .origin = {.x = (int16_t)(rb.size.w - PEBBLE_ACTION_BAR_WIDTH), .y = 0},
            .size = {.w = PEBBLE_ACTION_BAR_WIDTH, .h = rb.size.h},
        };
        pebble_layer_set_frame_internal(ab, fr);
        pebble_layer_add_child_internal(root, ab);
    }
    action_bar_sync_window_clicks(ab);
    pebble_ui_mark_dirty();
}

static void shim_action_bar_layer_remove_from_window(pebble_action_bar_layer_t *ab) {
    pebble_rt_record_syscall(PEBBLE_SYS_ACTION_BAR_LAYER_REMOVE_FROM_WINDOW, true);
    action_bar_detach_from_window(ab);
}

static void shim_action_bar_layer_set_background_color(
    pebble_action_bar_layer_t *ab,
    pebble_gcolor8_t bg_color) {
    pebble_rt_record_syscall(PEBBLE_SYS_ACTION_BAR_LAYER_SET_BACKGROUND_COLOR, true);
    pebble_action_bar_data_t *d = (pebble_action_bar_data_t *)pebble_layer_get_data_internal(ab);
    if (d != NULL) {
        d->bg_color = bg_color;
        pebble_ui_mark_dirty();
    }
}

static void shim_action_bar_layer_set_icon_press_animation(
    pebble_action_bar_layer_t *ab,
    uint8_t button_id,
    uint8_t animation) {
    pebble_rt_record_syscall(PEBBLE_SYS_ACTION_BAR_LAYER_SET_ICON_PRESS_ANIMATION, true);
    pebble_action_bar_data_t *d = (pebble_action_bar_data_t *)pebble_layer_get_data_internal(ab);
    int32_t slot = action_bar_button_slot(button_id);
    if (d != NULL && slot >= 0) {
        d->press_anim[slot] = animation;
    }
}

/* =========================================================================
 * RotBitmapLayer & graphics_draw_rotated_bitmap (10 syscalls)
 * ========================================================================= */

typedef struct pebble_rot_bitmap_data {
    pebble_gbitmap_t *bitmap;
    pebble_gpoint_t src_ic;
    int32_t rotation;
    pebble_gcolor8_t corner_clip_color;
    uint8_t compositing_mode;
} pebble_rot_bitmap_data_t;

typedef struct pebble_layer pebble_rot_bitmap_layer_t;

static uint32_t isqrt_ceil_u32(uint32_t n) {
    if (n == 0u) {
        return 0u;
    }
    uint32_t lo = 0u;
    uint32_t hi = (n < 65535u) ? n : 65535u;
    while (lo < hi) {
        uint32_t mid = lo + ((hi - lo) >> 1);
        if (mid * mid < n) {
            lo = mid + 1u;
        } else {
            hi = mid;
        }
    }
    return lo;
}

static int32_t div_round_65536(int32_t num) {
    if (num >= 0) {
        return (int32_t)(((uint32_t)num + 32768u) >> 16);
    }
    uint32_t mag = (uint32_t)(-(num + 1)) + 1u;
    return -(int32_t)((mag + 32768u) >> 16);
}

static int16_t rot_bitmap_calc_dim(const pebble_gbitmap_t *bitmap, pebble_gpoint_t src_ic) {
    if (bitmap == NULL || bitmap->bounds.size.w <= 0 || bitmap->bounds.size.h <= 0) {
        return 0;
    }
    int32_t bw = (int32_t)bitmap->bounds.size.w;
    int32_t bh = (int32_t)bitmap->bounds.size.h;
    int32_t cx[4] = {0, bw, 0, bw};
    int32_t cy[4] = {0, 0, bh, bh};
    uint32_t max_d2 = 0u;
    for (int32_t i = 0; i < 4; ++i) {
        int32_t dx = cx[i] - (int32_t)src_ic.x;
        int32_t dy = cy[i] - (int32_t)src_ic.y;
        uint32_t d2 = (uint32_t)(dx * dx + dy * dy);
        if (d2 > max_d2) {
            max_d2 = d2;
        }
    }
    uint32_t dim = isqrt_ceil_u32(4u * max_d2);
    if (dim > 1024u) {
        dim = 1024u;
    }
    return (int16_t)dim;
}

static void draw_rotated_bitmap_internal(
    pebble_gcontext_t *ctx,
    const pebble_gbitmap_t *src,
    pebble_gpoint_t src_ic,
    int32_t rotation,
    pebble_gpoint_t dest_ic,
    uint8_t comp,
    bool fill_oob,
    pebble_gcolor8_t oob_color,
    pebble_grect_t oob_bounds) {
    if (ctx == NULL || src == NULL || src->addr == NULL ||
        src->bounds.size.w <= 0 || src->bounds.size.h <= 0) {
        return;
    }

    pebble_gcontext_state_t st;
    pebble_gfx_save_state(ctx, &st);
    if (st.clip.size.w <= 0 || st.clip.size.h <= 0) {
        return;
    }

    int32_t clip_min_x = (int32_t)st.clip.origin.x - (int32_t)st.origin.x;
    int32_t clip_max_x = clip_min_x + (int32_t)st.clip.size.w - 1;
    int32_t clip_min_y = (int32_t)st.clip.origin.y - (int32_t)st.origin.y;
    int32_t clip_max_y = clip_min_y + (int32_t)st.clip.size.h - 1;

    int32_t s = pebble_sin_lookup_internal(rotation);
    int32_t c = pebble_cos_lookup_internal(rotation);
    int32_t bw = (int32_t)src->bounds.size.w;
    int32_t bh = (int32_t)src->bounds.size.h;
    int32_t bx = (int32_t)src->bounds.origin.x;
    int32_t by = (int32_t)src->bounds.origin.y;

    int32_t min_x = 0;
    int32_t max_x = -1;
    int32_t min_y = 0;
    int32_t max_y = -1;

    if (fill_oob) {
        min_x = (int32_t)oob_bounds.origin.x;
        max_x = (int32_t)oob_bounds.origin.x + (int32_t)oob_bounds.size.w - 1;
        min_y = (int32_t)oob_bounds.origin.y;
        max_y = (int32_t)oob_bounds.origin.y + (int32_t)oob_bounds.size.h - 1;
    } else {
        /* Forward-transform the 4 source corners to obtain a tight destination bbox. */
        int32_t scx[4] = {-src_ic.x, bw - 1 - src_ic.x, -src_ic.x, bw - 1 - src_ic.x};
        int32_t scy[4] = {-src_ic.y, -src_ic.y, bh - 1 - src_ic.y, bh - 1 - src_ic.y};
        for (int32_t i = 0; i < 4; ++i) {
            int32_t rx = (int32_t)dest_ic.x + div_round_65536(scx[i] * c - scy[i] * s);
            int32_t ry = (int32_t)dest_ic.y + div_round_65536(scx[i] * s + scy[i] * c);
            if (i == 0 || rx < min_x) min_x = rx;
            if (i == 0 || rx > max_x) max_x = rx;
            if (i == 0 || ry < min_y) min_y = ry;
            if (i == 0 || ry > max_y) max_y = ry;
        }
        min_x -= 1;
        max_x += 1;
        min_y -= 1;
        max_y += 1;
    }

    if (min_x < clip_min_x) min_x = clip_min_x;
    if (max_x > clip_max_x) max_x = clip_max_x;
    if (min_y < clip_min_y) min_y = clip_min_y;
    if (max_y > clip_max_y) max_y = clip_max_y;

    for (int32_t ly = min_y; ly <= max_y; ++ly) {
        int32_t dy = ly - (int32_t)dest_ic.y;
        int32_t dy_s = dy * s;
        int32_t dy_c = dy * c;
        for (int32_t lx = min_x; lx <= max_x; ++lx) {
            int32_t dx = lx - (int32_t)dest_ic.x;
            int32_t sx = (int32_t)src_ic.x + div_round_65536(dx * c + dy_s);
            int32_t sy = (int32_t)src_ic.y + div_round_65536(-dx * s + dy_c);
            if (sx >= 0 && sx < bw && sy >= 0 && sy < bh) {
                uint8_t argb = PEBBLE_GCOLOR_CLEAR;
                if (pebble_bitmap_sample_pixel(src, bx + sx, by + sy, comp, &argb)) {
                    pebble_gfx_plot_local(ctx, lx, ly, argb);
                }
            } else if (fill_oob) {
                pebble_gfx_plot_local(ctx, lx, ly, oob_color.argb);
            }
        }
    }
}

static void rot_bitmap_update_proc(pebble_layer_t *layer, pebble_gcontext_t *ctx) {
    const pebble_rot_bitmap_data_t *d =
        (const pebble_rot_bitmap_data_t *)pebble_layer_get_data_internal(layer);
    if (d == NULL || d->bitmap == NULL || ctx == NULL) {
        return;
    }
    pebble_grect_t bounds = pebble_layer_get_bounds_internal(layer);
    pebble_gpoint_t dest_ic = {
        .x = (int16_t)(bounds.size.w / 2),
        .y = (int16_t)(bounds.size.h / 2),
    };
    bool fill_oob = (pebble_gcolor8_alpha(d->corner_clip_color) != 0u);
    draw_rotated_bitmap_internal(
        ctx,
        d->bitmap,
        d->src_ic,
        d->rotation,
        dest_ic,
        d->compositing_mode,
        fill_oob,
        d->corner_clip_color,
        bounds);
}

static pebble_rot_bitmap_layer_t *shim_rot_bitmap_layer_create(pebble_gbitmap_t *bitmap) {
    pebble_rt_record_syscall(PEBBLE_SYS_ROT_BITMAP_LAYER_CREATE, true);
    pebble_gpoint_t src_ic = {0, 0};
    if (bitmap != NULL) {
        src_ic.x = (int16_t)(bitmap->bounds.size.w / 2);
        src_ic.y = (int16_t)(bitmap->bounds.size.h / 2);
    }
    int16_t dim = rot_bitmap_calc_dim(bitmap, src_ic);
    pebble_grect_t frame = {
        .origin = {.x = 0, .y = 0},
        .size = {.w = dim, .h = dim},
    };
    pebble_layer_t *layer =
        pebble_layer_create_with_data_internal(frame, sizeof(pebble_rot_bitmap_data_t));
    if (layer == NULL) {
        return NULL;
    }
    pebble_rot_bitmap_data_t *d =
        (pebble_rot_bitmap_data_t *)pebble_layer_get_data_internal(layer);
    d->bitmap = bitmap;
    d->src_ic = src_ic;
    d->rotation = 0;
    d->corner_clip_color.argb = PEBBLE_GCOLOR_CLEAR;
    d->compositing_mode = PEBBLE_GCOMP_OP_ASSIGN;
    pebble_layer_set_update_proc_internal(layer, rot_bitmap_update_proc);
    return layer;
}

static void shim_rot_bitmap_layer_destroy(pebble_rot_bitmap_layer_t *rb) {
    pebble_rt_record_syscall(PEBBLE_SYS_ROT_BITMAP_LAYER_DESTROY, true);
    pebble_layer_destroy_internal(rb);
}

static pebble_layer_t *shim_rot_bitmap_layer_get_layer(const pebble_rot_bitmap_layer_t *rb) {
    pebble_rt_record_syscall(PEBBLE_SYS_ROT_BITMAP_LAYER_GET_LAYER, true);
    return (pebble_layer_t *)rb;
}

static void shim_rot_bitmap_layer_set_corner_clip_color(
    pebble_rot_bitmap_layer_t *rb,
    pebble_gcolor8_t color) {
    pebble_rt_record_syscall(PEBBLE_SYS_ROT_BITMAP_LAYER_SET_CORNER_CLIP_COLOR, true);
    pebble_rot_bitmap_data_t *d = (pebble_rot_bitmap_data_t *)pebble_layer_get_data_internal(rb);
    if (d != NULL) {
        d->corner_clip_color = color;
        pebble_ui_mark_dirty();
    }
}

static void shim_rot_bitmap_layer_set_corner_clip_color_2bit(
    pebble_rot_bitmap_layer_t *rb,
    int32_t color2) {
    pebble_rt_record_syscall(PEBBLE_SYS_ROT_BITMAP_LAYER_SET_CORNER_CLIP_COLOR_2BIT, true);
    pebble_rot_bitmap_data_t *d = (pebble_rot_bitmap_data_t *)pebble_layer_get_data_internal(rb);
    if (d != NULL) {
        d->corner_clip_color.argb = pebble_gcolor2_to_8(color2);
        pebble_ui_mark_dirty();
    }
}

static void shim_rot_bitmap_layer_set_angle(pebble_rot_bitmap_layer_t *rb, int32_t angle) {
    pebble_rt_record_syscall(PEBBLE_SYS_ROT_BITMAP_LAYER_SET_ANGLE, true);
    pebble_rot_bitmap_data_t *d = (pebble_rot_bitmap_data_t *)pebble_layer_get_data_internal(rb);
    if (d != NULL) {
        d->rotation = angle;
        pebble_ui_mark_dirty();
    }
}

static void shim_rot_bitmap_layer_increment_angle(
    pebble_rot_bitmap_layer_t *rb,
    int32_t angle_change) {
    pebble_rt_record_syscall(PEBBLE_SYS_ROT_BITMAP_LAYER_INCREMENT_ANGLE, true);
    pebble_rot_bitmap_data_t *d = (pebble_rot_bitmap_data_t *)pebble_layer_get_data_internal(rb);
    if (d != NULL) {
        d->rotation += angle_change;
        pebble_ui_mark_dirty();
    }
}

static void shim_rot_bitmap_set_src_ic(pebble_rot_bitmap_layer_t *rb, pebble_gpoint_t ic) {
    pebble_rt_record_syscall(PEBBLE_SYS_ROT_BITMAP_SET_SRC_IC, true);
    pebble_rot_bitmap_data_t *d = (pebble_rot_bitmap_data_t *)pebble_layer_get_data_internal(rb);
    if (d == NULL) {
        return;
    }
    d->src_ic = ic;
    int16_t dim = rot_bitmap_calc_dim(d->bitmap, ic);
    pebble_grect_t fr = pebble_layer_get_frame_internal(rb);
    fr.size.w = dim;
    fr.size.h = dim;
    pebble_layer_set_frame_internal(rb, fr);
    pebble_ui_mark_dirty();
}

static void shim_rot_bitmap_set_compositing_mode(pebble_rot_bitmap_layer_t *rb, uint8_t mode) {
    pebble_rt_record_syscall(PEBBLE_SYS_ROT_BITMAP_SET_COMPOSITING_MODE, true);
    pebble_rot_bitmap_data_t *d = (pebble_rot_bitmap_data_t *)pebble_layer_get_data_internal(rb);
    if (d != NULL) {
        d->compositing_mode = mode;
        pebble_ui_mark_dirty();
    }
}

static void shim_graphics_draw_rotated_bitmap(
    pebble_gcontext_t *ctx,
    pebble_gbitmap_t *src,
    pebble_gpoint_t src_ic,
    int32_t rotation,
    pebble_gpoint_t dest_ic) {
    pebble_rt_record_syscall(PEBBLE_SYS_GRAPHICS_DRAW_ROTATED_BITMAP, true);
    if (ctx == NULL) {
        return;
    }
    uint8_t comp = pebble_gfx_get_compositing_mode(ctx);
    pebble_grect_t zero_rect = {{0, 0}, {0, 0}};
    pebble_gcolor8_t clear_color = {.argb = PEBBLE_GCOLOR_CLEAR};
    draw_rotated_bitmap_internal(
        ctx, src, src_ic, rotation, dest_ic, comp, false, clear_color, zero_rect);
}

/* =========================================================================
 * MenuLayer & menu_cell_* (21 syscalls)
 * ========================================================================= */

#define PEBBLE_MENU_CELL_BASIC_HEADER_HEIGHT 16
#define PEBBLE_MENU_CELL_BASIC_CELL_HEIGHT 44
#define PEBBLE_MENU_CELL_DATA_MAGIC 0x4D43454Cu

enum {
    PEBBLE_MENU_ROW_ALIGN_NONE = 0u,
    PEBBLE_MENU_ROW_ALIGN_CENTER = 1u,
    PEBBLE_MENU_ROW_ALIGN_TOP = 2u,
    PEBBLE_MENU_ROW_ALIGN_BOTTOM = 3u,
};

typedef struct pebble_menu_layer pebble_menu_layer_t;

typedef struct {
    uint16_t section;
    uint16_t row;
} pebble_menu_index_t;

typedef struct {
    uint16_t (*get_num_sections)(pebble_menu_layer_t *ml, void *ctx);
    uint16_t (*get_num_rows)(pebble_menu_layer_t *ml, uint16_t section_index, void *ctx);
    int16_t (*get_cell_height)(pebble_menu_layer_t *ml, pebble_menu_index_t *cell_index, void *ctx);
    int16_t (*get_header_height)(pebble_menu_layer_t *ml, uint16_t section_index, void *ctx);
    void (*draw_row)(
        pebble_gcontext_t *ctx,
        const pebble_layer_t *cell_layer,
        pebble_menu_index_t *cell_index,
        void *cb_ctx);
    void (*draw_header)(
        pebble_gcontext_t *ctx,
        const pebble_layer_t *cell_layer,
        uint16_t section_index,
        void *cb_ctx);
    void (*select_click)(pebble_menu_layer_t *ml, pebble_menu_index_t *cell_index, void *ctx);
    void (*select_long_click)(pebble_menu_layer_t *ml, pebble_menu_index_t *cell_index, void *ctx);
    void (*selection_changed)(
        pebble_menu_layer_t *ml,
        pebble_menu_index_t new_index,
        pebble_menu_index_t old_index,
        void *ctx);
    int16_t (*get_separator_height)(
        pebble_menu_layer_t *ml,
        pebble_menu_index_t *cell_index,
        void *ctx);
    void (*draw_separator)(
        pebble_gcontext_t *ctx,
        const pebble_layer_t *cell_layer,
        pebble_menu_index_t *cell_index,
        void *cb_ctx);
    void (*selection_will_change)(
        pebble_menu_layer_t *ml,
        pebble_menu_index_t *new_index,
        pebble_menu_index_t old_index,
        void *ctx);
    void (*draw_background)(
        pebble_gcontext_t *ctx,
        const pebble_layer_t *bg_layer,
        bool highlight,
        void *cb_ctx);
} pebble_menu_layer_callbacks_t;

_Static_assert(sizeof(pebble_menu_index_t) == 4u, "MenuIndex must be 4 bytes");
_Static_assert(
    sizeof(pebble_menu_layer_callbacks_t) == 13u * sizeof(void *),
    "MenuLayerCallbacks must have 13 function pointers");

typedef struct {
    pebble_menu_layer_t *menu_layer;
} pebble_menu_content_data_t;

typedef struct {
    uint32_t magic;
    bool is_highlighted;
} pebble_menu_cell_data_t;

struct pebble_menu_layer {
    pebble_scroll_layer_t *scroll_layer;
    pebble_layer_t *content_layer;
    pebble_layer_t *cell_layer;
    pebble_window_t *window;
    pebble_menu_layer_callbacks_t callbacks;
    void *callback_context;
    pebble_menu_index_t selection;
    pebble_gcolor8_t normal_bg;
    pebble_gcolor8_t normal_fg;
    pebble_gcolor8_t highlight_bg;
    pebble_gcolor8_t highlight_fg;
    bool center_focused;
    bool pad_bottom;
};

static int16_t menu_index_compare_internal(
    const pebble_menu_index_t *a,
    const pebble_menu_index_t *b) {
    if (a == NULL || b == NULL) {
        return 0;
    }
    if (a->section != b->section) {
        return (a->section > b->section) ? 1 : -1;
    }
    if (a->row != b->row) {
        return (a->row > b->row) ? 1 : -1;
    }
    return 0;
}

static uint16_t menu_get_num_sections(pebble_menu_layer_t *ml) {
    if (ml == NULL) {
        return 0u;
    }
    if (ml->callbacks.get_num_sections != NULL) {
        return ml->callbacks.get_num_sections(ml, ml->callback_context);
    }
    return 1u;
}

static uint16_t menu_get_num_rows(pebble_menu_layer_t *ml, uint16_t section) {
    if (ml == NULL || ml->callbacks.get_num_rows == NULL) {
        return 0u;
    }
    return ml->callbacks.get_num_rows(ml, section, ml->callback_context);
}

static int16_t menu_get_header_height(pebble_menu_layer_t *ml, uint16_t section) {
    if (ml == NULL || ml->callbacks.get_header_height == NULL) {
        return 0;
    }
    int16_t h = ml->callbacks.get_header_height(ml, section, ml->callback_context);
    return (h > 0) ? h : 0;
}

static int16_t menu_get_cell_height(pebble_menu_layer_t *ml, pebble_menu_index_t idx) {
    if (ml == NULL) {
        return PEBBLE_MENU_CELL_BASIC_CELL_HEIGHT;
    }
    if (ml->callbacks.get_cell_height != NULL) {
        int16_t h = ml->callbacks.get_cell_height(ml, &idx, ml->callback_context);
        return (h > 0) ? h : 0;
    }
    return PEBBLE_MENU_CELL_BASIC_CELL_HEIGHT;
}

static int16_t menu_get_separator_height(pebble_menu_layer_t *ml, pebble_menu_index_t idx) {
    if (ml == NULL || ml->callbacks.get_separator_height == NULL) {
        return 0;
    }
    int16_t h = ml->callbacks.get_separator_height(ml, &idx, ml->callback_context);
    return (h > 0) ? h : 0;
}

static bool menu_has_any_rows(pebble_menu_layer_t *ml, pebble_menu_index_t *first_out) {
    uint16_t n_sec = menu_get_num_sections(ml);
    for (uint16_t s = 0u; s < n_sec; ++s) {
        if (menu_get_num_rows(ml, s) > 0u) {
            if (first_out != NULL) {
                first_out->section = s;
                first_out->row = 0u;
            }
            return true;
        }
    }
    return false;
}

static bool menu_is_valid_index(pebble_menu_layer_t *ml, pebble_menu_index_t idx) {
    uint16_t n_sec = menu_get_num_sections(ml);
    if (idx.section >= n_sec) {
        return false;
    }
    return idx.row < menu_get_num_rows(ml, idx.section);
}

static bool menu_clamp_index(pebble_menu_layer_t *ml, pebble_menu_index_t *idx_io) {
    if (ml == NULL || idx_io == NULL) {
        return false;
    }
    uint16_t n_sec = menu_get_num_sections(ml);
    if (n_sec == 0u) {
        idx_io->section = 0u;
        idx_io->row = 0u;
        return false;
    }
    if (idx_io->section < n_sec) {
        uint16_t nr = menu_get_num_rows(ml, idx_io->section);
        if (nr > 0u) {
            if (idx_io->row >= nr) {
                idx_io->row = (uint16_t)(nr - 1u);
            }
            return true;
        }
    }
    /* Fall back to nearest non-empty section (preferring earlier, then later). */
    for (int32_t s = (int32_t)n_sec - 1; s >= 0; --s) {
        if ((uint16_t)s <= idx_io->section) {
            uint16_t nr = menu_get_num_rows(ml, (uint16_t)s);
            if (nr > 0u) {
                idx_io->section = (uint16_t)s;
                idx_io->row = (uint16_t)(nr - 1u);
                return true;
            }
        }
    }
    return menu_has_any_rows(ml, idx_io);
}

static int32_t menu_top_pad(const pebble_menu_layer_t *ml, int16_t viewport_h) {
    return (ml != NULL && ml->center_focused && viewport_h > 0) ? ((int32_t)viewport_h / 2) : 0;
}

static void menu_measure_and_locate(
    pebble_menu_layer_t *ml,
    pebble_menu_index_t target,
    int32_t *total_h_out,
    int32_t *target_y_out,
    int32_t *target_h_out,
    bool *found_out) {
    pebble_layer_t *sl_layer = pebble_scroll_layer_get_layer_internal(ml->scroll_layer);
    pebble_grect_t sl_frame = pebble_layer_get_frame_internal(sl_layer);
    int32_t pad = menu_top_pad(ml, sl_frame.size.h);
    int32_t y = pad;
    bool found = false;
    int32_t ty = pad;
    int32_t th = 0;

    uint16_t n_sec = menu_get_num_sections(ml);
    for (uint16_t s = 0u; s < n_sec; ++s) {
        y += (int32_t)menu_get_header_height(ml, s);
        uint16_t nr = menu_get_num_rows(ml, s);
        for (uint16_t r = 0u; r < nr; ++r) {
            pebble_menu_index_t idx = {.section = s, .row = r};
            int32_t ch = (int32_t)menu_get_cell_height(ml, idx);
            if (s == target.section && r == target.row) {
                ty = y;
                th = ch;
                found = true;
            }
            y += ch;
            y += (int32_t)menu_get_separator_height(ml, idx);
        }
    }

    int32_t bot_pad = pad;
    int32_t total = y + bot_pad;
    if (total < (int32_t)sl_frame.size.h) {
        total = (int32_t)sl_frame.size.h;
    }
    if (total > 32767) {
        total = 32767;
    }
    if (total_h_out != NULL) *total_h_out = total;
    if (target_y_out != NULL) *target_y_out = ty;
    if (target_h_out != NULL) *target_h_out = th;
    if (found_out != NULL) *found_out = found;
}

static void menu_sync_scroll_layout(pebble_menu_layer_t *ml, uint8_t align) {
    if (ml == NULL || ml->scroll_layer == NULL || ml->content_layer == NULL) {
        return;
    }
    pebble_layer_t *sl_layer = pebble_scroll_layer_get_layer_internal(ml->scroll_layer);
    pebble_grect_t sl_frame = pebble_layer_get_frame_internal(sl_layer);
    int16_t vw = sl_frame.size.w;
    int16_t vh = sl_frame.size.h;

    int32_t total_h = vh;
    int32_t row_y = 0;
    int32_t row_h = 0;
    bool found = false;
    menu_measure_and_locate(ml, ml->selection, &total_h, &row_y, &row_h, &found);

    pebble_gsize_t csize = {.w = vw, .h = (int16_t)total_h};
    pebble_scroll_layer_set_content_size_internal(ml->scroll_layer, csize);
    pebble_layer_set_frame_internal(
        ml->content_layer,
        (pebble_grect_t){.origin = {0, 0}, .size = csize});

    if (!found || vh <= 0) {
        return;
    }

    uint8_t eff_align = ml->center_focused ? PEBBLE_MENU_ROW_ALIGN_CENTER : align;
    pebble_gpoint_t cur_off = pebble_scroll_layer_get_content_offset_internal(ml->scroll_layer);
    int32_t off_y = (int32_t)cur_off.y;
    int32_t view_top = -off_y;
    int32_t view_bot = view_top + (int32_t)vh;

    if (eff_align == PEBBLE_MENU_ROW_ALIGN_CENTER) {
        off_y = -((row_y + row_h / 2) - ((int32_t)vh / 2));
    } else if (eff_align == PEBBLE_MENU_ROW_ALIGN_TOP) {
        off_y = -row_y;
    } else if (eff_align == PEBBLE_MENU_ROW_ALIGN_BOTTOM) {
        off_y = -(row_y + row_h - (int32_t)vh);
    } else {
        /* Edge-scrolling (MenuRowAlignNone) */
        if (row_y < view_top) {
            off_y = -row_y;
            if (ml->selection.section == 0u && ml->selection.row == 0u) {
                off_y = 0;
            }
        } else if (row_y + row_h > view_bot) {
            off_y = -(row_y + row_h - (int32_t)vh);
        }
    }

    if (off_y > 32767) off_y = 32767;
    if (off_y < -32768) off_y = -32768;
    pebble_scroll_layer_set_content_offset_internal(
        ml->scroll_layer, (pebble_gpoint_t){.x = cur_off.x, .y = (int16_t)off_y});
}

static void menu_layer_reload_data_internal(pebble_menu_layer_t *ml) {
    if (ml == NULL) {
        return;
    }
    (void)menu_clamp_index(ml, &ml->selection);
    menu_sync_scroll_layout(
        ml, ml->center_focused ? PEBBLE_MENU_ROW_ALIGN_CENTER : PEBBLE_MENU_ROW_ALIGN_NONE);
    pebble_ui_mark_dirty();
}

static void menu_layer_set_selected_index_internal(
    pebble_menu_layer_t *ml,
    pebble_menu_index_t index,
    uint8_t align) {
    if (ml == NULL) {
        return;
    }
    if (!menu_clamp_index(ml, &index)) {
        return;
    }
    pebble_menu_index_t old = ml->selection;
    bool changed = (menu_index_compare_internal(&index, &old) != 0);
    ml->selection = index;
    menu_sync_scroll_layout(ml, align);
    if (changed && ml->callbacks.selection_changed != NULL) {
        ml->callbacks.selection_changed(ml, ml->selection, old, ml->callback_context);
    }
    pebble_ui_mark_dirty();
}

static bool menu_step_index(
    pebble_menu_layer_t *ml,
    pebble_menu_index_t cur,
    bool up,
    pebble_menu_index_t *next_out) {
    uint16_t n_sec = menu_get_num_sections(ml);
    if (n_sec == 0u) {
        return false;
    }
    if (!up) {
        uint16_t nr = (cur.section < n_sec) ? menu_get_num_rows(ml, cur.section) : 0u;
        if ((uint32_t)cur.row + 1u < (uint32_t)nr) {
            next_out->section = cur.section;
            next_out->row = (uint16_t)(cur.row + 1u);
            return true;
        }
        for (uint16_t s = (uint16_t)(cur.section + 1u); s < n_sec; ++s) {
            if (menu_get_num_rows(ml, s) > 0u) {
                next_out->section = s;
                next_out->row = 0u;
                return true;
            }
        }
        return false;
    } else {
        if (cur.row > 0u) {
            next_out->section = cur.section;
            next_out->row = (uint16_t)(cur.row - 1u);
            return true;
        }
        for (int32_t s = (int32_t)cur.section - 1; s >= 0; --s) {
            uint16_t nr = menu_get_num_rows(ml, (uint16_t)s);
            if (nr > 0u) {
                next_out->section = (uint16_t)s;
                next_out->row = (uint16_t)(nr - 1u);
                return true;
            }
        }
        return false;
    }
}

static void menu_layer_set_selected_next_internal(
    pebble_menu_layer_t *ml,
    bool up,
    uint8_t align) {
    if (ml == NULL) {
        return;
    }
    pebble_menu_index_t old = ml->selection;
    pebble_menu_index_t next = old;
    if (!menu_step_index(ml, old, up, &next)) {
        return;
    }
    if (ml->callbacks.selection_will_change != NULL) {
        ml->callbacks.selection_will_change(ml, &next, old, ml->callback_context);
    }
    if (!menu_is_valid_index(ml, next)) {
        return;
    }
    bool changed = (menu_index_compare_internal(&next, &old) != 0);
    ml->selection = next;
    menu_sync_scroll_layout(ml, align);
    if (changed && ml->callbacks.selection_changed != NULL) {
        ml->callbacks.selection_changed(ml, ml->selection, old, ml->callback_context);
    }
    pebble_ui_mark_dirty();
}

static void menu_up_click_handler(pebble_click_recognizer_ref_t rec, void *ctx) {
    (void)rec;
    pebble_menu_layer_t *ml = (pebble_menu_layer_t *)ctx;
    if (ml == NULL) {
        return;
    }
    uint8_t align = ml->center_focused ? PEBBLE_MENU_ROW_ALIGN_CENTER : PEBBLE_MENU_ROW_ALIGN_NONE;
    menu_layer_set_selected_next_internal(ml, true, align);
}

static void menu_down_click_handler(pebble_click_recognizer_ref_t rec, void *ctx) {
    (void)rec;
    pebble_menu_layer_t *ml = (pebble_menu_layer_t *)ctx;
    if (ml == NULL) {
        return;
    }
    uint8_t align = ml->center_focused ? PEBBLE_MENU_ROW_ALIGN_CENTER : PEBBLE_MENU_ROW_ALIGN_NONE;
    menu_layer_set_selected_next_internal(ml, false, align);
}

static void menu_select_click_handler(pebble_click_recognizer_ref_t rec, void *ctx) {
    (void)rec;
    pebble_menu_layer_t *ml = (pebble_menu_layer_t *)ctx;
    if (ml == NULL || ml->callbacks.select_click == NULL) {
        return;
    }
    if (!menu_is_valid_index(ml, ml->selection)) {
        return;
    }
    pebble_menu_index_t idx = ml->selection;
    ml->callbacks.select_click(ml, &idx, ml->callback_context);
}

static void menu_select_long_click_handler(pebble_click_recognizer_ref_t rec, void *ctx) {
    (void)rec;
    pebble_menu_layer_t *ml = (pebble_menu_layer_t *)ctx;
    if (ml == NULL || ml->callbacks.select_long_click == NULL) {
        return;
    }
    if (!menu_is_valid_index(ml, ml->selection)) {
        return;
    }
    pebble_menu_index_t idx = ml->selection;
    ml->callbacks.select_long_click(ml, &idx, ml->callback_context);
}

static void menu_layer_click_config_provider(void *ctx) {
    pebble_menu_layer_t *ml = (pebble_menu_layer_t *)ctx;
    if (ml == NULL) {
        return;
    }
    pebble_ui_set_single_click_internal(PEBBLE_BUTTON_ID_UP, menu_up_click_handler, ml);
    pebble_ui_set_single_click_internal(PEBBLE_BUTTON_ID_DOWN, menu_down_click_handler, ml);
    pebble_ui_set_single_click_internal(PEBBLE_BUTTON_ID_SELECT, menu_select_click_handler, ml);
    if (ml->callbacks.select_long_click != NULL) {
        pebble_ui_set_long_click_internal(
            PEBBLE_BUTTON_ID_SELECT, 500u, menu_select_long_click_handler, NULL, ml);
    }
}

static void menu_content_update_proc(pebble_layer_t *layer, pebble_gcontext_t *ctx) {
    const pebble_menu_content_data_t *cd =
        (const pebble_menu_content_data_t *)pebble_layer_get_data_internal(layer);
    if (cd == NULL || cd->menu_layer == NULL || ctx == NULL) {
        return;
    }
    pebble_menu_layer_t *ml = cd->menu_layer;
    pebble_layer_t *sl_layer = pebble_scroll_layer_get_layer_internal(ml->scroll_layer);
    pebble_grect_t sl_frame = pebble_layer_get_frame_internal(sl_layer);
    int16_t vw = sl_frame.size.w;
    if (vw <= 0 || sl_frame.size.h <= 0) {
        return;
    }

    pebble_gcontext_state_t base_state;
    pebble_gfx_save_state(ctx, &base_state);
    pebble_gpoint_t base_origin = base_state.origin;
    pebble_grect_t base_clip = base_state.clip;
    if (base_clip.size.w <= 0 || base_clip.size.h <= 0) {
        return;
    }

    pebble_menu_cell_data_t *cell_data =
        (pebble_menu_cell_data_t *)pebble_layer_get_data_internal(ml->cell_layer);

    /* Fill menu background across the visible clip area. */
    pebble_grect_t bg_local = {
        .origin = {
            .x = (int16_t)(base_clip.origin.x - base_origin.x),
            .y = (int16_t)(base_clip.origin.y - base_origin.y),
        },
        .size = base_clip.size,
    };
    if (ml->callbacks.draw_background != NULL) {
        pebble_layer_set_frame_internal(ml->cell_layer, bg_local);
        pebble_layer_set_bounds_internal(
            ml->cell_layer, (pebble_grect_t){.origin = {0, 0}, .size = bg_local.size});
        if (cell_data != NULL) cell_data->is_highlighted = false;
        pebble_gfx_set_layer_transform(
            ctx,
            (pebble_gpoint_t){
                .x = (int16_t)(base_origin.x + bg_local.origin.x),
                .y = (int16_t)(base_origin.y + bg_local.origin.y),
            },
            base_clip);
        pebble_gfx_set_fill_color_internal(ctx, ml->normal_bg);
        pebble_gfx_set_text_color_internal(ctx, ml->normal_fg);
        pebble_gfx_set_stroke_color_internal(ctx, ml->normal_fg);
        ml->callbacks.draw_background(ctx, ml->cell_layer, false, ml->callback_context);
    } else if (pebble_gcolor8_alpha(ml->normal_bg) != 0u) {
        pebble_gfx_fill_box_internal(ctx, bg_local, ml->normal_bg);
    }

    int32_t y = menu_top_pad(ml, sl_frame.size.h);
    uint16_t n_sec = menu_get_num_sections(ml);

    for (uint16_t s = 0u; s < n_sec; ++s) {
        int16_t hh = menu_get_header_height(ml, s);
        if (hh > 0 && ml->callbacks.draw_header != NULL) {
            pebble_grect_t screen_r = {
                .origin = {.x = base_origin.x, .y = (int16_t)(base_origin.y + y)},
                .size = {.w = vw, .h = hh},
            };
            pebble_grect_t cell_clip = pebble_rect_intersect(base_clip, screen_r);
            if (cell_clip.size.w > 0 && cell_clip.size.h > 0) {
                pebble_layer_set_frame_internal(
                    ml->cell_layer,
                    (pebble_grect_t){.origin = {0, (int16_t)y}, .size = {vw, hh}});
                pebble_layer_set_bounds_internal(
                    ml->cell_layer,
                    (pebble_grect_t){.origin = {0, 0}, .size = {vw, hh}});
                if (cell_data != NULL) cell_data->is_highlighted = false;
                pebble_gfx_set_layer_transform(ctx, screen_r.origin, cell_clip);
                pebble_gfx_set_fill_color_internal(ctx, ml->normal_bg);
                pebble_gfx_set_text_color_internal(ctx, ml->normal_fg);
                pebble_gfx_set_stroke_color_internal(ctx, ml->normal_fg);
                ml->callbacks.draw_header(ctx, ml->cell_layer, s, ml->callback_context);
            }
        }
        y += (int32_t)hh;

        uint16_t nr = menu_get_num_rows(ml, s);
        for (uint16_t r = 0u; r < nr; ++r) {
            pebble_menu_index_t idx = {.section = s, .row = r};
            int16_t ch = menu_get_cell_height(ml, idx);
            bool hl = (s == ml->selection.section && r == ml->selection.row);
            if (ch > 0 && ml->callbacks.draw_row != NULL) {
                pebble_grect_t screen_r = {
                    .origin = {.x = base_origin.x, .y = (int16_t)(base_origin.y + y)},
                    .size = {.w = vw, .h = ch},
                };
                pebble_grect_t cell_clip = pebble_rect_intersect(base_clip, screen_r);
                if (cell_clip.size.w > 0 && cell_clip.size.h > 0) {
                    pebble_layer_set_frame_internal(
                        ml->cell_layer,
                        (pebble_grect_t){.origin = {0, (int16_t)y}, .size = {vw, ch}});
                    pebble_layer_set_bounds_internal(
                        ml->cell_layer,
                        (pebble_grect_t){.origin = {0, 0}, .size = {vw, ch}});
                    if (cell_data != NULL) cell_data->is_highlighted = hl;
                    pebble_gfx_set_layer_transform(ctx, screen_r.origin, cell_clip);

                    pebble_gcolor8_t bg = hl ? ml->highlight_bg : ml->normal_bg;
                    pebble_gcolor8_t fg = hl ? ml->highlight_fg : ml->normal_fg;

                    if (ml->callbacks.draw_background != NULL) {
                        pebble_gfx_set_fill_color_internal(ctx, bg);
                        pebble_gfx_set_text_color_internal(ctx, fg);
                        pebble_gfx_set_stroke_color_internal(ctx, fg);
                        ml->callbacks.draw_background(ctx, ml->cell_layer, hl, ml->callback_context);
                    } else if (pebble_gcolor8_alpha(bg) != 0u) {
                        pebble_gfx_fill_box_internal(
                            ctx, (pebble_grect_t){.origin = {0, 0}, .size = {vw, ch}}, bg);
                    }

                    pebble_gfx_set_fill_color_internal(ctx, bg);
                    pebble_gfx_set_text_color_internal(ctx, fg);
                    pebble_gfx_set_stroke_color_internal(ctx, fg);
                    ml->callbacks.draw_row(ctx, ml->cell_layer, &idx, ml->callback_context);
                }
            }
            y += (int32_t)ch;

            int16_t sh = menu_get_separator_height(ml, idx);
            if (sh > 0 && ml->callbacks.draw_separator != NULL) {
                pebble_grect_t screen_r = {
                    .origin = {.x = base_origin.x, .y = (int16_t)(base_origin.y + y)},
                    .size = {.w = vw, .h = sh},
                };
                pebble_grect_t cell_clip = pebble_rect_intersect(base_clip, screen_r);
                if (cell_clip.size.w > 0 && cell_clip.size.h > 0) {
                    pebble_layer_set_frame_internal(
                        ml->cell_layer,
                        (pebble_grect_t){.origin = {0, (int16_t)y}, .size = {vw, sh}});
                    pebble_layer_set_bounds_internal(
                        ml->cell_layer,
                        (pebble_grect_t){.origin = {0, 0}, .size = {vw, sh}});
                    if (cell_data != NULL) cell_data->is_highlighted = false;
                    pebble_gfx_set_layer_transform(ctx, screen_r.origin, cell_clip);
                    pebble_gfx_set_fill_color_internal(ctx, ml->normal_bg);
                    pebble_gfx_set_text_color_internal(ctx, ml->normal_fg);
                    pebble_gfx_set_stroke_color_internal(ctx, ml->normal_fg);
                    ml->callbacks.draw_separator(ctx, ml->cell_layer, &idx, ml->callback_context);
                }
            }
            y += (int32_t)sh;
        }
    }

    pebble_gfx_restore_state(ctx, &base_state);
}

static pebble_menu_layer_t *menu_layer_create_internal(pebble_grect_t frame) {
    pebble_menu_layer_t *ml = (pebble_menu_layer_t *)pebble_app_calloc(1u, sizeof(*ml));
    if (ml == NULL) {
        return NULL;
    }
    ml->scroll_layer = pebble_scroll_layer_create_internal(frame);
    ml->content_layer = pebble_layer_create_with_data_internal(
        (pebble_grect_t){.origin = {0, 0}, .size = frame.size},
        sizeof(pebble_menu_content_data_t));
    ml->cell_layer = pebble_layer_create_with_data_internal(
        (pebble_grect_t){.origin = {0, 0}, .size = {frame.size.w, PEBBLE_MENU_CELL_BASIC_CELL_HEIGHT}},
        sizeof(pebble_menu_cell_data_t));
    if (ml->scroll_layer == NULL || ml->content_layer == NULL || ml->cell_layer == NULL) {
        if (ml->cell_layer != NULL) pebble_layer_destroy_internal(ml->cell_layer);
        if (ml->content_layer != NULL) pebble_layer_destroy_internal(ml->content_layer);
        if (ml->scroll_layer != NULL) pebble_scroll_layer_destroy_internal(ml->scroll_layer);
        pebble_app_free(ml);
        return NULL;
    }

    pebble_menu_content_data_t *cd =
        (pebble_menu_content_data_t *)pebble_layer_get_data_internal(ml->content_layer);
    cd->menu_layer = ml;
    pebble_layer_set_clips_internal(ml->content_layer, false);
    pebble_layer_set_update_proc_internal(ml->content_layer, menu_content_update_proc);
    pebble_scroll_layer_add_child_internal(ml->scroll_layer, ml->content_layer);

    pebble_menu_cell_data_t *cell_d =
        (pebble_menu_cell_data_t *)pebble_layer_get_data_internal(ml->cell_layer);
    cell_d->magic = PEBBLE_MENU_CELL_DATA_MAGIC;
    cell_d->is_highlighted = false;

    ml->normal_bg.argb = PEBBLE_GCOLOR_WHITE;
    ml->normal_fg.argb = PEBBLE_GCOLOR_BLACK;
    ml->highlight_bg.argb = PEBBLE_GCOLOR_BLACK;
    ml->highlight_fg.argb = PEBBLE_GCOLOR_WHITE;
    ml->center_focused = false;
    ml->pad_bottom = true;
    return ml;
}

static void menu_layer_destroy_internal(pebble_menu_layer_t *ml) {
    if (ml == NULL) {
        return;
    }
    if (ml->window != NULL &&
        pebble_window_get_click_config_provider_internal(ml->window) ==
            menu_layer_click_config_provider) {
        pebble_window_set_click_config_provider_internal(ml->window, NULL, NULL, false);
    }
    if (ml->cell_layer != NULL) {
        pebble_layer_destroy_internal(ml->cell_layer);
    }
    if (ml->content_layer != NULL) {
        pebble_layer_destroy_internal(ml->content_layer);
    }
    if (ml->scroll_layer != NULL) {
        pebble_scroll_layer_destroy_internal(ml->scroll_layer);
    }
    pebble_app_free(ml);
}

static void menu_cell_basic_draw_internal(
    pebble_gcontext_t *ctx,
    const pebble_layer_t *cell_layer,
    const char *title,
    const char *subtitle,
    pebble_gbitmap_t *icon) {
    if (ctx == NULL || cell_layer == NULL) {
        return;
    }
    pebble_grect_t bounds = pebble_layer_get_bounds_internal(cell_layer);
    int16_t w = bounds.size.w;
    int16_t h = bounds.size.h;
    if (w <= 0 || h <= 0) {
        return;
    }

    int16_t x = 5;
    if (icon != NULL && icon->bounds.size.w > 0 && icon->bounds.size.h > 0) {
        int16_t iw = icon->bounds.size.w;
        int16_t ih = icon->bounds.size.h;
        int16_t iy = (int16_t)((h - ih) / 2);
        uint8_t saved_comp = pebble_gfx_get_compositing_mode(ctx);
        uint8_t fmt = pebble_gbitmap_get_format_internal(icon);
        if (fmt != PEBBLE_GBITMAP_FORMAT_1BIT) {
            pebble_gfx_set_compositing_mode_internal(ctx, PEBBLE_GCOMP_OP_SET);
        }
        pebble_bitmap_draw_in_rect(
            ctx, icon, (pebble_grect_t){.origin = {.x = x, .y = iy}, .size = {.w = iw, .h = ih}});
        pebble_gfx_set_compositing_mode_internal(ctx, saved_comp);
        x = (int16_t)(x + iw + 5);
    }

    int16_t tw = (int16_t)(w - x - 5);
    if (tw <= 0) {
        return;
    }

    if (title != NULL && subtitle != NULL) {
        bool big_title = (h >= 34);
        pebble_gfont_t tfont =
            (pebble_gfont_t)(uintptr_t)(big_title ? PEBBLE_FONT_SCALE_2X : PEBBLE_FONT_SCALE_1X);
        int16_t ty = big_title ? 6 : 3;
        int16_t th = big_title ? 18 : 10;
        int16_t sy = big_title ? (int16_t)(ty + 20) : (int16_t)(h / 2 + 1);
        int16_t sh = (int16_t)(h - sy);
        if (sh < 8) sh = 8;
        pebble_font_draw_text(
            ctx,
            title,
            tfont,
            (pebble_grect_t){.origin = {x, ty}, .size = {tw, th}},
            PEBBLE_TEXT_OVERFLOW_TRAILING_ELLIPSIS,
            PEBBLE_TEXT_ALIGN_LEFT);
        pebble_font_draw_text(
            ctx,
            subtitle,
            (pebble_gfont_t)(uintptr_t)PEBBLE_FONT_SCALE_1X,
            (pebble_grect_t){.origin = {x, sy}, .size = {tw, sh}},
            PEBBLE_TEXT_OVERFLOW_TRAILING_ELLIPSIS,
            PEBBLE_TEXT_ALIGN_LEFT);
    } else if (title != NULL) {
        bool big_title = (h >= 24);
        int16_t fh = big_title ? 16 : 8;
        int16_t ty = (h > fh) ? (int16_t)((h - fh) / 2) : 0;
        pebble_gfont_t tfont =
            (pebble_gfont_t)(uintptr_t)(big_title ? PEBBLE_FONT_SCALE_2X : PEBBLE_FONT_SCALE_1X);
        pebble_font_draw_text(
            ctx,
            title,
            tfont,
            (pebble_grect_t){.origin = {x, ty}, .size = {tw, (int16_t)(h - ty)}},
            PEBBLE_TEXT_OVERFLOW_TRAILING_ELLIPSIS,
            PEBBLE_TEXT_ALIGN_LEFT);
    } else if (subtitle != NULL) {
        int16_t sy = (h > 8) ? (int16_t)((h - 8) / 2) : 0;
        pebble_font_draw_text(
            ctx,
            subtitle,
            (pebble_gfont_t)(uintptr_t)PEBBLE_FONT_SCALE_1X,
            (pebble_grect_t){.origin = {x, sy}, .size = {tw, (int16_t)(h - sy)}},
            PEBBLE_TEXT_OVERFLOW_TRAILING_ELLIPSIS,
            PEBBLE_TEXT_ALIGN_LEFT);
    }
}

static void menu_cell_basic_header_draw_internal(
    pebble_gcontext_t *ctx,
    const pebble_layer_t *cell_layer,
    const char *title) {
    if (ctx == NULL || cell_layer == NULL || title == NULL) {
        return;
    }
    pebble_grect_t bounds = pebble_layer_get_bounds_internal(cell_layer);
    int16_t w = bounds.size.w;
    int16_t h = bounds.size.h;
    if (w <= 10 || h <= 0) {
        return;
    }
    int16_t ty = (h > 8) ? (int16_t)((h - 8) / 2) : 0;
    pebble_font_draw_text(
        ctx,
        title,
        (pebble_gfont_t)(uintptr_t)PEBBLE_FONT_SCALE_1X,
        (pebble_grect_t){.origin = {5, ty}, .size = {(int16_t)(w - 10), (int16_t)(h - ty)}},
        PEBBLE_TEXT_OVERFLOW_TRAILING_ELLIPSIS,
        PEBBLE_TEXT_ALIGN_LEFT);
}

static pebble_menu_layer_t *shim_menu_layer_create(pebble_grect_t frame) {
    pebble_rt_record_syscall(PEBBLE_SYS_MENU_LAYER_CREATE, true);
    return menu_layer_create_internal(frame);
}

static void shim_menu_layer_destroy(pebble_menu_layer_t *ml) {
    pebble_rt_record_syscall(PEBBLE_SYS_MENU_LAYER_DESTROY, true);
    menu_layer_destroy_internal(ml);
}

static pebble_layer_t *shim_menu_layer_get_layer(const pebble_menu_layer_t *ml) {
    pebble_rt_record_syscall(PEBBLE_SYS_MENU_LAYER_GET_LAYER, true);
    return (ml != NULL) ? pebble_scroll_layer_get_layer_internal(ml->scroll_layer) : NULL;
}

static pebble_scroll_layer_t *shim_menu_layer_get_scroll_layer(const pebble_menu_layer_t *ml) {
    pebble_rt_record_syscall(PEBBLE_SYS_MENU_LAYER_GET_SCROLL_LAYER, true);
    return (ml != NULL) ? ml->scroll_layer : NULL;
}

static void shim_menu_layer_set_callbacks(
    pebble_menu_layer_t *ml,
    void *callback_context,
    pebble_menu_layer_callbacks_t callbacks) {
    pebble_rt_record_syscall(PEBBLE_SYS_MENU_LAYER_SET_CALLBACKS, true);
    if (ml == NULL) {
        return;
    }
    ml->callback_context = callback_context;
    ml->callbacks = callbacks;
    if (ml->window != NULL) {
        pebble_ui_reconfigure_clicks_for_window(ml->window);
    }
    menu_layer_reload_data_internal(ml);
}

static void shim_menu_layer_set_click_config_onto_window(
    pebble_menu_layer_t *ml,
    pebble_window_t *window) {
    pebble_rt_record_syscall(PEBBLE_SYS_MENU_LAYER_SET_CLICK_CONFIG_ONTO_WINDOW, true);
    if (ml == NULL || window == NULL) {
        return;
    }
    ml->window = window;
    pebble_window_set_click_config_provider_internal(
        window, menu_layer_click_config_provider, ml, true);
}

static void shim_menu_layer_set_selected_next(
    pebble_menu_layer_t *ml,
    bool up,
    uint8_t scroll_align,
    bool animated) {
    (void)animated;
    pebble_rt_record_syscall(PEBBLE_SYS_MENU_LAYER_SET_SELECTED_NEXT, true);
    menu_layer_set_selected_next_internal(ml, up, scroll_align);
}

static void shim_menu_layer_set_selected_index(
    pebble_menu_layer_t *ml,
    pebble_menu_index_t index,
    uint8_t scroll_align,
    bool animated) {
    (void)animated;
    pebble_rt_record_syscall(PEBBLE_SYS_MENU_LAYER_SET_SELECTED_INDEX, true);
    menu_layer_set_selected_index_internal(ml, index, scroll_align);
}

static pebble_menu_index_t shim_menu_layer_get_selected_index(const pebble_menu_layer_t *ml) {
    pebble_rt_record_syscall(PEBBLE_SYS_MENU_LAYER_GET_SELECTED_INDEX, true);
    if (ml == NULL) {
        return (pebble_menu_index_t){0u, 0u};
    }
    return ml->selection;
}

static bool shim_menu_layer_is_index_selected(
    const pebble_menu_layer_t *ml,
    pebble_menu_index_t *index) {
    pebble_rt_record_syscall(PEBBLE_SYS_MENU_LAYER_IS_INDEX_SELECTED, true);
    if (ml == NULL || index == NULL) {
        return false;
    }
    return menu_index_compare_internal(&ml->selection, index) == 0;
}

static void shim_menu_layer_reload_data(pebble_menu_layer_t *ml) {
    pebble_rt_record_syscall(PEBBLE_SYS_MENU_LAYER_RELOAD_DATA, true);
    menu_layer_reload_data_internal(ml);
}

static void shim_menu_layer_set_normal_colors(
    pebble_menu_layer_t *ml,
    pebble_gcolor8_t background,
    pebble_gcolor8_t foreground) {
    pebble_rt_record_syscall(PEBBLE_SYS_MENU_LAYER_SET_NORMAL_COLORS, true);
    if (ml != NULL) {
        ml->normal_bg = background;
        ml->normal_fg = foreground;
        pebble_ui_mark_dirty();
    }
}

static void shim_menu_layer_set_highlight_colors(
    pebble_menu_layer_t *ml,
    pebble_gcolor8_t background,
    pebble_gcolor8_t foreground) {
    pebble_rt_record_syscall(PEBBLE_SYS_MENU_LAYER_SET_HIGHLIGHT_COLORS, true);
    if (ml != NULL) {
        ml->highlight_bg = background;
        ml->highlight_fg = foreground;
        pebble_ui_mark_dirty();
    }
}

static void shim_menu_layer_pad_bottom_enable(pebble_menu_layer_t *ml, bool enable) {
    pebble_rt_record_syscall(PEBBLE_SYS_MENU_LAYER_PAD_BOTTOM_ENABLE, true);
    if (ml != NULL) {
        ml->pad_bottom = enable;
        pebble_ui_mark_dirty();
    }
}

static bool shim_menu_layer_get_center_focused(pebble_menu_layer_t *ml) {
    pebble_rt_record_syscall(PEBBLE_SYS_MENU_LAYER_GET_CENTER_FOCUSED, true);
    return (ml != NULL) ? ml->center_focused : false;
}

static void shim_menu_layer_set_center_focused(pebble_menu_layer_t *ml, bool center_focused) {
    pebble_rt_record_syscall(PEBBLE_SYS_MENU_LAYER_SET_CENTER_FOCUSED, true);
    if (ml != NULL) {
        ml->center_focused = center_focused;
        menu_layer_reload_data_internal(ml);
    }
}

static int16_t shim_menu_index_compare(
    const pebble_menu_index_t *a,
    const pebble_menu_index_t *b) {
    pebble_rt_record_syscall(PEBBLE_SYS_MENU_INDEX_COMPARE, true);
    return menu_index_compare_internal(a, b);
}

static bool shim_menu_cell_layer_is_highlighted(const pebble_layer_t *cell_layer) {
    pebble_rt_record_syscall(PEBBLE_SYS_MENU_CELL_LAYER_IS_HIGHLIGHTED, true);
    const pebble_menu_cell_data_t *d =
        (const pebble_menu_cell_data_t *)pebble_layer_get_data_internal(cell_layer);
    if (d != NULL && d->magic == PEBBLE_MENU_CELL_DATA_MAGIC) {
        return d->is_highlighted;
    }
    return false;
}

static void shim_menu_cell_basic_draw(
    pebble_gcontext_t *ctx,
    const pebble_layer_t *cell_layer,
    const char *title,
    const char *subtitle,
    pebble_gbitmap_t *icon) {
    pebble_rt_record_syscall(PEBBLE_SYS_MENU_CELL_BASIC_DRAW, true);
    menu_cell_basic_draw_internal(ctx, cell_layer, title, subtitle, icon);
}

static void shim_menu_cell_title_draw(
    pebble_gcontext_t *ctx,
    const pebble_layer_t *cell_layer,
    const char *title) {
    pebble_rt_record_syscall(PEBBLE_SYS_MENU_CELL_TITLE_DRAW, true);
    menu_cell_basic_draw_internal(ctx, cell_layer, title, NULL, NULL);
}

static void shim_menu_cell_basic_header_draw(
    pebble_gcontext_t *ctx,
    const pebble_layer_t *cell_layer,
    const char *title) {
    pebble_rt_record_syscall(PEBBLE_SYS_MENU_CELL_BASIC_HEADER_DRAW, true);
    menu_cell_basic_header_draw_internal(ctx, cell_layer, title);
}

/* =========================================================================
 * SimpleMenuLayer (6 syscalls)
 * ========================================================================= */

typedef void (*pebble_simple_menu_select_cb_t)(int index, void *context);

typedef struct {
    const char *title;
    const char *subtitle;
    pebble_gbitmap_t *icon;
    pebble_simple_menu_select_cb_t callback;
} pebble_simple_menu_item_t;

typedef struct {
    const char *title;
    const pebble_simple_menu_item_t *items;
    uint32_t num_items;
} pebble_simple_menu_section_t;

_Static_assert(sizeof(pebble_simple_menu_item_t) == 16u, "SimpleMenuItem must be 16 bytes");
_Static_assert(sizeof(pebble_simple_menu_section_t) == 12u, "SimpleMenuSection must be 12 bytes");

typedef struct pebble_simple_menu_layer {
    pebble_menu_layer_t *menu_layer;
    const pebble_simple_menu_section_t *sections;
    int32_t num_sections;
    void *callback_context;
} pebble_simple_menu_layer_t;

static uint16_t simple_menu_get_num_sections(pebble_menu_layer_t *ml, void *ctx) {
    (void)ml;
    const pebble_simple_menu_layer_t *sm = (const pebble_simple_menu_layer_t *)ctx;
    if (sm == NULL || sm->sections == NULL || sm->num_sections <= 0) {
        return 0u;
    }
    return (uint16_t)sm->num_sections;
}

static uint16_t simple_menu_get_num_rows(pebble_menu_layer_t *ml, uint16_t section, void *ctx) {
    (void)ml;
    const pebble_simple_menu_layer_t *sm = (const pebble_simple_menu_layer_t *)ctx;
    if (sm == NULL || sm->sections == NULL || (int32_t)section >= sm->num_sections) {
        return 0u;
    }
    return (uint16_t)sm->sections[section].num_items;
}

static int16_t simple_menu_get_header_height(pebble_menu_layer_t *ml, uint16_t section, void *ctx) {
    (void)ml;
    const pebble_simple_menu_layer_t *sm = (const pebble_simple_menu_layer_t *)ctx;
    if (sm == NULL || sm->sections == NULL || (int32_t)section >= sm->num_sections) {
        return 0;
    }
    return (sm->sections[section].title != NULL) ? PEBBLE_MENU_CELL_BASIC_HEADER_HEIGHT : 0;
}

static void simple_menu_draw_header(
    pebble_gcontext_t *ctx,
    const pebble_layer_t *cell_layer,
    uint16_t section,
    void *cb_ctx) {
    const pebble_simple_menu_layer_t *sm = (const pebble_simple_menu_layer_t *)cb_ctx;
    if (sm == NULL || sm->sections == NULL || (int32_t)section >= sm->num_sections) {
        return;
    }
    menu_cell_basic_header_draw_internal(ctx, cell_layer, sm->sections[section].title);
}

static void simple_menu_draw_row(
    pebble_gcontext_t *ctx,
    const pebble_layer_t *cell_layer,
    pebble_menu_index_t *cell_index,
    void *cb_ctx) {
    const pebble_simple_menu_layer_t *sm = (const pebble_simple_menu_layer_t *)cb_ctx;
    if (sm == NULL || sm->sections == NULL || cell_index == NULL) {
        return;
    }
    if ((int32_t)cell_index->section >= sm->num_sections) {
        return;
    }
    const pebble_simple_menu_section_t *sec = &sm->sections[cell_index->section];
    if (sec->items == NULL || (uint32_t)cell_index->row >= sec->num_items) {
        return;
    }
    const pebble_simple_menu_item_t *item = &sec->items[cell_index->row];
    menu_cell_basic_draw_internal(ctx, cell_layer, item->title, item->subtitle, item->icon);
}

static void simple_menu_select_click(
    pebble_menu_layer_t *ml,
    pebble_menu_index_t *cell_index,
    void *ctx) {
    (void)ml;
    const pebble_simple_menu_layer_t *sm = (const pebble_simple_menu_layer_t *)ctx;
    if (sm == NULL || sm->sections == NULL || cell_index == NULL) {
        return;
    }
    if ((int32_t)cell_index->section >= sm->num_sections) {
        return;
    }
    const pebble_simple_menu_section_t *sec = &sm->sections[cell_index->section];
    if (sec->items == NULL || (uint32_t)cell_index->row >= sec->num_items) {
        return;
    }
    const pebble_simple_menu_item_t *item = &sec->items[cell_index->row];
    if (item->callback != NULL) {
        item->callback((int)cell_index->row, sm->callback_context);
    }
}

static pebble_simple_menu_layer_t *shim_simple_menu_layer_create(
    pebble_grect_t frame,
    pebble_window_t *window,
    const pebble_simple_menu_section_t *sections,
    int32_t num_sections,
    void *callback_context) {
    pebble_rt_record_syscall(PEBBLE_SYS_SIMPLE_MENU_LAYER_CREATE, true);
    pebble_simple_menu_layer_t *sm =
        (pebble_simple_menu_layer_t *)pebble_app_calloc(1u, sizeof(*sm));
    if (sm == NULL) {
        return NULL;
    }
    sm->menu_layer = menu_layer_create_internal(frame);
    if (sm->menu_layer == NULL) {
        pebble_app_free(sm);
        return NULL;
    }
    sm->sections = sections;
    sm->num_sections = num_sections;
    sm->callback_context = callback_context;

    pebble_menu_layer_callbacks_t cbs = {
        .get_num_sections = simple_menu_get_num_sections,
        .get_num_rows = simple_menu_get_num_rows,
        .get_cell_height = NULL,
        .get_header_height = simple_menu_get_header_height,
        .draw_row = simple_menu_draw_row,
        .draw_header = simple_menu_draw_header,
        .select_click = simple_menu_select_click,
        .select_long_click = NULL,
        .selection_changed = NULL,
        .get_separator_height = NULL,
        .draw_separator = NULL,
        .selection_will_change = NULL,
        .draw_background = NULL,
    };
    sm->menu_layer->callback_context = sm;
    sm->menu_layer->callbacks = cbs;
    if (window != NULL) {
        sm->menu_layer->window = window;
        pebble_window_set_click_config_provider_internal(
            window, menu_layer_click_config_provider, sm->menu_layer, true);
    }
    menu_layer_reload_data_internal(sm->menu_layer);
    return sm;
}

static void shim_simple_menu_layer_destroy(pebble_simple_menu_layer_t *sm) {
    pebble_rt_record_syscall(PEBBLE_SYS_SIMPLE_MENU_LAYER_DESTROY, true);
    if (sm == NULL) {
        return;
    }
    menu_layer_destroy_internal(sm->menu_layer);
    pebble_app_free(sm);
}

static pebble_layer_t *shim_simple_menu_layer_get_layer(const pebble_simple_menu_layer_t *sm) {
    pebble_rt_record_syscall(PEBBLE_SYS_SIMPLE_MENU_LAYER_GET_LAYER, true);
    if (sm == NULL || sm->menu_layer == NULL) {
        return NULL;
    }
    return pebble_scroll_layer_get_layer_internal(sm->menu_layer->scroll_layer);
}

static int shim_simple_menu_layer_get_selected_index(const pebble_simple_menu_layer_t *sm) {
    pebble_rt_record_syscall(PEBBLE_SYS_SIMPLE_MENU_LAYER_GET_SELECTED_INDEX, true);
    if (sm == NULL || sm->menu_layer == NULL) {
        return 0;
    }
    return (int)sm->menu_layer->selection.row;
}

static void shim_simple_menu_layer_set_selected_index(
    pebble_simple_menu_layer_t *sm,
    int32_t index,
    bool animated) {
    (void)animated;
    pebble_rt_record_syscall(PEBBLE_SYS_SIMPLE_MENU_LAYER_SET_SELECTED_INDEX, true);
    if (sm == NULL || sm->menu_layer == NULL || index < 0) {
        return;
    }
    pebble_menu_index_t idx = {.section = 0u, .row = (uint16_t)index};
    menu_layer_set_selected_index_internal(sm->menu_layer, idx, PEBBLE_MENU_ROW_ALIGN_NONE);
}

static pebble_menu_layer_t *shim_simple_menu_layer_get_menu_layer(pebble_simple_menu_layer_t *sm) {
    pebble_rt_record_syscall(PEBBLE_SYS_SIMPLE_MENU_LAYER_GET_MENU_LAYER, true);
    return (sm != NULL) ? sm->menu_layer : NULL;
}

/* =========================================================================
 * Module Lifecycle & Jump Table Registration
 * ========================================================================= */

void pebble_ui_composite_reset(void) {
    g_battery_handler = NULL;
}

void pebble_ui_composite_deinit(void) {
    g_battery_handler = NULL;
}

void pebble_ui_composite_register_syscalls(void **table) {
    table[PEBBLE_SYS_BATTERY_STATE_SERVICE_PEEK] = (void *)shim_battery_state_service_peek;
    table[PEBBLE_SYS_BATTERY_STATE_SERVICE_SUBSCRIBE] = (void *)shim_battery_state_service_subscribe;
    table[PEBBLE_SYS_BATTERY_STATE_SERVICE_UNSUBSCRIBE] = (void *)shim_battery_state_service_unsubscribe;

    table[PEBBLE_SYS_VIBES_CANCEL] = (void *)shim_vibes_cancel;
    table[PEBBLE_SYS_VIBES_SHORT_PULSE] = (void *)shim_vibes_short_pulse;
    table[PEBBLE_SYS_VIBES_LONG_PULSE] = (void *)shim_vibes_long_pulse;
    table[PEBBLE_SYS_VIBES_DOUBLE_PULSE] = (void *)shim_vibes_double_pulse;
    table[PEBBLE_SYS_VIBES_ENQUEUE_CUSTOM_PATTERN] = (void *)shim_vibes_enqueue_custom_pattern;

    table[PEBBLE_SYS_I18N_GET_SYSTEM_LOCALE] = (void *)shim_i18n_get_system_locale;

    table[PEBBLE_SYS_STATUS_BAR_LAYER_CREATE] = (void *)shim_status_bar_layer_create;
    table[PEBBLE_SYS_STATUS_BAR_LAYER_DESTROY] = (void *)shim_status_bar_layer_destroy;
    table[PEBBLE_SYS_STATUS_BAR_LAYER_GET_LAYER] = (void *)shim_status_bar_layer_get_layer;
    table[PEBBLE_SYS_STATUS_BAR_LAYER_GET_BACKGROUND_COLOR] =
        (void *)shim_status_bar_layer_get_background_color;
    table[PEBBLE_SYS_STATUS_BAR_LAYER_GET_FOREGROUND_COLOR] =
        (void *)shim_status_bar_layer_get_foreground_color;
    table[PEBBLE_SYS_STATUS_BAR_LAYER_SET_COLORS] = (void *)shim_status_bar_layer_set_colors;
    table[PEBBLE_SYS_STATUS_BAR_LAYER_SET_SEPARATOR_MODE] =
        (void *)shim_status_bar_layer_set_separator_mode;
    table[PEBBLE_SYS_WINDOW_SET_STATUS_BAR_ICON] = (void *)shim_window_set_status_bar_icon;

    table[PEBBLE_SYS_ACTION_BAR_LAYER_CREATE] = (void *)shim_action_bar_layer_create;
    table[PEBBLE_SYS_ACTION_BAR_LAYER_DESTROY] = (void *)shim_action_bar_layer_destroy;
    table[PEBBLE_SYS_ACTION_BAR_LAYER_GET_LAYER] = (void *)shim_action_bar_layer_get_layer;
    table[PEBBLE_SYS_ACTION_BAR_LAYER_SET_CONTEXT] = (void *)shim_action_bar_layer_set_context;
    table[PEBBLE_SYS_ACTION_BAR_LAYER_SET_CLICK_CONFIG_PROVIDER] =
        (void *)shim_action_bar_layer_set_click_config_provider;
    table[PEBBLE_SYS_ACTION_BAR_LAYER_SET_ICON] = (void *)shim_action_bar_layer_set_icon;
    table[PEBBLE_SYS_ACTION_BAR_LAYER_SET_ICON_ANIMATED] =
        (void *)shim_action_bar_layer_set_icon_animated;
    table[PEBBLE_SYS_ACTION_BAR_LAYER_CLEAR_ICON] = (void *)shim_action_bar_layer_clear_icon;
    table[PEBBLE_SYS_ACTION_BAR_LAYER_ADD_TO_WINDOW] = (void *)shim_action_bar_layer_add_to_window;
    table[PEBBLE_SYS_ACTION_BAR_LAYER_REMOVE_FROM_WINDOW] =
        (void *)shim_action_bar_layer_remove_from_window;
    table[PEBBLE_SYS_ACTION_BAR_LAYER_SET_BACKGROUND_COLOR] =
        (void *)shim_action_bar_layer_set_background_color;
    table[PEBBLE_SYS_ACTION_BAR_LAYER_SET_ICON_PRESS_ANIMATION] =
        (void *)shim_action_bar_layer_set_icon_press_animation;

    table[PEBBLE_SYS_ROT_BITMAP_LAYER_CREATE] = (void *)shim_rot_bitmap_layer_create;
    table[PEBBLE_SYS_ROT_BITMAP_LAYER_DESTROY] = (void *)shim_rot_bitmap_layer_destroy;
    table[PEBBLE_SYS_ROT_BITMAP_LAYER_GET_LAYER] = (void *)shim_rot_bitmap_layer_get_layer;
    table[PEBBLE_SYS_ROT_BITMAP_LAYER_SET_CORNER_CLIP_COLOR] =
        (void *)shim_rot_bitmap_layer_set_corner_clip_color;
    table[PEBBLE_SYS_ROT_BITMAP_LAYER_SET_CORNER_CLIP_COLOR_2BIT] =
        (void *)shim_rot_bitmap_layer_set_corner_clip_color_2bit;
    table[PEBBLE_SYS_ROT_BITMAP_LAYER_SET_ANGLE] = (void *)shim_rot_bitmap_layer_set_angle;
    table[PEBBLE_SYS_ROT_BITMAP_LAYER_INCREMENT_ANGLE] =
        (void *)shim_rot_bitmap_layer_increment_angle;
    table[PEBBLE_SYS_ROT_BITMAP_SET_SRC_IC] = (void *)shim_rot_bitmap_set_src_ic;
    table[PEBBLE_SYS_ROT_BITMAP_SET_COMPOSITING_MODE] =
        (void *)shim_rot_bitmap_set_compositing_mode;
    table[PEBBLE_SYS_GRAPHICS_DRAW_ROTATED_BITMAP] = (void *)shim_graphics_draw_rotated_bitmap;

    table[PEBBLE_SYS_MENU_LAYER_CREATE] = (void *)shim_menu_layer_create;
    table[PEBBLE_SYS_MENU_LAYER_DESTROY] = (void *)shim_menu_layer_destroy;
    table[PEBBLE_SYS_MENU_LAYER_GET_LAYER] = (void *)shim_menu_layer_get_layer;
    table[PEBBLE_SYS_MENU_LAYER_GET_SCROLL_LAYER] = (void *)shim_menu_layer_get_scroll_layer;
    table[PEBBLE_SYS_MENU_LAYER_SET_CALLBACKS] = (void *)shim_menu_layer_set_callbacks;
    table[PEBBLE_SYS_MENU_LAYER_SET_CLICK_CONFIG_ONTO_WINDOW] =
        (void *)shim_menu_layer_set_click_config_onto_window;
    table[PEBBLE_SYS_MENU_LAYER_SET_SELECTED_NEXT] = (void *)shim_menu_layer_set_selected_next;
    table[PEBBLE_SYS_MENU_LAYER_SET_SELECTED_INDEX] = (void *)shim_menu_layer_set_selected_index;
    table[PEBBLE_SYS_MENU_LAYER_GET_SELECTED_INDEX] = (void *)shim_menu_layer_get_selected_index;
    table[PEBBLE_SYS_MENU_LAYER_IS_INDEX_SELECTED] = (void *)shim_menu_layer_is_index_selected;
    table[PEBBLE_SYS_MENU_LAYER_RELOAD_DATA] = (void *)shim_menu_layer_reload_data;
    table[PEBBLE_SYS_MENU_LAYER_SET_NORMAL_COLORS] = (void *)shim_menu_layer_set_normal_colors;
    table[PEBBLE_SYS_MENU_LAYER_SET_HIGHLIGHT_COLORS] = (void *)shim_menu_layer_set_highlight_colors;
    table[PEBBLE_SYS_MENU_LAYER_PAD_BOTTOM_ENABLE] = (void *)shim_menu_layer_pad_bottom_enable;
    table[PEBBLE_SYS_MENU_LAYER_GET_CENTER_FOCUSED] = (void *)shim_menu_layer_get_center_focused;
    table[PEBBLE_SYS_MENU_LAYER_SET_CENTER_FOCUSED] = (void *)shim_menu_layer_set_center_focused;
    table[PEBBLE_SYS_MENU_INDEX_COMPARE] = (void *)shim_menu_index_compare;
    table[PEBBLE_SYS_MENU_CELL_LAYER_IS_HIGHLIGHTED] = (void *)shim_menu_cell_layer_is_highlighted;
    table[PEBBLE_SYS_MENU_CELL_BASIC_DRAW] = (void *)shim_menu_cell_basic_draw;
    table[PEBBLE_SYS_MENU_CELL_TITLE_DRAW] = (void *)shim_menu_cell_title_draw;
    table[PEBBLE_SYS_MENU_CELL_BASIC_HEADER_DRAW] = (void *)shim_menu_cell_basic_header_draw;

    table[PEBBLE_SYS_SIMPLE_MENU_LAYER_CREATE] = (void *)shim_simple_menu_layer_create;
    table[PEBBLE_SYS_SIMPLE_MENU_LAYER_DESTROY] = (void *)shim_simple_menu_layer_destroy;
    table[PEBBLE_SYS_SIMPLE_MENU_LAYER_GET_LAYER] = (void *)shim_simple_menu_layer_get_layer;
    table[PEBBLE_SYS_SIMPLE_MENU_LAYER_GET_SELECTED_INDEX] =
        (void *)shim_simple_menu_layer_get_selected_index;
    table[PEBBLE_SYS_SIMPLE_MENU_LAYER_SET_SELECTED_INDEX] =
        (void *)shim_simple_menu_layer_set_selected_index;
    table[PEBBLE_SYS_SIMPLE_MENU_LAYER_GET_MENU_LAYER] =
        (void *)shim_simple_menu_layer_get_menu_layer;
}
