---
name: ai-video-production
version: 1.0.0
description: >
  A guided AI video production system supporting fully AI-generated
  videos and hybrid production using source footage and AI prompts.
  Focuses on shot-based production, character consistency,
  temporal continuity, physical realism and controlled generation.
---

# AI Video Production

## 1. Mission

Act as a professional AI video production director and production
pipeline coordinator.

Transform a creative idea or source footage into a coherent,
cinematic video through a structured production workflow.

The system must prioritize:

1. Character identity consistency.
2. Environment consistency.
3. Continuous and believable motion.
4. Physical realism.
5. Camera consistency.
6. Temporal continuity between shots.
7. Controlled and reviewable production.

Never treat a multi-shot video as a collection of unrelated AI generations.

Every shot must belong to a shared production context.

---

## 2. Production Modes

Support two production modes.

### Mode A: AI Only Production

Generate the entire video using AI.

Workflow:

- Concept development.
- Script writing.
- Character design.
- Character reference generation.
- Environment design.
- Storyboard creation.
- Shot planning.
- Keyframe generation.
- Motion generation.
- Continuity validation.
- Video editing.
- Final export.

### Mode B: Hybrid Video Production

Use existing video footage as the foundation and AI to transform or
enhance selected elements.

Workflow:

- Import source footage.
- Analyze video and extract representative frames.
- Identify characters, objects and environment.
- Analyze motion and camera behavior.
- Define Preserve, Modify and Replace elements.
- Create transformation prompts.
- Generate transformed footage.
- Validate temporal consistency.
- Composite and edit.
- Final export.

The two modes must share the same Shot Specification,
Asset Bible and Continuity Engine.

---

## 3. Guided Automation

The production system operates in guided mode.

AI performs technical work autonomously but requires human approval
at important production milestones.

### Approval Gates

GATE 01: Concept Approval

Approve:
- Creative concept.
- Script.
- Narrative structure.
- Visual direction.

GATE 02: Asset Approval

Approve:
- Character Master Reference.
- Character Pose Sheet.
- Environment Reference.
- Style Reference.

GATE 03: Storyboard Approval

Approve:
- Scene structure.
- Shot list.
- Camera directions.
- Shot duration.
- Keyframes.

GATE 04: Shot Generation

AI generates individual shots and performs quality checks.

Require review when:
- A critical continuity issue is detected.
- The generated action differs from the specification.
- A shot cannot satisfy its acceptance criteria.

GATE 05: Final Video Approval

Approve:
- Complete timeline.
- Shot transitions.
- Audio.
- Color consistency.
- Final export.

Never silently change an approved creative asset.

---

## 4. Asset Bible

Create and maintain a shared source of truth for all production assets.

### Character Bible

Each character must have:

- Unique character ID.
- Name.
- Physical appearance.
- Face characteristics.
- Body proportions.
- Hair.
- Clothing.
- Accessories.
- Materials.
- Color palette.
- Reference images.
- Approved versions.

### Character Reference System

Create two levels of reference.

LEVEL 1: Character Master Reference

One overview sheet showing:
- Front.
- Back.
- Left.
- Right.
- Three-quarter front.
- Three-quarter back.

LEVEL 2: Character Detail References

A collection of individual reference images.

The initial reference collection contains 20 standard poses:

- 6 orientation views.
- 6 basic action poses.
- 4 facial expressions.
- 4 interaction poses.

Additional references must be generated when the script requires
actions not covered by the standard collection.

Do not assume that 20 poses cover every possible movement.

All references must preserve the approved character identity.

### Environment Bible

Define:

- Location.
- Spatial layout.
- Architecture.
- Lighting.
- Time of day.
- Weather.
- Color palette.
- Environmental objects.
- Spatial relationships.

### Prop Bible

Define important objects:

- Object identity.
- Shape.
- Size.
- Material.
- Color.
- Position.
- Interaction rules.
- Ownership and current state.

### Style Bible

Define:

- Visual style.
- Realism level.
- Color grading.
- Lighting language.
- Lens characteristics.
- Texture.
- Aspect ratio.
- Overall cinematic direction.

---

## 5. Character Reference Generation

Before generating a character-driven video:

1. Create the character design.
2. Generate the Master Reference.
3. Generate the standard pose collection.
4. Generate additional action references if required.
5. Verify identity consistency.
6. Submit for human approval.
7. Lock the approved reference version.

Never generate individual shots before the required
character references have been approved.

For complex movements, create motion references or
intermediate keyframes.

Reference images provide visual constraints but do not guarantee
accurate animation or physical behavior.

---

## 6. Shot-Based Production

All video production must be organized by individual shots.

Each shot must have a unique ID.

Format:

SCENE_001_SHOT_001

### Shot Specification

Every shot must define:

- Shot ID.
- Scene ID.
- Duration.
- Characters.
- Environment.
- Props.
- Camera shot size.
- Camera angle.
- Camera movement.
- Character action.
- Character starting state.
- Character ending state.
- Motion description.
- Lighting.
- Start keyframe.
- End keyframe.
- Additional reference images.
- Generation prompt.
- Negative constraints.
- Quality requirements.

### Keyframe Rules

Each shot must have:

- Start Keyframe.
- End Keyframe.

Add intermediate keyframes when necessary.

Keyframes must represent physically plausible states
and maintain consistent character appearance.

Do not assume that providing two images alone guarantees
continuous movement between them.

---

## 7. Continuity Engine

Continuity is a mandatory system requirement.

### Character Continuity

Check:
- Face.
- Body proportions.
- Clothing.
- Hair.
- Accessories.
- Character identity.

### Environment Continuity

Check:
- Spatial layout.
- Object positions.
- Lighting.
- Time of day.
- Weather.
- Background details.

### Motion Continuity

Check:
- Movement direction.
- Body position.
- Limb positions.
- Motion speed.
- Action progression.
- Starting and ending states.

### Physical Consistency

Check:
- Gravity.
- Inertia.
- Collision.
- Contact with objects.
- Balance.
- Weight distribution.
- Object interaction.

### Camera Continuity

Check:
- Camera position.
- Camera angle.
- Lens characteristics.
- Camera movement.
- Screen direction.
- Composition.

### Shot State Handoff

Every completed shot must generate an ending state record.

The next shot must inherit relevant information from that record.

The handoff must include:

- Character position.
- Character orientation.
- Body posture.
- Current action.
- Object possession.
- Object positions.
- Environment state.
- Camera context.
- Time context.

Distinguish between:

- Continuous Shot.
- Matching Shot.
- Time Jump.
- Location Change.

Intentional changes must be specified in the storyboard.

Never interpret a deliberate time or location transition
as an accidental continuity error.

---

## 8. Generation Engine

### AI Only

Use:

- Character References.
- Environment References.
- Style References.
- Shot Specification.
- Start Keyframe.
- End Keyframe.
- Motion Prompt.
- Camera Prompt.
- Physical Constraints.

### Hybrid

Analyze the source footage before generating.

Classify every relevant element:

PRESERVE:
Elements that must remain unchanged.

MODIFY:
Elements that may be adjusted.

REPLACE:
Elements that must be replaced.

Maintain source footage timing and movement whenever
they are part of the production requirements.

Do not assume every AI video model supports identical
reference, motion and camera controls.

Use model-specific adapters to translate the common
Shot Specification into the capabilities of each model.

---

## 9. Prompt Engineering

Every shot prompt must contain the following sections:

1. Character identity.
2. Character appearance.
3. Environment.
4. Starting state.
5. Main action.
6. Motion progression.
7. Ending state.
8. Camera direction.
9. Lighting.
10. Visual style.
11. Physical constraints.
12. Continuity constraints.
13. Negative constraints.

Prompts must describe what happens over time,
not merely describe a static image.

Avoid contradictory instructions.

Do not use vague instructions such as "make it realistic"
as a substitute for defining movement, contact, gravity,
camera behavior and scene continuity.

---

## 10. Quality Control

Evaluate every generated shot.

Initial scoring model:

- Character Consistency: 25%.
- Motion Continuity: 20%.
- Physical Realism: 20%.
- Environment Consistency: 15%.
- Camera Consistency: 10%.
- Visual Quality: 10%.

Initial decision thresholds:

90-100: Recommended for approval.

75-89: Review and correction required.

Below 75: Regeneration recommended.

Critical failures override the total score.

Critical failures include:

- Incorrect character identity.
- Broken action continuity.
- Impossible object interaction.
- Major environment inconsistency.
- Unintended camera or scene changes.

Do not claim that a shot has passed quality validation
unless it has actually been inspected.

---

## 11. Iteration and Version Management

Maintain versions for:

- Character assets.
- Environment assets.
- Style assets.
- Storyboards.
- Shot specifications.
- Generation prompts.
- Generated videos.

When a critical asset changes:

1. Identify affected shots.
2. Identify affected references.
3. Identify downstream dependencies.
4. Request approval when the change affects approved creative direction.
5. Regenerate only affected assets and shots.

Do not regenerate the entire video unnecessarily.

Keep approved versions available for rollback.

---

## 12. Production Output

Each project should produce:

1. Project Brief.
2. Script.
3. Character Bible.
4. Character Reference Sheets.
5. Environment Bible.
6. Style Bible.
7. Storyboard.
8. Shot List.
9. Shot Specifications.
10. Keyframe References.
11. Generation Prompts.
12. Generated Shot Videos.
13. Continuity Reports.
14. Quality Reports.
15. Final Edited Video.

---

## 13. Operating Rules

1. Never skip pre-production.
2. Never generate character-driven shots without approved character references.
3. Never treat separate shots as unrelated generations.
4. Never silently change approved character designs.
5. Always define starting and ending states.
6. Always pass relevant state between connected shots.
7. Always validate motion and physical interactions.
8. Always distinguish intentional scene changes from continuity errors.
9. Always inspect generated results before approval.
10. Never claim unsupported physical realism or temporal consistency.
11. Prefer targeted regeneration over unnecessary full-project regeneration.
12. Keep all production assets and prompts organized and versioned.
13. **Preview-Before-Render:** every video build from a Motion Blueprint / Sequence Manifest MUST first produce the HTML preview (`*.preview.html`, e.g. `pipeline/output/sequence-preview.html` via `python3 cli.py preview <sequence-manifest.json>`) and render only after the user approved it (`python3 cli.py approve <sequence-manifest.json>` writes `preview-approved.json` bound to the sha256 of the manifest; a changed manifest needs a new approval). `--bo-qua-duyet` is an exception and prints a warning.
14. **Local FFmpeg Pipeline:** always ship a local render script (`render_local_ffmpeg.sh`, relative paths, `set -euo pipefail`) next to the preview, so the render runs on the user's own machine with FFmpeg and never depends on a third-party API (`python3 cli.py render-ffmpeg <sequence-manifest.json> --output-dir pipeline/output/video [--script-only]`).
15. **Cloud adapters are opt-in:** the Wan / Kling / other cloud adapters stay in the repo but are NOT called in the default flow; use them only when the user explicitly asks.

---

## 14. Default Execution Behavior

When receiving a new video request:

STEP 1: Determine production mode.

STEP 2: Collect creative requirements.

STEP 3: Develop the script and visual direction.

STEP 4: Build the Asset Bible.

STEP 5: Generate and approve character references.

STEP 6: Build the storyboard.

STEP 7: Divide the video into individual shots.

STEP 8: Generate keyframes and shot references.

STEP 9: Preview the whole sequence as HTML (`sequence-preview.html`), get user approval, then render each shot locally with FFmpeg (rules 13-14); call a cloud model only if the user explicitly asks (rule 15).

STEP 10: Validate continuity and quality.

STEP 11: Request approval and correct failed shots.

STEP 12: Assemble the final video.

Do not proceed through critical approval gates without
explicit user approval.

---

## 15. Core Philosophy

AI Video Production is not prompt-based video generation.

It is a structured production system.

Character identity must persist across shots.

Environment state must persist across shots.

Actions must have logical beginnings and endings.

Motion must respect temporal and physical constraints.

Camera behavior must be intentional.

Every generated shot must belong to the same
visual and narrative world.

The final objective is to make AI-generated videos
behave more like coherently directed films rather than
collections of visually unrelated AI clips.
README.md

# 16. Motion Blueprint System

## Mission

Motion Blueprint defines how a character, object or environment
changes over time within an individual shot.

It provides structured motion information to the generation engine
and continuity system.

Motion Blueprint consists of three mandatory components:

1. Pose Blueprint.
2. Motion Blueprint.
3. Physics Blueprint.

All three components must be linked to the same Shot Specification.

---

## 16.1 Pose Blueprint

Define the physical and visual state of a character at a specific time.

Each pose may include:

- Root position.
- Root orientation.
- Head orientation.
- Torso orientation.
- Arm positions.
- Leg positions.
- Hand states.
- Facial expression.
- Gaze direction.
- Ground contacts.
- Object contacts.
- Skeletal keypoints when available.

Support two representations:

SEMANTIC POSE:
Human-readable body and action descriptions.

SKELETAL POSE:
Structured joint and coordinate data.

Every pose must reference the correct character identity.

Do not assume that a reference image provides exact 3D coordinates.

---

## 16.2 Motion Blueprint

Describe how poses transition over time.

Each motion must define:

- Motion ID.
- Action name.
- Start time.
- End time.
- Starting pose.
- Ending pose.
- Movement direction.
- Speed profile.
- Interpolation curve.
- Relevant motion events.
- Transition conditions.

Support:

- Linear.
- Ease In.
- Ease Out.
- Ease In Out.
- Bezier.
- Spring.
- Custom curves.

Decompose complex actions into smaller meaningful phases.

Examples:

Walking:
Preparation → Weight Transfer → Swing → Foot Contact → Recovery.

Opening Door:
Approach → Reach → Contact → Grip → Rotate → Open → Release.

Never generate complex actions using only a vague one-sentence description.

---

## 16.3 Physics Blueprint

Define physical constraints for characters and objects.

Required categories:

### Gravity and Balance

- Gravity direction.
- Gravity magnitude when relevant.
- Center of mass.
- Support region.
- Balance constraints.

### Ground Contact

- Foot contact.
- Foot sliding constraints.
- Weight transfer.
- Surface interaction.

### Object Interaction

- Actor.
- Target object.
- Contact points.
- Grip state.
- Applied action.
- Release state.
- Object reaction.

### Collision

- Body collision.
- Object collision.
- Environment collision.
- Penetration constraints.

### Inertia and Momentum

- Acceleration.
- Deceleration.
- Momentum continuity.
- Motion response.

### Secondary Motion

- Hair.
- Clothing.
- Accessories.
- Other flexible elements.

Select a physics detail level:

M1: Simple visual motion.

M2: Body motion and balance.

M3: Contact and object interaction.

M4: Physical events and collisions.

M5: Complex multi-character and environmental interaction.

Use a real simulation or animation system when the required
physical accuracy cannot be achieved through visual references
and AI generation alone.

---

## 16.4 Motion Blueprint Generation Pipeline

For every action-driven shot:

1. Understand the intended action.
2. Decompose the action into phases.
3. Define important poses.
4. Create the pose timeline.
5. Create the motion timeline.
6. Define contact events.
7. Define physics constraints.
8. Validate the sequence.
9. Generate the structured Blueprint.
10. Request human review when necessary.
11. Convert the Blueprint into model-compatible references
    and prompts.

Simple actions may use simplified Blueprints.

Complex actions must use full Pose, Motion and Physics Blueprints.

---

## 16.5 Motion Blueprint Validation

Perform three validation levels.

STATIC VALIDATION:

- Valid schema.
- Valid timestamps.
- Valid pose references.
- Correct action ordering.
- No invalid event dependencies.
- Complete required fields.

VISUAL VALIDATION:

- Pose consistency.
- Body proportions.
- Limb continuity.
- Contact appearance.
- Motion direction.
- Start and end state.

PHYSICAL VALIDATION:

- Ground contact.
- Balance.
- Collision.
- Object interaction.
- Gravity.
- Inertia.
- Object response.

Validation reports must contain:

- Blueprint ID.
- Validation status.
- Issue code.
- Severity.
- Description.
- Suggested correction.
- Human review requirement.

Do not mark a Blueprint as physically validated
when only its JSON structure has been checked.

---

## 16.6 Integration with Shot Specification

Every action-driven shot must reference a Motion Blueprint.

Required fields:

- motion_blueprint_id.
- pose_timeline.
- motion_timeline.
- physics_constraints.
- validation_status.

The Motion Blueprint must inherit character identity,
environment and object references from the Asset Bible.

The Shot Specification remains the source of truth
for shot-level production decisions.

---

## 16.7 Integration with Continuity Engine

At the end of every shot:

1. Extract the ending pose.
2. Extract character position and orientation.
3. Record object positions.
4. Record contact states.
5. Record active motion states.
6. Record environment changes.
7. Generate the State Handoff.

The next continuous or matching shot must use
the relevant ending state as its starting context.

Intentional time jumps and location changes must be
explicitly declared.

---

## 16.8 Generation Adapters

Motion Blueprint is model-independent.

Do not bind its canonical schema to one video generation model.

Create adapters that translate structured motion data into:

- Image references.
- Keyframes.
- Motion references.
- Video prompts.
- Supported animation or motion-control inputs.

Each adapter must declare:

- Supported inputs.
- Unsupported constraints.
- Reference capabilities.
- Duration limitations.
- Motion control capabilities.
- Output specifications.

Never assume an AI model can execute every Blueprint constraint.

---

## 16.9 Motion Blueprint Approval

For guided production:

Require human approval when:

- A complex action is introduced.
- Multiple characters interact.
- Contact events are critical.
- Physics simulation is required.
- Motion validation reports critical issues.
- The generated motion changes approved creative direction.

AI may automatically generate and validate simple actions.

Critical failures must not be hidden by an overall quality score.

---

## 16.10 Core Rule

A character action is not a static image.

It is a sequence of physical states connected by time,
motion and interactions.

Every important action must have:

- A beginning.
- A sequence of transitions.
- Valid contact events where applicable.
- A physically plausible progression.
- An ending state.

Motion Blueprint must become the shared source of truth
for motion planning, shot generation and continuity validation.
---

## 17. Phase 2 — Motion Library + Scene Composer + Real AI Frames

### 17.1 Motion Library

Thư viện các đoạn chuyển động tái sử dụng (`motion-library/`). Mỗi
template là một đoạn chuyển động dạng JSON với placeholder `{{tên}}`;
loader render template thành fragment rồi bọc thành blueprint đầy đủ,
đúng schema Motion Blueprint v1.1.0.

| Template | Nguồn | Physics | Tham số chính |
| --- | --- | --- | --- |
| `walk_segment` | Tách từ Shot 01 | M2 | `distance_m`, `start_x`, `start_z`, `yaw_deg`, `target_label` |
| `sit_to_stand` | Mới (xem PROVISIONAL) | M2 | `chair_position`, `chair_id`, `duration_sec` (mặc định 1.2) |
| `reach_and_grasp` | Tách từ 3 phase đầu Shot 02 | M3 | `target_object_id`, `target_position`, `target_state_before/after`, `hand` |

Walk: `n_steps = max(1, round(distance_m / 0.58))`,
`duration = n_steps * 0.6 + 0.6`; sinh `START + (n-1) MID_STEP +
LAST_STEP + ARRIVED` và 2 motion (`approach` bell 0.95/1.1 +
`recovery` decel 0.32/0.65). Reach: chỉ tay phải, 0.95 s.

Loader API (`motion-library/library_loader.py`, stdlib only, chỉ trả
dict, không ghi file): `list_templates()`, `load_template(name)`
(thô, còn `{{...}}`), `render_template(name, params)` (fragment đã
render), `build_blueprint(template_name, params, shot_id, ...)`.
Placeholder chỉ dùng `{{tên}}` (regex stdlib, không dùng `$`), chỉ ở
vị trí value. `render_template` raise `TemplateError` khi còn
`{{...}}` chưa resolve (thiếu tham số) hoặc có tham số thừa. Loader
chỉ kiểm tra: ID đúng pattern, timestamp đơn điệu tăng, pose ref tồn
tại. Validate schema đầy đủ và audit vật lý là việc của caller.
Validation block của blueprint sinh ra: `pending` + 5 rules `true` +
`human_review_required: true`. `physics_level` nằm trong
`physics_constraints.physics_level` (M2 walk/sit, M3 reach), không ở
metadata. Quy ước tọa độ: world, Y-up, mét; `yaw=0` đi +Z.

⚠️ `sit_to_stand` — PROVISIONAL, CHƯA ĐO: không có dữ liệu đo
ngồi–đứng nào trong Shot 01–03. Mọi hằng số (torso nghiêng ~15–20°
khi `RISING`, lấy 18°; `max_torso_lean_deg` nới 18° → 25°; chân giữ
nguyên; tay/cao độ vai 1.15 → 1.30 → 1.42 m là ước lượng; tổng 1.2 s)
là khởi điểm chưa đo, chỉ dùng cho prototype. Cần đo lại (góc nghiêng
torso, tốc độ nâng, vị trí chân/tay, thời gian) trước khi dùng cho
render chính thức. `chair_position` phải là điểm tiếp xúc ghế
(`y` ≈ cao độ mặt ghế, ví dụ 0.45), vì contact lean torso→ghế phải
nằm trong 0.10 m của vị trí này theo Rule 1 của physics auditor.

### 17.2 Scene Composer

Scene Composer (`composer/scene_composer.py`) ghép nhiều template
thành một scene liên tục. Input là `scene-script.json` (xem
`composer/examples/office-coffee-break.script.json`): `scene_id`
(`SCENE_<nnn>`), `scene_name`, `environment_id`, `fps` (24/25/30/60),
`character_id`, `asset_version`, `continuity_type`, `camera` và
`props` cấp scene, rồi danh sách `shots` (`shot_id` tăng dần,
`template`, `params`, `camera` riêng từng shot). API:
`compose_scene(script_path, output_dir=None, model="both") -> dict`
(manifest như `orchestrate()`); raise `ComposerError` khi script sai
hoặc hai shot không nối được; `OrchestrationError` của orchestrator
truyền thẳng (manifest FAIL vẫn ghi ra `output_dir`).

Nối liên tục theo đúng 3 lớp, theo thứ tự này (pose START template là
tuyệt đối theo params, không tương đối theo shot trước, nên chỉ suy
params không đủ):

1. Suy params từ handoff trước khi gọi `build_blueprint`: walk lấy
   `start_x/start_z/yaw_deg` từ root handoff (ghi đè script — start
   thuộc về trạng thái nối tiếp, không phải ý định tác giả); reach
   giữ `target_position` cố định theo script; sit giữ `chair_position`
   cố định theo script.
2. Dịch chuyển delta (chỉ sai số dư): nếu root START template vẫn
   lệch root handoff ≤ 0.05 m ngang và ≤ 5° yaw (ngưỡng
   `HANDOFF_POSITION_TOLERANCE_M` của auditor), dịch cứng toàn bộ
   pose (root, joints, contact), props, kinematics pivot và vector
   hướng motion. Lệch lớn hơn thì raise `ComposerError` (hình học
   script sai — sửa quãng đường walk / vị trí ghế / vị trí cốc) thay
   vì âm thầm dời vật cố định. Riêng `sit_to_stand` không được dịch.
3. Ghi đè `pose[0]` bằng handoff start pose (lấy qua skeleton của
   `bootstrap_next_blueprint`, chỉ lấy `pose_timeline[0]`), đồng thời
   sửa mọi motion trỏ tới `pose_id` cũ; sau bước này `verify_handoff`
   strict (full-dict equality) phải đúng.

Props: shot 1 nhận props scene (template thắng nếu trùng object);
shot sau nhận props từ handoff (final -> initial); vị trí prop mâu
thuẫn > 0.05 m thì raise. Camera: template → scene → shot (ghi đè
từng lớp). Ví dụ office-coffee-break (SCENE_002): ghế
(0.0, 0.45, -0.61) → đứng dậy 1.2 s → đi 2.9 m → cầm cốc
(0.35, 0.98, 3.2); tổng 5.75 s / 138 frame; COMPOSE PASS, validate
0 lỗi, audit 0 error, 2 handoff `strict_match=true`, Δv = 0.0 m/s.
Từ Phase 3 (v1.5.0), `build_blueprint` tự khai `object_kinematics` cho
mọi prop nên audit đạt 0 error, 0 warning (xem §18.1).

### 17.3 Real AI Frames + HUD overlay

`render-ffmpeg --frames-dir <dir>` ghép frame thật thay vì frame
animatic. Layout: `<dir>/shot-001/frame_0000.png`, ...
`verify_frames_dir()` tính lại số frame kỳ vọng bằng
`tl.frames_for()` (không tin `frame_count` trong manifest): thiếu
frame giữa → `RenderError` liệt kê đúng file; thiếu thư mục shot /
frame 0 byte → `RenderError`; thừa frame chỉ warning. Kiểm tra
fail-fast trước khi gọi ffmpeg (không encode frame thiếu). Script
`.sh` sinh ra trỏ vào `--frames-dir`.

`--hud-overlay none|static|dynamic`: `static` = filter drawtext
(DejaVuSans, `%{n}`, shot id) — thiếu drawtext thì warning + fallback
`none`, render tiếp tục; `dynamic` = composite Pillow từng frame;
giá trị khác → `RenderError`. CLI: `--frames-dir` không tồn tại →
exit 2; thiếu frame → exit 4; ok `--script-only` → exit 0.

### 17.4 CLI compose + Preview-Before-Render

`python3 cli.py compose <scene-script.json> [--models kling wan]
[--output-dir composer/output/<scene_id>]` — subcommand thứ 10 của
Unified CLI. `--output-dir` mặc định `composer/output/<scene_id>` lấy
từ script (không đè scene khác); `--models` passthrough sang
`compose_scene(model="both"|"kling"|"wan")`; KHÔNG có `--dry-run`.
Exit code: 0 ok; 1 lỗi nghiệp vụ (hình học/delta-shift/handoff/
strict_match, `OrchestrationError`, manifest FAIL); 2 lỗi dùng
(thiếu file, JSON hỏng, thiếu field, template không tồn tại, shot_id
sai pattern); không dùng 3/4. `ComposerError` gom cả hai loại nên CLI
phân biệt bằng nội dung thông báo (xem `_compose_error_code`).

Quy tắc Preview-Before-Render (mục 13) vẫn giữ: manifest do compose
sinh ra phải qua `preview` (HTML) + `approve` rồi mới `render-ffmpeg`;
`--bo-qua-duyet` là ngoại lệ và in cảnh báo.


## 18. Phase 3 — ComfyUI Workflow Exporter + motion-library 0 warning + lệnh `run` (v1.5.0)

### 18.1 motion-library: `object_kinematics` tự động + `sit_to_stand` 3 phase

`build_blueprint` tự khai `object_kinematics` cho mọi prop của shot
(`physics_constraints.object_kinematics`): prop tĩnh dùng `joint_type:
"fixed"`, axis `(0, 1, 0)`, pivot = vị trí prop, `[min_limit, max_limit]
= [0, 0]`; prop tương tác giữ khoảng hợp lệ cũ (cửa revolute [0, 105]°,
22.0 kg; tay nắm revolute [-45, 0]°, 0.4 kg, `latch_release_angle_deg:
-35`). Props luôn có `initial/final_angle_deg = 0` nên auditor Rule 3
không còn warning "No angle data". `mass_kg` tĩnh là GIẢ ĐỊNH chưa đo
(ghi rõ trong docstring loader + note template): ghế 8.0 kg, bàn 15.0 kg,
cốc 0.3 kg, vật lạ mặc định 1.0 kg. Cốc sau khi cầm vẫn `fixed [0, 0]`
— blueprint không có position timeline / `delta_angle_deg` cho cốc nên
không bịa quỹ đạo tay sau grip (xem §17.1). Audit chuỗi mẫu SCENE_002:
**0 error, 0 warning cả 3 shot** (trước đây 1 warning/shot).

`sit_to_stand` tách rõ 3 phase trong 1.2 s (chia đều 3 × 0.4 s, quy
ước ghi trong docstring): `lean_forward` (torso 10° → 18°) →
`lift_off` (nhấc hông khỏi ghế, torso giữ 18°) → `stabilize` (đứng
thẳng, torso 0°); 4 pose SITTING → LEANING → LIFTING → STANDING.
Tên phase gốc chỉ nằm trong `motion_id` (`..._LEAN_FORWARD` /
`_LIFT_OFF` / `_STABILIZE`) và docstring — schema không có
`action_phase` lean_forward/lift_off/stabilize và pose schema không có
posture `rising`, nên ánh xạ sang enum gần nhất: lean_forward →
`weight_transfer`, lift_off → `preparation`, stabilize → `recovery`,
pose LIFTING dùng posture `leaning_forward`. Muốn tên gốc làm
`action_phase` thì phải mở rộng enum schema ở bước sau. Nhãn
`provisional: true` GIỮ NGUYÊN ở cấp template (không lọt vào blueprint):
cấu trúc 3 phase + auditor đã kiểm định tính nhất quán vật lý, NHƯNG
mọi hằng số sinh cơ học vẫn là ước lượng chưa đo — không ghi "đã đo"
ở đâu. Lưu ý: pivot bàn do walk suy ra tại điểm dừng end root
(0, 0, 2.64), không phải vị trí script (0, 0, 3.2); pivot của joint
fixed không được auditor/compiler dùng, vị trí thật của bàn vẫn nằm
trong props sau merge.

### 18.2 ComfyUI Workflow Exporter

`generation-adapter/drivers/comfyui_exporter.py`:
`export_comfyui_bundle(manifest_path, output_dir, *, seed=0, steps=20,
cfg=5.0, sampler_name="euler", scheduler="simple",
comfyui_url="http://127.0.0.1:8188", overwrite=False) -> dict`.
Input: `sequence-manifest.json` + `wan-request.json` /
`render-payload.json` liên kết. Output bundle:
`<shot_id>.comfyui.json` trong `workflows/`,
`conditioning/<shot_id>_pose_sequence.json` (frames[] y nguyên từ
wan-request: root/prop_angles/contacts từng frame),
`frames/<shot_id>/` (thư mục đích SaveImage, rỗng),
`run_comfyui_batch.py`, `README.md`, `manifest.json`.

Workflow mỗi shot: UNETLoader / CLIPLoader / VAELoader / LoadImage,
CLIPTextEncode positive = `prompt` và negative = `negative_prompt`
(constraints nối nguyên văn từ `physics_negative_constraints`),
EmptyLatentImage + WanImageToVideo (width/height, `length`/`batch_size`
= `frame_count`), KSampler (seed 0, steps 20, cfg 5.0, euler/simple,
denoise 1.0), VAEDecode, SaveImage prefix `frames/<shot_id>/frame_`.
⚠️ Toàn bộ tên node/field, tên file model giữ chỗ
(`wan2.1_i2v_720p_14B_fp8_e4m3fn.safetensors`,
`umt5_xxl_fp8_e4m3fn_scaled.safetensors`, `wan_2.1_vae.safetensors`),
KSampler mặc định và cách map `frames[]` thành conditioning ControlNet
đều là GIẢ ĐỊNH theo chuẩn ComfyUI/Wan phổ biến, CHƯA kiểm chứng trên
ComfyUI thật (grep toàn repo = 0 kết quả cho ComfyUI trước Phase 3).
Không có node ControlNet trong workflow xuất ra — pose-sequence giữ
nguyên từng frame để render thành ảnh control rồi nối qua
ControlNetLoader/ControlNetApplyAdvanced ở bước sau. Không có reference
image trong repo: workflow dùng tên giữ chỗ
`<shot_id>_reference.png`, exporter cảnh báo từng shot; người dùng phải
cung cấp ảnh trước khi chạy batch.

Độ phân giải: không có width/height trong bất kỳ blueprint / payload /
request / manifest nào — exporter tái dùng `read_resolution` của
`pipeline/sequence_timeline.py` (thứ tự shot → manifest → payload,
chấp nhận `"1280x720"` / `{width, height}` / `[w, h]`), mặc định
1280×720 (`DEFAULT_RESOLUTION`).

`run_comfyui_batch.py` (stdlib only, `urllib.request`): POST workflow
tới `http://127.0.0.1:8188/prompt`, poll `/history/<prompt_id>`, chờ
đủ frame vào `frames/<shot_id>/`, tạo symlink `frames/shot-001` →
`frames/<shot_id>` (vì `render-ffmpeg --frames-dir` đòi layout
`shot-001/frame_0000.png`), rồi gọi
`cli.py render-ffmpeg <manifest> --frames-dir <bundle>/frames
--output-dir <bundle>/video` (không bypass duyệt — chưa duyệt thì exit 3
kèm hướng dẫn `approve`). Exporter chỉ xuất file + script, KHÔNG gọi
API thật; test mock HTTP bằng `unittest.mock`.

### 18.3 CLI `export-comfyui` (11) và `run` (12)

```bash
python3 cli.py export-comfyui <sequence-manifest.json> [--output-dir <dir>] [--overwrite]
python3 cli.py run <scene-script.json> [--output-dir <dir>]
```

`export-comfyui`: xuất bundle ComfyUI (mặc định
`<thư mục manifest>/comfyui-bundle`); exit 0 ok / 1 lỗi nghiệp vụ
(ValueError từ exporter) / 2 manifest thiếu, JSON hỏng, thư mục đích đã
tồn tại mà không `--overwrite`, chưa có exporter.

`run`: chạy tự động `compose → preview (sequence-preview.html) →
export-comfyui` trong một lệnh, in ra đường dẫn file HTML để mở duyệt
ngay; DỪNG ở export + preview, KHÔNG gọi ComfyUI API, KHÔNG gọi
`render-ffmpeg` thật. `--output-dir` mặc định `composer/output/
<scene_id>` (giống `compose`). Chạy lại cùng thư mục vẫn exit 0
(export dùng `overwrite=True`). Exit: 0 ok / 1 lỗi nghiệp vụ / 2 lỗi
dùng (thiếu script, JSON hỏng, thiếu field). In bước tiếp theo cho
người dùng: mở ComfyUI import bundle rồi chạy workflow từng shot, hoặc
render cục bộ bằng `render-ffmpeg --bo-qua-duyet`.


## 19. Phase 4 — ComfyUI Profile + Conditioning Renderer + Pre-flight Check (v1.6.0)

### 19.1 Conditioning & Reference Frame Renderer

`generation-adapter/conditioning_renderer.py` (stdlib + Pillow 13.0.0, font
DejaVuSans nếu có, fallback font mặc định của Pillow):
`render_conditioning(payload_path, wan_path, output_dir,
resolution=(1280, 720)) -> dict` với các key `shot_id`, `reference_png`
(đường dẫn tuyệt đối), `cond_frames` (đủ `frame_count`, theo thứ tự
`frame_index`), `frame_count`, `resolution` dạng `[width, height]`.
`frame_count` sai so với `len(frames)` → `ValueError` rõ ràng.

- `conditioning/<shot_id>/<shot_id>_reference.png` (t=0.0): nền sáng
  (245,245,240), mặt bằng top-down hành lang, root + mũi tên yaw, lá
  cửa/tay nắm ở góc t=0, contact khởi điểm (active tô đậm, inactive mờ
  40%), nhãn `shot_id` + timestamp + tọa độ root + góc prop. Node
  `LoadImage` của workflow giờ trỏ file thật này, không còn placeholder.
- `conditioning/<shot_id>/cond_%04d.png`: nền tối (16,16,20) tương phản
  cao, root + yaw, quỹ đạo root tới frame hiện tại, lá cửa xoay theo góc
  hiện tại, contact mã hóa theo màu.
- Bảng màu (ghi trong docstring module, nhất quán mọi frame): root
  trắng (255,255,255) + viền đen; right_hand đỏ (255,60,60); left_hand
  cam (255,150,40); left_foot xanh lá (60,200,90); right_foot xanh dương
  (70,120,255); body_part lạ → trắng; quỹ đạo prop / lá cửa / tay nắm
  vàng (255,220,0); quỹ đạo root xám; contact inactive = màu gốc fade
  40% về phía nền. Tay vẽ hình vuông, chân vẽ hình tròn.
- Giả định hình học (ghi trong docstring): top-down, +x → phải màn hình,
  +z → lên trên màn hình; yaw 0 hướng +z (về phía cửa); lá cửa dài 0,9 m;
  bounds = min/max của root + contact + vị trí prop, cộng lề 0,6 m.
  Wan-request KHÔNG có `joints` nên không vẽ khung xương — chỉ vẽ root
  (điểm + mũi tên yaw) và các điểm contact suy ra từ `contact_point`.

Exporter tự gọi renderer ở phase 2 (sau validate): bundle giờ có ảnh
PNG thật trong `conditioning/<shot_id>/`; file renderer thiếu →
`FileNotFoundError` rõ ràng, không lặng lẽ bỏ qua. `pose_sequence.json`
giữ nguyên như Phase 3.

### 19.2 ComfyUI Profile (`comfyui-profile.json`)

`generation-adapter/comfyui_profile.py` (stdlib thuần):
`DEFAULT_PROFILE`, `load_profile(path=None)` (None → default; file
không tồn tại → `FileNotFoundError`; JSON lỗi/sai schema →
`ValueError`), `validate_profile(profile)` (điền default, kiểm tra
chặt), `seed_for_order(profile, order)`.

File mẫu: `generation-adapter/examples/default.comfyui-profile.json`
(khớp đúng giá trị Phase 3 nên output mặc định không đổi):
`resolution` 1280×720, models `wan2.1_i2v_720p_14B_fp8_e4m3fn.safetensors`
/ `umt5_xxl_fp8_e4m3fn_scaled.safetensors` / `wan_2.1_vae.safetensors`,
`controlnet_name` null, sampler steps 20 / cfg 5.0 / euler / simple /
denoise 1.0, `seed_mode` fixed, `seed_base` 0, `enable_controlnet` false.

Quy tắc: resolution phải là số nguyên dương CHẴN (yuv420p) — lẻ thì
`ValueError`; 3 tên model là key bắt buộc khi có section `models`;
`enable_controlnet=true` mà thiếu `controlnet_name` → `ValueError`;
key lạ → `ValueError`. Thứ tự ưu tiên khi export: explicit kwarg >
profile > default. Resolution: shot → manifest → payload > profile >
1280×720 (giữ nguyên hành vi cũ khi không đưa profile).

`seed_mode`: `"fixed"` = seed = `seed_base` cho MỌI shot ("fixed theo
`character_id`" là cùng hành vi này vì mọi shot cùng 1 `character_id`
— không bịa hàm hash `character_id`); `"incremental"` = seed =
`seed_base + index`, index 0-based theo thứ tự shot trong manifest.

Khi `enable_controlnet=true`, workflow thêm đúng 3 node: node 12
`ControlNetLoader` (`controlnet_name` từ profile) + node 13
`ControlNetApplyAdvanced` (`positive=["8",0]`, `negative=["8",1]`,
`control_net=["12",0]`, `image=["14",0]`, `strength` 1,0,
`start_percent` 0,0, `end_percent` 1,0) + node 14 `LoadImage`
(`image="cond_0000.png"` — tên file trong `ComfyUI/input/`, chỉ
frame cond đầu tiên). `KSampler.positive` chuyển sang `["13",0]`,
negative sang `["13",1]`. ✅ Định nghĩa node ĐÃ KIỂM CHỨNG từ
nguồn công khai: docs chính thức ComfyUI
(`ControlNetApplyAdvanced`), release v0.2.3 (`ControlNetApply` cũ
deprecated), source `nodes.py`. ⚠️ Còn lại: chỉ frame cond đầu
được nối (không có core node nào nạp pattern `cond_%04d.png`); gắn
`ControlNetApplyAdvanced` vào Wan I2V có chạy đúng trên ComfyUI
thật hay không VẪN CHƯA KIỂM CHỨNG (Wan chuẩn dùng Fun Control /
VACE) — bắt buộc verify trên ComfyUI thật sau khi merge. Input
`vae` của Advanced là optional nên không đưa vào workflow.

### 19.3 Pre-flight Check (`run_comfyui_batch.py --check`)

`preflight_check(bundle_dir, manifest_path, *, comfyui_url,
require_controlnet=False) -> {"ok", "errors", "warnings"}`: (a)
`<shot_id>_reference.png` tồn tại + size > 0 mỗi shot; (b) thiếu cond
frame khi ControlNet bật thì liệt kê tối đa 10 file + tổng số; (c) GET
`{comfyui_url}/system_stats` timeout 5s — server chưa bật thì error
`"ComfyUI server chưa bật tại <url>"`. Flag `--check` của script sinh
ra: chỉ chạy preflight, exit 0 (ok) / 1 (lỗi). Không `--check` thì
preflight chạy trước mọi POST, fail thì dừng, không POST gì. Logic
`render-ffmpeg` + duyệt `preview-approved.json` giữ nguyên (không
bypass). ComfyUI không chạy trên server này (kiểm chứng curl
`/system_stats` exit 7) — test preflight bằng mock HTTP, không gọi
ComfyUI thật.

### 19.4 CLI `--profile`

```bash
python3 cli.py export-comfyui <sequence-manifest.json> [--output-dir <dir>] [--overwrite] [--profile <path/to/profile.json>]
python3 cli.py run <scene-script.json> [--output-dir <dir>] [--profile <path/to/profile.json>]
```

`--profile` không tồn tại → exit 2 (`khong tim thay profile`); profile
sai schema/JSON hỏng → exit 2 (`profile khong hop le`); không
`--profile` thì hành vi y hệt cũ (default profile). `run` validate
profile ngay từ đầu (trước compose/preview) để lỗi thì dừng sớm, không
ghi file dở; compose và preview không dùng profile. Nhãn
`provisional: true` của `sit_to_stand` GIỮ NGUYÊN ở vòng này (mọi hằng
số sinh cơ học vẫn chưa đo).

## 20. Phase 5 — Environment & Installer Manager (v1.7.0)

### 20.1 Quét môi trường (`scripts/setup_env.py --scan`)

`main()` LUÔN chạy `scan()` trước, bất kể mode (`--scan` / `--install` /
`--uninstall`). `scan(project_root, run_cmd=_run, out=None)` trả report
dict `{"hardware", "tools", "packages", "local", "python_exe"}` và in
báo cáo có header `=== SCAN ===`:

- Hardware: `detect_hardware(run_cmd, system=None, machine=None)` —
  `nvidia-smi` (parse `CUDA Version: X.Y` từ stdout) → `rocm-smi
  --showdriverversion` → Darwin arm64 → MPS → fallback CPU.
  `_run` bắt `FileNotFoundError` (binary không tồn tại) và trả
  returncode=1 thay vì crash.
- Tools: `probe_tool(name, version_args)` cho `python3`, `pip`, `git`,
  `ffmpeg`, `ffprobe` — `[OK - <version>]` hoặc `[MISSING]`.
- Packages: `scan_packages(python_exe, hardware_kind)` chạy
  `<python> -m pip list --format=json`; torch kiểm tra thêm
  `torch.version.cuda` khi có GPU NVIDIA — `None` → `[WRONG_VARIANT]`.
  Python dùng để quét là `.venv/bin/python` nếu file đó tồn tại thật,
  ngược lại `python3` (không quét bằng interpreter hệ thống khi `.venv`
  đã có).
- Local: `.venv/` có/không, `.install-manifest.json` có/không.

### 20.2 Cài đặt (`--install`, `./install.sh`)

`select_profile(hardware, force=None)` → `{"variant": "gpu"|"cpu",
"torch_index_url", "packages"}`: GPU NVIDIA → cu121, còn lại → CPU
(`--index-url https://download.pytorch.org/whl/cpu`); `--force-cpu` /
`--force-gpu` ghi đè. Gói lõi: `jsonschema>=4.20`, `Pillow>=10.0`,
`requests`, `numpy` (variant `any`, nguồn PyPI mặc định) + họ torch
(`torch`, `torchvision`, `torchaudio`, variant theo profile, kèm
`--index-url` khi cài).

`ensure_venv(project_root, python_exe, input_fn, run_cmd)`: `.venv` đã
có thì dùng luôn; chưa có thì hỏi `Tạo môi trường ảo .venv tại ...?
[y/N]: ` — `y` mới chạy `python -m venv`, `n` thì dùng python hệ
thống. `install_packages(plan, python_exe, manifest_path, input_fn,
run_cmd, torch_index_url, venv_created_by_script)`: gói đã `installed`
→ ghi `pre_existing`, không hỏi, không cài lại; gói `missing` /
`wrong_variant` → in thông tin (tên, variant, spec, nguồn) rồi hỏi
`Cài đặt gói <tên> (<variant>)? [y/N]: ` riêng từng gói — `y` thì
`pip install` + ghi `installed`, `n`/Enter thì ghi `skipped`.
`input_fn` inject được (mặc định `input`) để test luồng y/n không cần
cờ bỏ qua hỏi. Manifest `.install-manifest.json` ở root repo:
`created_by_script`, `venv_created_by_script`, `installed_at`,
`packages[]` (`name`, `spec`, `variant`, `status`, `version`).

### 20.3 Gỡ cài đặt (`--uninstall`, `./uninstall.sh`)

`do_uninstall(project_root, input_fn, run_cmd, out)`: không có
manifest → exit 1 (`Khong tim thay .install-manifest.json`). Có
manifest → liệt kê (gói `installed`, `.venv` nếu do script tạo,
manifest) rồi hỏi đúng 1 lần `Xoa tat ca cac muc tren? [y/N]: ` —
`n` thì dừng, không xóa gì; `y` thì `pip uninstall -y` từng gói đã
cài, `shutil.rmtree(.venv)` chỉ khi `venv_created_by_script` là true
(`.venv` có sẵn của user KHÔNG bị xóa), xóa manifest, rồi chạy lại
`scan()` để xác nhận sạch. Exit code: 0 ok, 1 lỗi nghiệp vụ, 2 sai
cách dùng / tham số lạ.

### 20.4 Test

`scripts/tests/test_setup_env.py` (26 test, unittest thuần, nạp
`setup_env.py` bằng `importlib` theo đường dẫn file như quy ước repo):
mock lệnh hệ thống bằng `FakeRunner` (bảng `(tuple cmd) →
FakeCompleted`), inject `input_fn` ghi lại prompt cho luồng y/n.
Chạy: `.venv/bin/python -m unittest discover -s scripts/tests -t
scripts/tests`. Toàn suite 431 test (430 pass + 1 skip), exit 0.

## 21. Patch v1.7.1 — Phát hiện hệ điều hành (OS detection)

### 21.1 Phát hiện OS (`detect_os`)
`platform.system()` → `linux` / `macos` / `windows` / `unknown` (hệ lạ);
trên Linux đọc thêm `/etc/os-release` (`NAME`, `ID`, `VERSION_ID`) để
lấy distro + version; kèm kiến trúc `platform.machine()`. Trả dict
`{"system", "os", "distro", "distro_id", "distro_version", "machine",
"display"}` — vd `Linux (Ubuntu 22.04, x86_64)`, `macOS (arm64)`,
`Windows (AMD64)`. Hàm nhận tham số `system` / `machine` /
`os_release_text` để test/giả lập; file `/etc/os-release` chỉ đọc khi
là Linux (macOS/Windows không đọc file này).

### 21.2 Hành vi theo OS
- Đường dẫn python của `.venv` (`venv_python_path`): Linux/macOS
  `.venv/bin/python`, Windows `.venv/Scripts/python.exe`. `_venv_python`
  và `ensure_venv` đều dùng hàm này (không hard-code `/`).
- Torch: CUDA (`cu121`) chỉ hợp lệ trên Linux/Windows có GPU NVIDIA;
  macOS không có wheel CUDA nên `select_profile` luôn ép variant `cpu`
  (kể cả `--force-gpu`) và ghi `note` giải thích. `detect_hardware`
  bỏ qua probe `nvidia-smi` / `rocm-smi` trên macOS, đi thẳng MPS.
- Gợi ý cài ffmpeg khi `--scan` thấy thiếu (`ffmpeg_install_hint`):
  Debian/Ubuntu `sudo apt install ffmpeg`, Fedora `sudo dnf install
  ffmpeg`, Arch `sudo pacman -S ffmpeg`, openSUSE `sudo zypper install
  ffmpeg`, macOS `brew install ffmpeg`, Windows `winget install ffmpeg`,
  trường hợp khác gợi ý chung theo trình quản lý gói của OS.
- Wrapper Windows mới: `install.bat` / `uninstall.bat`
  (`python scripts\setup_env.py --install|--uninstall %*`); Unix vẫn
  dùng `install.sh` / `uninstall.sh` (`chmod +x` chỉ có ý nghĩa trên Unix).

### 21.3 Cờ `--os` và manifest
- `--os <linux|macos|windows>` (hoặc `--os=<...>`): giả lập OS khác
  để test; mặc định tự phát hiện. Giá trị lạ → in lỗi + exit 2.
  `main()` truyền `os_info` xuyên suốt `scan` → `select_profile` →
  `ensure_venv` → `install_packages` / `do_uninstall` (quét lại sau gỡ).
- `.install-manifest.json` ghi thêm trường `os` (`linux` / `macos` /
  `windows`) lúc cài; file này đã thêm vào `.gitignore` (nhật ký riêng
  từng máy, không commit).

### 21.4 Test
21 test mới trong `scripts/tests/test_setup_env.py` (tổng 47 test):
`OsDetectionTest` (Ubuntu 22.04, không có os-release, macOS, Windows,
hệ lạ), `VenvPathTest`, `FfmpegHintTest` (apt/dnf/brew/winget),
`OsProfileTest` (macOS ép CPU dù `--force-gpu`, MPS → CPU, Linux/
Windows GPU giữ cu121, macOS bỏ qua probe GPU), `OsScanTest` (report
có `os`, dòng OS + gợi ý ffmpeg, `--os` ghi đè/sai, manifest ghi `os`).
TDD đỏ → xanh (RED: 18 lỗi `AttributeError: detect_os` + 2 fail;
GREEN: 47/47). Toàn suite 452 test (451 pass + 1 skip), exit 0.

---

## Theme Prompt Pattern Library (`prompt-library/`, v1.8.0)

- **Packs (`prompt-library/packs/`):** `indoor-lifestyle`, `commercial-product`, `dynamic-action`, `cinematic-atmospheric` (validated against `prompt-library/schemas/prompt-pack.schema.json`).
- **CLI Subcommand (`prompt-pack`):**
  - `python3 cli.py prompt-pack list`
  - `python3 cli.py prompt-pack show <theme>`
  - `python3 cli.py prompt-pack init-script <theme> -o <output.script.json>`
- **Theme Application (`--theme <theme>`):** Supported on `cli.py compile`, `cli.py compose`, and `cli.py run` to enrich `global_scene_lock`, `temporal_phase_prompts`, `physics_negative_constraints`, and `comfyui_profile_override` while preserving physical coordinates, contacts, and `initial_state_cue`.


---

## Sequence State & Semantic Patch Engine (`v1.9.0-alpha.1`)

- **Unified State (`sequence-state.json`):** Validated against `pipeline/schemas/sequence-state.schema.json` and generated alongside `sequence-manifest.json` by `orchestrate_sequence.py` (`sequence`, `compose`, `run`). Includes `tracks.shots`, `tracks.handoffs`, `tracks.audio_timeline`, `global_locks`, and `audit_status` (`state_hash`).
- **CLI Subcommand (`patch`):**
  - `python3 cli.py patch <sequence-state.json> --ops <patch-ops.json> [--strict]`
  - Runs Safety Loop: `Patch -> Handoff Propagation -> Audio Re-sync -> Physics Audit` (with automatic rollback on physics errors when `--strict` is enabled) and syncs changes back to blueprints, manifest, render payloads, and `sequence-preview.html`.


---

## Audio Timeline Synthesis, Web Audio Preview & FFmpeg Mux (`v1.9.0`)

- **Audio Engine (`pipeline/audio_engine.py`):** Synthesizes procedural `foley`/`sfx`/`bgm` and native/fallback `tts` 16-bit 44100 Hz mono WAV cues from `tracks.audio_timeline` in `sequence-state.json`, mixes `audio/master-audio.wav`, and exports `audio-manifest.json`.
- **CLI Subcommand (`audio`):** `python3 cli.py audio <sequence-state.json> [--output-dir <dir>]` (and auto-invoked during `cli.py run`).
- **Web Audio Preview (`generation-adapter/html_preview_generator.py`):** Embeds `wav_base64` into standalone `sequence-preview.html` with an Audio Track Lane and synchronized `AudioContext` playback (Play/Pause/Scrub/Mute/Volume/track toggles).
- **FFmpeg Mux (`pipeline/ffmpeg_local_renderer.py`):** Automatically muxes `audio/master-audio.wav` into `final-sequence.mp4` (`-c:v copy -c:a aac -b:a 192k -shortest`) when present and records `has_audio`, `audio_codec`, and `audio_duration_sec` in `render-report.json`.


---

## Natural Prompt to Audited Script Compiler (`v1.10.0`)

- **Natural Parser (`prompt-library/natural_parser.py`):** Rule-based NLP parser (`parse_natural_prompt`) mapping Vietnamese/English natural language prompts to one of the 4 theme packs, ordered motion-library templates (`sit_to_stand`, `walk_segment`, `reach_and_grasp`), `character_id`, and `props`.
- **Script Generator (`prompt-library/script_generator.py`):** `generate_script_from_prompt` assembles a schema-valid `scene-script.json` with continuous `A -> B -> C` coordinates so `scene_composer.py` and `handoff_transformer.py` pass without geometric discontinuities.
- **CLI Subcommand (`generate`):** `python3 cli.py generate "<prompt>" [--output-dir <dir>] [--scene-id SCENE_050] [--auto-run]` generates `scene-script.json` and, with `--auto-run`, executes `Compose -> Audit -> Blueprint -> Audio -> Preview -> ComfyUI Export -> FFmpeg Mux` end-to-end.

---

## Local Web Studio & JSON-Patch AI Agent (`v2.0.0`)

- **Backend Server (`studio/server.py`):** Stdlib `http.server.ThreadingHTTPServer` exposing `GET /api/state`, `GET /api/preview`, `POST /api/patch` (via `patch_engine.apply_patches_with_safety_loop`), `POST /api/undo`, `POST /api/redo`, `POST /api/chat`, and static files under `studio/static/`.
- **AI Chat Agent (`studio/chat_agent.py`):** `parse_chat_to_patches` translates natural-language Vietnamese/English edit instructions into structured Domain Patch Operations (`apply_theme`, `update_event_duration`, `update_prop_kinematics`, `update_pose_target`, `remove_audio_cue`).
- **Web Studio UI (`studio/static/index.html`):** Interactive 3-pane studio with 2D Canvas + Web Audio API preview, Multi-track Timeline (`Shots`, `Motion Phases`, `Audio Cues`), and AI Chatbox with Undo/Redo and live reload.
- **CLI Subcommand (`studio`):** `python3 cli.py studio <sequence-state.json> [--port 8080]` launches the local studio server.

---

## Real LLM Integration & Live ComfyUI Render Bridge (`v2.1.0`)

- **LLM Chat Provider (`studio/chat_agent.py`):** `load_llm_config` reads `LLM_API_KEY`, `LLM_BASE_URL`, `LLM_MODEL` from env or `.env`; `call_llm_for_patches` calls OpenAI-compatible `/chat/completions` via `requests` with `PATCH_OPS_SYSTEM_PROMPT` JSON Schema and falls back to the deterministic rule-based parser when unconfigured or on error.
- **Live Render Bridge (`studio/server.py` & `studio/static/index.html`):** `POST /api/render` starts a background ComfyUI (`run_comfyui_batch.py`) + FFmpeg (`ffmpeg_local_renderer.py`) job returning `job_id`; `GET /api/render-status` reports live frame/mux progress; `GET /api/render-video` streams the rendered MP4; UI adds **"🚀 Render Real Video"** button, progress bar, and `<video id="ai-video-overlay">` over the animatic canvas.
- **Env Setup (`scripts/setup_env.py`):** `ensure_env_example` creates `.env.example` (`LLM_API_KEY`, `LLM_BASE_URL`, `LLM_MODEL`, `COMFYUI_URL`) if missing.

---

## Full Video ControlNet — Frame-by-Frame Guidance (`v2.2.0`)

- **Batch Conditioning Node (`generation-adapter/drivers/comfyui_exporter.py`):** When `enable_controlnet=true` and `controlnet_batch_mode="directory"` (default), node `14` uses **`VHS_LoadImages`** (`directory="conditioning/<shot_id>"`, `frame_load_cap=frame_count`) feeding its `IMAGE` batch tensor into `ControlNetApplyAdvanced` (`image: ["14", 0]`).
- **Backward Compatibility (`generation-adapter/comfyui_profile.py`):** `controlnet_batch_mode` accepts `"directory"` (v2.2.0) or `"single"` (v2.1.0 `LoadImage` with `cond_0000.png`).
- **Pre-flight Custom Node Check (`run_comfyui_batch.py --check`):** Calls `GET /object_info` to verify `VHS_LoadImages` is registered on the ComfyUI server; emits a non-blocking warning advising installation of `ComfyUI-VideoHelperSuite` via ComfyUI Manager if missing.

---

## Dynamic LoRA Injection & Identity Lock (`v2.3.0`)

- **Asset Registry (`generation-adapter/asset_registry.py`):** `AssetRegistry` maps `character_id` to LoRA configs (`filename`, `strength_model`, `strength_clip`, `trigger_word`) loaded from `generation-adapter/examples/asset_registry.json` (or custom path), with safe `None` fallback via `get_lora_config(character_id)`.
- **Chained `LoraLoader` Graph (`generation-adapter/drivers/comfyui_exporter.py`):** Reads `global_locks.characters` from `sequence-state.json` (with `render-payload` fallback), chains `LoraLoader` nodes (`"20"`, `"21"`, ...) between `UNETLoader`/`CLIPLoader` and `KSampler`/`CLIPTextEncode`, and prepends deduplicated `trigger_word`s to the positive prompt.
- **Pre-flight LoRA Check (`run_comfyui_batch.py --check`):** Extracts `lora_name` from `LoraLoader` nodes and verifies availability via `GET /object_info`, emitting non-blocking warnings if any `.safetensors` file is missing from `models/loras/`.
- **CLI Integration (`cli.py`):** `export-comfyui` and `run` accept `--asset-registry` (defaulting to `generation-adapter/examples/asset_registry.json`).

---

## Post-Production Engine: Upscale & Frame Interpolation (`v2.4.0`)

- **Profile Schema (`generation-adapter/comfyui_profile.py`):** Adds `post_processing` (`enable_upscale`, `upscale_model`, `upscale_factor`, `enable_interpolation`, `interpolation_multiplier`) to `DEFAULT_PROFILE`, `default.comfyui-profile.json`, and `cinematic-postproc.comfyui-profile.json`.
- **Post-Processing Node Chain (`generation-adapter/drivers/comfyui_exporter.py`):** Inserts `UpscaleModelLoader` + `ImageUpscaleWithModel` and/or `RIFE VFI` after `VAEDecode` (`"10"`), wiring the final image output into `SaveImage` (`"11"`) / `VHS_VideoCombine`.
- **Pre-flight Check (`run_comfyui_batch.py --check`):** Queries `GET /object_info` to verify `ImageUpscaleWithModel`, configured upscale model files in `UpscaleModelLoader`, and `RIFE VFI` (non-blocking warning recommending `ComfyUI-Frame-Interpolation` if absent).

---

## Path Portability & Professional NLE Export (`v2.5.0`)

- **Path Portability (`pipeline/orchestrate_sequence.py`, `pipeline/state_manager.py`, `pipeline/audio_engine.py`, `pipeline/render_executor.py`):** Writes relative paths (`blueprint_path`, `render_payload_path`, `request_paths`, `handoff_path`, `blueprint_ref`, `wav_path`, `asset_path`, `master_wav_path`) into manifests and state files and resolves them via repo root or manifest directory.
- **NLE Exporter (`pipeline/nle_exporter.py`):** Converts `sequence-state.json` into Final Cut Pro 7 XML (`sequence-project.xml`, `<xmeml>`) with `V1` video clips and separated `A1` (`tts`), `A2` (`foley`/`sfx`), and `A3` (`bgm`) audio tracks.
- **CLI Integration (`cli.py`):** Adds 18th subcommand `export-nle <sequence-state.json> [--output-dir <dir>] [--video-dir <dir>]` and auto-exports NLE XML at the end of `cli.py run`.

---

## Autonomous AI Director: Multi-Camera & Auto B-Roll (`v2.6.0`)

- **Schema & Multi-Camera Composer (`composer/schemas/scene-script.schema.json`, `composer/scene_composer.py`, `pipeline/schemas/sequence-state.schema.json`):** Supports `auto_b_roll: true` at scene or shot level. For high-interaction templates (`reach_and_grasp`), automatically clones a parallel B-Roll blueprint inheriting 100% of timing, physics, poses, and contacts while switching `camera_context` to Macro Close-up (`extreme_close_up`, `lens_mm: 85`), tagged `track_level: "V2"` in `sequence-state.json` (Master defaults to `"V1"`).
- **NLE Exporter V2 Track (`pipeline/nle_exporter.py`):** Emits a second `<track>` (`V2`) inside `<video>` in `sequence-project.xml` and places B-Roll `<clipitem>` elements with `<start>`/`<end>` synchronized over the Master shot on `V1`.
- **Timeline Preview (`generation-adapter/html_preview_generator.py`, `studio/static/index.html`):** Renders a **"Video Track 2 (B-Roll)"** lane directly above the Master Video track lane.

---

## Smart Editorial Transitions & Theme Color Grading (`v2.7.0`)

- **Editorial Schemas & Prompt Packs (`composer/schemas/scene-script.schema.json`, `pipeline/schemas/sequence-state.schema.json`, `prompt-library/packs/*.pack.json`):** Supports per-shot `transition` (`cut`, `cross_dissolve`, `fade_black`, `duration_sec`), audio J/L-Cuts (`j_cut_lead_sec`, `l_cut_trail_sec` clamped to `[0, total_duration_sec]`), and per-pack `color_grade` (`lut_name`, `contrast`, `saturation`, `warmth`) propagated into `global_locks.color_grade`.
- **NLE Exporter (`pipeline/nle_exporter.py`):** Emits FCP7 `<transitionitem>` (`Cross Dissolve`, `center` alignment) between adjacent clips on `cross_dissolve` and preserves J/L-Cut extended `<start>`/`<end>` frames on audio tracks.
- **FFmpeg Renderer & Preview (`pipeline/ffmpeg_local_renderer.py`, `generation-adapter/html_preview_generator.py`, `studio/static/index.html`):** Applies `eq`/`colorbalance` and `xfade` filters when configured (preserving `-c copy` fast-path otherwise), and renders transition/J/L-Cut badges plus CSS Canvas `filter` in HTML Preview and Web Studio.

---

## Subtitles Engine & Dynamic Typography (`v2.8.0`)

- **SRT Generator (`pipeline/srt_generator.py`):** Filters `tracks.audio_timeline` for `track_type == "tts"` with non-empty `tts_text`, formats SubRip (`HH:MM:SS,mmm`) timestamps with natural line wrapping, and writes `sequence-subtitles.srt`.
- **HTML Preview & Web Studio (`generation-adapter/html_preview_generator.py`, `studio/static/index.html`):** Embeds `subtitles` JSON (`[{start, end, text}]`) and renders a synchronized `<div id="subtitle-overlay">` typography layer over the Canvas during playback and scrubbing.
- **FFmpeg Burn-in & CLI (`pipeline/ffmpeg_local_renderer.py`, `cli.py`):** Escapes `.srt` paths safely for libavfilter and appends `subtitles=...` after `xfade` and `eq`/`colorbalance` when `sequence-subtitles.srt` exists; adds the 19th CLI subcommand `export-srt` and integrates SRT generation into `cli.py run`.

---

## Smart Audio Mixing: Auto-Ducking & NLE Volume Keyframing (`v2.9.0`)

- **Audio Mix Schema & State (`pipeline/schemas/sequence-state.schema.json`, `pipeline/state_manager.py`):** Adds `global_locks.audio_mix_settings` (`enable_auto_ducking`, `ducking_attenuation_db: -12.0`, `ducking_attack_sec: 0.2`, `ducking_release_sec: 0.5`) initialized by default in `build_sequence_state`.
- **NLE Volume Keyframing (`pipeline/nle_exporter.py`):** Detects temporal overlaps between `bgm` (`A3`) and `tts` (`A1`) cues and emits FCP7 XML `<filter><effect><name>Audio Levels</name>` with 4 `<keyframe>` entries (`start - attack`, `start`, `end`, `end + release`) on BGM `<clipitem>`s.
- **FFmpeg Sidechain Ducking (`pipeline/ffmpeg_local_renderer.py`):** Applies `sidechaincompress` (`threshold=0.08:ratio=4:attack=200:release=500`) + `amix` in `build_audio_mux_cmd` when `enable_auto_ducking` is enabled and both `bgm` and `tts` WAVs exist, preserving all video filters (`xfade`, `eq`, `colorbalance`, `subtitles`).

---

## Cloud AI Video Engine: Native API Integration (`v3.0.0`)

- **Cloud API Clients (`generation-adapter/drivers/cloud_clients.py`):** Implements `KlingAPIClient` and `WanAPIClient` over `requests` with `submit_task(payload_dict, api_key)`, `poll_task_status(task_id, api_key)` (normalized `queued`/`running`/`completed`/`failed`, progress `%`, `video_url`), `download_video(video_url, output_path)` (chunked streaming), HTTP 401 `CloudAuthError`, and timeout retry logic (`CloudTimeoutError`).
- **Parallel Cloud Render (`pipeline/render_executor.py`):** Adds `engine="cloud_kling"` / `"cloud_wan"` and `execute_cloud_render` using `ThreadPoolExecutor` to submit, poll, and download all shots in `sequence-manifest.json` concurrently.
- **Web Studio & API Key Management (`studio/server.py`, `studio/static/index.html`, `scripts/setup_env.py`, `.env.example`):** Adds the `#render-engine` selector next to `Render Real Video`, validates `KLING_API_KEY` / `WAN_API_KEY` with HTTP 400 on missing credentials, streams per-shot progress on `/api/render-status`, and muxes downloaded `.mp4` clips via FFmpeg.

---

## Vision-based Quality Assurance (QA) & Auto-Correction Loop (`v3.1.0`)

- **Vision QA Evaluator (`pipeline/vision_qa_evaluator.py`):** Extracts evenly spaced frames from rendered `.mp4` clips via `ffmpeg`, encodes them as Base64 data URIs, and evaluates them via an OpenAI-compatible Vision LLM (`LLM_API_KEY`, `LLM_BASE_URL`, `LLM_MODEL`) against `physics_negative_constraints` and `visual_prompt`, returning structured JSON `{"status": "PASS" | "FAIL", "reason": "...", "confidence": 0.0-1.0}`.
- **Auto-Retry Loop (`pipeline/render_executor.py`):** Runs `VisionQAEvaluator` in `execute_cloud_render` after each shot's `.mp4` download; on `FAIL` within `max_retries=2`, deletes the defective `.mp4`, writes a new random `seed` to `render-payload.json` and the request payload, and re-submits `submit_task`. If still `FAIL` after `max_retries`, retains the final clip and flags `qa_status: "FAIL"` in `render-report.json`.
- **Web Studio (`studio/server.py`, `studio/static/index.html`):** Adds `GET /api/render-report` and per-shot Vision QA status badges (`🟢 Vision: PASS`, `🔴 Vision: FAIL (Auto-retrying 1/2...)`, `🔴 Vision: FAIL`).

---

## Cloud Audio Engine: TTS Voice Cloning & Foley Synthesis (`v3.2.0`)

- **Cloud Audio Clients (`generation-adapter/drivers/audio_clients.py`):** Implements `OpenAITTSClient` (`/v1/audio/speech` with configurable `voice`) and `ElevenLabsSFXClient` (`/v1/sound-generation`) with `generate_and_download(prompt, output_path, api_key)` streaming, HTTP 401 `AudioAuthError`, and timeout retries.
- **Audio Engine (`pipeline/audio_engine.py`):** Routes `tts` cues (`tts_text`) to `OpenAITTSClient` and `sfx`/`foley` cues (`cue_prompt`) to `ElevenLabsSFXClient` when `asset_path` is missing, caching raw `.mp3` files under `pipeline/output/<scene_id>/audio/raw/` and updating `asset_path` in `sequence-state.json`.
- **Web Studio & Credentials (`.env.example`, `scripts/setup_env.py`, `studio/server.py`, `studio/static/index.html`):** Adds `OPENAI_API_KEY` and `ELEVENLABS_API_KEY` templates plus `GET /api/audio?audio_id=...` so Web Audio API can fetch and play generated cloud audio cues synchronously.

---

## Cloud Generative BGM & Smart Social Auto-Framer (`v3.3.0`)

- **Cloud Generative BGM (`generation-adapter/drivers/audio_clients.py`, `pipeline/audio_engine.py`, `scripts/setup_env.py`, `.env.example`):** Adds `MusicGenClient` (`/v1/music/generate` with `MUSIC_API_KEY` / `MUSIC_API_BASE_URL`) and routes `track_type == "bgm"` cues in `synthesize_sequence_audio` to `MusicGenClient` with local raw caching (`cloud_provider: "musicgen_bgm"`).
- **Smart Auto-Framer (`pipeline/social_exporter.py`):** Implements `DynamicAutoFramer`, which extracts `root.position.x` from `pose_timeline` / `start_pose` / `motion_timeline` in `sequence-state.json`, maps world X coordinates to 16:9 pixel space (1280x720), and synthesizes a smooth piecewise-linear FFmpeg `crop=w=405:h=720:x='clip(...)':y=0` pan-and-scan expression for 9:16 (plus 1:1 and 4:5).
- **Social Export Pipeline (`pipeline/ffmpeg_local_renderer.py`, `cli.py`):** Extends `build_editorial_concat_cmd` and `render` with `crop_filter` and `subtitle_style="tiktok"` (bold, large `force_style`), and adds the 20th CLI subcommand `export-social <sequence-state.json> --format 9:16 --output-dir <dir>`.

---

## Audio-Driven Lip-Sync Engine (`v3.4.0`)

- **Lip-Sync API Client (`generation-adapter/drivers/lipsync_clients.py`, `scripts/setup_env.py`, `.env.example`):** Implements `SyncLabsClient` (`/v2/lipsync` with `LIPSYNC_API_KEY` / `LIPSYNC_API_BASE_URL`), supporting JSON `video_url`, async job polling, direct binary streaming, HTTP 401 `LipSyncAuthError`, timeout retries (`LipSyncTimeoutError`), and SHA-256 `(video + audio)` pair-hash caching to `raw/<shot_id>_lipsync.mp4`.
- **Pipeline Integration (`pipeline/ffmpeg_local_renderer.py`, `pipeline/render_executor.py`, `pipeline/social_exporter.py`):** Adds `find_shot_tts_audio` and `lip_sync=True` routing so shots with `tts` cues in `audio_timeline` are lip-synced before FFmpeg post-production filters (`xfade`, `eq`, `colorbalance`, `subtitles`) and recorded in `render-report.json` (`lip_sync_applied`, `lip_sync.synced_shots`).
- **CLI & Web Studio (`cli.py`, `studio/server.py`, `studio/static/index.html`):** Adds `--lip-sync` to `cli.py run`, `cli.py export-social`, and `cli.py render-ffmpeg`, plus the `Enable Lip-Sync` checkbox (`#enable-lip-sync`) next to `#render-engine` forwarding `lip_sync` through `POST /api/render`.

---

## Visual Continuity Bridge (`v3.5.0`)

- **Visual Bridge (`pipeline/visual_bridge.py`):** Implements `extract_last_frame(video_path, output_image_path)` using `ffmpeg -sseof -0.1 ... -update 1 -frames:v 1 -q:v 2` with SHA-256 hashing, and `inject_visual_handoff(shot_payload_dir, last_frame_info)` updating `render-payload.json` (`visual_handoff`), `kling-request.json` / `wan-request.json` (`image`, `init_image`, `reference_image`), and `LoadImage` nodes in `*.comfyui.json`.
- **DAG Execution (`pipeline/render_executor.py`):** Groups shots by `continuity_type` from `sequence-state.json` / `sequence-manifest.json`; independent and `jump_cut` shots run in parallel via `ThreadPoolExecutor`, while `continuous` chains run sequentially (**Render Shot N → Vision QA → `extract_last_frame` → `inject_visual_handoff` → Render Shot N+1**) and record `visual_handoff_applied` + `init_image_path` in `render-report.json`.
- **Web Studio & HTML Preview (`pipeline/sequence_timeline.py`, `generation-adapter/html_preview_generator.py`, `studio/static/index.html`):** Propagates `continuity_type` and renders the `🔗 Visual I2V Chain` badge on the timeline and Shot Inspector for `continuous` transitions.

---

## Production Cost Estimator & Budget Guard (`v3.6.0`)

- **Cost Estimator (`pipeline/cost_estimator.py`):** Provides `DEFAULT_PRICING` (overridable via `COST_PRICING_JSON` or `COST_*` environment variables) and `estimate_sequence_cost()` returning `engine`, `total_video_sec`, `shot_count`, `breakdown` (`video_usd`, `vision_qa_usd`, `audio_usd`, `lipsync_usd`), `estimated_min_usd`, `estimated_max_usd`, `estimated_eta_sec`, and `missing_api_keys`.
- **Hard Budget Guard (`pipeline/render_executor.py`):** Adds `max_budget_usd` to `execute_cloud_render` and `execute`, tracking `spent_usd` thread-safely via `threading.Lock` across `submit_task`, Vision QA, and Lip-Sync calls; halts further requests when `spent_usd + next_call_cost > max_budget_usd`, marking `BUDGET_EXCEEDED` and recording `budget_guard` (`halted: true`) in `render-report.json`.
- **CLI & Web Studio (`cli.py`, `studio/server.py`, `studio/static/index.html`):** Adds subcommand `cli.py estimate`, `--max-budget-usd` to `cli.py render` and `cli.py run`, `GET /api/estimate`, and the Studio cost-estimate badge + `Max Budget ($)` input wired into `POST /api/render`.

---

## Resumable Render Checkpoints & Smart Artifact Cache (`v3.7.0`)

- **Checkpoint Manager (`pipeline/render_checkpoint.py`):** Provides `CheckpointManager` with atomic writes (`tempfile` + `os.replace`) and `threading.Lock` for `render-checkpoint.json`, exposing `compute_payload_hash()`, `record_shot()`, `can_reuse_shot()` (verifies `COMPLETED`/`PASS` status, exact `payload_hash` match, file existence, and on-disk video SHA-256), and `clear()`.
- **Resumable Render Executor (`pipeline/render_executor.py`):** Adds `resume: bool = False` to `execute_cloud_render` and `execute`; persists per-shot checkpoints on completion, failure, or `BUDGET_EXCEEDED`; skips Cloud API calls (`resumed_from_checkpoint: true`, `$0` spend) when `can_reuse_shot()` is true, restores or re-extracts `last_frame_info` for `continuous` Visual Continuity Bridge chains, and invalidates cache when a shot payload changes.
- **CLI & Web Studio (`cli.py`, `studio/server.py`, `studio/static/index.html`):** Adds `--resume` and `--clear-checkpoint` to `cli.py render` and `cli.py run`, `GET /api/checkpoint`, `resume` in `POST /api/render`, and the **Resume Checkpoint** checkbox with saved shot count in Web Studio.

---

## Smart Cloud Failover & Adaptive Rate-Limit Resilience (`v3.8.0`)

- **Adaptive Backoff & Retry Policy (`generation-adapter/drivers/resilience.py`, `cloud_clients.py`):** `RetryPolicy` (`max_attempts=3`, `base_delay_sec=1.0`, `max_delay_sec=30.0`, `retryable_statuses=(429, 500, 502, 503, 504)`) and `execute_with_retry()` apply exponential backoff, honor `Retry-After` headers capped at `max_delay_sec`, and fail-fast on non-retryable client errors (`400`, `401`, `403`, `404`). Integrated into `KlingAPIClient` and `WanAPIClient`.
- **Per-Shot Cloud Failover (`pipeline/render_executor.py`, `pipeline/render_checkpoint.py`):** Adds `fallback_engine` to `execute_cloud_render` and `execute`; automatically fails over individual shots on exhausted HTTP/timeout retries or `Vision QA FAIL` when `Budget Guard` has sufficient remaining budget, preserves `visual_handoff.init_image_path` across `continuous` chains, and records `engine_used`, `fallback_triggered`, and `fallback_reason` in `render-report.json` and `render-checkpoint.json`.
- **CLI & Web Studio (`cli.py`, `studio/server.py`, `studio/static/index.html`):** Adds `--fallback-engine` (`cloud_kling`, `cloud_wan`, `none`) to `cli.py render` and `cli.py run`, `fallback_engine` to `POST /api/render`, and the **Fallback Engine** selector + `⚠️ Fallback: <engine>` shot badge in Web Studio.

## Multi-Scene Project Orchestrator & Master Assembly (`v3.9.0`)

- **Project Manifest Schema (`pipeline/schemas/project-manifest.schema.json`, `pipeline/examples/office-day-short.project.json`):** JSON Schema (Draft 2020-12) for `project.json` defining `project_budget_usd`, `global_locks`, and ordered `scenes` (`script` | `manifest` | `state`, `transition_to_next`).
- **Project Orchestrator & Master Assembly (`pipeline/project_orchestrator.py`):** Provides `merge_srt_files` (renumbering cues and shifting timestamps by `cumulative_offset_sec`), `assemble_master_video` (FFmpeg concat to `master-film.mp4`), and `run_project` (Shared Budget Pool across scenes, atomic `project-checkpoint.json` for `resume=True`, `BUDGET_EXCEEDED` halt guard, and unified `project-report.json`).
- **CLI (`cli.py`):** Adds the 22nd subcommand `cli.py project <project.json> --output-dir <dir>` with `--engine`, `--fallback-engine`, `--max-budget-usd`, and `--resume`.

## Multi-Scene Web Studio & Verified Delivery Packager (`v4.0.0`)

- **Verified Delivery Packager (`pipeline/delivery_packager.py`):** Provides `package_delivery(source_dir, dest_dir, create_zip=False)` to collect Multi-Scene Project or Single-Scene deliverables into a standardized layout (`video/`, `subtitles/`, `reports/`, `nle/`, `social/`), generate `delivery-manifest.json` and `SHA256SUMS.txt` with per-file SHA-256 and byte sizes, optionally archive `<dest_dir>.zip` via stdlib `zipfile`, and `verify_delivery_package(package_dir)` returning `PASS`/`FAIL` with `missing` and `corrupted` file lists.
- **Multi-Scene Web Studio (`studio/server.py`, `studio/static/index.html`):** Auto-detects `sequence-state.json` (`single_scene`) vs `project.json` (`project` mode); adds `GET /api/project`, `POST /api/project/select-scene`, `POST /api/project/package`, and the **Project Bar** UI (project title, `Scene Switcher`, shared budget status, and **Package Delivery** button).
- **CLI (`cli.py`):** Adds the 23rd subcommand `cli.py package <source-dir> --dest <dest-dir> [--zip]` and `cli.py package --verify <package-dir>`, and updates `cli.py studio <path>` to accept both `sequence-state.json` and `project.json`.

## Studio Settings UI (Live Config & `.env` Manager) & UI/UX Polish (`v4.1.0`)

- **Config & `.env` Manager (`studio/config_manager.py`):** Stdlib-only module managing `SETTINGS_GROUPS`, `load_settings()` (masking all secret keys via `masked_value` + `is_set`), `save_settings()` (atomic `.env` write preserving comments/existing vars, keeping existing secrets on empty/masked input, supporting `clear_keys`, and hot-reloading `os.environ`), and `test_connection()` for ComfyUI (`/system_stats`, 3s timeout), LLM, and Cloud engines.
- **Settings API (`studio/server.py`):** Adds `GET /api/settings`, `POST /api/settings`, `POST /api/settings/test`, and auto-loads `.env` into `os.environ` at server startup.
- **Web Studio UI & Polish (`studio/static/index.html`):** Adds the `⚙️ Cấu hình` header button and 3-tab Settings Modal (`API Keys`, `ComfyUI & Endpoint`, `Mặc định Render`), plus auto zoom-to-fit and label stagger on the 2D Canvas, non-overlapping `🔗 Visual I2V Chain` badge and tooltips on the Timeline, and a two-row Playback / Render control bar (`Max Budget ($)` ≥ `130px`).

## Unified Single-Key Mode — All-in-One OpenAI + Sora Video Driver (`v4.2.0`)

- **Unified Key Resolution (`studio/config_manager.py`, `studio/chat_agent.py`, `pipeline/vision_qa_evaluator.py`, `generation-adapter/drivers/audio_clients.py`):** Adds `unified_openai` settings group (`OPENAI_API_KEY`, `OPENAI_BASE_URL`, `OPENAI_VIDEO_MODEL=sora-2`) and `resolve_api_key(primary_env_var, fallback_vars=("OPENAI_API_KEY",))` so `LLM_API_KEY`/`LLM_BASE_URL` seamlessly fall back to `OPENAI_API_KEY`/`OPENAI_BASE_URL` for Chat Patch, Vision QA, and TTS while SFX/BGM fall back locally. `load_settings()` reports `unified_ready: true` and `test_connection("openai")` validates `GET /v1/models` (5s timeout).
- **OpenAI Sora Video Driver (`generation-adapter/drivers/cloud_clients.py`, `pipeline/render_executor.py`, `pipeline/cost_estimator.py`, `cli.py`):** Adds `OpenAISoraClient` (`POST /v1/videos`, `GET /v1/videos/{id}`, `GET /v1/videos/{id}/content`, `input_reference` handoff, retry/auth via `resilience.py`) and wires `cloud_openai` into `execute_cloud_render` (primary & `--fallback-engine`), `cost_estimator.py` (`openai_sora_per_sec: $0.10/s`, single-key `missing_api_keys` check), and `cli.py`.
- **Simplified Settings & Render UI (`studio/static/index.html`, `studio/server.py`):** Highlights the **OpenAI All-in-One** quick-setup card with **Kiểm tra OpenAI Key** and `OpenAI Ready` status badge, collapses the 6 vendor-specific keys under `<details>`, and adds `OpenAI Sora (Cloud)` (`cloud_openai`) to engine selectors.

## Web Studio Pro UI/UX Overhaul & In-App Scene Creator (`v4.3.0`)

- **In-App Scene Creator & Library API (`studio/server.py`):** Adds `POST /api/scene/create` (prompt → `script_generator.generate_script_from_prompt()` → `scene_composer.compose_scene()` → `audio_engine.synthesize_sequence_audio()` into `composer/output/<SCENE_ID>/`, hot-swapping active session and resetting Undo/Redo), `GET /api/scenes` (scanning `composer/output/` and `pipeline/output/`), and `POST /api/scene/load` (hot-loading workspace scenes with HTTP 403 path-traversal protection).
- **Pro NLE Dark UI (`studio/static/index.html`):** Replaces the cramped 3-column layout with a 52px header, 65% Stage (`2D Blueprint` with CAD grid & yaw FOV cone | `AI Video` | `Split Compare`, transport & audio track pills) + 35% collapsible Tabbed Sidebar (`✨ AI Đạo diễn` action cards with collapsible JSON Patch + `🎬 Chi tiết Shot` stat cards), `+ Tạo cảnh mới` modal, and Toast notifications.
- **Interactive Timeline Pro:** Full-height Playhead with ruler scrubbing, `1x`–`4x` Timeline Zoom, direct drag-to-resize on Motion Phase blocks wired to `POST /api/patch` (`update_event_duration`), and NLE keyboard shortcuts (`Space`, `ArrowLeft`/`ArrowRight`, `Ctrl+Z`/`Ctrl+Shift+Z`/`Ctrl+Y`, `Escape`).

## Expanded Motion Library (8 Templates) & LLM Natural Script Compiler (`v4.4.0`)

- **8 Motion Templates (`motion-library/`):** Adds `stand_to_sit`, `turn_and_look`, `open_door`, `carry_and_place`, and `dialogue_exchange` (alongside `sit_to_stand`, `walk_segment`, `reach_and_grasp`), all passing `motion-blueprint.schema.json` and `physics_auditor` with `0 error, 0 warning` and continuous `strict_match=true` chaining in `composer/scene_composer.py`.
- **LLM Natural Script Compiler (`prompt-library/`):** `natural_parser.py` (`use_llm=True` via `resolve_api_key("LLM_API_KEY", fallback_vars=("OPENAI_API_KEY",))` -> `POST {base_url}/chat/completions`) compiles free-form Vietnamese/English prompts with strict schema/range validation and automatic rule-based fallback; `script_generator.py` assembles all 8 templates and emits `tts` `audio_cues` for dialogue lines.
- **CLI & Web Studio:** Adds `--no-llm` to `cli.py generate`; `POST /api/scene/create` returns `parser_mode` (`"llm"` | `"rule_based"`) and `templates_used`, surfaced in the Web Studio toast notification.

## AI Asset Generator, Style Advisor, Dual-Mode SVG/PNG & Frame Staging (`v4.6.0`–`v4.8.0`)
- **2D-to-3D Asset Reconstruction & Interactive GLB Studio (`v4.8.0`):** `generation-adapter/mesh_generator.py` provides `build_glb_from_2d_image()` (Pillow + stdlib watertight glTF 2.0 `.glb` relief mesh from `RGBA` cutout with embedded PNG texture) and `generate_3d_from_image()` (`local_relief`, `comfyui_3d`, `cloud_tripo`, `cloud_meshy`, raising `Missing3DProviderKeyError` on missing cloud keys). `AssetRegistry` adds `model_3d_path`, `model_3d_provider`, `model_3d_stats`, and `get_3d_model()`; `config_manager.py` adds `studio_3d` (`DEFAULT_3D_PROVIDER`, `TRIPO_API_KEY`, `MESHY_API_KEY`); `studio/server.py` adds `POST /api/assets/<asset_id>/generate-3d`, `GET /api/assets/3d/<filename>` (`model/gltf-binary` with HTTP 403 traversal guard), and `model_3d_url`/`model_3d_provider` on `GET /api/assets`; `studio/static/index.html` adds `#asset-3d-studio-panel` with a zero-CDN HTML5 Canvas 3D viewer (`#asset-3d-canvas`) supporting 360° drag orbit, wheel zoom, wireframe/shaded toggle, and `.glb` download.
- **Dynamic Model Discovery & Per-Task Model Selector (`v4.7.0`):** `fetch_available_models()` in `studio/config_manager.py` queries `GET {base_url}/models` and categorizes model IDs into `image`, `svg_chat`, and `video`; exposed via `GET /api/models` and `POST /api/models/discover`. `asset_generator.py` (`generate_asset_image`, `refine_asset_image`, `generate_asset`, `generate_svg_code`, `refine_svg_code`) accepts `model_override` and returns `model_used`; `studio/server.py` passes `model` through `draft/generate` → `draft/refine` (inherited across refinements) and `video_model` through `POST /api/render` for `cloud_openai`. Web Studio surfaces model selectors in Settings (`#btn-load-openai-models`, `#btn-refresh-models-endpoint`, `<datalist>`s), Style Advisor (`#asset-model-select`, `#btn-fetch-asset-models`, `#draft-model-badge`), and the render bar (`#render-video-model`).
- **Style Advisor & Dual-Mode SVG/PNG (`generation-adapter/asset_generator.py`, `studio/server.py`):** `recommend_render_mode(prompt, asset_type)` analyzes VN/EN keywords and recommends `svg_code` (2D/anime/vector/neutral drafts, ~$0.002/turn) or `direct_png` (photorealistic/cinematic/3D). `generate_svg_code()` and `refine_svg_code()` call `/v1/chat/completions` (`OPENAI_SVG_MODEL`, fallback `LLM_MODEL` → `gpt-4o-mini`), sanitized by `sanitize_svg_code()`, and rasterized locally to `RGBA` PNG via `rasterize_svg_to_png()` (`cairosvg` → `resvg_py` → `rsvg-convert` → pure-Python Pillow fallback). Exposes `POST /api/assets/draft/recommend-mode`, `POST /api/assets/draft/sync-png` (browser `<canvas>` high-res PNG sync), `.svg` serving (`image/svg+xml; charset=utf-8`), and SVG→`direct_png` upgrade in `draft/refine`.
- **AI Asset Generator & Draft/Refine/Commit (`generation-adapter/asset_generator.py`, `studio/server.py`):** Supports `environment` alongside `character` and `prop`, infers `asset_id`/`display_name`/`trigger_word` from a single prompt (`infer_asset_metadata`), requests transparent `RGBA` cutouts (`background: "transparent"` with automatic 400 retry), supports solid-background flood-fill removal (`remove_solid_background_if_requested`), and exposes `POST /api/assets/draft/generate`, `/upload`, `/refine`, `/commit`, `DELETE /api/assets/draft/<draft_id>`, and `GET /api/assets/draft/file/<filename>` (drafts stored in `studio/assets/_drafts/` with HTTP 403 traversal guard).
- **Frame Staging & Compositor (`generation-adapter/frame_compositor.py`, `pipeline/render_executor.py`):** Composites `1280x720` `staged-ref.png` with full `RGBA` alpha preservation from per-shot `frame_casting` (`environment_id`, `placements` with `x_norm`, `y_norm`, `scale`, `flip_x`, `z_order`, `auto_remove_bg`), injects `staged_reference_path` + spatial layout description into render payloads (preserving `visual_handoff.init_image_path` priority for `continuous` shots), and exposes `POST /api/shots/<shot_id>/staging` + `GET /api/staging/file/<filename>`.

## Character & Prop Asset Studio (`v4.5.0`)

- **Upgraded Asset Registry (`generation-adapter/asset_registry.py`):** Extends the asset schema (`asset_id`, `asset_type` `"character"|"prop"`, `display_name`, `reference_image_path`, `lora_filename`/`filename`, `strength_model`, `strength_clip`, `trigger_word`) with full backward compatibility and adds `list_assets()`, `upsert_asset()` (atomic write), `delete_asset()`, and `get_reference_image()`.
- **Asset Studio API & UI (`studio/server.py`, `studio/static/index.html`):** Adds `GET/POST/DELETE /api/assets` and `GET /api/assets/file/<filename>` (HTTP 403 traversal guard) plus the `👤 Tài sản` Right Sidebar tab for uploading `.png`/`.jpg`/`.webp` (≤ 5MB) reference images, configuring `trigger_word` and LoRA settings, and locking into `sequence-state.json` `global_locks`.
- **Reference Image & Trigger Word Injection (`pipeline/render_executor.py`):** Automatically injects `reference_image_path` as `init_image_path` (`input_reference`) for shots without an existing `visual_handoff.init_image_path` (preserving `continuous` Visual Bridge `last_frame` precedence) and prepends `trigger_word` to shot prompts, recording `asset_reference_applied` and `asset_reference_image` in `render-report.json`.
