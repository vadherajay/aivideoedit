from __future__ import annotations

from typing import TypeAlias

from PIL import Image

from make_finance_short import match_images, scene_word_groups, transcribe_words

Word: TypeAlias = tuple[str, float, float]
WordGroup: TypeAlias = list[Word]


def analyze_audio(audio_path: str, image_count: int) -> tuple[list[Word], str, list[WordGroup]]:
    words, language = transcribe_words(audio_path)
    return words, language, scene_word_groups(words, image_count)


def match_scene_images(images: list[Image.Image], groups: list[WordGroup]) -> list[int]:
    return match_images(images, groups)
