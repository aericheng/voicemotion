/*
 * ptalk.c — Push-to-Talk state machine for VoiceMotion.
 * Contract: docs/06_firmware/SDD_VoiceMotion.md §5.
 *
 * NULL-safety: all three APIs silently no-op on NULL, matching the
 * convention of every other pure-logic module under src/controller/logic.
 * ptalk_state(NULL) returns PTALK_IDLE (safe default: "no activity").
 * Rationale: a future refactor (lazy init, optional PTT) passing NULL
 * would otherwise cause a Cortex-M4 hard fault; guards cost ~2 cycles.
 * Pinned by tests/test_ptalk.c::test_null_* (issue #39).
 */

#include <stddef.h>

#include "ptalk.h"

void ptalk_init(ptalk_t *m) {
    if (m == NULL) {
        return;
    }
    m->state = PTALK_IDLE;
}

ptalk_state_t ptalk_state(const ptalk_t *m) {
    if (m == NULL) {
        return PTALK_IDLE;
    }
    return m->state;
}

void ptalk_on_event(ptalk_t *m, ptalk_event_t ev) {
    if (m == NULL) {
        return;
    }
    switch (m->state) {
    case PTALK_IDLE:
        if (ev == PTALK_EV_SW1_PRESSED) {
            m->state = PTALK_RECORDING;
        }
        break;

    case PTALK_RECORDING:
        if (ev == PTALK_EV_SW1_RELEASED || ev == PTALK_EV_TIMEOUT) {
            m->state = PTALK_PROCESSING;
        }
        break;

    case PTALK_PROCESSING:
        if (ev == PTALK_EV_KWS_ACCEPTED) {
            m->state = PTALK_EXECUTING;
        } else if (ev == PTALK_EV_KWS_REJECTED) {
            m->state = PTALK_IDLE;
        }
        break;

    case PTALK_EXECUTING:
        if (ev == PTALK_EV_EXEC_DONE) {
            m->state = PTALK_IDLE;
        }
        break;

    default:
        /* Unreachable given ptalk_state_t enum; keep for defensive no-op. */
        break;
    }
}
