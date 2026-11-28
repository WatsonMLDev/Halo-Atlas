#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#include "pebble_internal.h"
#include "pebble_syscall_table_gen.h"

void pebble_anim_reset(void) {
}

void pebble_anim_deinit(void) {
}

void pebble_anim_on_loop_enter(uint64_t now_ms) {
    (void)now_ms;
}

void pebble_anim_process(uint64_t now_ms) {
    (void)now_ms;
}

void pebble_anim_register_syscalls(void **table) {
    (void)table;
}
