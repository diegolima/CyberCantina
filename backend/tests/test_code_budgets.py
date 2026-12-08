"""Unit tests for scripts/check_code_budgets.py."""

from __future__ import annotations

import ast
import importlib.util
import json
from pathlib import Path
import sys
from types import ModuleType


def _load_budget_module() -> ModuleType:
    repo_root = Path(__file__).resolve().parents[2]
    script_path = repo_root / "scripts" / "check_code_budgets.py"
    spec = importlib.util.spec_from_file_location("check_code_budgets", script_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["check_code_budgets"] = mod
    spec.loader.exec_module(mod)
    return mod


def _write_lines(path: Path, lines: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _make_mini_repo(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    (root / "backend" / "app").mkdir(parents=True)
    (root / "backend" / "tests").mkdir(parents=True)
    (root / "frontend" / "src" / "styles").mkdir(parents=True)
    (root / "scripts").mkdir(parents=True)
    return root


def _write_baseline(
    root: Path,
    *,
    exempt: dict[str, str] | None = None,
    files: dict[str, int] | None = None,
    py_fns: dict[str, int] | None = None,
) -> Path:
    baseline_path = root / "scripts" / "code_budget_baseline.json"
    payload = {
        "caps": {"file_loc": 800, "python_function_loc": 150, "css_file_loc": 1200},
        "exempt_files": exempt or {},
        "files": files or {},
        "python_functions": py_fns or {},
    }
    baseline_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return baseline_path


def test_check_code_budgets_self_compliance() -> None:
    repo_root = Path(__file__).resolve().parents[2]
    script_path = repo_root / "scripts" / "check_code_budgets.py"
    text = script_path.read_text(encoding="utf-8")
    assert len(text.splitlines()) <= 800
    tree = ast.parse(text)
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            start = node.decorator_list[0].lineno if node.decorator_list else node.lineno
            span = (node.end_lineno or node.lineno) - start + 1
            assert span <= 150, f"{node.name} is {span} LOC (> 150)"


def test_file_function_and_css_caps_and_exclusions(tmp_path: Path) -> None:
    mod = _load_budget_module()
    root = _make_mini_repo(tmp_path)
    baseline = _write_baseline(root)

    # Compliant files & auto-excluded test files (> 800 LOC ignored in tests)
    _write_lines(root / "backend" / "tests" / "test_big.py", ["x = 1"] * 950)
    _write_lines(root / "frontend" / "src" / "__tests__" / "big.test.tsx", ["export const x = 1;"] * 950)
    _write_lines(root / "frontend" / "src" / "test" / "setup.ts", ["export const s = 1;"] * 950)
    _write_lines(root / "frontend" / "src" / "comp.test.ts", ["export const c = 1;"] * 950)
    # 300-LOC TSX component is valid (no strict function-LOC cap on .tsx)
    _write_lines(root / "frontend" / "src" / "App.tsx", ["export function App() { return null; }"] + ["// pad"] * 299)
    _write_lines(root / "frontend" / "src" / "styles.css", ["body {}"] * 1200)
    assert mod.main(["--repo-root", str(root), "--baseline", str(baseline), "--check"]) == 0

    # Root styles.css > 1200 triggers failure
    _write_lines(root / "frontend" / "src" / "styles.css", ["body {}"] * 1201)
    assert mod.main(["--repo-root", str(root), "--baseline", str(baseline), "--check"]) == 1
    _write_lines(root / "frontend" / "src" / "styles.css", ["body {}"] * 100)

    # Decorator lines count toward 150-LOC Python function cap (145 body + 6 decorator lines = 151)
    decorated = ["@dec("] + ["    arg=1,"] * 4 + [")"] + ["def fn():"] + ["    pass"] * 144
    _write_lines(root / "backend" / "app" / "mod.py", decorated)
    assert mod.main(["--repo-root", str(root), "--baseline", str(baseline), "--check"]) == 1

    # Nested function > 150 LOC inside outer function > 150 LOC uses <locals> key
    nested = ["def outer():", "    def inner():"] + ["        x = 1"] * 155 + ["    return inner"]
    _write_lines(root / "backend" / "app" / "mod.py", nested)
    assert mod.main(["--repo-root", str(root), "--baseline", str(baseline), "--write-baseline"]) == 0
    written = json.loads(baseline.read_text(encoding="utf-8"))
    assert "backend/app/mod.py::outer" in written["python_functions"]
    assert "backend/app/mod.py::outer.<locals>.inner" in written["python_functions"]


def test_exempt_files_skip_both_file_and_function_checks_and_detect_missing(tmp_path: Path) -> None:
    mod = _load_budget_module()
    root = _make_mini_repo(tmp_path)
    exempt_rel = "backend/app/prompts/defaults.py"
    _write_lines(
        root / exempt_rel,
        ["def huge_catalog():"] + ["    x = 1"] * 900,
    )
    baseline = _write_baseline(root, exempt={exempt_rel: "Catalog"})
    assert mod.main(["--repo-root", str(root), "--baseline", str(baseline), "--check"]) == 0

    (root / exempt_rel).unlink()
    assert mod.main(["--repo-root", str(root), "--baseline", str(baseline), "--check"]) == 1


def test_ratchet_regrowth_strict_mode_and_refusal_on_violation(tmp_path: Path) -> None:
    mod = _load_budget_module()
    root = _make_mini_repo(tmp_path)
    big_py = root / "backend" / "app" / "legacy.py"
    _write_lines(big_py, ["def big():"] + ["    pass"] * 179)  # 180 LOC
    baseline = _write_baseline(
        root,
        py_fns={"backend/app/legacy.py::big": 180},
    )

    # Regrowth past 180 fails --check and refuses --ratchet
    _write_lines(big_py, ["def big():"] + ["    pass"] * 180)  # 181 LOC
    assert mod.main(["--repo-root", str(root), "--baseline", str(baseline), "--check"]) == 1
    assert mod.main(["--repo-root", str(root), "--baseline", str(baseline), "--ratchet"]) == 1
    assert json.loads(baseline.read_text(encoding="utf-8"))["python_functions"] == {
        "backend/app/legacy.py::big": 180
    }

    # Shrinking from 180 -> 165 passes --check and --check-clean-caps, fails --strict-ratchet, tightens via --ratchet
    _write_lines(big_py, ["def big():"] + ["    pass"] * 164)  # 165 LOC
    assert mod.main(["--repo-root", str(root), "--baseline", str(baseline), "--check"]) == 0
    assert mod.main(["--repo-root", str(root), "--baseline", str(baseline), "--check-clean-caps"]) == 0
    assert mod.main(["--repo-root", str(root), "--baseline", str(baseline), "--strict-ratchet"]) == 1
    assert mod.main(["--repo-root", str(root), "--baseline", str(baseline), "--ratchet"]) == 0
    assert json.loads(baseline.read_text(encoding="utf-8"))["python_functions"] == {
        "backend/app/legacy.py::big": 165
    }
    assert mod.main(["--repo-root", str(root), "--baseline", str(baseline), "--strict-ratchet"]) == 0

    # Shrinking to <= 150 fails --check-clean-caps until --ratchet removes it
    _write_lines(big_py, ["def big():"] + ["    pass"] * 120)
    assert mod.main(["--repo-root", str(root), "--baseline", str(baseline), "--check"]) == 0
    assert mod.main(["--repo-root", str(root), "--baseline", str(baseline), "--check-clean-caps"]) == 1
    assert mod.main(["--repo-root", str(root), "--baseline", str(baseline), "--ratchet"]) == 0
    assert json.loads(baseline.read_text(encoding="utf-8"))["python_functions"] == {}
    assert mod.main(["--repo-root", str(root), "--baseline", str(baseline), "--check-clean-caps"]) == 0

    # Deleted baseline file fails --check-clean-caps
    _write_lines(root / "backend" / "app" / "temp_big.py", ["x = 1"] * 810)
    baseline_del = _write_baseline(root, files={"backend/app/temp_big.py": 810})
    (root / "backend" / "app" / "temp_big.py").unlink()
    assert mod.main(["--repo-root", str(root), "--baseline", str(baseline_del), "--check"]) == 0
    assert mod.main(["--repo-root", str(root), "--baseline", str(baseline_del), "--check-clean-caps"]) == 1


def test_missing_malformed_tampered_caps_and_path_traversal_fail(tmp_path: Path) -> None:
    mod = _load_budget_module()
    root = _make_mini_repo(tmp_path)
    missing_baseline = root / "scripts" / "does_not_exist.json"

    # Missing baseline must fail --check, --strict-ratchet, and --ratchet
    assert mod.main(["--repo-root", str(root), "--baseline", str(missing_baseline), "--check"]) == 1
    assert mod.main(["--repo-root", str(root), "--baseline", str(missing_baseline), "--strict-ratchet"]) == 1
    assert mod.main(["--repo-root", str(root), "--baseline", str(missing_baseline), "--ratchet"]) == 1

    # Malformed JSON baseline returns exit 1 cleanly
    bad_json = root / "scripts" / "bad.json"
    bad_json.write_text("{not valid json", encoding="utf-8")
    assert mod.main(["--repo-root", str(root), "--baseline", str(bad_json), "--check"]) == 1

    # Path traversal in exempt_files must fail
    outside = tmp_path / "outside.py"
    outside.write_text("x = 1\n", encoding="utf-8")
    for evil_rel in ("../outside.py", "/etc/hosts"):
        trav_baseline = _write_baseline(root, exempt={evil_rel: "escape"})
        assert mod.main(["--repo-root", str(root), "--baseline", str(trav_baseline), "--check"]) == 1
        assert mod.main(["--repo-root", str(root), "--baseline", str(trav_baseline), "--write-baseline"]) == 1

    # Tampered caps in baseline JSON must be rejected
    tampered = root / "scripts" / "tampered.json"
    tampered.write_text(
        json.dumps(
            {
                "caps": {"file_loc": 5000, "python_function_loc": 150, "css_file_loc": 1200},
                "exempt_files": {},
                "files": {},
                "python_functions": {},
            }
        ),
        encoding="utf-8",
    )
    assert mod.main(["--repo-root", str(root), "--baseline", str(tampered), "--check"]) == 1
    assert mod.main(["--repo-root", str(root), "--baseline", str(tampered), "--ratchet"]) == 1
