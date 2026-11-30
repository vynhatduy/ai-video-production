# Changelog

Định dạng theo [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

### Added
- Continuity Engine: `continuity-engine/handoff_transformer.py` (biến spec state-handoff thành code, TDD) + `continuity-engine/build_shot_003.py` (sinh Shot 03 từ handoff).
- Shot 03 blueprint: `motion-blueprint/examples/shot-003-step-through.blueprint.json` (2.0s @ 24fps, physics M3, validate 0 lỗi) + handoff `motion-blueprint/examples/handoff-002-to-003.json`.
- Generation Adapter: `generation-adapter/blueprint_compiler.py` (biên dịch blueprint sang render-payload).
- Script validation blueprint: `motion-blueprint/validation/validate_blueprint.py`.
- Bộ test cho Continuity Engine và Generation Adapter (26 test, toàn bộ pass) + test cho validator (6 test).
- Render payload mẫu: `generation-adapter/examples/shot-002.render-payload.json`, `generation-adapter/examples/shot-003.render-payload.json`.
- 5 file gốc của repo: `CLAUDE.md`, `README.md`, `TASK.md`, `CHANGELOG.md`, `VERSION`.
- Đồng bộ `shot-system/state-handoff.md` theo 3 quyết định đã chốt (2026-11-30): công thức `dt` ở §2 khớp §1.3 (`continuous` → `dt = 0`); ví dụ JSON §3 khớp đầy đủ `handoff-002-to-003.json` (đủ `joints`, `target_surface`, `semantic_summary`); xóa ghi chú chờ quyết định.
- Shot 01 blueprint: `motion-blueprint/examples/shot-001-walk-approach.blueprint.json` (1.8s @ 24fps, physics M2, validate 0 lỗi) + `continuity-engine/build_shot_001.py` + handoff `motion-blueprint/examples/handoff-001-to-002.json`; test chuỗi 3 shot (`continuity-engine/tests/test_shot_chain.py`, 14 test mới), khớp strict 100% cả hai handoff.
- Model Driver: `generation-adapter/drivers/video_model_driver.py` (`format_kling_request`, `format_wan_controlnet_request`, nội suy tuyến tính, `frame_count = round(duration_sec * fps)`: Shot 01 = 43, Shot 02 = 58, Shot 03 = 48) + 30 test + 6 file request ví dụ (`shot-00{1,2,3}.kling-request.json`, `shot-00{1,2,3}.wan-request.json`) + render-payload Shot 01.
- Bộ test toàn suite: 71 test (28 continuity + 7 compiler + 30 driver + 6 validator), toàn bộ pass; cả 3 blueprint validate 0 lỗi.

### Vòng 3 — Vá edge case + Physics Auditor + Sequence Orchestrator (2026-11-30, chưa release, VERSION 1.2.0)

#### Added
- Pre-Render Physics Auditor: `motion-blueprint/validation/physics_auditor.py` (CLI + module, 19 test) — 3 rule: (1) Contact-Prop Spatial Consistency (vị trí tay nắm suy từ quay rigid-body quanh bản lề cửa, ngưỡng 0,10 m); (2) Velocity & Acceleration Continuity (nhảy vận tốc ≤ 2,5 m/s/frame, gia tốc theo `max_linear_accel_mps2` 4,5 m/s² của blueprint, kiểm tra cả ranh giới handoff); (3) Joint & Prop Mechanical Limits (góc prop trong `[min_limit, max_limit]` của `object_kinematics`). Output có cấu trúc `{passed, errors, warnings, rules, violations, metrics}`, phân biệt error/warning; exit 0/1/2.
- Multi-Shot Sequence Orchestrator: `pipeline/orchestrate_sequence.py` (CLI + module, 12 test) — nhận blueprint theo thứ tự + model (kling/wan/both), tuần tự validate schema → physics audit → sinh handoff + verify khớp strict 100% start pose shot kế tiếp → biên dịch render-payload → xuất request model; xuất `pipeline/output/sequence-manifest.json` (thứ tự shot, tổng 6,2 s, tổng 149 frame, đường dẫn từng payload, trạng thái PASS từng bước). Tái sử dụng validator, handoff_transformer, blueprint_compiler, video_model_driver, physics_auditor (load bằng `importlib` theo đường dẫn file, không sửa `sys.path`).
- Kết quả mẫu của orchestrator trong `pipeline/output/` (12 file: 3 render-payload, 3 kling-request, 3 wan-request, 2 handoff, sequence-manifest.json) — SEQUENCE PASS, khớp strict 100% cả 2 handoff, Δv handoff 0,0 m/s; handoff/payload/request sinh ra giống hệt (byte-identical) các file ví dụ đã commit.
- Test mới vòng 3: 43 test (driver edge cases 6, compiler initial-state 6, auditor 19, orchestrator 12); toàn suite 114 test, toàn bộ pass.

#### Fixed
- Kling `end_frame` segment cuối vượt frame cuối: `_clamp_frame()` trong `generation-adapter/drivers/video_model_driver.py` clamp mọi segment về [0, `frame_count`-1] (Shot 01: 43→42, Shot 02: 58→57, Shot 03: 48→47); các segment giữa giữ nguyên frame biên chung theo thiết kế. Wan đã đúng (`range(frame_count)`), không đổi code, chỉ khóa bằng test.
- Compiler bỏ summary t=0: phase đầu tiên của `temporal_phase_prompts` có thêm `initial_state_cue` = `pose_timeline[0].semantic_summary`, đồng thời prepend `"Initial state: …"` vào prompt phase 1 (đặc biệt Shot 03: cửa đã mở 75°, tay còn trên tay nắm). Regenerate đủ 9 file ví dụ (3 render-payload + 3 kling-request + 3 wan-request).
- TASK.md: bỏ dấu [x] sai ở tiêu chí push (push CHƯA xong — push qua moma-dev thất bại do HTTPS cần username; user push thủ công từ terminal).

### Fixed
- Ghi nhận mâu thuẫn trong `shot-system/state-handoff.md`: công thức `dt` ở §2 bước 4 ngược với prose §1.3; implementation lấy prose làm chuẩn (`continuous` → `dt = 0`).
- Ghi nhận các phase `step_through_threshold`, `contact_release`, `door_inertia_swing` không nằm trong enum `action_phase`; map sang `swing`, `release`, `follow_through` (tên phase gốc giữ trong `motion_id` + `movement_direction.semantic`).
- Đã chốt và sửa (2026-11-30): công thức `dt` trong `state-handoff.md` §2 đã sửa khớp §1.3; ví dụ JSON §3 đã bổ sung đủ `joints`, `target_surface`, `semantic_summary`.
- `handoff_transformer.py`: bỏ chuỗi `semantic_summary` hard-code (nhắc Shot 02/cửa 75°), kế thừa summary từ end pose nguồn; fallback tổng quát không nhắc tên shot/cửa.
- Shot 02: pose t=0 `POSE_S02_00_READY` → `POSE_S02_00_START` (quy ước chuẩn của transformer/Shot 03, cập nhật cả `motion_timeline[0].start_pose_id`); `source_handoff_id` sang dạng đầy đủ `HANDOFF_SCENE_001_SHOT_001_TO_SCENE_001_SHOT_002`.
- Shot 03: `semantic_summary` pose t=0 đổi thành summary end pose Shot 02 để khớp strict `handoff-002-to-003`.

### Changed
- Môi trường dev: venv `.venv` (Python 3.12) + `jsonschema` 4.26.0.

## [1.1.0] - 2026-11-28

### Added
- 4 JSON Schema Draft 2020-12 trong `motion-blueprint/schemas/`: `motion-blueprint.schema.json`, `motion-event.schema.json`, `physics-constraints.schema.json`, `pose.schema.json`.
- Blueprint mẫu Shot 02: `motion-blueprint/examples/shot-002-open-door.blueprint.json`.
- Đặc tả State Handoff Shot 02 → Shot 03: `shot-system/state-handoff.md`.
- Commit: `e43c843` — `feat(motion-blueprint): add v1.1 Draft 2020-12 schemas, Shot 02 blueprint, and state handoff spec`.
