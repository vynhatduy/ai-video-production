# Changelog

Định dạng theo [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

### Phase 2 — Motion Library + Scene Composer + Real AI Frames + CLI compose (2026-11-30, VERSION 1.4.0)

#### Added
- Motion Library: `motion-library/` — 3 template tham số hóa (`walk_segment`, `sit_to_stand`, `reach_and_grasp`) + `library_loader.py` (stdlib only: `list_templates` / `load_template` / `render_template` / `build_blueprint` + 3 builder riêng), placeholder chỉ `{{tên}}` ở vị trí value; 24 test TDD. Walk: `n_steps = max(1, round(distance_m / 0.58))`, `duration = n_steps * 0.6 + 0.6` (M2); reach: tay phải, 0.95 s, M3; blueprint sinh ra validate 0 lỗi + audit 0 error (kiểm bằng validator/auditor thật trong test).
- Scene Composer: `composer/scene_composer.py` + `composer/examples/office-coffee-break.script.json` (SCENE_002: sit 1.2 s → walk 2.9 m → reach cốc, tổng 5.75 s / 138 frame) — suy params start từ handoff, delta-shift cứng ≤ 0.05 m / 5° (vượt thì `ComposerError`, không âm thầm dời vật cố định), ghi đè `pose[0]` bằng handoff start pose để `verify_handoff` strict 100%; props scene → shot 1, handoff → shot sau; camera template → scene → shot. Chạy qua orchestrator: COMPOSE PASS, validate 0 lỗi cả 3 shot, audit 0 error, 2 handoff `strict_match=true`, Δv = 0.0 m/s. 15 test TDD + output mẫu `composer/output/SCENE_002/` (3 blueprint, 2 handoff, manifest, 3 payload, 6 request).
- Renderer Real AI Frames + HUD: `render-ffmpeg --frames-dir <dir>/shot-001/frame_0000.png...` ghép frame thật thay vì frame animatic; `verify_frames_dir()` tính lại số frame kỳ vọng bằng `tl.frames_for()` (không tin `frame_count` trong manifest): thiếu frame giữa → `RenderError` liệt kê đúng file, thiếu thư mục shot / frame 0 byte → `RenderError`, thừa frame chỉ warning; fail-fast trước khi gọi ffmpeg. `--hud-overlay none|static|dynamic`: static = filter drawtext (DejaVuSans, `%{n}`, shot id), thiếu drawtext thì warning + fallback `none`; dynamic = composite Pillow từng frame. 19 test mới (`test_ffmpeg_real_frames.py`).
- Unified CLI thêm subcommand thứ 10 `compose`: `python3 cli.py compose <scene-script.json> [--models kling wan] [--output-dir composer/output/<scene_id>]` — `--output-dir` mặc định theo `scene_id` trong script (không đè scene khác), `--models` passthrough sang `compose_scene(model="both"|"kling"|"wan")`, không có `--dry-run`. Exit code theo quy ước chung: 0 ok; 1 lỗi nghiệp vụ (`ComposerError` hình học/handoff, `OrchestrationError`, sequence FAIL); 2 lỗi dùng (thiếu file, JSON hỏng, thiếu field, template không tồn tại, shot_id sai pattern); không dùng 3/4. 9 test compose mới + help test cập nhật lên 10 subcommand.
- Toàn suite 316 test (315 pass + 1 skip), tăng từ 307 (+9 test compose mới); 8 thư mục suite đều chạy đủ, exit 0.

#### Lưu ý mở (không chặn)
- `sit_to_stand` là PROVISIONAL — CHƯA ĐO: mọi hằng số ngồi–đứng (torso ~18° khi RISING, lean tối đa 25°, chân giữ nguyên, tay/cao độ vai ước lượng, tổng 1.2 s) là khởi điểm chưa đo, chỉ dùng cho prototype; cần đo lại trước render chính thức.
- Audit chuỗi office-coffee-break còn 1 warning/shot (Rule 3: `No object_kinematics` — ghế/bàn/cốc không có khai báo `object_kinematics`, nên auditor không kiểm tra được giới hạn góc của chúng); warning không làm fail, COMPOSE vẫn PASS.

### Fixed — chmod `render_local_ffmpeg.sh` (2026-11-30, VERSION 1.3.1)
- `render-ffmpeg` trên manifest thật lỗi `PermissionError` (exit 1): `pipeline/ffmpeg_local_renderer.py` gọi `chmod` trên `pipeline/output/render_local_ffmpeg.sh` (chủ file `moma`, shell chạy quyền `muse`; chmod cần quyền chủ sở hữu, file có ACL cho ghi nhưng chmod vẫn lỗi). Nay bọc `chmod` trong `try/except PermissionError` — bỏ qua có chủ ý, ghi warning vào stderr + `render-report.json` (`warnings`), render tiếp tục; script vẫn chạy được vì đã có quyền thực thi (`rwxrwxr-x`). Không đổi chủ file, không sudo, không xóa file. Test mới: 3 test `ChmodPermissionTests` (mock `os.chmod` raise `PermissionError`). Verify tay: `cli.py render-ffmpeg` trên manifest thật exit 0, `final-sequence.mp4` 6,208333s, status `rendered`.

### Added
- Quy trình dựng video cục bộ **Preview-Before-Render + Local FFmpeg** (không gọi API cloud ở bước dựng): `cli.py` (`preview` / `approve` / `render-ffmpeg`), `generation-adapter/html_preview_generator.py` (sequence-preview.html tự chứa), `pipeline/ffmpeg_local_renderer.py` (chốt duyệt sha256, frame Pillow, concat copy/re-encode theo ffprobe, `render_local_ffmpeg.sh` độc lập), `pipeline/sequence_timeline.py` (mô hình frame dùng chung). Quy tắc frame: `round(duration × fps)` nửa lên; lấy mẫu nửa mở nên handoff chỉ tính một lần (43 + 58 + 48 = 149 = `total_frames`); nội suy tuyến tính. Quy tắc mới trong `SKILL.md` (13–15), `CLAUDE.md` (5b), `README.md`. Adapter Wan/Kling giữ nguyên, chỉ dùng khi yêu cầu rõ. Thêm Pillow vào `.venv`. Test mới: sequence_timeline 18, html_preview 11, ffmpeg_local_renderer 28, cli 11 (ffmpeg/ffprobe giả lập). File sinh ra (frame, mp4, html, sh, preview-approved.json) đã vào `.gitignore`.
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

### Vòng 4 — Bước 1: fix prop_angle_tracks + Shot 01 kinematics (2026-11-30, chưa release, VERSION 1.2.1)

#### Fixed
- Compiler `prop_angle_tracks` nội suy sai cửa sổ motion: trước đây delta của một motion chỉ đóng keyframe ở `end_time_sec` nên Wan nội suy tuyến tính từ t=0 (cửa Shot 02 đã ~22° ở t=0,7 và 37,76° ở frame 29 dù cửa vẫn đóng tới 1,35s). Nay mỗi event tác động lên prop đóng 2 keyframe ở `[start_time_sec, end_time_sec]` (giữ góc đầu cửa sổ, cộng delta ở cuối cửa sổ); trước cửa sổ giữ `initial_angle_deg`, sau cửa sổ giữ `final_angle_deg`; prop không event nào tác động giữ nguyên `initial_angle_deg` suốt shot. Track compiler nay khớp track tham chiếu của auditor (`physics_auditor._prop_angle_track`). Trong cửa sổ vẫn nội suy tuyến tính theo hợp đồng của driver — blueprint khai profile `bell_curve`/`decelerating` nhưng không định nghĩa đường cong giải tích (chỉ magnitude/peak/angular velocity) nên không bịa curve; ghi rõ trong docstring/code.
- Shot 01 khai `object_kinematics` cho `PROP_DOOR_01` (bản lề revolute giống Shot 02/03: trục +Y, pivot (−0,45, 0, 1,6), giới hạn [0, 105]°, 22,0 kg; cửa khóa tĩnh 0° cả shot): auditor toàn chuỗi 3 shot + 2 handoff đạt 0 error, 0 warning (trước: Shot 01 1 warning). `build_shot_001.py` cập nhật đồng bộ (rebuild khớp byte-identical blueprint đã commit); test chuỗi M2 cập nhật: M2 vẫn nghĩa là không tương tác vật thể (không event nào tác động prop, không contact nào nhắm vào cửa), chỉ thêm khai báo bản lề.
- Test khóa giá trị cũ đã cập nhật: `test_linear_interpolation_midpoints` (cửa Shot 02 frame 28–29 = 0,0°, trong cửa sổ frame 41 = 25,595238°, frame 57 = 73,214286°; tay nắm frame 16 = 0,0°, frame 28 = −21,666667°; cửa Shot 03 frame 24 = 75,0°, frame 36 = 76,666667°, frame 47 = 84,305556°) + test keyframe cửa sổ chính xác cho cả 3 shot trong compiler (kể cả tích lũy 2 event liên tiếp) + test Shot 01 audit 0 warning; `test_frame_last_near_last_keyframe_within_interp_error` nới delta góc prop 1,0° → 2,0° (cửa Shot 02 đi 75° trong 1,05s nên frame cuối còn thiếu ~1,79° so với keyframe cuối 2,4s — hành vi đúng, không phải lỗi). Toàn suite 116 test (28 continuity + 15 compiler + 36 driver + 25 validation + 12 pipeline), toàn bộ pass; cả 3 blueprint validate 0 lỗi; regenerate 9 file ví dụ + 9 file `pipeline/output/` (payload/request byte-identical hai nơi) + `sequence-manifest.json` (warnings Shot 01: 1 → 0).

#### Changed
- VERSION 1.2.0 → 1.2.1 (bug fix, không thêm tính năng).

### Vòng 4 — Bước 2+3 (một phần): Render Executor xong, Unified CLI bị chặn (2026-11-30, chưa release, VERSION 1.2.2)

#### Added
- Render Executor: `pipeline/render_executor.py` (921 dòng, 33 test) — nhận `pipeline/output/sequence-manifest.json` + model (kling/wan): `--dry-run` (mặc định khi chưa có key, không gọi mạng) kiểm tra từng request, cộng tổng frame/dung lượng trajectory payload, ước tính thời lượng xử lý, mô phỏng gửi tuần tự từng shot; Live Client Interface `BaseVideoModelClient` + `KlingAPIClient`/`WanAPIClient` dùng `urllib.request` chuẩn, đọc cấu hình duy nhất từ env (`KLING_API_KEY`, `KLING_API_BASE_URL`, `WAN_API_KEY`, `WAN_API_BASE_URL`, cộng `*_API_ENDPOINT_PATH` tùy chọn), thiếu key/base URL → `ConfigurationError` (exit 2). Dry-run thật trên manifest hiện có: Kling PASS (149 frame, 6,2s, 18.273 byte, ước tính 223,5s), Wan PASS (149 frame, 212.446 byte, ước tính 298,0s); mẫu `pipeline/output/render-report.json` (Kling). Continuity: mỗi shot sau nhận `continuity_reference` trỏ frame cuối shot trước (Shot 01 → 42 @ t=1,75s, Shot 02 → 57 @ t=2,375s), `reference_available: false` (chưa có frame render nào).
- Unified CLI (test TDD, CHƯA có implementation): `tests/test_cli.py` (263 dòng, 29 test) khóa thiết kế 6 subcommand (`validate`, `audit`, `handoff`, `compile`, `sequence`, `render`) + chữ ký hàm thật của 6 module (đọc trực tiếp từ code; test không import `ast`) — kể cả `handoff_transformer.main` dùng `--next-shot-id` + `--output` (CLI gộp dùng `--target-id` + `-o` đã chốt, `--next-shot-id` chỉ là alias), `--continuity-type` mặc định `continuous`, `--gap-sec` mặc định `0.0`; `orchestrate` nhận model là 1 chuỗi `kling|wan|both`. Test hiện ĐỎ đúng kỳ vọng (13 pass ngẫu nhiên, 13 fail, 2 error, 1 skip) vì `cli.py` chưa được viết.

#### Fixed
- Không có fix thêm ở bước này; toàn suite trong phạm vi vòng 4: 149 test pass (28 continuity + 15 compiler + 36 driver + 25 validation + 12 pipeline + 33 executor), cộng 11 test html-preview của workstream render local cũng pass (tổng 160 khi chạy gộp); cả 3 blueprint validate 0 lỗi; auditor 3 shot + 2 handoff 0 error, 0 warning.

#### Chưa xong — Unified CLI bị chặn bởi trùng tên file `cli.py`
- Workstream song song Preview-Before-Render + Local FFmpeg (đã hạ cánh trên cùng branch: `cli.py` với `preview`/`approve`/`render-ffmpeg`, `pipeline/sequence_timeline.py`, `pipeline/ffmpeg_local_renderer.py`, `generation-adapter/html_preview_generator.py`, commit `53883a2`/`d75f99d`) đã tạo `cli.py` ở thư mục gốc lúc 11:39 ngày 2026-11-30, trong lúc subagent CLI đang làm việc. Ghi đè sẽ phá workstream đó nên đã dừng đúng lúc, không đụng file lạ nào. Cần user/coordinator quyết 1 trong 3 phương án: (a) đổi tên CLI vòng 4 thành `avp.py` (khuyến nghị — chỉ sửa 1 dòng trong `tests/test_cli.py`, rồi viết CLI + README + chạy thử 6 lệnh ngay); (b) gộp thành một CLI duy nhất 9 subcommand sau khi workstream render local ổn định; (c) giữ `cli.py` cho vòng 4, đổi tên CLI render local (cần workstream kia đồng ý).
→ ĐÃ QUYẾT ngày 2026-11-30: phương án (b) — gộp thành một CLI duy nhất 9 subcommand, xem mục "Vòng 4 — Bước 3" bên dưới.
- Lưu ý capability chưa xác minh (ghi trong `render-report.json`, không bịa): không model nào có field ảnh trong repo (`reference_image`/`image_to_video`/`first_frame` grep không có) nên cả Kling/Wan đều ghi `reference_image_supported: "unverified"`; fallback đã xác minh: Kling dùng prompt-only continuity (`initial_state_cue` ở phase 1), Wan dùng `frames[0]` mã hóa start pose từ handoff. Endpoint mặc định `/v1/videos/generations`, wire shape POST body và hệ số ước tính (Kling 1,5 s/frame, Wan 2,0 s/frame, `confidence: low`) đều là placeholder, cần tài liệu API vendor để chốt trước live run thật.

#### Changed
- VERSION 1.2.1 → 1.2.2 (tích hợp một phần vòng 4: executor xong, CLI chưa xong; 1.3.0 dành cho khi Unified CLI hạ cánh).

### Vòng 4 — Bước 3: Unified CLI gộp 9 subcommand (2026-11-30, VERSION 1.3.0)

#### Added
- `cli.py` (338 dòng) gộp thành MỘT CLI duy nhất 9 subcommand — phương án (b) đã chốt (không đổi tên file như (a), không tách CLI render local như (c)): cloud `validate` / `audit` / `handoff` / `compile` / `sequence` / `render` + local FFmpeg `preview` / `approve` / `render-ffmpeg`, giữ nguyên hành vi cả 2 bên (3 lệnh local giữ nguyên code, chỉ chuyển kiểm tra manifest chung ở đầu `main()` vào từng nhánh). `main(argv=None, runner=None, which=None)` giữ nguyên chữ ký, không `sys.exit` trong hàm. Exit code thống nhất (ghi trong docstring + `--help`): 0 ok; 1 lỗi nghiệp vụ (schema-invalid, audit có error, sequence FAIL, render request thiếu/report FAIL); 2 lỗi dùng/thiếu file/JSON hỏng/model sai/thiếu flag; 3 chỉ render-ffmpeg chưa duyệt; 4 chỉ render-ffmpeg lỗi render.
- `handoff` dùng `--target-id` + `-o` đã chốt (`--next-shot-id` là alias cùng dest, tương thích `handoff_transformer.main`); `--bootstrap`/`--duration`/`--fps` ghi thêm bootstrap blueprint. Handoff sinh ra byte-identical file ví dụ đã commit (`handoff-001-to-002.json`, `handoff-002-to-003.json`).
- `audit --next <shot>` audit transition Shot N → N+1 (in dòng `HANDOFF ... PASS/FAIL`); `compile` sinh `shot-<tag>.render-payload.json` + `shot-<tag>.<model>-request.json` (tag = đuôi số shot_id, zfill 3); `sequence` nhận `--models kling wan` (đủ 2 model → `both`); `render` gọi trực tiếp `render_executor.execute` (không qua `executor.main()`), in từng `shot_id` trên 1 dòng riêng.
- Test CLI XANH: `tests/test_cli.py` 28 pass + 1 skip (`test_render_without_executor_exits_two` tự skip vì executor đã tồn tại), `pipeline/tests/test_cli.py` 11 pass; toàn suite 246 test (28 continuity + 26 generation-adapter + 36 driver + 25 validation + 102 pipeline + 29 root CLI), 245 pass + 1 skip, exit 0. Chạy thử tay đủ 9 lệnh trên dữ liệu thật (Shot 01–03, `pipeline/output/sequence-manifest.json`): xem `TASK.md` và bảng 9 lệnh trong `README.md`.

#### Fixed
- Sửa mô tả sai ở mục vòng 4 bước 2+3: test CLI không đọc chữ ký bằng AST (không import `ast`); flag handoff của module main là `--next-shot-id`/`--output`, còn CLI gộp dùng `--target-id`/`-o` đã chốt.
- Lưu ý đã xác minh khi gộp: `physics_auditor._print_human` không in được dict transition trần (thiếu khóa `shot_id`) nên nhánh `audit --next` bắt `KeyError` và in dòng `HANDOFF ...` theo đúng định dạng nhánh sequence trong `_print_human`. `--timeout` của `render` được nhận nhưng chưa nối vào client live (executor tự tạo client với timeout mặc định); `--live` chưa từng chạy thật.

#### Changed
- VERSION 1.2.2 → 1.3.0 (tính năng mới: Unified CLI 9 subcommand).

### Changed
- Môi trường dev: venv `.venv` (Python 3.12) + `jsonschema` 4.26.0.

## [1.1.0] - 2026-11-28

### Added
- 4 JSON Schema Draft 2020-12 trong `motion-blueprint/schemas/`: `motion-blueprint.schema.json`, `motion-event.schema.json`, `physics-constraints.schema.json`, `pose.schema.json`.
- Blueprint mẫu Shot 02: `motion-blueprint/examples/shot-002-open-door.blueprint.json`.
- Đặc tả State Handoff Shot 02 → Shot 03: `shot-system/state-handoff.md`.
- Commit: `e43c843` — `feat(motion-blueprint): add v1.1 Draft 2020-12 schemas, Shot 02 blueprint, and state handoff spec`.
