# Continuity Engine: State Handoff Specification (Shot 02 -> Shot 03)

## 1. Architectural Purpose
The **State Handoff** transformer bridges `SCENE_001_SHOT_002` (Character Opens Door) and `SCENE_001_SHOT_003` (Character Steps Through Door) by deterministically extracting the terminal physical state of Shot 02 and projecting it into the initial Start State of Shot 03.

### Core Invariants
1. **Identity Lock**: `character_id` (`CHAR_PROTAGONIST_01`) and `asset_version` (`v1.0.0`) are copied immutably.
2. **Environment Persistence**: Every mutable prop in `metadata.environment_state.props` promotes its `final_state` and `final_angle_deg` into Shot 03's `initial_state` and `initial_angle_deg` (`PROP_DOOR_01`: `closed_latched (0°)` -> `open (75°)`).
3. **Root Position & Velocity Continuity**: Shot 03's `POSE_S03_00_START` inherits Shot 02's final `root.position`, `root.orientation`, and `root.velocity` directly for a `continuous` cut (zero frame-gap), or advances `root.position` by `v * dt` if a small micro-gap `dt` is declared.
4. **Contact Carry-Over**: Active contacts (`active: true`) at `t_end` (planted feet, right hand on handle) carry into `t = 0.0` of Shot 03 until explicitly released by a `release` motion event.

---

## 2. State Handoff Algorithm (Pseudo-code / Transformer)

```python
def extract_and_handoff(shot_n_blueprint: dict, next_shot_id: str, continuity_type: str = "continuous", gap_sec: float = 0.0) -> dict:
    """
    Continuity Engine Transformer:
    Extracts End State of Shot N and synthesizes Start State for Shot N+1.
    """
    # 1. Validate terminal pose & motion completion
    end_pose = max(shot_n_blueprint["pose_timeline"], key=lambda p: p["timestamp_sec"])
    last_motion = max(shot_n_blueprint["motion_timeline"], key=lambda m: m["end_time_sec"])
    assert end_pose["pose_id"] == last_motion["end_pose_id"], "Terminal pose mismatch"

    # 2. Preserve Character Identity & Asset Versions (Immutable Lock)
    characters_handoff = [
        {
            "character_id": c["character_id"],
            "asset_version": c["asset_version"],
            "role": c["role"]
        }
        for c in shot_n_blueprint["metadata"]["characters"]
    ]

    # 3. Promote Environment & Prop Final States -> Next Shot Initial States
    promoted_props = []
    for prop in shot_n_blueprint["metadata"]["environment_state"]["props"]:
        promoted_props.append({
            "object_id": prop["object_id"],
            "initial_state": prop["final_state"],           # e.g., "open"
            "initial_angle_deg": prop.get("final_angle_deg", 0),  # e.g., 75
            "position": prop["position"]
        })

    # 4. Translate Root Position (Continuous vs Micro-Gap Extrapolation)
    v = end_pose["root"].get("velocity", {"x": 0.0, "y": 0.0, "z": 0.0})
    pos = end_pose["root"]["position"]
    dt = 0.0 if continuity_type == "continuous" else gap_sec
    next_root_position = {
        "x": round(pos["x"] + v["x"] * dt, 4),
        "y": round(pos["y"] + v["y"] * dt, 4),
        "z": round(pos["z"] + v["z"] * dt, 4)
    }

    # 5. Filter Active Contacts for Carry-Over
    active_contacts = [
        {**cnt, "contact_id": cnt["contact_id"].replace("S02", "S03")}
        for cnt in end_pose["contacts"]
        if cnt["active"] is True
    ]

    # 6. Emit Canonical State Handoff Record -> Shot N+1 Start State
    return {
        "handoff_id": f"HANDOFF_{shot_n_blueprint['metadata']['shot_id']}_TO_{next_shot_id}",
        "source_shot_id": shot_n_blueprint["metadata"]["shot_id"],
        "target_shot_id": next_shot_id,
        "continuity_type": continuity_type,
        "characters": characters_handoff,
        "environment_state_start": {
            "environment_id": shot_n_blueprint["metadata"]["environment_id"],
            "lighting_preset": shot_n_blueprint["metadata"]["environment_state"].get("lighting_preset"),
            "time_of_day": shot_n_blueprint["metadata"]["environment_state"].get("time_of_day"),
            "props": promoted_props
        },
        "start_pose": {
            "pose_id": "POSE_S03_00_START",
            "character_id": end_pose["character_id"],
            "timestamp_sec": 0.0,
            "representation": end_pose["representation"],
            "coordinate_space": end_pose["coordinate_space"],
            "root": {
                "position": next_root_position,
                "orientation": end_pose["root"]["orientation"],
                "velocity": v
            },
            "body": end_pose["body"],
            "joints": end_pose["joints"],
            "contacts": active_contacts,
            "semantic_summary": "Inherited from Shot 02 end state: door open 75 deg, left foot at threshold, ready to step through."
        }
    }
```

---

## 3. Concrete Output: Shot 02 -> Shot 03 State Handoff Payload

```json
{
  "handoff_id": "HANDOFF_SCENE_001_SHOT_002_TO_SCENE_001_SHOT_003",
  "source_shot_id": "SCENE_001_SHOT_002",
  "target_shot_id": "SCENE_001_SHOT_003",
  "continuity_type": "continuous",
  "characters": [
    {
      "character_id": "CHAR_PROTAGONIST_01",
      "asset_version": "v1.0.0",
      "role": "primary"
    }
  ],
  "environment_state_start": {
    "environment_id": "ENV_OFFICE_HALLWAY_01",
    "lighting_preset": "indoor_neutral_daylight",
    "time_of_day": "morning",
    "props": [
      {
        "object_id": "PROP_DOOR_01",
        "initial_state": "open",
        "initial_angle_deg": 75,
        "position": {
          "x": -0.45,
          "y": 0.0,
          "z": 1.6
        }
      },
      {
        "object_id": "PROP_DOOR_HANDLE_01",
        "initial_state": "depressed_unlatched",
        "initial_angle_deg": -40,
        "position": {
          "x": 0.35,
          "y": 1.02,
          "z": 1.56
        }
      }
    ]
  },
  "start_pose": {
    "pose_id": "POSE_S03_00_START",
    "character_id": "CHAR_PROTAGONIST_01",
    "timestamp_sec": 0.0,
    "representation": "hybrid",
    "coordinate_space": "world",
    "root": {
      "position": { "x": 0.04, "y": 0.0, "z": 1.28 },
      "orientation": { "pitch": 0, "yaw": -6, "roll": 0 },
      "velocity": { "x": 0.02, "y": 0.0, "z": 0.25 }
    },
    "body": {
      "posture": "stepping_through",
      "torso_orientation": { "pitch": 8, "yaw": -8, "roll": 0 },
      "head_orientation": { "pitch": 0, "yaw": 0, "roll": 0 },
      "gaze_target": "ENV_INNER_ROOM_CENTER",
      "facial_expression": "attentive",
      "weight_distribution": { "left_foot": 0.65, "right_foot": 0.35 }
    },
    "joints": {
      "right_shoulder": {
        "position": {
          "x": 0.22,
          "y": 1.4,
          "z": 1.32
        },
        "rotation": {
          "pitch": 52,
          "yaw": -10,
          "roll": -5
        },
        "state": "extended"
      },
      "right_elbow": {
        "position": {
          "x": 0.19,
          "y": 1.15,
          "z": 1.72
        },
        "rotation": {
          "pitch": 12,
          "yaw": 0,
          "roll": 0
        },
        "state": "extended"
      },
      "right_hand": {
        "position": {
          "x": -0.24,
          "y": 0.98,
          "z": 2.37
        },
        "rotation": {
          "pitch": -10,
          "yaw": -75,
          "roll": -20
        },
        "state": "closed_grip"
      },
      "left_foot": {
        "position": {
          "x": -0.12,
          "y": 0.0,
          "z": 1.38
        },
        "rotation": {
          "pitch": 0,
          "yaw": 0,
          "roll": 0
        },
        "state": "planted"
      },
      "right_foot": {
        "position": {
          "x": 0.14,
          "y": 0.0,
          "z": 1.08
        },
        "rotation": {
          "pitch": 0,
          "yaw": 4,
          "roll": 0
        },
        "state": "planted"
      }
    },
    "contacts": [
      {
        "contact_id": "CNT_S03_LFOOT_FLOOR",
        "body_part": "left_foot",
        "target_object_id": "ENV_OFFICE_HALLWAY_FLOOR",
        "target_surface": "floor_surface",
        "contact_type": "ground_support",
        "contact_point": { "x": -0.12, "y": 0.0, "z": 1.38 },
        "active": true
      },
      {
        "contact_id": "CNT_S03_RFOOT_FLOOR",
        "body_part": "right_foot",
        "target_object_id": "ENV_OFFICE_HALLWAY_FLOOR",
        "target_surface": "floor_surface",
        "contact_type": "ground_support",
        "contact_point": { "x": 0.14, "y": 0.0, "z": 1.08 },
        "active": true
      },
      {
        "contact_id": "CNT_S03_RHAND_HANDLE",
        "body_part": "right_hand",
        "target_object_id": "PROP_DOOR_HANDLE_01",
        "target_surface": "lever_cylindrical_grip",
        "contact_type": "push",
        "contact_point": { "x": -0.24, "y": 0.98, "z": 2.37 },
        "active": true,
        "grip_strength": 0.6
      }
    ],
    "semantic_summary": "Inherited from Shot 02 end state: door open 75 deg, left foot at threshold, ready to step through."
  }
}
```
