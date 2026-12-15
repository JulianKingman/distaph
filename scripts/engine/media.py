"""ffprobe/ffmpeg helpers: metadata, capture dates, thumbnails, frame hashes."""

import json
import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path


def ffprobe(path: Path) -> dict:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-print_format", "json",
         "-show_format", "-show_streams", str(path)],
        capture_output=True, text=True)
    if out.returncode != 0:
        raise RuntimeError(f"ffprobe failed: {out.stderr.strip()}")
    return json.loads(out.stdout)


def parse_capture_date(probe: dict) -> str | None:
    """Embedded capture date, never file mtime (specs/03-roadmap.md).

    com.apple.quicktime.creationdate carries local time + offset and is
    preferred; creation_time is UTC. Missing -> None: the Inbox asks.
    """
    tags = probe.get("format", {}).get("tags", {})
    for key in ("com.apple.quicktime.creationdate", "creation_time"):
        raw = tags.get(key)
        if raw:
            dt = datetime.fromisoformat(raw.strip().replace("Z", "+00:00"))
            return dt.isoformat(timespec="seconds")
    return None


def local_day(iso: str | None) -> str | None:
    """The day something was filmed, as the person filming saw it: in the
    date's own time zone when the camera recorded one, otherwise (UTC) in
    this Mac's time zone. "2026-01-25T03:41:46+00:00" -> "2026-01-24" here."""
    if not iso:
        return None
    try:
        dt = datetime.fromisoformat(iso.replace("Z", "+00:00"))
    except ValueError:
        return iso[:10]
    if dt.tzinfo is not None and dt.utcoffset().total_seconds() == 0:
        dt = dt.astimezone()
    return dt.date().isoformat()


def probe_facts(probe: dict) -> dict:
    fmt = probe.get("format", {})
    video = next((s for s in probe.get("streams", [])
                  if s.get("codec_type") == "video"), None)
    if video is None:
        raise RuntimeError("no video stream")
    num, _, den = video.get("r_frame_rate", "0/1").partition("/")
    fps = round(int(num) / int(den or 1), 3) if den and int(den) else None
    tc = fmt.get("tags", {}).get("timecode")
    if tc is None:
        tc = next((s.get("tags", {}).get("timecode")
                   for s in probe.get("streams", [])
                   if s.get("tags", {}).get("timecode")), None)
    return {
        "duration_s": float(fmt["duration"]),
        "fps": fps,
        "codec": video.get("codec_name"),
        "width": video.get("width"),
        "height": video.get("height"),
        "start_tc": tc,
    }


def thumbnail_time(duration_s: float | None) -> float:
    if not duration_s:
        return 0.0
    return round(min(5.0, duration_s / 3), 2)


def make_thumbnail(path: Path, t: float, dest: Path, width: int = 480) -> None:
    """A small JPEG for grids and cards. Scaled to full range first: ffmpeg's
    JPEG encoder refuses limited-range video (most phone footage) otherwise."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(".tmp.jpg")
    out = subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-ss", str(t), "-i", str(path),
         "-frames:v", "1",
         "-vf", f"scale={width}:-2:out_range=full,format=yuvj420p",
         "-q:v", "5", str(tmp)],
        capture_output=True, text=True)
    if out.returncode != 0 or not tmp.exists():
        raise RuntimeError(f"thumbnail failed at t={t}: {out.stderr.strip()[-300:]}")
    tmp.replace(dest)


# Hover-scrub strips: STRIP_FRAMES small frames from across the clip, side by
# side in one JPEG. The app shows one at a time as the mouse moves over a
# card, so scrubbing never decodes video or touches the footage drive.
STRIP_FRAMES = 20
STRIP_W, STRIP_H = 256, 144


def strip_times(duration_s: float | None, n: int = STRIP_FRAMES) -> list[float]:
    """The middle of each of n equal slices of the clip."""
    d = duration_s or 0.0
    return [round(d * (i + 0.5) / n, 3) for i in range(n)]


def make_strip(path: Path, duration_s: float | None, dest: Path) -> None:
    """One short ffmpeg run per frame, then one to lay them side by side.

    Each run seeks to the stored whole frame (keyframe) at or before its time
    and decodes only keyframes (-skip_frame nokey), so it never decodes the
    in-between frames that depend on them: about a tenth of a second of
    processor time per frame, even for 4K HEVC, against ~0.9s when decoding
    forward to the exact time. (One ffmpeg run with
    every frame as an input was ~10x the processor time: it keeps decoding
    every input until the whole picture is done.) Each frame is cropped to
    fill 16:9, like the thumbnails."""
    import tempfile
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(".tmp.jpg")
    times = strip_times(duration_s)
    cell = (f"scale={STRIP_W}:{STRIP_H}:force_original_aspect_ratio=increase:out_range=full,"
            f"crop={STRIP_W}:{STRIP_H},setsar=1,format=yuvj420p")
    with tempfile.TemporaryDirectory(prefix="distaph-strip-") as work:
        for i, t in enumerate(times):
            frame = Path(f"{work}/f{i:02d}.jpg")
            # Keyframes only first; a clip whose only keyframe lies before t
            # (rare: some cameras store one per clip) gives no frame that way,
            # so that frame is decoded the ordinary way instead.
            for fast in (True, False):
                out = subprocess.run(
                    ["ffmpeg", "-v", "error", "-y", "-threads", "1"]
                    + (["-skip_frame", "nokey", "-noaccurate_seek"] if fast else [])
                    + ["-ss", str(t), "-i", str(path), "-frames:v", "1", "-vf", cell,
                       "-q:v", "2", str(frame)],
                    capture_output=True, text=True)
                if out.returncode != 0 or frame.exists():
                    break
            if out.returncode != 0 or not frame.exists():
                raise RuntimeError(f"scrub strip failed at t={t}: {out.stderr.strip()[-300:]}")
        out = subprocess.run(
            ["ffmpeg", "-v", "error", "-y", "-i", f"{work}/f%02d.jpg",
             "-vf", f"tile={len(times)}x1", "-frames:v", "1", "-q:v", "6", str(tmp)],
            capture_output=True, text=True)
    if out.returncode != 0 or not tmp.exists():
        raise RuntimeError(f"scrub strip failed: {out.stderr.strip()[-300:]}")
    tmp.replace(dest)


SIGNATURE_POINTS = (0.1, 0.3, 0.5, 0.7, 0.9)


def frame_dhash(path: Path, t: float) -> int:
    """64-bit difference hash of one frame: shrink to 9x8 grey, compare each
    pixel with its right-hand neighbor. Survives re-encoding and resizing."""
    out = subprocess.run(
        ["ffmpeg", "-v", "error", "-ss", str(t), "-i", str(path),
         "-frames:v", "1", "-vf", "scale=9:8:flags=area,format=gray",
         "-f", "rawvideo", "-"],
        capture_output=True)
    px = out.stdout
    if out.returncode != 0 or len(px) < 72:
        raise RuntimeError(f"frame hash failed at t={t}: "
                           f"{out.stderr.decode(errors='replace').strip()[-200:]}")
    bits = 0
    for row in range(8):
        for col in range(8):
            bits = (bits << 1) | (px[row * 9 + col] > px[row * 9 + col + 1])
    return bits


def signature(path: Path, duration_s: float) -> str:
    """Frame hashes at fixed fractions of the clip, as 'hex,hex,...'."""
    return ",".join(f"{frame_dhash(path, round(duration_s * f, 2)):016x}"
                    for f in SIGNATURE_POINTS)


def signature_distance(a: str, b: str) -> float:
    """Mean number of differing bits per frame (0 = same frames, 64 = opposite)."""
    ha, hb = a.split(","), b.split(",")
    diffs = [bin(int(x, 16) ^ int(y, 16)).count("1") for x, y in zip(ha, hb)]
    return sum(diffs) / len(diffs)


DATE_PATTERNS = [
    # 2019-05-03, 2019_05_03, 2019.05.03, 20190503
    (re.compile(r"(?<!\d)(20\d\d|19\d\d)[-_.]?(0[1-9]|1[0-2])[-_.]?(0[1-9]|[12]\d|3[01])(?!\d)"),
     ("y", "m", "d")),
    # 08172025 (DoubleTake and similar: MMDDYYYY)
    (re.compile(r"(?<!\d)(0[1-9]|1[0-2])(0[1-9]|[12]\d|3[01])(20\d\d)(?!\d)"),
     ("m", "d", "y")),
]


def dates_in_text(text: str) -> list[str]:
    """Calendar dates written in a file or folder name, as YYYY-MM-DD."""
    found = []
    for rx, order in DATE_PATTERNS:
        for m in rx.finditer(text):
            parts = dict(zip(order, m.groups()))
            try:
                d = datetime(int(parts["y"]), int(parts["m"]), int(parts["d"]),
                             tzinfo=timezone.utc)
            except ValueError:
                continue
            iso = d.date().isoformat()
            if iso not in found:
                found.append(iso)
    return found
