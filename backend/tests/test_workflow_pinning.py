"""Workflow actions are referenced by commit, not by a tag that can be moved."""

import re
from pathlib import Path

WORKFLOWS = Path(__file__).resolve().parents[2] / ".github" / "workflows"
USES = re.compile(r"^\s*(?:-\s*)?uses:\s*(\S+)", re.MULTILINE)
PINNED = re.compile(r"^[\w.-]+/[\w./-]+@[0-9a-f]{40}$")


def test_every_action_is_pinned_to_a_commit():
    references = [
        (workflow.name, reference)
        for workflow in sorted(WORKFLOWS.glob("*.yml"))
        for reference in USES.findall(workflow.read_text())
    ]
    assert references, "no workflow actions found"
    unpinned = [item for item in references if not item[1].startswith("./") and not PINNED.match(item[1])]
    assert unpinned == []
