"""TDD tests for CheckpointManager in pipeline/render_checkpoint.py (v3.7.0)."""

import hashlib
import importlib.util
import json
import pathlib
import tempfile
import threading
import unittest

REPO = pathlib.Path(__file__).resolve().parents[2]
CHECKPOINT_PATH = REPO / "pipeline" / "render_checkpoint.py"


def load_checkpoint_mod():
    spec = importlib.util.spec_from_file_location("render_checkpoint", CHECKPOINT_PATH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class TestCheckpointManager(unittest.TestCase):
    def test_compute_payload_hash_is_canonical_and_sensitive(self):
        mod = load_checkpoint_mod()
        p1 = {"prompt": "walk", "seed": 42, "nested": {"b": 2, "a": 1}}
        p2 = {"nested": {"a": 1, "b": 2}, "seed": 42, "prompt": "walk"}
        p3 = {"prompt": "run", "seed": 42, "nested": {"a": 1, "b": 2}}

        h1 = mod.CheckpointManager.compute_payload_hash(p1)
        h2 = mod.CheckpointManager.compute_payload_hash(p2)
        h3 = mod.CheckpointManager.compute_payload_hash(p3)

        self.assertEqual(len(h1), 64)
        self.assertEqual(h1, h2)
        self.assertNotEqual(h1, h3)

    def test_record_shot_persists_atomically_and_reloads(self):
        mod = load_checkpoint_mod()
        with tempfile.TemporaryDirectory() as tmp:
            cp_file = pathlib.Path(tmp) / "render-checkpoint.json"
            vid_file = pathlib.Path(tmp) / "shot-001.mp4"
            vid_file.write_bytes(b"fake-mp4-bytes-001")
            vid_sha = hashlib.sha256(b"fake-mp4-bytes-001").hexdigest()
            payload_hash = mod.CheckpointManager.compute_payload_hash({"prompt": "hi"})

            mgr = mod.CheckpointManager(cp_file)
            mgr.record_shot(
                shot_id="shot-001",
                status="COMPLETED",
                payload_hash=payload_hash,
                video_path=str(vid_file),
                video_sha256=vid_sha,
                qa_status="PASS",
                last_frame_info={"image_path": str(pathlib.Path(tmp) / "lf.png"), "source_shot_id": "shot-001"},
                spent_usd=0.35,
            )

            self.assertTrue(cp_file.is_file())
            tmp_leftovers = list(pathlib.Path(tmp).glob("*.tmp"))
            self.assertEqual(tmp_leftovers, [])

            mgr2 = mod.CheckpointManager(cp_file)
            self.assertTrue(mgr2.can_reuse_shot("shot-001", payload_hash))
            shot = mgr2.get_shot("shot-001")
            self.assertEqual(shot["qa_status"], "PASS")
            self.assertEqual(shot["last_frame_info"]["source_shot_id"], "shot-001")
            self.assertAlmostEqual(mgr2.total_spent_usd, 0.35, places=6)

    def test_can_reuse_shot_invalidates_on_hash_missing_corrupt_or_failed(self):
        mod = load_checkpoint_mod()
        with tempfile.TemporaryDirectory() as tmp:
            cp_file = pathlib.Path(tmp) / "render-checkpoint.json"
            vid_file = pathlib.Path(tmp) / "shot-001.mp4"
            vid_file.write_bytes(b"valid-video")
            vid_sha = hashlib.sha256(b"valid-video").hexdigest()
            h_orig = mod.CheckpointManager.compute_payload_hash({"seed": 1})
            h_diff = mod.CheckpointManager.compute_payload_hash({"seed": 2})

            mgr = mod.CheckpointManager(cp_file)
            self.assertFalse(mgr.can_reuse_shot("shot-001", h_orig))

            mgr.record_shot(
                shot_id="shot-001",
                status="COMPLETED",
                payload_hash=h_orig,
                video_path=str(vid_file),
                video_sha256=vid_sha,
                spent_usd=0.2,
            )
            self.assertTrue(mgr.can_reuse_shot("shot-001", h_orig))
            # Payload edited
            self.assertFalse(mgr.can_reuse_shot("shot-001", h_diff))

            # Video corrupted
            vid_file.write_bytes(b"corrupted-video")
            self.assertFalse(mgr.can_reuse_shot("shot-001", h_orig))

            # Video deleted
            vid_file.unlink()
            self.assertFalse(mgr.can_reuse_shot("shot-001", h_orig))

            # Non-completed status
            vid_file.write_bytes(b"valid-video")
            mgr.record_shot(
                shot_id="shot-002",
                status="BUDGET_EXCEEDED",
                payload_hash=h_orig,
                video_path=str(vid_file),
                video_sha256=vid_sha,
                spent_usd=0.0,
            )
            self.assertFalse(mgr.can_reuse_shot("shot-002", h_orig))

    def test_clear_removes_checkpoint_file_and_resets_state(self):
        mod = load_checkpoint_mod()
        with tempfile.TemporaryDirectory() as tmp:
            cp_file = pathlib.Path(tmp) / "render-checkpoint.json"
            vid_file = pathlib.Path(tmp) / "shot-001.mp4"
            vid_file.write_bytes(b"v")
            vid_sha = hashlib.sha256(b"v").hexdigest()
            h = mod.CheckpointManager.compute_payload_hash({"a": 1})

            mgr = mod.CheckpointManager(cp_file)
            mgr.record_shot("shot-001", "PASS", h, str(vid_file), vid_sha, spent_usd=0.5)
            self.assertTrue(cp_file.is_file())
            self.assertTrue(mgr.can_reuse_shot("shot-001", h))

            mgr.clear()
            self.assertFalse(cp_file.exists())
            self.assertFalse(mgr.can_reuse_shot("shot-001", h))
            self.assertEqual(mgr.total_spent_usd, 0.0)

    def test_thread_safe_concurrent_record_shot(self):
        mod = load_checkpoint_mod()
        with tempfile.TemporaryDirectory() as tmp:
            cp_file = pathlib.Path(tmp) / "render-checkpoint.json"
            mgr = mod.CheckpointManager(cp_file)
            errors = []

            def worker(i: int):
                try:
                    vid = pathlib.Path(tmp) / f"shot-{i:03d}.mp4"
                    data = f"video-{i}".encode("utf-8")
                    vid.write_bytes(data)
                    sha = hashlib.sha256(data).hexdigest()
                    ph = mod.CheckpointManager.compute_payload_hash({"idx": i})
                    mgr.record_shot(f"shot-{i:03d}", "COMPLETED", ph, str(vid), sha, spent_usd=0.1)
                except Exception as exc:  # noqa: BLE001
                    errors.append(exc)

            threads = [threading.Thread(target=worker, args=(i,)) for i in range(12)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()

            self.assertEqual(errors, [])
            raw = json.loads(cp_file.read_text(encoding="utf-8"))
            self.assertEqual(len(raw["shots"]), 12)
            self.assertAlmostEqual(raw["total_spent_usd"], 1.2, places=6)


if __name__ == "__main__":
    unittest.main()
