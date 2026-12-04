# latentflow-model-mapper

Model Mapper is a custom module (plugin) for [LatentFlow](https://github.com/alisson-anjos/LatentFlow),
the node-based training studio by [alisson-anjos](https://github.com/alisson-anjos). It lets
LatentFlow train from model files you already have on disk, for example a ComfyUI `models/`
folder, instead of downloading them again.

> This is an independent community module. It is not an official part of LatentFlow and is not
> maintained or endorsed by the LatentFlow author. See [Credits](#credits).

The module folder must be named `model_mapper`.

## What it does

- **Scans a local models directory** for the checkpoints LatentFlow's model families use
  (MiniMax-H3-Image, MiniMax-H3-Video, Qwen-Image-2.1, FLUX.2-Klein, MOSS-Image) and shows, per
  component, whether it is mapped, found locally, already in the Hugging Face cache, or missing.
- **Writes LatentFlow's local files map** (`workspace/local_files.json`), the file LatentFlow reads
  to load a local file in place of a Hub download.
- **Links `workspace/models`** to your models directory with a symlink, so paths such as
  `./workspace/models/vae/...` resolve to your existing files.
- **Sets the Hugging Face cache location** (`HF_HOME`, `HF_HUB_CACHE`) for the running server.
- Adds a **Model Mapper** button to the Studio top bar, a `model_path_mapper` workflow node, a
  shortcut in the Node Inspector, a REST API, and two tools for the in-app assistant.

It does not download, convert or modify model files.

## Requirements

| | |
| :--- | :--- |
| LatentFlow | A build that includes the custom module plugin contract (plugin API 1.x). See the note below. |
| Plugin API | `1.0` (`[tool.latentflow] api_version = "1.0"`) |
| Python | 3.11 or newer (same as LatentFlow) |
| pip packages | None beyond LatentFlow's own (`fastapi`, `pydantic`, `huggingface_hub`). `requirements.txt` is empty on purpose. |
| GPU | Not needed |
| OS | Needs symlink support for the `workspace/models` link. Developed and tested on Linux only. |

**Which LatentFlow version?** The plugin contract this module targets
(`register_module_router`, `register_ui_extension`, `web/index.js` with `setup(api)`) was proposed
in [LatentFlow pull request #1](https://github.com/alisson-anjos/LatentFlow/pull/1), on top of
LatentFlow 1.0.22. When this module was published that pull request was still open and the
contract had no release number of its own. `pyproject.toml` therefore declares
`requires_latentflow = ">=1.0.22"`, which rules out older versions, but a 1.0.22 build that does
not contain the contract cannot load this module either (the import fails and nothing is
registered). If the module is listed as `error` or `incompatible` in **Settings → Plugins**, check
that your LatentFlow has `docs/CUSTOM_MODULES.md` describing "plugin API 1.x".

## Install

From your LatentFlow checkout:

```bash
git clone https://github.com/cjcrawford/latentflow-model-mapper custom_modules/model_mapper
```

On Docker, RunPod or Vast.ai, where only `workspace/` persists, clone into the workspace instead:

```bash
git clone https://github.com/cjcrawford/latentflow-model-mapper workspace/custom_modules/model_mapper
```

There are no dependencies to install. Restart LatentFlow. The module should show as `loaded` in
**Settings → Plugins**, with a **Model Mapper** button in the top bar.

To update: `git -C custom_modules/model_mapper pull`, then restart.

## Usage

### Top bar: Model Mapper

1. Click **Model Mapper**.
2. Enter your **ComfyUI / Shared Local Models Directory** (the folder containing
   `diffusion_models/`, `text_encoders/`, `vae/`, `loras/`) and, optionally, the
   **Hugging Face Cache Root** (`$HF_HOME`).
3. **Scan Directory** lists what was found without saving anything.
4. **Auto-Map Found Models** maps every component that has a local candidate and saves.
   **Save Configuration** saves the paths, the symlink choice and the table as you edited it.
5. The **Component Matrix** shows one row per component. Pick a discovered file from the dropdown
   or type an absolute path; clear the field to fall back to the Hugging Face cache.
   **Raw local_files.json** edits the whole map as JSON.

Component statuses:

| Status | Meaning |
| :--- | :--- |
| Mapped | `local_files.json` points at a file that exists. |
| Broken Path | `local_files.json` points at a file that does not exist. |
| Found Locally | A matching file was found in the scanned directory but is not mapped yet. |
| In HF Cache | Not mapped and not found in the scanned directory, but present in the active Hugging Face cache. |
| Missing | Required, not found anywhere. The row shows an `hf download ...` command you can run yourself. |
| Optional (Hub) | Optional component, not found locally. |

Scanning matches `.safetensors` file names against fixed patterns per component (see `MODEL_SLOTS`
in `mapper.py`), inside the usual ComfyUI subfolders (searched recursively) and the top level of
the directory.

### The `workspace/models` symlink

With **Symlink ./workspace/models to ComfyUI directory** on (the default) and a models directory
set, saving does the following:

- `workspace/models` does not exist, is an empty folder, or is already a symlink: it becomes a
  symlink to your models directory (an empty folder is removed first; an existing symlink is
  re-pointed).
- `workspace/models` is a folder with files in it: it is left alone and
  `workspace/models/comfy` is created as the symlink instead.

The saved link and `HF_HOME` are applied again each time LatentFlow starts.

### Workflow node: Model Path Mapper

`model_path_mapper` (category **Models**) does the same from a workflow. Parameters: models
directory, `$HF_HOME`, target family (or All), **Auto-Write local_files.json** and
**Symlink workspace/models**. Leaving a path empty uses the value saved in the modal. Its output
port carries the same state object as `GET .../state`.

### Node Inspector

Selecting a `model_path_mapper` or `dit_model` node shows an **Open Model Mapper** button.

### Assistant tools

The module adds two tools to the in-app assistant: `scan_local_model_mappings` (read-only) and
`apply_auto_model_mappings` (registered as an action tool, because it changes files and settings).

## Configuration

Settings are stored in LatentFlow's SQLite database (`app_config`, key
`custom_module:model_mapper`): `comfy_models_dir`, `hf_home`, `symlink_workspace_models`
(default `true`) and `extra_llm_dirs`. Saving also copies the two paths into LatentFlow's
Hugging Face integration settings (`models_dir`, `cache_dir`) so the Studio shows the same values.

Environment variables:

| Variable | Read / written | Purpose |
| :--- | :--- | :--- |
| `HF_HOME` | read | Initial value for the Hugging Face cache root when none is saved. |
| `HF_HOME`, `HF_HUB_CACHE`, `HUGGINGFACE_HUB_CACHE` | written | Set in the server process when a cache root is saved or applied at startup (`<root>` and `<root>/hub`). `huggingface_hub`'s in-memory constants are updated too. |
| `LATENTFLOW_MODULE_CORE_ROUTE_OVERRIDES` | read | Operator opt-in, see [Browsing the linked folder in the Studio's file browser](#browsing-the-linked-folder-in-the-studios-file-browser-operator-opt-in). |
| `LATENTFLOW_LOCAL_FILES` | read by LatentFlow | Location of the local files map, if you moved it. The module reads and writes whatever LatentFlow uses. |
| `LATENTFLOW_DB_PATH` | read by LatentFlow | Location of the SQLite database holding the settings. |

## API

All routes are under `/api/custom-modules/model-mapper/` and are covered by LatentFlow's
authentication when it is enabled.

| Route | Body / query | Effect |
| :--- | :--- | :--- |
| `GET /state` | | Current settings, map file path, active Hub cache, symlink status, mapping and scan rows. Re-applies the saved `HF_HOME` to the process. |
| `POST /scan` | `{comfy_models_dir, mapping?}` | Scan rows for a directory. Saves nothing. |
| `POST /save` | `{comfy_models_dir?, hf_home?, extra_llm_dirs?, symlink_workspace_models?, mapping?}` | Saves settings, applies `HF_HOME` and the symlink. If `mapping` is given, `local_files.json` is replaced with it. Returns the new state. |
| `POST /auto-map` | `{comfy_models_dir?, hf_home?, symlink_workspace_models?, preserve_existing=true, family_filter=""}` | Maps every unmapped component that has a local candidate, then saves. Returns `{added, state}`. |
| `GET /fs/browse?path=` | workspace-relative path | Like LatentFlow's `/api/fs/browse`, but able to list inside a symlinked `workspace/models`. |
| `GET /fs/preview?path=` | | Like `/api/fs/preview` (images, video, audio, text), symlink-aware. |
| `GET /fs/download?path=` | | Like `/api/fs/download`, symlink-aware. |
| `GET /fs/inspect?path=` | | Like `/api/model-files/inspect` (structure and metadata of a model file), symlink-aware. |

For paths outside a symlinked `workspace/models`, the four `fs` routes hand the request to
LatentFlow's own handlers.

## Browsing the linked folder in the Studio's file browser (operator opt-in)

LatentFlow's own file routes (`/api/fs/browse`, `/api/fs/preview`, `/api/fs/download`,
`/api/model-files/inspect`) deliberately refuse anything that resolves outside `workspace/`. A
`workspace/models` symlink points outside it, so the Studio's built-in file browser and file
pickers do not show the linked folder. The link itself still works for training and for the paths
in `local_files.json`.

The only way to make the Studio's own file browser see through the link is to replace those core
routes. Under the plugin contract a module may not do that on its own: an operator has to allow
it. So this module is split in two:

- **Default:** the module registers only its namespaced routes and touches no core route. It loads
  with no warnings.
- **Opt-in:** start LatentFlow with

  ```bash
  LATENTFLOW_MODULE_CORE_ROUTE_OVERRIDES=model_mapper
  ```

  (comma-separated if you already list other modules). The module then also registers
  `GET /api/fs/browse`, `/api/fs/preview` and `/api/fs/download`, which LatentFlow places in front
  of its own, and replaces the handler of `GET /api/model-files/inspect`. With this on, the
  Studio's file browser can list, preview, download and inspect files inside the linked folder.
  Requests for anything else are passed to the original core handlers.

  LatentFlow records warnings on the module for this, by design: three notes that the routes are
  outside `/api/custom-modules/`, and one "overrides core route(s) ... (operator-approved ...)".
  They are expected.

The variable is read once, when the server starts.

**Before opting in, consider what it exposes:** every logged-in Studio user can then browse,
preview and download files under the linked models directory through the standard file routes.
The namespaced `fs` routes above expose the same files to authenticated users in both modes.
Access is limited to the link target: `..` is rejected and paths are resolved and checked against
the target, but a symlinked file inside the models directory is followed to wherever it points.

## Operator notes

- **Disable the module:** `LATENTFLOW_DISABLED_MODULES=model_mapper` (or
  `LATENTFLOW_DISABLE_CUSTOM_MODULES=true` for all modules), then restart. No module code runs.
- **Safe mode:** open the Studio with `?safe_mode=1`, or turn it on in **Settings → Plugins**.
  The module's JavaScript is not loaded; the top bar button is still listed but opens nothing.
  The Python side (routes, node, startup apply) keeps running until the module is disabled.
- **What it changes outside its own folder:** `workspace/local_files.json`, the
  `workspace/models` symlink, its settings and the Hugging Face integration paths in the database,
  and the `HF_*` environment variables of the server process. At import it also wraps the
  assistant's tool list to add its two tools. With the opt-in above, it replaces core file routes.
- **Removing it:** delete the folder and restart. The symlink, `local_files.json` and the saved
  settings are left as they are; remove them by hand if you no longer want them.
- **At startup** the module reads its settings from the database and re-applies `HF_HOME` and the
  symlink. It makes no network calls and starts no processes.

## Trust

A custom module is code you choose to run. This module's Python runs inside the LatentFlow backend
with the same privileges as LatentFlow (files, database, environment), and its `web/index.js` runs
in the Studio page with the same privileges as the Studio UI. Nothing sandboxes either. Read the
code before installing it, as you should for any module.

## Compatibility and versioning

- The module follows [semantic versioning](https://semver.org/). The version is in
  `pyproject.toml`. A change to a route, to the node's parameters or to the settings format is a
  breaking change and bumps the major version (while the version is `0.x`, the minor).
- It targets **plugin API major 1**. On a LatentFlow with a different plugin API major, LatentFlow
  marks it `incompatible` and runs none of its code; a new major of this module will follow a new
  plugin API major.
- It also imports LatentFlow internals that are not part of the plugin contract
  (`latentflow.models.common.local_files`, `latentflow.ai_loop.integrations`,
  `latentflow.core.database`, `latentflow.assistant.tools`, `latentflow.api.model_files`,
  `latentflow.engine.model_formats`, and functions of `latentflow.main` for the `fs` routes).
  A LatentFlow refactor of those can break the module within the same plugin API major.

## Running the tests

The tests need a LatentFlow checkout with this module installed in `custom_modules/model_mapper`
(or `workspace/custom_modules/model_mapper`), and use LatentFlow's virtual environment:

```bash
cd /path/to/LatentFlow/backend
.venv/bin/pytest ../custom_modules/model_mapper
```

`tests/conftest.py` points LatentFlow at a temporary SQLite database, so the tests do not write to
your real settings. Importing LatentFlow for the tests does create its standard `workspace/`
subfolders if they are missing. No GPU is needed.

## Known limitations

- The migrated UI (plugin style classes instead of Tailwind utilities) was checked with a DOM
  smoke test, not by eye in a running Studio in every theme. Layout details may be rough.
- In the default configuration the Studio's own file browser does not show a symlinked
  `workspace/models` (see the opt-in section).
- The component list and file name patterns are fixed in `mapper.py`. A checkpoint with an
  unexpected file name is not discovered; map it by typing its path.
- Only `.safetensors` files are scanned.
- `extra_llm_dirs` is stored but not used by anything yet.
- A changed `HF_HOME` applies to the running server process only, and only to code that reads the
  cache location after the change.
- The UI is English only. Translations (`pt`, `es`, `ru`, `zh`) cover the workflow node's title,
  description, ports and parameters.
- Tested on Linux only. Symlink creation on Windows usually needs extra privileges.
- The test suite is small (one end-to-end test of auto-mapping and symlink-aware browsing). The
  opt-in core override is not covered by the shipped tests.

## Credits

- [LatentFlow](https://github.com/alisson-anjos/LatentFlow) is created and maintained by
  [alisson-anjos](https://github.com/alisson-anjos) (MIT License). This module builds on its custom
  module system and would not exist without it.
- The file browse, preview and download handlers in `api.py` are adapted from LatentFlow's own
  `/api/fs/*` handlers so that responses have the same shape.
- This is an independent community module by Conan Crawford. It is not an official part of
  LatentFlow.

## License

MIT, see [LICENSE](LICENSE).
