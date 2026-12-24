from __future__ import annotations

import io
import time
import unittest
import zipfile
from pathlib import Path
from threading import Event
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend import main
from make_finance_short import RenderCancelled


def image_archive() -> bytes:
    content = io.BytesIO()
    with zipfile.ZipFile(content, "w") as archive:
        archive.writestr("scene.png", b"sample")
    return content.getvalue()


class JobApiTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(main.app)
        self.upload_paths: list[Path] = []
        self.output_paths: list[Path] = []

    def tearDown(self):
        for path in self.upload_paths + self.output_paths:
            path.unlink(missing_ok=True)

    def create_job(self) -> str:
        response = self.client.post(
            "/api/jobs",
            data={"aspect_ratio": "1:1"},
            files={
                "images_zip": ("scenes.zip", image_archive(), "application/zip"),
                "audio": ("voice.mp3", b"sample-audio", "audio/mpeg"),
            },
        )
        self.assertEqual(response.status_code, 202, response.text)
        job_id = response.json()["id"]
        self.upload_paths.extend([
            main.UPLOAD_DIR / f"{job_id}_scenes.zip",
            main.UPLOAD_DIR / f"{job_id}_voiceover.mp3",
        ])
        self.output_paths.append(main.OUTPUT_DIR / f"stick-yield-{job_id}.mp4")
        return job_id

    def wait_for_status(self, job_id: str, expected: str) -> dict:
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            job = self.client.get(f"/api/jobs/{job_id}").json()
            if job["status"] == expected:
                return job
            time.sleep(0.02)
        self.fail(f"Job {job_id} did not reach {expected}.")

    def test_completed_render_is_kept_in_output_and_downloadable(self):
        def fake_render(audio, archive, output, progress, **kwargs):
            Path(output).write_bytes(b"mp4-test")
            return {
                "duration": 3.0,
                "width": 1080,
                "height": 1080,
                "fps": 30,
                "aspect_ratio": "1:1",
                "language": "en",
                "scene_count": 1,
                "word_count": 5,
                "scenes": [],
            }

        with patch("backend.main.render_video", side_effect=fake_render):
            job_id = self.create_job()
            job = self.wait_for_status(job_id, "completed")

        self.assertEqual(job["metadata"]["aspect_ratio"], "1:1")
        self.assertTrue(self.output_paths[-1].is_file())
        self.assertTrue(all(path.is_file() for path in self.upload_paths))
        download = self.client.get(job["download_url"])
        self.assertEqual(download.status_code, 200)
        self.assertEqual(download.content, b"mp4-test")

    def test_processing_render_can_be_cancelled(self):
        started = Event()

        def blocking_render(audio, archive, output, progress, **kwargs):
            started.set()
            while not kwargs["cancel_check"]():
                time.sleep(0.01)
            raise RenderCancelled("Editing canceled by user.")

        with patch("backend.main.render_video", side_effect=blocking_render):
            job_id = self.create_job()
            self.assertTrue(started.wait(3))
            response = self.client.delete(f"/api/jobs/{job_id}")
            self.assertEqual(response.status_code, 200)
            job = self.wait_for_status(job_id, "cancelled")

        self.assertEqual(job["status"], "cancelled")
        self.assertFalse(self.output_paths[-1].exists())


if __name__ == "__main__":
    unittest.main()
