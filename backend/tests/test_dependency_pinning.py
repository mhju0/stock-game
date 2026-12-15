"""Every deploy reinstalls from requirements.txt.

Unpinned, production is whatever resolved on the day it last built: redeploying
an unchanged commit can produce a different application, a rollback does not
roll dependencies back, and any new release lands in production unreviewed.
"""

import re
from importlib.metadata import requires, version
from pathlib import Path

import pytest
from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

BACKEND = Path(__file__).resolve().parent.parent
RUNTIME_REQUIREMENTS = BACKEND / "requirements.txt"
DEV_REQUIREMENTS = BACKEND / "requirements-dev.txt"
CONSTRAINTS = BACKEND / "constraints.txt"


def _requirements(path):
    return [
        line.strip()
        for line in path.read_text().splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    ]


def _pins(path):
    """Requirement lines, without pip options such as the constraints reference."""
    return [line for line in _requirements(path) if not line.startswith("-")]


def _constraints():
    return {
        canonicalize_name(name): pinned
        for name, pinned in (line.split("==") for line in _requirements(CONSTRAINTS))
    }


@pytest.mark.parametrize(
    "path", [RUNTIME_REQUIREMENTS, DEV_REQUIREMENTS, CONSTRAINTS], ids=["runtime", "dev", "constraints"]
)
def test_every_dependency_is_pinned(path):
    unpinned = [line for line in _pins(path) if "==" not in line]
    assert unpinned == []


def test_pins_match_the_installed_environment():
    """A pin nobody validates is a guess. These are the versions the suite runs
    against, so a drifted pin should fail here rather than in production."""
    for line in _pins(RUNTIME_REQUIREMENTS):
        name, pinned = line.split("==")
        distribution = re.sub(r"\[.*\]$", "", name)
        assert version(distribution) == pinned, (
            f"{distribution} is pinned to {pinned} but {version(distribution)} is installed"
        )


def test_the_deploy_install_applies_the_constraints():
    """Render and CI run `pip install -r requirements.txt`; the only pip option
    allowed in that file is the one that applies the transitive pins."""
    options = [line for line in _requirements(RUNTIME_REQUIREMENTS) if line.startswith("-")]
    assert options == ["-c constraints.txt"]
    assert [line for line in _requirements(DEV_REQUIREMENTS) if line.startswith("-")] == []
    assert [line for line in _requirements(CONSTRAINTS) if line.startswith("-")] == []


def test_direct_pins_agree_with_the_constraints():
    constraints = _constraints()
    for line in _pins(RUNTIME_REQUIREMENTS) + _pins(DEV_REQUIREMENTS):
        requirement = Requirement(line)
        assert f"=={constraints.get(canonicalize_name(requirement.name))}" == str(requirement.specifier)


def _installed_closure():
    """Every distribution the direct requirements pull in on this platform."""
    pending = [Requirement(line) for line in _pins(RUNTIME_REQUIREMENTS) + _pins(DEV_REQUIREMENTS)]
    seen, names = set(), set()
    while pending:
        requirement = pending.pop()
        key = (canonicalize_name(requirement.name), frozenset(requirement.extras))
        if key in seen:
            continue
        seen.add(key)
        names.add(key[0])
        for line in requires(requirement.name) or []:
            dependency = Requirement(line)
            extras = requirement.extras or {""}
            if dependency.marker is None or any(dependency.marker.evaluate({"extra": extra}) for extra in extras | {""}):
                pending.append(dependency)
    return names


def test_every_transitive_dependency_is_constrained_and_installed_as_pinned():
    """Unconstrained, a transitive package is whatever resolved on the day of the
    last build. Each one must be in constraints.txt at the version under test."""
    constraints = _constraints()
    closure = _installed_closure()
    assert len(closure) > len(_pins(RUNTIME_REQUIREMENTS))
    unconstrained = sorted(name for name in closure if name not in constraints)
    assert unconstrained == []
    drifted = {
        name: (constraints[name], version(name)) for name in closure if version(name) != constraints[name]
    }
    assert drifted == {}
