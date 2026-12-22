"""Keeps the layers honest: dependencies only point inwards."""

import ast
from pathlib import Path

import pytest

import cvcue_mcp

ROOT = Path(cvcue_mcp.__file__).parent
# layer -> the layers it may import (besides itself)
ALLOWED = {
    "domain": set(),
    "application": {"domain"},
    "config": {"domain"},
    "infrastructure": {"domain", "application", "config"},
    "presentation": {"domain", "application", "config"},
}
MAY_READ_ENVIRONMENT = {"config", "__main__.py"}
FRAMEWORKS = {"mcp", "httpx", "starlette", "pydantic", "cryptography", "sqlite3", "uvicorn", "itsdangerous"}


def imports(path: Path) -> set[str]:
    """Absolute names of every module a file imports, including lazy imports."""
    package = ("cvcue_mcp", *path.relative_to(ROOT).parent.parts)
    found = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            found |= {a.name for a in node.names}
        elif isinstance(node, ast.ImportFrom):
            base = package[:len(package) - node.level + 1] if node.level else ()
            module = ".".join([*base, *([node.module] if node.module else [])])
            found |= {f"{module}.{a.name}" for a in node.names}
    return found


@pytest.mark.parametrize("layer", ALLOWED)
def test_layer_dependencies_point_inwards(layer: str) -> None:
    files = list((ROOT / layer).rglob("*.py"))
    assert files
    for path in files:
        for name in imports(path):
            parts = name.split(".")
            if parts[0] == "cvcue_mcp":
                assert parts[1] in ALLOWED[layer] | {layer}, f"{path.relative_to(ROOT)} imports {name}"


@pytest.mark.parametrize("layer", ["domain", "application"])
def test_core_is_framework_free(layer: str) -> None:
    for path in (ROOT / layer).rglob("*.py"):
        used = {name.split(".")[0] for name in imports(path)}
        assert not used & FRAMEWORKS, f"{path.relative_to(ROOT)} imports {used & FRAMEWORKS}"
        assert "os" not in used, f"{path.relative_to(ROOT)} reads the environment or file system"


def attributes(path: Path) -> set[str]:
    return {n.attr for n in ast.walk(ast.parse(path.read_text(encoding="utf-8"))) if isinstance(n, ast.Attribute)}


def test_only_the_write_gate_can_change_the_network() -> None:
    """request() sends any method; everything else in the use cases only has get()."""
    users = {p.name for p in (ROOT / "application").rglob("*.py") if "request" in attributes(p)}
    assert users == {"write_gate.py"}


def test_settings_are_read_in_one_place() -> None:
    for path in ROOT.rglob("*.py"):
        if path.relative_to(ROOT).parts[0] not in MAY_READ_ENVIRONMENT:
            assert "environ" not in attributes(path), f"{path.relative_to(ROOT)} reads the environment"
