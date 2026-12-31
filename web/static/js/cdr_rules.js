/* ============================================================================
   CDR Excel-Based Rules Section
   Spreadsheet-like rule builder: CDR data + Payment receipt files -> 1 styled Excel output
   ============================================================================ */
(function () {
    'use strict';

    const modalEl = document.getElementById('cdrRulesModal');
    if (!modalEl) return;

    const modal = new bootstrap.Modal(modalEl);
    const openRulesBtn = document.getElementById('cdrOpenRulesBtn');

    // State
    let rules = [];
    let editingRuleId = null;
    let sourceFiles = [];          // [{name, size}]
    let availableFiles = [];       // filenames on disk
    let conditionRows = [];        // [{column, operator, value, conjunction}]
    let outputColumns = [];        // selected output column names
    let allColumns = [];           // discovered columns from selected files
    let formulaColumns = [];       // [{name, formula}]
    let selectedFormulaIndex = null;
    let joinRows = [];             // [{left_file,left_column,how,right_file,right_column}]
    let formatMsisdn880 = false;
    let filtersLogic = 'AND';

    // DOM refs
    const els = {
        titleInput: document.getElementById('cdrRuleTitle'),
        descInput: document.getElementById('cdrRuleDesc'),
        logicAnd: document.getElementById('cdrLogicAnd'),
        logicOr: document.getElementById('cdrLogicOr'),
        format880: document.getElementById('cdrFormat880'),
        sourceChipRow: document.getElementById('cdrSourceChipRow'),
        sourceFileSelect: document.getElementById('cdrSourceFileSelect'),
        addSourceBtn: document.getElementById('cdrAddSourceBtn'),
        gridBody: document.getElementById('cdrRuleGridBody'),
        emptyGrid: document.getElementById('cdrEmptyGrid'),
        addConditionBtn: document.getElementById('cdrAddConditionBtn'),
        columnsInput: document.getElementById('cdrOutputColumnsInput'),
        columnsChipRow: document.getElementById('cdrOutputChipRow'),
        addColumnBtn: document.getElementById('cdrAddColumnBtn'),
        previewBtn: document.getElementById('cdrPreviewBtn'),
        generateBtn: document.getElementById('cdrGenerateBtn'),
        resetBtn: document.getElementById('cdrResetBtn'),
        deleteBtn: document.getElementById('cdrDeleteBtn'),
        previewResult: document.getElementById('cdrPreviewResult'),
        previewTable: document.getElementById('cdrPreviewTable'),
        previewTbody: document.getElementById('cdrPreviewTbody'),
        previewCount: document.getElementById('cdrPreviewCount'),
        genResult: document.getElementById('cdrGenResult'),
        genResultText: document.getElementById('cdrGenResultText'),
        downloadBtn: document.getElementById('cdrDownloadBtn'),
        rulesList: document.getElementById('cdrRulesList'),
        rulesListWrap: document.getElementById('cdrRulesListWrap'),
        openRuleSelect: document.getElementById('cdrOpenRuleSelect'),
        loadSelectedRuleBtn: document.getElementById('cdrLoadSelectedRuleBtn'),
        newRuleBtn: document.getElementById('cdrNewRuleBtn'),
        saveRuleBtn: document.getElementById('cdrSaveRuleBtn'),
        modalTitle: document.getElementById('cdrModalTitle'),
        ruleIdHolder: document.getElementById('cdrRuleIdHolder'),
        formulaGridBody: document.getElementById('cdrFormulaGridBody'),
        addFormulaBtn: document.getElementById('cdrAddFormulaBtn'),
        formulaInput: document.getElementById('cdrFormulaInput'),
        formulaName: document.getElementById('cdrFormulaName'),
        joinGridBody: document.getElementById('cdrJoinGridBody'),
        addJoinBtn: document.getElementById('cdrAddJoinBtn'),
    };

    function $id(id) { return document.getElementById(id); }

    function escapeHtml(text) {
        const div = document.createElement('div');
        div.textContent = text == null ? '' : String(text);
        return div.innerHTML;
    }

    function showToast(message, type) {
        if (typeof window.showToast === 'function') {
            window.showToast(message, type, 4000);
        } else {
            console.log(`[CDR Rules] ${type}: ${message}`);
        }
    }

    function sourceRolesPayload() {
        const roles = {};
        sourceFiles.forEach(sf => { roles[sf.name] = sf.role || ''; });
        return roles;
    }

    function setBtnLoading(btn, loading) {
        if (typeof window.setButtonLoading === 'function') {
            window.setButtonLoading(btn, loading, loading ? 'Processing...' : undefined);
        } else if (loading) {
            btn.disabled = true;
        } else {
            btn.disabled = false;
        }
    }

    // ------------------------------------------------------------------ Init
    openRulesBtn.addEventListener('click', () => {
        newRule();
        toggleRulesList(false);
        modal.show();
    });

    document.querySelectorAll('[data-cdr-sheet]').forEach(tab => {
        tab.addEventListener('click', () => {
            document.querySelectorAll('[data-cdr-sheet]').forEach(item => item.classList.toggle('active', item === tab));
            const target = tab.dataset.cdrSheet;
            const anchor = document.getElementById(target === 'rules' ? 'cdrRulesSheet' : target === 'inputs' ? 'cdrInputsSheet' : 'cdrOutputSheet');
            anchor?.scrollIntoView({ behavior: 'smooth', block: 'start' });
        });
    });

    function renderFormulaColumns() {
        if (!els.formulaGridBody) return;
        els.formulaGridBody.innerHTML = '';
        formulaColumns.forEach((item, idx) => {
            const tr = document.createElement('tr');
            tr.innerHTML = `
                <td><input type="text" class="form-control form-control-sm cdr-formula-name" value="${escapeHtml(item.name)}" data-idx="${idx}" placeholder="Column name"></td>
                <td><input type="text" class="form-control form-control-sm font-monospace cdr-formula-expression" value="${escapeHtml(item.formula)}" data-idx="${idx}" placeholder="={COLUMN} * 1"></td>
                <td class="text-end"><button type="button" class="btn btn-sm btn-outline-danger" data-remove-formula="${idx}" title="Remove formula">&times;</button></td>`;
            els.formulaGridBody.appendChild(tr);
        });
    }

    els.addFormulaBtn?.addEventListener('click', () => {
        formulaColumns.push({ name: '', formula: '' });
        renderFormulaColumns();
        const last = els.formulaGridBody?.querySelector('tr:last-child .cdr-formula-name');
        last?.focus();
    });

    function renderJoinGrid() {
        if (!els.joinGridBody) return;
        els.joinGridBody.innerHTML = '';
        const fileOptions = sourceFiles.map(sf =>
            `<option value="${escapeHtml(sf.name)}">${escapeHtml(sf.role || sf.name)}</option>`
        ).join('');
        joinRows.forEach((row, idx) => {
            const tr = document.createElement('tr');
            tr.innerHTML = `
                <td><select class="form-select form-select-sm cdr-join-field" data-idx="${idx}" data-field="left_file">${fileOptions}</select></td>
                <td><input type="text" class="form-control form-control-sm cdr-join-field" data-idx="${idx}" data-field="left_column" value="${escapeHtml(row.left_column || '')}" list="cdrJoinColumns"></td>
                <td><select class="form-select form-select-sm cdr-join-field" data-idx="${idx}" data-field="how"><option value="left"${row.how === 'left' ? ' selected' : ''}>Left</option><option value="inner"${row.how === 'inner' ? ' selected' : ''}>Inner</option><option value="outer"${row.how === 'outer' ? ' selected' : ''}>Outer</option></select></td>
                <td><select class="form-select form-select-sm cdr-join-field" data-idx="${idx}" data-field="right_file">${fileOptions}</select></td>
                <td><input type="text" class="form-control form-control-sm cdr-join-field" data-idx="${idx}" data-field="right_column" value="${escapeHtml(row.right_column || '')}" list="cdrJoinColumns"></td>
                <td class="text-end"><button type="button" class="btn btn-sm btn-outline-danger" data-remove-join="${idx}">&times;</button></td>`;
            els.joinGridBody.appendChild(tr);
            tr.querySelector('[data-field="left_file"]').value = row.left_file || '';
            tr.querySelector('[data-field="right_file"]').value = row.right_file || '';
        });
    }

    els.addJoinBtn?.addEventListener('click', () => {
        joinRows.push({
            left_file: sourceFiles[0]?.name || '',
            left_column: '',
            how: 'left',
            right_file: sourceFiles[1]?.name || '',
            right_column: '',
        });
        renderJoinGrid();
    });

    els.joinGridBody?.addEventListener('input', (event) => {
        const field = event.target.dataset.field;
        const idx = Number(event.target.dataset.idx);
        if (field && Number.isInteger(idx) && joinRows[idx]) joinRows[idx][field] = event.target.value;
    });
    els.joinGridBody?.addEventListener('change', (event) => {
        const field = event.target.dataset.field;
        const idx = Number(event.target.dataset.idx);
        if (field && Number.isInteger(idx) && joinRows[idx]) joinRows[idx][field] = event.target.value;
    });
    els.joinGridBody?.addEventListener('click', (event) => {
        const button = event.target.closest('[data-remove-join]');
        if (!button) return;
        joinRows.splice(Number(button.dataset.removeJoin), 1);
        renderJoinGrid();
    });

    els.formulaGridBody?.addEventListener('input', (event) => {
        const idx = Number(event.target.dataset.idx);
        if (!Number.isInteger(idx) || !formulaColumns[idx]) return;
        if (event.target.classList.contains('cdr-formula-name')) formulaColumns[idx].name = event.target.value;
        if (event.target.classList.contains('cdr-formula-expression')) {
            formulaColumns[idx].formula = event.target.value;
            selectedFormulaIndex = idx;
            if (els.formulaInput) els.formulaInput.value = event.target.value;
        }
    });

    els.formulaGridBody?.addEventListener('focusin', (event) => {
        const idx = Number(event.target.dataset.idx);
        if (!Number.isInteger(idx) || !formulaColumns[idx]) return;
        selectedFormulaIndex = idx;
        if (els.formulaName) els.formulaName.textContent = formulaColumns[idx].name || `R${idx + 1}`;
        if (els.formulaInput) els.formulaInput.value = formulaColumns[idx].formula || '';
    });

    els.formulaGridBody?.addEventListener('click', (event) => {
        const removeBtn = event.target.closest('[data-remove-formula]');
        if (!removeBtn) return;
        formulaColumns.splice(Number(removeBtn.dataset.removeFormula), 1);
        selectedFormulaIndex = null;
        renderFormulaColumns();
    });

    els.formulaInput?.addEventListener('input', () => {
        if (selectedFormulaIndex === null || !formulaColumns[selectedFormulaIndex]) return;
        formulaColumns[selectedFormulaIndex].formula = els.formulaInput.value;
        const row = els.formulaGridBody?.querySelector(`[data-remove-formula="${selectedFormulaIndex}"]`)?.closest('tr');
        const expression = row?.querySelector('.cdr-formula-expression');
        if (expression) expression.value = els.formulaInput.value;
    });

    els.newRuleBtn.addEventListener('click', () => {
        newRule();
        toggleRulesList(false);
    });

    els.loadSelectedRuleBtn.addEventListener('click', () => {
        const id = els.openRuleSelect.value;
        if (!id) return;
        loadRuleForEdit(id);
        toggleRulesList(false);
    });

    document.getElementById('cdrViewBuilderBtn').addEventListener('click', () => {
        newRule();
        toggleRulesList(false);
    });
    document.getElementById('cdrViewListBtn').addEventListener('click', () => {
        fetchRules();
        toggleRulesList(true);
    });

    modalEl.addEventListener('show.bs.modal', () => {
        populateSourceSelect();
    });

    function populateSourceSelect() {
        const sel = els.sourceFileSelect;
        if (!sel) return;
        sel.innerHTML = '<option value="">-- Select a CDR file --</option>';
        (window.__cdrFiles || []).forEach(f => {
            const opt = document.createElement('option');
            opt.value = f.name;
            opt.textContent = f.name;
            sel.appendChild(opt);
        });
    }

    function toggleRulesList(showList) {
        if (els.rulesListWrap) els.rulesListWrap.style.display = showList ? '' : 'none';
        const builder = document.getElementById('cdrRuleBuilder');
        if (builder) builder.style.display = showList ? 'none' : '';
        if (!showList) editingRuleId = null;
    }

    async function fetchRules() {
        try {
            const res = await fetch('/reports-engine/cdr/rules', { cache: 'no-store' });
            const data = await res.json();
            rules = data.success ? data.rules : [];
            renderRulesList();
        } catch (e) {
            showToast('Failed to load saved CDR rules.', 'danger');
        }
    }

    function renderRulesList() {
        if (!els.rulesList) return;
        els.rulesList.innerHTML = '';
        if (!rules.length) {
            els.rulesList.innerHTML = '<div class="text-muted small p-3">No saved CDR rules yet. Create one to reuse filter definitions.</div>';
            if (els.openRuleSelect) {
                els.openRuleSelect.innerHTML = '<option value="">No saved rules</option>';
                els.openRuleSelect.disabled = true;
            }
            return;
        }
        if (els.openRuleSelect) {
            els.openRuleSelect.disabled = false;
            els.openRuleSelect.innerHTML = '<option value="">-- Select a saved rule --</option>' +
                rules.map(r => `<option value="${escapeHtml(r.id)}">${escapeHtml(r.title || r.id)}</option>`).join('');
        }
        rules.forEach(r => {
            const tr = document.createElement('tr');
            tr.className = 'cdr-rule-list-item';
            tr.innerHTML = `
                <td>${escapeHtml(r.title || r.id)}</td>
                <td class="text-muted small">${escapeHtml(r.description || '')}</td>
                <td class="text-center"><span class="badge ${r.is_active ? 'bg-success' : 'bg-secondary'}">${r.is_active ? 'Active' : 'Disabled'}</span></td>
                <td class="text-end">
                    <button class="btn btn-sm btn-outline-primary me-1" onclick="appCdrRules.loadRuleForEdit('${escapeHtml(r.id)}')" title="Edit"><i class="fa-solid fa-pen-to-square"></i></button>
                    <button class="btn btn-sm btn-outline-danger" onclick="appCdrRules.deleteRule('${escapeHtml(r.id)}')" title="Delete"><i class="fa-regular fa-trash-can"></i></button>
                </td>
            `;
            els.rulesList.appendChild(tr);
        });
    }

    window.appCdrRules = {
        loadRuleForEdit(id) {
            const r = rules.find(x => x.id === id);
            if (!r) return;
            editingRuleId = id;
            els.titleInput.value = r.title || '';
            els.descInput.value = r.description || '';
            filtersLogic = r.filters_logic || 'AND';
            els.logicAnd.checked = filtersLogic === 'AND';
            els.logicOr.checked = filtersLogic === 'OR';
            formatMsisdn880 = !!r.format_msisdn_880;
            els.format880.checked = formatMsisdn880;
            sourceFiles = (r.source_files || []).map(name => {
                const fileName = typeof name === 'object' ? (name.name || name.file || '') : name;
                return { name: fileName, role: (r.source_roles || {})[fileName] || '' };
            });
            outputColumns = (r.output_columns || []).slice();
            conditionRows = (r.filters || []).slice();
            joinRows = (r.joins || []).slice();
            formulaColumns = (r.custom_columns || []).map(item => ({
                name: item.name || '',
                formula: item.formula || item.value || '',
            }));
            renderSourceChips();
            renderConditionGrid();
            renderOutputColumns();
            renderFormulaColumns();
            renderJoinGrid();
            toggleRulesList(false);
            modal.show();
        },
        deleteRule(id) {
            if (!confirm(`Delete CDR rule "${id}"?`)) return;
            fetch(`/reports-engine/cdr/rules/delete/${id}`, { method: 'POST' })
                .then(res => res.json())
                .then(data => {
                    if (data.success) {
                        showToast('CDR rule deleted.', 'info');
                        fetchRules();
                        if (editingRuleId === id) newRule();
                    } else {
                        showToast(data.error || 'Delete failed.', 'danger');
                    }
                });
        },
    };

    // ------------------------------------------------------------------ New rule
    function newRule() {
        editingRuleId = null;
        els.modalTitle.textContent = 'New CDR Report Rule';
        els.ruleIdHolder.textContent = '';
        els.titleInput.value = '';
        els.descInput.value = '';
        els.logicAnd.checked = true;
        els.logicOr.checked = false;
        filtersLogic = 'AND';
        formatMsisdn880 = false;
        els.format880.checked = false;
        sourceFiles = [];
        outputColumns = [];
        conditionRows = [];
        joinRows = [];
        formulaColumns = [];
        allColumns = [];
        renderSourceChips();
        renderConditionGrid();
        renderOutputColumns();
        renderFormulaColumns();
        renderJoinGrid();
        clearPreview();
        clearGenResult();
        toggleRulesList(false);
    }

    // ------------------------------------------------------------------ Source files (CDR data + Payment receipt inputs)
    async function refreshAvailableFiles() {
        try {
            const res = await fetch('/reports-engine/cdr', { cache: 'no-store' });
            // The page HTML lists files; instead expose via a lightweight endpoint if needed.
            // We already have source file names from the upload table in the page.
        } catch (_) {}
    }

    function renderSourceChips() {
        if (!els.sourceChipRow) return;
        els.sourceChipRow.innerHTML = '';
        if (!sourceFiles.length) {
            els.sourceChipRow.innerHTML = '<span class="cdr-source-chip-empty">No source files selected.</span>';
            return;
        }
        sourceFiles.forEach((sf, idx) => {
            const chip = document.createElement('span');
            chip.className = 'cdr-source-chip cdr-source-chip-editable';
            const roleOptions = ['CDR Data', 'Payment Receipt 1', 'Payment Receipt 2', 'Payment Receipt 3', 'Payment Receipt 4', 'Other'].map(role =>
                `<option value="${escapeHtml(role)}"${(sf.role || '') === role ? ' selected' : ''}>${escapeHtml(role)}</option>`
            ).join('');
            chip.innerHTML = `
                <i class="fa-regular fa-file-lines"></i>
                <span title="${escapeHtml(sf.name)}">${escapeHtml(sf.name)}</span>
                <select class="cdr-source-role-input" data-source-role="${idx}" aria-label="Source file role"><option value="">Choose role</option>${roleOptions}</select>
                <button type="button" class="cdr-source-chip-remove" aria-label="Remove ${escapeHtml(sf.name)}" onclick="appCdrRules.removeSource(${idx})">&times;</button>
            `;
            els.sourceChipRow.appendChild(chip);
        });
    }

    els.sourceChipRow?.addEventListener('change', (event) => {
        const idx = Number(event.target.dataset.sourceRole);
        if (Number.isInteger(idx) && sourceFiles[idx]) sourceFiles[idx].role = event.target.value;
    });

    appCdrRules.removeSource = function (idx) {
        sourceFiles.splice(idx, 1);
        allColumns = [];
        renderSourceChips();
        renderConditionGrid();
        renderOutputColumns();
        renderJoinGrid();
    };

    els.addSourceBtn.addEventListener('click', async () => {
        const sel = els.sourceFileSelect;
        const name = sel.value;
        if (!name) return;
        if (sourceFiles.some(s => s.name === name)) {
            showToast(`${name} is already selected.`, 'warning');
            return;
        }
        sourceFiles.push({ name });
        sel.selectedIndex = 0;
        await discoverColumns();
        renderSourceChips();
        renderConditionGrid();
        renderOutputColumns();
    });

    async function discoverColumns() {
        if (!sourceFiles.length) {
            allColumns = [];
            return [];
        }
        const filesParam = sourceFiles.map(s => s.name).join(',');
        try {
            const res = await fetch(`/reports-engine/cdr/rules/columns?files=${encodeURIComponent(filesParam)}`, { cache: 'no-store' });
            const data = await res.json();
            if (data.success) {
                allColumns = data.columns || [];
            } else {
                allColumns = [];
                showToast(data.error || 'Could not read source file columns.', 'warning');
            }
        } catch (e) {
            allColumns = [];
            showToast('Error reading source file columns.', 'danger');
        }
        const datalist = document.getElementById('cdrJoinColumns');
        if (datalist) datalist.innerHTML = allColumns.map(col => `<option value="${escapeHtml(col)}"></option>`).join('');
        renderConditionGrid();
        renderJoinGrid();
        return allColumns;
    }

    // ------------------------------------------------------------------ Condition grid (Excel-like rows)
    function renderConditionGrid() {
        if (!els.gridBody) return;
        els.gridBody.innerHTML = '';
        if (!els.emptyGrid) return;
        if (!conditionRows.length) {
            els.emptyGrid.style.display = '';
            return;
        }
        els.emptyGrid.style.display = 'none';
        conditionRows.forEach((row, idx) => {
            const tr = document.createElement('tr');
            tr.className = 'cdr-rule-row';
            tr.dataset.idx = idx;
            const conjOptions = idx === 0
                ? '<option value="AND">AND (start)</option>'
                : '<option value="AND">AND</option><option value="OR">OR</option>';
            const colOptions = allColumns.map(c => `<option value="${escapeHtml(c)}">${escapeHtml(c)}</option>`).join('');
            const opOptions = [
                { key: 'equals', label: 'Equals (=)' },
                { key: 'not_equals', label: 'Not Equals (≠)' },
                { key: 'contains', label: 'Contains' },
                { key: 'not_contains', label: 'Does Not Contain' },
                { key: 'starts_with', label: 'Starts With' },
                { key: 'ends_with', label: 'Ends With' },
                { key: 'greater_than', label: 'Greater Than (>)' },
                { key: 'less_than', label: 'Less Than (<)' },
                { key: 'is_null', label: 'Is Null / Empty' },
                { key: 'is_not_null', label: 'Is Not Null' },
            ].map(o => `<option value="${o.key}" ${row.operator === o.key ? 'selected' : ''}>${o.label}</option>`).join('');
            tr.innerHTML = `
                <td class="cdr-col-handle"><span class="cdr-row-handle" title="Row ${idx + 1}">${idx + 1}</span></td>
                <td class="cdr-col-col"><select data-field="column">${colOptions}</select></td>
                <td class="cdr-col-op"><select data-field="operator">${opOptions}</select></td>
                <td class="cdr-col-val"><input type="text" data-field="value" value="${escapeHtml(row.value || '')}" placeholder="value"></td>
                <td class="cdr-col-logic" style="text-align:center;"><select data-field="conjunction">${conjOptions}</select></td>
                <td class="cdr-col-act" style="text-align:center;"><button type="button" class="cdr-row-delete-btn" onclick="appCdrRules.removeCondition(${idx})" aria-label="Remove row ${idx + 1}">&times;</button></td>
            `;
            els.gridBody.appendChild(tr);
        });
        bindGridInputs();
    }

    function bindGridInputs() {
        els.gridBody.querySelectorAll('select, input').forEach(input => {
            const tr = input.closest('.cdr-rule-row');
            const idx = parseInt(tr.dataset.idx, 10);
            const field = input.dataset.field;
            input.addEventListener('change', () => {
                conditionRows[idx][field] = input.type === 'checkbox' ? input.checked : input.value.trim();
                if (field === 'column') {
                    // reset value when column changes
                    conditionRows[idx].value = '';
                    input.closest('td').nextElementSibling.querySelector('input').value = '';
                }
            });
            input.addEventListener('input', () => {
                conditionRows[idx][field] = input.type === 'checkbox' ? input.checked : input.value.trim();
            });
        });
    }

    els.addConditionBtn.addEventListener('click', () => {
        conditionRows.push({ column: '', operator: 'equals', value: '', conjunction: 'AND' });
        renderConditionGrid();
    });

    appCdrRules.removeCondition = function (idx) {
        conditionRows.splice(idx, 1);
        renderConditionGrid();
    };

    // ------------------------------------------------------------------ Output columns picker
    function renderOutputColumns() {
        if (!els.columnsChipRow) return;
        els.columnsChipRow.innerHTML = '';
        outputColumns.forEach((col, idx) => {
            const chip = document.createElement('span');
            chip.className = 'cdr-output-chip';
            chip.innerHTML = `
                <span title="${escapeHtml(col)}">${escapeHtml(col)}</span>
                <button type="button" class="cdr-output-chip-remove" aria-label="Remove ${escapeHtml(col)}" onclick="appCdrRules.removeOutputCol(${idx})">&times;</button>
            `;
            els.columnsChipRow.appendChild(chip);
        });
        const hint = document.getElementById('cdrOutputColsHint');
        if (hint) hint.textContent = outputColumns.length ? `${outputColumns.length} column(s) selected (leave empty to export all columns)` : 'Leave empty to export all columns';
    }

    appCdrRules.removeOutputCol = function (idx) {
        outputColumns.splice(idx, 1);
        renderOutputColumns();
    };

    els.addColumnBtn.addEventListener('click', () => {
        const val = els.columnsInput.value.trim();
        if (!val) return;
        if (outputColumns.includes(val)) {
            showToast(`${val} is already selected.`, 'warning');
            return;
        }
        if (allColumns.length && !allColumns.includes(val)) {
            if (!confirm(`"${val}" is not a detected source column. Add it anyway as a custom/output column?`)) return;
        }
        outputColumns.push(val);
        els.columnsInput.value = '';
        renderOutputColumns();
    });

    els.columnsInput.addEventListener('keypress', (e) => {
        if (e.key === 'Enter') {
            e.preventDefault();
            els.addColumnBtn.click();
        }
    });

    // ------------------------------------------------------------------ Preview
    els.previewBtn.addEventListener('click', async () => {
        if (!sourceFiles.length) {
            showToast('Please select at least one CDR source file.', 'warning');
            return;
        }
        setBtnLoading(els.previewBtn, true);
        clearPreview();
        const payload = {
            source_files: sourceFiles.map(s => s.name),
            source_roles: sourceRolesPayload(),
            joins: joinRows,
            filters: conditionRows,
            filters_logic: filtersLogic,
            output_columns: outputColumns,
            custom_columns: formulaColumns.filter(item => item.name && item.formula),
            max_rows: 30,
        };
        fetch('/reports-engine/cdr/rules/preview', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload),
        })
            .then(res => res.json())
            .then(data => {
                setBtnLoading(els.previewBtn, false);
                if (!data.success) {
                    showToast(data.error || 'Preview failed.', 'danger');
                    return;
                }
                els.previewCount.textContent = `${data.total_rows || 0} matching row(s)`;
                if (els.previewResult) els.previewResult.classList.remove('d-none');
                const tbody = els.previewTbody;
                tbody.innerHTML = '';
                if (!data.columns || !data.columns.length) {
                    tbody.innerHTML = '<tr><td colspan="100" class="text-center text-muted p-3">No data columns found.</td></tr>';
                    return;
                }
                // Build header
                const thead = document.getElementById('cdrPreviewThead');
                thead.innerHTML = '<tr>' + data.columns.map(c => `<th style="font-size:0.72rem;background:#f1f5f9;color:#475569;border:1px solid #cbd5e1;padding:4px 6px;text-align:left;">${escapeHtml(c)}</th>`).join('</tr>');
                // Build rows
                (data.rows || []).forEach(row => {
                    const tr = document.createElement('tr');
                    tr.innerHTML = data.columns.map(c => `<td style="font-size:0.78rem;border:1px solid #e5e7eb;padding:3px 6px;max-width:220px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${escapeHtml(row[c] ?? '')}</td>`).join('');
                    tbody.appendChild(tr);
                });
                showToast(`Preview loaded: ${data.total_rows} matching row(s).`, 'success');
            })
            .catch(() => {
                setBtnLoading(els.previewBtn, false);
                showToast('Preview request failed.', 'danger');
            });
    });

    function clearPreview() {
        if (els.previewResult) els.previewResult.classList.add('d-none');
        if (els.previewTbody) els.previewTbody.innerHTML = '';
        const thead = document.getElementById('cdrPreviewThead');
        if (thead) thead.innerHTML = '';
        if (els.previewCount) els.previewCount.textContent = '';
    }

    // ------------------------------------------------------------------ Generate (1 Excel output)
    els.generateBtn?.addEventListener('click', async () => {
        if (!sourceFiles.length) {
            showToast('Please select at least one CDR source file.', 'warning');
            return;
        }
        const title = els.titleInput.value.trim() || 'CDR Report';
        const payload = {
            rule_id: editingRuleId || null,
            title,
            description: els.descInput.value.trim(),
            source_files: sourceFiles.map(s => s.name),
            source_roles: sourceRolesPayload(),
            joins: joinRows,
            filters_logic: els.logicAnd.checked ? 'AND' : 'OR',
            filters: conditionRows,
            output_columns: outputColumns,
            custom_columns: formulaColumns.filter(item => item.name && item.formula),
            format_msisdn_880: els.format880.checked,
            is_active: true,
        };
        setBtnLoading(els.generateBtn, true);
        clearGenResult();
        fetch('/reports-engine/cdr/generate', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload),
        })
            .then(res => res.json())
            .then(data => {
                setBtnLoading(els.generateBtn, false);
                if (!data.success) {
                    showGenResult(false, data.error || 'Generation failed.');
                    return;
                }
                showGenResult(true, data.message || 'CDR Excel report generated.');
                els.downloadBtn.dataset.file = data.filename;
                els.downloadBtn.style.display = 'inline-flex';
                if (editingRuleId) {
                    showToast('Rule applied and report generated.', 'success');
                } else {
                    showToast('CDR report generated (not saved as a rule).', 'info');
                }
            })
            .catch(() => {
                setBtnLoading(els.generateBtn, false);
                showGenResult(false, 'Generation request failed.');
            });
    });

    function showGenResult(success, message) {
        const box = els.genResult;
        if (!box) return;
        box.className = 'cdr-gen-result show ' + (success ? 'success' : 'danger');
        els.genResultText.textContent = message;
    }

    function clearGenResult() {
        if (els.genResult) els.genResult.style.display = 'none';
        if (els.downloadBtn) els.downloadBtn.style.display = 'none';
    }

    els.downloadBtn?.addEventListener('click', () => {
        const file = els.downloadBtn.dataset.file;
        if (!file) return;
        window.location.href = `/reports-engine/cdr/download/${encodeURIComponent(file)}`;
    });

    // ------------------------------------------------------------------ Save / reset / delete rule
    els.saveRuleBtn.addEventListener('click', () => {
        if (!sourceFiles.length) {
            showToast('Please select at least one CDR source file.', 'warning');
            return;
        }
        const title = els.titleInput.value.trim();
        if (!title) {
            showToast('Rule title is required.', 'warning');
            return;
        }
        const payload = {
            id: editingRuleId || null,
            title,
            description: els.descInput.value.trim(),
            source_files: sourceFiles.map(s => s.name),
            source_roles: sourceRolesPayload(),
            joins: joinRows,
            filters_logic: filtersLogic,
            filters: conditionRows,
            output_columns: outputColumns,
            custom_columns: formulaColumns.filter(item => item.name && item.formula),
            format_msisdn_880: formatMsisdn880,
            is_active: true,
        };
        fetch('/reports-engine/cdr/rules/save', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload),
        })
            .then(res => res.json())
            .then(data => {
                if (!data.success) {
                    showToast(data.error || 'Save failed.', 'danger');
                    return;
                }
                editingRuleId = data.rule.id;
                els.ruleIdHolder.textContent = `Rule ID: ${data.rule.id}`;
                els.modalTitle.textContent = 'Edit CDR Report Rule';
                rules = rules.map(r => r.id === data.rule.id ? data.rule : r);
                if (!rules.some(r => r.id === data.rule.id)) rules.push(data.rule);
                renderRulesList();
                showToast(`Rule "${data.rule.title}" saved.`, 'success');
            })
            .catch(() => showToast('Save request failed.', 'danger'));
    });

    els.resetBtn.addEventListener('click', () => {
        if (!confirm('Reset all fields to start a new rule? Unsaved changes will be lost.')) return;
        newRule();
    });

    els.deleteBtn.addEventListener('click', () => {
        if (!editingRuleId) {
            showToast('No rule selected to delete.', 'warning');
            return;
        }
        if (!confirm(`Delete rule "${editingRuleId}"?`)) return;
        appCdrRules.deleteRule(editingRuleId);
        newRule();
    });

    // Logic / format toggles
    els.logicAnd.addEventListener('change', () => { filtersLogic = 'AND'; });
    els.logicOr.addEventListener('change', () => { filtersLogic = 'OR'; });
    els.format880.addEventListener('change', () => { formatMsisdn880 = els.format880.checked; });

    // Close -> reset to builder view
    modalEl.addEventListener('hidden.bs.modal', () => {
        toggleRulesList(false);
    });
    // Workspace runner: upload/download belongs on CDR Workspace, not Rules.
    const workspaceRuleSelect = document.getElementById('cdrWorkspaceRuleSelect');
    const workspaceGenerateBtn = document.getElementById('cdrWorkspaceGenerateBtn');
    const workspaceDownloadBtn = document.getElementById('cdrWorkspaceDownloadBtn');
    const workspaceRunStatus = document.getElementById('cdrWorkspaceRunStatus');

    async function populateWorkspaceRules() {
        if (!workspaceRuleSelect) return;
        try {
            const response = await fetch('/reports-engine/cdr/rules', { cache: 'no-store' });
            const data = await response.json();
            workspaceRuleSelect.innerHTML = '<option value="">Select a saved CDR rule</option>';
            (data.rules || []).forEach(rule => {
                const option = document.createElement('option');
                option.value = rule.id;
                option.textContent = rule.title || rule.id;
                workspaceRuleSelect.appendChild(option);
            });
        } catch (_) {
            workspaceRuleSelect.innerHTML = '<option value="">Could not load saved rules</option>';
        }
    }

    populateWorkspaceRules();

    workspaceGenerateBtn?.addEventListener('click', async () => {
        const ruleId = workspaceRuleSelect?.value;
        if (!ruleId) {
            showToast('Select a saved CDR rule first.', 'warning');
            return;
        }
        const uploadedFiles = (window.__cdrFiles || []).map(file => file.name);
        if (!uploadedFiles.length) {
            showToast('Upload source workbooks in CDR Workspace first.', 'warning');
            return;
        }
        workspaceGenerateBtn.disabled = true;
        if (workspaceRunStatus) workspaceRunStatus.textContent = 'Generating...';
        try {
            const response = await fetch('/reports-engine/cdr/generate', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ rule_id: ruleId, source_files: uploadedFiles }),
            });
            const data = await response.json();
            if (!data.success) throw new Error(data.error || 'Generation failed.');
            if (workspaceRunStatus) workspaceRunStatus.textContent = data.message || 'Excel output generated.';
            if (workspaceDownloadBtn) {
                workspaceDownloadBtn.dataset.file = data.filename;
                workspaceDownloadBtn.classList.remove('d-none');
            }
            showToast('Excel output generated.', 'success');
        } catch (error) {
            if (workspaceRunStatus) workspaceRunStatus.textContent = error.message || 'Generation failed.';
            showToast(error.message || 'Generation failed.', 'danger');
        } finally {
            workspaceGenerateBtn.disabled = false;
        }
    });

    workspaceDownloadBtn?.addEventListener('click', () => {
        const file = workspaceDownloadBtn.dataset.file;
        if (file) window.location.href = `/reports-engine/cdr/download/${encodeURIComponent(file)}`;
    });
})();