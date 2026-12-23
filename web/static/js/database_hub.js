// Tab Switching Management
    function switchDatabaseTab(tab) {
        const tabHub = document.getElementById('tabBtnHub');
        const tabIr = document.getElementById('tabBtnIrStatus');
        const panelHub = document.getElementById('panelDbHub');
        const panelIr = document.getElementById('panelIrStatus');

        if (tab === 'ir-status') {
            tabHub.classList.remove('active');
            tabIr.classList.add('active');
            panelHub.classList.add('d-none');
            panelIr.classList.remove('d-none');
            window.history.replaceState(null, '', '?tab=ir-status');
        } else {
            tabIr.classList.remove('active');
            tabHub.classList.add('active');
            panelIr.classList.add('d-none');
            panelHub.classList.remove('d-none');
            window.history.replaceState(null, '', '?tab=hub');
        }
    }

    // Sub-mode switching inside IR Status: Single vs Bulk
    function switchIrSubMode(mode) {
        const btnSingle = document.getElementById('btnSubSingle');
        const btnBulk = document.getElementById('btnSubBulk');
        const badge = document.getElementById('irModeBadge');
        const singleContainer = document.getElementById('irSingleModeContainer');
        const bulkContainer = document.getElementById('irBulkModeContainer');

        if (mode === 'bulk') {
            btnSingle.className = 'btn btn-sm btn-outline-secondary fw-semibold';
            btnBulk.className = 'btn btn-sm btn-primary fw-semibold shadow-sm';
            badge.textContent = 'Multiple Bulk Mode';
            singleContainer.classList.add('d-none');
            bulkContainer.classList.remove('d-none');
        } else {
            btnBulk.className = 'btn btn-sm btn-outline-secondary fw-semibold';
            btnSingle.className = 'btn btn-sm btn-primary fw-semibold shadow-sm';
            badge.textContent = 'Single Mode';
            bulkContainer.classList.add('d-none');
            singleContainer.classList.remove('d-none');
        }
    }

    // Password Management
    function saveDatabaseBrandPassword(brand) {
        const inputId = brand === 'robi' ? 'pwdRobiInput' : 'pwdAirtelInput';
        const password = document.getElementById(inputId).value.trim();
        fetch('/database/set-brand-password', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json', 'X-Requested-With': 'XMLHttpRequest' },
            body: JSON.stringify({ brand, password })
        })
        .then(res => res.json())
        .then(data => {
            if (data.success) {
                showToast(`Password for ${brand.toUpperCase()} saved successfully!`);
            } else {
                showToast(`Failed: ${data.message || 'Unknown error'}`);
            }
        })
        .catch(err => showToast('Network error saving password: ' + err.message));
    }

    function saveDatabaseMasterPassword() {
        const password = document.getElementById('pwdMasterInput').value.trim();
        fetch('/database/set-excel-password', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json', 'X-Requested-With': 'XMLHttpRequest' },
            body: JSON.stringify({ password })
        })
        .then(res => res.json())
        .then(data => {
            if (data.success) {
                showToast('Master Password saved! Database re-merging will now encrypt Database.xlsx with this password.');
            } else {
                showToast(`Failed: ${data.message || 'Unknown error'}`);
            }
        })
        .catch(err => showToast('Network error saving master password: ' + err.message));
    }

    // Database Hub Search
    function handleDatabaseSearch(e) {
        if (e.key === 'Enter') {
            e.preventDefault();
            executeDatabaseSearch();
        }
    }

    function executeDatabaseSearch() {
        const val = document.getElementById('inputDbSearch').value.trim().toLowerCase();
        const rows = document.querySelectorAll('#tbodyDatabasePreview tr');
        rows.forEach(tr => {
            const text = tr.textContent.toLowerCase();
            tr.style.display = (!val || text.indexOf(val) !== -1) ? '' : 'none';
        });
    }

    // ========================================================================
    // IR STATUS: REAL-TIME CALCULATION & AUTO-POPULATION LOGIC
    // ========================================================================

    function handleBalanceCalc() {
        const bal = parseFloat(document.getElementById('fieldCurrentBalance').value) || 0;
        const unb = parseFloat(document.getElementById('fieldUnbilled').value) || 0;
        const total = bal + unb;
        document.getElementById('fieldExposure').value = total % 1 === 0 ? total.toString() : total.toFixed(4).replace(/0+$/, '').replace(/\.$/, '');
        updateEmailPreamble();
    }

    function handleLimitCalc() {
        const init = parseFloat(document.getElementById('fieldInitialLimit').value) || 0;
        const dep = parseFloat(document.getElementById('fieldDeposit').value) || 0;
        document.getElementById('fieldTotalLimit').value = (init + dep).toString();
    }

    function handleExpiryChange() {
        const exp = document.getElementById('fieldExpiry').value.trim();
        const isExp = isExpiryExpired(exp);
        const cardNo = (document.getElementById('fieldCardNo').value || '').trim().toLowerCase();

        if (!cardNo || cardNo === 'single app' || cardNo === 'n/a') {
            document.getElementById('fieldCardStatus').value = 'Single App';
        } else if (isExp) {
            document.getElementById('fieldCardStatus').value = 'Card Expired';
        } else {
            document.getElementById('fieldCardStatus').value = 'Active';
        }
        updateEmailPreamble();
    }

    function isExpiryExpired(expStr) {
        if (!expStr || expStr === 'N/A') return false;
        const digits = expStr.replace(/\D/g, '');
        if (digits.length < 4) return false;

        const now = new Date();
        const curYear = now.getFullYear();
        const curMonth = now.getMonth() + 1;

        let m = 0, y = 0;
        const firstTwo = parseInt(digits.slice(0, 2), 10);
        const lastTwo = parseInt(digits.slice(2, 4), 10);

        if (firstTwo >= 1 && firstTwo <= 12) {
            m = firstTwo;
            y = 2000 + lastTwo;
        } else if (lastTwo >= 1 && lastTwo <= 12) {
            m = lastTwo;
            y = 2000 + firstTwo;
        } else {
            return false;
        }

        if (y < curYear) return true;
        if (y === curYear && m < curMonth) return true;
        return false;
    }

    // Dynamic Customizable Email Preamble Box
    function updateEmailPreamble() {
        const exposureVal = parseFloat(document.getElementById('fieldExposure').value) || 0;
        const cardStatus = (document.getElementById('fieldCardStatus').value || '').trim().toLowerCase();
        const isExp = cardStatus === 'card expired' || isExpiryExpired(document.getElementById('fieldExpiry').value);

        let dueLine = '';
        if (exposureVal > 0) {
            const rawExp = document.getElementById('fieldExposure').value.trim();
            dueLine = `IR due bill BDT  ${rawExp} . Please arrange to clear IR due bill`;
        } else {
            dueLine = `No IR due bill found.`;
        }

        if (isExp) {
            dueLine += ` Please update the card information.`;
        }

        const fullPreamble = `Dear Concern,
Please have the IR status .
${dueLine}
Ref:`;
        document.getElementById('emailPreambleText').value = fullPreamble;
    }

    function quickFillMsisdn(val) {
        document.getElementById('inputMsisdn').value = val;
        fetchMsisdnDetails();
    }

    function clearMsisdnSearch() {
        document.getElementById('inputMsisdn').value = '';
        const badge = document.getElementById('lookupStatusBadge');
        if (badge) {
            badge.className = 'badge bg-light text-secondary border';
            badge.innerHTML = 'Ready';
        }
    }

    // Lookup MSISDN in Database.xlsx
    function fetchMsisdnDetails() {
        const input = document.getElementById('inputMsisdn');
        const query = input.value.trim();
        if (!query) {
            showToast('Please enter an MSISDN or Account # to lookup.');
            return;
        }

        const btn = document.getElementById('btnFetchMsisdn');
        const badge = document.getElementById('lookupStatusBadge');
        if (btn) btn.disabled = true;
        if (badge) {
            badge.className = 'badge bg-primary-subtle text-primary border border-primary-subtle';
            badge.innerHTML = '<i class="fa-solid fa-spinner fa-spin me-1"></i> Searching...';
        }

        fetch(`/database/api/lookup-msisdn?msisdn=${encodeURIComponent(query)}`)
            .then(res => res.json())
            .then(data => {
                if (btn) btn.disabled = false;
                if (data.found) {
                    if (badge) {
                        badge.className = 'badge bg-success-subtle text-success border border-success-subtle';
                        badge.innerHTML = `<i class="fa-solid fa-circle-check me-1"></i> Found (${data.brand || 'Database'})`;
                    }

                    document.getElementById('fieldMsisdn').value = data.msisdn || query;
                    document.getElementById('fieldCompany').value = data.company_name || data.account_name || 'N/A';

                    // Card details & Single App logic
                    const cardNoVal = data.card_no_display || data.card_no || '';
                    if (!cardNoVal || cardNoVal.toLowerCase() === 'single app' || cardNoVal === 'N/A') {
                        document.getElementById('fieldCardNo').value = 'Single App';
                        document.getElementById('fieldCardStatus').value = 'Single App';
                        document.getElementById('fieldExpiry').value = 'N/A';
                        document.getElementById('fieldBank').value = 'N/A';
                    } else {
                        document.getElementById('fieldCardNo').value = cardNoVal;
                        document.getElementById('fieldExpiry').value = data.expiry || 'N/A';
                        document.getElementById('fieldBank').value = data.bank || 'N/A';
                        if (data.card_status) {
                            document.getElementById('fieldCardStatus').value = data.card_status;
                        } else if (data.card_expired) {
                            document.getElementById('fieldCardStatus').value = 'Card Expired';
                        } else {
                            document.getElementById('fieldCardStatus').value = 'Active';
                        }
                    }

                    if (data.ir_data_plan) document.getElementById('fieldDataPlan').value = data.ir_data_plan;
                    if (data.current_balance !== undefined) document.getElementById('fieldCurrentBalance').value = data.current_balance;
                    if (data.ir_unbilled !== undefined) document.getElementById('fieldUnbilled').value = data.ir_unbilled;
                    if (data.credit_exposure !== undefined) document.getElementById('fieldExposure').value = data.credit_exposure;
                    if (data.initial_credit_limit) document.getElementById('fieldInitialLimit').value = data.initial_credit_limit;
                    if (data.deposit_amount) document.getElementById('fieldDeposit').value = data.deposit_amount;
                    if (data.total_credit_limit) document.getElementById('fieldTotalLimit').value = data.total_credit_limit;
                    if (data.open_invoices !== undefined) document.getElementById('fieldOpenInvoices').value = data.open_invoices;
                    if (data.write_off_amount) document.getElementById('fieldWriteOff').value = data.write_off_amount;
                    if (data.barring_reason) document.getElementById('fieldBarringReason').value = data.barring_reason;

                    updateEmailPreamble();
                } else {
                    if (badge) {
                        badge.className = 'badge bg-warning-subtle text-dark border border-warning-subtle';
                        badge.innerHTML = `<i class="fa-solid fa-circle-exclamation me-1"></i> Not in Database (Manual Mode)`;
                    }
                    document.getElementById('fieldMsisdn').value = query;
                    document.getElementById('fieldCardNo').value = 'Single App';
                    document.getElementById('fieldCardStatus').value = 'Single App';
                    document.getElementById('fieldExpiry').value = 'N/A';
                    document.getElementById('fieldBank').value = 'N/A';
                    updateEmailPreamble();
                }
            })
            .catch(err => {
                if (btn) btn.disabled = false;
                if (badge) {
                    badge.className = 'badge bg-danger-subtle text-danger border border-danger-subtle';
                    badge.innerHTML = '<i class="fa-solid fa-triangle-exclamation me-1"></i> Lookup Error';
                }
            });
    }

    function resetIrStatusForm() {
        document.getElementById('inputMsisdn').value = '';
        const badge = document.getElementById('lookupStatusBadge');
        if (badge) {
            badge.className = 'badge bg-light text-secondary border';
            badge.innerHTML = 'Ready';
        }

        document.getElementById('fieldMsisdn').value = '8801777796811';
        document.getElementById('fieldCompany').value = 'BIN HABIB BD. LTD.';
        document.getElementById('fieldIrService').value = 'Active';
        document.getElementById('fieldHlrStatus').value = 'Active';
        document.getElementById('fieldCbsStatus').value = 'Active';
        document.getElementById('fieldDataPlan').value = 'Roam_Data_400 MB_1Day_tk139_CP';
        document.getElementById('fieldCurrentBalance').value = '1507.0575';
        document.getElementById('fieldUnbilled').value = '0';
        document.getElementById('fieldExposure').value = '1507.0575';
        document.getElementById('fieldWriteOff').value = 'N/A';
        document.getElementById('fieldInitialLimit').value = '5000';
        document.getElementById('fieldDeposit').value = '0';
        document.getElementById('fieldTotalLimit').value = '5000';
        document.getElementById('fieldCardNo').value = '**** 6588';
        document.getElementById('fieldExpiry').value = '07--25';
        document.getElementById('fieldBank').value = 'MTBL';
        document.getElementById('fieldOpenInvoices').value = '1';
        document.getElementById('fieldBarringReason').value = 'N/A';
        document.getElementById('fieldCardStatus').value = 'Card Expired';
        updateEmailPreamble();
    }

    // ========================================================================
    // OUTLOOK EMAIL & TABLE COPY / EXPORT LOGIC
    // ========================================================================

    function generateCleanHtmlTable() {
        const rows = [
            ['Ref:', ''],
            ['MSISDN', document.getElementById('fieldMsisdn').value.trim()],
            ['Company/Owner Name', document.getElementById('fieldCompany').value.trim()],
            ['IR Service Status', document.getElementById('fieldIrService').value],
            ['HLR Status (Roaming)', document.getElementById('fieldHlrStatus').value],
            ['Roaming CBS Bill Summery Status', document.getElementById('fieldCbsStatus').value],
            ['IR Data Plan', document.getElementById('fieldDataPlan').value.trim()],
            ['Current Balance BDT', document.getElementById('fieldCurrentBalance').value.trim()],
            ['IR Unbilled BDT', document.getElementById('fieldUnbilled').value.trim()],
            ['Credit Exposure BDT', document.getElementById('fieldExposure').value.trim()],
            ['Write Off Amount (If Any)', document.getElementById('fieldWriteOff').value.trim()],
            ['Initial Credit Limit', document.getElementById('fieldInitialLimit').value.trim()],
            ['Deposit Amount', document.getElementById('fieldDeposit').value.trim()],
            ['Total Credit Limit (SD+ Initial Limit)', document.getElementById('fieldTotalLimit').value.trim()],
            ['Card No', document.getElementById('fieldCardNo').value.trim()],
            ['Expiry', document.getElementById('fieldExpiry').value.trim()],
            ['Bank', document.getElementById('fieldBank').value.trim()],
            ['Number of open invoices', document.getElementById('fieldOpenInvoices').value.trim()],
            ['Barring Reason', document.getElementById('fieldBarringReason').value.trim()],
            ['Card/Deduction Status', document.getElementById('fieldCardStatus').value.trim()]
        ];

        let html = '<table style="border-collapse: collapse; font-family: Calibri, -apple-system, BlinkMacSystemFont, Arial, sans-serif; font-size: 9pt; border: 1px solid #000000; width: 100%; max-width: 650px; margin: 0 auto; background: #ffffff;">\n<tbody>\n';
        rows.forEach((r, idx) => {
            const isHeader = idx === 0;
            const paramWeight = isHeader ? 'bold' : 'normal';
            html += `  <tr>\n`;
            html += `    <td style="border: 1px solid #000000; padding: 5px 12px; font-weight: ${paramWeight}; text-align: center; width: 44%; background: #ffffff; color: #000000;">${escapeHtml(r[0])}</td>\n`;
            html += `    <td style="border: 1px solid #000000; padding: 5px 12px; font-weight: normal; text-align: center; width: 56%; background: #ffffff; color: #000000;">${escapeHtml(r[1])}</td>\n`;
            html += `  </tr>\n`;
        });
        html += '</tbody>\n</table>';
        return html;
    }

    function copyFullEmailForOutlook() {
        const preamble = document.getElementById('emailPreambleText').value.trim();
        const htmlTable = generateCleanHtmlTable();

        const html = `
            <div style="font-family: Calibri, -apple-system, BlinkMacSystemFont, Arial, sans-serif; font-size: 9pt; color: #000000; line-height: 1.45;">
                <p style="margin: 0 0 12px 0; white-space: pre-wrap; font-family: Calibri, Arial, sans-serif; font-size: 9pt; color: #000000;">${escapeHtml(preamble)}</p>
                ${htmlTable}
            </div>
        `;

        const rows = [
            ['Ref:', ''],
            ['MSISDN', document.getElementById('fieldMsisdn').value.trim()],
            ['Company/Owner Name', document.getElementById('fieldCompany').value.trim()],
            ['IR Service Status', document.getElementById('fieldIrService').value],
            ['HLR Status (Roaming)', document.getElementById('fieldHlrStatus').value],
            ['Roaming CBS Bill Summery Status', document.getElementById('fieldCbsStatus').value],
            ['IR Data Plan', document.getElementById('fieldDataPlan').value.trim()],
            ['Current Balance BDT', document.getElementById('fieldCurrentBalance').value.trim()],
            ['IR Unbilled BDT', document.getElementById('fieldUnbilled').value.trim()],
            ['Credit Exposure BDT', document.getElementById('fieldExposure').value.trim()],
            ['Write Off Amount (If Any)', document.getElementById('fieldWriteOff').value.trim()],
            ['Initial Credit Limit', document.getElementById('fieldInitialLimit').value.trim()],
            ['Deposit Amount', document.getElementById('fieldDeposit').value.trim()],
            ['Total Credit Limit (SD+ Initial Limit)', document.getElementById('fieldTotalLimit').value.trim()],
            ['Card No', document.getElementById('fieldCardNo').value.trim()],
            ['Expiry', document.getElementById('fieldExpiry').value.trim()],
            ['Bank', document.getElementById('fieldBank').value.trim()],
            ['Number of open invoices', document.getElementById('fieldOpenInvoices').value.trim()],
            ['Barring Reason', document.getElementById('fieldBarringReason').value.trim()],
            ['Card/Deduction Status', document.getElementById('fieldCardStatus').value.trim()]
        ];

        let plainText = preamble + "\n\n" + rows.map(r => `${r[0]}\t${r[1]}`).join('\n');

        if (navigator.clipboard && window.ClipboardItem) {
            const blobHtml = new Blob([html], { type: 'text/html' });
            const blobText = new Blob([plainText], { type: 'text/plain' });
            navigator.clipboard.write([
                new ClipboardItem({
                    'text/html': blobHtml,
                    'text/plain': blobText
                })
            ]).then(() => {
                showCopyFeedback('Copied Full Email & Formatted Table for Outlook!');
            }).catch(() => {
                fallbackCopy(plainText);
            });
        } else {
            fallbackCopy(plainText);
        }
    }

    function copyTsvForExcel() {
        const rows = [
            ['Ref:', ''],
            ['MSISDN', document.getElementById('fieldMsisdn').value.trim()],
            ['Company/Owner Name', document.getElementById('fieldCompany').value.trim()],
            ['IR Service Status', document.getElementById('fieldIrService').value],
            ['HLR Status (Roaming)', document.getElementById('fieldHlrStatus').value],
            ['Roaming CBS Bill Summery Status', document.getElementById('fieldCbsStatus').value],
            ['IR Data Plan', document.getElementById('fieldDataPlan').value.trim()],
            ['Current Balance BDT', document.getElementById('fieldCurrentBalance').value.trim()],
            ['IR Unbilled BDT', document.getElementById('fieldUnbilled').value.trim()],
            ['Credit Exposure BDT', document.getElementById('fieldExposure').value.trim()],
            ['Write Off Amount (If Any)', document.getElementById('fieldWriteOff').value.trim()],
            ['Initial Credit Limit', document.getElementById('fieldInitialLimit').value.trim()],
            ['Deposit Amount', document.getElementById('fieldDeposit').value.trim()],
            ['Total Credit Limit (SD+ Initial Limit)', document.getElementById('fieldTotalLimit').value.trim()],
            ['Card No', document.getElementById('fieldCardNo').value.trim()],
            ['Expiry', document.getElementById('fieldExpiry').value.trim()],
            ['Bank', document.getElementById('fieldBank').value.trim()],
            ['Number of open invoices', document.getElementById('fieldOpenInvoices').value.trim()],
            ['Barring Reason', document.getElementById('fieldBarringReason').value.trim()],
            ['Card/Deduction Status', document.getElementById('fieldCardStatus').value.trim()]
        ];

        let tsv = rows.map(r => `${r[0]}\t${r[1]}`).join('\n');
        navigator.clipboard.writeText(tsv).then(() => {
            showCopyFeedback('Copied Spec Table (TSV) for Excel!');
        }).catch(() => {
            fallbackCopy(tsv);
        });
    }

    function fallbackCopy(text) {
        const ta = document.createElement('textarea');
        ta.value = text;
        document.body.appendChild(ta);
        ta.select();
        document.execCommand('copy');
        document.body.removeChild(ta);
        showCopyFeedback('Copied to Clipboard!');
    }

    function showCopyFeedback(msg) {
        const existing = document.getElementById('toastCopyFeedback');
        if (existing) existing.remove();

        const toast = document.createElement('div');
        toast.id = 'toastCopyFeedback';
        toast.className = 'position-fixed bottom-0 end-0 p-3';
        toast.style.zIndex = '9999';
        toast.innerHTML = `
            <div class="toast align-items-center text-white bg-dark border-0 show shadow-lg" role="alert">
                <div class="d-flex">
                    <div class="toast-body fw-bold">
                        <i class="fa-solid fa-circle-check text-success me-2"></i> ${msg}
                    </div>
                    <button type="button" class="btn-close btn-close-white me-2 m-auto" data-bs-dismiss="toast"></button>
                </div>
            </div>
        `;
        document.body.appendChild(toast);
        setTimeout(() => { if (toast) toast.remove(); }, 3500);
    }

    function downloadIrStatusExcel() {
        const payload = {
            msisdn: document.getElementById('fieldMsisdn').value.trim(),
            company_name: document.getElementById('fieldCompany').value.trim(),
            ir_service_status: document.getElementById('fieldIrService').value,
            hlr_status: document.getElementById('fieldHlrStatus').value,
            cbs_status: document.getElementById('fieldCbsStatus').value,
            ir_data_plan: document.getElementById('fieldDataPlan').value.trim(),
            current_balance: document.getElementById('fieldCurrentBalance').value.trim(),
            ir_unbilled: document.getElementById('fieldUnbilled').value.trim(),
            credit_exposure: document.getElementById('fieldExposure').value.trim(),
            write_off_amount: document.getElementById('fieldWriteOff').value.trim(),
            initial_credit_limit: document.getElementById('fieldInitialLimit').value.trim(),
            deposit_amount: document.getElementById('fieldDeposit').value.trim(),
            total_credit_limit: document.getElementById('fieldTotalLimit').value.trim(),
            card_no: document.getElementById('fieldCardNo').value.trim(),
            expiry: document.getElementById('fieldExpiry').value.trim(),
            bank: document.getElementById('fieldBank').value.trim(),
            open_invoices: document.getElementById('fieldOpenInvoices').value.trim(),
            barring_reason: document.getElementById('fieldBarringReason').value.trim(),
            card_status: document.getElementById('fieldCardStatus').value.trim(),
        };

        fetch('/database/api/ir-status/download-excel', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload)
        })
        .then(res => {
            if (!res.ok) throw new Error('Download failed');
            return res.blob();
        })
        .then(blob => {
            const url = window.URL.createObjectURL(blob);
            const a = document.createElement('a');
            a.href = url;
            a.download = `IR_Status_${payload.msisdn || 'Report'}.xlsx`;
            document.body.appendChild(a);
            a.click();
            a.remove();
            window.URL.revokeObjectURL(url);
            showCopyFeedback('Excel Workbook Downloaded!');
        })
        .catch(err => showToast('Error downloading Excel: ' + err.message));
    }

    function escapeHtml(str) {
        return (str || '')
            .replace(/&/g, '&amp;')
            .replace(/</g, '&lt;')
            .replace(/>/g, '&gt;')
            .replace(/"/g, '&quot;')
            .replace(/'/g, '&#039;');
    }

    // ========================================================================
    // SNIPPING / SCREENSHOT ATTACHMENT LOGIC
    // ========================================================================
    let currentSnipBlob = null;

    function promptPasteScreenshot() {
        if (navigator.clipboard && navigator.clipboard.read) {
            navigator.clipboard.read().then(items => {
                for (const item of items) {
                    for (const type of item.types) {
                        if (type.startsWith('image/')) {
                            item.getType(type).then(blob => {
                                displaySnipBlob(blob, 'Pasted from Clipboard');
                            });
                            return;
                        }
                    }
                }
                showToast('No image found in clipboard. Use Windows Snipping Tool (Win+Shift+S) to copy a screenshot, then press Ctrl+V here.');
            }).catch(() => {
                showToast('Please press Ctrl+V directly anywhere on this page to paste your screenshot.');
            });
        } else {
            showToast('Please press Ctrl+V directly anywhere on this page to paste your screenshot.');
        }
    }

    // Global Paste Listener for Screenshots (Win+Shift+S -> Ctrl+V)
    window.addEventListener('paste', function(e) {
        if (!e.clipboardData || !e.clipboardData.items) return;
        const items = e.clipboardData.items;
        for (let i = 0; i < items.length; i++) {
            if (items[i].type.indexOf('image') !== -1) {
                const blob = items[i].getAsFile();
                displaySnipBlob(blob, 'Pasted via Ctrl+V');
                break;
            }
        }
    });

    function handleSnipFileUpload(input) {
        if (input.files && input.files[0]) {
            displaySnipBlob(input.files[0], input.files[0].name);
        }
    }

    function displaySnipBlob(blob, label) {
        currentSnipBlob = blob;
        const url = URL.createObjectURL(blob);
        const img = document.getElementById('snipPreviewImg');
        const container = document.getElementById('snipPreviewContainer');
        const badge = document.getElementById('snipMetaBadge');

        img.src = url;
        if (badge) badge.textContent = label || 'Screenshot Attached';
        container.classList.remove('d-none');
        showCopyFeedback('Screenshot Attached Successfully!');
    }

    function removeSnipImage() {
        currentSnipBlob = null;
        const container = document.getElementById('snipPreviewContainer');
        const img = document.getElementById('snipPreviewImg');
        img.src = '';
        container.classList.add('d-none');
        const fileInput = document.getElementById('snipFileInput');
        if (fileInput) fileInput.value = '';
    }

    function copySnipImage() {
        if (!currentSnipBlob) return;
        if (navigator.clipboard && window.ClipboardItem) {
            navigator.clipboard.write([
                new ClipboardItem({ [currentSnipBlob.type || 'image/png']: currentSnipBlob })
            ]).then(() => {
                showCopyFeedback('Screenshot Image Copied to Clipboard!');
            }).catch(err => showToast('Could not copy image: ' + err.message));
        } else {
            showToast('Image clipboard copy is not supported in this browser.');
        }
    }

    function downloadSnipImage() {
        if (!currentSnipBlob) return;
        const a = document.createElement('a');
        a.href = URL.createObjectURL(currentSnipBlob);
        a.download = `HLR_Snipping_${document.getElementById('fieldMsisdn').value || 'Screenshot'}.png`;
        document.body.appendChild(a);
        a.click();
        a.remove();
    }

    // Render Clean Spec Table as PNG using Canvas
    function renderTableAsImage() {
        const rows = [
            ['Ref:', ''],
            ['MSISDN', document.getElementById('fieldMsisdn').value.trim()],
            ['Company/Owner Name', document.getElementById('fieldCompany').value.trim()],
            ['IR Service Status', document.getElementById('fieldIrService').value],
            ['HLR Status (Roaming)', document.getElementById('fieldHlrStatus').value],
            ['Roaming CBS Bill Summery Status', document.getElementById('fieldCbsStatus').value],
            ['IR Data Plan', document.getElementById('fieldDataPlan').value.trim()],
            ['Current Balance BDT', document.getElementById('fieldCurrentBalance').value.trim()],
            ['IR Unbilled BDT', document.getElementById('fieldUnbilled').value.trim()],
            ['Credit Exposure BDT', document.getElementById('fieldExposure').value.trim()],
            ['Write Off Amount (If Any)', document.getElementById('fieldWriteOff').value.trim()],
            ['Initial Credit Limit', document.getElementById('fieldInitialLimit').value.trim()],
            ['Deposit Amount', document.getElementById('fieldDeposit').value.trim()],
            ['Total Credit Limit (SD+ Initial Limit)', document.getElementById('fieldTotalLimit').value.trim()],
            ['Card No', document.getElementById('fieldCardNo').value.trim()],
            ['Expiry', document.getElementById('fieldExpiry').value.trim()],
            ['Bank', document.getElementById('fieldBank').value.trim()],
            ['Number of open invoices', document.getElementById('fieldOpenInvoices').value.trim()],
            ['Barring Reason', document.getElementById('fieldBarringReason').value.trim()],
            ['Card/Deduction Status', document.getElementById('fieldCardStatus').value.trim()]
        ];

        const canvas = document.createElement('canvas');
        const ctx = canvas.getContext('2d');
        const width = 640;
        const rowHeight = 26;
        const height = rows.length * rowHeight + 10;

        canvas.width = width;
        canvas.height = height;

        ctx.fillStyle = '#ffffff';
        ctx.fillRect(0, 0, width, height);

        ctx.font = '13px Calibri, Segoe UI, sans-serif';
        ctx.textAlign = 'center';
        ctx.textBaseline = 'middle';
        ctx.strokeStyle = '#000000';
        ctx.lineWidth = 1;

        const col1W = Math.round(width * 0.44);
        const col2W = width - col1W;

        rows.forEach((r, idx) => {
            const y = idx * rowHeight + 5;

            ctx.strokeRect(5, y, col1W - 5, rowHeight);
            ctx.strokeRect(col1W, y, col2W - 5, rowHeight);

            ctx.fillStyle = '#000000';
            ctx.font = (idx === 0) ? 'bold 13px Calibri, Segoe UI, sans-serif' : '13px Calibri, Segoe UI, sans-serif';
            ctx.fillText(r[0], (col1W) / 2, y + rowHeight / 2);

            ctx.font = '13px Calibri, Segoe UI, sans-serif';
            ctx.fillText(r[1], col1W + (col2W - 5) / 2, y + rowHeight / 2);
        });

        canvas.toBlob(blob => {
            displaySnipBlob(blob, 'Rendered Spec Table');
        });
    }

    // ========================================================================
    // BULK MSISDN LOOKUP LOGIC
    // ========================================================================
    let _lastBulkResults = [];

    function parseRawMsisdns(text) {
        return text.split(/[\r\n,;\s]+/)
            .map(s => s.trim())
            .filter(s => s.length > 0);
    }

    function updateBulkCount() {
        const text = document.getElementById('textareaBulkMsisdns').value;
        const list = parseRawMsisdns(text);
        const badge = document.getElementById('bulkStatusCountBadge');
        if (badge) badge.textContent = `${list.length} MSISDNs`;
    }

    function clearBulkMsisdns() {
        document.getElementById('textareaBulkMsisdns').value = '';
        updateBulkCount();
        const tbody = document.getElementById('bulkResultsTbody');
        if (tbody) {
            tbody.innerHTML = `
                <tr>
                    <td colspan="8" class="text-center text-muted py-4">
                        <i class="fa-solid fa-arrow-left me-1"></i> Paste MSISDNs on the left and click "Lookup All MSISDNs"
                    </td>
                </tr>
            `;
        }
        _lastBulkResults = [];
        document.getElementById('btnBulkCopyTsv').disabled = true;
        document.getElementById('btnBulkDownloadExcel').disabled = true;
    }

    function executeBulkLookup() {
        const text = document.getElementById('textareaBulkMsisdns').value;
        const list = parseRawMsisdns(text);
        if (list.length === 0) {
            showToast('Please paste at least one MSISDN.');
            return;
        }

        const btn = document.getElementById('btnExecuteBulkLookup');
        const originalHtml = btn.innerHTML;
        btn.disabled = true;
        btn.innerHTML = '<i class="fa-solid fa-spinner fa-spin me-1"></i> Searching...';

        fetch('/database/api/lookup-msisdns', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ msisdns: list })
        })
        .then(res => res.json())
        .then(data => {
            btn.disabled = false;
            btn.innerHTML = originalHtml;

            if (!data.success) {
                showToast('Lookup failed: ' + (data.message || 'Unknown error'));
                return;
            }

            _lastBulkResults = data.results || [];
            renderBulkResultsTable(_lastBulkResults);
        })
        .catch(err => {
            btn.disabled = false;
            btn.innerHTML = originalHtml;
            showToast('Error during bulk lookup: ' + err.message);
        });
    }

    function renderBulkResultsTable(results) {
        const tbody = document.getElementById('bulkResultsTbody');
        if (!tbody) return;

        if (!results || results.length === 0) {
            tbody.innerHTML = `<tr><td colspan="8" class="text-center text-muted py-4">No records found.</td></tr>`;
            document.getElementById('btnBulkCopyTsv').disabled = true;
            document.getElementById('btnBulkDownloadExcel').disabled = true;
            return;
        }

        let html = '';
        results.forEach((r, idx) => {
            const cardDisplay = r.card_no_display || r.card_no || (r.is_single_app ? 'Single App' : 'N/A');
            const statusClass = r.found ? (r.card_status === 'Card Expired' ? 'badge bg-danger-subtle text-danger' : 'badge bg-success-subtle text-success') : 'badge bg-warning-subtle text-dark';
            const statusText = r.card_status || (r.found ? 'Active' : 'Not Found');

            html += `
                <tr>
                    <td class="text-muted small">${idx + 1}</td>
                    <td class="fw-bold font-monospace">${escapeHtml(r.msisdn)}</td>
                    <td>${escapeHtml(r.company_name || 'N/A')}</td>
                    <td class="font-monospace">${escapeHtml(cardDisplay)}</td>
                    <td class="font-monospace">${escapeHtml(r.expiry || 'N/A')}</td>
                    <td>${escapeHtml(r.bank || 'N/A')}</td>
                    <td><span class="badge bg-light text-secondary border">${escapeHtml(r.brand || 'N/A')}</span></td>
                    <td><span class="${statusClass}">${escapeHtml(statusText)}</span></td>
                </tr>
            `;
        });

        tbody.innerHTML = html;
        document.getElementById('btnBulkCopyTsv').disabled = false;
        document.getElementById('btnBulkDownloadExcel').disabled = false;
    }

    function copyBulkResultsTsv() {
        if (!_lastBulkResults || _lastBulkResults.length === 0) return;
        const headers = ['MSISDN', 'Company Name', 'Card No', 'Expiry', 'Bank', 'Brand', 'Status'];
        let tsv = headers.join('\t') + '\n';
        _lastBulkResults.forEach(r => {
            const cardDisplay = r.card_no_display || r.card_no || (r.is_single_app ? 'Single App' : 'N/A');
            const row = [
                r.msisdn || '',
                r.company_name || '',
                cardDisplay,
                r.expiry || '',
                r.bank || '',
                r.brand || '',
                r.card_status || (r.found ? 'Active' : 'Not Found')
            ];
            tsv += row.join('\t') + '\n';
        });

        navigator.clipboard.writeText(tsv).then(() => {
            showCopyFeedback('Copied Bulk Results (TSV) for Excel!');
        }).catch(() => fallbackCopy(tsv));
    }

    function downloadBulkExcel() {
        if (!_lastBulkResults || _lastBulkResults.length === 0) return;
        fetch('/database/api/ir-status/download-bulk-excel', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ results: _lastBulkResults })
        })
        .then(res => {
            if (!res.ok) throw new Error('Bulk download failed');
            return res.blob();
        })
        .then(blob => {
            const url = window.URL.createObjectURL(blob);
            const a = document.createElement('a');
            a.href = url;
            a.download = `IR_Status_Bulk_${new Date().toISOString().slice(0, 10)}.xlsx`;
            document.body.appendChild(a);
            a.click();
            a.remove();
            window.URL.revokeObjectURL(url);
            showCopyFeedback('Bulk Excel File Downloaded!');
        })
        .catch(err => showToast('Error downloading bulk Excel: ' + err.message));
    }

    // Auto-initialize Preamble on page load
    document.addEventListener('DOMContentLoaded', function() {
        updateEmailPreamble();
    });
