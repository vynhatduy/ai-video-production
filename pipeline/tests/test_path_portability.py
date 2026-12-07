#!/usr/bin/env python3
"""TDD tests for Path Portability (v2.5.0): no hardcoded /home/ or /srv/ paths."""

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
ORCH_PATH = REPO_ROOT / "pipeline" / "orchestrate_sequence.py"
STATE_PATH = REPO_ROOT / "pipeline" / "state_manager.py"
AUDIO_PATH = REPO_ROOT / "pipeline" / "audio_engine.py"
SHOT01 = REPO_ROOT / "motion-blueprint" / "examples" / "shot-001-walk-approach.blueprint.json"
SHOT02 = REPO_ROOT / "motion-blueprint" / "examples" / "shot-002-open-door.blueprint.json"


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class TestPathPortability(unittest.TestCase):
    def test_orchestrate_and_state_use_relative_paths(self):
        orch = _load("orchestrate_pp", ORCH_PATH)
        sm = _load("state_mgr_pp", STATE_PATH)
        ae = _load("audio_eng_pp", AUDIO_PATH)

        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            manifest = orch.orchestrate(
                [SHOT01, SHOT02],
                model="both",
                output_dir=out_dir,
                write_state=True,
            )
            manifest_raw = (out_dir / "sequence-manifest.json").read_text(encoding="utf-8")
            state_raw = (out_dir / "sequence-state.json").read_text(encoding="utf-8")

            for forbidden in ("/home/", "/srv/"):
                self.assertNotIn(forbidden, manifest_raw)
                self.assertNotIn(forbidden, state_raw)

            for shot in manifest["shots"]:
                self.assertFalse(Path(shot["blueprint_path"]).is_absolute())
                self.assertFalse(Path(shot["render_payload_path"]).is_absolute())
                for req_p in shot["request_paths"].values():
                    self.assertFalse(Path(req_p).is_absolute())

            state = json.loads(state_raw)
            for shot in state["tracks"]["shots"]:
                self.assertFalse(Path(shot["blueprint_ref"]).is_absolute())

            # Audio engine should also emit relative paths
            audio_manifest = ae.synthesize_sequence_audio(
                out_dir / "sequence-state.json",
                output_dir=out_dir,
                write_state=True,
            )
            audio_raw = (out_dir / "audio-manifest.json").read_text(encoding="utf-8")
            updated_state_raw = (out_dir / "sequence-state.json").read_text(encoding="utf-8")
            for forbidden in ("/home/", "/srv/"):
                self.assertNotIn(forbidden, audio_raw)
                self.assertNotIn(forbidden, updated_state_raw)
            self.assertFalse(Path(audio_manifest["master_wav_path"]).is_absolute())
            for cue in audio_manifest["cues"]:
                self.assertFalse(Path(cue["wav_path"]).is_absolute())


if __name__ == "__main__":
    unittest.main()
