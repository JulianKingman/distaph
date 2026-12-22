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


def last_frame_time(path: Path, duration_s: float | None) -> float:
    """When the last picture frame starts, in seconds.

    A clip's stored length is the file's, which is the longer of its picture
    and its sound; phone clips often carry sound for up to a second after the
    last picture. A frame asked for past this time doesn't exist (ffmpeg
    quietly gives nothing), so every frame grab is held to it.

    Reads only the stored frame times (packets) near the end, no decoding:
    under a second even for an 8 GB file. If the picture ends before that
    stretch, the whole file is read."""
    def frame_starts(interval: list[str]) -> list[float]:
        out = subprocess.run(
            ["ffprobe", "-v", "error", "-select_streams", "v:0", *interval,
             "-show_entries", "packet=pts_time", "-of", "csv=p=0", str(path)],
            capture_output=True, text=True)
        if out.returncode != 0:
            raise RuntimeError(f"couldn't read frame times: {out.stderr.strip()[-300:]}")
        return [float(x) for x in re.findall(r"^\s*([0-9.]+)", out.stdout, re.M)]

    starts = frame_starts(["-read_intervals", f"{max(0.0, (duration_s or 0) - 5):.3f}%"])
    if not starts:
        starts = frame_starts([])
    if not starts:
        raise RuntimeError("the file has no picture frames")
    # Rounded down, so ffmpeg asked for this moment still lands on the frame.
    return int(max(starts) * 1000) / 1000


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
        raise RuntimeError(f"thumbnail failed at t={t}: {no_frame_reason(out.stderr)}")
    tmp.replace(dest)


# Hover-scrub strips: STRIP_FRAMES small frames from across the clip, side by
# side in one JPEG. The app shows one at a time as the mouse moves over a
# card, so scrubbing never decodes video or touches the footage drive.
STRIP_FRAMES = 20
STRIP_W, STRIP_H = 256, 144


def strip_times(duration_s: float | None, last_frame: float,
                n: int = STRIP_FRAMES) -> list[float]:
    """The middle of each of n equal slices of the clip, none later than the
    last picture frame."""
    d = duration_s or 0.0
    return [min(round(d * (i + 0.5) / n, 3), last_frame) for i in range(n)]


def no_frame_reason(stderr: str) -> str:
    """ffmpeg exits cleanly when there's no frame at the moment asked for."""
    return stderr.strip()[-300:] or "ffmpeg gave no frame"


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
    times = strip_times(duration_s, last_frame_time(path, duration_s))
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
                raise RuntimeError(f"scrub strip failed at t={t}: {no_frame_reason(out.stderr)}")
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
                           f"{no_frame_reason(out.stderr.decode(errors='replace'))}")
    bits = 0
    for row in range(8):
        for col in range(8):
            bits = (bits << 1) | (px[row * 9 + col] > px[row * 9 + col + 1])
    return bits


def signature(path: Path, duration_s: float) -> str:
    """Frame hashes at fixed fractions of the clip, as 'hex,hex,...'. A point
    past the last picture frame (sound runs on after the picture) takes the
    last frame instead."""
    last = last_frame_time(path, duration_s)
    return ",".join(f"{frame_dhash(path, min(round(duration_s * f, 2), last)):016x}"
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


# ------------------------------------------------- looking and listening
# For AI assistants (specs/11-mcp-server.md): a frame, a grid of frames, and
# how loud a clip is through time. Pictures are kept small so they don't
# fill an assistant's memory.

LOOK_WIDTH = 640
GRID_CELL_WIDTH = 320
GRID_COLUMNS = 4


def frame_jpeg(path: Path, t: float, width: int = LOOK_WIDTH) -> bytes:
    """One frame at exactly t seconds, as JPEG bytes."""
    out = subprocess.run(
        ["ffmpeg", "-v", "error", "-ss", str(t), "-i", str(path), "-frames:v", "1",
         "-vf", f"scale={width}:-2:out_range=full,format=yuvj420p",
         "-q:v", "4", "-f", "image2pipe", "-vcodec", "mjpeg", "-"],
        capture_output=True)
    if out.returncode != 0 or not out.stdout:
        raise RuntimeError(f"couldn't read a frame at {t:g}s: "
                           f"{out.stderr.decode(errors='replace').strip()[-300:] or 'no picture there'}")
    return out.stdout


def grid_times(start: float, end: float, n: int) -> list[float]:
    """The middle of each of n equal slices of start..end."""
    span = end - start
    return [round(start + span * (i + 0.5) / n, 3) for i in range(n)]


def frame_grid_jpeg(path: Path, times: list[float]) -> bytes:
    """Frames at the given times laid out left to right, top to bottom, in
    rows of GRID_COLUMNS, as one JPEG."""
    import tempfile
    cols = min(GRID_COLUMNS, len(times))
    rows = -(-len(times) // cols)
    with tempfile.TemporaryDirectory(prefix="distaph-grid-") as work:
        for i, t in enumerate(times):
            Path(f"{work}/f{i:02d}.jpg").write_bytes(frame_jpeg(path, t, GRID_CELL_WIDTH))
        out = subprocess.run(
            ["ffmpeg", "-v", "error", "-i", f"{work}/f%02d.jpg",
             "-vf", f"tile={cols}x{rows}:padding=4:color=black", "-frames:v", "1",
             "-q:v", "4", "-f", "image2pipe", "-vcodec", "mjpeg", "-"],
            capture_output=True)
    if out.returncode != 0 or not out.stdout:
        raise RuntimeError(f"couldn't lay out the frames: "
                           f"{out.stderr.decode(errors='replace').strip()[-300:]}")
    return out.stdout


SILENCE_DB = -35.0      # quieter than this counts as quiet
SILENCE_MIN_S = 0.4     # for at least this long
MAX_LEVELS = 600        # loudness readings per answer, at most

_LEVEL_RE = re.compile(r"pts_time:([\d.]+)\s*\nlavfi\.astats\.Overall\.RMS_level=(\S+)")
_SILENCE_START_RE = re.compile(r"silence_start: (-?[\d.]+)")
_SILENCE_END_RE = re.compile(r"silence_end: ([\d.]+)")


def sound_levels(path: Path, start: float, end: float, step: float) -> dict:
    """How loud start..end is, one reading (average loudness, in dB below
    full scale) every `step` seconds, and the quiet stretches in it. One
    ffmpeg run; times are seconds into the clip."""
    rate = 8000
    af = (f"aresample={rate},silencedetect=noise={SILENCE_DB}dB:d={SILENCE_MIN_S},"
          f"asetnsamples=n={max(1, round(step * rate))}:p=0,"
          "astats=metadata=1:reset=1:measure_overall=RMS_level:measure_perchannel=none,"
          "ametadata=print:key=lavfi.astats.Overall.RMS_level:file=-")
    out = subprocess.run(
        ["ffmpeg", "-v", "info", "-nostats", "-ss", str(start), "-t", str(end - start),
         "-i", str(path), "-vn", "-af", af, "-f", "null", "-"],
        capture_output=True, text=True)
    if out.returncode != 0:
        raise RuntimeError(f"couldn't measure the sound: {out.stderr.strip()[-300:]}")
    if "Output file does not contain any stream" in out.stderr or "matches no streams" in out.stderr:
        raise RuntimeError("this clip has no sound")
    levels = []
    for t, db in _LEVEL_RE.findall(out.stdout):
        value = float(db) if db not in ("-inf", "inf", "nan") else None
        levels.append({"t": round(start + float(t), 2),
                       "db": round(max(value, -90.0), 1) if value is not None else -90.0})
    quiet = []
    starts = [float(s) for s in _SILENCE_START_RE.findall(out.stderr)]
    ends = [float(e) for e in _SILENCE_END_RE.findall(out.stderr)]
    for i, s in enumerate(starts):
        e = ends[i] if i < len(ends) else end - start  # quiet to the end
        quiet.append({"from": round(start + max(s, 0.0), 2), "to": round(start + e, 2)})
    return {"from": start, "to": end, "step_s": step, "quiet_below_db": SILENCE_DB,
            "levels": levels, "quiet": quiet}
