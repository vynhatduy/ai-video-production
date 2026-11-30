# CLAUDE.md — AI Video Production

Hướng dẫn làm việc cho agent trong repo này. Đọc file này trước khi sửa bất kỳ file nào.

## 1. Phạm vi

- Làm việc CHỈ trong `/srv/mcp-muse/ai-video-production`.
- Không sửa file ngoài repo này. Không dùng `set_config_value`.
- Không xóa file/thư mục. Không cài package hệ thống. Không push git.

## 2. Cấu trúc thư mục

- `SKILL.md` — đặc tả hệ thống (skill ai-video-production v1.0.0).
- `asset-management/` — character-bible, character-reference, environment-bible, prop-bible, style-bible.
- `continuity/` — camera, character, environment, motion consistency + physical-rules.
- `generation/` — image-generation, video-generation, prompt-engineering, model-adapters.
- `motion-blueprint/` — `schemas/`, `examples/`, `motion/`, `physics/`, `pose/`, `validation/`.
- `pipeline/` — `orchestrate_sequence.py` (multi-shot orchestrator), `output/` (kết quả mẫu: payloads, requests, handoffs, `sequence-manifest.json`), `tests/`.
- `post-production/` — audio, editing, export.
- `quality-control/` — physics-validation, shot-review, temporal-quality, visual-quality.
- `shot-system/` — shot-specification, storyboard, keyframe-planning, motion-reference, state-handoff.
- `templates/` — character, project, review, shot template.
- `workflows/` — ai-only, hybrid-video, guided-approval, shot-production.

## 3. Git

- Branch làm việc: `muse/<ten-viec>`. Không đổi branch khi chưa được yêu cầu.
- Commit nhỏ, message rõ ràng theo từng bước. Không commit lên main.
- Không push git khi chưa được user yêu cầu rõ ràng.

## 4. TDD

- Viết test TRƯỚC khi viết code (đỏ → xanh → refactor).
- Chạy lại toàn bộ test sau mỗi thay đổi.
- Tối đa 3 vòng tự sửa lỗi; quá 3 vòng thì dừng và báo cáo.

## 5. Môi trường Python

- Python 3.12, venv `.venv` trong project.
- Cài jsonschema: `.venv/bin/pip install jsonschema` (đã có 4.26.0).
- KHÔNG dùng `pip --user` (PEP 668 chặn) và KHÔNG dùng `--break-system-packages`.
- Chạy test theo từng suite (thư mục có gạch ngang nên `discover -t .` không dùng được): `.venv/bin/python -m unittest discover -s continuity-engine/tests -t continuity-engine/tests` (tương tự cho `generation-adapter/tests`, `motion-blueprint/validation/tests`, `pipeline/tests`).
- Validate blueprint: `.venv/bin/python motion-blueprint/validation/validate_blueprint.py <file.blueprint.json>`
- Script validation đã có: `motion-blueprint/validation/validate_blueprint.py` (commit `ffa016e`; Shot 02 validate 0 lỗi).
- Audit vật lý trước render: `.venv/bin/python motion-blueprint/validation/physics_auditor.py <shot.blueprint.json> [...]` (nhiều file = audit cả chuỗi kèm handoff; `--json` chỉ in JSON; exit 0 pass / 1 có error / 2 lỗi dùng).
- Orchestrate chuỗi shot: `.venv/bin/python pipeline/orchestrate_sequence.py <shot-001> <shot-002> <shot-003> --model both --output-dir pipeline/output` (ghi `sequence-manifest.json`; exit 0 PASS / 1 FAIL).
- Các module nạp chéo bằng `importlib` theo đường dẫn file (thư mục gạch ngang không import được dạng package); không sửa `sys.path` để import.

## 6. Ngôn ngữ báo cáo

- Báo cáo sau mỗi yêu cầu bằng tiếng Việt.
- Báo cáo gồm: việc đã làm, file đã đổi, kết quả test/validation, việc còn lại.
