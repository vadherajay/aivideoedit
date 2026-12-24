from __future__ import annotations

from .analyzer import WordGroup


def build_timeline(
    groups: list[WordGroup],
    image_indices: list[int],
    duration: float,
) -> tuple[list[dict[str, float | int | str]], list[float]]:
    if not groups or len(groups) != len(image_indices):
        raise ValueError("The scene timeline does not match the analyzed images.")

    starts = [0.0]
    starts.extend(max(0.0, group[0][1] - 0.04) for group in groups[1:])
    for index in range(1, len(starts)):
        starts[index] = max(starts[index], starts[index - 1] + 0.05)

    scenes = []
    for index, (group, image_index) in enumerate(zip(groups, image_indices)):
        end = starts[index + 1] if index + 1 < len(starts) else duration
        scenes.append({
            "start": round(starts[index], 2),
            "end": round(max(starts[index], end), 2),
            "narration": " ".join(word[0] for word in group),
            "image": image_index + 1,
        })
    return scenes, starts
