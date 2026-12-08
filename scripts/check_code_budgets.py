"""Ratcheted CI code-size budget checker for production code and CSS.

Usage:
    backend/.venv/bin/python scripts/check_code_budgets.py --check
    backend/.venv/bin/python scripts/check_code_budgets.py --strict-ratchet
    backend/.venv/bin/python scripts/check_code_budgets.py --ratchet
    backend/.venv/bin/python scripts/check_code_budgets.py --write-baseline
"""

from __future__ import annotations

import argparse
import ast
from dataclasses import dataclass
import json
import os
from pathlib import Path
import sys

DEFAULT_CAPS: dict[str, int] = {
    "file_loc": 800,
    "python_function_loc": 150,
    "css_file_loc": 1200,
}

DEFAULT_EXEMPT_FILES: dict[str, str] = {
    "backend/app/prompts/defaults.py": "Declarative prompt template catalog",
    "backend/app/db/seed.py": "Declarative built-in seed world/character catalog",
    "backend/app/db/seed_updates.py": "Declarative seed-version upgrade catalog",
    "frontend/src/components/world/mechanics/mechanicsCatalog.ts": "Static Game Mechanics Codex catalog",
    "frontend/src/components/map/mapIcons.ts": "Static map icon registry",
    "frontend/src/components/providers/wizard/wizardPresets.ts": "Static model-config wizard presets",
}


@dataclass(frozen=True)
class BudgetScanResult:
    """Measured line counts for non-exempt production files and Python functions."""

    code_files: dict[str, int]
    css_files: dict[str, int]
    python_functions: dict[str, int]


class _PythonFunctionVisitor(ast.NodeVisitor):
    """Collect qualified Python function/method LOC spans using decorator start lines."""

    def __init__(self, rel_path: str) -> None:
        self.rel_path = rel_path
        self.scope: list[str] = []
        self.spans: dict[str, int] = {}

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        self.scope.append(node.name)
        self.generic_visit(node)
        self.scope.pop()

    def _visit_fn(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        start_line = node.decorator_list[0].lineno if node.decorator_list else node.lineno
        end_line = node.end_lineno or node.lineno
        span = end_line - start_line + 1
        qual_parts = [*self.scope, node.name]
        qual_key = f"{self.rel_path}::{'.'.join(qual_parts)}"
        prev = self.spans.get(qual_key, 0)
        if span > prev:
            self.spans[qual_key] = span

        self.scope.append(node.name)
        self.scope.append("<locals>")
        self.generic_visit(node)
        self.scope.pop()
        self.scope.pop()

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self._visit_fn(node)

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        self._visit_fn(node)


def _count_lines(path: Path) -> int:
    return len(path.read_text(encoding="utf-8").splitlines())


def _is_excluded_frontend_ts(rel_path: str, file_name: str) -> bool:
    parts = rel_path.split("/")
    if "__tests__" in parts:
        return True
    if rel_path.startswith("frontend/src/test/"):
        return True
    if file_name.endswith(".test.ts") or file_name.endswith(".test.tsx"):
        return True
    return False


def _resolve_confined_exempt_path(repo_root: Path, rel: str) -> Path | None:
    """Resolve an exempt_files path strictly inside repo_root without escaping via '..' or symlinks."""
    if not rel or os.path.isabs(rel) or Path(rel).is_absolute():
        return None
    base_abs = os.path.normpath(os.path.abspath(str(repo_root)))
    candidate_abs = os.path.normpath(os.path.abspath(os.path.join(base_abs, rel)))
    if not candidate_abs.startswith(base_abs + os.sep):
        return None
    base_real = os.path.realpath(base_abs)
    candidate_real = os.path.realpath(candidate_abs)
    if not candidate_real.startswith(base_real + os.sep):
        return None
    return Path(candidate_real)


def scan_repo_budgets(
    repo_root: Path,
    exempt_files: dict[str, str],
) -> BudgetScanResult:
    """Scan production backend Python, frontend TS/TSX, and frontend CSS files."""
    code_files: dict[str, int] = {}
    css_files: dict[str, int] = {}
    python_functions: dict[str, int] = {}

    backend_app = repo_root / "backend" / "app"
    if backend_app.is_dir():
        for py_path in sorted(backend_app.rglob("*.py")):
            if "__pycache__" in py_path.parts or not py_path.is_file():
                continue
            rel = py_path.relative_to(repo_root).as_posix()
            if rel in exempt_files:
                continue
            text = py_path.read_text(encoding="utf-8")
            code_files[rel] = len(text.splitlines())
            visitor = _PythonFunctionVisitor(rel)
            visitor.visit(ast.parse(text, filename=rel))
            python_functions.update(visitor.spans)

    frontend_src = repo_root / "frontend" / "src"
    if frontend_src.is_dir():
        for fe_path in sorted(frontend_src.rglob("*")):
            if not fe_path.is_file():
                continue
            rel = fe_path.relative_to(repo_root).as_posix()
            if rel in exempt_files:
                continue
            if fe_path.suffix in {".ts", ".tsx"}:
                if _is_excluded_frontend_ts(rel, fe_path.name):
                    continue
                code_files[rel] = _count_lines(fe_path)
            elif fe_path.suffix == ".css":
                css_files[rel] = _count_lines(fe_path)

    return BudgetScanResult(
        code_files=code_files,
        css_files=css_files,
        python_functions=python_functions,
    )


def _over_cap_maps(
    scan: BudgetScanResult,
    caps: dict[str, int],
) -> tuple[dict[str, int], dict[str, int]]:
    file_cap = caps["file_loc"]
    css_cap = caps["css_file_loc"]
    fn_cap = caps["python_function_loc"]

    over_files: dict[str, int] = {}
    for rel, loc in scan.code_files.items():
        if loc > file_cap:
            over_files[rel] = loc
    for rel, loc in scan.css_files.items():
        if loc > css_cap:
            over_files[rel] = loc

    over_functions = {
        key: loc for key, loc in scan.python_functions.items() if loc > fn_cap
    }
    return over_files, over_functions


def _load_baseline(
    baseline_path: Path,
) -> tuple[dict[str, int], dict[str, str], dict[str, int], dict[str, int]]:
    raw = json.loads(baseline_path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError("Baseline JSON root must be an object.")
    raw_caps = raw.get("caps")
    if not isinstance(raw_caps, dict):
        raise ValueError("Baseline JSON must contain a 'caps' object.")
    caps = {str(k): int(v) for k, v in raw_caps.items()}
    raw_exempt = raw.get("exempt_files", {})
    raw_files = raw.get("files", {})
    raw_fns = raw.get("python_functions", {})
    if not isinstance(raw_exempt, dict) or not isinstance(raw_files, dict) or not isinstance(raw_fns, dict):
        raise ValueError("Baseline JSON 'exempt_files', 'files', and 'python_functions' must be objects.")
    exempt = {str(k): str(v) for k, v in raw_exempt.items()}
    files = {str(k): int(v) for k, v in raw_files.items()}
    py_fns = {str(k): int(v) for k, v in raw_fns.items()}
    return caps, exempt, files, py_fns


def _validate_exempt_files(repo_root: Path, exempt_files: dict[str, str]) -> list[str]:
    errors: list[str] = []
    for rel in sorted(exempt_files):
        resolved = _resolve_confined_exempt_path(repo_root, rel)
        if resolved is None:
            errors.append(f"Invalid exempt_files path outside repository: {rel}")
        elif not resolved.is_file():
            errors.append(f"Missing exempt_files target: {rel}")
    return errors


def _evaluate_against_baseline(
    repo_root: Path,
    scan: BudgetScanResult,
    caps: dict[str, int],
    exempt_files: dict[str, str],
    baseline_files: dict[str, int],
    baseline_fns: dict[str, int],
) -> tuple[list[str], list[str], list[str]]:
    """Return (errors, resolved_or_missing_stale, shrunk_still_over_cap_stale)."""
    errors = _validate_exempt_files(repo_root, exempt_files)
    clean_cap_stale: list[str] = []
    shrunk_stale: list[str] = []

    for cap_key, expected_val in sorted(DEFAULT_CAPS.items()):
        actual_val = caps.get(cap_key)
        if actual_val != expected_val:
            errors.append(
                f"Baseline caps mismatch for '{cap_key}': baseline has {actual_val}, expected {expected_val}"
            )
    if errors:
        return errors, clean_cap_stale, shrunk_stale

    over_files, over_fns = _over_cap_maps(scan, DEFAULT_CAPS)
    all_files = {**scan.code_files, **scan.css_files}

    for rel, loc in sorted(over_files.items()):
        cap = DEFAULT_CAPS["css_file_loc"] if rel.endswith(".css") else DEFAULT_CAPS["file_loc"]
        ceiling = baseline_files.get(rel)
        if ceiling is None:
            errors.append(f"File exceeds cap ({loc} > {cap} LOC): {rel}")
        elif loc > ceiling:
            errors.append(
                f"File regrew past baseline ({loc} > baseline {ceiling} LOC): {rel}"
            )

    for rel, ceiling in sorted(baseline_files.items()):
        current = all_files.get(rel)
        if current is None:
            clean_cap_stale.append(f"Baseline file no longer present: {rel} (baseline {ceiling})")
        elif rel not in over_files:
            clean_cap_stale.append(f"Baseline file now within cap ({current} LOC): {rel}")
        elif current < ceiling:
            shrunk_stale.append(f"Baseline file shrank ({current} < {ceiling} LOC): {rel}")

    fn_cap = DEFAULT_CAPS["python_function_loc"]
    for key, loc in sorted(over_fns.items()):
        ceiling = baseline_fns.get(key)
        if ceiling is None:
            errors.append(f"Python function exceeds cap ({loc} > {fn_cap} LOC): {key}")
        elif loc > ceiling:
            errors.append(
                f"Python function regrew past baseline ({loc} > baseline {ceiling} LOC): {key}"
            )

    for key, ceiling in sorted(baseline_fns.items()):
        current = scan.python_functions.get(key)
        if current is None:
            clean_cap_stale.append(f"Baseline function no longer present: {key} (baseline {ceiling})")
        elif key not in over_fns:
            clean_cap_stale.append(f"Baseline function now within cap ({current} LOC): {key}")
        elif current < ceiling:
            shrunk_stale.append(f"Baseline function shrank ({current} < {ceiling} LOC): {key}")

    return errors, clean_cap_stale, shrunk_stale


def _write_baseline_json(
    baseline_path: Path,
    caps: dict[str, int],
    exempt_files: dict[str, str],
    over_files: dict[str, int],
    over_fns: dict[str, int],
) -> None:
    payload = {
        "caps": {k: int(caps[k]) for k in sorted(caps)},
        "exempt_files": {k: exempt_files[k] for k in sorted(exempt_files)},
        "files": {k: over_files[k] for k in sorted(over_files)},
        "python_functions": {k: over_fns[k] for k in sorted(over_fns)},
    }
    baseline_path.parent.mkdir(parents=True, exist_ok=True)
    baseline_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def _run_write_baseline(repo_root: Path, baseline_path: Path) -> int:
    exempt_files = dict(DEFAULT_EXEMPT_FILES)
    if baseline_path.is_file():
        try:
            _, exempt_files, _, _ = _load_baseline(baseline_path)
        except (OSError, json.JSONDecodeError, ValueError, TypeError) as exc:
            print(f"Invalid baseline JSON at {baseline_path}: {exc}", file=sys.stderr)
            return 1
    exempt_errors = _validate_exempt_files(repo_root, exempt_files)
    if exempt_errors:
        for err in exempt_errors:
            print(err, file=sys.stderr)
        return 1
    scan = scan_repo_budgets(repo_root, exempt_files)
    over_files, over_fns = _over_cap_maps(scan, DEFAULT_CAPS)
    _write_baseline_json(baseline_path, DEFAULT_CAPS, exempt_files, over_files, over_fns)
    print(
        f"Wrote budget baseline ({len(over_files)} files, {len(over_fns)} Python functions) "
        f"to {baseline_path}."
    )
    return 0


def main(argv: list[str] | None = None) -> int:
    """Run budget checks or update the ratcheted code-size baseline."""
    default_root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description="Check or ratchet CyberCantina code-size budgets.")
    parser.add_argument("--repo-root", type=Path, default=default_root)
    parser.add_argument("--baseline", type=Path, default=None)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="Verify no new violations or regrowth (default).")
    mode.add_argument(
        "--check-clean-caps",
        action="store_true",
        help="Also fail if any baseline entry is deleted or now within global caps (allows minor shrinkage).",
    )
    mode.add_argument("--strict-ratchet", action="store_true", help="Also fail if baseline has stale/shrunk entries.")
    mode.add_argument("--ratchet", action="store_true", help="Tighten baseline downward when checks pass.")
    mode.add_argument("--write-baseline", action="store_true", help="Write baseline from current repo scan.")
    args = parser.parse_args(argv)

    repo_root = args.repo_root.resolve()
    baseline_path = (
        args.baseline.resolve()
        if args.baseline is not None
        else repo_root / "scripts" / "code_budget_baseline.json"
    )

    if args.write_baseline:
        return _run_write_baseline(repo_root, baseline_path)

    if not baseline_path.is_file():
        print(
            f"Baseline file not found: {baseline_path} (run --write-baseline to initialize).",
            file=sys.stderr,
        )
        return 1

    try:
        caps, exempt_files, base_files, base_fns = _load_baseline(baseline_path)
    except (OSError, json.JSONDecodeError, ValueError, TypeError) as exc:
        print(f"Invalid baseline JSON at {baseline_path}: {exc}", file=sys.stderr)
        return 1

    scan = scan_repo_budgets(repo_root, exempt_files)
    errors, clean_cap_stale, shrunk_stale = _evaluate_against_baseline(
        repo_root, scan, caps, exempt_files, base_files, base_fns
    )

    if errors:
        print("Code-size budget check failed:", file=sys.stderr)
        for err in errors:
            print(f"  - {err}", file=sys.stderr)
        return 1

    if args.ratchet:
        over_files, over_fns = _over_cap_maps(scan, DEFAULT_CAPS)
        _write_baseline_json(baseline_path, DEFAULT_CAPS, exempt_files, over_files, over_fns)
        print(
            f"Ratcheted baseline ({len(over_files)} files, {len(over_fns)} Python functions) "
            f"at {baseline_path}."
        )
        return 0

    all_stale = [*clean_cap_stale, *shrunk_stale]
    if args.strict_ratchet and all_stale:
        print("Baseline contains stale/shrunk entries (--strict-ratchet):", file=sys.stderr)
        for item in all_stale:
            print(f"  - {item}", file=sys.stderr)
        return 1

    if args.check_clean_caps and clean_cap_stale:
        print("Baseline contains deleted or resolved entries (--check-clean-caps):", file=sys.stderr)
        for item in clean_cap_stale:
            print(f"  - {item}", file=sys.stderr)
        return 1

    if all_stale:
        print(
            f"Code-size budgets OK ({len(all_stale)} baseline entries shrank or resolved; "
            "run --ratchet when ready to tighten)."
        )
        return 0

    print("Code-size budgets OK (0 violations, baseline tight).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
