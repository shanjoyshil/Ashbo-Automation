// View Switcher (Source Files vs Modules)
    function switchView(viewName) {
        const viewSourceFiles = document.getElementById('viewSourceFiles');
        const viewModules = document.getElementById('viewModules');
        const tabSourceFilesBtn = document.getElementById('tabSourceFilesBtn');
        const tabModulesBtn = document.getElementById('tabModulesBtn');

        if (viewName === 'source-files') {
            if (viewSourceFiles) viewSourceFiles.style.display = 'block';
            if (viewModules) viewModules.style.display = 'none';
            if (tabSourceFilesBtn) tabSourceFilesBtn.classList.add('active');
            if (tabModulesBtn) tabModulesBtn.classList.remove('active');
        } else {
            if (viewSourceFiles) viewSourceFiles.style.display = 'none';
            if (viewModules) viewModules.style.display = 'block';
            if (tabSourceFilesBtn) tabSourceFilesBtn.classList.remove('active');
            if (tabModulesBtn) tabModulesBtn.classList.add('active');
        }
    }

    // Direct slot upload trigger
    function triggerDirectUpload(slotKey, mode) {
        document.getElementById('directSlotKeyInput').value = slotKey;
        document.getElementById('directSlotModeInput').value = mode || 'append';
        const input = document.getElementById('directSlotFileInput');
        input.value = '';
        input.click();
    }

    // Direct Report upload trigger
    function triggerReportUpload(slotKey, reportTitle) {
        if (!slotKey) {
            openUploadByReportModal();
            return;
        }
        triggerDirectUpload(slotKey, 'append');
    }

    // Open Upload by Report Name Modal
    function openUploadByReportModal(preselectSlot) {
        const sel = document.getElementById('uploadModalReportSelect');
        if (sel && preselectSlot) {
            sel.value = preselectSlot;
        }
        const modalEl = document.getElementById('uploadByReportModal');
        if (modalEl) {
            const modal = bootstrap.Modal.getOrCreateInstance(modalEl);
            modal.show();
        }
    }

    // Modules search and filter logic
    document.addEventListener('DOMContentLoaded', () => {
        const searchInput = document.getElementById('reportSearchInput');
        const searchClearBtn = document.getElementById('searchClearBtn');
        const categoryChips = document.querySelectorAll('.category-chip');
        const moduleCards = document.querySelectorAll('.report-card');
        let selectedCategory = 'All';

        function filterModules() {
            if (!searchInput) return;
            const query = (searchInput.value || '').trim().toLowerCase();

            if (searchClearBtn) {
                searchClearBtn.style.display = query.length > 0 ? 'block' : 'none';
            }

            moduleCards.forEach(card => {
                const title = card.getAttribute('data-title') || '';
                const desc = card.getAttribute('data-desc') || '';
                const tags = card.getAttribute('data-tags') || '';
                const category = card.getAttribute('data-category') || '';

                const matchesCategory = (selectedCategory === 'All') || (category === selectedCategory);
                const matchesQuery = query === '' || 
                                    title.includes(query) || 
                                    desc.includes(query) || 
                                    tags.includes(query);

                card.style.display = (matchesCategory && matchesQuery) ? 'flex' : 'none';
            });
        }

        if (searchInput) {
            searchInput.addEventListener('input', filterModules);
        }

        if (searchClearBtn) {
            searchClearBtn.addEventListener('click', () => {
                searchInput.value = '';
                filterModules();
            });
        }

        categoryChips.forEach(chip => {
            chip.addEventListener('click', () => {
                categoryChips.forEach(c => c.classList.remove('active'));
                chip.classList.add('active');
                selectedCategory = chip.getAttribute('data-category');
                filterModules();
            });
        });

        // Universal download spinner & multi-click lock for dashboard modules
        document.querySelectorAll('a.btn-launch-module[href*="generate"]').forEach(btn => {
            btn.addEventListener('click', function(e) {
                const origHtml = this.innerHTML;
                this.style.pointerEvents = 'none';
                this.innerHTML = '<i class="fa-solid fa-spinner fa-spin me-1"></i> Generating...';
                this.classList.add('opacity-75');
                setTimeout(() => {
                    this.innerHTML = origHtml;
                    this.style.pointerEvents = 'auto';
                    this.classList.remove('opacity-75');
                }, 4000);
            });
        });
    });

    // Global Download Manager State
    let currentDownloadRuleId = '';
    let currentDownloadTimer = null;
    let dlStartTime = 0;
    let currentModalColumns = [];
    let currentRuleSelectedColumns = [];

    // Part-by-Part Chunking Handlers
    function toggleChunkingControls() {
        const isChecked = document.getElementById('toggleChunkingSwitch').checked;
        document.getElementById('chunkingControlsArea').style.display = isChecked ? 'block' : 'none';
    }

    function setChunkSize(val) {
        document.getElementById('chunkSizeInput').value = val;
        document.querySelectorAll('.chunk-pill').forEach(pill => {
            if (parseInt(pill.textContent.replace(/,/g, '')) === val) {
                pill.classList.remove('bg-secondary-subtle', 'text-secondary');
                pill.classList.add('bg-primary-subtle', 'text-primary');
            } else {
                pill.classList.add('bg-secondary-subtle', 'text-secondary');
                pill.classList.remove('bg-primary-subtle', 'text-primary');
            }
        });
    }

    // Custom Template & Matching / VLOOKUP Handlers
    function toggleTemplateMatchControls() {
        const isChecked = document.getElementById('toggleTemplateMatchSwitch').checked;
        document.getElementById('templateMatchArea').style.display = isChecked ? 'block' : 'none';
        if (isChecked) {
            onTplModeChanged();
        }
    }

    function onTplModeChanged() {
        const isVlookup = document.getElementById('tplModeVlookup').checked;
        const vSection = document.getElementById('vlookupColumnsSection');
        if (vSection) {
            vSection.style.display = isVlookup ? 'block' : 'none';
        }
    }

    let inspectedTemplateColumns = [];
    function onTemplateFileSelected(inputEl) {
        const file = inputEl.files[0];
        if (!file) return;

        const fd = new FormData();
        fd.append('template_file', file);

        const statusBadge = document.getElementById('templateFileStatusBadge');
        statusBadge.innerHTML = '<span class="spinner-border spinner-border-sm me-1 text-primary"></span> Reading template schema...';
        document.getElementById('templateInspectInfoCard').style.display = 'block';

        fetch('/reports-engine/api/template-inspect', {
            method: 'POST',
            body: fd
        })
        .then(r => r.json())
        .then(data => {
            if (data.success && data.columns && data.columns.length > 0) {
                inspectedTemplateColumns = data.columns;
                statusBadge.innerHTML = `<i class="fa-solid fa-circle-check text-success me-1"></i> Schema Detected: <strong>${escapeHtmlSafe(data.filename)}</strong>`;
                document.getElementById('templateRowsBadge').textContent = `${data.columns.length} columns found`;

                // Populate template key dropdown
                const tplKeySel = document.getElementById('dlTemplateKeySelect');
                tplKeySel.innerHTML = data.columns.map(c => `
                    <option value="${escapeHtmlSafe(c)}" ${c === data.detected_key ? 'selected' : ''}>${escapeHtmlSafe(c)}</option>
                `).join('');

                // Populate report key dropdown from currentModalColumns
                populateReportKeyDropdown(data.detected_key);

                // Populate VLOOKUP merge columns
                populateVlookupMergeCols();
            } else {
                statusBadge.innerHTML = `<span class="text-danger"><i class="fa-solid fa-triangle-exclamation me-1"></i> ${escapeHtmlSafe(data.error || 'Failed to parse file schema')}</span>`;
            }
        })
        .catch(err => {
            statusBadge.innerHTML = `<span class="text-danger"><i class="fa-solid fa-triangle-exclamation me-1"></i> ${escapeHtmlSafe(err.message)}</span>`;
        });
    }

    function populateReportKeyDropdown(preferredKey) {
        const repKeySel = document.getElementById('dlReportKeySelect');
        if (!repKeySel) return;
        const cols = currentModalColumns || [];
        let bestMatch = preferredKey;
        if (!cols.includes(bestMatch)) {
            bestMatch = cols.find(c => anyKeyMatch(c)) || (cols.length > 0 ? cols[0] : '');
        }
        repKeySel.innerHTML = cols.map(c => `
            <option value="${escapeHtmlSafe(c)}" ${c === bestMatch ? 'selected' : ''}>${escapeHtmlSafe(c)}</option>
        `).join('');
    }

    function anyKeyMatch(colName) {
        const up = String(colName || '').toUpperCase();
        return up.includes('MSISDN') || up.includes('MOBILE') || up.includes('ACCOUNT') || up.includes('PHONE');
    }

    function populateVlookupMergeCols() {
        const cont = document.getElementById('dlVlookupColsContainer');
        if (!cont) return;
        const cols = currentModalColumns || [];
        cont.innerHTML = cols.map(c => `
            <div class="form-check form-check-inline m-0 py-0 px-2 bg-white border rounded small">
                <input class="form-check-input dl-vlookup-cb" type="checkbox" id="vcol_${escapeHtmlSafe(c)}" value="${escapeHtmlSafe(c)}" checked>
                <label class="form-check-label text-dark" for="vcol_${escapeHtmlSafe(c)}" style="font-size: 0.72rem; cursor: pointer;">
                    ${escapeHtmlSafe(c)}
                </label>
            </div>
        `).join('');
    }

    function selectAllVlookupCols(select) {
        document.querySelectorAll('.dl-vlookup-cb').forEach(cb => cb.checked = select);
    }

    // Ad-Hoc Filter Conditions Handlers
    let adhocFiltersCount = 0;
    function toggleAdhocFilterControls() {
        const isChecked = document.getElementById('toggleAdhocFilterSwitch').checked;
        document.getElementById('adhocFilterArea').style.display = isChecked ? 'block' : 'none';
        if (isChecked && document.querySelectorAll('.adhoc-filter-row').length === 0) {
            addAdhocFilterRow();
        }
    }

    function addAdhocFilterRow(colName = '', opVal = 'equals', filterVal = '') {
        const cols = currentModalColumns || [];
        const rowId = 'adhoc_' + Date.now() + '_' + Math.floor(Math.random() * 1000);
        const rowHtml = `
            <div class="adhoc-filter-row row g-1 align-items-center bg-white p-2 border rounded" id="${rowId}">
                <div class="col-md-4">
                    <select class="form-select form-select-sm adhoc-col-sel">
                        ${cols.map(c => `<option value="${escapeHtmlSafe(c)}" ${c === colName ? 'selected' : ''}>${escapeHtmlSafe(c)}</option>`).join('')}
                    </select>
                </div>
                <div class="col-md-3">
                    <select class="form-select form-select-sm adhoc-op-sel">
                        <option value="equals" ${opVal === 'equals' ? 'selected' : ''}>Equals (=)</option>
                        <option value="not_equals" ${opVal === 'not_equals' ? 'selected' : ''}>Not Equals (≠)</option>
                        <option value="contains" ${opVal === 'contains' ? 'selected' : ''}>Contains</option>
                        <option value="not_contains" ${opVal === 'not_contains' ? 'selected' : ''}>Does Not Contain</option>
                        <option value="greater_than" ${opVal === 'greater_than' ? 'selected' : ''}>Greater Than (&gt;)</option>
                        <option value="less_than" ${opVal === 'less_than' ? 'selected' : ''}>Less Than (&lt;)</option>
                        <option value="is_null" ${opVal === 'is_null' ? 'selected' : ''}>Is Empty / Null</option>
                        <option value="is_not_null" ${opVal === 'is_not_null' ? 'selected' : ''}>Is Not Empty</option>
                        <option value="in_list" ${opVal === 'in_list' ? 'selected' : ''}>In List (comma separated)</option>
                    </select>
                </div>
                <div class="col-md-4">
                    <input type="text" class="form-control form-control-sm adhoc-val-inp" placeholder="Value..." value="${escapeHtmlSafe(filterVal)}">
                </div>
                <div class="col-md-1 text-end">
                    <button type="button" class="btn btn-outline-danger btn-sm p-0 px-2" onclick="removeAdhocFilterRow('${rowId}')" title="Remove condition">
                        <i class="fa-solid fa-xmark"></i>
                    </button>
                </div>
            </div>
        `;
        document.getElementById('adhocRowsContainer').insertAdjacentHTML('beforeend', rowHtml);
        updateAdhocSummary();
    }

    function removeAdhocFilterRow(rowId) {
        const el = document.getElementById(rowId);
        if (el) el.remove();
        updateAdhocSummary();
    }

    function updateAdhocSummary() {
        const count = document.querySelectorAll('.adhoc-filter-row').length;
        const badge = document.getElementById('adhocFilterSummaryBadge');
        if (badge) badge.textContent = `${count} condition${count === 1 ? '' : 's'} configured`;
    }

    function collectAdhocFilters() {
        const rows = document.querySelectorAll('.adhoc-filter-row');
        const filters = [];
        rows.forEach(r => {
            const col = r.querySelector('.adhoc-col-sel')?.value;
            const op = r.querySelector('.adhoc-op-sel')?.value;
            const val = r.querySelector('.adhoc-val-inp')?.value || '';
            if (col && op) {
                filters.push({ column: col, operator: op, value: val, conjunction: 'AND' });
            }
        });
        return filters;
    }

    // 1-Click Rule Duplication Handler
    async function duplicateReportRule(ruleId) {
        if (!ruleId) return;
        if (!(await showConfirmModal('Do you want to duplicate this report rule?', { title: 'Duplicate Rule', confirmText: 'Duplicate', variant: 'primary' }))) return;
        fetch(`/reports-engine/rules/duplicate/${encodeURIComponent(ruleId)}`, {
            method: 'POST',
            headers: { 'X-Requested-With': 'XMLHttpRequest' }
        })
        .then(r => r.json())
        .then(data => {
            if (data.success) {
                showToast(`Report rule cloned successfully as "${data.rule.title}"!`);
                window.location.reload();
            } else {
                showToast('Failed to duplicate rule: ' + (data.error || 'Unknown error'));
            }
        })
        .catch(err => showToast('Request failed: ' + err.message));
    }

    // Specific Column Selection Handlers
    function toggleColSelectionMode() {
        const isSelect = document.getElementById('colModeSelect').checked;
        document.getElementById('colSelectionArea').style.display = isSelect ? 'block' : 'none';
        if (isSelect) {
            updateColSelectedCounter();
        }
    }

    function renderColumnChecklist(columns, selectedList) {
        const container = document.getElementById('dlColumnChecklist');
        if (!columns || columns.length === 0) {
            container.innerHTML = '<span class="text-muted small">No columns found. Ensure source file is uploaded.</span>';
            return;
        }

        const selSet = new Set(selectedList && selectedList.length > 0 ? selectedList : columns);
        container.innerHTML = columns.map(c => `
            <div class="col-check-item form-check form-check-inline m-0 py-1 px-2 border rounded bg-light" data-col="${escapeHtmlSafe(c).toLowerCase()}" style="font-size: 0.76rem;">
                <input class="form-check-input dl-col-cb" type="checkbox" id="dl_col_${escapeHtmlSafe(c)}" value="${escapeHtmlSafe(c)}" ${selSet.has(c) ? 'checked' : ''} onchange="updateColSelectedCounter()">
                <label class="form-check-label text-dark fw-semibold ms-1" for="dl_col_${escapeHtmlSafe(c)}" style="cursor: pointer;">
                    ${escapeHtmlSafe(c)}
                </label>
            </div>
        `).join('');

        updateColSelectedCounter();
    }

    function filterColumnChecklist() {
        const query = (document.getElementById('colSearchInput').value || '').trim().toLowerCase();
        document.querySelectorAll('#dlColumnChecklist .col-check-item').forEach(el => {
            const col = el.getAttribute('data-col') || '';
            el.style.display = (!query || col.includes(query)) ? 'inline-block' : 'none';
        });
    }

    function selectAllColumns(select) {
        document.querySelectorAll('#dlColumnChecklist .dl-col-cb').forEach(cb => {
            const parent = cb.closest('.col-check-item');
            if (parent && parent.style.display !== 'none') {
                cb.checked = select;
            }
        });
        updateColSelectedCounter();
    }

    function updateColSelectedCounter() {
        const total = document.querySelectorAll('#dlColumnChecklist .dl-col-cb').length;
        const selected = document.querySelectorAll('#dlColumnChecklist .dl-col-cb:checked').length;
        const badge = document.getElementById('colSelectedCounterBadge');
        if (badge) badge.textContent = `${selected} / ${total} Selected`;
    }

    // Dynamic Custom Columns Handlers
    let customColRowCounter = 0;
    function addCustomColumnRow(name = '', val = '') {
        customColRowCounter++;
        const rowId = `custom_col_row_${customColRowCounter}`;
        const container = document.getElementById('customColumnsContainer');
        if (!container) return;
        const html = `
            <div id="${rowId}" class="custom-col-row d-flex align-items-center gap-2 p-2 bg-white rounded border">
                <div class="flex-grow-1">
                    <input type="text" class="form-control form-control-sm custom-col-name font-monospace" placeholder="Column Name (e.g. REMARKS)" value="${escapeHtmlSafe(name)}">
                </div>
                <div class="flex-grow-1">
                    <input type="text" class="form-control form-control-sm custom-col-val" placeholder="Value for all rows (e.g. Verified)" value="${escapeHtmlSafe(val)}">
                </div>
                <div>
                    <button type="button" class="btn btn-outline-danger btn-sm py-1 px-2" onclick="removeCustomColumnRow('${rowId}')" title="Remove column">
                        <i class="fa-solid fa-trash"></i>
                    </button>
                </div>
            </div>
        `;
        container.insertAdjacentHTML('beforeend', html);
    }

    function removeCustomColumnRow(rowId) {
        const el = document.getElementById(rowId);
        if (el) el.remove();
    }

    function collectCustomColumns() {
        const rows = document.querySelectorAll('#customColumnsContainer .custom-col-row');
        const cols = [];
        rows.forEach(r => {
            const name = (r.querySelector('.custom-col-name')?.value || '').trim();
            const val = (r.querySelector('.custom-col-val')?.value || '').trim();
            if (name) {
                cols.push({ name: name, value: val });
            }
        });
        return cols;
    }

    // MSISDN 880 Prefix Sync
    function sync880Switches(source) {
        const mainSw = document.getElementById('toggleFormat880MainSwitch');
        const advSw = document.getElementById('toggleFormat880AdvSwitch');
        if (source === 'main' && advSw && mainSw) {
            advSw.checked = mainSw.checked;
        } else if (source === 'adv' && mainSw && advSw) {
            mainSw.checked = advSw.checked;
        }
    }

    // Advanced Settings Modal & Persistence Handlers
    function openAdvancedSettingsModal() {
        const dlModalEl = document.getElementById('reportDownloadModal');
        const dlModal = bootstrap.Modal.getInstance(dlModalEl);
        if (dlModal) dlModal.hide();

        const titleText = document.getElementById('dlModalReportTitle')?.textContent || currentDownloadRuleId;
        const advTitleEl = document.getElementById('advSettingsReportTitle');
        if (advTitleEl) advTitleEl.textContent = titleText;

        const advModalEl = document.getElementById('advancedDownloadSettingsModal');
        const advModal = bootstrap.Modal.getOrCreateInstance(advModalEl);
        advModal.show();
    }

    function closeAdvancedSettingsModal() {
        const advModalEl = document.getElementById('advancedDownloadSettingsModal');
        const advModal = bootstrap.Modal.getInstance(advModalEl);
        if (advModal) advModal.hide();

        const dlModalEl = document.getElementById('reportDownloadModal');
        const dlModal = bootstrap.Modal.getOrCreateInstance(dlModalEl);
        dlModal.show();
    }

    function saveAndApplyAdvancedSettings() {
        if (!currentDownloadRuleId) return;

        const isChunking = document.getElementById('toggleChunkingSwitch').checked;
        const chunkSize = parseInt(document.getElementById('chunkSizeInput').value) || 1000;

        const isTemplateMatch = document.getElementById('toggleTemplateMatchSwitch').checked;
        const templateMode = document.querySelector('input[name="tplModeRadio"]:checked')?.value || 'filter_only';
        const templateKey = document.getElementById('dlTemplateKeySelect')?.value || '';
        const reportKey = document.getElementById('dlReportKeySelect')?.value || '';
        const pastedMsisdns = (document.getElementById('dlPastedMsisdns')?.value || '').trim();

        const isSpecificCols = document.getElementById('colModeSelect').checked;
        const selectedCols = isSpecificCols
            ? Array.from(document.querySelectorAll('#dlColumnChecklist .dl-col-cb:checked')).map(cb => cb.value)
            : [];

        const isAdhoc = document.getElementById('toggleAdhocFilterSwitch').checked;
        const adhocFilters = isAdhoc ? collectAdhocFilters() : [];

        const customColumns = collectCustomColumns();
        const isFormat880 = document.getElementById('toggleFormat880AdvSwitch')?.checked || document.getElementById('toggleFormat880MainSwitch')?.checked || false;

        const isDbConnected = document.getElementById('toggleDatabaseConnectSwitch')?.checked || document.getElementById('modalQuickConnectDbSwitch')?.checked || false;
        const dbFilterMode = document.querySelector('input[name="dbFilterModeRadio"]:checked')?.value || 'all';

        const config = {
            chunking_enabled: isChunking,
            chunk_size: chunkSize,
            template_matching_enabled: isTemplateMatch,
            template_mode: templateMode,
            template_key: templateKey,
            report_key: reportKey,
            pasted_msisdns: pastedMsisdns,
            col_mode: isSpecificCols ? 'select' : 'all',
            selected_columns: selectedCols,
            custom_columns: customColumns,
            format_msisdn_880: isFormat880,
            connect_database: isDbConnected,
            database_filter_mode: dbFilterMode,
            adhoc_filters_enabled: isAdhoc,
            adhoc_filters: adhocFilters,
            saved_at: new Date().toISOString(),
        };

        try {
            localStorage.setItem('saved_report_config_' + currentDownloadRuleId, JSON.stringify(config));
        } catch(e) {
            console.warn('LocalStorage save error:', e);
        }

        renderActiveConfigSummary(config);
        closeAdvancedSettingsModal();
    }

    function resetAdvancedSettings() {
        if (!currentDownloadRuleId) return;
        try {
            localStorage.removeItem('saved_report_config_' + currentDownloadRuleId);
        } catch(e) {}

        document.getElementById('toggleChunkingSwitch').checked = false;
        document.getElementById('chunkingControlsArea').style.display = 'none';
        document.getElementById('chunkSizeInput').value = '1000';

        document.getElementById('toggleTemplateMatchSwitch').checked = false;
        document.getElementById('templateMatchArea').style.display = 'none';
        document.getElementById('dlPastedMsisdns').value = '';

        document.getElementById('colModeAll').checked = true;
        document.getElementById('colSelectionArea').style.display = 'none';
        selectAllColumns(true);

        const custColContainer = document.getElementById('customColumnsContainer');
        if (custColContainer) custColContainer.innerHTML = '';

        if (document.getElementById('toggleFormat880MainSwitch')) document.getElementById('toggleFormat880MainSwitch').checked = false;
        if (document.getElementById('toggleFormat880AdvSwitch')) document.getElementById('toggleFormat880AdvSwitch').checked = false;

        if (document.getElementById('toggleDatabaseConnectSwitch')) document.getElementById('toggleDatabaseConnectSwitch').checked = false;
        if (document.getElementById('modalQuickConnectDbSwitch')) document.getElementById('modalQuickConnectDbSwitch').checked = false;
        if (document.getElementById('databaseConnectArea')) document.getElementById('databaseConnectArea').style.display = 'none';

        document.getElementById('toggleAdhocFilterSwitch').checked = false;
        document.getElementById('adhocFilterArea').style.display = 'none';
        document.getElementById('adhocRowsContainer').innerHTML = '';
        updateAdhocSummary();

        renderActiveConfigSummary(null);
        showToast('Settings reset to default.');
    }

    function loadAndApplySavedSettings(ruleId) {
        let config = null;
        try {
            const raw = localStorage.getItem('saved_report_config_' + ruleId);
            if (raw) config = JSON.parse(raw);
        } catch(e) {
            config = null;
        }

        if (!config) {
            renderActiveConfigSummary(null);
            return;
        }

        // Apply chunking
        if (config.chunking_enabled) {
            document.getElementById('toggleChunkingSwitch').checked = true;
            document.getElementById('chunkingControlsArea').style.display = 'block';
            document.getElementById('chunkSizeInput').value = config.chunk_size || 1000;
        } else {
            document.getElementById('toggleChunkingSwitch').checked = false;
            document.getElementById('chunkingControlsArea').style.display = 'none';
        }

        // Apply template matching
        if (config.template_matching_enabled) {
            document.getElementById('toggleTemplateMatchSwitch').checked = true;
            document.getElementById('templateMatchArea').style.display = 'block';
            if (config.template_mode === 'vlookup_merge') {
                document.getElementById('tplModeVlookup').checked = true;
            } else {
                document.getElementById('tplModeFilter').checked = true;
            }
            if (config.pasted_msisdns) {
                document.getElementById('dlPastedMsisdns').value = config.pasted_msisdns;
            }
        }

        // Apply column mode & selected columns
        if (config.col_mode === 'select') {
            document.getElementById('colModeSelect').checked = true;
            document.getElementById('colSelectionArea').style.display = 'block';
            if (config.selected_columns && config.selected_columns.length > 0) {
                const selSet = new Set(config.selected_columns);
                document.querySelectorAll('#dlColumnChecklist .dl-col-cb').forEach(cb => {
                    cb.checked = selSet.has(cb.value);
                });
                updateColSelectedCounter();
            }
        } else {
            document.getElementById('colModeAll').checked = true;
            document.getElementById('colSelectionArea').style.display = 'none';
        }

        // Apply custom added columns
        const custColContainer = document.getElementById('customColumnsContainer');
        if (custColContainer) custColContainer.innerHTML = '';
        if (config.custom_columns && Array.isArray(config.custom_columns)) {
            config.custom_columns.forEach(c => {
                if (c && c.name) addCustomColumnRow(c.name, c.value || '');
            });
        }

        // Apply 880 prefix setting
        if (config.format_msisdn_880 !== undefined) {
            const f880 = Boolean(config.format_msisdn_880);
            if (document.getElementById('toggleFormat880MainSwitch')) document.getElementById('toggleFormat880MainSwitch').checked = f880;
            if (document.getElementById('toggleFormat880AdvSwitch')) document.getElementById('toggleFormat880AdvSwitch').checked = f880;
        }

        // Apply Central Database connection setting
        if (config.connect_database !== undefined) {
            const isDb = Boolean(config.connect_database);
            if (document.getElementById('toggleDatabaseConnectSwitch')) document.getElementById('toggleDatabaseConnectSwitch').checked = isDb;
            if (document.getElementById('modalQuickConnectDbSwitch')) document.getElementById('modalQuickConnectDbSwitch').checked = isDb;
            if (document.getElementById('databaseConnectArea')) document.getElementById('databaseConnectArea').style.display = isDb ? 'block' : 'none';
            if (config.database_filter_mode) {
                const r = document.querySelector(`input[name="dbFilterModeRadio"][value="${config.database_filter_mode}"]`);
                if (r) r.checked = true;
            }
        }

        // Apply ad-hoc filters
        if (config.adhoc_filters_enabled && config.adhoc_filters && config.adhoc_filters.length > 0) {
            document.getElementById('toggleAdhocFilterSwitch').checked = true;
            document.getElementById('adhocFilterArea').style.display = 'block';
            document.getElementById('adhocRowsContainer').innerHTML = '';
            config.adhoc_filters.forEach(f => {
                addAdhocFilterRow(f.column, f.operator, f.value);
            });
            updateAdhocSummary();
        }

        renderActiveConfigSummary(config);
    }

    function renderActiveConfigSummary(config) {
        const badge = document.getElementById('savedSettingsIndicatorBadge');
        const container = document.getElementById('activeConfigSummaryPills');
        if (!badge || !container) return;

        const pills = [];

        if (config) {
            if (config.chunking_enabled) {
                pills.push(`<span class="badge bg-primary-subtle text-primary border border-primary-subtle"><i class="fa-solid fa-layer-group me-1"></i> Split: ${Number(config.chunk_size).toLocaleString()} rows</span>`);
            }
            if (config.template_matching_enabled) {
                const modeLabel = config.template_mode === 'vlookup_merge' ? 'VLOOKUP Merge' : 'Filter by Keys';
                pills.push(`<span class="badge bg-success-subtle text-success border border-success-subtle"><i class="fa-solid fa-file-excel me-1"></i> ${modeLabel}</span>`);
            }
            if (config.col_mode === 'select' && config.selected_columns && config.selected_columns.length > 0) {
                pills.push(`<span class="badge bg-info-subtle text-info border border-info-subtle"><i class="fa-solid fa-table-columns me-1"></i> ${config.selected_columns.length} Columns</span>`);
            }
            if (config.custom_columns && config.custom_columns.length > 0) {
                pills.push(`<span class="badge bg-success-subtle text-success border border-success-subtle"><i class="fa-solid fa-plus-circle me-1"></i> ${config.custom_columns.length} Custom Col${config.custom_columns.length === 1 ? '' : 's'}</span>`);
            }
            if (config.format_msisdn_880) {
                pills.push(`<span class="badge bg-primary-subtle text-primary border border-primary-subtle"><i class="fa-solid fa-phone me-1"></i> +880 Prefix</span>`);
            }
            if (config.connect_database) {
                pills.push(`<span class="badge bg-info-subtle text-info border border-info-subtle"><i class="fa-solid fa-database me-1"></i> Central Database Linked</span>`);
            }
            if (config.adhoc_filters_enabled && config.adhoc_filters && config.adhoc_filters.length > 0) {
                pills.push(`<span class="badge bg-warning-subtle text-warning border border-warning-subtle"><i class="fa-solid fa-filter me-1"></i> ${config.adhoc_filters.length} Filter${config.adhoc_filters.length === 1 ? '' : 's'}</span>`);
            }
        }

        if (pills.length > 0) {
            badge.style.display = 'inline-block';
            container.innerHTML = pills.join(' ');
            container.style.display = 'flex';
        } else {
            badge.style.display = 'none';
            container.innerHTML = '';
            container.style.display = 'none';
        }
    }

    function toggleDatabaseConnectControls() {
        const isChecked = document.getElementById('toggleDatabaseConnectSwitch').checked;
        document.getElementById('databaseConnectArea').style.display = isChecked ? 'block' : 'none';
        const quickSwitch = document.getElementById('modalQuickConnectDbSwitch');
        if (quickSwitch) quickSwitch.checked = isChecked;
    }

    function syncDbConnectSwitch(checked) {
        const advSwitch = document.getElementById('toggleDatabaseConnectSwitch');
        if (advSwitch) {
            advSwitch.checked = checked;
            document.getElementById('databaseConnectArea').style.display = checked ? 'block' : 'none';
        }
    }

    // Open Download Modal with Reset and Columns Fetch
    function openDownloadModal(ruleId, ruleTitle, slotKey, hasFile) {
        currentDownloadRuleId = ruleId;
        const titleEl = document.getElementById('dlModalReportTitle');
        if (titleEl) titleEl.textContent = ruleTitle || ruleId;
        const slotEl = document.getElementById('dlModalSlotName');
        if (slotEl) {
            const statusHtml = hasFile
                ? '<span class="text-success ms-1">● Ready</span>'
                : `<span class="text-danger ms-1">○ File Missing</span> <button type="button" class="btn btn-outline-primary btn-sm py-0 px-2 ms-2 fw-semibold" style="font-size: 0.72rem;" onclick="triggerReportUpload('${slotKey}', '${escapeHtmlSafe(ruleTitle)}')"><i class="fa-solid fa-cloud-arrow-up me-1"></i> Upload File Now</button>`;
            slotEl.innerHTML = `<i class="fa-solid fa-database me-1"></i>Slot: <strong>${slotKey}</strong> ${statusHtml}`;
        }

        // Reset UI fields
        document.getElementById('dlProgressCard').style.display = 'none';
        document.getElementById('dlResultCard').style.display = 'none';
        document.getElementById('dlPartsListWrap').style.display = 'none';
        document.getElementById('dlPartsItemsContainer').innerHTML = '';

        // Reset Chunking
        document.getElementById('toggleChunkingSwitch').checked = false;
        document.getElementById('chunkingControlsArea').style.display = 'none';
        document.getElementById('chunkSizeInput').value = '1000';

        // Reset Template & Filter
        document.getElementById('toggleTemplateMatchSwitch').checked = false;
        document.getElementById('templateMatchArea').style.display = 'none';
        document.getElementById('templateInspectInfoCard').style.display = 'none';
        const fileInp = document.getElementById('dlTemplateFileInput');
        if (fileInp) fileInp.value = '';
        const txtInp = document.getElementById('dlPastedMsisdns');
        if (txtInp) txtInp.value = '';

        // Reset Adhoc Filter
        document.getElementById('toggleAdhocFilterSwitch').checked = false;
        document.getElementById('adhocFilterArea').style.display = 'none';
        document.getElementById('adhocRowsContainer').innerHTML = '';
        updateAdhocSummary();

        // Reset Columns Mode
        document.getElementById('colModeAll').checked = true;
        document.getElementById('colSelectionArea').style.display = 'none';
        document.getElementById('dlColumnChecklist').innerHTML = '<span class="text-muted small"><span class="spinner-border spinner-border-sm me-1"></span> Loading columns...</span>';

        // Reset or set 880 prefix based on default rule requirement
        const default880 = (ruleId === 'prebar_null_to_ind');
        if (document.getElementById('toggleFormat880MainSwitch')) document.getElementById('toggleFormat880MainSwitch').checked = default880;
        if (document.getElementById('toggleFormat880AdvSwitch')) document.getElementById('toggleFormat880AdvSwitch').checked = default880;

        const btn = document.getElementById('btnExecuteDownload');
        btn.disabled = false;
        btn.innerHTML = '<i class="fa-solid fa-bolt me-1"></i> Start Download';

        // Select default format
        const defaultFmt = (slotKey && slotKey.toLowerCase().includes('dunning')) ? 'csv' : 'xlsx';
        const radioTarget = document.querySelector(`input[name="exportFormatRadio"][value="${defaultFmt}"]`);
        if (radioTarget) {
            radioTarget.checked = true;
            document.querySelectorAll('#formatSelectorGroup .format-choice-card').forEach(el => el.classList.remove('active', 'border-primary', 'bg-primary-subtle'));
            const parentItem = radioTarget.closest('.format-choice-card');
            if (parentItem) parentItem.classList.add('active', 'border-primary', 'bg-primary-subtle');
        }

        // Apply any saved settings for this report
        loadAndApplySavedSettings(ruleId);

        // Fetch Rule Columns
        fetch(`/reports-engine/api/rule-columns/${encodeURIComponent(ruleId)}`)
            .then(r => r.json())
            .then(data => {
                if (data.success && data.columns) {
                    currentModalColumns = data.columns;
                    currentRuleSelectedColumns = data.selected_columns || [];
                    renderColumnChecklist(currentModalColumns, currentRuleSelectedColumns);
                    populateReportKeyDropdown('MSISDN');
                    populateVlookupMergeCols();
                    // Re-apply saved column selections if configured
                    loadAndApplySavedSettings(ruleId);
                } else {
                    document.getElementById('dlColumnChecklist').innerHTML = `<span class="text-muted small">${escapeHtmlSafe(data.error || 'No source file uploaded to discover columns.')}</span>`;
                }
            })
            .catch(err => {
                document.getElementById('dlColumnChecklist').innerHTML = `<span class="text-danger small">Error loading columns: ${escapeHtmlSafe(err.message)}</span>`;
            });

        const modalEl = document.getElementById('reportDownloadModal');
        let modal = bootstrap.Modal.getInstance(modalEl);
        if (!modal) modal = new bootstrap.Modal(modalEl);
        modal.show();
    }

    // Execute Download with FormData
    function executeDownloadFromModal() {
        if (!currentDownloadRuleId) return;
        const format = document.querySelector('input[name="exportFormatRadio"]:checked')?.value || 'csv';
        const isChunking = document.getElementById('toggleChunkingSwitch').checked;
        const chunkSize = isChunking ? (document.getElementById('chunkSizeInput').value || 1000) : null;
        
        // Template Matching & Filter
        const isTemplateMatch = document.getElementById('toggleTemplateMatchSwitch').checked;
        const templateFile = isTemplateMatch ? document.getElementById('dlTemplateFileInput').files[0] : null;
        const pastedMsisdns = isTemplateMatch ? (document.getElementById('dlPastedMsisdns').value || '').trim() : '';
        const templateMode = isTemplateMatch ? (document.querySelector('input[name="tplModeRadio"]:checked')?.value || 'filter_only') : 'filter_only';
        const templateKey = isTemplateMatch ? document.getElementById('dlTemplateKeySelect')?.value : null;
        const reportKey = isTemplateMatch ? document.getElementById('dlReportKeySelect')?.value : null;
        let mergeCols = null;
        if (isTemplateMatch && templateMode === 'vlookup_merge') {
            mergeCols = Array.from(document.querySelectorAll('.dl-vlookup-cb:checked')).map(cb => cb.value);
        }

        // Specific Columns
        const isSpecificCols = document.getElementById('colModeSelect').checked;
        let selectedCols = null;
        if (isSpecificCols) {
            selectedCols = Array.from(document.querySelectorAll('#dlColumnChecklist .dl-col-cb:checked')).map(cb => cb.value);
            if (selectedCols.length === 0) {
                showToast('Please select at least one column, or switch to All Columns.');
                return;
            }
        }

        // Custom Added Columns (e.g. MSISDN + Custom Column & Static Value)
        const customCols = collectCustomColumns();
        if (customCols && customCols.length > 0 && isSpecificCols && selectedCols) {
            customCols.forEach(c => {
                if (!selectedCols.includes(c.name)) {
                    selectedCols.push(c.name);
                }
            });
        }

        // Ad-Hoc Filters
        const isAdhoc = document.getElementById('toggleAdhocFilterSwitch').checked;
        const extraFilters = isAdhoc ? collectAdhocFilters() : [];

        const btn = document.getElementById('btnExecuteDownload');
        const progressCard = document.getElementById('dlProgressCard');
        const resultCard = document.getElementById('dlResultCard');
        const statusText = document.getElementById('dlProgressStatusText');
        const timeBadge = document.getElementById('dlProgressTime');
        const detailText = document.getElementById('dlProgressDetail');
        const partsWrap = document.getElementById('dlPartsListWrap');
        const partsContainer = document.getElementById('dlPartsItemsContainer');

        btn.disabled = true;
        btn.innerHTML = '<span class="spinner-border spinner-border-sm me-1" role="status"></span> Generating...';
        resultCard.style.display = 'none';
        partsWrap.style.display = 'none';
        partsContainer.innerHTML = '';
        progressCard.style.display = 'block';

        dlStartTime = Date.now();
        statusText.innerHTML = '<span class="spinner-border spinner-border-sm text-primary me-2"></span> Reading dataset & applying filters...';
        detailText.textContent = isChunking
            ? `Generating chunked parts (${chunkSize} rows/file) & packaging all-in-one ZIP...`
            : (isTemplateMatch && templateMode === 'vlookup_merge' ? 'Performing Excel VLOOKUP matching on template...' : 'Processing records (datasets up to 10L+ rows are optimized for instant output)...');

        if (currentDownloadTimer) clearInterval(currentDownloadTimer);
        currentDownloadTimer = setInterval(() => {
            const elapsed = ((Date.now() - dlStartTime) / 1000).toFixed(1);
            timeBadge.textContent = `${elapsed}s`;
        }, 100);

        const formData = new FormData();
        formData.append('format', format);
        if (chunkSize) formData.append('chunk_size', chunkSize);
        if (selectedCols) formData.append('selected_columns', JSON.stringify(selectedCols));
        if (customCols && customCols.length > 0) formData.append('custom_columns', JSON.stringify(customCols));
        const isFormat880 = document.getElementById('toggleFormat880MainSwitch')?.checked || document.getElementById('toggleFormat880AdvSwitch')?.checked || false;
        formData.append('format_msisdn_880', isFormat880 ? 'true' : 'false');
        if (templateFile) formData.append('template_file', templateFile);
        if (pastedMsisdns) formData.append('pasted_msisdns', pastedMsisdns);
        if (templateKey) formData.append('template_key', templateKey);
        if (reportKey) formData.append('report_key', reportKey);
        formData.append('template_mode', templateMode);
        if (mergeCols) formData.append('merge_columns', JSON.stringify(mergeCols));
        if (extraFilters && extraFilters.length > 0) formData.append('extra_filters', JSON.stringify(extraFilters));

        const isDbConnected = document.getElementById('toggleDatabaseConnectSwitch')?.checked || document.getElementById('modalQuickConnectDbSwitch')?.checked || false;
        const dbFilterMode = document.querySelector('input[name="dbFilterModeRadio"]:checked')?.value || 'all';
        if (isDbConnected) {
            formData.append('connect_database', 'true');
            formData.append('database_filter_mode', dbFilterMode);
        }

        fetch(`/reports-engine/api/generate/${encodeURIComponent(currentDownloadRuleId)}`, {
            method: 'POST',
            body: formData,
        })
        .then(res => res.json())
        .then(data => {
            clearInterval(currentDownloadTimer);
            const elapsed = ((Date.now() - dlStartTime) / 1000).toFixed(1);
            timeBadge.textContent = `${elapsed}s`;

            if (data.success) {
                progressCard.style.display = 'none';
                resultCard.style.display = 'block';

                btn.disabled = false;
                btn.innerHTML = '<i class="fa-solid fa-rotate-right me-1"></i> Download Again';

                if (data.is_chunked && data.parts && data.parts.length > 0) {
                    document.getElementById('dlResultText').textContent =
                        `Success: Generated ${Number(data.row_count).toLocaleString()} records split into ${data.parts_count} parts in ${data.duration_sec || elapsed}s!`;
                    
                    document.getElementById('dlDirectLinkBtn').href = data.download_url;
                    document.getElementById('dlDirectLinkBtn').innerHTML = '<i class="fa-solid fa-file-zipper me-1"></i> Download All Parts (.zip)';
                    
                    document.getElementById('dlPartsCountBadge').textContent = `${data.parts_count} Files`;
                    partsContainer.innerHTML = data.parts.map(p => `
                        <div class="list-group-item d-flex align-items-center justify-content-between py-2 px-3 border-0 border-bottom">
                            <div>
                                <span class="badge bg-secondary me-2">Part ${p.part}</span>
                                <span class="small fw-semibold text-dark">${escapeHtmlSafe(p.filename)}</span>
                                <span class="text-muted small ms-2">(${Number(p.rows).toLocaleString()} rows &bull; ${p.range})</span>
                            </div>
                            <a href="${p.download_url}" class="btn btn-sm btn-outline-primary py-0 px-2 fw-semibold" style="font-size: 0.75rem;">
                                <i class="fa-solid fa-download me-1"></i> Part ${p.part}
                            </a>
                        </div>
                    `).join('');
                    partsWrap.style.display = 'block';

                    // Auto-trigger download of combined zip
                    window.location.href = data.download_url;
                } else {
                    document.getElementById('dlResultText').textContent =
                        `Success: Generated ${Number(data.row_count).toLocaleString()} records in ${data.duration_sec || elapsed}s!`;
                    document.getElementById('dlDirectLinkBtn').href = data.download_url;
                    document.getElementById('dlDirectLinkBtn').innerHTML = '<i class="fa-solid fa-download me-1"></i> Save File';
                    partsWrap.style.display = 'none';

                    // Automatically trigger file download
                    window.location.href = data.download_url;
                }
            } else {
                progressCard.style.display = 'none';
                btn.disabled = false;
                btn.innerHTML = '<i class="fa-solid fa-bolt me-1"></i> Try Again';
                showToast('Generation failed: ' + (data.error || 'Unknown error'));
            }
        })
        .catch(err => {
            clearInterval(currentDownloadTimer);
            progressCard.style.display = 'none';
            btn.disabled = false;
            btn.innerHTML = '<i class="fa-solid fa-bolt me-1"></i> Try Again';
            showToast('Request failed: ' + err.message);
        });
    }

    // Format selection cards click styling
    document.addEventListener('change', function(e) {
        if (e.target && e.target.name === 'exportFormatRadio') {
            document.querySelectorAll('#formatSelectorGroup .format-choice-card').forEach(el => {
                el.classList.remove('active', 'border-primary', 'bg-primary-subtle');
            });
            const parent = e.target.closest('.format-choice-card');
            if (parent) {
                parent.classList.add('active', 'border-primary', 'bg-primary-subtle');
            }
        }
    });

    // Batch Multi-Select Mode State & Handlers
    let isBatchModeActive = false;
    let selectedBatchRules = new Set();

    function toggleBatchMode() {
        isBatchModeActive = !isBatchModeActive;
        const btn = document.getElementById('btnToggleBatchMode');
        const label = document.getElementById('batchBtnLabel');
        const wraps = document.querySelectorAll('.report-select-wrap');

        if (isBatchModeActive) {
            btn.classList.remove('btn-outline-primary');
            btn.classList.add('btn-primary');
            label.textContent = 'Exit Multi-Select';
            wraps.forEach(w => w.style.display = 'block');
        } else {
            btn.classList.add('btn-outline-primary');
            btn.classList.remove('btn-primary');
            label.textContent = 'Multiple Select';
            wraps.forEach(w => w.style.display = 'none');
            clearBatchSelection();
        }
    }

    function onBatchCheckChanged() {
        selectedBatchRules.clear();
        document.querySelectorAll('.report-batch-checkbox:checked').forEach(cb => {
            const act = cb.getAttribute('data-action');
            if (act) selectedBatchRules.add(act);
        });
        updateBatchBar();
    }

    function updateBatchBar() {
        const bar = document.getElementById('batchActionBar');
        const countBadge = document.getElementById('batchSelectedCountBadge');
        const summary = document.getElementById('batchSelectedSummary');
        const count = selectedBatchRules.size;

        if (count > 0) {
            bar.style.display = 'block';
            countBadge.textContent = `${count} Selected`;
            summary.textContent = `${count} report(s) selected for combined batch download.`;
        } else {
            bar.style.display = 'none';
        }
    }

    function clearBatchSelection() {
        document.querySelectorAll('.report-batch-checkbox').forEach(cb => cb.checked = false);
        selectedBatchRules.clear();
        updateBatchBar();
    }

    function executeBatchDownload() {
        if (selectedBatchRules.size === 0) return;
        const ruleIds = Array.from(selectedBatchRules);
        const format = document.getElementById('batchFormatSelect').value;
        const chunkSize = document.getElementById('batchChunkSelect').value;
        const btn = document.getElementById('btnExecuteBatchDownload');
        const progArea = document.getElementById('batchProgressArea');
        const statusText = document.getElementById('batchStatusText');

        btn.disabled = true;
        btn.innerHTML = '<span class="spinner-border spinner-border-sm me-1"></span> Bundling...';
        progArea.style.display = 'block';
        statusText.textContent = `Generating ${ruleIds.length} reports and bundling into 1 ZIP...`;

        fetch('/reports-engine/api/batch-generate', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                rule_ids: ruleIds,
                format: format,
                chunk_size: chunkSize || null,
            })
        })
        .then(r => r.json())
        .then(data => {
            btn.disabled = false;
            btn.innerHTML = '<i class="fa-solid fa-cloud-arrow-down me-1"></i> Download All (ZIP)';
            progArea.style.display = 'none';

            if (data.success) {
                window.location.href = data.download_url;
                showToast(`Batch Generation Complete! Generated ${data.generated_count} reports in ${data.duration_sec}s.`);
            } else {
                showToast('Batch Generation Error: ' + (data.error || 'Failed to generate batch reports'));
            }
        })
        .catch(err => {
            btn.disabled = false;
            btn.innerHTML = '<i class="fa-solid fa-cloud-arrow-down me-1"></i> Download All (ZIP)';
            progArea.style.display = 'none';
            showToast('Batch request failed: ' + err.message);
        });
    }

    // ========================================================
    // BULK FORMAT HUB (Upload Custom Excel/CSV & Bulk Process)
    // ========================================================
    let bulkUploadedFile = null;
    let bulkDetectedKey = '';
    let bulkDetectedCols = [];

    function openBulkFormatModal() {
        bulkUploadedFile = null;
        bulkDetectedKey = '';
        bulkDetectedCols = [];
        const fileInput = document.getElementById('bulkFormatFileInput');
        if (fileInput) fileInput.value = '';
        const pasteInput = document.getElementById('bulkPastedMsisdns');
        if (pasteInput) pasteInput.value = '';
        
        const inspectCard = document.getElementById('bulkTemplateInspectCard');
        if (inspectCard) inspectCard.style.display = 'none';
        
        const progArea = document.getElementById('bulkProgressArea');
        if (progArea) progArea.style.display = 'none';
        
        const completedArea = document.getElementById('bulkCompletedArea');
        if (completedArea) completedArea.style.display = 'none';

        updateBulkModalSelectedCount();

        const modalEl = document.getElementById('bulkFormatModal');
        if (modalEl) {
            const modal = bootstrap.Modal.getOrCreateInstance(modalEl);
            modal.show();
        }
    }

    function openBulkFormatModalForSelected() {
        openBulkFormatModal();
        if (selectedBatchRules.size > 0) {
            document.querySelectorAll('.bulk-modal-report-cb').forEach(cb => {
                cb.checked = selectedBatchRules.has(cb.value);
            });
            updateBulkModalSelectedCount();
        }
    }

    function bulkModalSelectAll(selectAll) {
        document.querySelectorAll('.bulk-modal-report-cb').forEach(cb => {
            if (cb.getAttribute('data-ready') === 'true') {
                cb.checked = !!selectAll;
            }
        });
        updateBulkModalSelectedCount();
    }

    function updateBulkModalSelectedCount() {
        const checked = document.querySelectorAll('.bulk-modal-report-cb:checked');
        const badge = document.getElementById('bulkModalSelectedCountBadge');
        if (badge) {
            badge.textContent = `${checked.length} Selected`;
        }
    }

    function onBulkPastedMsisdnsChanged() {
        const pasteVal = document.getElementById('bulkPastedMsisdns')?.value.trim();
        const inspectCard = document.getElementById('bulkTemplateInspectCard');
        if (pasteVal && (!bulkUploadedFile || !bulkUploadedFile.name)) {
            const lines = pasteVal.split(/[\r\n,]+/).map(s => s.trim()).filter(Boolean);
            if (inspectCard) inspectCard.style.display = 'block';
            document.getElementById('bulkTemplateFileStatusBadge').innerHTML =
                '<i class="fa-solid fa-circle-check me-1"></i> Quick Paste Numbers Detected';
            document.getElementById('bulkTemplateRowsBadge').textContent = `${lines.length} numbers`;
            document.getElementById('bulkTemplateColsPreview').textContent = 'Mode: Direct MSISDN list filter';
        }
    }

    function onBulkFormatFileSelected(input) {
        if (!input.files || input.files.length === 0) return;
        bulkUploadedFile = input.files[0];

        const formData = new FormData();
        formData.append('file', bulkUploadedFile);

        const inspectCard = document.getElementById('bulkTemplateInspectCard');
        const statusBadge = document.getElementById('bulkTemplateFileStatusBadge');
        const rowsBadge = document.getElementById('bulkTemplateRowsBadge');
        const keySelect = document.getElementById('bulkTemplateKeySelect');
        const previewText = document.getElementById('bulkTemplateColsPreview');

        statusBadge.innerHTML = '<span class="spinner-border spinner-border-sm me-1"></span> Inspecting schema...';
        inspectCard.style.display = 'block';

        fetch('/reports-engine/api/template-inspect', {
            method: 'POST',
            body: formData,
        })
        .then(r => r.json())
        .then(data => {
            if (data.success) {
                statusBadge.innerHTML = '<i class="fa-solid fa-circle-check me-1"></i> File Schema Detected: ' + escapeHtmlSafe(data.filename);
                rowsBadge.textContent = `${Number(data.row_count).toLocaleString()} rows`;
                bulkDetectedKey = data.detected_key || '';
                bulkDetectedCols = data.columns || [];

                keySelect.innerHTML = '<option value="">Auto Detect (' + (bulkDetectedKey || 'MSISDN') + ')</option>';
                bulkDetectedCols.forEach(col => {
                    const opt = document.createElement('option');
                    opt.value = col;
                    opt.textContent = col + (col === bulkDetectedKey ? ' (Recommended Key)' : '');
                    if (col === bulkDetectedKey) opt.selected = true;
                    keySelect.appendChild(opt);
                });

                previewText.textContent = `Columns (${bulkDetectedCols.length}): ${bulkDetectedCols.slice(0, 10).join(', ')}${bulkDetectedCols.length > 10 ? '...' : ''}`;
            } else {
                statusBadge.innerHTML = '<i class="fa-solid fa-triangle-exclamation text-warning me-1"></i> ' + escapeHtmlSafe(data.error || 'Failed to inspect file');
            }
        })
        .catch(err => {
            statusBadge.innerHTML = '<i class="fa-solid fa-triangle-exclamation text-danger me-1"></i> Error: ' + escapeHtmlSafe(err.message);
        });
    }

    function executeBulkFormatDownload() {
        const checkedBoxes = Array.from(document.querySelectorAll('.bulk-modal-report-cb:checked'));
        if (checkedBoxes.length === 0) {
            showToast('Please select at least 1 report to process.');
            return;
        }

        const ruleIds = checkedBoxes.map(cb => cb.value);
        const format = document.getElementById('bulkExportFormatSelect')?.value || 'csv';
        const chunkSize = document.getElementById('bulkChunkSizeSelect')?.value || '';
        const templateMode = document.getElementById('bulkTemplateModeSelect')?.value || 'filter_only';
        const templateKey = document.getElementById('bulkTemplateKeySelect')?.value || bulkDetectedKey || '';
        const pastedMsisdns = document.getElementById('bulkPastedMsisdns')?.value || '';

        const fileInput = document.getElementById('bulkFormatFileInput');
        const file = (fileInput && fileInput.files && fileInput.files[0]) ? fileInput.files[0] : null;

        const btn = document.getElementById('btnExecuteBulkDownload');
        const progArea = document.getElementById('bulkProgressArea');
        const progStatus = document.getElementById('bulkProgressStatus');
        const completedArea = document.getElementById('bulkCompletedArea');
        const listDiv = document.getElementById('bulkCompletedReportList');
        const zipLink = document.getElementById('bulkFinalZipLink');

        btn.disabled = true;
        btn.innerHTML = '<span class="spinner-border spinner-border-sm me-1"></span> Processing...';
        progArea.style.display = 'block';
        completedArea.style.display = 'none';
        progStatus.innerHTML = `<span class="spinner-border spinner-border-sm me-1"></span> Processing ${ruleIds.length} report(s) with bulk format...`;

        const formData = new FormData();
        formData.append('rule_ids', JSON.stringify(ruleIds));
        formData.append('format', format);
        if (chunkSize) formData.append('chunk_size', chunkSize);
        if (templateMode) formData.append('template_mode', templateMode);
        if (templateKey) formData.append('template_key', templateKey);
        if (pastedMsisdns) formData.append('pasted_msisdns', pastedMsisdns);
        if (file) formData.append('bulk_format_file', file);

        fetch('/reports-engine/api/batch-generate', {
            method: 'POST',
            body: formData,
        })
        .then(r => r.json())
        .then(data => {
            btn.disabled = false;
            btn.innerHTML = '<i class="fa-solid fa-bolt me-1"></i> Process &amp; Download (ZIP)';
            progArea.style.display = 'none';

            if (data.success) {
                completedArea.style.display = 'block';
                zipLink.href = data.download_url;
                
                let html = `<div class="mb-2 fw-semibold text-dark">Generated ${data.generated_count} reports in ${data.duration_sec}s:</div>`;
                html += '<ul class="list-unstyled mb-0">';
                (data.reports || []).forEach(rep => {
                    const partsLabel = rep.parts_count > 1 ? ` (${rep.parts_count} parts)` : '';
                    html += `
                        <li class="d-flex align-items-center justify-content-between py-1 border-bottom">
                            <span><i class="fa-solid fa-check text-success me-1"></i> <strong>${escapeHtmlSafe(rep.title || rep.rule_id)}</strong>${partsLabel}</span>
                            <span class="badge bg-secondary-subtle text-secondary">${Number(rep.row_count).toLocaleString()} rows</span>
                        </li>
                    `;
                });
                html += '</ul>';
                listDiv.innerHTML = html;

                // Auto-trigger ZIP download
                window.location.href = data.download_url;
            } else {
                showToast('Bulk Processing Error: ' + (data.error || 'Failed to process bulk reports'));
            }
        })
        .catch(err => {
            btn.disabled = false;
            btn.innerHTML = '<i class="fa-solid fa-bolt me-1"></i> Process &amp; Download (ZIP)';
            progArea.style.display = 'none';
            showToast('Bulk processing failed: ' + err.message);
        });
    }

    // Mail Boxed Table State & Handlers
    let currentMailTableRuleId = '';
    let currentMailTableSlot = '';
    let currentMailTableTitle = '';
    let currentMailTablePayload = null;

    function switchDownloadToMailTable() {
        const dlModalEl = document.getElementById('reportDownloadModal');
        const dlModal = bootstrap.Modal.getInstance(dlModalEl);
        if (dlModal) dlModal.hide();
        const titleText = document.getElementById('dlModalReportTitle')?.textContent || currentDownloadRuleId;
        openMailTableModal(currentDownloadRuleId, titleText, '');
    }

    function openMailTableModal(ruleId, ruleTitle, slotKey) {
        currentMailTableRuleId = ruleId;
        currentMailTableTitle = ruleTitle || ruleId;
        currentMailTableSlot = slotKey || '';
        currentMailTablePayload = null;

        document.getElementById('mailTableModalTitle').textContent = currentMailTableTitle;
        document.getElementById('mailTableSlotMeta').innerHTML = slotKey
            ? `<i class="fa-solid fa-database me-1"></i>Slot: <strong>${escapeHtmlSafe(slotKey)}</strong> &bull; Bordered Box View &amp; Number Mode`
            : 'Bordered Box View &bull; All numbers formatted in Number Mode';
        document.getElementById('mailTableStatsText').textContent = 'Preparing boxed table...';
        document.getElementById('mailTableLoading').style.display = 'block';
        document.getElementById('mailTableAlert').style.display = 'none';
        document.getElementById('mailTableScrollWrap').style.display = 'none';

        const copyBtn = document.getElementById('btnCopyMailTable');
        const dlBtn = document.getElementById('btnDownloadMailExcel');
        copyBtn.disabled = true;
        copyBtn.classList.remove('btn-primary');
        copyBtn.classList.add('btn-success');
        copyBtn.innerHTML = '<i class="fa-regular fa-copy me-1"></i> Copy Table for Mail / Excel';
        dlBtn.disabled = !ruleId;

        const modalEl = document.getElementById('mailTableModal');
        const modal = bootstrap.Modal.getOrCreateInstance(modalEl);
        modal.show();

        fetch(`/reports-engine/api/table/${encodeURIComponent(ruleId)}`)
            .then(res => res.json())
            .then(data => {
                document.getElementById('mailTableLoading').style.display = 'none';
                if (!data.success) {
                    const alertEl = document.getElementById('mailTableAlert');
                    alertEl.className = 'alert alert-warning py-3 mb-0';
                    alertEl.innerHTML = `<i class="fa-solid fa-triangle-exclamation me-2"></i>${escapeHtmlSafe(data.error || 'Could not load report table.')}`;
                    alertEl.style.display = 'block';
                    document.getElementById('mailTableStatsText').textContent = 'Unable to load rows';
                    return;
                }

                currentMailTablePayload = data;
                const total = Number(data.total_rows || 0);
                const returned = Number(data.returned_rows || 0);
                const colCount = (data.columns || []).length;
                const truncNote = data.truncated ? ` (showing first ${returned.toLocaleString()})` : '';
                document.getElementById('mailTableStatsText').innerHTML =
                    `<span class="text-success"><i class="fa-solid fa-circle-check me-1"></i><strong>${total.toLocaleString()}</strong> row${total === 1 ? '' : 's'}${truncNote}</span> &bull; ${colCount} columns &bull; <span class="text-muted">${data.duration_sec}s</span>`;

                if (total === 0) {
                    const alertEl = document.getElementById('mailTableAlert');
                    alertEl.className = 'alert alert-info py-3 mb-0';
                    alertEl.innerHTML = '<i class="fa-solid fa-circle-info me-2"></i>No matching rows found in the current source file for this rule.';
                    alertEl.style.display = 'block';
                    return;
                }

                renderMailBoxTable(data);
                document.getElementById('mailTableScrollWrap').style.display = 'block';
                copyBtn.disabled = false;
            })
            .catch(err => {
                document.getElementById('mailTableLoading').style.display = 'none';
                const alertEl = document.getElementById('mailTableAlert');
                alertEl.className = 'alert alert-danger py-3 mb-0';
                alertEl.textContent = 'Request failed: ' + err.message;
                alertEl.style.display = 'block';
            });
    }

    function escapeHtmlSafe(str) {
        return String(str ?? '')
            .replace(/&/g, '&amp;')
            .replace(/</g, '&lt;')
            .replace(/>/g, '&gt;')
            .replace(/"/g, '&quot;')
            .replace(/'/g, '&#39;');
    }

    function renderMailBoxTable(data) {
        const cols = data.columns || [];
        const rows = data.rows || [];
        const numSet = new Set(data.numeric_columns || []);
        const thead = document.querySelector('#mailBoxTable thead');
        const tbody = document.querySelector('#mailBoxTable tbody');

        const thHtml = cols.map(c =>
            `<th style="border: 1px solid #475569; background: #1F4E79; color: #ffffff; padding: 7px 10px; font-weight: 700; text-align: center; white-space: nowrap; position: sticky; top: 0; z-index: 2;">${escapeHtmlSafe(c)}</th>`
        ).join('');
        thead.innerHTML = `<tr>${thHtml}</tr>`;

        const bodyHtml = rows.map(r => {
            const tds = cols.map(c => {
                const rawVal = r[c] ?? '';
                const isNum = numSet.has(c);
                const align = isNum ? 'right' : 'left';
                const fontExtra = isNum ? 'font-variant-numeric: tabular-nums;' : '';
                return `<td style="border: 1px solid #94a3b8; padding: 5px 9px; text-align: ${align}; white-space: nowrap; ${fontExtra}">${escapeHtmlSafe(rawVal)}</td>`;
            }).join('');
            return `<tr>${tds}</tr>`;
        }).join('');
        tbody.innerHTML = bodyHtml;
    }

    function buildClipboardHtmlAndTsv(data) {
        const cols = data.columns || [];
        const rows = data.rows || [];
        const numSet = new Set(data.numeric_columns || []);

        const thStyle = 'border:1px solid #475569;background-color:#1F4E79;color:#ffffff;font-weight:bold;padding:6px 10px;text-align:center;white-space:nowrap;';
        const thRow = '<tr>' + cols.map(c => `<th style="${thStyle}">${escapeHtmlSafe(c)}</th>`).join('') + '</tr>';

        const trRows = rows.map(r => {
            const tds = cols.map(c => {
                const raw = String(r[c] ?? '');
                const isNum = numSet.has(c) && raw !== '';
                if (isNum) {
                    const numFmt = raw.includes('.') ? 'General' : '0';
                    return `<td style="border:1px solid #64748b;padding:5px 9px;text-align:right;white-space:nowrap;mso-number-format:'${numFmt}';">${escapeHtmlSafe(raw)}</td>`;
                }
                return `<td style="border:1px solid #64748b;padding:5px 9px;text-align:left;">${escapeHtmlSafe(raw)}</td>`;
            }).join('');
            return `<tr>${tds}</tr>`;
        }).join('');

        const htmlTable = `<table cellspacing="0" cellpadding="0" style="border-collapse:collapse;font-family:Calibri,Arial,sans-serif;font-size:9pt;color:#0f172a;"><thead>${thRow}</thead><tbody>${trRows}</tbody></table>`;

        const cleanTsvCell = v => String(v ?? '').replace(/[\t\r\n]+/g, ' ');
        const tsvLines = [
            cols.map(cleanTsvCell).join('\t'),
            ...rows.map(r => cols.map(c => cleanTsvCell(r[c])).join('\t'))
        ];
        return { htmlTable, tsvText: tsvLines.join('\n') };
    }

    async function copyMailTableToClipboard() {
        if (!currentMailTablePayload || !(currentMailTablePayload.rows || []).length) return;
        const btn = document.getElementById('btnCopyMailTable');
        const { htmlTable, tsvText } = buildClipboardHtmlAndTsv(currentMailTablePayload);

        let copied = false;
        try {
            if (navigator.clipboard && window.ClipboardItem) {
                const item = new ClipboardItem({
                    'text/html': new Blob([htmlTable], { type: 'text/html' }),
                    'text/plain': new Blob([tsvText], { type: 'text/plain' }),
                });
                await navigator.clipboard.write([item]);
                copied = true;
            }
        } catch (err) {
            copied = false;
        }

        if (!copied) {
            // Fallback selection copy so boxed HTML table always copies cleanly on HTTP localhost
            const holder = document.createElement('div');
            holder.style.position = 'fixed';
            holder.style.left = '-9999px';
            holder.style.top = '0';
            holder.innerHTML = htmlTable;
            document.body.appendChild(holder);
            const range = document.createRange();
            range.selectNodeContents(holder);
            const sel = window.getSelection();
            sel.removeAllRanges();
            sel.addRange(range);
            try {
                copied = document.execCommand('copy');
            } finally {
                sel.removeAllRanges();
                document.body.removeChild(holder);
            }
        }

        if (copied) {
            const count = (currentMailTablePayload.rows || []).length;
            btn.classList.remove('btn-success');
            btn.classList.add('btn-primary');
            btn.innerHTML = `<i class="fa-solid fa-check me-1"></i> Copied ${count.toLocaleString()} Row${count === 1 ? '' : 's'}! Paste in Mail`;
            setTimeout(() => {
                btn.classList.remove('btn-primary');
                btn.classList.add('btn-success');
                btn.innerHTML = '<i class="fa-regular fa-copy me-1"></i> Copy Table for Mail / Excel';
            }, 3000);
        } else {
            showToast('Clipboard copy was blocked by browser permissions. You can select the table rows and press Ctrl+C.');
        }
    }

    function downloadCurrentMailTableExcel() {
        if (!currentMailTableRuleId) return;
        window.location.href = `/reports-engine/generate/${encodeURIComponent(currentMailTableRuleId)}?format=xlsx`;
    }

    document.addEventListener('DOMContentLoaded', function() {
        // Attach click to dashboard module download buttons
        document.querySelectorAll('.btn-module-download').forEach(btn => {
            btn.addEventListener('click', function(e) {
                e.preventDefault();
                const action = this.getAttribute('data-action');
                const title = this.getAttribute('data-title');
                const slot = this.getAttribute('data-slot') || 'prebar';
                const hasFile = this.getAttribute('data-hasfile') === 'true';
                openDownloadModal(action, title, slot, hasFile);
            });
        });

        // Clean Multi-File Drag & Drop Upload UI
        const dropZone = document.getElementById('bulkDropZone');
        const bulkInput = document.getElementById('bulkFilesInput');
        const dropLabel = document.getElementById('bulkDropLabel');
        const dropSub = document.getElementById('bulkDropSub');

        function updateBulkFilesPreview(files) {
            if (!files || !files.length || !dropLabel) return;
            const names = Array.from(files).map(f => f.name);
            dropLabel.textContent = `${files.length} file${files.length === 1 ? '' : 's'} ready to upload`;
            if (dropSub) dropSub.textContent = names.slice(0, 4).join(', ') + (names.length > 4 ? ` +${names.length - 4} more` : '');
            if (dropZone) {
                dropZone.style.borderColor = '#4f46e5';
                dropZone.style.background = '#eef2ff';
            }
        }

        if (bulkInput) {
            bulkInput.addEventListener('change', function() {
                updateBulkFilesPreview(this.files);
            });
        }
        if (dropZone && bulkInput) {
            ['dragenter', 'dragover'].forEach(ev => {
                dropZone.addEventListener(ev, e => {
                    e.preventDefault();
                    dropZone.style.borderColor = '#4f46e5';
                    dropZone.style.background = '#eef2ff';
                });
            });
            ['dragleave', 'drop'].forEach(ev => {
                dropZone.addEventListener(ev, e => {
                    e.preventDefault();
                    if (ev === 'dragleave' && (!bulkInput.files || !bulkInput.files.length)) {
                        dropZone.style.borderColor = '#cbd5e1';
                        dropZone.style.background = '#f8fafc';
                    }
                });
            });
            dropZone.addEventListener('drop', e => {
                const files = e.dataTransfer?.files;
                if (files && files.length) {
                    bulkInput.files = files;
                    updateBulkFilesPreview(files);
                }
            });
        }

        document.querySelectorAll('#formatSelectorGroup .list-group-item').forEach(item => {
            item.addEventListener('click', function() {
                document.querySelectorAll('#formatSelectorGroup .list-group-item').forEach(el => el.classList.remove('active'));
                this.classList.add('active');
                const radio = this.querySelector('input[type="radio"]');
                if (radio) radio.checked = true;
            });
        });
    });
