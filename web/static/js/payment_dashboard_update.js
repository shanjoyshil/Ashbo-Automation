// Payment Update / Database workspace controller (extracted module)
    let activeVoucherRecord = null;
    let currentPostingDate = '';
    let paymentDownloadStyle = localStorage.getItem('payment_download_style') || 'colored';

    function setPaymentDownloadStyle(style) {
        paymentDownloadStyle = style === 'plain' ? 'plain' : 'colored';
        localStorage.setItem('payment_download_style', paymentDownloadStyle);
        const selector = document.getElementById('paymentWorkbookStyle');
        if (selector) selector.value = paymentDownloadStyle;
        const label = document.getElementById('paymentDownloadStyleLabel');
        if (label) label.textContent = paymentDownloadStyle === 'plain' ? 'Excel: No design' : 'Excel: Colored';
    }

    window.setPaymentDownloadStyle = setPaymentDownloadStyle;

    document.addEventListener('DOMContentLoaded', () => {
        setPaymentDownloadStyle(paymentDownloadStyle);
    });
    let currentWorksheetRows = [];
    let searchDebounceTimer = null;
    let searchRequestSeq = 0;
    let breakdownModalInstance = null;
    let breakdownFileColumns = [];
    let breakdownMapping = { msisdn: '', amount: '', account: '', remarks: '' };
    let breakdownAmountColumn = '';
    let selectedExportPaymentColumn = '';
    let currentBreakdownFile = null;

    // Switch main tabs: 'update' vs 'db-formats'
    function switchMainTab(tab) {
        document.getElementById('tabBtnUpdate').classList.remove('active');
        document.getElementById('tabBtnDbFormats').classList.remove('active');
        if (document.getElementById('tabBtnRules')) document.getElementById('tabBtnRules').classList.remove('active');
        
        document.getElementById('panelPaymentUpdate').classList.add('d-none');
        document.getElementById('panelDbFormats').classList.add('d-none');
        if (document.getElementById('panelRules')) document.getElementById('panelRules').classList.add('d-none');

        if (tab === 'db-formats') {
            document.getElementById('tabBtnDbFormats').classList.add('active');
            document.getElementById('panelDbFormats').classList.remove('d-none');
        } else if (tab === 'rules') {
            if (document.getElementById('tabBtnRules')) document.getElementById('tabBtnRules').classList.add('active');
            if (document.getElementById('panelRules')) {
                document.getElementById('panelRules').classList.remove('d-none');
                if (typeof loadPaymentRules === 'function') loadPaymentRules();
            }
        } else {
            document.getElementById('tabBtnUpdate').classList.add('active');
            document.getElementById('panelPaymentUpdate').classList.remove('d-none');
        }
    }

    // Search input handling
    function handleAmountInput(val) {
        clearTimeout(searchDebounceTimer);
        searchDebounceTimer = setTimeout(() => {
            performAmountSearch(val);
        }, 250);
    }

        function clearAmountSearch() {
        const input = document.getElementById('amountSearchInput');
        if (input) input.value = '';
        const searchStatus = document.getElementById('paymentSearchStatus');
        if (searchStatus) searchStatus.textContent = '';
        // Invalidate any in-flight search so a late response cannot repopulate the results.
        searchRequestSeq += 1;
        const voucherCard = document.getElementById('activeVoucherCard');
        if (voucherCard) voucherCard.classList.add('d-none');
        const noRecordAlert = document.getElementById('noRecordAlert');
        if (noRecordAlert) noRecordAlert.classList.add('d-none');
        activeVoucherRecord = null;
        const tbody = document.getElementById('resultsTableBody');
        if (tbody) {
            tbody.innerHTML = `
                <tr>
                    <td colspan="7" class="text-center py-4 text-muted">
                        <i class="fa-solid fa-magnifying-glass me-2"></i> Enter an amount in the search box above to search database records.
                    </td>
                </tr>
            `;
        }
        const cnt = document.getElementById('resultsCount');
        if (cnt) cnt.textContent = '0';
        if (input) input.focus();
    }

    async function performAmountSearch(q = null) {
        const input = document.getElementById('amountSearchInput');
        const query = (q !== null ? q : input.value).trim();
        const tbody = document.getElementById('resultsTableBody');
        const voucherCard = document.getElementById('activeVoucherCard');
        const noRecordAlert = document.getElementById('noRecordAlert');
        const searchStatus = document.getElementById('paymentSearchStatus');

        if (!query) {
            clearAmountSearch();
            return;
        }

        const requestSeq = ++searchRequestSeq;
        activeVoucherRecord = null;
        if (voucherCard) voucherCard.classList.add('d-none');
        if (noRecordAlert) noRecordAlert.classList.add('d-none');
        const count = document.getElementById('resultsCount');
        if (count) count.textContent = '0';
        if (searchStatus) {
            searchStatus.className = 'small mt-2 text-muted';
            searchStatus.textContent = 'Searching payment database…';
        }
        if (tbody) tbody.innerHTML = '<tr><td colspan="7" class="text-center py-4 text-muted"><i class="fa-solid fa-spinner fa-spin me-2" aria-hidden="true"></i>Searching…</td></tr>';

        try {
            const resp = await fetch(`${window.PAYMENT_API.search}?q=${encodeURIComponent(query)}&limit=25`);
            const data = await resp.json();
            if (requestSeq !== searchRequestSeq) return;
            if (!resp.ok || !data.success) throw new Error(data.error || 'Search could not be completed.');

            const results = Array.isArray(data.results) ? data.results : [];
            if (!results.length) {
                if (searchStatus) searchStatus.textContent = '';
                if (noRecordAlert) {
                    document.getElementById('noRecordTitle').textContent = `Record Not Found (BDT ${query})`;
                    document.getElementById('noRecordMessage').textContent = `No payment record found in the Master Database matching amount "${query}".`;
                    noRecordAlert.classList.remove('d-none');
                }
                if (tbody) tbody.innerHTML = `<tr><td colspan="7" class="text-center py-4 text-muted"><i class="fa-solid fa-database me-2" aria-hidden="true"></i>No database records found matching amount "<strong>${escapeHtml(query)}</strong>".</td></tr>`;
                const count = document.getElementById('resultsCount');
                if (count) count.textContent = '0';
                return;
            }

            if (searchStatus) {
                searchStatus.className = 'small mt-2 text-primary';
                searchStatus.textContent = `${results.length} match${results.length === 1 ? '' : 'es'} found. Select the correct voucher to continue.`;
            }
            const count = document.getElementById('resultsCount');
            if (count) count.textContent = results.length;
            if (tbody) tbody.innerHTML = '';

            results.forEach((rec) => {
                const tr = document.createElement('tr');
                tr.className = 'cursor-pointer';
                tr.innerHTML = `
                    <td class="fw-bold" data-label="Company">${escapeHtml(rec.company_name)}</td>
                    <td class="metric-mono" data-label="Account">${escapeHtml(rec.account_no || '-')}</td>
                    <td data-label="Instrument"><strong class="font-monospace">${escapeHtml(rec.chq_no)}</strong></td>
                    <td class="metric-mono fw-bold" data-label="Target amount">${escapeHtml(rec.amount_formatted)}</td>
                    <td data-label="Issue to deposit bank">${escapeHtml(rec.issue_bank || rec.bank || '-')} &rarr; ${escapeHtml(rec.deposit_bank || '-')}</td>
                    <td data-label="Status"><span class="badge bg-light text-secondary border py-0">${escapeHtml(rec.raw_record ? (rec.raw_record['POSTING STATUS'] || 'ACTIVE') : 'ACTIVE')}</span></td>
                    <td class="text-end" data-label="Action">
                        <button type="button" class="btn btn-danger btn-sm py-0 px-2 fw-bold" data-select-voucher>
                            <i class="fa-solid fa-check me-1" aria-hidden="true"></i><span>Select voucher</span>
                        </button>
                    </td>
                `;

                tr.querySelector('[data-select-voucher]').addEventListener('click', () => {
                    document.querySelectorAll('#resultsTableBody tr').forEach(row => row.classList.remove('table-active-voucher'));
                    tr.classList.add('table-active-voucher');
                    selectActiveRecord(rec);
                    if (voucherCard) voucherCard.classList.remove('d-none');
                    if (searchStatus) {
                        searchStatus.className = 'small mt-2 text-success';
                        searchStatus.textContent = `Selected ${rec.company_name || 'voucher'} · ${rec.amount_formatted || `BDT ${rec.amount}`}. Use “Upload Breakdown & Process File” to continue.`;
                    }
                });
                if (tbody) tbody.appendChild(tr);
            });
        } catch (e) {
            if (requestSeq !== searchRequestSeq) return;
            console.error('Search error:', e);
            if (noRecordAlert) noRecordAlert.classList.add('d-none');
            if (searchStatus) {
                searchStatus.className = 'small mt-2 text-danger';
                searchStatus.innerHTML = `Search failed. Check your connection and try again. <button type="button" class="btn btn-link btn-sm p-0 align-baseline" onclick="performAmountSearch()">Retry</button>`;
            }
            if (tbody) tbody.innerHTML = '<tr><td colspan="7" class="text-center py-4 text-danger">Search failed. Use Retry above to try again.</td></tr>';
        }
    }

    function openPasteRecordModal() {
        document.getElementById('pastedRecordInput').value = '';
        const st = document.getElementById('pasteRowStatus');
        st.className = 'small mb-2 d-none';
        st.textContent = '';
        const m = bootstrap.Modal.getOrCreateInstance(document.getElementById('pasteRecordModal'));
        m.show();
    }

    async function submitPastedRecord() {
        const text = document.getElementById('pastedRecordInput').value.trim();
        const st = document.getElementById('pasteRowStatus');
        const btn = document.getElementById('btnSubmitPastedRecord');

        if (!text) {
            st.className = 'small mb-2 text-danger';
            st.textContent = 'Please paste at least one row from Excel.';
            return;
        }

        btn.disabled = true;
        btn.innerHTML = '<i class="fa-solid fa-spinner fa-spin me-1"></i> Appending...';

        try {
            const resp = await fetch('/payment/database/append-row', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ raw_text: text })
            });
            const data = await resp.json();
            btn.disabled = false;
            btn.innerHTML = '<i class="fa-solid fa-check me-1"></i> Append to Database';

            if (data.success) {
                st.className = 'small mb-2 text-success fw-bold';
                st.textContent = data.message || 'Row(s) successfully appended!';
                setTimeout(() => {
                    const m = bootstrap.Modal.getInstance(document.getElementById('pasteRecordModal'));
                    if (m) m.hide();
                    location.reload();
                }, 1000);
            } else {
                st.className = 'small mb-2 text-danger fw-bold';
                st.textContent = data.error || 'Failed to append row(s).';
            }
        } catch (e) {
            btn.disabled = false;
            btn.innerHTML = '<i class="fa-solid fa-check me-1"></i> Append to Database';
            st.className = 'small mb-2 text-danger fw-bold';
            st.textContent = 'Network or server error appending row: ' + e.message;
        }
    }


    function selectActiveRecord(rec) {
        if (!rec) return;
        activeVoucherRecord = rec;

        // Populate Card Metrics (single summary; full details live in the database table below)
        document.getElementById('cardCompName').textContent = rec.company_name;
        document.getElementById('cardTargetAmt').textContent = rec.amount_formatted;
        const formatBadge = document.getElementById('cardFormatBadge');
        if (formatBadge) formatBadge.textContent = rec.payment_type || 'FTR';

        // Check Date: Today's LOCAL date by default (User requirement: "date holo jedin generate korbo oitai hbe").
        // Using the local calendar date (not UTC) keeps early-morning Dhaka runs on the correct day.
        const now = new Date();
        const todayYmd = new Date(now.getTime() - now.getTimezoneOffset() * 60000).toISOString().slice(0, 10).replace(/-/g, '');
        let initialDate = todayYmd;
        currentPostingDate = initialDate;
        document.getElementById('modalOpFormat').value = rec.payment_type;
        const modalCheckDate = document.getElementById('modalCheckDateDisplay');
        if (modalCheckDate) modalCheckDate.textContent = initialDate;

        // Populate Comprehensive Database Record Table (All 19 Columns)
        const raw = rec.raw_record || {};
        const safe = (val, fb = '-') => (val !== undefined && val !== null && String(val).trim() !== '' && String(val).toLowerCase() !== 'nan') ? String(val).trim() : fb;

        if (document.getElementById('dbFieldCompany')) document.getElementById('dbFieldCompany').textContent = safe(rec.company_name || raw['COMPANY NAME']);
        if (document.getElementById('dbFieldAmount')) document.getElementById('dbFieldAmount').textContent = rec.amount_formatted || ('BDT ' + safe(raw['CHQ Amount']));
        if (document.getElementById('dbFieldAccNo')) document.getElementById('dbFieldAccNo').textContent = safe(rec.account_no || raw['A.C NO']);
        if (document.getElementById('dbFieldChqNo')) document.getElementById('dbFieldChqNo').textContent = safe(rec.chq_no || raw['CHQ NO']);
        if (document.getElementById('dbFieldPaymentType')) document.getElementById('dbFieldPaymentType').textContent = safe(rec.payment_type || raw['PAYMENT TYPE']);
        if (document.getElementById('dbFieldWic')) document.getElementById('dbFieldWic').textContent = safe(rec.source_wic || raw['SOURCE/WIC']);
        if (document.getElementById('dbFieldIssueBank')) document.getElementById('dbFieldIssueBank').textContent = safe(rec.issue_bank || raw['ISSUE BANK']);
        if (document.getElementById('dbFieldDepositBank')) document.getElementById('dbFieldDepositBank').textContent = safe(rec.deposit_bank || raw['DEPOSITED BANK']);
        if (document.getElementById('dbFieldReceivingDate')) document.getElementById('dbFieldReceivingDate').textContent = safe(raw['RECEIVING DATE']);
        if (document.getElementById('dbFieldCqDate')) document.getElementById('dbFieldCqDate').textContent = safe(raw['CQ/ DATE'] || raw['CQ/ DATE ']);
        if (document.getElementById('dbFieldDepositedDate')) document.getElementById('dbFieldDepositedDate').textContent = safe(raw['DEPOSITED DATE']);
        if (document.getElementById('dbFieldClearedDate')) document.getElementById('dbFieldClearedDate').textContent = safe(raw['CLEARED DATE'], 'N/A');
        if (document.getElementById('dbFieldPostingDate')) document.getElementById('dbFieldPostingDate').textContent = safe(raw['POSTING DATE'], 'N/A');
        
        const pStatus = safe(raw['POSTING STATUS'], 'PENDING');
        const statusBadgeClass = pStatus.toUpperCase() === 'POSTED' ? 'badge bg-success text-white' : 'badge bg-warning-subtle text-warning border border-warning-subtle';
        if (document.getElementById('dbFieldPostingStatus')) {
            document.getElementById('dbFieldPostingStatus').innerHTML = `<span class="${statusBadgeClass}">${pStatus}</span>`;
        }

        if (document.getElementById('dbFieldBreakdownRec')) document.getElementById('dbFieldBreakdownRec').textContent = safe(raw['BREAKDOWN REC'], 'YES');
        if (document.getElementById('dbFieldAitTax')) document.getElementById('dbFieldAitTax').textContent = safe(raw['AIT / TAX'], 'NO');
        if (document.getElementById('dbFieldUpdateAmount')) document.getElementById('dbFieldUpdateAmount').textContent = safe(raw['UPDATE AMOUNT'], 'N/A');
        if (document.getElementById('dbFieldUpdatedBy')) document.getElementById('dbFieldUpdatedBy').textContent = safe(raw['PAYMENT UPDATE BY'], 'N/A');
        if (document.getElementById('dbFieldRemarks')) document.getElementById('dbFieldRemarks').textContent = safe(raw['REMARK'] || raw['Author Code'], 'N/A');

        // Update Modal Subtitle & Variance
        updateModalHeader();
        recalcModalVariance();
    }

    function updateModalHeader() {
        if (!activeVoucherRecord) return;
        const rec = activeVoucherRecord;
        const ref = rec.chq_no ? `CHQ ${rec.chq_no}` : (rec.account_no ? `A/C ${rec.account_no}` : '');
        const subtitle = document.getElementById('modalVoucherSubtitle');
        if (subtitle) subtitle.textContent = ref ? `${rec.company_name} • ${ref}` : (rec.company_name || '');
        const target = document.getElementById('modalTargetDisplay');
        if (target) target.textContent = rec.amount_formatted || 'BDT 0.00';
    }

    function syncFormatUi(fmt) {
        const modalSelect = document.getElementById('modalOpFormat');
        if (modalSelect && fmt) modalSelect.value = fmt;
        const badge = document.getElementById('cardFormatBadge');
        if (badge && fmt) badge.textContent = fmt;
    }

    function handleFormatChange(fmt) {
        if (activeVoucherRecord) {
            activeVoucherRecord.payment_type = fmt;
            syncFormatUi(fmt);
            updateModalHeader();
        }
    }

    function handleModalFormatChange(fmt) {
        if (activeVoucherRecord) {
            activeVoucherRecord.payment_type = fmt;
            syncFormatUi(fmt);
            updateModalHeader();
        }
    }

    function downloadCurrentFormatTemplate() {
        const fmt = (activeVoucherRecord && activeVoucherRecord.payment_type)
            || document.getElementById('modalOpFormat')?.value
            || 'FTR';
        window.location.href = `${window.PAYMENT_API.templateFormat}${fmt}`;
    }

    function refreshCurrentVoucher() {
        if (activeVoucherRecord && activeVoucherRecord.amount) {
            performAmountSearch(String(activeVoucherRecord.amount));
        }
    }

    function resetBreakdownModalState() {
        currentWorksheetRows = [];
        currentBreakdownFile = null;
        breakdownFileColumns = [];
        breakdownMapping = { msisdn: '', amount: '', account: '', remarks: '' };
        breakdownAmountColumn = '';
        selectedExportPaymentColumn = '';

        const fileInput = document.getElementById('modalFileInput');
        if (fileInput) fileInput.value = '';
        const pasteWrap = document.getElementById('modalPasteWrap');
        if (pasteWrap) pasteWrap.classList.add('d-none');
        const pasteInput = document.getElementById('modalPasteInput');
        if (pasteInput) pasteInput.value = '';

        const mappingPanel = document.getElementById('breakdownColumnMapping');
        if (mappingPanel) mappingPanel.classList.add('d-none');
        ['breakdownMapMsisdn', 'breakdownMapAmount', 'breakdownMapAccount', 'breakdownMapRemarks'].forEach(id => {
            const el = document.getElementById(id);
            if (el) el.innerHTML = '';
        });

        const exportWrap = document.getElementById('breakdownPaymentColumnWrap');
        if (exportWrap) exportWrap.classList.add('d-none');
        const exportSelect = document.getElementById('breakdownPaymentColumn');
        if (exportSelect) exportSelect.innerHTML = '';

        const dropzone = document.getElementById('modalDropzone');
        if (dropzone) dropzone.classList.remove('dragover');
        const varianceMessage = document.getElementById('varianceBlockMessage');
        if (varianceMessage) {
            varianceMessage.textContent = '';
            varianceMessage.classList.add('d-none');
        }

        // Renders the empty table, resets "0 rows", "Awaiting File" and the breakdown total.
        renderModalTable();
    }

    // Modal Launcher
    function openBreakdownModalDirect() {
        if (!activeVoucherRecord) return;
        // Every new payment update starts clean; previous rows/file/mapping never leak in.
        resetBreakdownModalState();
        syncFormatUi(activeVoucherRecord.payment_type || 'FTR');
        const dateEl = document.getElementById('modalCheckDateDisplay');
        if (dateEl) {
            const nowLocal = new Date();
            const localYmd = new Date(nowLocal.getTime() - nowLocal.getTimezoneOffset() * 60000).toISOString().slice(0, 10).replace(/-/g, '');
            dateEl.textContent = currentPostingDate || localYmd;
        }
        updateModalHeader();
        if (!breakdownModalInstance) {
            breakdownModalInstance = new bootstrap.Modal(document.getElementById('breakdownDirectModal'));
        }
        breakdownModalInstance.show();
    }

    function toggleModalPasteWrap() {
        const w = document.getElementById('modalPasteWrap');
        w.classList.toggle('d-none');
    }

    // Drag & Drop in Modal
    function modalDragOver(e) {
        e.preventDefault();
        e.stopPropagation();
        document.getElementById('modalDropzone').classList.add('dragover');
    }
    function modalDragLeave(e) {
        e.preventDefault();
        e.stopPropagation();
        document.getElementById('modalDropzone').classList.remove('dragover');
    }
    function modalDrop(e) {
        e.preventDefault();
        e.stopPropagation();
        document.getElementById('modalDropzone').classList.remove('dragover');
        if (e.dataTransfer && e.dataTransfer.files.length) {
            handleModalFileSelect(e.dataTransfer.files);
        }
    }

    async function handleModalFileSelect(files) {
        if (!files || !files.length) return;
        const file = files[0];
        // Clear any previous upload before parsing the new file so stale rows never linger.
        resetBreakdownModalState();
        currentBreakdownFile = file;

        const formData = new FormData();
        formData.append('file', file);
        formData.append('target_amount', activeVoucherRecord ? activeVoucherRecord.amount : 0);

        try {
            const resp = await fetch(`${window.PAYMENT_API.parseBreakdown}`, {
                method: 'POST',
                body: formData,
            });
            const data = await resp.json();
            if (data.success) {
                currentWorksheetRows = data.rows || [];
                renderModalTable();
                persistBreakdownPreview(data);
                renderBreakdownColumnMapping(
                    data.breakdown_columns || data.available_columns || [],
                    data.column_mapping || {},
                    data.detected_amount_column || data.amount_column || ''
                );
                recalcModalVariance();
            } else {
                showToast('Could not parse breakdown file: ' + (data.error || 'Unknown error'));
            }
        } catch (e) {
            console.error('File parsing error:', e);
            showToast('Upload error. Please try again.');
        }
    }

    function findMappedColumn(columns, terms) {
        const normalized = columns.map(c => ({ raw: c, key: String(c).trim().toLowerCase().replace(/[^a-z0-9]/g, '') }));
        for (const term of terms) {
            const key = term.toLowerCase().replace(/[^a-z0-9]/g, '');
            const match = normalized.find(c => c.key === key || c.key.includes(key));
            if (match) return match.raw;
        }
        return '';
    }

    function persistBreakdownPreview(data) {
        try {
            const columns = data.breakdown_columns || data.available_columns || [];
            if (Array.isArray(columns) && columns.length) {
                localStorage.setItem('payment_breakdown_columns', JSON.stringify(columns));
            }
            const first = (data.rows || [])[0];
            const sample = first && (first.column_values || first);
            if (sample && typeof sample === 'object') {
                localStorage.setItem('payment_breakdown_sample', JSON.stringify(sample));
            }
        } catch (e) {
            // Local storage is a convenience only; ignore unavailable/quota errors.
        }
    }

    function renderBreakdownColumnMapping(columns, existingMapping, preferredExportColumn) {
        const cleanColumns = Array.isArray(columns)
            ? columns.map(c => String(c)).filter((c, idx, arr) => c && arr.indexOf(c) === idx)
            : [];
        const exportWrap = document.getElementById('breakdownPaymentColumnWrap');
        const exportSelect = document.getElementById('breakdownPaymentColumn');
        if (!cleanColumns.length) {
            if (exportWrap) exportWrap.classList.add('d-none');
            return;
        }
        const prevAmountColumn = breakdownAmountColumn;
        breakdownFileColumns = cleanColumns;
        const incoming = existingMapping && typeof existingMapping === 'object' ? existingMapping : {};
        breakdownMapping = {
            msisdn: incoming.msisdn || '',
            amount: incoming.amount || '',
            account: incoming.account || '',
            remarks: incoming.remarks || '',
        };

        const panel = document.getElementById('breakdownColumnMapping');
        if (panel) panel.classList.remove('d-none');

        const options = (selected, allowBlank) => {
            const none = allowBlank ? '<option value="">None / Not Available</option>' : '';
            return none + cleanColumns.map(col =>
                `<option value="${escapeHtml(col)}" ${col === selected ? 'selected' : ''}>${escapeHtml(col)}</option>`
            ).join('');
        };

        const msisdn = breakdownMapping.msisdn || findMappedColumn(cleanColumns, ['msisdn', 'mobile number', 'mobile', 'phone number']);
        const amount = breakdownMapping.amount || findMappedColumn(cleanColumns, ['payment amount', 'total payable amount', 'payable amount', 'amount', 'bdt']);
        const account = breakdownMapping.account || findMappedColumn(cleanColumns, ['account number', 'master account', 'account no', 'account']);
        const remarks = breakdownMapping.remarks || findMappedColumn(cleanColumns, ['remarks', 'remark', 'customer name', 'narration']);
        breakdownMapping = { msisdn, amount, account, remarks };
        breakdownAmountColumn = amount || '';

        const msisdnEl = document.getElementById('breakdownMapMsisdn');
        const amountEl = document.getElementById('breakdownMapAmount');
        const accountEl = document.getElementById('breakdownMapAccount');
        const remarksEl = document.getElementById('breakdownMapRemarks');
        if (msisdnEl) msisdnEl.innerHTML = options(msisdn, false);
        if (amountEl) amountEl.innerHTML = options(amount, false);
        if (accountEl) accountEl.innerHTML = options(account, true);
        if (remarksEl) remarksEl.innerHTML = options(remarks, true);

        if (exportWrap && exportSelect) {
            exportWrap.classList.remove('d-none');
            let exportCol = '';
            if (preferredExportColumn && cleanColumns.includes(preferredExportColumn)) {
                exportCol = preferredExportColumn;
            } else if (selectedExportPaymentColumn && cleanColumns.includes(selectedExportPaymentColumn) && selectedExportPaymentColumn !== prevAmountColumn) {
                exportCol = selectedExportPaymentColumn;
            } else {
                exportCol = breakdownAmountColumn || cleanColumns[0] || '';
            }
            selectedExportPaymentColumn = exportCol;
            exportSelect.innerHTML = cleanColumns.map(col =>
                `<option value="${escapeHtml(col)}" ${col === exportCol ? 'selected' : ''}>${escapeHtml(col)}</option>`
            ).join('');
        }
    }

    function handleExportPaymentColumnChange(val) {
        selectedExportPaymentColumn = val || '';
    }

    async function applyBreakdownColumnMapping() {
        breakdownMapping = {
            msisdn: document.getElementById('breakdownMapMsisdn')?.value || '',
            amount: document.getElementById('breakdownMapAmount')?.value || '',
            account: document.getElementById('breakdownMapAccount')?.value || '',
            remarks: document.getElementById('breakdownMapRemarks')?.value || '',
        };
        const prevExportCol = selectedExportPaymentColumn;
        const prevMatchedCol = breakdownAmountColumn;
        const keepExportCol = prevExportCol && prevExportCol !== prevMatchedCol ? prevExportCol : '';

        try {
            if (currentBreakdownFile) {
                const formData = new FormData();
                formData.append('file', currentBreakdownFile);
                formData.append('target_amount', activeVoucherRecord ? activeVoucherRecord.amount : 0);
                formData.append('column_mapping', JSON.stringify(breakdownMapping));
                const resp = await fetch(`${window.PAYMENT_API.parseBreakdown}`, { method: 'POST', body: formData });
                const data = await resp.json();
                if (data.success) {
                    currentWorksheetRows = data.rows || [];
                    renderModalTable();
                    persistBreakdownPreview(data);
                    renderBreakdownColumnMapping(
                        data.breakdown_columns || data.available_columns || breakdownFileColumns,
                        data.column_mapping || breakdownMapping,
                        keepExportCol || data.detected_amount_column || data.amount_column || ''
                    );
                    recalcModalVariance();
                    showToast(`Mapped ${data.count} breakdown rows.`);
                } else {
                    showToast(data.error || 'Could not apply breakdown mapping.');
                }
            } else {
                const text = document.getElementById('modalPasteInput')?.value || '';
                if (text.trim()) await parseModalPasted(keepExportCol);
            }
        } catch (e) {
            console.error(e);
            showToast('Could not apply column mapping.');
        }
    }

    async function parseModalPasted(preferredExportColumn = '') {
        const text = document.getElementById('modalPasteInput').value;
        if (!text.trim()) {
            showToast('Please paste spreadsheet rows first.');
            return;
        }
        selectedExportPaymentColumn = preferredExportColumn || '';
        breakdownAmountColumn = '';
        currentWorksheetRows = [];
        renderModalTable();
        const mappingPanel = document.getElementById('breakdownColumnMapping');
        if (mappingPanel) mappingPanel.classList.add('d-none');
        const exportWrap = document.getElementById('breakdownPaymentColumnWrap');
        if (exportWrap) exportWrap.classList.add('d-none');

        try {
            const resp = await fetch(`${window.PAYMENT_API.parseBreakdown}`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    text: text,
                    target_amount: activeVoucherRecord ? activeVoucherRecord.amount : 0,
                    column_mapping: breakdownMapping,
                }),
            });
            const data = await resp.json();
            if (data.success) {
                currentWorksheetRows = data.rows || [];
                renderModalTable();
                renderBreakdownColumnMapping(
                    data.breakdown_columns || data.available_columns || [],
                    data.column_mapping || {},
                    preferredExportColumn || data.detected_amount_column || data.amount_column || ''
                );
                recalcModalVariance();
                document.getElementById('modalPasteWrap').classList.add('d-none');
            } else {
                showToast('Could not parse pasted cells: ' + (data.error || 'Unknown error'));
            }
        } catch (e) {
            console.error('Paste parsing error:', e);
        }
    }

    // Inline Table Rendering with Edit & Add Row support
    function renderModalTable() {
        const tbody = document.getElementById('modalTableBody');
        tbody.innerHTML = '';

        if (!currentWorksheetRows.length) {
            tbody.innerHTML = `
                <tr>
                    <td colspan="5" class="text-center py-4 text-muted">
                        No breakdown records loaded yet. Drop an Excel file above, paste cells, or click "+ Add Row".
                    </td>
                </tr>
            `;
            document.getElementById('modalLoadedRowsCount').textContent = '0 rows';
            recalcModalVariance();
            return;
        }

        document.getElementById('modalLoadedRowsCount').textContent = `${currentWorksheetRows.length} rows loaded`;
        currentWorksheetRows.forEach((row, idx) => {
            const tr = document.createElement('tr');
            tr.innerHTML = `
                <td class="text-center text-muted fw-bold align-middle">${idx + 1}</td>
                <td>
                    <input type="text" class="form-control form-control-sm font-monospace fw-bold" value="${escapeHtml(row.msisdn || '')}" placeholder="e.g. 8801844221919" oninput="updateRowMsisdn(${idx}, this.value)">
                </td>
                <td>
                    <input type="number" step="0.01" class="form-control form-control-sm metric-mono text-end fw-bold text-danger" value="${escapeHtml(row.amount !== undefined ? row.amount : '')}" placeholder="0.00" oninput="updateRowAmount(${idx}, this.value)">
                </td>
                <td>
                    <input type="text" class="form-control form-control-sm text-secondary" value="${escapeHtml(row.remarks || '')}" placeholder="Remarks" oninput="updateRowRemarks(${idx}, this.value)">
                </td>
                <td class="text-center align-middle">
                    <button type="button" class="btn btn-outline-danger btn-xs py-1 px-2" onclick="deleteModalRow(${idx})" title="Delete row">
                        <i class="fa-solid fa-trash-can"></i>
                    </button>
                </td>
            `;
            tbody.appendChild(tr);
        });

        recalcModalVariance();
    }

    function updateRowMsisdn(idx, val) {
        if (currentWorksheetRows[idx]) {
            currentWorksheetRows[idx].msisdn = val.trim();
        }
    }

    function updateRowAmount(idx, val) {
        if (currentWorksheetRows[idx]) {
            currentWorksheetRows[idx].amount = parseFloat(val) || 0;
            recalcModalVariance();
        }
    }

    function updateRowRemarks(idx, val) {
        if (currentWorksheetRows[idx]) {
            currentWorksheetRows[idx].remarks = val;
        }
    }

    function addNewBreakdownRow() {
        currentWorksheetRows.push({
            msisdn: '',
            amount: 0,
            remarks: ''
        });
        renderModalTable();
        const container = document.getElementById('modalTableContainer');
        if (container) container.scrollTop = container.scrollHeight;
    }

    function deleteModalRow(idx) {
        currentWorksheetRows.splice(idx, 1);
        renderModalTable();
    }

    function updateBreakdownWorkflowSteps(isBalanced) {
        const hasRows = currentWorksheetRows.length > 0;
        const hasMapping = !currentBreakdownFile || Boolean(breakdownMapping.msisdn && breakdownMapping.amount);
        const activeStep = !hasRows ? 0 : !hasMapping ? 1 : isBalanced ? 3 : 2;
        const steps = [
            document.getElementById('breakdownStepUpload'),
            document.getElementById('breakdownStepMapping'),
            document.getElementById('breakdownStepReview'),
            document.getElementById('breakdownStepReconcile'),
        ];
        steps.forEach((step, index) => {
            if (!step) return;
            step.classList.toggle('is-active', index === activeStep);
            step.classList.toggle('is-done', index < activeStep);
            if (index === activeStep) step.setAttribute('aria-current', 'step');
            else step.removeAttribute('aria-current');
        });
    }

    // Real-time Variance Calculation
    function recalcModalVariance() {
        const targetAmt = activeVoucherRecord ? (Number(activeVoucherRecord.amount) || 0) : 0;
        const totalBreakdown = currentWorksheetRows.reduce((sum, r) => sum + (Number(r.amount) || 0), 0);
        const variance = targetAmt - totalBreakdown;
        const isBalanced = Math.abs(variance) < 0.01;

        document.getElementById('modalTargetDisplay').textContent = `BDT ${targetAmt.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
        document.getElementById('modalBreakdownDisplay').textContent = `BDT ${totalBreakdown.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;

        const pill = document.getElementById('modalStatusPill');
        if (currentWorksheetRows.length === 0) {
            pill.className = 'badge bg-secondary text-white py-1 px-2';
            pill.textContent = 'Awaiting File';
        } else if (isBalanced) {
            pill.className = 'badge bg-success text-white py-1 px-2';
            pill.innerHTML = '<i class="fa-solid fa-circle-check me-1" aria-hidden="true"></i> Balanced (0.00)';
        } else {
            pill.className = 'badge bg-danger text-white py-1 px-2';
            pill.innerHTML = `<i class="fa-solid fa-triangle-exclamation me-1" aria-hidden="true"></i> Diff: BDT ${variance.toFixed(2)}`;
        }

        const processButton = document.getElementById('btnModalProcess');
        if (processButton) processButton.disabled = !currentWorksheetRows.length || !isBalanced;
        const blockMessage = document.getElementById('varianceBlockMessage');
        if (blockMessage) {
            if (currentWorksheetRows.length && !isBalanced) {
                blockMessage.textContent = `Export blocked until the totals match. Difference: BDT ${variance.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}.`;
                blockMessage.classList.remove('d-none');
            } else {
                blockMessage.textContent = '';
                blockMessage.classList.add('d-none');
            }
        }
        updateBreakdownWorkflowSteps(isBalanced);
    }

    // Generate Production Excel Output
    async function executeGenerationDirect() {
        if (!activeVoucherRecord) return;
        if (!currentWorksheetRows.length) {
            showToast('Please upload a breakdown spreadsheet (.xlsx, .csv) or add rows first.');
            return;
        }
        const validRows = currentWorksheetRows.filter(r => r.msisdn && r.msisdn.trim() !== '' && !r.msisdn.toLowerCase().includes('total'));
        const targetAmount = Number(activeVoucherRecord.amount);
        const breakdownTotal = validRows.reduce((sum, row) => sum + Number(row.amount), 0);
        if (!validRows.length || !Number.isFinite(targetAmount) || validRows.some(row => !Number.isFinite(Number(row.amount))) || Math.abs(breakdownTotal - targetAmount) >= 0.01) {
            const blockMessage = document.getElementById('varianceBlockMessage');
            if (blockMessage) {
                blockMessage.textContent = !validRows.length
                    ? 'Export blocked: add at least one row with an MSISDN before exporting.'
                    : 'Export blocked: the breakdown total does not match the selected voucher amount. Correct the rows and try again.';
                blockMessage.classList.remove('d-none');
            }
            return;
        }
        try {
            if (localStorage.getItem('payment_rules_dirty') === '1') {
                const proceed = await showConfirmModal(
                    'Rules Studio has unsaved changes. Export uses the last saved rules. Save your Rules Studio changes first if you want this export to use them.',
                    { title: 'Unsaved Rules Studio Changes', confirmText: 'Continue export', variant: 'warning' }
                );
                if (!proceed) return;
            }
        } catch (e) {
            // If storage is unavailable, continue without the extra warning.
        }

        const btn = document.getElementById('btnModalProcess');
        const origText = btn.innerHTML;
        btn.disabled = true;
        btn.innerHTML = '<i class="fa-solid fa-spinner fa-spin me-1"></i> Generating Production Excel...';

        const selectedFormat = document.getElementById('modalOpFormat').value;
        const checkDate = currentPostingDate
            || document.getElementById('modalCheckDateDisplay')?.textContent
            || '';

        const paymentHeader = {
            ...activeVoucherRecord,
            payment_type: selectedFormat,
        };

        try {
            const resp = await fetch(`${window.PAYMENT_API.generateBatch}`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    payment_info: paymentHeader,
                    breakdown_rows: validRows,
                    posting_date: checkDate || null,
                    payment_column: selectedExportPaymentColumn || undefined,
                    matched_amount_column: breakdownAmountColumn || undefined,
                    workbook_style: document.getElementById('paymentWorkbookStyle')?.value === 'plain' ? 'plain' : paymentDownloadStyle,
                }),
            });
            const data = await resp.json();

            if (data.success && data.download_url) {
                window.location.href = data.download_url;
                if (breakdownModalInstance) breakdownModalInstance.hide();
                resetBreakdownModalState();
                showToast(`Success! Generated ${data.filename} (${data.summary.record_count} MSISDNs in ${selectedFormat} format). Download started!`);
            } else if (resp.status === 409) {
                const blockMessage = document.getElementById('varianceBlockMessage');
                if (blockMessage) {
                    blockMessage.textContent = data.error || 'Export blocked because the totals do not match.';
                    blockMessage.classList.remove('d-none');
                }
            } else {
                showToast('Generation failed: ' + (data.error || 'Unknown error'));
            }
        } catch (e) {
            console.error('Generation error:', e);
            const blockMessage = document.getElementById('varianceBlockMessage');
            if (blockMessage) {
                blockMessage.textContent = 'Could not verify the export. Check your connection and try again.';
                blockMessage.classList.remove('d-none');
            }
            showToast('Error generating batch.');
        } finally {
            btn.disabled = false;
            btn.innerHTML = origText;
        }
    }

    // Initialize Payment Update page-specific state on load
    document.addEventListener('DOMContentLoaded', () => {
        if (document.getElementById('activeVoucherCard')) {
            selectActiveRecord(activeVoucherRecord);
        }
    });
