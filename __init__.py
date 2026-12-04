"""LatentFlow Custom Module: Model Path Mapper (`model_mapper`), plugin API 1.x.

Registers via LatentFlow's custom_modules lifecycle (docs/CUSTOM_MODULES.md in LatentFlow):
- `register_module_router`: REST API under `/api/custom-modules/model-mapper/`, including
  symlink-aware `fs/browse`, `fs/preview`, `fs/download` and `fs/inspect`
- `register_ui_extension` + `web/index.js`: "Model Mapper" top bar button, modal and Node Inspector widget
- `@register_node` + `@executor`: `model_path_mapper` workflow node
- Assistant tools: `scan_local_model_mappings`, `apply_auto_model_mappings`

Operator opt-in: with `LATENTFLOW_MODULE_CORE_ROUTE_OVERRIDES=model_mapper` the module also
replaces core's `GET /api/fs/browse`, `/api/fs/preview`, `/api/fs/download` and hooks
`/api/model-files/inspect`, so the Studio's own file browser can look inside a symlinked
`workspace/models`. Without it no core route is touched.

Trust note: this code runs inside the LatentFlow backend with full privileges.
"""

from __future__ import annotations

import sys
from typing import Any

import latentflow.assistant.tools as assistant_tools_mod
from latentflow.assistant.tools.base import Tool, text
from latentflow.core.custom_modules import UIExtensionSpec, register_module_router, register_ui_extension
from latentflow.core.registry import BaseNode, NodeRegistry, register_node
from latentflow.core.types import GraphNode, NodeSpec, ParamSpec, PortSpec, PortType
from latentflow.execution.core import ExecutionContext, NodeResult, executor, implemented_node_types

from .api import core_fs_router, core_overrides_enabled, install_model_files_symlink_hook, router
from .mapper import build_auto_mapping, get_full_state, save_mapper_state, startup_apply

register_module_router(router)
# Core route overrides are an explicit operator opt-in; by default the router is never registered,
# so the loader has nothing to refuse and records no warning.
CORE_OVERRIDES = core_overrides_enabled()
if CORE_OVERRIDES:
    register_module_router(core_fs_router)
register_ui_extension(
    UIExtensionSpec(
        id="model_mapper",
        title="Model Mapper",
        subtitle="Map ComfyUI & local checkpoints (workspace/local_files.json) and sync HF_HOME",
        icon="database",
        accent="#38bdf8",
        slot="topbar",
        max_width="1080px",
    )
)


if NodeRegistry.get("model_path_mapper") is None:

    @register_node
    class ModelPathMapperNode(BaseNode):
        spec = NodeSpec(
            type="model_path_mapper",
            title="Model Path Mapper",
            category="Models",
            icon="database",
            accent="#38bdf8",
            description=(
                "Scans a local ComfyUI / shared models directory, syncs HF_HOME and the workspace/models "
                "symlink, and verifies or writes workspace/local_files.json so training backends load "
                "existing weights with zero duplicate downloads."
            ),
            inputs=[],
            outputs=[
                PortSpec(id="report", label="Mapping Summary", port_type=PortType.TENSOR),
            ],
            params=[
                ParamSpec(
                    name="comfy_models_dir",
                    label="ComfyUI / Local Models Dir",
                    kind="string",
                    default="",
                    placeholder="/path/to/ComfyUI/models",
                    description=(
                        "Root directory containing diffusion_models/, text_encoders/, vae/, and loras/. "
                        "Empty = use the directory saved in the Model Mapper modal."
                    ),
                ),
                ParamSpec(
                    name="hf_home",
                    label="Hugging Face Cache ($HF_HOME)",
                    kind="string",
                    default="",
                    placeholder="~/.cache/huggingface",
                    description=(
                        "Hugging Face cache directory for missing configs, tokenizers, or unmapped weights. "
                        "Empty = keep the saved value (or the server's $HF_HOME)."
                    ),
                ),
                ParamSpec(
                    name="family_filter",
                    label="Target Family",
                    kind="select",
                    default="All",
                    options=[
                        "All",
                        "MiniMax-H3-Image",
                        "MiniMax-H3-Video",
                        "Qwen-Image-2.1",
                        "FLUX.2-Klein",
                        "MOSS-Image",
                    ],
                    option_help={
                        "All": "Check and map every supported LatentFlow model family.",
                        "MiniMax-H3-Image": "33B MiniMax-H3-Image DiT, Qwen3-VL-32B prompt encoder, 2D VAE, and adapter.",
                        "MiniMax-H3-Video": "33B MiniMax-H3 Ref2VA & FL2VA DiTs, 3D video VAE, audio VAE, and adapters.",
                        "Qwen-Image-2.1": "7B Qwen-Image-2.1 DiT, Qwen3-VL-8B prompt encoder, and 64ch RGBA VAE.",
                        "FLUX.2-Klein": "FLUX.2-Klein 4B/9B transformers and 32ch autoencoder.",
                        "MOSS-Image": "MOSS-Image SFT transformer, Qwen3.5-9B text encoder, and small decoder VAE.",
                    },
                    description="Filter verification and auto-mapping to a single model family or check all.",
                ),
                ParamSpec(
                    name="auto_apply",
                    label="Auto-Write local_files.json",
                    kind="boolean",
                    default=True,
                    description="Automatically map discovered local checkpoints into workspace/local_files.json when run.",
                ),
                ParamSpec(
                    name="symlink_workspace",
                    label="Symlink workspace/models",
                    kind="boolean",
                    default=True,
                    description="Link ./workspace/models to the ComfyUI models directory.",
                ),
            ],
        )


if "model_path_mapper" not in implemented_node_types():

    @executor("model_path_mapper")
    async def _run_model_path_mapper(
        node: GraphNode, inputs: dict[str, Any], ctx: ExecutionContext
    ) -> NodeResult:
        # An empty parameter means "use what is saved in the Model Mapper modal": pass None so the
        # saved settings are neither overridden for this run nor overwritten with an empty value.
        comfy_dir = str(node.params.get("comfy_models_dir") or "").strip() or None
        hf_home = str(node.params.get("hf_home") or "").strip() or None
        family = str(node.params.get("family_filter") or "All").strip()
        family_arg = "" if family == "All" else family
        auto_apply = bool(node.params.get("auto_apply", True))
        symlink_ws = bool(node.params.get("symlink_workspace", True))

        added = 0
        if auto_apply:
            merged, added = build_auto_mapping(comfy_dir=comfy_dir, preserve_existing=True, family_filter=family_arg)
            state = save_mapper_state(
                comfy_models_dir=comfy_dir,
                hf_home=hf_home,
                symlink_workspace_models=symlink_ws,
                mapping=merged,
            )
        else:
            state = save_mapper_state(
                comfy_models_dir=comfy_dir,
                hf_home=hf_home,
                symlink_workspace_models=symlink_ws,
            )

        slots = [
            s for s in state["slots"] if not family_arg or s["family"].lower() == family_arg.lower()
        ]
        ready = sum(1 for s in slots if s["status"] in ("mapped", "hf_cached"))
        missing_req = [f"{s['family']}: {s['component']}" for s in slots if s["status"] == "missing"]
        await ctx.log(
            "info",
            f"[ModelMapper] {ready}/{len(slots)} components ready (+{added} newly mapped). "
            f"HF_HUB_CACHE={state['active_hf_hub_cache']}",
        )
        return NodeResult(
            values={"report": state},
            label="Mapped",
            value=f"{ready}/{len(slots)} ready",
            details={
                "local_files_json": state["local_files_path"],
                "hf_hub_cache": state["active_hf_hub_cache"],
                "workspace_models_link": state["workspace_models"].get("status", ""),
                "newly_mapped": added,
                "missing_required": missing_req,
            },
        )


def _register_assistant_tools() -> None:
    if getattr(assistant_tools_mod, "_lf_model_mapper_patched", False):
        return
    assistant_tools_mod._lf_model_mapper_patched = True
    orig_available = assistant_tools_mod.available_tools

    async def _scan_tool(comfy_models_dir: str = "") -> dict[str, Any]:
        st = get_full_state()
        if comfy_models_dir:
            from .mapper import scan_slots

            st["slots"] = scan_slots(comfy_dir=comfy_models_dir, current_map=st["mapping"])
        return {
            "local_files_path": st["local_files_path"],
            "active_hf_hub_cache": st["active_hf_hub_cache"],
            "workspace_models": st["workspace_models"],
            "slots": [
                {
                    "family": s["family"],
                    "component": s["component"],
                    "status": s["status"],
                    "mapped_path": s["mapped_path"],
                    "recommended_path": s["recommended_path"],
                    "hf_download_cmd": s["hf_download_cmd"],
                }
                for s in st["slots"]
            ],
        }

    async def _apply_tool(
        comfy_models_dir: str = "", hf_home: str = "", family_filter: str = ""
    ) -> dict[str, Any]:
        st_cur = get_full_state()["settings"]
        cdir = comfy_models_dir or st_cur.get("comfy_models_dir", "")
        hdir = hf_home or st_cur.get("hf_home", "")
        merged, added = build_auto_mapping(comfy_dir=cdir, preserve_existing=True, family_filter=family_filter)
        updated = save_mapper_state(comfy_models_dir=cdir, hf_home=hdir, mapping=merged)
        return {
            "added": added,
            "local_files_path": updated["local_files_path"],
            "active_hf_hub_cache": updated["active_hf_hub_cache"],
            "workspace_models": updated["workspace_models"],
        }

    extra_tools = (
        Tool(
            name="scan_local_model_mappings",
            description="Inspect local ComfyUI & Hugging Face model availability and workspace/local_files.json mappings.",
            properties={"comfy_models_dir": text("Optional ComfyUI models directory override.")},
            run=_scan_tool,
        ),
        Tool(
            name="apply_auto_model_mappings",
            description="Auto-map discovered local ComfyUI checkpoints into workspace/local_files.json and sync HF_HOME.",
            properties={
                "comfy_models_dir": text("ComfyUI models root directory."),
                "hf_home": text("Hugging Face cache root directory ($HF_HOME)."),
                "family_filter": text("Optional model family filter (e.g. MiniMax-H3-Image, Qwen-Image-2.1)."),
            },
            run=_apply_tool,
            action=True,
        ),
    )

    async def patched_available_tools(settings: dict[str, Any]) -> dict[str, Tool]:
        tools = await orig_available(settings)
        for t in extra_tools:
            tools[t.name] = t
        return tools

    assistant_tools_mod.available_tools = patched_available_tools
    if "latentflow.api.assistant" in sys.modules:
        sys.modules["latentflow.api.assistant"].available_tools = patched_available_tools


startup_apply()
if CORE_OVERRIDES:
    install_model_files_symlink_hook()
_register_assistant_tools()
