from pathlib import Path

old_js = Path('portable_package/Operations_Automation_Portal/web/static/js/database_hub.js').read_text(encoding='utf-8')
start = old_js.index('    // Sub-mode switching inside IR Status: Single vs Bulk')
body = old_js[start:]

# Ensure IR Status pages call the new standalone routes.
body = body.replace("'/database/api/lookup-msisdn?msisdn=", "'/ir-status/api/lookup-msisdn?msisdn=")
body = body.replace("fetch(`/database/api/lookup-msisdn?msisdn=", "fetch(`/ir-status/api/lookup-msisdn?msisdn=")
body = body.replace("'/database/api/lookup-msisdns'", "'/ir-status/api/lookup-msisdns'")
body = body.replace("'/database/api/ir-status/download-excel'", "'/ir-status/api/ir-status/download-excel'")
body = body.replace("'/database/api/ir-status/download-bulk-excel'", "'/ir-status/api/ir-status/download-bulk-excel'")
body = body.replace(
    "body: JSON.stringify({ results: _lastBulkResults })",
    "body: JSON.stringify({ items: _lastBulkResults, results: _lastBulkResults })",
)

# Populate IR Service / HLR / CBS status values returned from Database + Current Balance mapping.
needle = """                    document.getElementById('fieldMsisdn').value = data.msisdn || query;
                    document.getElementById('fieldCompany').value = data.company_name || data.account_name || 'N/A';
"""
replacement = """                    document.getElementById('fieldMsisdn').value = data.msisdn || query;
                    document.getElementById('fieldCompany').value = data.company_name || data.account_name || 'N/A';
                    if (data.ir_service_status !== undefined) _setSelectOrAdd('fieldIrService', data.ir_service_status, 'Active');
                    if (data.hlr_status !== undefined) _setSelectOrAdd('fieldHlrStatus', data.hlr_status, 'Active');
                    if (data.cbs_status !== undefined) _setSelectOrAdd('fieldCbsStatus', data.cbs_status, 'Active');
"""
assert needle in body
body = body.replace(needle, replacement)

old_assign = """                    if (data.ir_data_plan) document.getElementById('fieldDataPlan').value = data.ir_data_plan;
                    if (data.current_balance !== undefined) document.getElementById('fieldCurrentBalance').value = data.current_balance;
                    if (data.ir_unbilled !== undefined) document.getElementById('fieldUnbilled').value = data.ir_unbilled;
                    if (data.credit_exposure !== undefined) document.getElementById('fieldExposure').value = data.credit_exposure;
                    if (data.initial_credit_limit) document.getElementById('fieldInitialLimit').value = data.initial_credit_limit;
                    if (data.deposit_amount) document.getElementById('fieldDeposit').value = data.deposit_amount;
                    if (data.total_credit_limit) document.getElementById('fieldTotalLimit').value = data.total_credit_limit;
                    if (data.open_invoices !== undefined) document.getElementById('fieldOpenInvoices').value = data.open_invoices;
                    if (data.write_off_amount) document.getElementById('fieldWriteOff').value = data.write_off_amount;
                    if (data.barring_reason) document.getElementById('fieldBarringReason').value = data.barring_reason;
"""
new_assign = """                    if (data.ir_data_plan !== undefined) document.getElementById('fieldDataPlan').value = data.ir_data_plan;
                    if (data.current_balance !== undefined && data.current_balance !== null) document.getElementById('fieldCurrentBalance').value = data.current_balance;
                    if (data.ir_unbilled !== undefined && data.ir_unbilled !== null) document.getElementById('fieldUnbilled').value = data.ir_unbilled;
                    if (data.credit_exposure !== undefined && data.credit_exposure !== null) document.getElementById('fieldExposure').value = data.credit_exposure;
                    if (data.initial_credit_limit !== undefined && data.initial_credit_limit !== null && data.initial_credit_limit !== '') document.getElementById('fieldInitialLimit').value = data.initial_credit_limit;
                    if (data.deposit_amount !== undefined && data.deposit_amount !== null && data.deposit_amount !== '') document.getElementById('fieldDeposit').value = data.deposit_amount;
                    if (data.total_credit_limit !== undefined && data.total_credit_limit !== null && data.total_credit_limit !== '') document.getElementById('fieldTotalLimit').value = data.total_credit_limit;
                    if (data.open_invoices !== undefined) document.getElementById('fieldOpenInvoices').value = data.open_invoices;
                    if (data.write_off_amount !== undefined && data.write_off_amount !== null) document.getElementById('fieldWriteOff').value = data.write_off_amount;
                    if (data.barring_reason !== undefined && data.barring_reason !== null) document.getElementById('fieldBarringReason').value = data.barring_reason;
                    if (data.card_status) _setSelectOrAdd('fieldCardStatus', data.card_status, 'Active');
"""
assert old_assign in body
body = body.replace(old_assign, new_assign)

prefix = r'''// Standalone IR Status page: Current Balance upload + field-source/column mapping
function _irStatusToast(message, type) {
    if (window.showToast) {
        window.showToast(message, type || 'info');
    } else {
        console.log('[IR Status]', message);
    }
}

function _irBootstrap() {
    if (!window.IR_STATUS_BOOTSTRAP) {
        window.IR_STATUS_BOOTSTRAP = { fields: [], database_columns: [], current_balance_columns: [] };
    }
    if (!Array.isArray(window.IR_STATUS_BOOTSTRAP.fields)) window.IR_STATUS_BOOTSTRAP.fields = [];
    if (!Array.isArray(window.IR_STATUS_BOOTSTRAP.database_columns)) window.IR_STATUS_BOOTSTRAP.database_columns = [];
    if (!Array.isArray(window.IR_STATUS_BOOTSTRAP.current_balance_columns)) window.IR_STATUS_BOOTSTRAP.current_balance_columns = [];
    return window.IR_STATUS_BOOTSTRAP;
}

function _irFieldDef(key) {
    return _irBootstrap().fields.find(f => f.key === key) || null;
}

function _setSelectOrAdd(selectId, value, fallback) {
    const el = document.getElementById(selectId);
    if (!el) return;
    const v = String(value === undefined || value === null ? (fallback || '') : value).trim();
    if (!Array.from(el.options).some(o => o.value === v)) {
        const opt = document.createElement('option');
        opt.value = v;
        opt.textContent = v || '—';
        el.appendChild(opt);
    }
    el.value = v;
}

function _populateFieldColumnSelect(key, source) {
    const colEl = document.getElementById('column_' + key);
    if (!colEl) return;
    const boot = _irBootstrap();
    const def = _irFieldDef(key) || {};
    const columns = source === 'current_balance' ? boot.current_balance_columns : boot.database_columns;
    let preferred = source === 'current_balance'
        ? (def.current_balance_column || (def.source === 'current_balance' ? def.column : '') || '')
        : (def.database_column || (def.source === 'database' ? def.column : '') || '');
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
    colEl.value = preferred && (seen.has(preferred) || preferred) ? preferred : '';
}

function handleFieldSourceChange(key) {
    const sourceEl = document.getElementById('source_' + key);
    const colEl = document.getElementById('column_' + key);
    if (!sourceEl) return;
    const source = sourceEl.value;
    const def = _irFieldDef(key);
    if (def) {
        if (source === 'current_balance') {
            def.current_balance_column = colEl ? colEl.value : (def.current_balance_column || '');
        } else {
            def.database_column = colEl ? colEl.value : (def.database_column || '');
        }
        def.source = source;
    }
    _populateFieldColumnSelect(key, source);
    if (def && colEl) {
        if (source === 'current_balance') def.current_balance_column = colEl.value;
        else def.database_column = colEl.value;
        def.column = colEl.value;
    }
    const badge = document.querySelector('.field-source-badge[data-field-key="' + key + '"]');
    if (badge) {
        if (source === 'current_balance') {
            badge.className = 'badge bg-info-subtle text-info border border-info-subtle field-source-badge';
            badge.textContent = 'Current Balance';
        } else {
            badge.className = 'badge bg-primary-subtle text-primary border border-primary-subtle field-source-badge';
            badge.textContent = 'Database';
        }
    }
    const row = document.querySelector('#irFieldMappingBody tr[data-field-key="' + key + '"]');
    if (row) {
        row.classList.toggle('is-current-balance', source === 'current_balance');
        row.classList.toggle('is-database', source !== 'current_balance');
    }
}

function collectFieldMapping() {
    const rows = document.querySelectorAll('#irFieldMappingBody tr[data-field-key]');
    const fields = [];
    rows.forEach(row => {
        const key = row.getAttribute('data-field-key');
        const sourceEl = row.querySelector('.field-source-select');
        const colEl = row.querySelector('.field-column-select');
        if (!key || !sourceEl) return;
        fields.push({
            key: key,
            source: sourceEl.value,
            column: colEl ? colEl.value : ''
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
            _irStatusToast('IR Status field mapping saved successfully!', 'success');
        })
        .catch(err => {
            if (btn) { btn.disabled = false; btn.innerHTML = original; }
            _irStatusToast('Failed to save field mapping: ' + err.message, 'danger');
        });
}

function resetFieldMapping() {
    if (!confirm('Reset all IR Status field mappings to defaults (Database for profile/card fields, Current Balance for the six balance/status fields)?')) return;
    fetch('/ir-status/api/config/reset', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'X-Requested-With': 'XMLHttpRequest' },
        body: JSON.stringify({})
    })
        .then(res => res.json())
        .then(data => {
            if (!data.success) throw new Error(data.error || 'Reset failed.');
            _irStatusToast('IR Status field mapping reset to defaults.', 'success');
            setTimeout(() => window.location.reload(), 450);
        })
        .catch(err => _irStatusToast('Failed to reset field mapping: ' + err.message, 'danger'));
}

function uploadCurrentBalance(event) {
    if (event) event.preventDefault();
    const fileInput = document.getElementById('currentBalanceFile');
    if (!fileInput || !fileInput.files || !fileInput.files.length) {
        _irStatusToast('Please choose a Current Balance report file to upload.', 'warning');
        return;
    }
    const btn = document.getElementById('btnUploadCurrentBalance');
    const original = btn ? btn.innerHTML : '';
    if (btn) {
        btn.disabled = true;
        btn.innerHTML = '<i class="fa-solid fa-spinner fa-spin me-1"></i> Uploading...';
    }
    const formData = new FormData();
    formData.append('file', fileInput.files[0]);
    const pwdEl = document.getElementById('currentBalancePassword');
    if (pwdEl && pwdEl.value.trim()) formData.append('password', pwdEl.value.trim());

    fetch('/ir-status/upload-current-balance', {
        method: 'POST',
        headers: { 'X-Requested-With': 'XMLHttpRequest' },
        body: formData
    })
        .then(res => res.json().then(data => ({ ok: res.ok, data })))
        .then(({ ok, data }) => {
            if (btn) { btn.disabled = false; btn.innerHTML = original; }
            if (!ok || !data.success) {
                throw new Error(data.error || data.message || 'Upload failed.');
            }
            _irStatusToast(data.message || 'Current Balance report uploaded successfully!', 'success');
            setTimeout(() => window.location.reload(), 600);
        })
        .catch(err => {
            if (btn) { btn.disabled = false; btn.innerHTML = original; }
            _irStatusToast('Current Balance upload failed: ' + err.message, 'danger');
        });
}

function deleteCurrentBalance() {
    if (!confirm('Remove the uploaded Current Balance report? The Database connection will remain active.')) return;
    fetch('/ir-status/delete-current-balance', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'X-Requested-With': 'XMLHttpRequest' },
        body: JSON.stringify({})
    })
        .then(res => res.json())
        .then(data => {
            if (!data.success) throw new Error(data.error || 'Delete failed.');
            _irStatusToast(data.message || 'Current Balance report removed.', 'success');
            setTimeout(() => window.location.reload(), 450);
        })
        .catch(err => _irStatusToast('Could not remove Current Balance report: ' + err.message, 'danger'));
}

'''

new_js = prefix + body
Path('web/static/js/ir_status.js').write_text(new_js, encoding='utf-8')
print('created web/static/js/ir_status.js lines:', len(new_js.splitlines()))
print('remaining legacy database api calls:', new_js.count('/database/api/'))
