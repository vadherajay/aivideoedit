#!/usr/bin/env python3
"""Local, transcript-driven Shorts renderer used by the Stick Yield website."""

from __future__ import annotations

import argparse
import bisect
import math
import os
import re
import shutil
import subprocess
import tempfile
import wave
import zipfile
from pathlib import Path
from typing import Callable

os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageFilter
from scipy import signal
from scipy.optimize import linear_sum_assignment

WIDTH, HEIGHT = 1080, 1920
FPS = 30
SAMPLE_RATE = 44100
CLIP_MODEL = os.environ.get("STICKYIELD_CLIP_MODEL", "openai/clip-vit-base-patch32")
WHISPER_MODEL = os.environ.get("STICKYIELD_WHISPER_MODEL", "base")
Progress = Callable[[float, str], None]


class RenderCancelled(Exception):
    """Raised when a user cancels a render."""


def report(progress: Progress | None, value: float, message: str) -> None:
    if progress:
        progress(value, message)


def run_checked(command: list[str], *, capture: bool = True) -> subprocess.CompletedProcess:
    result = subprocess.run(
        command,
        check=False,
        stdout=subprocess.PIPE if capture else subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    )
    if result.returncode:
        message = result.stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(f"{Path(command[0]).name} failed: {message[-1500:]}")
    return result


def extract_images(
    archive: str,
    target: str,
    width: int = WIDTH,
    height: int = HEIGHT,
) -> list[Image.Image]:
    supported = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}
    max_unpacked = 1024 * 1024 * 1024
    os.makedirs(target, exist_ok=True)
    with zipfile.ZipFile(archive) as source:
        entries = []
        total_size = 0
        for item in source.infolist():
            normalized = item.filename.replace("\\", "/")
            parts = Path(normalized).parts
            if item.is_dir() or "__MACOSX" in parts:
                continue
            if (
                normalized.startswith("/")
                or re.match(r"^[A-Za-z]:", normalized)
                or any(part in {"..", ""} for part in parts)
            ):
                raise ValueError("The ZIP contains an unsafe file path.")
            if item.external_attr >> 16 & 0o170000 == 0o120000:
                raise ValueError("The ZIP contains a symbolic link.")
            if Path(normalized).suffix.lower() not in supported:
                continue
            if item.file_size > 120 * 1024 * 1024:
                raise ValueError("An image in the ZIP is larger than 120 MB.")
            total_size += item.file_size
            if total_size > max_unpacked:
                raise ValueError("The uncompressed images exceed the 1 GB limit.")
            entries.append(item)
        if not entries:
            raise ValueError("The ZIP file does not contain supported image files.")
        if len(entries) > 100:
            raise ValueError("Please upload a ZIP containing no more than 100 images.")

        images = []
        for index, item in enumerate(sorted(entries, key=lambda entry: entry.filename.casefold())):
            destination = Path(target) / f"image_{index:03d}{Path(item.filename).suffix.lower()}"
            with source.open(item) as incoming, destination.open("wb") as outgoing:
                shutil.copyfileobj(incoming, outgoing)
            with Image.open(destination) as image:
                if image.width * image.height > 40_000_000:
                    raise ValueError("An image exceeds the 40-megapixel safety limit.")
                image = image.convert("RGB")
                scale = max(width / image.width, height / image.height)
                size = (math.ceil(image.width * scale), math.ceil(image.height * scale))
                image = image.resize(size, Image.Resampling.LANCZOS)
                left = (image.width - width) // 2
                top = (image.height - height) // 2
                images.append(image.crop((left, top, left + width, top + height)).copy())
    return images


def probe_audio_duration(path: str) -> float:
    result = run_checked([
        "ffprobe", "-v", "error", "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1", path,
    ])
    try:
        duration = float(result.stdout.decode("ascii").strip())
    except (ValueError, UnicodeDecodeError) as error:
        raise ValueError("The voiceover duration could not be read.") from error
    if not math.isfinite(duration) or duration < 2:
        raise ValueError("The voiceover must be at least two seconds long.")
    return duration


def decode_audio_16k(path: str) -> np.ndarray:
    """Decode audio with FFmpeg to 16 kHz mono float32.

    Passing an array to faster-whisper avoids its internal PyAV ``av.open`` call,
    which fails on some PyAV/faster-whisper version combinations.
    """
    result = run_checked([
        "ffmpeg", "-nostdin", "-loglevel", "error", "-i", path,
        "-vn", "-ac", "1", "-ar", "16000", "-f", "f32le", "pipe:1",
    ])
    audio = np.frombuffer(result.stdout, dtype=np.float32)
    if audio.size == 0:
        raise ValueError("The voiceover audio could not be decoded.")
    return audio


def transcribe_words(path: str) -> tuple[list[tuple[str, float, float]], str]:
    from faster_whisper import WhisperModel

    cpu_count = os.cpu_count() or 2
    model = WhisperModel(
        WHISPER_MODEL,
        device="cpu",
        compute_type="int8",
        cpu_threads=max(1, min(4, cpu_count // 2)),
        num_workers=1,
    )
    segments, info = model.transcribe(
        decode_audio_16k(path),
        word_timestamps=True,
        vad_filter=True,
        beam_size=3,
    )
    words = []
    for segment in segments:
        if segment.words:
            for word in segment.words:
                text = word.word.strip()
                if text and word.start is not None and word.end is not None:
                    words.append((text, float(word.start), float(word.end)))
        else:
            tokens = segment.text.split()
            duration = max(0.01, segment.end - segment.start)
            weights = [max(1, len(re.sub(r"\W", "", token))) for token in tokens]
            total = sum(weights)
            cursor = segment.start
            for token, weight in zip(tokens, weights):
                end = cursor + duration * weight / total
                words.append((token, float(cursor), float(end)))
                cursor = end
    if not words:
        raise RuntimeError("Whisper could not detect speech in this voiceover.")
    words.sort(key=lambda word: (word[1], word[2]))
    return words, (info.language or "unknown")


def scene_word_groups(
    words: list[tuple[str, float, float]],
    image_count: int,
) -> list[list[tuple[str, float, float]]]:
    speech_span = max(0.1, words[-1][2] - words[0][1])
    scene_count = min(image_count, max(1, math.ceil(speech_span / 3.2)))
    if scene_count == 1:
        return [words]

    boundaries = [0]
    first_time = words[0][1]
    for part in range(1, scene_count):
        target = first_time + speech_span * part / scene_count
        low = boundaries[-1] + 1
        high = len(words) - (scene_count - part)
        best_index = low
        best_score = float("inf")
        for index in range(low, high + 1):
            gap = max(0.0, words[index][1] - words[index - 1][2])
            previous_text = words[index - 1][0]
            punctuation_bonus = 0.42 if re.search(r"[.!?;:,]$", previous_text) else 0.0
            pause_bonus = min(0.55, gap) * 0.55
            score = abs(words[index][1] - target) - punctuation_bonus - pause_bonus
            if score < best_score:
                best_index, best_score = index, score
        boundaries.append(best_index)
    boundaries.append(len(words))
    return [words[boundaries[i]:boundaries[i + 1]] for i in range(scene_count)]


def match_images(
    images: list[Image.Image],
    groups: list[list[tuple[str, float, float]]],
) -> list[int]:
    import torch
    from transformers import CLIPModel, CLIPProcessor

    torch.set_num_threads(max(1, min(4, (os.cpu_count() or 2) // 2)))
    processor = CLIPProcessor.from_pretrained(CLIP_MODEL)
    model = CLIPModel.from_pretrained(CLIP_MODEL).to("cpu").eval()
    descriptions = [
        "A cinematic visual scene depicting: " + " ".join(word[0] for word in group)
        for group in groups
    ]
    image_vectors = []
    with torch.inference_mode():
        for offset in range(0, len(images), 8):
            batch = processor(images=images[offset:offset + 8], return_tensors="pt")
            features = model.get_image_features(pixel_values=batch["pixel_values"])
            image_vectors.append(torch.nn.functional.normalize(features, dim=-1))
        text_vectors = []
        for offset in range(0, len(descriptions), 8):
            batch = processor(
                text=descriptions[offset:offset + 8],
                return_tensors="pt",
                padding=True,
                truncation=True,
                max_length=77,
            )
            features = model.get_text_features(
                input_ids=batch["input_ids"],
                attention_mask=batch.get("attention_mask"),
            )
            text_vectors.append(torch.nn.functional.normalize(features, dim=-1))
        image_matrix = torch.cat(image_vectors, dim=0)
        text_matrix = torch.cat(text_vectors, dim=0)
        scores = (text_matrix @ image_matrix.T).cpu().numpy()

    scene_indices, image_indices = linear_sum_assignment(-scores)
    assignment = [0] * len(groups)
    for scene_index, image_index in zip(scene_indices.tolist(), image_indices.tolist()):
        assignment[scene_index] = image_index
    return assignment


def envelope(count: int, attack: float, decay: float) -> np.ndarray:
    time = np.arange(count, dtype=np.float32) / SAMPLE_RATE
    return np.minimum(1.0, time / max(attack, 1e-4)) * np.exp(-time * 4.0 / max(decay, 1e-3))


def sfx_whoosh(duration: float = 0.32) -> np.ndarray:
    count = int(SAMPLE_RATE * duration)
    noise = np.random.default_rng(1).standard_normal(count)
    output = np.zeros(count)
    time = np.linspace(0, 1, count)
    block_size = 512
    for start in range(0, count, block_size):
        center = 600 * (3500 / 600) ** time[min(start, count - 1)]
        low = center * 0.6 / (SAMPLE_RATE / 2)
        high = min(center * 1.5, SAMPLE_RATE / 2 - 100) / (SAMPLE_RATE / 2)
        b, a = signal.butter(2, [low, high], "band")
        section = noise[max(0, start - 64):start + block_size]
        end = min(block_size, count - start)
        output[start:start + end] = signal.lfilter(b, a, section)[-end:]
    return (output * (np.sin(np.pi * time) ** 2) * (0.6 + 0.4 * time)).astype(np.float32)


def sfx_ding(duration: float = 0.25) -> np.ndarray:
    count = int(SAMPLE_RATE * duration)
    time = np.arange(count) / SAMPLE_RATE
    tones = np.sin(2 * np.pi * 1318.5 * time) + 0.35 * np.sin(2 * np.pi * 2637 * time)
    return (tones * envelope(count, 0.002, 0.2)).astype(np.float32)


def sfx_impact(duration: float = 0.28) -> np.ndarray:
    count = int(SAMPLE_RATE * duration)
    time = np.arange(count, dtype=np.float32) / SAMPLE_RATE
    tone = np.sin(2 * np.pi * (92 - 48 * time / duration) * time)
    noise = np.random.default_rng(7).standard_normal(count).astype(np.float32)
    decay = np.exp(-time * 18)
    return (0.75 * tone * decay + 0.25 * noise * np.exp(-time * 28)).astype(np.float32)


def build_audio(voice: np.ndarray, scene_starts: list[float]) -> np.ndarray:
    import pyloudnorm as pyln

    meter = pyln.Meter(SAMPLE_RATE)
    loudness = meter.integrated_loudness(voice.astype(np.float64))
    peak = float(np.max(np.abs(voice)))
    desired_gain = 10 ** ((-14.0 - loudness) / 20) if np.isfinite(loudness) else 1.0
    gain = min(desired_gain, 0.95 / max(peak, 1e-6))
    normalized = np.clip(voice * gain, -0.98, 0.98).astype(np.float32)
    mix = normalized.copy()
    voice_rms = float(np.sqrt(np.mean(normalized ** 2))) + 1e-9
    whoosh = sfx_whoosh()
    ding = sfx_ding()
    for index, start in enumerate(scene_starts[1:], 1):
        sound = ding if index % 4 == 0 else whoosh
        offset = max(0, int((start - (0.18 if sound is whoosh else 0.0)) * SAMPLE_RATE))
        sound_start = max(0, int((0.18 - start) * SAMPLE_RATE)) if sound is whoosh else 0
        available = min(len(sound) - sound_start, len(mix) - offset)
        if available > 0:
            track = sound[sound_start:sound_start + available]
            sound_rms = float(np.sqrt(np.mean(track ** 2))) + 1e-9
            mix[offset:offset + available] += track * (voice_rms * 10 ** (-23 / 20) / sound_rms)
    fade_samples = min(int(0.2 * SAMPLE_RATE), len(mix))
    mix[-fade_samples:] *= np.linspace(1.0, 0.0, fade_samples, dtype=np.float32)
    return np.clip(mix, -0.99, 0.99)


def find_font() -> str:
    candidates = [
        "C:/Windows/Fonts/impact.ttf",
        "C:/Windows/Fonts/arialbd.ttf",
        "C:/Windows/Fonts/segoeuib.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    ]
    for candidate in candidates:
        if os.path.isfile(candidate):
            return candidate
    raise RuntimeError("No bold font was found. Install Arial or DejaVu Sans.")


STOP_WORDS = {
    "a", "an", "and", "are", "as", "at", "be", "but", "by", "for", "from",
    "had", "has", "have", "he", "her", "his", "i", "if", "in", "into", "is",
    "it", "its", "of", "on", "or", "our", "she", "so", "that", "the", "their",
    "them", "they", "this", "to", "was", "we", "were", "what", "when", "with",
    "you", "your",
}


def caption_groups(
    words: list[tuple[str, float, float]],
) -> list[list[tuple[str, float, float]]]:
    result = []
    current = []
    for word in words:
        if current and (
            len(current) >= 4
            or word[1] - current[-1][2] > 0.42
            or re.search(r"[.!?]$", current[-1][0])
        ):
            result.append(current)
            current = []
        current.append(word)
    if current:
        result.append(current)
    return result


def make_caption(
    group: list[tuple[str, float, float]],
    font_path: str,
    frame_width: int = WIDTH,
) -> tuple[np.ndarray, np.ndarray]:
    displayed = [word[0].strip().upper() for word in group]
    size = 96
    while True:
        font = ImageFont.truetype(font_path, size)
        space = font.getlength(" ")
        widths = [font.getlength(text) for text in displayed]
        text_width = sum(widths) + space * (len(widths) - 1)
        if text_width <= frame_width - 120 or size <= 42:
            break
        size -= 4

    pad = 28
    height = int(size * 1.6) + pad * 2
    width = min(frame_width - 40, int(text_width) + pad * 2)
    canvas = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    shadow = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(canvas)
    shadow_draw = ImageDraw.Draw(shadow)
    x_positions = []
    x = max(pad, (width - int(text_width)) // 2)
    for word_width in widths:
        x_positions.append(x)
        x += word_width + space
    y = pad
    gold_words = {
        index for index, (word, _, _) in enumerate(group)
        if re.sub(r"\W", "", word).lower() not in STOP_WORDS
    }
    if not gold_words:
        gold_words = {len(group) - 1}
    for text, x_pos in zip(displayed, x_positions):
        shadow_draw.text(
            (x_pos, y + 7), text, font=font, fill=(0, 0, 0, 175),
            stroke_width=9, stroke_fill=(0, 0, 0, 175),
        )
        draw.text(
            (x_pos, y), text, font=font, fill=(255, 255, 255, 255),
            stroke_width=8, stroke_fill=(15, 15, 15, 255),
        )
    for index in gold_words:
        draw.text((x_positions[index], y), displayed[index], font=font, fill=(255, 201, 60, 255))
    canvas = Image.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(6)), canvas)
    pixels = np.asarray(canvas)
    return pixels[:, :, :3].copy(), pixels[:, :, 3].astype(np.float32) / 255.0


def ease(value: float) -> float:
    value = min(1.0, max(0.0, value))
    return 0.5 - 0.5 * math.cos(math.pi * value)


def make_renderer(
    images: list[np.ndarray],
    starts: list[float],
    captions: list[tuple[float, float, np.ndarray, np.ndarray]],
    duration: float,
    width: int = WIDTH,
    height: int = HEIGHT,
    impact_times: list[float] | None = None,
) -> Callable[[float], np.ndarray]:
    frame_width, frame_height = width, height
    ends = starts[1:] + [duration]
    bar_color = np.array((255, 201, 60), dtype=np.float32)
    track_color = np.array((255, 255, 255), dtype=np.float32)

    def scene_frame(index: int, time: float) -> np.ndarray:
        span = max(0.2, ends[index] - starts[index])
        progress = ease((time - starts[index]) / span)
        impacts = impact_times or []
        impact_position = bisect.bisect_left(impacts, time)
        impact = max(
            (max(0.0, 1.0 - abs(time - impacts[index]) / 0.24)
             for index in (impact_position - 1, impact_position)
             if 0 <= index < len(impacts)),
            default=0.0,
        )
        zoom = 1.0 + 0.075 * progress
        mode = index % 4
        if mode in (1, 3):
            zoom = 1.075 - 0.075 * progress
        zoom += 0.045 * impact
        offset_range_x = (frame_width - frame_width / zoom) / 2 * 0.8
        offset_range_y = (frame_height - frame_height / zoom) / 2 * 0.75
        direction = -1 if mode in (1, 3) else 1
        dx = direction * offset_range_x * (1 - 2 * progress) if mode in (2, 3) else 0
        dy = direction * offset_range_y * (1 - 2 * progress) if mode in (1, 3) else 0
        dx += math.sin(time * 95) * 3 * impact
        dy += math.cos(time * 109) * 2 * impact
        matrix = np.float32([
            [zoom, 0, frame_width / 2 - zoom * frame_width / 2 + dx],
            [0, zoom, frame_height / 2 - zoom * frame_height / 2 + dy],
        ])
        return cv2.warpAffine(
            images[index], matrix, (frame_width, frame_height),
            flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT,
        )

    def frame(time: float) -> np.ndarray:
        current = int(np.searchsorted(starts, time, side="right") - 1)
        current = min(max(current, 0), len(images) - 1)
        result = scene_frame(current, time)
        local_time = time - starts[current]
        if current and local_time < 0.18:
            blend = ease(local_time / 0.18)
            previous = scene_frame(current - 1, time)
            result = cv2.addWeighted(previous, 1 - blend, result, blend, 0)
        for start, end, rgb, alpha in captions:
            if start <= time < end:
                caption_height, caption_width = rgb.shape[:2]
                x0 = (frame_width - caption_width) // 2
                y0 = int(frame_height * 0.69 - caption_height / 2)
                x1 = min(frame_width, x0 + caption_width)
                y1 = min(frame_height, y0 + caption_height)
                if x1 > x0 and y1 > y0:
                    region = result[y0:y1, x0:x1].astype(np.float32)
                    overlay = rgb[:y1 - y0, :x1 - x0].astype(np.float32)
                    mask = alpha[:y1 - y0, :x1 - x0, None]
                    result = result.copy()
                    result[y0:y1, x0:x1] = (region * (1 - mask) + overlay * mask).astype(np.uint8)
                break
        result = result.copy()
        y0 = max(8, int(frame_height * 0.018))
        y1 = max(18, int(frame_height * 0.023))
        margin = max(24, int(frame_width * 0.037))
        result[y0:y1, margin:frame_width - margin] = (
            result[y0:y1, margin:frame_width - margin].astype(np.float32) * 0.68 + track_color * 0.32
        ).astype(np.uint8)
        progress_end = margin + int((frame_width - margin * 2) * min(1.0, time / duration))
        result[y0:y1, margin:progress_end] = bar_color.astype(np.uint8)
        return result

    return frame


def write_sound_effect_track(
    path: str,
    duration: float,
    scene_starts: list[float],
    impact_times: list[float] | None = None,
) -> None:
    total_frames = math.ceil(duration * SAMPLE_RATE)
    silence = bytes(SAMPLE_RATE * 2 * 5)

    def write_silence(track: wave.Wave_write, frame_count: int) -> None:
        while frame_count:
            count = min(frame_count, SAMPLE_RATE * 5)
            track.writeframesraw(silence[:count * 2])
            frame_count -= count

    events = []
    for index, start in enumerate(scene_starts[1:], 1):
        is_ding = index % 4 == 0
        sound = sfx_ding() if is_ding else sfx_whoosh()
        offset = max(0, int((start - (0.0 if is_ding else 0.18)) * SAMPLE_RATE))
        sound_start = 0 if is_ding else max(0, int((0.18 - start) * SAMPLE_RATE))
        if offset < total_frames and sound_start < len(sound):
            events.append((offset, sound[sound_start:]))
    for moment in impact_times or []:
        offset = max(0, int(moment * SAMPLE_RATE))
        if offset < total_frames:
            events.append((offset, sfx_impact()))

    cursor = 0
    with wave.open(path, "wb") as track:
        track.setnchannels(1)
        track.setsampwidth(2)
        track.setframerate(SAMPLE_RATE)
        for offset, sound in sorted(events, key=lambda event: event[0]):
            offset = max(cursor, offset)
            write_silence(track, offset - cursor)
            available = min(len(sound), total_frames - offset)
            if available <= 0:
                continue
            samples = np.clip(sound[:available] * 0.3, -1.0, 1.0)
            track.writeframesraw((samples * 32767).astype("<i2").tobytes())
            cursor = offset + available
        write_silence(track, total_frames - cursor)
        track.writeframes(b"")


def render_video(
    audio_path: str,
    images_zip: str,
    output_path: str,
    progress: Progress | None = None,
    cancel_check: Callable[[], bool] | None = None,
    temp_root: str | None = None,
    aspect_ratio: str = "9:16",
) -> dict:
    if not shutil.which("ffmpeg"):
        raise RuntimeError("FFmpeg was not found on PATH. Install FFmpeg and restart the website.")
    frame_size = {"9:16": (1080, 1920), "16:9": (1920, 1080), "1:1": (1080, 1080)}
    if aspect_ratio not in frame_size:
        raise ValueError("Choose a supported aspect ratio: 9:16, 16:9, or 1:1.")
    width, height = frame_size[aspect_ratio]
    if temp_root:
        os.makedirs(temp_root, exist_ok=True)
    work_dir = tempfile.mkdtemp(prefix="stickyield_", dir=temp_root)
    process = None

    def check_cancelled() -> None:
        if cancel_check and cancel_check():
            raise RenderCancelled("Editing canceled by user.")

    try:
        check_cancelled()
        report(progress, 0.04, "Opening and validating scene images")
        images = extract_images(images_zip, work_dir, width, height)

        check_cancelled()
        report(progress, 0.12, "Transcribing voiceover with faster-whisper")
        duration = probe_audio_duration(audio_path)
        from backend.analyzer import analyze_audio, match_scene_images
        from backend.editor import build_timeline

        words, language, groups = analyze_audio(audio_path, len(images))
        check_cancelled()
        report(progress, 0.29, "Matching narration to images with local CLIP")
        assignment = match_scene_images(images, groups)
        check_cancelled()
        ordered_images = [images[index] for index in assignment]
        scenes, starts = build_timeline(groups, assignment, duration)
        impact_times = [
            start for word, start, _ in words
            if re.search(r"[!?]$", word) or len(re.sub(r"\W", "", word)) >= 9
        ]
        image_frames = [np.asarray(image, dtype=np.uint8) for image in ordered_images]
        del images, ordered_images

        report(progress, 0.38, "Preparing synchronized captions and audio")
        captions = []
        font = find_font()
        for group in caption_groups(words):
            rgb, alpha = make_caption(group, font, width)
            captions.append((
                max(0.0, group[0][1] - 0.03),
                min(duration, group[-1][2] + 0.18),
                rgb,
                alpha,
            ))
        check_cancelled()
        sfx_path = os.path.join(work_dir, "sound_effects.wav")
        write_sound_effect_track(sfx_path, duration, starts, impact_times)
        output = str(Path(output_path).resolve())
        os.makedirs(os.path.dirname(output), exist_ok=True)

        report(progress, 0.45, f"Rendering {width} × {height} video at 30 FPS")
        renderer = make_renderer(
            image_frames,
            starts,
            captions,
            duration,
            width,
            height,
            impact_times,
        )
        del image_frames
        frame_count = math.ceil(duration * FPS)
        command = [
            "ffmpeg", "-y", "-loglevel", "error",
            "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{width}x{height}",
            "-r", str(FPS), "-i", "pipe:0", "-i", audio_path, "-i", sfx_path,
            "-filter_complex",
            "[1:a]loudnorm=I=-16:TP=-1.5:LRA=11,aresample=44100[voice];"
            "[2:a]aresample=44100,volume=0.15[sfx];"
            "[voice][sfx]amix=inputs=2:duration=longest:dropout_transition=0,"
            "alimiter=limit=0.98[a]",
            "-map", "0:v:0", "-map", "[a]", "-c:v", "libx264",
            "-preset", "veryfast", "-crf", "20", "-profile:v", "high",
            "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k",
            "-ar", str(SAMPLE_RATE), "-shortest", "-movflags", "+faststart", output,
        ]
        process = subprocess.Popen(command, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
        assert process.stdin is not None
        try:
            for frame_index in range(frame_count):
                if frame_index % FPS == 0:
                    check_cancelled()
                time = min(frame_index / FPS, duration - 1e-3)
                process.stdin.write(renderer(time).tobytes())
                if frame_index % FPS == 0:
                    pct = 0.45 + 0.53 * (frame_index / max(1, frame_count))
                    report(progress, pct, f"Rendering video ({frame_index // FPS}s / {math.ceil(duration)}s)")
            process.stdin.close()
            stderr = process.stderr.read() if process.stderr else b""
            exit_code = process.wait()
        except (BrokenPipeError, OSError):
            if process.stdin and not process.stdin.closed:
                process.stdin.close()
            stderr = process.stderr.read() if process.stderr else b""
            exit_code = process.wait()
        if exit_code:
            details = stderr.decode("utf-8", errors="replace").strip()
            raise RuntimeError(f"FFmpeg could not finish rendering: {details[-1500:]}")
        report(progress, 1.0, "Your video is ready")
        return {
            "duration": round(duration, 2),
            "width": width,
            "height": height,
            "fps": FPS,
            "aspect_ratio": aspect_ratio,
            "language": language,
            "scene_count": len(scenes),
            "word_count": len(words),
            "scenes": scenes,
        }
    finally:
        if process and process.poll() is None:
            process.kill()
            process.wait()
        shutil.rmtree(work_dir, ignore_errors=True)


def main() -> None:
    parser = argparse.ArgumentParser(description="Create a transcript-driven Short locally.")
    parser.add_argument("--audio", required=True, help="MP3, WAV, or M4A voiceover")
    parser.add_argument("--images", required=True, help="ZIP archive containing scene images")
    parser.add_argument("--out", default="final_short.mp4", help="Output MP4 file")
    parser.add_argument("--aspect-ratio", choices=("9:16", "16:9", "1:1"), default="9:16")
    args = parser.parse_args()
    result = render_video(
        args.audio,
        args.images,
        args.out,
        lambda value, text: print(f"{value:.0%} {text}"),
        aspect_ratio=args.aspect_ratio,
    )
    print(f"Finished {result['width']}x{result['height']} {result['fps']} FPS video: {args.out}")


if __name__ == "__main__":
    main()
