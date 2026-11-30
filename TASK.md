# TASK.md — Branch `muse/ai-video-continuity-shot03-adapter`

Task hiện tại: Continuity Engine + Shot 03 + Generation Adapter.

## Bối cảnh

- Phase 1 (v1.1.0, commit `e43c843`, 2026-11-28) đã xong: 4 schema Draft 2020-12, blueprint Shot 02, spec state-handoff Shot 02 → Shot 03.
- Shot 02 (`SCENE_001_SHOT_002`): nhân vật mở cửa; cuối shot cửa mở 75°, tay phải còn trên tay nắm, chân trái ở ngưỡng cửa.
- Shot 03 (`SCENE_001_SHOT_003`): nhân vật bước qua ngưỡng cửa — phải kế thừa đúng trạng thái cuối Shot 02.

## 4 bước

### Bước 1 — Audit
- Rà soát toàn bộ repo: schema, blueprint Shot 02, spec state-handoff, thư mục còn thiếu.
- Kết quả audit: thiếu 5 file gốc — `CLAUDE.md`, `README.md`, `TASK.md`, `CHANGELOG.md`, `VERSION` (đã tạo trong task này).

### Bước 2 — Continuity Engine: `continuity-engine/handoff_transformer.py`
- Biến pseudo-code trong `shot-system/state-handoff.md` §2 thành code Python thật.
- Input: blueprint Shot 02 + `continuity_type` + `gap_sec`. Output: `handoff-002-to-003.json` đúng spec.
- Test: TDD, đỏ → xanh, chạy bằng `.venv/bin/python -m unittest discover`.

### Bước 3 — Shot 03 blueprint: `motion-blueprint/examples/shot-003-step-through.blueprint.json`
- Thời lượng 2.0s @ 24fps, physics mức M3 (contact + object interaction).
- Start state lấy từ handoff Shot 02 → Shot 03 (cửa mở 75°, tay phải trên tay nắm, chân trái ở ngưỡng).
- Phải validate 0 lỗi theo 4 schema Draft 2020-12.

### Bước 4 — Generation Adapter: `generation-adapter/blueprint_compiler.py`
- Biên dịch blueprint (Shot 02 + Shot 03) sang render-payload cho model sinh video.
- Adapter khai báo rõ: input hỗ trợ, constraint không hỗ trợ, giới hạn thời lượng, khả năng motion-control.

## Tiêu chí xong

- [x] `shot-002-open-door.blueprint.json` validate 0 lỗi.
- [x] `handoff-002-to-003.json` đúng spec `state-handoff.md`.
- [x] Shot 03 blueprint validate 0 lỗi.
- [x] Có render-payload cho Shot 02 + Shot 03.
- [x] Toàn bộ test pass (26 test: handoff 13, compiler 7, validator 6).

## 2 điểm cần lưu ý (đã phát hiện khi audit)

### (a) Công thức `dt` trong state-handoff.md §2 bước 4 bị ngược với prose §1.3
- Prose §1.3: cut `continuous` là zero frame-gap (vị trí giữ nguyên), chỉ khi khai báo micro-gap `dt` mới dịch chuyển `pos + v * dt`.
- Code §2 bước 4 viết: `dt = gap_sec if continuity_type == "continuous" else 0.0` — ngược lại: continuous lại áp gap, còn non-continuous lại dt = 0.
- Quyết định: implementation lấy PROSE làm chuẩn — `continuous` → `dt = 0`; chỉ khi `continuity_type` khác `continuous` và có `gap_sec` mới áp `dt = gap_sec`.

### (b) Tên phase nhiệm vụ không nằm trong enum `action_phase`
- Các phase `step_through_threshold`, `contact_release`, `door_inertia_swing` KHÔNG có trong enum `action_phase` của `motion-event.schema.json`.
- Enum hiện có gồm: `preparation`, `approach`, `hand_approach`, `hand_contact`, `grip`, `handle_rotation`, `door_movement`, `release`, `weight_transfer`, `swing`, `foot_contact`, `recovery`, `follow_through`, `custom`.
- Mapping bắt buộc (ghi rõ trong blueprint Shot 03 qua `motion_id` + `movement_direction.semantic`): `step_through_threshold` → `swing`; `contact_release` → `release`; `door_inertia_swing` → `follow_through`.
