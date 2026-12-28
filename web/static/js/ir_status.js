// Standalone IR Status page: compact Current Balance upload + Multiple MSISDN (bulk) workspace.
function _irStatusToast(message, type) {
    if (window.showToast) {
        window.showToast(message, type || 'info');
    } else {
        console.log('[IR Status]', message);
    }
}

function _irBootstrap() {
    if (!window.IR_STATUS_BOOTSTRAP) {
        window.IR_STATUS_BOOTSTRAP = { fields: [], database_columns: [], current_balance_columns: [], output_columns: [] };
    }
    const boot = window.IR_STATUS_BOOTSTRAP;
    if (!Array.isArray(boot.fields)) boot.fields = [];
    if (!Array.isArray(boot.database_columns)) boot.database_columns = [];
    if (!Array.isArray(boot.current_balance_columns)) boot.current_balance_columns = [];
    if (!Array.isArray(boot.output_columns)) boot.output_columns = [];
    return boot;
}

function _irResultColumns() {
    const cols = _irBootstrap().output_columns || [];
    if (cols.length) return cols;
    return [
        { key: 'msisdn', label: 'MSISDN' },
        { key: 'company_name', label: 'Company/Owner Name' },
        { key: 'hlr_status', label: 'HLR Status (Roaming)' },
        { key: 'cbs_status', label: 'Roaming CBS Bill Summery Status' },
        { key: 'ir_data_plan', label: 'IR Data Plan' },
        { key: 'current_balance', label: 'Current Balance BDT' },
        { key: 'ir_unbilled', label: 'IR Unbilled BDT' },
        { key: 'credit_exposure', label: 'Credit Exposure BDT' },
        { key: 'initial_credit_limit', label: 'Initial Credit Limit' },
        { key: 'deposit_amount', label: 'Deposit Amount' },
        { key: 'total_credit_limit', label: 'Total Credit Limit' },
        { key: 'card_no', label: 'Card No' },
        { key: 'expiry', label: 'Expiry' },
        { key: 'bank', label: 'Bank' },
        { key: 'card_status', label: 'Card/Deduction Status' }
    ];
}

function _irFormatBulkValue(r, key) {
    if (!r) return '';
    if (key === 'card_no') {
        return String(r.card_no_display || r.card_no || (r.is_single_app ? 'Single App' : '') || '');
    }
    const value = r[key];
    if (value === undefined || value === null) return '';
    return String(value);
}

function escapeHtml(str) {
    return String(str === undefined || str === null ? '' : str)
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;')
        .replace(/'/g, '&#039;');
}

// ---------------------------------------------------------------------------
// Current Balance upload / delete
// ---------------------------------------------------------------------------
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

// ---------------------------------------------------------------------------
// Multiple MSISDN (Bulk) lookup, results table, copy & template download
// ---------------------------------------------------------------------------
let _lastBulkResults = [];

function parseRawMsisdns(text) {
    return String(text || '')
        .split(/[\r\n,;\s]+/)
        .map(s => s.trim())
        .filter(s => s.length > 0);
}

function updateBulkCount() {
    const textarea = document.getElementById('textareaBulkMsisdns');
    const text = textarea ? textarea.value : '';
    const list = parseRawMsisdns(text);
    const badge = document.getElementById('bulkStatusCountBadge');
    if (badge) badge.textContent = `${list.length} MSISDNs`;
}

function _bulkEmptyRow(message) {
    const span = _irResultColumns().length + 1;
    return `
        <tr>
            <td colspan="${span}" class="text-center text-muted py-4">
                ${message}
            </td>
        </tr>
    `;
}

function clearBulkMsisdns() {
    const textarea = document.getElementById('textareaBulkMsisdns');
    if (textarea) textarea.value = '';
    updateBulkCount();
    const tbody = document.getElementById('bulkResultsTbody');
    if (tbody) {
        tbody.innerHTML = _bulkEmptyRow('<i class="fa-solid fa-arrow-left me-1"></i> Paste MSISDNs on the left and click "Lookup All MSISDNs"');
    }
    _lastBulkResults = [];
    const copyBtn = document.getElementById('btnBulkCopyTsv');
    const dlBtn = document.getElementById('btnBulkDownloadExcel');
    if (copyBtn) copyBtn.disabled = true;
    if (dlBtn) dlBtn.disabled = true;
}

function executeBulkLookup() {
    const textarea = document.getElementById('textareaBulkMsisdns');
    const list = parseRawMsisdns(textarea ? textarea.value : '');
    if (list.length === 0) {
        _irStatusToast('Please paste at least one MSISDN.', 'warning');
        return;
    }

    const btn = document.getElementById('btnExecuteBulkLookup');
    const originalHtml = btn ? btn.innerHTML : '';
    if (btn) {
        btn.disabled = true;
        btn.innerHTML = '<i class="fa-solid fa-spinner fa-spin me-1"></i> Searching...';
    }

    fetch('/ir-status/api/lookup-msisdns', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ msisdns: list })
    })
        .then(res => res.json())
        .then(data => {
            if (btn) { btn.disabled = false; btn.innerHTML = originalHtml; }
            if (!data.success) {
                _irStatusToast('Lookup failed: ' + (data.message || data.error || 'Unknown error'), 'danger');
                return;
            }
            _lastBulkResults = data.results || [];
            renderBulkResultsTable(_lastBulkResults);
        })
        .catch(err => {
            if (btn) { btn.disabled = false; btn.innerHTML = originalHtml; }
            _irStatusToast('Error during bulk lookup: ' + err.message, 'danger');
        });
}

function renderBulkResultsTable(results) {
    const tbody = document.getElementById('bulkResultsTbody');
    if (!tbody) return;
    const cols = _irResultColumns();
    const copyBtn = document.getElementById('btnBulkCopyTsv');
    const dlBtn = document.getElementById('btnBulkDownloadExcel');

    if (!results || results.length === 0) {
        tbody.innerHTML = _bulkEmptyRow('No records found.');
        if (copyBtn) copyBtn.disabled = true;
        if (dlBtn) dlBtn.disabled = true;
        return;
    }

    let html = '';
    results.forEach((r, idx) => {
        html += '<tr>';
        html += `<td class="text-muted small">${idx + 1}</td>`;
        cols.forEach(col => {
            const val = escapeHtml(_irFormatBulkValue(r, col.key));
            const isMsisdn = col.key === 'msisdn';
            const isCard = col.key === 'card_no' || col.key === 'expiry';
            const cls = [isMsisdn ? 'fw-bold font-monospace' : '', isCard ? 'font-monospace' : ''].filter(Boolean).join(' ');
            html += `<td${cls ? ` class="${cls}"` : ''}>${val}</td>`;
        });
        html += '</tr>';
    });

    tbody.innerHTML = html;
    if (copyBtn) copyBtn.disabled = false;
    if (dlBtn) dlBtn.disabled = false;
}

function copyBulkResultsTsv() {
    if (!_lastBulkResults || _lastBulkResults.length === 0) return;
    const cols = _irResultColumns();
    const header = cols.map(c => c.label).join('\t');
    let tsv = header + '\n';
    _lastBulkResults.forEach(r => {
        const row = cols.map(c => _irFormatBulkValue(r, c.key).replace(/[\t\r\n]+/g, ' '));
        tsv += row.join('\t') + '\n';
    });

    const done = () => _irStatusToast('Copied results (TSV) for Excel!', 'success');
    if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(tsv).then(done).catch(() => fallbackCopyBulkTsv(tsv, done));
    } else {
        fallbackCopyBulkTsv(tsv, done);
    }
}

function fallbackCopyBulkTsv(text, done) {
    const ta = document.createElement('textarea');
    ta.value = text;
    document.body.appendChild(ta);
    ta.select();
    try { document.execCommand('copy'); } catch (e) { /* ignore */ }
    document.body.removeChild(ta);
    if (done) done();
}

function downloadBulkExcel() {
    if (!_lastBulkResults || _lastBulkResults.length === 0) return;
    const dlBtn = document.getElementById('btnBulkDownloadExcel');
    const original = dlBtn ? dlBtn.innerHTML : '';
    if (dlBtn) {
        dlBtn.disabled = true;
        dlBtn.innerHTML = '<i class="fa-solid fa-spinner fa-spin me-1"></i> Preparing...';
    }
    fetch('/ir-status/api/ir-status/download-bulk-excel', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ items: _lastBulkResults, results: _lastBulkResults })
    })
        .then(res => {
            if (!res.ok) throw new Error('Download failed');
            return res.blob();
        })
        .then(blob => {
            if (dlBtn) { dlBtn.disabled = false; dlBtn.innerHTML = original; }
            const tpl = (_irBootstrap().template || {}).original_filename || 'M_IR Status.xlsx';
            const stem = String(tpl).replace(/\.[^.]+$/, '') || 'M_IR Status';
            const url = window.URL.createObjectURL(blob);
            const a = document.createElement('a');
            a.href = url;
            a.download = `${stem}_${new Date().toISOString().slice(0, 10)}.xlsx`;
            document.body.appendChild(a);
            a.click();
            a.remove();
            window.URL.revokeObjectURL(url);
            _irStatusToast('Excel file downloaded using the template!', 'success');
        })
        .catch(err => {
            if (dlBtn) { dlBtn.disabled = false; dlBtn.innerHTML = original; }
            _irStatusToast('Error downloading Excel: ' + err.message, 'danger');
        });
}

// Initialize counters on page load.
document.addEventListener('DOMContentLoaded', function() {
    updateBulkCount();
});
