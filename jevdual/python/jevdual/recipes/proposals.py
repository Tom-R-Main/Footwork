"""Advisory local text and icon region suggestions from one explicitly allowed PNG.

Lightweight and local: Pillow edge detection plus connected components, no model, no download, no
network. Regions are suggestions about where text-like and icon-like marks are in that image. They
are not targets: no command accepts them, and a region is acted on only by resolving a fresh element
with ``footwork look`` and ``footwork recipe select``. The overlap rules (drop near-duplicates by IoU,
drop icon boxes inside text boxes) follow the idea in OmniParser's ``remove_overlap``; nothing is
copied from it.
"""

from __future__ import annotations

import hashlib
import io
import time
from collections import deque
from pathlib import Path
from typing import Any

from .errors import RecipeError, require
from .observation import Observation

METHOD = "pillow-edge-components"
METHOD_VERSION = 1
MAX_ANALYSIS_SIDE = 640
EDGE_THRESHOLD = 48
MAX_REGIONS = 64
MAX_BYTES = 32_000_000


def scoped_image(root: Path, value: str) -> Path:
    """An image inside the session, reached without symlinks, of bounded size."""
    require(isinstance(value, str) and bool(value), "image_path_missing")
    root = root.resolve()
    candidate = Path(value)
    candidate = candidate if candidate.is_absolute() else root / candidate
    require(".." not in candidate.parts and candidate.is_relative_to(root), "image_outside_session")
    for part in (candidate, *candidate.parents):
        if part == root:
            break
        require(not part.is_symlink(), "image_path_unsafe")
    resolved = candidate.resolve()
    require(resolved.is_relative_to(root), "image_outside_session")
    require(resolved.is_file() and resolved.stat().st_size <= MAX_BYTES, "image_unavailable")
    return resolved


def _components(mask: list[int], width: int, height: int) -> list[tuple[int, int, int, int, int]]:
    """``(left, top, right, bottom, pixels)`` for each 8-connected set bit region."""
    seen = bytearray(width * height)
    out = []
    for start in range(width * height):
        if not mask[start] or seen[start]:
            continue
        seen[start] = 1
        queue = deque([start])
        left = right = start % width
        top = bottom = start // width
        count = 0
        while queue:
            idx = queue.popleft()
            count += 1
            x, y = idx % width, idx // width
            left, right, top, bottom = min(left, x), max(right, x), min(top, y), max(bottom, y)
            for dy in (-1, 0, 1):
                ny = y + dy
                if ny < 0 or ny >= height:
                    continue
                for dx in (-1, 0, 1):
                    nx = x + dx
                    if 0 <= nx < width:
                        n = ny * width + nx
                        if mask[n] and not seen[n]:
                            seen[n] = 1
                            queue.append(n)
        out.append((left, top, right + 1, bottom + 1, count))
    return out


def _iou(a: list[int], b: list[int]) -> float:
    ax2, ay2, bx2, by2 = a[0] + a[2], a[1] + a[3], b[0] + b[2], b[1] + b[3]
    iw, ih = max(0, min(ax2, bx2) - max(a[0], b[0])), max(0, min(ay2, by2) - max(a[1], b[1]))
    inter = iw * ih
    union = a[2] * a[3] + b[2] * b[3] - inter
    return inter / union if union else 0.0


def _inside(inner: list[int], outer: list[int]) -> bool:
    return (inner[0] >= outer[0] and inner[1] >= outer[1]
            and inner[0] + inner[2] <= outer[0] + outer[2] and inner[1] + inner[3] <= outer[1] + outer[3])


def suggest_regions(png: bytes) -> dict[str, Any]:
    from PIL import Image, ImageFilter

    try:
        with Image.open(io.BytesIO(png)) as im:
            require(im.format == "PNG", "not_png")
            require(0 < im.width <= 16_384 and 0 < im.height <= 16_384
                    and im.width * im.height <= 32_000_000, "image_dimensions")
            im.load()
            width, height = im.size
            gray = im.convert("L")
    except RecipeError:
        raise
    except Exception:  # noqa: BLE001 - expose no decoder detail or image content
        raise RecipeError("invalid_png") from None
    scale = min(1.0, MAX_ANALYSIS_SIDE / max(width, height))
    small = gray if scale == 1.0 else gray.resize((max(1, round(width * scale)), max(1, round(height * scale))))
    edges = small.filter(ImageFilter.FIND_EDGES).point(lambda v: 255 if v >= EDGE_THRESHOLD else 0)
    # join glyphs into words and lines horizontally, keep lines apart vertically
    joined = edges.filter(ImageFilter.MaxFilter(3))
    sw, sh = joined.size
    mask = [1 if v else 0 for v in joined.tobytes()]  # mode L: one byte per pixel
    regions: list[dict[str, Any]] = []
    for left, top, right, bottom, pixels in _components(mask, sw, sh):
        x, y = round(left / scale), round(top / scale)
        w, h = max(1, round((right - left) / scale)), max(1, round((bottom - top) / scale))
        density = pixels / max(1, (right - left) * (bottom - top))
        aspect = w / h
        if 6 <= h <= 64 and aspect >= 2.0 and w >= 16:
            kind = "text_region"
        elif 10 <= w <= 128 and 10 <= h <= 128 and 0.6 <= aspect <= 1.67:
            kind = "icon_region"
        else:
            continue
        regions.append({"kind": kind, "box": [x, y, w, h], "density": round(density, 3)})
    # near-duplicates: keep the larger; icon boxes inside a text box are glyphs, not icons
    regions.sort(key=lambda r: -(r["box"][2] * r["box"][3]))
    kept: list[dict[str, Any]] = []
    for r in regions:
        if any(_iou(r["box"], k["box"]) > 0.7 for k in kept):
            continue
        if r["kind"] == "icon_region" and any(k["kind"] == "text_region" and _inside(r["box"], k["box"])
                                              for k in kept):
            continue
        kept.append(r)
    kept.sort(key=lambda r: (r["box"][1], r["box"][0]))
    truncated = len(kept) > MAX_REGIONS
    kept = kept[:MAX_REGIONS]
    for i, r in enumerate(kept):
        x, y, w, h = r["box"]
        r["index"] = i
        r["box_ratio"] = [round(x / width, 4), round(y / height, 4), round(w / width, 4), round(h / height, 4)]
    return {"image": {"width": width, "height": height}, "analysis_scale": round(scale, 4),
            "regions": kept, "regions_truncated": truncated}


def propose(obs: Observation, image: str, sha256: str) -> dict[str, Any]:
    """Suggest regions in one PNG the caller named by path and hash; refuses secret sessions."""
    require(not obs.secret, "secret_session", "a session that handled a secret yields no image analysis")
    require(isinstance(sha256, str) and len(sha256) == 64, "image_hash_required")
    path = scoped_image(obs.directory, image)
    png = path.read_bytes()
    digest = hashlib.sha256(png).hexdigest()
    require(digest == sha256.lower(), "image_hash_changed")
    result = suggest_regions(png)
    return {
        "advisory": True,
        "dispatchable": False,
        "use": "suggestions only; resolve a target with `footwork look` and `footwork recipe select`; "
               "never pass these boxes to `footwork do`",
        **result,
        "provenance": {
            "tool": "jevdual.recipes.proposals", "method": METHOD, "method_version": METHOD_VERSION,
            "params": {"max_analysis_side": MAX_ANALYSIS_SIDE, "edge_threshold": EDGE_THRESHOLD,
                       "max_regions": MAX_REGIONS},
            "models": [], "network": False,
            "image_sha256": digest, "image_path": str(path.relative_to(obs.directory)),
            "session_observation": obs.generation, "created_at": time.time(),
            "binding": "the image's relation to the live window is the caller's claim, not verified",
        },
    }
