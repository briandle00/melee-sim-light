#ifndef MSL_CORE_RUNTIME_WIRE_H
#define MSL_CORE_RUNTIME_WIRE_H

#include "api.h"

#include <stddef.h>
#include <stdint.h>
#include <string.h>

enum {
    MSL_CORE_MAX_PLAYERS = MSL_MAX_PLAYERS,
    MSL_CORE_MAX_ITEMS = MSL_MAX_ITEMS,
    MSL_CORE_MAX_HITBOXES = 4,
    MSL_CORE_STATE_FLAGS_BYTES = MSL_STATE_FLAGS_BYTES,
};

#pragma pack(push, 1)

typedef struct MslCoreInputPlayer {
    uint16_t buttons;
    // Physical signed bytes retained for UCF's raw-input consumers.
    int8_t main_x;
    int8_t main_y;
    int8_t c_x;
    int8_t c_y;
    uint8_t l;
    uint8_t r;
    // Optional post-clamp HSD axes. Slippi playback restores these floats to
    // Fighter input state independently of the physical bytes above.
    int8_t nml_main_x;
    int8_t nml_main_y;
    int8_t nml_c_x;
    int8_t nml_c_y;
    uint8_t nml_valid;
} MslCoreInputPlayer;

enum {
    MSL_CORE_INPUT_NML_MAIN_VALID = 1 << 0,
    MSL_CORE_INPUT_NML_C_VALID = 1 << 1,
};

typedef struct MslCoreInput {
    MslCoreInputPlayer p[MSL_CORE_MAX_PLAYERS];
} MslCoreInput;

// Slippi Playback/Core/RestoreGameFrame.asm publishes processed inputs at
// 0x8006B0DC, independently of physical controller bytes. Validation also
// carries the RNG observation from Recording/SendGamePreFrame.asm.
typedef struct MslReplayCpuInput {
    float main_x, main_y, c_x, c_y, trigger;
    uint32_t buttons;
    uint32_t random_seed;
    uint8_t valid;
} MslReplayCpuInput;

typedef struct MslCoreStageEvents {
    float fod_platform_height[2];
    // Slippi records the global RNG both at the frame-start scheduler boundary
    // and again when the first fighter input callback begins. The latter
    // closes over earlier stage/effect consumers without making them fighter
    // logic.
    uint32_t fighter_pre_random_seed;
    uint8_t fod_platform_mask;
    uint8_t dreamland_whispy_valid;
    uint8_t dreamland_whispy_direction;
    uint8_t fighter_pre_random_seed_valid;
    MslReplayCpuInput cpu_inputs[MSL_CORE_MAX_PLAYERS];
} MslCoreStageEvents;

typedef struct MslCoreStreamFrame {
    uint32_t frame_pre_random_seed;
    MslCoreInput input;
    MslCoreStageEvents stage_events;
} MslCoreStreamFrame;

enum { MSL_FACING_AUTO_FLAG = 0x10 };

enum { MSL_CORE_HUMAN_LEVEL = 0x80 };

typedef struct MslCoreMatchPlayerConfig {
    uint8_t char_id;
    uint8_t team_id;
    // Bit 0 is facing. Bits 1..3 optionally carry the one-based physical
    // controller port; zero selects the source index and automatic facing.
    // Bit 4 selects automatic facing with an explicit controller port.
    uint8_t facing_and_port;
    uint8_t costume_id;
    uint8_t handicap;
    uint8_t start_percent;
    // Zero selects a controller; 1..9 retain a CPU slot. A controller slot
    // whose player level byte is 1..9 (Slippi records it for humans too)
    // is MSL_CORE_HUMAN_LEVEL | level.
    uint8_t cpu_level;
} MslCoreMatchPlayerConfig;

typedef struct MslCoreMatchConfig {
    uint32_t stage_id;
    int32_t frame_id;
    uint32_t frame_pre_random_seed;
    // Slippi's game-start event records the seed restored before match/stage
    // construction. Online frame seeds subsequently add a per-frame high-word
    // offset and must not initialize persistent stage state.
    uint32_t initial_random_seed;
    float match_damage_ratio;
    uint8_t num_players;
    uint8_t is_teams;
    uint8_t friendly_fire;
    uint8_t stock_count;
    uint8_t camera_mode;
    // Runtime capabilities are explicit because scene major alone does not
    // distinguish Slippi's offline Dolphin patch set from Nintendont retail.
    uint8_t arithmetic_flags; // MSL_ARITHMETIC_* recording semantics.
    uint8_t brawl_offscreen_damage;
    uint8_t freeze_dead_up_fall_physics;
    // UCF 0.84 and its 1.0 cardinal-coordinate patch are independently
    // selectable in real Slippi recordings. Older recordings may contain
    // UCF dashback/shield-drop behavior without cardinal snapping.
    // refs/slippi-ssbm-asm/Output/InjectionLists/list_netplay.json
    uint8_t ucf_cardinals_1_0_enabled;
    // UCF's shield-SDI injection was not present in every Slippi UCF profile.
    // Keep it independent of dashback, shield drop, and cardinal snapping so
    // older recordings do not receive a second, unrecorded SDI displacement.
    // refs/slippi-ssbm-asm/External/UCF 0.84/UCF/UCF Shield SDI.asm
    uint8_t ucf_shield_sdi_enabled;
    // UCF's ordinary hitlag-SDI injection is a separate rollout/capability
    // from shield SDI and from the original dashback/shield-drop mechanics.
    // refs/slippi-ssbm-asm/External/UCF 0.84/UCF/UCF SDI.asm
    uint8_t ucf_sdi_enabled;
    // The counter-based (extended) shield drop is likewise its own rollout;
    // recordings that predate it keep the classic shield-drop stick check
    // only.
    // refs/slippi-ssbm-asm/External/UCF 0.84/UCF/UCF Shield Drop Extended.asm
    uint8_t ucf_shield_drop_extended_enabled;
    // The classic shield drop itself shipped in two versions. UCF 0.84 gates
    // the spot-dodge suppression on standing on a platform line; the earlier
    // UCF 0.8 code (unchanged since 0.73) has no platform check and applies
    // its float rim test everywhere, so a rim-coordinate shield press with the
    // stick held down on the main floor shields instead of spot-dodging.
    // Recordings whose embedded gecko list carries the 0.8 code clear this.
    // refs/slippi-ssbm-asm/External/UCF 0.84/UCF/UCF Shield Drop.asm
    // refs/slippi-ssbm-asm/External/UCF 0.8/Logic/UCF SD.asm
    uint8_t ucf_shield_drop_084_enabled;
    // Bit 0: Slippi 3.18+ FoD platform events; bit 1: Dream Land Whispy
    // direction events. A present stream is authoritative even on frames with
    // no event, where the last published value remains active.
    uint8_t stage_event_streams;
    // Online/Core/WhispyBlowDirFix excludes death animations from the vote.
    uint8_t whispy_dead_fighter_fix;
    // MSL_PATCH_* capabilities from the replay code list.
    uint32_t slippi_patches;
    // Pokemon Stadium's transformations, named by the patch set that owns
    // them (MSL_STADIUM_*). Zero keeps the stage frozen, which every other
    // stage ignores. The two unfrozen patch sets decide and load differently
    // and are not interchangeable.
    uint8_t stadium_transformations;
    MslCoreMatchPlayerConfig players[MSL_CORE_MAX_PLAYERS];
} MslCoreMatchConfig;

enum {
    // External/Frozen All/Core/2.asm: nop the call at 0x8021AAE4.
    MSL_PATCH_FD_BACKGROUND_FROZEN = 1 << 0,
    MSL_PATCH_ALLOW_WOBBLING = 1 << 1,
    // No External/NeutralSpawn (0x8016E510): each port at its own spawn point.
    MSL_PATCH_RETAIL_SPAWNS = 1 << 2,
    // Slippi 3.3's recorder sends the post-frame event from the end of
    // Fighter_procMap (its injection at 0x8006C5D8), before the damage,
    // shield and hit procs run; later versions send it at 0x8006DA34. The
    // recorded post-frame lanes are the fighter as it stood at that point.
    // Local (Slippi 3.3, closed #57): bit 3, after the open PRs' bits 1 and 2.
    MSL_PATCH_POST_FRAME_AT_MAP = 1 << 3,
    // UCF routines the capture's code list lacks (Local: #69's absent
    // routines, which its rebuild left out; its recording is Slippi 3.3 and
    // needs bit 3). The UCF 0.74 toggle set has no tumble fix, and a
    // console game without UCF has none of the three. Each absent routine
    // keeps the vanilla behavior; clear, every routine the other UCF flags
    // select runs.
    // UCF Tumble.asm (0x800908F4): the tumble wiggle's one-frame swing test.
    MSL_PATCH_UCF_TUMBLE_ABSENT = 1 << 4,
    // UCF dashback (0x800C9A44).
    MSL_PATCH_UCF_DASHBACK_ABSENT = 1 << 5,
    // UCF shield drop (0x800998A4).
    MSL_PATCH_UCF_SHIELD_DROP_ABSENT = 1 << 6,
    // Play the match as Slippi playback does, not as the live game that
    // wrote the recording: on the first frame (-123) Playback/Core/
    // RestoreGameFrame.asm corrects each player's spawn (its part 0 turn,
    // collision positions, entry height, collision frame, player block
    // coordinates and camera). The live game never ran that code, so a
    // recording's own frames come from the uncorrected spawn; a reader that
    // compares against a Slippi playback (Dolphin's memory or its draws)
    // sets this bit.
    MSL_PATCH_SLIPPI_PLAYBACK = 1 << 7,
    MSL_PATCH_LEGACY_CAPTURE_START = 1 << 9,
    // External/FreezeGlitchFix/FreezeGlitchFix.asm: a nop over the store at
    // 0x801239A8 that unlinks a Nana who cannot join Squall Hammer (bit 18,
    // its value upstream).
    MSL_PATCH_FREEZE_GLITCH_FIX = 1 << 18,
};

enum {
    MSL_ARITHMETIC_LEGACY_FNMSUBS = 1 << 0,
    // Round the double product before adding, as Slippi Jit64 can do.
    MSL_ARITHMETIC_SPLIT_FMA = 1 << 1,
};

enum {
    // Frozen: External/Frozen PS/Core/FreezePokemon.asm, the online toggle
    // (Online/Core/Hacks/Stadium/IngameCheckIfFrozen.asm), or the legacy
    // online bypass at 0x801D4578.
    MSL_STADIUM_FROZEN = 0,
    // Common/Preload Stadium Transformations: the next transformation is
    // chosen and read on the first frame of each wait, and the timer's end
    // publishes the already-read archive in the same frame.
    MSL_STADIUM_PRELOADED = 1,
    // Slippi Online 3.18+: the retail decision at the timer's end, with
    // Online/Core/Hacks/Stadium/{StadiumFileLoad,GrPsxIsValid}.asm reading
    // the archive synchronously in place of the DVD.
    MSL_STADIUM_ONLINE_LOADED = 2,
};

// Native validation workers keep immutable GameData alive across jobs. The
// frame count gives each job an explicit boundary without closing the stream;
// config remains the same little-endian wire consumed by the one-shot runner.
enum { MSL_CORE_STREAM_STORED = 1 };

typedef struct MslCoreStreamJobHeader {
    uint32_t frame_count;
    uint32_t flags;
    MslCoreMatchConfig config;
    MslCoreInput previous;
} MslCoreStreamJobHeader;

typedef MslItem MslCoreItem;

typedef struct MslCoreStoredFrame {
    MslObservationStored stored[MSL_CORE_MAX_PLAYERS];
    MslObservationStored follower_stored[MSL_CORE_MAX_PLAYERS];
} MslCoreStoredFrame;

typedef struct MslCoreCompare {
    int32_t frame_id;
    uint32_t frame_pre_random_seed;
    uint32_t stage_id;
    uint8_t num_players;
    uint8_t is_teams;
    uint8_t _pad0[2];
    uint8_t team_id[MSL_CORE_MAX_PLAYERS];
    uint8_t char_id[MSL_CORE_MAX_PLAYERS];
    float pos_x[MSL_CORE_MAX_PLAYERS];
    float pos_y[MSL_CORE_MAX_PLAYERS];
    float speed_air_x_self[MSL_CORE_MAX_PLAYERS];
    float speed_ground_x_self[MSL_CORE_MAX_PLAYERS];
    float speed_y_self[MSL_CORE_MAX_PLAYERS];
    float speed_x_attack[MSL_CORE_MAX_PLAYERS];
    float speed_y_attack[MSL_CORE_MAX_PLAYERS];
    uint8_t facing[MSL_CORE_MAX_PLAYERS];
    uint8_t on_ground[MSL_CORE_MAX_PLAYERS];
    uint8_t is_dead[MSL_CORE_MAX_PLAYERS];
    uint8_t _pad1[1];
    uint16_t action_id[MSL_CORE_MAX_PLAYERS];
    int16_t action_frame[MSL_CORE_MAX_PLAYERS];
    uint8_t jumps_left[MSL_CORE_MAX_PLAYERS];
    uint8_t stocks[MSL_CORE_MAX_PLAYERS];
    float percent[MSL_CORE_MAX_PLAYERS];
    float shield_hp[MSL_CORE_MAX_PLAYERS];
    uint16_t hitlag[MSL_CORE_MAX_PLAYERS];
    uint16_t hitstun[MSL_CORE_MAX_PLAYERS];
    uint8_t l_cancel[MSL_CORE_MAX_PLAYERS];
    uint8_t hurtbox_state[MSL_CORE_MAX_PLAYERS];
    uint16_t ground_id[MSL_CORE_MAX_PLAYERS];
    uint32_t animation_index[MSL_CORE_MAX_PLAYERS];
    uint16_t instance_hit_by[MSL_CORE_MAX_PLAYERS];
    uint16_t instance_id[MSL_CORE_MAX_PLAYERS];
    uint8_t last_attack_landed[MSL_CORE_MAX_PLAYERS];
    uint8_t combo_count[MSL_CORE_MAX_PLAYERS];
    uint8_t last_hit_by[MSL_CORE_MAX_PLAYERS];
    uint8_t _pad2[1];
    uint8_t state_flags[MSL_CORE_MAX_PLAYERS][MSL_CORE_STATE_FLAGS_BYTES];
    // Follower (Ice Climbers Nana) lanes mirror the leader lanes above.
    // Slippi records follower pre/post rows only while the follower fighter
    // is awake: her Dead* animation frames are still recorded, rows stop when
    // she enters ftCo_MS_Sleep (fp->x221F_b3) and resume with the leader's
    // Rebirth. follower_present owns that life-cycle; every other follower
    // lane is zero while absent. Slippi has no follower team/elimination
    // observation, so there are no follower team_id/is_dead lanes.
    // refs/melee/src/melee/ft/ftcolanim.c::ftCo_800BFD04
    uint8_t follower_present[MSL_CORE_MAX_PLAYERS];
    uint8_t follower_char_id[MSL_CORE_MAX_PLAYERS];
    float follower_pos_x[MSL_CORE_MAX_PLAYERS];
    float follower_pos_y[MSL_CORE_MAX_PLAYERS];
    float follower_speed_air_x_self[MSL_CORE_MAX_PLAYERS];
    float follower_speed_ground_x_self[MSL_CORE_MAX_PLAYERS];
    float follower_speed_y_self[MSL_CORE_MAX_PLAYERS];
    float follower_speed_x_attack[MSL_CORE_MAX_PLAYERS];
    float follower_speed_y_attack[MSL_CORE_MAX_PLAYERS];
    uint8_t follower_facing[MSL_CORE_MAX_PLAYERS];
    uint8_t follower_on_ground[MSL_CORE_MAX_PLAYERS];
    uint16_t follower_action_id[MSL_CORE_MAX_PLAYERS];
    int16_t follower_action_frame[MSL_CORE_MAX_PLAYERS];
    uint8_t follower_jumps_left[MSL_CORE_MAX_PLAYERS];
    uint8_t follower_stocks[MSL_CORE_MAX_PLAYERS];
    float follower_percent[MSL_CORE_MAX_PLAYERS];
    float follower_shield_hp[MSL_CORE_MAX_PLAYERS];
    uint16_t follower_hitlag[MSL_CORE_MAX_PLAYERS];
    uint16_t follower_hitstun[MSL_CORE_MAX_PLAYERS];
    uint8_t follower_l_cancel[MSL_CORE_MAX_PLAYERS];
    uint8_t follower_hurtbox_state[MSL_CORE_MAX_PLAYERS];
    uint16_t follower_ground_id[MSL_CORE_MAX_PLAYERS];
    uint32_t follower_animation_index[MSL_CORE_MAX_PLAYERS];
    uint16_t follower_instance_hit_by[MSL_CORE_MAX_PLAYERS];
    uint16_t follower_instance_id[MSL_CORE_MAX_PLAYERS];
    uint8_t follower_last_attack_landed[MSL_CORE_MAX_PLAYERS];
    uint8_t follower_combo_count[MSL_CORE_MAX_PLAYERS];
    uint8_t follower_last_hit_by[MSL_CORE_MAX_PLAYERS];
    uint8_t follower_state_flags[MSL_CORE_MAX_PLAYERS]
                                [MSL_CORE_STATE_FLAGS_BYTES];
    MslCoreItem items[MSL_CORE_MAX_ITEMS];
} MslCoreCompare;

typedef MslObservationPlayer MslCoreObservationPlayer;
typedef MslObservationRandall MslCoreObservationRandall;
typedef MslObservationFodPlatforms MslCoreObservationFodPlatforms;
typedef MslObservationStage MslCoreObservationStage;
typedef MslObservationStored MslCoreObservationStored;
typedef MslObservation MslCoreObservation;
typedef MslTerminal MslCoreTerminal;

// Stable production projection used by interactive consumers. This is a
// separate schema from MslCoreCompare: replay-forensic lanes can evolve
// independently without becoming part of the render/API contract.
typedef struct MslCoreViewerHitbox {
    float x;
    float y;
    float z;
    float radius;
    float damage;
    uint16_t bone_part_id;
    uint8_t enabled;
    uint8_t _pad0;
} MslCoreViewerHitbox;

typedef struct MslCoreViewerPlayer {
    uint8_t char_id;
    uint8_t team_id;
    uint8_t facing;
    uint8_t on_ground;
    uint8_t is_dead;
    uint8_t jumps_left;
    uint8_t stocks;
    uint8_t hurtbox_state;
    uint8_t l_cancel;
    uint8_t last_attack_landed;
    uint8_t combo_count;
    uint8_t last_hit_by;
    uint8_t state_flags[MSL_CORE_STATE_FLAGS_BYTES];
    // Kirby's copy-ability hat as the copied fighter kind; FTKIND_KIRBY (4)
    // means no hat and 0xFF marks a non-Kirby fighter.
    uint8_t kirby_hat;
    // Viewer-only: the alpha ftCo_Guard gives the shield bubble while one is
    // live, 255 for a hard shield and lower the lighter it is held. 0 when
    // no bubble.
    uint8_t shield_alpha;
    uint8_t _pad0;
    uint16_t action_id;
    int16_t action_frame;
    uint16_t hitlag;
    uint16_t hitstun;
    uint16_t ground_id;
    uint16_t _pad1;
    uint32_t animation_index;
    float pos_x;
    float pos_y;
    float speed_air_x_self;
    float speed_ground_x_self;
    float speed_y_self;
    float speed_x_attack;
    float speed_y_attack;
    float percent;
    float shield_hp;
    float shield_x;
    float shield_y;
    float shield_z;
    float shield_radius;
    // Unit-space visual direction from ftCo Guard's smoothed angle/magnitude.
    // The viewer combines this with its per-character render offset; it is not
    // a gameplay collision coordinate.
    float shield_tilt_x;
    float shield_tilt_y;
    MslCoreViewerHitbox hitboxes[MSL_CORE_MAX_HITBOXES];
} MslCoreViewerPlayer;

typedef struct MslCoreViewerStage {
    // Source actor order is 0=right and 1=left, matching Slippi's FoD event
    // protocol and the existing viewer adapter.
    float fod_platform_height[2];
    uint8_t fod_platform_valid[2];
    uint8_t randall_exists;
    uint8_t _pad0;
    float randall_x;
    float randall_y;
} MslCoreViewerStage;

typedef struct MslCoreViewerCamera {
    float eye_x;
    float eye_y;
    float eye_z;
    float interest_x;
    float interest_y;
    float interest_z;
    float fov;
} MslCoreViewerCamera;

typedef struct MslCoreViewerState {
    int32_t frame_id;
    uint32_t random_seed;
    uint32_t stage_id;
    float damage_ratio;
    uint8_t num_players;
    uint8_t is_teams;
    uint8_t friendly_fire;
    uint8_t terminal;
    uint8_t stock_count;
    uint8_t _pad0[3];
    MslCoreViewerPlayer players[MSL_CORE_MAX_PLAYERS];
    MslCoreItem items[MSL_CORE_MAX_ITEMS];
    MslCoreViewerStage stage;
    MslCoreViewerCamera camera;
    // The Ice Climbers follower is a second rendered body on the owning
    // port. follower_present mirrors the compare lane's life-cycle; the
    // follower block reuses the player layout (team from the leader,
    // is_dead = !present).
    uint8_t follower_present[MSL_CORE_MAX_PLAYERS];
    MslCoreViewerPlayer followers[MSL_CORE_MAX_PLAYERS];
} MslCoreViewerState;

#pragma pack(pop)

_Static_assert(sizeof(MslCoreInputPlayer) == 13, "MslCoreInputPlayer wire size");
_Static_assert(sizeof(MslCoreInput) == 52, "MslCoreInput wire size");
_Static_assert(sizeof(MslCoreStageEvents) == 132, "stage events wire size");
_Static_assert(sizeof(MslCoreStreamFrame) == 188, "stream frame wire size");
_Static_assert(sizeof(MslCoreMatchConfig) == 68,
               "MslCoreMatchConfig wire size");
_Static_assert(sizeof(MslCoreStreamJobHeader) == 128,
               "stream job header wire size");
_Static_assert(sizeof(MslCoreItem) == 48, "MslCoreItem wire size");
_Static_assert(sizeof(MslCoreStoredFrame) == 64, "stored fighter frame wire size");
_Static_assert(sizeof(MslCoreCompare) == 1302, "MslCoreCompare wire size");
_Static_assert(sizeof(MslCoreObservationPlayer) == 72,
               "MslCoreObservationPlayer wire size");
_Static_assert(sizeof(MslCoreObservationStage) == 24,
               "MslCoreObservationStage wire size");
_Static_assert(sizeof(MslCoreObservationStored) == 8,
               "MslCoreObservationStored wire size");
_Static_assert(sizeof(MslCoreObservation) == 1336,
               "MslCoreObservation wire size");
_Static_assert(sizeof(MslCoreTerminal) == 16,
               "MslCoreTerminal wire size");
_Static_assert(sizeof(MslCoreViewerHitbox) == 24,
               "MslCoreViewerHitbox wire size");
_Static_assert(sizeof(MslCoreViewerPlayer) == 192,
               "MslCoreViewerPlayer wire size");
_Static_assert(sizeof(MslCoreViewerStage) == 20,
               "MslCoreViewerStage wire size");
_Static_assert(sizeof(MslCoreViewerCamera) == 28,
               "MslCoreViewerCamera wire size");
_Static_assert(sizeof(MslCoreViewerState) == 2332,
               "MslCoreViewerState wire size");

static inline uint16_t msl_core_get_le16(const void* ptr)
{
    const uint8_t* p = ptr;
    return (uint16_t) p[0] | (uint16_t) ((uint16_t) p[1] << 8);
}

static inline uint32_t msl_core_get_le32(const void* ptr)
{
    const uint8_t* p = ptr;
    return (uint32_t) p[0] | ((uint32_t) p[1] << 8) |
           ((uint32_t) p[2] << 16) | ((uint32_t) p[3] << 24);
}

static inline float msl_core_get_lef32(const void* ptr)
{
    uint32_t bits = msl_core_get_le32(ptr);
    float value;
    memcpy(&value, &bits, sizeof(value));
    return value;
}

static inline void msl_core_put_le16(void* ptr, uint16_t value)
{
    uint8_t* p = ptr;
    p[0] = (uint8_t) value;
    p[1] = (uint8_t) (value >> 8);
}

static inline void msl_core_put_le32(void* ptr, uint32_t value)
{
    uint8_t* p = ptr;
    p[0] = (uint8_t) value;
    p[1] = (uint8_t) (value >> 8);
    p[2] = (uint8_t) (value >> 16);
    p[3] = (uint8_t) (value >> 24);
}

static inline void msl_core_put_lef32(void* ptr, float value)
{
    uint32_t bits;
    memcpy(&bits, &value, sizeof(bits));
    msl_core_put_le32(ptr, bits);
}

void msl_core_decode_match_config(MslCoreMatchConfig* config,
                                  const uint8_t* wire);
void msl_core_decode_stage_events(MslCoreStageEvents* events,
                                  const uint8_t* wire);

#endif
