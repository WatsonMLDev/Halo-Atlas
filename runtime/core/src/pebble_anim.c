#include <stdarg.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#include "pebble_internal.h"
#include "pebble_syscall_table_gen.h"

#define PEBBLE_ANIM_MAX_SLOTS 64u
#define PEBBLE_ANIM_VARARGS_MAX 20u
#define PEBBLE_ANIM_ARRAY_MAX 256u
#define PEBBLE_ANIM_MAX_DEPTH 8u
#define PEBBLE_ANIM_FRAME_INTERVAL_MS 33u
#define PEBBLE_ANIM_DEFAULT_DURATION_MS 250u

#define PEBBLE_ANIM_DURATION_INFINITE UINT32_MAX
#define PEBBLE_ANIM_PLAY_COUNT_INFINITE UINT32_MAX
#define PEBBLE_ANIM_NORMALIZED_MIN 0
#define PEBBLE_ANIM_NORMALIZED_MAX 65535

enum {
    PEBBLE_ANIM_CURVE_LINEAR = 0u,
    PEBBLE_ANIM_CURVE_EASE_IN = 1u,
    PEBBLE_ANIM_CURVE_EASE_OUT = 2u,
    PEBBLE_ANIM_CURVE_EASE_IN_OUT = 3u,
    PEBBLE_ANIM_CURVE_CUSTOM_FUNCTION = 4u,
    PEBBLE_ANIM_CURVE_CUSTOM_INTERP = 5u,
};

typedef enum {
    PEBBLE_ANIM_KIND_BASIC = 0u,
    PEBBLE_ANIM_KIND_PROPERTY = 1u,
    PEBBLE_ANIM_KIND_SEQUENCE = 2u,
    PEBBLE_ANIM_KIND_SPAWN = 3u,
} pebble_anim_kind_t;

typedef enum {
    PEBBLE_PROP_TYPE_NONE = 0u,
    PEBBLE_PROP_TYPE_INT16 = 1u,
    PEBBLE_PROP_TYPE_UINT32 = 2u,
    PEBBLE_PROP_TYPE_GPOINT = 3u,
    PEBBLE_PROP_TYPE_GRECT = 4u,
    PEBBLE_PROP_TYPE_GCOLOR8 = 5u,
    PEBBLE_PROP_TYPE_CUSTOM = 6u,
} pebble_prop_type_t;

typedef int32_t (*pebble_anim_curve_fn_t)(int32_t linear_distance);
typedef void (*pebble_anim_started_cb_t)(void *animation, void *context);
typedef void (*pebble_anim_stopped_cb_t)(void *animation, bool finished, void *context);

typedef struct {
    pebble_anim_started_cb_t started;
    pebble_anim_stopped_cb_t stopped;
} pebble_anim_handlers_t;

typedef void (*pebble_anim_setup_fn_t)(void *animation);
typedef void (*pebble_anim_update_fn_t)(void *animation, const int32_t progress);
typedef void (*pebble_anim_teardown_fn_t)(void *animation);

typedef struct {
    pebble_anim_setup_fn_t setup;
    pebble_anim_update_fn_t update;
    pebble_anim_teardown_fn_t teardown;
} pebble_anim_implementation_t;

typedef void (*pebble_prop_int16_setter_t)(void *subject, int16_t val);
typedef int16_t (*pebble_prop_int16_getter_t)(void *subject);
typedef void (*pebble_prop_uint32_setter_t)(void *subject, uint32_t val);
typedef uint32_t (*pebble_prop_uint32_getter_t)(void *subject);
typedef void (*pebble_prop_gpoint_setter_t)(void *subject, pebble_gpoint_t val);
typedef pebble_gpoint_t (*pebble_prop_gpoint_getter_t)(void *subject);
typedef void (*pebble_prop_grect_setter_t)(void *subject, pebble_grect_t val);
typedef pebble_grect_t (*pebble_prop_grect_getter_t)(void *subject);
typedef void (*pebble_prop_gcolor8_setter_t)(void *subject, pebble_gcolor8_t val);
typedef pebble_gcolor8_t (*pebble_prop_gcolor8_getter_t)(void *subject);

typedef struct {
    union {
        pebble_prop_int16_setter_t int16;
        pebble_prop_gpoint_setter_t gpoint;
        pebble_prop_grect_setter_t grect;
        pebble_prop_gcolor8_setter_t gcolor8;
        pebble_prop_uint32_setter_t uint32;
    } setter;
    union {
        pebble_prop_int16_getter_t int16;
        pebble_prop_gpoint_getter_t gpoint;
        pebble_prop_grect_getter_t grect;
        pebble_prop_gcolor8_getter_t gcolor8;
        pebble_prop_uint32_getter_t uint32;
    } getter;
} pebble_prop_anim_accessors_t;

typedef struct {
    pebble_anim_implementation_t base;
    pebble_prop_anim_accessors_t accessors;
} pebble_prop_anim_implementation_t;

_Static_assert(sizeof(pebble_anim_handlers_t) == 2u * sizeof(void *), "AnimationHandlers size");
_Static_assert(sizeof(pebble_anim_implementation_t) == 3u * sizeof(void *), "AnimationImplementation size");
_Static_assert(sizeof(pebble_prop_anim_accessors_t) == 2u * sizeof(void *), "PropertyAnimationAccessors size");
_Static_assert(
    sizeof(pebble_prop_anim_implementation_t) == 5u * sizeof(void *),
    "PropertyAnimationImplementation size");

typedef struct {
    uint8_t prop_type;
    void *subject;
    uint8_t from_raw[8];
    uint8_t to_raw[8];
} pebble_prop_anim_data_t;

typedef struct {
    bool in_use;
    uint32_t generation;

    uint8_t kind;
    uint8_t curve;
    bool reverse;
    bool scheduled;
    bool immutable;
    bool has_parent;

    uint32_t duration_ms;
    uint32_t delay_ms;
    uint32_t play_count;
    pebble_anim_curve_fn_t custom_curve;
    pebble_anim_handlers_t handlers;
    void *context;
    const pebble_anim_implementation_t *impl;

    /* Top-level scheduling state */
    bool anchor_pending;
    bool started_fired;
    bool last_update_valid;
    int64_t pending_elapsed_ms;
    int64_t start_ms;
    uint64_t last_update_ms;

    /* Composite / child runtime state */
    uintptr_t *children;
    uint16_t child_count;
    bool child_running;
    bool completed_this_play;
    uint32_t last_play_index;

    /* PropertyAnimation payload */
    pebble_prop_anim_data_t prop;
} pebble_anim_slot_t;

typedef struct {
    pebble_prop_anim_implementation_t layer_frame_impl;
    pebble_prop_anim_implementation_t layer_bounds_origin_impl;
    pebble_anim_slot_t slots[PEBBLE_ANIM_MAX_SLOTS];
} pebble_anim_pool_t;

/* Near-zero static .bss (5 bytes); 64-slot pool allocates lazily via transient HAL memory. */
static pebble_anim_pool_t *g_anim_pool;
static bool g_anim_in_loop;

/* --- Freestanding helpers (no libc / no 64-bit libgcc division) --- */

static uint64_t u64_divmod_u32(uint64_t num, uint32_t den, uint32_t *rem_out) {
    if (den == 0u) {
        if (rem_out != NULL) {
            *rem_out = 0u;
        }
        return 0u;
    }
    if (num <= (uint64_t)UINT32_MAX) {
        uint32_t n32 = (uint32_t)num;
        uint32_t q32 = n32 / den;
        if (rem_out != NULL) {
            *rem_out = n32 - q32 * den;
        }
        return (uint64_t)q32;
    }
    uint64_t q = 0u;
    uint64_t r = 0u;
    for (int i = 63; i >= 0; --i) {
        r = (r << 1) | ((num >> (uint32_t)i) & 1ULL);
        if (r >= (uint64_t)den) {
            r -= (uint64_t)den;
            q |= (1ULL << (uint32_t)i);
        }
    }
    if (rem_out != NULL) {
        *rem_out = (uint32_t)r;
    }
    return q;
}

static int64_t interp_i64(int64_t from, int64_t to, int32_t progress) {
    int64_t diff = to - from;
    bool neg = false;
    uint64_t udiff;
    if (diff < 0) {
        neg = !neg;
        udiff = (uint64_t)(-diff);
    } else {
        udiff = (uint64_t)diff;
    }
    uint64_t uprog;
    if (progress < 0) {
        neg = !neg;
        uprog = (uint64_t)(-(int64_t)progress);
    } else {
        uprog = (uint64_t)progress;
    }
    uint64_t prod = udiff * uprog;
    uint64_t delta = u64_divmod_u32(prod + 32767ULL, (uint32_t)PEBBLE_ANIM_NORMALIZED_MAX, NULL);
    return neg ? (from - (int64_t)delta) : (from + (int64_t)delta);
}

static int16_t clamp_i16(int64_t v) {
    if (v < (int64_t)INT16_MIN) {
        return INT16_MIN;
    }
    if (v > (int64_t)INT16_MAX) {
        return INT16_MAX;
    }
    return (int16_t)v;
}

static uint32_t clamp_u32(int64_t v) {
    if (v < 0) {
        return 0u;
    }
    if (v > (int64_t)UINT32_MAX) {
        return UINT32_MAX;
    }
    return (uint32_t)v;
}

static uint8_t clamp_2bit(int64_t v) {
    if (v < 0) {
        return 0u;
    }
    if (v > 3) {
        return 3u;
    }
    return (uint8_t)v;
}

/* --- Pool & generational handle management --- */

static void shim_property_animation_update_grect(void *prop_anim, const uint32_t distance_normalized);
static void shim_property_animation_update_gpoint(void *prop_anim, const uint32_t distance_normalized);
static void builtin_layer_frame_setter(void *subject, pebble_grect_t rect);
static pebble_grect_t builtin_layer_frame_getter(void *subject);
static void builtin_layer_bounds_origin_setter(void *subject, pebble_gpoint_t origin);
static pebble_gpoint_t builtin_layer_bounds_origin_getter(void *subject);

static pebble_anim_pool_t *ensure_pool(void) {
    if (g_anim_pool != NULL) {
        return g_anim_pool;
    }
    pebble_anim_pool_t *pool = (pebble_anim_pool_t *)pebble_rt_alloc_data(sizeof(pebble_anim_pool_t));
    if (pool == NULL) {
        return NULL;
    }
    pebble_memset_bytes((uint8_t *)pool, 0u, sizeof(pebble_anim_pool_t));
    pool->layer_frame_impl.base.update = (pebble_anim_update_fn_t)shim_property_animation_update_grect;
    pool->layer_frame_impl.accessors.setter.grect = builtin_layer_frame_setter;
    pool->layer_frame_impl.accessors.getter.grect = builtin_layer_frame_getter;
    pool->layer_bounds_origin_impl.base.update = (pebble_anim_update_fn_t)shim_property_animation_update_gpoint;
    pool->layer_bounds_origin_impl.accessors.setter.gpoint = builtin_layer_bounds_origin_setter;
    pool->layer_bounds_origin_impl.accessors.getter.gpoint = builtin_layer_bounds_origin_getter;
    for (uint32_t i = 0u; i < PEBBLE_ANIM_MAX_SLOTS; ++i) {
        pool->slots[i].generation = 1u;
    }
    g_anim_pool = pool;
    return pool;
}

static uintptr_t make_handle(uint32_t idx, uint32_t generation) {
    return ((uintptr_t)(generation & 0x00FFFFFFu) << 8) | (uintptr_t)(idx + 1u);
}

static uint32_t next_generation(uint32_t gen) {
    uint32_t next = (gen + 1u) & 0x00FFFFFFu;
    return (next == 0u) ? 1u : next;
}

static pebble_anim_slot_t *resolve_slot(void *handle) {
    if (g_anim_pool == NULL || handle == NULL) {
        return NULL;
    }
    uintptr_t raw = (uintptr_t)handle;
    uint32_t idx_plus_1 = (uint32_t)(raw & 0xFFu);
    uint32_t gen = (uint32_t)((raw >> 8) & 0x00FFFFFFu);
    if (idx_plus_1 == 0u || idx_plus_1 > PEBBLE_ANIM_MAX_SLOTS || gen == 0u) {
        return NULL;
    }
    pebble_anim_slot_t *slot = &g_anim_pool->slots[idx_plus_1 - 1u];
    if (!slot->in_use || slot->generation != gen) {
        return NULL;
    }
    return slot;
}

static void *alloc_slot(pebble_anim_kind_t kind, pebble_anim_slot_t **slot_out) {
    pebble_anim_pool_t *pool = ensure_pool();
    if (pool == NULL) {
        return NULL;
    }
    for (uint32_t i = 0u; i < PEBBLE_ANIM_MAX_SLOTS; ++i) {
        pebble_anim_slot_t *s = &pool->slots[i];
        if (!s->in_use) {
            uint32_t gen = s->generation;
            if (gen == 0u) {
                gen = 1u;
            }
            pebble_memset_bytes((uint8_t *)s, 0u, sizeof(*s));
            s->in_use = true;
            s->generation = gen;
            s->kind = (uint8_t)kind;
            s->curve = (uint8_t)PEBBLE_ANIM_CURVE_EASE_IN_OUT;
            s->duration_ms = PEBBLE_ANIM_DEFAULT_DURATION_MS;
            s->delay_ms = 0u;
            s->play_count = 1u;
            if (slot_out != NULL) {
                *slot_out = s;
            }
            return (void *)make_handle(i, gen);
        }
    }
    return NULL;
}

/* --- Duration computation --- */

static uint32_t compute_duration_internal(
    const pebble_anim_slot_t *slot,
    bool include_delay,
    bool include_play_count,
    uint32_t depth);

static uint32_t compute_single_duration(const pebble_anim_slot_t *slot, uint32_t depth) {
    if (slot == NULL || depth >= PEBBLE_ANIM_MAX_DEPTH) {
        return 0u;
    }
    if (slot->kind == (uint8_t)PEBBLE_ANIM_KIND_SEQUENCE) {
        uint64_t sum = 0u;
        for (uint16_t i = 0u; i < slot->child_count; ++i) {
            pebble_anim_slot_t *c = resolve_slot((void *)slot->children[i]);
            if (c == NULL) {
                continue;
            }
            uint32_t cd = compute_duration_internal(c, true, true, depth + 1u);
            if (cd == PEBBLE_ANIM_DURATION_INFINITE) {
                return PEBBLE_ANIM_DURATION_INFINITE;
            }
            sum += (uint64_t)cd;
            if (sum >= (uint64_t)PEBBLE_ANIM_DURATION_INFINITE) {
                return PEBBLE_ANIM_DURATION_INFINITE;
            }
        }
        return (uint32_t)sum;
    }
    if (slot->kind == (uint8_t)PEBBLE_ANIM_KIND_SPAWN) {
        uint32_t max_d = 0u;
        for (uint16_t i = 0u; i < slot->child_count; ++i) {
            pebble_anim_slot_t *c = resolve_slot((void *)slot->children[i]);
            if (c == NULL) {
                continue;
            }
            uint32_t cd = compute_duration_internal(c, true, true, depth + 1u);
            if (cd == PEBBLE_ANIM_DURATION_INFINITE) {
                return PEBBLE_ANIM_DURATION_INFINITE;
            }
            if (cd > max_d) {
                max_d = cd;
            }
        }
        return max_d;
    }
    return slot->duration_ms;
}

static uint32_t compute_duration_internal(
    const pebble_anim_slot_t *slot,
    bool include_delay,
    bool include_play_count,
    uint32_t depth) {
    if (slot == NULL) {
        return 0u;
    }
    uint32_t single = compute_single_duration(slot, depth);
    if (include_play_count) {
        if (slot->play_count == 0u) {
            return include_delay ? slot->delay_ms : 0u;
        }
        if (slot->play_count == PEBBLE_ANIM_PLAY_COUNT_INFINITE) {
            return PEBBLE_ANIM_DURATION_INFINITE;
        }
        if (single == PEBBLE_ANIM_DURATION_INFINITE) {
            return PEBBLE_ANIM_DURATION_INFINITE;
        }
        uint64_t total = (uint64_t)single * (uint64_t)slot->play_count;
        if (include_delay) {
            total += (uint64_t)slot->delay_ms;
        }
        if (total >= (uint64_t)PEBBLE_ANIM_DURATION_INFINITE) {
            return PEBBLE_ANIM_DURATION_INFINITE;
        }
        return (uint32_t)total;
    }
    if (single == PEBBLE_ANIM_DURATION_INFINITE) {
        return PEBBLE_ANIM_DURATION_INFINITE;
    }
    uint64_t total = (uint64_t)single + (include_delay ? (uint64_t)slot->delay_ms : 0ULL);
    if (total >= (uint64_t)PEBBLE_ANIM_DURATION_INFINITE) {
        return PEBBLE_ANIM_DURATION_INFINITE;
    }
    return (uint32_t)total;
}

/* --- Easing curves (pure integer fixed-point, zero floats) --- */

static int32_t apply_curve(const pebble_anim_slot_t *slot, int32_t lin_t) {
    if (lin_t < 0) {
        lin_t = 0;
    }
    if (lin_t > PEBBLE_ANIM_NORMALIZED_MAX) {
        lin_t = PEBBLE_ANIM_NORMALIZED_MAX;
    }
    uint32_t t = (uint32_t)lin_t;
    switch (slot->curve) {
        case PEBBLE_ANIM_CURVE_LINEAR:
            return (int32_t)t;
        case PEBBLE_ANIM_CURVE_EASE_IN: {
            uint32_t t2 = (t * t) / 65535u;
            uint32_t t3 = (t2 * t) / 65535u;
            return (int32_t)t3;
        }
        case PEBBLE_ANIM_CURVE_EASE_OUT: {
            uint32_t u = 65535u - t;
            uint32_t u2 = (u * u) / 65535u;
            uint32_t u3 = (u2 * u) / 65535u;
            return (int32_t)(65535u - u3);
        }
        case PEBBLE_ANIM_CURVE_EASE_IN_OUT: {
            if (t < 32768u) {
                uint32_t u = t * 2u;
                uint32_t u2 = (u * u) / 65535u;
                uint32_t u3 = (u2 * u) / 65535u;
                return (int32_t)(u3 / 2u);
            }
            uint32_t u = (65535u - t) * 2u;
            uint32_t u2 = (u * u) / 65535u;
            uint32_t u3 = (u2 * u) / 65535u;
            return (int32_t)(65535u - (u3 / 2u));
        }
        case PEBBLE_ANIM_CURVE_CUSTOM_FUNCTION:
            if (slot->custom_curve != NULL) {
                return slot->custom_curve(lin_t);
            }
            return lin_t;
        default:
            return lin_t;
    }
}

/* --- Recursive destroy & child teardown --- */

static void reset_children_play_state(pebble_anim_slot_t *slot, uint32_t depth) {
    if (slot == NULL || depth >= PEBBLE_ANIM_MAX_DEPTH) {
        return;
    }
    if (slot->kind != (uint8_t)PEBBLE_ANIM_KIND_SEQUENCE &&
        slot->kind != (uint8_t)PEBBLE_ANIM_KIND_SPAWN) {
        return;
    }
    for (uint16_t i = 0u; i < slot->child_count; ++i) {
        pebble_anim_slot_t *c = resolve_slot((void *)slot->children[i]);
        if (c == NULL) {
            continue;
        }
        c->child_running = false;
        c->completed_this_play = false;
        c->started_fired = false;
        c->last_play_index = 0u;
        reset_children_play_state(c, depth + 1u);
    }
}

static void abort_running_children(void *parent_handle, uint32_t depth) {
    if (depth >= PEBBLE_ANIM_MAX_DEPTH) {
        return;
    }
    pebble_anim_slot_t *parent = resolve_slot(parent_handle);
    if (parent == NULL) {
        return;
    }
    if (parent->kind != (uint8_t)PEBBLE_ANIM_KIND_SEQUENCE &&
        parent->kind != (uint8_t)PEBBLE_ANIM_KIND_SPAWN) {
        return;
    }
    uint16_t count = parent->child_count;
    for (uint16_t i = 0u; i < count; ++i) {
        parent = resolve_slot(parent_handle);
        if (parent == NULL || i >= parent->child_count || parent->children == NULL) {
            return;
        }
        void *ch = (void *)parent->children[i];
        pebble_anim_slot_t *c = resolve_slot(ch);
        if (c == NULL || !c->child_running) {
            continue;
        }
        c->child_running = false;
        if (c->kind == (uint8_t)PEBBLE_ANIM_KIND_SEQUENCE ||
            c->kind == (uint8_t)PEBBLE_ANIM_KIND_SPAWN) {
            abort_running_children(ch, depth + 1u);
            c = resolve_slot(ch);
            if (c == NULL) {
                continue;
            }
        }
        pebble_anim_teardown_fn_t td = (c->impl != NULL) ? c->impl->teardown : NULL;
        pebble_anim_stopped_cb_t stop_cb = c->handlers.stopped;
        void *ctx = c->context;
        if (td != NULL) {
            td(ch);
            c = resolve_slot(ch);
            if (c == NULL) {
                continue;
            }
        }
        if (stop_cb != NULL) {
            stop_cb(ch, false, ctx);
        }
    }
}

static void destroy_slot_internal(void *handle, bool allow_child, uint32_t depth) {
    if (depth >= PEBBLE_ANIM_MAX_DEPTH) {
        return;
    }
    pebble_anim_slot_t *slot = resolve_slot(handle);
    if (slot == NULL) {
        return;
    }
    if (slot->has_parent && !allow_child) {
        return;
    }
    uintptr_t *children = slot->children;
    uint16_t child_count = slot->child_count;
    slot->children = NULL;
    slot->child_count = 0u;
    slot->in_use = false;
    slot->scheduled = false;
    slot->generation = next_generation(slot->generation);

    if (children != NULL) {
        for (uint16_t i = 0u; i < child_count; ++i) {
            destroy_slot_internal((void *)children[i], true, depth + 1u);
        }
        pebble_app_free(children);
    }
}

static void unschedule_slot_internal(void *handle, bool finished) {
    pebble_anim_slot_t *slot = resolve_slot(handle);
    if (slot == NULL || !slot->scheduled) {
        return;
    }
    slot->scheduled = false;
    slot->anchor_pending = false;

    if (!finished && (slot->kind == (uint8_t)PEBBLE_ANIM_KIND_SEQUENCE ||
                      slot->kind == (uint8_t)PEBBLE_ANIM_KIND_SPAWN)) {
        abort_running_children(handle, 0u);
        slot = resolve_slot(handle);
        if (slot == NULL) {
            return;
        }
    }

    pebble_anim_teardown_fn_t td =
        (slot->play_count != 0u && slot->impl != NULL) ? slot->impl->teardown : NULL;
    pebble_anim_stopped_cb_t stop_cb = slot->handlers.stopped;
    void *ctx = slot->context;

    if (td != NULL) {
        td(handle);
        slot = resolve_slot(handle);
        if (slot == NULL) {
            return;
        }
    }
    if (stop_cb != NULL) {
        stop_cb(handle, finished, ctx);
    }
}

/* --- Recursive stepping for basic, property, sequence, and spawn --- */

static void step_node_at_elapsed(
    void *handle,
    uint64_t elapsed_ms,
    bool force_finish,
    bool parent_reverse,
    uint32_t depth);

static pebble_anim_slot_t *start_child_if_needed(void *child_handle, uint32_t depth) {
    pebble_anim_slot_t *c = resolve_slot(child_handle);
    if (c == NULL || c->completed_this_play) {
        return NULL;
    }
    if (c->play_count == 0u) {
        c->completed_this_play = true;
        pebble_anim_stopped_cb_t stop_cb = c->handlers.stopped;
        void *ctx = c->context;
        if (stop_cb != NULL) {
            stop_cb(child_handle, true, ctx);
        }
        return NULL;
    }
    if (!c->child_running) {
        c->child_running = true;
        c->started_fired = false;
        c->last_play_index = 0u;
        reset_children_play_state(c, depth + 1u);
        pebble_anim_setup_fn_t setup_fn = (c->impl != NULL) ? c->impl->setup : NULL;
        if (setup_fn != NULL) {
            setup_fn(child_handle);
            c = resolve_slot(child_handle);
            if (c == NULL) {
                return NULL;
            }
        }
    }
    return c;
}

static void finish_child_now(void *child_handle, bool parent_reverse, uint32_t depth) {
    pebble_anim_slot_t *c = start_child_if_needed(child_handle, depth);
    if (c == NULL) {
        return;
    }

    uint32_t c_active_total = compute_duration_internal(c, false, true, depth + 1u);
    uint64_t finish_elapsed = (c_active_total == PEBBLE_ANIM_DURATION_INFINITE)
                                  ? 0ULL
                                  : (uint64_t)c_active_total;
    step_node_at_elapsed(child_handle, finish_elapsed, true, parent_reverse, depth + 1u);

    c = resolve_slot(child_handle);
    if (c == NULL) {
        return;
    }
    c->child_running = false;
    c->completed_this_play = true;

    pebble_anim_teardown_fn_t td = (c->impl != NULL) ? c->impl->teardown : NULL;
    pebble_anim_stopped_cb_t stop_cb = c->handlers.stopped;
    void *ctx = c->context;
    if (td != NULL) {
        td(child_handle);
        c = resolve_slot(child_handle);
        if (c == NULL) {
            return;
        }
    }
    if (stop_cb != NULL) {
        stop_cb(child_handle, true, ctx);
    }
}

static void step_sequence_iteration(
    void *handle,
    uint64_t local_ms,
    bool force_finish,
    bool eff_reverse,
    uint32_t depth) {
    pebble_anim_slot_t *slot = resolve_slot(handle);
    if (slot == NULL || slot->children == NULL || slot->child_count == 0u) {
        return;
    }
    uint16_t count = slot->child_count;
    uint64_t offset = 0u;

    for (uint16_t step_i = 0u; step_i < count; ++step_i) {
        slot = resolve_slot(handle);
        if (slot == NULL || slot->children == NULL || step_i >= slot->child_count) {
            return;
        }
        uint16_t idx = eff_reverse ? (uint16_t)(count - 1u - step_i) : step_i;
        void *ch = (void *)slot->children[idx];
        pebble_anim_slot_t *c = resolve_slot(ch);
        if (c == NULL) {
            continue;
        }
        uint32_t dur_c = compute_duration_internal(c, true, true, depth + 1u);

        if (force_finish || (dur_c != PEBBLE_ANIM_DURATION_INFINITE && local_ms >= offset + (uint64_t)dur_c)) {
            if (!c->completed_this_play) {
                finish_child_now(ch, eff_reverse, depth);
            }
            if (dur_c == PEBBLE_ANIM_DURATION_INFINITE) {
                break;
            }
            offset += (uint64_t)dur_c;
            continue;
        }

        if (local_ms >= offset) {
            c = start_child_if_needed(ch, depth);
            if (c == NULL) {
                return;
            }
            uint64_t rel_ms = local_ms - offset;
            if (rel_ms >= (uint64_t)c->delay_ms) {
                uint64_t child_elapsed = rel_ms - (uint64_t)c->delay_ms;
                step_node_at_elapsed(ch, child_elapsed, false, eff_reverse, depth + 1u);
            }
        }
        break;
    }
}

static void step_spawn_iteration(
    void *handle,
    uint64_t local_ms,
    bool force_finish,
    bool eff_reverse,
    uint32_t depth) {
    pebble_anim_slot_t *slot = resolve_slot(handle);
    if (slot == NULL || slot->children == NULL || slot->child_count == 0u) {
        return;
    }
    uint16_t count = slot->child_count;

    for (uint16_t i = 0u; i < count; ++i) {
        slot = resolve_slot(handle);
        if (slot == NULL || slot->children == NULL || i >= slot->child_count) {
            return;
        }
        void *ch = (void *)slot->children[i];
        pebble_anim_slot_t *c = resolve_slot(ch);
        if (c == NULL || c->completed_this_play) {
            continue;
        }
        uint32_t dur_c = compute_duration_internal(c, true, true, depth + 1u);

        if (force_finish || (dur_c != PEBBLE_ANIM_DURATION_INFINITE && local_ms >= (uint64_t)dur_c)) {
            finish_child_now(ch, eff_reverse, depth);
            continue;
        }

        c = start_child_if_needed(ch, depth);
        if (c == NULL) {
            continue;
        }

        if (local_ms >= (uint64_t)c->delay_ms) {
            uint64_t child_elapsed = local_ms - (uint64_t)c->delay_ms;
            step_node_at_elapsed(ch, child_elapsed, false, eff_reverse, depth + 1u);
        }
    }
}

static void step_node_at_elapsed(
    void *handle,
    uint64_t elapsed_ms,
    bool force_finish,
    bool parent_reverse,
    uint32_t depth) {
    if (depth >= PEBBLE_ANIM_MAX_DEPTH) {
        return;
    }
    pebble_anim_slot_t *slot = resolve_slot(handle);
    if (slot == NULL || slot->play_count == 0u) {
        return;
    }

    if (!slot->started_fired) {
        slot->started_fired = true;
        pebble_anim_started_cb_t start_cb = slot->handlers.started;
        void *ctx = slot->context;
        if (start_cb != NULL) {
            start_cb(handle, ctx);
            slot = resolve_slot(handle);
            if (slot == NULL) {
                return;
            }
            if (!slot->has_parent && !slot->scheduled) {
                return;
            }
        }
    }

    bool eff_reverse = (slot->reverse != parent_reverse);

    if (slot->kind == (uint8_t)PEBBLE_ANIM_KIND_SEQUENCE ||
        slot->kind == (uint8_t)PEBBLE_ANIM_KIND_SPAWN) {
        uint32_t single = compute_single_duration(slot, depth);
        uint32_t target_play_idx = slot->last_play_index;
        uint64_t local_ms = elapsed_ms;

        if (force_finish) {
            local_ms = (single == PEBBLE_ANIM_DURATION_INFINITE) ? elapsed_ms : (uint64_t)single;
            if (slot->play_count != PEBBLE_ANIM_PLAY_COUNT_INFINITE) {
                target_play_idx = slot->play_count - 1u;
            }
        } else if (single == 0u) {
            local_ms = 0u;
        } else if (single != PEBBLE_ANIM_DURATION_INFINITE) {
            uint32_t rem = 0u;
            uint64_t q = u64_divmod_u32(elapsed_ms, single, &rem);
            target_play_idx = (q > (uint64_t)UINT32_MAX) ? UINT32_MAX : (uint32_t)q;
            local_ms = (uint64_t)rem;
        }

        if (target_play_idx > slot->last_play_index) {
            /* Catch up missed play iterations (cap to avoid long stalls on huge seeks). */
            uint32_t catchup_limit = 16u;
            while (slot->last_play_index < target_play_idx && catchup_limit > 0u) {
                if (slot->kind == (uint8_t)PEBBLE_ANIM_KIND_SEQUENCE) {
                    step_sequence_iteration(handle, (uint64_t)single, true, eff_reverse, depth);
                } else {
                    step_spawn_iteration(handle, (uint64_t)single, true, eff_reverse, depth);
                }
                slot = resolve_slot(handle);
                if (slot == NULL || (!slot->has_parent && !slot->scheduled)) {
                    return;
                }
                reset_children_play_state(slot, depth);
                slot->last_play_index++;
                catchup_limit--;
            }
            slot->last_play_index = target_play_idx;
        }

        if (slot->kind == (uint8_t)PEBBLE_ANIM_KIND_SEQUENCE) {
            step_sequence_iteration(handle, local_ms, force_finish, eff_reverse, depth);
        } else {
            step_spawn_iteration(handle, local_ms, force_finish, eff_reverse, depth);
        }
        return;
    }

    /* Basic or PropertyAnimation */
    int32_t lin_t = 0;
    if (slot->duration_ms == PEBBLE_ANIM_DURATION_INFINITE) {
        lin_t = PEBBLE_ANIM_NORMALIZED_MIN;
    } else if (slot->duration_ms == 0u || force_finish) {
        lin_t = PEBBLE_ANIM_NORMALIZED_MAX;
    } else {
        uint32_t rem_ms = 0u;
        (void)u64_divmod_u32(elapsed_ms, slot->duration_ms, &rem_ms);
        uint64_t scaled = u64_divmod_u32(
            (uint64_t)rem_ms * (uint64_t)PEBBLE_ANIM_NORMALIZED_MAX,
            slot->duration_ms,
            NULL);
        lin_t = (int32_t)scaled;
    }

    if (eff_reverse) {
        lin_t = PEBBLE_ANIM_NORMALIZED_MAX - lin_t;
    }

    int32_t progress = apply_curve(slot, lin_t);
    /* Custom curve callback could have unscheduled/destroyed the animation; re-validate! */
    slot = resolve_slot(handle);
    if (slot == NULL || (!slot->has_parent && !slot->scheduled)) {
        return;
    }

    pebble_anim_update_fn_t update_fn = (slot->impl != NULL) ? slot->impl->update : NULL;
    if (update_fn != NULL) {
        update_fn(handle, progress);
    }
}

/* --- Runtime lifecycle hooks (called by pebble_ui.c / pebble_runtime.c) --- */

void pebble_anim_deinit(void) {
    if (g_anim_pool != NULL) {
        for (uint32_t i = 0u; i < PEBBLE_ANIM_MAX_SLOTS; ++i) {
            pebble_anim_slot_t *s = &g_anim_pool->slots[i];
            if (s->in_use && s->children != NULL) {
                pebble_app_free(s->children);
                s->children = NULL;
            }
        }
        pebble_rt_free_data(g_anim_pool, sizeof(pebble_anim_pool_t));
        g_anim_pool = NULL;
    }
    g_anim_in_loop = false;
}

void pebble_anim_reset(void) {
    pebble_anim_deinit();
}

void pebble_anim_on_loop_enter(uint64_t now_ms) {
    g_anim_in_loop = true;
    if (g_anim_pool == NULL) {
        return;
    }
    for (uint32_t i = 0u; i < PEBBLE_ANIM_MAX_SLOTS; ++i) {
        pebble_anim_slot_t *s = &g_anim_pool->slots[i];
        if (s->in_use && s->scheduled && s->anchor_pending) {
            s->anchor_pending = false;
            s->start_ms = (int64_t)now_ms - s->pending_elapsed_ms;
        }
    }
}

void pebble_anim_process(uint64_t now_ms) {
    if (g_anim_pool == NULL) {
        return;
    }

    uintptr_t snapshot[PEBBLE_ANIM_MAX_SLOTS];
    uint32_t snap_count = 0u;
    for (uint32_t i = 0u; i < PEBBLE_ANIM_MAX_SLOTS; ++i) {
        const pebble_anim_slot_t *s = &g_anim_pool->slots[i];
        if (s->in_use && s->scheduled && !s->has_parent) {
            snapshot[snap_count++] = make_handle(i, s->generation);
        }
    }
    if (snap_count == 0u) {
        return;
    }

    bool any_updated = false;

    for (uint32_t i = 0u; i < snap_count; ++i) {
        void *handle = (void *)snapshot[i];
        pebble_anim_slot_t *slot = resolve_slot(handle);
        if (slot == NULL || !slot->scheduled || slot->has_parent) {
            continue;
        }
        if (slot->anchor_pending) {
            slot->anchor_pending = false;
            slot->start_ms = (int64_t)now_ms - slot->pending_elapsed_ms;
        }

        int64_t signed_elapsed = (int64_t)now_ms - slot->start_ms;
        if (signed_elapsed < 0) {
            /* Still inside delay window. */
            continue;
        }

        uint64_t elapsed_ms = (uint64_t)signed_elapsed;
        uint32_t total_active = compute_duration_internal(slot, false, true, 0u);
        bool is_finished = (total_active != PEBBLE_ANIM_DURATION_INFINITE) &&
                           (elapsed_ms >= (uint64_t)total_active);

        if (!is_finished && slot->last_update_valid &&
            (now_ms >= slot->last_update_ms) &&
            (now_ms - slot->last_update_ms) < PEBBLE_ANIM_FRAME_INTERVAL_MS) {
            continue;
        }

        slot->last_update_valid = true;
        slot->last_update_ms = now_ms;
        any_updated = true;

        step_node_at_elapsed(handle, elapsed_ms, is_finished, false, 0u);

        if (is_finished) {
            slot = resolve_slot(handle);
            if (slot != NULL && slot->scheduled) {
                unschedule_slot_internal(handle, true);
                /* Auto-destroy completed animation unless callback destroyed or rescheduled it. */
                slot = resolve_slot(handle);
                if (slot != NULL && !slot->scheduled && !slot->has_parent) {
                    destroy_slot_internal(handle, false, 0u);
                }
            }
        }
    }

    if (any_updated) {
        pebble_ui_mark_dirty();
    }
}

/* --- PropertyAnimation stock updaters & built-in layer accessors --- */

static void shim_property_animation_update_int16(void *prop_anim, const uint32_t distance_normalized) {
    pebble_rt_record_syscall(PEBBLE_SYS_PROPERTY_ANIMATION_UPDATE_INT16, true);
    pebble_anim_slot_t *slot = resolve_slot(prop_anim);
    if (slot == NULL || slot->kind != (uint8_t)PEBBLE_ANIM_KIND_PROPERTY || slot->impl == NULL) {
        return;
    }
    const pebble_prop_anim_implementation_t *pimpl =
        (const pebble_prop_anim_implementation_t *)slot->impl;
    if (pimpl->accessors.setter.int16 == NULL) {
        return;
    }
    int16_t from_v = 0;
    int16_t to_v = 0;
    pebble_memcpy_bytes((uint8_t *)&from_v, slot->prop.from_raw, sizeof(from_v));
    pebble_memcpy_bytes((uint8_t *)&to_v, slot->prop.to_raw, sizeof(to_v));
    int16_t cur = clamp_i16(interp_i64((int64_t)from_v, (int64_t)to_v, (int32_t)distance_normalized));
    pimpl->accessors.setter.int16(slot->prop.subject, cur);
}

static void shim_property_animation_update_uint32(void *prop_anim, const uint32_t distance_normalized) {
    pebble_rt_record_syscall(PEBBLE_SYS_PROPERTY_ANIMATION_UPDATE_UINT32, true);
    pebble_anim_slot_t *slot = resolve_slot(prop_anim);
    if (slot == NULL || slot->kind != (uint8_t)PEBBLE_ANIM_KIND_PROPERTY || slot->impl == NULL) {
        return;
    }
    const pebble_prop_anim_implementation_t *pimpl =
        (const pebble_prop_anim_implementation_t *)slot->impl;
    if (pimpl->accessors.setter.uint32 == NULL) {
        return;
    }
    uint32_t from_v = 0u;
    uint32_t to_v = 0u;
    pebble_memcpy_bytes((uint8_t *)&from_v, slot->prop.from_raw, sizeof(from_v));
    pebble_memcpy_bytes((uint8_t *)&to_v, slot->prop.to_raw, sizeof(to_v));
    uint32_t cur = clamp_u32(interp_i64((int64_t)from_v, (int64_t)to_v, (int32_t)distance_normalized));
    pimpl->accessors.setter.uint32(slot->prop.subject, cur);
}

static void shim_property_animation_update_gpoint(void *prop_anim, const uint32_t distance_normalized) {
    pebble_rt_record_syscall(PEBBLE_SYS_PROPERTY_ANIMATION_UPDATE_GPOINT, true);
    pebble_anim_slot_t *slot = resolve_slot(prop_anim);
    if (slot == NULL || slot->kind != (uint8_t)PEBBLE_ANIM_KIND_PROPERTY || slot->impl == NULL) {
        return;
    }
    const pebble_prop_anim_implementation_t *pimpl =
        (const pebble_prop_anim_implementation_t *)slot->impl;
    if (pimpl->accessors.setter.gpoint == NULL) {
        return;
    }
    pebble_gpoint_t from_v = {0, 0};
    pebble_gpoint_t to_v = {0, 0};
    pebble_memcpy_bytes((uint8_t *)&from_v, slot->prop.from_raw, sizeof(from_v));
    pebble_memcpy_bytes((uint8_t *)&to_v, slot->prop.to_raw, sizeof(to_v));
    int32_t prog = (int32_t)distance_normalized;
    pebble_gpoint_t cur;
    cur.x = clamp_i16(interp_i64((int64_t)from_v.x, (int64_t)to_v.x, prog));
    cur.y = clamp_i16(interp_i64((int64_t)from_v.y, (int64_t)to_v.y, prog));
    pimpl->accessors.setter.gpoint(slot->prop.subject, cur);
}

static void shim_property_animation_update_grect(void *prop_anim, const uint32_t distance_normalized) {
    pebble_rt_record_syscall(PEBBLE_SYS_PROPERTY_ANIMATION_UPDATE_GRECT, true);
    pebble_anim_slot_t *slot = resolve_slot(prop_anim);
    if (slot == NULL || slot->kind != (uint8_t)PEBBLE_ANIM_KIND_PROPERTY || slot->impl == NULL) {
        return;
    }
    const pebble_prop_anim_implementation_t *pimpl =
        (const pebble_prop_anim_implementation_t *)slot->impl;
    if (pimpl->accessors.setter.grect == NULL) {
        return;
    }
    pebble_grect_t from_v = {{0, 0}, {0, 0}};
    pebble_grect_t to_v = {{0, 0}, {0, 0}};
    pebble_memcpy_bytes((uint8_t *)&from_v, slot->prop.from_raw, sizeof(from_v));
    pebble_memcpy_bytes((uint8_t *)&to_v, slot->prop.to_raw, sizeof(to_v));
    int32_t prog = (int32_t)distance_normalized;
    pebble_grect_t cur;
    cur.origin.x = clamp_i16(interp_i64((int64_t)from_v.origin.x, (int64_t)to_v.origin.x, prog));
    cur.origin.y = clamp_i16(interp_i64((int64_t)from_v.origin.y, (int64_t)to_v.origin.y, prog));
    cur.size.w = clamp_i16(interp_i64((int64_t)from_v.size.w, (int64_t)to_v.size.w, prog));
    cur.size.h = clamp_i16(interp_i64((int64_t)from_v.size.h, (int64_t)to_v.size.h, prog));
    pimpl->accessors.setter.grect(slot->prop.subject, cur);
}

static void shim_property_animation_update_gcolor8(void *prop_anim, const uint32_t distance_normalized) {
    pebble_rt_record_syscall(PEBBLE_SYS_PROPERTY_ANIMATION_UPDATE_GCOLOR8, true);
    pebble_anim_slot_t *slot = resolve_slot(prop_anim);
    if (slot == NULL || slot->kind != (uint8_t)PEBBLE_ANIM_KIND_PROPERTY || slot->impl == NULL) {
        return;
    }
    const pebble_prop_anim_implementation_t *pimpl =
        (const pebble_prop_anim_implementation_t *)slot->impl;
    if (pimpl->accessors.setter.gcolor8 == NULL) {
        return;
    }
    uint8_t from_argb = slot->prop.from_raw[0];
    uint8_t to_argb = slot->prop.to_raw[0];
    int32_t prog = (int32_t)distance_normalized;
    uint8_t a = clamp_2bit(interp_i64((int64_t)((from_argb >> 6) & 3u), (int64_t)((to_argb >> 6) & 3u), prog));
    uint8_t r = clamp_2bit(interp_i64((int64_t)((from_argb >> 4) & 3u), (int64_t)((to_argb >> 4) & 3u), prog));
    uint8_t g = clamp_2bit(interp_i64((int64_t)((from_argb >> 2) & 3u), (int64_t)((to_argb >> 2) & 3u), prog));
    uint8_t b = clamp_2bit(interp_i64((int64_t)(from_argb & 3u), (int64_t)(to_argb & 3u), prog));
    pebble_gcolor8_t cur;
    cur.argb = (uint8_t)((a << 6) | (r << 4) | (g << 2) | b);
    pimpl->accessors.setter.gcolor8(slot->prop.subject, cur);
}

static void builtin_layer_frame_setter(void *subject, pebble_grect_t rect) {
    pebble_layer_set_frame_internal((pebble_layer_t *)subject, rect);
}

static pebble_grect_t builtin_layer_frame_getter(void *subject) {
    return pebble_layer_get_frame_internal((const pebble_layer_t *)subject);
}

static void builtin_layer_bounds_origin_setter(void *subject, pebble_gpoint_t origin) {
    pebble_layer_t *layer = (pebble_layer_t *)subject;
    pebble_grect_t bounds = pebble_layer_get_bounds_internal(layer);
    bounds.origin = origin;
    pebble_layer_set_bounds_internal(layer, bounds);
}

static pebble_gpoint_t builtin_layer_bounds_origin_getter(void *subject) {
    return pebble_layer_get_bounds_internal((const pebble_layer_t *)subject).origin;
}

static bool decode_libpebble_stub_slot(uintptr_t fn_addr, uint32_t *slot_out) {
    /*
     * Linked libpebble.a stubs are Thumb-2 trampolines (bit 0 set) starting with:
     *   b40f           push {r0, r1, r2, r3}
     *   mov r1, #<slot * 4>   (Thumb-2 MOVW T3, MOV.W T2, or 16-bit MOVS T1)
     */
    if ((fn_addr & (uintptr_t)1u) == 0u) {
        return false;
    }
    const uint16_t *p = (const uint16_t *)(fn_addr & ~(uintptr_t)1u);
    if (p[0] != 0xB40Fu) {
        return false;
    }

    uint16_t hw1 = p[1];
    uint16_t hw2 = p[2];
    uint32_t byte_offset = 0u;

    if ((hw1 & 0xFBF0u) == 0xF240u && (hw2 & 0x8F00u) == 0x0100u) {
        /* Thumb-2 MOVW r1, #imm16 (T3): imm16 = imm4:i:imm3:imm8 */
        uint32_t imm4 = (uint32_t)(hw1 & 0x000Fu);
        uint32_t i_bit = (uint32_t)((hw1 >> 10) & 0x1u);
        uint32_t imm3 = (uint32_t)((hw2 >> 12) & 0x7u);
        uint32_t imm8 = (uint32_t)(hw2 & 0x00FFu);
        byte_offset = (imm4 << 12) | (i_bit << 11) | (imm3 << 8) | imm8;
    } else if ((hw1 & 0xFBFFu) == 0xF04Fu && (hw2 & 0x8F00u) == 0x0100u) {
        /* Thumb-2 MOV.W r1, #const (T2): modified 12-bit immediate */
        uint32_t i_bit = (uint32_t)((hw1 >> 10) & 0x1u);
        uint32_t imm3 = (uint32_t)((hw2 >> 12) & 0x7u);
        uint32_t imm8 = (uint32_t)(hw2 & 0x00FFu);
        uint32_t imm12 = (i_bit << 11) | (imm3 << 8) | imm8;
        if (imm12 < 0x100u) {
            byte_offset = imm8;
        } else if (imm12 < 0x200u) {
            byte_offset = (imm8 << 16) | imm8;
        } else if (imm12 < 0x300u) {
            byte_offset = (imm8 << 24) | (imm8 << 8);
        } else if (imm12 < 0x400u) {
            byte_offset = (imm8 << 24) | (imm8 << 16) | (imm8 << 8) | imm8;
        } else {
            uint32_t rot = imm12 >> 7;
            uint32_t val = 0x80u | (imm12 & 0x7Fu);
            byte_offset = (val >> rot) | (val << (32u - rot));
        }
    } else if ((hw1 & 0xFF00u) == 0x2100u) {
        /* 16-bit Thumb MOVS r1, #imm8 (T1) */
        byte_offset = (uint32_t)(hw1 & 0x00FFu);
    } else {
        return false;
    }

    if ((byte_offset & 3u) != 0u) {
        return false;
    }
    *slot_out = byte_offset >> 2;
    return true;
}

static pebble_prop_type_t detect_prop_type(pebble_anim_update_fn_t update_fn) {
    if (update_fn == NULL) {
        return PEBBLE_PROP_TYPE_CUSTOM;
    }
    uintptr_t fn_addr = (uintptr_t)update_fn;
    if (fn_addr == (uintptr_t)shim_property_animation_update_int16) {
        return PEBBLE_PROP_TYPE_INT16;
    }
    if (fn_addr == (uintptr_t)shim_property_animation_update_uint32) {
        return PEBBLE_PROP_TYPE_UINT32;
    }
    if (fn_addr == (uintptr_t)shim_property_animation_update_gpoint) {
        return PEBBLE_PROP_TYPE_GPOINT;
    }
    if (fn_addr == (uintptr_t)shim_property_animation_update_grect) {
        return PEBBLE_PROP_TYPE_GRECT;
    }
    if (fn_addr == (uintptr_t)shim_property_animation_update_gcolor8) {
        return PEBBLE_PROP_TYPE_GCOLOR8;
    }

    uint32_t slot = 0u;
    if (decode_libpebble_stub_slot(fn_addr, &slot)) {
        switch (slot) {
            case PEBBLE_SYS_PROPERTY_ANIMATION_UPDATE_GPOINT:
                return PEBBLE_PROP_TYPE_GPOINT;
            case PEBBLE_SYS_PROPERTY_ANIMATION_UPDATE_GRECT:
                return PEBBLE_PROP_TYPE_GRECT;
            case PEBBLE_SYS_PROPERTY_ANIMATION_UPDATE_INT16:
                return PEBBLE_PROP_TYPE_INT16;
            case PEBBLE_SYS_PROPERTY_ANIMATION_UPDATE_UINT32:
                return PEBBLE_PROP_TYPE_UINT32;
            case PEBBLE_SYS_PROPERTY_ANIMATION_UPDATE_GCOLOR8:
                return PEBBLE_PROP_TYPE_GCOLOR8;
            default:
                break;
        }
    }
    return PEBBLE_PROP_TYPE_CUSTOM;
}

static void init_prop_endpoint(
    uint8_t dst_raw[8],
    pebble_prop_type_t prop_type,
    const pebble_prop_anim_implementation_t *impl,
    void *subject,
    const void *src_val) {
    pebble_memset_bytes(dst_raw, 0u, 8u);
    switch (prop_type) {
        case PEBBLE_PROP_TYPE_INT16: {
            int16_t v = 0;
            if (src_val != NULL) {
                pebble_memcpy_bytes((uint8_t *)&v, (const uint8_t *)src_val, sizeof(v));
            } else if (impl->accessors.getter.int16 != NULL) {
                v = impl->accessors.getter.int16(subject);
            }
            pebble_memcpy_bytes(dst_raw, (const uint8_t *)&v, sizeof(v));
            break;
        }
        case PEBBLE_PROP_TYPE_UINT32: {
            uint32_t v = 0u;
            if (src_val != NULL) {
                pebble_memcpy_bytes((uint8_t *)&v, (const uint8_t *)src_val, sizeof(v));
            } else if (impl->accessors.getter.uint32 != NULL) {
                v = impl->accessors.getter.uint32(subject);
            }
            pebble_memcpy_bytes(dst_raw, (const uint8_t *)&v, sizeof(v));
            break;
        }
        case PEBBLE_PROP_TYPE_GPOINT: {
            pebble_gpoint_t v = {0, 0};
            if (src_val != NULL) {
                pebble_memcpy_bytes((uint8_t *)&v, (const uint8_t *)src_val, sizeof(v));
            } else if (impl->accessors.getter.gpoint != NULL) {
                v = impl->accessors.getter.gpoint(subject);
            }
            pebble_memcpy_bytes(dst_raw, (const uint8_t *)&v, sizeof(v));
            break;
        }
        case PEBBLE_PROP_TYPE_GRECT: {
            pebble_grect_t v = {{0, 0}, {0, 0}};
            if (src_val != NULL) {
                pebble_memcpy_bytes((uint8_t *)&v, (const uint8_t *)src_val, sizeof(v));
            } else if (impl->accessors.getter.grect != NULL) {
                v = impl->accessors.getter.grect(subject);
            }
            pebble_memcpy_bytes(dst_raw, (const uint8_t *)&v, sizeof(v));
            break;
        }
        case PEBBLE_PROP_TYPE_GCOLOR8: {
            pebble_gcolor8_t v = {0u};
            if (src_val != NULL) {
                v.argb = *(const uint8_t *)src_val;
            } else if (impl->accessors.getter.gcolor8 != NULL) {
                v = impl->accessors.getter.gcolor8(subject);
            }
            dst_raw[0] = v.argb;
            break;
        }
        case PEBBLE_PROP_TYPE_CUSTOM:
        default:
            if (src_val != NULL) {
                /* Copy up to 8 bytes without crossing a 4 KB page boundary. */
                uintptr_t addr = (uintptr_t)src_val;
                size_t page_rem = 4096u - (size_t)(addr & 4095u);
                size_t n = (page_rem < 8u) ? page_rem : 8u;
                pebble_memcpy_bytes(dst_raw, (const uint8_t *)src_val, n);
            }
            break;
    }
}

static void *create_property_anim_internal(
    const pebble_prop_anim_implementation_t *impl,
    void *subject,
    const void *from_value,
    const void *to_value) {
    if (impl == NULL) {
        return NULL;
    }
    pebble_prop_type_t prop_type = detect_prop_type(impl->base.update);
    uint8_t from_tmp[8];
    uint8_t to_tmp[8];
    init_prop_endpoint(from_tmp, prop_type, impl, subject, from_value);
    init_prop_endpoint(to_tmp, prop_type, impl, subject, to_value);

    pebble_anim_slot_t *slot = NULL;
    void *handle = alloc_slot(PEBBLE_ANIM_KIND_PROPERTY, &slot);
    if (handle == NULL) {
        return NULL;
    }
    slot->impl = &impl->base;
    slot->prop.prop_type = (uint8_t)prop_type;
    slot->prop.subject = subject;
    pebble_memcpy_bytes(slot->prop.from_raw, from_tmp, 8u);
    pebble_memcpy_bytes(slot->prop.to_raw, to_tmp, 8u);
    return handle;
}

/* --- Composite creation & deep clone helpers --- */

static void *create_composite_from_array_internal(
    pebble_anim_kind_t kind,
    void **array,
    uint32_t array_len) {
    if (array == NULL || array_len == 0u || array_len > PEBBLE_ANIM_ARRAY_MAX) {
        return NULL;
    }
    /* Validate all children upfront before mutating anything. */
    for (uint32_t i = 0u; i < array_len; ++i) {
        pebble_anim_slot_t *c = resolve_slot(array[i]);
        if (c == NULL || c->scheduled || c->has_parent) {
            return NULL;
        }
        for (uint32_t j = 0u; j < i; ++j) {
            if (array[j] == array[i]) {
                return NULL;
            }
        }
    }

    uintptr_t *children = (uintptr_t *)pebble_app_calloc(array_len, sizeof(uintptr_t));
    if (children == NULL) {
        return NULL;
    }

    pebble_anim_slot_t *slot = NULL;
    void *handle = alloc_slot(kind, &slot);
    if (handle == NULL) {
        pebble_app_free(children);
        return NULL;
    }

    for (uint32_t i = 0u; i < array_len; ++i) {
        children[i] = (uintptr_t)array[i];
        pebble_anim_slot_t *c = resolve_slot(array[i]);
        c->immutable = true;
        c->has_parent = true;
    }
    slot->children = children;
    slot->child_count = (uint16_t)array_len;
    slot->duration_ms = 0u;
    return handle;
}

static void *clone_anim_internal(void *from_handle, uint32_t depth) {
    if (depth >= PEBBLE_ANIM_MAX_DEPTH) {
        return NULL;
    }
    pebble_anim_slot_t *src = resolve_slot(from_handle);
    if (src == NULL) {
        return NULL;
    }

    pebble_anim_slot_t *dst = NULL;
    void *new_handle = alloc_slot((pebble_anim_kind_t)src->kind, &dst);
    if (new_handle == NULL) {
        return NULL;
    }

    /* Re-resolve src (pool did not move, but stay explicit). */
    src = resolve_slot(from_handle);
    dst->curve = src->curve;
    dst->reverse = src->reverse;
    dst->duration_ms = src->duration_ms;
    dst->delay_ms = src->delay_ms;
    dst->play_count = src->play_count;
    dst->custom_curve = src->custom_curve;
    dst->handlers = src->handlers;
    dst->context = src->context;
    dst->impl = src->impl;
    dst->prop = src->prop;

    if (src->kind == (uint8_t)PEBBLE_ANIM_KIND_SEQUENCE ||
        src->kind == (uint8_t)PEBBLE_ANIM_KIND_SPAWN) {
        uint16_t count = src->child_count;
        if (count > 0u) {
            uintptr_t *new_children = (uintptr_t *)pebble_app_calloc(count, sizeof(uintptr_t));
            if (new_children == NULL) {
                destroy_slot_internal(new_handle, true, 0u);
                return NULL;
            }
            dst->children = new_children;
            dst->child_count = 0u;
            for (uint16_t i = 0u; i < count; ++i) {
                void *cloned_child = clone_anim_internal((void *)src->children[i], depth + 1u);
                if (cloned_child == NULL) {
                    destroy_slot_internal(new_handle, true, 0u);
                    return NULL;
                }
                pebble_anim_slot_t *cs = resolve_slot(cloned_child);
                cs->immutable = true;
                cs->has_parent = true;
                new_children[i] = (uintptr_t)cloned_child;
                dst->child_count = (uint16_t)(i + 1u);
            }
        }
    }

    return new_handle;
}

/* --- 29 SDK 3+ Animation Syscalls --- */

static void *shim_animation_create(void) {
    pebble_rt_record_syscall(PEBBLE_SYS_ANIMATION_CREATE, true);
    return alloc_slot(PEBBLE_ANIM_KIND_BASIC, NULL);
}

static bool shim_animation_destroy(void *animation) {
    pebble_rt_record_syscall(PEBBLE_SYS_ANIMATION_DESTROY, true);
    pebble_anim_slot_t *slot = resolve_slot(animation);
    if (slot == NULL || slot->has_parent) {
        return false;
    }
    if (slot->scheduled) {
        unschedule_slot_internal(animation, false);
        slot = resolve_slot(animation);
        if (slot == NULL) {
            /* Already destroyed inside its own stopped callback. */
            return true;
        }
    }
    destroy_slot_internal(animation, false, 0u);
    return true;
}

static void *shim_animation_clone(void *from) {
    pebble_rt_record_syscall(PEBBLE_SYS_ANIMATION_CLONE, true);
    return clone_anim_internal(from, 0u);
}

static void *create_composite_from_va(
    pebble_anim_kind_t kind,
    void *a,
    void *b,
    void *c,
    va_list ap) {
    if (a == NULL || b == NULL) {
        return NULL;
    }
    void *items[PEBBLE_ANIM_VARARGS_MAX];
    uint32_t count = 0u;
    items[count++] = a;
    items[count++] = b;
    if (c != NULL) {
        items[count++] = c;
        for (;;) {
            void *next = va_arg(ap, void *);
            if (next == NULL) {
                break;
            }
            if (count >= PEBBLE_ANIM_VARARGS_MAX) {
                return NULL;
            }
            items[count++] = next;
        }
    }
    return create_composite_from_array_internal(kind, items, count);
}

static void *shim_animation_sequence_create(void *a, void *b, void *c, ...) {
    pebble_rt_record_syscall(PEBBLE_SYS_ANIMATION_SEQUENCE_CREATE, true);
    va_list ap;
    va_start(ap, c);
    void *res = create_composite_from_va(PEBBLE_ANIM_KIND_SEQUENCE, a, b, c, ap);
    va_end(ap);
    return res;
}

static void *shim_animation_sequence_create_from_array(void **array, uint32_t array_len) {
    pebble_rt_record_syscall(PEBBLE_SYS_ANIMATION_SEQUENCE_CREATE_FROM_ARRAY, true);
    return create_composite_from_array_internal(PEBBLE_ANIM_KIND_SEQUENCE, array, array_len);
}

static void *shim_animation_spawn_create(void *a, void *b, void *c, ...) {
    pebble_rt_record_syscall(PEBBLE_SYS_ANIMATION_SPAWN_CREATE, true);
    va_list ap;
    va_start(ap, c);
    void *res = create_composite_from_va(PEBBLE_ANIM_KIND_SPAWN, a, b, c, ap);
    va_end(ap);
    return res;
}

static void *shim_animation_spawn_create_from_array(void **array, uint32_t array_len) {
    pebble_rt_record_syscall(PEBBLE_SYS_ANIMATION_SPAWN_CREATE_FROM_ARRAY, true);
    return create_composite_from_array_internal(PEBBLE_ANIM_KIND_SPAWN, array, array_len);
}

static bool shim_animation_set_elapsed(void *animation, uint32_t elapsed_ms) {
    pebble_rt_record_syscall(PEBBLE_SYS_ANIMATION_SET_ELAPSED, true);
    pebble_anim_slot_t *slot = resolve_slot(animation);
    if (slot == NULL || !slot->scheduled || slot->has_parent) {
        return false;
    }
    int64_t cur_elapsed = slot->anchor_pending
                              ? slot->pending_elapsed_ms
                              : ((int64_t)pebble_rt_mono_ms() - slot->start_ms);
    if ((int64_t)elapsed_ms < cur_elapsed) {
        return false;
    }
    uint32_t total_active = compute_duration_internal(slot, false, true, 0u);
    if (total_active != PEBBLE_ANIM_DURATION_INFINITE && elapsed_ms > total_active) {
        return false;
    }
    if (slot->anchor_pending) {
        slot->pending_elapsed_ms = (int64_t)elapsed_ms;
    } else {
        slot->start_ms = (int64_t)pebble_rt_mono_ms() - (int64_t)elapsed_ms;
    }
    slot->last_update_valid = false;
    return true;
}

static bool shim_animation_get_elapsed(void *animation, int32_t *elapsed_ms) {
    pebble_rt_record_syscall(PEBBLE_SYS_ANIMATION_GET_ELAPSED, true);
    pebble_anim_slot_t *slot = resolve_slot(animation);
    if (slot == NULL || !slot->scheduled || slot->has_parent || elapsed_ms == NULL) {
        return false;
    }
    int64_t el = slot->anchor_pending
                     ? slot->pending_elapsed_ms
                     : ((int64_t)pebble_rt_mono_ms() - slot->start_ms);
    if (el < (int64_t)INT32_MIN) {
        el = (int64_t)INT32_MIN;
    } else if (el > (int64_t)INT32_MAX) {
        el = (int64_t)INT32_MAX;
    }
    *elapsed_ms = (int32_t)el;
    return true;
}

static bool shim_animation_set_reverse(void *animation, bool reverse) {
    pebble_rt_record_syscall(PEBBLE_SYS_ANIMATION_SET_REVERSE, true);
    pebble_anim_slot_t *slot = resolve_slot(animation);
    if (slot == NULL || slot->immutable) {
        return false;
    }
    slot->reverse = reverse;
    return true;
}

static bool shim_animation_get_reverse(void *animation) {
    pebble_rt_record_syscall(PEBBLE_SYS_ANIMATION_GET_REVERSE, true);
    pebble_anim_slot_t *slot = resolve_slot(animation);
    if (slot == NULL) {
        return false;
    }
    return slot->reverse;
}

static bool shim_animation_set_play_count(void *animation, uint32_t play_count) {
    pebble_rt_record_syscall(PEBBLE_SYS_ANIMATION_SET_PLAY_COUNT, true);
    pebble_anim_slot_t *slot = resolve_slot(animation);
    if (slot == NULL || slot->immutable) {
        return false;
    }
    slot->play_count = play_count;
    return true;
}

static uint32_t shim_animation_get_play_count(void *animation) {
    pebble_rt_record_syscall(PEBBLE_SYS_ANIMATION_GET_PLAY_COUNT, true);
    pebble_anim_slot_t *slot = resolve_slot(animation);
    if (slot == NULL) {
        return 0u;
    }
    return slot->play_count;
}

static bool shim_animation_set_duration(void *animation, uint32_t duration_ms) {
    pebble_rt_record_syscall(PEBBLE_SYS_ANIMATION_SET_DURATION, true);
    pebble_anim_slot_t *slot = resolve_slot(animation);
    if (slot == NULL || slot->immutable) {
        return false;
    }
    if (slot->kind == (uint8_t)PEBBLE_ANIM_KIND_SEQUENCE ||
        slot->kind == (uint8_t)PEBBLE_ANIM_KIND_SPAWN) {
        return false;
    }
    slot->duration_ms = duration_ms;
    return true;
}

static uint32_t shim_animation_get_duration(
    void *animation,
    bool include_delay,
    bool include_play_count) {
    pebble_rt_record_syscall(PEBBLE_SYS_ANIMATION_GET_DURATION, true);
    pebble_anim_slot_t *slot = resolve_slot(animation);
    if (slot == NULL) {
        return 0u;
    }
    return compute_duration_internal(slot, include_delay, include_play_count, 0u);
}

static bool shim_animation_set_delay(void *animation, uint32_t delay_ms) {
    pebble_rt_record_syscall(PEBBLE_SYS_ANIMATION_SET_DELAY, true);
    pebble_anim_slot_t *slot = resolve_slot(animation);
    if (slot == NULL || slot->immutable) {
        return false;
    }
    slot->delay_ms = delay_ms;
    return true;
}

static uint32_t shim_animation_get_delay(void *animation) {
    pebble_rt_record_syscall(PEBBLE_SYS_ANIMATION_GET_DELAY, true);
    pebble_anim_slot_t *slot = resolve_slot(animation);
    if (slot == NULL) {
        return 0u;
    }
    return slot->delay_ms;
}

static bool shim_animation_set_curve(void *animation, uint8_t curve) {
    pebble_rt_record_syscall(PEBBLE_SYS_ANIMATION_SET_CURVE, true);
    pebble_anim_slot_t *slot = resolve_slot(animation);
    if (slot == NULL || slot->immutable) {
        return false;
    }
    if (slot->kind == (uint8_t)PEBBLE_ANIM_KIND_SEQUENCE ||
        slot->kind == (uint8_t)PEBBLE_ANIM_KIND_SPAWN) {
        return false;
    }
    if (curve > (uint8_t)PEBBLE_ANIM_CURVE_EASE_IN_OUT) {
        return false;
    }
    slot->curve = curve;
    slot->custom_curve = NULL;
    return true;
}

static uint8_t shim_animation_get_curve(void *animation) {
    pebble_rt_record_syscall(PEBBLE_SYS_ANIMATION_GET_CURVE, true);
    pebble_anim_slot_t *slot = resolve_slot(animation);
    if (slot == NULL) {
        return (uint8_t)PEBBLE_ANIM_CURVE_LINEAR;
    }
    return slot->curve;
}

static bool shim_animation_set_custom_curve(void *animation, pebble_anim_curve_fn_t curve_fn) {
    pebble_rt_record_syscall(PEBBLE_SYS_ANIMATION_SET_CUSTOM_CURVE, true);
    pebble_anim_slot_t *slot = resolve_slot(animation);
    if (slot == NULL || slot->immutable || curve_fn == NULL) {
        return false;
    }
    if (slot->kind == (uint8_t)PEBBLE_ANIM_KIND_SEQUENCE ||
        slot->kind == (uint8_t)PEBBLE_ANIM_KIND_SPAWN) {
        return false;
    }
    slot->custom_curve = curve_fn;
    slot->curve = (uint8_t)PEBBLE_ANIM_CURVE_CUSTOM_FUNCTION;
    return true;
}

static pebble_anim_curve_fn_t shim_animation_get_custom_curve(void *animation) {
    pebble_rt_record_syscall(PEBBLE_SYS_ANIMATION_GET_CUSTOM_CURVE, true);
    pebble_anim_slot_t *slot = resolve_slot(animation);
    if (slot == NULL) {
        return NULL;
    }
    return slot->custom_curve;
}

static bool shim_animation_set_handlers(
    void *animation,
    pebble_anim_handlers_t callbacks,
    void *context) {
    pebble_rt_record_syscall(PEBBLE_SYS_ANIMATION_SET_HANDLERS, true);
    pebble_anim_slot_t *slot = resolve_slot(animation);
    if (slot == NULL || slot->immutable) {
        return false;
    }
    slot->handlers = callbacks;
    slot->context = context;
    return true;
}

static void *shim_animation_get_context(void *animation) {
    pebble_rt_record_syscall(PEBBLE_SYS_ANIMATION_GET_CONTEXT, true);
    pebble_anim_slot_t *slot = resolve_slot(animation);
    if (slot == NULL) {
        return NULL;
    }
    return slot->context;
}

static bool shim_animation_schedule(void *animation) {
    pebble_rt_record_syscall(PEBBLE_SYS_ANIMATION_SCHEDULE, true);
    pebble_anim_slot_t *slot = resolve_slot(animation);
    if (slot == NULL || slot->has_parent) {
        return false;
    }
    if (slot->scheduled) {
        unschedule_slot_internal(animation, false);
        slot = resolve_slot(animation);
        if (slot == NULL) {
            return false;
        }
    }

    slot->immutable = true;
    slot->scheduled = true;
    slot->started_fired = false;
    slot->last_update_valid = false;
    slot->last_update_ms = 0u;
    slot->last_play_index = 0u;
    reset_children_play_state(slot, 0u);

    if (!g_anim_in_loop) {
        slot->anchor_pending = true;
        slot->pending_elapsed_ms = -(int64_t)slot->delay_ms;
    } else {
        slot->anchor_pending = false;
        slot->start_ms = (int64_t)pebble_rt_mono_ms() + (int64_t)slot->delay_ms;
    }

    pebble_anim_setup_fn_t setup_fn =
        (slot->play_count != 0u && slot->impl != NULL) ? slot->impl->setup : NULL;
    if (setup_fn != NULL) {
        setup_fn(animation);
    }
    return true;
}

static bool shim_animation_unschedule(void *animation) {
    pebble_rt_record_syscall(PEBBLE_SYS_ANIMATION_UNSCHEDULE, true);
    pebble_anim_slot_t *slot = resolve_slot(animation);
    if (slot == NULL || slot->has_parent) {
        return false;
    }
    if (!slot->scheduled) {
        return true;
    }
    unschedule_slot_internal(animation, false);
    return true;
}

static void shim_animation_unschedule_all(void) {
    pebble_rt_record_syscall(PEBBLE_SYS_ANIMATION_UNSCHEDULE_ALL, true);
    if (g_anim_pool == NULL) {
        return;
    }
    uintptr_t snapshot[PEBBLE_ANIM_MAX_SLOTS];
    uint32_t snap_count = 0u;
    for (uint32_t i = 0u; i < PEBBLE_ANIM_MAX_SLOTS; ++i) {
        const pebble_anim_slot_t *s = &g_anim_pool->slots[i];
        if (s->in_use && s->scheduled && !s->has_parent) {
            snapshot[snap_count++] = make_handle(i, s->generation);
        }
    }
    for (uint32_t i = 0u; i < snap_count; ++i) {
        unschedule_slot_internal((void *)snapshot[i], false);
    }
}

static bool shim_animation_is_scheduled(void *animation) {
    pebble_rt_record_syscall(PEBBLE_SYS_ANIMATION_IS_SCHEDULED, true);
    pebble_anim_slot_t *slot = resolve_slot(animation);
    if (slot == NULL) {
        return false;
    }
    return slot->scheduled;
}

static bool shim_animation_set_implementation(
    void *animation,
    const pebble_anim_implementation_t *impl) {
    pebble_rt_record_syscall(PEBBLE_SYS_ANIMATION_SET_IMPLEMENTATION, true);
    pebble_anim_slot_t *slot = resolve_slot(animation);
    if (slot == NULL || slot->immutable) {
        return false;
    }
    if (slot->kind == (uint8_t)PEBBLE_ANIM_KIND_SEQUENCE ||
        slot->kind == (uint8_t)PEBBLE_ANIM_KIND_SPAWN) {
        return false;
    }
    slot->impl = impl;
    return true;
}

static const pebble_anim_implementation_t *shim_animation_get_implementation(void *animation) {
    pebble_rt_record_syscall(PEBBLE_SYS_ANIMATION_GET_IMPLEMENTATION, true);
    pebble_anim_slot_t *slot = resolve_slot(animation);
    if (slot == NULL) {
        return NULL;
    }
    return slot->impl;
}

/* --- 13 SDK 3+ PropertyAnimation Syscalls --- */

static void *shim_property_animation_create(
    const pebble_prop_anim_implementation_t *impl,
    void *subject,
    void *from_value,
    void *to_value) {
    pebble_rt_record_syscall(PEBBLE_SYS_PROPERTY_ANIMATION_CREATE, true);
    return create_property_anim_internal(impl, subject, from_value, to_value);
}

static void *shim_property_animation_create_layer_frame(
    pebble_layer_t *layer,
    pebble_grect_t *from_frame,
    pebble_grect_t *to_frame) {
    pebble_rt_record_syscall(PEBBLE_SYS_PROPERTY_ANIMATION_CREATE_LAYER_FRAME, true);
    if (layer == NULL) {
        return NULL;
    }
    pebble_anim_pool_t *pool = ensure_pool();
    if (pool == NULL) {
        return NULL;
    }
    return create_property_anim_internal(&pool->layer_frame_impl, layer, from_frame, to_frame);
}

static void *shim_property_animation_create_bounds_origin(
    pebble_layer_t *layer,
    pebble_gpoint_t *from,
    pebble_gpoint_t *to) {
    pebble_rt_record_syscall(PEBBLE_SYS_PROPERTY_ANIMATION_CREATE_BOUNDS_ORIGIN, true);
    if (layer == NULL) {
        return NULL;
    }
    pebble_anim_pool_t *pool = ensure_pool();
    if (pool == NULL) {
        return NULL;
    }
    return create_property_anim_internal(&pool->layer_bounds_origin_impl, layer, from, to);
}

static void shim_property_animation_destroy(void *prop_anim) {
    pebble_rt_record_syscall(PEBBLE_SYS_PROPERTY_ANIMATION_DESTROY, true);
    pebble_anim_slot_t *slot = resolve_slot(prop_anim);
    if (slot == NULL || slot->has_parent) {
        return;
    }
    if (slot->scheduled) {
        unschedule_slot_internal(prop_anim, false);
        slot = resolve_slot(prop_anim);
        if (slot == NULL) {
            return;
        }
    }
    destroy_slot_internal(prop_anim, false, 0u);
}

static void *shim_property_animation_get_animation(void *prop_anim) {
    pebble_rt_record_syscall(PEBBLE_SYS_PROPERTY_ANIMATION_GET_ANIMATION, true);
    pebble_anim_slot_t *slot = resolve_slot(prop_anim);
    if (slot == NULL || slot->kind != (uint8_t)PEBBLE_ANIM_KIND_PROPERTY) {
        return NULL;
    }
    return prop_anim;
}

static bool shim_property_animation_subject(void *prop_anim, void **subject, bool set) {
    pebble_rt_record_syscall(PEBBLE_SYS_PROPERTY_ANIMATION_SUBJECT, true);
    pebble_anim_slot_t *slot = resolve_slot(prop_anim);
    if (slot == NULL || slot->kind != (uint8_t)PEBBLE_ANIM_KIND_PROPERTY || subject == NULL) {
        return false;
    }
    if (set) {
        if (slot->immutable) {
            return false;
        }
        slot->prop.subject = *subject;
    } else {
        *subject = slot->prop.subject;
    }
    return true;
}

static bool property_animation_endpoint_access(
    void *prop_anim,
    void *val,
    size_t size,
    bool set,
    bool is_to) {
    pebble_anim_slot_t *slot = resolve_slot(prop_anim);
    if (slot == NULL || slot->kind != (uint8_t)PEBBLE_ANIM_KIND_PROPERTY ||
        val == NULL || size == 0u || size > 8u) {
        return false;
    }
    uint8_t *raw = is_to ? slot->prop.to_raw : slot->prop.from_raw;
    if (set) {
        if (slot->immutable) {
            return false;
        }
        pebble_memset_bytes(raw, 0u, 8u);
        pebble_memcpy_bytes(raw, val, size);
    } else {
        pebble_memcpy_bytes(val, raw, size);
    }
    return true;
}

static bool shim_property_animation_from(void *prop_anim, void *from, size_t size, bool set) {
    pebble_rt_record_syscall(PEBBLE_SYS_PROPERTY_ANIMATION_FROM, true);
    return property_animation_endpoint_access(prop_anim, from, size, set, false);
}

static bool shim_property_animation_to(void *prop_anim, void *to, size_t size, bool set) {
    pebble_rt_record_syscall(PEBBLE_SYS_PROPERTY_ANIMATION_TO, true);
    return property_animation_endpoint_access(prop_anim, to, size, set, true);
}

/* --- Jump Table Registration (42 SDK 3+ slots; 19 *_LEGACY2_* slots untouched) --- */

void pebble_anim_register_syscalls(void **table) {
    if (table == NULL) {
        return;
    }
    /* 29 SDK 3+ Animation & Composite syscalls */
    table[PEBBLE_SYS_ANIMATION_CREATE] = (void *)shim_animation_create;
    table[PEBBLE_SYS_ANIMATION_DESTROY] = (void *)shim_animation_destroy;
    table[PEBBLE_SYS_ANIMATION_CLONE] = (void *)shim_animation_clone;
    table[PEBBLE_SYS_ANIMATION_SEQUENCE_CREATE] = (void *)shim_animation_sequence_create;
    table[PEBBLE_SYS_ANIMATION_SEQUENCE_CREATE_FROM_ARRAY] = (void *)shim_animation_sequence_create_from_array;
    table[PEBBLE_SYS_ANIMATION_SPAWN_CREATE] = (void *)shim_animation_spawn_create;
    table[PEBBLE_SYS_ANIMATION_SPAWN_CREATE_FROM_ARRAY] = (void *)shim_animation_spawn_create_from_array;
    table[PEBBLE_SYS_ANIMATION_SET_ELAPSED] = (void *)shim_animation_set_elapsed;
    table[PEBBLE_SYS_ANIMATION_GET_ELAPSED] = (void *)shim_animation_get_elapsed;
    table[PEBBLE_SYS_ANIMATION_SET_REVERSE] = (void *)shim_animation_set_reverse;
    table[PEBBLE_SYS_ANIMATION_GET_REVERSE] = (void *)shim_animation_get_reverse;
    table[PEBBLE_SYS_ANIMATION_SET_PLAY_COUNT] = (void *)shim_animation_set_play_count;
    table[PEBBLE_SYS_ANIMATION_GET_PLAY_COUNT] = (void *)shim_animation_get_play_count;
    table[PEBBLE_SYS_ANIMATION_SET_DURATION] = (void *)shim_animation_set_duration;
    table[PEBBLE_SYS_ANIMATION_GET_DURATION] = (void *)shim_animation_get_duration;
    table[PEBBLE_SYS_ANIMATION_SET_DELAY] = (void *)shim_animation_set_delay;
    table[PEBBLE_SYS_ANIMATION_GET_DELAY] = (void *)shim_animation_get_delay;
    table[PEBBLE_SYS_ANIMATION_SET_CURVE] = (void *)shim_animation_set_curve;
    table[PEBBLE_SYS_ANIMATION_GET_CURVE] = (void *)shim_animation_get_curve;
    table[PEBBLE_SYS_ANIMATION_SET_CUSTOM_CURVE] = (void *)shim_animation_set_custom_curve;
    table[PEBBLE_SYS_ANIMATION_GET_CUSTOM_CURVE] = (void *)shim_animation_get_custom_curve;
    table[PEBBLE_SYS_ANIMATION_SET_HANDLERS] = (void *)shim_animation_set_handlers;
    table[PEBBLE_SYS_ANIMATION_GET_CONTEXT] = (void *)shim_animation_get_context;
    table[PEBBLE_SYS_ANIMATION_SCHEDULE] = (void *)shim_animation_schedule;
    table[PEBBLE_SYS_ANIMATION_UNSCHEDULE] = (void *)shim_animation_unschedule;
    table[PEBBLE_SYS_ANIMATION_UNSCHEDULE_ALL] = (void *)shim_animation_unschedule_all;
    table[PEBBLE_SYS_ANIMATION_IS_SCHEDULED] = (void *)shim_animation_is_scheduled;
    table[PEBBLE_SYS_ANIMATION_SET_IMPLEMENTATION] = (void *)shim_animation_set_implementation;
    table[PEBBLE_SYS_ANIMATION_GET_IMPLEMENTATION] = (void *)shim_animation_get_implementation;

    /* 13 SDK 3+ PropertyAnimation syscalls */
    table[PEBBLE_SYS_PROPERTY_ANIMATION_CREATE] = (void *)shim_property_animation_create;
    table[PEBBLE_SYS_PROPERTY_ANIMATION_CREATE_LAYER_FRAME] = (void *)shim_property_animation_create_layer_frame;
    table[PEBBLE_SYS_PROPERTY_ANIMATION_CREATE_BOUNDS_ORIGIN] = (void *)shim_property_animation_create_bounds_origin;
    table[PEBBLE_SYS_PROPERTY_ANIMATION_DESTROY] = (void *)shim_property_animation_destroy;
    table[PEBBLE_SYS_PROPERTY_ANIMATION_GET_ANIMATION] = (void *)shim_property_animation_get_animation;
    table[PEBBLE_SYS_PROPERTY_ANIMATION_SUBJECT] = (void *)shim_property_animation_subject;
    table[PEBBLE_SYS_PROPERTY_ANIMATION_FROM] = (void *)shim_property_animation_from;
    table[PEBBLE_SYS_PROPERTY_ANIMATION_TO] = (void *)shim_property_animation_to;
    table[PEBBLE_SYS_PROPERTY_ANIMATION_UPDATE_INT16] = (void *)shim_property_animation_update_int16;
    table[PEBBLE_SYS_PROPERTY_ANIMATION_UPDATE_UINT32] = (void *)shim_property_animation_update_uint32;
    table[PEBBLE_SYS_PROPERTY_ANIMATION_UPDATE_GPOINT] = (void *)shim_property_animation_update_gpoint;
    table[PEBBLE_SYS_PROPERTY_ANIMATION_UPDATE_GRECT] = (void *)shim_property_animation_update_grect;
    table[PEBBLE_SYS_PROPERTY_ANIMATION_UPDATE_GCOLOR8] = (void *)shim_property_animation_update_gcolor8;
}
