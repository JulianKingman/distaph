"""Clips whose sound runs on after the picture ends: the file's length is the
longer of the two, and frame grabs past the last picture frame used to come
back empty (thumbnails, scrub strips, duplicate checks)."""

import subprocess
import sys

from conftest import SCRIPTS, run_script

sys.path.insert(0, str(SCRIPTS))
from engine import media  # noqa: E402


def make_short_picture_clip(path, picture_s, sound_s, rate=24):
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y",
         "-f", "lavfi", "-i", f"testsrc=duration={picture_s}:size=320x240:rate={rate}",
         "-f", "lavfi", "-i", f"sine=frequency=440:duration={sound_s}",
         "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", str(path)],
        check=True, capture_output=True)


def test_last_frame_time_is_the_picture_not_the_sound(tmp_path):
    clip = tmp_path / "a.mov"
    make_short_picture_clip(clip, picture_s=1.0, sound_s=1.6)
    duration = media.probe_facts(media.ffprobe(clip))["duration_s"]
    assert duration > 1.5  # the file is as long as its sound
    assert media.last_frame_time(clip, duration) == 0.958  # 24th frame at 24 fps


def test_strip_and_signature_work_when_sound_outlasts_picture(tmp_path):
    clip = tmp_path / "a.mov"
    make_short_picture_clip(clip, picture_s=1.0, sound_s=1.6)
    duration = media.probe_facts(media.ffprobe(clip))["duration_s"]
    media.make_strip(clip, duration, tmp_path / "a.strip.jpg")
    assert (tmp_path / "a.strip.jpg").exists()
    assert len(media.signature(clip, duration).split(",")) == 5


def test_thumbs_script_handles_a_clip_shorter_than_a_second(env):
    make_short_picture_clip(env.footage / "blink.mov", picture_s=0.5, sound_s=0.6, rate=60)
    run_script("scan", env)
    run_script("thumbs", env)  # fails the test if it reports an error
