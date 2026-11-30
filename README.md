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

## Vòng 3 — đã xong (v1.2.0, 2026-11-30, chưa push)

- Vá 2 edge case: Kling `end_frame` segment cuối clamp về `frame_count - 1` (Shot 01: 42, Shot 02: 57, Shot 03: 47); phase đầu render-payload có thêm `initial_state_cue` = summary t=0 kế thừa từ handoff.
- Pre-Render Physics Auditor: `motion-blueprint/validation/physics_auditor.py` — 3 rule (contact-prop, vận tốc/gia tốc, giới hạn góc bản lề), CLI + module.
- Multi-Shot Sequence Orchestrator: `pipeline/orchestrate_sequence.py` — chạy toàn chuỗi Shot 01→02→03 (validate schema, audit vật lý, sinh handoff khớp strict 100%, biên dịch payload, xuất request Kling/Wan) và ghi `pipeline/output/sequence-manifest.json` (tổng 6,2 s, 149 frame, SEQUENCE PASS).
- Toàn suite 114 test pass; VERSION 1.2.0. Push CHƯA xong — user push thủ công từ terminal (xem `TASK.md`).

## Dựng video cục bộ: xem trước rồi mới render (FFmpeg, không gọi API cloud)

```bash
# 1) Sinh trang xem trước cả chuỗi shot (HTML tự chứa, không CDN) rồi mở bằng trình duyệt để kiểm
.venv/bin/python cli.py preview pipeline/output/sequence-manifest.json -o pipeline/output/sequence-preview.html
# 2) Duyệt (ghi preview-approved.json khớp sha256 manifest; manifest đổi thì phải duyệt lại)
.venv/bin/python cli.py approve pipeline/output/sequence-manifest.json
# 3) Render cục bộ bằng FFmpeg (shot-001.mp4 ... + final-sequence.mp4) hoặc chỉ xuất frame + script
.venv/bin/python cli.py render-ffmpeg pipeline/output/sequence-manifest.json --output-dir pipeline/output/video [--script-only] [--bo-qua-duyet]
bash pipeline/output/render_local_ffmpeg.sh   # script độc lập, chạy được trên máy khác có ffmpeg
```

- `sequence-preview.html`: thanh tua + Play/Pause, vạch Handoff, mặt bằng 2D (nhân vật, yaw, góc cửa, góc tay nắm, điểm chạm theo `active`), initial_state_cue / prompt phase / physics_negative_constraints, trạng thái kiểm định (FAIL hiện banner đỏ), ô lệnh FFmpeg có nút Chép.
- Mọi số liệu (số shot, thời lượng, fps, độ phân giải, góc, điểm chạm) đọc từ manifest + render-payload; mặc định 1280x720 @ 24 fps chỉ khi manifest không ghi.
- Số frame mỗi shot = `round(thời lượng × fps)` (nửa lên). Lấy mẫu nửa mở: frame `k` của shot lấy tại `t = k/fps`, frame đầu shot sau chính là trạng thái handoff nên chỉ tính một lần (mẫu 43 + 58 + 48 = 149 frame = `total_frames`). Nội suy tuyến tính giữa keyframe; điểm chạm `active` là hàm bậc thang.
- Nối chuỗi dùng `-c copy` khi các shot cùng codec/độ phân giải/fps/pix_fmt (kiểm bằng ffprobe), lệch thì tự nén lại và ghi vào `render-report.json`. Không có ffmpeg: chỉ xuất frame + script.
- Adapter cloud (Wan/Kling) vẫn còn trong repo, chỉ dùng khi yêu cầu rõ. File sinh ra trong `pipeline/output/` không commit.

## Unified CLI: một `cli.py`, 9 subcommand (v1.3.0)

Cloud pipeline + dựng cục bộ FFmpeg chung một entry point (gộp từ CLI 6 lệnh cloud vòng 4 và CLI 3 lệnh local Preview-Before-Render; giữ nguyên hành vi cả 2 bên). Các lệnh dưới đây đều đã chạy thử thật:

```bash
# Cloud: validate / audit / handoff / compile / sequence / render
.venv/bin/python cli.py validate motion-blueprint/examples/shot-002-open-door.blueprint.json
.venv/bin/python cli.py audit motion-blueprint/examples/shot-001-walk-approach.blueprint.json --next motion-blueprint/examples/shot-002-open-door.blueprint.json
.venv/bin/python cli.py handoff motion-blueprint/examples/shot-001-walk-approach.blueprint.json --target-id SCENE_001_SHOT_002 -o /tmp/handoff-001-to-002.json
.venv/bin/python cli.py compile motion-blueprint/examples/shot-001-walk-approach.blueprint.json --model kling --output-dir /tmp/compile
.venv/bin/python cli.py sequence motion-blueprint/examples/shot-001-walk-approach.blueprint.json motion-blueprint/examples/shot-002-open-door.blueprint.json motion-blueprint/examples/shot-003-step-through.blueprint.json --models kling wan --output-dir /tmp/seq
.venv/bin/python cli.py render pipeline/output/sequence-manifest.json --model kling --dry-run
# Local FFmpeg: xem trước rồi mới render (chi tiết ở mục trên)
.venv/bin/python cli.py preview pipeline/output/sequence-manifest.json -o pipeline/output/sequence-preview.html
.venv/bin/python cli.py approve pipeline/output/sequence-manifest.json
.venv/bin/python cli.py render-ffmpeg pipeline/output/sequence-manifest.json --output-dir pipeline/output/video [--script-only] [--bo-qua-duyet]
```

- `handoff` dùng `--target-id` (alias `--next-shot-id` tương thích `handoff_transformer.main`); `--bootstrap` ghi thêm bootstrap blueprint. Handoff sinh ra byte-identical file ví dụ đã commit.
- `render` mặc định dry-run (không gọi mạng); `--live` mới gửi thật (cần `*_API_KEY` + `*_API_BASE_URL`).
- Exit code: 0 ok; 1 lỗi nghiệp vụ (schema-invalid, audit có error, sequence FAIL, render request thiếu/report FAIL); 2 lỗi dùng/thiếu file/JSON hỏng/model sai/thiếu flag; 3 chỉ render-ffmpeg chưa duyệt; 4 chỉ render-ffmpeg lỗi render. Xem `python3 cli.py --help`.

## Cách chạy validation / test

```bash
# Toàn bộ test theo từng suite (thư mục có gạch ngang nên discover -t . không dùng được):
.venv/bin/python -m unittest discover -s continuity-engine/tests -t continuity-engine/tests
.venv/bin/python -m unittest discover -s generation-adapter/tests -t generation-adapter/tests
.venv/bin/python -m unittest discover -s generation-adapter/drivers/tests -t generation-adapter/drivers/tests
.venv/bin/python -m unittest discover -s motion-blueprint/validation/tests -t motion-blueprint/validation/tests
.venv/bin/python -m unittest discover -s pipeline/tests -t pipeline/tests
# Validate / audit / orchestrate một chuỗi:
.venv/bin/python motion-blueprint/validation/validate_blueprint.py motion-blueprint/examples/shot-002-open-door.blueprint.json
.venv/bin/python motion-blueprint/validation/physics_auditor.py motion-blueprint/examples/shot-001-walk-approach.blueprint.json motion-blueprint/examples/shot-002-open-door.blueprint.json motion-blueprint/examples/shot-003-step-through.blueprint.json
.venv/bin/python pipeline/orchestrate_sequence.py motion-blueprint/examples/shot-001-walk-approach.blueprint.json motion-blueprint/examples/shot-002-open-door.blueprint.json motion-blueprint/examples/shot-003-step-through.blueprint.json --model both --output-dir pipeline/output
```

- Môi trường: Python 3.12 + venv `.venv`, thư viện `jsonschema` 4.26.0.
- Cài jsonschema: `.venv/bin/pip install jsonschema` (không dùng `pip --user`, không dùng `--break-system-packages`).
- Lưu ý: script `validate_blueprint.py` đang được tạo trong task hiện tại; chạy lệnh validate sau khi file đã có.

## Cấu trúc thư mục

- `asset-management/`, `continuity/`, `generation/`, `motion-blueprint/`, `post-production/`, `quality-control/`, `shot-system/`, `templates/`, `workflows/` — xem chi tiết trong `CLAUDE.md`.
- `motion-blueprint/` gồm: `schemas/`, `examples/`, `motion/`, `physics/`, `pose/`, `validation/`.

## Quy tắc làm việc

- Xem `CLAUDE.md` (git branch `muse/<ten-viec>`, TDD, không push) và `TASK.md` (task hiện tại).
