// Database Hub page helpers (IR Status now lives in its own /ir-status page).

function _databaseToast(message, type) {
    if (window.showToast) {
        window.showToast(message, type || 'info');
    } else {
        console.log('[Database Hub]', message);
    }
}

// Password Management
function saveDatabaseBrandPassword(brand, inputId) {
    const fallbackId = brand === 'robi' ? 'dbPwdRobi' : 'dbPwdAirtel';
    const el = document.getElementById(inputId || fallbackId);
    const password = el ? el.value.trim() : '';
    fetch('/database/set-brand-password', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'X-Requested-With': 'XMLHttpRequest' },
        body: JSON.stringify({ brand, password })
    })
        .then(res => res.json())
        .then(data => {
            if (data.success) {
                _databaseToast(`Password for ${String(brand).toUpperCase()} saved successfully!`, 'success');
            } else {
                _databaseToast(`Failed: ${data.error || data.message || 'Unknown error'}`, 'danger');
            }
        })
        .catch(err => _databaseToast('Network error saving password: ' + err.message, 'danger'));
}

function saveDatabaseMasterPassword(inputId) {
    const el = document.getElementById(inputId || 'dbPwdMaster');
    const password = el ? el.value.trim() : '';
    fetch('/database/set-excel-password', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'X-Requested-With': 'XMLHttpRequest' },
        body: JSON.stringify({ password })
    })
        .then(res => res.json())
        .then(data => {
            if (data.success) {
                _databaseToast('Master password saved. Re-merge database to apply it to Database.xlsx.', 'success');
            } else {
                _databaseToast(`Failed: ${data.error || data.message || 'Unknown error'}`, 'danger');
            }
        })
        .catch(err => _databaseToast('Network error saving master password: ' + err.message, 'danger'));
}

function togglePasswordVisibility(inputId, btn) {
    const input = document.getElementById(inputId);
    if (!input) return;
    const isPassword = input.type === 'password';
    input.type = isPassword ? 'text' : 'password';
    const icon = btn ? btn.querySelector('i') : null;
    if (icon) {
        icon.className = isPassword ? 'fa-regular fa-eye-slash' : 'fa-regular fa-eye';
    }
}

// Live preview search / filtering
let _databaseSearchTimer = null;

function _filterDatabasePreview(query) {
    const q = String(query || '').trim().toLowerCase();
    const rows = document.querySelectorAll('#dbPreviewTableBody tr');
    rows.forEach(tr => {
        if (tr.querySelector('td[colspan]')) return; // empty-state row
        const text = tr.textContent.toLowerCase();
        tr.style.display = (!q || text.indexOf(q) !== -1) ? '' : 'none';
    });
}

function handleDatabaseSearch(e) {
    const input = document.getElementById('dbLiveSearchInput');
    const query = input ? input.value : '';
    if (e && e.key === 'Enter') {
        e.preventDefault();
        _filterDatabasePreview(query);
        return;
    }
    clearTimeout(_databaseSearchTimer);
    _databaseSearchTimer = setTimeout(() => _filterDatabasePreview(query), 120);
}

function executeDatabaseSearch() {
    const input = document.getElementById('dbLiveSearchInput');
    _filterDatabasePreview(input ? input.value : '');
}

document.addEventListener('DOMContentLoaded', function () {
    document.querySelectorAll('form[data-confirm]').forEach(form => {
        form.addEventListener('submit', function (ev) {
            const msg = form.getAttribute('data-confirm') || 'Are you sure?';
            if (window.showConfirmModal) {
                ev.preventDefault();
                window.showConfirmModal(msg, {
                    onConfirm: () => form.submit()
                });
            } else if (!window.confirm(msg)) {
                ev.preventDefault();
            }
        });
    });
});
