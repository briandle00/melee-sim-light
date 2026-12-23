#include "platform/slippi.h"

#include "runtime/match.h"
#include "runtime/wire.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <baselib/random.h>
#include <ft/types.h>
#include <cm/camera.h>
#include <cm/types.h>
#include <ft/ftcamera.h>
#include <ft/ftparts.h>
#include <mp/mpcoll.h>
#include <pl/player.h>

static _Thread_local MslCoreSlippiState* msl_bound_slippi_state;

// refs/slippi-ssbm-asm/Recording/GetLCancelStatus/GetLCancelStatus.asm
void msl_slippi_state_bind(MslCoreSlippiState* state)
{
    msl_bound_slippi_state = state;
}

void msl_slippi_state_init(MslCoreSlippiState* state, u8 stage_event_streams)
{
    memset(state, 0, sizeof(*state));
    state->stage_event_streams = stage_event_streams;
    state->first_frame = 1;
    msl_slippi_state_bind(state);
}

void msl_slippi_stage_events_begin(const MslCoreStageEvents* events)
{
    msl_bound_slippi_state->fod_platform_pending_mask =
        events->fod_platform_mask;
    msl_bound_slippi_state->fod_platform_changed_mask =
        events->fod_platform_mask;
    if ((events->fod_platform_mask & 1) != 0) {
        msl_bound_slippi_state->fod_platform_height[0] =
            events->fod_platform_height[0];
    }
    if ((events->fod_platform_mask & 2) != 0) {
        msl_bound_slippi_state->fod_platform_height[1] =
            events->fod_platform_height[1];
    }
    if (events->dreamland_whispy_valid != 0) {
        msl_bound_slippi_state->dreamland_whispy_direction =
            events->dreamland_whispy_direction;
    }
    msl_bound_slippi_state->fighter_pre_random_seed_pending =
        events->fighter_pre_random_seed_valid;
    msl_bound_slippi_state->fighter_pre_random_seed =
        events->fighter_pre_random_seed;
    memcpy(msl_bound_slippi_state->cpu_inputs, events->cpu_inputs,
           sizeof(events->cpu_inputs));
}

bool msl_slippi_fod_platform_height(u8 platform, f32 source_height,
                                    f32* height, bool* changed)
{
    u8 bit;
    if ((msl_bound_slippi_state->stage_event_streams & 1) == 0 ||
        platform >= 2)
    {
        return false;
    }
    bit = (u8) (1U << platform);
    *changed = (msl_bound_slippi_state->fod_platform_changed_mask & bit) != 0;
    if ((msl_bound_slippi_state->fod_platform_pending_mask & bit) != 0) {
        msl_bound_slippi_state->fod_platform_known_mask |= bit;
        msl_bound_slippi_state->fod_platform_pending_mask &= (u8) ~bit;
    } else if ((msl_bound_slippi_state->fod_platform_known_mask & bit) == 0) {
        // The event only records changes, so the stage DAT's initial height
        // owns the value until the first event for this platform.
        msl_bound_slippi_state->fod_platform_height[platform] = source_height;
        msl_bound_slippi_state->fod_platform_known_mask |= bit;
    }
    *height = msl_bound_slippi_state->fod_platform_height[platform];
    return true;
}



bool msl_slippi_dreamland_whispy_direction(u8* direction)
{
    if ((msl_bound_slippi_state->stage_event_streams & 2) == 0) {
        return false;
    }
    *direction = msl_bound_slippi_state->dreamland_whispy_direction;
    return true;
}

void msl_slippi_apply_fighter_pre_random_seed(void)
{
    if (msl_bound_slippi_state->fighter_pre_random_seed_pending != 0) {
        // Recording/SendFrameStart.s runs at the beginning of the source
        // scheduler. SendGamePreFrame.asm observes the same stream later at
        // Fighter_Spaghetti_8006AD10+0x3D0 (GALE01 0x8006B0E0), after any
        // earlier stage/effect callbacks. Replay validation supplies both
        // source observations; ordinary free-running steps leave this lane
        // invalid and advance HSD RNG without intervention.
        // refs/slippi-ssbm-asm/Recording/{SendFrameStart.s,SendGamePreFrame.asm}
        *seed_ptr = msl_bound_slippi_state->fighter_pre_random_seed;
        msl_bound_slippi_state->fighter_pre_random_seed_pending = 0;
    }
}

void msl_slippi_apply_cpu_input(struct Fighter* fp)
{
    MslReplayCpuInput* input;
    if (fp->x221F_b4 || fp->player_id >= MSL_CORE_MAX_PLAYERS) {
        return;
    }
    input = &msl_bound_slippi_state->cpu_inputs[fp->player_id];
    if (!input->valid) {
        return;
    }
    // Playback/Core/RestoreGameFrame.asm, before input edges and timers.
    fp->input.lstick.x = input->main_x;
    fp->input.lstick.y = input->main_y;
    fp->input.cstick.x = input->c_x;
    fp->input.cstick.y = input->c_y;
    fp->input.x650 = input->trigger;
    fp->input.held_inputs = input->buttons;
    // Validation also supplies SendGamePreFrame's RNG observation here.
    // Slippi playback itself only restores RNG when resync is enabled.
    *seed_ptr = input->random_seed;
    input->valid = 0;
}

void msl_slippi_first_frame_correction(struct Fighter* fp)
{
    // Slippi playback's code, not the live game's: a recording's frames
    // were written by a game that never ran it (MSL_PATCH_SLIPPI_PLAYBACK).
    if (msl_bound_slippi_state->first_frame == 0 ||
        !msl_slippi_patch(MSL_PATCH_SLIPPI_PLAYBACK))
    {
        return;
    }
    // FN_GetIsFollower: a follower (Nana, a sub-character whose character
    // has no sub-character table entry) leaves before the restore.
    if (fp->x221F_b4 && fp->kind == FTKIND_NANA) {
        return;
    }
    // Playback/Core/RestoreGameFrame.asm (Fighter_procInput, GALE01
    // 0x8006B0DC), "Correct spawn points on the first frame": after the
    // inputs, when frameIndex is CONST_FirstFrameIdx (-123), each player in
    // the asm's order:
    //  - Obj_ChangeRotation_Yaw (0x8007592C = ftPartSetRotX) of part 0 to
    //    0.0 (the rtoc constant at -0x778C);
    //  - the position (fp+0xB0) copied into the collision's current and
    //    last positions (coll_data.cur_pos fp+0x6F4, coll_data.last_pos
    //    fp+0x70C): the ground collision then starts from where the player
    //    stands, not from the spawn the scene set up. Without it the first
    //    EntryStart frame's ground collision (ft_800846B0) began from the
    //    scene's spawn and left Bowser's y a last place off the game's on
    //    diamond-platinum-142563ab (frame -118), which his swinging chain
    //    carried for the whole match;
    //  - the entry's starting height (fp+0x2344, mv.co.entry.x4) set to the
    //    position's y;
    //  - the collision frame (coll_data.x38, fp+0x728) set to the current
    //    one (r13-0x51F4 = mpColl_804D64AC);
    //  - the static player block's coordinates (PlayerBlock_UpdateCoords =
    //    Player_80032828, the follower bit from x221F);
    //  - the camera box taken again (Camera_UpdatePlayerCameraBox =
    //    ftCamera_UpdateCameraBox), its current bounds set to its target
    //    bounds (no tween: x2C = x40), and the match camera put straight
    //    onto the target those boxes give (Camera_CorrectPosition =
    //    Camera_8002F3AC: the mode callback, then position, interest and fov
    //    set to their targets): the replay's camera starts the match on
    //    frame -123's target instead of easing from the scene bootstrap's.
    // refs/slippi-ssbm-asm/Playback/Core/RestoreGameFrame.asm
    // refs/slippi-ssbm-asm/Common/{Common.s,GetIsFollower.asm,
    //   IncrementFrameIndex.asm}
    // refs/melee/src/melee/cm/camera.c::Camera_8002F3AC
    // refs/melee/src/melee/ft/ftcamera.c::ftCamera_UpdateCameraBox
    ftPartSetRotX(fp, 0, 0.0F);
    fp->coll_data.cur_pos = fp->cur_pos;
    fp->coll_data.last_pos = fp->cur_pos;
    fp->mv.co.entry.x4 = fp->cur_pos.y;
    fp->coll_data.x38 = mpColl_804D64AC;
    Player_80032828(fp->player_id, fp->x221F_b4, &fp->cur_pos);
    ftCamera_UpdateCameraBox(fp->gobj);
    fp->x890_cameraBox->x2C = fp->x890_cameraBox->x40;
    Camera_8002F3AC();
}

static size_t msl_slippi_fighter_state_index(
    const MslCoreSlippiState* state, const struct Fighter* fp)
{
    const size_t count = ARRAY_SIZE(state->fighters);
    // Entries are assigned in order and kept until the match resets.
    for (size_t i = 0; i < count; ++i) {
        if (state->fighters[i].fighter == fp ||
            state->fighters[i].fighter == NULL)
        {
            return i;
        }
    }
    return count;
}

void msl_slippi_lcancel_set(struct Fighter* fp, u8 value)
{
    MslCoreSlippiState* state = msl_bound_slippi_state;
    size_t i = msl_slippi_fighter_state_index(state, fp);

    if (i == ARRAY_SIZE(state->fighters)) {
        fprintf(stderr, "hosted Slippi fighter-state capacity exceeded\n");
        abort();
    }
    state->fighters[i].fighter = fp;
    state->fighters[i].lcancel = value;
}

u8 msl_slippi_lcancel_get(const MslCoreSlippiState* state,
                         const struct Fighter* fp)
{
    size_t i = msl_slippi_fighter_state_index(state, fp);

    if (i == ARRAY_SIZE(state->fighters) ||
        state->fighters[i].fighter == NULL)
    {
        return 0;
    }
    return state->fighters[i].lcancel;
}
