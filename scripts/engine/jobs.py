"""Long jobs (processing, scans, model downloads) run as their own processes,
detached from the app, with JSON Lines logs in <library>/.distaph/jobs.

They survive the app closing; a reopened app finds them by their pid file.
Only one job that writes the library runs at a time.
"""

import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

from common import APP_ROOT, state_dir

SCRIPTS = APP_ROOT / "scripts"
WRITERS = {"process", "scan"}


def jobs_dir(cfg) -> Path:
    d = state_dir(cfg) / "jobs"
    d.mkdir(exist_ok=True)
    return d


def pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def child_env(cfg) -> dict:
    env = dict(os.environ)
    env["DISTAPH_LIBRARY"] = cfg["_root"]
    env["PYTHONUNBUFFERED"] = "1"
    return env


def running(cfg) -> list[dict]:
    out = []
    for pid_file in sorted(jobs_dir(cfg).glob("*.pid")):
        try:
            meta = json.loads(pid_file.read_text())
        except ValueError:
            pid_file.unlink(missing_ok=True)
            continue
        if pid_alive(meta["pid"]):
            out.append(meta)
        else:
            pid_file.unlink(missing_ok=True)
    return out


def start(cfg, name: str, args: list[str], *, kind: str | None = None) -> dict:
    """Start scripts/<name> with args; returns the job's description."""
    kind = kind or name
    busy = [j for j in running(cfg) if j["kind"] in WRITERS]
    if kind in WRITERS and busy:
        raise RuntimeError(f"{busy[0]['kind']} is already running")
    d = jobs_dir(cfg)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    log = d / f"{kind}-{stamp}.jsonl"
    with open(log, "w") as out:
        proc = subprocess.Popen(
            [str(SCRIPTS / name), *args], stdout=out, stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL, env=child_env(cfg), start_new_session=True)
    # Collect its exit as soon as it ends. Until someone does, macOS keeps the
    # dead process listed, and pid_alive() would call the job still running.
    threading.Thread(target=proc.wait, daemon=True).start()
    meta = {"kind": kind, "pid": proc.pid, "log": str(log), "started": stamp}
    (d / f"{kind}.pid").write_text(json.dumps(meta))
    return meta


def read_log(path: str, offset: int = 0) -> dict:
    """Events written since `offset` (bytes), and the new offset."""
    events = []
    try:
        with open(path, "rb") as f:
            f.seek(offset)
            data = f.read()
    except OSError:
        return {"events": [], "offset": offset}
    end = data.rfind(b"\n") + 1  # only whole lines
    for line in data[:end].decode(errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            events.append(json.loads(line))
        except ValueError:
            events.append({"event": "text", "text": line})
    return {"events": events, "offset": offset + end}


def summarize(path: str, running_logs: set[str] = frozenset()) -> dict:
    """One run, read from its log: when, how it ended, and each step's result.

    `result` is "running", "finished", "finished with problems" or "stopped"
    (it ended without a final word: stopped, or the Mac went to sleep for
    good). Older logs have no times on their events; for those `ended` is
    when the log was last written to."""
    log = Path(path)
    events = read_log(path)["events"]
    kind, stamp = log.stem.split("-", 1)
    started = next((e["at"] for e in events if "at" in e), None)
    if started is None:
        started = time.mktime(time.strptime(stamp, "%Y%m%d-%H%M%S"))
    done = next((e for e in events if e.get("event") == "done"), None)
    steps = [{"step": e.get("stage"), "ok": e.get("ok", True), "summary": e.get("summary"),
              "problems": e.get("problems", [])}
             for e in events if e.get("event") == "stage_done"]
    problems = [p for e in events if e.get("event") in ("stage_done", "done")
                for p in e.get("problems", [])]
    if str(log) in running_logs:
        result, ended = "running", None
    else:
        ended = done.get("at") if done else None
        if ended is None:
            ended = log.stat().st_mtime
        result = ("stopped" if done is None
                  else "finished" if done.get("ok", True) else "finished with problems")
    return {"kind": kind, "log": str(log), "started": started, "ended": ended,
            "result": result, "steps": steps,
            "problems": list(dict.fromkeys(problems))}


def history(cfg, limit: int = 30) -> list[dict]:
    """Processing runs and footage scans, newest first."""
    logs = [*jobs_dir(cfg).glob("process-*.jsonl"), *jobs_dir(cfg).glob("scan-*.jsonl")]
    logs.sort(key=lambda p: p.stem.split("-", 1)[1], reverse=True)
    now = {j["log"] for j in running(cfg)}
    return [summarize(str(p), now) for p in logs[:limit]]


def latest_log(cfg, kind: str) -> str | None:
    logs = sorted(jobs_dir(cfg).glob(f"{kind}-*.jsonl"))
    return str(logs[-1]) if logs else None


def stop(cfg, kind: str) -> bool:
    for j in running(cfg):
        if j["kind"] == kind:
            try:
                os.killpg(j["pid"], 15)
            except ProcessLookupError:
                pass
            return True
    return False
