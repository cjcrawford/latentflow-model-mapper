/**
 * LatentFlow custom module UI: Model Path Mapper (`model_mapper/web/index.js`), plugin API 1.x.
 *
 * The Studio's PluginHost imports this file after login and calls `setup(api)`. It registers:
 *   1. the "Model Mapper" top bar button and its modal (id `model_mapper`, the same id the
 *      declarative UIExtensionSpec in `__init__.py` uses, so this upgrades that button);
 *   2. a Node Inspector widget on `model_path_mapper` and `dit_model` nodes
 *      (id `model_mapper.inspector`).
 *
 * Styling uses only the plugin style contract (`lf-plugin-*` classes, `var(--lf-plugin-*)` tokens)
 * and inline styles, never raw Tailwind utilities. It only calls this module's own routes under
 * `/api/custom-modules/model-mapper/`.
 *
 * Trust note: this script runs with full Studio page privileges.
 */

const MODULE = 'model_mapper';
const API = '/api/custom-modules/model-mapper';

// Status colours are fixed mid-tones that stay readable on dark and light themes; "missing" and
// "optional" follow the theme's danger and muted tokens.
const STATUS_COLOR = {
  mapped: '#10b981',
  available_unmapped: '#0ea5e9',
  hf_cached: '#8b5cf6',
  missing: 'var(--lf-plugin-danger)',
  broken: 'var(--lf-plugin-danger)',
  missing_optional: 'var(--lf-plugin-muted)',
};

const STATUS_LABEL = {
  mapped: 'Mapped ✓',
  available_unmapped: 'Found Locally',
  hf_cached: 'In HF Cache',
  missing: 'Missing',
  broken: 'Broken Path',
  missing_optional: 'Optional (Hub)',
};

const MONO = 'ui-monospace, SFMono-Regular, Menlo, Consolas, monospace';

function tint(color, percent) {
  return `color-mix(in srgb, ${color} ${percent}%, transparent)`;
}

function pillStyle(color, extra) {
  return {
    display: 'inline-block',
    padding: '2px 8px',
    borderRadius: '9999px',
    fontSize: '10px',
    fontWeight: '600',
    color,
    border: `1px solid ${tint(color, 40)}`,
    background: tint(color, 14),
    ...extra,
  };
}

function monoInputStyle(extra) {
  return { fontFamily: MONO, ...extra };
}

function errText(e) {
  return e instanceof Error ? e.message : String(e);
}

function renderMapperModal(container, api) {
  const { h } = api;
  let state = null;
  let draftMap = {};
  let activeFamily = 'All';
  let activeView = 'table'; // 'table' | 'json'
  let notice = { text: '', err: false };
  let disposed = false;

  function setEntry(repo, key, val) {
    if (!draftMap[repo]) draftMap[repo] = {};
    if (val && val.trim()) {
      draftMap[repo][key] = val.trim();
    } else {
      delete draftMap[repo][key];
      if (Object.keys(draftMap[repo]).length === 0) delete draftMap[repo];
    }
  }

  function toast(text, err = false) {
    notice = { text, err };
    draw();
  }

  async function refresh() {
    try {
      state = await api.fetchJson(`${API}/state`);
      draftMap = JSON.parse(JSON.stringify(state.mapping || {}));
      draw();
    } catch (e) {
      toast(`Failed loading mapper state: ${errText(e)}`, true);
    }
  }

  function tabButton(view, label) {
    const active = activeView === view;
    return h(
      'button',
      {
        type: 'button',
        className: 'lf-plugin-btn',
        style: active
          ? { borderColor: 'var(--lf-plugin-accent)', color: 'var(--lf-plugin-accent)' }
          : { borderColor: 'transparent', background: 'transparent', color: 'var(--lf-plugin-muted)' },
        onClick: () => {
          activeView = view;
          draw();
        },
      },
      label,
    );
  }

  function draw() {
    if (disposed) return;
    container.innerHTML = '';
    if (!state) {
      const base = { fontSize: '12px', padding: '24px 0', textAlign: 'center' };
      container.appendChild(
        h(
          'div',
          notice.err
            ? { style: { ...base, color: 'var(--lf-plugin-danger)' } }
            : { className: 'lf-plugin-muted', style: base },
          notice.text || 'Loading model mapping configuration...',
        ),
      );
      return;
    }

    const comfyInput = h('input', {
      type: 'text',
      value: state.settings.comfy_models_dir || '',
      placeholder: '/path/to/ComfyUI/models',
      className: 'lf-plugin-input',
      style: monoInputStyle(),
    });

    const hfInput = h('input', {
      type: 'text',
      value: state.settings.hf_home || '',
      placeholder: '~/.cache/huggingface',
      className: 'lf-plugin-input',
      style: monoInputStyle(),
    });

    const symlinkToggle = h('input', {
      type: 'checkbox',
      checked: Boolean(state.settings.symlink_workspace_models),
      style: { accentColor: 'var(--lf-plugin-accent)' },
    });

    const wm = state.workspace_models || {};
    const symlinkBadge = h(
      'span',
      { style: pillStyle(wm.status === 'symlinked' ? STATUS_COLOR.mapped : STATUS_COLOR.missing_optional) },
      wm.status === 'symlinked' ? `Linked → ${wm.target}` : wm.status || 'none',
    );

    const field = (label, input) =>
      h('div', null, h('label', { className: 'lf-plugin-label', style: { marginBottom: '4px' } }, label), input);

    const topControls = h(
      'div',
      { className: 'lf-plugin-card', style: { padding: '16px', display: 'grid', gap: '12px' } },
      h(
        'div',
        { style: { display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(280px, 1fr))', gap: '12px' } },
        field('ComfyUI / Shared Local Models Directory', comfyInput),
        field('Hugging Face Cache Root ($HF_HOME)', hfInput),
      ),
      h(
        'div',
        { style: { display: 'flex', flexWrap: 'wrap', alignItems: 'center', justifyContent: 'space-between', gap: '8px' } },
        h(
          'label',
          { style: { display: 'inline-flex', flexWrap: 'wrap', alignItems: 'center', gap: '8px', fontSize: '12px', cursor: 'pointer' } },
          symlinkToggle,
          h('span', null, 'Symlink ./workspace/models to ComfyUI directory'),
          symlinkBadge,
        ),
        h(
          'div',
          { style: { display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: '8px' } },
          h(
            'button',
            {
              type: 'button',
              className: 'lf-plugin-btn',
              onClick: async () => {
                try {
                  const res = await api.fetchJson(`${API}/scan`, {
                    method: 'POST',
                    body: JSON.stringify({ comfy_models_dir: comfyInput.value, mapping: draftMap }),
                  });
                  state.slots = res.slots;
                  state.settings.comfy_models_dir = comfyInput.value;
                  state.settings.hf_home = hfInput.value;
                  toast('Scanned model directory and refreshed candidates.');
                } catch (e) {
                  toast(errText(e), true);
                }
              },
            },
            'Scan Directory',
          ),
          h(
            'button',
            {
              type: 'button',
              className: 'lf-plugin-btn',
              style: { borderColor: 'var(--lf-plugin-accent)', color: 'var(--lf-plugin-accent)' },
              onClick: async () => {
                try {
                  const res = await api.fetchJson(`${API}/auto-map`, {
                    method: 'POST',
                    body: JSON.stringify({
                      comfy_models_dir: comfyInput.value,
                      hf_home: hfInput.value,
                      symlink_workspace_models: symlinkToggle.checked,
                    }),
                  });
                  state = res.state;
                  draftMap = JSON.parse(JSON.stringify(state.mapping || {}));
                  toast(`Auto-mapped ${res.added} discovered file(s) into local_files.json.`);
                } catch (e) {
                  toast(errText(e), true);
                }
              },
            },
            'Auto-Map Found Models',
          ),
          h(
            'button',
            {
              type: 'button',
              className: 'lf-plugin-btn lf-plugin-btn-primary',
              onClick: async () => {
                try {
                  state = await api.fetchJson(`${API}/save`, {
                    method: 'POST',
                    body: JSON.stringify({
                      comfy_models_dir: comfyInput.value,
                      hf_home: hfInput.value,
                      symlink_workspace_models: symlinkToggle.checked,
                      mapping: draftMap,
                    }),
                  });
                  draftMap = JSON.parse(JSON.stringify(state.mapping || {}));
                  toast('Saved HF_HOME, symlink & workspace/local_files.json!');
                } catch (e) {
                  toast(errText(e), true);
                }
              },
            },
            'Save Configuration',
          ),
        ),
      ),
      h(
        'div',
        {
          className: 'lf-plugin-muted',
          style: {
            display: 'flex',
            flexWrap: 'wrap',
            alignItems: 'center',
            justifyContent: 'space-between',
            gap: '8px',
            fontSize: '11px',
            paddingTop: '8px',
            borderTop: '1px solid var(--lf-plugin-border)',
          },
        },
        h(
          'span',
          null,
          'Active HF Cache: ',
          h('code', { className: 'lf-plugin-code' }, state.active_hf_hub_cache),
          ' · Map File: ',
          h('code', { className: 'lf-plugin-code' }, state.local_files_path),
        ),
        h(
          'div',
          { style: { display: 'flex', alignItems: 'center', gap: '4px' } },
          tabButton('table', 'Component Matrix'),
          tabButton('json', 'Raw local_files.json'),
        ),
      ),
    );

    const wrapper = h('div', { style: { display: 'grid', gap: '14px' } }, topControls);

    if (notice.text) {
      const color = notice.err ? 'var(--lf-plugin-danger)' : STATUS_COLOR.mapped;
      wrapper.appendChild(
        h(
          'div',
          {
            style: {
              padding: '8px 12px',
              borderRadius: 'var(--lf-plugin-radius)',
              border: `1px solid ${tint(color, 45)}`,
              background: tint(color, 12),
              color,
              fontSize: '12px',
              fontWeight: '500',
            },
          },
          notice.text,
        ),
      );
    }

    if (activeView === 'json') {
      const jsonArea = h('textarea', {
        value: JSON.stringify(draftMap, null, 2),
        className: 'lf-plugin-input',
        style: monoInputStyle({ height: '384px', padding: '12px', resize: 'vertical' }),
      });
      wrapper.appendChild(
        h(
          'div',
          { className: 'lf-plugin-card', style: { padding: '16px', display: 'grid', gap: '10px' } },
          h(
            'div',
            { style: { display: 'flex', flexWrap: 'wrap', alignItems: 'center', justifyContent: 'space-between', gap: '8px' } },
            h('span', { style: { fontSize: '12px', fontWeight: '600', fontFamily: MONO } }, state.local_files_path),
            h(
              'button',
              {
                type: 'button',
                className: 'lf-plugin-btn lf-plugin-btn-primary',
                onClick: async () => {
                  let parsed;
                  try {
                    parsed = JSON.parse(jsonArea.value);
                  } catch (e) {
                    toast(`Invalid JSON: ${errText(e)}`, true);
                    return;
                  }
                  try {
                    state = await api.fetchJson(`${API}/save`, {
                      method: 'POST',
                      body: JSON.stringify({ mapping: parsed }),
                    });
                    draftMap = JSON.parse(JSON.stringify(state.mapping || {}));
                    toast('Saved raw local_files.json!');
                  } catch (e) {
                    toast(`Save failed: ${errText(e)}`, true);
                  }
                },
              },
              'Save Raw JSON',
            ),
          ),
          jsonArea,
        ),
      );
      container.appendChild(wrapper);
      return;
    }

    const families = ['All', ...Array.from(new Set(state.slots.map((s) => s.family)))];
    const visibleSlots = state.slots.filter((s) => activeFamily === 'All' || s.family === activeFamily);
    const readyCount = visibleSlots.filter((s) => s.status === 'mapped' || s.status === 'hf_cached').length;

    const filterRow = h(
      'div',
      { style: { display: 'flex', flexWrap: 'wrap', alignItems: 'center', justifyContent: 'space-between', gap: '8px' } },
      h(
        'div',
        { style: { display: 'flex', flexWrap: 'wrap', gap: '6px' } },
        families.map((fam) =>
          h(
            'button',
            {
              type: 'button',
              className: 'lf-plugin-btn',
              style: {
                borderRadius: '9999px',
                ...(fam === activeFamily
                  ? { borderColor: 'var(--lf-plugin-accent)', color: 'var(--lf-plugin-accent)' }
                  : { color: 'var(--lf-plugin-muted)' }),
              },
              onClick: () => {
                activeFamily = fam;
                draw();
              },
            },
            fam,
          ),
        ),
      ),
      h('span', { className: 'lf-plugin-muted', style: { fontSize: '11px' } }, `${readyCount} / ${visibleSlots.length} components mapped or cached`),
    );

    const cell = (extra) => ({ padding: '10px 12px 10px 0', verticalAlign: 'top', ...extra });
    const sub = (extra) => ({ fontSize: '10px', fontFamily: MONO, wordBreak: 'break-all', ...extra });

    const rows = visibleSlots.map((slot) => {
      const currentVal = (draftMap[slot.repo] && draftMap[slot.repo][slot.key]) || '';
      const pathInput = h('input', {
        type: 'text',
        value: currentVal,
        placeholder: 'Absolute path to .safetensors (empty = use HF_HOME cache)',
        className: 'lf-plugin-input',
        style: monoInputStyle({ fontSize: '11px' }),
        onInput: (e) => setEntry(slot.repo, slot.key, e.target.value),
      });

      let candSelect = null;
      if (slot.candidates && slot.candidates.length > 0) {
        candSelect = h(
          'select',
          {
            className: 'lf-plugin-input',
            style: monoInputStyle({ fontSize: '11px' }),
            onChange: (e) => {
              pathInput.value = e.target.value;
              setEntry(slot.repo, slot.key, e.target.value);
            },
          },
          h('option', { value: '' }, `-- Select discovered local file (${slot.candidates.length}) --`),
          slot.candidates.map((c) =>
            h('option', { value: c.path, selected: c.path === currentVal }, `${c.name} (${c.size_gb} GB)`),
          ),
        );
      }

      return h(
        'tr',
        { style: { borderBottom: '1px solid var(--lf-plugin-border)' } },
        h(
          'td',
          { style: cell() },
          h('div', { style: { fontSize: '12px', fontWeight: '600' } }, slot.family),
          h('div', { className: 'lf-plugin-muted', style: sub() }, slot.repo),
        ),
        h(
          'td',
          { style: cell() },
          h('div', { style: { fontSize: '12px', fontWeight: '500' } }, slot.component),
          h('div', { className: 'lf-plugin-muted', style: sub() }, slot.key || '(root)'),
          slot.notes ? h('div', { className: 'lf-plugin-muted', style: { fontSize: '10px', marginTop: '2px' } }, slot.notes) : null,
        ),
        h(
          'td',
          { style: cell({ whiteSpace: 'nowrap' }) },
          h(
            'span',
            { style: pillStyle(STATUS_COLOR[slot.status] || STATUS_COLOR.missing_optional) },
            STATUS_LABEL[slot.status] || slot.status,
          ),
        ),
        h(
          'td',
          { style: cell({ paddingRight: '0' }) },
          h(
            'div',
            { style: { display: 'grid', gap: '6px' } },
            candSelect,
            pathInput,
            slot.status === 'missing'
              ? h(
                  'div',
                  { className: 'lf-plugin-muted', style: { fontSize: '10px' } },
                  'CLI fetch: ',
                  h('code', { className: 'lf-plugin-code', style: { userSelect: 'all' } }, slot.hf_download_cmd),
                )
              : null,
          ),
        ),
      );
    });

    const th = (label, width) =>
      h(
        'th',
        {
          className: 'lf-plugin-label',
          style: { display: 'table-cell', padding: '0 12px 8px 0', textAlign: 'left', width: width || 'auto' },
        },
        label,
      );

    wrapper.appendChild(
      h(
        'div',
        { className: 'lf-plugin-card', style: { padding: '16px', display: 'grid', gap: '12px', overflowX: 'auto' } },
        filterRow,
        h(
          'table',
          { style: { width: '100%', borderCollapse: 'collapse', textAlign: 'left' } },
          h(
            'thead',
            null,
            h(
              'tr',
              { style: { borderBottom: '1px solid var(--lf-plugin-border)' } },
              th('Family', '160px'),
              th('Component', '208px'),
              th('Status', '112px'),
              th('Local File / Discovered Candidates'),
            ),
          ),
          h('tbody', null, rows),
        ),
      ),
    );

    container.appendChild(wrapper);
  }

  draw();
  void refresh();
  // Cleanup: stop a late response from drawing into a container the host already released.
  return () => {
    disposed = true;
  };
}

export function setup(api) {
  const openMapper = () =>
    api.openModal({
      id: MODULE,
      title: 'Model Path Mapper',
      subtitle: 'Map ComfyUI & local checkpoints (workspace/local_files.json), workspace/models symlink, and $HF_HOME',
      icon: 'database',
      accent: '#38bdf8',
      maxWidth: '1080px',
      render: renderMapperModal,
    });

  api.registerTopBarAction({
    id: MODULE,
    label: 'Model Mapper',
    subtitle: 'Configure local_files.json, ComfyUI models path, and $HF_HOME',
    icon: 'database',
    accent: '#38bdf8',
    maxWidth: '1080px',
    renderModal: renderMapperModal,
  });

  api.registerInspectorPanel({
    id: `${MODULE}.inspector`,
    title: 'Local Model Mapping',
    nodeTypes: ['model_path_mapper', 'dit_model'],
    render: (container, _ctx, pluginApi) => {
      const { h } = pluginApi;
      container.appendChild(
        h(
          'button',
          {
            type: 'button',
            className: 'lf-plugin-btn',
            style: { width: '100%', justifyContent: 'center', padding: '8px 12px' },
            onClick: openMapper,
          },
          'Open Model Mapper (local_files.json)',
        ),
      );
      return undefined;
    },
  });

  // Nothing global is started (no timers, observers or window listeners), so there is nothing to
  // undo beyond what the host already discards. Returned for "Reload UI" symmetry.
  return () => {};
}
