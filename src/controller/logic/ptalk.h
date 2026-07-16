/*
 * ptalk.h — Push-to-Talk state machine for VoiceMotion.
 *
 * Contract: docs/06_firmware/SDD_VoiceMotion.md §5 and ADR-002.
 * Pure C, no hardware includes — host-testable from tests/.
 *
 * The caller is responsible for every side effect (DMA start/stop, LED
 * colour, WAV playback, motor command). This module only tracks state.
 * Confidence thresholding (0.92, v0.11 optimum) happens OUTSIDE: the
 * caller classifies the KWS result and feeds either PTALK_EV_KWS_ACCEPTED
 * or _REJECTED.
 *
 * Invalid events for the current state are silent no-ops (idempotent).
 */

#ifndef VM_PTALK_H
#define VM_PTALK_H

#include <stddef.h>   /* NULL — ptalk_init / _state / _on_event all accept NULL */

typedef enum {
    PTALK_IDLE = 0,
    PTALK_RECORDING,
    PTALK_PROCESSING,
    PTALK_EXECUTING,
} ptalk_state_t;

typedef enum {
    PTALK_EV_SW1_PRESSED = 0,
    PTALK_EV_SW1_RELEASED,
    PTALK_EV_TIMEOUT,         /* >= 3 s stuck in RECORDING */
    PTALK_EV_KWS_ACCEPTED,    /* conf > 0.92 (v0.11) */
    PTALK_EV_KWS_REJECTED,    /* conf <= 0.92 (v0.11) */
    PTALK_EV_EXEC_DONE,
} ptalk_event_t;

typedef struct {
    ptalk_state_t state;
} ptalk_t;

void           ptalk_init(ptalk_t *m);
ptalk_state_t  ptalk_state(const ptalk_t *m);
void           ptalk_on_event(ptalk_t *m, ptalk_event_t ev);

#endif /* VM_PTALK_H */
