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
