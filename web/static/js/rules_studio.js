// Injected rules list from backend

    let activeModalInstance = null;
    let previewModalInstance = null;
    let currentSlotProfileData = null;
    let activeModalFilters = [];
    let activeModalSourceSlots = ['prebar'];
    let activeInspectorSlot = 'all';

    function getActiveModal() {
        const modalEl = document.getElementById('ruleEditorModal');
        if (modalEl && typeof bootstrap !== 'undefined') {
            return bootstrap.Modal.getOrCreateInstance(modalEl);
        }
        return activeModalInstance;
    }

    function getPreviewModal() {
        const modalEl = document.getElementById('rulePreviewModal');
        if (modalEl && typeof bootstrap !== 'undefined') {
            return bootstrap.Modal.getOrCreateInstance(modalEl);
        }
        return previewModalInstance;
    }

    document.addEventListener('DOMContentLoaded', () => {
        activeModalInstance = getActiveModal();
        previewModalInstance = getPreviewModal();

        // Search, Status & Category filtering in Rules Grid
        const searchInput = document.getElementById('rulesSearchInput');
        const chips = document.querySelectorAll('#ruleCategoryChips .cat-chip-btn');
        const statusBtns = document.querySelectorAll('#ruleStatusChips [data-status]');
        let selectedCategory = 'All';
        let selectedStatus = 'all';

        window.filterRulesGrid = function() {
            const query = (searchInput.value || '').trim().toLowerCase();
            const cards = document.querySelectorAll('.rule-card');

            cards.forEach(card => {
                const title = card.getAttribute('data-title') || '';
                const desc = card.getAttribute('data-desc') || '';
                const slot = card.getAttribute('data-slot') || '';
                const cat = card.getAttribute('data-category') || '';
                const isAct = (card.getAttribute('data-active') || 'true') === 'true';

                const matchesCat = (selectedCategory === 'All') || (cat === selectedCategory);
                const matchesStatus = (selectedStatus === 'all') ||
                                      (selectedStatus === 'active' && isAct) ||
                                      (selectedStatus === 'disabled' && !isAct);
                const matchesQuery = !query || title.includes(query) || desc.includes(query) || slot.includes(query);

                card.style.display = (matchesCat && matchesStatus && matchesQuery) ? 'flex' : 'none';
            });
        };

        if (searchInput) searchInput.addEventListener('input', window.filterRulesGrid);

        chips.forEach(chip => {
            chip.addEventListener('click', () => {
                chips.forEach(c => c.classList.remove('active'));
                chip.classList.add('active');
                selectedCategory = chip.getAttribute('data-category');
                window.filterRulesGrid();
            });
        });

        statusBtns.forEach(btn => {
            btn.addEventListener('click', () => {
                statusBtns.forEach(b => b.classList.remove('active'));
                btn.classList.add('active');
                selectedStatus = btn.getAttribute('data-status') || 'all';
                window.filterRulesGrid();
            });
        });

        // Interactive Raw Table Event Delegation (Click any cell or header)
        const rawTable = document.getElementById('rawSourcePreviewTable');
        if (rawTable) {
            rawTable.addEventListener('click', function(e) {
                const td = e.target.closest('td.interactive-cell');
                if (td) {
                    e.stopPropagation();
                    const colName = td.getAttribute('data-col-name');
                    const cellVal = td.getAttribute('data-cell-val');
                    const colType = td.getAttribute('data-col-type');
                    openTableCellFilterMenu(td, colName, cellVal, colType);
                    return;
                }

                const th = e.target.closest('th.interactive-th');
                if (th) {
                    e.stopPropagation();
                    const colName = th.getAttribute('data-col-name');
                    openColumnHeaderFilterMenu(th, colName);
                    return;
                }
            });
        }

        // Close Popovers when clicking outside
        document.addEventListener('click', function(e) {
            const popover = document.getElementById('tableFilterPopover');
            if (popover && popover.style.display !== 'none' && !popover.contains(e.target)) {
                closeTablePopover();
            }
            const slotPop = document.getElementById('addSlotPopover');
            const slotBtn = document.getElementById('btnToggleAddSlot');
            if (slotPop && slotPop.style.display !== 'none') {
                if (!slotPop.contains(e.target) && (!slotBtn || !slotBtn.contains(e.target))) {
                    closeAddSlotPicker();
                }
            }
        });

        // Close Popovers on Escape key
        document.addEventListener('keydown', function(e) {
            if (e.key === 'Escape') {
                closeTablePopover();
                closeAddSlotPicker();
            }
        });

        // Close Popover on scroll inside modal or modal dismissal
        const modalEl = document.getElementById('ruleEditorModal');
        if (modalEl) {
            modalEl.addEventListener('scroll', closeTablePopover, true);
            modalEl.addEventListener('hide.bs.modal', closeTablePopover);
        }

        // Attach smooth download spinner & multi-click lock
        attachDownloadSpinners();

        // Check if user arrived with ?action=new or ?edit=<rule_id>
        const urlParams = new URLSearchParams(window.location.search);
        if (urlParams.get('action') === 'new') {
            openNewRuleModal();
        } else if (urlParams.get('edit') || urlParams.get('rule_id')) {
            const targetRuleId = urlParams.get('edit') || urlParams.get('rule_id');
            openEditRuleModal(targetRuleId);
        }

        // Attach direct click handlers for Edit and Preview buttons
        document.querySelectorAll('.btn-rule-edit').forEach(btn => {
            btn.addEventListener('click', function(e) {
                e.preventDefault();
                const ruleId = this.getAttribute('data-rule-id') || this.dataset.ruleId;
                if (ruleId) openEditRuleModal(ruleId);
            });
        });
        document.querySelectorAll('.btn-rule-test').forEach(btn => {
            btn.addEventListener('click', function(e) {
                e.preventDefault();
                const ruleId = this.getAttribute('data-rule-id') || this.dataset.ruleId;
                if (ruleId) triggerRulePreview(ruleId);
            });
        });

        // Auto-slugify filename prefix when typing title on new rule
        const titleInput = document.getElementById('editRuleTitle');
        if (titleInput) {
            titleInput.addEventListener('input', function() {
                if (!document.getElementById('editRuleId').value) {
                    const slug = this.value.trim().replace(/[^a-zA-Z0-9]+/g, '_').replace(/^_+|_+$/g, '');
                    document.getElementById('editRuleFilenamePrefix').value = slug;
                }
            });
        }
    });

    async function duplicateRule(ruleId) {
        if (!ruleId) return;
        if (!(await showConfirmModal('Duplicate this report rule to create an independent copy?', { title: 'Duplicate Rule', confirmText: 'Duplicate', variant: 'primary' }))) return;
        fetch(`/reports-engine/rules/duplicate/${encodeURIComponent(ruleId)}`, {
            method: 'POST',
            headers: { 'X-Requested-With': 'XMLHttpRequest' }
        })
        .then(r => r.json())
        .then(data => {
            if (data.success) {
                showToast(`Rule duplicated as "${data.rule.title}"!`);
                window.location.reload();
            } else {
                showToast('Failed to duplicate rule: ' + (data.error || 'Unknown error'));
            }
        })
        .catch(err => showToast('Request failed: ' + err.message));
    }

    // Attach smooth download spinner & lock to prevent repeated requests
    function attachDownloadSpinners() {
        document.querySelectorAll('a.btn-rule-download, #previewDownloadBtn').forEach(btn => {
            if (btn.dataset.hasSpinnerAttached) return;
            btn.dataset.hasSpinnerAttached = 'true';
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
    }

    // Quick Add Filter Condition
    function handleQuickOpChange(op) {
        const valInput = document.getElementById('quickFilterVal');
        if (!valInput) return;
        if (op === 'is_null' || op === 'is_not_null') {
            valInput.value = '';
            valInput.disabled = true;
            valInput.placeholder = '(No value needed)';
        } else {
            valInput.disabled = false;
            valInput.placeholder = 'Value...';
        }
    }

    function addQuickFilterCondition() {
        const colSelect = document.getElementById('quickFilterCol');
        const opSelect = document.getElementById('quickFilterOp');
        const valInput = document.getElementById('quickFilterVal');
        const connSelect = document.getElementById('quickFilterConjunction');
        const col = colSelect ? colSelect.value : '';
        const op = opSelect ? opSelect.value : 'equals';
        const val = valInput ? valInput.value : '';
        const conn = connSelect ? connSelect.value : 'AND';

        if (!col) {
            showToast('Please select a column from the dropdown.');
            return;
        }
        if (op !== 'is_null' && op !== 'is_not_null' && val.trim() === '') {
            showToast('Please enter a value for this condition.');
            return;
        }
        const qSlot = document.getElementById('quickFilterSlot');
        const slotScope = (activeModalSourceSlots.length > 1 && qSlot) ? (qSlot.value || '') : '';
        addFilterChip(col, op, val.trim(), conn, slotScope);
        if (valInput) valInput.value = '';
    }

    function isSlotUploaded(slotKey) {
        if (!slotKey) return false;
        if (UPLOADED_SLOT_KEYS.includes(slotKey)) return true;
        if (slotKey === 'prebar' && UPLOADED_SLOT_KEYS.includes('prebar_skytech')) return true;
        if (slotKey === 'prebar_skytech' && UPLOADED_SLOT_KEYS.includes('prebar')) return true;
        return false;
    }

    function getSlotDisplayLabel(slotKey) {
        const sel = document.getElementById('editRuleSourceSlot');
        if (sel) {
            const opt = Array.from(sel.options).find(o => o.value === slotKey);
            if (opt) return opt.textContent.trim();
        }
        return slotKey;
    }

    function renderSelectedSlotsPills() {
        const wrap = document.getElementById('selectedSlotsPills');
        const hint = document.getElementById('multiSlotHint');
        if (!wrap) return;

        wrap.innerHTML = activeModalSourceSlots.map(sk => {
            const hasFile = isSlotUploaded(sk);
            const dot = hasFile
                ? '<i class="fa-solid fa-circle-check text-success me-1" title="File uploaded"></i>'
                : '<i class="fa-regular fa-circle text-muted me-1" title="No file uploaded yet"></i>';
            const removeBtn = activeModalSourceSlots.length > 1
                ? `<button type="button" class="btn-close ms-1" style="font-size: 0.5rem;" onclick="removeSelectedSlot('${escapeHtml(sk)}')" aria-label="Remove slot"></button>`
                : '';
            return `<span class="badge bg-light text-dark border d-inline-flex align-items-center py-1 px-2" style="font-size: 0.72rem; font-weight: 500;">
                ${dot}<span>${escapeHtml(getSlotDisplayLabel(sk))}</span>${removeBtn}
            </span>`;
        }).join('');

        if (hint) {
            if (activeModalSourceSlots.length > 1) {
                hint.style.display = 'block';
                hint.textContent = `Combining ${activeModalSourceSlots.length} source slots (use + Add Slot to add/remove more).`;
            } else {
                hint.style.display = 'none';
            }
        }
        syncAddSlotCheckboxes();
        renderQuickFilterSlotOptions();
        renderInspectorSlotTabs();
    }

    function renderQuickFilterSlotOptions() {
        const qSlot = document.getElementById('quickFilterSlot');
        if (!qSlot) return;
        const prev = qSlot.value;
        if (activeModalSourceSlots.length <= 1) {
            qSlot.style.display = 'none';
            qSlot.value = '';
            return;
        }
        qSlot.style.display = 'block';
        qSlot.innerHTML = '<option value="">All Target Slots</option>' + activeModalSourceSlots.map(sk =>
            `<option value="${escapeHtml(sk)}">${escapeHtml(getSlotDisplayLabel(sk))}</option>`
        ).join('');
        if (prev && activeModalSourceSlots.includes(prev)) {
            qSlot.value = prev;
        } else if (activeInspectorSlot !== 'all' && activeModalSourceSlots.includes(activeInspectorSlot)) {
            qSlot.value = activeInspectorSlot;
        }
    }

    function handleQuickFilterSlotChange(slotVal) {
        activeInspectorSlot = slotVal || 'all';
        renderInspectorSlotTabs();
        triggerFetchSourceDetails(slotVal || null);
    }

    function renderInspectorSlotTabs() {
        const tabsWrap = document.getElementById('inspectorSlotTabs');
        if (!tabsWrap) return;
        if (activeModalSourceSlots.length <= 1) {
            tabsWrap.style.display = 'none';
            tabsWrap.innerHTML = '';
            activeInspectorSlot = 'all';
            return;
        }
        tabsWrap.style.display = 'flex';
        const isAll = (activeInspectorSlot === 'all');
        let html = `<button type="button" class="btn btn-sm ${isAll ? 'btn-primary' : 'btn-outline-secondary'} py-0 px-2" style="font-size: 0.72rem;" onclick="switchInspectorSlotTab('all')">
            <i class="fa-solid fa-layer-group me-1"></i>All Slots (${activeModalSourceSlots.length})
        </button>`;
        activeModalSourceSlots.forEach(sk => {
            const active = (activeInspectorSlot === sk);
            const hasFile = isSlotUploaded(sk);
            const dot = hasFile
                ? '<i class="fa-solid fa-circle-check text-success me-1"></i>'
                : '<i class="fa-regular fa-circle text-warning me-1"></i>';
            html += `<button type="button" class="btn btn-sm ${active ? 'btn-primary' : 'btn-outline-secondary'} py-0 px-2" style="font-size: 0.72rem;" onclick="switchInspectorSlotTab('${escapeHtml(sk)}')">
                ${active ? '' : dot}${escapeHtml(getSlotDisplayLabel(sk))}
            </button>`;
        });
        tabsWrap.innerHTML = html;
    }

    function switchInspectorSlotTab(slotKey) {
        activeInspectorSlot = slotKey || 'all';
        const qSlot = document.getElementById('quickFilterSlot');
        if (qSlot && activeModalSourceSlots.length > 1) {
            qSlot.value = (activeInspectorSlot !== 'all') ? activeInspectorSlot : '';
        }
        renderInspectorSlotTabs();
        triggerFetchSourceDetails((activeInspectorSlot !== 'all') ? activeInspectorSlot : null);
    }

    function uploadSlotFileInline(slotKey, fileInput) {
        if (!fileInput || !fileInput.files || !fileInput.files.length) return;
        const fd = new FormData();
        fd.append('slot_key', slotKey);
        fd.append('mode', 'append');
        Array.from(fileInput.files).forEach(f => fd.append('file', f));

        const loading = document.getElementById('inspectorLoading');
        const noFileMsg = document.getElementById('inspectorNoFileMsg');
        if (loading) loading.style.display = 'block';
        if (noFileMsg) noFileMsg.style.display = 'none';

        fetch('/source-files/upload', {
            method: 'POST',
            headers: { 'X-Requested-With': 'XMLHttpRequest' },
            body: fd
        })
        .then(r => r.json())
        .then(res => {
            if (!res.success) {
                if (loading) loading.style.display = 'none';
                showToast(res.error || 'Upload failed.');
                return;
            }
            if (!UPLOADED_SLOT_KEYS.includes(slotKey)) {
                UPLOADED_SLOT_KEYS.push(slotKey);
            }
            renderSelectedSlotsPills();
            triggerFetchSourceDetails(activeInspectorSlot !== 'all' ? activeInspectorSlot : null);
        })
        .catch(err => {
            if (loading) loading.style.display = 'none';
            showToast('Upload failed: ' + err);
        });
    }

    function syncAddSlotCheckboxes() {
        document.querySelectorAll('#addSlotChecklist .add-slot-chk').forEach(chk => {
            chk.checked = activeModalSourceSlots.includes(chk.value);
        });
    }

    function setActiveModalSourceSlots(slotsList) {
        const cleaned = [];
        (slotsList || []).forEach(s => {
            const sk = String(s || '').trim();
            if (sk && !cleaned.includes(sk)) cleaned.push(sk);
        });
        if (!cleaned.length) {
            const fallback = (document.getElementById('editRuleSourceSlot') || {}).value || 'prebar';
            cleaned.push(fallback);
        }
        activeModalSourceSlots = cleaned;
        activeInspectorSlot = 'all';
        const sel = document.getElementById('editRuleSourceSlot');
        if (sel && activeModalSourceSlots.length) {
            sel.value = activeModalSourceSlots[0];
        }
        renderSelectedSlotsPills();
    }

    function toggleAddSlotPicker(ev) {
        if (ev && typeof ev.stopPropagation === 'function') ev.stopPropagation();
        const pop = document.getElementById('addSlotPopover');
        if (!pop) return;
        syncAddSlotCheckboxes();
        pop.style.display = (pop.style.display === 'none' || !pop.style.display) ? 'block' : 'none';
    }

    function closeAddSlotPicker() {
        const pop = document.getElementById('addSlotPopover');
        if (pop) pop.style.display = 'none';
    }

    function addSelectedSlot(ev) {
        toggleAddSlotPicker(ev);
    }

    function onSlotCheckboxToggle(chk) {
        const sk = chk.value;
        if (chk.checked) {
            if (!activeModalSourceSlots.includes(sk)) {
                activeModalSourceSlots.push(sk);
            }
        } else {
            if (activeModalSourceSlots.length <= 1) {
                chk.checked = true;
                return;
            }
            activeModalSourceSlots = activeModalSourceSlots.filter(s => s !== sk);
        }
        const sel = document.getElementById('editRuleSourceSlot');
        if (sel && activeModalSourceSlots.length) {
            sel.value = activeModalSourceSlots[0];
        }
        renderSelectedSlotsPills();
        triggerFetchSourceDetails();
    }

    function removeSelectedSlot(slotKey) {
        if (activeModalSourceSlots.length <= 1) return;
        activeModalSourceSlots = activeModalSourceSlots.filter(s => s !== slotKey);
        const sel = document.getElementById('editRuleSourceSlot');
        if (sel && activeModalSourceSlots.length) {
            sel.value = activeModalSourceSlots[0];
        }
        renderSelectedSlotsPills();
        triggerFetchSourceDetails();
    }

    // Handle slot dropdown change
    function handleSlotChange(slotKey) {
        if (activeModalSourceSlots.length <= 1) {
            setActiveModalSourceSlots([slotKey]);
            triggerFetchSourceDetails();
        }
    }

    // Toggle inspector card visibility
    function toggleInspectorBody() {
        const body = document.getElementById('inspectorCardBody');
        const chevron = document.getElementById('inspectorChevron');
        if (!body) return;
        const isHidden = body.style.display === 'none';
        body.style.display = isHidden ? 'block' : 'none';
        if (chevron) {
            chevron.className = isHidden ? 'fa-solid fa-chevron-up' : 'fa-solid fa-chevron-down';
        }
    }

    // Escape helper for html strings
    function escapeHtml(str) {
        if (str === null || str === undefined) return '';
        return String(str)
            .replace(/&/g, '&amp;')
            .replace(/</g, '&lt;')
            .replace(/>/g, '&gt;')
            .replace(/"/g, '&quot;')
            .replace(/'/g, '&#39;');
    }

    // Active Filter Chips Management (Supports mixed AND / OR relations + per-slot scoping)
    function addFilterChip(colName, operator, val, conjunction = null, slotScope = null) {
        if (!colName) return;
        val = (val === null || val === undefined) ? '' : String(val).trim();
        if (operator === 'is_null' || operator === 'is_not_null') {
            val = '';
        }

        const defaultConn = document.getElementById('quickFilterConjunction') 
            ? document.getElementById('quickFilterConjunction').value 
            : (document.getElementById('logicOr').checked ? 'OR' : 'AND');
        const conn = conjunction || defaultConn || 'AND';

        let resolvedSlot = '';
        if (activeModalSourceSlots.length > 1) {
            if (slotScope !== null && slotScope !== undefined) {
                resolvedSlot = String(slotScope).trim();
            } else if (activeInspectorSlot && activeInspectorSlot !== 'all') {
                resolvedSlot = activeInspectorSlot;
            } else {
                const qSlot = document.getElementById('quickFilterSlot');
                if (qSlot && qSlot.value) resolvedSlot = qSlot.value.trim();
            }
        }

        // Check if an identical filter already exists for the same slot scope
        const exists = activeModalFilters.some(f => 
            f.column.toLowerCase() === colName.toLowerCase() && 
            f.operator === operator && 
            f.value === val &&
            (f.slot || '') === resolvedSlot
        );

        if (!exists) {
            const chipObj = {
                column: colName,
                operator: operator,
                value: val,
                conjunction: activeModalFilters.length === 0 ? 'AND' : conn,
                group: 1
            };
            if (resolvedSlot) chipObj.slot = resolvedSlot;
            activeModalFilters.push(chipObj);
            renderActiveFilterChips();
        }

        // Flash feedback banner
        const feedback = document.getElementById('interactiveCellFeedbackBadge');
        if (feedback) {
            let opLabel = operator;
            OPERATORS.forEach(o => { if (o.key === operator) opLabel = o.label; });
            const valDisplay = (val !== '' && val !== null && val !== undefined) ? ` "${escapeHtml(val)}"` : '';
            feedback.innerHTML = `<i class="fa-solid fa-check me-1"></i> Rule Applied: <strong>${escapeHtml(colName)}</strong> ${escapeHtml(opLabel)}${valDisplay}`;
            feedback.style.display = 'inline-block';
            setTimeout(() => { feedback.style.display = 'none'; }, 3500);
        }
    }

    function removeFilterChip(idx) {
        if (idx >= 0 && idx < activeModalFilters.length) {
            activeModalFilters.splice(idx, 1);
            if (activeModalFilters.length > 0) {
                activeModalFilters[0].conjunction = 'AND';
            }
            renderActiveFilterChips();
        }
    }

    function clearAllFilterChips() {
        activeModalFilters = [];
        renderActiveFilterChips();
    }

    function toggleFilterConjunction(idx) {
        if (idx >= 1 && idx < activeModalFilters.length) {
            const current = (activeModalFilters[idx].conjunction || 'AND').toUpperCase();
            activeModalFilters[idx].conjunction = (current === 'AND') ? 'OR' : 'AND';
            renderActiveFilterChips();
        }
    }

    function buildFormulaString(filters) {
        if (!filters || filters.length === 0) return 'All Rows (No Filters)';
        if (filters.length === 1) {
            const f = filters[0];
            const v = (f.operator === 'is_null' || f.operator === 'is_not_null') ? '' : ` '${escapeHtml(f.value)}'`;
            return `<strong>${escapeHtml(f.column)}</strong> ${f.operator}${v}`;
        }

        // Group into AND blocks separated by OR
        const blocks = [[filters[0]]];
        for (let i = 1; i < filters.length; i++) {
            const conn = (filters[i].conjunction || 'AND').toUpperCase();
            if (conn === 'AND') {
                blocks[blocks.length - 1].push(filters[i]);
            } else {
                blocks.push([filters[i]]);
            }
        }

        const blockStrs = blocks.map(blk => {
            const terms = blk.map(f => {
                const v = (f.operator === 'is_null' || f.operator === 'is_not_null') ? '' : ` '${escapeHtml(f.value)}'`;
                const sPrefix = f.slot ? `<span class="text-info">[${escapeHtml(f.slot)}]</span> ` : '';
                return `${sPrefix}${escapeHtml(f.column)} ${f.operator}${v}`;
            });
            if (terms.length > 1) {
                return `(${terms.join(' <span class="badge bg-primary-subtle text-primary border" style="font-size: 0.65rem;">AND</span> ')})`;
            }
            return terms[0];
        });

        return blockStrs.join(' <span class="badge bg-warning text-dark border mx-1" style="font-size: 0.68rem; font-weight: 700;">OR</span> ');
    }

    function renderActiveFilterChips() {
        const container = document.getElementById('activeFilterChipsContainer');
        const countBadge = document.getElementById('activeFiltersCount');
        const clearBtn = document.getElementById('clearAllFiltersBtn');
        const headerCount = document.getElementById('ruleCountBadgeHeader');
        const formulaWrap = document.getElementById('formulaBarWrap');
        const formulaText = document.getElementById('liveFormulaText');

        if (countBadge) countBadge.textContent = activeModalFilters.length;
        if (headerCount) headerCount.textContent = activeModalFilters.length;

        if (!container) return;

        if (activeModalFilters.length === 0) {
            container.innerHTML = `<span class="text-muted small fst-italic" style="font-size: 0.72rem;">No active filters (report exports all rows). Click any column type or table cell below to filter!</span>`;
            if (clearBtn) clearBtn.style.display = 'none';
            if (formulaWrap) formulaWrap.style.display = 'none';
            return;
        }

        if (clearBtn) clearBtn.style.display = 'inline-block';

        let html = '';
        activeModalFilters.forEach((f, idx) => {
            let opLabel = f.operator;
            OPERATORS.forEach(o => { if (o.key === f.operator) opLabel = o.label; });
            const valText = (f.operator === 'is_null' || f.operator === 'is_not_null') ? '' : ` "${escapeHtml(f.value)}"`;
            const badgeColor = (f.operator === 'is_null') ? 'bg-warning-subtle text-warning-emphasis' : 'bg-primary-subtle text-primary';
            const conn = (f.conjunction || (document.getElementById('logicOr').checked ? 'OR' : 'AND')).toUpperCase();

            // Render interactive connector pill between consecutive chips
            if (idx > 0) {
                const connClass = conn.toLowerCase();
                html += `
                    <button type="button" class="logic-connector-pill ${connClass}" onclick="toggleFilterConjunction(${idx})" title="Click to toggle between AND / OR">
                        <span>${conn}</span>
                        <i class="fa-solid fa-repeat ms-1" style="font-size: 0.55rem; opacity: 0.7;"></i>
                    </button>
                `;
            }

            const slotBadgeHtml = f.slot
                ? `<span class="badge bg-info-subtle text-info-emphasis border" style="font-size: 0.65rem;" title="Applies to ${escapeHtml(getSlotDisplayLabel(f.slot))}">${escapeHtml(getSlotDisplayLabel(f.slot))}</span>`
                : '';

            html += `
                <span class="badge ${badgeColor} border d-inline-flex align-items-center gap-1 py-1 px-2" style="font-size: 0.75rem; font-weight: 500;">
                    ${slotBadgeHtml}
                    <strong class="font-monospace">${escapeHtml(f.column)}</strong>
                    <span class="text-muted">${escapeHtml(opLabel)}</span>
                    ${valText ? `<strong class="text-dark">${valText}</strong>` : ''}
                    <button type="button" class="btn-close btn-close-sm ms-1" style="font-size: 0.55rem; padding: 0.15rem; cursor: pointer;" onclick="removeFilterChip(${idx})" title="Remove this filter"></button>
                </span>
            `;
        });

        container.innerHTML = html;

        // Update live formula preview
        if (formulaWrap && formulaText) {
            formulaWrap.style.display = 'flex';
            formulaText.innerHTML = buildFormulaString(activeModalFilters);
        }
    }

    // Fetch and inspect real data from uploaded source file(s) across all selected slots
    function triggerFetchSourceDetails(slotKey) {
        const slotsList = slotKey
            ? [slotKey]
            : (activeModalSourceSlots.length ? activeModalSourceSlots : [document.getElementById('editRuleSourceSlot').value || 'prebar']);
        const primarySlot = slotsList[0];
        const slotsLabel = slotsList.join(', ');

        const cardBody = document.getElementById('inspectorCardBody');
        const loading = document.getElementById('inspectorLoading');
        const noFileMsg = document.getElementById('inspectorNoFileMsg');
        const content = document.getElementById('inspectorContent');
        const headerTitle = document.getElementById('inspectorHeaderTitle');
        const colList = document.getElementById('columnProfilesList');
        const rawTableHead = document.querySelector('#rawSourcePreviewTable thead');
        const rawTableBody = document.querySelector('#rawSourcePreviewTable tbody');

        if (cardBody) cardBody.style.display = 'block';
        const chevron = document.getElementById('inspectorChevron');
        if (chevron) {
            chevron.className = 'fa-solid fa-chevron-up';
        }
        if (loading) loading.style.display = 'block';
        if (noFileMsg) noFileMsg.style.display = 'none';
        if (content) content.style.display = 'none';
        if (headerTitle) headerTitle.textContent = `Inspecting '${slotsLabel}' source file(s)...`;
        closeTablePopover();

        const missingBanner = document.getElementById('inspectorMissingBanner');
        if (missingBanner) missingBanner.style.display = 'none';

        fetch(`/reports-engine/rules/inspect-slot/${encodeURIComponent(primarySlot)}?slots=${encodeURIComponent(slotsList.join(','))}`)
            .then(res => res.json())
            .then(data => {
                loading.style.display = 'none';

                if (!data.success) {
                    const uploadTarget = primarySlot;
                    noFileMsg.style.display = 'block';
                    noFileMsg.innerHTML = `<div class="d-flex align-items-center justify-content-between flex-wrap gap-2">
                        <span><i class="fa-solid fa-circle-exclamation me-1"></i> ${escapeHtml(data.message || 'No file uploaded in selected slot(s).')}</span>
                        <label class="btn btn-sm btn-primary py-1 px-2 mb-0" style="cursor: pointer; font-size: 0.74rem;">
                            <i class="fa-solid fa-upload me-1"></i> Upload File to ${escapeHtml(getSlotDisplayLabel(uploadTarget))}
                            <input type="file" class="d-none" accept=".csv,.xlsx,.xls,.zip" multiple onchange="uploadSlotFileInline('${escapeHtml(uploadTarget)}', this)">
                        </label>
                    </div>`;
                    headerTitle.textContent = `No file uploaded in '${slotsLabel}'`;
                    currentSlotProfileData = null;
                    return;
                }

                if (missingBanner && Array.isArray(data.missing_slots) && data.missing_slots.length > 0) {
                    const firstMissing = data.missing_slots[0];
                    const missingNames = data.missing_slots.map(s => getSlotDisplayLabel(s)).join(', ');
                    missingBanner.style.display = 'flex';
                    missingBanner.innerHTML = `<span><i class="fa-solid fa-circle-info me-1"></i> Missing file for: <strong>${escapeHtml(missingNames)}</strong></span>
                        <label class="btn btn-sm btn-outline-primary py-0 px-2 mb-0" style="cursor: pointer; font-size: 0.72rem;">
                            <i class="fa-solid fa-upload me-1"></i> Upload to ${escapeHtml(getSlotDisplayLabel(firstMissing))}
                            <input type="file" class="d-none" accept=".csv,.xlsx,.xls,.zip" multiple onchange="uploadSlotFileInline('${escapeHtml(firstMissing)}', this)">
                        </label>`;
                }

                currentSlotProfileData = data;
                content.style.display = 'block';
                headerTitle.innerHTML = `<strong>${escapeHtml(data.file_name)}</strong> &bull; <span class="text-primary">${data.columns_count} columns</span> &bull; <span class="text-success">${data.sample_rows_analyzed.toLocaleString()} rows analyzed</span>`;

                // Populate quick filter columns dropdown
                const qCol = document.getElementById('quickFilterCol');
                if (qCol && data.columns) {
                    const prevVal = qCol.value;
                    qCol.innerHTML = '<option value="">-- Choose Column --</option>' + data.columns.map(c => `<option value="${escapeHtml(c.name)}">${escapeHtml(c.name)} (${c.type})</option>`).join('');
                    if (prevVal) qCol.value = prevVal;
                }

                // 1. Render Column Profiles with ALL Distinct Value Types and exact counts (Including Null / Empty)
                colList.innerHTML = '';
                data.columns.forEach(col => {
                    const colDiv = document.createElement('div');
                    colDiv.className = 'p-2 bg-white border rounded d-flex align-items-center justify-content-between flex-wrap gap-2';

                    let chipsHtml = '';
                    const valuesList = (col.value_counts && col.value_counts.length > 0) ? col.value_counts : (col.sample_values || []).map(v => ({ val: v, count: null, is_null: false }));
                    if (valuesList.length > 0) {
                        valuesList.forEach(item => {
                            if (item.is_null) {
                                const countStr = item.count !== null ? `<span class="badge bg-warning text-dark ms-1">${item.count.toLocaleString()}</span>` : '';
                                chipsHtml += `<span class="badge bg-warning-subtle text-warning-emphasis border cursor-pointer me-1 py-1 px-2" style="cursor: pointer;" onclick="addFilterChip('${escapeHtml(col.name)}', 'is_null', '')" title="Click to filter where ${escapeHtml(col.name)} is Null / Empty"><i class="fa-solid fa-ban me-1"></i><strong>${escapeHtml(item.val)}</strong>${countStr}</span>`;
                            } else {
                                const countStr = item.count !== null ? `<span class="text-muted ms-1" style="font-size: 0.68rem;">(${item.count.toLocaleString()})</span>` : '';
                                chipsHtml += `<span class="badge bg-light text-dark border me-1 py-1 px-2" style="cursor: pointer; transition: all 0.15s ease;" onmouseover="this.style.backgroundColor='#e0e7ff'" onmouseout="this.style.backgroundColor='#f8fafc'" onclick="addFilterChip('${escapeHtml(col.name)}', 'equals', '${escapeHtml(item.val)}')" title="Click to filter: ${escapeHtml(col.name)} == '${escapeHtml(item.val)}'"><strong class="text-primary">${escapeHtml(item.val)}</strong>${countStr}</span>`;
                            }
                        });
                    } else {
                        chipsHtml += `<span class="text-muted" style="font-size: 0.7rem;">(No distinct values)</span>`;
                    }

                    colDiv.innerHTML = `
                        <div class="d-flex align-items-center gap-2">
                            <span class="badge bg-primary-subtle text-primary fw-bold" style="font-family: monospace; font-size: 0.78rem;">${escapeHtml(col.name)}</span>
                            <span class="text-muted" style="font-size: 0.7rem;">${escapeHtml(col.type)} &bull; ${col.distinct_count} distinct</span>
                        </div>
                        <div class="d-flex align-items-center flex-wrap gap-1">
                            ${chipsHtml}
                        </div>
                    `;
                    colList.appendChild(colDiv);
                });

                // 2. Render Raw Data Preview Table with Interactive Headers & Cells
                rawTableHead.innerHTML = '<tr>' + data.columns.map(c => {
                    return `<th class="interactive-th" data-col-name="${escapeHtml(c.name)}" title="Click column header to see all types & quick filter">
                        <div class="d-flex align-items-center justify-content-between gap-1">
                            <span>${escapeHtml(c.name)}</span>
                            <i class="fa-solid fa-filter text-primary opacity-50" style="font-size: 0.65rem;"></i>
                        </div>
                    </th>`;
                }).join('') + '</tr>';

                rawTableBody.innerHTML = (data.preview_rows || []).map(r => {
                    return '<tr>' + data.columns.map(c => {
                        const rawVal = r[c.name] !== undefined ? String(r[c.name]) : '';
                        const isBlank = !rawVal || rawVal.trim() === '' || rawVal.trim().toLowerCase() === 'null' || rawVal.trim().toLowerCase() === 'nan';
                        const displayVal = isBlank ? '<span class="interactive-cell-null">(null)</span>' : escapeHtml(rawVal);
                        return `<td class="interactive-cell ${isBlank ? 'interactive-cell-null' : ''}" 
                                   data-col-name="${escapeHtml(c.name)}" 
                                   data-cell-val="${escapeHtml(rawVal)}" 
                                   data-col-type="${c.type}" 
                                   title="Click cell to set rule: ${escapeHtml(c.name)} = '${escapeHtml(rawVal)}'">
                                   ${displayVal}
                                </td>`;
                    }).join('') + '</tr>';
                }).join('');
            })
            .catch(err => {
                loading.style.display = 'none';
                noFileMsg.style.display = 'block';
                noFileMsg.textContent = 'Failed to load source file data: ' + err;
            });
    }

    // Open Filter Popover for a clicked table cell
    function openTableCellFilterMenu(cellElem, colName, cellVal, colType) {
        const popover = document.getElementById('tableFilterPopover');
        const popoverColName = document.getElementById('popoverColName');
        const popoverValText = document.getElementById('popoverValText');
        const actionsList = document.getElementById('popoverActionsList');

        popoverColName.textContent = colName;
        const isBlank = (!cellVal || cellVal.trim() === '' || cellVal.trim().toLowerCase() === 'null' || cellVal.trim().toLowerCase() === 'nan');
        popoverValText.textContent = !isBlank ? `"${cellVal}"` : '(Blank / Null)';
        actionsList.innerHTML = '';

        const isNum = !isBlank && !isNaN(Number(cellVal)) && !isNaN(parseFloat(cellVal));

        if (isBlank) {
            // When cell is blank / null, show primary null filter right at the top
            const btnNullTop = document.createElement('button');
            btnNullTop.type = 'button';
            btnNullTop.className = 'popover-btn-action action-primary';
            btnNullTop.innerHTML = `<span><i class="fa-solid fa-ban text-warning me-2"></i>Filter: <strong>Is Null / Empty</strong></span><span class="badge bg-warning text-dark border">is_null</span>`;
            btnNullTop.addEventListener('click', () => applyCellAction(colName, 'is_null', ''));
            actionsList.appendChild(btnNullTop);

            const btnNotNullTop = document.createElement('button');
            btnNotNullTop.type = 'button';
            btnNotNullTop.className = 'popover-btn-action';
            btnNotNullTop.innerHTML = `<span><i class="fa-solid fa-circle-check text-success me-2"></i>Filter: <strong>Is Not Null</strong></span><span class="badge bg-light text-dark border">is_not_null</span>`;
            btnNotNullTop.addEventListener('click', () => applyCellAction(colName, 'is_not_null', ''));
            actionsList.appendChild(btnNotNullTop);
        } else {
            // Action 1: Equals
            const btnEq = document.createElement('button');
            btnEq.type = 'button';
            btnEq.className = 'popover-btn-action action-primary';
            btnEq.innerHTML = `<span><i class="fa-solid fa-equals text-primary me-2"></i>Equals: <strong>"${escapeHtml(cellVal)}"</strong></span><span class="badge bg-light text-dark border">==</span>`;
            btnEq.addEventListener('click', () => applyCellAction(colName, 'equals', cellVal));
            actionsList.appendChild(btnEq);

            // Action 2: Not Equals
            const btnNeq = document.createElement('button');
            btnNeq.type = 'button';
            btnNeq.className = 'popover-btn-action action-danger';
            btnNeq.innerHTML = `<span><i class="fa-solid fa-not-equal text-danger me-2"></i>Not Equals: <strong>"${escapeHtml(cellVal)}"</strong></span><span class="badge bg-light text-dark border">!=</span>`;
            btnNeq.addEventListener('click', () => applyCellAction(colName, 'not_equals', cellVal));
            actionsList.appendChild(btnNeq);

            // Action 3: Contains (for non-pure numbers or general strings)
            if (!isNum) {
                const btnContains = document.createElement('button');
                btnContains.type = 'button';
                btnContains.className = 'popover-btn-action';
                btnContains.innerHTML = `<span><i class="fa-solid fa-magnifying-glass text-info me-2"></i>Contains: <strong>"${escapeHtml(cellVal)}"</strong></span><span class="badge bg-light text-dark border">contains</span>`;
                btnContains.addEventListener('click', () => applyCellAction(colName, 'contains', cellVal));
                actionsList.appendChild(btnContains);
            } else {
                // Numeric Actions
                const numHeader = document.createElement('div');
                numHeader.className = 'my-1 border-top pt-1';
                numHeader.innerHTML = `<span class="text-muted" style="font-size: 0.68rem; font-weight: 600;">NUMERIC COMPARISON</span>`;
                actionsList.appendChild(numHeader);

                const numRow = document.createElement('div');
                numRow.className = 'row g-1';

                const ops = [
                    { op: 'greater_than', sym: '>', label: `> ${cellVal}`, icon: 'fa-greater-than', color: 'text-success' },
                    { op: 'greater_equal', sym: '>=', label: `>= ${cellVal}`, icon: 'fa-greater-than-equal', color: 'text-success' },
                    { op: 'less_than', sym: '<', label: `< ${cellVal}`, icon: 'fa-less-than', color: 'text-warning' },
                    { op: 'less_equal', sym: '<=', label: `<= ${cellVal}`, icon: 'fa-less-than-equal', color: 'text-warning' }
                ];

                ops.forEach(item => {
                    const colDiv = document.createElement('div');
                    colDiv.className = 'col-6';
                    const btn = document.createElement('button');
                    btn.type = 'button';
                    btn.className = 'popover-btn-action';
                    btn.innerHTML = `<span><i class="fa-solid ${item.icon} ${item.color} me-1"></i>${escapeHtml(item.label)}</span>`;
                    btn.addEventListener('click', () => applyCellAction(colName, item.op, cellVal));
                    colDiv.appendChild(btn);
                    numRow.appendChild(colDiv);
                });
                actionsList.appendChild(numRow);
            }

            // Action: Null / Blank Checks
            const nullHeader = document.createElement('div');
            nullHeader.className = 'my-1 border-top pt-1';
            nullHeader.innerHTML = `<span class="text-muted" style="font-size: 0.68rem; font-weight: 600;">NULL / AUDIT CHECK</span>`;
            actionsList.appendChild(nullHeader);

            const btnNull = document.createElement('button');
            btnNull.type = 'button';
            btnNull.className = 'popover-btn-action';
            btnNull.innerHTML = `<span><i class="fa-solid fa-ban text-secondary me-2"></i>Is Blank / Null</span><span class="badge bg-light text-dark border">null</span>`;
            btnNull.addEventListener('click', () => applyCellAction(colName, 'is_null', ''));
            actionsList.appendChild(btnNull);

            const btnNotNull = document.createElement('button');
            btnNotNull.type = 'button';
            btnNotNull.className = 'popover-btn-action';
            btnNotNull.innerHTML = `<span><i class="fa-solid fa-circle-check text-success me-2"></i>Is Not Null</span><span class="badge bg-light text-dark border">not null</span>`;
            btnNotNull.addEventListener('click', () => applyCellAction(colName, 'is_not_null', ''));
            actionsList.appendChild(btnNotNull);
        }

        // Action: Add to Output Columns
        const outHeader = document.createElement('div');
        outHeader.className = 'my-1 border-top pt-1';
        actionsList.appendChild(outHeader);

        const btnAddCol = document.createElement('button');
        btnAddCol.type = 'button';
        btnAddCol.className = 'popover-btn-action action-primary';
        btnAddCol.innerHTML = `<span><i class="fa-solid fa-table-columns text-primary me-2"></i>Include in Output Columns</span><span class="badge bg-primary-subtle text-primary">+col</span>`;
        btnAddCol.addEventListener('click', () => toggleColumnInOutput(colName));
        actionsList.appendChild(btnAddCol);

        positionPopoverAtElement(cellElem);
    }

    // Open Filter Popover for a clicked column header (Shows ALL types & counts)
    function openColumnHeaderFilterMenu(thElem, colName) {
        const popover = document.getElementById('tableFilterPopover');
        const popoverColName = document.getElementById('popoverColName');
        const popoverValText = document.getElementById('popoverValText');
        const actionsList = document.getElementById('popoverActionsList');

        popoverColName.textContent = colName;
        popoverValText.innerHTML = `Column Types &amp; Filter Actions`;
        actionsList.innerHTML = '';

        // Null filters
        const btnNull = document.createElement('button');
        btnNull.type = 'button';
        btnNull.className = 'popover-btn-action';
        btnNull.innerHTML = `<span><i class="fa-solid fa-ban text-warning me-2"></i>Filter Blank / Null</span><span class="badge bg-light text-dark border">is_null</span>`;
        btnNull.addEventListener('click', () => applyCellAction(colName, 'is_null', ''));
        actionsList.appendChild(btnNull);

        const btnNotNull = document.createElement('button');
        btnNotNull.type = 'button';
        btnNotNull.className = 'popover-btn-action';
        btnNotNull.innerHTML = `<span><i class="fa-solid fa-circle-check text-success me-2"></i>Filter Not Null</span><span class="badge bg-light text-dark border">is_not_null</span>`;
        btnNotNull.addEventListener('click', () => applyCellAction(colName, 'is_not_null', ''));
        actionsList.appendChild(btnNotNull);

        const btnAddCol = document.createElement('button');
        btnAddCol.type = 'button';
        btnAddCol.className = 'popover-btn-action action-primary';
        btnAddCol.innerHTML = `<span><i class="fa-solid fa-table-columns text-primary me-2"></i>Include in Output Columns</span><span class="badge bg-primary-subtle text-primary">+col</span>`;
        btnAddCol.addEventListener('click', () => toggleColumnInOutput(colName));
        actionsList.appendChild(btnAddCol);

        // List ALL distinct types/values with counts from full dataset
        if (currentSlotProfileData && currentSlotProfileData.columns) {
            const matched = currentSlotProfileData.columns.find(c => c.name.toLowerCase() === colName.toLowerCase());
            const valuesList = (matched && matched.value_counts && matched.value_counts.length > 0) 
                ? matched.value_counts 
                : ((matched && matched.sample_values) ? matched.sample_values.map(v => ({ val: v, count: null, is_null: false })) : []);

            if (valuesList.length > 0) {
                const valsHeader = document.createElement('div');
                valsHeader.className = 'my-1 border-top pt-1';
                valsHeader.innerHTML = `<span class="text-muted" style="font-size: 0.68rem; font-weight: 600;">ALL DISTINCT TYPES (${valuesList.length})</span>`;
                actionsList.appendChild(valsHeader);

                const chipsWrap = document.createElement('div');
                chipsWrap.className = 'd-flex flex-column gap-1 mt-1';
                chipsWrap.style.maxHeight = '210px';
                chipsWrap.style.overflowY = 'auto';

                valuesList.forEach(item => {
                    const btnChip = document.createElement('button');
                    btnChip.type = 'button';
                    btnChip.className = 'popover-btn-action d-flex align-items-center justify-content-between';
                    if (item.is_null) {
                        const countBadge = item.count !== null ? `<span class="badge bg-warning text-dark border font-monospace">${item.count.toLocaleString()}</span>` : '';
                        btnChip.innerHTML = `<span><i class="fa-solid fa-ban text-warning me-2"></i><strong class="text-warning-emphasis">${escapeHtml(item.val)}</strong></span>${countBadge}`;
                        btnChip.addEventListener('click', () => {
                            applyCellAction(colName, 'is_null', '');
                        });
                    } else {
                        const countBadge = item.count !== null ? `<span class="badge bg-light text-dark border font-monospace">${item.count.toLocaleString()}</span>` : '';
                        btnChip.innerHTML = `<span><i class="fa-solid fa-tag text-primary me-2"></i><strong>${escapeHtml(item.val)}</strong></span>${countBadge}`;
                        btnChip.addEventListener('click', () => {
                            applyCellAction(colName, 'equals', item.val);
                        });
                    }
                    chipsWrap.appendChild(btnChip);
                });
                actionsList.appendChild(chipsWrap);
            }
        }

        positionPopoverAtElement(thElem);
    }

    // Position Popover nicely near the clicked element
    function positionPopoverAtElement(elem) {
        const popover = document.getElementById('tableFilterPopover');
        if (!popover || !elem) return;

        popover.style.display = 'block';
        const rect = elem.getBoundingClientRect();
        const popRect = popover.getBoundingClientRect();
        const popWidth = popRect.width || 300;
        const popHeight = popRect.height || 280;

        let top = rect.bottom + 4;
        let left = rect.left;

        if (left + popWidth > window.innerWidth - 12) {
            left = window.innerWidth - popWidth - 12;
        }
        if (left < 10) left = 10;

        if (top + popHeight > window.innerHeight - 10) {
            top = Math.max(10, rect.top - popHeight - 4);
        }

        popover.style.top = `${top}px`;
        popover.style.left = `${left}px`;
    }

    function closeTablePopover() {
        const popover = document.getElementById('tableFilterPopover');
        if (popover) {
            popover.style.display = 'none';
        }
    }

    // Apply action from popover
    function applyCellAction(colName, operator, val) {
        addFilterChip(colName, operator, val);
        closeTablePopover();
    }

    // Add column to output columns input
    function toggleColumnInOutput(colName) {
        const radioSelect = document.getElementById('colsSelect');
        radioSelect.checked = true;
        toggleColSelect();

        const input = document.getElementById('selectedColumnsInput');
        let cols = input.value.split(',').map(s => s.trim()).filter(Boolean);
        if (!cols.includes(colName)) {
            cols.push(colName);
            input.value = cols.join(', ');
        }
        closeTablePopover();

        const feedback = document.getElementById('interactiveCellFeedbackBadge');
        if (feedback) {
            feedback.innerHTML = `<i class="fa-solid fa-table-columns me-1"></i> Output Column Added: <strong>${escapeHtml(colName)}</strong>`;
            feedback.style.display = 'inline-block';
            setTimeout(() => {
                feedback.style.display = 'none';
            }, 3500);
        }
    }

    // Toggle selected columns text field
    function toggleColSelect() {
        const isSelect = document.getElementById('colsSelect').checked;
        document.getElementById('selectedColumnsInput').style.display = isSelect ? 'block' : 'none';
    }

    // Add custom/injected column row
    function addCustomColRow(name = '', value = '') {
        const container = document.getElementById('customColumnsContainer');
        const row = document.createElement('div');
        row.className = 'd-flex align-items-center gap-2 mb-1';
        row.innerHTML = `
            <input type="text" class="form-control form-control-sm custom-col-name" placeholder="New Column Name (e.g. CPS)" value="${name}" style="flex: 1;">
            <input type="text" class="form-control form-control-sm custom-col-val" placeholder="Value (e.g. Robi Standard CPS)" value="${value}" style="flex: 1;">
            <button type="button" class="btn btn-sm text-danger p-0" onclick="this.parentElement.remove()"><i class="fa-solid fa-xmark"></i></button>
        `;
        container.appendChild(row);
    }

    // Open Modal to create a new rule
    function openNewRuleModal() {
        document.getElementById('ruleConfigForm').reset();
        document.getElementById('editRuleId').value = '';
        document.getElementById('ruleEditorTitle').innerHTML = '<i class="fa-solid fa-plus text-primary me-2"></i> Create New Report Rule';
        document.getElementById('customColumnsContainer').innerHTML = '';
        document.getElementById('modalPreviewResult').style.display = 'none';

        const msisdnChk = document.getElementById('formatMsisdn880');
        if (msisdnChk) msisdnChk.checked = false;
        const activeChk = document.getElementById('editRuleIsActive');
        if (activeChk) activeChk.checked = true;

        // Clear active filters
        activeModalFilters = [];
        renderActiveFilterChips();
        toggleColSelect();

        closeAddSlotPicker();

        // Inspect source data for default slot
        const slotKey = document.getElementById('editRuleSourceSlot').value;
        setActiveModalSourceSlots([slotKey]);
        triggerFetchSourceDetails();

        const modal = getActiveModal();
        if (modal) modal.show();
    }

    // Open Modal to edit existing rule
    function openEditRuleModal(ruleId) {
        const rule = ALL_RULES.find(r => r.id === ruleId);
        if (!rule) return;

        document.getElementById('editRuleId').value = rule.id || '';
        document.getElementById('editRuleTitle').value = rule.title || '';
        document.getElementById('editRuleCategory').value = rule.category || '';
        const ruleSlots = (Array.isArray(rule.source_slots) && rule.source_slots.length)
            ? rule.source_slots
            : [rule.source_slot || 'prebar'];
        document.getElementById('editRuleSourceSlot').value = ruleSlots[0];
        setActiveModalSourceSlots(ruleSlots);
        document.getElementById('editRuleFilenamePrefix').value = rule.output_filename_prefix || rule.id;
        document.getElementById('editRuleDescription').value = rule.description || '';

        // Logic
        if (rule.filters_logic === 'OR') {
            document.getElementById('logicOr').checked = true;
        } else {
            document.getElementById('logicAnd').checked = true;
        }

        // Columns mode
        if (rule.output_columns_mode === 'select') {
            document.getElementById('colsSelect').checked = true;
            document.getElementById('selectedColumnsInput').value = (rule.selected_columns || []).join(', ');
        } else {
            document.getElementById('colsAll').checked = true;
            document.getElementById('selectedColumnsInput').value = '';
        }
        toggleColSelect();
        const msisdnChk = document.getElementById('formatMsisdn880');
        if (msisdnChk) msisdnChk.checked = !!rule.format_msisdn_880;
        const activeChk = document.getElementById('editRuleIsActive');
        if (activeChk) activeChk.checked = (rule.is_active !== false);

        // Populate active filter chips directly with conjunctions
        activeModalFilters = JSON.parse(JSON.stringify(rule.filters || []));
        activeModalFilters.forEach((f, idx) => {
            if (idx > 0 && !f.conjunction) {
                f.conjunction = rule.filters_logic || 'AND';
            }
        });
        renderActiveFilterChips();

        // Populate custom columns
        const customContainer = document.getElementById('customColumnsContainer');
        customContainer.innerHTML = '';
        if (rule.custom_columns && rule.custom_columns.length > 0) {
            rule.custom_columns.forEach(cc => {
                addCustomColRow(cc.name, cc.value);
            });
        }

        // Ensure Tab 1 (Rule Setup) is active when opened
        const tab1Btn = document.getElementById('tab-filters-btn');
        if (tab1Btn && typeof bootstrap !== 'undefined') {
            bootstrap.Tab.getOrCreateInstance(tab1Btn).show();
        }

        const prevRes = document.getElementById('modalPreviewResult');
        if (prevRes) prevRes.style.display = 'none';

        const titleHeader = document.getElementById('ruleEditorTitle');
        if (titleHeader) {
            titleHeader.innerHTML = `<i class="fa-solid fa-gear text-primary me-2"></i> Edit Rule: ${escapeHtml(rule.title)}`;
        }

        closeAddSlotPicker();
        const modal = getActiveModal();
        if (modal) modal.show();

        // Safely fetch source details in background without blocking modal
        try {
            triggerFetchSourceDetails();
        } catch (e) {
            console.warn('Could not auto-fetch slot details:', e);
        }
    }

    // Collect current form data into a rule object
    function getRuleDataFromModal() {
        const id = document.getElementById('editRuleId').value.trim();
        const title = document.getElementById('editRuleTitle').value.trim();
        const category = document.getElementById('editRuleCategory').value.trim();
        const source_slots = activeModalSourceSlots.length
            ? activeModalSourceSlots.slice()
            : [document.getElementById('editRuleSourceSlot').value];
        const source_slot = source_slots[0];
        const output_filename_prefix = document.getElementById('editRuleFilenamePrefix').value.trim();
        const description = document.getElementById('editRuleDescription').value.trim();
        const filters_logic = document.getElementById('logicOr').checked ? 'OR' : 'AND';

        const output_columns_mode = document.getElementById('colsSelect').checked ? 'select' : 'all';
        const selected_columns_str = document.getElementById('selectedColumnsInput').value;
        const format_msisdn_880 = !!(document.getElementById('formatMsisdn880') && document.getElementById('formatMsisdn880').checked);
        const is_active = document.getElementById('editRuleIsActive') ? !!document.getElementById('editRuleIsActive').checked : true;
        const selected_columns = selected_columns_str ? selected_columns_str.split(',').map(s => s.trim()).filter(Boolean) : [];

        // Filters collected directly from active visual chips with conjunction + optional slot scope
        const filters = activeModalFilters.map((f, idx) => {
            const obj = {
                column: f.column,
                operator: f.operator,
                value: f.value || '',
                conjunction: idx === 0 ? 'AND' : (f.conjunction || (document.getElementById('logicOr').checked ? 'OR' : 'AND')).toUpperCase(),
                group: f.group || 1
            };
            if (f.slot) obj.slot = f.slot;
            return obj;
        });

        // Custom columns
        const custom_columns = [];
        document.querySelectorAll('#customColumnsContainer > div').forEach(row => {
            const name = row.querySelector('.custom-col-name').value.trim();
            const val = row.querySelector('.custom-col-val').value.trim();
            if (name) {
                custom_columns.push({ name: name, value: val });
            }
        });

        return {
            id,
            title,
            category,
            source_slot,
            source_slots,
            output_filename_prefix,
            description,
            filters_logic,
            output_columns_mode,
            selected_columns,
            custom_columns,
            format_msisdn_880,
            is_active,
            filters
        };
    }

    // Quick Enable / Disable Toggle directly from Rule Card
    function toggleRuleActive(ruleId, checkboxEl) {
        const nextState = !!checkboxEl.checked;
        checkboxEl.disabled = true;

        fetch(`/reports-engine/rules/toggle/${encodeURIComponent(ruleId)}`, {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json',
                'X-Requested-With': 'XMLHttpRequest'
            },
            body: JSON.stringify({ is_active: nextState })
        })
        .then(res => res.json())
        .then(data => {
            checkboxEl.disabled = false;
            if (!data.success) {
                checkboxEl.checked = !nextState;
                showToast(data.error || 'Could not update rule status.');
                return;
            }
            const actual = !!data.is_active;
            checkboxEl.checked = actual;

            const card = checkboxEl.closest('.rule-card');
            if (card) {
                card.setAttribute('data-active', actual ? 'true' : 'false');
                card.classList.toggle('is-disabled-card', !actual);
            }
            const lbl = document.getElementById(`switchLabel_${ruleId}`);
            if (lbl) {
                lbl.textContent = actual ? 'Active' : 'Disabled';
                lbl.classList.toggle('text-success', actual);
                lbl.classList.toggle('text-muted', !actual);
            }
            const inMem = ALL_RULES.find(r => r.id === ruleId);
            if (inMem) inMem.is_active = actual;

            // Update Active / Disabled pill counts
            const actCount = ALL_RULES.filter(r => r.is_active !== false).length;
            const disCount = ALL_RULES.length - actCount;
            const actEl = document.getElementById('activeRulesCounter');
            const disEl = document.getElementById('disabledRulesCounter');
            if (actEl) actEl.textContent = actCount;
            if (disEl) disEl.textContent = disCount;

            if (typeof window.filterRulesGrid === 'function') window.filterRulesGrid();
        })
        .catch(err => {
            checkboxEl.disabled = false;
            checkboxEl.checked = !nextState;
            showToast('Error toggling rule: ' + err.message);
        });
    }

    // Live preview within modal
    function runLiveModalPreview() {
        const ruleData = getRuleDataFromModal();
        const resWrap = document.getElementById('modalPreviewResult');
        const sumBox = document.getElementById('previewSummaryBox');
        const tblHead = document.querySelector('#modalPreviewTable thead');
        const tblBody = document.querySelector('#modalPreviewTable tbody');

        sumBox.textContent = 'Testing filter rules against source file...';
        resWrap.style.display = 'block';

        fetch('/reports-engine/rules/preview', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(ruleData)
        })
        .then(res => res.json())
        .then(data => {
            if (!data.success) {
                sumBox.className = 'alert alert-warning py-2 px-3 small mb-2';
                sumBox.textContent = data.error || 'Failed to preview rule.';
                tblHead.innerHTML = '';
                tblBody.innerHTML = '';
                return;
            }

            sumBox.className = 'alert alert-success py-2 px-3 small mb-2';
            sumBox.innerHTML = `<strong>Matched ${data.matched_rows.toLocaleString()} records</strong> (out of ${data.total_input_rows.toLocaleString()} total source rows). Showing first ${data.sample_rows.length} rows preview:`;

            // Build headers
            tblHead.innerHTML = '<tr>' + data.columns.map(c => `<th>${c}</th>`).join('') + '</tr>';
            // Build body
            tblBody.innerHTML = data.sample_rows.map(row => {
                return '<tr>' + data.columns.map(c => `<td>${row[c] || ''}</td>`).join('') + '</tr>';
            }).join('');
        })
        .catch(err => {
            sumBox.className = 'alert alert-danger py-2 px-3 small mb-2';
            sumBox.textContent = 'Error executing preview: ' + err;
        });
    }

    // Save rule from modal
    function saveRuleFromModal() {
        const ruleData = getRuleDataFromModal();
        if (!ruleData.title) {
            showToast('Please provide a Report Title.');
            return;
        }
        if (!ruleData.category) {
            ruleData.category = 'Custom Reports';
        }

        const saveBtn = document.querySelector('#ruleEditorModal .modal-footer button.btn-primary');
        if (saveBtn) {
            saveBtn.innerHTML = '<i class="fa-solid fa-spinner fa-spin me-1"></i> Saving...';
            saveBtn.disabled = true;
        }

        fetch('/reports-engine/rules/save', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(ruleData)
        })
        .then(res => res.json())
        .then(data => {
            if (data.success) {
                window.location.href = '/reports-engine/rules';
            } else {
                if (saveBtn) {
                    saveBtn.innerHTML = '<i class="fa-solid fa-floppy-disk me-1"></i> Save Report Rule';
                    saveBtn.disabled = false;
                }
                showToast('Error saving rule: ' + (data.error || 'Unknown error'));
            }
        })
        .catch(err => {
            if (saveBtn) {
                saveBtn.innerHTML = '<i class="fa-solid fa-floppy-disk me-1"></i> Save Report Rule';
                saveBtn.disabled = false;
            }
            showToast('Request failed: ' + err);
        });
    }

    // Standalone rule preview modal trigger from Rule Card
    function triggerRulePreview(ruleId) {
        const rule = ALL_RULES.find(r => r.id === ruleId);
        if (!rule) return;

        const modalTitle = document.getElementById('previewModalTitle');
        const loading = document.getElementById('previewModalLoading');
        const content = document.getElementById('previewModalContent');
        const statsAlert = document.getElementById('previewStatsAlert');
        const tblHead = document.querySelector('#previewModalTable thead');
        const tblBody = document.querySelector('#previewModalTable tbody');
        const dlBtn = document.getElementById('previewDownloadBtn');

        modalTitle.innerHTML = `<i class="fa-solid fa-flask text-primary me-2"></i> Testing: ${rule.title}`;
        dlBtn.href = `/reports-engine/generate/${rule.id}`;
        loading.style.display = 'block';
        content.style.display = 'none';

        const modal = getPreviewModal();
        if (modal) modal.show();

        fetch('/reports-engine/rules/preview', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(rule)
        })
        .then(res => res.json())
        .then(data => {
            loading.style.display = 'none';
            content.style.display = 'block';

            if (!data.success) {
                statsAlert.className = 'alert alert-danger';
                statsAlert.textContent = data.error || 'Failed to preview rule.';
                tblHead.innerHTML = '';
                tblBody.innerHTML = '';
                return;
            }

            statsAlert.className = 'alert alert-success d-flex align-items-center justify-content-between mb-3';
            statsAlert.innerHTML = `
                <div>
                    <i class="fa-solid fa-check-circle me-1"></i>
                    <strong>${data.matched_rows.toLocaleString()} Matching Records</strong> 
                    <span class="text-muted">(out of ${data.total_input_rows.toLocaleString()} source rows)</span>
                </div>
                <div>
                    <span class="badge bg-light text-dark border">Source: ${escapeHtml((Array.isArray(rule.source_slots) && rule.source_slots.length ? rule.source_slots : [rule.source_slot]).join(', '))}</span>
                </div>
            `;

            // Headers
            tblHead.innerHTML = '<tr>' + data.columns.map(c => `<th>${c}</th>`).join('') + '</tr>';
            // Rows
            tblBody.innerHTML = data.sample_rows.map(row => {
                return '<tr>' + data.columns.map(c => `<td>${row[c] || ''}</td>`).join('') + '</tr>';
            }).join('');
        })
        .catch(err => {
            loading.style.display = 'none';
            content.style.display = 'block';
            statsAlert.className = 'alert alert-danger';
            statsAlert.textContent = 'Error: ' + err;
        });
    }

    // Switch to inspector tab inside modal
    function switchToInspectorTab() {
        const tabEl = document.getElementById('tab-inspector-btn');
        if (tabEl) {
            const tab = bootstrap.Tab.getOrCreateInstance(tabEl);
            tab.show();
        }
        triggerFetchSourceDetails();
    }

    // Global Download Manager State
    let currentDownloadRuleId = '';
    let currentDownloadTimer = null;
    let dlStartTime = 0;

    function openDownloadModal(ruleId, ruleTitle, slotKey, hasFile) {
        currentDownloadRuleId = ruleId;
        document.getElementById('dlModalReportTitle').textContent = ruleTitle || ruleId;
        document.getElementById('dlModalSlotName').innerHTML = `<i class="fa-solid fa-database me-1"></i>Slot: <strong>${slotKey}</strong> ${hasFile ? '<span class="text-success ms-1">● Ready</span>' : '<span class="text-danger ms-1">○ File Missing</span>'}`;

        // Reset progress and result
        document.getElementById('dlProgressCard').style.display = 'none';
        document.getElementById('dlResultCard').style.display = 'none';
        const btn = document.getElementById('btnExecuteDownload');
        btn.disabled = false;
        btn.innerHTML = '<i class="fa-solid fa-bolt me-1"></i> Start Download';

        // Smart default: Fast CSV for large Dunning sets (10L+ rows), Excel (.xlsx) for standard reports
        const defaultFmt = (slotKey && slotKey.toLowerCase().includes('dunning')) ? 'csv' : 'xlsx';
        const radioTarget = document.querySelector(`input[name="exportFormatRadio"][value="${defaultFmt}"]`);
        if (radioTarget) {
            radioTarget.checked = true;
            document.querySelectorAll('#formatSelectorGroup .list-group-item').forEach(el => el.classList.remove('active'));
            const parentItem = radioTarget.closest('.list-group-item');
            if (parentItem) parentItem.classList.add('active');
        }

        const modalEl = document.getElementById('reportDownloadModal');
        let modal = bootstrap.Modal.getInstance(modalEl);
        if (!modal) modal = new bootstrap.Modal(modalEl);
        modal.show();
    }

    function executeDownloadFromModal() {
        if (!currentDownloadRuleId) return;
        const format = document.querySelector('input[name="exportFormatRadio"]:checked')?.value || 'csv';
        const btn = document.getElementById('btnExecuteDownload');
        const progressCard = document.getElementById('dlProgressCard');
        const resultCard = document.getElementById('dlResultCard');
        const statusText = document.getElementById('dlProgressStatusText');
        const timeBadge = document.getElementById('dlProgressTime');
        const detailText = document.getElementById('dlProgressDetail');

        btn.disabled = true;
        btn.innerHTML = '<span class="spinner-border spinner-border-sm me-1" role="status"></span> Generating...';
        resultCard.style.display = 'none';
        progressCard.style.display = 'block';

        dlStartTime = Date.now();
        statusText.innerHTML = '<span class="spinner-border spinner-border-sm text-primary me-2"></span> Reading dataset & applying filters...';
        detailText.textContent = 'Processing records (datasets up to 10L+ rows are optimized for instant output)...';

        if (currentDownloadTimer) clearInterval(currentDownloadTimer);
        currentDownloadTimer = setInterval(() => {
            const elapsed = ((Date.now() - dlStartTime) / 1000).toFixed(1);
            timeBadge.textContent = `${elapsed}s`;
        }, 100);

        fetch(`/reports-engine/api/generate/${encodeURIComponent(currentDownloadRuleId)}?format=${encodeURIComponent(format)}`)
            .then(res => res.json())
            .then(data => {
                clearInterval(currentDownloadTimer);
                const elapsed = ((Date.now() - dlStartTime) / 1000).toFixed(1);
                timeBadge.textContent = `${elapsed}s`;

                if (data.success) {
                    progressCard.style.display = 'none';
                    resultCard.style.display = 'block';
                    document.getElementById('dlResultText').textContent = `Success: Generated ${Number(data.row_count).toLocaleString()} records in ${data.duration_sec || elapsed}s!`;
                    document.getElementById('dlDirectLinkBtn').href = data.download_url;
                    btn.disabled = false;
                    btn.innerHTML = '<i class="fa-solid fa-rotate-right me-1"></i> Download Again';

                    // Automatically trigger file download
                    window.location.href = data.download_url;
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

    // Radio format selector styling
    document.addEventListener('DOMContentLoaded', function() {
        document.querySelectorAll('#formatSelectorGroup .list-group-item').forEach(item => {
            item.addEventListener('click', function() {
                document.querySelectorAll('#formatSelectorGroup .list-group-item').forEach(el => el.classList.remove('active'));
                this.classList.add('active');
                const radio = this.querySelector('input[type="radio"]');
                if (radio) radio.checked = true;
            });
        });
    });

    function openAuditLogModal() {
        const modalEl = document.getElementById('auditLogModal');
        if (!modalEl || !window.bootstrap) return;
        bootstrap.Modal.getOrCreateInstance(modalEl).show();
        loadAuditLogs();
    }

    async function loadAuditLogs() {
        const tbody = document.getElementById('auditLogsBody');
        const category = (document.getElementById('auditCategoryFilter')?.value || '').trim();
        if (!tbody) return;
        tbody.innerHTML = '<tr><td colspan="6" class="text-center text-muted py-4">Loading audit logs...</td></tr>';
        try {
            const url = `/reports-engine/api/audit-logs?limit=100${category ? '&category=' + encodeURIComponent(category) : ''}`;
            const resp = await fetch(url);
            const data = await resp.json();
            if (!resp.ok || !data.success) {
                throw new Error(data.error || 'Failed to load audit logs');
            }
            const rows = data.logs || [];
            if (!rows.length) {
                tbody.innerHTML = '<tr><td colspan="6"><div class="portal-empty-state"><div class="empty-icon"><i class="fa-solid fa-shield-halved"></i></div><div class="fw-semibold text-dark">No audit events recorded yet</div><div class="small">Actions like rule edits, logins, and database uploads will appear here.</div></div></td></tr>';
                return;
            }
            tbody.innerHTML = rows.map(r => {
                const badgeCls = r.status === 'success' ? 'bg-success-subtle text-success' : 'bg-danger-subtle text-danger';
                return `
                    <tr>
                        <td class="text-nowrap small text-secondary">${escapeHtml(r.timestamp || '')}</td>
                        <td class="font-monospace small">${escapeHtml(r.actor_ip || '')}</td>
                        <td><span class="badge bg-light text-dark border">${escapeHtml(r.category || '')}</span></td>
                        <td class="fw-semibold">${escapeHtml(r.action || '')}</td>
                        <td class="small text-truncate" style="max-width: 240px;" title="${escapeHtml(r.target || '')}">${escapeHtml(r.target || '-')}</td>
                        <td><span class="badge ${badgeCls}">${escapeHtml(r.status || '')}</span></td>
                    </tr>
                `;
            }).join('');
        } catch (err) {
            tbody.innerHTML = `<tr><td colspan="6" class="text-center text-danger py-3">${escapeHtml(err.message)}</td></tr>`;
        }
    }
