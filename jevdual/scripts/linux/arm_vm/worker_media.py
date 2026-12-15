"""Independent host check for the two isolated X11 worker recordings.

This checks visible movement along the posted path, without assuming that the
guest's monotonic clock has a known relationship to an encoded frame timestamp.
"""

from __future__ import annotations

import json
import math
import subprocess
import tempfile
from pathlib import Path

from scripts.linux.portable_desktop import require

WIDTH, HEIGHT = 1440, 960
RADIUS = 24


def probes(trace):
    """Two separate positions well inside the movement, away from the hover result."""
    posts = trace["posted_samples"]
    points = [(p["x"], p["y"]) for p in posts]
    start = trace["start"]
    end = trace["requested_target"]
    require(math.dist(start, end) >= 210, "short_path")
    centers = []
    for fraction in (0.30, 0.68):
        aim = [a + (b - a) * fraction for a, b in zip(start, end, strict=True)]
        x, y = min(points, key=lambda point: math.dist(point, aim))
        require(
            RADIUS <= x < WIDTH - RADIUS
            and RADIUS <= y < HEIGHT - RADIUS
            and all(math.dist((x, y), p) > 2 * RADIUS for p in (start, end, *centers)),
            "probe_overlap",
        )
        centers.append((round(x), round(y)))
    return centers


def patches(frame, centers):
    require(len(frame) == WIDTH * HEIGHT, "short_frame")
    return [
        b"".join(
            frame[y * WIDTH + x - RADIUS : y * WIDTH + x + RADIUS] for y in range(cy - RADIUS, cy + RADIUS)
        )
        for x, cy in centers
    ]


def check_passage(samples):
    require(24 <= len(samples) <= 24 * 70, "frame_count")
    crossings = []
    for index in range(2):
        first = samples[0][index]
        last = samples[-1][index]
        # A transient foreground shape must change at least eight luminance samples
        # against *both* resting frames, then leave that part of the screen.
        stable = [(i, a, b) for i, (a, b) in enumerate(zip(first, last, strict=True)) if abs(a - b) <= 20]
        found = []
        for number, frame in enumerate(samples[1:-1], 1):
            tile = frame[index]
            if sum(abs(tile[i] - a) >= 40 and abs(tile[i] - b) >= 40 for i, a, b in stable) >= 8:
                found.append(number)
        require(found, "motion_unseen")
        crossings.append(found[0])
    require(crossings[0] < crossings[1], "motion_order")
    return crossings


def decode(video: Path, trace):
    positions = probes(trace)
    metadata = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-protocol_whitelist",
            "file",
            "-f",
            "mov",
            "-show_entries",
            "stream=codec_type,codec_name,width,height,avg_frame_rate,nb_frames",
            "-of",
            "json",
            str(video),
        ],
        check=True,
        timeout=10,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
    )
    tracks = json.loads(metadata.stdout)["streams"]
    require(len(tracks) == 1, "audio_or_extra_stream")
    stream = tracks[0]
    require(
        stream["codec_type"] == "video"
        and stream["codec_name"] == "h264"
        and (stream["width"], stream["height"]) == (WIDTH, HEIGHT)
        and stream["avg_frame_rate"] == "24/1"
        and 24 <= int(stream["nb_frames"]) <= 24 * 70,
        "video_format",
    )
    # Stream one frame at a time. Keep only the two small grayscale regions.
    samples = []
    argv = [
        "ffmpeg",
        "-nostdin",
        "-v",
        "error",
        "-xerror",
        "-protocol_whitelist",
        "file",
        "-f",
        "mov",
        "-threads",
        "2",
        "-i",
        str(video),
        "-an",
        "-fps_mode",
        "passthrough",
        "-pix_fmt",
        "gray",
        "-f",
        "rawvideo",
        "pipe:1",
    ]
    with (
        tempfile.TemporaryFile() as errors,
        subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=errors) as proc,
    ):
        try:
            while frame := proc.stdout.read(WIDTH * HEIGHT):
                samples.append(patches(frame, positions))
                require(len(samples) <= int(stream["nb_frames"]), "unexpected_frame")
            require(proc.wait(timeout=10) == 0 and len(samples) == int(stream["nb_frames"]), "decode_failed")
        finally:
            if proc.poll() is None:
                proc.kill()
    return {
        "codec": "h264",
        "audio": False,
        "frames": len(samples),
        "crossing_frames": check_passage(samples),
    }
