// IR Status Rules page: field on/off switches, source/column mapping, and M_IR Status template upload.
function _irRulesToast(message, type) {
    if (window.showToast) {
        window.showToast(message, type || 'info');
    } else {
        console.log('[IR Status Rules]', message);
    }
}

function _irBootstrap() {
    if (!window.IR_STATUS_BOOTSTRAP) {
        window.IR_STATUS_BOOTSTRAP = { fields: [], database_columns: [], current_balance_columns: [] };
    }
    const boot = window.IR_STATUS_BOOTSTRAP;
    if (!Array.isArray(boot.fields)) boot.fields = [];
    if (!Array.isArray(boot.database_columns)) boot.database_columns = [];
    if (!Array.isArray(boot.current_balance_columns)) boot.current_balance_columns = [];
    return boot;
}

function _irFieldDef(key) {
    return _irBootstrap().fields.find(f => f.key === key) || null;
}

function _populateFieldColumnSelect(key, source) {
    const colEl = document.getElementById('column_' + key);
    if (!colEl) return;
    if (source === 'manual') {
        colEl.innerHTML = '';
        const manualOpt = document.createElement('option');
        manualOpt.value = '';
        manualOpt.textContent = '-- Manual value is used --';
        colEl.appendChild(manualOpt);
        colEl.value = '';
        colEl.disabled = true;
        colEl.title = 'Manual source is selected; choose Database or Current Balance to pick a column';
        return;
    }
    colEl.disabled = false;
    colEl.title = 'Choose the source column for this field';
    const boot = _irBootstrap();
    const def = _irFieldDef(key) || {};
    const columns = source === 'current_balance' ? boot.current_balance_columns : boot.database_columns;
    let preferred = source === 'current_balance'
        ? (def.current_balance_column || '')
        : (def.database_column || '');
    preferred = String(preferred || '').trim();

    colEl.innerHTML = '';
    const autoOpt = document.createElement('option');
    autoOpt.value = '';
    autoOpt.textContent = '-- Auto-detect / Default --';
    colEl.appendChild(autoOpt);

    const seen = new Set(['']);
    (Array.isArray(columns) ? columns : []).forEach(col => {
        const val = String(col);
        if (seen.has(val)) return;
        seen.add(val);
        const opt = document.createElement('option');
        opt.value = val;
        opt.textContent = val;
        colEl.appendChild(opt);
    });

    if (preferred && !seen.has(preferred)) {
        const opt = document.createElement('option');
        opt.value = preferred;
        opt.textContent = preferred + ' (not in uploaded file)';
        colEl.appendChild(opt);
    }
    colEl.value = preferred || '';
}

function handleFieldSourceChange(key) {
    const sourceEl = document.getElementById('source_' + key);
    const colEl = document.getElementById('column_' + key);
    const manualEl = document.getElementById('manual_' + key);
    if (!sourceEl) return;
    const source = sourceEl.value;
    const def = _irFieldDef(key);
    if (def) {
        // Remember the column selected for the previous source before switching.
        const prevSource = def.source || 'database';
        if (prevSource === 'current_balance' && colEl) {
            def.current_balance_column = colEl.value;
        } else if (prevSource === 'database' && colEl) {
            def.database_column = colEl.value;
        }
        if (manualEl) def.manual_value = manualEl.value;
        def.source = source;
    }
    _populateFieldColumnSelect(key, source);
    if (manualEl) {
        manualEl.disabled = source !== 'manual';
        manualEl.title = source === 'manual'
            ? 'This manual value is used in the output and Excel download'
            : 'Choose Manual (fixed value) as the source to edit this value';
    }
    if (def) {
        if (source === 'manual') {
            def.column = '';
        } else if (colEl) {
            if (source === 'current_balance') def.current_balance_column = colEl.value;
            else def.database_column = colEl.value;
            def.column = colEl.value;
        }
    }
    const badge = document.querySelector('.field-source-badge[data-field-key="' + key + '"]');
    if (badge) {
        if (source === 'current_balance') {
            badge.className = 'badge bg-info-subtle text-info border border-info-subtle field-source-badge';
            badge.textContent = 'Current Balance';
        } else if (source === 'manual') {
            badge.className = 'badge bg-warning-subtle text-dark border border-warning-subtle field-source-badge';
            badge.textContent = 'Manual';
        } else {
            badge.className = 'badge bg-primary-subtle text-primary border border-primary-subtle field-source-badge';
            badge.textContent = 'Database';
        }
    }
    const row = document.querySelector('#irFieldMappingBody tr[data-field-key="' + key + '"]');
    if (row) {
        row.classList.toggle('is-current-balance', source === 'current_balance');
        row.classList.toggle('is-database', source === 'database');
        row.classList.toggle('is-manual', source === 'manual');
    }
}

function collectFieldMapping() {
    const rows = document.querySelectorAll('#irFieldMappingBody tr[data-field-key]');
    const fields = [];
    rows.forEach(row => {
        const key = row.getAttribute('data-field-key');
        const sourceEl = row.querySelector('.field-source-select');
        const colEl = row.querySelector('.field-column-select');
        const manualEl = row.querySelector('.manual-value-input');
        if (!key || !sourceEl) return;
        const source = sourceEl.value;
        fields.push({
            key: key,
            source: source,
            column: source === 'manual' ? '' : (colEl ? colEl.value : ''),
            manual_value: manualEl ? manualEl.value : ''
        });
    });
    return fields;
}

function saveFieldMapping() {
    const btn = document.getElementById('btnSaveFieldMapping');
    const original = btn ? btn.innerHTML : '';
    if (btn) {
        btn.disabled = true;
        btn.innerHTML = '<i class="fa-solid fa-spinner fa-spin me-1"></i> Saving...';
    }
    fetch('/ir-status/api/config', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'X-Requested-With': 'XMLHttpRequest' },
        body: JSON.stringify({ fields: collectFieldMapping() })
    })
        .then(res => res.json().then(data => ({ ok: res.ok, data })))
        .then(({ ok, data }) => {
            if (btn) { btn.disabled = false; btn.innerHTML = original; }
            if (!ok || !data.success) {
                throw new Error(data.error || data.message || 'Could not save field mapping.');
            }
            const updated = Object.assign({}, data);
            if (!Array.isArray(updated.fields)) updated.fields = _irBootstrap().fields;
            window.IR_STATUS_BOOTSTRAP = updated;
            const badge = document.getElementById('mappingSavedBadge');
            if (badge) badge.textContent = 'Saved: ' + (updated.updated_at || new Date().toISOString());
            _irRulesToast('IR Status field mapping saved successfully!', 'success');
        })
        .catch(err => {
            if (btn) { btn.disabled = false; btn.innerHTML = original; }
            _irRulesToast('Failed to save field mapping: ' + err.message, 'danger');
        });
}

function resetFieldMapping() {
    if (!confirm('Reset all IR Status fields on/off state and mappings to defaults? The saved download template will be kept.')) return;
    fetch('/ir-status/api/config/reset', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'X-Requested-With': 'XMLHttpRequest' },
        body: JSON.stringify({})
    })
        .then(res => res.json())
        .then(data => {
            if (!data.success) throw new Error(data.error || 'Reset failed.');
            _irRulesToast('IR Status rules reset to defaults.', 'success');
            setTimeout(() => window.location.reload(), 450);
        })
        .catch(err => _irRulesToast('Failed to reset rules: ' + err.message, 'danger'));
}

function toggleFieldEnabled(key, enabled) {
    const row = document.querySelector('#irFieldMappingBody tr[data-field-key="' + key + '"]');
    const checkbox = document.getElementById('enabled_' + key);
    const def = _irFieldDef(key);
    if (checkbox) checkbox.disabled = true;
    if (row) {
        row.classList.toggle('is-disabled', !enabled);
        row.setAttribute('data-field-enabled', enabled ? 'true' : 'false');
    }

    fetch('/ir-status/api/fields/toggle', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'X-Requested-With': 'XMLHttpRequest' },
        body: JSON.stringify({ key: key, enabled: !!enabled })
    })
        .then(res => res.json().then(data => ({ ok: res.ok, data })))
        .then(({ ok, data }) => {
            if (checkbox) checkbox.disabled = false;
            if (!ok || !data.success) {
                throw new Error(data.error || data.message || 'Could not update field.');
            }
            if (def) def.enabled = !!enabled;
            const updated = Object.assign({}, data);
            if (!Array.isArray(updated.fields)) updated.fields = _irBootstrap().fields;
            window.IR_STATUS_BOOTSTRAP = updated;
            _irRulesToast(`Field '${key}' turned ${enabled ? 'ON' : 'OFF'} for output and download.`, 'success');
        })
        .catch(err => {
            if (checkbox) {
                checkbox.disabled = false;
                checkbox.checked = !enabled;
            }
            if (row) {
                row.classList.toggle('is-disabled', !!enabled);
                row.setAttribute('data-field-enabled', enabled ? 'false' : 'true');
            }
            _irRulesToast('Could not update field: ' + err.message, 'danger');
        });
}

function uploadTemplate(event) {
    if (event) event.preventDefault();
    const fileInput = document.getElementById('templateFile');
    if (!fileInput || !fileInput.files || !fileInput.files.length) {
        _irRulesToast('Please choose a template file to upload.', 'warning');
        return;
    }
    const btn = document.getElementById('btnUploadTemplate');
    const original = btn ? btn.innerHTML : '';
    if (btn) {
        btn.disabled = true;
        btn.innerHTML = '<i class="fa-solid fa-spinner fa-spin me-1"></i> Uploading...';
    }
    const formData = new FormData();
    formData.append('file', fileInput.files[0]);

    fetch('/ir-status/template/upload', {
        method: 'POST',
        headers: { 'X-Requested-With': 'XMLHttpRequest' },
        body: formData
    })
        .then(res => res.json().then(data => ({ ok: res.ok, data })))
        .then(({ ok, data }) => {
            if (btn) { btn.disabled = false; btn.innerHTML = original; }
            if (!ok || !data.success) {
                throw new Error(data.error || data.message || 'Template upload failed.');
            }
            _irRulesToast(data.message || 'Template uploaded successfully!', 'success');
            setTimeout(() => window.location.reload(), 500);
        })
        .catch(err => {
            if (btn) { btn.disabled = false; btn.innerHTML = original; }
            _irRulesToast('Template upload failed: ' + err.message, 'danger');
        });
}

function deleteTemplate() {
    if (!confirm('Remove the uploaded template and revert to the built-in M_IR Status template?')) return;
    fetch('/ir-status/template/delete', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'X-Requested-With': 'XMLHttpRequest' },
        body: JSON.stringify({})
    })
        .then(res => res.json())
        .then(data => {
            if (!data.success) throw new Error(data.error || 'Delete failed.');
            _irRulesToast(data.message || 'Uploaded template removed.', 'success');
            setTimeout(() => window.location.reload(), 450);
        })
        .catch(err => _irRulesToast('Could not remove template: ' + err.message, 'danger'));
}

document.addEventListener('DOMContentLoaded', function() {
    // Keep the selected column remembered per source as the user edits the mapping table.
    document.querySelectorAll('.field-column-select').forEach(function(sel) {
        sel.addEventListener('change', function() {
            const key = sel.getAttribute('data-field-key');
            const sourceEl = document.getElementById('source_' + key);
            const def = _irFieldDef(key);
            if (!def || !sourceEl) return;
            const source = sourceEl.value;
            if (source === 'manual') return;
            if (source === 'current_balance') def.current_balance_column = sel.value;
            else def.database_column = sel.value;
            def.column = sel.value;
        });
    });
    // Keep manual values in sync with the bootstrap state while typing.
    document.querySelectorAll('.manual-value-input').forEach(function(inp) {
        inp.addEventListener('input', function() {
            const key = inp.getAttribute('data-field-key');
            const def = _irFieldDef(key);
            if (def) def.manual_value = inp.value;
        });
    });
});
