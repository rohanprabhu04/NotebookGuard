"""Unit tests for AST + Ruff + dependency + path + randomness static analyzer."""

from __future__ import annotations

from app.engines.static_analyzer import analyze_static
from app.schemas.dtos import Cell, FileInfo


def _cell(idx: int, source: str, cid: str | None = None, exec_count: int | None = None) -> Cell:
    return Cell(
        cell_id=cid or f"c{idx+1}",
        cell_index=idx,
        cell_type="code",
        source=source,
        execution_count=exec_count,
        saved_outputs=[],
    )


def test_clean_notebook_has_no_high_or_medium_issues(sample_environment):
    cells = [
        _cell(0, "import numpy as np\nimport pandas as pd\nfrom sklearn.model_selection import train_test_split", exec_count=1),
        _cell(1, "df = pd.read_csv('data/train.csv')\nX = df[['a']]\ny = df['b']\nX_tr, X_te, y_tr, y_te = train_test_split(X, y, random_state=42)", exec_count=2),
        _cell(2, "def helper(val):\n    return [i + val for i in range(3)]\nres = helper(len(X_tr))", exec_count=3),
    ]
    files = [FileInfo(file_id="f1", relative_path="data/train.csv", size_bytes=100, sha256="abc")]
    issues = analyze_static(cells, files, sample_environment, analysis_id="a1", version_id="v1")
    assert [i for i in issues if i.severity in ("high", "medium")] == []


def test_detects_undefined_variable_and_wrong_order(sample_environment):
    cells = [
        _cell(0, "score = model.predict(X_test)\nother = missing_var + 1"),
        _cell(1, "model = object()\nX_test = [1, 2]"),
    ]
    issues = analyze_static(cells, [], sample_environment, analysis_id="a1", version_id="v1")
    assert any(i.category == "execution_order" and "model" in i.message for i in issues)
    assert any(i.category == "undefined_variable" and "missing_var" in i.message for i in issues)
    assert all(i.status == "potential" and i.source == "static" for i in issues)


def test_detects_hardcoded_path_missing_resource_external_url_and_missing_dep(sample_environment):
    cells = [
        _cell(0, "import xgboost as xgb\nfrom PIL import Image"),
        _cell(1, "p1 = 'C:/Users/Alice/Desktop/train.csv'\np2 = 'absent.parquet'\nu = 'https://example.com/data.csv'"),
    ]
    files = [FileInfo(file_id="f1", relative_path="data/train.csv", size_bytes=42, sha256="123")]
    issues = analyze_static(cells, files, sample_environment, analysis_id="a1", version_id="v1")
    categories = [i.category for i in issues]
    assert "missing_dependency" in categories
    assert "hardcoded_path" in categories
    assert "missing_resource" in categories
    assert "external_resource" in categories
    # PIL maps to pillow which IS in sample_environment, so PIL must NOT be flagged
    assert not any("PIL" in i.message or "pillow" in i.message for i in issues)
    # Hardcoded path matches uploaded data/train.csv in evidence
    hp = next(i for i in issues if i.category == "hardcoded_path")
    assert any("data/train.csv" in ev for ev in hp.evidence)


def test_handles_magics_execution_counts_and_randomness(sample_environment):
    cells = [
        _cell(0, "%matplotlib inline\n!pip install something\nimport numpy as np\nfrom sklearn.model_selection import train_test_split", exec_count=5),
        _cell(1, "%%bash\necho hello", exec_count=2),
        _cell(2, "a, b = train_test_split([1,2,3,4])\nr = np.random.rand(3)", exec_count=6),
    ]
    issues = analyze_static(cells, [], sample_environment, analysis_id="a1", version_id="v1")
    cats = {i.category for i in issues}
    assert "execution_count" in cats
    assert "unsupported_syntax" in cats
    assert "missing_dependency" in cats  # !pip install
    assert "randomness" in cats
    # Must NOT raise false syntax errors for %matplotlib inline or %%bash
    assert not any("syntax error" in i.message.lower() for i in issues)
