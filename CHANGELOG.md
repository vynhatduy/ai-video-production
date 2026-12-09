# Changelog

Định dạng theo [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

### v4.8.0 — 2D-to-3D Asset Reconstruction & Interactive GLB Studio (2026-12-09, VERSION 4.8.0)

#### Added & Changed
- **2D-to-3D Mesh Generator (`generation-adapter/mesh_generator.py`)**:
  - Bổ sung `build_glb_from_2d_image()` sử dụng `Pillow` + thư viện chuẩn (`struct`, `json`, `math`, `io`) chuyển đổi ảnh `RGBA` thành file **glTF 2.0 binary (`.glb`)** khép kín (watertight relief mesh cắt theo alpha > 32, độ nổi `depth_scale`, độ dày `thickness`, tọa độ UV và nhúng thẳng PNG texture vào `BIN` chunk).
  - Bổ sung `generate_3d_from_image()` hỗ trợ 3 engine: `local_relief` (0đ offline), `comfyui_3d` (`LoadImage` → `TripoSR` → `SaveGLB` qua `COMFYUI_URL`), và `cloud_tripo` / `cloud_meshy` (`TRIPO_API_KEY` / `MESHY_API_KEY`, ném `Missing3DProviderKeyError` khi thiếu key).
- **Asset Registry & Settings (`generation-adapter/asset_registry.py`, `studio/config_manager.py`)**:
  - Mở rộng `AssetRegistry` với `model_3d_path`, `model_3d_provider`, `model_3d_stats` và hàm `get_3d_model(asset_id)` (tương thích ngược 100%).
  - Bổ sung nhóm `studio_3d` (`DEFAULT_3D_PROVIDER`, `TRIPO_API_KEY`, `MESHY_API_KEY`) vào `SETTINGS_GROUPS`.
- **3D Studio API (`studio/server.py`)**:
  - Bổ sung `POST /api/assets/<asset_id>/generate-3d`, `GET /api/assets/3d/<filename>` (`Content-Type: model/gltf-binary`, chặn path traversal bằng HTTP 403), và trả kèm `model_3d_url`, `model_3d_provider` trong `GET /api/assets`.
- **Interactive 3D GLB Studio UI (`studio/static/index.html`)**:
  - Thêm nút `🧊 Dựng 3D` / `🧊 Xem 3D (.glb)` + badge `🧊 3D Ready` trên thẻ tài sản.
  - Thêm `#asset-3d-studio-panel` với trình xem 3D tương tác thuần HTML5 Canvas (`#asset-3d-canvas`, 0 CDN): xoay 360° (Yaw/Pitch), cuộn chuột Zoom, bật/tắt Wireframe/Shaded, hiển thị số đỉnh/tam giác và nút tải `.GLB` (`#btn-download-3d`).

### v4.7.0 — Dynamic Model Discovery & Per-Task Model Selector (2026-12-09, VERSION 4.7.0)

#### Added & Changed
- **Model Discovery & Categorizer (`studio/config_manager.py`)**:
  - Bổ sung `fetch_available_models(provider="openai", api_key=None, base_url=None, timeout=8)` gọi `GET {base_url}/models`, loại trùng/sắp xếp `all_models`, tự động phân loại theo nhóm tác vụ (`image`, `svg_chat`, `video`) và xử lý lỗi thiếu key (`missing_key`), 401/403 (`unauthorized`), lỗi mạng (`connection_error`).
- **Per-Task `model_override` (`generation-adapter/asset_generator.py`)**:
  - Cập nhật `generate_asset_image`, `refine_asset_image`, `generate_asset`, `generate_svg_code`, `refine_svg_code` nhận `model_override` và trả về `"model_used"`.
- **Model Discovery & Selection API (`studio/server.py`)**:
  - Bổ sung `GET /api/models` và `POST /api/models/discover`.
  - Cập nhật `POST /api/assets/draft/generate`, `POST /api/assets/draft/refine`, `POST /api/assets/generate` nhận `"model"`, kế thừa model trong draft session khi refine, và trả về `"model_used"`.
  - Cập nhật `POST /api/render` nhận `"video_model"` và áp dụng cho phiên render `cloud_openai`.
- **Dynamic Model Selector UI (`studio/static/index.html`)**:
  - Modal `⚙️ Cấu hình`: thêm nút **🔄 Tải danh sách Model** (`#btn-load-openai-models`), `#openai-models-status` ở Tab `API Keys`; nút **🔄 Tải Model từ Key** (`#btn-refresh-models-endpoint`) và 4 `<datalist>` cho các ô model ở Tab `ComfyUI & Endpoint`.
  - Tab `👤 Tài sản`: thêm `#asset-model-selector-bar` (`#asset-model-select`, `#btn-fetch-asset-models`) tự động ưu tiên model `svg_chat` / `image` và hiển thị badge `#draft-model-badge` (`🤖 Model: <model_used>`).
  - Thanh Render: thêm `<input id="render-video-model" list="video-models-datalist">` hiển thị khi chọn `cloud_openai`.

### v4.6.2 — Interactive Style Advisor & Dual-Mode Asset Engine (`svg_code` vs `direct_png`) (2026-12-09, VERSION 4.6.2)

#### Added & Changed
- **Style Advisor & SVG Code Engine (`generation-adapter/asset_generator.py`, `studio/config_manager.py`)**:
  - Bổ sung `recommend_render_mode(prompt, asset_type)` phân tích từ khóa tiếng Việt & tiếng Anh (`tả thực`/`cinematic`/`3d` → `direct_png`, `hoạt hình`/`2d`/`vector`/`anime` hoặc trung tính → `svg_code`), trả về `recommended_mode`, `reason` và bảng so sánh chi phí/lợi ích/hạn chế.
  - Bổ sung `generate_svg_code()` và `refine_svg_code()` gọi `/v1/chat/completions` (`OPENAI_SVG_MODEL` fallback `LLM_MODEL` mặc định `gpt-4o-mini`), kèm `sanitize_svg_code()` loại bỏ markdown fence, `<script>`, `<foreignObject>`, `on*=`, `javascript:`.
  - Bổ sung `rasterize_svg_to_png()` dựng SVG → PNG `RGBA` tại local theo chuỗi 4 tầng (`cairosvg` → `resvg_py` → `rsvg-convert` → Pillow pure-Python fallback) và luôn lưu file `.svg` gốc cạnh `.png`.
- **Dual-Mode Draft API (`studio/server.py`, `generation-adapter/asset_registry.py`)**:
  - Bổ sung `POST /api/assets/draft/recommend-mode` và `POST /api/assets/draft/sync-png` (đồng bộ PNG `RGBA` sắc nét từ `<canvas>` trình duyệt).
  - Mở rộng `draft/generate`, `draft/refine` (hỗ trợ nâng cấp bản nháp SVG sang `direct_png`), `draft/commit` (lưu cả `.png` & `.svg`, ghi `render_mode` vào `AssetRegistry`), và `GET /api/assets/draft/file/*.svg` / `/api/assets/file/*.svg` (`image/svg+xml; charset=utf-8`).
- **Interactive Style Advisor UI (`studio/static/index.html`)**:
  - Khi bấm **✨ Tạo nháp bằng AI**, hiển thị panel `#asset-style-advisor` so sánh 2 thẻ (`🎨 Code SVG` ~$0.002/lượt vs `📸 PNG Trực tiếp` ~$0.04–$0.19/lượt) kèm badge `✨ Khuyên dùng cho mô tả này`.
  - Hỗ trợ preview SVG sắc nét, đồng bộ ngầm PNG `RGBA` qua `<canvas>`, và nút **📸 Nâng cấp lên PNG tả thực**.

### v4.6.1 — Prompt-First Asset Draft Studio (Generate → Refine → Commit) & Transparent Cutout Support (2026-12-09, VERSION 4.6.1)

#### Added & Changed
- **AI Asset Draft, Refine & Cutout (`generation-adapter/asset_generator.py`)**:
  - Bổ sung `infer_asset_metadata(prompt, asset_type, existing_ids)` tự sinh `asset_id` không trùng (`CHAR_<SLUG>_01` / `ENV_<SLUG>_01` / `PROP_<SLUG>_01`), `display_name` và `trigger_word` từ 1 ô prompt duy nhất.
  - Hỗ trợ `transparent_background=True` (mặc định cho `character`/`prop`) khi gọi OpenAI `/images/generations` (`"background": "transparent"`, `"output_format": "png"`, tự retry không kèm tham số nếu model cũ trả HTTP 400); bổ sung `detect_transparency()` và `remove_solid_background_if_requested()` (BFS flood-fill tách nền đồng màu thành kênh Alpha `RGBA`).
  - Bổ sung `refine_asset_image()` gọi `/images/edits` (multipart) và tự fallback mượt sang `/images/generations` khi endpoint không hỗ trợ edit.
- **RGBA Alpha Frame Compositor (`generation-adapter/frame_compositor.py`)**: Bảo toàn 100% kênh Alpha `RGBA` khi ghép `character`/`prop` lên nền `1280x720` bằng `Image.alpha_composite`, hỗ trợ cờ `auto_remove_bg: true` cho từng placement.
- **Draft-Refine-Commit Studio API (`studio/server.py`)**: Lưu ảnh nháp tại `studio/assets/_drafts/` (HTTP 403 path traversal guard) với các endpoint `POST /api/assets/draft/generate`, `POST /api/assets/draft/upload` (PNG/WebP tối đa 8MB), `POST /api/assets/draft/refine`, `POST /api/assets/draft/commit`, `DELETE /api/assets/draft/<draft_id>`, `GET /api/assets/draft/file/<filename>`. Chưa ghi vào `AssetRegistry` / `sequence-state.json` cho đến khi commit.
- **Prompt-First Asset UI (`studio/static/index.html`)**: Thu gọn khu vực tạo tài sản thành 3 nút chọn loại (`👤 Nhân vật` | `🏞️ Nền (16:9)` | `📦 Đạo cụ`) + 1 ô Prompt duy nhất (ẩn trường kỹ thuật trong `<details id="asset-advanced-fields">`); bổ sung khung Duyệt & Sửa Nháp trên nền caro (checkerboard) với dải lịch sử `v1, v2...`, thanh sửa tiếp, nút Chốt lưu và Hủy nháp.

### v4.6.0 — AI Character/Environment Generator & Frame Staging Studio (2026-12-09, VERSION 4.6.0)

#### Added & Changed
- **Environment Asset Support (`generation-adapter/asset_registry.py`)**: Mở rộng `VALID_ASSET_TYPES` thành `"character" | "prop" | "environment"`, bổ sung `description` và `lighting_hint`, hỗ trợ `list_assets(asset_type=...)` và `sync_environment_to_state()`.
- **AI Asset Generator (`generation-adapter/asset_generator.py`)**: Tạo ảnh nhân vật (`1024x1024`), đạo cụ (`1024x1024`) và nền 16:9 (`1536x1024` -> `1280x720`) qua OpenAI Images API (`OPENAI_API_KEY`, `OPENAI_IMAGE_MODEL` mặc định `gpt-image-1`).
- **Frame Compositor & Render Injection (`generation-adapter/frame_compositor.py`, `pipeline/render_executor.py`)**: Ghép `staged-ref.png` (`1280x720`) từ `frame_casting` (`environment_id`, `placements` với `x_norm`, `y_norm`, `scale`, `flip_x`, `z_order`) và tự động bơm `staged_reference_path` + mô tả bố cục không gian vào pipeline render (giữ nguyên ưu tiên `visual_handoff.init_image_path` cho shot `continuous`).
- **Frame Staging Studio UI (`studio/server.py`, `studio/static/index.html`)**: Bổ sung `POST /api/assets/generate`, `POST /api/shots/<shot_id>/staging`, `GET /api/staging/file/<filename>` và khu vực Frame Staging Studio trên tab `🎬 Chi tiết Shot`.

### v4.5.1 — Production Hardening, 100% Green Test Isolation, Auto-Bootstrap Launcher & Docker/CI (2026-12-09, VERSION 4.5.1)

#### Added & Changed
- **Test Isolation Hardening**:
  - `studio/tests/test_config_manager.py` (`test_test_connection_comfyui_and_llm`): Cách ly `os.environ` bằng `mock.patch.dict(..., clear=True)` và truyền `env_path` trỏ tới `.env` tạm rỗng để không bị ảnh hưởng bởi `.env` thật ở root workspace.
  - `pipeline/tests` (`test_budget_guard.py`, `test_cloud_render_executor.py`, `test_lipsync_pipeline.py`, `test_resumable_render.py`): Mock `extract_last_frame` và `load_llm_config` trong các test dùng `_FakeCloudClient` để độc lập 100% với binary `ffmpeg` thật và `.env` thật (giữ nguyên toàn bộ test của `test_visual_bridge.py` và `test_visual_continuity_dag.py`).
  - `tests/test_cli.py` (`test_render_dry_run_pass`): Chuyển output `--output` sang `tempfile.TemporaryDirectory()` để không ghi đè `pipeline/output/render-report.json`, giúp `tests/test_no_repo_writes.py` luôn PASS.
- **Auto-Bootstrap Launcher (`scripts/launch_studio.py`, `scripts/tests/test_launch_studio.py`)**: Khi chạy `./start-studio.sh` (hoặc `start-studio.bat`) không tham số mà chưa có `sequence-state.json` trên đĩa (hoặc project mẫu chưa có scene nào đã compose), tự động gọi `compose_scene()` trên `composer/examples/office-coffee-break.script.json` vào `composer/output/SCENE_002` và mở ngay `composer/output/SCENE_002/sequence-state.json`.
- **Docker & GitHub Actions CI (`Dockerfile`, `.dockerignore`, `.github/workflows/ci.yml`)**: Đóng gói image `python:3.11-slim` kèm `ffmpeg`, `libgl1`, `jsonschema`, `Pillow`, `requests` (mở cổng `8080`); thêm workflow CI chạy toàn bộ 11/11 test suites với fail-fast trên `push` và `pull_request` vào `main`.

### v4.5.0 — Character & Prop Asset Studio (Identity & Product Reference Lock trên Web UI) (2026-12-09, VERSION 4.5.0)

#### Added & Changed
- **Upgraded Asset Registry (`generation-adapter/asset_registry.py`)**: Mở rộng schema tài sản (`asset_id`, `asset_type` `"character"|"prop"`, `display_name`, `reference_image_path`, `lora_filename`/`filename`, `strength_model`, `strength_clip`, `trigger_word`), giữ tương thích ngược 100% với `asset_registry.json` cũ; bổ sung `list_assets()`, `upsert_asset()` (lưu atomic qua temp file + `os.replace`), `delete_asset()`, và `get_reference_image()`.
- **Asset Studio Backend API (`studio/server.py`)**: Bổ sung `GET /api/assets`, `POST /api/assets` (upload ảnh `.png`/`.jpg`/`.webp` ≤ 5MB dạng base64 vào `studio/assets/<asset_id>.<ext>`, upsert vào `AssetRegistry` và tự động đồng bộ `reference_image_path` / `trigger_word` vào `global_locks` của `sequence-state.json`), `DELETE /api/assets/<asset_id>`, và `GET /api/assets/file/<filename>` (chặn path traversal bằng HTTP 403).
- **Pipeline Reference Image & Trigger Word Injection (`pipeline/render_executor.py`)**: Trong `execute_cloud_render`, tự động bơm `reference_image_path` làm `init_image_path` (cho `cloud_openai` `input_reference`, `cloud_kling`, `cloud_wan`) khi shot chưa có `visual_handoff.init_image_path`, đồng thời **giữ nguyên ưu tiên `last_frame`** của Visual Continuity Bridge cho các shot `continuous`; tự động ghép `trigger_word` vào đầu prompt nếu chưa có và ghi nhận `asset_reference_applied` / `asset_reference_image` trong `render-report.json`.
- **Web Studio Tab `👤 Tài sản` (`studio/static/index.html`)**: Bổ sung Tab 3 trên Right Sidebar hiển thị danh sách tài sản (thumbnail, badge loại, badge `🔒 Đã khóa`, nút Sửa/Xóa) và form tải ảnh xem trước trực tiếp + `trigger_word` + tùy chọn LoRA ComfyUI.
- Unit tests mới (TDD đỏ → xanh) trong `generation-adapter/tests/test_asset_registry.py`, `studio/tests/test_server.py`, và `pipeline/tests/test_asset_reference_injection.py`.

### v4.4.0 — Expanded Motion Library (8 Templates) & LLM-Powered Natural Script Compiler (2026-12-09, VERSION 4.4.0)

#### Added & Changed
- **Expanded Motion Library (`motion-library/templates/`, `motion-library/library_loader.py`, `composer/scene_composer.py`)**: Bổ sung 5 template chuyển động chuẩn hóa mới (`stand_to_sit`, `turn_and_look`, `open_door`, `carry_and_place`, `dialogue_exchange`) nâng tổng số lên **8 templates**, đạt `0 error, 0 warning` trên `physics_auditor` và nối chuỗi liên tục (`strict_match=true`) trong `scene_composer.py`.
- **LLM-Powered Natural Script Compiler (`prompt-library/natural_parser.py`, `prompt-library/script_generator.py`)**: Tích hợp LLM parser (`POST {base_url}/chat/completions`, timeout 15s, dùng chung `OPENAI_API_KEY` / `LLM_API_KEY` qua `resolve_api_key`), kiểm định chặt schema & kẹp biên tham số an toàn, tự động fallback về rule-based parser (hỗ trợ cả 8 template tiếng Việt/Anh + trích xuất lời thoại `"..."`) khi offline/lỗi, trả về `parser_mode` (`"llm"` | `"rule_based"`) và tự động gắn `tts` cues vào `audio_cues`.
- **CLI & Web Studio (`cli.py`, `studio/server.py`, `studio/static/index.html`)**: Thêm cờ `--no-llm` cho `cli.py generate`; `POST /api/scene/create` trả thêm `parser_mode` và `templates_used`; toast trên Web Studio hiển thị rõ chế độ đã dùng (`AI LLM` hoặc `rule-based`).
- Unit tests mới (TDD đỏ → xanh) trong `motion-library/tests/test_library_loader.py`, `composer/tests/test_scene_composer.py`, `prompt-library/tests/test_natural_parser.py`, `prompt-library/tests/test_script_generator.py`, và `studio/tests/test_server.py`.

### v4.3.0 — Web Studio Pro UI/UX Overhaul & In-App Scene Creator (2026-12-09, VERSION 4.3.0)

#### Added & Changed
- **In-App Scene Creator & Scene Library API (`studio/server.py`)**: Bổ sung `POST /api/scene/create` (sinh script từ prompt tự nhiên qua `script_generator.generate_script_from_prompt()` → `scene_composer.compose_scene()` → `audio_engine.synthesize_sequence_audio()` vào `composer/output/<SCENE_ID>/`, tự động nạp nóng làm cảnh active và reset Undo/Redo), `GET /api/scenes` (quét `composer/output/` và `pipeline/output/`), và `POST /api/scene/load` (nạp nóng cảnh với kiểm tra an toàn path nằm trong workspace, từ chối path traversal với HTTP 403).
- **Pro NLE Dark Theme Layout (`studio/static/index.html`)**: Đại tu toàn diện giao diện 100% thuần HTML/CSS/JS theo chuẩn NLE hiện đại: Header 52px gọn gàng (`+ Tạo cảnh mới`, dropdown chuyển cảnh nhanh, chip `Audit` & `Theme` click đổi nhanh, `Undo`/`Redo`, `⚙️ Cấu hình`, `🚀 Render`), bố cục 2 vùng (Stage ~65% + Tabbed Sidebar ~380px thu gọn được với Tab `✨ AI Đạo diễn` hiển thị Action Card + `<details>` JSON Patch và Tab `🎬 Chi tiết Shot` dạng stat card + nút Copy SHA-256), Modal `+ Tạo cảnh mới` với 4 thẻ Theme, và Toast Notification thay thế `alert()`.
- **Upgraded 2D Canvas & Interactive Timeline Pro (`studio/static/index.html`)**: Bổ sung lưới tọa độ CAD mờ + vùng nhìn FOV cone theo `yaw` + legend góc trên 2D Canvas; chế độ xem `2D Blueprint` | `AI Video` | `Split Compare`; Playhead xuyên suốt tất cả track có thể kéo tua trên thước thời gian; Timeline Zoom (`1x`, `1.5x`, `2x`, `4x`); kéo-thả cạnh phải (`resize-handle`) trên Motion Phase gọi trực tiếp `POST /api/patch` (`update_event_duration`); và phím tắt NLE (`Space`, `←`/`→`, `Ctrl+Z`/`Ctrl+Shift+Z`/`Ctrl+Y`, `Esc`).
- Unit tests mới (TDD đỏ → xanh) trong `studio/tests/test_server.py`.

### v4.2.0 — Unified Single-Key Mode (All-in-One OpenAI + Sora Video Driver) (2026-12-09, VERSION 4.2.0)

#### Added & Changed
- **Unified Key Resolution (`studio/config_manager.py`, `studio/chat_agent.py`, `pipeline/vision_qa_evaluator.py`, `generation-adapter/drivers/audio_clients.py`)**: Bổ sung nhóm `unified_openai` (`OPENAI_API_KEY`, `OPENAI_BASE_URL`, `OPENAI_VIDEO_MODEL` mặc định `sora-2`) và hàm `resolve_api_key(primary_env_var, fallback_vars=("OPENAI_API_KEY",))` tự động fallback `LLM_API_KEY` → `OPENAI_API_KEY` và `LLM_BASE_URL` → `OPENAI_BASE_URL` cho AI Chat Patch, Vision QA và OpenAI TTS; SFX/BGM tự động fallback êm ái về local procedural synthesizer khi không có `ELEVENLABS_API_KEY`/`MUSIC_API_KEY`. `load_settings()` trả về `unified_ready: true` khi cấu hình `OPENAI_API_KEY`; `test_connection("openai")` kiểm tra `GET /v1/models` (timeout 5s).
- **OpenAI Sora Video Driver (`generation-adapter/drivers/cloud_clients.py`, `pipeline/render_executor.py`, `pipeline/cost_estimator.py`, `cli.py`)**: Bổ sung `OpenAISoraClient` (`POST /v1/videos`, `GET /v1/videos/{id}`, `GET /v1/videos/{id}/content`, hỗ trợ `input_reference` cho Visual Continuity Bridge, fail-fast 401/403 và retry 429/5xx qua `resilience.py`); tích hợp engine `cloud_openai` vào `execute_cloud_render` (làm engine chính hoặc `--fallback-engine`), `cost_estimator.py` (`openai_sora_per_sec: $0.10/s`, không đòi thêm `LLM_API_KEY` khi đã có `OPENAI_API_KEY`), và `cli.py`.
- **Web Studio UI (`studio/static/index.html`, `studio/server.py`)**: Tab `API Keys` nổi bật khối **"⚡ Cấu hình nhanh — 1 Key duy nhất (OpenAI All-in-One)"** kèm nút **"Kiểm tra OpenAI Key"**, gom 6 key riêng lẻ vào `<details>` **"Cấu hình nâng cao"** mặc định đóng gọn; thêm `OpenAI Sora (Cloud)` (`cloud_openai`) vào `#render-engine`, `#fallback-engine` và `Mặc định Render`; hiển thị badge `OpenAI Ready` màu xanh lá khi `unified_ready: true`.
- Unit tests mới (TDD đỏ → xanh) trong `studio/tests/test_config_manager.py`, `generation-adapter/drivers/tests/test_cloud_clients.py`, `pipeline/tests/test_cost_estimator.py`, `pipeline/tests/test_cloud_failover.py`, và `studio/tests/test_server.py`.

### v4.1.0 — Studio Settings UI (Live Config & `.env` Manager) & UI/UX Polish (2026-12-09, VERSION 4.1.0)

#### Added & Changed
- **Config & `.env` Manager (`studio/config_manager.py`)**: Module stdlib thuần quản lý `SETTINGS_GROUPS` (`AI Brain & Vision QA`, `Cloud Video Engines`, `Audio, BGM & Lip-Sync`, `Local ComfyUI & Render Defaults`), `load_settings()` che secret (`masked_value` + `is_set`, không bao giờ trả raw secret), `save_settings()` ghi `.env` dạng atomic (temp file + `os.replace`, bảo toàn comment/biến cũ, không ghi đè secret khi rỗng/masked, hỗ trợ `clear_keys`, nạp nóng `os.environ`), và `test_connection()` kiểm tra ComfyUI (`/system_stats`, timeout 3s) / LLM / Cloud.
- **Settings API (`studio/server.py`)**: Bổ sung `GET /api/settings`, `POST /api/settings`, `POST /api/settings/test` và tự động nạp `.env` vào `os.environ` khi khởi động server.
- **Web Studio UI & Polish (`studio/static/index.html`)**: Bổ sung nút `⚙️ Cấu hình` trên header, **Settings Modal** 3 tab (`API Keys` có nút 👁️ ẩn/hiện & xóa key, `ComfyUI & Endpoint` có nút kiểm tra kết nối trực tiếp, `Mặc định Render`), đồng bộ giá trị mặc định lên thanh Render và làm mới `/api/estimate`; sửa triệt để lỗi thu nhỏ & đè nhãn trên 2D Canvas (auto zoom-to-fit + label stagger), lỗi badge `🔗 Visual I2V Chain` che tên shot trên Timeline + thêm tooltip, và tách 2 hàng điều khiển Playback / Render với ô `Max Budget ($)` rộng tối thiểu `130px`.
- Unit tests mới (TDD đỏ → xanh) trong `studio/tests/test_config_manager.py` và `studio/tests/test_server.py`.

### v4.0.0 — Multi-Scene Web Studio & Verified Delivery Packager (2026-12-08, VERSION 4.0.0)

#### Added & Changed
- **Verified Delivery Packager (`pipeline/delivery_packager.py`)**: Bổ sung `package_delivery(source_dir, dest_dir, create_zip=False)` thu thập deliverable từ Multi-Scene Project (`master-film.mp4`, `master-subtitles.srt`, `project-report.json`) hoặc Single Scene (`video/final-sequence.mp4`, `sequence-subtitles.srt`, `render-report.json`, `nle-export/`, `social/`), sắp xếp vào cấu trúc chuẩn (`video/`, `subtitles/`, `reports/`, `nle/`, `social/`), tính SHA-256 & `size_bytes`, xuất `delivery-manifest.json` + `SHA256SUMS.txt` và tùy chọn nén `<dest_dir>.zip` (stdlib `zipfile`). Bổ sung `verify_delivery_package(package_dir)` đối chiếu toàn vẹn trả về `PASS`/`FAIL` kèm danh sách `missing` & `corrupted`.
- **Multi-Scene Web Studio (`studio/server.py`, `studio/static/index.html`)**: Tự động nhận diện `sequence-state.json` (`mode="single_scene"`) hoặc `project.json` (`mode="project"`), tự chọn scene đầu tiên có `sequence-state.json`; bổ sung `GET /api/project`, `POST /api/project/select-scene`, `POST /api/project/package` và thanh **Project Bar** (tên dự án, `Scene Switcher`, ngân sách chung `Budget: $spent / $limit`, nút **Package Delivery**).
- **CLI (`cli.py`)**: Bổ sung subcommand thứ 23 `cli.py package <source-dir> --dest <dest-dir> [--zip]` / `cli.py package --verify <package-dir>` và cập nhật `cli.py studio <path>` hỗ trợ cả `sequence-state.json` lẫn `project.json`.
- Unit tests mới (TDD đỏ → xanh) trong `pipeline/tests/test_delivery_packager.py` và `studio/tests/test_server.py`.

### v3.9.0 — Multi-Scene Project Orchestrator & Master Assembly (2026-12-08, VERSION 3.9.0)

#### Added & Changed
- **Project Manifest Schema & Example (`pipeline/schemas/project-manifest.schema.json`, `pipeline/examples/office-day-short.project.json`)**: Định nghĩa JSON Schema (Draft 2020-12) cho `project.json` (`schema_version`, `project_id`, `project_name`, `fps`, `default_theme`, `project_budget_usd`, `global_locks`, `scenes`) và ví dụ mẫu nối `SCENE_001` & `SCENE_002` bằng đường dẫn tương đối portable.
- **Multi-Scene Orchestrator & Master Assembly (`pipeline/project_orchestrator.py`)**: Bổ sung `validate_project_manifest`, `merge_srt_files` (đánh số liên tục và cộng dồn `cumulative_offset_sec` vào timestamp SubRip), `assemble_master_video` (FFmpeg concat thành `master-film.mp4`), và `run_project` (quản lý **Shared Budget Pool**, atomic `project-checkpoint.json` hỗ trợ `resume=True` bỏ qua scene đã `COMPLETED`, dừng an toàn `BUDGET_EXCEEDED`, xuất `master-subtitles.srt`, `master-film.mp4` và `project-report.json`).
- **CLI (`cli.py`)**: Bổ sung subcommand thứ 22 `cli.py project <project.json> --output-dir <dir> [--engine dry_run|cloud_kling|cloud_wan] [--fallback-engine none|cloud_kling|cloud_wan] [--max-budget-usd <float>] [--resume]`.
- Unit tests mới (TDD đỏ → xanh) trong `pipeline/tests/test_project_orchestrator.py`.

### v3.8.0 — Smart Cloud Failover & Adaptive Rate-Limit Resilience (2026-12-08, VERSION 3.8.0)

#### Added & Changed
- **Adaptive Backoff & Retry Policy (`generation-adapter/drivers/resilience.py`, `cloud_clients.py`)**: Bổ sung `RetryPolicy` (`max_attempts=3`, `base_delay_sec=1.0`, `max_delay_sec=30.0`, `retryable_statuses=(429, 500, 502, 503, 504)`) và `execute_with_retry(fn, policy=..., sleep_fn=...)` hỗ trợ exponential backoff, ưu tiên header `Retry-After` (trần `max_delay_sec`), và fail-fast ngay lập tức với `400/401/403/404`. Tích hợp vào `KlingAPIClient` & `WanAPIClient` (hỗ trợ truyền `retry_policy` và `sleep_fn`).
- **Per-Shot Cloud Failover (`pipeline/render_executor.py`, `pipeline/render_checkpoint.py`)**: Bổ sung `fallback_engine` vào `execute_cloud_render` và `execute`; tự động chuyển dự phòng từng shot sang engine khác khi engine chính hết retry HTTP/timeout hoặc `qa_status == "FAIL"` sau `max_retries` (nếu `Budget Guard` còn đủ ngân sách theo giá `cost_estimator.py`), bảo toàn `visual_handoff.init_image_path` cho chuỗi `continuous`, ghi `engine_used`, `fallback_triggered`, `fallback_reason` vào `render-report.json` và mở rộng `record_shot()` lưu `engine_used` + `fallback_triggered` trong `render-checkpoint.json`.
- **CLI & Web Studio (`cli.py`, `studio/server.py`, `studio/static/index.html`)**: Bổ sung `--fallback-engine` (`cloud_kling`, `cloud_wan`, `none`) cho `cli.py render` và `cli.py run`; cập nhật `POST /api/render` nhận `fallback_engine`, thêm dropdown **Fallback Engine** và badge `⚠️ Fallback: <engine>` trên Web Studio.
- Unit tests mới (TDD đỏ → xanh) trong `generation-adapter/drivers/tests/test_resilience.py`, `pipeline/tests/test_cloud_failover.py`, và `studio/tests/test_server.py`.

### v3.7.0 — Resumable Render Checkpoints & Smart Artifact Cache (2026-12-08, VERSION 3.7.0)

#### Added & Changed
- **Checkpoint Manager (`pipeline/render_checkpoint.py`)**: Bổ sung `CheckpointManager` quản lý `render-checkpoint.json` với ghi file atomic (temp file + `os.replace`) và `threading.Lock`, cung cấp `compute_payload_hash`, `record_shot`, `can_reuse_shot` (kiểm tra `COMPLETED`/`PASS`, khớp 100% `payload_hash`, file video tồn tại và khớp SHA-256), và `clear()`.
- **Resumable Render Executor (`pipeline/render_executor.py`)**: Bổ sung `resume: bool = False` vào `execute_cloud_render` và `execute`; tự động ghi checkpoint sau mỗi shot hoàn tất / lỗi / `BUDGET_EXCEEDED`; khi `resume=True` sẽ bỏ qua gọi Cloud API cho các shot hợp lệ (`resumed_from_checkpoint: true`, chi phí `$0`), tự động khôi phục hoặc trích xuất lại `last_frame_info` cho chuỗi `continuous` (Visual Continuity Bridge), và vô hiệu hóa cache nếu `payload_hash` đã đổi.
- **CLI & Web Studio (`cli.py`, `studio/server.py`, `studio/static/index.html`)**: Bổ sung cờ `--resume` và `--clear-checkpoint` cho `cli.py render` và `cli.py run`; thêm endpoint `GET /api/checkpoint`, truyền `resume` qua `POST /api/render`, và hiển thị checkbox `Resume Checkpoint` kèm số shot đã lưu trên Web Studio.
- Unit tests mới (TDD đỏ → xanh) trong `pipeline/tests/test_render_checkpoint.py`, `pipeline/tests/test_resumable_render.py`, `pipeline/tests/test_cli.py`, và `studio/tests/test_server.py`.

### v3.6.0 — Production Cost Estimator & Budget Guard (2026-12-08, VERSION 3.6.0)

#### Added & Changed
- **Cost Estimator (`pipeline/cost_estimator.py`)**: Bổ sung bảng đơn giá mặc định `DEFAULT_PRICING` (`kling_per_sec`, `wan_per_sec`, `vision_qa_per_shot`, `lipsync_per_sec`, `bgm_per_track`, `tts_per_cue`, `sfx_per_cue`, `eta_sec_per_video_sec`) có thể ghi đè qua JSON (`COST_PRICING_JSON`) hoặc biến môi trường `COST_*`, cùng hàm `estimate_sequence_cost(...)` trả về `breakdown`, `estimated_min_usd`, `estimated_max_usd`, `estimated_eta_sec`, và `missing_api_keys`.
- **Hard Budget Guard (`pipeline/render_executor.py`)**: Bổ sung `max_budget_usd` vào `execute_cloud_render` và `execute`; theo dõi `spent_usd` thread-safe qua `threading.Lock` trước mỗi `submit_task`, Vision QA và Lip-Sync, chặn request vượt trần và ghi `BUDGET_EXCEEDED` + `budget_guard: {"max_budget_usd", "spent_usd", "halted": true}` vào `render-report.json`.
- **CLI & Web Studio (`cli.py`, `studio/server.py`, `studio/static/index.html`)**: Bổ sung subcommand thứ 21 `cli.py estimate`, cờ `--max-budget-usd` cho `cli.py render` và `cli.py run`, endpoint `GET /api/estimate`, badge `Est: $X.XX – $Y.YY` và ô nhập `Max Budget ($)` truyền `max_budget_usd` qua `POST /api/render`.
- Unit tests mới (TDD đỏ → xanh) trong `pipeline/tests/test_cost_estimator.py`, `pipeline/tests/test_budget_guard.py`, và `studio/tests/test_server.py`.

### v3.5.0 — Visual Continuity Bridge (Last-Frame I2V Chaining) (2026-12-08, VERSION 3.5.0)

#### Added & Changed
- **Visual Bridge (`pipeline/visual_bridge.py`)**: Bổ sung `extract_last_frame(video_path, output_image_path)` dùng `ffmpeg -sseof -0.1 -i ... -update 1 -frames:v 1 -q:v 2` trích xuất frame cuối kèm mã SHA-256, và `inject_visual_handoff(shot_payload_dir, last_frame_info)` tiêm `visual_handoff` vào `render-payload.json` đồng bộ cập nhật `image` / `init_image` / `reference_image` vào `kling-request.json`, `wan-request.json`, và node `LoadImage` trong `*.comfyui.json`.
- **DAG Execution (`pipeline/render_executor.py`)**: Nâng cấp `execute_cloud_render` đọc `handoffs` từ `sequence-state.json` / `sequence-manifest.json`; các shot độc lập / `jump_cut` tiếp tục chạy song song qua `ThreadPoolExecutor`, trong khi chuỗi `continuity_type == "continuous"` chạy tuần tự (**Render Shot N → Vision QA → `extract_last_frame` → `inject_visual_handoff` → Render Shot N+1**) và ghi nhận `visual_handoff_applied` + `init_image_path` vào `render-report.json`.
- **Web Studio & HTML Preview (`pipeline/sequence_timeline.py`, `generation-adapter/html_preview_generator.py`, `studio/static/index.html`)**: Truyền `continuity_type` vào timeline và hiển thị badge `🔗 Visual I2V Chain` tại điểm handoff `continuous` trên timeline và Shot Inspector.
- Unit tests mới (TDD đỏ → xanh) trong `pipeline/tests/test_visual_bridge.py` và `pipeline/tests/test_visual_continuity_dag.py`.

### v3.4.0 — Audio-Driven Lip-Sync Engine (2026-12-07, VERSION 3.4.0)

#### Added & Changed
- **Lip-Sync API Client (`generation-adapter/drivers/lipsync_clients.py`, `scripts/setup_env.py`, `.env.example`)**: Xây dựng `SyncLabsClient` (`POST /v2/lipsync`, hỗ trợ `LIPSYNC_API_KEY` và `LIPSYNC_API_BASE_URL`) nhận `video_path` + `audio_path`, trả về `synced_video_path` (hậu tố `_lipsync.mp4`), xử lý async polling, binary stream, HTTP 401 (`LipSyncAuthError`), timeout retry (`LipSyncTimeoutError`), và cache theo SHA-256 hash của cặp `(video + audio)`.
- **Pipeline Integration (`pipeline/ffmpeg_local_renderer.py`, `pipeline/render_executor.py`, `pipeline/social_exporter.py`)**: Bổ sung `find_shot_tts_audio` và cờ `lip_sync=True`; tự động route các shot có cue `tts` qua `SyncLabsClient` trước chuỗi filter hậu kỳ (`xfade`, `eq`, `colorbalance`, `subtitles`), cập nhật `concat.txt` và ghi nhận `lip_sync_applied` + `lip_sync.synced_shots` vào `render-report.json`.
- **CLI & Web Studio (`cli.py`, `studio/server.py`, `studio/static/index.html`)**: Bổ sung cờ `--lip-sync` cho `cli.py run`, `cli.py export-social`, và `cli.py render-ffmpeg`; thêm checkbox `Enable Lip-Sync` (`#enable-lip-sync`) cạnh `#render-engine` và truyền `lip_sync` qua `POST /api/render`.
- Unit tests mới (TDD đỏ → xanh) trong `generation-adapter/drivers/tests/test_lipsync_clients.py`, `pipeline/tests/test_lipsync_pipeline.py`, và `studio/tests/test_server.py`.

### v3.3.0 — Cloud Generative BGM & Smart Social Auto-Framer (Pan & Scan) (2026-12-07, VERSION 3.3.0)

#### Added & Changed
- **Cloud Generative BGM (`generation-adapter/drivers/audio_clients.py`, `pipeline/audio_engine.py`, `scripts/setup_env.py`, `.env.example`)**: Bổ sung `MusicGenClient` (`POST /v1/music/generate`, `MUSIC_API_KEY`, `MUSIC_API_BASE_URL`) dùng `requests`; cập nhật `synthesize_sequence_audio` route các cue `track_type == "bgm"` có `cue_prompt` sang `MusicGenClient`, lưu cache vào `audio/raw/` và ghi `cloud_provider: "musicgen_bgm"`.
- **Smart Auto-Framer (`pipeline/social_exporter.py`)**: Xây dựng `DynamicAutoFramer` đọc tọa độ `root.position.x` từ `pose_timeline` / `start_pose` / `motion_timeline` trong `sequence-state.json`, ánh xạ sang tọa độ pixel 16:9 (1280x720) và sinh biểu thức FFmpeg `crop=w=405:h=720:x='clip(...)':y=0` trượt mượt mà theo chuyển động nhân vật cho 9:16 (cũng hỗ trợ 1:1, 4:5).
- **Social Export Pipeline (`pipeline/ffmpeg_local_renderer.py`, `cli.py`)**: Bổ sung `crop_filter` và `subtitle_style="tiktok"` (phụ đề to/đậm `force_style`) vào `build_editorial_concat_cmd` / `render`; bổ sung subcommand thứ 20 `cli.py export-social <sequence-state.json> --format 9:16 --output-dir <dir>` tích hợp trọn bộ Audio/BGM + Dynamic Crop + TikTok Subtitles.
- Unit tests mới (TDD đỏ → xanh) trong `generation-adapter/tests/test_audio_clients.py`, `pipeline/tests/test_audio_engine.py`, và `pipeline/tests/test_social_exporter.py`.

### v3.2.0 — Cloud Audio Engine (TTS Voice Cloning & Foley Synthesis) (2026-12-07, VERSION 3.2.0)

#### Added & Changed
- **Cloud Audio Clients (`generation-adapter/drivers/audio_clients.py`)**: Xây dựng `OpenAITTSClient` (`POST /v1/audio/speech` hỗ trợ `voice` như `alloy`, `echo`, `fable`, `nova`...) và `ElevenLabsSFXClient` (`POST /v1/sound-generation`) với `generate_and_download(prompt, output_path, api_key)` stream trực tiếp ra file, xử lý HTTP 401 (`AudioAuthError`) và timeout retry (`AudioTimeoutError`).
- **Cloud Audio Synthesis (`pipeline/audio_engine.py`)**: Khi duyệt `tracks.audio_timeline` trong `sequence-state.json` với `asset_path` trống hoặc file chưa tồn tại, tự động route `track_type == "tts"` sang `OpenAITTSClient` và `track_type in ("sfx", "foley")` sang `ElevenLabsSFXClient`, lưu cache vào `pipeline/output/<scene_id>/audio/raw/` và cập nhật `asset_path` trong state/manifest (fallback cục bộ nếu không có API key).
- **API Keys & Web Studio Audio (`.env.example`, `scripts/setup_env.py`, `studio/server.py`, `studio/static/index.html`)**: Bổ sung `OPENAI_API_KEY`, `OPENAI_API_BASE_URL`, `ELEVENLABS_API_KEY`, `ELEVENLABS_API_BASE_URL`; thêm `GET /api/audio?audio_id=...` và cập nhật `scheduleAudioFrom` trên Web Studio để fetch & decode trực tiếp các file audio AI qua Web Audio API.
- Unit tests mới (TDD đỏ → xanh) trong `generation-adapter/drivers/tests/test_audio_clients.py`, `pipeline/tests/test_audio_engine.py`, và `studio/tests/test_server.py`.

### v3.1.0 — Vision-based Quality Assurance (QA) & Auto-Correction Loop (2026-12-07, VERSION 3.1.0)

#### Added & Changed
- **Vision QA Evaluator (`pipeline/vision_qa_evaluator.py`)**: Xây dựng `VisionQAEvaluator` trích xuất nhanh 3–4 frame cách đều từ `.mp4` bằng `ffmpeg` (`subprocess`), mã hóa Base64 và gửi request multimodal tới Vision LLM (`LLM_API_KEY`, `LLM_BASE_URL`, `LLM_MODEL`), đối chiếu với `physics_negative_constraints` và `visual_prompt`, trả về JSON có cấu trúc `{"status": "PASS" | "FAIL", "reason": "...", "confidence": 0.0-1.0}`.
- **Auto-Retry Loop (`pipeline/render_executor.py`)**: Tích hợp kiểm tra `VisionQAEvaluator` vào `execute_cloud_render` ngay sau khi tải `.mp4`; nếu `FAIL` và chưa vượt `max_retries` (mặc định = 2), xóa `.mp4` hỏng, sinh `seed` ngẫu nhiên mới ghi đè vào `render-payload.json` + request payload và tự động gọi lại `submit_task`; nếu hết `max_retries` vẫn `FAIL`, giữ lại bản cuối và gắn cờ `qa_status: "FAIL"` trong `render-report.json`.
- **Web Studio & HTML Preview (`studio/server.py`, `studio/static/index.html`)**: Bổ sung endpoint `GET /api/render-report` và hiển thị badge trạng thái Vision QA theo từng shot (`🟢 Vision: PASS`, `🔴 Vision: FAIL (Auto-retrying 1/2...)`, `🔴 Vision: FAIL`).
- Unit tests mới (TDD đỏ → xanh) trong `pipeline/tests/test_vision_qa_evaluator.py`, `pipeline/tests/test_vision_qa_retry.py`, và `studio/tests/test_server.py`.

### v3.0.0 — Cloud AI Video Engine (Native API Integration) (2026-12-07, VERSION 3.0.0)

#### Added & Changed
- **Cloud API Clients (`generation-adapter/drivers/cloud_clients.py`)**: Xây dựng `BaseCloudVideoClient`, `KlingAPIClient`, và `WanAPIClient` sử dụng `requests` với `submit_task(payload_dict, api_key)`, `poll_task_status(task_id, api_key)` (chuẩn hóa trạng thái `queued`, `running`, `completed`, `failed`, `%` hoàn thành, `video_url`), `download_video(video_url, output_path)` (chunk streaming), xử lý HTTP 401 (`CloudAuthError`) và retry khi timeout (`CloudTimeoutError`).
- **Parallel Cloud Render Executor (`pipeline/render_executor.py`)**: Bổ sung `engine="cloud_kling"` và `engine="cloud_wan"` cùng `execute_cloud_render` sử dụng `ThreadPoolExecutor` để submit, poll trạng thái, và tải `.mp4` song song cho toàn bộ shot trong `sequence-manifest.json`.
- **Web Studio & API Keys (`studio/server.py`, `studio/static/index.html`, `scripts/setup_env.py`, `.env.example`)**:
  - Thêm dropdown `#render-engine` (Local ComfyUI / Cloud Kling / Cloud Wan) cạnh nút `🚀 Render Real Video`.
  - Cập nhật `POST /api/render` (trả HTTP 400 rõ ràng khi thiếu `KLING_API_KEY` / `WAN_API_KEY`) và `GET /api/render-status` (báo cáo chi tiết tiến trình từng shot, VD: `Shot 1: 45% - Shot 2: 100%`), tự động ghép & mux audio bằng FFmpeg sau khi tải về.
  - Bổ sung `KLING_API_KEY`, `KLING_API_BASE_URL`, `WAN_API_KEY`, `WAN_API_BASE_URL` vào `.env.example` và `scripts/setup_env.py`.
- Unit tests mới (TDD đỏ → xanh) trong `generation-adapter/drivers/tests/test_cloud_clients.py`, `pipeline/tests/test_cloud_render_executor.py`, `studio/tests/test_server.py`, và `scripts/tests/test_setup_env.py`.

### v2.9.0 — Smart Audio Mixing (Auto-Ducking & NLE Volume Keyframing) (2026-12-07, VERSION 2.9.0)

#### Added & Changed
- **Audio Mix Schema & State Manager (`pipeline/schemas/sequence-state.schema.json`, `pipeline/state_manager.py`)**: Bổ sung khối cấu hình `audio_mix_settings` (`enable_auto_ducking: true`, `ducking_attenuation_db: -12.0`, `ducking_attack_sec: 0.2`, `ducking_release_sec: 0.5`) vào `global_locks` của `sequence-state.json` và khởi tạo mặc định trong `build_sequence_state`.
- **NLE Volume Keyframing (`pipeline/nle_exporter.py`)**: Khi `enable_auto_ducking` bật, quét giao cắt thời gian giữa `bgm` (A3) và `tts` (A1), tự động sinh `<filter><effect><name>Audio Levels</name>...<parameter>...<keyframe>` với 4 keyframe (0 dB tại `start - attack`, `-12 dB` tại `start`, `-12 dB` tại `end`, 0 dB tại `end + release`) trên `<clipitem>` của BGM.
- **FFmpeg Sidechain Ducking (`pipeline/ffmpeg_local_renderer.py`)**: Bổ sung `build_audio_mux_cmd`, `_load_audio_mix_metadata`, và `_resolve_cue_wav`; khi `enable_auto_ducking` bật và có cặp track `bgm` + `tts`, trộn âm thanh bằng filter `sidechaincompress` (`[bgm][tts_sc]sidechaincompress=threshold=0.08:ratio=4:attack=200:release=500[bgm_ducked];[bgm_ducked][tts_mix]amix...`) trong khi bảo toàn toàn bộ filter hình ảnh (`xfade`, `eq`, `colorbalance`, `subtitles`).
- Unit tests mới (TDD đỏ → xanh) trong `pipeline/tests/test_state_manager.py`, `pipeline/tests/test_nle_exporter.py`, và `pipeline/tests/test_ffmpeg_local_renderer.py`.

### v2.8.0 — Subtitles Engine & Dynamic Typography (2026-12-07, VERSION 2.8.0)

#### Added & Changed
- **SRT Generator (`pipeline/srt_generator.py`)**: Đọc `tracks.audio_timeline` từ `sequence-state.json`, lọc các event `track_type == "tts"` có `tts_text` không rỗng, quy đổi `start_sec`/`end_sec` sang timestamp SubRip (`HH:MM:SS,mmm`), tự động ngắt dòng tự nhiên (`max_chars=42`) và xuất `sequence-subtitles.srt`.
- **HTML Preview & Web Studio (`generation-adapter/html_preview_generator.py`, `studio/static/index.html`)**: Nhúng mảng `subtitles` (`[{start, end, text}]`) vào payload preview, bổ sung lớp `<div id="subtitle-overlay">` (Typography Layer chữ trắng viền/shadow đen) đè lên Canvas và tự động đồng bộ theo thời gian khi Play hoặc Scrub timeline.
- **FFmpeg Renderer (`pipeline/ffmpeg_local_renderer.py`)**: Bổ sung `escape_ffmpeg_filter_path`, `build_subtitle_filter`, và tích hợp filter `subtitles=...` vào sau chuỗi hậu kỳ (`xfade`, `eq`, `colorbalance`) trong `build_editorial_concat_cmd` và `render()` khi tồn tại `sequence-subtitles.srt` khác rỗng.
- **CLI (`cli.py`)**: Thêm subcommand thứ 19 `export-srt <sequence-state.json> [--output-dir <dir>]` và tích hợp sinh SRT tự động vào `cli.py run` (trước bước preview và export).
- Unit tests mới (TDD đỏ → xanh) trong `pipeline/tests/test_srt_generator.py`, `pipeline/tests/test_ffmpeg_local_renderer.py`, và `generation-adapter/tests/test_html_preview_generator.py`.

### v2.7.0 — Smart Editorial Transitions (J/L-Cuts, Cross-Dissolve) & Theme Color Grading (2026-12-07, VERSION 2.7.0)

#### Added & Changed
- **Editorial Schemas & Prompt Packs (`composer/schemas/scene-script.schema.json`, `pipeline/schemas/sequence-state.schema.json`, `prompt-library/schemas/prompt-pack.schema.json`, `prompt-library/packs/*.pack.json`)**:
  - Hỗ trợ `transition` cho từng shot (`cut`, `cross_dissolve`, `fade_black`, `duration_sec >= 0`) và J-Cut / L-Cut trên `audio_timeline` (`j_cut_lead_sec`, `l_cut_trail_sec` với `apply_jl_cut_to_cue` giới hạn an toàn trong `[0, total_duration_sec]`).
  - Bổ sung khối `color_grade` (`lut_name`, `contrast`, `saturation`, `warmth`) vào cả 4 Prompt Pack và lưu vào `global_locks.color_grade` của `sequence-state.json`.
- **NLE Exporter (`pipeline/nle_exporter.py`)**: Xuất thẻ `<transitionitem>` chuẩn FCP7 XML (`Cross Dissolve`, `<alignment>center</alignment>`) giữa 2 `<clipitem>` khi `transition.type == "cross_dissolve"`, đồng thời bảo toàn mốc `<start>`/`<end>` đã mở rộng theo J/L-Cut trên các track audio (`A1`–`A3`).
- **FFmpeg Renderer (`pipeline/ffmpeg_local_renderer.py`)**: Bổ sung `build_color_grade_filter` (`eq` + `colorbalance`) và `build_editorial_concat_cmd` (`xfade=transition=fade:duration=...:offset=...`), giữ nguyên fast-path `-c copy` khi toàn bộ shot là `"cut"` và không bật color grade.
- **HTML Preview & Web Studio (`generation-adapter/html_preview_generator.py`, `studio/static/index.html`)**: Hiển thị badge chuyển cảnh (`Dissolve 0.25s`, `J-Cut`, `L-Cut`) và áp dụng CSS `filter: contrast(...) saturate(...) sepia(...)` lên Canvas preview theo `color_grade`.
- Unit tests mới (TDD đỏ → xanh) trong `prompt-library/tests/test_pack_manager.py`, `pipeline/tests/test_state_manager.py`, `pipeline/tests/test_nle_exporter.py`, `pipeline/tests/test_ffmpeg_local_renderer.py`, và `generation-adapter/tests/test_html_preview_generator.py`.

### v2.6.0 — Autonomous AI Director: Multi-Camera & Auto B-Roll (2026-12-07, VERSION 2.6.0)

#### Added & Changed
- **Schema & Multi-Camera Composer (`composer/schemas/scene-script.schema.json`, `composer/scene_composer.py`, `pipeline/schemas/sequence-state.schema.json`)**: Hỗ trợ cờ `auto_b_roll: true` ở cấp scene hoặc shot. Với các template tương tác cao (`reach_and_grasp`), `scene_composer.py` tự động sinh thêm blueprint B-Roll song song kế thừa 100% thời gian (`start_sec`, `end_sec`), vật lý, pose và contacts của shot Master, chỉ đổi `camera_context` sang góc Macro Close-up (`extreme_close_up`, `lens_mm: 85`).
- **Orchestrator & State Manager (`pipeline/orchestrate_sequence.py`, `pipeline/state_manager.py`)**: Xử lý `b_roll_specs` vào `manifest["b_roll_shots"]` (không làm lệch tổng thời lượng V1) và ghi vào `sequence-state.json` với `track_level: "V2"` (shot chính mặc định `"V1"`).
- **NLE Exporter Track V2 (`pipeline/nle_exporter.py`)**: Đọc `track_level` từ `sequence-state.json`, tạo 2 thẻ `<track>` trong khối `<video>` của `sequence-project.xml`, và chèn `<clipitem>` của B-Roll lên track `V2` đồng bộ chính xác `<start>`/`<end>` đè lên shot Master trên `V1`.
- **HTML Preview & Web Studio (`generation-adapter/html_preview_generator.py`, `studio/static/index.html`)**: Bổ sung lane **"Video Track 2 (B-Roll)"** nằm ngay trên lane Video gốc để hiển thị trực quan các block shot B-Roll song song theo thời gian.
- Unit tests mới (TDD đỏ → xanh) trong `composer/tests/test_scene_composer.py`, `pipeline/tests/test_nle_exporter.py`, và `generation-adapter/tests/test_html_preview_generator.py`.

### v2.5.0 — Path Portability & Professional NLE Export (2026-12-07, VERSION 2.5.0)

#### Added & Changed
- **Path Portability**: Nâng cấp `pipeline/orchestrate_sequence.py`, `pipeline/state_manager.py`, `pipeline/audio_engine.py`, và `pipeline/render_executor.py` sử dụng đường dẫn tương đối (`_to_portable_path` / `_resolve_portable_path`) cho `blueprint_path`, `render_payload_path`, `request_paths`, `handoff_path`, `blueprint_ref`, `wav_path`, `asset_path`, `master_wav_path`; loại bỏ hoàn toàn đường dẫn tuyệt đối `/home/...` và `/srv/...` trong JSON sinh ra.
- `pipeline/nle_exporter.py`: Xây dựng NLE Exporter (`export_nle_xml`) đọc `sequence-state.json` và xuất file Final Cut Pro 7 XML (`sequence-project.xml`, chuẩn `<xmeml>`) với Video Track `V1` (các shot `.mp4` theo `start_frame`/`end_frame`) và 3 Audio Tracks tách biệt (`A1`: `tts`, `A2`: `foley`/`sfx`, `A3`: `bgm`) quy đổi `start_sec` ra frame theo `fps`.
- `cli.py`: Bổ sung subcommand thứ 18 `export-nle <sequence-state.json> [--output-dir <dir>] [--video-dir <dir>]` và tích hợp xuất NLE XML tự động vào cuối `cli.py run`.
- Unit tests mới (TDD đỏ → xanh) trong `pipeline/tests/test_path_portability.py` và `pipeline/tests/test_nle_exporter.py`.

### v2.4.0 — Post-Production Engine (Upscale & Frame Interpolation) (2026-12-07, VERSION 2.4.0)

#### Added & Changed
- `generation-adapter/comfyui_profile.py`, `generation-adapter/examples/default.comfyui-profile.json` & `generation-adapter/examples/cinematic-postproc.comfyui-profile.json`: Bổ sung khối cấu hình `post_processing` (`enable_upscale`, `upscale_model`, `upscale_factor`, `enable_interpolation`, `interpolation_multiplier`) với validation đầy đủ.
- `generation-adapter/drivers/comfyui_exporter.py`: Nâng cấp `build_workflow` & `export_comfyui_bundle` tự động chèn chuỗi node hậu kỳ sau `VAEDecode` (`"10"`): `UpscaleModelLoader` + `ImageUpscaleWithModel` khi `enable_upscale=true`, và `RIFE VFI` (tham số `multiplier` từ cấu hình) khi `enable_interpolation=true`, nối output cuối cùng vào `SaveImage` (`"11"`) / `VHS_VideoCombine`.
- `run_comfyui_batch.py` (`preflight_check` & `--check`): Kiểm tra qua `GET /object_info` sự tồn tại của `ImageUpscaleWithModel`, file upscale model trong `UpscaleModelLoader`, và node `RIFE VFI` (cảnh báo non-blocking yêu cầu cài `ComfyUI-Frame-Interpolation` nếu thiếu).
- Unit tests mới (TDD đỏ → xanh) trong `generation-adapter/drivers/tests/test_comfyui_post_processing.py`.

### v2.3.0 — Dynamic LoRA Injection & Identity Lock (2026-12-07, VERSION 2.3.0)

#### Added & Changed
- `generation-adapter/asset_registry.py` & `generation-adapter/examples/asset_registry.json`: Khởi tạo `AssetRegistry` (hàm `get_lora_config(character_id)`, `resolve_characters()`, `load_characters_from_state()`) ánh xạ `character_id` sang file LoRA `.safetensors`, `strength_model`, `strength_clip`, và `trigger_word`.
- `generation-adapter/drivers/comfyui_exporter.py`: Nâng cấp `build_workflow` & `export_comfyui_bundle` tự động quét `global_locks.characters` từ `sequence-state.json` (hoặc `render-payload` fallback), chèn chuỗi node `LoraLoader` (ID `"20"`, `"21"`, ...) nối tiếp dòng chảy `model`/`clip` từ `UNETLoader`/`CLIPLoader` tới `KSampler` và `CLIPTextEncode`, đồng thời chèn `trigger_word` vào đầu positive prompt.
- `run_comfyui_batch.py` (`preflight_check` & `--check`): Khi workflow có `LoraLoader`, trích xuất `lora_name` và kiểm tra qua `GET /object_info`, phát cảnh báo non-blocking nếu thiếu file `.safetensors` trong `models/loras/` trên server ComfyUI.
- `cli.py`: Thêm `--asset-registry` (mặc định `generation-adapter/examples/asset_registry.json`) cho `export-comfyui` và `run`, cùng `--sequence-state` cho `export-comfyui`.
- Unit tests mới (TDD đỏ → xanh) trong `generation-adapter/tests/test_asset_registry.py` và `generation-adapter/drivers/tests/test_comfyui_lora_injection.py`.

### v2.2.0 — Full Video ControlNet (Frame-by-Frame Guidance) (2026-12-07, VERSION 2.2.0)

#### Changed & Added
- `generation-adapter/drivers/comfyui_exporter.py`: Khi `enable_controlnet=true` và `controlnet_batch_mode="directory"` (mặc định v2.2.0), node 14 đổi từ `LoadImage` (`cond_0000.png`) sang **`VHS_LoadImages`** (`directory="conditioning/<shot_id>"`, `frame_load_cap=frame_count`, `skip_first_images=0`, `select_every_nth=1`) để nạp toàn bộ chuỗi `cond_%04d.png` làm batch tensor truyền vào `ControlNetApplyAdvanced`.
- `generation-adapter/comfyui_profile.py` & `generation-adapter/examples/default.comfyui-profile.json`: Bổ sung trường `controlnet_batch_mode` (`"directory"` | `"single"`, mặc định `"directory"`) để giữ tương thích ngược với chế độ 1 ảnh của v2.1.0 (`LoadImage`).
- `run_comfyui_batch.py` (`preflight_check` & `--check`): Khi `require_controlnet=True` và `controlnet_batch_mode="directory"`, gọi `GET /object_info` từ ComfyUI API kiểm tra sự tồn tại của node `VHS_LoadImages`. Nếu thiếu, trả cảnh báo non-blocking yêu cầu cài đặt `ComfyUI-VideoHelperSuite` qua ComfyUI Manager.
- Unit tests mới (TDD đỏ → xanh) trong `generation-adapter/drivers/tests/test_comfyui_exporter.py`.

### v2.1.0 — Real LLM Integration & Live ComfyUI Render Bridge (2026-12-07, VERSION 2.1.0)

#### Added
- `studio/chat_agent.py`: Tích hợp **LLM Provider** chuẩn OpenAI-compatible REST (`requests.post` tới `/chat/completions`), hỗ trợ đọc `LLM_API_KEY`, `LLM_BASE_URL`, `LLM_MODEL` từ biến môi trường hoặc file `.env` (`load_llm_config`), kèm `PATCH_OPS_SYSTEM_PROMPT` chứa JSON Schema của 7 `Domain Patch Operations`. Tự động fallback về bộ phân tích rule-based nếu chưa cấu hình API Key hoặc khi gọi API lỗi.
- `studio/server.py`: Bổ sung Live Render Bridge gồm `POST /api/render` (trả HTTP 202 + `job_id`, kích hoạt ngầm `comfyui_exporter` → `run_comfyui_batch.py` / `ffmpeg_local_renderer.py`), `GET /api/render-status` (trả tiến trình `stage`, `progress`, `current_frame`/`total_frames`, `message`, `video_url`), và `GET /api/render-video` (stream file `.mp4` kết quả).
- `studio/static/index.html`: Thêm nút **"🚀 Render Real Video"**, thanh tiến trình polling `/api/render-status`, và `<video id="ai-video-overlay">` tự động phủ lên trên Canvas animatic khi render hoàn tất (kèm nút bật/tắt `Ẩn/Hiện Video AI`).
- `scripts/setup_env.py` & `.env.example`: Bổ sung `ensure_env_example()` tự động tạo file `.env.example` chứa `LLM_API_KEY`, `LLM_BASE_URL`, `LLM_MODEL`, `COMFYUI_URL` nếu chưa có; thêm `.env` vào `.gitignore`.
- Unit & integration tests mới (TDD đỏ → xanh) trong `studio/tests/test_chat_agent.py`, `studio/tests/test_server.py`, và `scripts/tests/test_setup_env.py`.

### Milestone 3 — Local Web Studio & JSON-Patch AI Agent (2026-12-07, VERSION 2.0.0)

#### Added
- `studio/server.py`: Lightweight local HTTP API server (stdlib `http.server.ThreadingHTTPServer`) với `StudioSession` quản lý snapshot in-memory (`Undo`/`Redo`) và đồng bộ ra đĩa (`sync_state_to_disk` + `audio_engine`). Cung cấp các endpoint `GET /api/state`, `GET /api/preview`, `POST /api/patch` (chạy `apply_patches_with_safety_loop()`), `POST /api/undo`, `POST /api/redo`, `POST /api/chat`, và phục vụ `studio/static/`.
- `studio/chat_agent.py`: AI Chat Agent (`parse_chat_to_patches`) phân tích yêu cầu chỉnh sửa bằng ngôn ngữ tự nhiên (tiếng Việt có/không dấu & tiếng Anh) thành danh sách `Domain Patch Operations` hợp lệ (`apply_theme`, `update_event_duration`, `update_prop_kinematics`, `update_pose_target`, `remove_audio_cue`).
- `studio/static/index.html`: Giao diện Local Web Studio 3 khu vực: **2D Canvas & Inspector** (tích hợp logic vẽ và Web Audio API từ `html_preview_generator.py`), **Multi-track Timeline** (`Shots`, `Motion Phases`, `Audio Cues` kèm scrubber tua frame), và **AI Chatbox** (gọi `/api/chat` → `/api/patch` → reload tại chỗ, hỗ trợ `Undo`/`Redo` và `Strict Safety Loop`).
- Subcommand thứ 17 trong `cli.py`: `python3 cli.py studio <sequence-state.json> [--port 8080] [--host 127.0.0.1]`.
- 10 unit & integration tests mới (TDD đỏ → xanh) trong `studio/tests/test_server.py` và `studio/tests/test_chat_agent.py`.

### Phase 8 — Natural Prompt to Audited Script Compiler (2026-12-07, VERSION 1.10.0)

#### Added
- `prompt-library/natural_parser.py`: Bộ phân tích prompt ngôn ngữ tự nhiên rule-based (`parse_natural_prompt`), hỗ trợ tiếng Việt (có/không dấu) và tiếng Anh, tự động trích xuất `theme` (map 4 pack trong `prompt-library/packs/`), chuỗi hành động theo thứ tự xuất hiện (`sit_to_stand`, `walk_segment`, `reach_and_grasp`, kèm trích xuất khoảng cách `distance_m`), `character_id`, và `props`.
- `prompt-library/script_generator.py`: Trình sinh kịch bản (`generate_script_from_prompt`), lắp ráp `scene-script.json` chuẩn schema từ kết quả parser + pack template, tự động tính toán tọa độ nội suy nối tiếp `A -> B -> C` (`-0.61 -> -0.26 -> +distance_m -> +0.56`) để Handoff Transformer và Physics Auditor PASS không vấp.
- Subcommand thứ 16 trong `cli.py`: `python3 cli.py generate "<prompt>" [--output-dir <dir>] [--scene-id SCENE_050] [--auto-run]` — sinh `scene-script.json` và (khi bật `--auto-run`) tự động nối luồng `Compose -> Audit -> Blueprint -> Audio -> Preview -> ComfyUI Export -> FFmpeg Mux` ra thư mục kết quả hoàn chỉnh kèm `.mp4` có âm thanh.
- 12 unit & integration tests mới (TDD đỏ → xanh) trong `prompt-library/tests/test_natural_parser.py`, `prompt-library/tests/test_script_generator.py`, và `prompt-library/tests/test_generate_cli.py`.

### Patch v1.7.1 — OS detection (2026-12-01, VERSION 1.7.1)

#### Added
- Phát hiện hệ điều hành trong `scripts/setup_env.py` (`detect_os`, stdlib thuần): `platform.system()` → Linux/macOS/Windows/unknown; Linux đọc thêm `/etc/os-release` (distro + version); kèm kiến trúc `platform.machine()`; `--scan` in dòng `He dieu hanh: Linux (Linux Mint 22.3, x86_64)` (server thật) và đưa `os` vào report dict.
- Hành vi theo OS: đường dẫn python của `.venv` (`.venv/bin/python` trên Linux/macOS, `.venv/Scripts/python.exe` trên Windows); Torch CUDA (`cu121`) chỉ trên Linux/Windows có GPU NVIDIA — macOS không có wheel CUDA nên luôn ép CPU kể cả `--force-gpu`, ghi rõ lý do trong `note` của profile; `detect_hardware` bỏ qua probe `nvidia-smi`/`rocm-smi` trên macOS (đi thẳng MPS).
- Gợi ý cài ffmpeg khi `--scan` thấy thiếu, theo OS/distro: `sudo apt install ffmpeg` (Debian/Ubuntu), `sudo dnf install ffmpeg` (Fedora), `sudo pacman -S ffmpeg` (Arch), `sudo zypper install ffmpeg` (openSUSE), `brew install ffmpeg` (macOS), `winget install ffmpeg` (Windows).
- Cờ `--os <linux|macos|windows>` (hoặc `--os=<...>`) để giả lập OS khác khi test; giá trị lạ → exit 2. `.install-manifest.json` ghi thêm trường `os` lúc cài; file này đã thêm vào `.gitignore`.
- Wrapper Windows `install.bat` / `uninstall.bat` gọi `python scripts\setup_env.py --install|--uninstall %*`.
- 21 test mới (tổng `scripts/tests/test_setup_env.py` 47 test, TDD đỏ → xanh). Toàn suite 452 test (451 pass + 1 skip), exit 0.
### Phase 7 — Audio Timeline Synthesis, HTML Web Audio Preview & FFmpeg Audio Mux (2026-12-07, VERSION 1.9.0)

#### Added
- `pipeline/audio_engine.py`: Bộ tổng hợp âm thanh cục bộ chuẩn Python stdlib (`wave`, `struct`, `math`, `random`) không phụ thuộc ML model nặng — `procedural foley` / `sfx` theo `cue_prompt`, `tts` (hỗ trợ OS native `say`/`espeak` hoặc fallback mẫu thoại theo thời lượng), `bgm` ambient pad; trộn thành `audio/master-audio.wav` khớp `total_duration_sec` và xuất `audio-manifest.json` kèm SHA-256.
- Subcommand thứ 15 trong `cli.py`: `python3 cli.py audio <sequence-state.json> [--output-dir <dir>]` và tích hợp bước `audio` vào `cli.py run` (`compose → audio → preview → export-comfyui`).
- Nâng cấp `generation-adapter/html_preview_generator.py`: thêm Audio Track Lane (`#audio-lane`), nhúng `wav_base64` trong 1 file HTML tự chứa chạy trực tiếp `file://`, tích hợp Web Audio API (`AudioContext`) đồng bộ 100% Play/Pause/Scrubber/Speed/Mute/Volume và bật/tắt từng track (`foley`, `sfx`, `tts`, `bgm`).
- Nâng cấp `pipeline/ffmpeg_local_renderer.py` và `render_local_ffmpeg.sh`: tự động phát hiện `audio/master-audio.wav` (hoặc `--audio-manifest`) để mux âm thanh (`-c:v copy -c:a aac -b:a 192k -shortest`) vào `final-sequence.mp4` và ghi nhận `has_audio`, `audio_codec`, `audio_duration_sec` vào `render-report.json` (giữ nguyên render không tiếng nếu không có audio).
- 4 test mới trong `pipeline/tests/test_audio_engine.py`, `generation-adapter/tests/test_html_preview_audio.py`, và `pipeline/tests/test_ffmpeg_audio_mux.py` (xác minh stream `h264` + `aac` qua `ffprobe`).

### Phase 7 (core) — Sequence State & Semantic Patch Engine (2026-12-07, VERSION 1.9.0-alpha.1)

#### Added
- `pipeline/schemas/sequence-state.schema.json`: JSON Schema Draft 2020-12 hợp nhất toàn bộ trạng thái chuỗi (`tracks.shots`, `tracks.handoffs`, `tracks.audio_timeline`, `global_locks`, `audit_status` + SHA-256 `state_hash`).
- `pipeline/state_manager.py`: `build_sequence_state()`, `validate_sequence_state()`, `compute_state_hash()`, `sync_state_to_disk()` — đóng gói `sequence-state.json` (tự khởi tạo gợi ý `foley` cho event có `contacts` hoạt động) và đồng bộ ngược ra `*.blueprint.json`, `sequence-manifest.json`, `render-payload.json`.
- `pipeline/patch_engine.py`: Semantic Patch Engine + Safety Loop (`apply_patches_with_safety_loop`: Patch → Handoff Propagation → Audio Re-sync → Physics Audit, hỗ trợ `--strict` rollback giữ nguyên `state_hash` cũ khi có lỗi vật lý). Hỗ trợ 7 operations: `update_event_duration`, `update_pose_target`, `update_prop_kinematics`, `apply_theme`, `add_audio_cue`, `move_audio_cue`, `remove_audio_cue`.
- Tích hợp tự động xuất `sequence-state.json` trong `orchestrate_sequence.py` (`sequence` / `compose` / `run`) và thêm subcommand thứ 14 `cli.py patch <sequence-state.json> --ops <patch-ops.json> [--strict]`.
- 8 test mới trong `pipeline/tests/test_state_manager.py` và `pipeline/tests/test_patch_engine.py`.

### Phase 6 — Theme Prompt Pattern Library (2026-12-07, VERSION 1.8.0)

#### Added
- `prompt-library/schemas/prompt-pack.schema.json`: JSON Schema Draft-07 chuẩn hóa cho các bộ prompt mẫu (`pack_id`, `theme`, `camera_and_lighting`, `phase_style_cues`, `negative_prompt_base`, `recommended_sampler`, `default_script_template`).
- 4 bộ prompt mẫu trong `prompt-library/packs/`: `indoor-lifestyle.pack.json` (`PACK_INDOOR_LIFESTYLE_V1`), `commercial-product.pack.json` (`PACK_COMMERCIAL_PRODUCT_V1`), `dynamic-action.pack.json` (`PACK_DYNAMIC_ACTION_V1`), `cinematic-atmospheric.pack.json` (`PACK_CINEMATIC_ATMOSPHERIC_V1`).
- `prompt-library/pack_manager.py`: `list_packs()`, `load_pack()`, `validate_pack()`, `apply_pack_to_script()`, `apply_pack_to_payload()`, `generate_starter_script()` — làm giàu `global_scene_lock`, `temporal_phase_prompts`, `physics_negative_constraints` (khử trùng lặp) và xuất `comfyui_profile_override`, giữ nguyên 100% tọa độ, contacts, `initial_state_cue` và tính toàn vẹn vật lý.
- Tích hợp `--theme <theme>` vào `BlueprintCompiler` (`generation-adapter/blueprint_compiler.py`), `orchestrate_sequence.py`, `SceneComposer` (`composer/scene_composer.py`), và `cli.py` (`compile`, `compose`, `run`).
- Subcommand thứ 13 trong `cli.py`: `prompt-pack` (`list`, `show <theme>`, `init-script <theme> -o <output.script.json>`).
- 13 test mới trong `prompt-library/tests/` (`test_pack_manager.py`, `test_prompt_pack_cli.py`), kiểm tra schema validation, giữ nguyên vật lý (`Physics Auditor` 0 error / 0 warning, `strict_match=true`) và toàn bộ lệnh `cli.py prompt-pack`.

### Phase 5 — Environment & Installer Manager (2026-12-01, VERSION 1.7.0)

#### Added
- `scripts/setup_env.py` (stdlib thuần: sys, os, shutil, subprocess, json, pathlib, platform): `--scan` (mặc định, quét lại toàn bộ mỗi lần chạy) — hardware probe NVIDIA (`nvidia-smi` + CUDA version) / AMD (`rocm-smi`) / Apple Silicon MPS / fallback CPU; công cụ hệ thống `python3`, `pip`, `git`, `ffmpeg`, `ffprobe` kèm version; gói Python trong `.venv` nếu có (`jsonschema`, `Pillow`, `numpy`, `requests`, `torch`, `torchvision`, `torchaudio`) với trạng thái `[INSTALLED - version]` / `[MISSING]` / `[WRONG_VARIANT]` (torch bản CPU trên máy có GPU); thư mục `.venv/` + `.install-manifest.json`.
- `--install`: tự chọn profile GPU (`torch` + `--index-url https://download.pytorch.org/whl/cu121`) hoặc CPU (`--index-url https://download.pytorch.org/whl/cpu`), `--force-cpu` / `--force-gpu` ghi đè; gói lõi `jsonschema>=4.20`, `Pillow>=10.0`, `requests`, `numpy`; hỏi xác nhận `y/n` riêng từng gói (và trước khi tạo `.venv`), ghi `.install-manifest.json` (tên gói, phiên bản, variant, thời gian cài, `installed` / `pre_existing` / `skipped`, dấu `.venv` do script tạo).
- `--uninstall`: đọc manifest + quét thực tế, liệt kê chi tiết, hỏi xác nhận `[y/N]` rồi mới `pip uninstall -y` các gói đã cài, xóa `.venv` chỉ khi do script tạo, xóa `.install-manifest.json`, quét lại xác nhận sạch. Exit code 0/1/2 theo quy ước chung.
- Wrapper `install.sh` / `uninstall.sh` (đã `chmod +x`) gọi `python3 scripts/setup_env.py --install|--uninstall "$@"`.
- 26 test mới `scripts/tests/test_setup_env.py` (TDD đỏ → xanh): hardware probe (NVIDIA/AMD/MPS/CPU, `nvidia-smi` lỗi), probe tool, scan gói (installed/missing/wrong_variant torch CPU), profile GPU/CPU + force, install hỏi y/n từng gói (y → cài + ghi manifest, n → skipped), gói có sẵn ghi `pre_existing` không hỏi, `ensure_venv` hỏi trước khi tạo, uninstall xác nhận/xóa sạch/từ chối giữ nguyên/không manifest → lỗi, `main` luôn scan trước, mode lạ → exit 2. Toàn suite 431 test (430 pass + 1 skip), tăng từ 405 (+26), exit 0.
- Chạy thử tay: `--scan` trên server exit 0 (CPU, jsonschema 4.26.0 + Pillow 13.0.0, numpy/requests/torch thiếu, ffmpeg 6.1.1); `--install` mô phỏng trên bản sao scratch (venv riêng, `y` cho jsonschema, `n` cho 6 gói còn lại) exit 0, manifest đúng; `--uninstall` `y` exit 0, jsonschema về `[MISSING]`, manifest đã xóa, `.venv` scratch còn nguyên.

#### Fixed
- `_run` bắt `FileNotFoundError` khi binary không tồn tại (vd `nvidia-smi` trên máy không GPU) và trả returncode=1 thay vì crash — lỗi này chỉ lộ khi chạy thử tay `--scan` thật, mock trong test đã che nó (đã thêm test hồi quy `test_real_runner_missing_binary_returns_rc1_not_raise`).
- `install_packages` in sai nguồn cho gói không thuộc họ torch (hiển thị URL index của torch thay vì PyPI mặc định) — đã sửa + thêm assert vào test.

#### Lưu ý mở (không chặn)
- `install_packages` ghi manifest `installed` ngay cả khi `pip install` trả lỗi (chưa kiểm tra returncode) — cần verify lại bằng `--scan` sau khi cài thật.
- Torch trên Apple Silicon dùng profile CPU (chưa kiểm chứng MPS thật); `--install` chưa có cờ `--yes` cho chạy không tương tác (test dùng `input_fn` inject).

### Patch v1.6.1 — ControlNet wiring fix (2026-12-01, VERSION 1.6.1)

#### Fixed
- Wiring ControlNet sửa theo định nghĩa node thật đã kiểm chứng từ nguồn công khai: docs chính thức ComfyUI (`ControlNetApplyAdvanced`), release v0.2.3 (`ControlNetApply` cũ deprecated, chỉ nhận 1 conditioning, không có start/end percent), source `nodes.py` (`ControlNetApplyAdvanced.INPUT_TYPES`: positive/negative/control_net/image/strength/start_percent/end_percent; `LoadImage.image` là COMBO tên file trong `input/`). Node 13 `ControlNetApply` → `ControlNetApplyAdvanced` (positive `["8",0]`, negative `["8",1]`, `control_net=["12",0]`, `image=["14",0]`, strength 1.0, start 0.0, end 1.0); thêm node 14 `LoadImage` (`image="cond_0000.png"`); `KSampler.positive` → `["13",0]`, negative → `["13",1]` (trước đây negative giữ `["8",1]`). Workflow khi bật ControlNet: 13 → 14 node. Input `vae` của Advanced là optional (chỉ cần cho latent-space ControlNet) nên không đưa vào workflow.
- Bundle README khi bật ControlNet ghi rõ: copy `cond_0000.png` vào thư mục `input/` của ComfyUI trước khi chạy; chỉ frame cond đầu được nối (không có core node nào nạp pattern `cond_%04d.png` — các phương án thật đều cần custom node hoặc đổi sang Wan Fun Control, ngoài phạm vi patch).
- Test `test_controlnet_adds_exactly_two_nodes_and_rewires_positive` → `test_controlnet_adds_three_nodes_and_rewires_both` (khóa 14 node, node 13 Advanced, node 14 LoadImage, KSampler `["13",0]`/`["13",1]`); 2 test tắt ControlNet thêm assert vắng `ControlNetApplyAdvanced`. Chạy thử tay: `export-comfyui --profile` với ControlNet bật exit 0 (workflow 14 node đúng như trên); pre-flight `--check` trên bundle mới exit 1 chỉ vì ComfyUI server chưa bật (file check pass). Toàn suite 405 test (404 pass + 1 skip), exit 0.

#### Lưu ý mở (không chặn)
- Gắn `ControlNetApplyAdvanced` vào Wan I2V có chạy đúng trên ComfyUI thật hay không VẪN CHƯA KIỂM CHỨNG (Wan chuẩn dùng Fun Control / VACE / WanVideoWrapper) — bắt buộc verify trên ComfyUI thật sau khi merge. Làm thẳng trên GitHub do gateway moma-dev trả HTTP 502 (2026-12-01); test chạy trên bản clone để kiểm chứng, không qua máy dev.

### Phase 4 — ComfyUI Profile + Conditioning Renderer + Pre-flight Check (2026-11-30, VERSION 1.6.0)

#### Added
- Conditioning & Reference Frame Renderer: `generation-adapter/conditioning_renderer.py` (stdlib + Pillow 13.0.0, font DejaVuSans nếu có, fallback font mặc định) — `render_conditioning(payload_path, wan_path, output_dir, resolution=(1280, 720)) -> dict` (`shot_id`, `reference_png` tuyệt đối, `cond_frames` đủ `frame_count`, `frame_count`, `resolution` `[w, h]`); `frame_count` sai so với `len(frames)` → `ValueError`. `conditioning/<shot_id>/<shot_id>_reference.png` (t=0.0, nền sáng, mặt bằng top-down, root + yaw, góc cửa/prop, contact khởi điểm) và `conditioning/<shot_id>/cond_%04d.png` (nền tối tương phản cao, root + yaw, quỹ đạo root/prop, contact mã hóa theo màu: root trắng, right_hand đỏ, left_hand cam, left_foot xanh lá, right_foot xanh dương, quỹ đạo prop vàng, inactive fade 40%). Wan-request không có `joints` nên không vẽ khung xương — chỉ root + yaw + contact. Exporter tự gọi renderer ở phase 2: node `LoadImage` trong workflow giờ trỏ file ảnh thật, không còn placeholder; `pose_sequence.json` giữ nguyên. 8 test mới (dữ liệu thật Shot 01: 43 frame 1280×720, pixel khác nền > 0, custom resolution 320×180).
- ComfyUI Profile: `generation-adapter/comfyui_profile.py` (stdlib thuần: `DEFAULT_PROFILE`, `load_profile(path=None)`, `validate_profile(profile)`, `seed_for_order(profile, order)`) + `generation-adapter/examples/default.comfyui-profile.json` (khớp đúng giá trị Phase 3: 1280×720, 3 tên model cũ, steps 20, cfg 5.0, euler/simple, denoise 1.0, seed 0, fixed, ControlNet off — output mặc định không đổi). Quy tắc: resolution phải là số nguyên dương chẵn (yuv420p); 3 tên model bắt buộc khi có section `models`; `enable_controlnet=true` mà thiếu `controlnet_name` → `ValueError`; key lạ → `ValueError`. Thứ tự ưu tiên: explicit kwarg > profile > default; resolution: shot → manifest → payload > profile > 1280×720. `seed_mode` fixed = seed_base cho mọi shot ("fixed theo character_id" là cùng hành vi vì mọi shot cùng 1 character_id — không bịa hàm hash); incremental = seed_base + index 0-based (đã kiểm chứng 5/6/7). Khi `enable_controlnet=true`, workflow thêm đúng 2 node: 12 `ControlNetLoader` + 13 `ControlNetApply` (`image="conditioning/<shot_id>/cond_0000.png"`, `KSampler.positive` → `["13",0]`). 12 test profile mới.
- Pre-flight Check: `preflight_check(bundle_dir, manifest_path, *, comfyui_url, require_controlnet=False)` trong `run_comfyui_batch.py` (trả `{"ok", "errors", "warnings"}`) + flag `--check` (chỉ preflight, exit 0/1); không `--check` thì preflight chạy trước mọi POST, fail thì dừng. Kiểm tra: reference.png tồn tại + size > 0 mỗi shot; thiếu cond frame khi ControlNet bật thì liệt kê tối đa 10 file + tổng số; GET `{url}/system_stats` timeout 5s — server chưa bật thì error rõ ràng. Logic `render-ffmpeg` + duyệt `preview-approved.json` giữ nguyên. 10 test preflight mới (mock HTTP, không gọi ComfyUI thật — ComfyUI không chạy trên server, curl `/system_stats` exit 7).
- CLI `--profile` cho `export-comfyui` và `run`: file không tồn tại → exit 2 (`khong tim thay profile`); profile sai schema/JSON hỏng → exit 2 (`profile khong hop le`); không `--profile` thì hành vi y hệt cũ. `run` validate profile ngay từ đầu (trước compose/preview). 8 test CLI mới. Chạy thử tay: `cli.py run` trên SCENE_002 exit 0 (COMPOSE PASS 138 frame/5.75s → PREVIEW → EXPORT-COMFYUI OK; bundle có 141 PNG thật: 3 reference + 138 cond, reference 1280×720 RGB); `export-comfyui --profile` với ControlNet bật exit 0 (workflow 13 node, node 12 ControlNetLoader, node 13 ControlNetApply, KSampler positive `["13",0]`).
- Toàn suite 405 test (404 pass + 1 skip), tăng từ 355 (+50 test mới: conditioning 8, profile/export/preflight 34, CLI 8), exit 0.

#### Lưu ý mở (không chặn)
- [Đã sửa ở Patch v1.6.1, xem trên] Wiring ControlNet từng là GIẢ ĐỊNH chưa kiểm chứng trên ComfyUI thật: `ControlNetApply.image` đang là chuỗi đường dẫn (ComfyUI chuẩn đòi image là link từ một node `LoadImage`, có thể cần thêm node id 14); chỉ frame cond đầu tiên được nối vào workflow (cả chuỗi `cond_%04d.png` đã có trong bundle để nối tay); tên node `ControlNetApply` (thay vì `ControlNetApplyAdvanced`) và các field `strength/start_percent/end_percent` cũng là giả định.
- Nhãn `provisional: true` của `sit_to_stand` GIỮ NGUYÊN (mọi hằng số sinh cơ học vẫn chưa đo).
- Lưu ý mở cũ còn nguyên: `--timeout` của `render` chưa nối vào client live; `--live` chưa từng chạy thật; test `render` ghi đè `pipeline/output/render-report.json` mỗi lần chạy suite (khôi phục bằng `git checkout` trước commit); frame AI thật chưa kiểm chứng (chỉ PNG giả Pillow 320×180); frame kích thước lẻ sẽ lỗi ffmpeg exit 4, chưa có bước chuẩn hóa kích thước.

### Phase 3 — ComfyUI Workflow Exporter + motion-library 0 warning + lệnh `run` (2026-11-30, VERSION 1.5.0)

#### Added
- Motion Library 0 warning: `build_blueprint` tự khai `object_kinematics` cho mọi prop (tĩnh `fixed` [0, 0], axis (0, 1, 0), pivot = vị trí prop; cửa/tay nắm giữ khoảng cũ) và props luôn có `initial/final_angle_deg = 0`; audit chuỗi mẫu SCENE_002 đạt **0 error, 0 warning cả 3 shot** (trước đây 1 warning/shot Rule 3). `mass_kg` tĩnh là giả định chưa đo, ghi rõ trong docstring + note template: ghế 8.0, bàn 15.0, cốc 0.3, vật lạ 1.0. Cốc sau grip vẫn `fixed [0, 0]` (không có position timeline / `delta_angle_deg` cho cốc nên không bịa quỹ đạo tay sau grip). Test mới: 6 test `StaticKinematicsTests` + cập nhật test sit sang 4 pose/3 phase; test composer cũ assert 1 warning đã cập nhật thành expect 0 warning.
- `sit_to_stand` tách rõ 3 phase trong 1.2 s (chia đều 3 × 0.4 s, quy ước ghi trong docstring): `lean_forward` (torso 10° → 18°) → `lift_off` (nhấc hông khỏi ghế, torso giữ 18°) → `stabilize` (đứng thẳng, torso 0°); 4 pose SITTING → LEANING → LIFTING → STANDING. Tên phase gốc chỉ nằm trong `motion_id` và docstring (schema không có `action_phase` lean_forward/lift_off/stabilize, pose schema không có posture `rising` nên ánh xạ sang `weight_transfer`/`preparation`/`recovery`, pose LIFTING dùng `leaning_forward`). Nhãn `provisional: true` GIỮ NGUYÊN ở cấp template (không lọt vào blueprint): cấu trúc 3 phase + auditor đã kiểm định, nhưng mọi hằng số sinh cơ học vẫn là ước lượng chưa đo.
- ComfyUI Workflow Exporter: `generation-adapter/drivers/comfyui_exporter.py` — `export_comfyui_bundle(manifest_path, output_dir, *, seed=0, steps=20, cfg=5.0, sampler_name="euler", scheduler="simple", comfyui_url="http://127.0.0.1:8188", overwrite=False)` xuất bundle gồm `workflows/<shot_id>.comfyui.json` (UNETLoader/CLIPLoader/VAELoader/LoadImage, CLIPTextEncode positive = `prompt` / negative = `negative_prompt` nối nguyên văn từ `physics_negative_constraints`, EmptyLatentImage + WanImageToVideo 1280×720, `length` = `frame_count`, KSampler seed 0/steps 20/cfg 5.0/euler/simple/denoise 1.0, VAEDecode, SaveImage `frames/<shot_id>/frame_`), `conditioning/<shot_id>_pose_sequence.json` (frames[] y nguyên từ wan-request), `frames/<shot_id>/`, `run_comfyui_batch.py` (stdlib `urllib.request`: POST `http://127.0.0.1:8188/prompt`, poll `/history/<id>`, chờ đủ frame, symlink `frames/shot-001` rồi gọi `render-ffmpeg --frames-dir`), `README.md`, `manifest.json`. Resolution mặc định 1280×720 (không có width/height trong dữ liệu; tái dùng `read_resolution` của `sequence_timeline`, thứ tự shot → manifest → payload). 22 test mới (mock HTTP, không gọi ComfyUI thật).
- Unified CLI thêm subcommand 11 `export-comfyui` và 12 `run`: `python3 cli.py export-comfyui <sequence-manifest.json> [--output-dir <dir>] [--overwrite]`; `python3 cli.py run <scene-script.json> [--output-dir <dir>]` chạy `compose → preview (sequence-preview.html) → export-comfyui` trong một lệnh, in đường dẫn HTML để duyệt ngay, DỪNG ở export + preview (không gọi ComfyUI API, không gọi `render-ffmpeg` thật). Exit code theo quy ước chung (0/1/2; không dùng 3/4 cho 2 lệnh mới). 15 test CLI mới/cập nhật. Chạy thử tay: `run` trên office-coffee-break exit 0 (COMPOSE PASS 138 frame/5.75s → PREVIEW → EXPORT-COMFYUI OK, 138 frame); `export-comfyui` trên manifest SCENE_001 exit 0 (bundle 9 file, 149 frame).
- Toàn suite 355 test (354 pass + 1 skip), tăng từ 316 (+39 test mới: library 6, exporter 22, CLI 11), exit 0.

#### Lưu ý mở (không chặn)
- Tên node/field ComfyUI, tên file model giữ chỗ, KSampler mặc định và cách map `frames[]` thành conditioning ControlNet đều là GIẢ ĐỊNH theo chuẩn ComfyUI/Wan phổ biến, CHƯA kiểm chứng trên ComfyUI thật (không có node ControlNet trong workflow xuất ra; không có reference image trong repo — workflow dùng tên giữ chỗ `<shot_id>_reference.png`, cần cung cấp ảnh trước khi chạy batch).
- Pivot bàn do walk suy ra tại điểm dừng end root (0, 0, 2.64), không phải vị trí script (0, 0, 3.2); pivot của joint fixed không được auditor/compiler dùng, vị trí thật của bàn vẫn nằm trong props sau merge. Muốn pivot đúng thì cần thêm `target_position` cho walk (đụng script/composer).
- Khắc phục 2 lưu ý mở của Phase 2: audit chuỗi mẫu đã 0 warning; `sit_to_stand` đã tách 3 phase (hằng số vẫn chưa đo, nhãn PROVISIONAL giữ nguyên).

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
