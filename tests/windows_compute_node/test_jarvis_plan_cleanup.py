"""Isolated filesystem tests of the actual API cleanup method."""

import ast
import logging
import re
import shutil
from pathlib import Path
from types import SimpleNamespace

import pytest

source = Path(__file__).resolve().parents[2] / "windows_compute_node/service/api_server.py"
tree = ast.parse(source.read_text(encoding="utf-8"))
method = next(
    n
    for n in ast.walk(tree)
    if isinstance(n, ast.FunctionDef) and n.name == "_remove_install_plan_directory"
)
ns = dict(Path=Path, re=re, shutil=shutil, logging=logging)
exec(compile(ast.Module(body=[method], type_ignores=[]), str(source), "exec"), ns)
remove = ns[method.name]


@pytest.fixture
def layout(tmp_path):
    root = tmp_path / "plugin_install_plans"
    root.mkdir()
    plan = root / ("a" * 32)
    plan.mkdir()
    (plan / "model.zip").write_bytes(b"archive")
    model = tmp_path / "plugin_runtimes" / "model.gguf"
    model.parent.mkdir()
    model.write_bytes(b"installed")
    return SimpleNamespace(_install_plan_dir=root), plan, model


def test_cleanup(layout):
    api, plan, model = layout
    assert remove(api, plan)
    assert not plan.exists()
    assert model.read_bytes() == b"installed"
    assert remove(api, plan)


def test_outside(layout):
    api, plan, model = layout
    assert not remove(api, model.parent)
    assert model.exists() and plan.exists()


def test_symlink(layout):
    api, plan, model = layout
    link = plan.parent / ("b" * 32)
    try:
        link.symlink_to(model.parent, target_is_directory=True)
    except OSError:
        pytest.skip("symlink unavailable")
    assert not remove(api, link)
    assert model.exists()


def test_failure(layout, monkeypatch, caplog):
    api, plan, model = layout

    def fail(path):
        raise PermissionError("locked")

    monkeypatch.setattr(shutil, "rmtree", fail)
    assert not remove(api, plan)
    assert "locked" in caplog.text
    assert model.exists()
