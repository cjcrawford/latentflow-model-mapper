from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

import latentflow.main as main_mod
from latentflow.main import app


def test_model_mapper_auto_map_and_symlink_browse(tmp_path: Path, monkeypatch) -> None:
    ws = tmp_path / "workspace"
    ws.mkdir()
    comfy = tmp_path / "comfy_models"
    (comfy / "diffusion_models").mkdir(parents=True)
    (comfy / "vae").mkdir(parents=True)
    fake_dit = comfy / "diffusion_models" / "qwen_image_2.1_int8_convrot.safetensors"
    fake_vae = comfy / "vae" / "qwen_image_2.1_vae_bf16.safetensors"
    fake_dit.write_bytes(b"0" * 128)
    fake_vae.write_bytes(b"0" * 128)

    local_map = ws / "local_files.json"
    monkeypatch.setenv("LATENTFLOW_LOCAL_FILES", str(local_map))
    monkeypatch.setattr(main_mod, "WORKSPACE_DIR", ws)
    (ws / "models").symlink_to(comfy.resolve())

    client = TestClient(app)
    auto_res = client.post(
        "/api/custom-modules/model-mapper/auto-map",
        json={
            "comfy_models_dir": str(comfy),
            "hf_home": str(tmp_path / "hf_cache"),
            "symlink_workspace_models": False,
            "preserve_existing": False,
        },
    )
    assert auto_res.status_code == 200
    payload = auto_res.json()
    assert payload["added"] >= 2
    qwen_map = payload["state"]["mapping"]["Qwen/Qwen-Image-2.1"]
    assert qwen_map["transformer"] == str(fake_dit)
    assert qwen_map["vae"] == str(fake_vae)

    # Symlink-aware browsing lives under the module's own prefix (core /api/fs/browse is only
    # replaced when the operator opts in with LATENTFLOW_MODULE_CORE_ROUTE_OVERRIDES).
    browse = client.get("/api/custom-modules/model-mapper/fs/browse?path=models/diffusion_models")
    assert browse.status_code == 200
    names = [f["name"] for f in browse.json()["files"]]
    assert "qwen_image_2.1_int8_convrot.safetensors" in names
