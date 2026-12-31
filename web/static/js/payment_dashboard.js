// Payment Rules Studio controller.
// This file keeps the historical payment_dashboard.js filename for backwards
// compatibility; the Payment Update workspace lives in payment_dashboard_update.js.
    function escapeHtml(value) {
        return String(value === null || value === undefined ? '' : value).replace(/[&<>"']/g, ch => ({
            '&': '&amp;',
            '<': '&lt;',
            '>': '&gt;',
            '"': '&quot;',
            "'": '&#39;'
        }[ch]));
    }

    let currentTemplateColumnList = [];
    let currentColumnMappingRows = [];
    let rulesBreakdownColumns = [];
    let rulesBreakdownRows = [];
    let colMapPreviewSeq = 0;
    let colMapPreviewResults = {};
    let colMapValidationTimer = null;
    let lastColumnMapValidation = { errors: 0, warnings: 0, issues: [] };
    let lastColumnMapValidationOp = '';
    let fullOutputPreviewSeq = 0;
    let paymentRulesDirty = false;
    let paymentRulesSaving = false;
    let dirtyOperations = new Set();
    let paymentRulesLastSavedAt = null;
    let paymentRulesLastSavedSummary = '';

    // Warn before leaving with unsaved Rules Studio edits.
    window.addEventListener('beforeunload', (event) => {
        if (!paymentRulesDirty) return;
        event.preventDefault();
        event.returnValue = '';
    });

    // Initialize page-specific state on load
    document.addEventListener('DOMContentLoaded', () => {
        if (document.getElementById('panelRules')) {
            loadPaymentRules();
            const rulesPanel = document.getElementById('panelRules');
            const markIfRealEdit = (event) => {
                const target = event.target;
                if (!target || !target.matches) return;
                if (!target.matches('input:not([type="file"]), select, textarea')) return;
                if (target.closest('#templateColumnMapBody')) return;
                markPaymentRulesDirty();
            };
            rulesPanel.addEventListener('input', markIfRealEdit);
            rulesPanel.addEventListener('change', markIfRealEdit);
            // Ctrl+S / Cmd+S saves Rules Studio changes instead of opening the browser save dialog.
            document.addEventListener('keydown', (event) => {
                if (!(event.ctrlKey || event.metaKey) || event.altKey) return;
                if (String(event.key || '').toLowerCase() !== 's') return;
                if (rulesPanel.classList.contains('d-none')) return;
                event.preventDefault();
                if (!paymentRulesDirty) {
                    showToast('All changes are already saved.');
                    return;
                }
                savePaymentRules();
            });
        }
    });

    // ========================================================================
    // PAYMENT RULES STUDIO CONTROLLER
    // ========================================================================
    
    let currentOp = 'FTR';
    let rulesFormHydrated = false;
    const DEFAULT_OPERATION_RULES = {
        'FTR': { remarks_formula: '={WIC} & "_BDT" & {AMOUNT}', reason_code_formula: 'BDT{AMOUNT}', card_type: 'CHECK', check_number: 'FTR' },
        'CHQ': { remarks_formula: '="CHQ" & {CHQ_NO} & "_BDT" & {AMOUNT}', reason_code_formula: 'BDT{AMOUNT}', card_type: 'CHECK', check_number: '{CHQ_NO}' },
        'CASH': { remarks_formula: '={WIC} & "_BDT" & {AMOUNT}', reason_code_formula: 'BDT{AMOUNT}', card_type: 'CASH', check_number: 'CASH' },
        'CARD': { remarks_formula: '={WIC} & "_AUTH" & {AUTH_CODE} & "_BDT" & {AMOUNT}', reason_code_formula: 'AUTH{AUTH_CODE}', card_type: 'CARD', check_number: '{AUTH_CODE}' }
    };
    let operationRules = JSON.parse(JSON.stringify(DEFAULT_OPERATION_RULES));

    function saveCurrentOpForm() {
        if (!operationRules[currentOp]) operationRules[currentOp] = {};
        const rf = document.getElementById('opRemarksFormula');
        const rcf = document.getElementById('opReasonFormula');
        const cnf = document.getElementById('opCheckNumberFormula');
        const ctf = document.getElementById('opCardTypeFormula');
        if (rf) operationRules[currentOp].remarks_formula = rf.value.trim();
        if (rcf) operationRules[currentOp].reason_code_formula = rcf.value.trim();
        if (cnf) operationRules[currentOp].check_number = cnf.value.trim();
        if (ctf) operationRules[currentOp].card_type = ctf.value.trim();
    }

    const BUILTIN_OPERATIONS = new Set(['FTR', 'CHQ', 'CASH', 'CARD']);
    let vlookupRows = [
        { key: 'EBL', value: 'Eastern Bank PLC' },
        { key: 'DBBL', value: 'Dutch-Bangla Bank' },
        { key: 'KCP', value: 'Key Corporate' }
    ];
    let evalDebounceTimer = null;

    function switchExcelSheet(sheetNum, options) {
        // Column Sources is the single working surface. The former sheet numbers
        // now open and scroll to inline sections instead of hiding one another:
        // 1 = sample row & output preview, 2 = advanced settings, 3 = alias of 2.
        const requested = sheetNum === 3 ? 2 : sheetNum;
        const shouldScroll = !options || options.scroll !== false;
        const openAndScroll = (panel) => {
            if (!panel) return;
            panel.open = true;
            if (shouldScroll && panel.scrollIntoView) {
                panel.scrollIntoView({ behavior: 'smooth', block: 'start' });
            }
        };
        if (requested === 4) {
            renderBreakdownColumnDatalist();
            renderOperationFormulaTokens();
            updateColumnMapPreviews();
            const hub = document.getElementById('excelSheet4');
            if (shouldScroll && hub && hub.scrollIntoView) {
                hub.scrollIntoView({ behavior: 'smooth', block: 'start' });
            }
        } else if (requested === 1) {
            updateFormulaPreview();
            openAndScroll(document.getElementById('samplePreviewPanel'));
        } else if (requested === 2) {
            openAndScroll(document.getElementById('advancedSettingsPanel'));
        }
        updateRulesStepIndicator(requested);
    }

    function updateRulesStepIndicator(sheetNum) {
        const mapBtn = document.getElementById('stepMapBtn');
        const previewBtn = document.getElementById('stepPreviewBtn');
        const opBtn = document.getElementById('stepOperationBtn');
        const isPreview = sheetNum === 1;
        const isMapping = sheetNum === 4 || sheetNum === 2;
        if (mapBtn) {
            mapBtn.classList.toggle('is-active', isMapping);
            mapBtn.classList.toggle('is-done', isPreview);
        }
        if (previewBtn) {
            previewBtn.classList.toggle('is-active', isPreview);
            previewBtn.classList.remove('is-done');
        }
        if (opBtn) {
            opBtn.classList.add('is-done');
            opBtn.classList.remove('is-active');
        }
    }

    function focusOperationSelector() {
        const tabs = document.getElementById('opRuleTabs');
        if (tabs && tabs.scrollIntoView) {
            tabs.scrollIntoView({ behavior: 'smooth', block: 'center' });
        }
    }

    function renderOperationTabs() {
        const host = document.getElementById('opRuleTabs');
        const dd = document.getElementById('opFormatDropdown');
        if (!host) return;
        const options = dd
            ? Array.from(dd.options).map(o => ({ value: String(o.value || '').toUpperCase(), label: o.textContent || o.value }))
            : ['FTR', 'CHQ', 'CASH', 'CARD'].map(op => ({ value: op, label: op }));
        if (!options.some(o => o.value === currentOp)) {
            options.push({ value: currentOp, label: currentOp });
        }
        host.innerHTML = options.map(op => {
            const active = op.value === currentOp;
            const isDirty = dirtyOperations.has(op.value);
            const dirtyTitle = isDirty ? ' title="This operation has unsaved changes"' : '';
            return `<button type="button" class="op-rule-tab${active ? ' active' : ''}" role="tab"
                        aria-selected="${active ? 'true' : 'false'}" data-op-tab="${escapeHtml(op.value)}"${dirtyTitle}
                        onclick="switchOperationRule('${escapeHtml(op.value)}')">${escapeHtml(op.label)}${isDirty ? '<span class="op-tab-dirty"></span>' : ''}</button>`;
        }).join('');
        renderCopyMappingOptions();
    }

    function renderCopyMappingOptions() {
        const select = document.getElementById('copyMappingFromOp');
        if (!select) return;
        const dd = document.getElementById('opFormatDropdown');
        const ops = dd
            ? Array.from(dd.options).map(o => ({ value: String(o.value || '').toUpperCase(), label: o.textContent || o.value }))
            : Object.keys(operationRules).map(op => ({ value: op, label: op }));
        const seen = new Set();
        const others = ops.filter(op => {
            if (!op.value || op.value === currentOp || seen.has(op.value)) return false;
            seen.add(op.value);
            return true;
        });
        const previous = select.value;
        select.innerHTML = others.length
            ? others.map(op => `<option value="${escapeHtml(op.value)}">${escapeHtml(op.label)}</option>`).join('')
            : '<option value="">No other operations</option>';
        if (others.some(op => op.value === previous)) select.value = previous;
        select.disabled = !others.length;
        const copyBtn = document.getElementById('btnCopyMappingFromOp');
        if (copyBtn) copyBtn.disabled = !others.length;
    }

    function markPaymentRulesDirty() {
        paymentRulesDirty = true;
        dirtyOperations.add(currentOp);
        try {
            localStorage.setItem('payment_rules_dirty', '1');
        } catch (e) {
            // Local storage is optional; dirty state still lives in memory.
        }
        updatePaymentRulesSaveState();
        renderOperationTabs();
    }

    function updatePaymentRulesSaveState() {
        const textEl = document.getElementById('paymentRulesSaveState');
        const badgeEl = document.getElementById('paymentRulesDirtyBadge');
        if (badgeEl) badgeEl.classList.toggle('d-none', !paymentRulesDirty);
        const saveBtn = document.getElementById('btnSavePaymentRules');
        if (saveBtn) {
            saveBtn.disabled = paymentRulesSaving || !paymentRulesDirty;
            saveBtn.innerHTML = paymentRulesSaving
                ? '<i class="fa-solid fa-spinner fa-spin me-1"></i> Saving...'
                : '<i class="fa-solid fa-floppy-disk me-1"></i> Save Changes';
        }
        const discardBtn = document.getElementById('btnDiscardRuleChanges');
        if (discardBtn) discardBtn.disabled = paymentRulesSaving || !paymentRulesDirty;
        if (!textEl) return;
        const dirtyNames = Array.from(dirtyOperations);
        if (paymentRulesDirty) {
            const scope = dirtyNames.length ? ` in ${dirtyNames.join(', ')}` : '';
            textEl.textContent = paymentRulesLastSavedAt
                ? `Unsaved changes${scope} · last saved ${paymentRulesLastSavedAt}`
                : `Unsaved changes${scope}`;
            textEl.className = 'small text-warning-emphasis fw-semibold';
        } else if (paymentRulesLastSavedAt) {
            const summary = paymentRulesLastSavedSummary ? ` · ${paymentRulesLastSavedSummary}` : '';
            textEl.textContent = `Last saved ${paymentRulesLastSavedAt}${summary}`;
            textEl.className = 'small text-success fw-semibold';
        } else {
            textEl.textContent = 'All changes saved';
            textEl.className = 'small text-muted fw-semibold';
        }
    }

    function updateOperationContextHeader() {
        const nameEl = document.getElementById('operationContextName');
        if (nameEl) nameEl.textContent = currentOp;
        const metaEl = document.getElementById('operationContextMeta');
        const statusEl = document.getElementById('operationContextStatus');
        const rows = (currentColumnMappingRows && currentColumnMappingRows.length)
            ? currentColumnMappingRows
            : getColumnMappingRows();
        const required = rows.filter(row => COL_MAP_REQUIRED_KEYS.has(String(row.name || '').toUpperCase()));
        const opData = operationRules[currentOp] || {};
        const colMap = (opData.column_field_map && typeof opData.column_field_map === 'object') ? opData.column_field_map : {};
        const requiredMapped = required.filter(row => {
            const rawSpec = getColMapSpec(colMap, row.name) || row.defaultSpec || getDefaultTemplateColumnSource(row.name);
            return parseColMapSpec(rawSpec).type !== 'BLANK';
        }).length;
        if (metaEl) {
            const kind = BUILTIN_OPERATIONS.has(currentOp) ? 'Built-in operation' : 'Custom operation';
            metaEl.textContent = `${kind} · ${rows.length} output column${rows.length === 1 ? '' : 's'} · ${requiredMapped} of ${required.length} required mapped`;
        }
        if (!statusEl) return;
        if (lastColumnMapValidationOp !== currentOp) {
            statusEl.textContent = 'Checking…';
            statusEl.className = 'badge bg-light text-secondary border';
            return;
        }
        const errors = Number(lastColumnMapValidation && lastColumnMapValidation.errors) || 0;
        const warnings = Number(lastColumnMapValidation && lastColumnMapValidation.warnings) || 0;
        if (errors) {
            statusEl.textContent = `Fix ${errors}`;
            statusEl.className = 'badge col-map-status-error';
        } else if (warnings) {
            statusEl.textContent = `Review ${warnings}`;
            statusEl.className = 'badge col-map-status-warn';
        } else {
            statusEl.textContent = 'Ready';
            statusEl.className = 'badge col-map-status-ok';
        }
    }

    function markPaymentRulesSaved(summary) {
        const now = new Date();
        paymentRulesLastSavedAt = now.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' });
        paymentRulesLastSavedSummary = summary || '';
        paymentRulesDirty = false;
        dirtyOperations.clear();
        try {
            localStorage.removeItem('payment_rules_dirty');
        } catch (e) {
            // Ignore unavailable storage.
        }
        updatePaymentRulesSaveState();
        renderOperationTabs();
        if (typeof window.refreshRulesVersionCount === 'function') {
            window.refreshRulesVersionCount();
        }
    }

    let activeFormulaInput = null;

    function setActiveFormulaInput(input) {
        if (!input) return;
        activeFormulaInput = input;
    }

    function getActiveFormulaInput() {
        if (activeFormulaInput && document.body.contains(activeFormulaInput)) return activeFormulaInput;
        return document.getElementById('opRemarksFormula');
    }

    function renderOperationFormulaTokens() {
        const host = document.getElementById('operationFormulaTokens');
        if (!host) return;
        const tokens = getFormulaTokens();
        const fields = tokens.filter(t => t.group === 'field');
        const breakdown = tokens.filter(t => t.group === 'breakdown');
        const fieldHtml = fields.map(t =>
            `<button type="button" class="btn btn-outline-secondary" title="${escapeHtml(t.token)}" onclick="insertOperationFormulaToken('${escapeHtml(t.token)}')">${escapeHtml(t.label)}</button>`
        ).join('');
        const options = breakdown.map(t =>
            `<option value="${escapeHtml(t.token)}">${escapeHtml(t.label)}</option>`
        ).join('');
        host.innerHTML = fieldHtml + (breakdown.length
            ? `<select class="form-select form-select-sm" style="width: auto; max-width: 220px;" onchange="insertOperationFormulaToken(this.value); this.value='';">
                   <option value="">Insert breakdown column…</option>${options}
               </select>`
            : '');
    }

    function insertOperationFormulaToken(token) {
        if (!token) return;
        const input = getActiveFormulaInput();
        if (!input) return;
        insertTextAtCursor(input, token);
        // Fire the field's own input handler so dirty state, preview and validation all update.
        input.dispatchEvent(new Event('input', { bubbles: true }));
    }

    function getFormulaInputLabel(input) {
        if (!input) return 'Formula';
        if (input.dataset && input.dataset.formulaLabel) return input.dataset.formulaLabel;
        if (input.id) {
            const label = document.querySelector(`label[for="${input.id}"]`);
            if (label) return label.textContent.replace(/\s+/g, ' ').trim();
        }
        const rowEl = input.closest ? input.closest('[data-col-map-row]') : null;
        if (rowEl) {
            const idx = parseInt(rowEl.getAttribute('data-col-map-row'), 10);
            const columnName = currentColumnMappingRows[idx] && currentColumnMappingRows[idx].name;
            if (columnName) return `${columnName} formula`;
        }
        return input.getAttribute('aria-label') || 'Formula';
    }

    function setFormulaTestResult(html, variant = 'light') {
        const box = document.getElementById('formulaTestResult');
        if (!box) return;
        box.classList.remove('d-none', 'alert-light', 'alert-success', 'alert-warning', 'alert-danger');
        box.classList.add(`alert-${variant}`);
        box.innerHTML = html;
    }

    async function testActiveFormula() {
        const input = getActiveFormulaInput();
        if (!input) {
            setFormulaTestResult('<i class="fa-solid fa-triangle-exclamation me-1"></i>No formula field is active. Focus a formula input first.', 'warning');
            return;
        }
        const formula = String(input.value || '').trim();
        const label = getFormulaInputLabel(input);
        if (!formula) {
            setFormulaTestResult(`<i class="fa-solid fa-triangle-exclamation me-1"></i><strong>${escapeHtml(label)}</strong> is empty. Enter a formula first.`, 'warning');
            return;
        }
        const issue = getFormulaDelimiterIssue(formula);
        if (issue) {
            setFormulaTestResult(`<i class="fa-solid fa-circle-exclamation me-1"></i><strong>${escapeHtml(label)}</strong>: ${escapeHtml(issue)}`, 'danger');
            return;
        }
        const btn = document.getElementById('btnTestActiveFormula');
        const originalHtml = btn ? btn.innerHTML : '';
        if (btn) {
            btn.disabled = true;
            btn.innerHTML = '<i class="fa-solid fa-spinner fa-spin me-1"></i> Testing...';
        }
        setFormulaTestResult(`Testing <strong>${escapeHtml(label)}</strong> against the sample row...`, 'light');
        try {
            const { ctx } = getColumnMapPreviewContext();
            const resp = await fetch('/payment/api/rules/evaluate', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ formula, context: ctx, vlookup_table: getVlookupDict() })
            });
            const data = await resp.json();
            if (!resp.ok || data.success === false || data.error) {
                setFormulaTestResult(`<i class="fa-solid fa-circle-exclamation me-1"></i><strong>${escapeHtml(label)}</strong> could not be evaluated: ${escapeHtml(data.error || 'Unknown error')}`, 'danger');
                return;
            }
            const value = data.result === undefined || data.result === null ? '' : String(data.result);
            if (value.trim().startsWith('#')) {
                setFormulaTestResult(`<i class="fa-solid fa-triangle-exclamation me-1"></i><strong>${escapeHtml(label)}</strong> returned <span class="font-monospace fw-bold">${escapeHtml(value)}</span>. Check the formula or referenced fields.`, 'warning');
            } else {
                setFormulaTestResult(`<i class="fa-solid fa-circle-check me-1"></i><strong>${escapeHtml(label)}</strong> → <span class="font-monospace fw-bold">${escapeHtml(value || '(empty)')}</span>`, 'success');
            }
        } catch (e) {
            setFormulaTestResult(`<i class="fa-solid fa-circle-exclamation me-1"></i><strong>${escapeHtml(label)}</strong> could not be tested: ${escapeHtml(e.message || 'Network error')}`, 'danger');
        } finally {
            if (btn) {
                btn.disabled = false;
                btn.innerHTML = originalHtml;
            }
        }
    }

    function switchOperationRule(op) {
        const nextOp = (op || 'FTR').toUpperCase();
        // Save edits to the currently visible operation before switching away.
        if (rulesFormHydrated && nextOp !== currentOp) saveCurrentOpForm();
        currentOp = nextOp;

        const dd = document.getElementById('opFormatDropdown');
        if (dd && dd.value !== currentOp) dd.value = currentOp;
        renderOperationTabs();

        const delBtn = document.getElementById('btnDeleteCustomOp');
        if (delBtn) delBtn.classList.toggle('d-none', BUILTIN_OPERATIONS.has(currentOp));

        const resetLbl = document.getElementById('resetOpLabel');
        if (resetLbl) resetLbl.textContent = currentOp;
        const resetBtn = document.getElementById('btnResetCurrentOp');
        if (resetBtn) resetBtn.title = `Reset only ${currentOp} to its default formulas and column sources`;

        const data = operationRules[currentOp] || {};
        if (document.getElementById('opRemarksFormula')) document.getElementById('opRemarksFormula').value = data.remarks_formula || '';
        if (document.getElementById('opReasonFormula')) document.getElementById('opReasonFormula').value = data.reason_code_formula || '';
        if (document.getElementById('opCheckNumberFormula')) document.getElementById('opCheckNumberFormula').value = data.check_number || '';
        if (document.getElementById('opCardTypeFormula')) document.getElementById('opCardTypeFormula').value = data.card_type || '';

        // Formula tokens default back to the Remarks field after switching operations.
        activeFormulaInput = document.getElementById('opRemarksFormula');
        renderTemplateColumnMapping();
        renderOperationFormulaTokens();
        rulesFormHydrated = true;
    }

    function getTemplateColumnsForOperation(opName) {
        const formats = window.PAYMENT_TEMPLATE_FORMATS || [];
        const target = String(opName || '').toUpperCase();
        const fmt = formats.find(item => String(item.operation_type || '').toUpperCase() === target);
        return fmt && Array.isArray(fmt.columns) && fmt.columns.length
            ? fmt.columns.filter(Boolean)
            : [
                'MSISDN', 'Account Type', 'Payment Method', 'Payment Amount', 'Remarks',
                'Reason Code', 'Bank Name', 'Bank Branch Name', 'Card Holder Name',
                'Card Type', 'Credit Card Number', 'Check Number', 'Check Date',
                'Account Holder Name'
            ];
    }

    function getCanonicalFormatColumns() {
        const provided = Array.isArray(window.PAYMENT_FORMAT_SOURCE_FIELDS) ? window.PAYMENT_FORMAT_SOURCE_FIELDS : [];
        if (provided.length) {
            return provided.map(item => {
                if (typeof item === 'string') return { key: item, label: item, default_spec: '' };
                return {
                    key: item.key || item.name || '',
                    label: item.label || item.key || '',
                    default_spec: item.default_spec || item.defaultSpec || ''
                };
            }).filter(item => item.key);
        }
        return [
            { key: 'WIC', label: 'Source / WIC', default_spec: 'DB:WIC' },
            { key: 'COMPANY', label: 'Company Name', default_spec: 'DB:COMPANY' },
            { key: 'AMOUNT', label: 'Target Payment Amount', default_spec: 'DB:AMOUNT' },
            { key: 'CHQ_NO', label: 'CHQ / Instrument Number', default_spec: 'DB:CHQ_NO' },
            { key: 'BANK', label: 'Issue Bank', default_spec: 'DB:ISSUE_BANK' },
            { key: 'DEPOSITED_BANK', label: 'Deposited Bank', default_spec: 'DB:DEPOSITED_BANK' },
            { key: 'ACCOUNT_NO', label: 'Master Account Number', default_spec: 'DB:ACCOUNT_NO' },
            { key: 'MSISDN', label: 'Subscriber MSISDN', default_spec: 'BREAKDOWN:MSISDN' },
            { key: 'DATE', label: 'Posting / Generation Date', default_spec: 'DB:GENERATION_DATE' },
            { key: 'AUTH_CODE', label: 'Card Authorization Code', default_spec: 'DB:AUTH_CODE' },
            { key: 'Remarks', label: 'Remarks Output', default_spec: 'OPERATION_FORMULA' },
            { key: 'Reason Code', label: 'Reason Code Output', default_spec: 'OPERATION_FORMULA' },
            { key: 'Check Number', label: 'Check / Instrument Output', default_spec: 'OPERATION_FORMULA' }
        ];
    }

    function getOperationMappingRows(opName) {
        const rows = [];
        const seen = new Set();
        const addRow = (name, meta, kind) => {
            const clean = String(name || '').trim();
            const norm = clean.toLowerCase();
            if (!clean || seen.has(norm)) return;
            seen.add(norm);
            rows.push({
                name: clean,
                label: meta.label || clean,
                defaultSpec: meta.default_spec || meta.defaultSpec || '',
                kind
            });
        };
        getCanonicalFormatColumns().forEach(item => addRow(item.key, item, 'format'));
        getTemplateColumnsForOperation(opName).forEach(col => addRow(col, {}, 'template'));
        return rows;
    }

    function getColumnMappingRows() {
        return getOperationMappingRows(currentOp);
    }

    const COL_MAP_SOURCE_TYPES = [
        { value: 'DB', label: 'Master DB', icon: 'fa-database' },
        { value: 'BREAKDOWN', label: 'Breakdown Column', icon: 'fa-table-columns' },
        { value: 'FIXED', label: 'Fixed Value', icon: 'fa-quote-left' },
        { value: 'FORMULA', label: 'Formula', icon: 'fa-calculator' },
        { value: 'BLANK', label: 'Blank', icon: 'fa-ban' },
        { value: 'EXPORT', label: 'Selected Download Column', icon: 'fa-download' }
    ];
    const COL_MAP_REQUIRED_KEYS = new Set(['MSISDN', 'AMOUNT']);
    // Kept as a compatibility alias for older persisted/UI terminology.
    const LEGACY_BREAKDOWN_COLUMN_OPTION = 'BREAKDOWN_COLUMN';

    function getSourceTypeOptions() {
        return COL_MAP_SOURCE_TYPES.map(item => ({ ...item }));
    }

    function getTemplateSourceOptions() {
        // Legacy flat list retained for callers that still expect it.
        const dbFields = window.PAYMENT_DATABASE_FIELDS || [];
        return [
            { value: 'EXPORT_SELECTED', label: 'Selected Download Column' },
            ...dbFields.map(field => ({ value: field.value, label: 'Master DB - ' + field.label })),
            { value: 'FIXED_VALUE', label: 'Fixed Value' },
            { value: 'CUSTOM_FORMULA', label: 'Formula' },
            { value: 'BLANK', label: 'Blank' }
        ];
    }

    function sanitizeFormulaTokenKey(name) {
        return String(name || '').replace(/[^a-z0-9]+/gi, '_').replace(/^_+|_+$/g, '').toUpperCase();
    }

    function parseColMapSpec(rawSpec) {
        const s = String(rawSpec || '').trim();
        const u = s.toUpperCase();
        if (!s || u === 'BLANK') return { type: 'BLANK', value: '' };
        if (u === 'OPERATION_DEFAULT' || u === 'OPERATION_FORMULA') return { type: 'DEFAULT', value: '' };
        if (u === 'EXPORT_SELECTED') return { type: 'EXPORT', value: '' };
        if (u.startsWith('DB:')) return { type: 'DB', value: s.slice(3).trim().toUpperCase() };
        if (u.startsWith('BREAKDOWN:')) return { type: 'BREAKDOWN', value: s.slice(10).trim() };
        if (u.startsWith('FIXED:')) return { type: 'FIXED', value: s.slice(6) };
        if (u.startsWith('CUSTOM:')) return { type: 'FORMULA', value: s.slice(7).trim() };
        return { type: 'BLANK', value: '' };
    }

    function getDatabaseFieldLabel(dbKey) {
        const target = String(dbKey || '').trim().toUpperCase();
        const fields = window.PAYMENT_DATABASE_FIELDS || [];
        const field = fields.find(item =>
            String(item.key || '').trim().toUpperCase() === target ||
            String(item.value || '').trim().toUpperCase() === ('DB:' + target)
        );
        return field ? (field.label || field.key || target) : target;
    }

    function getBreakdownFieldLabel(fieldName) {
        const field = String(fieldName || '').trim();
        const upper = field.toUpperCase();
        if (upper === 'MSISDN' || upper === 'MOBILE') return 'MSISDN';
        if (upper === 'AMOUNT' || upper === 'PAYMENT_AMOUNT' || upper === 'MATCHED_AMOUNT') return 'Amount';
        if (upper === 'ACCOUNT' || upper === 'ACCOUNT_NO' || upper === 'AC_NO') return 'Account Number';
        if (upper === 'REMARKS' || upper === 'REMARK') return 'Remarks';
        return field || 'Choose column';
    }

    function getSourceChip(rawSpec) {
        const parsed = parseColMapSpec(rawSpec);
        if (parsed.type === 'DB') {
            return { text: 'DB: ' + getDatabaseFieldLabel(parsed.value), className: 'source-db' };
        }
        if (parsed.type === 'BREAKDOWN') {
            return { text: 'Breakdown: ' + getBreakdownFieldLabel(parsed.value), className: 'source-breakdown' };
        }
        if (parsed.type === 'FIXED') {
            const fixed = String(parsed.value || '').trim();
            const shown = fixed.length > 28 ? fixed.slice(0, 25) + '…' : fixed;
            return { text: 'Fixed: ' + (shown || 'enter value'), className: 'source-fixed' };
        }
        if (parsed.type === 'FORMULA') {
            return { text: 'Formula', className: 'source-formula' };
        }
        if (parsed.type === 'DEFAULT') {
            return { text: 'Operation default', className: 'source-default' };
        }
        if (parsed.type === 'EXPORT') {
            return { text: 'Selected download column', className: 'source-export' };
        }
        return { text: 'Blank', className: 'source-blank' };
    }

    function getAvailableBreakdownColumns() {
        const columns = [];
        const seen = new Set();
        const add = (name) => {
            const clean = String(name || '').trim();
            if (!clean || seen.has(clean.toLowerCase())) return;
            seen.add(clean.toLowerCase());
            columns.push(clean);
        };
        (rulesBreakdownColumns || []).forEach(add);
        Object.keys(getSampleBreakdownContext()).forEach(add);
        ['MSISDN', 'AMOUNT', 'ACCOUNT', 'REMARKS'].forEach(add);
        return columns;
    }

    function getFormulaTokens() {
        const tokens = [];
        const seen = new Set();
        const add = (label, token, group) => {
            if (!token || seen.has(token)) return;
            seen.add(token);
            tokens.push({ label, token, group });
        };
        const canonical = getCanonicalFormatColumns();
        const inputKeys = ['WIC', 'COMPANY', 'AMOUNT', 'CHQ_NO', 'BANK', 'DEPOSITED_BANK', 'ACCOUNT_NO', 'MSISDN', 'DATE', 'AUTH_CODE'];
        inputKeys.forEach(key => {
            const item = canonical.find(c => String(c.key).toUpperCase() === key);
            add(item ? item.label : key, `{${key}}`, 'field');
        });
        getAvailableBreakdownColumns().forEach(col => {
            add('Breakdown · ' + col, `{BD_${sanitizeFormulaTokenKey(col)}}`, 'breakdown');
        });
        return tokens;
    }

    function getColMapSpec(colMap, columnName) {
        if (!colMap || typeof colMap !== 'object') return '';
        if (Object.prototype.hasOwnProperty.call(colMap, columnName)) return colMap[columnName] || '';
        const target = String(columnName || '').trim().toLowerCase();
        const foundKey = Object.keys(colMap).find(k => String(k).trim().toLowerCase() === target);
        return foundKey ? (colMap[foundKey] || '') : '';
    }

    function buildColMapDetailHtml(row, idx, parsed) {
        if (parsed.type === 'DB') {
            const headers = window.PAYMENT_DATABASE_HEADERS || [];
            const canonicalSpecForHeader = (header) => {
                const normalized = String(header || '').trim().toLowerCase().replace(/\s+/g, ' ');
                if (['chq no', 'chq', 'instrument no', 'instrument #', 'chq no/purchase order no'].includes(normalized)) return 'DB:CHQ_NO';
                if (['a.c no', 'master account no/', 'account no', 'account'].includes(normalized)) return 'DB:ACCOUNT_NO';
                if (['chq amount', 'cash / card amount', 'amount�s', 'amount’s', 'payment amount'].includes(normalized)) return 'DB:AMOUNT';
                if (["company's name", 'company name', 'company'].includes(normalized)) return 'DB:COMPANY';
                if (['source/wic', 'wic name', 'source', 'wic'].includes(normalized)) return 'DB:WIC';
                if (normalized.includes('issue bank') || normalized === 'bank') return 'DB:ISSUE_BANK';
                if (normalized.includes('deposit') && normalized.includes('bank')) return 'DB:DEPOSITED_BANK';
                if (normalized.includes('author') && normalized.includes('code')) return 'DB:AUTH_CODE';
                if (normalized === 'payment type' || normalized === 'payment method') return 'DB:PAYMENT_TYPE';
                if (normalized.includes('cq') && normalized.includes('date')) return 'DB:CQ_DATE';
                return 'DB:' + String(header || '').trim().replace(/\s+/g, '_').toUpperCase();
            };
            const currentSpec = 'DB:' + String(parsed.value || '').trim().toUpperCase();
            const options = headers.map(header => {
                const spec = canonicalSpecForHeader(header);
                return `<option value="${escapeHtml(spec)}" ${spec.toUpperCase() === currentSpec ? 'selected' : ''}>${escapeHtml(header)}</option>`;
            }).join('');
            const hasMatchingHeader = headers.some(header => canonicalSpecForHeader(header).toUpperCase() === currentSpec);
            const chooseOption = '<option value="" disabled selected>Choose a Master DB header</option>';
            return `
                <div class="small fw-semibold text-dark"><i class="fa-solid fa-database text-primary me-1"></i>Master DB header</div>
                <select class="form-select form-select-sm" onchange="onColMapDetailChange(${idx}, this.value)">
                    ${headers.length ? (!hasMatchingHeader ? chooseOption : '') + options : '<option value="" disabled selected>No Master DB headers loaded</option>'}
                </select>
            `;
        }
        if (parsed.type === 'BREAKDOWN') {
            return `
                <input type="text" class="form-control form-control-sm" list="colMapBreakdownDatalist"
                       value="${escapeHtml(parsed.value)}" placeholder="Select or type a breakdown column"
                       oninput="onColMapBreakdownDetailInput(${idx}, this.value)">
            `;
        }
        if (parsed.type === 'FIXED') {
            return `<input type="text" class="form-control form-control-sm" value="${escapeHtml(parsed.value)}" placeholder="Enter fixed value" oninput="onColMapFixedInput(${idx}, this.value)">`;
        }
        if (parsed.type === 'FORMULA') {
            return `
                <input type="text" class="form-control form-control-sm font-monospace" data-col-map-formula="${idx}"
                       data-formula-label="${escapeHtml(row.name)} formula"
                       value="${escapeHtml(parsed.value)}" placeholder='=CONCAT({WIC}, "_", {AMOUNT})'
                       onfocus="setActiveFormulaInput(this)"
                       oninput="onColMapCustomInput(${idx}, this.value)">
                <div class="form-text" style="font-size: 0.68rem;">Insert field tokens from Operation formulas below.</div>
            `;
        }
        if (parsed.type === 'DEFAULT') {
            return '<span class="text-muted small"><i class="fa-solid fa-wand-magic-sparkles me-1"></i>Uses the operation formula set in Operation formulas below.</span>';
        }
        if (parsed.type === 'EXPORT') {
            return '<span class="text-muted small"><i class="fa-solid fa-download me-1"></i>Uses the amount column selected at download time.</span>';
        }
        return '<span class="text-muted small"><i class="fa-solid fa-ban me-1"></i>No value will be written.</span>';
    }

    function getColumnMappingGroup(row) {
        const key = String(row && row.name || '').toUpperCase();
        if (COL_MAP_REQUIRED_KEYS.has(key)) return 'required';
        if (['REMARKS', 'REASON CODE', 'CHECK NUMBER', 'CARD TYPE', 'CREDIT CARD NUMBER'].includes(key)) return 'formula';
        return 'standard';
    }

    function renderTemplateColumnMapping() {
        const tbody = document.getElementById('templateColumnMapBody');
        if (!tbody) return;

        const opData = operationRules[currentOp] || {};
        const colMap = (opData.column_field_map && typeof opData.column_field_map === 'object') ? opData.column_field_map : {};
        const rows = getColumnMappingRows();
        currentColumnMappingRows = rows;
        currentTemplateColumnList = rows.map(r => r.name);
        lastColumnMapValidationOp = '';
        const typeOptions = getSourceTypeOptions();
        renderBreakdownColumnDatalist();
        renderOperationFormulaTokens();
        renderCopyMappingOptions();

        const groups = [
            { key: 'required', label: 'Required Columns', hint: 'Needed for every workbook export', icon: 'fa-circle-exclamation' },
            { key: 'formula', label: 'Output & Formula Columns', hint: 'Remarks, reason code, check number, and card output', icon: 'fa-square-root-variable' },
            { key: 'standard', label: 'Standard & Optional Columns', hint: 'Other values written to the output workbook', icon: 'fa-table-columns' }
        ];
        const rowsByGroup = { required: [], formula: [], standard: [] };
        rows.forEach((row, idx) => {
            rowsByGroup[getColumnMappingGroup(row)].push({ row, idx });
        });

        const htmlParts = [];
        groups.forEach(group => {
            const groupRows = rowsByGroup[group.key];
            if (!groupRows.length) return;
            htmlParts.push(`
                <tr class="col-map-group-row" data-col-map-group="${group.key}">
                    <td colspan="4">
                        <div class="d-flex align-items-center gap-2 flex-wrap">
                            <i class="fa-solid ${group.icon} text-danger"></i>
                            <span class="fw-bold text-dark text-uppercase" style="font-size: 0.68rem; letter-spacing: 0.04em;">${escapeHtml(group.label)}</span>
                            <span class="badge bg-white text-secondary border">${groupRows.length}</span>
                            <span class="text-muted small">${escapeHtml(group.hint)}</span>
                        </div>
                    </td>
                </tr>
            `);

            groupRows.forEach(({ row, idx }) => {
                const columnName = row.name;
                const isRequired = COL_MAP_REQUIRED_KEYS.has(String(columnName || '').toUpperCase());
                const recommendedSpec = row.defaultSpec || getDefaultTemplateColumnSource(columnName);
                const rawSpec = getColMapSpec(colMap, columnName) || recommendedSpec;
                let parsed = parseColMapSpec(rawSpec);
                let displaySpec = rawSpec;
                if (parsed.type === 'DEFAULT') {
                    const live = getLiveOperationFormulas();
                    const upperName = String(columnName || '').toUpperCase();
                    const formula = upperName.includes('REMARK')
                        ? live.remarks_formula
                        : upperName.includes('REASON')
                            ? live.reason_code_formula
                            : upperName.includes('CHECK') || upperName.includes('CHQ')
                                ? live.check_number
                                : '';
                    parsed = { type: 'FORMULA', value: formula };
                    displaySpec = 'CUSTOM:' + formula;
                }
                const chip = getSourceChip(displaySpec);
                const isCustomized = String(rawSpec || '').trim().toUpperCase() !== String(recommendedSpec || '').trim().toUpperCase();
                const typeOptionsHtml = typeOptions.map(opt =>
                    `<option value="${escapeHtml(opt.value)}" ${opt.value === parsed.type ? 'selected' : ''}>${escapeHtml(opt.label)}</option>`
                ).join('');
                const detailHtml = buildColMapDetailHtml(row, idx, parsed);
                const kindBadge = row.kind === 'format'
                    ? '<span class="badge bg-primary-subtle text-primary-emphasis border border-primary-subtle">Format</span>'
                    : '<span class="badge bg-secondary-subtle text-secondary-emphasis border border-secondary-subtle">Template</span>';
                const requiredBadge = isRequired
                    ? '<span class="badge col-map-required-badge" title="Required for workbook generation">Required</span>'
                    : '';
                const requiredMark = isRequired
                    ? '<span class="text-danger ms-1" title="Required for workbook generation" aria-label="required">*</span>'
                    : '';
                const resetBtn = isCustomized
                    ? `<button type="button" class="btn btn-link btn-sm p-0 text-secondary" onclick="resetColumnMapRow(${idx})" title="Reset ${escapeHtml(columnName)} to its recommended source: ${escapeHtml(recommendedSpec)}" aria-label="Reset ${escapeHtml(columnName)} to recommended source"><i class="fa-solid fa-rotate-left"></i></button>`
                    : '';

                htmlParts.push(`
                    <tr data-col-map-row="${idx}"${isRequired ? ' class="col-map-row-required"' : ''}>
                        <td class="text-center text-muted fw-bold">${idx + 1}</td>
                        <td>
                            <div class="d-flex align-items-center gap-1 flex-wrap">
                                <span class="fw-bold text-dark">${escapeHtml(columnName)}${requiredMark}</span>
                                ${requiredBadge}
                                ${kindBadge}
                            </div>
                        </td>
                        <td>
                            <div class="d-flex flex-column gap-1">
                                <select class="form-select form-select-sm" onchange="onColMapSourceTypeChange(${idx}, this.value)">
                                    ${typeOptionsHtml}
                                </select>
                                ${detailHtml}
                            </div>
                        </td>
                        <td>
                            <div class="d-flex flex-column gap-1">
                                <div class="d-flex align-items-center gap-2 flex-wrap">
                                    <span class="col-map-source-chip ${chip.className}" data-col-map-source-chip="${idx}">${escapeHtml(chip.text)}</span>
                                    ${resetBtn}
                                </div>
                                <div class="d-flex align-items-center gap-2 flex-wrap">
                                    <span class="font-monospace fw-bold text-dark" data-col-map-preview="${idx}">...</span>
                                    <span class="badge bg-light text-dark border" data-col-map-status="${idx}">Checking</span>
                                </div>
                                <div class="small text-danger" data-col-map-warning="${idx}"></div>
                            </div>
                        </td>
                    </tr>
                `);
            });
        });
        tbody.innerHTML = htmlParts.join('');
        updateColumnMapPreviews();
        updateOperationContextHeader();
    }

    function getDefaultTemplateColumnSource(columnName) {
        const name = String(columnName || '').toUpperCase();
        const canonical = getCanonicalFormatColumns().find(item => String(item.key).toUpperCase() === name);
        if (canonical && canonical.default_spec) return canonical.default_spec;
        if (name === 'PAYMENT AMOUNT') return 'EXPORT_SELECTED';
        if (name === 'ACCOUNT TYPE') return 'FIXED:Domestic';
        if (name === 'PAYMENT METHOD') return 'FIXED:3001';
        if (name === 'BANK NAME') return 'DB:ISSUE_BANK';
        if (name === 'BANK BRANCH NAME') return 'DB:DEPOSITED_BANK';
        if (name === 'CHECK DATE') return 'DB:GENERATION_DATE';
        if (name === 'ACCOUNT HOLDER NAME') return 'DB:COMPANY';
        if (name === 'MSISDN' || name === 'MOBILE') return 'BREAKDOWN:MSISDN';
        if (name === 'CARD TYPE' || name === 'CHECK NUMBER' || name === 'REMARKS' || name === 'REASON CODE') return 'OPERATION_DEFAULT';
        return 'BLANK';
    }

    function ensureCurrentOpColumnMap() {
        if (!operationRules[currentOp]) operationRules[currentOp] = {};
        if (!operationRules[currentOp].column_field_map || typeof operationRules[currentOp].column_field_map !== 'object') {
            operationRules[currentOp].column_field_map = {};
        }
        return operationRules[currentOp].column_field_map;
    }

    function setColMapSpec(colName, spec) {
        const map = ensureCurrentOpColumnMap();
        const target = String(colName || '').trim().toLowerCase();
        const existingKey = Object.keys(map).find(k => String(k).trim().toLowerCase() === target);
        if (existingKey && existingKey !== colName) delete map[existingKey];
        map[colName] = spec;
    }

    function buildRecommendedColumnSourceMap(opName) {
        const map = {};
        getOperationMappingRows(opName).forEach(row => {
            const spec = row.defaultSpec || getDefaultTemplateColumnSource(row.name);
            if (spec) map[row.name] = spec;
        });
        return map;
    }

    function applyRecommendedColumnSources() {
        const op = currentOp;
        if (!operationRules[op]) operationRules[op] = {};
        operationRules[op].column_field_map = buildRecommendedColumnSourceMap(op);
        markPaymentRulesDirty();
        renderTemplateColumnMapping();
        showToast(`Recommended column sources applied to ${op}. Save Changes to keep them.`);
    }

    function copyMappingFromOperation() {
        const select = document.getElementById('copyMappingFromOp');
        const sourceOp = String(select?.value || '').trim().toUpperCase();
        if (!sourceOp) {
            showToast('Choose another operation to copy column sources from.');
            return;
        }
        if (sourceOp === currentOp) return;
        const sourceData = operationRules[sourceOp] || {};
        const sourceMap = (sourceData.column_field_map && typeof sourceData.column_field_map === 'object' && Object.keys(sourceData.column_field_map).length)
            ? sourceData.column_field_map
            : buildRecommendedColumnSourceMap(sourceOp);
        const nextMap = {};
        getOperationMappingRows(currentOp).forEach(row => {
            const spec = getColMapSpec(sourceMap, row.name);
            if (spec) nextMap[row.name] = spec;
        });
        if (!operationRules[currentOp]) operationRules[currentOp] = {};
        operationRules[currentOp].column_field_map = nextMap;
        markPaymentRulesDirty();
        renderTemplateColumnMapping();
        showToast(`Column sources copied from ${sourceOp} to ${currentOp}. Save Changes to keep them.`);
    }

    async function clearOptionalColumnSources() {
        const op = currentOp;
        const ok = await showConfirmModal(
            `Clear every optional column source in ${op}? Required columns and operation formulas stay unchanged.`,
            { title: `Clear Optional Columns in ${op}`, confirmText: 'Clear Optional', variant: 'warning' }
        );
        if (!ok) return;
        getOperationMappingRows(op).forEach(row => {
            if (COL_MAP_REQUIRED_KEYS.has(String(row.name || '').toUpperCase())) return;
            setColMapSpec(row.name, 'BLANK');
        });
        markPaymentRulesDirty();
        renderTemplateColumnMapping();
        showToast(`Optional columns cleared for ${op}. Required columns were kept.`);
    }

    function resetColumnMapRow(idx) {
        const row = currentColumnMappingRows[idx];
        if (!row) return;
        const spec = row.defaultSpec || getDefaultTemplateColumnSource(row.name);
        setColMapSpec(row.name, spec || 'BLANK');
        markPaymentRulesDirty();
        renderTemplateColumnMapping();
        showToast(`Reset ${row.name} to its recommended source.`);
    }

    function onColMapSourceTypeChange(colIdx, type) {
        const colName = currentTemplateColumnList[colIdx];
        if (!colName) return;
        const firstDb = (window.PAYMENT_DATABASE_FIELDS || [])[0];
        const firstBreakdown = getAvailableBreakdownColumns()[0] || '';
        let spec = 'BLANK';
        if (type === 'DB') {
            if (String(colName).trim().toUpperCase() === 'CHQ_NO') spec = 'DB:CHQ_NO';
            else spec = firstDb ? firstDb.value : 'DB:';
        }
        else if (type === 'BREAKDOWN') spec = 'BREAKDOWN:' + firstBreakdown;
        else if (type === 'FIXED') spec = 'FIXED:';
        else if (type === 'FORMULA') spec = 'CUSTOM:';
        else if (type === 'DEFAULT') spec = 'OPERATION_DEFAULT';
        else if (type === 'EXPORT') spec = 'EXPORT_SELECTED';
        setColMapSpec(colName, spec);
        markPaymentRulesDirty();
        renderTemplateColumnMapping();
    }

    function onColMapDetailChange(colIdx, spec) {
        const colName = currentTemplateColumnList[colIdx];
        if (!colName) return;
        setColMapSpec(colName, spec);
        markPaymentRulesDirty();
        updateColumnMapPreviews();
    }

    function onColMapFixedInput(colIdx, val) {
        onColMapDetailChange(colIdx, 'FIXED:' + val);
    }

    function onColMapCustomInput(colIdx, val) {
        onColMapDetailChange(colIdx, 'CUSTOM:' + val);
    }

    function onColMapBreakdownDetailInput(colIdx, val) {
        onColMapDetailChange(colIdx, 'BREAKDOWN:' + val);
    }

    // Legacy alias retained for existing saved UI references.
    function onColMapBreakdownColumnInput(colIdx, val) {
        onColMapBreakdownDetailInput(colIdx, val);
    }

    function insertTextAtCursor(input, text) {
        if (!input) return;
        const start = input.selectionStart !== undefined ? input.selectionStart : input.value.length;
        const end = input.selectionEnd !== undefined ? input.selectionEnd : input.value.length;
        input.value = input.value.substring(0, start) + text + input.value.substring(end);
        input.focus();
        if (input.setSelectionRange) input.setSelectionRange(start + text.length, start + text.length);
    }

    function insertColMapFormulaToken(colIdx, token) {
        if (!token) return;
        const input = document.querySelector(`[data-col-map-formula="${colIdx}"]`);
        if (!input) return;
        insertTextAtCursor(input, token);
        onColMapCustomInput(colIdx, input.value);
    }

    function getSampleBreakdownContext() {
        let bd = {};
        const raw = document.getElementById('colMapSampleBreakdown')?.value || '';
        if (raw.trim()) {
            try {
                const parsed = JSON.parse(raw);
                if (parsed && typeof parsed === 'object' && !Array.isArray(parsed)) bd = parsed;
            } catch (e) {
                // Ignore incomplete or corrupt preview JSON.
            }
        }
        // The Sample Row tab is the single editable source for these standard fields.
        const gridMsisdn = document.getElementById('sampleColH')?.value;
        const gridAmount = document.getElementById('sampleColC')?.value;
        const gridAccount = document.getElementById('sampleColG')?.value;
        bd.MSISDN = gridMsisdn || bd.MSISDN || '8801811223344';
        bd.AMOUNT = gridAmount || bd.AMOUNT || '16561';
        bd.ACCOUNT = gridAccount || bd.ACCOUNT || '91636521494913';
        if (bd.REMARKS === undefined) bd.REMARKS = 'Sample row';
        if (bd['Voucher Code'] === undefined) bd['Voucher Code'] = 'VCH-1001';
        return bd;
    }

    function getColumnMapPreviewContext() {
        const ctx = getSampleGridContext();
        const bd = getSampleBreakdownContext();
        ctx.MSISDN = bd.MSISDN !== undefined ? String(bd.MSISDN) : ctx.MSISDN;
        ctx.MOBILE = ctx.MSISDN;
        ctx.ROW_AMOUNT = bd.AMOUNT !== undefined ? String(bd.AMOUNT) : ctx.AMOUNT;
        ctx.PAYMENT_VALUE = ctx.ROW_AMOUNT;
        if (bd.ACCOUNT !== undefined) ctx.ACCOUNT_NO = String(bd.ACCOUNT);
        Object.keys(bd).forEach(key => {
            const tokenKey = sanitizeFormulaTokenKey(key);
            if (tokenKey) ctx['BD_' + tokenKey] = bd[key] === undefined || bd[key] === null ? '' : String(bd[key]);
        });
        if (ctx.BD_MSISDN === undefined) ctx.BD_MSISDN = ctx.MSISDN;
        if (ctx.BD_AMOUNT === undefined) ctx.BD_AMOUNT = ctx.ROW_AMOUNT;
        if (ctx.BD_ACCOUNT === undefined) ctx.BD_ACCOUNT = ctx.ACCOUNT_NO;
        if (ctx.BD_ACCOUNT_NO === undefined) ctx.BD_ACCOUNT_NO = ctx.ACCOUNT_NO;
        if (ctx.BD_REMARKS === undefined) ctx.BD_REMARKS = bd.REMARKS !== undefined ? String(bd.REMARKS) : '';
        return { ctx, bd };
    }

    function resolveColumnMapPreview(spec, columnName, ctx, bd) {
        const parsed = parseColMapSpec(spec);
        if (parsed.type === 'BLANK') return { value: '' };
        if (parsed.type === 'FIXED') return { value: parsed.value };
        if (parsed.type === 'DB') {
            if (!parsed.value) return { value: '', warning: 'Choose a Master DB field.' };
            if (ctx[parsed.value] === undefined || ctx[parsed.value] === null) {
                return { value: '', warning: `Database field "${parsed.value}" is not available in the preview.` };
            }
            return { value: ctx[parsed.value] };
        }
        if (parsed.type === 'EXPORT') {
            return { value: ctx.PAYMENT_VALUE !== undefined ? ctx.PAYMENT_VALUE : ctx.AMOUNT };
        }
        if (parsed.type === 'BREAKDOWN') {
            const field = parsed.value;
            if (!field) return { value: '', warning: 'Choose a breakdown column.' };
            const fU = field.toUpperCase();
            if (fU === 'MSISDN') return { value: bd.MSISDN !== undefined ? bd.MSISDN : ctx.MSISDN };
            if (fU === 'AMOUNT') return { value: bd.AMOUNT !== undefined ? bd.AMOUNT : ctx.AMOUNT };
            if (fU === 'ACCOUNT') return { value: bd.ACCOUNT !== undefined ? bd.ACCOUNT : ctx.ACCOUNT_NO };
            if (fU === 'REMARKS') return { value: bd.REMARKS !== undefined ? bd.REMARKS : '' };
            const bdKey = Object.keys(bd).find(k => String(k).trim().toLowerCase() === field.toLowerCase());
            if (bdKey === undefined) {
                return { value: '', warning: `Breakdown column "${field}" is not present in the preview row.` };
            }
            return { value: bd[bdKey] };
        }
        if (parsed.type === 'DEFAULT') {
            const colU = String(columnName || '').toUpperCase();
            let formula = '';
            if (colU.includes('REMARK')) formula = document.getElementById('opRemarksFormula')?.value || '';
            else if (colU.includes('REASON')) formula = document.getElementById('opReasonFormula')?.value || '';
            else if (colU.includes('CHECK') || colU.includes('CHQ')) formula = document.getElementById('opCheckNumberFormula')?.value || '';
            else if (colU.includes('CARD TYPE')) return { value: document.getElementById('opCardTypeFormula')?.value || '' };
            if (formula) return { evalFormula: formula };
            return { value: '', warning: 'No operation default formula is configured for this field.' };
        }
        if (parsed.type === 'FORMULA') {
            if (parsed.value) return { evalFormula: parsed.value };
            return { value: '', warning: 'Enter a formula or choose another source.' };
        }
        return { value: '' };
    }

    function setColMapPreviewResult(idx, text, warning) {
        colMapPreviewResults[idx] = { text, warning: warning || '' };
        const previewEl = document.querySelector(`[data-col-map-preview="${idx}"]`);
        const warningEl = document.querySelector(`[data-col-map-warning="${idx}"]`);
        if (previewEl) previewEl.textContent = text || '(empty)';
        if (warningEl) warningEl.textContent = warning || '';
    }

    function updateColumnMapPreviews() {
        const previewEls = document.querySelectorAll('[data-col-map-preview]');
        if (!previewEls.length) return;
        const requestSeq = ++colMapPreviewSeq;
        const { ctx, bd } = getColumnMapPreviewContext();
        const vlookupDict = getVlookupDict();
        const opData = operationRules[currentOp] || {};
        const colMap = (opData.column_field_map && typeof opData.column_field_map === 'object') ? opData.column_field_map : {};
        colMapPreviewResults = {};

        previewEls.forEach(el => {
            const idx = parseInt(el.getAttribute('data-col-map-preview'), 10);
            const row = currentColumnMappingRows[idx];
            if (!row) return;
            const rawSpec = getColMapSpec(colMap, row.name) || row.defaultSpec || getDefaultTemplateColumnSource(row.name);
            const chip = getSourceChip(rawSpec);
            const chipEl = document.querySelector(`[data-col-map-source-chip="${idx}"]`);
            if (chipEl) {
                chipEl.textContent = chip.text;
                chipEl.className = `col-map-source-chip ${chip.className}`;
            }
            const resolved = resolveColumnMapPreview(rawSpec, row.name, ctx, bd);
            if (resolved.evalFormula) {
                setColMapPreviewResult(idx, '...', '');
                fetch('/payment/api/rules/evaluate', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ formula: resolved.evalFormula, context: ctx, vlookup_table: vlookupDict })
                }).then(r => r.json()).then(d => {
                    if (requestSeq !== colMapPreviewSeq) return;
                    const value = d.result !== undefined && d.result !== null ? String(d.result) : '';
                    const formulaWarning = value.trim().startsWith('#') ? `Formula returned ${value}.` : '';
                    setColMapPreviewResult(idx, value || '(empty)', formulaWarning);
                    scheduleColumnMapValidation();
                }).catch(() => {
                    if (requestSeq !== colMapPreviewSeq) return;
                    setColMapPreviewResult(idx, '(error)', 'Formula could not be evaluated.');
                    scheduleColumnMapValidation();
                });
            } else {
                const value = resolved.value;
                setColMapPreviewResult(idx, value === undefined || value === null || String(value) === '' ? '(empty)' : String(value), resolved.warning || '');
            }
        });
        scheduleColumnMapValidation();
        updateFullOutputPreview();
    }

    function scheduleColumnMapValidation() {
        clearTimeout(colMapValidationTimer);
        colMapValidationTimer = setTimeout(validateColumnMappings, 80);
    }

    function hasBalancedFormulaDelimiters(expr) {
        const text = String(expr || '').trim();
        if (!text) return true;
        let quote = null;
        let parens = 0;
        let braces = 0;
        for (let i = 0; i < text.length; i += 1) {
            const ch = text[i];
            if (quote) {
                if (ch === quote) quote = null;
                continue;
            }
            if (ch === '"' || ch === "'") {
                quote = ch;
                continue;
            }
            if (ch === '(') parens += 1;
            else if (ch === ')') {
                parens -= 1;
                if (parens < 0) return false;
            } else if (ch === '{') braces += 1;
            else if (ch === '}') {
                braces -= 1;
                if (braces < 0) return false;
            }
        }
        return !quote && parens === 0 && braces === 0;
    }

    function getFormulaDelimiterIssue(expr) {
        const text = String(expr || '').trim();
        if (!text) return '';
        if (text.startsWith('=') && !text.slice(1).trim()) {
            return 'Formula is empty after "=".';
        }
        if (!hasBalancedFormulaDelimiters(text)) {
            return 'Formula has an unclosed quote, parenthesis, or field token.';
        }
        return '';
    }

    function getColumnSpecIssue(row, parsed, available) {
        if (parsed.type === 'DB') {
            const known = (window.PAYMENT_DATABASE_FIELDS || []).some(field =>
                String(field.value || '').toUpperCase() === ('DB:' + parsed.value).toUpperCase()
            );
            if (!parsed.value) return { severity: 'error', message: 'Choose a Master DB field.' };
            if (!known) return { severity: 'warning', message: `Unknown database field "${parsed.value}".` };
        } else if (parsed.type === 'BREAKDOWN') {
            if (!parsed.value) return { severity: 'error', message: 'Choose a breakdown column.' };
            if (available.length && !available.some(col => col.toLowerCase() === parsed.value.toLowerCase())) {
                return { severity: 'warning', message: `Breakdown column "${parsed.value}" is not in the loaded sample.` };
            }
        } else if (parsed.type === 'FIXED' && !parsed.value) {
            return { severity: 'warning', message: 'Enter a fixed value.' };
        } else if (parsed.type === 'FORMULA') {
            if (!parsed.value) return { severity: 'error', message: 'Enter a formula or choose another source.' };
            const formulaIssue = getFormulaDelimiterIssue(parsed.value);
            if (formulaIssue) return { severity: 'error', message: formulaIssue };
        } else if (parsed.type === 'BLANK' && COL_MAP_REQUIRED_KEYS.has(row.name.toUpperCase())) {
            return { severity: 'error', message: `${row.name} is required for workbook generation.` };
        }
        return { severity: '', message: '' };
    }

    function validateColumnMappings() {
        const opData = operationRules[currentOp] || {};
        const colMap = (opData.column_field_map && typeof opData.column_field_map === 'object') ? opData.column_field_map : {};
        const available = getAvailableBreakdownColumns();
        const issues = [];
        let errors = 0;
        let warnings = 0;

        currentColumnMappingRows.forEach((row, idx) => {
            const rawSpec = getColMapSpec(colMap, row.name) || row.defaultSpec || getDefaultTemplateColumnSource(row.name);
            const parsed = parseColMapSpec(rawSpec);
            const preview = colMapPreviewResults[idx] || {};
            const issue = getColumnSpecIssue(row, parsed, available);
            let severity = issue.severity;
            let message = issue.message;

            if (preview.warning && !message) {
                severity = 'warning';
                message = preview.warning;
            } else if (preview.warning && severity !== 'error') {
                severity = 'warning';
                message = preview.warning;
            }

            const statusEl = document.querySelector(`[data-col-map-status="${idx}"]`);
            const rowEl = document.querySelector(`[data-col-map-row="${idx}"]`);
            const warningEl = document.querySelector(`[data-col-map-warning="${idx}"]`);
            if (statusEl) {
                statusEl.textContent = severity === 'error' ? 'Fix' : (severity === 'warning' ? 'Review' : 'Ready');
                statusEl.className = `badge ${severity === 'error' ? 'col-map-status-error' : (severity === 'warning' ? 'col-map-status-warn' : 'col-map-status-ok')}`;
            }
            if (rowEl) {
                rowEl.classList.toggle('col-map-row-error', severity === 'error');
                rowEl.classList.toggle('col-map-row-warn', severity === 'warning');
            }
            if (warningEl) warningEl.textContent = message || '';
            if (severity) {
                if (severity === 'error') errors += 1;
                else warnings += 1;
                issues.push({ idx, name: row.name, severity, message });
            }
        });

        lastColumnMapValidation = { errors, warnings, issues };
        lastColumnMapValidationOp = currentOp;
        updateValidationSummary();
        updateOperationContextHeader();
        return lastColumnMapValidation;
    }

    function validateOperationColumnMap(opName) {
        const opData = operationRules[opName] || {};
        const colMap = (opData.column_field_map && typeof opData.column_field_map === 'object') ? opData.column_field_map : {};
        const available = getAvailableBreakdownColumns();
        const issues = [];
        let errors = 0;
        let warnings = 0;

        getOperationMappingRows(opName).forEach((row, idx) => {
            const rawSpec = getColMapSpec(colMap, row.name) || row.defaultSpec || getDefaultTemplateColumnSource(row.name);
            const parsed = parseColMapSpec(rawSpec);
            const issue = getColumnSpecIssue(row, parsed, available);
            if (!issue.severity) return;
            if (issue.severity === 'error') errors += 1;
            else warnings += 1;
            issues.push({ idx, name: row.name, severity: issue.severity, message: issue.message, op: opName });
        });

        const formulaLabels = {
            remarks_formula: 'Remarks formula',
            reason_code_formula: 'Reason Code formula',
            check_number: 'Check Number formula',
        };
        Object.entries(formulaLabels).forEach(([key, label]) => {
            const expr = String(opData[key] || '').trim();
            const formulaIssue = getFormulaDelimiterIssue(expr);
            if (!formulaIssue) return;
            errors += 1;
            issues.push({
                idx: -1,
                name: label,
                severity: 'error',
                message: formulaIssue,
                op: opName,
            });
        });
        return { op: opName, errors, warnings, issues };
    }

    function validateAllOperationMaps() {
        const operations = Object.keys(operationRules || {});
        if (!operations.includes(currentOp)) operations.push(currentOp);
        const byOperation = operations.map(validateOperationColumnMap);
        const issues = byOperation.flatMap(result => result.issues);
        return {
            errors: byOperation.reduce((sum, result) => sum + result.errors, 0),
            warnings: byOperation.reduce((sum, result) => sum + result.warnings, 0),
            issues,
            byOperation,
        };
    }

    async function discardPaymentRuleChanges() {
        if (!paymentRulesDirty) {
            showToast('There are no unsaved changes to discard.');
            return;
        }
        const ok = await showConfirmModal(
            'Discard all unsaved changes and reload the last saved rules?',
            { title: 'Discard Changes', confirmText: 'Discard Changes', variant: 'warning' }
        );
        if (!ok) return;
        paymentRulesDirty = false;
        dirtyOperations.clear();
        try {
            localStorage.removeItem('payment_rules_dirty');
        } catch (e) {
            // Ignore unavailable storage.
        }
        updatePaymentRulesSaveState();
        loadPaymentRules();
        showToast('Unsaved changes discarded. Reloaded the last saved rules.');
    }

    async function resetCurrentOperation() {
        const op = currentOp;
        const ok = await showConfirmModal(
            `Reset only ${op} to its default formulas and column sources? Other operations will stay unchanged. You will still need to click Save Changes.`,
            { title: `Reset ${op}`, confirmText: `Reset ${op}`, variant: 'warning' }
        );
        if (!ok) return;
        const defaults = DEFAULT_OPERATION_RULES[op] || DEFAULT_OPERATION_RULES.FTR;
        const next = JSON.parse(JSON.stringify(defaults));
        const defaultMap = {};
        getOperationMappingRows(op).forEach(row => {
            const spec = row.defaultSpec || getDefaultTemplateColumnSource(row.name);
            if (spec) defaultMap[row.name] = spec;
        });
        next.column_field_map = defaultMap;
        operationRules[op] = next;
        markPaymentRulesDirty();
        switchOperationRule(op);
        showToast(`${op} reset in the editor. Click Save Changes to keep it.`);
    }

    function updateValidationSummary() {
        const textEl = document.getElementById('colMapValidationText');
        const iconEl = document.getElementById('colMapValidationIcon');
        const box = document.getElementById('colMapValidationSummary');
        if (!textEl || !box) return;
        const { errors, warnings, issues } = lastColumnMapValidation;
        const first = issues.length ? ` ${issues[0].name}: ${issues[0].message}` : '';
        box.classList.remove('alert-light', 'alert-success', 'alert-warning', 'alert-danger');
        if (errors) {
            box.classList.add('alert-danger');
            textEl.textContent = `${errors} blocking issue${errors === 1 ? '' : 's'} and ${warnings} warning${warnings === 1 ? '' : 's'} need attention.${first}`;
            textEl.className = 'small text-danger fw-semibold';
            if (iconEl) iconEl.className = 'fa-solid fa-circle-exclamation text-danger mt-1';
        } else if (warnings) {
            box.classList.add('alert-warning');
            textEl.textContent = `${warnings} warning${warnings === 1 ? '' : 's'} to review before saving.${first}`;
            textEl.className = 'small text-warning-emphasis fw-semibold';
            if (iconEl) iconEl.className = 'fa-solid fa-triangle-exclamation text-warning mt-1';
        } else {
            box.classList.add('alert-success');
            textEl.textContent = 'All source rules look good. Required fields are mapped.';
            textEl.className = 'small text-success fw-semibold';
            if (iconEl) iconEl.className = 'fa-solid fa-circle-check text-success mt-1';
        }
    }

    function renderBreakdownColumnDatalist() {
        const list = document.getElementById('colMapBreakdownDatalist');
        if (list) {
            list.innerHTML = getAvailableBreakdownColumns().map(col => `<option value="${escapeHtml(col)}"></option>`).join('');
        }
        const info = document.getElementById('colMapBreakdownInfo');
        if (info) {
            info.textContent = rulesBreakdownColumns.length
                ? `${rulesBreakdownColumns.length} uploaded columns loaded`
                : 'Using sample-row column names';
        }
    }

    async function handleRulesBreakdownUpload(files) {
        const file = files && files[0];
        if (!file) return;
        const formData = new FormData();
        formData.append('file', file);
        formData.append('target_amount', '0');
        try {
            const resp = await fetch(window.PAYMENT_API.parseBreakdown, { method: 'POST', body: formData });
            const data = await resp.json();
            if (!data.success) {
                showToast('Could not load breakdown columns: ' + (data.error || 'Unknown error'));
                return;
            }
            rulesBreakdownColumns = data.breakdown_columns || data.available_columns || [];
            rulesBreakdownRows = data.rows || [];
            const first = rulesBreakdownRows[0];
            const sample = first && (first.column_values || first);
            if (sample && typeof sample === 'object') {
                const input = document.getElementById('colMapSampleBreakdown');
                if (input) input.value = JSON.stringify(sample);
            }
            persistBreakdownPreview(data);
            renderBreakdownColumnDatalist();
            renderTemplateColumnMapping();
            showToast(`Loaded ${rulesBreakdownColumns.length} breakdown columns.`);
        } catch (err) {
            showToast('Error loading breakdown columns: ' + err.message);
        }
    }

    function renderVlookupTable() {
        const tbody = document.getElementById('vlookupTableBody');
        if (!tbody) return;
        if (!vlookupRows.length) {
            tbody.innerHTML = '<tr><td colspan="4" class="text-center text-muted py-3">No lookup rows. Click "+ Add Row" to create A:B mappings.</td></tr>';
            return;
        }
        tbody.innerHTML = vlookupRows.map((row, idx) => `
            <tr>
                <td class="excel-row-num">${idx + 1}</td>
                <td><input type="text" class="excel-cell-input fw-bold" value="${escapeHtml(row.key)}" oninput="updateVlookupRow(${idx}, 'key', this.value)" placeholder="Key (e.g. EBL)"></td>
                <td><input type="text" class="excel-cell-input" value="${escapeHtml(row.value)}" oninput="updateVlookupRow(${idx}, 'value', this.value)" placeholder="Value (e.g. Eastern Bank)"></td>
                <td class="text-center">
                    <button type="button" class="btn btn-link btn-sm text-danger p-0" onclick="removeVlookupRow(${idx})" title="Remove">
                        <i class="fa-solid fa-xmark"></i>
                    </button>
                </td>
            </tr>
        `).join('');
    }

    function addVlookupRow() {
        vlookupRows.push({ key: '', value: '' });
        renderVlookupTable();
        markPaymentRulesDirty();
    }

    function updateVlookupRow(idx, field, val) {
        if (!vlookupRows[idx]) return;
        vlookupRows[idx][field] = val;
        updateFormulaPreview();
        markPaymentRulesDirty();
    }

    function removeVlookupRow(idx) {
        vlookupRows.splice(idx, 1);
        renderVlookupTable();
        updateFormulaPreview();
        markPaymentRulesDirty();
    }

    function getVlookupDict() {
        const map = {};
        vlookupRows.forEach(r => {
            const k = (r.key || '').trim();
            if (k) map[k] = (r.value || '').trim();
        });
        return map;
    }

    function getSampleGridContext() {
        const val = (id, fallback) => (document.getElementById(id)?.value ?? fallback);
        const wic = val('sampleColA', 'KCP');
        const company = val('sampleColB', 'Apex Telecom Ltd');
        const amount = val('sampleColC', '16561');
        const chq = val('sampleColD', '9240401');
        const bank = val('sampleColE', 'EBL');
        const depBank = val('sampleColF', 'EBL');
        const acc = val('sampleColG', '91636521494913');
        const msisdn = val('sampleColH', '8801811223344');
        const dt = val('sampleColI', '20261207');
        const auth = val('sampleColJ', '002092');
        return {
            'WIC': wic, 'SOURCE': wic, 'WIC_NAME': wic,
            'COMPANY': company, 'COMPANY_NAME': company,
            'AMOUNT': amount, 'CHQ_AMOUNT': amount, 'PAYMENT_AMOUNT': amount, 'TOTAL_PAYABLE_AMOUNT': amount,
            'CHQ_NO': chq, 'INSTRUMENT_NO': chq,
            'BANK': bank, 'ISSUE_BANK': bank,
            'DEPOSITED_BANK': depBank,
            'ACCOUNT_NO': acc, 'AC_NO': acc, 'MASTER_ACCOUNT_NO': acc,
            'MSISDN': msisdn, 'MOBILE': msisdn,
            'DATE': dt, 'GENERATION_DATE': dt, 'AUTH_CODE': auth,
            'RECEIVING_DATE': '21-11-26', 'CQ_DATE': '16-11-26',
            'POSTING_STATUS': 'PENDING', 'STATUS': 'PENDING',
            'PAYMENT_TYPE': currentOp, 'TYPE': currentOp
        };
    }

    function updateFormulaPreview() {
        const ctx = getSampleGridContext();
        const vlookupDict = getVlookupDict();
        updateColumnMapPreviews();
        const liveChqValue = document.getElementById('colMapLiveChqValue');
        const sampleChqValue = document.getElementById('sampleColD');
        if (liveChqValue) liveChqValue.textContent = sampleChqValue?.value || '(empty)';
        const remForm = document.getElementById('opRemarksFormula')?.value || '';
        const reasForm = document.getElementById('opReasonFormula')?.value || '';
        const chkForm = document.getElementById('opCheckNumberFormula')?.value || '';

        clearTimeout(evalDebounceTimer);
        evalDebounceTimer = setTimeout(() => {
            const evalOne = (formula) => fetch('/payment/api/rules/evaluate', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ formula, context: ctx, vlookup_table: vlookupDict })
            }).then(r => r.json()).then(d => d.result || '');

            Promise.all([evalOne(remForm), evalOne(reasForm), evalOne(chkForm)])
                .then(([remVal, reasVal, chkVal]) => {
                    if (document.getElementById('previewRemarksVal')) document.getElementById('previewRemarksVal').textContent = remVal || '(empty)';
                    if (document.getElementById('previewReasonVal')) document.getElementById('previewReasonVal').textContent = reasVal || '(empty)';
                    if (document.getElementById('previewCheckVal')) document.getElementById('previewCheckVal').textContent = chkVal || '(empty)';
                })
                .catch(err => console.error('Formula eval error:', err));
        }, 120);
    }

    function getGovernedOutputFieldKey(colName) {
        const cl = String(colName || '').toUpperCase();
        if (cl.includes('REMARK')) return 'remarks_formula';
        if (cl.includes('REASON')) return 'reason_code_formula';
        if (cl.includes('CHECK NUMBER') || cl.includes('CHQ') || cl.includes('RECEIPT')) return 'check_number';
        if (cl.includes('CARD TYPE')) return 'card_type';
        return '';
    }

    function getLiveOperationFormulas() {
        const read = (id, fallback) => {
            const el = document.getElementById(id);
            return el ? String(el.value || '').trim() : String(fallback || '');
        };
        const opData = operationRules[currentOp] || {};
        return {
            remarks_formula: read('opRemarksFormula', opData.remarks_formula),
            reason_code_formula: read('opReasonFormula', opData.reason_code_formula),
            check_number: read('opCheckNumberFormula', opData.check_number),
            card_type: read('opCardTypeFormula', opData.card_type)
        };
    }

    function findMatchingConditionalRule(ctx, opType) {
        const op = String(opType || currentOp || '').toUpperCase();
        const candidates = (conditionalRulesList || []).filter(rule => {
            if (!rule || rule.is_active === false) return false;
            const ruleOp = String(rule.operation_type || 'ALL').toUpperCase();
            return !ruleOp || ruleOp === 'ALL' || ruleOp === op;
        });
        if (!candidates.length) return Promise.resolve(null);
        const vlookup = getVlookupDict();
        return candidates.reduce((chain, rule) => chain.then(found => {
            if (found) return found;
            return fetch('/payment/api/conditional-rules/test', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    rule,
                    context: ctx,
                    operation_type: op,
                    vlookup_table: vlookup
                })
            })
            .then(r => r.json())
            .then(data => (data && data.success && data.matched) ? rule : null)
            .catch(() => null);
        }), Promise.resolve(null));
    }

    function renderFullOutputPreview(results, matchedRule, banner) {
        const tbody = document.getElementById('fullOutputPreviewBody');
        if (!tbody) return;
        const badge = document.getElementById('fullPreviewRuleBadge');
        const overrideCount = results.filter(item => item.usingOverride).length;

        if (badge) {
            badge.classList.toggle('d-none', !matchedRule);
            badge.textContent = matchedRule ? 'Conditional override active' : 'No conditional override';
            if (matchedRule) badge.title = `Rule: ${matchedRule.title || matchedRule.id || 'Conditional rule'}`;
            else badge.removeAttribute('title');
        }

        if (banner) {
            if (matchedRule) {
                banner.className = 'rs-conditional-banner mb-2';
                const overrideText = overrideCount
                    ? `Its THEN formulas replace the operation defaults in <strong>${overrideCount}</strong> output column${overrideCount === 1 ? '' : 's'}.`
                    : 'It has no THEN overrides, so the operation defaults stay in place.';
                banner.innerHTML = `<i class="fa-solid fa-bolt me-1"></i><strong>${escapeHtml(matchedRule.title || matchedRule.id || 'Conditional rule')}</strong> matched this sample row. ${overrideText}`;
            } else {
                const activeCount = (conditionalRulesList || []).filter(rule => rule && rule.is_active !== false).length;
                banner.className = 'rs-conditional-banner is-none mb-2';
                banner.innerHTML = activeCount
                    ? `<i class="fa-solid fa-circle-info me-1"></i> No active conditional rule matches this sample row. The table shows ${escapeHtml(currentOp)} operation defaults.`
                    : `<i class="fa-solid fa-circle-info me-1"></i> No active conditional rules. The table shows ${escapeHtml(currentOp)} operation defaults.`;
            }
        }

        tbody.innerHTML = results.map(item => {
            const value = item.value === undefined || item.value === null ? '' : String(item.value);
            const shown = value.trim() === '' ? '(empty)' : value;
            let statusHtml;
            if (item.usingOverride) {
                statusHtml = '<span class="badge rs-override-badge">Rule override</span>';
            } else if (item.warning) {
                statusHtml = `<span class="badge col-map-status-warn" title="${escapeHtml(item.warning)}">Review</span><div class="small text-danger mt-1">${escapeHtml(item.warning)}</div>`;
            } else if (!value.trim()) {
                statusHtml = '<span class="badge bg-light text-secondary border">Empty</span>';
            } else {
                statusHtml = '<span class="badge col-map-status-ok">Ready</span>';
            }
            const overrideNote = item.usingOverride
                ? '<div class="small text-warning-emphasis mt-1"><i class="fa-solid fa-bolt me-1"></i>Operation default overridden</div>'
                : '';
            return `
                <tr class="${item.usingOverride ? 'rs-preview-row-override' : ''}">
                    <td class="text-center text-muted fw-bold">${item.idx + 1}</td>
                    <td>
                        <span class="fw-bold text-dark">${escapeHtml(item.row.name)}</span>
                    </td>
                    <td>
                        <span class="col-map-source-chip ${item.chip.className}">${escapeHtml(item.chip.text)}</span>
                        ${overrideNote}
                    </td>
                    <td><span class="rs-preview-value">${escapeHtml(shown)}</span></td>
                    <td>${statusHtml}</td>
                </tr>
            `;
        }).join('');
    }

    function updateFullOutputPreview() {
        const tbody = document.getElementById('fullOutputPreviewBody');
        if (!tbody) return;
        const requestSeq = ++fullOutputPreviewSeq;
        const opLabel = document.getElementById('fullPreviewOpLabel');
        if (opLabel) opLabel.textContent = currentOp;

        const { ctx, bd } = getColumnMapPreviewContext();
        const opData = operationRules[currentOp] || {};
        const colMap = (opData.column_field_map && typeof opData.column_field_map === 'object') ? opData.column_field_map : {};
        const liveFormulas = getLiveOperationFormulas();
        const rows = getColumnMappingRows();
        const vlookup = getVlookupDict();
        const banner = document.getElementById('fullPreviewConditionalBanner');

        if (!rows.length) {
            tbody.innerHTML = '<tr><td colspan="5" class="text-center text-muted py-3">No output columns are configured for this operation.</td></tr>';
            if (banner) {
                banner.className = 'rs-conditional-banner is-none mb-2';
                banner.innerHTML = '<i class="fa-solid fa-circle-info me-1"></i> Add template columns to preview output values.';
            }
            return;
        }

        findMatchingConditionalRule(ctx, currentOp).then(matchedRule => {
            if (requestSeq !== fullOutputPreviewSeq) return;
            const actions = (matchedRule && matchedRule.actions) || {};
            const jobs = rows.map((row, idx) => {
                const rawSpec = getColMapSpec(colMap, row.name) || row.defaultSpec || getDefaultTemplateColumnSource(row.name) || 'BLANK';
                const parsed = parseColMapSpec(rawSpec);
                const chip = getSourceChip(rawSpec);
                const governedKey = getGovernedOutputFieldKey(row.name);
                const overrideValue = (matchedRule && parsed.type === 'DEFAULT' && governedKey)
                    ? String(actions[governedKey] || '').trim()
                    : '';
                const usingOverride = !!overrideValue;
                let resolved;

                if (usingOverride) {
                    resolved = governedKey === 'card_type' ? { value: overrideValue } : { evalFormula: overrideValue };
                } else if (parsed.type === 'DEFAULT') {
                    const formula = governedKey ? String(liveFormulas[governedKey] || '').trim() : '';
                    if (governedKey === 'card_type') {
                        resolved = formula ? { value: formula } : { value: '', warning: 'No card type default is configured.' };
                    } else if (formula) {
                        resolved = { evalFormula: formula };
                    } else {
                        resolved = { value: '', warning: 'No operation default formula is configured for this field.' };
                    }
                } else {
                    resolved = resolveColumnMapPreview(rawSpec, row.name, ctx, bd);
                }

                if (resolved.evalFormula) {
                    return fetch('/payment/api/rules/evaluate', {
                        method: 'POST',
                        headers: { 'Content-Type': 'application/json' },
                        body: JSON.stringify({ formula: resolved.evalFormula, context: ctx, vlookup_table: vlookup })
                    })
                    .then(r => r.json())
                    .then(data => {
                        const value = data && data.result !== undefined && data.result !== null ? String(data.result) : '';
                        return {
                            idx,
                            row,
                            chip,
                            value,
                            warning: value.trim().startsWith('#') ? `Formula returned ${value}.` : '',
                            usingOverride,
                            governedKey
                        };
                    })
                    .catch(() => ({
                        idx,
                        row,
                        chip,
                        value: '',
                        warning: 'Formula could not be evaluated.',
                        usingOverride,
                        governedKey
                    }));
                }

                const value = resolved.value;
                return Promise.resolve({
                    idx,
                    row,
                    chip,
                    value: value === undefined || value === null ? '' : String(value),
                    warning: resolved.warning || '',
                    usingOverride,
                    governedKey
                });
            });

            return Promise.all(jobs).then(results => {
                if (requestSeq !== fullOutputPreviewSeq) return;
                renderFullOutputPreview(results, matchedRule, banner);
            });
        }).catch(() => {
            if (requestSeq !== fullOutputPreviewSeq) return;
            tbody.innerHTML = '<tr><td colspan="5" class="text-center text-danger py-3">Could not resolve the output preview. Try Refresh preview.</td></tr>';
            if (banner) {
                banner.className = 'rs-conditional-banner mb-2';
                banner.innerHTML = '<i class="fa-solid fa-triangle-exclamation me-1"></i> Conditional rule check failed. Showing no override.';
            }
        });
    }

    function openAddOperationModal() {
        const inp = document.getElementById('newOpNameInput');
        if (inp) inp.value = '';
        const modalEl = document.getElementById('addOperationModal');
        if (modalEl) new bootstrap.Modal(modalEl).show();
    }

    function submitNewOperationType() {
        const name = (document.getElementById('newOpNameInput')?.value || '').trim().toUpperCase();
        const copyFrom = document.getElementById('newOpCopySelect')?.value || 'FTR';
        if (!name) {
            showToast('Please enter an Operation Type name.');
            return;
        }
        fetch('/payment/api/operations/add', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ operation_type: name, copy_from: copyFrom })
        })
        .then(r => r.json())
        .then(data => {
            if (!data.success) {
                showToast(data.error || 'Could not add operation.');
                return;
            }
            const dd = document.getElementById('opFormatDropdown');
            if (dd && data.operation_types) {
                dd.innerHTML = data.operation_types.map(op => `<option value="${op.toUpperCase()}">${op}</option>`).join('');
            }
            if (data.rules && data.rules.operation_rules) {
                operationRules = data.rules.operation_rules;
            }
            const modalEl = document.getElementById('addOperationModal');
            if (modalEl) bootstrap.Modal.getInstance(modalEl)?.hide();
            rulesFormHydrated = false;
            switchOperationRule(name);
            renderOperationTabs();
            if (typeof window.refreshRulesVersionCount === 'function') {
                window.refreshRulesVersionCount();
            }
            showToast(`Operation '${name}' added.`);
        })
        .catch(err => showToast('Error adding operation: ' + err.message));
    }

    async function deleteCurrentOperation() {
        if (BUILTIN_OPERATIONS.has(currentOp)) return;
        if (!(await showConfirmModal(`Delete custom operation '${currentOp}'?`, { title: 'Delete Operation', confirmText: 'Delete' }))) return;
        fetch('/payment/api/operations/delete', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ operation_type: currentOp })
        })
        .then(r => r.json())
        .then(data => {
            if (!data.success) {
                showToast(data.error || 'Could not delete operation.');
                return;
            }
            const dd = document.getElementById('opFormatDropdown');
            if (dd && data.operation_types) {
                dd.innerHTML = data.operation_types.map(op => `<option value="${op.toUpperCase()}">${op}</option>`).join('');
            }
            if (data.rules && data.rules.operation_rules) {
                operationRules = data.rules.operation_rules;
            }
            rulesFormHydrated = false;
            switchOperationRule('FTR');
            renderOperationTabs();
            if (typeof window.refreshRulesVersionCount === 'function') {
                window.refreshRulesVersionCount();
            }
            showToast('Custom operation removed.');
        })
        .catch(err => showToast('Error deleting operation: ' + err.message));
    }

    function updateDecimalPreview(val) {
        const d = Math.max(0, parseInt(val, 10) || 0);
        const code = d > 0 ? ('#,##0.' + '0'.repeat(d)) : '#,##0';
        if (document.getElementById('previewFormatCode')) document.getElementById('previewFormatCode').textContent = code;
        if (document.getElementById('previewFormattedAmount')) {
            const num = 2189.6;
            document.getElementById('previewFormattedAmount').textContent = num.toLocaleString('en-US', { minimumFractionDigits: d, maximumFractionDigits: d });
        }
    }

    function loadPaymentRules() {
        const nowLocal = new Date();
        const todayYmd = new Date(nowLocal.getTime() - nowLocal.getTimezoneOffset() * 60000).toISOString().slice(0, 10).replace(/-/g, '');
        if (document.getElementById('rulesTodayDateSpan')) {
            document.getElementById('rulesTodayDateSpan').textContent = todayYmd;
        }
        if (document.getElementById('sampleColI')) {
            document.getElementById('sampleColI').value = todayYmd;
        }
        restoreRulesBreakdownPreview();

        fetch('/payment/api/rules')
            .then(res => res.json())
            .then(data => {
                if (!data.success || !data.rules) return;
                const r = data.rules;
                const cm = r.column_mappings || {};
                if (cm.msisdn && document.getElementById('ruleColMsisdn')) document.getElementById('ruleColMsisdn').value = cm.msisdn.join(', ');
                if (cm.amount && document.getElementById('ruleColAmount')) document.getElementById('ruleColAmount').value = cm.amount.join(', ');
                if (cm.account && document.getElementById('ruleColAccount')) document.getElementById('ruleColAccount').value = cm.account.join(', ');
                if (cm.remarks && document.getElementById('ruleColRemarks')) document.getElementById('ruleColRemarks').value = cm.remarks.join(', ');

                const mr = r.msisdn_rules || {};
                if (document.getElementById('ruleAutoPrefix880')) document.getElementById('ruleAutoPrefix880').checked = !!mr.auto_prefix_880;
                if (document.getElementById('ruleStripDecimalFloats')) document.getElementById('ruleStripDecimalFloats').checked = !!mr.strip_decimal_floats;
                if (document.getElementById('ruleTargetLength')) document.getElementById('ruleTargetLength').value = mr.target_length || 13;
                if (document.getElementById('rulePrefix')) document.getElementById('rulePrefix').value = mr.prefix || '880';

                const dr = r.date_rules || {};
                if (dr.date_source === 'cq_date') {
                    if (document.getElementById('ruleDateCq')) document.getElementById('ruleDateCq').checked = true;
                } else {
                    if (document.getElementById('ruleDateGen')) document.getElementById('ruleDateGen').checked = true;
                }
                if (document.getElementById('ruleDateFormat')) document.getElementById('ruleDateFormat').value = dr.date_format || 'YYYYMMDD';

                const fr = r.format_rules || {};
                if (document.getElementById('ruleMethodCode')) document.getElementById('ruleMethodCode').value = fr.payment_method_code || '3001';
                if (document.getElementById('ruleAccountType')) document.getElementById('ruleAccountType').value = fr.default_account_type || 'Domestic';
                if (document.getElementById('ruleFtrCheckNumber')) document.getElementById('ruleFtrCheckNumber').value = fr.ftr_check_number || 'FTR';

                const pr = r.processing_rules || {};
                if (document.getElementById('ruleSkipZeroAmount')) document.getElementById('ruleSkipZeroAmount').checked = pr.skip_zero_amount !== false;
                if (document.getElementById('ruleRequireValidMsisdn')) document.getElementById('ruleRequireValidMsisdn').checked = pr.require_valid_msisdn !== false;
                if (document.getElementById('ruleOmitTotalRow')) document.getElementById('ruleOmitTotalRow').checked = pr.omit_total_row !== false;
                if (document.getElementById('ruleAmountDecimalPlaces')) {
                    const dec = pr.amount_decimal_places !== undefined ? pr.amount_decimal_places : 4;
                    document.getElementById('ruleAmountDecimalPlaces').value = dec;
                    updateDecimalPreview(dec);
                }

                if (r.vlookup_table && typeof r.vlookup_table === 'object') {
                    vlookupRows = Object.entries(r.vlookup_table).map(([k, v]) => ({ key: k, value: v }));
                }
                renderVlookupTable();

                if (r.operation_rules) {
                    operationRules = Object.assign({}, operationRules, r.operation_rules);
                }
                conditionalRulesList = Array.isArray(r.conditional_rules) ? r.conditional_rules : [];
                renderPaymentCondRules();
                lastColumnMapValidationOp = '';
                rulesFormHydrated = false;
                switchOperationRule(currentOp);
                paymentRulesDirty = false;
                dirtyOperations.clear();
                updatePaymentRulesSaveState();
                switchExcelSheet(4, { scroll: false });
            })
            .catch(err => console.error('Error loading payment rules:', err));
    }

    function restoreRulesBreakdownPreview() {
        try {
            const savedCols = JSON.parse(localStorage.getItem('payment_breakdown_columns') || '[]');
            if (Array.isArray(savedCols) && savedCols.length) {
                rulesBreakdownColumns = savedCols.map(String);
            }
            const savedSample = JSON.parse(localStorage.getItem('payment_breakdown_sample') || 'null');
            if (savedSample && typeof savedSample === 'object' && !Array.isArray(savedSample)) {
                const input = document.getElementById('colMapSampleBreakdown');
                if (input) input.value = JSON.stringify(savedSample);
            }
        } catch (e) {
            // Ignore corrupt or unavailable localStorage values.
        }
    }

    function savePaymentRules() {
        if (paymentRulesSaving) return;
        saveCurrentOpForm();
        validateColumnMappings();
        const allValidation = validateAllOperationMaps();
        if (allValidation.errors > 0) {
            const first = allValidation.issues.find(item => item.severity === 'error');
            if (first && first.op && first.op !== currentOp) {
                switchOperationRule(first.op);
            }
            switchExcelSheet(4);
            const where = first && first.op && first.op !== currentOp ? ` in ${first.op}` : '';
            showToast(`Fix ${allValidation.errors} blocking source rule issue${allValidation.errors === 1 ? '' : 's'}${where} before saving${first ? ': ' + first.name + ' — ' + first.message : '.'}`);
            return;
        }
        const parseList = (str) => (str || '').split(',').map(s => s.trim().toLowerCase()).filter(Boolean);

        const payload = {
            column_mappings: {
                msisdn: parseList(document.getElementById('ruleColMsisdn').value),
                amount: parseList(document.getElementById('ruleColAmount').value),
                account: parseList(document.getElementById('ruleColAccount').value),
                remarks: parseList(document.getElementById('ruleColRemarks').value),
            },
            msisdn_rules: {
                auto_prefix_880: document.getElementById('ruleAutoPrefix880').checked,
                strip_decimal_floats: document.getElementById('ruleStripDecimalFloats').checked,
                target_length: parseInt(document.getElementById('ruleTargetLength').value, 10) || 13,
                prefix: document.getElementById('rulePrefix').value.trim() || '880'
            },
            date_rules: {
                date_source: document.getElementById('ruleDateCq').checked ? 'cq_date' : 'generation_date',
                date_format: document.getElementById('ruleDateFormat').value.trim() || 'YYYYMMDD'
            },
            format_rules: {
                payment_method_code: document.getElementById('ruleMethodCode').value.trim() || '3001',
                ftr_check_number: document.getElementById('ruleFtrCheckNumber').value.trim() || 'FTR',
                default_account_type: document.getElementById('ruleAccountType').value.trim() || 'Domestic'
            },
            processing_rules: {
                skip_zero_amount: document.getElementById('ruleSkipZeroAmount') ? document.getElementById('ruleSkipZeroAmount').checked : true,
                require_valid_msisdn: document.getElementById('ruleRequireValidMsisdn') ? document.getElementById('ruleRequireValidMsisdn').checked : true,
                omit_total_row: document.getElementById('ruleOmitTotalRow') ? document.getElementById('ruleOmitTotalRow').checked : true,
                amount_decimal_places: parseInt(document.getElementById('ruleAmountDecimalPlaces').value, 10) || 4,
            },
            operation_rules: operationRules,
            vlookup_table: getVlookupDict(),
            conditional_rules: conditionalRulesList
        };

        paymentRulesSaving = true;
        const saveSummary = buildPaymentRulesSaveSummary(payload);
        updatePaymentRulesSaveState();
        fetch('/payment/api/rules/save', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ rules: payload })
        })
        .then(res => res.json())
        .then(data => {
            if (data.success) {
                markPaymentRulesSaved(saveSummary);
                showToast(`Payment Rules & VLOOKUP table saved successfully! ${saveSummary}.`);
            } else {
                showToast('Failed to save rules: ' + (data.error || 'Unknown error'));
            }
        })
        .catch(err => showToast('Network error saving rules: ' + err.message))
        .finally(() => {
            paymentRulesSaving = false;
            updatePaymentRulesSaveState();
        });
    }

    function buildPaymentRulesSaveSummary(payload) {
        const rules = payload.operation_rules || {};
        const operations = Object.keys(rules);
        const mappedColumns = operations.reduce((sum, op) => {
            const map = (rules[op] && rules[op].column_field_map) || {};
            return sum + Object.keys(map).length;
        }, 0);
        const vlookupRowsCount = Object.keys(payload.vlookup_table || {}).length;
        return `${operations.length} operation${operations.length === 1 ? '' : 's'}, ${mappedColumns} mapped column${mappedColumns === 1 ? '' : 's'}, ${vlookupRowsCount} VLOOKUP row${vlookupRowsCount === 1 ? '' : 's'}`;
    }

    async function resetPaymentRules() {
        if (!(await showConfirmModal('Reset ALL operations, column sources, VLOOKUP rows, and conditional payment rules to system defaults? This affects every operation, not just the one you are viewing.', { title: 'Reset All Payment Rules', confirmText: 'Reset All', variant: 'warning' }))) return;
        fetch('/payment/api/rules/reset', { method: 'POST' })
            .then(res => res.json())
            .then(data => {
                if (data.success) {
                    showToast('All payment rules have been reset to factory defaults.');
                    paymentRulesLastSavedAt = null;
                    paymentRulesLastSavedSummary = '';
                    paymentRulesDirty = false;
                    dirtyOperations.clear();
                    try {
                        localStorage.removeItem('payment_rules_dirty');
                    } catch (e) {
                        // Ignore unavailable storage.
                    }
                    loadPaymentRules();
                    if (typeof window.refreshRulesVersionCount === 'function') {
                        window.refreshRulesVersionCount();
                    }
                } else {
                    showToast('Failed to reset: ' + (data.message || 'Unknown error'));
                }
            })
            .catch(err => showToast('Network error resetting rules: ' + err.message));
    }

    // ========================================================================
    // IR-STYLE CONDITIONAL PAYMENT RULES CONTROLLER
    // ========================================================================
    let conditionalRulesList = [];
    let payRuleStatusFilter = 'all';
    let payRuleOpFilter = 'ALL';
    let modalPayFilters = [];
    let payRuleActiveActionInput = null;

    const PAYMENT_RULE_COLUMNS = [
        { key: 'WIC', label: 'WIC (Col A)' },
        { key: 'COMPANY', label: 'Company Name (Col B)' },
        { key: 'AMOUNT', label: 'Target Amount (Col C)' },
        { key: 'CHQ_NO', label: 'CHQ / Instrument # (Col D)' },
        { key: 'BANK', label: 'Issue Bank (Col E)' },
        { key: 'DEPOSITED_BANK', label: 'Deposited Bank (Col F)' },
        { key: 'ACCOUNT_NO', label: 'Master Account # (Col G)' },
        { key: 'MSISDN', label: 'Subscriber MSISDN (Col H)' },
        { key: 'DATE', label: 'Posting Date (Col I)' },
        { key: 'AUTH_CODE', label: 'Auth Code (Col J)' },
        { key: 'PAYMENT_TYPE', label: 'Payment Type' },
        { key: 'POSTING_STATUS', label: 'Posting Status' }
    ];

    function getPayRuleOperators() {
        return window.PAYMENT_RULE_OPERATORS || [
            { key: 'equals', label: 'Equals (=)', needs_value: true },
            { key: 'contains', label: 'Contains', needs_value: true },
            { key: 'greater_than', label: 'Greater Than (>)', needs_value: true }
        ];
    }

    function getPayRuleOperator(key) {
        const target = String(key || '').trim();
        return getPayRuleOperators().find(item => item.key === target)
            || { key: target, label: target || 'Equals', needs_value: true };
    }

    function getPayRuleOperatorLabel(key) {
        const operator = getPayRuleOperator(key);
        return operator.label || operator.key || 'Equals';
    }

    function getPayRuleOperatorNeedsValue(key) {
        return getPayRuleOperator(key).needs_value !== false;
    }

    function setPayRuleStatusFilter(status, btn) {
        payRuleStatusFilter = status;
        document.querySelectorAll('#payRuleStatusChips button').forEach(b => b.classList.remove('active'));
        if (btn) btn.classList.add('active');
        filterPaymentCondRules();
    }

    function setPayRuleOpFilter(op, btn) {
        payRuleOpFilter = op;
        document.querySelectorAll('#payRuleOpChips .cat-chip-btn').forEach(b => b.classList.remove('active'));
        if (btn) btn.classList.add('active');
        filterPaymentCondRules();
    }

    function filterPaymentCondRules() {
        const q = (document.getElementById('payRulesSearchInput')?.value || '').trim().toLowerCase();
        const rows = document.querySelectorAll('#paymentRulesGrid .rule-card');
        let visible = 0;
        rows.forEach(row => {
            const title = row.getAttribute('data-title') || '';
            const desc = row.getAttribute('data-desc') || '';
            const op = row.getAttribute('data-op') || 'ALL';
            const act = row.getAttribute('data-active') === 'true';
            const haystack = row.getAttribute('data-search') || `${title} ${desc} ${op}`;

            const matchStatus = (payRuleStatusFilter === 'all') ||
                                (payRuleStatusFilter === 'active' && act) ||
                                (payRuleStatusFilter === 'disabled' && !act);
            const matchOp = (payRuleOpFilter === 'ALL') || (op === payRuleOpFilter);
            const matchQ = !q || haystack.includes(q);
            const show = matchStatus && matchOp && matchQ;
            row.style.display = show ? '' : 'none';
            if (show) visible += 1;
        });

        const noMatch = document.getElementById('payRulesNoMatch');
        if (noMatch) noMatch.classList.toggle('d-none', visible > 0 || rows.length === 0);
    }

    function getPayRuleSampleForColumn(column) {
        const ctx = getSampleGridContext();
        const key = String(column || '').trim().toUpperCase();
        const value = ctx[key] !== undefined ? ctx[key] : '';
        return {
            label: column || 'Value',
            value: String(value === undefined || value === null ? '' : value)
        };
    }

    function evaluatePayRuleCondition(filter, actualValue) {
        const operator = String(filter.operator || 'equals').trim().toLowerCase();
        const target = String(filter.value || '').trim();
        const actual = String(actualValue === undefined || actualValue === null ? '' : actualValue).trim();
        const actualU = actual.toUpperCase();
        const targetU = target.toUpperCase();
        const toNumber = (value) => {
            const text = String(value === undefined || value === null ? '' : value).trim().replace(/,/g, '');
            if (!text) return null;
            const num = Number(text);
            return Number.isFinite(num) ? num : null;
        };

        if (operator === 'is_null') return !actual;
        if (operator === 'is_not_null') return !!actual;
        if (operator === 'equals') {
            const actualNum = toNumber(actual);
            const targetNum = toNumber(target);
            return (actualNum !== null && targetNum !== null) ? actualNum === targetNum : actualU === targetU;
        }
        if (operator === 'not_equals') {
            const actualNum = toNumber(actual);
            const targetNum = toNumber(target);
            return (actualNum !== null && targetNum !== null) ? actualNum !== targetNum : actualU !== targetU;
        }
        if (operator === 'contains') return actualU.includes(targetU);
        if (operator === 'not_contains') return !actualU.includes(targetU);
        if (operator === 'starts_with') return actualU.startsWith(targetU);
        if (operator === 'ends_with') return actualU.endsWith(targetU);
        if (['greater_than', 'greater_equal', 'less_than', 'less_equal'].includes(operator)) {
            const actualNum = toNumber(actual);
            const targetNum = toNumber(target);
            if (actualNum === null || targetNum === null) return false;
            if (operator === 'greater_than') return actualNum > targetNum;
            if (operator === 'greater_equal') return actualNum >= targetNum;
            if (operator === 'less_than') return actualNum < targetNum;
            return actualNum <= targetNum;
        }
        if (operator === 'in_list' || operator === 'not_in_list') {
            const items = new Set(target.split(',').map(item => item.trim().toUpperCase()).filter(Boolean));
            const matched = items.has(actualU);
            return operator === 'in_list' ? matched : !matched;
        }
        return false;
    }

    function getPayRuleConditionHtml(filters, logic) {
        if (!filters.length) {
            return '<span class="text-muted small fst-italic">Every row (no conditions)</span>';
        }
        const connector = String(logic || 'AND').toUpperCase() === 'OR' ? 'OR' : 'AND';
        return filters.map((filter, idx) => {
            const operator = getPayRuleOperator(filter.operator);
            const valuePart = operator.needs_value === false
                ? ''
                : ` <span class="cond-val">${escapeHtml(filter.value || '…')}</span>`;
            const connectorHtml = idx === 0
                ? ''
                : ` <span class="pay-logic-chip ${connector.toLowerCase()}">${connector}</span> `;
            return `${connectorHtml}<span class="condition-pill"><span class="cond-col">${escapeHtml(filter.column || '')}</span> <span class="cond-op">${escapeHtml(operator.label || filter.operator || '')}</span>${valuePart}</span>`;
        }).join('');
    }

    function getPayRuleActionChips(actions) {
        const defs = [
            { key: 'remarks_formula', label: 'Remarks' },
            { key: 'reason_code_formula', label: 'Reason' },
            { key: 'check_number', label: 'Check #' },
            { key: 'card_type', label: 'Card type' }
        ];
        const chips = defs
            .filter(def => String((actions || {})[def.key] || '').trim())
            .map(def => `<span class="pay-rule-action-chip"><span class="pay-rule-action-label">${def.label}</span><code>${escapeHtml(actions[def.key])}</code></span>`);
        return chips.length ? chips.join('') : '<span class="text-muted small fst-italic">Keeps operation defaults</span>';
    }

    function renderPaymentCondRules() {
        const grid = document.getElementById('paymentRulesGrid');
        if (!grid) return;

        const total = conditionalRulesList.length;
        const activeCount = conditionalRulesList.filter(rule => rule.is_active !== false).length;
        if (document.getElementById('payAllRulesCount')) document.getElementById('payAllRulesCount').textContent = total;
        if (document.getElementById('payActiveRulesCount')) document.getElementById('payActiveRulesCount').textContent = activeCount;
        if (document.getElementById('payDisabledRulesCount')) document.getElementById('payDisabledRulesCount').textContent = total - activeCount;
        if (document.getElementById('payRuleHeaderCount')) document.getElementById('payRuleHeaderCount').textContent = total;

        if (!total) {
            grid.innerHTML = `
                <div class="pay-rules-empty">
                    <i class="fa-solid fa-wand-magic-sparkles"></i>
                    <h6>No conditional payment rules yet</h6>
                    <p>Create an IF / THEN rule to override output formulas when a row matches.</p>
                    <button type="button" class="btn btn-outline-primary btn-sm fw-semibold mt-2" onclick="openNewPaymentRuleModal()">
                        <i class="fa-solid fa-plus me-1"></i> Add Conditional Rule
                    </button>
                </div>
            `;
            filterPaymentCondRules();
            return;
        }

        const rows = conditionalRulesList.map((rule, ruleIndex) => {
            const isActive = rule.is_active !== false;
            const opType = String(rule.operation_type || 'ALL').toUpperCase();
            const filters = Array.isArray(rule.filters) ? rule.filters : [];
            const actions = rule.actions || {};
            const logic = String(rule.filters_logic || 'AND').toUpperCase() === 'OR' ? 'OR' : 'AND';
            const title = rule.title || 'Untitled Rule';
            const description = rule.description || 'Conditional Excel output rule';
            const searchText = [
                title,
                description,
                opType,
                ...filters.map(filter => `${filter.column || ''} ${filter.value || ''}`),
                ...Object.values(actions)
            ].join(' ').toLowerCase();

            return `
                <tr class="rule-card pay-rule-row ${isActive ? '' : 'is-disabled'}"
                    data-id="${escapeHtml(rule.id)}"
                    data-title="${escapeHtml(title.toLowerCase())}"
                    data-desc="${escapeHtml(description.toLowerCase())}"
                    data-op="${escapeHtml(opType)}"
                    data-active="${isActive ? 'true' : 'false'}"
                    data-search="${escapeHtml(searchText)}">
                    <td>
                        <div class="d-flex align-items-center gap-2 flex-wrap">
                            <span class="pay-rule-priority">Priority ${ruleIndex + 1}</span>
                            <div class="pay-rule-title">${escapeHtml(title)}</div>
                        </div>
                        <div class="pay-rule-desc">${escapeHtml(description)}</div>
                        <div class="pay-rule-id">${escapeHtml(rule.id || '')}</div>
                    </td>
                    <td><span class="badge pay-rule-op-badge">${escapeHtml(opType)}</span></td>
                    <td>
                        <div class="d-flex align-items-center gap-1 flex-wrap mb-1">
                            <span class="pay-logic-chip ${logic.toLowerCase()}">${logic}</span>
                            <span class="rs-subtitle">${filters.length} condition${filters.length === 1 ? '' : 's'}</span>
                        </div>
                        <div class="pay-rule-condition-list">${getPayRuleConditionHtml(filters, logic)}</div>
                    </td>
                    <td><div class="pay-rule-action-list">${getPayRuleActionChips(actions)}</div></td>
                    <td class="text-end">
                        <div class="pay-rule-status justify-content-end">
                            <div class="form-check form-switch m-0">
                                <input class="form-check-input m-0" type="checkbox" role="switch"
                                       id="paySwitch_${escapeHtml(rule.id)}"
                                       ${isActive ? 'checked' : ''}
                                       onchange="togglePaymentCondRule('${escapeHtml(rule.id)}', this)"
                                       aria-label="${isActive ? 'Disable' : 'Enable'} rule ${escapeHtml(title)}">
                            </div>
                            <label class="form-check-label pay-rule-status-label ${isActive ? 'is-active' : 'is-disabled'}"
                                   for="paySwitch_${escapeHtml(rule.id)}">
                                ${isActive ? 'Active' : 'Disabled'}
                            </label>
                        </div>
                        <div class="d-flex align-items-center justify-content-end gap-1 mt-2 flex-wrap">
                            <button type="button" class="btn btn-outline-secondary btn-sm" onclick="openEditPaymentRuleModal('${escapeHtml(rule.id)}')" title="Edit rule">
                                <i class="fa-solid fa-pen-to-square"></i><span class="d-none d-xl-inline ms-1">Edit</span>
                            </button>
                            <button type="button" class="btn btn-outline-secondary btn-sm" onclick="openEditPaymentRuleModal('${escapeHtml(rule.id)}', true)" title="Test rule against the sample row">
                                <i class="fa-solid fa-flask"></i>
                            </button>
                            <button type="button" class="btn btn-outline-danger btn-sm" onclick="deletePaymentCondRule('${escapeHtml(rule.id)}')" title="Delete rule">
                                <i class="fa-solid fa-trash-can"></i>
                            </button>
                        </div>
                    </td>
                </tr>
            `;
        }).join('');

        grid.innerHTML = `
            <div class="table-responsive">
                <table class="table align-middle pay-rules-table mb-0">
                    <thead>
                        <tr>
                            <th style="width: 30%;">Rule</th>
                            <th style="width: 9%;">Operation</th>
                            <th style="width: 28%;">IF conditions</th>
                            <th>THEN outputs</th>
                            <th class="text-end" style="width: 178px;">Status &amp; actions</th>
                        </tr>
                    </thead>
                    <tbody>${rows}</tbody>
                </table>
            </div>
            <div class="pay-rules-no-match d-none mt-2" id="payRulesNoMatch">
                <i class="fa-solid fa-magnifying-glass me-1"></i> No rules match the current search or filters.
            </div>
        `;
        filterPaymentCondRules();
    }

    function togglePaymentCondRule(ruleId, checkboxEl) {
        const isActive = !!checkboxEl.checked;
        fetch(`/payment/api/conditional-rules/${encodeURIComponent(ruleId)}/toggle`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ is_active: isActive })
        })
        .then(r => r.json())
        .then(data => {
            if (!data.success) {
                checkboxEl.checked = !isActive;
                showToast(data.error || 'Could not toggle rule.');
                return;
            }
            const item = conditionalRulesList.find(r => r.id === ruleId);
            if (item) item.is_active = isActive;
            renderPaymentCondRules();
            updateFullOutputPreview();
            if (typeof window.refreshRulesVersionCount === 'function') {
                window.refreshRulesVersionCount();
            }
            showToast(`Rule ${isActive ? 'activated' : 'disabled'}.`);
        })
        .catch(err => {
            checkboxEl.checked = !isActive;
            showToast('Error toggling rule: ' + err.message);
        });
    }

    async function deletePaymentCondRule(ruleId) {
        if (!(await showConfirmModal('Delete this conditional payment rule?', { title: 'Delete Payment Rule', confirmText: 'Delete' }))) return;
        fetch(`/payment/api/conditional-rules/${encodeURIComponent(ruleId)}/delete`, { method: 'POST' })
            .then(r => r.json())
            .then(data => {
                if (data.success) {
                    conditionalRulesList = data.conditional_rules || [];
                    renderPaymentCondRules();
                    updateFullOutputPreview();
                    if (typeof window.refreshRulesVersionCount === 'function') {
                        window.refreshRulesVersionCount();
                    }
                    showToast('Payment rule deleted.');
                }
            })
            .catch(err => showToast('Error deleting rule: ' + err.message));
    }

    function resetPayRuleTestResult() {
        const box = document.getElementById('payRuleTestResult');
        if (!box) return;
        box.className = 'rs-test-result mt-3 d-none';
        box.innerHTML = '';
    }

    function renderPayRuleTokenPalette() {
        const host = document.getElementById('payRuleTokenPalette');
        if (!host) return;
        const tokens = getFormulaTokens();
        if (!tokens.length) {
            host.innerHTML = '<span class="rs-subtitle">No formula tokens are available yet.</span>';
            return;
        }
        host.innerHTML = '<span class="rs-subtitle">Insert into focused THEN field:</span>' + tokens.map(token => `
            <button type="button" class="rs-token-btn" onclick="insertPayRuleFormulaToken('${escapeHtml(token.token)}')" title="${escapeHtml(token.label)}">${escapeHtml(token.token)}</button>
        `).join('');
    }

    function insertPayRuleFormulaToken(token) {
        const target = (payRuleActiveActionInput && document.body.contains(payRuleActiveActionInput))
            ? payRuleActiveActionInput
            : document.getElementById('editPayRuleRemarks');
        if (!target) return;
        insertTextAtCursor(target, token);
        onPayRuleBuilderFieldChange();
    }

    function onPayRuleBuilderFieldChange() {
        updatePayRuleBuilderSummary();
        const box = document.getElementById('payRuleTestResult');
        if (box && !box.classList.contains('d-none')) {
            box.className = 'rs-test-result mt-3 d-none';
            box.innerHTML = '';
        }
    }

    function updatePayRuleBuilderSummary() {
        const host = document.getElementById('payRuleBuilderSummary');
        if (!host) return;
        const title = document.getElementById('editPayRuleTitle')?.value.trim() || 'Untitled rule';
        const op = document.getElementById('editPayRuleOp')?.value || 'ALL';
        const logic = String(document.getElementById('editPayRuleLogic')?.value || 'AND').toUpperCase() === 'OR' ? 'OR' : 'AND';
        const isActive = !!document.getElementById('editPayRuleActive')?.checked;
        const filters = modalPayFilters.filter(filter => filter && filter.column);

        const conditionHtml = filters.length
            ? filters.map((filter, idx) => {
                const operator = getPayRuleOperator(filter.operator);
                const connector = idx === 0
                    ? ''
                    : `<span class="pay-logic-chip ${logic.toLowerCase()}">${logic}</span> `;
                const valuePart = operator.needs_value === false
                    ? ''
                    : ` <code>${escapeHtml(filter.value || '…')}</code>`;
                return `${connector}<code>${escapeHtml(filter.column)}</code> ${escapeHtml(operator.label || filter.operator || '')}${valuePart}`;
            }).join(' ')
            : 'every row';

        const actionDefs = [
            { id: 'editPayRuleRemarks', label: 'Remarks' },
            { id: 'editPayRuleReason', label: 'Reason code' },
            { id: 'editPayRuleCheck', label: 'Check number' },
            { id: 'editPayRuleCardType', label: 'Card type' }
        ];
        const actionHtml = actionDefs
            .map(def => ({ label: def.label, value: document.getElementById(def.id)?.value.trim() || '' }))
            .filter(item => item.value)
            .map(item => `${item.label} = <code>${escapeHtml(item.value)}</code>`)
            .join(', ');

        host.innerHTML = `
            <strong>${escapeHtml(title)}</strong>
            <span class="text-muted">(${escapeHtml(op)}, ${isActive ? 'active' : 'disabled'})</span><br>
            <strong>IF</strong> ${conditionHtml} <strong>THEN</strong> ${actionHtml || 'keep operation defaults'}.
        `;
    }

    function openNewPaymentRuleModal() {
        document.getElementById('payRuleModalTitle').textContent = 'Create New Payment Rule';
        document.getElementById('editPayRuleId').value = '';
        document.getElementById('editPayRuleTitle').value = '';
        document.getElementById('editPayRuleOp').value = currentOp || 'ALL';
        document.getElementById('editPayRuleActive').checked = true;
        document.getElementById('editPayRuleDesc').value = '';
        document.getElementById('editPayRuleLogic').value = 'AND';
        document.getElementById('editPayRuleRemarks').value = '';
        document.getElementById('editPayRuleReason').value = '';
        document.getElementById('editPayRuleCheck').value = '';
        document.getElementById('editPayRuleCardType').value = '';
        modalPayFilters = [{ column: 'BANK', operator: 'equals', value: 'EBL' }];
        payRuleActiveActionInput = null;
        resetPayRuleTestResult();
        renderPayRuleFilters();
        renderPayRuleTokenPalette();
        updatePayRuleBuilderSummary();
        const modalEl = document.getElementById('paymentRuleEditorModal');
        const modal = bootstrap.Modal.getInstance(modalEl) || new bootstrap.Modal(modalEl);
        modal.show();
    }

    function openEditPaymentRuleModal(ruleId, runTest) {
        const rule = conditionalRulesList.find(r => r.id === ruleId);
        if (!rule) return;
        document.getElementById('payRuleModalTitle').textContent = 'Edit Payment Rule';
        document.getElementById('editPayRuleId').value = rule.id || '';
        document.getElementById('editPayRuleTitle').value = rule.title || '';
        document.getElementById('editPayRuleOp').value = (rule.operation_type || 'ALL').toUpperCase();
        document.getElementById('editPayRuleActive').checked = rule.is_active !== false;
        document.getElementById('editPayRuleDesc').value = rule.description || '';
        document.getElementById('editPayRuleLogic').value = rule.filters_logic || 'AND';
        const actions = rule.actions || {};
        document.getElementById('editPayRuleRemarks').value = actions.remarks_formula || '';
        document.getElementById('editPayRuleReason').value = actions.reason_code_formula || '';
        document.getElementById('editPayRuleCheck').value = actions.check_number || '';
        document.getElementById('editPayRuleCardType').value = actions.card_type || '';
        modalPayFilters = (Array.isArray(rule.filters) ? rule.filters : []).map(filter => ({ ...filter }));
        payRuleActiveActionInput = null;
        resetPayRuleTestResult();
        renderPayRuleFilters();
        renderPayRuleTokenPalette();
        updatePayRuleBuilderSummary();
        const modalEl = document.getElementById('paymentRuleEditorModal');
        const modal = bootstrap.Modal.getInstance(modalEl) || new bootstrap.Modal(modalEl);
        modal.show();
        if (runTest) setTimeout(testPaymentRuleInModal, 220);
    }

    function addPayRuleFilterRow() {
        modalPayFilters.push({ column: 'AMOUNT', operator: 'greater_than', value: '' });
        renderPayRuleFilters();
    }

    function removePayRuleFilterRow(idx) {
        modalPayFilters.splice(idx, 1);
        renderPayRuleFilters();
    }

    function updatePayRuleFilterSample(idx) {
        const filter = modalPayFilters[idx];
        const el = document.querySelector(`[data-pay-filter-sample="${idx}"]`);
        if (!filter || !el) return;
        const sample = getPayRuleSampleForColumn(filter.column);
        const matched = evaluatePayRuleCondition(filter, sample.value);
        el.className = `pay-filter-sample ${matched ? 'is-match' : 'is-miss'}`;
        el.innerHTML = `<span>Sample row</span> <code>${escapeHtml(sample.label)}: ${escapeHtml(sample.value || '(empty)')}</code> <span class="sample-state">${matched ? 'matches' : 'does not match'}</span>`;
    }

    function renderPayRuleFilters() {
        const container = document.getElementById('payRuleFiltersList');
        if (!container) return;
        if (!modalPayFilters.length) {
            container.innerHTML = '<div class="text-muted small fst-italic">No IF conditions yet. This rule will apply to every row of the selected operation.</div>';
            updatePayRuleBuilderSummary();
            return;
        }

        const operators = getPayRuleOperators();
        const logic = String(document.getElementById('editPayRuleLogic')?.value || 'AND').toUpperCase() === 'OR' ? 'OR' : 'AND';
        container.innerHTML = modalPayFilters.map((filter, idx) => {
            const operator = getPayRuleOperator(filter.operator);
            const needsValue = operator.needs_value !== false;
            const sample = getPayRuleSampleForColumn(filter.column);
            const matched = evaluatePayRuleCondition(filter, sample.value);
            const connector = idx === 0 ? 'IF' : logic;

            return `
                <div class="pay-filter-row">
                    <div class="pay-filter-row-head">
                        <span class="pay-logic-chip ${logic.toLowerCase()}">${connector}</span>
                        <span class="rs-subtitle">Condition ${idx + 1}</span>
                        <button type="button" class="btn btn-link btn-sm text-danger ms-auto p-0" onclick="removePayRuleFilterRow(${idx})" title="Remove condition" aria-label="Remove condition ${idx + 1}">
                            <i class="fa-solid fa-trash-can"></i>
                        </button>
                    </div>
                    <div class="pay-filter-fields">
                        <div class="pay-filter-field">
                            <label class="form-label">Column</label>
                            <select class="form-select form-select-sm" onchange="modalPayFilters[${idx}].column = this.value; renderPayRuleFilters();" aria-label="Condition ${idx + 1} column">
                                ${PAYMENT_RULE_COLUMNS.map(column => `<option value="${column.key}" ${column.key === filter.column ? 'selected' : ''}>${column.label}</option>`).join('')}
                            </select>
                        </div>
                        <div class="pay-filter-field is-op">
                            <label class="form-label">Operator</label>
                            <select class="form-select form-select-sm" onchange="modalPayFilters[${idx}].operator = this.value; renderPayRuleFilters();" aria-label="Condition ${idx + 1} operator">
                                ${operators.map(item => `<option value="${escapeHtml(item.key)}" ${item.key === filter.operator ? 'selected' : ''}>${escapeHtml(item.label)}</option>`).join('')}
                            </select>
                        </div>
                        <div class="pay-filter-field is-value">
                            <label class="form-label">Value</label>
                            <input type="text" class="form-control form-control-sm font-monospace"
                                   value="${needsValue ? escapeHtml(filter.value || '') : ''}"
                                   ${needsValue ? 'placeholder="Enter a value…"' : 'disabled placeholder="Not required"'}
                                   oninput="modalPayFilters[${idx}].value = this.value; updatePayRuleBuilderSummary(); updatePayRuleFilterSample(${idx});"
                                   aria-label="Condition ${idx + 1} value">
                        </div>
                    </div>
                    <div class="pay-filter-sample ${matched ? 'is-match' : 'is-miss'}" data-pay-filter-sample="${idx}">
                        <span>Sample row</span>
                        <code>${escapeHtml(sample.label)}: ${escapeHtml(sample.value || '(empty)')}</code>
                        <span class="sample-state">${matched ? 'matches' : 'does not match'}</span>
                    </div>
                </div>
            `;
        }).join('');
        updatePayRuleBuilderSummary();
    }

    function collectPayRuleModalPayload() {
        return {
            id: document.getElementById('editPayRuleId').value.trim(),
            title: document.getElementById('editPayRuleTitle').value.trim() || 'Untitled Payment Rule',
            description: document.getElementById('editPayRuleDesc').value.trim(),
            operation_type: document.getElementById('editPayRuleOp').value || 'ALL',
            is_active: document.getElementById('editPayRuleActive').checked,
            filters_logic: document.getElementById('editPayRuleLogic').value || 'AND',
            filters: modalPayFilters,
            actions: {
                remarks_formula: document.getElementById('editPayRuleRemarks').value.trim(),
                reason_code_formula: document.getElementById('editPayRuleReason').value.trim(),
                check_number: document.getElementById('editPayRuleCheck').value.trim(),
                card_type: document.getElementById('editPayRuleCardType').value.trim()
            }
        };
    }

    function renderPayRuleTestResult(data, errorMessage) {
        const box = document.getElementById('payRuleTestResult');
        if (!box) return;
        box.className = 'rs-test-result mt-3';

        if (errorMessage) {
            box.classList.add('is-error');
            box.innerHTML = `<div class="fw-bold"><i class="fa-solid fa-triangle-exclamation me-1"></i>Could not test this rule</div><div class="small mt-1">${escapeHtml(errorMessage)}</div>`;
            return;
        }

        const matched = !!(data && data.matched);
        box.classList.add(matched ? 'is-match' : 'is-miss');
        if (!matched) {
            box.innerHTML = `
                <div class="fw-bold"><i class="fa-solid fa-circle-xmark me-1"></i>Did not match the sample row</div>
                <div class="small mt-1">This rule did not match the current sample values for <span class="font-monospace">${escapeHtml(currentOp)}</span>. With ${String(rule.filters_logic || 'AND').toUpperCase() === 'OR' ? 'OR, at least one condition must match' : 'AND, every condition must match'}; confirm the operation, sample values, and conditions, then test again.</div>
            `;
            return;
        }

        const outputs = (data && data.outputs) || {};
        const outputDefs = [
            { label: 'Remarks', value: outputs.remarks },
            { label: 'Reason code', value: outputs.reason_code },
            { label: 'Check number', value: outputs.check_number },
            { label: 'Card type', value: outputs.card_type }
        ];
        box.innerHTML = `
            <div class="fw-bold"><i class="fa-solid fa-circle-check me-1"></i>Matched the sample row</div>
            <div class="small mt-1">This rule applies to the current sample row. Blank THEN fields keep the operation default.</div>
            <div class="rs-test-output-grid">
                ${outputDefs.map(item => `
                    <div class="rs-test-output">
                        <span class="rs-test-output-label">${item.label}</span>
                        <code>${escapeHtml(item.value || '(keep default)')}</code>
                    </div>
                `).join('')}
            </div>
        `;
    }

    function testPaymentRuleInModal() {
        const rule = collectPayRuleModalPayload();
        if (!rule.is_active) {
            renderPayRuleTestResult(null, 'This rule is disabled. Activate it to test matching against the sample row.');
            return;
        }
        const { ctx } = getColumnMapPreviewContext();
        fetch('/payment/api/conditional-rules/test', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                rule,
                context: ctx,
                operation_type: rule.operation_type === 'ALL' ? currentOp : rule.operation_type,
                vlookup_table: getVlookupDict()
            })
        })
        .then(r => r.json())
        .then(data => {
            if (!data.success) {
                renderPayRuleTestResult(null, data.error || 'Could not test this rule.');
                return;
            }
            renderPayRuleTestResult(data);
        })
        .catch(err => renderPayRuleTestResult(null, 'Error testing rule: ' + err.message));
    }

    function savePaymentCondRuleFromModal() {
        const titleInput = document.getElementById('editPayRuleTitle');
        if (!titleInput || !titleInput.value.trim()) {
            showToast('Give this rule a title before saving.');
            titleInput?.focus();
            return;
        }
        const payload = collectPayRuleModalPayload();
        fetch('/payment/api/conditional-rules/save', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload)
        })
        .then(r => r.json())
        .then(data => {
            if (!data.success) {
                showToast(data.error || 'Could not save rule.');
                return;
            }
            conditionalRulesList = (data.rules && data.rules.conditional_rules) || conditionalRulesList;
            renderPaymentCondRules();
            updateFullOutputPreview();
            if (typeof window.refreshRulesVersionCount === 'function') {
                window.refreshRulesVersionCount();
            }
            const modalEl = document.getElementById('paymentRuleEditorModal');
            const modal = bootstrap.Modal.getInstance(modalEl);
            if (modal) modal.hide();
            showToast('Conditional payment rule saved!');
        })
        .catch(err => showToast('Error saving rule: ' + err.message));
    }

    // ------------------------------------------------------------------------
    // Legacy Payment Update source-compatibility notes
    // ------------------------------------------------------------------------
    // Payment Update / Database pages load payment_shared.js followed by
    // payment_dashboard_update.js, which retains the full update controller:
    // - function resetBreakdownModalState() and resetBreakdownModalState(); calls
    // - payload field payment_column: selectedExportPaymentColumn
    // - unsaved-rules confirmation button label 'Continue export'
    // The Rules Studio does not load the update controller and does not need
    // those dashboard state variables at runtime.
