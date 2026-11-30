# Motion Library (Phase 2, Bước 1)

Thư viện các đoạn chuyển động tái sử dụng: mỗi template là một đoạn
chuyển động (walk / sit to stand / reach and grasp) dạng JSON với
placeholder `{{tên}}`; loader render template thành fragment rồi bọc
thành blueprint đầy đủ, đúng schema Motion Blueprint v1.1.0.

## File

- `templates/walk_segment.template.json` — đoạn đi bộ thẳng về phía mục
  tiêu, tách từ Shot 01. `n_steps = max(1, round(distance_m / 0.58))`;
  `duration = n_steps * 0.6 + 0.6`. Sinh `START + (n-1) MID_STEP +
  LAST_STEP + ARRIVED` và 2 motion (`approach` bell 0.95/1.1 +
  `recovery` decel 0.32/0.65).
- `templates/sit_to_stand.template.json` — đứng lên từ ghế ngồi.
  **PROVISIONAL — CHƯA ĐO** (xem dưới).
- `templates/reach_and_grasp.template.json` — với tay tới và nắm lấy vật,
  tách từ 3 phase đầu của Shot 02 (0.95 s). Chỉ tay phải.
- `library_loader.py` — loader + 3 builder (stdlib only).
- `tests/test_library_loader.py` — 24 test (TDD đỏ → xanh).

## API (`library_loader.py`, chỉ trả dict, không ghi file)

```python
list_templates(template_dir=None) -> list[str]
load_template(name, template_dir=None) -> dict          # thô, còn {{...}}
render_template(name, params, template_dir=None) -> dict  # fragment đã render
build_blueprint(template_name, params, shot_id, scene_id=None,
                duration_sec=None, fps=24,
                character_id="CHAR_PROTAGONIST_01", asset_version="v1.0.0",
                environment_id="ENV_OFFICE_HALLWAY_01",
                template_dir=None) -> dict
build_walk_segment(*, shot_id, distance_m, start_x=0.0, start_z=0.0,
                   yaw_deg=0.0, target_label="PROP_DOOR_01", ...) -> dict
build_sit_to_stand(*, shot_id, chair_position, chair_id="PROP_CHAIR_01",
                   stand_target_z=None, duration_sec=1.2, ...) -> dict
build_reach_and_grasp(*, shot_id, target_object_id, target_position,
                      target_state_before="neutral",
                      target_state_after="grasped", hand="right_hand",
                      duration_approach_sec=0.5, duration_contact_sec=0.2,
                      duration_grip_sec=0.25, grip_strength=0.85, ...) -> dict
```

Placeholder chỉ dùng `{{tên}}` (regex stdlib, không dùng `$`), chỉ ở vị
trí value. `render_template` raise `TemplateError` khi còn `{{...}}`
chưa resolve (thiếu tham số) hoặc có tham số thừa. Loader chỉ kiểm tra:
ID đúng pattern, timestamp đơn điệu tăng, pose ref tồn tại.
Validate schema đầy đủ và audit vật lý là việc của caller
(`motion-blueprint/validation/validate_blueprint.py`,
`physics_auditor.py`).

ID theo tag shot, khớp `continuity-engine/handoff_transformer._shot_tag`:
`SCENE_001_SHOT_004` → tag `S04` → `POSE_S04_00_START`, …

Validation block của blueprint sinh ra: `pending` + 5 rules `true` +
`human_review_required: true` (như template mới / bootstrap).
`physics_level` nằm trong `physics_constraints.physics_level`
(M2 walk/sit, M3 reach), không ở metadata.

## Quy ước tọa độ

World, Y-up, mét. `yaw=0` đi +Z; vector hướng đi
`(sin yaw, 0, cos yaw)`. Root `y` giữ `0.0` (root là hình chiếu pelvis).
Chân trụ `z = root z − 0.14` (y=0, planted), chân bước `z = root z + 0.14`
(y≈0.10, lifted, contact `active=false` nhưng vẫn giữ entry);
`FOOT_LATERAL_M = 0.14`.

## ⚠️ sit_to_stand — PROVISIONAL, CHƯA ĐO

Không có dữ liệu đo ngồi–đứng nào trong Shot 01–03. Mọi hằng số của
template này là **khởi điểm chưa đo, chỉ dùng cho prototype**:

- torso nghiêng ~15–20° khi `RISING` (lấy 18°), `max_torso_lean_deg`
  nới 18° → 25°; tốc độ `weight_transfer` bell 0.3/0.5,
  `preparation` decel 0.3/0.5; tổng thời gian mặc định 1.2 s
  (`RISING` ở giữa).
- Chân giữ nguyên vị trí trong suốt quá trình; tay/cao độ vai
  (1.15 → 1.30 → 1.42 m) là ước lượng.
- `chair_position` phải là **điểm tiếp xúc ghế** `{x, y, z}` (nên cho
  `y` ≈ cao độ mặt ghế, ví dụ 0.45), vì contact lean torso→ghế phải
  nằm trong 0.10 m của vị trí này theo Rule 1 của physics auditor.
- Contact lean torso→ghế `active` khi ngồi, `false` sau khi đứng.

Cần đo lại (góc nghiêng torso, tốc độ nâng, vị trí chân/tay, thời gian)
trước khi dùng cho render chính thức. Field `"provisional": true` chỉ
tồn tại ở cấp template, **không bao giờ** được đưa vào blueprint
(schema cấm `additionalProperties`).

## Chạy test

```bash
.venv/bin/python -m unittest discover -s motion-library/tests -t motion-library/tests
```

Blueprint sinh ra đã được kiểm bằng validator/auditor thật trong test
(`validate_instance` 0 lỗi + `audit_blueprint` 0 error) cho walk
(D=1.35 khớp Shot 01, D=2.9, yaw 90°), sit_to_stand và reach_and_grasp
(tay nắm cửa `PROP_DOOR_HANDLE_01` và vật thường `PROP_MUG_01`).
