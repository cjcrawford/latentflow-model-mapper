"""Core engine for mapping local/ComfyUI model files to LatentFlow's ``workspace/local_files.json``,
managing the ``workspace/models`` symlink, and synchronizing ``HF_HOME`` at runtime."""

from __future__ import annotations

import fnmatch
import json
import logging
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from latentflow.ai_loop.integrations import load_raw_config, save_config
from latentflow.core.database import REPO_ROOT as LATENTFLOW_ROOT
from latentflow.core.database import db_get_config, db_set_config, init_db
from latentflow.models.common.local_files import map_file

logger = logging.getLogger("latentflow.custom_modules.model_mapper")

# The LatentFlow checkout, taken from core rather than from this file's location, so the module
# works from both custom_modules/ and workspace/custom_modules/.
REPO_ROOT = Path(LATENTFLOW_ROOT)
WORKSPACE_DIR = REPO_ROOT / "workspace"
CONFIG_KEY = "custom_module:model_mapper"


@dataclass(frozen=True)
class ModelSlot:
    family: str
    component: str
    repo: str
    key: str  # file path in repo, or folder name ("transformer", "vae", "text_encoder", "")
    kind: str  # "file" or "folder"
    subdirs: tuple[str, ...]
    patterns: tuple[str, ...]
    preferred: tuple[str, ...] = ()
    optional: bool = False
    notes: str = ""


MODEL_SLOTS: tuple[ModelSlot, ...] = (
    # --- MiniMax-H3-Image ---
    ModelSlot(
        family="MiniMax-H3-Image",
        component="DiT Transformer (33B)",
        repo="Comfy-Org/MiniMax-H3-Image",
        key="diffusion_models/minimax_h3_image_pruned_int8_convrot.safetensors",
        kind="file",
        subdirs=("diffusion_models", "unet", ""),
        patterns=("*minimax_h3_image*.safetensors",),
        preferred=("minimax_h3_image_pruned_int8_convrot.safetensors",),
        notes="Pruned Int8-ConvRot or BF16 DiT checkpoint.",
    ),
    ModelSlot(
        family="MiniMax-H3-Image",
        component="Prompt Encoder (Qwen3-VL-32B L50)",
        repo="Comfy-Org/MiniMax-H3",
        key="text_encoders/qwen3vl_32b_minimax_h3_int8_convrot.safetensors",
        kind="file",
        subdirs=("text_encoders", "clip", ""),
        patterns=("*qwen3vl_32b_minimax_h3*.safetensors",),
        preferred=(
            "qwen3vl_32b_minimax_h3_int8_convrot.safetensors",
            "qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors",
        ),
        notes="Shared by H3-Image & H3-Video. Supports both int8_convrot and nvfp4_awq.",
    ),
    ModelSlot(
        family="MiniMax-H3-Image",
        component="2D Image AutoEncoder (VAE)",
        repo="MiniMaxAI/MiniMax-H3-Image",
        key="vae/diffusion_pytorch_model.safetensors",
        kind="file",
        subdirs=("vae", ""),
        patterns=("*minimax_h3*image*vae*.safetensors", "*h3_image_vae*.safetensors"),
        notes="Full 24ch 16x CNN+ViT image VAE (auto-downloads into HF_HOME if unmapped).",
    ),
    ModelSlot(
        family="MiniMax-H3-Image",
        component="De-Distillation Training Adapter",
        repo="ostris/minimax_h3_training_adapter",
        key="minimax_h3_image_training_adapter_v1.safetensors",
        kind="file",
        subdirs=("loras", ""),
        patterns=("*minimax_h3_image_training_adapter*.safetensors",),
        optional=True,
        notes="Frozen training-only adapter (auto-downloads into HF_HOME if unmapped).",
    ),
    # --- MiniMax-H3-Video ---
    ModelSlot(
        family="MiniMax-H3-Video",
        component="Ref2VA DiT (33B Video+Audio)",
        repo="Comfy-Org/MiniMax-H3",
        key="diffusion_models/minimax_h3_ref2va_pruned_int8_convrot.safetensors",
        kind="file",
        subdirs=("diffusion_models", "unet", ""),
        patterns=("*minimax_h3_ref2va*.safetensors", "*minimax-h3*ref2va*.safetensors"),
        preferred=("minimax_h3_ref2va_pruned_int8_convrot.safetensors",),
    ),
    ModelSlot(
        family="MiniMax-H3-Video",
        component="FL2VA DiT (33B First/Last Video+Audio)",
        repo="Comfy-Org/MiniMax-H3",
        key="diffusion_models/minimax_h3_fl2va_pruned_int8_convrot.safetensors",
        kind="file",
        subdirs=("diffusion_models", "unet", ""),
        patterns=("*minimax_h3_fl2va*.safetensors",),
        preferred=("minimax_h3_fl2va_pruned_int8_convrot.safetensors",),
    ),
    ModelSlot(
        family="MiniMax-H3-Video",
        component="3D Video VAE",
        repo="Comfy-Org/MiniMax-H3",
        key="vae/minimax_h3_video_vae_fp16.safetensors",
        kind="file",
        subdirs=("vae", ""),
        patterns=("*minimax_h3_video_vae*.safetensors",),
        preferred=("minimax_h3_video_vae_fp16.safetensors",),
    ),
    ModelSlot(
        family="MiniMax-H3-Video",
        component="Stereo Audio VAE",
        repo="Comfy-Org/MiniMax-H3",
        key="vae/minimax_h3_audio_vae_fp32.safetensors",
        kind="file",
        subdirs=("vae", "audio_encoders", ""),
        patterns=("*minimax_h3_audio_vae*.safetensors",),
        preferred=("minimax_h3_audio_vae_fp32.safetensors",),
    ),
    ModelSlot(
        family="MiniMax-H3-Video",
        component="Ref2VA Training Adapter",
        repo="ostris/minimax_h3_training_adapter",
        key="minimax_h3_ref2va_training_adapter_v3.safetensors",
        kind="file",
        subdirs=("loras", ""),
        patterns=("*minimax_h3_ref2va_training_adapter*.safetensors",),
        preferred=("minimax_h3_ref2va_training_adapter_v3.safetensors",),
        optional=True,
    ),
    ModelSlot(
        family="MiniMax-H3-Video",
        component="FL2VA Training Adapter",
        repo="ostris/minimax_h3_training_adapter",
        key="minimax_h3_training_adapter_v3.safetensors",
        kind="file",
        subdirs=("loras", ""),
        patterns=("*minimax_h3_training_adapter_v*.safetensors",),
        preferred=("minimax_h3_training_adapter_v3.safetensors",),
        optional=True,
    ),
    # --- Qwen-Image-2.1 ---
    ModelSlot(
        family="Qwen-Image-2.1",
        component="DiT Transformer (7B RGBA)",
        repo="Qwen/Qwen-Image-2.1",
        key="transformer",
        kind="folder",
        subdirs=("diffusion_models", "unet", ""),
        patterns=("*qwen_image_2.1*.safetensors",),
        preferred=("qwen_image_2.1_int8_convrot.safetensors",),
        notes="Folder-level mapping: single-file ComfyUI weights + Hub config.",
    ),
    ModelSlot(
        family="Qwen-Image-2.1",
        component="Prompt Encoder (Qwen3-VL-8B)",
        repo="Qwen/Qwen-Image-2.1",
        key="text_encoder",
        kind="folder",
        subdirs=("text_encoders", "clip", ""),
        patterns=("*qwen3vl_8b*.safetensors",),
        preferred=("qwen3vl_8b_int8_convrot.safetensors", "qwen3vl_8b_fp8_scaled.safetensors"),
    ),
    ModelSlot(
        family="Qwen-Image-2.1",
        component="64ch RGBA AutoEncoder (VAE)",
        repo="Qwen/Qwen-Image-2.1",
        key="vae",
        kind="folder",
        subdirs=("vae", ""),
        patterns=("*qwen_image_2.1_vae*.safetensors",),
        preferred=("qwen_image_2.1_vae_bf16.safetensors",),
    ),
    # --- FLUX.2-Klein ---
    ModelSlot(
        family="FLUX.2-Klein",
        component="FLUX.2-Klein-9B Transformer",
        repo="black-forest-labs/FLUX.2-klein-base-9B",
        key="flux-2-klein-base-9b.safetensors",
        kind="file",
        subdirs=("diffusion_models", "unet", ""),
        patterns=("*flux*2*klein*9b*.safetensors",),
        preferred=("flux-2-klein-9b.safetensors", "flux-2-klein-base-9b.safetensors"),
        optional=True,
    ),
    ModelSlot(
        family="FLUX.2-Klein",
        component="FLUX.2-Klein-4B Transformer",
        repo="black-forest-labs/FLUX.2-klein-base-4B",
        key="flux-2-klein-base-4b.safetensors",
        kind="file",
        subdirs=("diffusion_models", "unet", ""),
        patterns=("*flux*2*klein*4b*.safetensors",),
        preferred=("flux-2-klein-base-4b.safetensors", "flux-2-klein-4b-fp8.safetensors"),
        optional=True,
    ),
    ModelSlot(
        family="FLUX.2-Klein",
        component="FLUX.2 32ch AutoEncoder",
        repo="Comfy-Org/flux2-dev",
        key="split_files/vae/flux2-vae.safetensors",
        kind="file",
        subdirs=("vae", ""),
        patterns=("flux2-vae.safetensors",),
        preferred=("flux2-vae.safetensors",),
        optional=True,
    ),
    # --- MOSS-Image ---
    ModelSlot(
        family="MOSS-Image",
        component="MOSS-Image SFT Transformer",
        repo="OpenMOSS-Team/MOSS-Image-SFT",
        key="transformer",
        kind="folder",
        subdirs=("diffusion_models", "unet", ""),
        patterns=("*moss_image*.safetensors",),
        preferred=("moss_image_sft_int8_convrot.safetensors",),
        optional=True,
    ),
    ModelSlot(
        family="MOSS-Image",
        component="Qwen3.5-9B Text Encoder",
        repo="OpenMOSS-Team/MOSS-Image-SFT",
        key="text_encoder",
        kind="folder",
        subdirs=("text_encoders", "clip", ""),
        patterns=("qwen3.5_9b_int8_convrot.safetensors", "qwen3.5_9b_bf16.safetensors"),
        preferred=("qwen3.5_9b_int8_convrot.safetensors",),
        optional=True,
    ),
    ModelSlot(
        family="MOSS-Image",
        component="MOSS Small Decoder VAE",
        repo="OpenMOSS-Team/MOSS-Image-SFT",
        key="vae/diffusion_pytorch_model.safetensors",
        kind="file",
        subdirs=("vae", ""),
        patterns=("flux2-vae_small.safetensors",),
        preferred=("flux2-vae_small.safetensors",),
        optional=True,
    ),
)

DEFAULT_MAPPER_SETTINGS: dict[str, Any] = {
    "comfy_models_dir": "",
    "hf_home": "",
    "extra_llm_dirs": [],
    "symlink_workspace_models": True,
}


def load_mapper_settings() -> dict[str, Any]:
    init_db()
    saved = db_get_config(CONFIG_KEY)
    out = dict(DEFAULT_MAPPER_SETTINGS)
    if isinstance(saved, dict):
        out.update(saved)
    if not out["comfy_models_dir"]:
        integ = load_raw_config().get("huggingface", {})
        candidate = str(integ.get("models_dir") or "").strip()
        if candidate and candidate != "./workspace/models":
            out["comfy_models_dir"] = candidate
    if not out["hf_home"] and os.environ.get("HF_HOME"):
        out["hf_home"] = os.environ["HF_HOME"]
    return out


def apply_hf_home(hf_home: str) -> str:
    """Update both process environment and huggingface_hub runtime cache constants in-place."""
    cleaned = str(hf_home or "").strip()
    if not cleaned:
        from huggingface_hub import constants

        return str(constants.HF_HUB_CACHE)

    resolved = str(Path(cleaned).expanduser())
    hub_cache = str(Path(resolved) / "hub")
    os.environ["HF_HOME"] = resolved
    os.environ["HF_HUB_CACHE"] = hub_cache
    os.environ["HUGGINGFACE_HUB_CACHE"] = hub_cache
    try:
        from huggingface_hub import constants

        constants.HF_HOME = resolved
        constants.HF_HUB_CACHE = hub_cache
        constants.HUGGINGFACE_HUB_CACHE = hub_cache
    except Exception as exc:
        logger.warning("[model_mapper] Could not patch huggingface_hub constants: %s", exc)
    return hub_cache


def sync_workspace_symlink(comfy_dir: str, enabled: bool) -> dict[str, str]:
    """Point workspace/models (or workspace/models/comfy if non-empty) at comfy_dir."""
    ws_models = WORKSPACE_DIR / "models"
    if not enabled or not comfy_dir:
        return {"status": "unchanged", "target": str(ws_models)}
    source = Path(comfy_dir).expanduser()
    if not source.is_dir():
        return {"status": "missing_source", "target": str(source)}
    source_resolved = source.resolve()
    WORKSPACE_DIR.mkdir(parents=True, exist_ok=True)

    if ws_models.is_symlink():
        if ws_models.resolve() != source_resolved:
            ws_models.unlink()
            ws_models.symlink_to(source_resolved)
        return {"status": "symlinked", "link": str(ws_models), "target": str(source_resolved)}

    if not ws_models.exists():
        ws_models.symlink_to(source_resolved)
        return {"status": "symlinked", "link": str(ws_models), "target": str(source_resolved)}

    # Existing real directory: replace if empty, otherwise create workspace/models/comfy symlink
    entries = list(ws_models.iterdir())
    if not entries:
        ws_models.rmdir()
        ws_models.symlink_to(source_resolved)
        return {"status": "symlinked", "link": str(ws_models), "target": str(source_resolved)}

    sublink = ws_models / "comfy"
    if sublink.is_symlink() or not sublink.exists():
        if sublink.is_symlink():
            sublink.unlink()
        sublink.symlink_to(source_resolved)
        return {"status": "sublinked", "link": str(sublink), "target": str(source_resolved)}
    return {"status": "kept_non_empty", "link": str(ws_models), "target": str(source_resolved)}


def read_local_files_map() -> dict[str, dict[str, str]]:
    path = map_file()
    if not path.is_file():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            return {
                str(repo): {str(k): str(v) for k, v in entries.items()}
                for repo, entries in raw.items()
                if isinstance(entries, dict)
            }
    except Exception as exc:
        logger.warning("[model_mapper] Failed reading %s: %s", path, exc)
    return {}


def write_local_files_map(mapping: dict[str, dict[str, str]]) -> Path:
    path = map_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    cleaned: dict[str, dict[str, str]] = {}
    for repo, entries in sorted(mapping.items()):
        if not isinstance(entries, dict):
            continue
        valid = {str(k).strip("/"): str(v).strip() for k, v in entries.items() if str(v).strip()}
        if valid:
            cleaned[repo] = valid
    path.write_text(json.dumps(cleaned, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return path


def _find_candidates(base_dir: Path, slot: ModelSlot) -> list[dict[str, Any]]:
    if not base_dir.is_dir():
        return []
    seen: set[Path] = set()
    matches: list[Path] = []
    search_roots = [base_dir / sub if sub else base_dir for sub in slot.subdirs]
    for root in search_roots:
        if not root.is_dir():
            continue
        iterator = root.rglob("*.safetensors") if root != base_dir else root.glob("*.safetensors")
        for sf in iterator:
            try:
                if not sf.is_file():
                    continue
                low = sf.name.lower()
                if any(fnmatch.fnmatch(low, pat.lower()) for pat in slot.patterns):
                    resolved = sf.resolve()
                    if resolved not in seen:
                        seen.add(resolved)
                        matches.append(sf)
            except OSError:
                continue

    pref_lower = [p.lower() for p in slot.preferred]

    def sort_key(p: Path) -> tuple[int, str]:
        low = p.name.lower()
        rank = pref_lower.index(low) if low in pref_lower else len(pref_lower)
        return (rank, low)

    matches.sort(key=sort_key)
    out = []
    for p in matches:
        try:
            size_gb = round(p.stat().st_size / (1024**3), 2)
        except OSError:
            size_gb = 0.0
        out.append({"path": str(p), "name": p.name, "size_gb": size_gb})
    return out


def _in_hf_cache(repo: str, key: str, kind: str) -> bool:
    try:
        from huggingface_hub import try_to_load_from_cache

        if kind == "file":
            return isinstance(try_to_load_from_cache(repo, key), str)
        from huggingface_hub.constants import HF_HUB_CACHE

        repo_dir = Path(HF_HUB_CACHE) / f"models--{repo.replace('/', '--')}" / "snapshots"
        if not repo_dir.is_dir():
            return False
        pattern = f"{key}/*.safetensors" if key else "*.safetensors"
        return any(snap.glob(pattern) for snap in repo_dir.iterdir() if snap.is_dir())
    except Exception:
        return False


def scan_slots(comfy_dir: str | None = None, current_map: dict[str, dict[str, str]] | None = None) -> list[dict[str, Any]]:
    settings = load_mapper_settings()
    base = Path(comfy_dir if comfy_dir is not None else settings.get("comfy_models_dir", "")).expanduser()
    mapping = current_map if current_map is not None else read_local_files_map()
    rows: list[dict[str, Any]] = []

    for slot in MODEL_SLOTS:
        candidates = _find_candidates(base, slot) if str(base) and str(base) != "." else []
        mapped_path = mapping.get(slot.repo, {}).get(slot.key.strip("/"), "")
        mapped_exists = bool(mapped_path and Path(mapped_path).expanduser().is_file())
        cached = _in_hf_cache(slot.repo, slot.key, slot.kind)

        if mapped_exists:
            status = "mapped"
        elif mapped_path and not mapped_exists:
            status = "broken"
        elif candidates:
            status = "available_unmapped"
        elif cached:
            status = "hf_cached"
        else:
            status = "missing_optional" if slot.optional else "missing"

        dl_target = slot.key if slot.kind == "file" else f"--include '{slot.key}/*'"
        hf_cmd = (
            f"hf download {slot.repo} {slot.key}"
            if slot.kind == "file"
            else f"hf download {slot.repo} {dl_target}"
        )

        rows.append(
            {
                "family": slot.family,
                "component": slot.component,
                "repo": slot.repo,
                "key": slot.key.strip("/"),
                "kind": slot.kind,
                "optional": slot.optional,
                "notes": slot.notes,
                "mapped_path": mapped_path,
                "mapped_exists": mapped_exists,
                "hf_cached": cached,
                "status": status,
                "candidates": candidates,
                "recommended_path": candidates[0]["path"] if candidates else "",
                "hf_download_cmd": hf_cmd,
            }
        )
    return rows


def build_auto_mapping(
    comfy_dir: str | None = None,
    preserve_existing: bool = True,
    family_filter: str = "",
) -> tuple[dict[str, dict[str, str]], int]:
    existing = read_local_files_map() if preserve_existing else {}
    merged: dict[str, dict[str, str]] = {r: dict(e) for r, e in existing.items()}
    added = 0
    for row in scan_slots(comfy_dir=comfy_dir, current_map=merged):
        if family_filter and row["family"].lower() != family_filter.lower():
            continue
        current = merged.get(row["repo"], {}).get(row["key"], "")
        if current and Path(current).expanduser().is_file():
            continue
        if row["recommended_path"]:
            merged.setdefault(row["repo"], {})[row["key"]] = row["recommended_path"]
            added += 1
    return merged, added


def save_mapper_state(
    *,
    comfy_models_dir: str | None = None,
    hf_home: str | None = None,
    extra_llm_dirs: list[str] | None = None,
    symlink_workspace_models: bool | None = None,
    mapping: dict[str, dict[str, str]] | None = None,
) -> dict[str, Any]:
    settings = load_mapper_settings()
    if comfy_models_dir is not None:
        settings["comfy_models_dir"] = comfy_models_dir.strip()
    if hf_home is not None:
        settings["hf_home"] = hf_home.strip()
    if extra_llm_dirs is not None:
        settings["extra_llm_dirs"] = [str(p).strip() for p in extra_llm_dirs if str(p).strip()]
    if symlink_workspace_models is not None:
        settings["symlink_workspace_models"] = bool(symlink_workspace_models)

    init_db()
    db_set_config(CONFIG_KEY, settings)

    # Sync Integrations display paths too so UI stays consistent
    integ_patch: dict[str, Any] = {}
    if settings["comfy_models_dir"]:
        integ_patch["models_dir"] = settings["comfy_models_dir"]
    if settings["hf_home"]:
        integ_patch["cache_dir"] = settings["hf_home"]
    if integ_patch:
        save_config({"huggingface": integ_patch})

    active_hub_cache = apply_hf_home(settings["hf_home"])
    symlink_info = sync_workspace_symlink(settings["comfy_models_dir"], bool(settings["symlink_workspace_models"]))

    if mapping is not None:
        write_local_files_map(mapping)

    return get_full_state(active_hub_cache=active_hub_cache, symlink_info=symlink_info)


def get_full_state(
    *,
    active_hub_cache: str | None = None,
    symlink_info: dict[str, str] | None = None,
) -> dict[str, Any]:
    settings = load_mapper_settings()
    if active_hub_cache is None:
        active_hub_cache = apply_hf_home(settings.get("hf_home", ""))
    ws_models = WORKSPACE_DIR / "models"
    if symlink_info is None:
        symlink_info = {
            "status": "symlinked" if ws_models.is_symlink() else ("directory" if ws_models.exists() else "none"),
            "link": str(ws_models),
            "target": str(ws_models.resolve()) if ws_models.exists() else "",
        }
    mapping = read_local_files_map()
    slots = scan_slots(comfy_dir=settings.get("comfy_models_dir", ""), current_map=mapping)
    return {
        "settings": settings,
        "local_files_path": str(map_file()),
        "active_hf_hub_cache": active_hub_cache,
        "workspace_models": symlink_info,
        "mapping": mapping,
        "slots": slots,
    }


def startup_apply() -> None:
    """Apply saved HF_HOME and workspace/models symlink on FastAPI startup."""
    try:
        settings = load_mapper_settings()
        if settings.get("hf_home"):
            apply_hf_home(settings["hf_home"])
        if settings.get("comfy_models_dir") and settings.get("symlink_workspace_models"):
            sync_workspace_symlink(settings["comfy_models_dir"], True)
    except Exception as exc:
        logger.warning("[model_mapper] Startup apply skipped: %s", exc)
