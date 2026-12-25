let currentMasterTab = 'daily';
    let currentExplorerCategory = 'database';
    let activeTableData = [];

    function switchMasterTab(tabName) {
        currentMasterTab = tabName;
        document.querySelectorAll('.master-tab-btn').forEach(btn => btn.classList.remove('active'));
        document.getElementById('panelDailyOperations').classList.add('d-none');
        document.getElementById('panelExplorer').classList.add('d-none');
        document.getElementById('panelRules').classList.add('d-none');

        if (tabName === 'daily') {
            document.getElementById('tabNavDaily').classList.add('active');
            document.getElementById('panelDailyOperations').classList.remove('d-none');
        } else if (tabName === 'explorer') {
            document.getElementById('tabNavExplorer').classList.add('active');
            document.getElementById('panelExplorer').classList.remove('d-none');
            loadExplorerCategory(currentExplorerCategory);
        } else if (tabName === 'rules') {
            document.getElementById('tabNavRules').classList.add('active');
            document.getElementById('panelRules').classList.remove('d-none');
            loadFixedDeclineNumbers();
            loadIRUnbillRules();
        }
    }

    // View specific category in Explorer
    function viewInExplorer(category) {
        currentExplorerCategory = category;
        switchMasterTab('explorer');
        loadExplorerCategory(category);
    }

    const IR_RULE_FIELDS = ['Company Name', 'Master Account', 'Account Number', 'C. Holder Name', 'Card No', 'BANK', 'MSISDN', 'USD Amount'];

    async function loadIRUnbillRules() {
        try {
            const resp = await fetch('/ir-unbill/api/rules');
            if (!resp.ok) throw new Error('Could not load rules');
            const rules = await resp.json();
            document.getElementById('rulePreviousMode').value = rules.previous_deduction_mode || 'approved_only';
            document.getElementById('ruleExcludeNoCards').checked = rules.exclude_no_cards !== false;
            document.getElementById('ruleExcludeExpired').checked = rules.exclude_expired_cards !== false;
            document.getElementById('ruleExcludeCardRemarks').checked = rules.exclude_card_remarks !== false;
            renderCustomRules(rules.custom_rules || []);
        } catch (error) {
            document.getElementById('customRulesList').textContent = 'Could not load saved rules. Refresh and try again.';
        }
    }

    async function savePhase1Rules() {
        const status = document.getElementById('phase1RuleStatus');
        status.textContent = 'Saving…';
        try {
            const response = await fetch('/ir-unbill/api/rules', {
                method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Requested-With': 'XMLHttpRequest' },
                body: JSON.stringify({
                    previous_deduction_mode: document.getElementById('rulePreviousMode').value,
                    exclude_no_cards: document.getElementById('ruleExcludeNoCards').checked,
                    exclude_expired_cards: document.getElementById('ruleExcludeExpired').checked,
                    exclude_card_remarks: document.getElementById('ruleExcludeCardRemarks').checked
                })
            });
            const data = await response.json();
            if (!response.ok) throw new Error(data.message || 'Unable to save');
            status.textContent = 'Saved';
            showToast('Phase 1 rules saved. They will apply on the next report run.');
        } catch (error) {
            status.textContent = error.message;
        }
    }

    function renderCustomRules(rules) {
        const list = document.getElementById('customRulesList');
        const activeCount = rules.filter(rule => rule.enabled !== false).length;
        document.getElementById('customRuleCount').textContent = `${activeCount} active · ${rules.length} total`;
        list.replaceChildren();
        if (!rules.length) {
            const empty = document.createElement('p');
            empty.className = 'text-muted small mb-0';
            empty.textContent = 'No custom rules yet. Add your first condition above.';
            list.appendChild(empty);
            return;
        }
        rules.forEach(rule => {
            const row = document.createElement('div'); row.className = 'custom-rule-item';
            const copy = document.createElement('div');
            const title = document.createElement('strong'); title.textContent = rule.name || 'Custom rule';
            const detail = document.createElement('small');
            detail.textContent = `${rule.field} ${rule.condition.replaceAll('_', ' ')}${rule.value ? ` “${rule.value}”` : ''} → ${rule.action === 'working' ? 'Keep in Working File' : "Don't Deduct"}`;
            copy.append(title, detail);
            const actions = document.createElement('div'); actions.className = 'custom-rule-actions';
            const toggle = document.createElement('button'); toggle.type = 'button'; toggle.className = 'btn btn-sm btn-outline-secondary';
            toggle.textContent = rule.enabled === false ? 'Enable' : 'Disable'; toggle.setAttribute('aria-label', `${toggle.textContent} ${rule.name}`);
            toggle.addEventListener('click', () => changeCustomRule(`/ir-unbill/api/rules/toggle/${encodeURIComponent(rule.id)}`, 'POST'));
            const remove = document.createElement('button'); remove.type = 'button'; remove.className = 'btn btn-sm btn-outline-danger'; remove.textContent = 'Remove';
            remove.setAttribute('aria-label', `Remove ${rule.name}`);
            remove.addEventListener('click', () => changeCustomRule(`/ir-unbill/api/rules/delete/${encodeURIComponent(rule.id)}`, 'POST'));
            actions.append(toggle, remove); row.append(copy, actions); list.appendChild(row);
        });
    }

    async function changeCustomRule(url, method) {
        try {
            const response = await fetch(url, { method, headers: { 'X-Requested-With': 'XMLHttpRequest' } });
            const data = await response.json();
            if (!response.ok) throw new Error(data.message || 'Rule update failed');
            await loadIRUnbillRules();
            showToast('Rule updated. Re-run report processing to refresh output files.');
        } catch (error) { showToast(error.message); }
    }

    async function saveCustomRule(event) {
        event.preventDefault();
        const field = document.getElementById('customRuleField').value;
        const condition = document.getElementById('customRuleCondition').value;
        const value = document.getElementById('customRuleValue').value.trim();
        if (!IR_RULE_FIELDS.includes(field) || (condition !== 'has_letters' && !value)) {
            showToast('Choose a valid field and enter a match value.'); return;
        }
        const payload = {
            name: document.getElementById('customRuleName').value.trim(), field, condition, value,
            action: document.getElementById('customRuleAction').value
        };
        try {
            const response = await fetch('/ir-unbill/api/rules/add', {
                method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Requested-With': 'XMLHttpRequest' },
                body: JSON.stringify(payload)
            });
            const data = await response.json();
            if (!response.ok) throw new Error(data.message || 'Could not save rule');
            document.getElementById('customRuleForm').reset();
            await loadIRUnbillRules();
            showToast('Custom rule saved. Re-run report processing to refresh output files.');
        } catch (error) { showToast(error.message); }
    }

    // Load Fixed Decline Numbers
    async function loadFixedDeclineNumbers() {
        try {
            const resp = await fetch('/ir-unbill/api/settings/fixed-decline-numbers');
            if (resp.ok) {
                const data = await resp.json();
                const nums = (data.fixed_numbers || []).join(', ');
                const inlineInput = document.getElementById('inlineFixedRecipientsInput');
                const settingsInput = document.getElementById('settingsFixedRecipientsInput');
                if (inlineInput) inlineInput.value = nums;
                if (settingsInput) settingsInput.value = nums;
            }
        } catch (e) {
            console.error('Failed to load fixed numbers:', e);
        }
    }

    async function saveInlineFixedRecipients() {
        const val = document.getElementById('inlineFixedRecipientsInput')?.value || '';
        await submitFixedRecipients(val);
    }

    async function saveSettingsFixedRecipients() {
        const val = document.getElementById('settingsFixedRecipientsInput')?.value || '';
        await submitFixedRecipients(val);
    }

    async function submitFixedRecipients(val) {
        try {
            const resp = await fetch('/ir-unbill/api/settings/fixed-decline-numbers', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json', 'X-Requested-With': 'XMLHttpRequest' },
                body: JSON.stringify({ numbers: val })
            });
            const data = await resp.json();
            if (resp.ok) {
                const status = document.getElementById('fixedRecipientsStatus');
                if (status) status.textContent = `${(data.fixed_numbers || []).length} recipient numbers saved`;
                showToast(data.message || 'Fixed decline recipients saved.');
                loadFixedDeclineNumbers();
            } else {
                showToast('Failed to save numbers: ' + data.message);
            }
        } catch (e) {
            showToast('Error saving numbers: ' + e.message);
        }
    }

    // Phase 1 Process
    async function executeProcessReports() {
        const btn = document.getElementById('btnProcessReports');
        if (btn) {
            btn.disabled = true;
            btn.innerHTML = '<i class="fa-solid fa-spinner fa-spin me-1"></i> Generating Reports...';
        }
        try {
            const dollarRate = document.getElementById('dollarRateInput')?.value || '';
            const resp = await fetch('/ir-unbill/process-reports', {
                method: 'POST',
                headers: { 
                    'X-Requested-With': 'XMLHttpRequest',
                    'Content-Type': 'application/json'
                },
                body: JSON.stringify({ dollar_rate: dollarRate })
            });
            const data = await resp.json();
            if (resp.ok) {
                showToast(`Success! Generated ${data.working_count || 0} Working rows and ${data.easypay_count || 0} Gateway rows.`);
                setTimeout(() => window.location.reload(), 700);
            } else {
                showToast('Pipeline failed: ' + (data.message || 'Error'));
                if (btn) {
                    btn.disabled = false;
                    btn.innerHTML = '<i class="fa-solid fa-bolt me-1"></i> Generate All Reports &amp; Deductions';
                }
            }
        } catch (err) {
            showToast('Request failed: ' + err.message);
            if (btn) {
                btn.disabled = false;
                btn.innerHTML = '<i class="fa-solid fa-bolt me-1"></i> Generate All Reports &amp; Deductions';
            }
        }
    }

    // Phase 2 Input Mode Toggle
    function switchStep2InputMode(mode) {
        const pasteSec = document.getElementById('step2PasteSection');
        const uploadSec = document.getElementById('step2UploadSection');
        const btnPaste = document.getElementById('btnModePaste');
        const btnUpload = document.getElementById('btnModeUpload');

        if (mode === 'paste') {
            if (pasteSec) pasteSec.style.display = 'block';
            if (uploadSec) uploadSec.style.display = 'none';
            btnPaste?.classList.add('active');
            btnUpload?.classList.remove('active');
        } else {
            if (pasteSec) pasteSec.style.display = 'none';
            if (uploadSec) uploadSec.style.display = 'block';
            btnPaste?.classList.remove('active');
            btnUpload?.classList.add('active');
        }
    }

    function clearStep2Paste() {
        const el = document.getElementById('step2PasteInput');
        if (el) el.value = '';
    }

    // Phase 2 Process
    async function executeStep2Process() {
        const btns = document.querySelectorAll('#btnExecuteStep2');
        const scope = document.getElementById('step2ScopeSelect')?.value || 'all';
        const pasteText = document.getElementById('step2PasteInput')?.value?.trim() || '';
        const fileInput = document.getElementById('step2FileInput');
        const hasFile = fileInput && fileInput.files && fileInput.files.length > 0;

        btns.forEach(b => {
            b.disabled = true;
            b.innerHTML = '<i class="fa-solid fa-spinner fa-spin me-1"></i> Processing EasyPay...';
        });

        try {
            let resp;
            if (hasFile) {
                const formData = new FormData();
                formData.append('settlement_file', fileInput.files[0]);
                formData.append('scope', scope);
                if (scope === 'unbill') formData.append('unbill_scope_only', '1');
                resp = await fetch('/ir-unbill/api/step2/generate', {
                    method: 'POST',
                    headers: { 'X-Requested-With': 'XMLHttpRequest' },
                    body: formData,
                });
            } else if (pasteText) {
                const formData = new FormData();
                formData.append('pasted_text', pasteText);
                formData.append('scope', scope);
                if (scope === 'unbill') formData.append('unbill_scope_only', '1');
                resp = await fetch('/ir-unbill/api/step2/generate', {
                    method: 'POST',
                    headers: { 'X-Requested-With': 'XMLHttpRequest' },
                    body: formData,
                });
            } else {
                resp = await fetch('/ir-unbill/api/step2/generate', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json', 'X-Requested-With': 'XMLHttpRequest' },
                    body: JSON.stringify({ scope: scope, unbill_scope_only: scope === 'unbill' }),
                });
            }

            const contentType = resp.headers.get('content-type') || '';
            let data;
            if (contentType.includes('application/json')) {
                data = await resp.json();
            } else {
                const rawText = await resp.text();
                throw new Error(`Server returned (${resp.status}): ${rawText.slice(0, 150)}`);
            }

            if (resp.ok && data.status === 'success') {
                const d = data.data || {};
                showToast(`Step 2 Done! ${d.approved_count || 0} Approved, ${d.corp_declined_count || 0} Corp Declined, ${d.ind_declined_count || 0} Ind Declined.`);
                setTimeout(() => window.location.reload(), 900);
            } else {
                showToast('Step 2 failed: ' + (data.message || 'Unknown error'));
                btns.forEach(b => {
                    b.disabled = false;
                    b.innerHTML = '<i class="fa-solid fa-bolt me-1"></i> Process EasyPay &amp; Generate Phase 2';
                });
            }
        } catch (err) {
            showToast('Step 2 error: ' + err.message);
            btns.forEach(b => {
                b.disabled = false;
                b.innerHTML = '<i class="fa-solid fa-bolt me-1"></i> Process EasyPay &amp; Generate Phase 2';
            });
        }
    }

    // Copy Content Helpers
    async function copyEasyPayContent() {
        try {
            const resp = await fetch('/ir-unbill/download/easypay_txt');
            if (resp.ok) {
                const text = await resp.text();
                navigator.clipboard.writeText(text).then(() => {
                    showToast('Copied Easy Pay Gateway TXT to clipboard!');
                });
            } else {
                showToast('Could not fetch Easy Pay TXT.');
            }
        } catch (e) {
            showToast('Copy failed: ' + e.message);
        }
    }

    async function copyStep2PostingContent() {
        try {
            const resp = await fetch('/ir-unbill/api/step2/content/posting');
            const data = await resp.json();
            const textToCopy = (data.data && data.data.tsv_text) || data.text || '';
            if (resp.ok && textToCopy) {
                navigator.clipboard.writeText(textToCopy).then(() => {
                    showToast('Copied Billing Posting table to clipboard!');
                });
            } else {
                showToast('Posting content not found.');
            }
        } catch (e) {
            showToast('Copy error: ' + e.message);
        }
    }

    async function copyStep2DeclineContent() {
        try {
            const resp = await fetch('/ir-unbill/api/step2/content/decline_sms');
            const data = await resp.json();
            const textToCopy = (data.data && data.data.tsv_text) || data.text || '';
            if (resp.ok && textToCopy) {
                navigator.clipboard.writeText(textToCopy).then(() => {
                    showToast('Copied Decline SMS list to clipboard!');
                });
            } else {
                showToast('Decline content not found.');
            }
        } catch (e) {
            showToast('Copy error: ' + e.message);
        }
    }

    async function copyStep2CorpContent() {
        try {
            const resp = await fetch('/ir-unbill/api/step2/content/corp_mail');
            const data = await resp.json();
            const textToCopy = (data.data && data.data.tsv_text) || data.text || '';
            if (resp.ok && textToCopy) {
                navigator.clipboard.writeText(textToCopy).then(() => {
                    showToast('Copied Corp Mail table to clipboard!');
                });
            } else {
                showToast('Corp Mail content not found.');
            }
        } catch (e) {
            showToast('Copy error: ' + e.message);
        }
    }

    async function copyStep2IndContent() {
        try {
            const resp = await fetch('/ir-unbill/api/step2/content/ind_declined');
            const data = await resp.json();
            const textToCopy = (data.data && data.data.tsv_text) || data.text || '';
            if (resp.ok && textToCopy) {
                navigator.clipboard.writeText(textToCopy).then(() => {
                    showToast('Copied Ind Declined table to clipboard!');
                });
            } else {
                showToast('Ind Declined content not found.');
            }
        } catch (e) {
            showToast('Copy error: ' + e.message);
        }
    }

    // Ingestion File Handlers
    function triggerFileInput(slotKey) {
        document.getElementById(`fileInput-${slotKey}`)?.click();
    }

    async function handleFileSelected(slotKey) {
        const input = document.getElementById(`fileInput-${slotKey}`);
        if (!input || !input.files || input.files.length === 0) return;
        const file = input.files[0];
        const formData = new FormData();
        formData.append('file', file);
        formData.append('source_key', slotKey);

        showToast(`Uploading ${file.name}...`);
        try {
            const resp = await fetch(`/ir-unbill/upload/${slotKey}`, {
                method: 'POST',
                headers: { 'X-Requested-With': 'XMLHttpRequest' },
                body: formData,
            });
            const data = await resp.json();
            if (resp.ok) {
                showToast(`Uploaded ${file.name} successfully! Click 'Generate All Reports & Deductions' to refresh.`);
                setTimeout(() => window.location.reload(), 600);
            } else {
                showToast('Upload failed: ' + (data.message || 'Error'));
            }
        } catch (err) {
            showToast('Upload error: ' + err.message);
        }
    }

    async function deleteSourceFile(slotKey) {
        if (!(await showConfirmModal(`Are you sure you want to remove ${slotKey} file?`, { title: 'Remove File', confirmText: 'Remove' }))) return;
        try {
            const resp = await fetch(`/ir-unbill/delete/${slotKey}`, {
                method: 'POST',
                headers: { 'X-Requested-With': 'XMLHttpRequest' },
            });
            const data = await resp.json();
            if (resp.ok) {
                showToast(`Removed file.`);
                window.location.reload();
            } else {
                showToast('Failed to remove: ' + data.message);
            }
        } catch (err) {
            showToast('Failed: ' + err.message);
        }
    }

    // Passwords Modal
    function openPasswordModal(brand) {
        document.getElementById('modalBrandTarget').value = brand;
        document.getElementById('pwdModalTitle').innerHTML = `<i class="fa-solid fa-key me-2"></i> ${brand.toUpperCase()} Excel Password`;
        document.getElementById('modalPasswordInput').value = '';
        const modal = new bootstrap.Modal(document.getElementById('passwordModal'));
        modal.show();
    }

    async function submitModalPassword() {
        const brand = document.getElementById('modalBrandTarget').value;
        const pwd = document.getElementById('modalPasswordInput').value;
        await submitBrandPassword(brand, pwd);
        bootstrap.Modal.getInstance(document.getElementById('passwordModal'))?.hide();
    }

    async function saveSettingsBrandPassword(brand) {
        const inputId = brand === 'robi' ? 'settingsPwdRobi' : 'settingsPwdAirtel';
        const pwd = document.getElementById(inputId)?.value || '';
        await submitBrandPassword(brand, pwd);
    }

    async function submitBrandPassword(brand, password) {
        try {
            const resp = await fetch('/ir-unbill/set-brand-password', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json', 'X-Requested-With': 'XMLHttpRequest' },
                body: JSON.stringify({ brand, password }),
            });
            if (resp.ok) showToast(`${brand.toUpperCase()} password saved!`);
        } catch (err) {
            showToast('Error: ' + err.message);
        }
    }

    async function saveDollarRate() {
        const rate = parseFloat(document.getElementById('dollarRateInput')?.value || 124.7);
        try {
            const resp = await fetch('/ir-unbill/set-dollar-rate', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json', 'X-Requested-With': 'XMLHttpRequest' },
                body: JSON.stringify({ dollar_rate: rate }),
            });
            if (resp.ok) showToast(`Dollar rate saved: ৳ ${rate}`);
        } catch (err) {
            showToast('Error: ' + err.message);
        }
    }

    async function submitPastedDeductions() {
        const text = document.getElementById('pasteDeductionsTextarea')?.value || '';
        if (!text.trim()) {
            showToast('Please paste records.');
            return;
        }
        try {
            const resp = await fetch('/ir-unbill/paste-deductions', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json', 'X-Requested-With': 'XMLHttpRequest' },
                body: JSON.stringify({ pasted_text: text }),
            });
            const data = await resp.json();
            if (resp.ok) {
                showToast('Deductions saved!');
                window.location.reload();
            } else {
                showToast('Failed: ' + data.message);
            }
        } catch (err) {
            showToast('Error: ' + err.message);
        }
    }

    async function confirmResetDailyData() {
        if (!(await showConfirmModal('Start New Day? This clears Daily Unbill and Previous Easypay while keeping consolidated Subscriber Database intact.', { title: 'Start New Day', confirmText: 'Reset Daily Data' }))) return;
        try {
            const resp = await fetch('/ir-unbill/new-day-reset', {
                method: 'POST',
                headers: { 'X-Requested-With': 'XMLHttpRequest' },
            });
            if (resp.ok) {
                showToast('New day initialized! Daily files reset.');
                window.location.reload();
            }
        } catch (e) {
            showToast('Reset failed: ' + e.message);
        }
    }

    // Explorer Category Loader
    async function loadExplorerCategory(cat) {
        currentExplorerCategory = cat;
        document.querySelectorAll('.subnav-pill').forEach(p => p.classList.remove('active'));
        document.getElementById(`subnav-${cat}`)?.classList.add('active');

        const thead = document.getElementById('explorerTableHead');
        const tbody = document.getElementById('explorerTableBody');
        tbody.innerHTML = `<tr><td colspan="10" class="text-center py-4 text-muted"><i class="fa-solid fa-spinner fa-spin me-2"></i> Loading ${cat}...</td></tr>`;

        try {
            let fetchUrl = `/ir-unbill/api/records?category=${cat}`;
            if (cat === 'corp_mail') fetchUrl = `/ir-unbill/api/records?category=corp_mail`;
            if (cat === 'ind_declined') fetchUrl = `/ir-unbill/api/records?category=ind_declined`;

            const resp = await fetch(fetchUrl);
            const data = await resp.json();
            if (resp.ok && data.records) {
                activeTableData = data.records;
                renderExplorerTable(activeTableData);
            } else {
                tbody.innerHTML = `<tr><td colspan="10" class="text-center py-4 text-muted">No records found.</td></tr>`;
            }
        } catch (e) {
            tbody.innerHTML = `<tr><td colspan="10" class="text-center py-4 text-danger">Failed to load: ${e.message}</td></tr>`;
        }
    }

    function renderExplorerTable(records) {
        const thead = document.getElementById('explorerTableHead');
        const tbody = document.getElementById('explorerTableBody');
        if (!records || records.length === 0) {
            tbody.innerHTML = `<tr><td colspan="10" class="text-center py-4 text-muted">No records matching search.</td></tr>`;
            return;
        }

        const cols = Object.keys(records[0]);
        let thHtml = '<tr>';
        cols.forEach(c => thHtml += `<th>${escapeHtml(c)}</th>`);
        thHtml += '</tr>';
        thead.innerHTML = thHtml;

        let tbHtml = '';
        records.slice(0, 100).forEach(r => {
            tbHtml += '<tr>';
            cols.forEach(c => {
                const val = r[c] !== null && r[c] !== undefined ? String(r[c]) : '';
                tbHtml += `<td>${escapeHtml(val)}</td>`;
            });
            tbHtml += '</tr>';
        });
        tbody.innerHTML = tbHtml;
    }

    function handleExplorerSearch() {
        const term = document.getElementById('explorerSearchInput')?.value.toLowerCase().trim() || '';
        if (!term) {
            renderExplorerTable(activeTableData);
            return;
        }
        const filtered = activeTableData.filter(row => {
            return Object.values(row).some(v => String(v).toLowerCase().includes(term));
        });
        renderExplorerTable(filtered);
    }

    function escapeHtml(str) {
        if (!str) return '';
        return String(str)
            .replace(/&/g, '&amp;')
            .replace(/</g, '&lt;')
            .replace(/>/g, '&gt;')
            .replace(/"/g, '&quot;')
            .replace(/'/g, '&#039;');
    }

    function showToast(msg) {
        const toast = document.createElement('div');
        toast.className = 'position-fixed bottom-0 end-0 p-3';
        toast.style.zIndex = '9999';
        toast.innerHTML = `
            <div class="toast show align-items-center text-white bg-dark border-0 shadow-lg" role="alert">
                <div class="d-flex">
                    <div class="toast-body small fw-semibold">
                        <i class="fa-solid fa-circle-check text-success me-2"></i> ${escapeHtml(msg)}
                    </div>
                    <button type="button" class="btn-close btn-close-white me-2 m-auto" data-bs-dismiss="toast"></button>
                </div>
            </div>`;
        document.body.appendChild(toast);
        setTimeout(() => toast.remove(), 3500);
    }

    document.addEventListener('DOMContentLoaded', () => {
        loadFixedDeclineNumbers();
    });
