"""A stage with a big report (hundreds of files) must not jam scripts/process."""

import importlib.machinery
import importlib.util
import sys
import threading

from conftest import SCRIPTS


def load_process():
    loader = importlib.machinery.SourceFileLoader("process_script", str(SCRIPTS / "process"))
    spec = importlib.util.spec_from_loader("process_script", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


def test_big_stage_report_does_not_jam(tmp_path, monkeypatch, capsys):
    proc = load_process()
    stage = tmp_path / "bigstage"
    stage.write_text(
        f"#!{sys.executable}\n"
        "import json, sys\n"
        "print(json.dumps({'progress': {'done': 1, 'total': 1}}), file=sys.stderr, flush=True)\n"
        "print(json.dumps({'files': ['x' * 100] * 5000}))\n")
    stage.chmod(0o755)
    monkeypatch.setattr(proc, "SCRIPTS_DIR", tmp_path)
    monkeypatch.setitem(proc.STAGES, "big", "bigstage")
    monkeypatch.delenv("DISTAPH_CHILD_PYTHON", raising=False)
    result = {}
    t = threading.Thread(target=lambda: result.update(proc.run_stage("big", [])), daemon=True)
    t.start()
    t.join(30)
    assert not t.is_alive(), "process jammed on a big stage report"
    assert len(result["files"]) == 5000 and result["exit"] == 0
