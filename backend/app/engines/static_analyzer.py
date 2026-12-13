"""AST + Ruff + dependency static analyzer (Owner: Member 2)."""

from __future__ import annotations

import ast
import builtins
import json
import re
import subprocess
import sys
import uuid
from dataclasses import dataclass
from pathlib import Path

from packaging.utils import canonicalize_name

from app.schemas.dtos import Cell, Environment, FileInfo, Issue

_BUILTIN_NAMES: frozenset[str] = frozenset(dir(builtins)) | {
    "__name__",
    "__doc__",
    "__package__",
    "__loader__",
    "__spec__",
    "__file__",
    "display",
    "get_ipython",
    "In",
    "Out",
}

# Common import top-level module -> PyPI package name mapping
_IMPORT_TO_PYPI: dict[str, str] = {
    "sklearn": "scikit-learn",
    "PIL": "pillow",
    "cv2": "opencv-python",
    "yaml": "pyyaml",
    "bs4": "beautifulsoup4",
    "Bio": "biopython",
    "skimage": "scikit-image",
    "dotenv": "python-dotenv",
    "dateutil": "python-dateutil",
    "xgboost": "xgboost",
    "lightgbm": "lightgbm",
    "catboost": "catboost",
    "torch": "torch",
    "torchvision": "torchvision",
    "tensorflow": "tensorflow",
    "keras": "keras",
    "statsmodels": "statsmodels",
    "plotly": "plotly",
    "altair": "altair",
    "networkx": "networkx",
    "sympy": "sympy",
    "numba": "numba",
    "pyarrow": "pyarrow",
    "fastparquet": "fastparquet",
    "imblearn": "imbalanced-learn",
    "optuna": "optuna",
    "shap": "shap",
    "pydantic": "pydantic",
    "httpx": "httpx",
    "requests": "requests",
    "flask": "flask",
    "sqlalchemy": "sqlalchemy",
    "nbformat": "nbformat",
    "numpy": "numpy",
    "pandas": "pandas",
    "scipy": "scipy",
    "matplotlib": "matplotlib",
    "seaborn": "seaborn",
    "joblib": "joblib",
}

_WIN_ABS_PATH_RE = re.compile(r"^[A-Za-z]:[/\\].+")
_UNC_PATH_RE = re.compile(r"^\\\\[^\\]+\\.+")
_POSIX_ABS_PATH_RE = re.compile(
    r"^/(?:Users|home|root|var|tmp|opt|mnt|media|Volumes|etc|srv|data|workspace|Desktop|Documents)/.*"
)
_URL_RE = re.compile(r"^(?:https?|ftp|s3|gs|az|hdfs)://\S+", re.IGNORECASE)
_DATA_FILE_EXTS = {
    ".csv",
    ".tsv",
    ".json",
    ".txt",
    ".parquet",
    ".npy",
    ".npz",
    ".pkl",
    ".pickle",
    ".joblib",
    ".pt",
    ".pth",
    ".h5",
    ".hdf5",
    ".xlsx",
    ".xls",
    ".db",
    ".sqlite",
}

_NON_PYTHON_CELL_MAGICS = {
    "bash",
    "sh",
    "zsh",
    "cmd",
    "powershell",
    "html",
    "javascript",
    "js",
    "svg",
    "latex",
    "markdown",
    "perl",
    "ruby",
    "script",
    "writefile",
    "capture",
    "sql",
    "R",
    "julia",
}

_SEEDED_ESTIMATORS = {
    "train_test_split",
    "KFold",
    "StratifiedKFold",
    "ShuffleSplit",
    "StratifiedShuffleSplit",
    "RandomForestClassifier",
    "RandomForestRegressor",
    "ExtraTreesClassifier",
    "ExtraTreesRegressor",
    "GradientBoostingClassifier",
    "GradientBoostingRegressor",
    "HistGradientBoostingClassifier",
    "HistGradientBoostingRegressor",
    "LogisticRegression",
    "DecisionTreeClassifier",
    "DecisionTreeRegressor",
    "KMeans",
    "MiniBatchKMeans",
    "PCA",
    "TruncatedSVD",
    "TSNE",
    "MLPClassifier",
    "MLPRegressor",
    "SGDClassifier",
    "SGDRegressor",
    "resample",
}

_NP_RANDOM_FUNCS = {
    "rand",
    "randn",
    "randint",
    "random",
    "random_sample",
    "choice",
    "shuffle",
    "permutation",
    "normal",
    "uniform",
    "binomial",
}

_PY_RANDOM_FUNCS = {
    "random",
    "randint",
    "randrange",
    "choice",
    "choices",
    "sample",
    "shuffle",
    "uniform",
    "gauss",
}


@dataclass
class _PreprocessedCell:
    cell: Cell
    clean_source: str
    non_python_magic: str | None
    magic_lines: list[tuple[int, str]]
    pip_install_lines: list[tuple[int, str]]


def preprocess_cell_for_ast(cell: Cell) -> _PreprocessedCell:
    """Replace IPython line/cell magics and shell escapes with pass statements preserving lines."""
    lines = cell.source.split("\n")
    non_python_magic: str | None = None
    magic_lines: list[tuple[int, str]] = []
    pip_lines: list[tuple[int, str]] = []

    if lines:
        first = lines[0].lstrip()
        if first.startswith("%%"):
            magic_name = first[2:].strip().split()[0] if first[2:].strip() else "magic"
            magic_lines.append((1, lines[0]))
            if "pip" in first and "install" in first:
                pip_lines.append((1, lines[0]))
            if magic_name in _NON_PYTHON_CELL_MAGICS:
                non_python_magic = magic_name
                return _PreprocessedCell(
                    cell=cell,
                    clean_source="",
                    non_python_magic=non_python_magic,
                    magic_lines=magic_lines,
                    pip_install_lines=pip_lines,
                )
            lines[0] = "pass  # __nbg_cell_magic__"

    out_lines: list[str] = []
    for idx, line in enumerate(lines, start=1):
        stripped = line.lstrip()
        indent = line[: len(line) - len(stripped)]
        if idx == 1 and stripped == "pass  # __nbg_cell_magic__":
            out_lines.append(line)
            continue
        if stripped.startswith("!") or stripped.startswith("%"):
            magic_lines.append((idx, stripped))
            if "pip" in stripped and "install" in stripped:
                pip_lines.append((idx, stripped))
            out_lines.append(f"{indent}pass  # __nbg_magic__")
        elif stripped.endswith("?") and not stripped.startswith("#"):
            magic_lines.append((idx, stripped))
            out_lines.append(f"{indent}pass  # __nbg_help__")
        else:
            out_lines.append(line)

    return _PreprocessedCell(
        cell=cell,
        clean_source="\n".join(out_lines),
        non_python_magic=None,
        magic_lines=magic_lines,
        pip_install_lines=pip_lines,
    )


def _extract_target_names(node: ast.AST) -> set[str]:
    names: set[str] = set()
    if isinstance(node, ast.Name):
        names.add(node.id)
    elif isinstance(node, (ast.Tuple, ast.List)):
        for elt in node.elts:
            names.update(_extract_target_names(elt))
    elif isinstance(node, ast.Starred):
        names.update(_extract_target_names(node.value))
    return names


class _ScopeAnalyzer(ast.NodeVisitor):
    """Collect module-level definitions, free variable reads, imports, literals, and random calls."""

    def __init__(self, initial_defined: set[str]) -> None:
        self.scopes: list[set[str]] = [set(initial_defined)]
        self.newly_defined_module: set[str] = set()
        self.undefined_reads: list[tuple[str, int]] = []
        self.imports: list[tuple[str, int]] = []
        self.string_literals: list[tuple[str, int]] = []
        self.random_warnings: list[tuple[str, int]] = []
        self.has_np_seed: bool = False
        self.has_py_seed: bool = False
        self.has_torch_seed: bool = False
        self.used_np_random: list[tuple[str, int]] = []
        self.used_py_random: list[tuple[str, int]] = []
        self.used_torch_random: list[tuple[str, int]] = []

    def _is_defined(self, name: str) -> bool:
        if name in _BUILTIN_NAMES:
            return True
        return any(name in s for s in reversed(self.scopes))

    def _define(self, name: str) -> None:
        self.scopes[-1].add(name)
        if len(self.scopes) == 1:
            self.newly_defined_module.add(name)

    def _collect_local_defs(self, body: list[ast.stmt]) -> set[str]:
        """Pre-collect names assigned/imported anywhere in an inner function body."""
        found: set[str] = set()

        class _LocalFinder(ast.NodeVisitor):
            def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
                found.add(node.name)

            def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
                found.add(node.name)

            def visit_ClassDef(self, node: ast.ClassDef) -> None:
                found.add(node.name)

            def visit_Assign(self, node: ast.Assign) -> None:
                for t in node.targets:
                    found.update(_extract_target_names(t))

            def visit_AugAssign(self, node: ast.AugAssign) -> None:
                found.update(_extract_target_names(node.target))

            def visit_AnnAssign(self, node: ast.AnnAssign) -> None:
                found.update(_extract_target_names(node.target))

            def visit_For(self, node: ast.For) -> None:
                found.update(_extract_target_names(node.target))
                for s in node.body + node.orelse:
                    self.visit(s)

            def visit_AsyncFor(self, node: ast.AsyncFor) -> None:
                found.update(_extract_target_names(node.target))
                for s in node.body + node.orelse:
                    self.visit(s)

            def visit_With(self, node: ast.With) -> None:
                for item in node.items:
                    if item.optional_vars is not None:
                        found.update(_extract_target_names(item.optional_vars))
                for s in node.body:
                    self.visit(s)

            def visit_Import(self, node: ast.Import) -> None:
                for alias in node.names:
                    found.add(alias.asname or alias.name.split(".")[0])

            def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
                for alias in node.names:
                    if alias.name != "*":
                        found.add(alias.asname or alias.name)

            def visit_ExceptHandler(self, node: ast.ExceptHandler) -> None:
                if node.name:
                    found.add(node.name)
                for s in node.body:
                    self.visit(s)

        finder = _LocalFinder()
        for stmt in body:
            finder.visit(stmt)
        return found

    def visit_Name(self, node: ast.Name) -> None:
        if isinstance(node.ctx, ast.Load):
            if not self._is_defined(node.id):
                self.undefined_reads.append((node.id, node.lineno))
        elif isinstance(node.ctx, (ast.Store, ast.Del)):
            if isinstance(node.ctx, ast.Store):
                self._define(node.id)

    def visit_NamedExpr(self, node: ast.NamedExpr) -> None:
        self.visit(node.value)
        self._define(node.target.id)

    def visit_Assign(self, node: ast.Assign) -> None:
        self.visit(node.value)
        for target in node.targets:
            self.visit(target)

    def visit_AugAssign(self, node: ast.AugAssign) -> None:
        if isinstance(node.target, ast.Name) and not self._is_defined(node.target.id):
            self.undefined_reads.append((node.target.id, node.lineno))
        self.visit(node.value)
        self.visit(node.target)

    def visit_AnnAssign(self, node: ast.AnnAssign) -> None:
        if node.value is not None:
            self.visit(node.value)
        self.visit(node.annotation)
        if node.value is not None:
            self.visit(node.target)

    def visit_Import(self, node: ast.Import) -> None:
        for alias in node.names:
            top = alias.name.split(".")[0]
            self.imports.append((top, node.lineno))
            bound = alias.asname or top
            self._define(bound)

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        if node.module and node.level == 0:
            self.imports.append((node.module.split(".")[0], node.lineno))
        for alias in node.names:
            if alias.name != "*":
                self._define(alias.asname or alias.name)

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        for dec in node.decorator_list:
            self.visit(dec)
        for d in node.args.defaults + [x for x in node.args.kw_defaults if x is not None]:
            self.visit(d)
        self._define(node.name)

        fn_scope = {node.name}
        for arg in (
            list(node.args.posonlyargs)
            + list(node.args.args)
            + list(node.args.kwonlyargs)
        ):
            fn_scope.add(arg.arg)
        if node.args.vararg:
            fn_scope.add(node.args.vararg.arg)
        if node.args.kwarg:
            fn_scope.add(node.args.kwarg.arg)
        fn_scope.update(self._collect_local_defs(node.body))

        self.scopes.append(fn_scope)
        for stmt in node.body:
            self.visit(stmt)
        self.scopes.pop()

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        self.visit_FunctionDef(node)  # type: ignore[arg-type]

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        for base in node.bases:
            self.visit(base)
        for kw in node.keywords:
            self.visit(kw.value)
        for dec in node.decorator_list:
            self.visit(dec)
        self._define(node.name)

        cls_scope = self._collect_local_defs(node.body)
        self.scopes.append(cls_scope)
        for stmt in node.body:
            self.visit(stmt)
        self.scopes.pop()

    def visit_Lambda(self, node: ast.Lambda) -> None:
        for d in node.args.defaults + [x for x in node.args.kw_defaults if x is not None]:
            self.visit(d)
        lam_scope: set[str] = set()
        for arg in (
            list(node.args.posonlyargs)
            + list(node.args.args)
            + list(node.args.kwonlyargs)
        ):
            lam_scope.add(arg.arg)
        if node.args.vararg:
            lam_scope.add(node.args.vararg.arg)
        if node.args.kwarg:
            lam_scope.add(node.args.kwarg.arg)
        self.scopes.append(lam_scope)
        self.visit(node.body)
        self.scopes.pop()

    def _visit_comprehension(self, generators: list[ast.comprehension], elts: list[ast.AST]) -> None:
        comp_scope: set[str] = set()
        self.scopes.append(comp_scope)
        for idx, gen in enumerate(generators):
            # First generator iter runs in enclosing scope
            if idx == 0:
                saved = self.scopes.pop()
                self.visit(gen.iter)
                self.scopes.append(saved)
            else:
                self.visit(gen.iter)
            comp_scope.update(_extract_target_names(gen.target))
            for cond in gen.ifs:
                self.visit(cond)
        for elt in elts:
            self.visit(elt)
        self.scopes.pop()

    def visit_ListComp(self, node: ast.ListComp) -> None:
        self._visit_comprehension(node.generators, [node.elt])

    def visit_SetComp(self, node: ast.SetComp) -> None:
        self._visit_comprehension(node.generators, [node.elt])

    def visit_GeneratorExp(self, node: ast.GeneratorExp) -> None:
        self._visit_comprehension(node.generators, [node.elt])

    def visit_DictComp(self, node: ast.DictComp) -> None:
        self._visit_comprehension(node.generators, [node.key, node.value])

    def visit_For(self, node: ast.For) -> None:
        self.visit(node.iter)
        self.visit(node.target)
        for stmt in node.body:
            self.visit(stmt)
        for stmt in node.orelse:
            self.visit(stmt)

    def visit_AsyncFor(self, node: ast.AsyncFor) -> None:
        self.visit_For(node)  # type: ignore[arg-type]

    def visit_With(self, node: ast.With) -> None:
        for item in node.items:
            self.visit(item.context_expr)
            if item.optional_vars is not None:
                self.visit(item.optional_vars)
        for stmt in node.body:
            self.visit(stmt)

    def visit_AsyncWith(self, node: ast.AsyncWith) -> None:
        self.visit_With(node)  # type: ignore[arg-type]

    def visit_ExceptHandler(self, node: ast.ExceptHandler) -> None:
        if node.type is not None:
            self.visit(node.type)
        if node.name:
            self._define(node.name)
        for stmt in node.body:
            self.visit(stmt)

    def visit_Constant(self, node: ast.Constant) -> None:
        if isinstance(node.value, str):
            self.string_literals.append((node.value, node.lineno))

    def visit_Call(self, node: ast.Call) -> None:
        func_name = self._call_name(node.func)
        kw_names = {kw.arg: kw.value for kw in node.keywords if kw.arg}

        if func_name:
            short = func_name.split(".")[-1]
            if short in _SEEDED_ESTIMATORS:
                rs = kw_names.get("random_state")
                is_none = isinstance(rs, ast.Constant) and rs.value is None
                if rs is None or is_none:
                    # KFold / StratifiedKFold only need random_state when shuffle=True
                    if short in {"KFold", "StratifiedKFold"}:
                        shuf = kw_names.get("shuffle")
                        if isinstance(shuf, ast.Constant) and shuf.value is True:
                            self.random_warnings.append(
                                (f"{short}(..., shuffle=True) called without random_state", node.lineno)
                            )
                    else:
                        self.random_warnings.append(
                            (f"{short}() called without explicit random_state", node.lineno)
                        )
            elif func_name in {"np.random.seed", "numpy.random.seed", "np.random.default_rng", "numpy.random.default_rng"}:
                if node.args or kw_names:
                    self.has_np_seed = True
            elif func_name in {"random.seed"}:
                if node.args:
                    self.has_py_seed = True
            elif func_name in {"torch.manual_seed", "torch.cuda.manual_seed_all"}:
                if node.args:
                    self.has_torch_seed = True
            elif func_name.startswith("np.random.") or func_name.startswith("numpy.random."):
                if short in _NP_RANDOM_FUNCS:
                    self.used_np_random.append((func_name, node.lineno))
            elif func_name.startswith("random.") and short in _PY_RANDOM_FUNCS:
                self.used_py_random.append((func_name, node.lineno))
            elif func_name in {"torch.rand", "torch.randn", "torch.randint"}:
                self.used_torch_random.append((func_name, node.lineno))

        self.generic_visit(node)

    @staticmethod
    def _call_name(node: ast.AST) -> str | None:
        if isinstance(node, ast.Name):
            return node.id
        if isinstance(node, ast.Attribute):
            parent = _ScopeAnalyzer._call_name(node.value)
            if parent:
                return f"{parent}.{node.attr}"
        return None


def _collect_later_definitions(preprocessed: list[_PreprocessedCell]) -> dict[str, list[tuple[str, int]]]:
    """Scan each cell independently to see which module-level names it defines."""
    defs_by_name: dict[str, list[tuple[str, int]]] = {}
    for pcell in preprocessed:
        if pcell.cell.cell_type != "code" or pcell.non_python_magic:
            continue
        try:
            tree = ast.parse(pcell.clean_source)
        except SyntaxError:
            continue
        analyzer = _ScopeAnalyzer(set())
        analyzer.visit(tree)
        for name in analyzer.newly_defined_module:
            defs_by_name.setdefault(name, []).append(
                (pcell.cell.cell_id, pcell.cell.cell_index)
            )
    return defs_by_name


def _run_ruff_f821(preprocessed: list[_PreprocessedCell]) -> list[tuple[str, int, int, str]]:
    """Run Ruff F821 on concatenated notebook source and map lines back to cells."""
    combined_lines: list[str] = []
    line_map: list[tuple[str, int, int]] = []  # (cell_id, cell_index, cell_line_no)

    for pcell in preprocessed:
        if pcell.cell.cell_type != "code" or pcell.non_python_magic:
            continue
        lines = pcell.clean_source.split("\n")
        for idx, line in enumerate(lines, start=1):
            combined_lines.append(line)
            line_map.append((pcell.cell.cell_id, pcell.cell.cell_index, idx))

    if not combined_lines:
        return []

    source_blob = "\n".join(combined_lines) + "\n"
    try:
        proc = subprocess.run(
            [sys.executable, "-m", "ruff", "check", "--select", "F821", "--output-format", "json", "--stdin-filename", "notebook.py", "-"],
            input=source_blob,
            text=True,
            capture_output=True,
            timeout=15,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return []

    if not proc.stdout.strip():
        return []
    try:
        diagnostics = json.loads(proc.stdout)
    except json.JSONDecodeError:
        return []

    results: list[tuple[str, int, int, str]] = []
    for diag in diagnostics:
        if not isinstance(diag, dict):
            continue
        if diag.get("code") != "F821":
            continue
        loc = diag.get("location") or {}
        row = loc.get("row")
        msg = str(diag.get("message", "Undefined name"))
        if isinstance(row, int) and 1 <= row <= len(line_map):
            cell_id, cell_idx, cell_line = line_map[row - 1]
            results.append((cell_id, cell_idx, cell_line, msg))
    return results


def _normalize_pkg(name: str) -> str:
    return canonicalize_name(name)


def _match_uploaded_file(literal: str, files: list[FileInfo]) -> FileInfo | None:
    norm = literal.replace("\\", "/").strip()
    if norm.startswith("./"):
        norm = norm[2:]
    base = norm.split("/")[-1]
    for f in files:
        if f.relative_path == norm or f.relative_path == f"data/{base}":
            return f
    return None


def _looks_like_relative_resource(literal: str) -> bool:
    if not literal or "\n" in literal or len(literal) > 260 or " " in literal.strip():
        return False
    if _URL_RE.match(literal) or _WIN_ABS_PATH_RE.match(literal) or _UNC_PATH_RE.match(literal) or _POSIX_ABS_PATH_RE.match(literal):
        return False
    norm = literal.replace("\\", "/")
    ext = Path(norm).suffix.lower()
    return ext in _DATA_FILE_EXTS


def analyze_static(
    cells: list[Cell],
    files: list[FileInfo],
    environment: Environment | None,
    *,
    analysis_id: str = "",
    version_id: str = "",
) -> list[Issue]:
    """Run AST, Ruff, path, resource, randomness, and dependency checks."""
    preprocessed = [preprocess_cell_for_ast(c) for c in cells]
    later_defs = _collect_later_definitions(preprocessed)

    issues: list[Issue] = []
    seen_keys: set[tuple[str, str | None, str]] = set()

    def add_issue(
        *,
        category: str,
        cell: Cell | None,
        severity: str,
        message: str,
        evidence: list[str],
        explanation: str | None = None,
    ) -> None:
        cid = cell.cell_id if cell else None
        cidx = cell.cell_index if cell else None
        dedup_key = (category, cid, message)
        if dedup_key in seen_keys:
            return
        seen_keys.add(dedup_key)
        issues.append(
            Issue(
                issue_id=str(uuid.uuid4()),
                analysis_id=analysis_id,
                version_id=version_id,
                category=category,  # type: ignore[arg-type]
                cell_id=cid,
                cell_index=cidx,
                severity=severity,  # type: ignore[arg-type]
                status="potential",
                source="static",
                message=message,
                evidence=evidence,
                explanation=explanation,
                repair_ids=[],
            )
        )

    # 1. Execution count monotonicity check
    prev_count: int | None = None
    nonmonotonic_evidence: list[str] = []
    first_bad_cell: Cell | None = None
    for cell in cells:
        if cell.cell_type != "code":
            continue
        if cell.execution_count is not None:
            if prev_count is not None and cell.execution_count <= prev_count:
                if first_bad_cell is None:
                    first_bad_cell = cell
                nonmonotonic_evidence.append(
                    f"Cell {cell.cell_index + 1} has execution_count={cell.execution_count} after {prev_count}"
                )
            prev_count = cell.execution_count
    if nonmonotonic_evidence:
        add_issue(
            category="execution_count",
            cell=first_bad_cell,
            severity="low",
            message="Non-monotonic saved execution counts indicate cells may have been run out of order.",
            evidence=nonmonotonic_evidence,
            explanation="Non-monotonic execution counts are suspicious for hidden state; verify by running top-to-bottom.",
        )

    # 2. Sequential AST walk across code cells in displayed order
    defined_so_far: set[str] = set()
    ast_flagged_names_per_cell: dict[str, set[str]] = {}
    all_np_random: list[tuple[Cell, str, int]] = []
    all_py_random: list[tuple[Cell, str, int]] = []
    all_torch_random: list[tuple[Cell, str, int]] = []
    has_np_seed = False
    has_py_seed = False
    has_torch_seed = False

    env_packages_norm: set[str] | None = None
    if environment is not None:
        env_packages_norm = {_normalize_pkg(k) for k in environment.packages.keys()}

    for pcell in preprocessed:
        cell = pcell.cell
        if cell.cell_type != "code":
            continue

        if pcell.pip_install_lines:
            for ln, line_txt in pcell.pip_install_lines:
                add_issue(
                    category="missing_dependency",
                    cell=cell,
                    severity="medium",
                    message="In-notebook pip install command is unsupported in network-isolated execution.",
                    evidence=[f"Cell {cell.cell_index + 1} line {ln}: {line_txt}"],
                    explanation="Sandbox containers run with network disabled and do not install arbitrary packages at runtime.",
                )

        if pcell.non_python_magic:
            add_issue(
                category="unsupported_syntax",
                cell=cell,
                severity="low",
                message=f"Cell uses non-Python magic '%%{pcell.non_python_magic}' which is skipped by Python AST analysis.",
                evidence=[f"Cell {cell.cell_index + 1} line 1: %%{pcell.non_python_magic}"],
            )
            continue

        try:
            tree = ast.parse(pcell.clean_source)
        except SyntaxError as exc:
            add_issue(
                category="unsupported_syntax",
                cell=cell,
                severity="high",
                message=f"Python syntax error: {exc.msg}",
                evidence=[f"Cell {cell.cell_index + 1} line {exc.lineno or 1}"],
            )
            continue

        analyzer = _ScopeAnalyzer(defined_so_far)
        analyzer.visit(tree)
        defined_so_far.update(analyzer.newly_defined_module)

        has_np_seed = has_np_seed or analyzer.has_np_seed
        has_py_seed = has_py_seed or analyzer.has_py_seed
        has_torch_seed = has_torch_seed or analyzer.has_torch_seed
        for fn, ln in analyzer.used_np_random:
            all_np_random.append((cell, fn, ln))
        for fn, ln in analyzer.used_py_random:
            all_py_random.append((cell, fn, ln))
        for fn, ln in analyzer.used_torch_random:
            all_torch_random.append((cell, fn, ln))

        # Undefined variables vs later-cell definitions
        flagged_here: set[str] = set()
        for var_name, ln in analyzer.undefined_reads:
            flagged_here.add(var_name)
            later = [
                (cid, cidx)
                for (cid, cidx) in later_defs.get(var_name, [])
                if cidx > cell.cell_index
            ]
            if later:
                target_idx = later[0][1]
                add_issue(
                    category="execution_order",
                    cell=cell,
                    severity="high",
                    message=f"Symbol '{var_name}' is used before it is defined in cell {target_idx + 1}.",
                    evidence=[
                        f"Cell {cell.cell_index + 1} line {ln} reads '{var_name}'",
                        f"Defined later in cell {target_idx + 1}",
                    ],
                    explanation=f"'{var_name}' is defined in a later cell, suggesting cells were executed out of order.",
                )
            else:
                add_issue(
                    category="undefined_variable",
                    cell=cell,
                    severity="high",
                    message=f"Undefined variable '{var_name}' is never defined before use.",
                    evidence=[f"Cell {cell.cell_index + 1} line {ln} reads '{var_name}'"],
                    explanation=f"In a fresh kernel, referencing '{var_name}' will raise NameError.",
                )
        ast_flagged_names_per_cell[cell.cell_id] = flagged_here

        # Imports vs sandbox environment
        if env_packages_norm is not None:
            for top_mod, ln in analyzer.imports:
                if top_mod in sys.stdlib_module_names:
                    continue
                mapped = _IMPORT_TO_PYPI.get(top_mod)
                if mapped is None:
                    norm_mod = _normalize_pkg(top_mod)
                    if norm_mod in env_packages_norm:
                        continue
                    # Could be a local module or unmapped package; mark medium uncertainty
                    add_issue(
                        category="missing_dependency",
                        cell=cell,
                        severity="medium",
                        message=f"Imported module '{top_mod}' is not listed in the target sandbox environment.",
                        evidence=[f"Cell {cell.cell_index + 1} line {ln}: import {top_mod}"],
                        explanation="Verify whether this module is installed in the target image or is an unuploaded local file.",
                    )
                else:
                    if _normalize_pkg(mapped) not in env_packages_norm:
                        add_issue(
                            category="missing_dependency",
                            cell=cell,
                            severity="high",
                            message=f"Package '{mapped}' (imported as '{top_mod}') is missing from the target sandbox environment.",
                            evidence=[
                                f"Cell {cell.cell_index + 1} line {ln}: import {top_mod}",
                                f"Target image lacks '{mapped}'",
                            ],
                            explanation=f"The target sandbox environment does not include '{mapped}', and network installs are disabled.",
                        )

        # String literals: hardcoded paths, external URLs, missing relative resources
        for literal, ln in analyzer.string_literals:
            if _URL_RE.match(literal):
                add_issue(
                    category="external_resource",
                    cell=cell,
                    severity="medium",
                    message=f"External URL '{literal}' may fail in network-isolated sandbox execution.",
                    evidence=[f"Cell {cell.cell_index + 1} line {ln}: {literal}"],
                )
            elif (
                _WIN_ABS_PATH_RE.match(literal)
                or _UNC_PATH_RE.match(literal)
                or _POSIX_ABS_PATH_RE.match(literal)
            ):
                base_name = literal.replace("\\", "/").split("/")[-1]
                matched = _match_uploaded_file(base_name, files) if base_name else None
                ev = [f"Cell {cell.cell_index + 1} line {ln}: {literal!r}"]
                if matched is not None:
                    ev.append(f"Matching uploaded file staged at '{matched.relative_path}'")
                add_issue(
                    category="hardcoded_path",
                    cell=cell,
                    severity="high",
                    message=f"Machine-specific hardcoded path '{literal}' will not resolve in the sandbox.",
                    evidence=ev,
                    explanation=(
                        f"Uploaded resource '{matched.relative_path}' matches filename '{base_name}'."
                        if matched is not None
                        else "Replace machine-specific path with a staged relative path under data/."
                    ),
                )
            elif _looks_like_relative_resource(literal):
                matched = _match_uploaded_file(literal, files)
                if matched is None:
                    add_issue(
                        category="missing_resource",
                        cell=cell,
                        severity="high",
                        message=f"Referenced resource '{literal}' was not found among uploaded supporting files.",
                        evidence=[f"Cell {cell.cell_index + 1} line {ln}: {literal!r}"],
                        explanation="Upload the required dataset or update the path to match an uploaded file.",
                    )

        # Unseeded estimator / split calls
        for desc, ln in analyzer.random_warnings:
            add_issue(
                category="randomness",
                cell=cell,
                severity="low",
                message=f"Unseeded stochastic call: {desc}.",
                evidence=[f"Cell {cell.cell_index + 1} line {ln}: {desc}"],
                explanation="Unseeded randomness may produce varying numerical outputs across runs.",
            )

    if all_np_random and not has_np_seed:
        first_c, fn, ln = all_np_random[0]
        add_issue(
            category="randomness",
            cell=first_c,
            severity="low",
            message=f"NumPy random API '{fn}' used without np.random.seed() or default_rng(seed).",
            evidence=[f"Cell {first_c.cell_index + 1} line {ln}: {fn}"],
        )
    if all_py_random and not has_py_seed:
        first_c, fn, ln = all_py_random[0]
        add_issue(
            category="randomness",
            cell=first_c,
            severity="low",
            message=f"Python '{fn}' used without random.seed().",
            evidence=[f"Cell {first_c.cell_index + 1} line {ln}: {fn}"],
        )
    if all_torch_random and not has_torch_seed:
        first_c, fn, ln = all_torch_random[0]
        add_issue(
            category="randomness",
            cell=first_c,
            severity="low",
            message=f"PyTorch '{fn}' used without torch.manual_seed().",
            evidence=[f"Cell {first_c.cell_index + 1} line {ln}: {fn}"],
        )

    # 3. Supplement with Ruff F821 diagnostics (deduplicated against AST findings)
    cell_by_id = {c.cell_id: c for c in cells}
    for cell_id, cell_idx, cell_line, ruff_msg in _run_ruff_f821(preprocessed):
        m = re.search(r"Undefined name `([^`]+)`", ruff_msg)
        sym = m.group(1) if m else ""
        if sym and (sym in _BUILTIN_NAMES or sym in ast_flagged_names_per_cell.get(cell_id, set())):
            continue
        target_cell = cell_by_id.get(cell_id)
        add_issue(
            category="undefined_variable",
            cell=target_cell,
            severity="high",
            message=f"Ruff F821: {ruff_msg}",
            evidence=[f"Cell {cell_idx + 1} line {cell_line}: {ruff_msg}"],
        )

    return issues
