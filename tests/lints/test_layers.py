"""AST architecture lints: 4-layer import direction and core LOC cap."""

from __future__ import annotations

import ast
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
SRC_ROOT = REPO_ROOT / "src" / "sourdough"

LAYER_ORDER = {"core": 1, "domain": 2, "features": 3, "surfaces": 4}
CORE_MAX_LOC = 450


def _module_layer(rel: Path) -> tuple[str | None, str | None]:
    parts = rel.parts
    if not parts:
        return (None, None)
    top = parts[0]
    if top not in LAYER_ORDER:
        return (None, None)
    if top == "features" and len(parts) >= 2:
        return ("features", parts[1])
    return (top, None)


def _iter_imported_modules(tree: ast.AST) -> list[str]:
    mods: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                mods.append(alias.name)
        elif isinstance(node, ast.ImportFrom) and node.module:
            mods.append(node.module)
    return mods


def test_four_layer_import_direction() -> None:
    violations: list[str] = []
    for path in sorted(SRC_ROOT.rglob("*.py")):
        rel = path.relative_to(SRC_ROOT)
        src_layer, src_feature = _module_layer(rel)
        if src_layer is None:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for mod in _iter_imported_modules(tree):
            if not mod.startswith("sourdough."):
                continue
            mod_parts = mod.split(".")[1:]
            if not mod_parts or mod_parts[0] not in LAYER_ORDER:
                continue
            dst_layer = mod_parts[0]
            if LAYER_ORDER[dst_layer] > LAYER_ORDER[src_layer]:
                violations.append(f"{rel} ({src_layer}) illegally imports {mod} ({dst_layer})")
            if src_layer == "features" and dst_layer == "features" and len(mod_parts) >= 2:
                dst_feature = mod_parts[1]
                if src_feature and dst_feature != src_feature:
                    violations.append(
                        f"{rel} (features/{src_feature}) illegally imports sibling feature {mod}"
                    )
    assert not violations, "Layer violations:\n" + "\n".join(violations)


def test_core_module_legibility_cap() -> None:
    too_long: list[str] = []
    for path in sorted((SRC_ROOT / "core").glob("*.py")):
        text = path.read_text(encoding="utf-8")
        if "# lint: allow-long" in text:
            continue
        lines = text.splitlines()
        if len(lines) > CORE_MAX_LOC:
            too_long.append(f"{path.name}: {len(lines)} lines > {CORE_MAX_LOC}")
    assert not too_long, "Core modules exceed LOC cap:\n" + "\n".join(too_long)
