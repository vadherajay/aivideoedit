import tempfile
import unittest
import zipfile
from pathlib import Path

from PIL import Image

from make_finance_short import caption_groups, extract_images, scene_word_groups


class PipelineTests(unittest.TestCase):
    def test_scene_groups_follow_transcript_and_image_count(self):
        words = [
            (f"word{i}", float(i), float(i) + 0.6)
            for i in range(12)
        ]
        groups = scene_word_groups(words, image_count=3)
        self.assertEqual(len(groups), 3)
        self.assertEqual([word for group in groups for word in group], words)
        self.assertTrue(all(group for group in groups))

    def test_caption_groups_split_at_punctuation_and_word_limit(self):
        words = [
            ("One", 0.0, 0.2),
            ("short.", 0.2, 0.4),
            ("Then", 0.7, 0.9),
            ("a", 0.9, 1.0),
            ("few", 1.0, 1.2),
            ("more", 1.2, 1.4),
            ("words", 1.4, 1.6),
        ]
        groups = caption_groups(words)
        self.assertEqual([[word[0] for word in group] for group in groups], [
            ["One", "short."],
            ["Then", "a", "few", "more"],
            ["words"],
        ])

    def test_zip_image_files_are_extracted_without_filename_matching(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            image_path = root / "arbitrary-scene-name.png"
            Image.new("RGB", (48, 80), (20, 90, 150)).save(image_path)
            archive = root / "images.zip"
            with zipfile.ZipFile(archive, "w") as zipped:
                zipped.write(image_path, "nested/arbitrary-scene-name.png")
            images = extract_images(str(archive), str(root / "out"))
            self.assertEqual(len(images), 1)
            self.assertEqual(images[0].size, (1080, 1920))

    def test_zip_images_use_selected_output_dimensions(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            image_path = root / "scene.png"
            Image.new("RGB", (48, 80), (20, 90, 150)).save(image_path)
            archive = root / "images.zip"
            with zipfile.ZipFile(archive, "w") as zipped:
                zipped.write(image_path, "scene.png")
            images = extract_images(str(archive), str(root / "out"), 1920, 1080)
            self.assertEqual(images[0].size, (1920, 1080))

    def test_unsafe_zip_paths_are_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            archive = root / "unsafe.zip"
            with zipfile.ZipFile(archive, "w") as zipped:
                zipped.writestr("../outside.png", b"not an image")
            with self.assertRaisesRegex(ValueError, "unsafe file path"):
                extract_images(str(archive), str(root))


if __name__ == "__main__":
    unittest.main()
