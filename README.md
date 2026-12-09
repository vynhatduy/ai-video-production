# AI Video Production

Hệ thống sản xuất video AI theo từng shot — ưu tiên tính nhất quán nhân vật, môi trường, chuyển động liên tục và tính vật lý thực tế.

Nguồn đặc tả đầy đủ: `SKILL.md` (ai-video-production v1.0.0).

## Mục đích

- Biến ý tưởng sáng tạo hoặc footage nguồn thành video điện ảnh mạch lạc, nhiều shot.
- Hai chế độ: AI Only (tạo toàn bộ bằng AI) và Hybrid (footage nguồn + AI biến đổi).
- Mọi shot thuộc về một production context chung — không coi video nhiều shot là tập hợp các lần generate rời rạc.
- Làm việc theo chế độ guided: AI làm kỹ thuật, con người duyệt ở các mốc quan trọng (5 Gates: Concept, Asset, Storyboard, Shot Generation, Final Video).

## Khởi chạy nhanh Web Studio (1-Click)

- **Linux / macOS / WSL:**
  ```bash
  ./start-studio.sh
  # Hoặc chỉ định file cụ thể / tắt tự động mở trình duyệt:
  ./start-studio.sh path/to/my.project.json --no-browser
  ```
- **Windows:** Double-click `start-studio.bat` hoặc chạy từ Command Prompt:
  ```bat
  start-studio.bat
  start-studio.bat path\to\my.project.json --port 8080
  ```
- Launcher (`scripts/launch_studio.py`) tự động tìm Python trong `.venv`, chọn file đầu vào mặc định theo thứ tự ưu tiên (`pipeline/examples/office-day-short.project.json` → `composer/output/SCENE_002/sequence-state.json` → `pipeline/output/sequence-state.json`), tự động bootstrap cảnh mẫu vào `composer/output/SCENE_002` nếu chưa có `sequence-state.json`, tự dò cổng trống (`8080..8099`), chờ server trả HTTP 200 rồi tự mở trình duyệt.
- **Docker:**
  ```bash
  docker build -t ai-video-studio .
  docker run --rm -p 8080:8080 --env-file .env ai-video-studio
  ```
  Truy cập `http://localhost:8080/` trên trình duyệt sau khi container khởi động.

## v4.8.0 — 2D-to-3D Asset Reconstruction & Interactive GLB Studio (2026-12-09)
- **2D-to-3D Mesh Reconstruction (`generation-adapter/mesh_generator.py`)**: Chuyển đổi ảnh 2D `RGBA` của nhân vật/đạo cụ/nền thành file **glTF 2.0 binary (`.glb`)** lưu tại `studio/assets/3d/<asset_id>.glb` với 3 engine: `local_relief` (tích hợp sẵn Pillow + stdlib, 0đ offline), `comfyui_3d` (`COMFYUI_URL`), và `cloud_tripo` / `cloud_meshy` (`TRIPO_API_KEY` / `MESHY_API_KEY`).
- **Interactive GLB Studio (`studio/server.py`, `studio/static/index.html`, `studio/config_manager.py`)**: Bổ sung `POST /api/assets/<asset_id>/generate-3d`, `GET /api/assets/3d/<filename>` (`model/gltf-binary`, HTTP 403 traversal guard) và trình xem 3D HTML5 Canvas thuần (`#asset-3d-canvas`, 0 CDN) hỗ trợ xoay 360°, zoom, wireframe/shaded và tải file `.glb`.

## v4.7.0 — Dynamic Model Discovery & Per-Task Model Selector (2026-12-09)
- **Dynamic Model Discovery (`studio/config_manager.py`, `GET /api/models`, `POST /api/models/discover`)**: Tải danh sách model thật từ `GET {base_url}/models` theo API Key & Base URL của người dùng và tự động phân loại theo nhóm tác vụ (`image`, `svg_chat`, `video`).
- **Per-Task Model Selector (`generation-adapter/asset_generator.py`, `studio/server.py`, `studio/static/index.html`)**: Cho phép chọn trực tiếp model trong Modal `⚙️ Cấu hình` (kèm `<datalist>` gợi ý), trong Style Advisor `#asset-style-advisor` (`#asset-model-select` tự lọc `svg_chat` / `image` và kế thừa khi `draft/refine`), và trên thanh Render khi dùng `cloud_openai` (`#render-video-model`).

## v4.6.2 — Interactive Style Advisor & Dual-Mode Asset Engine (`svg_code` vs `direct_png`) (2026-12-09)
- **Interactive Style Advisor (`#asset-style-advisor`, `POST /api/assets/draft/recommend-mode`)**: Phân tích mô tả (tiếng Việt & tiếng Anh) để tư vấn chọn **🎨 Code SVG (~$0.002/lượt, tiết kiệm ~95%)** hoặc **📸 PNG Trực tiếp (AI Image)** kèm bảng chi phí, lợi ích và độ phù hợp.
- **SVG Code Engine & Local RGBA Rasterizer (`generation-adapter/asset_generator.py`, `studio/server.py`)**: Sinh & chỉnh sửa mã `<svg>` sạch qua `/v1/chat/completions` (`OPENAI_SVG_MODEL`, mặc định `gpt-4o-mini`), dựng ra PNG `RGBA` tại local (`cairosvg` → `resvg_py` → `rsvg-convert` → Pillow fallback) + đồng bộ `<canvas>` trình duyệt qua `POST /api/assets/draft/sync-png`, hỗ trợ nâng cấp 1 chạm từ nháp SVG sang `direct_png`.

## v4.6.1 — Prompt-First Asset Draft Studio & Frame Staging Studio (2026-12-09)
- **Prompt-First AI Asset Generator & Draft/Refine/Commit (`generation-adapter/asset_generator.py`, `studio/server.py`)**: Tạo nháp nhân vật/nền/đạo cụ chỉ với 1 ô Prompt (hỗ trợ nền trong suốt `RGBA` + tự tách nền), sửa tiếp nhiều vòng (`v1 → v2 → ...`) qua `/images/edits` (fallback `/images/generations`) rồi mới chốt lưu vào `AssetRegistry`.
- **Frame Staging Studio (`generation-adapter/frame_compositor.py`, `pipeline/render_executor.py`)**: Gán nền, nhân vật, đạo cụ vào từng Shot (`x_norm`, `y_norm`, `scale`, `flip_x`, `z_order`), ghép ảnh tham chiếu `1280x720` bảo toàn kênh Alpha và bơm kèm mô tả bố cục không gian vào pipeline render.

## v4.5.1 — Production Hardening, Test Isolation & Docker/CI (2026-12-09)

- **100% Green Test Isolation:** Cách ly hoàn toàn `.env` thật, `ffmpeg` thật và repo output trong `studio/tests`, `pipeline/tests`, `tests/` để 11/11 test suites đạt 0 fail, 0 error trên mọi môi trường.
- **Auto-Bootstrap Launcher:** Chạy `./start-studio.sh` không tham số tự động khởi tạo cảnh mẫu `composer/output/SCENE_002/sequence-state.json` khi chưa có trên đĩa.
- **Docker & CI:** Bổ sung `Dockerfile`, `.dockerignore` và `.github/workflows/ci.yml` chạy toàn bộ 11 test suites tự động.

## v4.5.0 — Character & Prop Asset Studio (Identity & Product Reference Lock trên Web UI) (2026-12-09)

- **Tab `👤 Tài sản` trên Web Studio (`studio/static/index.html`, `studio/server.py`)**: Cho phép tải ảnh mẫu nhân vật/sản phẩm (`.png`/`.jpg`/`.webp` ≤ 5MB), cấu hình `trigger_word` và LoRA ComfyUI, tự động lưu vào `generation-adapter/examples/asset_registry.json` & `studio/assets/` và khóa vào `global_locks` của `sequence-state.json` qua `GET/POST/DELETE /api/assets` & `GET /api/assets/file/<filename>`.
- **Tự động bơm Reference Image (`pipeline/render_executor.py`)**: Shot đầu tiên (hoặc sau `jump_cut`) tự động nhận ảnh tham chiếu làm `init_image_path` / `input_reference` cho OpenAI Sora, Kling, Wan, trong khi các shot `continuous` vẫn ưu tiên giữ `last_frame` từ Visual Continuity Bridge.

## v4.4.0 — Expanded Motion Library (8 Templates) & LLM-Powered Natural Script Compiler (2026-12-09)

- **8 Motion Templates chuẩn hóa (`motion-library/`):** Bổ sung `stand_to_sit`, `turn_and_look`, `open_door`, `carry_and_place`, `dialogue_exchange` đạt `0 error, 0 warning` trên `physics_auditor` và nối chuỗi `strict_match=true` trong `scene_composer.py`.
- **LLM Natural Script Compiler (`prompt-library/`):** `natural_parser.py` & `script_generator.py` dùng `OPENAI_API_KEY` (tự fallback rule-based khi offline/lỗi, hỗ trợ `--no-llm` trên `cli.py generate`) để biên dịch mọi mô tả kịch bản tự do sang 8 template + tự gắn `tts` cues khi có lời thoại.

## v4.3.0 — Web Studio Pro UI/UX Overhaul & In-App Scene Creator (2026-12-09)

- **Tạo cảnh mới 100% trên Web (`+ Tạo cảnh mới`):** Nhập prompt tự nhiên + chọn nhanh 1 trong 4 Theme (`Cinematic`, `Commercial`, `Dynamic Action`, `Indoor Lifestyle`) để sinh `scene-script.json` → `compose_scene()` → `synthesize_sequence_audio()` và mở ngay trong Web Studio qua `POST /api/scene/create`; chuyển nhanh giữa các cảnh đã tạo qua `GET /api/scenes` & `POST /api/scene/load`.
- **Giao diện Pro NLE Dark Theme:** Header 52px tinh gọn, bố cục 2 vùng (65% Stage hỗ trợ `2D Blueprint` | `AI Video` | `Split Compare` với lưới CAD & FOV cone, 35% Tabbed Sidebar gồm `✨ AI Đạo diễn` với thẻ hành động tóm tắt và `🎬 Chi tiết Shot` dạng stat cards).
- **Interactive Timeline Pro & Phím tắt:** Playhead xuyên suốt các track, kéo thước tua frame, Timeline Zoom (`1x`–`4x`), kéo-thả cạnh phải Motion Phase để đổi thời lượng trực tiếp qua Safety Loop, cùng phím tắt `Space`, `←`/`→`, `Ctrl+Z`/`Ctrl+Shift+Z`, `Esc` và Toast Notification.

## v4.2.0 — Unified Single-Key Mode (All-in-One OpenAI + Sora Video Driver) (2026-12-09)

- **1 API Key duy nhất (`OPENAI_API_KEY`):** Chỉ cần nhập 1 khóa `OPENAI_API_KEY` trong Web Studio (`⚙️ Cấu hình`) hoặc `.env` để chạy toàn bộ pipeline: **AI Chat Patch**, **Vision QA**, **Video (`cloud_openai` qua OpenAI Videos/Sora API `sora-2`)**, và **TTS**; SFX/BGM tự động fallback về local procedural synthesizer.
- **OpenAI Sora Driver (`cloud_openai`):** Hỗ trợ đầy đủ `cli.py estimate ... --engine cloud_openai`, `execute_cloud_render(engine="cloud_openai")`, Visual Continuity Bridge (`input_reference`), Budget Guard, Checkpoint `--resume` và `--fallback-engine cloud_openai`.
- **Settings UI gọn gàng:** Khối **Cấu hình nhanh (OpenAI All-in-One)** đặt ở trên cùng kèm nút **Kiểm tra OpenAI Key** (`GET /v1/models`) và badge `OpenAI Ready`; 6 key riêng lẻ khác được gom gọn trong mục **Cấu hình nâng cao**.

## v4.1.0 — Studio Settings UI (Live Config & `.env` Manager) & UI/UX Polish (2026-12-09)

- **Config & `.env` Manager (`studio/config_manager.py`):** Đọc/ghi `.env` an toàn (atomic write), che API key (`masked_value`), nạp nóng `os.environ` không cần khởi động lại server, và kiểm tra kết nối ComfyUI/LLM/Cloud.
- **Settings API & Modal (`studio/server.py`, `studio/static/index.html`):** Nút `⚙️ Cấu hình` trên header mở modal 3 tab (`API Keys`, `ComfyUI & Endpoint`, `Mặc định Render`) qua `GET /api/settings`, `POST /api/settings`, `POST /api/settings/test`.
- **UI/UX Polish:** Auto zoom-to-fit + chống đè nhãn trên 2D Canvas, chỉnh vị trí badge `🔗 Visual I2V Chain` + tooltip trên Timeline, và tách 2 hàng Playback / Render Controls (`Max Budget ($)` ≥ `130px`).

## v4.0.0 — Multi-Scene Web Studio & Verified Delivery Packager (2026-12-08)

- **Verified Delivery Packager (`pipeline/delivery_packager.py`):** Đóng gói deliverable của Multi-Scene Project hoặc Single Scene vào cấu trúc chuẩn (`video/`, `subtitles/`, `reports/`, `nle/`, `social/`), xuất `delivery-manifest.json` + `SHA256SUMS.txt` (kèm tùy chọn `--zip` bằng stdlib `zipfile`), và kiểm định toàn vẹn `verify_delivery_package()` (`PASS`/`FAIL` theo SHA-256).
- **Multi-Scene Web Studio (`studio/server.py`, `studio/static/index.html`):** Hỗ trợ mở trực tiếp `project.json` song song `sequence-state.json`; bổ sung `GET /api/project`, `POST /api/project/select-scene`, `POST /api/project/package` và thanh **Project Bar** (Scene Switcher, Shared Budget, nút **Package Delivery**).
- **CLI (`cli.py`):** Bổ sung subcommand thứ 23 `cli.py package` (đóng gói & `--verify`) và cập nhật `cli.py studio <path>` nhận cả `project.json`.

## v3.9.0 — Multi-Scene Project Orchestrator & Master Assembly (2026-12-08)

- **Project Manifest Schema (`pipeline/schemas/project-manifest.schema.json`, `pipeline/examples/office-day-short.project.json`):** Định nghĩa JSON Schema (Draft 2020-12) cho `project.json` điều phối nhiều phân cảnh (`script` | `manifest` | `state`) với `project_budget_usd` và `global_locks`.
- **Multi-Scene Orchestrator & Master Assembly (`pipeline/project_orchestrator.py`):** Bổ sung `run_project` với **Shared Budget Pool**, atomic `project-checkpoint.json` cho `resume=True`, `merge_srt_files` cộng dồn offset thời gian cho `master-subtitles.srt`, `assemble_master_video` ghép `master-film.mp4` qua FFmpeg concat, và xuất `project-report.json`.
- **CLI (`cli.py`):** Bổ sung subcommand thứ 22 `cli.py project <project.json> --output-dir <dir>` hỗ trợ `--engine`, `--fallback-engine`, `--max-budget-usd`, và `--resume`.

## v3.8.0 — Smart Cloud Failover & Adaptive Rate-Limit Resilience (2026-12-08)

- **Adaptive Backoff & Retry Policy (`generation-adapter/drivers/resilience.py`, `cloud_clients.py`):** `RetryPolicy` và `execute_with_retry` xử lý HTTP `429/500/502/503/504` và timeout/connection error bằng exponential backoff, ưu tiên header `Retry-After` (có trần `max_delay_sec`), đồng thời fail-fast với `400/401/403/404`.
- **Per-Shot Cloud Failover (`pipeline/render_executor.py`, `pipeline/render_checkpoint.py`):** Tham số `fallback_engine` tự động chuyển shot lỗi hoặc `Vision QA FAIL` sang engine dự phòng (nếu `Budget Guard` còn đủ ngân sách), bảo toàn `init_image_path` trong chuỗi `continuous` và ghi nhận `engine_used`, `fallback_triggered`, `fallback_reason` vào `render-report.json` & `render-checkpoint.json`.
- **CLI & Web Studio (`cli.py`, `studio/server.py`, `studio/static/index.html`):** Cờ `--fallback-engine` cho `render`/`run`, tham số `fallback_engine` trong `POST /api/render`, dropdown **Fallback Engine** và badge `⚠️ Fallback: <engine>` trên Web Studio.

## v3.7.0 — Resumable Render Checkpoints & Smart Artifact Cache (2026-12-08)

- **Checkpoint Manager (`pipeline/render_checkpoint.py`):** Quản lý `render-checkpoint.json` bằng ghi file atomic (`tempfile` + `os.replace`) và `threading.Lock`; cung cấp `compute_payload_hash`, `record_shot`, `can_reuse_shot` (xác thực trạng thái `COMPLETED`/`PASS`, khớp `payload_hash` và SHA-256 của file video trên đĩa), và `clear()`.
- **Resumable Render Executor (`pipeline/render_executor.py`):** Tham số `resume: bool = False` cho phép tiếp tục phiên Cloud Render bị gián đoạn (`BUDGET_EXCEEDED`, timeout/HTTP 503, dừng giữa chừng) từ đúng shot dở dang với `$0` chi phí cho shot đã hoàn tất (`resumed_from_checkpoint: true`), đồng thời tự khôi phục/trích xuất lại `last_frame_info` cho chuỗi `continuous` và tự vô hiệu hóa cache khi shot bị sửa (`patch`).
- **CLI & Web Studio (`cli.py`, `studio/server.py`, `studio/static/index.html`):** Bổ sung `--resume` và `--clear-checkpoint` cho `cli.py render`/`run`, endpoint `GET /api/checkpoint`, tham số `resume` trong `POST /api/render`, và checkbox **Resume Checkpoint** trên Web Studio.

## v3.6.0 — Production Cost Estimator & Budget Guard (2026-12-08)

- **Cost Estimator (`pipeline/cost_estimator.py`):** Ước tính chi phí (`estimated_min_usd` đến `estimated_max_usd`), ETA (`estimated_eta_sec`), phân rã hạng mục (`video_usd`, `vision_qa_usd`, `audio_usd`, `lipsync_usd`) và kiểm tra `missing_api_keys` từ `sequence-state.json` / `sequence-manifest.json` với `DEFAULT_PRICING` có thể ghi đè qua JSON hoặc biến môi trường.
- **Hard Budget Guard (`pipeline/render_executor.py`):** Theo dõi `spent_usd` theo thời gian thực (thread-safe với `threading.Lock`) cho mỗi lượt `submit_task`, Vision QA và Lip-Sync; tự động dừng khi chạm trần `max_budget_usd`, đánh dấu `BUDGET_EXCEEDED` và ghi `budget_guard` (`halted: true`) vào `render-report.json`.
- **CLI & Web Studio (`cli.py`, `studio/server.py`, `studio/static/index.html`):** Bổ sung `cli.py estimate`, cờ `--max-budget-usd` cho `render`/`run`, endpoint `GET /api/estimate`, badge ước tính chi phí và ô nhập `Max Budget ($)` trên Web Studio.

## v3.5.0 — Visual Continuity Bridge (Last-Frame I2V Chaining) (2026-12-08)

- **Visual Bridge (`pipeline/visual_bridge.py`):** Trích xuất frame cuối cùng của Shot N (`extract_last_frame` via `ffmpeg -sseof -0.1`) kèm SHA-256 và tiêm tự động (`inject_visual_handoff`) vào `render-payload.json` (`visual_handoff`), `kling-request.json`, `wan-request.json` (`image`/`init_image`/`reference_image`), và node `LoadImage` của `*.comfyui.json`.
- **DAG Render Executor (`pipeline/render_executor.py`):** Phân nhóm shot theo `continuity_type` từ `sequence-state.json` / `sequence-manifest.json`; `jump_cut` và shot độc lập chạy song song, chuỗi `continuous` chạy tuần tự kèm I2V chaining sau Vision QA `PASS` và ghi `visual_handoff_applied` + `init_image_path` vào `render-report.json`.
- **Web Studio & HTML Preview (`studio/static/index.html`, `generation-adapter/html_preview_generator.py`, `pipeline/sequence_timeline.py`):** Hiển thị badge `🔗 Visual I2V Chain` tại các handoff `continuous` trên timeline và Shot Inspector.

## v3.4.0 — Audio-Driven Lip-Sync Engine (2026-12-07)

- **Lip-Sync API Client (`generation-adapter/drivers/lipsync_clients.py`, `scripts/setup_env.py`, `.env.example`):** Xây dựng `SyncLabsClient` (`LIPSYNC_API_KEY`, `LIPSYNC_API_BASE_URL`) đồng bộ khẩu hình nhân vật với file `.wav`/`.mp3` TTS và cache theo mã hash SHA-256 của cặp `(video + audio)` (`video/raw/<shot_id>_lipsync.mp4`).
- **Pipeline Lip-Sync (`pipeline/render_executor.py`, `pipeline/ffmpeg_local_renderer.py`, `pipeline/social_exporter.py`):** Khi bật `lip_sync=True`, tự động phát hiện shot có `tts` trong `audio-manifest.json` / `sequence-state.json`, route qua `SyncLabsClient` và thay thế file video đầu vào trước chuỗi filter hậu kỳ (`xfade`, `eq`, `subtitles`), đồng thời ghi nhận trong `render-report.json`.
- **CLI & Web Studio (`cli.py`, `studio/server.py`, `studio/static/index.html`):** Bổ sung cờ `--lip-sync` cho `cli.py run`, `cli.py export-social`, `cli.py render-ffmpeg` và checkbox **Enable Lip-Sync** cạnh dropdown chọn Render Engine trên Web Studio.

## v3.3.0 — Cloud Generative BGM & Smart Social Auto-Framer (Pan & Scan) (2026-12-07)

- **Cloud Generative BGM (`generation-adapter/drivers/audio_clients.py`, `pipeline/audio_engine.py`):** Bổ sung `MusicGenClient` (`MUSIC_API_KEY`, `MUSIC_API_BASE_URL`) và tự động route các cue `track_type == "bgm"` sang Cloud Music API khi thiếu `asset_path`, lưu cache vào `audio/raw/`.
- **Smart Auto-Framer (`pipeline/social_exporter.py`):** Xây dựng `DynamicAutoFramer` đọc `root.position.x` từ `sequence-state.json` để nội suy biểu thức FFmpeg `crop=w=405:h=720:x='...':y=0` trượt mượt theo nhân vật cho khung hình dọc 9:16 (TikTok/Shorts).
- **Social Export CLI (`cli.py`, `pipeline/ffmpeg_local_renderer.py`):** Bổ sung subcommand thứ 20 `export-social <sequence-state.json> --format 9:16 --output-dir <dir>` kết hợp `crop` động, phụ đề phong cách TikTok to/đậm (`subtitle_style="tiktok"`), và toàn bộ Audio/BGM.

## v3.2.0 — Cloud Audio Engine: TTS Voice Cloning & Foley Synthesis (2026-12-07)

- **Cloud Audio Clients (`generation-adapter/drivers/audio_clients.py`):** Triển khai `OpenAITTSClient` (`/v1/audio/speech`, hỗ trợ `voice`: `alloy`, `echo`, `fable`, `nova`...) và `ElevenLabsSFXClient` (`/v1/sound-generation`) với `generate_and_download`, xử lý HTTP 401 và timeout retry.
- **Audio Engine (`pipeline/audio_engine.py`):** Tự động gọi Cloud Audio API cho các cue `tts` (`tts_text`) và `sfx`/`foley` (`cue_prompt`) khi `asset_path` trống/chưa tồn tại, lưu cache tại `pipeline/output/<scene_id>/audio/raw/` và cập nhật `asset_path`.
- **API Keys & Web Studio (`.env.example`, `scripts/setup_env.py`, `studio/server.py`, `studio/static/index.html`):** Bổ sung `OPENAI_API_KEY`, `ELEVENLABS_API_KEY` và endpoint `GET /api/audio?audio_id=...` cho Web Audio API.

## v3.1.0 — Vision-based Quality Assurance (QA) & Auto-Correction Loop (2026-12-07)

- **Vision QA Evaluator (`pipeline/vision_qa_evaluator.py`):** Trích xuất 3–4 frame cách đều từ `.mp4` bằng `ffmpeg`, mã hóa Base64 và gửi tới Vision LLM (`LLM_API_KEY`, `LLM_BASE_URL`, `LLM_MODEL`) đối chiếu `physics_negative_constraints` + `visual_prompt`, ép trả về JSON `{"status": "PASS"|"FAIL", "reason": "...", "confidence": 0.0-1.0}`.
- **Auto-Retry Loop (`pipeline/render_executor.py`):** Tự động kiểm tra QA sau khi tải `.mp4`; khi `FAIL` và chưa quá `max_retries=2`, xóa `.mp4` hỏng, sinh `seed` mới ghi vào `render-payload.json` và gọi lại `submit_task`; nếu hết `max_retries` vẫn `FAIL`, giữ bản cuối và đánh dấu `qa_status: "FAIL"` trong `render-report.json`.
- **Web Studio (`studio/server.py`, `studio/static/index.html`):** Bổ sung `GET /api/render-report` và badge trạng thái Vision QA (`🟢 Vision: PASS` / `🔴 Vision: FAIL (Auto-retrying 1/2...)`).

## v3.0.0 — Cloud AI Video Engine: Native API Integration (2026-12-07)

- **Cloud API Clients (`generation-adapter/drivers/cloud_clients.py`):** Triển khai `KlingAPIClient` và `WanAPIClient` (`requests`) hỗ trợ `submit_task`, `poll_task_status` (`queued`/`running`/`completed`/`failed` + `%` + `video_url`), `download_video` (chunk stream), xử lý HTTP 401 và retry khi timeout.
- **Parallel Cloud Render (`pipeline/render_executor.py`):** Bổ sung `engine="cloud_kling"` / `"cloud_wan"` và `execute_cloud_render` chạy đa luồng qua `ThreadPoolExecutor` cho toàn bộ shot trong `sequence-manifest.json`.
- **Web Studio & Environment (`studio/server.py`, `studio/static/index.html`, `scripts/setup_env.py`, `.env.example`):** Thêm dropdown chọn Render Engine (`Local ComfyUI` / `Cloud Kling` / `Cloud Wan`), trả HTTP 400 nếu thiếu `KLING_API_KEY`/`WAN_API_KEY`, báo cáo tiến trình từng shot trên `/api/render-status`, và tự động mux FFmpeg sau khi tải `.mp4`.

## v2.9.0 — Smart Audio Mixing: Auto-Ducking & NLE Volume Keyframing (2026-12-07)

- **Audio Mix Config (`sequence-state.schema.json`, `pipeline/state_manager.py`):** Bổ sung `global_locks.audio_mix_settings` (`enable_auto_ducking`, `ducking_attenuation_db: -12.0`, `ducking_attack_sec: 0.2`, `ducking_release_sec: 0.5`) khởi tạo mặc định khi build state.
- **NLE Volume Keyframing (`pipeline/nle_exporter.py`):** Tự động quét giao cắt `bgm` vs `tts` và gắn 4 `<keyframe>` (`Audio Levels`) cho mỗi đoạn thoại lên `<clipitem>` của track BGM (`A3`) trong `sequence-project.xml`.
- **FFmpeg Sidechain Ducking (`pipeline/ffmpeg_local_renderer.py`):** Trộn track `bgm` và `tts` qua `sidechaincompress` + `amix` khi `enable_auto_ducking` bật, giữ nguyên chuỗi filter hình ảnh (`xfade`, `eq`, `colorbalance`, `subtitles`).

## v2.8.0 — Subtitles Engine & Dynamic Typography (2026-12-07)

- **SRT Generator (`pipeline/srt_generator.py`):** Tự động lọc `track_type == "tts"` và `tts_text` từ `sequence-state.json`, quy đổi timestamp SubRip (`HH:MM:SS,mmm`), ngắt dòng tự nhiên và xuất `sequence-subtitles.srt`.
- **HTML Preview & Web Studio (`generation-adapter/html_preview_generator.py`, `studio/static/index.html`):** Nhúng JSON `subtitles` và hiển thị lớp Typography Overlay (`#subtitle-overlay`) đồng bộ theo playhead trên Canvas.
- **FFmpeg Burn-in & CLI (`pipeline/ffmpeg_local_renderer.py`, `cli.py`):** Nối filter `subtitles=...` (escape đường dẫn an toàn) sau `xfade`/`eq`/`colorbalance` khi có file `.srt`, bổ sung subcommand thứ 19 `export-srt` và tích hợp vào `cli.py run`.

## v2.7.0 — Smart Editorial Transitions & Theme Color Grading (2026-12-07)

- **Transitions & J/L-Cuts (`scene-script.schema.json`, `sequence-state.schema.json`, `state_manager.py`):** Hỗ trợ `transition` (`cut`, `cross_dissolve`, `fade_black`) và audio gối đầu/đuôi J-Cut / L-Cut (`j_cut_lead_sec`, `l_cut_trail_sec`) được kẹp an toàn trong `[0, total_duration_sec]`.
- **Theme Color Grading (`prompt-library/packs/*.pack.json`):** Cả 4 Prompt Pack đều có khối `color_grade` (`lut_name`, `contrast`, `saturation`, `warmth`) lưu vào `global_locks.color_grade`.
- **NLE & FFmpeg & Preview (`nle_exporter.py`, `ffmpeg_local_renderer.py`, `html_preview_generator.py`, `studio/static/index.html`):** Xuất `<transitionitem>` chuẩn FCP7 XML, filter FFmpeg `xfade` + `eq` + `colorbalance` (giữ fast-path `-c copy` khi không có dissolve/color grade), và badge + CSS Canvas filter trên HTML Preview / Web Studio.

## v2.6.0 — Autonomous AI Director: Multi-Camera & Auto B-Roll (2026-12-07)

- **Multi-Camera & Auto B-Roll (`composer/schemas/scene-script.schema.json`, `composer/scene_composer.py`):** Hỗ trợ cờ `auto_b_roll: true` ở cấp scene hoặc shot; tự động sinh blueprint B-Roll song song cho các shot tương tác cao (`reach_and_grasp`) kế thừa 100% thời gian, vật lý, pose và contacts nhưng đổi camera sang góc Macro Close-up (`extreme_close_up`, `85mm`), gắn nhãn `track_level: "V2"` trong `sequence-state.json`.
- **NLE Track V2 (`pipeline/nle_exporter.py`):** Bổ sung `<track>` thứ hai (`V2`) trong khối `<video>` của `sequence-project.xml`, đặt các `<clipitem>` B-Roll khớp chính xác `<start>`/`<end>` của shot Master trên `V1`.
- **HTML Preview & Web Studio (`generation-adapter/html_preview_generator.py`, `studio/static/index.html`):** Hiển thị lane **"Video Track 2 (B-Roll)"** ngay trên lane Video gốc.

## v2.5.0 — Path Portability & Professional NLE Export (2026-12-07)

- **Path Portability (`orchestrate_sequence.py`, `state_manager.py`, `audio_engine.py`, `render_executor.py`):** Mọi đường dẫn ghi vào `sequence-manifest.json`, `sequence-state.json`, và `audio-manifest.json` đều dùng đường dẫn tương đối, tự động resolve qua thư mục gốc repo hoặc thư mục file JSON.
- **NLE Exporter (`pipeline/nle_exporter.py`):** Xuất file `sequence-project.xml` chuẩn Final Cut Pro 7 XML (`<xmeml>`) với Video Track `V1` và các Audio Track tách biệt (`A1` `tts`, `A2` `foley`/`sfx`, `A3` `bgm`) để import trực tiếp vào Premiere Pro / DaVinci Resolve.
- **CLI (`cli.py`):** Thêm subcommand thứ 18 `export-nle <sequence-state.json> [-o <dir>]` và tích hợp tự động vào `cli.py run`.

## v2.4.0 — Post-Production Engine (Upscale & Frame Interpolation) (2026-12-07)

- **Post-Processing Profile (`generation-adapter/comfyui_profile.py`):** Bổ sung khối `post_processing` (`enable_upscale`, `upscale_model`, `upscale_factor`, `enable_interpolation`, `interpolation_multiplier`) vào schema, `default.comfyui-profile.json`, và thêm `generation-adapter/examples/cinematic-postproc.comfyui-profile.json`.
- **Workflow Post-Processing Chain (`generation-adapter/drivers/comfyui_exporter.py`):** Khi bật `enable_upscale` / `enable_interpolation`, tự động chèn `UpscaleModelLoader` + `ImageUpscaleWithModel` và `RIFE VFI` sau `VAEDecode` (`"10"`), nối kết quả cuối vào `SaveImage` (`"11"`).
- **Pre-flight Post-Processing Check (`run_comfyui_batch.py --check`):** Kiểm tra `GET /object_info` cho `ImageUpscaleWithModel`, `UpscaleModelLoader` (`model_name`), và `RIFE VFI` (cảnh báo non-blocking cài `ComfyUI-Frame-Interpolation` nếu thiếu).

## v2.3.0 — Dynamic LoRA Injection & Identity Lock (2026-12-07)

- **Asset Registry (`generation-adapter/asset_registry.py` + `generation-adapter/examples/asset_registry.json`):** Quản lý ánh xạ `character_id` → cấu hình LoRA (`filename`, `strength_model`, `strength_clip`, `trigger_word`) với `AssetRegistry.get_lora_config(character_id)` fallback an toàn.
- **Dynamic LoRA Chaining (`generation-adapter/drivers/comfyui_exporter.py`):** Tự động đọc `global_locks.characters` từ `sequence-state.json`, nối chuỗi node `LoraLoader` (`"20"`, `"21"`, ...) giữa `UNETLoader`/`CLIPLoader` và `KSampler`/`CLIPTextEncode`, đồng thời chèn `trigger_word` vào đầu positive prompt.
- **Pre-flight LoRA Check (`run_comfyui_batch.py --check`):** Kiểm tra `GET /object_info` và cảnh báo non-blocking nếu thiếu file LoRA `.safetensors` trên ComfyUI server.
- **CLI (`cli.py`):** Thêm `--asset-registry` cho `export-comfyui` và `run` (mặc định `generation-adapter/examples/asset_registry.json`).

## v2.2.0 — Full Video ControlNet (Frame-by-Frame Guidance) (2026-12-07)

- **Batch ControlNet (`generation-adapter/drivers/comfyui_exporter.py`):** Khi `enable_controlnet=true` và `controlnet_batch_mode="directory"` (mặc định), node 14 dùng **`VHS_LoadImages`** (`directory="conditioning/<shot_id>"`, `frame_load_cap=frame_count`) nối vào `ControlNetApplyAdvanced` để dẫn hướng từng khung hình thay vì chỉ frame đầu tiên.
- **Tương thích ngược (`generation-adapter/comfyui_profile.py`):** Thêm `controlnet_batch_mode` (`"directory"` | `"single"`) trong profile và `default.comfyui-profile.json`.
- **Pre-flight Custom Node Check (`run_comfyui_batch.py --check`):** Kiểm tra `GET /object_info` xác minh node `VHS_LoadImages`; cảnh báo non-blocking yêu cầu cài `ComfyUI-VideoHelperSuite` qua ComfyUI Manager nếu thiếu.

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

## Phase 2 — đã xong (v1.4.0, 2026-11-30, chưa push)

- Motion Library (`motion-library/`): 3 template tham số hóa — `walk_segment` (M2, tách từ Shot 01), `sit_to_stand` (M2, **PROVISIONAL — CHƯA ĐO**, chỉ dùng cho prototype), `reach_and_grasp` (M3, tay phải, tách từ 3 phase đầu Shot 02) — + `library_loader.py` (stdlib only: `list_templates` / `load_template` / `render_template` / `build_blueprint`); 24 test.
- Scene Composer (`composer/`): `compose_scene(script_path, output_dir=None, model="both")` ghép nhiều template thành một scene liên tục qua handoff — suy params start từ handoff, delta-shift cứng ≤ 0.05 m / 5° (vượt thì `ComposerError`), ghi đè `pose[0]` bằng handoff start pose để khớp strict 100%. Ví dụ `composer/examples/office-coffee-break.script.json` (SCENE_002: ngồi dậy 1.2 s → đi 2.9 m → cầm cốc; tổng 5.75 s / 138 frame): COMPOSE PASS, validate 0 lỗi, audit 0 error, 2 handoff `strict_match=true`, Δv = 0.0 m/s; output mẫu trong `composer/output/SCENE_002/`.
- Renderer Real AI Frames + HUD: `render-ffmpeg --frames-dir <dir>/shot-001/frame_0000.png...` ghép frame thật (kiểm tra đủ/thiếu frame theo `tl.frames_for()`; thiếu frame giữa → lỗi liệt kê đúng file, fail-fast trước ffmpeg) và `--hud-overlay none|static|dynamic` (static = drawtext, dynamic = composite Pillow). 19 test.
- Unified CLI thêm subcommand thứ 10 `compose` (xem mục dưới). Toàn suite 316 test (315 pass + 1 skip), exit 0.
- Lưu ý mở: ~~audit chuỗi mẫu còn 1 warning/shot~~ — đã 0 warning từ Phase 3 (v1.5.0, `build_blueprint` tự khai `object_kinematics`); `sit_to_stand` đã tách 3 phase nhưng hằng số vẫn chưa đo, nhãn PROVISIONAL giữ nguyên, chỉ dùng cho prototype.

## Phase 3 — đã xong (v1.5.0, 2026-11-30, chưa push)

- Motion Library 0 warning: `build_blueprint` tự khai `object_kinematics` cho mọi prop (tĩnh `fixed` [0, 0]; cửa/tay nắm giữ khoảng cũ) và props luôn có `initial/final_angle_deg = 0`; audit SCENE_002 đạt **0 error, 0 warning cả 3 shot**. `mass_kg` tĩnh là giả định chưa đo (ghế 8.0, bàn 15.0, cốc 0.3, vật lạ 1.0). `sit_to_stand` tách rõ 3 phase `lean_forward → lift_off → stabilize` trong 1.2 s (4 pose); tên phase gốc chỉ nằm trong `motion_id`/docstring (schema không có enum tương ứng); nhãn `provisional: true` giữ nguyên — mọi hằng số sinh cơ học vẫn chưa đo.
- ComfyUI Workflow Exporter (`generation-adapter/drivers/comfyui_exporter.py`): `export_comfyui_bundle(manifest, output_dir)` xuất bundle gồm `workflows/<shot_id>.comfyui.json` (KSampler, CLIPTextEncode positive/negative từ `physics_negative_constraints`, EmptyLatentImage/WanImageToVideo 1280×720, `length` = `frame_count`, SaveImage `frames/<shot_id>/frame_`), `conditioning/<shot_id>_pose_sequence.json` (frames[] y nguyên từ wan-request), `frames/<shot_id>/`, `run_comfyui_batch.py` (urllib POST `http://127.0.0.1:8188/prompt`, poll `/history/<id>`, chờ đủ frame rồi gọi `render-ffmpeg --frames-dir`), `README.md`, `manifest.json`. ⚠️ Tên node/field, tên file model giữ chỗ và cách map frames[] thành conditioning ControlNet là giả định theo chuẩn ComfyUI/Wan phổ biến, **chưa kiểm chứng trên ComfyUI thật** (không có node ControlNet trong workflow; không có reference image — workflow dùng tên giữ chỗ `<shot_id>_reference.png`). Resolution mặc định 1280×720 (không có width/height trong dữ liệu).
- Unified CLI thêm subcommand 11 `export-comfyui` và 12 `run` (xem mục dưới). `run` chạy `compose → preview → export-comfyui` trong một lệnh, dừng ở export + preview (không gọi ComfyUI API, không gọi `render-ffmpeg` thật). Toàn suite 355 test (354 pass + 1 skip), exit 0.
## Patch v1.6.1 — ControlNet wiring fix (2026-12-01, chưa push)

- Sửa wiring ControlNet theo định nghĩa node thật đã kiểm chứng từ nguồn công khai (docs chính thức ComfyUI, release v0.2.3, source `nodes.py`): node 13 đổi `ControlNetApply` → `ControlNetApplyAdvanced` (nhận cả positive `["8",0]` và negative `["8",1]`, `control_net=["12",0]`, `image=["14",0]`), thêm node 14 `LoadImage` (`image="cond_0000.png"` — tên file trong `ComfyUI/input/`); `KSampler.positive` → `["13",0]`, negative → `["13",1]`. Workflow khi bật ControlNet giờ có 14 node (trước đây 13). Input `vae` của Advanced là optional nên không đưa vào.
- Chỉ frame cond đầu (`cond_0000.png`) được nối — không có core node nào nạp pattern `cond_%04d.png`; bundle README ghi rõ phải copy `cond_0000.png` vào `ComfyUI/input/` trước khi chạy.
- Chạy thử tay: `export-comfyui --profile` với ControlNet bật exit 0, workflow 14 node đúng như trên; pre-flight `--check` trên bundle mới: file check pass, chỉ báo lỗi rõ `ComfyUI server chưa bật` (exit 1) vì không có ComfyUI thật. Toàn suite 405 test (404 pass + 1 skip), exit 0 — làm thẳng trên GitHub (gateway moma-dev 502) nhưng chạy test trên bản clone để kiểm chứng.
- Còn lại: gắn `ControlNetApplyAdvanced` vào Wan I2V có chạy đúng trên ComfyUI thật hay không VẪN CHƯA KIỂM CHỨNG — bắt buộc verify trên ComfyUI thật sau khi merge.

## Phase 7 — đã xong (v1.9.0, 2026-12-07, chưa push)

- Audio Synthesizer (`pipeline/audio_engine.py`): sinh file `.wav` (16-bit PCM, 44100 Hz mono) bằng Python stdlib từ `tracks.audio_timeline` (`foley`/`sfx`/`tts`/`bgm`), trộn `audio/master-audio.wav` và xuất `audio-manifest.json`; thêm subcommand thứ 15 `cli.py audio` và tích hợp vào `cli.py run`.
- HTML Preview Web Audio (`generation-adapter/html_preview_generator.py`): hiển thị Audio Track Lane và phát âm thanh đồng bộ Play/Pause/Scrubber/Mute/Volume qua `AudioContext` (1 file HTML độc lập, không cần server).
- FFmpeg Audio Mux (`pipeline/ffmpeg_local_renderer.py`): tự động mux `audio/master-audio.wav` thành AAC (`-c:v copy -c:a aac -b:a 192k -shortest`) vào `final-sequence.mp4` và ghi `has_audio` / `audio_codec` / `audio_duration_sec` vào `render-report.json`.

## Phase 7 (core) — đã xong (v1.9.0-alpha.1, 2026-12-07, chưa push)

- Sequence State (`pipeline/schemas/sequence-state.schema.json` + `pipeline/state_manager.py`): hợp nhất `tracks.shots`, `tracks.handoffs`, `tracks.audio_timeline`, `global_locks`, `audit_status` (`state_hash` SHA-256) vào `sequence-state.json`, tự động xuất kèm khi chạy `sequence` / `compose` / `run`.
- Semantic Patch Engine + Safety Loop (`pipeline/patch_engine.py`): hỗ trợ `update_event_duration`, `update_pose_target`, `update_prop_kinematics`, `apply_theme`, `add_audio_cue`, `move_audio_cue`, `remove_audio_cue`; tự động Handoff Propagation → Audio Re-sync → Physics Audit (`--strict` rollback khi có lỗi vật lý).
- Subcommand thứ 14: `python3 cli.py patch <sequence-state.json> --ops <patch-ops.json> [--strict]`.

## Phase 6 — đã xong (v1.8.0, 2026-12-07, chưa push)

- Theme Prompt Pattern Library (`prompt-library/`): JSON Schema `prompt-library/schemas/prompt-pack.schema.json` + 4 bộ prompt mẫu trong `prompt-library/packs/` (`indoor-lifestyle`, `commercial-product`, `dynamic-action`, `cinematic-atmospheric`).
- `prompt-library/pack_manager.py`: `list_packs()`, `load_pack()`, `validate_pack()`, `apply_pack_to_script()`, `apply_pack_to_payload()`, `generate_starter_script()`.
- Tích hợp `--theme <theme>` vào `cli.py compile`, `cli.py compose`, `cli.py run`, `BlueprintCompiler`, `orchestrate_sequence`, `SceneComposer`; giữ nguyên 100% tọa độ, contacts, `initial_state_cue` và đạt `Physics Auditor` 0 error / 0 warning, `strict_match=true`.
- Subcommand thứ 13: `python3 cli.py prompt-pack list | show <theme> | init-script <theme> -o <output.script.json>`.

## Phase 4 — đã xong (v1.6.0, 2026-11-30, chưa push)

- Conditioning & Reference Frame Renderer (`generation-adapter/conditioning_renderer.py`, Pillow 13.0.0): `render_conditioning(payload, wan, output_dir, resolution=(1280, 720))` sinh ảnh PNG thật cho mỗi shot — `conditioning/<shot_id>/<shot_id>_reference.png` (t=0.0, nền sáng, mặt bằng top-down, root + yaw, góc cửa/prop, contact khởi điểm) và `conditioning/<shot_id>/cond_%04d.png` đủ `frame_count` (nền tối tương phản cao, root + yaw, quỹ đạo root/prop, contact mã hóa theo màu: root trắng, right_hand đỏ, left_hand cam, left_foot xanh lá, right_foot xanh dương, quỹ đạo prop vàng). Wan-request không có `joints` nên không vẽ khung xương. Exporter tự gọi renderer ở phase 2: node `LoadImage` trong workflow giờ trỏ file ảnh thật, không còn placeholder.
- ComfyUI Profile (`generation-adapter/comfyui_profile.py` + `generation-adapter/examples/default.comfyui-profile.json`): tách resolution / models / sampler / `seed_mode` / `enable_controlnet` ra file cấu hình độc lập; default profile khớp đúng giá trị Phase 3 (1280×720, 3 tên model cũ, steps 20, cfg 5.0, euler/simple, denoise 1.0, seed 0, fixed, ControlNet off) nên output mặc định không đổi. Resolution phải chẵn (yuv420p); `seed_mode` fixed = cùng seed mọi shot, incremental = seed_base + index 0-based. Khi `enable_controlnet=true`, workflow thêm đúng 3 node (xem Patch v1.6.1): 12 `ControlNetLoader` + 13 `ControlNetApplyAdvanced` + 14 `LoadImage` (`image="cond_0000.png"`, `KSampler.positive` → `["13",0]`, negative → `["13",1]`). ⚠️ Chỉ frame cond đầu được nối; gắn vào Wan I2V có chạy đúng trên ComfyUI thật hay không vẫn chưa kiểm chứng (Wan chuẩn dùng Fun Control / VACE).
- Pre-flight Check: `run_comfyui_batch.py --check` kiểm tra reference.png + chuỗi cond (khi ControlNet bật) + `GET /system_stats` trước khi POST gì; server chưa bật thì lỗi rõ ràng. Nhãn `provisional: true` của `sit_to_stand` giữ nguyên. Toàn suite xem mục dưới.


## Phase 5 — đã xong (v1.7.0, 2026-12-01, chưa push)

- Trình quản lý Môi trường & Cài đặt (`scripts/setup_env.py`, chỉ dùng stdlib — chạy được ngay trên máy mới chưa cài gói ngoài): `python3 scripts/setup_env.py --scan` quét lại toàn bộ mỗi lần chạy (GPU NVIDIA `nvidia-smi` + CUDA version / AMD `rocm-smi` / Apple Silicon MPS / fallback CPU; công cụ `python3`, `pip`, `git`, `ffmpeg`, `ffprobe` kèm version; gói Python trong `.venv` nếu có — `jsonschema`, `Pillow`, `numpy`, `requests`, `torch`, `torchvision`, `torchaudio` — trạng thái `[INSTALLED - version]` / `[MISSING]` / `[WRONG_VARIANT]`; thư mục `.venv/` + `.install-manifest.json`).
- `--install` tự chọn profile theo phần cứng (GPU NVIDIA → `torch` với `--index-url https://download.pytorch.org/whl/cu121`; không GPU → `--index-url https://download.pytorch.org/whl/cpu`; `--force-cpu` / `--force-gpu` ghi đè) + gói lõi `jsonschema>=4.20`, `Pillow>=10.0`, `requests`, `numpy`; hỏi xác nhận `y/n` riêng từng gói (và hỏi trước khi tạo `.venv`), ghi `.install-manifest.json` (tên gói, phiên bản, variant, thời gian cài, `installed` / `pre_existing` / `skipped`, dấu `.venv` có phải do script tạo).
- `--uninstall` đọc manifest + quét thực tế, liệt kê chi tiết rồi hỏi xác nhận `[y/N]` mới thực thi: `pip uninstall -y` các gói đã cài, xóa `.venv` chỉ khi do script tạo (`.venv` có sẵn của user không bị xóa), xóa `.install-manifest.json`, rồi quét lại xác nhận sạch. Exit code theo quy ước chung (0 ok, 1 lỗi, 2 sai cách dùng).
- Wrapper tiện dụng: `./install.sh` và `./uninstall.sh` (đã `chmod +x`).
- Chạy thử tay trên server: `--scan` exit 0 (máy CPU, không GPU; `.venv` có `jsonschema` 4.26.0 + `Pillow` 13.0.0, `numpy`/`requests`/`torch` thiếu, ffmpeg 6.1.1 OK); `--install` mô phỏng trên bản sao scratch (venv riêng, trả lời `y` cho `jsonschema`, `n` cho 6 gói còn lại) exit 0, manifest ghi đúng `installed`/`skipped`; `--uninstall` xác nhận `y` exit 0, `jsonschema` về `[MISSING]`, manifest đã xóa, `.venv` scratch còn nguyên.
- Toàn suite 431 test (430 pass + 1 skip), tăng từ 405 (+26 test mới `scripts/tests/test_setup_env.py`), exit 0.
- Còn lại: `install_packages` ghi manifest `installed` ngay cả khi `pip install` trả lỗi (chưa kiểm tra returncode — cần verify lại bằng `--scan` sau khi cài thật); torch trên Apple Silicon dùng profile CPU (chưa kiểm chứng MPS thật); `--install` chưa có cờ `--yes` cho chạy không tương tác (test dùng `input_fn` inject).

## Patch v1.7.1 — phát hiện hệ điều hành (OS detection, 2026-12-01)

- `scripts/setup_env.py` tự phát hiện OS (`detect_os`: `platform.system()` + `/etc/os-release` trên Linux → distro/version, kèm kiến trúc `platform.machine()`); `--scan` in dòng `He dieu hanh: Linux (Linux Mint 22.3, x86_64)` (server thật).
- Hành vi theo OS:

  | | Linux | macOS | Windows |
  |---|---|---|---|
  | Python của `.venv` | `.venv/bin/python` | `.venv/bin/python` | `.venv\Scripts\python.exe` |
  | Torch GPU | cu121 khi có NVIDIA | không có wheel CUDA → ép CPU (kể cả `--force-gpu`), ghi rõ lý do | cu121 khi có NVIDIA |
  | Gợi ý cài ffmpeg khi thiếu | `sudo apt install ffmpeg` (Debian/Ubuntu), `dnf` (Fedora), `pacman` (Arch), `zypper` (openSUSE) | `brew install ffmpeg` | `winget install ffmpeg` |
  | Probe GPU | `nvidia-smi` / `rocm-smi` | bỏ qua, dùng MPS (Apple Silicon) | `nvidia-smi` / `rocm-smi` |
  | Wrapper | `install.sh` / `uninstall.sh` | `install.sh` / `uninstall.sh` | `install.bat` / `uninstall.bat` (mới) |

- Cờ `--os <linux|macos|windows>` để giả lập OS khác khi test (mặc định tự phát hiện); `--os` sai → exit 2. Manifest `.install-manifest.json` ghi thêm trường `os` (để uninstall/scan sau này biết manifest này từ OS nào); `.install-manifest.json` đã thêm vào `.gitignore` (file nhật ký riêng từng máy, không commit).
- 21 test mới (tổng `scripts/tests/test_setup_env.py` 47 test): detect OS/distro (Ubuntu 22.04, macOS arm64, Windows AMD64, hệ lạ → `unknown`), đường dẫn venv theo OS, gợi ý ffmpeg theo distro, macOS ép CPU dù `--force-gpu`, macOS bỏ qua probe GPU, scan in đúng dòng OS + gợi ý ffmpeg, `--os` ghi đè/sai, manifest ghi đúng `os`. Toàn suite 452 test (451 pass + 1 skip), exit 0.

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

## Unified CLI: một `cli.py`, 12 subcommand (v1.6.0)

Cloud pipeline + dựng cục bộ FFmpeg + Scene Composer + ComfyUI export chung một entry point (gộp từ CLI 6 lệnh cloud vòng 4 và CLI 3 lệnh local Preview-Before-Render, thêm `compose` ở Phase 2, thêm `export-comfyui` + `run` ở Phase 3; giữ nguyên hành vi các lệnh cũ). Các lệnh dưới đây đều đã chạy thử thật:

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
# Scene Composer: ghep scene-script thanh blueprint chain + manifest (mac dinh: composer/output/<scene_id>)
.venv/bin/python cli.py compose composer/examples/office-coffee-break.script.json
.venv/bin/python cli.py compose composer/examples/office-coffee-break.script.json --models kling --output-dir /tmp/coffee-kling
# ComfyUI export + lenh tong hop (Phase 3): xuat bundle workflow/conditioning/batch runner; run = compose -> preview -> export
.venv/bin/python cli.py export-comfyui pipeline/output/sequence-manifest.json --output-dir /tmp/comfyui-bundle
.venv/bin/python cli.py run composer/examples/office-coffee-break.script.json --output-dir /tmp/coffee-run
# ComfyUI profile (Phase 4): --profile <path/to/profile.json> cho export-comfyui/run (mặc định: default.comfyui-profile.json)
.venv/bin/python cli.py export-comfyui pipeline/output/sequence-manifest.json --profile generation-adapter/examples/default.comfyui-profile.json --output-dir /tmp/comfyui-bundle-profile
```

- `handoff` dùng `--target-id` (alias `--next-shot-id` tương thích `handoff_transformer.main`); `--bootstrap` ghi thêm bootstrap blueprint. Handoff sinh ra byte-identical file ví dụ đã commit.
- `render` mặc định dry-run (không gọi mạng); `--live` mới gửi thật (cần `*_API_KEY` + `*_API_BASE_URL`).
- `compose` không có `--dry-run`; `--models kling wan` (mặc định cả hai = `both`) passthrough sang `compose_scene`; `--output-dir` mặc định `composer/output/<scene_id>` lấy từ script. Lệnh mẫu đầu tiên chạy thật: COMPOSE PASS — 3 shot, 138 frame, 5.75 s → `composer/output/SCENE_002/`.
- `export-comfyui` xuất bundle ComfyUI (workflow + conditioning + batch runner) vào `<thư mục manifest>/comfyui-bundle` (mặc định); `run` = `compose → preview → export-comfyui` trong một lệnh, in đường dẫn HTML để duyệt, dừng ở export + preview (không gọi ComfyUI API, không gọi `render-ffmpeg` thật).
- Exit code: 0 ok; 1 lỗi nghiệp vụ (schema-invalid, audit có error, sequence FAIL, render request thiếu/report FAIL, compose hình học/handoff FAIL); 2 lỗi dùng/thiếu file/JSON hỏng/model sai/thiếu flag/compose script lỗi (thiếu field, template không tồn tại, shot_id sai pattern); 3 chỉ render-ffmpeg chưa duyệt; 4 chỉ render-ffmpeg lỗi render. Xem `python3 cli.py --help`.

## Cách chạy validation / test

```bash
# Toàn bộ test theo từng suite (thư mục có gạch ngang nên discover -t . không dùng được; đủ 9 thư mục):
.venv/bin/python -m unittest discover -s tests -t tests
.venv/bin/python -m unittest discover -s continuity-engine/tests -t continuity-engine/tests
.venv/bin/python -m unittest discover -s motion-blueprint/validation/tests -t motion-blueprint/validation/tests
.venv/bin/python -m unittest discover -s generation-adapter/tests -t generation-adapter/tests
.venv/bin/python -m unittest discover -s generation-adapter/drivers/tests -t generation-adapter/drivers/tests
.venv/bin/python -m unittest discover -s pipeline/tests -t pipeline/tests
.venv/bin/python -m unittest discover -s motion-library/tests -t motion-library/tests
.venv/bin/python -m unittest discover -s composer/tests -t composer/tests
.venv/bin/python -m unittest discover -s scripts/tests -t scripts/tests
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
- `scripts/` gồm: `setup_env.py` (quét/cài/gỡ môi trường + phát hiện OS, v1.7.1) + `tests/test_setup_env.py`; wrapper `install.sh` / `uninstall.sh` (Unix) và `install.bat` / `uninstall.bat` (Windows).

## Quy tắc làm việc

- Xem `CLAUDE.md` (git branch `muse/<ten-viec>`, TDD, không push) và `TASK.md` (task hiện tại).

## Phase 8 — Natural Prompt to Audited Script Compiler (v1.10.0)

- `prompt-library/natural_parser.py`: `parse_natural_prompt(prompt)` trích xuất `theme`, chuỗi hành động (`sit_to_stand`, `walk_segment`, `reach_and_grasp`), `character_id` và `props` từ prompt tiếng Việt/Anh.
- `prompt-library/script_generator.py`: `generate_script_from_prompt(prompt, output_script_path)` sinh `scene-script.json` chuẩn schema với tọa độ nội suy nối tiếp `A -> B -> C`.
- Unified CLI subcommand thứ 16 `generate`:
  `python3 cli.py generate "Một người đứng dậy, đi tới bàn và cầm cốc, phong cách cinematic" --output-dir composer/output/SCENE_050 --auto-run`
  tự động chạy `Generate -> Compose -> Audit -> Blueprint -> Audio -> Preview -> ComfyUI Export -> FFmpeg Mux` ra `.mp4` có âm thanh.

## Milestone 3 — Local Web Studio & JSON-Patch AI Agent (v2.0.0)

- `studio/server.py`: Local HTTP API server (`GET /api/state`, `GET /api/preview`, `POST /api/patch`, `POST /api/undo`, `POST /api/redo`, `POST /api/chat`).
- `studio/chat_agent.py`: AI Chat Agent chuyển đổi yêu cầu ngôn ngữ tự nhiên thành `Domain Patch Operations` chạy qua Safety Loop (`Patch -> Handoff -> Audit -> Audio`).
- `studio/static/index.html`: Giao diện Web Studio 3 khu vực (2D Canvas/Preview, Multi-track Timeline, AI Chatbox).
- Unified CLI subcommand thứ 17 `studio`:
  `python3 cli.py studio <sequence-state.json> [--port 8080]`

## Real LLM Integration & Live ComfyUI Render Bridge (v2.1.0)

- `studio/chat_agent.py`: Hỗ trợ gọi API LLM chuẩn OpenAI-compatible (`LLM_API_KEY`, `LLM_BASE_URL`, `LLM_MODEL` từ env/`.env`) để sinh `Domain Patch Operations`, tự động fallback về rule-based khi không có key hoặc lỗi mạng.
- `studio/server.py` & `studio/static/index.html`: Bổ sung `POST /api/render`, `GET /api/render-status`, `GET /api/render-video`, nút **"🚀 Render Real Video"**, thanh tiến trình và lớp `<video>` AI đè lên Canvas animatic khi hoàn thành.
- `scripts/setup_env.py`: Tự động sinh `.env.example` mẫu (`LLM_API_KEY`, `LLM_BASE_URL`, `LLM_MODEL`, `COMFYUI_URL`) nếu chưa có.
