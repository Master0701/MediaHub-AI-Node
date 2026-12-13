import runpy
from pathlib import Path

import pytest

from windows_compute_node.runtime_support import voice_release_assets as assets

ROOT = Path(__file__).resolve().parents[1]


def test_published_pins_do_not_claim_rights():
    assert assets.public_ready(cuda=True)
    assert all(row["rights_review"] == "PENDING" for row in assets.ASSETS.values())
    plan = assets.plan(cuda=True)
    assert plan["public_download_ready"]
    assert len(plan["rights_review_pending"]) == 9
    assert plan["requires_model_terms_acceptance"]


def test_unpublished_pin_is_not_download_ready(monkeypatch):
    monkeypatch.setitem(assets.ASSETS["voice-piper"], "allow_download", False)
    assert not assets.public_ready()


def test_release_gate_keeps_private_asset_guard(tmp_path):
    import zipfile

    gate = runpy.run_path(str(ROOT / "scripts/check_voice_release_gate.py"))
    gate["check_source"](ROOT)
    package = tmp_path / "test.zip"
    with zipfile.ZipFile(package, "w") as archive:
        archive.writestr("voice_managed_models/model.bin", b"test")
    with pytest.raises(RuntimeError, match="private runtime"):
        gate["check_zip"](package)
