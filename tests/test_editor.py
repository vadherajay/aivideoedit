from __future__ import annotations

import unittest

from backend.editor import build_timeline


class TimelineTests(unittest.TestCase):
    def test_scene_starts_follow_transcribed_words_and_end_at_audio_duration(self):
        groups = [
            [("First", 0.2, 0.6), ("scene.", 0.6, 1.0)],
            [("Then", 2.0, 2.3), ("second.", 2.3, 2.8)],
        ]
        scenes, starts = build_timeline(groups, [3, 0], duration=4.5)
        self.assertEqual(starts, [0.0, 1.96])
        self.assertEqual([scene["image"] for scene in scenes], [4, 1])
        self.assertEqual([scene["end"] for scene in scenes], [1.96, 4.5])

    def test_timeline_rejects_missing_image_assignments(self):
        with self.assertRaisesRegex(ValueError, "does not match"):
            build_timeline([[("Only", 0.0, 1.0)]], [], duration=1.0)


if __name__ == "__main__":
    unittest.main()
