import ast
import stat
from pathlib import Path
from threading import RLock
from types import SimpleNamespace
from typing import Any

import pytest

source = Path(__file__).resolve().parents[2] / "windows_compute_node/service/api_server.py"
tree = ast.parse(source.read_text(encoding="utf-8"))
method = next(
    n
    for n in ast.walk(tree)
    if isinstance(n, ast.FunctionDef) and n.name == "remove_interaktions_model"
)
method.decorator_list = []
ns = dict(
    Any=Any,
    stat=stat,
    PluginInstallError=ValueError,
    INTERAKTIONS_MODEL_FILES={"a": "a.gguf", "b": "b.gguf"},
)
exec(compile(ast.Module(body=[method], type_ignores=[]), str(source), "exec"), ns)
remove = ns[method.name]


@pytest.mark.parametrize(
    "case", ["ok", "active", "unknown", "pending", "plan", "no_current", "symlink"]
)
def test_remove(tmp_path, case):
    base = tmp_path / "plugin_runtimes/interaktions_ki"
    path = base / "models/b/b.gguf"
    path.parent.mkdir(parents=True)
    path.write_bytes(b"GGUFtest")
    api = SimpleNamespace(
        runtime_dir=tmp_path,
        _install_plan_lock=RLock(),
        _install_plans={},
        interaktions_ki_model_options=lambda: {
            "configured_model": "b" if case == "active" else None if case == "no_current" else "a"
        },
    )
    if case == "pending":
        (base / "pending_model.json").touch()
    if case == "plan":
        api._install_plans["test"] = True
    if case == "symlink":
        target = tmp_path / "outside"
        path.rename(target)
        try:
            path.symlink_to(target)
        except OSError as exc:
            if getattr(exc, "winerror", None) == 1314:
                pytest.skip("Windows-Symlinkrecht fehlt")
            raise
    if case == "ok":
        assert remove(api, "b")["removed"]
        assert not path.exists()
    else:
        with pytest.raises(ValueError):
            remove(api, "unknown" if case == "unknown" else "b")
        assert path.exists()


def test_remove_refuses_reparse_point_without_symlink_privilege(tmp_path, monkeypatch):
    base = tmp_path / "plugin_runtimes/interaktions_ki"
    path = base / "models/b/b.gguf"
    path.parent.mkdir(parents=True)
    path.write_bytes(b"GGUFtest")
    api = SimpleNamespace(
        runtime_dir=tmp_path, _install_plan_lock=RLock(), _install_plans={},
        interaktions_ki_model_options=lambda: {"configured_model": "a"},
    )
    original = Path.lstat

    def fake_lstat(self, *args, **kwargs):
        if self == path:
            return SimpleNamespace(st_mode=stat.S_IFREG, st_file_attributes=1024)
        return original(self, *args, **kwargs)

    monkeypatch.setattr(Path, "lstat", fake_lstat)
    with pytest.raises(ValueError, match="Umgeleiteter"):
        remove(api, "b")
    assert path.read_bytes() == b"GGUFtest"
