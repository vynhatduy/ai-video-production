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