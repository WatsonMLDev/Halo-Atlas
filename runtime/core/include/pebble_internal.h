#ifndef PEBBLE_INTERNAL_H
#define PEBBLE_INTERNAL_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#include "pebble_compat.h"
#include "pebble_types.h"

/* Runtime hooks shared across core modules */
const pebble_hal_t *pebble_rt_hal(void);
void *pebble_rt_alloc_data(size_t size);
void pebble_rt_free_data(void *ptr, size_t size);

static inline uint16_t pebble_read_u16_le(const uint8_t *p) {
    return (uint16_t)((uint16_t)p[0] | ((uint16_t)p[1] << 8));
}

static inline uint32_t pebble_read_u32_le(const uint8_t *p) {
    return (uint32_t)p[0] |
           ((uint32_t)p[1] << 8) |
           ((uint32_t)p[2] << 16) |
           ((uint32_t)p[3] << 24);
}
const pebble_run_opts_t *pebble_rt_opts(void);
const pebble_uuid_t *pebble_rt_app_uuid(void);
uint64_t pebble_rt_mono_ms(void);
void pebble_rt_record_syscall(uint32_t slot, bool implemented);
void pebble_rt_note_frame_flushed(void);
int64_t pebble_rt_current_epoch(void);
void pebble_rt_advance_sim_epoch(int32_t delta_sec);
void pebble_rt_epoch_to_tm(int64_t epoch_sec, pebble_tm_t *out);

/* Loader execution entry point */
pebble_status_t pebble_loader_exec(
    const pebble_hal_t *hal,
    const uint8_t *bin,
    const pebble_image_info_t *info,
    void **syscall_table,
    int32_t *app_return_out);

typedef enum {
    PEBBLE_FONT_SCALE_1X = 1u,
    PEBBLE_FONT_SCALE_2X = 2u,
    PEBBLE_FONT_SCALE_3X = 3u,
} pebble_font_scale_tag_t;

/* App heap & stdlib/math/time subsystem */
bool pebble_stdlib_init(void);
void pebble_stdlib_deinit(void);
void pebble_stdlib_register_syscalls(void **table);
void *pebble_app_malloc(size_t size);
void *pebble_app_calloc(size_t count, size_t size);
void pebble_app_free(void *ptr);
int32_t pebble_sin_lookup_raw(int32_t angle);
int32_t pebble_cos_lookup_raw(int32_t angle);
int32_t pebble_atan2_lookup_raw(int16_t y, int16_t x);
static inline int32_t pebble_sin_lookup_internal(int32_t angle) {
    return pebble_sin_lookup_raw(angle);
}
static inline int32_t pebble_cos_lookup_internal(int32_t angle) {
    return pebble_cos_lookup_raw(angle);
}
bool pebble_clock_is_24h_style_internal(void);
size_t pebble_strftime_internal(char *s, size_t maxsize, const char *format, const pebble_tm_t *tm_p);

/* Graphics & shadow framebuffer subsystem */
typedef struct {
    pebble_gpoint_t origin;
    pebble_grect_t clip;
    pebble_gcolor8_t stroke_color;
    pebble_gcolor8_t fill_color;
    pebble_gcolor8_t text_color;
    uint8_t stroke_width;
    uint8_t compositing_mode;
    bool antialiased;
} pebble_gcontext_state_t;

bool pebble_gfx_init(pebble_platform_t platform);
void pebble_gfx_deinit(void);
void pebble_gfx_register_syscalls(void **table);
void pebble_gfx_get_display_size(int16_t *w_out, int16_t *h_out);
pebble_grect_t pebble_rect_intersect(pebble_grect_t a, pebble_grect_t b);
void pebble_grect_align_internal(
    pebble_grect_t *rect,
    const pebble_grect_t *inside_rect,
    uint8_t alignment,
    bool clip);
pebble_gcontext_t *pebble_gfx_begin_frame(pebble_gcolor8_t bg_color);
void pebble_gfx_set_layer_transform(pebble_gcontext_t *ctx, pebble_gpoint_t origin, pebble_grect_t clip);
void pebble_gfx_flush_to_halo(const pebble_hal_t *hal);
void pebble_gfx_save_state(const pebble_gcontext_t *ctx, pebble_gcontext_state_t *out);
void pebble_gfx_restore_state(pebble_gcontext_t *ctx, const pebble_gcontext_state_t *in);
pebble_gpoint_t pebble_gfx_get_origin(const pebble_gcontext_t *ctx);
void pebble_gfx_set_origin_internal(pebble_gcontext_t *ctx, pebble_gpoint_t origin);
void pebble_gfx_fill_box_internal(pebble_gcontext_t *ctx, pebble_grect_t box, pebble_gcolor8_t color);
void pebble_gfx_set_fill_color_internal(pebble_gcontext_t *ctx, pebble_gcolor8_t color);
pebble_gcolor8_t pebble_gfx_get_fill_color(const pebble_gcontext_t *ctx);
void pebble_gfx_set_stroke_color_internal(pebble_gcontext_t *ctx, pebble_gcolor8_t color);
pebble_gcolor8_t pebble_gfx_get_stroke_color(const pebble_gcontext_t *ctx);
void pebble_gfx_set_stroke_width_internal(pebble_gcontext_t *ctx, uint8_t stroke_width);
uint8_t pebble_gfx_get_stroke_width(const pebble_gcontext_t *ctx);
void pebble_gfx_set_text_color_internal(pebble_gcontext_t *ctx, pebble_gcolor8_t color);
pebble_gcolor8_t pebble_gfx_get_text_color(const pebble_gcontext_t *ctx);
pebble_grect_t pebble_gfx_push_box_clip(pebble_gcontext_t *ctx, pebble_grect_t local_box);
void pebble_gfx_restore_clip(pebble_gcontext_t *ctx, pebble_grect_t saved_clip);
void pebble_gfx_plot_local(const pebble_gcontext_t *ctx, int32_t x, int32_t y, uint8_t argb);
void pebble_gfx_draw_line_raw(
    const pebble_gcontext_t *ctx,
    int32_t x0,
    int32_t y0,
    int32_t x1,
    int32_t y1,
    uint8_t stroke_width,
    uint8_t argb);
void pebble_gfx_fill_circle_raw(
    const pebble_gcontext_t *ctx,
    int32_t cx,
    int32_t cy,
    int32_t r,
    uint8_t argb);
void pebble_gfx_draw_circle_outline_raw(
    const pebble_gcontext_t *ctx,
    int32_t cx,
    int32_t cy,
    int32_t r,
    uint8_t stroke_width,
    uint8_t argb);
uint8_t pebble_gfx_get_compositing_mode(const pebble_gcontext_t *ctx);
void pebble_gfx_set_compositing_mode_internal(pebble_gcontext_t *ctx, uint8_t mode);
uint8_t pebble_gcolor2_to_8(int32_t c2);

/* Font (.pfo custom fonts + Dogica fallback) subsystem */
void pebble_font_reset(void);
void pebble_font_register_syscalls(void **table);
void pebble_font_draw_text(
    pebble_gcontext_t *ctx,
    const char *text,
    pebble_gfont_t font,
    pebble_grect_t box,
    uint8_t overflow_mode,
    uint8_t alignment);
pebble_gsize_t pebble_font_measure_text(const char *text, pebble_gfont_t font, pebble_grect_t box);

/* Bitmap (PBI/PNG decoding, GBitmap, blitting) subsystem */
void pebble_bitmap_register_syscalls(void **table);
uint16_t pebble_gbitmap_make_info_flags(uint8_t format, bool heap_data, bool heap_palette);
uint16_t pebble_gbitmap_row_bytes_for_format(uint16_t width, uint8_t format);
uint8_t pebble_gbitmap_get_format_internal(const pebble_gbitmap_t *bitmap);
bool pebble_bitmap_sample_pixel(
    const pebble_gbitmap_t *bitmap,
    int32_t sx,
    int32_t sy,
    uint8_t comp,
    uint8_t *argb_out);
void pebble_bitmap_draw_in_rect(pebble_gcontext_t *ctx, const pebble_gbitmap_t *bitmap, pebble_grect_t rect);

/* Resource pack (.pbpack) subsystem */
void pebble_res_reset(const pebble_hal_t *hal);
void pebble_res_register_syscalls(void **table);
bool pebble_res_lookup_id(uint32_t resource_id, uint32_t *abs_offset_out, uint32_t *length_out);
bool pebble_res_lookup_handle(void *handle, uint32_t *abs_offset_out, uint32_t *length_out);
size_t pebble_res_read_abs(uint32_t abs_offset, void *dst, size_t len);

/* App timers (app_timer_register/reschedule/cancel, psleep) subsystem */
void pebble_timer_reset(void);
void pebble_timer_register_syscalls(void **table);
void pebble_timer_process(uint64_t now_ms);

/* Persistent key-value storage (persist_*) subsystem */
void pebble_persist_reset(const pebble_hal_t *hal);
void pebble_persist_register_syscalls(void **table);

/* Dictionary (dict_*) subsystem */
void pebble_dict_register_syscalls(void **table);
bool pebble_dict_validate_buffer(const uint8_t *buf, size_t len, uint32_t *actual_size_out);
uint32_t pebble_dict_write_begin_internal(pebble_dict_iterator_t *iter, uint8_t *buffer, uint16_t size);
uint32_t pebble_dict_write_end_internal(pebble_dict_iterator_t *iter);
uint32_t pebble_dict_write_tuplet_internal(pebble_dict_iterator_t *iter, const pebble_tuplet_t *tuplet);
pebble_tuple_t *pebble_dict_read_begin_internal(
    pebble_dict_iterator_t *iter,
    const uint8_t *buffer,
    uint16_t size);
pebble_tuple_t *pebble_dict_read_first_internal(pebble_dict_iterator_t *iter);
pebble_tuple_t *pebble_dict_read_next_internal(pebble_dict_iterator_t *iter);
pebble_tuple_t *pebble_dict_find_internal(const pebble_dict_iterator_t *iter, uint32_t key);
uint32_t pebble_dict_merge_internal(
    pebble_dict_iterator_t *dest,
    uint32_t *dest_max_size_in_out,
    pebble_dict_iterator_t *source,
    bool update_existing_keys_only,
    pebble_dict_key_updated_cb_t key_callback,
    void *context);

/* AppMessage (0x0030), AppRunState (0x0034), and AppSync subsystem */
void pebble_app_message_reset(void);
void pebble_app_message_deinit(void);
void pebble_app_message_register_syscalls(void **table);
void pebble_app_message_on_loop_enter(void);
void pebble_app_message_on_loop_exit(void);
void pebble_app_message_process(uint64_t now_ms);
void pebble_app_message_on_protocol_rx(void);

/* UI (Window, Layer, TextLayer, TickTimer, Event Loop) subsystem */
void pebble_ui_reset(void);
void pebble_ui_register_syscalls(void **table);
bool pebble_ui_has_windows(void);
void pebble_ui_mark_dirty(void);

/* Layer internal lifecycle, geometry & tree helpers */
pebble_layer_t *pebble_layer_create_with_data_internal(pebble_grect_t frame, size_t data_size);
void pebble_layer_destroy_internal(pebble_layer_t *layer);
void *pebble_layer_get_data_internal(const pebble_layer_t *layer);
void pebble_layer_add_child_internal(pebble_layer_t *parent, pebble_layer_t *child);
void pebble_layer_remove_from_parent_internal(pebble_layer_t *child);
pebble_grect_t pebble_layer_get_frame_internal(const pebble_layer_t *layer);
void pebble_layer_set_frame_internal(pebble_layer_t *layer, pebble_grect_t frame);
pebble_grect_t pebble_layer_get_bounds_internal(const pebble_layer_t *layer);
void pebble_layer_set_bounds_internal(pebble_layer_t *layer, pebble_grect_t bounds);
void pebble_layer_set_update_proc_internal(pebble_layer_t *layer, pebble_layer_update_proc_t proc);
void pebble_layer_set_clips_internal(pebble_layer_t *layer, bool clips);
bool pebble_layer_get_clips_internal(const pebble_layer_t *layer);
void pebble_layer_set_hidden_internal(pebble_layer_t *layer, bool hidden);
bool pebble_layer_get_hidden_internal(const pebble_layer_t *layer);
pebble_window_t *pebble_layer_get_window_internal(const pebble_layer_t *layer);

/* Window & click-configuration internal helpers */
pebble_layer_t *pebble_window_get_root_layer_internal(const pebble_window_t *win);
bool pebble_window_get_fullscreen_internal(const pebble_window_t *win);
void pebble_window_set_status_bar_icon_internal(pebble_window_t *win, const pebble_gbitmap_t *icon);
const pebble_gbitmap_t *pebble_window_get_status_bar_icon_internal(const pebble_window_t *win);
void pebble_window_set_click_config_provider_internal(
    pebble_window_t *win,
    pebble_click_config_provider_t provider,
    void *context,
    bool has_context);
pebble_click_config_provider_t pebble_window_get_click_config_provider_internal(const pebble_window_t *win);
void pebble_ui_reconfigure_clicks_for_window(pebble_window_t *win);
void pebble_ui_set_single_click_internal(uint8_t button_id, pebble_click_handler_t handler, void *context);
void pebble_ui_set_long_click_internal(
    uint8_t button_id,
    uint16_t delay_ms,
    pebble_click_handler_t down_h,
    pebble_click_handler_t up_h,
    void *context);
void pebble_ui_set_button_context_internal(uint8_t button_id, void *context);

/* ScrollLayer internal helpers */
pebble_scroll_layer_t *pebble_scroll_layer_create_internal(pebble_grect_t frame);
void pebble_scroll_layer_destroy_internal(pebble_scroll_layer_t *sl);
pebble_layer_t *pebble_scroll_layer_get_layer_internal(pebble_scroll_layer_t *sl);
void pebble_scroll_layer_add_child_internal(pebble_scroll_layer_t *sl, pebble_layer_t *child);
void pebble_scroll_layer_set_frame_internal(pebble_scroll_layer_t *sl, pebble_grect_t frame);
void pebble_scroll_layer_set_content_size_internal(pebble_scroll_layer_t *sl, pebble_gsize_t size);
pebble_gsize_t pebble_scroll_layer_get_content_size_internal(const pebble_scroll_layer_t *sl);
void pebble_scroll_layer_set_content_offset_internal(pebble_scroll_layer_t *sl, pebble_gpoint_t offset);
pebble_gpoint_t pebble_scroll_layer_get_content_offset_internal(const pebble_scroll_layer_t *sl);
void pebble_scroll_layer_set_callbacks_internal(
    pebble_scroll_layer_t *sl,
    pebble_scroll_layer_callbacks_t callbacks);
void pebble_scroll_layer_set_context_internal(pebble_scroll_layer_t *sl, void *context);
void pebble_scroll_layer_set_click_config_onto_window_internal(pebble_scroll_layer_t *sl, pebble_window_t *win);

/* PDC vector graphics (GDrawCommand*) subsystem */
void pebble_pdc_reset(void);
void pebble_pdc_deinit(void);
void pebble_pdc_register_syscalls(void **table);

/* Cooperative Animation & PropertyAnimation subsystem */
void pebble_anim_reset(void);
void pebble_anim_deinit(void);
void pebble_anim_register_syscalls(void **table);
void pebble_anim_on_loop_enter(uint64_t now_ms);
void pebble_anim_process(uint64_t now_ms);

/* Composite UI (MenuLayer, StatusBarLayer, ActionBarLayer, RotBitmapLayer) & services subsystem */
void pebble_ui_composite_reset(void);
void pebble_ui_composite_deinit(void);
void pebble_ui_composite_register_syscalls(void **table);

#endif /* PEBBLE_INTERNAL_H */
