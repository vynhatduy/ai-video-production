# TASK.md — Branch `muse/ai-video-continuity-shot03-adapter`

Task hiện tại: Continuity Engine + Shot 03 + Generation Adapter, tiếp nối bằng đồng bộ state-handoff (3 quyết định đã chốt 2026-11-30), Shot 01 khép kín 3-Shot Pipeline, Model Driver Kling/Wan, và push branch lên remote.

## Bối cảnh

- Phase 1 (v1.1.0, commit `e43c843`, 2026-11-28) đã xong: 4 schema Draft 2020-12, blueprint Shot 02, spec state-handoff Shot 02 → Shot 03.
- Shot 02 (`SCENE_001_SHOT_002`): nhân vật mở cửa; cuối shot cửa mở 75°, tay phải còn trên tay nắm, chân trái ở ngưỡng cửa.
- Shot 03 (`SCENE_001_SHOT_003`): nhân vật bước qua ngưỡng cửa — phải kế thừa đúng trạng thái cuối Shot 02.

## 4 bước (vòng 1)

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

## Vòng 2 — Đồng bộ + Shot 01 + Model Driver + Push (2026-11-30)

### 3 quyết định đã chốt (user xác nhận)
1. **Continuity `dt`:** giữ logic `continuous -> dt = 0` trong `handoff_transformer.py`; sửa tài liệu §2 cho khớp §1.3 (`dt > 0` chỉ cho `jump_cut` / `ellipsis`).
2. **Action Phase Enum:** giữ nguyên enum chuẩn của `motion-event.schema.json` (`swing`, `release`, `follow_through`); mô tả cụ thể lưu trong `event_id` và `semantic_summary`.
3. **Handoff Schema:** giữ đầy đủ `joints`, `target_surface`, `semantic_summary` như trong `handoff-002-to-003.json`; ví dụ JSON §3 đã cập nhật khớp cấu trúc đầy đủ.

### Bước 1 — Đồng bộ `shot-system/state-handoff.md`
- Sửa công thức §2 bước 4; cập nhật khối JSON ví dụ §3; xóa ghi chú chờ quyết định tạm thời.

### Bước 2 — Shot 01: `motion-blueprint/examples/shot-001-walk-approach.blueprint.json`
- 1.8s @ 24fps, physics M2; đi bộ z −0.35 → 1.0, dừng trước cửa, yaw 0, vận tốc cuối 0, cửa `closed_latched` 0°.
- `handoff-001-to-002.json` khớp strict 100% với Start State t=0.0 của Shot 02 (full dict).
- Test chuỗi 3 shot: `continuity-engine/tests/test_shot_chain.py` (14 test mới).

### Bước 3 — Model Driver: `generation-adapter/drivers/video_model_driver.py`
- `format_kling_request(render_payload)`: multi-keyframe prompt segments, camera control, negative prompt từ `physics_negative_constraints`.
- `format_wan_controlnet_request(render_payload)`: prompt tổng hợp + frame-by-frame pose/trajectory, nội suy tuyến tính, `frame_count = round(duration_sec * fps)` (Shot 01 = 43, Shot 02 = 58, Shot 03 = 48); frame cuối không đạt `duration_sec`.
- Ví dụ: `generation-adapter/examples/shot-00{1,2,3}.kling-request.json`, `shot-00{1,2,3}.wan-request.json`.

### Bước 4 — Kiểm thử, Commit & Push
- Toàn bộ suite 71 test pass; cả 3 blueprint validate 0 lỗi; push branch `muse/ai-video-continuity-shot03-adapter` lên remote (user yêu cầu rõ).

## Tiêu chí xong

- [x] `shot-002-open-door.blueprint.json` validate 0 lỗi.
- [x] `handoff-002-to-003.json` đúng spec `state-handoff.md`.
- [x] Shot 03 blueprint validate 0 lỗi.
- [x] Có render-payload cho Shot 02 + Shot 03.
- [x] Toàn bộ test pass vòng 1 (26 test: handoff 13, compiler 7, validator 6).
- [x] `state-handoff.md` đồng bộ theo 3 quyết định đã chốt (dt, enum, handoff đầy đủ).
- [x] Shot 01 blueprint validate 0 lỗi; `handoff-001-to-002` khớp strict 100% Shot 02 t=0.0; `handoff-002-to-003` khớp strict 100% Shot 03 t=0.0.
- [x] Model Driver Kling/Wan + 6 file request ví dụ; frame count 43/58/48.
- [x] Toàn bộ test pass vòng 2 (71 test: continuity 28, compiler 7, driver 30, validator 6).
- [x] Push branch `muse/ai-video-continuity-shot03-adapter` lên remote.

## 2 điểm đã chốt xong (vòng 1 phát hiện, vòng 2 sửa dứt điểm)

### (a) Công thức `dt` trong state-handoff.md §2 bước 4 (đã sửa 2026-11-30)
- Prose §1.3: cut `continuous` là zero frame-gap (vị trí giữ nguyên), chỉ khi khai báo micro-gap `dt` mới dịch chuyển `pos + v * dt`.
- Code §2 cũ viết: `dt = gap_sec if continuity_type == "continuous" else 0.0` — ngược lại. Đã sửa tài liệu thành `dt = 0.0 if continuity_type == "continuous" else gap_sec`; code vốn đã đúng theo prose.
- Transformer cũng bỏ chuỗi `semantic_summary` hard-code, kế thừa summary từ end pose nguồn.

### (b) Tên phase nhiệm vụ không nằm trong enum `action_phase` (đã chốt mapping)
- Các phase `step_through_threshold`, `contact_release`, `door_inertia_swing` KHÔNG có trong enum `action_phase` của `motion-event.schema.json`.
- Enum hiện có gồm: `preparation`, `approach`, `hand_approach`, `hand_contact`, `grip`, `handle_rotation`, `door_movement`, `release`, `weight_transfer`, `swing`, `foot_contact`, `recovery`, `follow_through`, `custom`.
- Mapping đã chốt (ghi rõ trong blueprint Shot 03 qua `motion_id` + `movement_direction.semantic`): `step_through_threshold` → `swing`; `contact_release` → `release`; `door_inertia_swing` → `follow_through`.

## Lưu ý mở (không chặn)
- Kling `end_frame` phase cuối Shot 02 = 58 (= frame_count, vượt chỉ số frame cuối 57) — driver copy nguyên văn từ payload/compiler; nếu Kling yêu cầu end_frame inclusive thì cần chốt lại ở compiler.
- Frame cuối Shot 02 (t=2.375s) giữ grip 0.9 thay vì 0.6 cuối — hệ quả trực tiếp của quy ước `round(duration*fps)`, đã có test khóa hành vi.
- Compiler chỉ gắn `semantic_summary` của end pose vào prompt phase nên summary t=0 của Shot 03 không đi vào payload.
