#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#include "pebble_internal.h"
#include "pebble_syscall_table_gen.h"

#define PEBBLE_PDC_VERSION_1 1u
#define PEBBLE_PDC_FLAG_HIDDEN 0x01u
#define PEBBLE_PDC_STACK_NODES 32u

typedef enum {
    PEBBLE_PDC_TYPE_INVALID = 0u,
    PEBBLE_PDC_TYPE_PATH = 1u,
    PEBBLE_PDC_TYPE_CIRCLE = 2u,
    PEBBLE_PDC_TYPE_PRECISE_PATH = 3u,
} pebble_pdc_type_t;

typedef struct pebble_gdraw_command {
    uint8_t type;
    bool hidden;
    pebble_gcolor8_t stroke_color;
    uint8_t stroke_width;
    pebble_gcolor8_t fill_color;
    bool path_open;
    uint16_t radius;
    uint16_t num_points;
    pebble_gpoint_t *points;
} pebble_gdraw_command_t;

typedef struct pebble_gdraw_command_list {
    uint16_t num_commands;
    pebble_gdraw_command_t *commands;
    pebble_gpoint_t *points_pool;
    uint32_t total_points;
} pebble_gdraw_command_list_t;

typedef struct pebble_gdraw_command_frame {
    uint32_t duration;
    pebble_gdraw_command_list_t command_list;
} pebble_gdraw_command_frame_t;

typedef struct pebble_gdraw_command_image {
    pebble_gsize_t bounds_size;
    pebble_gdraw_command_list_t command_list;
} pebble_gdraw_command_image_t;

typedef struct pebble_gdraw_command_sequence {
    pebble_gsize_t bounds_size;
    uint32_t play_count;
    uint32_t num_frames;
    pebble_gdraw_command_frame_t *frames;
} pebble_gdraw_command_sequence_t;

typedef bool (*pebble_gdraw_command_list_iterator_cb_t)(
    pebble_gdraw_command_t *command,
    uint32_t index,
    void *context);

/* Forward declarations for buffer-parsing entry points. */
pebble_gdraw_command_image_t *pebble_pdc_image_create_from_buffer(const uint8_t *data, size_t len);
pebble_gdraw_command_sequence_t *pebble_pdc_sequence_create_from_buffer(const uint8_t *data, size_t len);

static inline int16_t pdc_read_i16_le(const uint8_t *p) {
    return (int16_t)pebble_read_u16_le(p);
}

static bool pdc_validate_command_list(
    const uint8_t *buf,
    size_t start,
    size_t end,
    size_t *next_pos_out,
    uint16_t *num_commands_out,
    uint32_t *total_points_out) {
    if (buf == NULL || start > end || (end - start) < 2u) {
        return false;
    }
    uint16_t num_commands = pebble_read_u16_le(buf + start);
    size_t pos = start + 2u;
    uint32_t total_points = 0u;

    for (uint32_t i = 0u; i < (uint32_t)num_commands; ++i) {
        if ((end - pos) < 9u) {
            return false;
        }
        uint8_t type = buf[pos];
        uint16_t num_points = pebble_read_u16_le(buf + pos + 7u);
        pos += 9u;

        if (type < PEBBLE_PDC_TYPE_PATH || type > PEBBLE_PDC_TYPE_PRECISE_PATH) {
            return false;
        }
        if (type == PEBBLE_PDC_TYPE_CIRCLE && num_points != 1u) {
            return false;
        }
        if ((size_t)num_points > (end - pos) / 4u) {
            return false;
        }
        if (total_points > (UINT32_MAX - (uint32_t)num_points)) {
            return false;
        }
        total_points += (uint32_t)num_points;
        pos += (size_t)num_points * 4u;
    }

    if (next_pos_out != NULL) {
        *next_pos_out = pos;
    }
    if (num_commands_out != NULL) {
        *num_commands_out = num_commands;
    }
    if (total_points_out != NULL) {
        *total_points_out = total_points;
    }
    return true;
}

static void pdc_command_list_destroy_contents(pebble_gdraw_command_list_t *list) {
    if (list == NULL) {
        return;
    }
    if (list->points_pool != NULL) {
        pebble_app_free(list->points_pool);
        list->points_pool = NULL;
    }
    if (list->commands != NULL) {
        pebble_app_free(list->commands);
        list->commands = NULL;
    }
    list->num_commands = 0u;
    list->total_points = 0u;
}

static bool pdc_command_list_clone(
    const pebble_gdraw_command_list_t *src,
    pebble_gdraw_command_list_t *dst) {
    if (src == NULL || dst == NULL) {
        return false;
    }
    dst->num_commands = src->num_commands;
    dst->commands = NULL;
    dst->points_pool = NULL;
    dst->total_points = src->total_points;

    if (src->num_commands > 0u) {
        dst->commands = (pebble_gdraw_command_t *)pebble_app_calloc(
            (size_t)src->num_commands, sizeof(pebble_gdraw_command_t));
        if (dst->commands == NULL) {
            dst->num_commands = 0u;
            dst->total_points = 0u;
            return false;
        }
    }
    if (src->total_points > 0u) {
        dst->points_pool = (pebble_gpoint_t *)pebble_app_calloc(
            (size_t)src->total_points, sizeof(pebble_gpoint_t));
        if (dst->points_pool == NULL) {
            pdc_command_list_destroy_contents(dst);
            return false;
        }
    }

    uint32_t pt_cursor = 0u;
    for (uint32_t i = 0u; i < (uint32_t)src->num_commands; ++i) {
        dst->commands[i] = src->commands[i];
        uint16_t np = src->commands[i].num_points;
        if (np > 0u && src->commands[i].points != NULL) {
            dst->commands[i].points = dst->points_pool + pt_cursor;
            for (uint32_t p = 0u; p < (uint32_t)np; ++p) {
                dst->commands[i].points[p] = src->commands[i].points[p];
            }
            pt_cursor += (uint32_t)np;
        } else {
            dst->commands[i].points = NULL;
        }
    }
    return true;
}

static bool pdc_parse_command_list(
    const uint8_t *buf,
    size_t start,
    size_t end,
    pebble_gdraw_command_list_t *out,
    size_t *next_pos_out) {
    uint16_t num_commands = 0u;
    uint32_t total_points = 0u;
    size_t validated_end = 0u;
    if (!pdc_validate_command_list(buf, start, end, &validated_end, &num_commands, &total_points)) {
        return false;
    }

    out->num_commands = num_commands;
    out->commands = NULL;
    out->points_pool = NULL;
    out->total_points = total_points;

    if (num_commands > 0u) {
        out->commands = (pebble_gdraw_command_t *)pebble_app_calloc(
            (size_t)num_commands, sizeof(pebble_gdraw_command_t));
        if (out->commands == NULL) {
            return false;
        }
    }
    if (total_points > 0u) {
        out->points_pool = (pebble_gpoint_t *)pebble_app_calloc(
            (size_t)total_points, sizeof(pebble_gpoint_t));
        if (out->points_pool == NULL) {
            pdc_command_list_destroy_contents(out);
            return false;
        }
    }

    size_t pos = start + 2u;
    uint32_t pt_cursor = 0u;
    for (uint32_t i = 0u; i < (uint32_t)num_commands; ++i) {
        pebble_gdraw_command_t *cmd = &out->commands[i];
        uint8_t type = buf[pos];
        uint8_t flags = buf[pos + 1u];
        uint8_t stroke_color = buf[pos + 2u];
        uint8_t stroke_width = buf[pos + 3u];
        uint8_t fill_color = buf[pos + 4u];
        uint16_t extra = pebble_read_u16_le(buf + pos + 5u);
        uint16_t num_points = pebble_read_u16_le(buf + pos + 7u);
        pos += 9u;

        cmd->type = type;
        cmd->hidden = ((flags & PEBBLE_PDC_FLAG_HIDDEN) != 0u);
        cmd->stroke_color.argb = stroke_color;
        cmd->stroke_width = stroke_width;
        cmd->fill_color.argb = fill_color;
        if (type == PEBBLE_PDC_TYPE_CIRCLE) {
            cmd->radius = extra;
            cmd->path_open = false;
        } else {
            cmd->radius = 0u;
            cmd->path_open = (extra != 0u);
        }
        cmd->num_points = num_points;
        cmd->points = (num_points > 0u) ? (out->points_pool + pt_cursor) : NULL;

        for (uint32_t p = 0u; p < (uint32_t)num_points; ++p) {
            cmd->points[p].x = pdc_read_i16_le(buf + pos);
            cmd->points[p].y = pdc_read_i16_le(buf + pos + 2u);
            pos += 4u;
        }
        pt_cursor += (uint32_t)num_points;
    }

    if (next_pos_out != NULL) {
        *next_pos_out = validated_end;
    }
    return true;
}

pebble_gdraw_command_image_t *pebble_pdc_image_create_from_buffer(const uint8_t *data, size_t len) {
    if (data == NULL || len < 8u) {
        return NULL;
    }
    if (data[0] != 'P' || data[1] != 'D' || data[2] != 'C' || data[3] != 'I') {
        return NULL;
    }
    uint32_t data_size = pebble_read_u32_le(data + 4u);
    if ((size_t)data_size > len - 8u || data_size < 8u) {
        return NULL;
    }
    size_t payload_end = 8u + (size_t)data_size;
    if (data[8] != PEBBLE_PDC_VERSION_1) {
        return NULL;
    }
    int16_t view_w = pdc_read_i16_le(data + 10u);
    int16_t view_h = pdc_read_i16_le(data + 12u);

    if (!pdc_validate_command_list(data, 14u, payload_end, NULL, NULL, NULL)) {
        return NULL;
    }

    pebble_gdraw_command_image_t *img =
        (pebble_gdraw_command_image_t *)pebble_app_calloc(1u, sizeof(pebble_gdraw_command_image_t));
    if (img == NULL) {
        return NULL;
    }
    img->bounds_size.w = view_w;
    img->bounds_size.h = view_h;
    if (!pdc_parse_command_list(data, 14u, payload_end, &img->command_list, NULL)) {
        pebble_app_free(img);
        return NULL;
    }
    return img;
}

static void pdc_sequence_destroy_internal(pebble_gdraw_command_sequence_t *seq) {
    if (seq == NULL) {
        return;
    }
    if (seq->frames != NULL) {
        for (uint32_t f = 0u; f < seq->num_frames; ++f) {
            pdc_command_list_destroy_contents(&seq->frames[f].command_list);
        }
        pebble_app_free(seq->frames);
        seq->frames = NULL;
    }
    pebble_app_free(seq);
}

pebble_gdraw_command_sequence_t *pebble_pdc_sequence_create_from_buffer(const uint8_t *data, size_t len) {
    if (data == NULL || len < 8u) {
        return NULL;
    }
    if (data[0] != 'P' || data[1] != 'D' || data[2] != 'C' || data[3] != 'S') {
        return NULL;
    }
    uint32_t data_size = pebble_read_u32_le(data + 4u);
    if ((size_t)data_size > len - 8u || data_size < 10u) {
        return NULL;
    }
    size_t payload_end = 8u + (size_t)data_size;
    if (data[8] != PEBBLE_PDC_VERSION_1) {
        return NULL;
    }

    int16_t view_w = pdc_read_i16_le(data + 10u);
    int16_t view_h = pdc_read_i16_le(data + 12u);
    uint16_t play_count = pebble_read_u16_le(data + 14u);
    uint16_t frame_count = pebble_read_u16_le(data + 16u);

    /* Pass 1: validate every frame header and command list before allocating. */
    size_t pos = 18u;
    for (uint32_t f = 0u; f < (uint32_t)frame_count; ++f) {
        if ((payload_end - pos) < 2u) {
            return NULL;
        }
        pos += 2u; /* uint16_t duration */
        size_t next_pos = 0u;
        if (!pdc_validate_command_list(data, pos, payload_end, &next_pos, NULL, NULL)) {
            return NULL;
        }
        pos = next_pos;
    }

    pebble_gdraw_command_sequence_t *seq = (pebble_gdraw_command_sequence_t *)pebble_app_calloc(
        1u, sizeof(pebble_gdraw_command_sequence_t));
    if (seq == NULL) {
        return NULL;
    }
    seq->bounds_size.w = view_w;
    seq->bounds_size.h = view_h;
    seq->play_count = (uint32_t)play_count;
    seq->num_frames = (uint32_t)frame_count;
    seq->frames = NULL;

    if (frame_count > 0u) {
        seq->frames = (pebble_gdraw_command_frame_t *)pebble_app_calloc(
            (size_t)frame_count, sizeof(pebble_gdraw_command_frame_t));
        if (seq->frames == NULL) {
            pebble_app_free(seq);
            return NULL;
        }
    }

    pos = 18u;
    for (uint32_t f = 0u; f < (uint32_t)frame_count; ++f) {
        seq->frames[f].duration = (uint32_t)pebble_read_u16_le(data + pos);
        pos += 2u;
        size_t next_pos = 0u;
        if (!pdc_parse_command_list(data, pos, payload_end, &seq->frames[f].command_list, &next_pos)) {
            pdc_sequence_destroy_internal(seq);
            return NULL;
        }
        pos = next_pos;
    }
    return seq;
}

/* --- Rasterization --- */

static inline int32_t pdc_coord_to_px(int16_t raw, bool precise) {
    if (!precise) {
        return (int32_t)raw;
    }
    int32_t v = (int32_t)raw + 4;
    return (v >= 0) ? (v / 8) : -((7 - v) / 8);
}

static void pdc_fill_polygon(
    const pebble_gcontext_t *ctx,
    const pebble_gpoint_t *pts,
    uint32_t n,
    bool precise,
    uint8_t argb) {
    if (ctx == NULL || pts == NULL || n < 3u) {
        return;
    }

    int32_t min_y = pdc_coord_to_px(pts[0].y, precise);
    int32_t max_y = min_y;
    for (uint32_t i = 1u; i < n; ++i) {
        int32_t py = pdc_coord_to_px(pts[i].y, precise);
        if (py < min_y) min_y = py;
        if (py > max_y) max_y = py;
    }

    int16_t fb_w = 0;
    int16_t fb_h = 0;
    pebble_gfx_get_display_size(&fb_w, &fb_h);
    pebble_gpoint_t origin = pebble_gfx_get_origin(ctx);

    int32_t scan_min_y = -origin.y;
    int32_t scan_max_y = (int32_t)fb_h - 1 - origin.y;
    if (min_y > scan_min_y) scan_min_y = min_y;
    if (max_y < scan_max_y) scan_max_y = max_y;
    if (scan_min_y > scan_max_y) {
        return;
    }

    int32_t clip_min_x = -origin.x;
    int32_t clip_max_x = (int32_t)fb_w - 1 - origin.x;

    int32_t stack_nodes[PEBBLE_PDC_STACK_NODES];
    int32_t *nodes = stack_nodes;
    size_t alloc_bytes = 0u;
    uint32_t node_cap = PEBBLE_PDC_STACK_NODES;
    if (n > PEBBLE_PDC_STACK_NODES) {
        alloc_bytes = (size_t)n * sizeof(int32_t);
        nodes = (int32_t *)pebble_rt_alloc_data(alloc_bytes);
        if (nodes != NULL) {
            node_cap = n;
        } else {
            nodes = stack_nodes;
            alloc_bytes = 0u;
        }
    }

    for (int32_t y = scan_min_y; y <= scan_max_y; ++y) {
        uint32_t node_count = 0u;
        uint32_t j = n - 1u;
        for (uint32_t i = 0u; i < n; ++i) {
            int32_t yi = pdc_coord_to_px(pts[i].y, precise);
            int32_t yj = pdc_coord_to_px(pts[j].y, precise);
            if (((yi <= y && yj > y) || (yj <= y && yi > y)) && node_count < node_cap) {
                int32_t x0 = pdc_coord_to_px(pts[i].x, precise);
                int32_t y0 = yi;
                int32_t x1 = pdc_coord_to_px(pts[j].x, precise);
                int32_t y1 = yj;
                if (y0 > y1) {
                    int32_t tx = x0; x0 = x1; x1 = tx;
                    int32_t ty = y0; y0 = y1; y1 = ty;
                }
                uint32_t step = (uint32_t)(y - y0);
                uint32_t dy = (uint32_t)(y1 - y0);
                int32_t dx = x1 - x0;
                uint32_t abs_dx = (dx >= 0) ? (uint32_t)dx : (uint32_t)(-dx);
                uint32_t off = (step * abs_dx) / dy;
                nodes[node_count++] = (dx >= 0) ? (x0 + (int32_t)off) : (x0 - (int32_t)off);
            }
            j = i;
        }

        for (uint32_t a = 1u; a < node_count; ++a) {
            int32_t key = nodes[a];
            uint32_t b = a;
            while (b > 0u && nodes[b - 1u] > key) {
                nodes[b] = nodes[b - 1u];
                --b;
            }
            nodes[b] = key;
        }

        for (uint32_t k = 0u; k + 1u < node_count; k += 2u) {
            int32_t x_start = nodes[k];
            int32_t x_end = nodes[k + 1u];
            if (x_start < clip_min_x) x_start = clip_min_x;
            if (x_end > clip_max_x) x_end = clip_max_x;
            for (int32_t x = x_start; x <= x_end; ++x) {
                pebble_gfx_plot_local(ctx, x, y, argb);
            }
        }
    }

    if (alloc_bytes != 0u) {
        pebble_rt_free_data(nodes, alloc_bytes);
    }
}

static void pdc_draw_command_internal(const pebble_gcontext_t *ctx, const pebble_gdraw_command_t *cmd) {
    if (ctx == NULL || cmd == NULL || cmd->hidden) {
        return;
    }

    if (cmd->type == PEBBLE_PDC_TYPE_CIRCLE) {
        if (cmd->points == NULL || cmd->num_points < 1u) {
            return;
        }
        int32_t cx = cmd->points[0].x;
        int32_t cy = cmd->points[0].y;
        int32_t r = (int32_t)cmd->radius;
        if (pebble_gcolor8_alpha(cmd->fill_color) != 0u) {
            pebble_gfx_fill_circle_raw(ctx, cx, cy, r, cmd->fill_color.argb);
        }
        if (cmd->stroke_width > 0u && pebble_gcolor8_alpha(cmd->stroke_color) != 0u) {
            pebble_gfx_draw_circle_outline_raw(ctx, cx, cy, r, cmd->stroke_width, cmd->stroke_color.argb);
        }
        return;
    }

    if (cmd->type == PEBBLE_PDC_TYPE_PATH || cmd->type == PEBBLE_PDC_TYPE_PRECISE_PATH) {
        uint32_t n = (uint32_t)cmd->num_points;
        bool precise = (cmd->type == PEBBLE_PDC_TYPE_PRECISE_PATH);
        if (cmd->points == NULL || n == 0u) {
            return;
        }
        if (!cmd->path_open && n >= 3u && pebble_gcolor8_alpha(cmd->fill_color) != 0u) {
            pdc_fill_polygon(ctx, cmd->points, n, precise, cmd->fill_color.argb);
        }
        if (cmd->stroke_width > 0u && n >= 2u && pebble_gcolor8_alpha(cmd->stroke_color) != 0u) {
            for (uint32_t i = 0u; i + 1u < n; ++i) {
                pebble_gfx_draw_line_raw(
                    ctx,
                    pdc_coord_to_px(cmd->points[i].x, precise),
                    pdc_coord_to_px(cmd->points[i].y, precise),
                    pdc_coord_to_px(cmd->points[i + 1u].x, precise),
                    pdc_coord_to_px(cmd->points[i + 1u].y, precise),
                    cmd->stroke_width,
                    cmd->stroke_color.argb);
            }
            if (!cmd->path_open && n >= 3u) {
                pebble_gfx_draw_line_raw(
                    ctx,
                    pdc_coord_to_px(cmd->points[n - 1u].x, precise),
                    pdc_coord_to_px(cmd->points[n - 1u].y, precise),
                    pdc_coord_to_px(cmd->points[0].x, precise),
                    pdc_coord_to_px(cmd->points[0].y, precise),
                    cmd->stroke_width,
                    cmd->stroke_color.argb);
            }
        }
    }
}

static void pdc_draw_command_list_internal(
    const pebble_gcontext_t *ctx,
    const pebble_gdraw_command_list_t *list) {
    if (ctx == NULL || list == NULL || list->commands == NULL) {
        return;
    }
    for (uint32_t i = 0u; i < (uint32_t)list->num_commands; ++i) {
        pdc_draw_command_internal(ctx, &list->commands[i]);
    }
}

/* --- GDrawCommand Syscall Shims (17) --- */

static void shim_command_draw(pebble_gcontext_t *ctx, pebble_gdraw_command_t *command) {
    pebble_rt_record_syscall(PEBBLE_SYS_GDRAW_COMMAND_DRAW, true);
    if (ctx == NULL || command == NULL) {
        return;
    }
    pebble_gcontext_state_t saved;
    pebble_gfx_save_state(ctx, &saved);
    pdc_draw_command_internal(ctx, command);
    pebble_gfx_restore_state(ctx, &saved);
}

static uint8_t shim_command_get_type(pebble_gdraw_command_t *command) {
    pebble_rt_record_syscall(PEBBLE_SYS_GDRAW_COMMAND_GET_TYPE, true);
    return (command != NULL) ? command->type : (uint8_t)PEBBLE_PDC_TYPE_INVALID;
}

static void shim_command_set_fill_color(pebble_gdraw_command_t *command, pebble_gcolor8_t fill_color) {
    pebble_rt_record_syscall(PEBBLE_SYS_GDRAW_COMMAND_SET_FILL_COLOR, true);
    if (command != NULL) {
        command->fill_color = fill_color;
    }
}

static pebble_gcolor8_t shim_command_get_fill_color(pebble_gdraw_command_t *command) {
    pebble_rt_record_syscall(PEBBLE_SYS_GDRAW_COMMAND_GET_FILL_COLOR, true);
    pebble_gcolor8_t clear = {.argb = PEBBLE_GCOLOR_CLEAR};
    return (command != NULL) ? command->fill_color : clear;
}

static void shim_command_set_stroke_color(pebble_gdraw_command_t *command, pebble_gcolor8_t stroke_color) {
    pebble_rt_record_syscall(PEBBLE_SYS_GDRAW_COMMAND_SET_STROKE_COLOR, true);
    if (command != NULL) {
        command->stroke_color = stroke_color;
    }
}

static pebble_gcolor8_t shim_command_get_stroke_color(pebble_gdraw_command_t *command) {
    pebble_rt_record_syscall(PEBBLE_SYS_GDRAW_COMMAND_GET_STROKE_COLOR, true);
    pebble_gcolor8_t clear = {.argb = PEBBLE_GCOLOR_CLEAR};
    return (command != NULL) ? command->stroke_color : clear;
}

static void shim_command_set_stroke_width(pebble_gdraw_command_t *command, uint8_t stroke_width) {
    pebble_rt_record_syscall(PEBBLE_SYS_GDRAW_COMMAND_SET_STROKE_WIDTH, true);
    if (command != NULL) {
        command->stroke_width = stroke_width;
    }
}

static uint8_t shim_command_get_stroke_width(pebble_gdraw_command_t *command) {
    pebble_rt_record_syscall(PEBBLE_SYS_GDRAW_COMMAND_GET_STROKE_WIDTH, true);
    return (command != NULL) ? command->stroke_width : 0u;
}

static uint16_t shim_command_get_num_points(pebble_gdraw_command_t *command) {
    pebble_rt_record_syscall(PEBBLE_SYS_GDRAW_COMMAND_GET_NUM_POINTS, true);
    return (command != NULL) ? command->num_points : 0u;
}

static void shim_command_set_point(
    pebble_gdraw_command_t *command,
    uint16_t point_idx,
    pebble_gpoint_t point) {
    pebble_rt_record_syscall(PEBBLE_SYS_GDRAW_COMMAND_SET_POINT, true);
    if (command != NULL && command->points != NULL && point_idx < command->num_points) {
        command->points[point_idx] = point;
    }
}

static pebble_gpoint_t shim_command_get_point(pebble_gdraw_command_t *command, uint16_t point_idx) {
    pebble_rt_record_syscall(PEBBLE_SYS_GDRAW_COMMAND_GET_POINT, true);
    pebble_gpoint_t zero = {0, 0};
    if (command == NULL || command->points == NULL || point_idx >= command->num_points) {
        return zero;
    }
    return command->points[point_idx];
}

static void shim_command_set_radius(pebble_gdraw_command_t *command, uint16_t radius) {
    pebble_rt_record_syscall(PEBBLE_SYS_GDRAW_COMMAND_SET_RADIUS, true);
    if (command != NULL && command->type == PEBBLE_PDC_TYPE_CIRCLE) {
        command->radius = radius;
    }
}

static uint16_t shim_command_get_radius(pebble_gdraw_command_t *command) {
    pebble_rt_record_syscall(PEBBLE_SYS_GDRAW_COMMAND_GET_RADIUS, true);
    if (command != NULL && command->type == PEBBLE_PDC_TYPE_CIRCLE) {
        return command->radius;
    }
    return 0u;
}

static void shim_command_set_path_open(pebble_gdraw_command_t *command, bool path_open) {
    pebble_rt_record_syscall(PEBBLE_SYS_GDRAW_COMMAND_SET_PATH_OPEN, true);
    if (command != NULL &&
        (command->type == PEBBLE_PDC_TYPE_PATH || command->type == PEBBLE_PDC_TYPE_PRECISE_PATH)) {
        command->path_open = path_open;
    }
}

static bool shim_command_get_path_open(pebble_gdraw_command_t *command) {
    pebble_rt_record_syscall(PEBBLE_SYS_GDRAW_COMMAND_GET_PATH_OPEN, true);
    if (command != NULL &&
        (command->type == PEBBLE_PDC_TYPE_PATH || command->type == PEBBLE_PDC_TYPE_PRECISE_PATH)) {
        return command->path_open;
    }
    return false;
}

static void shim_command_set_hidden(pebble_gdraw_command_t *command, bool hidden) {
    pebble_rt_record_syscall(PEBBLE_SYS_GDRAW_COMMAND_SET_HIDDEN, true);
    if (command != NULL) {
        command->hidden = hidden;
    }
}

static bool shim_command_get_hidden(pebble_gdraw_command_t *command) {
    pebble_rt_record_syscall(PEBBLE_SYS_GDRAW_COMMAND_GET_HIDDEN, true);
    return (command != NULL) ? command->hidden : false;
}

/* --- GDrawCommandList Syscall Shims (4) --- */

static void shim_list_iterate(
    pebble_gdraw_command_list_t *list,
    pebble_gdraw_command_list_iterator_cb_t cb,
    void *ctx) {
    pebble_rt_record_syscall(PEBBLE_SYS_GDRAW_COMMAND_LIST_ITERATE, true);
    if (list == NULL || cb == NULL || list->commands == NULL) {
        return;
    }
    for (uint32_t i = 0u; i < (uint32_t)list->num_commands; ++i) {
        if (!cb(&list->commands[i], i, ctx)) {
            break;
        }
    }
}

static void shim_list_draw(pebble_gcontext_t *ctx, pebble_gdraw_command_list_t *list) {
    pebble_rt_record_syscall(PEBBLE_SYS_GDRAW_COMMAND_LIST_DRAW, true);
    if (ctx == NULL || list == NULL) {
        return;
    }
    pebble_gcontext_state_t saved;
    pebble_gfx_save_state(ctx, &saved);
    pdc_draw_command_list_internal(ctx, list);
    pebble_gfx_restore_state(ctx, &saved);
}

static pebble_gdraw_command_t *shim_list_get_command(
    pebble_gdraw_command_list_t *list,
    uint16_t command_idx) {
    pebble_rt_record_syscall(PEBBLE_SYS_GDRAW_COMMAND_LIST_GET_COMMAND, true);
    if (list == NULL || list->commands == NULL || command_idx >= list->num_commands) {
        return NULL;
    }
    return &list->commands[command_idx];
}

static uint32_t shim_list_get_num_commands(pebble_gdraw_command_list_t *list) {
    pebble_rt_record_syscall(PEBBLE_SYS_GDRAW_COMMAND_LIST_GET_NUM_COMMANDS, true);
    return (list != NULL) ? (uint32_t)list->num_commands : 0u;
}

/* --- GDrawCommandImage Syscall Shims (7) --- */

static pebble_gdraw_command_image_t *shim_image_create_with_resource(uint32_t resource_id) {
    pebble_rt_record_syscall(PEBBLE_SYS_GDRAW_COMMAND_IMAGE_CREATE_WITH_RESOURCE, true);
    uint32_t abs_off = 0u;
    uint32_t length = 0u;
    if (!pebble_res_lookup_id(resource_id, &abs_off, &length) || length < 8u) {
        return NULL;
    }
    uint8_t *buf = (uint8_t *)pebble_rt_alloc_data((size_t)length);
    if (buf == NULL) {
        return NULL;
    }
    size_t got = pebble_res_read_abs(abs_off, buf, (size_t)length);
    pebble_gdraw_command_image_t *img = NULL;
    if (got == (size_t)length) {
        img = pebble_pdc_image_create_from_buffer(buf, (size_t)length);
    }
    pebble_rt_free_data(buf, (size_t)length);
    return img;
}

static pebble_gdraw_command_image_t *shim_image_clone(pebble_gdraw_command_image_t *image) {
    pebble_rt_record_syscall(PEBBLE_SYS_GDRAW_COMMAND_IMAGE_CLONE, true);
    if (image == NULL) {
        return NULL;
    }
    pebble_gdraw_command_image_t *copy =
        (pebble_gdraw_command_image_t *)pebble_app_calloc(1u, sizeof(pebble_gdraw_command_image_t));
    if (copy == NULL) {
        return NULL;
    }
    copy->bounds_size = image->bounds_size;
    if (!pdc_command_list_clone(&image->command_list, &copy->command_list)) {
        pebble_app_free(copy);
        return NULL;
    }
    return copy;
}

static void shim_image_destroy(pebble_gdraw_command_image_t *image) {
    pebble_rt_record_syscall(PEBBLE_SYS_GDRAW_COMMAND_IMAGE_DESTROY, true);
    if (image == NULL) {
        return;
    }
    pdc_command_list_destroy_contents(&image->command_list);
    pebble_app_free(image);
}

static void shim_image_draw(
    pebble_gcontext_t *ctx,
    pebble_gdraw_command_image_t *image,
    pebble_gpoint_t offset) {
    pebble_rt_record_syscall(PEBBLE_SYS_GDRAW_COMMAND_IMAGE_DRAW, true);
    if (ctx == NULL || image == NULL) {
        return;
    }
    pebble_gcontext_state_t saved;
    pebble_gfx_save_state(ctx, &saved);

    pebble_gpoint_t orig = pebble_gfx_get_origin(ctx);
    orig.x = (int16_t)(orig.x + offset.x);
    orig.y = (int16_t)(orig.y + offset.y);
    pebble_gfx_set_origin_internal(ctx, orig);

    pdc_draw_command_list_internal(ctx, &image->command_list);

    pebble_gfx_restore_state(ctx, &saved);
}

static pebble_gsize_t shim_image_get_bounds_size(pebble_gdraw_command_image_t *image) {
    pebble_rt_record_syscall(PEBBLE_SYS_GDRAW_COMMAND_IMAGE_GET_BOUNDS_SIZE, true);
    pebble_gsize_t zero = {0, 0};
    return (image != NULL) ? image->bounds_size : zero;
}

static void shim_image_set_bounds_size(pebble_gdraw_command_image_t *image, pebble_gsize_t size) {
    pebble_rt_record_syscall(PEBBLE_SYS_GDRAW_COMMAND_IMAGE_SET_BOUNDS_SIZE, true);
    if (image != NULL) {
        image->bounds_size = size;
    }
}

static pebble_gdraw_command_list_t *shim_image_get_command_list(pebble_gdraw_command_image_t *image) {
    pebble_rt_record_syscall(PEBBLE_SYS_GDRAW_COMMAND_IMAGE_GET_COMMAND_LIST, true);
    return (image != NULL) ? &image->command_list : NULL;
}

/* --- GDrawCommandFrame Syscall Shims (4) --- */

static void shim_frame_draw(
    pebble_gcontext_t *ctx,
    pebble_gdraw_command_sequence_t *sequence,
    pebble_gdraw_command_frame_t *frame,
    pebble_gpoint_t offset) {
    (void)sequence;
    pebble_rt_record_syscall(PEBBLE_SYS_GDRAW_COMMAND_FRAME_DRAW, true);
    if (ctx == NULL || frame == NULL) {
        return;
    }
    pebble_gcontext_state_t saved;
    pebble_gfx_save_state(ctx, &saved);

    pebble_gpoint_t orig = pebble_gfx_get_origin(ctx);
    orig.x = (int16_t)(orig.x + offset.x);
    orig.y = (int16_t)(orig.y + offset.y);
    pebble_gfx_set_origin_internal(ctx, orig);

    pdc_draw_command_list_internal(ctx, &frame->command_list);

    pebble_gfx_restore_state(ctx, &saved);
}

static void shim_frame_set_duration(pebble_gdraw_command_frame_t *frame, uint32_t duration) {
    pebble_rt_record_syscall(PEBBLE_SYS_GDRAW_COMMAND_FRAME_SET_DURATION, true);
    if (frame != NULL) {
        frame->duration = duration;
    }
}

static uint32_t shim_frame_get_duration(pebble_gdraw_command_frame_t *frame) {
    pebble_rt_record_syscall(PEBBLE_SYS_GDRAW_COMMAND_FRAME_GET_DURATION, true);
    return (frame != NULL) ? frame->duration : 0u;
}

static pebble_gdraw_command_list_t *shim_frame_get_command_list(pebble_gdraw_command_frame_t *frame) {
    pebble_rt_record_syscall(PEBBLE_SYS_GDRAW_COMMAND_FRAME_GET_COMMAND_LIST, true);
    return (frame != NULL) ? &frame->command_list : NULL;
}

/* --- GDrawCommandSequence Syscall Shims (11) --- */

static pebble_gdraw_command_sequence_t *shim_sequence_create_with_resource(uint32_t resource_id) {
    pebble_rt_record_syscall(PEBBLE_SYS_GDRAW_COMMAND_SEQUENCE_CREATE_WITH_RESOURCE, true);
    uint32_t abs_off = 0u;
    uint32_t length = 0u;
    if (!pebble_res_lookup_id(resource_id, &abs_off, &length) || length < 8u) {
        return NULL;
    }
    uint8_t *buf = (uint8_t *)pebble_rt_alloc_data((size_t)length);
    if (buf == NULL) {
        return NULL;
    }
    size_t got = pebble_res_read_abs(abs_off, buf, (size_t)length);
    pebble_gdraw_command_sequence_t *seq = NULL;
    if (got == (size_t)length) {
        seq = pebble_pdc_sequence_create_from_buffer(buf, (size_t)length);
    }
    pebble_rt_free_data(buf, (size_t)length);
    return seq;
}

static pebble_gdraw_command_sequence_t *shim_sequence_clone(pebble_gdraw_command_sequence_t *sequence) {
    pebble_rt_record_syscall(PEBBLE_SYS_GDRAW_COMMAND_SEQUENCE_CLONE, true);
    if (sequence == NULL) {
        return NULL;
    }
    pebble_gdraw_command_sequence_t *copy = (pebble_gdraw_command_sequence_t *)pebble_app_calloc(
        1u, sizeof(pebble_gdraw_command_sequence_t));
    if (copy == NULL) {
        return NULL;
    }
    copy->bounds_size = sequence->bounds_size;
    copy->play_count = sequence->play_count;
    copy->num_frames = sequence->num_frames;
    copy->frames = NULL;

    if (sequence->num_frames > 0u) {
        copy->frames = (pebble_gdraw_command_frame_t *)pebble_app_calloc(
            (size_t)sequence->num_frames, sizeof(pebble_gdraw_command_frame_t));
        if (copy->frames == NULL) {
            pebble_app_free(copy);
            return NULL;
        }
        for (uint32_t f = 0u; f < sequence->num_frames; ++f) {
            copy->frames[f].duration = sequence->frames[f].duration;
            if (!pdc_command_list_clone(&sequence->frames[f].command_list, &copy->frames[f].command_list)) {
                pdc_sequence_destroy_internal(copy);
                return NULL;
            }
        }
    }
    return copy;
}

static void shim_sequence_destroy(pebble_gdraw_command_sequence_t *sequence) {
    pebble_rt_record_syscall(PEBBLE_SYS_GDRAW_COMMAND_SEQUENCE_DESTROY, true);
    pdc_sequence_destroy_internal(sequence);
}

static pebble_gdraw_command_frame_t *shim_sequence_get_frame_by_elapsed(
    pebble_gdraw_command_sequence_t *sequence,
    uint32_t elapsed_ms) {
    pebble_rt_record_syscall(PEBBLE_SYS_GDRAW_COMMAND_SEQUENCE_GET_FRAME_BY_ELAPSED, true);
    if (sequence == NULL || sequence->frames == NULL || sequence->num_frames == 0u) {
        return NULL;
    }
    uint64_t accum = 0u;
    for (uint32_t f = 0u; f < sequence->num_frames; ++f) {
        accum += (uint64_t)sequence->frames[f].duration;
        if ((uint64_t)elapsed_ms < accum) {
            return &sequence->frames[f];
        }
    }
    return &sequence->frames[sequence->num_frames - 1u];
}

static pebble_gdraw_command_frame_t *shim_sequence_get_frame_by_index(
    pebble_gdraw_command_sequence_t *sequence,
    uint32_t index) {
    pebble_rt_record_syscall(PEBBLE_SYS_GDRAW_COMMAND_SEQUENCE_GET_FRAME_BY_INDEX, true);
    if (sequence == NULL || sequence->frames == NULL || index >= sequence->num_frames) {
        return NULL;
    }
    return &sequence->frames[index];
}

static pebble_gsize_t shim_sequence_get_bounds_size(pebble_gdraw_command_sequence_t *sequence) {
    pebble_rt_record_syscall(PEBBLE_SYS_GDRAW_COMMAND_SEQUENCE_GET_BOUNDS_SIZE, true);
    pebble_gsize_t zero = {0, 0};
    return (sequence != NULL) ? sequence->bounds_size : zero;
}

static void shim_sequence_set_bounds_size(pebble_gdraw_command_sequence_t *sequence, pebble_gsize_t size) {
    pebble_rt_record_syscall(PEBBLE_SYS_GDRAW_COMMAND_SEQUENCE_SET_BOUNDS_SIZE, true);
    if (sequence != NULL) {
        sequence->bounds_size = size;
    }
}

static uint32_t shim_sequence_get_play_count(pebble_gdraw_command_sequence_t *sequence) {
    pebble_rt_record_syscall(PEBBLE_SYS_GDRAW_COMMAND_SEQUENCE_GET_PLAY_COUNT, true);
    return (sequence != NULL) ? sequence->play_count : 0u;
}

static void shim_sequence_set_play_count(pebble_gdraw_command_sequence_t *sequence, uint32_t play_count) {
    pebble_rt_record_syscall(PEBBLE_SYS_GDRAW_COMMAND_SEQUENCE_SET_PLAY_COUNT, true);
    if (sequence != NULL) {
        sequence->play_count = play_count;
    }
}

static uint32_t shim_sequence_get_total_duration(pebble_gdraw_command_sequence_t *sequence) {
    pebble_rt_record_syscall(PEBBLE_SYS_GDRAW_COMMAND_SEQUENCE_GET_TOTAL_DURATION, true);
    if (sequence == NULL || sequence->frames == NULL) {
        return 0u;
    }
    uint64_t total = 0u;
    for (uint32_t f = 0u; f < sequence->num_frames; ++f) {
        total += (uint64_t)sequence->frames[f].duration;
    }
    return (total > (uint64_t)UINT32_MAX) ? UINT32_MAX : (uint32_t)total;
}

static uint32_t shim_sequence_get_num_frames(pebble_gdraw_command_sequence_t *sequence) {
    pebble_rt_record_syscall(PEBBLE_SYS_GDRAW_COMMAND_SEQUENCE_GET_NUM_FRAMES, true);
    return (sequence != NULL) ? sequence->num_frames : 0u;
}

void pebble_pdc_reset(void) {
}

void pebble_pdc_deinit(void) {
}

void pebble_pdc_register_syscalls(void **table) {
    if (table == NULL) {
        return;
    }
    /* GDrawCommand (17) */
    table[PEBBLE_SYS_GDRAW_COMMAND_DRAW] = (void *)shim_command_draw;
    table[PEBBLE_SYS_GDRAW_COMMAND_GET_TYPE] = (void *)shim_command_get_type;
    table[PEBBLE_SYS_GDRAW_COMMAND_SET_FILL_COLOR] = (void *)shim_command_set_fill_color;
    table[PEBBLE_SYS_GDRAW_COMMAND_GET_FILL_COLOR] = (void *)shim_command_get_fill_color;
    table[PEBBLE_SYS_GDRAW_COMMAND_SET_STROKE_COLOR] = (void *)shim_command_set_stroke_color;
    table[PEBBLE_SYS_GDRAW_COMMAND_GET_STROKE_COLOR] = (void *)shim_command_get_stroke_color;
    table[PEBBLE_SYS_GDRAW_COMMAND_SET_STROKE_WIDTH] = (void *)shim_command_set_stroke_width;
    table[PEBBLE_SYS_GDRAW_COMMAND_GET_STROKE_WIDTH] = (void *)shim_command_get_stroke_width;
    table[PEBBLE_SYS_GDRAW_COMMAND_GET_NUM_POINTS] = (void *)shim_command_get_num_points;
    table[PEBBLE_SYS_GDRAW_COMMAND_SET_POINT] = (void *)shim_command_set_point;
    table[PEBBLE_SYS_GDRAW_COMMAND_GET_POINT] = (void *)shim_command_get_point;
    table[PEBBLE_SYS_GDRAW_COMMAND_SET_RADIUS] = (void *)shim_command_set_radius;
    table[PEBBLE_SYS_GDRAW_COMMAND_GET_RADIUS] = (void *)shim_command_get_radius;
    table[PEBBLE_SYS_GDRAW_COMMAND_SET_PATH_OPEN] = (void *)shim_command_set_path_open;
    table[PEBBLE_SYS_GDRAW_COMMAND_GET_PATH_OPEN] = (void *)shim_command_get_path_open;
    table[PEBBLE_SYS_GDRAW_COMMAND_SET_HIDDEN] = (void *)shim_command_set_hidden;
    table[PEBBLE_SYS_GDRAW_COMMAND_GET_HIDDEN] = (void *)shim_command_get_hidden;

    /* GDrawCommandList (4) */
    table[PEBBLE_SYS_GDRAW_COMMAND_LIST_ITERATE] = (void *)shim_list_iterate;
    table[PEBBLE_SYS_GDRAW_COMMAND_LIST_DRAW] = (void *)shim_list_draw;
    table[PEBBLE_SYS_GDRAW_COMMAND_LIST_GET_COMMAND] = (void *)shim_list_get_command;
    table[PEBBLE_SYS_GDRAW_COMMAND_LIST_GET_NUM_COMMANDS] = (void *)shim_list_get_num_commands;

    /* GDrawCommandFrame (4) */
    table[PEBBLE_SYS_GDRAW_COMMAND_FRAME_DRAW] = (void *)shim_frame_draw;
    table[PEBBLE_SYS_GDRAW_COMMAND_FRAME_SET_DURATION] = (void *)shim_frame_set_duration;
    table[PEBBLE_SYS_GDRAW_COMMAND_FRAME_GET_DURATION] = (void *)shim_frame_get_duration;
    table[PEBBLE_SYS_GDRAW_COMMAND_FRAME_GET_COMMAND_LIST] = (void *)shim_frame_get_command_list;

    /* GDrawCommandImage (7) */
    table[PEBBLE_SYS_GDRAW_COMMAND_IMAGE_CREATE_WITH_RESOURCE] = (void *)shim_image_create_with_resource;
    table[PEBBLE_SYS_GDRAW_COMMAND_IMAGE_CLONE] = (void *)shim_image_clone;
    table[PEBBLE_SYS_GDRAW_COMMAND_IMAGE_DESTROY] = (void *)shim_image_destroy;
    table[PEBBLE_SYS_GDRAW_COMMAND_IMAGE_DRAW] = (void *)shim_image_draw;
    table[PEBBLE_SYS_GDRAW_COMMAND_IMAGE_GET_BOUNDS_SIZE] = (void *)shim_image_get_bounds_size;
    table[PEBBLE_SYS_GDRAW_COMMAND_IMAGE_SET_BOUNDS_SIZE] = (void *)shim_image_set_bounds_size;
    table[PEBBLE_SYS_GDRAW_COMMAND_IMAGE_GET_COMMAND_LIST] = (void *)shim_image_get_command_list;

    /* GDrawCommandSequence (11) */
    table[PEBBLE_SYS_GDRAW_COMMAND_SEQUENCE_CREATE_WITH_RESOURCE] =
        (void *)shim_sequence_create_with_resource;
    table[PEBBLE_SYS_GDRAW_COMMAND_SEQUENCE_CLONE] = (void *)shim_sequence_clone;
    table[PEBBLE_SYS_GDRAW_COMMAND_SEQUENCE_DESTROY] = (void *)shim_sequence_destroy;
    table[PEBBLE_SYS_GDRAW_COMMAND_SEQUENCE_GET_FRAME_BY_ELAPSED] =
        (void *)shim_sequence_get_frame_by_elapsed;
    table[PEBBLE_SYS_GDRAW_COMMAND_SEQUENCE_GET_FRAME_BY_INDEX] =
        (void *)shim_sequence_get_frame_by_index;
    table[PEBBLE_SYS_GDRAW_COMMAND_SEQUENCE_GET_BOUNDS_SIZE] =
        (void *)shim_sequence_get_bounds_size;
    table[PEBBLE_SYS_GDRAW_COMMAND_SEQUENCE_SET_BOUNDS_SIZE] =
        (void *)shim_sequence_set_bounds_size;
    table[PEBBLE_SYS_GDRAW_COMMAND_SEQUENCE_GET_PLAY_COUNT] =
        (void *)shim_sequence_get_play_count;
    table[PEBBLE_SYS_GDRAW_COMMAND_SEQUENCE_SET_PLAY_COUNT] =
        (void *)shim_sequence_set_play_count;
    table[PEBBLE_SYS_GDRAW_COMMAND_SEQUENCE_GET_TOTAL_DURATION] =
        (void *)shim_sequence_get_total_duration;
    table[PEBBLE_SYS_GDRAW_COMMAND_SEQUENCE_GET_NUM_FRAMES] =
        (void *)shim_sequence_get_num_frames;
}
