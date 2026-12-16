"""Hermetic stand-in for mlx_vlm, injected via PYTHONPATH in tests.

Frame captions encode the frame filename stem (the keyframe time), so tests
can assert time->caption alignment. Text-only prompts (num images 0) return a
fixed summary sentence.
"""

import os
from pathlib import Path
from types import SimpleNamespace


def load(repo):
    model = SimpleNamespace(config={"stub": True, "repo": repo})
    processor = SimpleNamespace()
    return model, processor


JUNK = "<|im_start|>\n addCriterion\n"  # real Qwen2.5-VL/mlx-vlm leakage shape


def generate(model, processor, prompt, image=None, **kwargs):
    if image:
        stem = Path(image[0]).stem
        junk_stems = os.environ.get("STUB_VLM_JUNK_STEMS", "").split(",")
        if stem in junk_stems:  # simulate the junk-only collapse on this frame
            return SimpleNamespace(text=" addCriterion")
        return SimpleNamespace(text=f"{JUNK}Stub caption of frame {stem}.")
    if "PROJECTS (slug" in prompt:
        return SimpleNamespace(text=JUNK + suggest_answer(prompt))
    if "short labels for one clip" in prompt:
        return SimpleNamespace(text=JUNK + summary_answer(prompt))
    return SimpleNamespace(text=f"{JUNK}A stub visual summary of the whole clip.")


def suggest_answer(prompt):
    """Project suggestion: the first listed project whose slug appears in the
    folder line, else the first project, else a new project."""
    import json
    import re
    slugs = re.findall(r"^- (\S+) — ", prompt.split("A SHOOT")[0], re.M)
    folder = re.search(r"^Folder: (.*)$", prompt, re.M).group(1)
    if not slugs:
        return json.dumps({"projects": [], "new_project": {
            "name": "Stub Project", "parent": None, "reason": "nothing fits"}})
    pick = next((s for s in slugs if s.split("/")[-1] in folder), slugs[0])
    picks = [{"slug": pick, "reason": f"stub picked {pick}"}]
    if os.environ.get("STUB_VLM_REPEAT_PROJECT"):  # real models sometimes do this
        picks *= 2
    return json.dumps({"projects": picks, "new_project": None})


def summary_answer(prompt):
    """Clip summary: echoes the start of the transcript, so tests can tell
    a remade summary from an old one. STUB_VLM_SUMMARY_NO_TITLE leaves the
    title out, like a model that ignored the instructions."""
    import json
    import re
    said = re.search(r"transcript[^)]*\):\n(.*?)\n\nWhat is SEEN", prompt, re.S).group(1)
    seen = re.search(r"frames, in order\):\n(.*?)\n\nAnswer", prompt, re.S).group(1)
    talks = said != "(nobody talks)"
    return json.dumps({
        "about": "" if os.environ.get("STUB_VLM_SUMMARY_NO_TITLE") else "Stub title",
        "said": f"Talks about {said[:30]}" if talks else "",
        "shows": "Stub shows" if seen != "(not described yet)" else ""})
