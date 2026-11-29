"""End-to-end ARM Watchapp tests for Ticket #4: Cooperative Animation & PropertyAnimation engine."""

from __future__ import annotations

import unittest

import numpy as np

from tests.watchapp_harness import run_watchapp

ANIM_COMMON_HDR = r"""
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

typedef struct { uint8_t argb; } GColor8;
typedef struct { int16_t x; int16_t y; } GPoint;
typedef struct { int16_t w; int16_t h; } GSize;
typedef struct { GPoint origin; GSize size; } GRect;

typedef struct Window Window;
typedef struct Layer Layer;
typedef struct GContext GContext;
typedef struct AppTimer AppTimer;
typedef struct Animation Animation;
typedef struct PropertyAnimation PropertyAnimation;

typedef int32_t AnimationProgress;
#define ANIMATION_DURATION_INFINITE UINT32_MAX
#define ANIMATION_PLAY_COUNT_INFINITE UINT32_MAX
#define ANIMATION_NORMALIZED_MIN 0
#define ANIMATION_NORMALIZED_MAX 65535

typedef enum {
    AnimationCurveLinear = 0,
    AnimationCurveEaseIn = 1,
    AnimationCurveEaseOut = 2,
    AnimationCurveEaseInOut = 3,
    AnimationCurveCustomFunction = 4,
} AnimationCurve;

typedef AnimationProgress (*AnimationCurveFunction)(AnimationProgress linear_distance);
typedef void (*AnimationStartedHandler)(Animation *animation, void *context);
typedef void (*AnimationStoppedHandler)(Animation *animation, bool finished, void *context);

typedef struct {
    AnimationStartedHandler started;
    AnimationStoppedHandler stopped;
} AnimationHandlers;

typedef void (*AnimationSetupImplementation)(Animation *animation);
typedef void (*AnimationUpdateImplementation)(Animation *animation, const AnimationProgress progress);
typedef void (*AnimationTeardownImplementation)(Animation *animation);

typedef struct {
    AnimationSetupImplementation setup;
    AnimationUpdateImplementation update;
    AnimationTeardownImplementation teardown;
} AnimationImplementation;

typedef void (*Int16Setter)(void *subject, int16_t val);
typedef int16_t (*Int16Getter)(void *subject);
typedef void (*UInt32Setter)(void *subject, uint32_t val);
typedef uint32_t (*UInt32Getter)(void *subject);
typedef void (*GPointSetter)(void *subject, GPoint val);
typedef GPoint (*GPointGetter)(void *subject);
typedef void (*GRectSetter)(void *subject, GRect val);
typedef GRect (*GRectGetter)(void *subject);
typedef void (*GColor8Setter)(void *subject, GColor8 val);
typedef GColor8 (*GColor8Getter)(void *subject);

typedef struct {
    union {
        Int16Setter int16;
        GPointSetter gpoint;
        GRectSetter grect;
        GColor8Setter gcolor8;
        UInt32Setter uint32;
    } setter;
    union {
        Int16Getter int16;
        GPointGetter gpoint;
        GRectGetter grect;
        GColor8Getter gcolor8;
        UInt32Getter uint32;
    } getter;
} PropertyAnimationAccessors;

typedef struct {
    AnimationImplementation base;
    PropertyAnimationAccessors accessors;
} PropertyAnimationImplementation;

typedef void (*WindowHandler)(Window *window);
typedef void (*LayerUpdateProc)(Layer *layer, GContext *ctx);
typedef void (*AppTimerCallback)(void *data);
typedef void *ClickRecognizerRef;
typedef void (*ClickHandler)(ClickRecognizerRef recognizer, void *context);
typedef void (*ClickConfigProvider)(void *context);

typedef enum {
    BUTTON_ID_BACK = 0,
    BUTTON_ID_UP = 1,
    BUTTON_ID_SELECT = 2,
    BUTTON_ID_DOWN = 3,
} ButtonId;

typedef struct {
    WindowHandler load;
    WindowHandler appear;
    WindowHandler disappear;
    WindowHandler unload;
} WindowHandlers;

extern Window *window_create(void);
extern void window_destroy(Window *window);
extern Layer *window_get_root_layer(const Window *window);
extern void window_set_background_color(Window *window, GColor8 color);
extern void window_set_window_handlers(Window *window, WindowHandlers handlers);
extern void window_set_click_config_provider(Window *window, ClickConfigProvider provider);
extern void window_single_click_subscribe(ButtonId button_id, ClickHandler handler);
extern void window_stack_push(Window *window, bool animated);
extern Window *window_stack_pop(bool animated);
extern void app_event_loop(void);

extern Layer *layer_create(GRect frame);
extern void layer_destroy(Layer *layer);
extern void layer_add_child(Layer *parent, Layer *child);
extern GRect layer_get_frame(const Layer *layer);
extern void layer_set_frame(Layer *layer, GRect frame);
extern GRect layer_get_bounds(const Layer *layer);
extern void layer_set_bounds(Layer *layer, GRect bounds);
extern void layer_set_update_proc(Layer *layer, LayerUpdateProc proc);
extern void graphics_context_set_fill_color(GContext *ctx, GColor8 color);
extern void graphics_fill_rect(GContext *ctx, GRect rect, uint16_t corner_radius, uint8_t corner_mask);

extern AppTimer *app_timer_register(uint32_t timeout_ms, AppTimerCallback cb, void *cb_data);
extern void app_timer_cancel(AppTimer *timer);
extern uint16_t time_ms(int32_t *tloc, uint16_t *out_ms);

extern Animation *animation_create(void);
extern bool animation_destroy(Animation *animation);
extern Animation *animation_clone(Animation *from);
extern Animation *animation_sequence_create(Animation *a, Animation *b, Animation *c, ...);
extern Animation *animation_sequence_create_from_array(Animation **array, uint32_t array_len);
extern Animation *animation_spawn_create(Animation *a, Animation *b, Animation *c, ...);
extern Animation *animation_spawn_create_from_array(Animation **array, uint32_t array_len);
extern bool animation_set_elapsed(Animation *animation, uint32_t elapsed_ms);
extern bool animation_get_elapsed(Animation *animation, int32_t *elapsed_ms);
extern bool animation_set_reverse(Animation *animation, bool reverse);
extern bool animation_get_reverse(Animation *animation);
extern bool animation_set_play_count(Animation *animation, uint32_t play_count);
extern uint32_t animation_get_play_count(Animation *animation);
extern bool animation_set_duration(Animation *animation, uint32_t duration_ms);
extern uint32_t animation_get_duration(Animation *animation, bool include_delay, bool include_play_count);
extern bool animation_set_delay(Animation *animation, uint32_t delay_ms);
extern uint32_t animation_get_delay(Animation *animation);
extern bool animation_set_curve(Animation *animation, AnimationCurve curve);
extern AnimationCurve animation_get_curve(Animation *animation);
extern bool animation_set_custom_curve(Animation *animation, AnimationCurveFunction curve_fn);
extern AnimationCurveFunction animation_get_custom_curve(Animation *animation);
extern bool animation_set_handlers(Animation *animation, AnimationHandlers callbacks, void *context);
extern void *animation_get_context(Animation *animation);
extern bool animation_schedule(Animation *animation);
extern bool animation_unschedule(Animation *animation);
extern void animation_unschedule_all(void);
extern bool animation_is_scheduled(Animation *animation);
extern bool animation_set_implementation(Animation *animation, const AnimationImplementation *impl);
extern const AnimationImplementation *animation_get_implementation(Animation *animation);

extern PropertyAnimation *property_animation_create(
    const PropertyAnimationImplementation *impl, void *subject, void *from_value, void *to_value);
extern PropertyAnimation *property_animation_create_layer_frame(Layer *layer, GRect *from_frame, GRect *to_frame);
extern PropertyAnimation *property_animation_create_bounds_origin(Layer *layer, GPoint *from, GPoint *to);
extern void property_animation_destroy(PropertyAnimation *prop_anim);
extern Animation *property_animation_get_animation(PropertyAnimation *prop_anim);
extern bool property_animation_subject(PropertyAnimation *prop_anim, void **subject, bool set);
extern bool property_animation_from(PropertyAnimation *prop_anim, void *from, size_t size, bool set);
extern bool property_animation_to(PropertyAnimation *prop_anim, void *to, size_t size, bool set);
extern void property_animation_update_int16(PropertyAnimation *prop_anim, const uint32_t distance_normalized);
extern void property_animation_update_uint32(PropertyAnimation *prop_anim, const uint32_t distance_normalized);
extern void property_animation_update_gpoint(PropertyAnimation *prop_anim, const uint32_t distance_normalized);
extern void property_animation_update_grect(PropertyAnimation *prop_anim, const uint32_t distance_normalized);
extern void property_animation_update_gcolor8(PropertyAnimation *prop_anim, const uint32_t distance_normalized);
"""


def _run_watchapp(
    c_body: str,
    *,
    app_name: str = "AnimTest",
    platform: str = "chalk",
    max_frames: int | None = None,
    on_frame_cb=None,
) -> tuple[object, list[np.ndarray]]:
    return run_watchapp(
        ANIM_COMMON_HDR + "\n" + c_body,
        app_name=app_name,
        platform=platform,
        max_frames=max_frames,
        on_frame_cb=on_frame_cb,
    )


class AnimationEngineTests(unittest.TestCase):
    def test_defaults_accessors_immutability_and_stale_handle_safety(self) -> None:
        """Defaults, accessors, immutability once scheduled, auto-destroy on completion, and stale handle safety."""
        c_body = r"""
static int s_rc = 0;
static int s_setup_cnt = 0;
static int s_started_cnt = 0;
static int s_update_cnt = 0;
static int s_teardown_cnt = 0;
static int s_stopped_cnt = 0;
static bool s_stopped_finished = false;
static int32_t s_last_progress = -1;
static int s_ctx_sentinel = 42;
static Animation *s_anim = NULL;
static int s_order_step = 0;

static void on_setup(Animation *a) {
    (void)a;
    if (s_order_step != 0) s_rc = 10;
    s_order_step = 1;
    s_setup_cnt++;
}

static void on_started(Animation *a, void *ctx) {
    (void)a;
    if (ctx != &s_ctx_sentinel) s_rc = 11;
    if (s_order_step != 1) s_rc = 12;
    s_order_step = 2;
    s_started_cnt++;
}

static void on_update(Animation *a, const AnimationProgress progress) {
    (void)a;
    if (s_order_step < 2) s_rc = 13;
    s_order_step = 3;
    s_update_cnt++;
    s_last_progress = progress;
}

static void on_teardown(Animation *a) {
    (void)a;
    if (s_order_step != 3) s_rc = 14;
    s_order_step = 4;
    s_teardown_cnt++;
}

static void on_stopped(Animation *a, bool finished, void *ctx) {
    (void)a;
    if (ctx != &s_ctx_sentinel) s_rc = 15;
    if (s_order_step != 4) s_rc = 16;
    s_order_step = 5;
    s_stopped_cnt++;
    s_stopped_finished = finished;
}

static const AnimationImplementation s_impl = {
    .setup = on_setup,
    .update = on_update,
    .teardown = on_teardown,
};

static void check_after_complete(void *data) {
    (void)data;
    /* By now s_anim completed and auto-destroyed -> handle is stale! */
    if (animation_is_scheduled(s_anim)) s_rc = 20;
    if (animation_unschedule(s_anim)) s_rc = 21;
    if (animation_destroy(s_anim)) s_rc = 22;
    if (animation_get_duration(s_anim, true, true) != 0u) s_rc = 23;
    if (animation_get_delay(s_anim) != 0u) s_rc = 24;
    if (animation_get_play_count(s_anim) != 0u) s_rc = 25;
    if (animation_get_reverse(s_anim)) s_rc = 26;
    if (animation_get_context(s_anim) != NULL) s_rc = 27;
    if (animation_get_implementation(s_anim) != NULL) s_rc = 28;
    int32_t el = 999;
    if (animation_get_elapsed(s_anim, &el)) s_rc = 29;
    if (animation_set_duration(s_anim, 100u)) s_rc = 30;
    /* Also check NULL handle safety */
    if (animation_is_scheduled(NULL)) s_rc = 31;
    if (animation_unschedule(NULL)) s_rc = 32;
    if (animation_destroy(NULL)) s_rc = 33;

    window_stack_pop(false);
}

int main(void) {
    Window *w = window_create();
    window_stack_push(w, false);

    Animation *a = animation_create();
    if (a == NULL) return 1;
    s_anim = a;

    /* Check SDK 3 defaults */
    if (animation_get_duration(a, false, false) != 250u) return 2;
    if (animation_get_delay(a) != 0u) return 3;
    if (animation_get_curve(a) != AnimationCurveEaseInOut) return 4;
    if (animation_get_play_count(a) != 1u) return 5;
    if (animation_get_reverse(a) != false) return 6;
    if (animation_get_context(a) != NULL) return 7;
    if (animation_get_implementation(a) != NULL) return 8;
    if (animation_is_scheduled(a)) return 9;

    if (!animation_set_duration(a, 100u)) return 40;
    if (!animation_set_delay(a, 0u)) return 41;
    if (!animation_set_curve(a, AnimationCurveLinear)) return 42;
    if (!animation_set_implementation(a, &s_impl)) return 43;
    if (animation_get_implementation(a) != &s_impl) return 44;

    AnimationHandlers h = { .started = on_started, .stopped = on_stopped };
    if (!animation_set_handlers(a, h, &s_ctx_sentinel)) return 45;
    if (animation_get_context(a) != &s_ctx_sentinel) return 46;

    if (!animation_schedule(a)) return 47;
    if (!animation_is_scheduled(a)) return 48;
    if (s_setup_cnt != 1) return 49;

    /* Immutability once scheduled */
    if (animation_set_duration(a, 500u)) return 50;
    if (animation_set_delay(a, 50u)) return 51;
    if (animation_set_curve(a, AnimationCurveEaseIn)) return 52;
    if (animation_set_play_count(a, 2u)) return 53;
    if (animation_set_reverse(a, true)) return 54;
    if (animation_set_handlers(a, h, NULL)) return 55;
    if (animation_set_implementation(a, &s_impl)) return 56;

    app_timer_register(250u, check_after_complete, NULL);
    app_event_loop();
    window_destroy(w);

    if (s_rc != 0) return s_rc;
    if (s_setup_cnt != 1) return 60;
    if (s_started_cnt != 1) return 61;
    if (s_update_cnt < 2) return 62;
    if (s_last_progress != ANIMATION_NORMALIZED_MAX) return 63;
    if (s_teardown_cnt != 1) return 64;
    if (s_stopped_cnt != 1 || !s_stopped_finished) return 65;
    return 0;
}
"""
        summary, frames = _run_watchapp(c_body, app_name="AnimDefaultsStale")
        self.assertEqual(summary.returncode, 0, summary.stderr)
        self.assertIn("App exited cleanly (rc=0,", summary.stderr)
        self.assertNotIn("(stub)", summary.stderr)
        self.assertGreaterEqual(len(frames), 2)

    def test_init_start_anchoring_and_cooperative_input(self) -> None:
        """Animations scheduled in init() anchor start to event-loop entry and do not block button clicks."""
        c_body = r"""
static int s_rc = 0;
static int32_t s_first_progress = -1;
static int32_t s_last_progress = -1;
static int s_updates = 0;
static int s_button_clicks = 0;
static bool s_finished = false;

static void on_update(Animation *a, const AnimationProgress p) {
    (void)a;
    if (s_updates == 0) {
        s_first_progress = p;
    }
    s_last_progress = p;
    s_updates++;
}

static void on_stopped(Animation *a, bool finished, void *ctx) {
    (void)a; (void)ctx;
    s_finished = finished;
    window_stack_pop(false);
}

static void on_select(ClickRecognizerRef rec, void *ctx) {
    (void)rec; (void)ctx;
    s_button_clicks++;
}

static void click_cfg(void *ctx) {
    (void)ctx;
    window_single_click_subscribe(BUTTON_ID_SELECT, on_select);
}

static const AnimationImplementation s_impl = { .update = on_update };

static void safety_exit(void *data) {
    (void)data;
    s_rc = 99;
    window_stack_pop(false);
}

int main(void) {
    Window *w = window_create();
    window_set_click_config_provider(w, click_cfg);
    window_stack_push(w, false);

    Animation *a = animation_create();
    animation_set_duration(a, 180u);
    animation_set_curve(a, AnimationCurveLinear);
    animation_set_implementation(a, &s_impl);
    AnimationHandlers h = { .stopped = on_stopped };
    animation_set_handlers(a, h, NULL);
    animation_schedule(a);

    /* Simulate 140 ms of slow resource loading inside init() BEFORE app_event_loop() */
    uint16_t prev = time_ms(NULL, NULL);
    uint32_t acc = 0u;
    while (acc < 140u) {
        uint16_t cur = time_ms(NULL, NULL);
        uint32_t delta = (cur >= prev) ? (uint32_t)(cur - prev) : (uint32_t)(1000u - prev + cur);
        acc += delta;
        prev = cur;
    }

    app_timer_register(1500u, safety_exit, NULL);
    app_event_loop();
    window_destroy(w);

    if (s_rc != 0) return s_rc;
    if (!s_finished) return 10;
    /* Without start anchoring, first progress would be ~140/180 (~51000). With anchoring, must be < 15000! */
    if (s_first_progress < 0 || s_first_progress > 15000) return 11;
    if (s_last_progress != ANIMATION_NORMALIZED_MAX) return 12;
    /* ~30 FPS over 180 ms should yield at least 3 updates (not 180 and not 1) */
    if (s_updates < 3 || s_updates > 15) return 13;
    if (s_button_clicks < 1) return 14;
    return 0;
}
"""
        sent = {"done": False}

        def on_frame(sess: PebbleRunnerSession, frame_no: int, _arr: np.ndarray) -> None:
            if frame_no == 2 and not sent["done"]:
                sent["done"] = True
                sess.send_input(b"S\n")

        summary, _frames = _run_watchapp(c_body, app_name="AnimInitAnchor", on_frame_cb=on_frame)
        self.assertEqual(summary.returncode, 0, summary.stderr)
        self.assertIn("App exited cleanly (rc=0,", summary.stderr)
        self.assertNotIn("(stub)", summary.stderr)

    def test_unschedule_and_unschedule_all_semantics(self) -> None:
        """Premature unschedule fires teardown + stopped(false), preserves handle; unschedule_all stops all."""
        c_body = r"""
static int s_teardown_a = 0;
static int s_stopped_a = 0;
static bool s_finished_a = true;
static int s_stopped_b = 0;
static bool s_finished_b = true;
static Animation *s_a = NULL;
static Animation *s_b = NULL;
static int s_rc = 0;

static void noop_update(Animation *a, const AnimationProgress p) { (void)a; (void)p; }
static void td_a(Animation *a) { (void)a; s_teardown_a++; }
static void stop_a(Animation *a, bool fin, void *ctx) { (void)a; (void)ctx; s_stopped_a++; s_finished_a = fin; }
static void stop_b(Animation *a, bool fin, void *ctx) { (void)a; (void)ctx; s_stopped_b++; s_finished_b = fin; }

static const AnimationImplementation s_impl_a = { .update = noop_update, .teardown = td_a };
static const AnimationImplementation s_impl_b = { .update = noop_update };

static void do_checks(void *data) {
    (void)data;
    if (!animation_is_scheduled(s_a) || !animation_is_scheduled(s_b)) { s_rc = 10; window_stack_pop(false); return; }

    /* Unschedule A prematurely */
    if (!animation_unschedule(s_a)) { s_rc = 11; window_stack_pop(false); return; }
    if (animation_is_scheduled(s_a)) { s_rc = 12; window_stack_pop(false); return; }
    if (s_teardown_a != 1 || s_stopped_a != 1 || s_finished_a != false) { s_rc = 13; window_stack_pop(false); return; }

    /* A was NOT auto-destroyed -> can be destroyed explicitly */
    if (!animation_destroy(s_a)) { s_rc = 14; window_stack_pop(false); return; }
    /* Second destroy on stale handle must fail */
    if (animation_destroy(s_a)) { s_rc = 15; window_stack_pop(false); return; }

    /* Unschedule all stops B */
    animation_unschedule_all();
    if (animation_is_scheduled(s_b)) { s_rc = 16; window_stack_pop(false); return; }
    if (s_stopped_b != 1 || s_finished_b != false) { s_rc = 17; window_stack_pop(false); return; }
    if (!animation_destroy(s_b)) { s_rc = 18; window_stack_pop(false); return; }

    window_stack_pop(false);
}

int main(void) {
    Window *w = window_create();
    window_stack_push(w, false);

    s_a = animation_create();
    animation_set_duration(s_a, 2000u);
    animation_set_implementation(s_a, &s_impl_a);
    AnimationHandlers ha = { .stopped = stop_a };
    animation_set_handlers(s_a, ha, NULL);
    animation_schedule(s_a);

    s_b = animation_create();
    animation_set_duration(s_b, 2000u);
    animation_set_implementation(s_b, &s_impl_b);
    AnimationHandlers hb = { .stopped = stop_b };
    animation_set_handlers(s_b, hb, NULL);
    animation_schedule(s_b);

    app_timer_register(50u, do_checks, NULL);
    app_event_loop();
    window_destroy(w);
    return s_rc;
}
"""
        summary, _frames = _run_watchapp(c_body, app_name="AnimUnschedule")
        self.assertEqual(summary.returncode, 0, summary.stderr)
        self.assertIn("App exited cleanly (rc=0,", summary.stderr)
        self.assertNotIn("(stub)", summary.stderr)

    def test_easing_curves_and_custom_curve(self) -> None:
        """Linear, EaseIn, EaseOut, EaseInOut integer curves and custom curve with overshoot/undershoot."""
        c_body = r"""
static int s_rc = 0;
static int32_t s_lin_mid = -1;
static int32_t s_in_mid = -1;
static int32_t s_out_mid = -1;
static int32_t s_inout_q1 = -1;
static int32_t s_inout_q3 = -1;
static int32_t s_custom_min = 999999;
static int32_t s_custom_max = -999999;
static int32_t s_custom_last = 0;
static int s_done_count = 0;

static AnimationProgress bounce_curve(AnimationProgress t) {
    /* First half undershoots negative; second half overshoots > 65535; ends at 65535. */
    if (t == ANIMATION_NORMALIZED_MAX) {
        return ANIMATION_NORMALIZED_MAX;
    }
    if (t < 20000) {
        return -5000;
    }
    if (t < 50000) {
        return 75000;
    }
    return t;
}

static void upd_lin(Animation *a, const AnimationProgress p) { (void)a; if (s_lin_mid < 0) s_lin_mid = p; }
static void upd_in(Animation *a, const AnimationProgress p) { (void)a; if (s_in_mid < 0) s_in_mid = p; }
static void upd_out(Animation *a, const AnimationProgress p) { (void)a; if (s_out_mid < 0) s_out_mid = p; }
static void upd_iq1(Animation *a, const AnimationProgress p) { (void)a; if (s_inout_q1 < 0) s_inout_q1 = p; }
static void upd_iq3(Animation *a, const AnimationProgress p) { (void)a; if (s_inout_q3 < 0) s_inout_q3 = p; }
static void upd_custom(Animation *a, const AnimationProgress p) {
    (void)a;
    if (p < s_custom_min) s_custom_min = p;
    if (p > s_custom_max) s_custom_max = p;
    s_custom_last = p;
}

static void on_any_stop(Animation *a, bool fin, void *ctx) {
    (void)a; (void)ctx;
    if (!fin) s_rc = 70;
    s_done_count++;
    if (s_done_count == 6) {
        window_stack_pop(false);
    }
}

static const AnimationImplementation impl_lin = { .update = upd_lin };
static const AnimationImplementation impl_in = { .update = upd_in };
static const AnimationImplementation impl_out = { .update = upd_out };
static const AnimationImplementation impl_iq1 = { .update = upd_iq1 };
static const AnimationImplementation impl_iq3 = { .update = upd_iq3 };
static const AnimationImplementation impl_custom = { .update = upd_custom };

static Animation *make_seeked_probe(
    AnimationCurve curve,
    const AnimationImplementation *impl,
    uint32_t dur_ms,
    uint32_t seek_ms) {
    Animation *a = animation_create();
    animation_set_duration(a, dur_ms);
    animation_set_curve(a, curve);
    animation_set_implementation(a, impl);
    AnimationHandlers h = { .stopped = on_any_stop };
    animation_set_handlers(a, h, NULL);
    animation_schedule(a);
    if (!animation_set_elapsed(a, seek_ms)) {
        s_rc = 11;
    }
    return a;
}

static void safety_exit(void *data) { (void)data; s_rc = 99; window_stack_pop(false); }

int main(void) {
    Window *w = window_create();
    window_stack_push(w, false);

    /* Seek probes right to exact fractions of a 200ms duration so first update hits midpoint/quartiles */
    make_seeked_probe(AnimationCurveLinear, &impl_lin, 200u, 100u);
    make_seeked_probe(AnimationCurveEaseIn, &impl_in, 200u, 100u);
    make_seeked_probe(AnimationCurveEaseOut, &impl_out, 200u, 100u);
    make_seeked_probe(AnimationCurveEaseInOut, &impl_iq1, 200u, 50u);
    make_seeked_probe(AnimationCurveEaseInOut, &impl_iq3, 200u, 150u);

    Animation *ac = animation_create();
    if (!animation_set_duration(ac, 150u)) return 1;
    if (!animation_set_custom_curve(ac, bounce_curve)) return 2;
    if (animation_get_curve(ac) != AnimationCurveCustomFunction) return 3;
    if (animation_get_custom_curve(ac) != bounce_curve) return 4;
    animation_set_implementation(ac, &impl_custom);
    AnimationHandlers hc = { .stopped = on_any_stop };
    animation_set_handlers(ac, hc, NULL);
    animation_schedule(ac);

    app_timer_register(1500u, safety_exit, NULL);
    app_event_loop();
    window_destroy(w);

    if (s_rc != 0) return s_rc;
    /* Linear @ 50%: ~32768 (allow small tick jitter) */
    if (s_lin_mid < 30000 || s_lin_mid > 42000) return 20;
    /* EaseIn @ 50%: cubic ~8192, strictly < 18000 */
    if (s_in_mid <= 0 || s_in_mid >= 18000) return 21;
    /* EaseOut @ 50%: cubic ~57343, strictly > 48000 */
    if (s_out_mid <= 48000 || s_out_mid >= 65535) return 22;
    /* EaseInOut @ 25% (~4096) and @ 75% (~61439) */
    if (s_inout_q1 <= 0 || s_inout_q1 >= 15000) return 23;
    if (s_inout_q3 <= 50000 || s_inout_q3 >= 65535) return 24;
    /* Custom curve saw both undershoot (< 0) and overshoot (> 65535) and finished at 65535 */
    if (s_custom_min != -5000) return 25;
    if (s_custom_max != 75000) return 26;
    if (s_custom_last != ANIMATION_NORMALIZED_MAX) return 27;
    return 0;
}
"""
        summary, _frames = _run_watchapp(c_body, app_name="AnimCurves")
        self.assertEqual(summary.returncode, 0, summary.stderr)
        self.assertIn("App exited cleanly (rc=0,", summary.stderr)
        self.assertNotIn("(stub)", summary.stderr)

    def test_delay_play_count_infinite_reverse_and_elapsed_seeking(self) -> None:
        """Delay (negative elapsed), play_count=3, infinite play_count, reverse playback, forward-only seek, reschedule."""
        c_body = r"""
static int s_rc = 0;

/* 1. Delayed + play_count=3 animation */
static bool s_delay_started = false;
static int s_delay_wraps = 0;
static int32_t s_delay_prev_p = -1;
static bool s_delay_finished = false;
static Animation *s_delayed = NULL;

static void delay_started(Animation *a, void *ctx) { (void)a; (void)ctx; s_delay_started = true; }
static void delay_upd(Animation *a, const AnimationProgress p) {
    (void)a;
    if (s_delay_prev_p >= 0 && p < s_delay_prev_p) {
        s_delay_wraps++;
    }
    s_delay_prev_p = p;
}
static void delay_stop(Animation *a, bool fin, void *ctx) {
    (void)a; (void)ctx;
    s_delay_finished = fin;
}
static const AnimationImplementation s_delay_impl = { .update = delay_upd };

/* 2. Infinite repeat animation */
static int s_inf_updates = 0;
static bool s_inf_stopped = false;
static bool s_inf_finished = true;
static Animation *s_inf = NULL;

static void inf_upd(Animation *a, const AnimationProgress p) { (void)a; (void)p; s_inf_updates++; }
static void inf_stop(Animation *a, bool fin, void *ctx) { (void)a; (void)ctx; s_inf_stopped = true; s_inf_finished = fin; }
static const AnimationImplementation s_inf_impl = { .update = inf_upd };

/* 3. Reverse animation */
static int32_t s_rev_first = -1;
static int32_t s_rev_last = -1;
static bool s_rev_finished = false;

static void rev_upd(Animation *a, const AnimationProgress p) {
    (void)a;
    if (s_rev_first < 0) s_rev_first = p;
    s_rev_last = p;
}
static void rev_stop(Animation *a, bool fin, void *ctx) { (void)a; (void)ctx; s_rev_finished = fin; }
static const AnimationImplementation s_rev_impl = { .update = rev_upd };

/* 4. Reschedule check */
static int s_resched_setup = 0;
static int s_resched_td = 0;
static int s_resched_stop_unfin = 0;
static void r_setup(Animation *a) { (void)a; s_resched_setup++; }
static void r_upd(Animation *a, const AnimationProgress p) { (void)a; (void)p; }
static void r_td(Animation *a) { (void)a; s_resched_td++; }
static void r_stop(Animation *a, bool fin, void *ctx) { (void)a; (void)ctx; if (!fin) s_resched_stop_unfin++; }
static const AnimationImplementation s_resched_impl = { .setup = r_setup, .update = r_upd, .teardown = r_td };

static void check_during_delay(void *data) {
    (void)data;
    int32_t el = 0;
    if (!animation_get_elapsed(s_delayed, &el)) { s_rc = 30; return; }
    if (el >= 0) { s_rc = 31; return; }
    if (s_delay_started) { s_rc = 32; return; }
}

static void check_final(void *data) {
    (void)data;
    /* Infinite animation must still be scheduled after 380 ms (each play is 40 ms) */
    if (!animation_is_scheduled(s_inf)) s_rc = 40;
    if (s_inf_updates < 5) s_rc = 41;
    animation_unschedule(s_inf);
    if (!s_inf_stopped || s_inf_finished != false) s_rc = 42;
    animation_destroy(s_inf);

    /* Delayed 3x animation (delay=80 + 3*60 = 260ms) must be done & auto-destroyed */
    if (!s_delay_started || !s_delay_finished) s_rc = 43;
    if (animation_is_scheduled(s_delayed)) s_rc = 44;
    if (s_delay_wraps < 1) s_rc = 45;

    /* Reverse animation (dur=120ms) started near 65535 and finished at exact 0 */
    if (!s_rev_finished) s_rc = 46;
    if (s_rev_first < 40000) s_rc = 47;
    if (s_rev_last != 0) s_rc = 48;

    window_stack_pop(false);
}

int main(void) {
    Window *w = window_create();
    window_stack_push(w, false);

    /* Delayed + play_count=3 */
    s_delayed = animation_create();
    animation_set_delay(s_delayed, 80u);
    animation_set_duration(s_delayed, 60u);
    animation_set_play_count(s_delayed, 3u);
    animation_set_curve(s_delayed, AnimationCurveLinear);
    animation_set_implementation(s_delayed, &s_delay_impl);
    AnimationHandlers dh = { .started = delay_started, .stopped = delay_stop };
    animation_set_handlers(s_delayed, dh, NULL);
    if (animation_get_delay(s_delayed) != 80u) return 1;
    if (animation_get_play_count(s_delayed) != 3u) return 2;
    if (animation_get_duration(s_delayed, false, false) != 60u) return 3;
    if (animation_get_duration(s_delayed, true, false) != 140u) return 4;
    if (animation_get_duration(s_delayed, false, true) != 180u) return 5;
    if (animation_get_duration(s_delayed, true, true) != 260u) return 6;
    /* Unscheduled get_elapsed / set_elapsed must fail */
    int32_t el = 0;
    if (animation_get_elapsed(s_delayed, &el)) return 7;
    if (animation_set_elapsed(s_delayed, 10u)) return 8;
    animation_schedule(s_delayed);

    /* Infinite play_count */
    s_inf = animation_create();
    animation_set_duration(s_inf, 40u);
    animation_set_play_count(s_inf, ANIMATION_PLAY_COUNT_INFINITE);
    animation_set_implementation(s_inf, &s_inf_impl);
    AnimationHandlers ih = { .stopped = inf_stop };
    animation_set_handlers(s_inf, ih, NULL);
    if (animation_get_play_count(s_inf) != ANIMATION_PLAY_COUNT_INFINITE) return 9;
    if (animation_get_duration(s_inf, false, true) != ANIMATION_DURATION_INFINITE) return 10;
    if (animation_get_duration(s_inf, true, true) != ANIMATION_DURATION_INFINITE) return 11;
    animation_schedule(s_inf);

    /* Reverse playback */
    Animation *rev = animation_create();
    animation_set_duration(rev, 120u);
    animation_set_curve(rev, AnimationCurveLinear);
    animation_set_reverse(rev, true);
    if (!animation_get_reverse(rev)) return 12;
    animation_set_implementation(rev, &s_rev_impl);
    AnimationHandlers rh = { .stopped = rev_stop };
    animation_set_handlers(rev, rh, NULL);
    animation_schedule(rev);

    /* Seek validation & reschedule semantics */
    Animation *sk = animation_create();
    animation_set_duration(sk, 200u);
    animation_set_implementation(sk, &s_resched_impl);
    AnimationHandlers skh = { .stopped = r_stop };
    animation_set_handlers(sk, skh, NULL);
    animation_schedule(sk);
    if (!animation_set_elapsed(sk, 100u)) return 13;
    /* Backward seek must fail */
    if (animation_set_elapsed(sk, 50u)) return 14;
    /* Beyond duration seek must fail */
    if (animation_set_elapsed(sk, 250u)) return 15;
    /* Reschedule already-scheduled animation triggers teardown + stopped(false) + setup */
    if (!animation_schedule(sk)) return 16;
    if (s_resched_setup != 2 || s_resched_td != 1 || s_resched_stop_unfin != 1) return 17;
    animation_destroy(sk);

    app_timer_register(25u, check_during_delay, NULL);
    app_timer_register(420u, check_final, NULL);
    app_event_loop();
    window_destroy(w);
    return s_rc;
}
"""
        summary, _frames = _run_watchapp(c_body, app_name="AnimTimingControls")
        self.assertEqual(summary.returncode, 0, summary.stderr)
        self.assertIn("App exited cleanly (rc=0,", summary.stderr)
        self.assertNotIn("(stub)", summary.stderr)

    def test_property_animation_layer_frame_and_bounds_origin_framebuffer(self) -> None:
        """Layer frame and bounds origin PropertyAnimations update rendered framebuffer pixels accurately."""
        c_body = r"""
static int s_rc = 0;
static Layer *s_box = NULL;
static Layer *s_clip = NULL;
static int s_done = 0;

static void draw_red(Layer *layer, GContext *ctx) {
    GRect b = layer_get_bounds(layer);
    graphics_context_set_fill_color(ctx, (GColor8){ .argb = 0xF0u });
    graphics_fill_rect(ctx, b, 0u, 0u);
}

static void draw_green(Layer *layer, GContext *ctx) {
    (void)layer;
    graphics_context_set_fill_color(ctx, (GColor8){ .argb = 0xCCu });
    graphics_fill_rect(ctx, (GRect){{0, 0}, {30, 30}}, 0u, 0u);
}

static void exit_after_render(void *data) {
    (void)data;
    window_stack_pop(false);
}

static void on_anim_done(Animation *a, bool fin, void *ctx) {
    (void)a; (void)ctx;
    if (!fin) s_rc = 50;
    s_done++;
    if (s_done == 2) {
        /* Verify final layer geometry */
        GRect f = layer_get_frame(s_box);
        if (f.origin.x != 120 || f.origin.y != 20 || f.size.w != 20 || f.size.h != 20) s_rc = 51;
        GRect cb = layer_get_bounds(s_clip);
        if (cb.origin.x != 20 || cb.origin.y != 10) s_rc = 52;
        /* Allow one more event loop iteration to flush final dirty frame before popping */
        app_timer_register(40u, exit_after_render, NULL);
    }
}

static void safety_exit(void *data) { (void)data; s_rc = 99; window_stack_pop(false); }

int main(void) {
    Window *w = window_create();
    window_set_background_color(w, (GColor8){ .argb = 0xC0u });
    window_stack_push(w, false);
    Layer *root = window_get_root_layer(w);

    /* Red box starting at (10, 20, 20, 20), animated to (120, 20, 20, 20) with NULL from_frame */
    s_box = layer_create((GRect){{10, 20}, {20, 20}});
    layer_set_update_proc(s_box, draw_red);
    layer_add_child(root, s_box);

    GRect to_frame = {{120, 20}, {20, 20}};
    PropertyAnimation *pa_frame = property_animation_create_layer_frame(s_box, NULL, &to_frame);
    if (pa_frame == NULL) return 1;

    /* Check property_animation_subject / from / to accessors */
    void *subj = NULL;
    if (!property_animation_subject(pa_frame, &subj, false) || subj != s_box) return 2;
    GRect got_from = {{0, 0}, {0, 0}};
    GRect got_to = {{0, 0}, {0, 0}};
    if (!property_animation_from(pa_frame, &got_from, sizeof(GRect), false)) return 3;
    if (!property_animation_to(pa_frame, &got_to, sizeof(GRect), false)) return 4;
    if (got_from.origin.x != 10 || got_from.origin.y != 20) return 5;
    if (got_to.origin.x != 120 || got_to.origin.y != 20) return 6;

    /* Exercise property_animation_destroy on a throwaway PropertyAnimation */
    PropertyAnimation *tmp_pa = property_animation_create_layer_frame(s_box, &got_from, &got_to);
    if (tmp_pa == NULL) return 7;
    void *other_subj = root;
    if (!property_animation_subject(tmp_pa, &other_subj, true)) return 8;
    if (!property_animation_from(tmp_pa, &got_to, sizeof(GRect), true)) return 9;
    if (!property_animation_to(tmp_pa, &got_from, sizeof(GRect), true)) return 10;
    property_animation_destroy(tmp_pa);
    if (property_animation_get_animation(tmp_pa) != NULL) return 11;

    Animation *af = property_animation_get_animation(pa_frame);
    animation_set_duration(af, 120u);
    animation_set_curve(af, AnimationCurveLinear);
    AnimationHandlers h = { .stopped = on_anim_done };
    animation_set_handlers(af, h, NULL);
    animation_schedule(af);

    /* Bounds origin animation on clipped layer at (20, 80, 60, 60): origin (0,0) -> (20,10) */
    s_clip = layer_create((GRect){{20, 80}, {60, 60}});
    layer_set_update_proc(s_clip, draw_green);
    layer_add_child(root, s_clip);

    GPoint to_origin = {20, 10};
    PropertyAnimation *pa_bounds = property_animation_create_bounds_origin(s_clip, NULL, &to_origin);
    if (pa_bounds == NULL) return 12;
    Animation *ab = property_animation_get_animation(pa_bounds);
    animation_set_duration(ab, 120u);
    animation_set_curve(ab, AnimationCurveLinear);
    animation_set_handlers(ab, h, NULL);
    animation_schedule(ab);

    app_timer_register(1500u, safety_exit, NULL);
    app_event_loop();
    layer_destroy(s_box);
    layer_destroy(s_clip);
    window_destroy(w);
    return s_rc;
}
"""
        summary, frames = _run_watchapp(c_body, app_name="AnimPropLayerFB")
        self.assertEqual(summary.returncode, 0, summary.stderr)
        self.assertIn("App exited cleanly (rc=0,", summary.stderr)
        self.assertNotIn("(stub)", summary.stderr)
        self.assertGreaterEqual(len(frames), 3)

        # Chalk offset is (+38, +38).
        first_fb = frames[0]
        last_fb = frames[-1]
        # Initially red box is at (10..29, 20..39) -> center (20, 30) is red, destination (130, 30) is black.
        self.assertEqual(tuple(int(v) for v in first_fb[38 + 30, 38 + 20]), (255, 0, 0))
        self.assertEqual(tuple(int(v) for v in first_fb[38 + 30, 38 + 130]), (0, 0, 0))
        # Finally red box moved to (120..139, 20..39) -> (20, 30) is black, (130, 30) is red!
        self.assertEqual(tuple(int(v) for v in last_fb[38 + 30, 38 + 20]), (0, 0, 0))
        self.assertEqual(tuple(int(v) for v in last_fb[38 + 30, 38 + 130]), (255, 0, 0))

        # Bounds origin moved from (0,0) to (20,10) inside s_clip at (20,80):
        # Initially green 30x30 at local (0,0) covers screen (25, 85); after bounds.origin=(20,10) it covers (45, 95) and (25, 85) is black!
        self.assertEqual(tuple(int(v) for v in first_fb[38 + 85, 38 + 25]), (0, 255, 0))
        self.assertEqual(tuple(int(v) for v in last_fb[38 + 85, 38 + 25]), (0, 0, 0))
        self.assertEqual(tuple(int(v) for v in last_fb[38 + 95, 38 + 45]), (0, 255, 0))

    def test_property_animation_typed_updaters_via_libpebble_stubs(self) -> None:
        """All 5 stock updaters (int16, uint32, GPoint, GRect, GColor8) work via libpebble.a stubs + custom getters."""
        c_body = r"""
static int s_rc = 0;
static int s_done = 0;

typedef struct {
    int16_t i16;
    uint32_t u32;
    GPoint pt;
    GRect rect;
    GColor8 color;
    int color_mid_seen;
    int i16_getter_calls;
    int u32_getter_calls;
    int pt_getter_calls;
    int rect_getter_calls;
    int color_getter_calls;
} Subject;

static Subject s_sub = {
    .i16 = -100,
    .u32 = 500000u,
    .pt = { -20, 40 },
    .rect = { { 5, 10 }, { 20, 30 } },
    .color = { .argb = 0xC0u }, /* Black (a=3, r=0, g=0, b=0) */
};

static void set_i16(void *s, int16_t v) { ((Subject *)s)->i16 = v; }
static int16_t get_i16(void *s) { ((Subject *)s)->i16_getter_calls++; return ((Subject *)s)->i16; }

static void set_u32(void *s, uint32_t v) { ((Subject *)s)->u32 = v; }
static uint32_t get_u32(void *s) { ((Subject *)s)->u32_getter_calls++; return ((Subject *)s)->u32; }

static void set_pt(void *s, GPoint v) { ((Subject *)s)->pt = v; }
static GPoint get_pt(void *s) { ((Subject *)s)->pt_getter_calls++; return ((Subject *)s)->pt; }

static void set_rect(void *s, GRect v) { ((Subject *)s)->rect = v; }
static GRect get_rect(void *s) { ((Subject *)s)->rect_getter_calls++; return ((Subject *)s)->rect; }

static void set_color(void *s, GColor8 v) {
    Subject *sub = (Subject *)s;
    sub->color = v;
    if (v.argb == 0xD5u || v.argb == 0xEAu) {
        sub->color_mid_seen = 1;
    }
}
static GColor8 get_color(void *s) { ((Subject *)s)->color_getter_calls++; return ((Subject *)s)->color; }

static const PropertyAnimationImplementation impl_i16 = {
    .base = { .update = (AnimationUpdateImplementation)property_animation_update_int16 },
    .accessors = { .setter = { .int16 = set_i16 }, .getter = { .int16 = get_i16 } },
};
static const PropertyAnimationImplementation impl_u32 = {
    .base = { .update = (AnimationUpdateImplementation)property_animation_update_uint32 },
    .accessors = { .setter = { .uint32 = set_u32 }, .getter = { .uint32 = get_u32 } },
};
static const PropertyAnimationImplementation impl_pt = {
    .base = { .update = (AnimationUpdateImplementation)property_animation_update_gpoint },
    .accessors = { .setter = { .gpoint = set_pt }, .getter = { .gpoint = get_pt } },
};
static const PropertyAnimationImplementation impl_rect = {
    .base = { .update = (AnimationUpdateImplementation)property_animation_update_grect },
    .accessors = { .setter = { .grect = set_rect }, .getter = { .grect = get_rect } },
};
static const PropertyAnimationImplementation impl_color = {
    .base = { .update = (AnimationUpdateImplementation)property_animation_update_gcolor8 },
    .accessors = { .setter = { .gcolor8 = set_color }, .getter = { .gcolor8 = get_color } },
};

static void on_stop(Animation *a, bool fin, void *ctx) {
    (void)a; (void)ctx;
    if (!fin) s_rc = 60;
    s_done++;
    if (s_done == 5) {
        window_stack_pop(false);
    }
}

static void safety_exit(void *data) { (void)data; s_rc = 99; window_stack_pop(false); }

int main(void) {
    Window *w = window_create();
    window_stack_push(w, false);

    AnimationHandlers h = { .stopped = on_stop };

    /* 1. int16: NULL from -> getter (-100) to +200 */
    int16_t to_i16 = 200;
    PropertyAnimation *p1 = property_animation_create(&impl_i16, &s_sub, NULL, &to_i16);
    if (p1 == NULL) return 1;
    Animation *a1 = property_animation_get_animation(p1);
    animation_set_duration(a1, 100u);
    animation_set_curve(a1, AnimationCurveLinear);
    animation_set_handlers(a1, h, NULL);
    animation_schedule(a1);

    /* 2. uint32: explicit from (100000) to NULL to -> getter (500000) */
    uint32_t from_u32 = 100000u;
    PropertyAnimation *p2 = property_animation_create(&impl_u32, &s_sub, &from_u32, NULL);
    if (p2 == NULL) return 2;
    Animation *a2 = property_animation_get_animation(p2);
    animation_set_duration(a2, 100u);
    animation_set_curve(a2, AnimationCurveLinear);
    animation_set_handlers(a2, h, NULL);
    animation_schedule(a2);

    /* 3. GPoint: NULL from -> getter (-20, 40) to (80, -10) */
    GPoint to_pt = { 80, -10 };
    PropertyAnimation *p3 = property_animation_create(&impl_pt, &s_sub, NULL, &to_pt);
    if (p3 == NULL) return 3;
    Animation *a3 = property_animation_get_animation(p3);
    animation_set_duration(a3, 100u);
    animation_set_curve(a3, AnimationCurveLinear);
    animation_set_handlers(a3, h, NULL);
    animation_schedule(a3);

    /* 4. GRect: NULL from -> getter ((5,10),(20,30)) to ((50,60),(80,90)) */
    GRect to_rect = { { 50, 60 }, { 80, 90 } };
    PropertyAnimation *p4 = property_animation_create(&impl_rect, &s_sub, NULL, &to_rect);
    if (p4 == NULL) return 4;
    Animation *a4 = property_animation_get_animation(p4);
    animation_set_duration(a4, 100u);
    animation_set_curve(a4, AnimationCurveLinear);
    animation_set_handlers(a4, h, NULL);
    animation_schedule(a4);

    /* 5. GColor8: NULL from -> getter (0xC0 Black) to 0xFF White */
    GColor8 to_col = { .argb = 0xFFu };
    PropertyAnimation *p5 = property_animation_create(&impl_color, &s_sub, NULL, &to_col);
    if (p5 == NULL) return 5;
    Animation *a5 = property_animation_get_animation(p5);
    animation_set_duration(a5, 140u);
    animation_set_curve(a5, AnimationCurveLinear);
    animation_set_handlers(a5, h, NULL);
    animation_schedule(a5);

    app_timer_register(1500u, safety_exit, NULL);
    app_event_loop();
    window_destroy(w);

    if (s_rc != 0) return s_rc;
    if (s_sub.i16_getter_calls != 1 || s_sub.i16 != 200) return 20;
    if (s_sub.u32_getter_calls != 1 || s_sub.u32 != 500000u) return 21;
    if (s_sub.pt_getter_calls != 1 || s_sub.pt.x != 80 || s_sub.pt.y != -10) return 22;
    if (s_sub.rect_getter_calls != 1 ||
        s_sub.rect.origin.x != 50 || s_sub.rect.origin.y != 60 ||
        s_sub.rect.size.w != 80 || s_sub.rect.size.h != 90) return 23;
    if (s_sub.color_getter_calls != 1 || s_sub.color.argb != 0xFFu || !s_sub.color_mid_seen) return 24;
    return 0;
}
"""
        summary, _frames = _run_watchapp(c_body, app_name="AnimPropTypedStubs")
        self.assertEqual(summary.returncode, 0, summary.stderr)
        self.assertIn("App exited cleanly (rc=0,", summary.stderr)
        self.assertNotIn("(stub)", summary.stderr)

    def test_sequence_and_spawn_composites_variadic_and_array(self) -> None:
        """Sequence and Spawn (variadic 2-arg/3-arg + _from_array), nested Spawn-in-Sequence, repeat, reverse, early unschedule."""
        c_body = r"""
static int s_rc = 0;
static int s_seq_log[16];
static int s_seq_log_len = 0;

static void log_event(int ev) {
    if (s_seq_log_len < 16) {
        s_seq_log[s_seq_log_len++] = ev;
    }
}

static void noop_upd(Animation *a, const AnimationProgress p) { (void)a; (void)p; }
static const AnimationImplementation s_noop_impl = { .update = noop_upd };

static void on_child_start(Animation *a, void *ctx) { (void)a; log_event((int)(intptr_t)ctx); }
static void on_child_stop(Animation *a, bool fin, void *ctx) {
    (void)a;
    int id = (int)(intptr_t)ctx;
    log_event(fin ? (id * 10) : -(id * 10));
}

static bool s_nested_done = false;
static bool s_spawn_arr_done = false;
static int s_abort_child_stops = 0;
static bool s_abort_child_fin = true;
static Animation *s_to_abort = NULL;
static Animation *s_seq_owned_a = NULL;

static void on_abort_child_stop(Animation *a, bool fin, void *ctx) {
    (void)a; (void)ctx;
    s_abort_child_stops++;
    s_abort_child_fin = fin;
}

static void on_nested_stop(Animation *a, bool fin, void *ctx) {
    (void)a; (void)ctx;
    if (!fin) s_rc = 70;
    s_nested_done = true;
    if (s_nested_done && s_spawn_arr_done) {
        window_stack_pop(false);
    }
}

static void on_spawn_arr_stop(Animation *a, bool fin, void *ctx) {
    (void)a; (void)ctx;
    if (!fin) s_rc = 71;
    s_spawn_arr_done = true;
    if (s_nested_done && s_spawn_arr_done) {
        window_stack_pop(false);
    }
}

static void do_abort(void *data) {
    (void)data;
    if (!animation_unschedule(s_to_abort)) s_rc = 80;
    animation_destroy(s_to_abort);
}

static void safety_exit(void *data) { (void)data; s_rc = 99; window_stack_pop(false); }

static Animation *make_child(uint32_t dur_ms, int tag) {
    Animation *a = animation_create();
    animation_set_duration(a, dur_ms);
    animation_set_implementation(a, &s_noop_impl);
    AnimationHandlers h = { .started = on_child_start, .stopped = on_child_stop };
    animation_set_handlers(a, h, (void *)(intptr_t)tag);
    return a;
}

int main(void) {
    Window *w = window_create();
    window_stack_push(w, false);

    /* 1. Nested composite: Sequence(child1(50ms), Spawn(child2(40ms), child3(80ms)), child4(40ms)) via 3-arg variadic */
    Animation *c1 = make_child(50u, 1);
    Animation *c2 = make_child(40u, 2);
    Animation *c3 = make_child(80u, 3);
    Animation *c4 = make_child(40u, 4);
    s_seq_owned_a = c1;

    /* 2-arg spawn (c == NULL) */
    Animation *sp = animation_spawn_create(c2, c3, NULL);
    if (sp == NULL) return 1;
    if (animation_get_duration(sp, true, true) != 80u) return 2;

    /* Child immutability once owned by Spawn */
    if (animation_set_duration(c2, 999u)) return 3;
    if (animation_schedule(c2)) return 4;
    if (animation_destroy(c2)) return 5;

    /* 3-arg variadic sequence (c1 -> sp -> c4) */
    Animation *seq = animation_sequence_create(c1, sp, c4, NULL);
    if (seq == NULL) return 6;
    if (animation_get_duration(seq, true, true) != 170u) return 7;
    /* Sequence rejects set_duration / set_curve */
    if (animation_set_duration(seq, 500u)) return 8;
    if (animation_set_curve(seq, AnimationCurveLinear)) return 9;

    AnimationHandlers nh = { .stopped = on_nested_stop };
    animation_set_handlers(seq, nh, NULL);
    if (!animation_schedule(seq)) return 10;

    /* 2. _from_array variants: sequence_create_from_array + spawn_create_from_array */
    Animation *sa1 = animation_create(); animation_set_duration(sa1, 40u); animation_set_implementation(sa1, &s_noop_impl);
    Animation *sa2 = animation_create(); animation_set_duration(sa2, 40u); animation_set_implementation(sa2, &s_noop_impl);
    Animation *seq_arr_items[2] = { sa1, sa2 };
    Animation *seq_arr = animation_sequence_create_from_array(seq_arr_items, 2u);
    if (seq_arr == NULL || animation_get_duration(seq_arr, true, true) != 80u) return 11;

    Animation *sb1 = animation_create(); animation_set_duration(sb1, 120u); animation_set_implementation(sb1, &s_noop_impl);
    Animation *spawn_arr_items[2] = { seq_arr, sb1 };
    Animation *spawn_arr = animation_spawn_create_from_array(spawn_arr_items, 2u);
    if (spawn_arr == NULL || animation_get_duration(spawn_arr, true, true) != 120u) return 12;
    AnimationHandlers sh = { .stopped = on_spawn_arr_stop };
    animation_set_handlers(spawn_arr, sh, NULL);
    if (!animation_schedule(spawn_arr)) return 13;

    /* 3. Early unschedule of a running Spawn aborts its active children with finished=false */
    Animation *ab1 = animation_create(); animation_set_duration(ab1, 1000u); animation_set_implementation(ab1, &s_noop_impl);
    Animation *ab2 = animation_create(); animation_set_duration(ab2, 1000u); animation_set_implementation(ab2, &s_noop_impl);
    AnimationHandlers abh = { .stopped = on_abort_child_stop };
    animation_set_handlers(ab1, abh, NULL);
    animation_set_handlers(ab2, abh, NULL);
    s_to_abort = animation_spawn_create(ab1, ab2, NULL);
    if (s_to_abort == NULL) return 14;
    animation_schedule(s_to_abort);
    app_timer_register(50u, do_abort, NULL);

    app_timer_register(1500u, safety_exit, NULL);
    app_event_loop();
    window_destroy(w);

    if (s_rc != 0) return s_rc;
    /* Verify strict sequence ordering:
     * c1 starts (1) and finishes (10) BEFORE c2(2)/c3(3) start;
     * c2 finishes (20) and c3 finishes (30) BEFORE c4 starts (4) and finishes (40)!
     */
    if (s_seq_log_len != 8) return 20;
    if (s_seq_log[0] != 1 || s_seq_log[1] != 10) return 21;
    if (s_seq_log[6] != 4 || s_seq_log[7] != 40) return 22;
    /* In middle indices 2..5: 2 & 3 both start before 3 finishes, and 20 appears before 30 */
    int pos2 = -1, pos3 = -1, pos20 = -1, pos30 = -1;
    for (int i = 2; i < 6; ++i) {
        if (s_seq_log[i] == 2) pos2 = i;
        if (s_seq_log[i] == 3) pos3 = i;
        if (s_seq_log[i] == 20) pos20 = i;
        if (s_seq_log[i] == 30) pos30 = i;
    }
    if (pos2 < 0 || pos3 < 0 || pos20 < 0 || pos30 < 0) return 23;
    if (pos2 >= pos20 || pos3 >= pos30 || pos20 >= pos30) return 24;

    /* Owned child was auto-destroyed with its parent sequence */
    if (animation_get_duration(s_seq_owned_a, true, true) != 0u) return 25;

    /* Early abort stopped both running children with finished=false */
    if (s_abort_child_stops != 2 || s_abort_child_fin != false) return 26;
    return 0;
}
"""
        summary, _frames = _run_watchapp(c_body, app_name="AnimComposites")
        self.assertEqual(summary.returncode, 0, summary.stderr)
        self.assertIn("App exited cleanly (rc=0,", summary.stderr)
        self.assertNotIn("(stub)", summary.stderr)

    def test_animation_clone_basic_property_and_composite(self) -> None:
        """animation_clone deep-copies basic, PropertyAnimation, and Sequence/Spawn as mutable independent handles."""
        c_body = r"""
static int s_rc = 0;
static int16_t s_val_orig = 0;
static int16_t s_val_clone = 0;
static int s_seq_runs = 0;
static int s_done = 0;

static void set_i16(void *s, int16_t v) { *(int16_t *)s = v; }
static int16_t get_i16(void *s) { return *(int16_t *)s; }

static const PropertyAnimationImplementation s_i16_impl = {
    .base = { .update = (AnimationUpdateImplementation)property_animation_update_int16 },
    .accessors = { .setter = { .int16 = set_i16 }, .getter = { .int16 = get_i16 } },
};

static void seq_upd(Animation *a, const AnimationProgress p) {
    (void)a;
    if (p == ANIMATION_NORMALIZED_MAX) {
        s_seq_runs++;
    }
}
static const AnimationImplementation s_seq_impl = { .update = seq_upd };

static void on_done(Animation *a, bool fin, void *ctx) {
    (void)a; (void)ctx;
    if (!fin) s_rc = 60;
    s_done++;
    if (s_done == 4) {
        window_stack_pop(false);
    }
}

static void safety_exit(void *data) { (void)data; s_rc = 99; window_stack_pop(false); }

int main(void) {
    Window *w = window_create();
    window_stack_push(w, false);

    AnimationHandlers h = { .stopped = on_done };

    /* 1. Clone a scheduled (immutable) PropertyAnimation, mutate clone's subject & to-value */
    int16_t from_v = 10;
    int16_t to_orig = 100;
    int16_t to_clone = 500;
    PropertyAnimation *pa_orig = property_animation_create(&s_i16_impl, &s_val_orig, &from_v, &to_orig);
    Animation *a_orig = property_animation_get_animation(pa_orig);
    animation_set_duration(a_orig, 80u);
    animation_set_curve(a_orig, AnimationCurveLinear);
    animation_set_handlers(a_orig, h, NULL);
    animation_schedule(a_orig); /* a_orig is now immutable */

    PropertyAnimation *pa_clone = (PropertyAnimation *)animation_clone(a_orig);
    if (pa_clone == NULL || pa_clone == pa_orig) return 1;
    Animation *a_clone = property_animation_get_animation(pa_clone);
    if (animation_is_scheduled(a_clone)) return 2;
    /* Clone must be mutable even though source was scheduled! */
    void *clone_subj = &s_val_clone;
    if (!property_animation_subject(pa_clone, &clone_subj, true)) return 3;
    if (!property_animation_to(pa_clone, &to_clone, sizeof(int16_t), true)) return 4;
    if (!animation_set_duration(a_clone, 90u)) return 5;
    animation_schedule(a_clone);

    /* 2. Deep-clone a Sequence composite */
    Animation *c1 = animation_create(); animation_set_duration(c1, 40u); animation_set_implementation(c1, &s_seq_impl);
    Animation *c2 = animation_create(); animation_set_duration(c2, 40u); animation_set_implementation(c2, &s_seq_impl);
    Animation *seq1 = animation_sequence_create(c1, c2, NULL);
    animation_set_handlers(seq1, h, NULL);

    Animation *seq2 = animation_clone(seq1);
    if (seq2 == NULL || seq2 == seq1) return 6;
    if (animation_get_duration(seq2, true, true) != 80u) return 7;
    if (!animation_set_delay(seq2, 20u)) return 8;
    animation_schedule(seq1);
    animation_schedule(seq2);

    app_timer_register(1500u, safety_exit, NULL);
    app_event_loop();
    window_destroy(w);

    if (s_rc != 0) return s_rc;
    if (s_val_orig != 100) return 20;
    if (s_val_clone != 500) return 21;
    /* Both sequences (2 children each) completed -> 4 child completions */
    if (s_seq_runs != 4) return 22;
    return 0;
}
"""
        summary, _frames = _run_watchapp(c_body, app_name="AnimClone")
        self.assertEqual(summary.returncode, 0, summary.stderr)
        self.assertIn("App exited cleanly (rc=0,", summary.stderr)
        self.assertNotIn("(stub)", summary.stderr)

    def test_sequence_repeat_and_reverse_playback(self) -> None:
        """Sequence play_count=2 replays children cleanly and reverse=true runs children in reverse order."""
        c_body = r"""
static int s_rc = 0;
static int s_rev_order[4];
static int s_rev_len = 0;
static int s_rep_count = 0;
static int s_done = 0;

static void noop_upd(Animation *a, const AnimationProgress p) { (void)a; (void)p; }
static const AnimationImplementation s_impl = { .update = noop_upd };

static void on_rev_start(Animation *a, void *ctx) {
    (void)a;
    if (s_rev_len < 4) s_rev_order[s_rev_len++] = (int)(intptr_t)ctx;
}

static void on_rep_stop(Animation *a, bool fin, void *ctx) {
    (void)a; (void)ctx;
    if (fin) s_rep_count++;
}

static void on_done(Animation *a, bool fin, void *ctx) {
    (void)a; (void)ctx;
    if (!fin) s_rc = 60;
    s_done++;
    if (s_done == 2) window_stack_pop(false);
}

static void safety_exit(void *data) { (void)data; s_rc = 99; window_stack_pop(false); }

int main(void) {
    Window *w = window_create();
    window_stack_push(w, false);

    AnimationHandlers done_h = { .stopped = on_done };

    /* 1. Reversed Sequence(1, 2, 3) must start children in order 3 -> 2 -> 1 */
    Animation *r1 = animation_create(); animation_set_duration(r1, 40u); animation_set_implementation(r1, &s_impl);
    Animation *r2 = animation_create(); animation_set_duration(r2, 40u); animation_set_implementation(r2, &s_impl);
    Animation *r3 = animation_create(); animation_set_duration(r3, 40u); animation_set_implementation(r3, &s_impl);
    AnimationHandlers rh = { .started = on_rev_start };
    animation_set_handlers(r1, rh, (void *)1);
    animation_set_handlers(r2, rh, (void *)2);
    animation_set_handlers(r3, rh, (void *)3);
    Animation *rev_seq = animation_sequence_create(r1, r2, r3, NULL);
    animation_set_reverse(rev_seq, true);
    animation_set_handlers(rev_seq, done_h, NULL);
    animation_schedule(rev_seq);

    /* 2. Repeating Sequence (play_count=2) replays both children twice */
    Animation *p1 = animation_create(); animation_set_duration(p1, 35u); animation_set_implementation(p1, &s_impl);
    Animation *p2 = animation_create(); animation_set_duration(p2, 35u); animation_set_implementation(p2, &s_impl);
    AnimationHandlers ph = { .stopped = on_rep_stop };
    animation_set_handlers(p1, ph, NULL);
    animation_set_handlers(p2, ph, NULL);
    Animation *rep_seq = animation_sequence_create(p1, p2, NULL);
    animation_set_play_count(rep_seq, 2u);
    if (animation_get_duration(rep_seq, true, true) != 140u) return 1;
    animation_set_handlers(rep_seq, done_h, NULL);
    animation_schedule(rep_seq);

    app_timer_register(1500u, safety_exit, NULL);
    app_event_loop();
    window_destroy(w);

    if (s_rc != 0) return s_rc;
    if (s_rev_len != 3 || s_rev_order[0] != 3 || s_rev_order[1] != 2 || s_rev_order[2] != 1) return 20;
    if (s_rep_count != 4) return 21;
    return 0;
}
"""
        summary, _frames = _run_watchapp(c_body, app_name="AnimSeqRepRev")
        self.assertEqual(summary.returncode, 0, summary.stderr)
        self.assertIn("App exited cleanly (rc=0,", summary.stderr)
        self.assertNotIn("(stub)", summary.stderr)

    def test_generational_aba_reuse_destroy_in_stopped_and_edge_cases(self) -> None:
        """ABA generational protection across >64 handles, destroy+recreate inside stopped(), duration=0, overshoot clamp."""
        c_body = r"""
static int s_rc = 0;
static Animation *s_recreated = NULL;
static bool s_recreated_done = false;
static bool s_zero_dur_done = false;
static uint32_t s_u32_min = UINT32_MAX;
static GColor8 s_col_val = { .argb = 0xC0u };
static int32_t s_custom_prop_seen = 0;

static void noop_upd(Animation *a, const AnimationProgress p) { (void)a; (void)p; }
static const AnimationImplementation s_noop_impl = { .update = noop_upd };

static void on_recreated_stop(Animation *a, bool fin, void *ctx) {
    (void)a; (void)ctx;
    if (!fin) s_rc = 70;
    s_recreated_done = true;
    window_stack_pop(false);
}

static void on_first_stop(Animation *a, bool fin, void *ctx) {
    (void)ctx;
    if (!fin) s_rc = 71;
    /* Explicitly destroy self inside stopped(), then immediately allocate a new animation
     * which reuses the freed slot with incremented generation! Auto-destroy after stopped()
     * must NOT destroy the new animation! */
    if (!animation_destroy(a)) s_rc = 72;
    s_recreated = animation_create();
    if (s_recreated == NULL || s_recreated == a) s_rc = 73;
    animation_set_duration(s_recreated, 60u);
    animation_set_implementation(s_recreated, &s_noop_impl);
    AnimationHandlers h = { .stopped = on_recreated_stop };
    animation_set_handlers(s_recreated, h, NULL);
    if (!animation_schedule(s_recreated)) s_rc = 74;
    /* Old handle 'a' MUST remain stale even though its slot was reused by s_recreated */
    if (animation_is_scheduled(a)) s_rc = 75;
    if (animation_destroy(a)) s_rc = 76;
    if (!animation_is_scheduled(s_recreated)) s_rc = 77;
}

static void on_zero_stop(Animation *a, bool fin, void *ctx) {
    (void)a; (void)ctx;
    if (!fin) s_rc = 78;
    s_zero_dur_done = true;
}

static AnimationProgress extreme_curve(AnimationProgress t) {
    if (t == ANIMATION_NORMALIZED_MAX) return ANIMATION_NORMALIZED_MAX;
    return (t < 32768) ? -100000 : 200000;
}

static void set_u32(void *s, uint32_t v) { (void)s; if (v < s_u32_min) s_u32_min = v; }
static void set_col(void *s, GColor8 v) { (void)s; s_col_val = v; }

static const PropertyAnimationImplementation impl_u32 = {
    .base = { .update = (AnimationUpdateImplementation)property_animation_update_uint32 },
    .accessors = { .setter = { .uint32 = set_u32 } },
};
static const PropertyAnimationImplementation impl_col = {
    .base = { .update = (AnimationUpdateImplementation)property_animation_update_gcolor8 },
    .accessors = { .setter = { .gcolor8 = set_col } },
};

static void custom_prop_update(Animation *a, const AnimationProgress p) {
    int16_t f = 0, t = 0;
    void *subj = NULL;
    property_animation_from((PropertyAnimation *)a, &f, sizeof(f), false);
    property_animation_to((PropertyAnimation *)a, &t, sizeof(t), false);
    property_animation_subject((PropertyAnimation *)a, &subj, false);
    if (subj == &s_custom_prop_seen && f == 12 && t == 34 && p == ANIMATION_NORMALIZED_MAX) {
        s_custom_prop_seen = 1;
    }
}
static const PropertyAnimationImplementation impl_custom_prop = {
    .base = { .update = custom_prop_update },
};

static void safety_exit(void *data) { (void)data; s_rc = 99; window_stack_pop(false); }

int main(void) {
    Window *w = window_create();
    window_stack_push(w, false);

    /* 1. ABA protection across > 64 sequential allocations + 64-slot pool exhaustion check */
    Animation *pool[64];
    for (int i = 0; i < 64; ++i) {
        pool[i] = animation_create();
        if (pool[i] == NULL) return 1;
    }
    /* 65th simultaneous allocation returns NULL cleanly */
    if (animation_create() != NULL) return 2;
    Animation *old_zero = pool[0];
    for (int i = 0; i < 64; ++i) {
        if (!animation_destroy(pool[i])) return 3;
    }
    Animation *reused = animation_create();
    if (reused == NULL || reused == old_zero) return 4;
    if (animation_destroy(old_zero)) return 5; /* Stale handle cannot kill reused slot! */
    if (!animation_destroy(reused)) return 6;

    /* 2. Duration 0 completes immediately */
    Animation *z = animation_create();
    animation_set_duration(z, 0u);
    animation_set_implementation(z, &s_noop_impl);
    AnimationHandlers zh = { .stopped = on_zero_stop };
    animation_set_handlers(z, zh, NULL);
    animation_schedule(z);

    /* 3. Overshoot/undershoot clamping on uint32 and GColor8 */
    uint32_t uf = 10u, ut = 20u;
    PropertyAnimation *pu = property_animation_create(&impl_u32, NULL, &uf, &ut);
    Animation *au = property_animation_get_animation(pu);
    animation_set_duration(au, 80u);
    animation_set_custom_curve(au, extreme_curve);
    animation_schedule(au);

    GColor8 cf = { .argb = 0xC0u }, ct = { .argb = 0xFFu };
    PropertyAnimation *pc = property_animation_create(&impl_col, NULL, &cf, &ct);
    Animation *ac = property_animation_get_animation(pc);
    animation_set_duration(ac, 80u);
    animation_set_custom_curve(ac, extreme_curve);
    animation_schedule(ac);

    /* 4. Custom PropertyAnimation update callback */
    int16_t kfrom = 12, kto = 34;
    PropertyAnimation *pcp = property_animation_create(&impl_custom_prop, &s_custom_prop_seen, &kfrom, &kto);
    Animation *acp = property_animation_get_animation(pcp);
    animation_set_duration(acp, 40u);
    animation_schedule(acp);

    /* 5. Destroy-self + allocate-new inside stopped() */
    Animation *first = animation_create();
    animation_set_duration(first, 80u);
    animation_set_implementation(first, &s_noop_impl);
    AnimationHandlers fh = { .stopped = on_first_stop };
    animation_set_handlers(first, fh, NULL);
    animation_schedule(first);

    app_timer_register(1500u, safety_exit, NULL);
    app_event_loop();
    window_destroy(w);

    if (s_rc != 0) return s_rc;
    if (!s_zero_dur_done) return 20;
    if (!s_recreated_done) return 21;
    if (s_u32_min != 0u) return 22;
    if (s_col_val.argb != 0xFFu) return 23;
    if (s_custom_prop_seen != 1) return 24;
    return 0;
}
"""
        summary, _frames = _run_watchapp(c_body, app_name="AnimEdgeCases")
        self.assertEqual(summary.returncode, 0, summary.stderr)
        self.assertIn("App exited cleanly (rc=0,", summary.stderr)
        self.assertNotIn("(stub)", summary.stderr)

    def test_play_count_zero_skips_setup_started_and_update(self) -> None:
        """play_count=0 on basic, PropertyAnimation, and Sequence never fires setup, started, or update."""
        c_body = r"""
static int s_rc = 0;
static int s_basic_setup = 0, s_basic_started = 0, s_basic_update = 0, s_basic_teardown = 0, s_basic_stopped = 0;
static int s_prop_started = 0, s_prop_stopped = 0;
static int16_t s_prop_val = 7;
static int s_seq_started = 0, s_seq_stopped = 0, s_child_setup = 0, s_child_started = 0, s_child_update = 0;

static void b_setup(Animation *a) { (void)a; s_basic_setup++; }
static void b_upd(Animation *a, const AnimationProgress p) { (void)a; (void)p; s_basic_update++; }
static void b_td(Animation *a) { (void)a; s_basic_teardown++; }
static void b_start(Animation *a, void *ctx) { (void)a; (void)ctx; s_basic_started++; }
static void b_stop(Animation *a, bool fin, void *ctx) { (void)a; (void)ctx; if (!fin) s_rc = 1; s_basic_stopped++; }
static const AnimationImplementation s_basic_impl = { .setup = b_setup, .update = b_upd, .teardown = b_td };

static void prop_set(void *subj, int16_t v) { *(int16_t *)subj = v; }
static int16_t prop_get(void *subj) { return *(int16_t *)subj; }
static void p_start(Animation *a, void *ctx) { (void)a; (void)ctx; s_prop_started++; }
static void p_stop(Animation *a, bool fin, void *ctx) { (void)a; (void)ctx; if (!fin) s_rc = 2; s_prop_stopped++; }
static const PropertyAnimationImplementation s_prop_impl = {
    .base = { .update = (AnimationUpdateImplementation)property_animation_update_int16 },
    .accessors = { .setter = { .int16 = prop_set }, .getter = { .int16 = prop_get } },
};

static void c_setup(Animation *a) { (void)a; s_child_setup++; }
static void c_upd(Animation *a, const AnimationProgress p) { (void)a; (void)p; s_child_update++; }
static void c_start(Animation *a, void *ctx) { (void)a; (void)ctx; s_child_started++; }
static const AnimationImplementation s_child_impl = { .setup = c_setup, .update = c_upd };
static void seq_start(Animation *a, void *ctx) { (void)a; (void)ctx; s_seq_started++; }
static void seq_stop(Animation *a, bool fin, void *ctx) { (void)a; (void)ctx; if (!fin) s_rc = 3; s_seq_stopped++; }

static Animation *s_a_basic = NULL;
static Animation *s_a_prop = NULL;
static Animation *s_a_seq = NULL;

static void check_done(void *data) {
    (void)data;
    if (animation_is_scheduled(s_a_basic)) s_rc = 10;
    if (animation_is_scheduled(s_a_prop)) s_rc = 11;
    if (animation_is_scheduled(s_a_seq)) s_rc = 12;
    window_stack_pop(false);
}

int main(void) {
    Window *w = window_create();
    window_stack_push(w, false);

    s_a_basic = animation_create();
    animation_set_duration(s_a_basic, 80u);
    animation_set_play_count(s_a_basic, 0u);
    animation_set_implementation(s_a_basic, &s_basic_impl);
    animation_set_handlers(s_a_basic, (AnimationHandlers){ .started = b_start, .stopped = b_stop }, NULL);
    if (animation_get_duration(s_a_basic, false, true) != 0u) return 20;
    animation_schedule(s_a_basic);

    int16_t from_v = 10, to_v = 99;
    PropertyAnimation *pa = property_animation_create(&s_prop_impl, &s_prop_val, &from_v, &to_v);
    s_a_prop = property_animation_get_animation(pa);
    animation_set_duration(s_a_prop, 80u);
    animation_set_play_count(s_a_prop, 0u);
    animation_set_handlers(s_a_prop, (AnimationHandlers){ .started = p_start, .stopped = p_stop }, NULL);
    animation_schedule(s_a_prop);

    Animation *c1 = animation_create();
    Animation *c2 = animation_create();
    animation_set_duration(c1, 40u);
    animation_set_duration(c2, 40u);
    animation_set_implementation(c1, &s_child_impl);
    animation_set_implementation(c2, &s_child_impl);
    animation_set_handlers(c1, (AnimationHandlers){ .started = c_start }, NULL);
    animation_set_handlers(c2, (AnimationHandlers){ .started = c_start }, NULL);
    s_a_seq = animation_sequence_create(c1, c2, NULL);
    animation_set_play_count(s_a_seq, 0u);
    animation_set_handlers(s_a_seq, (AnimationHandlers){ .started = seq_start, .stopped = seq_stop }, NULL);
    animation_schedule(s_a_seq);

    app_timer_register(150u, check_done, NULL);
    app_event_loop();
    window_destroy(w);

    if (s_rc != 0) return s_rc;
    if (s_basic_setup != 0 || s_basic_started != 0 || s_basic_update != 0 || s_basic_teardown != 0) return 30;
    if (s_basic_stopped != 1) return 31;
    if (s_prop_started != 0 || s_prop_val != 7 || s_prop_stopped != 1) return 32;
    if (s_seq_started != 0 || s_child_setup != 0 || s_child_started != 0 || s_child_update != 0) return 33;
    if (s_seq_stopped != 1) return 34;
    return 0;
}
"""
        summary, _frames = _run_watchapp(c_body, app_name="AnimPlayCountZero")
        self.assertEqual(summary.returncode, 0, summary.stderr)
        self.assertIn("App exited cleanly (rc=0,", summary.stderr)
        self.assertNotIn("(stub)", summary.stderr)

    def test_legacy2_animation_slot_remains_untouched(self) -> None:
        """SDK 2 *_legacy2_* animation slots stay on default warning stub (out of scope)."""
        c_body = r"""
extern Animation *animation_legacy2_create(void);
int main(void) {
    (void)animation_legacy2_create();
    return 0;
}
"""
        summary, _frames = _run_watchapp(c_body, app_name="AnimLegacy2StubCheck", max_frames=1)
        self.assertEqual(summary.returncode, 0, summary.stderr)
        self.assertIn("animation_legacy2_create (stub)", summary.stderr)


if __name__ == "__main__":
    unittest.main()
