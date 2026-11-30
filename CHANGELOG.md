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

### Fixed
- Ghi nhận mâu thuẫn trong `shot-system/state-handoff.md`: công thức `dt` ở §2 bước 4 ngược với prose §1.3; implementation lấy prose làm chuẩn (`continuous` → `dt = 0`).
- Ghi nhận các phase `step_through_threshold`, `contact_release`, `door_inertia_swing` không nằm trong enum `action_phase`; map sang `swing`, `release`, `follow_through` (tên phase gốc giữ trong `motion_id` + `movement_direction.semantic`).

### Changed
- Môi trường dev: venv `.venv` (Python 3.12) + `jsonschema` 4.26.0.

## [1.1.0] - 2026-11-28

### Added
- 4 JSON Schema Draft 2020-12 trong `motion-blueprint/schemas/`: `motion-blueprint.schema.json`, `motion-event.schema.json`, `physics-constraints.schema.json`, `pose.schema.json`.
- Blueprint mẫu Shot 02: `motion-blueprint/examples/shot-002-open-door.blueprint.json`.
- Đặc tả State Handoff Shot 02 → Shot 03: `shot-system/state-handoff.md`.
- Commit: `e43c843` — `feat(motion-blueprint): add v1.1 Draft 2020-12 schemas, Shot 02 blueprint, and state handoff spec`.
