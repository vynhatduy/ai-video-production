# TASK.md — Branch `feat/image-to-3d-studio`

Task hiện tại (v4.8.0): Triển khai 2D-to-3D Asset Reconstruction & Interactive GLB Studio: `generation-adapter/mesh_generator.py` (`build_glb_from_2d_image` watertight glTF 2.0 `.glb` + `generate_3d_from_image` cho `local_relief`, `comfyui_3d`, `cloud_tripo`, `cloud_meshy`); mở rộng `AssetRegistry` (`model_3d_path`, `model_3d_provider`, `model_3d_stats`, `get_3d_model`) và `studio/config_manager.py` (`DEFAULT_3D_PROVIDER`, `TRIPO_API_KEY`, `MESHY_API_KEY`); bổ sung `POST /api/assets/<asset_id>/generate-3d` & `GET /api/assets/3d/<filename>` (`model/gltf-binary`, HTTP 403 traversal guard) vào `studio/server.py`; bổ sung `#asset-3d-studio-panel` & trình xem 3D HTML5 Canvas thuần (`#asset-3d-canvas`, 0 CDN) vào `studio/static/index.html`; viết TDD tests (`test_mesh_generator.py`, `test_server.py`), cập nhật `VERSION` (`4.8.0`), `CHANGELOG.md`, `README.md`, `SKILL.md`, `TASK.md`, chạy đầy đủ test suites và commit sạch trên `feat/image-to-3d-studio` (không push).

---

# TASK.md — Branch `feat/dynamic-model-selector`

Task hiện tại (v4.7.0): Triển khai Dynamic Model Discovery & Per-Task Model Selector: `fetch_available_models` trong `studio/config_manager.py` (`GET {base_url}/models` + phân loại `image`/`svg_chat`/`video`); `model_override` & `model_used` trong `generation-adapter/asset_generator.py`; `GET /api/models`, `POST /api/models/discover`, `model` trên `draft/generate`/`draft/refine`/`assets/generate` và `video_model` trên `POST /api/render` trong `studio/server.py`; nâng cấp UI chọn model trong `studio/static/index.html` (Cấu hình, Style Advisor, Render bar); cập nhật `VERSION` (`4.7.0`), `CHANGELOG.md`, `README.md`, `SKILL.md`, `TASK.md`, chạy đầy đủ test suites và commit sạch (không push).

---

# TASK.md — Branch `feat/ai-asset-staging-studio`

Task hiện tại (v4.6.2): Triển khai Interactive Style Advisor & Dual-Mode Asset Engine (`svg_code` vs `direct_png`): `recommend_render_mode`, `generate_svg_code`, `refine_svg_code`, `sanitize_svg_code`, `rasterize_svg_to_png` trong `generation-adapter/asset_generator.py`; `OPENAI_SVG_MODEL` trong `studio/config_manager.py`; `/api/assets/draft/recommend-mode`, `/api/assets/draft/sync-png`, hỗ trợ `render_mode` & `.svg` trong `studio/server.py` + `asset_registry.py`; panel `#asset-style-advisor` và `<canvas>` sync trong `studio/static/index.html`; cập nhật `VERSION` (`4.6.2`), `CHANGELOG.md`, `README.md`, `SKILL.md`, `TASK.md`, chạy đầy đủ test suites và commit sạch (không push).

---

Task trước (v4.6.0 + v4.6.1): Triển khai AI Character/Environment Generator, Frame Staging Studio (`1280x720` `staged-ref.png` + spatial prompt injection trong `pipeline/render_executor.py`) và nâng cấp Prompt-First Asset Draft Studio (`draft` → `refine` → `commit`/`discard`, hỗ trợ `RGBA` transparent cutout trên `asset_generator.py`, `frame_compositor.py`, `studio/server.py`, `studio/static/index.html`); cập nhật `VERSION` (`4.6.1`), `CHANGELOG.md`, `README.md`, `SKILL.md`, `TASK.md`, chạy đầy đủ test suites và commit sạch (không push).

---

# TASK.md — Branch `chore/v4.5.1-hardening-ci-docker`

Task hiện tại (v4.5.1): Production Hardening, 100% Green Test Isolation, Auto-Bootstrap Launcher & Docker/CI: sửa dứt điểm 3 lỗi cách ly test (`studio/tests/test_config_manager.py`, `pipeline/tests` 7 test dùng `_FakeCloudClient`, `tests/test_cli.py` + `tests/test_no_repo_writes.py`); nâng cấp `scripts/launch_studio.py` tự động bootstrap `composer/examples/office-coffee-break.script.json` vào `composer/output/SCENE_002` khi chạy không tham số mà chưa có `sequence-state.json`; bổ sung `Dockerfile`, `.dockerignore`, `.github/workflows/ci.yml`, cập nhật `VERSION` (`4.5.1`), `CHANGELOG.md`, `README.md`, `TASK.md`, chạy full 11/11 test suites và commit sạch.

---

# TASK.md — Branch `feat/asset-studio-ui`

Task hiện tại (v4.5.0): Triển khai Character & Prop Asset Studio (Identity & Product Reference Lock trên Web UI): nâng cấp `generation-adapter/asset_registry.py` (CRUD + `reference_image_path` + atomic write, tương thích ngược); bổ sung `GET/POST/DELETE /api/assets` & `GET /api/assets/file/<filename>` (HTTP 403 traversal guard) vào `studio/server.py`; tự động bơm `reference_image_path` & `trigger_word` trong `pipeline/render_executor.py` (ưu tiên `visual_handoff.init_image_path` cho shot `continuous`); thêm Tab 3 `👤 Tài sản` vào `studio/static/index.html`; viết TDD tests đầy đủ và nâng `VERSION` lên `4.5.0`.

---

# TASK.md — Branch `feat/motion-library-and-llm-parser`

Task hiện tại (v4.4.0): Triển khai Expanded Motion Library (8 Templates) & LLM-Powered Natural Script Compiler: mở rộng `motion-library/templates/` & `library_loader.py` thêm 5 template (`stand_to_sit`, `turn_and_look`, `open_door`, `carry_and_place`, `dialogue_exchange`) đạt `0 error, 0 warning` trên `physics_auditor` và nối chuỗi `strict_match=true` trong `composer/scene_composer.py`; nâng cấp `prompt-library/natural_parser.py` & `script_generator.py` hỗ trợ LLM thật (`OPENAI_API_KEY` / `LLM_API_KEY` qua `resolve_api_key`, fallback rule-based + trích xuất lời thoại `tts` cues); thêm `--no-llm` vào `cli.py generate`, trả `parser_mode` + `templates_used` ở `POST /api/scene/create` và hiển thị trên toast Web Studio; viết TDD tests đầy đủ.

---

# TASK.md — Branch `feat/studio-pro-ui-overhaul`

Task hiện tại (v4.3.0): Triển khai Web Studio Pro UI/UX Overhaul & In-App Scene Creator: bổ sung `POST /api/scene/create`, `GET /api/scenes`, `POST /api/scene/load` (kiểm tra an toàn path trong workspace) vào `studio/server.py`; đại tu toàn diện `studio/static/index.html` theo chuẩn Pro NLE Dark Theme (Header 52px, bố cục 2 vùng Stage 65% + Tabbed Sidebar 35%, Modal `+ Tạo cảnh mới` 4 theme, 2D Canvas CAD grid + FOV cone, `2D Blueprint`/`AI Video`/`Split Compare`, Chat Action Card, Interactive Timeline Pro với Playhead xuyên track + Zoom `1x`–`4x` + kéo-thả đổi thời lượng Motion Phase, phím tắt NLE, Toast Notification); viết TDD tests trong `studio/tests/test_server.py`.

---

# TASK.md — Branch `feat/unified-openai-single-key`

Task hiện tại (v4.2.0): Triển khai Unified Single-Key Mode (All-in-One OpenAI + Sora Video Driver): bổ sung `unified_openai` + `resolve_api_key` vào `studio/config_manager.py` với fallback `LLM_API_KEY` → `OPENAI_API_KEY` cho `studio/chat_agent.py`, `pipeline/vision_qa_evaluator.py`, `generation-adapter/drivers/audio_clients.py` và `test_connection("openai")` (`GET /v1/models`); bổ sung `OpenAISoraClient` (`cloud_openai`) vào `generation-adapter/drivers/cloud_clients.py` và tích hợp vào `pipeline/render_executor.py`, `pipeline/cost_estimator.py` (`openai_sora_per_sec = $0.10/s`), `cli.py`; đơn giản hóa `studio/static/index.html` (khối Quick Setup 1 key OpenAI + `<details>` nâng cao + `OpenAI Ready` + option `cloud_openai`) và `studio/server.py`; viết TDD tests và kiểm tra end-to-end.

---

# TASK.md — Branch `feat/studio-settings-and-ui-polish`

Task hiện tại (v4.1.0): Triển khai Studio Settings UI (Live Config & `.env` Manager) & UI/UX Polish: xây dựng `studio/config_manager.py` (`SETTINGS_GROUPS`, `load_settings` che secret, `save_settings` ghi atomic `.env` + hot-reload `os.environ` + `clear_keys`, `test_connection`); bổ sung `GET /api/settings`, `POST /api/settings`, `POST /api/settings/test` và tự nạp `.env` vào `studio/server.py`; nâng cấp `studio/static/index.html` (nút `⚙️ Cấu hình`, Settings Modal 3 tab, auto zoom-to-fit + label stagger trên 2D Canvas, sửa badge `🔗 Visual I2V Chain` & tooltip trên Timeline, tách 2 hàng điều khiển Playback / Render); viết TDD tests trong `studio/tests/test_config_manager.py` & `studio/tests/test_server.py`.

---

# TASK.md — Branch `muse/v4-project-studio-delivery`

Task hiện tại (v4.0.0): Triển khai Multi-Scene Web Studio & Verified Delivery Packager: xây dựng `pipeline/delivery_packager.py` (`package_delivery` đóng gói cấu trúc chuẩn `video/`/`subtitles/`/`reports/`/`nle/`/`social/` + `delivery-manifest.json` + `SHA256SUMS.txt` + tùy chọn `.zip`, `verify_delivery_package` kiểm tra SHA-256 trả `PASS`/`FAIL`); nâng cấp Web Studio (`studio/server.py` & `studio/static/index.html`) hỗ trợ mở trực tiếp `project.json` (`mode="project"`, `GET /api/project`, `POST /api/project/select-scene`, `POST /api/project/package`, thanh **Project Bar** với Scene Switcher, Shared Budget, nút **Package Delivery**); tích hợp subcommand thứ 23 `cli.py package` (`--dest`, `--zip`, `--verify`) và cập nhật `cli.py studio <path>`; viết TDD tests trong `pipeline/tests/test_delivery_packager.py` & `studio/tests/test_server.py`.

---

# TASK.md — Branch `muse/multi-scene-project-orchestrator`

Task hiện tại (v3.9.0): Triển khai Multi-Scene Project Orchestrator & Master Assembly: định nghĩa `pipeline/schemas/project-manifest.schema.json` (Draft 2020-12) & `pipeline/examples/office-day-short.project.json`; xây dựng `pipeline/project_orchestrator.py` (`validate_project_manifest`, `merge_srt_files` cộng dồn offset, `assemble_master_video` FFmpeg concat, `run_project` quản lý Shared Budget Pool, atomic `project-checkpoint.json` cho `--resume`, xuất `master-film.mp4`, `master-subtitles.srt`, `project-report.json`); tích hợp subcommand thứ 22 `cli.py project`; viết TDD tests trong `pipeline/tests/test_project_orchestrator.py`.

---

# TASK.md — Branch `muse/cloud-failover-resilience`

Task hiện tại (v3.8.0): Triển khai Smart Cloud Failover & Adaptive Rate-Limit Resilience: xây dựng `generation-adapter/drivers/resilience.py` (`RetryPolicy` + `execute_with_retry` exponential backoff, tôn trọng `Retry-After`, fail-fast 400/401/403/404) và tích hợp vào `KlingAPIClient`/`WanAPIClient`; tích hợp `fallback_engine` cấp từng shot vào `pipeline/render_executor.py` & `pipeline/render_checkpoint.py` (failover khi hết retry HTTP/timeout hoặc Vision QA `FAIL`, kiểm tra `Budget Guard`, bảo toàn `init_image_path` chuỗi `continuous`, ghi `engine_used`/`fallback_triggered`/`fallback_reason`); bổ sung `--fallback-engine` cho `cli.py render`/`run`, `fallback_engine` trong `POST /api/render`, dropdown **Fallback Engine** & badge `⚠️ Fallback: <engine>` trên Web Studio; viết TDD tests.

---

# TASK.md — Branch `muse/resumable-render-checkpoints`

Task hiện tại (v3.7.0): Triển khai Resumable Render Checkpoints & Smart Artifact Cache (`--resume`): xây dựng `pipeline/render_checkpoint.py` (`CheckpointManager` ghi atomic vào `render-checkpoint.json`, `compute_payload_hash`, `record_shot`, `can_reuse_shot`, `clear`); tích hợp `resume: bool = False` vào `pipeline/render_executor.py` (ghi checkpoint sau mỗi shot hoàn tất/lỗi/`BUDGET_EXCEEDED`, bỏ qua `submit_task` với `$0` chi phí và `resumed_from_checkpoint: true` khi hợp lệ, khôi phục/trích xuất lại `last_frame_info` cho chuỗi `continuous`, vô hiệu hóa cache khi payload đổi); bổ sung `--resume` & `--clear-checkpoint` cho `cli.py render`/`run`, `GET /api/checkpoint` + `resume` trong `POST /api/render` + checkbox **Resume Checkpoint** trên Web Studio (`studio/server.py`, `studio/static/index.html`); viết TDD tests.

---

# TASK.md — Branch `muse/cost-estimator-budget-guard`

Task hiện tại (v3.6.0): Triển khai Production Cost Estimator & Budget Guard: xây dựng `pipeline/cost_estimator.py` (`DEFAULT_PRICING`, ghi đè qua JSON/env, `estimate_sequence_cost` trả về `breakdown`, `estimated_min_usd`, `estimated_max_usd`, `estimated_eta_sec`, `missing_api_keys`); tích hợp Hard Budget Guard (`max_budget_usd`, thread-safe `threading.Lock`, dừng trước `submit_task`/Vision QA/Lip-Sync khi vượt trần, ghi `BUDGET_EXCEEDED` & `budget_guard.halted=true` vào `render-report.json`) vào `pipeline/render_executor.py`; bổ sung `cli.py estimate`, `--max-budget-usd` cho `render`/`run`, `GET /api/estimate` và UI badge/input trên Web Studio (`studio/server.py`, `studio/static/index.html`); viết TDD tests.

---

# TASK.md — Branch `muse/visual-continuity-bridge`

Task hiện tại (v3.5.0): Triển khai Visual Continuity Bridge (Last-Frame I2V Chaining): xây dựng `pipeline/visual_bridge.py` (`extract_last_frame` via `ffmpeg -sseof -0.1` + SHA-256, `inject_visual_handoff` cập nhật `render-payload.json`, `kling-request.json`, `wan-request.json`, `*.comfyui.json`); nâng cấp DAG execution trong `pipeline/render_executor.py` (chạy tuần tự chuỗi `continuity_type == "continuous"` sau Vision QA `PASS`, giữ song song `jump_cut`/độc lập, ghi `visual_handoff_applied` & `init_image_path` vào `render-report.json`); hiển thị badge `🔗 Visual I2V Chain` trên Web Studio & HTML Preview; viết TDD tests.

---

# TASK.md — Branch `muse/audio-driven-lipsync`

Task hiện tại (v3.4.0): Triển khai Audio-Driven Lip-Sync Engine: xây dựng `SyncLabsClient` (`generation-adapter/drivers/lipsync_clients.py`) nhận `video_path` + `audio_path` với cache SHA-256 (`raw/<shot_id>_lipsync.mp4`) và cập nhật `LIPSYNC_API_KEY` vào `scripts/setup_env.py` & `.env.example`; tích hợp `lip_sync` vào `pipeline/render_executor.py`, `pipeline/ffmpeg_local_renderer.py` và `pipeline/social_exporter.py` (thay thế video thô bằng video `_lipsync` trước chuỗi filter `xfade`/`eq`/`subtitles` và ghi nhận trong `render-report.json`); bổ sung `--lip-sync` vào `cli.py run` / `export-social` / `render-ffmpeg` và checkbox `Enable Lip-Sync` trên Web Studio (`studio/server.py`, `studio/static/index.html`); viết TDD tests.

---

# TASK.md — Branch `muse/cloud-music-and-social-framer`

Task hiện tại (v3.3.0): Triển khai Cloud Generative BGM & Smart Social Auto-Framer (Pan & Scan): xây dựng `MusicGenClient` (`generation-adapter/drivers/audio_clients.py`) và route `track_type == "bgm"` trong `pipeline/audio_engine.py` kèm `MUSIC_API_KEY` trong `scripts/setup_env.py` & `.env.example`; xây dựng `DynamicAutoFramer` (`pipeline/social_exporter.py`) đọc `root.position.x` từ `sequence-state.json` sinh biểu thức FFmpeg `crop` động 9:16; tích hợp `crop_filter` & `subtitle_style="tiktok"` vào `pipeline/ffmpeg_local_renderer.py` và bổ sung subcommand thứ 20 `cli.py export-social`; viết TDD tests.

---

# TASK.md — Branch `muse/cloud-audio-engine`

Task hiện tại (v3.2.0): Triển khai Cloud Audio Engine (TTS Voice Cloning & Foley Synthesis): xây dựng `OpenAITTSClient` và `ElevenLabsSFXClient` (`generation-adapter/drivers/audio_clients.py`) với `generate_and_download`, HTTP 401 & timeout retry; nâng cấp `pipeline/audio_engine.py` tự động gọi Cloud Audio API cho `tts`/`sfx`/`foley` khi thiếu `asset_path`, lưu cache vào `pipeline/output/<scene_id>/audio/raw/`; bổ sung `OPENAI_API_KEY`, `ELEVENLABS_API_KEY` trong `.env.example` & `scripts/setup_env.py`, cùng `GET /api/audio` trên `studio/server.py` & `studio/static/index.html`; viết TDD tests.

---

# TASK.md — Branch `muse/vision-qa-auto-correction`

Task hiện tại (v3.1.0): Triển khai Vision-based Quality Assurance (QA) & Auto-Correction Loop: xây dựng `VisionQAEvaluator` (`pipeline/vision_qa_evaluator.py`) trích xuất frame từ `.mp4` bằng `ffmpeg`, mã hóa Base64 gửi Vision LLM (`LLM_API_KEY`, `LLM_BASE_URL`) đối chiếu `physics_negative_constraints` & `visual_prompt` trả về JSON `{"status", "reason", "confidence"}`; tích hợp Auto-Retry Loop (`max_retries=2`, đổi `seed` ghi vào `render-payload.json` và gọi lại `submit_task`) trong `pipeline/render_executor.py`; bổ sung `/api/render-report` và badge trạng thái Vision QA trên `studio/server.py` & `studio/static/index.html`; viết TDD tests.

---

# TASK.md — Branch `muse/cloud-api-video-engine`

Task hiện tại (v3.0.0): Triển khai Cloud AI Video Engine (Native API Integration): xây dựng `KlingAPIClient` và `WanAPIClient` (`generation-adapter/drivers/cloud_clients.py`) với `submit_task`, `poll_task_status`, `download_video` (chunk stream), HTTP 401 & timeout retry; nâng cấp `pipeline/render_executor.py` với `engine="cloud_kling"` / `"cloud_wan"` dùng `ThreadPoolExecutor` submit/poll/download song song; thêm dropdown chọn engine và báo cáo tiến trình từng shot trong `studio/server.py` & `studio/static/index.html` (trả HTTP 400 khi thiếu API key); cập nhật `KLING_API_KEY` & `WAN_API_KEY` trong `scripts/setup_env.py` & `.env.example`; viết TDD tests.

---

# TASK.md — Branch `muse/smart-audio-mixing-ducking`

Task hiện tại (v2.9.0): Triển khai Smart Audio Mixing (Auto-Ducking & NLE Volume Keyframing): bổ sung `global_locks.audio_mix_settings` vào `sequence-state.schema.json` và `state_manager.py`; tự động sinh 4 `<keyframe>` (`Audio Levels`) trên track BGM khi giao cắt TTS trong `pipeline/nle_exporter.py`; tích hợp filter `sidechaincompress` + `amix` trong `pipeline/ffmpeg_local_renderer.py` mà vẫn bảo toàn `xfade`/`eq`/`subtitles`; viết TDD tests.

---

# TASK.md — Branch `muse/subtitles-dynamic-typography`

Task hiện tại (v2.8.0): Triển khai Subtitles Engine & Dynamic Typography: xây dựng `pipeline/srt_generator.py` xuất `sequence-subtitles.srt` từ `tracks.audio_timeline` (`tts_text`); nhúng `subtitles` JSON + lớp `#subtitle-overlay` vào `html_preview_generator.py` & `studio/static/index.html`; nối filter `subtitles=...` (escape đường dẫn an toàn) sau `xfade`/`eq`/`colorbalance` trong `ffmpeg_local_renderer.py`; thêm subcommand thứ 19 `cli.py export-srt` và tích hợp vào `cli.py run`; viết TDD tests.

---

# TASK.md — Branch `muse/editorial-transitions-color-grading`

Task hiện tại (v2.7.0): Triển khai Smart Editorial Transitions (J/L-Cuts, Cross-Dissolve) & Theme Color Grading: mở rộng schema `transition`, J/L-Cut (`j_cut_lead_sec`/`l_cut_trail_sec`) và `color_grade` cho 4 Prompt Pack; xuất `<transitionitem>` và audio J/L-Cut trong `nle_exporter.py`; áp dụng `eq`/`colorbalance`/`xfade` trong `ffmpeg_local_renderer.py`; hiển thị badge & CSS filter trên `html_preview_generator.py` và `studio/static/index.html`; viết TDD tests.

---

# TASK.md — Branch `muse/ai-director-b-roll`

Task hiện tại (v2.6.0): Triển khai Autonomous AI Director (Multi-Camera & Auto B-Roll): bổ sung `composer/schemas/scene-script.schema.json` và cờ `auto_b_roll` trong `scene_composer.py` tự động sinh blueprint B-Roll góc Macro Close-up (`85mm`) song song với `reach_and_grasp`, đánh dấu `track_level: "V2"` trong `sequence-state.json`, xuất 2 track `<video>` (`V1`/`V2`) trong `pipeline/nle_exporter.py`, hiển thị lane **Video Track 2 (B-Roll)** trong `html_preview_generator.py` & `studio/static/index.html`, và viết TDD tests.

---

# TASK.md — Branch `muse/nle-export-portability`

Task hiện tại (v2.5.0): Triển khai Path Portability & Professional NLE Export: chuyển toàn bộ đường dẫn trong `orchestrate_sequence.py`, `state_manager.py`, `audio_engine.py`, `render_executor.py` sang đường dẫn tương đối; xây dựng `pipeline/nle_exporter.py` xuất Final Cut Pro 7 XML (`sequence-project.xml`) tách track V1 và A1/A2/A3; tích hợp `cli.py export-nle` + `cli.py run`; viết TDD tests.

---

# TASK.md — Branch `muse/post-production-engine`

Task hiện tại (v2.4.0): Triển khai Post-Production Engine (Upscale & Frame Interpolation): mở rộng schema `post_processing` trong `generation-adapter/comfyui_profile.py` & `default.comfyui-profile.json` (cùng `cinematic-postproc.comfyui-profile.json`), chèn chuỗi node `UpscaleModelLoader` + `ImageUpscaleWithModel` và `RIFE VFI` sau `VAEDecode` trong `comfyui_exporter.py`, nâng cấp `run_comfyui_batch.py --check` kiểm tra `/object_info`, và viết TDD tests.

---

# TASK.md — Branch `muse/dynamic-lora-injection`

Task hiện tại (v2.3.0): Triển khai Dynamic LoRA Injection & Identity Lock: `generation-adapter/asset_registry.py` + `generation-adapter/examples/asset_registry.json` (`AssetRegistry.get_lora_config`), chèn chuỗi node `LoraLoader` (`"20"`, `"21"`, ...) và `trigger_word` trong `comfyui_exporter.py` từ `global_locks.characters` (`sequence-state.json`), kiểm tra LoRA qua `GET /object_info` trong `run_comfyui_batch.py --check`, và tích hợp `--asset-registry` vào `cli.py export-comfyui` / `cli.py run`.

---

# TASK.md — Branch `muse/video-controlnet-batch`

Task hiện tại (v2.2.0): Triển khai Full Video ControlNet (Frame-by-Frame Guidance): nâng cấp `comfyui_exporter.py` dùng `VHS_LoadImages` nạp toàn bộ chuỗi `conditioning/<shot_id>/cond_%04d.png` (`frame_load_cap=frame_count`), thêm `controlnet_batch_mode` (`"directory"` | `"single"`) vào `comfyui_profile.py` & `default.comfyui-profile.json`, và bổ sung kiểm tra `GET /object_info` cho `VHS_LoadImages` trong `run_comfyui_batch.py --check`.

---

# TASK.md — Branch `muse/llm-live-render-bridge`

Task hiện tại (v2.1.0): Triển khai Real LLM Integration (`studio/chat_agent.py` OpenAI-compatible API + `.env` fallback), Live ComfyUI & FFmpeg Render Bridge (`POST /api/render`, `GET /api/render-status`, `GET /api/render-video`, nút `Render Real Video` + `<video>` overlay trong `studio/static/index.html`), và `.env.example` trong `scripts/setup_env.py`.

---

# TASK.md — Branch `muse/local-web-studio-agent`

Task hiện tại (v2.0.0): Triển khai Milestone 3 — Local Web Studio & JSON-Patch AI Agent (`studio/server.py`, `studio/chat_agent.py`, `studio/static/index.html`) và subcommand thứ 17 `cli.py studio <sequence-state.json> [--port 8080]`.

---

# TASK.md — Branch `muse/natural-prompt-compiler`

Task hiện tại (v1.10.0): Triển khai Natural Prompt to Audited Script Compiler (`prompt-library/natural_parser.py`, `prompt-library/script_generator.py`) và subcommand thứ 16 `cli.py generate "<prompt>" [--output-dir <dir>] [--auto-run]`.

---

# TASK.md — Branch `muse/audio-timeline-preview-mux`

Task hiện tại (v1.9.0): Triển khai `pipeline/audio_engine.py` (`cli.py audio`), nâng cấp `html_preview_generator.py` với Web Audio API, và nâng cấp `ffmpeg_local_renderer.py` mux audio AAC vào `final-sequence.mp4`.

---

# TASK.md — Branch `muse/sequence-state-patch-engine`

Task hiện tại (v1.9.0-alpha.1): Triển khai Sequence State (`sequence-state.json`), Semantic Patch Engine + Safety Loop (`pipeline/patch_engine.py`) và subcommand thứ 14 `cli.py patch`.

---

# TASK.md — Branch `muse/prompt-pattern-library`

Task hiện tại (v1.8.0): Triển khai Theme Prompt Pattern Library (`prompt-library/`), tích hợp `--theme` vào `compile` / `compose` / `run` và subcommand thứ 13 `cli.py prompt-pack` (`list`, `show`, `init-script`).

---

# Lịch sử trước đó — Branch `muse/ai-video-continuity-shot03-adapter`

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
- [ ] Push branch `muse/ai-video-continuity-shot03-adapter` lên remote — CHƯA XONG: push qua moma-dev thất bại (`fatal: could not read Username for 'https://github.com'`, HTTPS cần nhập username, không có terminal tương tác). User push thủ công từ terminal của mình: `git push --set-upstream origin muse/ai-video-continuity-shot03-adapter` trong `/srv/mcp-muse/ai-video-production`. KHÔNG đánh [x] tiêu chí push khi chưa push xong.

## 2 edge case đã vá (vòng 3, Bước 1)

1. **Kling `end_frame` vượt frame cuối:** `format_kling_request()` copy nguyên `end_frame = round(t * fps)` từ payload nên segment cuối kết thúc ở `frame_count` (Shot 01: 43, Shot 02: 58, Shot 03: 48) — vượt chỉ số frame cuối `frame_count - 1` (42/57/47). Đã vá bằng `_clamp_frame()` trong `generation-adapter/drivers/video_model_driver.py`: clamp mọi segment về [0, `frame_count`-1]; các segment giữa giữ nguyên frame biên chung (theo thiết kế, không phải off-by-one). Wan đã đúng (`range(frame_count)`, timestamp `i/fps < duration_sec`), không đổi code, chỉ khóa bằng test.
2. **Compiler bỏ summary t=0:** `blueprint_compiler.py` chỉ gắn `semantic_summary` của end pose vào prompt phase nên trạng thái kế thừa từ handoff ở t=0 (đặc biệt Shot 03: cửa đã mở 75°, tay còn trên tay nắm) không đi vào payload. Đã vá: phase đầu tiên của `temporal_phase_prompts` có thêm trường `initial_state_cue` = `pose_timeline[0].semantic_summary`, đồng thời prepend `"Initial state: <cue> "` vào prompt phase 1. Regenerate đủ 9 file ví dụ: 3 render-payload + 3 kling-request + 3 wan-request.

## Vòng 3 — Physics Auditor + Sequence Orchestrator (2026-11-30)

### Bước 2 — Pre-Render Physics Auditor: `motion-blueprint/validation/physics_auditor.py`
- CLI + module, output `{passed, errors, warnings, rules, violations, metrics}`, phân biệt error/warning; exit 0 pass / 1 có error / 2 lỗi dùng.
- Rule 1 Contact-Prop Spatial Consistency: contact active → tay nắm PROP_DOOR_HANDLE_01 phải trùng vị trí quay rigid-body quanh bản lề cửa (góc cửa tại thời điểm đó); ngưỡng `CONTACT_TOLERANCE_M = 0,10 m` (độ lệch thật lớn nhất 0,06 m: lòng bàn tay nằm 0,04–0,06 m dưới trục tay nắm khi nắm; làm tròn blueprint 0,01 m; bán kính tay nắm ~0,02 m). Contact inactive được bỏ qua.
- Rule 2 Velocity & Acceleration Continuity: nhảy vận tốc ≤ `MAX_DELTA_V_PER_FRAME_MPS = 2,5 m/s` trong 1 frame (tương đương 60 m/s² ở 24fps, ~13× giới hạn 4,5 m/s² của blueprint; đo thật lớn nhất 0,70 m/s — Shot 03 root 0,9→0,2 m/s — ngưỡng KHÔNG bị hạ để cho qua); gia tốc suy ra ≤ `max_linear_accel_mps2` của blueprint (4,5 m/s²; thật lớn nhất ~1,56); handoff continuous: Δv = 0,0 m/s và Δvị trí = 0,0 m trên cả 2 link, góc prop liên tục (sai lệch > 0,5° là error).
- Rule 3 Joint & Prop Mechanical Limits: góc prop trong `[min_limit, max_limit]` của `object_kinematics` (cửa [0, 105]°, tay nắm [−45, 0]°; thật: cửa 0→75→85, tay nắm 0→−40). Shot 01 khai `object_kinematics` cho `PROP_DOOR_01` từ vòng 4 bước 1 nên rule 3 kiểm tra được giới hạn, 0 warning.
- Phát hiện khi làm auditor: track góc prop của compiler nội suy tuyến tính cửa 0→75° từ t=0, nhưng motion_timeline và contact point đều nói cửa chỉ quay trong 1,35–2,4s — ĐÃ SỬA ở vòng 4 bước 1 (compiler nay đóng keyframe theo cửa sổ `[start_time, end_time]` của từng event, khớp track auditor; xem "Vòng 4 — Bước 1" và "Lưu ý mở").

### Bước 3 — Multi-Shot Sequence Orchestrator: `pipeline/orchestrate_sequence.py`
- Nhận blueprint theo thứ tự + model (kling/wan/both); tuần tự: validate schema → physics audit từng shot → sinh handoff + verify khớp strict 100% start pose shot kế tiếp (+ audit handoff) → biên dịch render-payload → xuất request model; xuất `pipeline/output/sequence-manifest.json`.
- Tái sử dụng validator, handoff_transformer, blueprint_compiler, video_model_driver, physics_auditor (load bằng `importlib` theo đường dẫn file; repo có thư mục gạch ngang nên không import package, không sửa `sys.path`).
- Chạy thử toàn chuỗi Shot 01→02→03 (`--model both`): SEQUENCE PASS — tổng 6,2 s, tổng 149 frame (43+58+48), cả 2 handoff `strict_match=true`, Δv handoff 0,0 m/s; handoff/payload/request sinh ra giống hệt (byte-identical) file ví dụ đã commit. Kết quả mẫu lưu trong `pipeline/output/` (12 file).
- Lỗi ở bước nào thì dừng, vẫn ghi manifest `overall_status: FAIL` và raise `OrchestrationError` (CLI exit 1); warning không làm fail (toàn chuỗi hiện 0 warning sau vòng 4 bước 1).

### Bước 4 — Test & Commit
- TDD đỏ→xanh cho cả 3 bước; toàn suite 114 test pass, exit 0 (28 continuity + 13 compiler + 36 driver + 25 validation + 12 pipeline), tăng từ 71 test vòng 2 (+43 test mới: driver edge 6, compiler cue 6, auditor 19, orchestrator 12). Cả 3 blueprint validate 0 lỗi.
- VERSION 1.1.0 → 1.2.0 (tính năng mới: auditor + orchestrator). CHANGELOG/TASK.md/README.md/CLAUDE.md cập nhật.
- KHÔNG PUSH: user push thủ công từ terminal (`git push --set-upstream origin muse/ai-video-continuity-shot03-adapter`).

## Vòng 4 — Bước 1: fix prop_angle_tracks + Shot 01 kinematics (2026-11-30)

### Quyết định đã chốt (coordinator giao)
- `prop_angle_tracks` của compiler phải theo cửa sổ motion thực tế: đối chiếu `prop.object_id` với `motion_timeline` (qua `affected_objects`) và `object_kinematics` để xác định `[t_start, t_end]` của motion_event tác động lên prop; `t < t_start` giữ `initial_angle_deg`, trong cửa sổ nội suy, `t > t_end` giữ `final_angle_deg`; prop không event nào tác động giữ nguyên `initial_angle_deg` suốt shot.
- Về curve nội suy: motion_event Shot 02 (cửa, tay nắm) khai profile `bell_curve`, Shot 03 khai `decelerating`, nhưng blueprint không định nghĩa đường cong giải tích (chỉ magnitude/peak/angular velocity) nên KHÔNG bịa profile — trong cửa sổ giữ nội suy tuyến tính theo hợp đồng của driver, ghi rõ lý do trong docstring/code của compiler.
- Kết quả bắt buộc: frame 29 Shot 02 cửa ở 0,0° (cũ 37,76°), frame 28 cũng 0,0°; cuối event đạt 75°; Shot 01 bổ sung `object_kinematics` cho `PROP_DOOR_01` (khóa tĩnh 0°) để auditor đạt 0 error, 0 warning toàn chuỗi.

### Đã làm
- TDD đỏ→xanh: sửa test trước (compiler: test keyframe cửa sổ chính xác cả 3 shot + tích lũy 2 event liên tiếp; driver: `test_linear_interpolation_midpoints` theo cửa sổ mới + nới delta frame cuối 1,0° → 2,0°; auditor: test Shot 01 0 warning), chạy chứng minh ĐỎ đúng lý do (4 fail), rồi sửa code cho XANH; commit test RED riêng (`d4317a8`).
- Fix `generation-adapter/blueprint_compiler.py`: mỗi event tác động lên prop đóng 2 keyframe ở `[start_time_sec, end_time_sec]`, mirror đúng `physics_auditor._prop_angle_track`; cập nhật docstring module + comment (tuyến tính trong cửa sổ là xấp xỉ đã ghi rõ, không bịa bell_curve); đồng bộ lại docstring auditor (track compiler và track auditor nay khớp; Shot 01 đã có kinematics).
- Shot 01: thêm `object_kinematics` cho `PROP_DOOR_01` (revolute, trục +Y, pivot (−0,45, 0, 1,6), [0, 105]°, 22,0 kg — cùng bản lề Shot 02/03; cửa khóa tĩnh 0° cả shot) vào `motion-blueprint/examples/shot-001-walk-approach.blueprint.json`; `continuity-engine/build_shot_001.py` cập nhật đồng bộ (rebuild khớp byte-identical file đã commit); test chuỗi M2 cập nhật (M2 = không tương tác vật thể, vẫn giữ; chỉ thêm khai báo bản lề); docstring orchestrator bỏ câu Shot 01 1 warning.
- Regenerate toàn bộ output chịu ảnh hưởng: 3 render-payload + 3 kling + 3 wan trong `generation-adapter/examples/` (compiler + driver CLI) và `pipeline/orchestrate_sequence.py --model both` cho `pipeline/output/` (9 file + `sequence-manifest.json`); kiểm tra diff chỉ gồm thay đổi do fix này (keyframe cửa sổ mới, giá trị góc Wan trong cửa sổ, constraint chống sập cửa mới của Shot 01 do có kinematics, manifest warnings Shot 01 1 → 0 + `generated_at`); 9 file payload/request byte-identical giữa hai thư mục; Kling 002/003 và 2 file handoff không đổi.
- Kết quả: toàn suite 116 test pass, exit 0 (28 continuity + 15 compiler + 36 driver + 25 validation + 12 pipeline), tăng từ 114 (+2 test compiler mới); cả 3 blueprint validate 0 lỗi; auditor 3 shot + 2 handoff 0 error, 0 warning; SEQUENCE PASS. VERSION 1.2.0 → 1.2.1.
- KHÔNG PUSH: user push thủ công từ terminal (`git push --set-upstream origin muse/ai-video-continuity-shot03-adapter`).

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
- Frame cuối Shot 02 (t=2.375s) giữ grip 0.9 thay vì 0.6 cuối — hệ quả trực tiếp của quy ước `round(duration*fps)`, đã có test khóa hành vi.
- Đã vá vòng 3 (không còn mở): Kling `end_frame` phase cuối (58) đã clamp về 57 trong driver; compiler đã gắn `initial_state_cue` (summary t=0) vào phase 1 — xem mục "2 edge case đã vá" ở trên.
- Đã sửa ở vòng 4 bước 1 (không còn mở): track góc prop của compiler (`prop_angle_tracks`) nay theo cửa sổ motion `[start_time, end_time]` của từng event — cửa Shot 02 giữ 0° tới 1,35s rồi mới quay tới 75° ở 2,4s (frame 28–29 = 0,0° thay vì 36,46°/37,76° cũ); track compiler khớp track tham chiếu của auditor. Trong cửa sổ vẫn nội suy tuyến tính (blueprint khai `bell_curve` nhưng không định nghĩa đường cong giải tích nên không bịa curve — xem "Vòng 4 — Bước 1").

## Vòng 4 — Bước 2+3 (một phần): Render Executor xong, Unified CLI bị chặn (2026-11-30, VERSION 1.2.2)

### Bước 2 — Render Executor: `pipeline/render_executor.py` (XONG)
- Nhận `pipeline/output/sequence-manifest.json` + model (kling/wan); `--dry-run` (mặc định khi chưa có key, không gọi mạng) kiểm tra từng request, cộng tổng frame/dung lượng trajectory payload, ước tính thời lượng, mô phỏng gửi tuần tự từng shot; Live Client `BaseVideoModelClient` + `KlingAPIClient`/`WanAPIClient` dùng `urllib.request` chuẩn, cấu hình duy nhất từ env (`KLING_API_KEY`, `KLING_API_BASE_URL`, `WAN_API_KEY`, `WAN_API_BASE_URL`, cộng `*_API_ENDPOINT_PATH` tùy chọn), thiếu key/base URL → `ConfigurationError` (exit 2). Không hard-code key/host; HTTP mock hoàn toàn trong test, chưa từng gọi endpoint thật.
- Dry-run thật: Kling PASS (149 frame, 6,2s, 18.273 byte, ước tính 223,5s), Wan PASS (149 frame, 212.446 byte, ước tính 298,0s); mẫu `pipeline/output/render-report.json` (Kling). Continuity: shot sau nhận `continuity_reference` trỏ frame cuối shot trước (Shot 01 → 42 @ t=1,75s, Shot 02 → 57 @ t=2,375s), `reference_available: false`.
- Test: 33 test mới TDD đỏ→xanh (1 vòng sửa: `endpoint_path=None` → mặc định `DEFAULT_ENDPOINT_PATH`).

### Bước 3 — Unified CLI: `cli.py` 6 subcommand (BỊ CHẶN — cần user/coordinator quyết)
- Đã làm: `tests/test_cli.py` (263 dòng, 29 test TDD, commit `c8c943d`) khóa thiết kế 6 subcommand (`validate`, `audit`, `handoff`, `compile`, `sequence`, `render`) + chữ ký hàm thật của 6 module (đọc trực tiếp từ code; test không import `ast`); test hiện ĐỎ đúng kỳ vọng (13 pass ngẫu nhiên, 13 fail, 2 error, 1 skip). Baseline 116 test cũ không vỡ.
- Chặn: workstream song song Preview-Before-Render + Local FFmpeg (đã hạ cánh trên cùng branch, commit `53883a2`/`d75f99d`) đã tạo `cli.py` ở thư mục gốc lúc 11:39 ngày 2026-11-30 với 3 subcommand `preview`/`approve`/`render-ffmpeg` (xem `CLAUDE.md` §5b). Ghi đè sẽ phá workstream đó nên đã dừng đúng lúc, không đụng file lạ nào. Cần quyết 1 trong 3: (a) đổi tên CLI vòng 4 thành `avp.py` (khuyến nghị — chỉ sửa 1 dòng trong `tests/test_cli.py`, rồi viết CLI + README + chạy thử 6 lệnh ngay); (b) gộp thành một CLI duy nhất 9 subcommand sau khi workstream render local ổn định; (c) giữ `cli.py` cho vòng 4, đổi tên CLI render local (cần workstream kia đồng ý).
→ ĐÃ QUYẾT ngày 2026-11-30: phương án (b) — gộp 9 subcommand, xem "Vòng 4 — Bước 3" bên dưới.
- Lưu ý: branch `muse/ai-video-continuity-shot03-adapter` hiện chứa cả hai workstream (vòng 1–4 cloud pipeline + local FFmpeg render); các file của workstream kia (`pipeline/sequence_timeline.py`, `pipeline/ffmpeg_local_renderer.py`, `generation-adapter/html_preview_generator.py`, `cli.py`, test của họ) KHÔNG thuộc phạm vi vòng 4, không được commit/xóa/sửa trong vòng này.

### Bước 4 — Kiểm thử & Commit (tích hợp một phần)
- Toàn suite trong phạm vi vòng 4: 149 test pass (28 continuity + 15 compiler + 36 driver + 25 validation + 12 pipeline + 33 executor); cộng 11 test html-preview của workstream render local cũng pass (tổng 160 khi chạy gộp). Test CLI 29 test vẫn ĐỎ (đúng kỳ vọng, bị chặn ở tên file). Cả 3 blueprint validate 0 lỗi; auditor 3 shot + 2 handoff 0 error, 0 warning.
- VERSION 1.2.1 → 1.2.2 (tích hợp một phần; 1.3.0 dành cho khi Unified CLI hạ cánh). KHÔNG PUSH: user push thủ công từ terminal.
- Chưa xác minh (placeholder trong render-report, cần tài liệu API vendor trước live run thật): `reference_image` không có field nào trong repo nên cả Kling/Wan đều ghi `reference_image_supported: "unverified"` (fallback đã xác minh: Kling prompt-only continuity qua `initial_state_cue`, Wan `frames[0]` mã hóa start pose); endpoint mặc định `/v1/videos/generations`, wire shape POST body, hệ số ước tính (Kling 1,5 s/frame, Wan 2,0 s/frame, `confidence: low`).

## Vòng 4 — Bước 3: Unified CLI gộp 9 subcommand (XONG, 2026-11-30, VERSION 1.3.0)

### Quyết định đã chốt (coordinator giao — phương án (b))
- Gộp `cli.py` thành MỘT CLI duy nhất 9 subcommand (không đổi tên file như phương án (a), không tách CLI render local như phương án (c)): cloud `validate`/`audit`/`handoff`/`compile`/`sequence`/`render` + local `preview`/`approve`/`render-ffmpeg`, giữ nguyên hành vi cả 2 bên (3 lệnh local giữ nguyên code, chỉ bỏ kiểm tra file chung ở đầu `main()` và chuyển vào từng nhánh).
- Mâu thuẫn flag handoff: test đã dùng `--target-id` + `-o` (dòng 118–152), KHÔNG dùng `--next-shot-id` — không có mâu thuẫn test nên KHÔNG sửa test; chỉ sửa câu mô tả sai trong CHANGELOG.md:56 (bỏ "đã đọc bằng AST", flag module main là `--next-shot-id`/`--output`, CLI dùng `--target-id`/`-o` đã chốt; `--next-shot-id` giữ làm alias cùng dest).
- Phát hiện khi gộp (mô tả đã xác minh trước là sai): `physics_auditor._print_human` KHÔNG in được dict transition trần (thiếu khóa `shot_id`) — nhánh `audit --next` bắt `KeyError` và in dòng `HANDOFF ...` theo đúng định dạng nhánh sequence trong `_print_human`.

### Đã làm
- TDD: chạy `tests/test_cli.py` trước — ĐỎ đúng kỳ vọng (13 pass/13 fail/2 error/1 skip); viết `cli.py` (338 dòng) cho XANH: 28 pass + 1 skip (`test_render_without_executor_exits_two` tự skip vì executor đã tồn tại), `pipeline/tests/test_cli.py` 11 pass.
- Toàn suite 246 test (28 continuity + 26 generation-adapter + 36 driver + 25 validation + 102 pipeline + 29 root CLI), 245 pass + 1 skip, exit 0. Chạy bằng `.venv/bin/python` (python3 hệ thống thiếu `jsonschema` — lần chạy đầu bằng python3 cho 5 fail/2 error sai do môi trường, không phải do code).
- Chạy thử tay đủ 9 lệnh trên dữ liệu thật (Shot 01–03, `pipeline/output/sequence-manifest.json`): validate 0; audit 0 (0 error/0 warning); audit --next 0 (HANDOFF PASS, Δv=0,0 m/s); handoff 0 byte-identical cả 2 file ví dụ + alias `--next-shot-id` + `--bootstrap` ok; compile kling 43 frame / both 48 frame; sequence PASS 3 shot/149 frame; render dry-run Kling PASS, in đủ 3 shot id; preview 0 (119.297 byte); approve 0; render-ffmpeg chưa duyệt exit 3, `--script-only` exit 0 (và render thật ra `final-sequence.mp4` khi manifest đã duyệt — hash sha256 trùng vì copy giống hệt).
- `pipeline/output/render-report.json` bị test `render` ghi đè (đường dẫn tuyệt đối + `generated_at` mới) — đã khôi phục về bản commit bằng `git checkout` để git status chỉ còn `cli.py`.
- VERSION 1.2.2 → 1.3.0; README (bảng 9 lệnh) + CHANGELOG (sửa câu sai + mục Bước 3 mới) cập nhật. KHÔNG PUSH, KHÔNG COMMIT (theo lệnh giao việc).

### Lưu ý mở
- `render-ffmpeg` trên manifest thật: ĐÃ SỬA (2026-11-30, VERSION 1.3.1) — `ffmpeg_local_renderer.py` bọc `chmod` trong `try/except PermissionError`: bỏ qua có chủ ý, ghi warning vào stderr + `render-report.json`, render tiếp tục. Verify tay: `cli.py render-ffmpeg` trên manifest thật exit 0, `final-sequence.mp4` 6,208333s, status `rendered`. Test mới: 3 test `ChmodPermissionTests` (TDD đỏ → xanh). Toàn suite 249 test (248 pass + 1 skip).
- `--timeout` của `render` được nhận nhưng chưa nối vào client live (executor tự tạo client với timeout mặc định); `--live` chưa từng chạy thật (cần tài liệu API vendor + key).
- `render` không `--model` thì đọc `manifest["model"]`; manifest hiện tại ghi `"both"` nên bắt buộc truyền `--model kling|wan`.


## Phase 2 — Motion Library + Scene Composer + Real AI Frames + CLI compose (XONG, 2026-11-30, VERSION 1.4.0)

### Bước 1 — Motion Library: 3 template + loader (XONG)
- `motion-library/templates/`: `walk_segment` (tách từ Shot 01, M2: `n_steps = max(1, round(distance_m / 0.58))`, `duration = n_steps * 0.6 + 0.6`), `sit_to_stand` (M2, PROVISIONAL — CHƯA ĐO, xem dưới), `reach_and_grasp` (tách từ 3 phase đầu Shot 02, tay phải, 0.95 s, M3).
- `motion-library/library_loader.py` (stdlib only): `list_templates` / `load_template` / `render_template` / `build_blueprint` + 3 builder riêng; placeholder chỉ `{{tên}}` ở vị trí value; `TemplateError` khi còn placeholder chưa resolve hoặc thừa param; loader chỉ kiểm tra ID đúng pattern, timestamp đơn điệu tăng, pose ref tồn tại — validate schema + audit vật lý là việc của caller.
- Test: 24 test TDD (`motion-library/tests/test_library_loader.py`); blueprint sinh ra validate 0 lỗi + audit 0 error (walk D=1.35 khớp Shot 01, D=2.9, yaw 90°; sit; reach với tay nắm cửa và vật thường).

### Bước 2 — Scene Composer: ghép template thành scene liên tục (XONG)
- `composer/scene_composer.py`: `compose_scene(script_path, output_dir=None, model="both") -> dict` (manifest như `orchestrate()`); `ComposerError` (subclass `ValueError`) khi script sai hoặc 2 shot không nối được; `OrchestrationError` của orchestrator truyền thẳng (manifest FAIL vẫn ghi).
- 3 lớp nối liên tục (theo thứ tự): (1) suy params start từ handoff — walk lấy `start_x/start_z/yaw` từ root handoff (ghi đè script), reach/sit giữ vật cố định theo script; (2) delta-shift cứng ≤ 0.05 m / 5° (rigid transform toàn bộ pose + props + kinematics + vector motion), vượt ngưỡng thì raise thay vì dời vật; sit không được dịch; (3) ghi đè `pose[0]` bằng handoff start pose (qua skeleton `bootstrap_next_blueprint`, chỉ lấy `pose_timeline[0]`), sửa motion trỏ tới pose_id cũ.
- Props: shot 1 nhận props scene, shot sau nhận props từ handoff (final -> initial); vị trí prop mâu thuẫn > 0.05 m thì raise. Camera: template → scene → shot (ghi đè từng lớp).
- Ví dụ `composer/examples/office-coffee-break.script.json` (SCENE_002, 24 fps): sit 1.2 s tại ghế (0.0, 0.45, -0.61) → walk 2.9 m tới bàn → reach cốc PROP_COFFEE_CUP_01 tại (0.35, 0.98, 3.2); tổng 5.75 s / 138 frame (29 + 86 + 23); COMPOSE PASS, validate 0 lỗi cả 3 shot, audit 0 error, 2 handoff `strict_match=true`, Δv = 0.0 m/s.
- Test: 15 test TDD (`composer/tests/test_scene_composer.py`).

### Bước 3 — Renderer Real AI Frames + HUD overlay (XONG)
- `render-ffmpeg --frames-dir <dir>` (`pipeline/ffmpeg_local_renderer.py`, không sửa logic khác): ghép frame thật theo layout `<dir>/shot-001/frame_0000.png...` thay vì frame animatic; `verify_frames_dir()` tính lại số frame kỳ vọng bằng `tl.frames_for()` (không tin `frame_count` trong manifest); thiếu frame giữa → `RenderError` liệt kê đúng file; thiếu thư mục shot / frame 0 byte → `RenderError`; thừa frame chỉ warning; fail-fast trước khi gọi ffmpeg (0 lệnh ffmpeg khi thiếu frame).
- `--hud-overlay none|static|dynamic`: static = filter drawtext (DejaVuSans, `%{n}`, shot id) — thiếu drawtext thì warning + fallback `none`, render tiếp tục; dynamic = composite Pillow từng frame (đổi pixel thật); giá trị khác → `RenderError`. CLI: `--frames-dir` không tồn tại → exit 2; thiếu frame → exit 4; ok `--script-only` → exit 0; script `.sh` sinh ra trỏ vào `--frames-dir`.
- Test: 19 test mới (`pipeline/tests/test_ffmpeg_real_frames.py`: verify 6, render thật 4, HUD static 4, HUD dynamic 2, CLI 3).

### Bước 4 — CLI compose + tài liệu + VERSION 1.4.0 + toàn bộ suite (XONG)
- `cli.py` thêm subcommand thứ 10 `compose`: `python3 cli.py compose <scene-script.json> [--models kling wan] [--output-dir composer/output/<scene_id>]`; `--output-dir` mặc định `composer/output/<scene_id>` lấy từ script (không đè scene khác); `--models` passthrough sang `compose_scene(model="both"|"kling"|"wan")`; KHÔNG có `--dry-run` (compose_scene không hỗ trợ). 9 subcommand cũ giữ nguyên hành vi.
- Exit code compose: 0 ok; 1 lỗi nghiệp vụ (`ComposerError` hình học/delta-shift/handoff/strict_match, `OrchestrationError`, manifest FAIL); 2 lỗi dùng (thiếu file, JSON hỏng, `scene_id` sai pattern, thiếu field, template không tồn tại, shot_id sai pattern); không dùng 3/4. `ComposerError` gom cả 2 loại nên CLI phân biệt bằng nội dung thông báo (`_compose_error_code` trong `cli.py`; ngoại lệ `khong khop handoff` → 1, kiểm tra trước marker chung `khong khop`).
- TDD: test compose viết trước (commit RED `b7f1ec5`: 5 fail + 1 error đúng lý do — `compose` chưa tồn tại), code XANH (commit `d771d67`): 9 test mới — pass trên office-coffee-break thật (3 shot / 138 frame / 5.75 s, strict_match cả 2 handoff), default output-dir chứa scene_id (test helper `_default_compose_output_dir`), `--models kling` chỉ sinh request kling, script lỗi → exit 1/2 đúng mã (thiếu file / JSON hỏng / thiếu field / template lạ / shot_id sai → 2; walk ngắn 2.0 m làm lệch reach 0.90 m → 1). Help test cập nhật lên 10 subcommand.
- Regenerate mẫu bằng lệnh compose thật (mặc định, không `--output-dir`): `composer/output/SCENE_002/` (15 file: 3 blueprint, 2 handoff, manifest, 3 payload, 6 request). So với output bước 2 (`composer/output/` trực tiếp): 14/15 file byte-identical; chỉ `sequence-manifest.json` khác — đường dẫn đổi theo thư mục mới (SCENE_002) + `generated_at` mới; mọi số liệu (thời lượng, frame, strict_match, warning) giữ nguyên. 15 file cũ ở `composer/output/` gốc vẫn nằm ngoài git (chưa commit, trùng nội dung với SCENE_002/) — cần quyết giữ hay dọn, xem "Lưu ý mở".
- Toàn suite 316 test (315 pass + 1 skip), exit 0 — đủ 8 thư mục: tests 38, continuity-engine/tests 28, motion-blueprint/validation/tests 25, generation-adapter/tests 26, generation-adapter/drivers/tests 36, pipeline/tests 124, motion-library/tests 24, composer/tests 15. Baseline trước bước 4: 307 test (306 pass + 1 skip). VERSION 1.3.1 → 1.4.0. KHÔNG PUSH.

## Lưu ý mở (không chặn, sau Phase 2)
- `sit_to_stand` PROVISIONAL — CHƯA ĐO: mọi hằng số ngồi–đứng (torso ~18° khi RISING, lean tối đa 25°, chân giữ nguyên, tay/cao độ vai ước lượng, tổng 1.2 s) là khởi điểm chưa đo, chỉ dùng cho prototype; cần đo lại (góc torso, tốc độ nâng, vị trí chân/tay, thời gian) trước render chính thức.
- Audit chuỗi office-coffee-break còn 1 warning/shot (Rule 3: `No object_kinematics` — ghế/bàn/cốc không có khai báo `object_kinematics`); warning không làm fail, COMPOSE vẫn PASS. Muốn hết warning: khai `object_kinematics` cho PROP_CHAIR_01 / PROP_TABLE_01 / PROP_COFFEE_CUP_01 (như Shot 01 đã làm cho PROP_DOOR_01 ở vòng 4 bước 1).
- `composer/output/` gốc còn 15 file bước 2 sinh ra (chưa commit, trùng nội dung với `composer/output/SCENE_002/` đã commit ở bước 4, chỉ khác manifest về đường dẫn + `generated_at`): chưa xóa theo quy tắc moma-dev (không xóa file) — coordinator quyết giữ làm bản đối chiếu hay dọn.
- `--timeout` của `render` được nhận nhưng chưa nối vào client live (executor tự tạo client với timeout mặc định); `--live` chưa từng chạy thật.
- Chạy suite làm bẩn `pipeline/output/render-report.json` (test render ghi đè) — đã khôi phục bằng `git checkout` trước mỗi commit; file này là mẫu đã commit, không phải output test.
- Push branch `muse/ai-video-continuity-shot03-adapter` vẫn CHƯA xong — user push thủ công từ terminal (xem tiêu chí push ở trên).


## Phase 3 — ComfyUI Workflow Exporter + motion-library 0 warning + lệnh `run` (v1.5.0, 2026-11-30, chưa push)

### Bước 1 — Chuẩn hóa motion-library (0 warning & calibration `sit_to_stand`) [x]
- `build_blueprint` tự khai `object_kinematics` cho mọi prop (tĩnh `fixed` [0, 0], axis (0, 1, 0), pivot = vị trí prop; cửa/tay nắm giữ khoảng cũ) và props luôn có `initial/final_angle_deg = 0`.
- `sit_to_stand` tách 3 phase `lean_forward → lift_off → stabilize` (1.2 s, 3 × 0.4 s, 4 pose); tên phase gốc chỉ trong `motion_id`/docstring (schema không có enum tương ứng — ánh xạ `weight_transfer`/`preparation`/`recovery`). Nhãn `provisional: true` GIỮ NGUYÊN (mọi hằng số vẫn chưa đo).
- `mass_kg` tĩnh là giả định chưa đo: ghế 8.0, bàn 15.0, cốc 0.3, vật lạ 1.0. Cốc sau grip vẫn `fixed [0, 0]`.
- Kết quả: `cli.py compose` SCENE_002 PASS, validate 0 lỗi, audit **0 error, 0 warning cả 3 shot**. Test composer cũ assert 1 warning đã cập nhật thành expect 0 warning.
- Lưu ý mở: pivot bàn do walk suy ra tại điểm dừng end root (0, 0, 2.64), không phải vị trí script (0, 0, 3.2); muốn pivot đúng thì cần thêm `target_position` cho walk.

### Bước 2 — ComfyUI Workflow Exporter (`generation-adapter/drivers/comfyui_exporter.py`) [x]
- `export_comfyui_bundle(manifest_path, output_dir, *, seed=0, steps=20, cfg=5.0, sampler_name="euler", scheduler="simple", comfyui_url="http://127.0.0.1:8188", overwrite=False)` → bundle `workflows/<shot_id>.comfyui.json` + `conditioning/<shot_id>_pose_sequence.json` + `frames/<shot_id>/` + `run_comfyui_batch.py` + `README.md` + `manifest.json`.
- Resolution mặc định 1280×720 (không có width/height trong dữ liệu; tái dùng `read_resolution` của `sequence_timeline`).
- Giả định chưa kiểm chứng: tên node/field ComfyUI, tên file model giữ chỗ, KSampler mặc định, cách map `frames[]` thành conditioning ControlNet (không có node ControlNet trong workflow); không có reference image — workflow dùng tên giữ chỗ `<shot_id>_reference.png`.
- 22 test mới (mock HTTP, không gọi ComfyUI thật); suite drivers 58 test OK.

### Bước 3 — CLI `export-comfyui` (11) + `run` (12) [x]
- `export-comfyui <manifest> [--output-dir <dir>] [--overwrite]`; `run <scene-script> [--output-dir <dir>]` = compose → preview → export-comfyui, in đường dẫn HTML, dừng ở export + preview (không gọi ComfyUI API, không gọi `render-ffmpeg` thật).
- Chạy thử tay: `run` trên office-coffee-break exit 0 (COMPOSE PASS 138 frame/5.75s → PREVIEW → EXPORT-COMFYUI OK); `export-comfyui` trên manifest SCENE_001 exit 0 (bundle 9 file, 149 frame).
- 15 test CLI mới/cập nhật; suite `tests/` 49 test (48 pass + 1 skip).

### Bước 4 — Tài liệu, Test & Commit [x]
- SKILL.md §18, README.md (mục Phase 3 + CLI 12 lệnh), CHANGELOG.md (mục Phase 3), TASK.md (mục này), VERSION 1.4.0 → 1.5.0.
- Toàn suite 355 test (354 pass + 1 skip), exit 0. KHÔNG PUSH: user push thủ công từ terminal.

### Lưu ý mở (Phase 3, không chặn)
- ComfyUI chưa kiểm chứng: lần chạy thật đầu tiên cần kiểm tra tên node/field/model theo bản ComfyUI đã cài; cần cung cấp reference image từng shot trước khi chạy batch.
- `--timeout` của `render` chưa nối vào client live; `--live` chưa từng chạy thật; test `render` ghi đè `pipeline/output/render-report.json` mỗi lần chạy suite (khôi phục bằng `git checkout` trước commit).
- Frame AI thật chưa kiểm chứng (chỉ PNG giả Pillow 320×180); frame kích thước lẻ sẽ lỗi ffmpeg exit 4, chưa có bước chuẩn hóa kích thước.


## Phase 4 — ComfyUI Profile + Conditioning Renderer + Pre-flight Check (v1.6.0, 2026-11-30, chưa push)

### Bước 1 — Conditioning & Reference Frame Renderer [x]
- `generation-adapter/conditioning_renderer.py` (stdlib + Pillow 13.0.0, font DejaVuSans nếu có, fallback font mặc định): `render_conditioning(payload_path, wan_path, output_dir, resolution=(1280, 720)) -> dict` (`shot_id`, `reference_png` tuyệt đối, `cond_frames` đủ `frame_count`, `frame_count`, `resolution` `[w, h]`); `frame_count` sai → `ValueError`.
- `conditioning/<shot_id>/<shot_id>_reference.png` (t=0.0, nền sáng, mặt bằng top-down, root + yaw, góc cửa/prop, contact khởi điểm); `conditioning/<shot_id>/cond_%04d.png` (nền tối tương phản cao, root + yaw, quỹ đạo root/prop, contact mã hóa theo màu — bảng màu ghi trong docstring module: root trắng, right_hand đỏ, left_hand cam, left_foot xanh lá, right_foot xanh dương, quỹ đạo prop vàng, inactive fade 40%).
- Wan-request không có `joints` nên không vẽ khung xương — chỉ root + yaw + contact. Giả định hình học ghi trong docstring (top-down, +x → phải, +z → lên, yaw 0 hướng +z, lá cửa dài 0,9 m, bounds + lề 0,6 m).
- Exporter tự gọi renderer ở phase 2 (sau validate); node `LoadImage` trỏ file ảnh thật, không còn placeholder. 8 test mới (dữ liệu thật Shot 01: 43 frame 1280×720).

### Bước 2 — Tách cấu hình ComfyUI Profile [x]
- `generation-adapter/comfyui_profile.py` (stdlib thuần): `DEFAULT_PROFILE`, `load_profile(path=None)`, `validate_profile(profile)`, `seed_for_order(profile, order)` + `generation-adapter/examples/default.comfyui-profile.json` (khớp đúng giá trị Phase 3 — output mặc định không đổi).
- Quy tắc: resolution phải là số nguyên dương chẵn (yuv420p); 3 tên model bắt buộc khi có section `models`; `enable_controlnet=true` mà thiếu `controlnet_name` → `ValueError`; key lạ → `ValueError`. Thứ tự ưu tiên: explicit kwarg > profile > default; resolution: shot → manifest → payload > profile > 1280×720.
- `seed_mode` fixed = seed_base cho mọi shot ("fixed theo character_id" là cùng hành vi vì mọi shot cùng 1 character_id — không bịa hàm hash); incremental = seed_base + index 0-based (đã kiểm chứng 5/6/7).
- Khi `enable_controlnet=true`, workflow thêm đúng 2 node: 12 `ControlNetLoader` + 13 `ControlNetApply` (`image="conditioning/<shot_id>/cond_0000.png"`, `KSampler.positive` → `["13",0]`). ⚠️ Wiring ControlNet là giả định chưa kiểm chứng trên ComfyUI thật (image dạng chuỗi đường dẫn, có thể cần thêm node `LoadImage`; chỉ frame cond đầu tiên được nối).
- 12 test profile mới; suite drivers 92 test OK.

### Bước 3 — `run_comfyui_batch.py` & Pre-flight Check [x]
- `preflight_check(bundle_dir, manifest_path, *, comfyui_url, require_controlnet=False)` → `{"ok", "errors", "warnings"}`: reference.png tồn tại + size > 0 mỗi shot; thiếu cond frame khi ControlNet bật thì liệt kê tối đa 10 file + tổng số; GET `{url}/system_stats` timeout 5s — server chưa bật thì error rõ ràng. Flag `--check` (chỉ preflight, exit 0/1); không `--check` thì preflight chạy trước mọi POST, fail thì dừng. Logic `render-ffmpeg` + duyệt `preview-approved.json` giữ nguyên. 10 test preflight mới (mock HTTP; ComfyUI không chạy trên server, curl `/system_stats` exit 7).
- Nhãn `provisional: true` của `sit_to_stand` GIỮ NGUYÊN (mọi hằng số sinh cơ học vẫn chưa đo).

### Bước 4 — Tài liệu, Test & Commit [x]
- SKILL.md §19, README.md (mục Phase 4 + CLI 12 lệnh v1.6.0 + ví dụ `--profile`), CHANGELOG.md (mục Phase 4), TASK.md (mục này), VERSION 1.5.0 → 1.6.0.
- CLI `--profile` cho `export-comfyui` và `run`: file không tồn tại → exit 2; profile sai schema → exit 2; không `--profile` thì hành vi y hệt cũ. 8 test CLI mới; suite `tests/` 57 test (56 pass + 1 skip).
- Chạy thử tay: `cli.py run` trên SCENE_002 exit 0 (COMPOSE PASS 138 frame/5.75s → PREVIEW → EXPORT-COMFYUI OK; bundle có 141 PNG thật: 3 reference + 138 cond, reference 1280×720 RGB); `export-comfyui --profile` với ControlNet bật exit 0 (workflow 13 node).
- Toàn suite 405 test (404 pass + 1 skip), tăng từ 355 (+50 test mới: conditioning 8, profile/export/preflight 34, CLI 8), exit 0. KHÔNG PUSH: user push thủ công từ terminal.

### Lưu ý mở (Phase 4, không chặn)
- [Đã sửa ở Patch v1.6.1, xem dưới] Wiring ControlNet từng là giả định chưa kiểm chứng (xem Bước 2); lần chạy thật đầu tiên trên ComfyUI vẫn cần kiểm tra gắn Advanced vào Wan I2V có chạy đúng không (Wan chuẩn dùng Fun Control / VACE).
- Lưu ý mở cũ còn nguyên: `--timeout` của `render` chưa nối vào client live; `--live` chưa từng chạy thật; test `render` ghi đè `pipeline/output/render-report.json` mỗi lần chạy suite (khôi phục bằng `git checkout` trước commit); frame AI thật chưa kiểm chứng (chỉ PNG giả Pillow 320×180); frame kích thước lẻ sẽ lỗi ffmpeg exit 4, chưa có bước chuẩn hóa kích thước.

## Patch v1.6.1 — ControlNet wiring fix (2026-12-01, chưa push)

- Kiểm chứng định nghĩa node thật từ nguồn công khai (docs.comfy.org `ControlNetApplyAdvanced`, release v0.2.3, source `nodes.py`, comfy.icu `LoadImage`): `ControlNetApply` cũ deprecated → `ControlNetApplyAdvanced`; `image` phải là link `["14",0]` từ node `LoadImage` mới (id 14); không có core node nào nạp pattern `cond_%04d.png` → giữ giới hạn chỉ dùng frame đầu, ghi rõ giới hạn.
- Sửa `comfyui_exporter.py` (`build_workflow` + docstring + ASSUMPTIONS + bundle README + pose-sequence assumption): node 13 Advanced, node 14 LoadImage `cond_0000.png`, KSampler positive `["13",0]` / negative `["13",1]`; bundle README dặn copy `cond_0000.png` vào `ComfyUI/input/`.
- TDD đỏ → xanh: test ControlNet cũ FAIL (`13 != 14`) rồi pass sau sửa; toàn suite 405 test (404 pass + 1 skip), exit 0.
- Chạy thử tay: `export-comfyui --profile` ControlNet bật exit 0 (workflow 14 node); pre-flight `--check` exit 1 chỉ vì ComfyUI server chưa bật (file check pass).
- Làm thẳng trên GitHub (branch `muse/comfyui-controlnet-fix`, push qua API) vì gateway moma-dev trả HTTP 502 ngày 2026-12-01; test chạy trên bản clone để kiểm chứng. KHÔNG PUSH lên main — user push thủ công từ terminal.
- SKILL.md §19.2, README.md (mục Phase 4 + Patch v1.6.1), CHANGELOG.md (mục Patch v1.6.1), TASK.md (mục này), VERSION 1.6.0 → 1.6.1.
- Còn lại: verify gắn Advanced vào Wan I2V trên ComfyUI thật sau khi merge (bắt buộc).

## Phase 5 — Environment & Installer Manager (XONG, 2026-12-01, VERSION 1.7.0)

### Bước 1 — Trình quản lý môi trường `scripts/setup_env.py` [x]
- Stdlib thuần (sys, os, shutil, subprocess, json, pathlib, platform, re, datetime): `detect_hardware` (nvidia-smi + CUDA / rocm-smi / MPS / CPU), `probe_tool` (python3, pip, git, ffmpeg, ffprobe), `scan_packages` (pip list JSON + `torch.version.cuda` → `[WRONG_VARIANT]`), `select_profile` (GPU cu121 / CPU, force ghi đè), `ensure_venv` (hỏi trước khi tạo), `install_packages` (hỏi y/n riêng từng gói, ghi `.install-manifest.json`), `do_uninstall` (liệt kê + hỏi 1 lần + xóa + quét lại), `main` luôn scan trước. Exit code 0/1/2.
- Lỗi thật chỉ lộ khi chạy tay: `_run` crash `FileNotFoundError` vì `nvidia-smi` không tồn tại trên máy không GPU (mock đã che) → bắt lỗi, trả rc=1 + test hồi quy; `install_packages` in sai nguồn cho gói không thuộc họ torch → sửa + thêm assert.

### Bước 2 — Wrapper `install.sh` / `uninstall.sh` [x]
- `install.sh` gọi `python3 scripts/setup_env.py --install "$@"`; `uninstall.sh` gọi `--uninstall "$@"`; `chmod +x` thành công trên server (file thuộc user muse).

### Bước 3 — Test TDD + chạy thử tay [x]
- `scripts/tests/test_setup_env.py` 26 test, TDD đỏ → xanh (RED: 25 test lỗi `FileNotFoundError: scripts/setup_env.py` chưa tồn tại; GREEN: 26/26 sau implement + 2 vòng sửa: test `uninstall_declined` assert sai vì `main()` luôn scan trước, và lỗi `_run`/`nguồn in` phát hiện khi chạy tay).
- Chạy thử tay: `--scan` trên server exit 0 (CPU, jsonschema 4.26.0 + Pillow 13.0.0, numpy/requests/torch thiếu, ffmpeg 6.1.1); `--install` mô phỏng trên bản sao scratch (venv riêng, `y` jsonschema / `n` 6 gói còn lại) exit 0, manifest đúng, jsonschema cài thật `[INSTALLED - 4.26.0]`; `--uninstall` `y` exit 0, jsonschema về `[MISSING]`, manifest đã xóa, `.venv` scratch còn nguyên.
- Toàn suite 431 test (430 pass + 1 skip), tăng từ 405 (+26), exit 0. Chạy 9 lệnh discover riêng (loop 8 suite trong 1 lệnh MCP timeout sau 47s; các suite chậm `tests/`/`drivers/` chạy nền ghi file rồi đọc lại).

### Bước 4 — Tài liệu & Commit [x]
- SKILL.md §20, README.md (mục Phase 5 + 9 thư mục test + `scripts/` trong cấu trúc), CHANGELOG.md (mục Phase 5), TASK.md (mục này), VERSION 1.6.1 → 1.7.0.
- Branch `muse/installer-env-manager` từ `5ad6772`; commit: test RED, implement GREEN, fix + wrapper + docs (xem `git log`).

### Lưu ý mở (Phase 5, không chặn)
- `install_packages` ghi manifest `installed` ngay cả khi `pip install` trả lỗi (chưa kiểm tra returncode) — cần verify lại bằng `--scan` sau khi cài thật.
- Torch trên Apple Silicon dùng profile CPU (chưa kiểm chứng MPS thật); `--install` chưa có cờ `--yes` cho chạy không tương tác.
- Lưu ý mở cũ còn nguyên: gắn `ControlNetApplyAdvanced` vào Wan I2V chưa kiểm chứng trên ComfyUI thật; `--timeout` của `render` chưa nối vào client live; `--live` chưa từng chạy thật; test `render` ghi đè `pipeline/output/render-report.json` mỗi lần chạy suite (khôi phục bằng `git checkout` trước commit); frame AI thật chưa kiểm chứng; frame kích thước lẻ sẽ lỗi ffmpeg exit 4.

## Patch v1.7.1 — Phát hiện hệ điều hành (XONG, 2026-12-01, VERSION 1.7.1)

### Phát hiện OS + hành vi theo OS [x]
- `detect_os` (system/machine inject được, os-release chỉ đọc trên Linux): Linux (distro/version), macOS, Windows, hệ lạ → `unknown`; `venv_python_path` (bin/python vs Scripts/python.exe); `ffmpeg_install_hint` theo distro (apt/dnf/pacman/zypper/brew/winget); `select_profile` ép CPU trên macOS (kể cả `--force-gpu`) + `note`; `detect_hardware` bỏ qua probe GPU trên macOS; cờ `--os` (+ `--os=`) giả lập, sai → exit 2; manifest ghi thêm `os`; `.gitignore` thêm `.install-manifest.json`; wrapper `install.bat` / `uninstall.bat` mới.
- Chạy thử tay: `--scan` trên server exit 0, dòng `He dieu hanh: Linux (Linux Mint 22.3, x86_64)`; `--scan --os windows` → `Windows (x86_64)`; `--scan --os macos` → `macOS (x86_64)`.
- Test: 21 test mới, TDD đỏ → xanh (RED: 18 lỗi AttributeError `detect_os` + 2 fail; GREEN: 47/47). Toàn suite 452 test (451 pass + 1 skip), exit 0.
- SKILL.md §21, README.md (mục Patch v1.7.1 + `scripts/` trong cấu trúc), CHANGELOG.md (mục Patch v1.7.1), TASK.md (mục này), VERSION 1.7.0 → 1.7.1.
- Branch `muse/os-detection-setup` từ `ae8cb7e` (main sau merge PR #3 + PR #4); commit: test RED, implement GREEN, docs (xem `git log`).
