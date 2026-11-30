# AI Video Production

Hệ thống sản xuất video AI theo từng shot — ưu tiên tính nhất quán nhân vật, môi trường, chuyển động liên tục và tính vật lý thực tế.

Nguồn đặc tả đầy đủ: `SKILL.md` (ai-video-production v1.0.0).

## Mục đích

- Biến ý tưởng sáng tạo hoặc footage nguồn thành video điện ảnh mạch lạc, nhiều shot.
- Hai chế độ: AI Only (tạo toàn bộ bằng AI) và Hybrid (footage nguồn + AI biến đổi).
- Mọi shot thuộc về một production context chung — không coi video nhiều shot là tập hợp các lần generate rời rạc.
- Làm việc theo chế độ guided: AI làm kỹ thuật, con người duyệt ở các mốc quan trọng (5 Gates: Concept, Asset, Storyboard, Shot Generation, Final Video).

## Phase 1 — đã xong (v1.1.0, 2026-11-28)

- 4 JSON Schema Draft 2020-12 trong `motion-blueprint/schemas/`: motion-blueprint, motion-event, physics-constraints, pose.
- Blueprint mẫu: `motion-blueprint/examples/shot-002-open-door.blueprint.json` (SCENE_001_SHOT_002, nhân vật mở cửa).
- Đặc tả State Handoff: `shot-system/state-handoff.md` (Shot 02 → Shot 03).
- Commit: `e43c843` — xem `CHANGELOG.md`.

## Đang làm (branch `muse/ai-video-continuity-shot03-adapter`)

- Continuity Engine: `continuity/handoff_transformer.py` — biến spec state-handoff thành code.
- Shot 03: blueprint `shot-003` — bước qua ngưỡng cửa, 2.0s @ 24fps, physics M3.
- Generation Adapter: `generation-adapter/blueprint_compiler.py` — biên dịch blueprint sang render-payload.
- Script validation blueprint + bộ test đi kèm.

## Cách chạy validation / test

```bash
.venv/bin/python -m unittest discover
.venv/bin/python motion-blueprint/validation/validate_blueprint.py motion-blueprint/examples/shot-002-open-door.blueprint.json
```

- Môi trường: Python 3.12 + venv `.venv`, thư viện `jsonschema` 4.26.0.
- Cài jsonschema: `.venv/bin/pip install jsonschema` (không dùng `pip --user`, không dùng `--break-system-packages`).
- Lưu ý: script `validate_blueprint.py` đang được tạo trong task hiện tại; chạy lệnh validate sau khi file đã có.

## Cấu trúc thư mục

- `asset-management/`, `continuity/`, `generation/`, `motion-blueprint/`, `post-production/`, `quality-control/`, `shot-system/`, `templates/`, `workflows/` — xem chi tiết trong `CLAUDE.md`.
- `motion-blueprint/` gồm: `schemas/`, `examples/`, `motion/`, `physics/`, `pose/`, `validation/`.

## Quy tắc làm việc

- Xem `CLAUDE.md` (git branch `muse/<ten-viec>`, TDD, không push) và `TASK.md` (task hiện tại).
