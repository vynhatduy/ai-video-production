"""Synthetic mini sequence (2 shots, fps 10) for the preview/renderer tests.

Kept independent from pipeline/output so tests do not break when the real
sample data is regenerated. Values are chosen so every rule is checkable.
"""

import json
import pathlib


def _payload(shot_id, duration, fps, angle_keys, yaw0, yaw1, door_pos=(1.0, 0.0, 3.0)):
    return {
        "global_scene_lock": {
            "shot_id": shot_id,
            "environment_id": "ENV_TEST_CORRIDOR",
            "duration_sec": duration,
            "fps": fps,
            "props": {
                "PROP_DOOR_01": {
                    "object_id": "PROP_DOOR_01",
                    "initial_state": "closed",
                    "final_state": "open",
                    "initial_angle_deg": 0,
                    "final_angle_deg": 90,
                    "position": {"x": door_pos[0], "y": door_pos[1], "z": door_pos[2]},
                },
                "PROP_DOOR_HANDLE_01": {
                    "object_id": "PROP_DOOR_HANDLE_01",
                    "initial_state": "up",
                    "final_state": "down",
                    "initial_angle_deg": 0,
                    "final_angle_deg": -40,
                    "position": {"x": 1.8, "y": 1.0, "z": 3.0},
                },
            },
        },
        "temporal_phase_prompts": [
            {
                "motion_id": "MOT_A",
                "action_name": "walk",
                "action_phase": "approach",
                "start_time_sec": 0.0,
                "end_time_sec": duration / 2,
                "start_frame": 0,
                "end_frame": round(duration / 2 * fps),
                "prompt": "Initial state: standing. <script>alert(1)</script> & walk",
                "initial_state_cue": "Standing <b>still</b>",
            },
            {
                "motion_id": "MOT_B",
                "action_name": "walk",
                "action_phase": "contact",
                "start_time_sec": duration / 2,
                "end_time_sec": duration,
                "start_frame": round(duration / 2 * fps),
                "end_frame": round(duration * fps),
                "prompt": "second phase",
            },
        ],
        "spatial_control_tracks": {
            "root_trajectory": [
                {"timestamp_sec": 0.0, "frame": 0, "position": {"x": 0.0, "y": 0.0, "z": 0.0}, "orientation": {"yaw": yaw0}},
                {"timestamp_sec": duration, "frame": round(duration * fps), "position": {"x": 0.0, "y": 0.0, "z": 1.0}, "orientation": {"yaw": yaw1}},
            ],
            "prop_angle_tracks": {
                "PROP_DOOR_01": angle_keys,
                "PROP_DOOR_HANDLE_01": [{"timestamp_sec": 0.0, "frame": 0, "angle_deg": 0}],
            },
            "contact_tracks": {
                "CNT_RHAND": [
                    {"timestamp_sec": duration / 2, "frame": round(duration / 2 * fps), "body_part": "right_hand", "target_object_id": "PROP_DOOR_HANDLE_01", "contact_type": "touch", "contact_point": {"x": 1.8, "y": 1.0, "z": 3.0}, "active": True},
                    {"timestamp_sec": duration, "frame": round(duration * fps), "body_part": "right_hand", "target_object_id": "PROP_DOOR_HANDLE_01", "contact_type": "touch", "contact_point": {"x": 1.8, "y": 1.0, "z": 3.0}, "active": False},
                ],
                "CNT_LFOOT": [
                    {"timestamp_sec": 0.0, "frame": 0, "body_part": "left_foot", "target_object_id": "FLOOR", "contact_type": "ground_support", "contact_point": {"x": -0.1, "y": 0.0, "z": 0.0}, "active": True},
                ],
            },
        },
        "physics_negative_constraints": [
            {"constraint": "No foot sliding <img src=x onerror=alert(2)>", "reason": "balance", "source": "CNT_LFOOT"}
        ],
    }


def write_sequence(directory, *, fps=10, durations=(1.0, 0.5), physics_status=("PASS", "PASS"),
                   transition_status="PASS", manifest_extra=None, frame_counts=None, total_frames=None):
    """Write manifest + payloads into ``directory``; returns the manifest path."""
    directory = pathlib.Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    shots = []
    angle_keys = [
        [{"timestamp_sec": 0.0, "frame": 0, "angle_deg": 0}, {"timestamp_sec": 0.5, "frame": 5, "angle_deg": 0}, {"timestamp_sec": 1.0, "frame": 10, "angle_deg": 80}],
        [{"timestamp_sec": 0.0, "frame": 0, "angle_deg": 80}, {"timestamp_sec": 0.5, "frame": 5, "angle_deg": 90}],
    ]
    for i, duration in enumerate(durations):
        sid = f"SEQ_TEST_SHOT_{i + 1:03d}"
        payload_path = directory / f"shot-{i + 1:03d}.render-payload.json"
        payload_path.write_text(json.dumps(_payload(sid, duration, fps, angle_keys[i % 2], 0, 10 * (i + 1))))
        n = (frame_counts or [round(d * fps) for d in durations])[i]
        shots.append({
            "shot_id": sid,
            "order": i + 1,
            "duration_sec": duration,
            "fps": fps,
            "frame_count": n,
            "render_payload_path": str(payload_path),
            "validation": {
                "schema": {"status": "PASS", "errors": []},
                "physics": {"status": physics_status[i], "errors": 0 if physics_status[i] == "PASS" else 2, "warnings": 1},
            },
        })
    manifest = {
        "sequence_id": "SEQ_TEST",
        "shots": shots,
        "transitions": [{
            "source_shot_id": shots[0]["shot_id"],
            "target_shot_id": shots[1]["shot_id"],
            "strict_match": True,
            "status": transition_status,
            "physics": {"status": transition_status, "errors": 0, "warnings": 0},
        }],
        "total_duration_sec": sum(durations),
        "total_frames": total_frames if total_frames is not None else sum(s["frame_count"] for s in shots),
        "shot_count": len(shots),
        "overall_status": "PASS",
    }
    manifest.update(manifest_extra or {})
    path = directory / "sequence-manifest.json"
    path.write_text(json.dumps(manifest, indent=2))
    return path
