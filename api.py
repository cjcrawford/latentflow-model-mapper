"""FastAPI routes & symlink-aware Workspace Models browsing for the Model Mapper custom module.

Route layout (LatentFlow plugin API 1.x, see docs/CUSTOM_MODULES.md in LatentFlow):

* ``router``: everything the module serves by default, under its own prefix
  ``/api/custom-modules/model-mapper/`` (state, scan, save, auto-map and the symlink-aware
  ``fs/browse``, ``fs/preview``, ``fs/download``, ``fs/inspect``).
* ``core_fs_router``: the same three ``fs`` handlers on the core paths ``GET /api/fs/browse``,
  ``/api/fs/preview`` and ``/api/fs/download``. Replacing core routes is an operator decision, so
  this router is only registered when the operator lists this module's folder in
  ``LATENTFLOW_MODULE_CORE_ROUTE_OVERRIDES`` (see ``core_overrides_enabled``). The same switch
  gates ``install_model_files_symlink_hook``, which changes core's ``/api/model-files/inspect``.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path, PurePosixPath
from typing import Any

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel

import latentflow.api.model_files as model_files_mod
from latentflow.engine.model_formats import READERS, describe

from .mapper import WORKSPACE_DIR, build_auto_mapping, get_full_state, save_mapper_state, scan_slots

MODULE_FOLDER = Path(__file__).resolve().parent.name
CORE_OVERRIDES_ENV = "LATENTFLOW_MODULE_CORE_ROUTE_OVERRIDES"

router = APIRouter(prefix="/api/custom-modules/model-mapper", tags=["custom:model_mapper"])
core_fs_router = APIRouter(tags=["custom:model_mapper_fs"])


def core_overrides_enabled() -> bool:
    """True when the operator allowed this module to replace core routes.

    Mirrors how LatentFlow reads ``LATENTFLOW_MODULE_CORE_ROUTE_OVERRIDES``: a comma-separated
    list of module folder names. It is read once, when the module is imported at server startup."""
    listed = {item.strip() for item in os.environ.get(CORE_OVERRIDES_ENV, "").split(",")}
    return MODULE_FOLDER in listed


class ScanBody(BaseModel):
    comfy_models_dir: str = ""
    mapping: dict[str, dict[str, str]] | None = None


class SaveBody(BaseModel):
    comfy_models_dir: str | None = None
    hf_home: str | None = None
    extra_llm_dirs: list[str] | None = None
    symlink_workspace_models: bool | None = None
    mapping: dict[str, dict[str, str]] | None = None


class AutoMapBody(BaseModel):
    comfy_models_dir: str | None = None
    hf_home: str | None = None
    symlink_workspace_models: bool | None = None
    preserve_existing: bool = True
    family_filter: str = ""


def _active_workspace_dir() -> Path:
    main_mod = sys.modules.get("latentflow.main")
    return Path(getattr(main_mod, "WORKSPACE_DIR", WORKSPACE_DIR))


def _clean_workspace_rel(raw_in: str | None) -> str:
    raw = (raw_in or "").strip().replace("\\", "/")
    for prefix in ("./workspace/", "workspace/", "./workspace", "workspace"):
        if raw == prefix:
            raw = ""
            break
        if raw.startswith(prefix):
            raw = raw[len(prefix) :]
            break
    return raw.strip("/")


def _resolve_mapped_models_target(rel: str) -> tuple[str, Path] | None:
    """When ``workspace/models`` is a symlink, safely resolve ``models/...`` inside its target while blocking ``..``."""
    ws_dir = _active_workspace_dir()
    ws_models = ws_dir / "models"
    if not ws_models.is_symlink():
        return None

    clean = _clean_workspace_rel(rel)
    if clean != "models" and not clean.startswith("models/"):
        return None
    parts = PurePosixPath(clean).parts
    if any(p in ("..", "") for p in parts):
        raise HTTPException(status_code=403, detail="Path traversal is forbidden.")

    models_root = ws_models.resolve()
    sub_parts = parts[1:]
    candidate = models_root.joinpath(*sub_parts)
    resolved = candidate.resolve()
    if resolved != models_root and not resolved.is_relative_to(models_root):
        parent_res = candidate.parent.resolve()
        if parent_res != models_root and not parent_res.is_relative_to(models_root):
            raise HTTPException(status_code=403, detail="Access outside mapped models directory is forbidden.")
    return "/".join(parts), resolved


@router.get("/state")
def get_mapper_state() -> dict[str, Any]:
    return get_full_state()


@router.post("/scan")
def post_scan(body: ScanBody) -> dict[str, Any]:
    return {"slots": scan_slots(comfy_dir=body.comfy_models_dir, current_map=body.mapping)}


@router.post("/save")
def post_save(body: SaveBody) -> dict[str, Any]:
    return save_mapper_state(
        comfy_models_dir=body.comfy_models_dir,
        hf_home=body.hf_home,
        extra_llm_dirs=body.extra_llm_dirs,
        symlink_workspace_models=body.symlink_workspace_models,
        mapping=body.mapping,
    )


@router.post("/auto-map")
def post_auto_map(body: AutoMapBody) -> dict[str, Any]:
    merged, added = build_auto_mapping(
        comfy_dir=body.comfy_models_dir,
        preserve_existing=body.preserve_existing,
        family_filter=body.family_filter,
    )
    state = save_mapper_state(
        comfy_models_dir=body.comfy_models_dir,
        hf_home=body.hf_home,
        symlink_workspace_models=body.symlink_workspace_models,
        mapping=merged,
    )
    return {"added": added, "state": state}


@router.get("/fs/browse")
@core_fs_router.get("/api/fs/browse")
def browse_with_mapped_models(path: str = "") -> dict[str, Any]:
    ws_dir = _active_workspace_dir()
    mapped = _resolve_mapped_models_target(path)
    if mapped is None:
        res = sys.modules["latentflow.main"].browse_workspace_fs(path=path)
        if _clean_workspace_rel(path) == "" and (ws_dir / "models").is_symlink():
            if not any(d.get("name") == "models" for d in res.get("dirs", [])):
                try:
                    st = (ws_dir / "models").stat()
                    res["dirs"].insert(
                        0,
                        {
                            "name": "models",
                            "rel_path": "models",
                            "workspace_path": "./workspace/models",
                            "modified_at": st.st_mtime,
                        },
                    )
                except OSError:
                    pass
        return res

    rel_curr, target = mapped
    if target.is_file():
        target = target.parent
        rel_curr = str(PurePosixPath(rel_curr).parent)
    if not target.exists():
        raise HTTPException(status_code=404, detail=f"Mapped models path not found: {rel_curr}")

    parent_rel = "" if rel_curr == "models" else str(PurePosixPath(rel_curr).parent)
    dirs: list[dict[str, Any]] = []
    files: list[dict[str, Any]] = []
    try:
        for entry in sorted(target.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower())):
            if entry.name.startswith(".") or entry.suffix.lower() == ".db":
                continue
            try:
                st = entry.stat()
            except OSError:
                continue
            child_rel = f"{rel_curr}/{entry.name}"
            if entry.is_dir():
                dirs.append(
                    {
                        "name": entry.name,
                        "rel_path": child_rel,
                        "workspace_path": f"./workspace/{child_rel}",
                        "modified_at": st.st_mtime,
                    }
                )
            elif entry.is_file():
                files.append(
                    {
                        "name": entry.name,
                        "rel_path": child_rel,
                        "workspace_path": f"./workspace/{child_rel}",
                        "size_mb": round(st.st_size / (1024 * 1024), 2),
                        "modified_at": st.st_mtime,
                    }
                )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Failed to list mapped models directory: {exc}") from exc

    return {
        "current_rel": rel_curr,
        "workspace_path": f"./workspace/{rel_curr}",
        "parent_rel": parent_rel,
        "shortcuts": [
            {"label": "Workspace", "rel": ""},
            {"label": "Models", "rel": "models"},
            {"label": "Datasets", "rel": "datasets"},
            {"label": "Runs / LoRAs", "rel": "runs"},
            {"label": "Plato's Keys", "rel": "platos_keys"},
            {"label": "Cache", "rel": "cache"},
        ],
        "dirs": dirs[:200],
        "files": files[:300],
    }


@router.get("/fs/preview")
@core_fs_router.get("/api/fs/preview")
def preview_with_mapped_models(path: str):
    mapped = _resolve_mapped_models_target(path)
    if mapped is None:
        return sys.modules["latentflow.main"].preview_workspace_file(path=path)
    _, target = mapped
    if not target.exists() or not target.is_file():
        raise HTTPException(status_code=404, detail="File not found.")
    ext = target.suffix.lower()
    if ext in {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".svg", ".mp4", ".webm", ".mov", ".wav", ".mp3", ".flac", ".ogg"}:
        return FileResponse(str(target))
    if ext in {".txt", ".json", ".jsonl", ".md", ".yaml", ".yml", ".toml", ".py", ".log", ".csv", ".sh", ".ini", ".cfg"}:
        raw_bytes = target.stat().st_size
        max_chars = 262144
        full = target.read_text(encoding="utf-8", errors="ignore")
        return {
            "kind": "text",
            "name": target.name,
            "content": full[:max_chars],
            "truncated": len(full) > max_chars,
            "size_bytes": raw_bytes,
        }
    raise HTTPException(status_code=400, detail=f"Preview not supported for {ext or 'this file type'}.")


@router.get("/fs/download")
@core_fs_router.get("/api/fs/download")
def download_with_mapped_models(path: str):
    mapped = _resolve_mapped_models_target(path)
    if mapped is None:
        return sys.modules["latentflow.main"].download_workspace_file(path=path)
    _, target = mapped
    if not target.exists() or not target.is_file():
        raise HTTPException(status_code=404, detail="File not found.")
    return FileResponse(str(target), filename=target.name)


def _inspect_model_file(path: str, fallback) -> dict[str, Any]:
    """Describe a model file; paths inside a symlinked ``workspace/models`` are resolved in its target."""
    mapped = _resolve_mapped_models_target(path)
    if mapped is not None:
        _, target = mapped
        if target.suffix.lower() not in READERS or not target.is_file():
            raise HTTPException(status_code=404, detail="Model file not found in mapped models directory.")
        try:
            return describe(target)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
    return fallback(path)


@router.get("/fs/inspect")
def inspect_with_mapped_models(path: str) -> dict[str, Any]:
    """Namespaced, symlink-aware equivalent of core's ``GET /api/model-files/inspect``."""
    core_contents = getattr(model_files_mod, "_lf_model_mapper_orig_contents", model_files_mod.contents)
    return _inspect_model_file(path, core_contents)


def install_model_files_symlink_hook() -> None:
    """Allow core's /api/model-files/inspect to inspect model files inside a symlinked workspace/models.

    This changes a core endpoint in place, so ``__init__.py`` only calls it when the operator
    opted in (``core_overrides_enabled``)."""
    if getattr(model_files_mod, "_lf_symlink_models_hooked", False):
        return
    model_files_mod._lf_symlink_models_hooked = True
    orig_contents = model_files_mod.contents
    model_files_mod._lf_model_mapper_orig_contents = orig_contents

    def symlink_aware_contents(path: str) -> dict[str, Any]:
        return _inspect_model_file(path, orig_contents)

    model_files_mod.contents = symlink_aware_contents
    for r in model_files_mod.router.routes:
        if getattr(r, "path", "") == "/api/model-files/inspect":
            r.endpoint = symlink_aware_contents
            if hasattr(r, "dependant"):
                r.dependant.call = symlink_aware_contents
