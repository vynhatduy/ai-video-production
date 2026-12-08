#!/usr/bin/env python3
"""HTML preview of a whole shot sequence (Preview-Before-Render).

Input : ``sequence-manifest.json`` (+ the render payloads it links).
Output: ONE self-contained HTML file (inline CSS/JS, no CDN, no network):

* timeline scrubber for the whole sequence: Play/Pause, t (s), current
  frame, handoff markers between shots;
* 2D top-down canvas: corridor, character position + facing (yaw), door
  angle, handle angle, contact points coloured by ``active``;
* shot / phase panel: initial_state_cue, phase prompt, physics negative
  constraints, schema / physics_auditor status (FAIL is shown in a red
  banner);
* the exact ffmpeg commands with a Copy button.

Every number is read from the manifest/payloads through the shared
``pipeline/sequence_timeline.py`` (the same per-frame states the local
renderer draws, so the preview equals the animatic). Data reaches the page
as an escaped JSON blob and is written into the DOM with ``textContent`` /
canvas text only -- never ``innerHTML``.

Interpolation: linear between keyframes (Wan driver / physics_auditor
convention), see ``sequence_timeline``.
Display conventions (not data): plan view uses x (lateral) and z (depth);
yaw 0 faces +z and positive yaw turns toward +x; a positive door angle swings
the leaf toward +z (away from the character). The corridor is a schematic
frame fitted to the data extents, NOT a real size.

Usage:
    python3 cli.py preview pipeline/output/sequence-manifest.json \\
        -o pipeline/output/sequence-preview.html
"""

from __future__ import annotations

import base64
import importlib.util
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent


def _load_timeline():
    name = "sequence_timeline"
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, REPO / "pipeline/sequence_timeline.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def _json_for_script(data: dict) -> str:
    """JSON safe to embed inside <script type=application/json>: no raw < > &."""
    text = json.dumps(data, ensure_ascii=True, separators=(",", ":"))
    return text.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")


def _load_audio_cues(manifest_dir: Path) -> tuple[list[dict], str | None]:
    audio_manifest = manifest_dir / "audio-manifest.json"
    cues_raw: list[dict] = []
    master_sha: str | None = None
    if audio_manifest.is_file():
        data = json.loads(audio_manifest.read_text(encoding="utf-8"))
        cues_raw = data.get("cues", [])
        master_sha = data.get("master_sha256")
    else:
        state_path = manifest_dir / "sequence-state.json"
        if state_path.is_file():
            st = json.loads(state_path.read_text(encoding="utf-8"))
            cues_raw = st.get("tracks", {}).get("audio_timeline", [])

    cues: list[dict] = []
    for c in cues_raw:
        wav_file = c.get("wav_path") or c.get("asset_path")
        wav_b64 = None
        if wav_file and Path(wav_file).is_file():
            wav_b64 = base64.b64encode(Path(wav_file).read_bytes()).decode("ascii")
        cues.append({
            "audio_id": c.get("audio_id", ""),
            "track_type": c.get("track_type", "foley"),
            "shot_id": c.get("shot_id", ""),
            "sync_to_event_id": c.get("sync_to_event_id"),
            "start_sec": float(c.get("start_sec", 0.0)),
            "end_sec": float(c.get("end_sec", 0.0)),
            "cue_prompt": c.get("cue_prompt", ""),
            "volume_db": float(c.get("volume_db", -6.0)),
            "j_cut_lead_sec": float(c.get("j_cut_lead_sec") or 0.0),
            "l_cut_trail_sec": float(c.get("l_cut_trail_sec") or 0.0),
            "wav_base64": wav_b64,
        })
    return cues, master_sha


def _load_b_roll_shots(manifest_dir: Path, manifest: dict | None = None) -> list[dict]:
    """Load V2 B-Roll shots from sequence-state.json (or manifest fallback)."""
    b_rolls: list[dict] = []
    state_path = manifest_dir / "sequence-state.json"
    if state_path.is_file():
        st = json.loads(state_path.read_text(encoding="utf-8"))
        for s in st.get("tracks", {}).get("shots", []):
            if str(s.get("track_level") or "V1").upper() == "V2":
                cam = (s.get("blueprint") or {}).get("metadata", {}).get("camera_context") or {}
                b_rolls.append({
                    "shot_id": s.get("shot_id", ""),
                    "master_shot_id": s.get("master_shot_id"),
                    "start_sec": float(s.get("start_sec", 0.0)),
                    "end_sec": float(s.get("end_sec", 0.0)),
                    "start_frame": int(s.get("start_frame", 0)),
                    "end_frame": int(s.get("end_frame", 0)),
                    "track_level": "V2",
                    "camera_context": cam,
                })
    return b_rolls


def _load_editorial(manifest_dir: Path) -> tuple[dict | None, dict[str, dict]]:
    """Load color_grade and shot transitions from sequence-state.json."""
    color_grade = None
    transitions: dict[str, dict] = {}
    state_path = manifest_dir / "sequence-state.json"
    if state_path.is_file():
        st = json.loads(state_path.read_text(encoding="utf-8"))
        color_grade = (st.get("global_locks") or {}).get("color_grade")
        for s in st.get("tracks", {}).get("shots", []):
            if s.get("transition"):
                transitions[s["shot_id"]] = s["transition"]
    return color_grade, transitions


def _color_grade_css(color_grade: dict | None) -> str:
    if not color_grade or not isinstance(color_grade, dict):
        return "none"
    contrast = float(color_grade.get("contrast", 1.0))
    saturation = float(color_grade.get("saturation", 1.0))
    warmth = max(0.0, float(color_grade.get("warmth", 0.0)))
    parts = [f"contrast({contrast:g})", f"saturate({saturation:g})"]
    if warmth > 0:
        parts.append(f"sepia({warmth:g})")
    return " ".join(parts)


def _load_subtitles(manifest_dir: Path) -> list[dict]:
    state_path = manifest_dir / "sequence-state.json"
    if not state_path.is_file():
        return []
    try:
        st = json.loads(state_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    srt_mod_path = Path(__file__).resolve().parents[1] / "pipeline" / "srt_generator.py"
    spec = importlib.util.spec_from_file_location("srt_generator", srt_mod_path)
    srt_mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(srt_mod)
    subs = srt_mod.extract_subtitles_from_state(st)
    return [{"start": s["start"], "end": s["end"], "text": s["text"]} for s in subs]


def build_payload(manifest_path: Path, video_dir: str = "video", manifest_display: str | None = None) -> dict:
    m_path = Path(manifest_path)
    timeline = _load_timeline().build_timeline(m_path)
    commands = _load_timeline().ffmpeg_commands(timeline, video_dir)
    shown = manifest_display or str(manifest_path)
    timeline["ffmpeg_commands"] = [
        f"python3 cli.py approve {shown}",
        f"python3 cli.py render-ffmpeg {shown} --output-dir <thu-muc>/{video_dir}",
        *commands,
    ]
    audio_cues, master_sha = _load_audio_cues(m_path.parent)
    color_grade, transitions = _load_editorial(m_path.parent)
    for sh in timeline.get("shots", []):
        if sh.get("shot_id") in transitions:
            sh["transition"] = transitions[sh["shot_id"]]
    timeline["audio_cues"] = audio_cues
    timeline["audio_manifest_sha256"] = master_sha
    timeline["b_roll_shots"] = _load_b_roll_shots(m_path.parent)
    timeline["color_grade"] = color_grade
    timeline["color_grade_css"] = _color_grade_css(color_grade)
    timeline["subtitles"] = _load_subtitles(m_path.parent)
    return timeline


def _editorial_badges_html(data: dict) -> str:
    import html as html_mod
    badges: list[str] = []
    for sh in data.get("shots", []):
        tr = sh.get("transition") or {}
        if tr.get("type") == "cross_dissolve" and float(tr.get("duration_sec") or 0.0) > 0:
            dur = float(tr["duration_sec"])
            badges.append(
                f'<span class="transition-badge">{html_mod.escape(sh["shot_id"])}: Dissolve {dur:g}s</span>'
            )
    for c in data.get("audio_cues", []):
        if float(c.get("j_cut_lead_sec") or 0.0) > 0:
            badges.append(f'<span class="jl-badge">{html_mod.escape(c["audio_id"])}: J-Cut</span>')
        if float(c.get("l_cut_trail_sec") or 0.0) > 0:
            badges.append(f'<span class="jl-badge">{html_mod.escape(c["audio_id"])}: L-Cut</span>')
    for tr in data.get("transitions", []):
        if tr.get("continuity_type") == "continuous":
            src = html_mod.escape(str(tr.get("source_shot_id") or ""))
            tgt = html_mod.escape(str(tr.get("target_shot_id") or ""))
            badges.append(
                f'<span class="visual-chain-badge">🔗 Visual I2V Chain: {src} → {tgt}</span>'
            )
    return "".join(badges)


def generate_html(manifest_path: Path, video_dir: str = "video", manifest_display: str | None = None) -> str:
    data = build_payload(Path(manifest_path), video_dir, manifest_display)
    return (
        TEMPLATE.replace("__SEQ_DATA__", _json_for_script(data))
        .replace("__TITLE__", "Sequence preview")
        .replace("__CANVAS_FILTER__", data.get("color_grade_css") or "none")
        .replace("__EDITORIAL_BADGES__", _editorial_badges_html(data))
    )


def write_preview(manifest_path: Path, out_path: Path, video_dir: str = "video",
                  manifest_display: str | None = None) -> Path:
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(generate_html(manifest_path, video_dir, manifest_display), encoding="utf-8")
    return out_path


TEMPLATE = r"""<!doctype html>
<html lang="vi">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITLE__</title>
<style>
:root{--bg:#10141a;--panel:#1a212b;--line:#2d3745;--txt:#e6edf3;--mut:#8b98a8;--ok:#2ea043;--bad:#f85149;--warn:#d29922;--acc:#58a6ff}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--txt);font:14px/1.45 system-ui,Segoe UI,Roboto,sans-serif}
header{padding:10px 16px;border-bottom:1px solid var(--line);display:flex;gap:12px;align-items:baseline;flex-wrap:wrap}
h1{font-size:16px;margin:0}
.mut{color:var(--mut)}
.banner{margin:10px 16px;padding:10px 14px;border-radius:8px;border:1px solid var(--line);font-weight:600}
.banner.pass{background:#12261a;border-color:var(--ok);color:#7ee787}
.banner.fail{background:#3b1217;border:2px solid var(--bad);color:#ffb3ae;font-size:16px}
.banner.warn{background:#2f2508;border-color:var(--warn);color:#f2cc60}
.banner ul{margin:6px 0 0 18px;padding:0;font-weight:400}
main{display:grid;grid-template-columns:minmax(320px,1.4fr) minmax(300px,1fr);gap:12px;padding:0 16px 16px}
@media(max-width:900px){main{grid-template-columns:1fr}}
.card{background:var(--panel);border:1px solid var(--line);border-radius:8px;padding:10px 12px}
.card h2{font-size:13px;margin:0 0 8px;color:var(--mut);text-transform:uppercase;letter-spacing:.05em}
canvas{width:100%;height:auto;background:#0b0f14;border-radius:6px;display:block;filter:__CANVAS_FILTER__}
.canvas-stage{position:relative}
.subtitle-overlay{position:absolute;left:5%;right:5%;bottom:18px;text-align:center;pointer-events:none;z-index:3;font-size:18px;font-weight:700;line-height:1.35;color:#fff;text-shadow:-1px -1px 0 #000,1px -1px 0 #000,-1px 1px 0 #000,1px 1px 0 #000,0 2px 6px rgba(0,0,0,0.92);white-space:pre-line;display:none}
.transition-badge{display:inline-block;margin-left:6px;padding:1px 6px;border-radius:4px;background:#3a2459;border:1px solid #a371f7;color:#e9d8fd;font-size:10px;font-weight:600}
.jl-badge{display:inline-block;margin-left:4px;padding:0 4px;border-radius:3px;background:#1f3a5f;border:1px solid #58a6ff;color:#cfe8ff;font-size:10px}
.visual-chain-badge{display:inline-block;margin-left:6px;padding:1px 6px;border-radius:4px;background:#122b39;border:1px solid #39c5cf;color:#a5f3fc;font-size:10px;font-weight:600}
.controls{display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin-top:8px}
button,select{background:#222c39;color:var(--txt);border:1px solid var(--line);border-radius:6px;padding:6px 12px;font:inherit;cursor:pointer}
button:hover{border-color:var(--acc)}
#timeline-wrap{position:relative;margin-top:10px;padding-bottom:26px}
#timeline{width:100%;margin:0}
#handoff-markers{position:absolute;left:0;right:0;top:0;height:100%;pointer-events:none}
.marker{position:absolute;top:0;bottom:18px;width:0;border-left:2px dashed var(--warn)}
.marker span{position:absolute;top:100%;left:2px;font-size:11px;color:var(--warn);white-space:nowrap}
#readout{font-variant-numeric:tabular-nums;margin-top:6px}
dl{margin:0;display:grid;grid-template-columns:auto 1fr;gap:2px 10px}
dt{color:var(--mut)}
dd{margin:0;word-break:break-word}
.badge{display:inline-block;padding:0 8px;border-radius:10px;font-size:12px;font-weight:700}
.badge.PASS{background:#12261a;color:#7ee787;border:1px solid var(--ok)}
.badge.FAIL{background:#3b1217;color:#ffb3ae;border:1px solid var(--bad)}
.badge.NA{background:#222c39;color:var(--mut);border:1px solid var(--line)}
ul.list{margin:4px 0 0 18px;padding:0}
textarea{width:100%;min-height:150px;background:#0b0f14;color:#c9d1d9;border:1px solid var(--line);border-radius:6px;font:12px/1.5 ui-monospace,Consolas,monospace;padding:8px;resize:vertical}
.legend{font-size:12px;color:var(--mut);margin-top:6px}
.track-lane-label{font-size:11px;font-weight:600;color:var(--mut);text-transform:uppercase;letter-spacing:.04em;margin-top:8px}
#v2-lane{position:relative;height:30px;margin-top:4px;background:#0b0f14;border:1px solid var(--line);border-radius:6px;overflow:hidden}
.v2-clip{position:absolute;top:4px;bottom:4px;border-radius:4px;background:#3a2459;border:1px solid #a371f7;color:#e9d8fd;font-size:11px;padding:2px 6px;overflow:hidden;white-space:nowrap;text-overflow:ellipsis}
.v2-clip.active{background:#6e40c9;border-color:#d2a8ff;color:#fff}
#audio-lane{position:relative;height:36px;margin-top:8px;background:#0b0f14;border:1px solid var(--line);border-radius:6px;overflow:hidden}
.audio-cue{position:absolute;top:4px;bottom:4px;border-radius:4px;background:#1f3a5f;border:1px solid var(--acc);color:#cfe8ff;font-size:11px;padding:2px 4px;overflow:hidden;white-space:nowrap;text-overflow:ellipsis}
.audio-cue.active{background:#2ea043;border-color:#7ee787;color:#fff}
.audio-cue.tts{background:#4b2b5f;border-color:#c084fc}
.audio-cue.bgm{background:#2d3745;border-color:#8b98a8}
.audio-tracks{display:flex;gap:8px;align-items:center;font-size:12px;color:var(--mut);margin-top:6px;flex-wrap:wrap}
</style>
</head>
<body>
<header>
<h1 id="title">Sequence preview</h1><span class="mut" id="subtitle"></span>
</header>
<div id="status-banner" class="banner pass" role="status"></div>
<main>
<section>
<div class="card">
<h2>Mặt bằng nhìn từ trên xuống</h2>
<div class="canvas-stage">
<canvas id="plan" width="900" height="560" aria-label="Mặt bằng 2D của chuỗi shot"></canvas>
<div id="subtitle-overlay" class="subtitle-overlay" aria-live="polite"></div>
</div>
<div class="legend" id="legend"></div>
<div class="legend" id="editorial-badges">__EDITORIAL_BADGES__</div>
<div class="track-lane-label">Video Track 2 (B-Roll)</div>
<div id="v2-lane" aria-label="Video Track 2 (B-Roll)"></div>
<div class="track-lane-label">Video Track 1 (Master)</div>
<div id="timeline-wrap">
<input id="timeline" type="range" min="0" max="0" value="0" step="1" aria-label="Thanh tua">
<div id="handoff-markers"></div>
</div>
<div id="audio-lane" aria-label="Audio Track Lane"></div>
<div class="controls">
<button id="btn-play" type="button">Play</button>
<button id="btn-prev" type="button" title="Lùi 1 frame">&lt; 1</button>
<button id="btn-next" type="button" title="Tiến 1 frame">1 &gt;</button>
<label class="mut">Tốc độ <select id="speed"><option value="0.25">0.25x</option><option value="0.5">0.5x</option><option value="1" selected>1x</option><option value="2">2x</option></select></label>
<button id="btn-mute" type="button">Mute</button>
<label class="mut">Âm lượng <input id="volume-slider" type="range" min="0" max="1" step="0.05" value="0.85" style="width:80px;vertical-align:middle"></label>
</div>
<div class="audio-tracks" id="audio-tracks">
<span>Tracks:</span>
<label><input type="checkbox" class="track-toggle" value="foley" checked> foley</label>
<label><input type="checkbox" class="track-toggle" value="sfx" checked> sfx</label>
<label><input type="checkbox" class="track-toggle" value="tts" checked> tts</label>
<label><input type="checkbox" class="track-toggle" value="bgm" checked> bgm</label>
</div>
<div id="readout" class="mut"></div>
</div>
</section>
<section style="display:grid;gap:12px;align-content:start">
<div class="card"><h2>Shot / phase hiện tại</h2>
<dl>
<dt>Shot</dt><dd id="shot-id"></dd>
<dt>Phase</dt><dd id="phase-name"></dd>
<dt>initial_state_cue</dt><dd id="initial-cue"></dd>
<dt>visual_prompt (prompt phase)</dt><dd id="phase-prompt"></dd>
<dt>Nhân vật</dt><dd id="char-info"></dd>
<dt>Cửa / tay nắm</dt><dd id="prop-info"></dd>
</dl></div>
<div class="card"><h2>physics_negative_constraints (shot hiện tại)</h2><ul class="list" id="constraints"></ul></div>
<div class="card"><h2>Kiểm định (schema / physics_auditor)</h2><div id="validation"></div></div>
<div class="card"><h2>Lệnh FFmpeg (render cục bộ sau khi duyệt)</h2>
<textarea id="ffmpeg-cmd" readonly spellcheck="false"></textarea>
<div class="controls"><button id="btn-copy" type="button">Chép</button><span class="mut" id="copy-status"></span></div></div>
</section>
</main>
<script type="application/json" id="seq-data">__SEQ_DATA__</script>
<script>
(function () {
  "use strict";
  var D = JSON.parse(document.getElementById("seq-data").textContent);
  var $ = function (id) { return document.getElementById(id); };
  var canvas = $("plan"), ctx = canvas.getContext("2d");
  var slider = $("timeline"), btnPlay = $("btn-play");
  var idx = 0, playing = false, last = 0, acc = 0;
  var fps0 = D.shots.length ? D.shots[0].fps : 24;

  function setText(id, value) { $(id).textContent = value == null ? "" : String(value); }
  function el(tag, cls, text) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text != null) e.textContent = text;
    return e;
  }
  function clear(node) { while (node.firstChild) node.removeChild(node.firstChild); }
  function badge(status) {
    var s = String(status || "N/A");
    return el("span", "badge " + (s === "PASS" || s === "FAIL" ? s : "NA"), s);
  }

  // ---- banner (FAIL is prominent) + warnings
  (function banner() {
    var b = $("status-banner"), fails = [];
    D.shots.forEach(function (s) {
      if (s.validation.schema === "FAIL") fails.push(s.shot_id + ": schema FAIL");
      if (s.validation.physics === "FAIL") fails.push(s.shot_id + ": physics_auditor FAIL (" + s.validation.physics_errors + " lỗi)");
    });
    D.transitions.forEach(function (t) {
      if (t.status === "FAIL") fails.push("Handoff " + t.source_shot_id + " → " + t.target_shot_id + ": FAIL");
    });
    clear(b);
    if (fails.length || D.overall_status === "FAIL") {
      b.className = "banner fail";
      b.appendChild(document.createTextNode("KIỂM ĐỊNH THẤT BẠI (FAIL) — không nên duyệt render"));
      var ul = el("ul");
      fails.forEach(function (f) { ul.appendChild(el("li", null, f)); });
      b.appendChild(ul);
    } else {
      b.className = "banner pass";
      b.appendChild(document.createTextNode("Kiểm định: " + D.overall_status + " — " + D.shots.length + " shot, " +
        D.total_frames + " frame, " + D.total_duration_sec.toFixed(3) + " s"));
    }
    if (D.warnings && D.warnings.length) {
      var w = el("div", "banner warn");
      w.appendChild(document.createTextNode("Cảnh báo dữ liệu:"));
      var ulw = el("ul");
      D.warnings.forEach(function (x) { ulw.appendChild(el("li", null, x)); });
      w.appendChild(ulw);
      b.parentNode.insertBefore(w, b.nextSibling);
    }
  })();

  setText("title", "Sequence preview — " + D.sequence_id);
  setText("subtitle", D.environment_id + " · manifest sha256 " + D.manifest_sha256.slice(0, 12) + "…");
  setText("legend", "Sơ đồ minh họa (khung hành lang co theo dữ liệu, không phải kích thước thật). Quy ước hiển thị: x ngang, z sâu; yaw 0 nhìn +z, yaw dương quay về +x; góc cửa dương mở ra xa nhân vật (+z). Xanh = contact active, xám = inactive.");

  // ---- timeline + handoff markers
  slider.max = String(Math.max(0, D.total_frames - 1));
  (function markers() {
    var box = $("handoff-markers");
    D.transitions.forEach(function (t) {
      if (t.at_frame == null) return;
      var m = el("div", "marker");
      m.style.left = (D.total_frames > 1 ? (t.at_frame / (D.total_frames - 1)) * 100 : 0) + "%";
      var label = (t.continuity_type === "continuous" ? "🔗 Visual I2V Chain @" : "Handoff @") + t.at_frame;
      m.appendChild(el("span", null, label));
      m.title = t.source_shot_id + " → " + t.target_shot_id + " (frame " + t.at_frame + ", t=" + t.at_time_sec + " s)";
      box.appendChild(m);
    });
  })();
  var cmdBox = $("ffmpeg-cmd");
  cmdBox.value = D.ffmpeg_commands.join("\n");

  // ---- drawing
  var B = D.bounds;
  function tf() {
    var w = canvas.width, h = canvas.height, pad = 16;
    var sx = (w - 2 * pad) / (B.max_x - B.min_x), sz = (h - 2 * pad) / (B.max_z - B.min_z);
    var s = Math.min(sx, sz);
    var ox = (w - s * (B.max_x - B.min_x)) / 2, oz = (h - s * (B.max_z - B.min_z)) / 2;
    return {
      s: s,
      X: function (x) { return ox + (x - B.min_x) * s; },
      Z: function (z) { return h - (oz + (z - B.min_z) * s); }  // +z goes up on screen
    };
  }
  function isDoor(id) { return /DOOR/i.test(id) && !/HANDLE/i.test(id); }
  function isHandle(id) { return /HANDLE/i.test(id); }
  function rot(dx, dz, deg) {
    var a = deg * Math.PI / 180;
    return [dx * Math.cos(a) - dz * Math.sin(a), dx * Math.sin(a) + dz * Math.cos(a)];
  }
  function line(a, b, color, width) {
    ctx.strokeStyle = color; ctx.lineWidth = width; ctx.beginPath();
    ctx.moveTo(a[0], a[1]); ctx.lineTo(b[0], b[1]); ctx.stroke();
  }
  function draw(f) {
    var T = tf(), shot = D.shots[f.shot];
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    // corridor frame (schematic): data extents minus the visual margin
    ctx.strokeStyle = "#3b4658"; ctx.lineWidth = 2; ctx.setLineDash([6, 4]);
    ctx.strokeRect(T.X(B.min_x + 0.3), T.Z(B.max_z - 0.3), (B.max_x - B.min_x - 0.6) * T.s, (B.max_z - B.min_z - 0.6) * T.s);
    ctx.setLineDash([]);
    ctx.fillStyle = "#586376"; ctx.font = "12px sans-serif";
    ctx.fillText(D.environment_id + " (sơ đồ)", T.X(B.min_x) + 4, T.Z(B.max_z) + 14);
    // props: door leaf + handle
    var ids = Object.keys(shot.props), doorId = ids.filter(isDoor)[0], handleId = ids.filter(isHandle)[0];
    ids.forEach(function (id) {
      var p = shot.props[id], ang = f.props[id] || 0;
      if (isDoor(id)) {
        var len = 0.9, cx = 1, cz = 0;
        if (handleId) {
          var h = shot.props[handleId];
          len = Math.hypot(h.x - p.x, h.z - p.z) || len;
          cx = (h.x - p.x) / len; cz = (h.z - p.z) / len;
        }
        var d = rot(cx, cz, ang), end = [T.X(p.x + d[0] * len), T.Z(p.z + d[1] * len)];
        line([T.X(p.x), T.Z(p.z)], end, "#c8a46b", 5);
        ctx.fillStyle = "#c8a46b"; ctx.beginPath(); ctx.arc(T.X(p.x), T.Z(p.z), 4, 0, 6.3); ctx.fill();
        ctx.fillStyle = "#c8a46b"; ctx.fillText(id + " " + ang.toFixed(1) + "°", T.X(p.x), T.Z(p.z) + 16);
        // handle sits at the leaf tip; tick shows its own angle
        if (handleId) {
          var ha = f.props[handleId] || 0, tick = rot(0, 1, ha);
          ctx.fillStyle = "#e0b34a"; ctx.beginPath(); ctx.arc(end[0], end[1], 5, 0, 6.3); ctx.fill();
          line(end, [end[0] + tick[0] * 18, end[1] - tick[1] * 18], "#e0b34a", 3);
          ctx.fillText(handleId + " " + ha.toFixed(1) + "°", end[0] + 8, end[1] - 8);
        }
      } else if (!isHandle(id)) {
        ctx.fillStyle = "#7d8590"; ctx.fillRect(T.X(p.x) - 4, T.Z(p.z) - 4, 8, 8);
        ctx.fillText(id + " " + ang.toFixed(1) + "°", T.X(p.x) + 8, T.Z(p.z));
      }
    });
    // contacts
    f.contacts.forEach(function (c) {
      ctx.fillStyle = c.active ? "#2ea043" : "#4b5563";
      ctx.beginPath(); ctx.arc(T.X(c.x), T.Z(c.z), c.active ? 6 : 4, 0, 6.3); ctx.fill();
      ctx.fillStyle = c.active ? "#7ee787" : "#8b98a8";
      ctx.fillText(c.part + (c.active ? " ●" : " ○"), T.X(c.x) + 8, T.Z(c.z) + 4);
    });
    // character + facing
    var cx0 = T.X(f.x), cz0 = T.Z(f.z), yaw = f.yaw * Math.PI / 180, r = 0.18 * T.s;
    ctx.fillStyle = "#58a6ff"; ctx.beginPath(); ctx.arc(cx0, cz0, r, 0, 6.3); ctx.fill();
    line([cx0, cz0], [cx0 + Math.sin(yaw) * r * 2.4, cz0 - Math.cos(yaw) * r * 2.4], "#ffffff", 3);
    ctx.fillStyle = "#c9d1d9";
    ctx.fillText("yaw " + f.yaw.toFixed(1) + "°", cx0 + r + 6, cz0 - r);
    // HUD
    ctx.fillStyle = "#e6edf3"; ctx.font = "13px sans-serif";
    ctx.fillText(shot.shot_id + "  ·  frame " + f.g + "  ·  t " + f.t.toFixed(3) + " s", 12, 20);
  }

  function update() {
    var f = D.frames[idx], shot = D.shots[f.shot], ph = shot.phases[f.phase] || null;
    slider.value = String(idx);
    setText("readout", "t = " + f.t.toFixed(3) + " s / " + D.total_duration_sec.toFixed(3) + " s  ·  frame " + f.g + " / " + (D.total_frames - 1) +
      "  ·  " + shot.shot_id + " (frame " + f.k + "/" + (shot.frame_count - 1) + ", " + shot.fps + " fps)");
    setText("shot-id", shot.shot_id + "  (thứ tự " + shot.order + ", " + shot.duration_sec + " s)");
    setText("phase-name", ph ? ph.action_phase + " — " + ph.motion_id + " (" + ph.start_time_sec + "–" + ph.end_time_sec + " s)" : "(không có phase)");
    var cue = "";
    shot.phases.forEach(function (p) { if (!cue && p.initial_state_cue) cue = p.initial_state_cue; });
    setText("initial-cue", cue || "(không có)");
    setText("phase-prompt", ph ? ph.prompt : "");
    setText("char-info", "x " + f.x.toFixed(2) + ", z " + f.z.toFixed(2) + ", yaw " + f.yaw.toFixed(1) + "°, v " + f.v.toFixed(2) + " m/s");
    var parts = Object.keys(f.props).map(function (id) { return id + ": " + f.props[id].toFixed(1) + "°"; });
    setText("prop-info", parts.join("  ·  "));
    var ul = $("constraints"); clear(ul);
    shot.constraints.forEach(function (c) { ul.appendChild(el("li", null, c.constraint + "  [" + c.source + "]")); });
    if (!shot.constraints.length) ul.appendChild(el("li", "mut", "(không có)"));
    var v = $("validation"); clear(v);
    D.shots.forEach(function (s) {
      var row = el("div"); row.appendChild(el("span", null, s.shot_id + "  schema "));
      row.appendChild(badge(s.validation.schema));
      row.appendChild(el("span", null, "  physics "));
      row.appendChild(badge(s.validation.physics));
      row.appendChild(el("span", "mut", "  (" + s.validation.physics_errors + " lỗi, " + s.validation.physics_warnings + " cảnh báo)"));
      if (s.transition && s.transition.type === "cross_dissolve" && s.transition.duration_sec > 0) {
        row.appendChild(el("span", "transition-badge", "Dissolve " + s.transition.duration_sec + "s"));
      }
      v.appendChild(row);
    });
    D.transitions.forEach(function (t) {
      var row = el("div"); row.appendChild(el("span", null, "Handoff " + t.source_shot_id + " → " + t.target_shot_id + "  "));
      row.appendChild(badge(t.status));
      if (t.continuity_type === "continuous") {
        row.appendChild(el("span", "visual-chain-badge", "🔗 Visual I2V Chain"));
      }
      v.appendChild(row);
    });
    draw(f);
    var subEl = $("subtitle-overlay");
    if (subEl) {
      var activeSubs = (D.subtitles || []).filter(function (s) { return f.t >= s.start && f.t <= s.end; });
      if (activeSubs.length) {
        subEl.textContent = activeSubs.map(function (s) { return s.text; }).join("\n");
        subEl.style.display = "block";
      } else {
        subEl.textContent = "";
        subEl.style.display = "none";
      }
    }
    var v2Lane = $("v2-lane");
    if (v2Lane) {
      var v2Blocks = v2Lane.querySelectorAll(".v2-clip");
      v2Blocks.forEach(function (b, i) {
        var br = (D.b_roll_shots || [])[i];
        if (!br) return;
        b.classList.toggle("active", f.t >= br.start_sec && f.t <= br.end_sec);
      });
    }
    var lane = $("audio-lane");
    if (lane) {
      var blocks = lane.querySelectorAll(".audio-cue");
      blocks.forEach(function (b, i) {
        var c = (D.audio_cues || [])[i];
        if (!c) return;
        b.classList.toggle("active", f.t >= c.start_sec && f.t <= c.end_sec);
      });
    }
  }

  // Web Audio API Sync
  var audioCtx = null, masterGain = null, activeSources = [], audioBuffers = {}, muted = false;
  var muteBtn = $("btn-mute"), volSlider = $("volume-slider");
  function ensureAudioCtx() {
    if (!audioCtx && (window.AudioContext || window.webkitAudioContext)) {
      var Ctx = window.AudioContext || window.webkitAudioContext;
      audioCtx = new Ctx();
      masterGain = audioCtx.createGain();
      masterGain.gain.value = muted ? 0 : Number(volSlider ? volSlider.value : 0.85);
      masterGain.connect(audioCtx.destination);
    }
    if (audioCtx && audioCtx.state === "suspended") audioCtx.resume();
  }
  function b64ToBuf(b64) {
    var bin = atob(b64), len = bin.length, bytes = new Uint8Array(len);
    for (var i = 0; i < len; i++) bytes[i] = bin.charCodeAt(i);
    return bytes.buffer;
  }
  function stopAudio() {
    activeSources.forEach(function (s) { try { s.stop(); } catch (e) {} });
    activeSources = [];
  }
  function trackEnabled(type) {
    var cb = document.querySelector('.track-toggle[value="' + type + '"]');
    return cb ? cb.checked : true;
  }
  function scheduleAudioFrom(curSec) {
    stopAudio();
    if (!playing || muted || !(D.audio_cues && D.audio_cues.length)) return;
    ensureAudioCtx();
    if (!audioCtx) return;
    var spd = Number($("speed").value) || 1;
    D.audio_cues.forEach(function (c) {
      if (!trackEnabled(c.track_type) || c.end_sec <= curSec || !c.wav_base64) return;
      var startCue = function (buf) {
        if (!playing) return;
        var src = audioCtx.createBufferSource();
        src.buffer = buf;
        src.playbackRate.value = spd;
        src.connect(masterGain);
        var delay = Math.max(0, (c.start_sec - curSec) / spd);
        var offset = Math.max(0, curSec - c.start_sec);
        src.start(audioCtx.currentTime + delay, offset);
        activeSources.push(src);
      };
      if (audioBuffers[c.audio_id]) { startCue(audioBuffers[c.audio_id]); }
      else {
        audioCtx.decodeAudioData(b64ToBuf(c.wav_base64), function (buf) {
          audioBuffers[c.audio_id] = buf;
          startCue(buf);
        });
      }
    });
  }
  function renderV2Lane() {
    var lane = $("v2-lane");
    if (!lane) return;
    clear(lane);
    var brolls = D.b_roll_shots || [], tot = D.total_duration_sec || 1;
    if (!brolls.length) { lane.appendChild(el("span", "mut", " (không có B-Roll V2)")); return; }
    brolls.forEach(function (br) {
      var left = Math.max(0, (br.start_sec / tot) * 100);
      var width = Math.max(2, ((br.end_sec - br.start_sec) / tot) * 100);
      var cam = br.camera_context || {};
      var lens = cam.lens_mm ? (cam.lens_mm + "mm ") : "";
      var label = br.shot_id + " (" + lens + (cam.shot_size || "close_up") + ")";
      var div = el("div", "v2-clip", label);
      div.style.left = left.toFixed(2) + "%";
      div.style.width = width.toFixed(2) + "%";
      div.title = "B-Roll V2 of " + (br.master_shot_id || "Master") + " | " + br.start_sec.toFixed(2) + "s-" + br.end_sec.toFixed(2) + "s";
      lane.appendChild(div);
    });
  }
  renderV2Lane();
  function renderAudioLane() {
    var lane = $("audio-lane");
    if (!lane) return;
    clear(lane);
    var cues = D.audio_cues || [], tot = D.total_duration_sec || 1;
    if (!cues.length) { lane.appendChild(el("span", "mut", " (không có audio cue)")); return; }
    cues.forEach(function (c) {
      var left = Math.max(0, (c.start_sec / tot) * 100);
      var width = Math.max(2, ((c.end_sec - c.start_sec) / tot) * 100);
      var label = c.audio_id + ": " + c.cue_prompt;
      if (c.j_cut_lead_sec > 0) label = "[J-Cut] " + label;
      if (c.l_cut_trail_sec > 0) label = label + " [L-Cut]";
      var div = el("div", "audio-cue " + c.track_type, label);
      div.style.left = left.toFixed(2) + "%";
      div.style.width = width.toFixed(2) + "%";
      div.title = c.audio_id + " [" + c.track_type + "] " + c.start_sec.toFixed(2) + "s-" + c.end_sec.toFixed(2) + "s | sync: " + (c.sync_to_event_id || "none") + " | " + c.cue_prompt;
      lane.appendChild(div);
    });
  }
  renderAudioLane();

  function setIdx(i) {
    idx = Math.max(0, Math.min(D.total_frames - 1, i));
    update();
    if (playing) scheduleAudioFrom(D.frames[idx].t);
  }
  function toggle() {
    playing = !playing; btnPlay.textContent = playing ? "Pause" : "Play"; last = 0; acc = 0;
    if (playing) {
      if (idx >= D.total_frames - 1) setIdx(0);
      scheduleAudioFrom(D.frames[idx].t);
      requestAnimationFrame(tick);
    } else {
      stopAudio();
    }
  }
  function tick(now) {
    if (!playing) return;
    if (!last) last = now;
    acc += (now - last) * Number($("speed").value); last = now;
    var fps = D.shots[D.frames[idx].shot].fps || fps0, step = 1000 / fps;
    while (acc >= step) { acc -= step; if (idx < D.total_frames - 1) idx++; else { playing = false; btnPlay.textContent = "Play"; stopAudio(); break; } }
    update();
    if (playing) requestAnimationFrame(tick);
  }
  if (muteBtn) {
    muteBtn.addEventListener("click", function () {
      muted = !muted;
      muteBtn.textContent = muted ? "Unmute" : "Mute";
      if (masterGain) masterGain.gain.value = muted ? 0 : Number(volSlider ? volSlider.value : 0.85);
      if (muted) stopAudio(); else if (playing) scheduleAudioFrom(D.frames[idx].t);
    });
  }
  if (volSlider) {
    volSlider.addEventListener("input", function () {
      if (masterGain && !muted) masterGain.gain.value = Number(volSlider.value);
    });
  }
  document.querySelectorAll(".track-toggle").forEach(function (cb) {
    cb.addEventListener("change", function () { if (playing) scheduleAudioFrom(D.frames[idx].t); });
  });
  btnPlay.addEventListener("click", toggle);
  $("btn-prev").addEventListener("click", function () { setIdx(idx - 1); });
  $("btn-next").addEventListener("click", function () { setIdx(idx + 1); });
  slider.addEventListener("input", function () { setIdx(Number(slider.value)); });
  $("btn-copy").addEventListener("click", function () {
    var done = function (ok) { setText("copy-status", ok ? "Đã chép" : "Không chép được — hãy bôi đen và Ctrl+C"); };
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(cmdBox.value).then(function () { done(true); }, function () { cmdBox.select(); done(document.execCommand("copy")); });
    } else { cmdBox.select(); done(document.execCommand("copy")); }
  });
  setIdx(0);
})();
</script>
</body>
</html>
"""


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(description="Generate sequence-preview.html")
    parser.add_argument("manifest")
    parser.add_argument("-o", "--output", default=None)
    args = parser.parse_args(argv)
    manifest = Path(args.manifest)
    out = Path(args.output) if args.output else manifest.parent / "sequence-preview.html"
    write_preview(manifest, out, manifest_display=args.manifest)
    print(f"Da ghi {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
