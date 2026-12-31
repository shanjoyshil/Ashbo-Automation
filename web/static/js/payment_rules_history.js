// Payment Rules Studio: version history, import/export, and diff preview.
(function (window, document) {
    'use strict';

    const RULES_API = {
        versions: '/payment/api/rules/versions',
        importRules: '/payment/api/rules/import',
        exportRules: '/payment/api/rules/export',
    };
    const MAX_IMPORT_BYTES = 2 * 1024 * 1024;

    let cachedVersions = [];
    let pendingDiffAction = null;
    let diffApplyBusy = false;

    function esc(value) {
        if (typeof window.escapeHtml === 'function') return window.escapeHtml(value);
        return String(value === null || value === undefined ? '' : value).replace(/[&<>"']/g, (ch) => ({
            '&': '&amp;',
            '<': '&lt;',
            '>': '&gt;',
            '"': '&quot;',
            "'": '&#39;',
        }[ch]));
    }

    function versionUrl(versionId, suffix) {
        return `${RULES_API.versions}/${encodeURIComponent(String(versionId || ''))}${suffix || ''}`;
    }

    async function fetchJson(url, options) {
        const response = await fetch(url, options);
        let data = null;
        try {
            data = await response.json();
        } catch (_err) {
            data = null;
        }
        if (!response.ok || !data || data.success === false) {
            const message = (data && (data.error || data.message)) || `Request failed (${response.status})`;
            const error = new Error(message);
            error.status = response.status;
            error.data = data;
            throw error;
        }
        return data;
    }

    function formatTimestamp(value) {
        const raw = String(value || '').trim();
        if (!raw) return 'Unknown time';
        const parsed = new Date(raw);
        if (Number.isNaN(parsed.getTime())) return raw;
        try {
            return parsed.toLocaleString(undefined, {
                year: 'numeric',
                month: 'short',
                day: '2-digit',
                hour: '2-digit',
                minute: '2-digit',
                second: '2-digit',
            });
        } catch (_err) {
            return raw;
        }
    }

    function actionLabel(action) {
        return ({
            save: 'Saved',
            import: 'Imported',
            restore: 'Restored',
            reset: 'Reset',
        }[String(action || 'save').toLowerCase()] || 'Saved');
    }

    function actionClass(action) {
        const key = String(action || 'save').toLowerCase();
        return ['save', 'import', 'restore', 'reset'].includes(key) ? `is-${key}` : 'is-save';
    }

    function findCachedVersion(versionId) {
        return cachedVersions.find((item) => String(item.id) === String(versionId)) || null;
    }

    function setVersionCounts(count) {
        const value = Number.isFinite(Number(count)) ? Number(count) : 0;
        const headerCount = document.getElementById('rulesVersionCount');
        if (headerCount) headerCount.textContent = String(value);
        const modalCount = document.getElementById('rulesVersionModalCount');
        if (modalCount) modalCount.textContent = String(value);
    }

    function getVersionModal() {
        const el = document.getElementById('rulesVersionHistoryModal');
        if (!el || !window.bootstrap || !window.bootstrap.Modal) return null;
        return window.bootstrap.Modal.getOrCreateInstance(el);
    }

    function getDiffModal() {
        const el = document.getElementById('rulesDiffModal');
        if (!el || !window.bootstrap || !window.bootstrap.Modal) return null;
        return window.bootstrap.Modal.getOrCreateInstance(el);
    }

    function isModalShown(modalEl) {
        return !!(modalEl && modalEl.classList.contains('show'));
    }

    function openRulesVersionHistory() {
        const modal = getVersionModal();
        const modalEl = document.getElementById('rulesVersionHistoryModal');
        if (modal) modal.show();
        if (modalEl) modalEl.setAttribute('aria-hidden', 'false');
        loadRulesVersionHistory();
    }

    function closeRulesVersionHistory() {
        const modal = getVersionModal();
        if (modal) modal.hide();
    }

    function renderRulesVersionList(versions) {
        const host = document.getElementById('rulesVersionHistoryList');
        if (!host) return;
        if (!Array.isArray(versions) || !versions.length) {
            host.innerHTML = `
                <div class="rs-version-empty">
                    <i class="fa-solid fa-clock-rotate-left me-2"></i>
                    No saved snapshots yet. Saving rules, importing a bundle, restoring, or resetting creates a snapshot.
                </div>`;
            return;
        }
        host.innerHTML = versions.map((version) => {
            const id = String(version.id || '');
            const stats = version.stats || {};
            const isCurrent = !!version.is_current;
            const createdRaw = String(version.created_at || '');
            const createdLabel = formatTimestamp(createdRaw);
            const fp = String(version.fingerprint || '');
            const fpShort = fp ? `${fp.slice(0, 12)}...` : '';
            const sourceText = version.source ? `Source: ${version.source}` : '';
            return `
                <article class="rs-version-card${isCurrent ? ' is-current' : ''}" data-version-id="${esc(id)}" data-version-action="${esc(version.action || '')}">
                    <div class="rs-version-card-head">
                        <div>
                            <div class="rs-version-title-row">
                                <h6 class="rs-version-title">Version ${esc(createdLabel)}</h6>
                                <span class="rs-action-badge ${actionClass(version.action)}">${esc(actionLabel(version.action))}</span>
                                ${isCurrent ? '<span class="rs-current-chip"><i class="fa-solid fa-check me-1"></i>Current</span>' : ''}
                            </div>
                            <div class="rs-version-time" title="${esc(createdRaw)}">
                                <i class="fa-regular fa-clock me-1"></i>${esc(createdRaw || 'Unknown timestamp')}
                            </div>
                        </div>
                        <span class="rs-stat-pill">${esc(id)}</span>
                    </div>
                    <p class="rs-version-summary">${esc(version.summary || 'Saved rules snapshot')}</p>
                    <div class="rs-version-stats">
                        <span class="rs-stat-pill"><i class="fa-solid fa-layer-group me-1"></i>${esc(stats.operations || 0)} operations</span>
                        <span class="rs-stat-pill"><i class="fa-solid fa-table-columns me-1"></i>${esc(stats.mapped_columns || 0)} mapped columns</span>
                        <span class="rs-stat-pill"><i class="fa-solid fa-code-branch me-1"></i>${esc(stats.conditional_rules || 0)} conditional (${esc(stats.active_conditional_rules || 0)} active)</span>
                        <span class="rs-stat-pill"><i class="fa-solid fa-table-list me-1"></i>${esc(stats.vlookup_rows || 0)} VLOOKUP rows</span>
                        ${sourceText ? `<span class="rs-stat-pill">${esc(sourceText)}</span>` : ''}
                    </div>
                    <div class="rs-version-fingerprint" title="Rules fingerprint: ${esc(fp)}">
                        <i class="fa-solid fa-fingerprint me-1"></i>Fingerprint: ${esc(fpShort || 'unavailable')}
                    </div>
                    <div class="rs-version-actions">
                        <button type="button" class="btn btn-outline-primary btn-sm" data-action="preview" data-version-id="${esc(id)}" onclick="previewRulesVersion(this.dataset.versionId)" title="Preview differences between current rules and this version">
                            <i class="fa-solid fa-code-compare me-1"></i> Preview changes
                        </button>
                        <button type="button" class="btn btn-outline-success btn-sm" data-action="restore" data-version-id="${esc(id)}" onclick="restoreRulesVersion(this.dataset.versionId)" ${isCurrent ? 'disabled title="This snapshot matches the current saved rules"' : 'title="Restore rules from this version (asks for confirmation)"'}>
                            <i class="fa-solid fa-clock-rotate-left me-1"></i> Restore
                        </button>
                        <button type="button" class="btn btn-outline-danger btn-sm ms-auto" data-action="delete" data-version-id="${esc(id)}" onclick="deleteRulesVersion(this.dataset.versionId)" title="Delete this snapshot from history">
                            <i class="fa-solid fa-trash-can me-1"></i> Delete
                        </button>
                    </div>
                </article>`;
        }).join('');
    }

    async function loadRulesVersionHistory() {
        const host = document.getElementById('rulesVersionHistoryList');
        if (host) {
            host.innerHTML = '<div class="rs-version-empty"><i class="fa-solid fa-spinner fa-spin me-2"></i>Loading version history...</div>';
        }
        try {
            const data = await fetchJson(RULES_API.versions, { headers: { Accept: 'application/json' } });
            cachedVersions = Array.isArray(data.versions) ? data.versions : [];
            setVersionCounts(cachedVersions.length);
            renderRulesVersionList(cachedVersions);
        } catch (error) {
            if (host) {
                host.innerHTML = `
                    <div class="rs-version-empty text-danger border-danger-subtle">
                        <i class="fa-solid fa-triangle-exclamation me-2"></i>
                        Could not load version history: ${esc(error.message || 'Unknown error')}
                    </div>`;
            }
            if (typeof window.showToast === 'function') {
                window.showToast(`Could not load version history: ${error.message || 'Unknown error'}`, 'danger');
            }
        }
    }

    async function refreshRulesVersionCount() {
        try {
            const data = await fetchJson(RULES_API.versions, { headers: { Accept: 'application/json' } });
            cachedVersions = Array.isArray(data.versions) ? data.versions : [];
            setVersionCounts(cachedVersions.length);
            return cachedVersions;
        } catch (_err) {
            return cachedVersions;
        }
    }

    function setDiffModalHeader(title, subtitle) {
        const titleEl = document.getElementById('rulesDiffModalTitle');
        const subtitleEl = document.getElementById('rulesDiffModalSubtitle');
        if (titleEl) titleEl.textContent = title;
        if (subtitleEl) subtitleEl.textContent = subtitle;
    }

    function setDiffFootnote(text) {
        const el = document.getElementById('rulesDiffFootnote');
        if (el) el.textContent = text;
    }

    function setDiffApplyVisible(visible, label) {
        const btn = document.getElementById('rulesDiffApplyBtn');
        const labelEl = document.getElementById('rulesDiffApplyLabel');
        if (labelEl && label) labelEl.textContent = label;
        if (btn) btn.classList.toggle('d-none', !visible);
    }

    function setDiffApplyBusy(busy) {
        diffApplyBusy = !!busy;
        const btn = document.getElementById('rulesDiffApplyBtn');
        if (!btn) return;
        if (busy) {
            if (!btn.dataset.origHtml) btn.dataset.origHtml = btn.innerHTML;
            btn.disabled = true;
            btn.innerHTML = '<span class="spinner-border spinner-border-sm me-1" role="status" aria-hidden="true"></span>Applying...';
        } else {
            btn.disabled = false;
            if (btn.dataset.origHtml) {
                btn.innerHTML = btn.dataset.origHtml;
                delete btn.dataset.origHtml;
            }
        }
    }

    function showRulesDiffLoading(title, subtitle, footnote) {
        pendingDiffAction = null;
        setDiffModalHeader(title || 'Review rule changes', subtitle || 'Preparing a diff preview...');
        setDiffFootnote(footnote || 'Nothing is changed until you apply this preview.');
        setDiffApplyVisible(false);
        const summary = document.getElementById('rulesDiffSummary');
        if (summary) summary.innerHTML = '';
        const body = document.getElementById('rulesDiffBody');
        if (body) {
            body.innerHTML = '<div class="rs-version-empty"><i class="fa-solid fa-spinner fa-spin me-2"></i>Preparing diff preview...</div>';
        }
        const modal = getDiffModal();
        if (modal) modal.show();
    }

    function showRulesDiffError(message) {
        const summary = document.getElementById('rulesDiffSummary');
        if (summary) summary.innerHTML = '';
        const body = document.getElementById('rulesDiffBody');
        if (body) {
            body.innerHTML = `
                <div class="rs-version-empty text-danger border-danger-subtle">
                    <i class="fa-solid fa-triangle-exclamation me-2"></i>
                    Could not prepare diff preview: ${esc(message || 'Unknown error')}
                </div>`;
        }
        setDiffApplyVisible(false);
    }

    function closeRulesDiffModal() {
        const modal = getDiffModal();
        if (modal) modal.hide();
    }

    function formatDiffValue(value, kind, side) {
        if (value === null || value === undefined) {
            const absentText = side === 'old' ? 'Not set previously' : 'Not set in new rules';
            return `<div class="rs-diff-value is-absent">${esc(absentText)}</div>`;
        }
        let text;
        if (typeof value === 'string') {
            text = value === '' ? '(empty string)' : value;
        } else if (typeof value === 'boolean' || typeof value === 'number') {
            text = String(value);
        } else {
            try {
                text = JSON.stringify(value, null, 2);
            } catch (_err) {
                text = String(value);
            }
        }
        return `<div class="rs-diff-value ${side === 'old' ? 'is-old' : 'is-new'}">${esc(text)}</div>`;
    }

    function renderRulesDiff(diff, meta) {
        const options = meta || {};
        const summaryEl = document.getElementById('rulesDiffSummary');
        const bodyEl = document.getElementById('rulesDiffBody');
        const summary = (diff && diff.summary) || { added: 0, removed: 0, changed: 0, total: 0 };
        const groups = (diff && Array.isArray(diff.groups)) ? diff.groups : [];
        const hasChanges = !!(diff && diff.has_changes);
        if (summaryEl) {
            summaryEl.innerHTML = `
                <span class="rs-diff-stat is-added"><i class="fa-solid fa-plus"></i>${esc(summary.added || 0)} added</span>
                <span class="rs-diff-stat is-removed"><i class="fa-solid fa-minus"></i>${esc(summary.removed || 0)} removed</span>
                <span class="rs-diff-stat is-changed"><i class="fa-solid fa-pen"></i>${esc(summary.changed || 0)} changed</span>
                <span class="rs-diff-stat is-total"><i class="fa-solid fa-list-check"></i>${esc(summary.total || 0)} total changes</span>`;
        }
        if (!bodyEl) return;
        if (!hasChanges || !groups.length) {
            bodyEl.innerHTML = `
                <div class="rs-diff-empty">
                    <i class="fa-solid fa-circle-check me-2"></i>No differences found. The current saved rules already match this selection.
                </div>`;
        } else {
            bodyEl.innerHTML = groups.map((group) => {
                const changes = Array.isArray(group.changes) ? group.changes : [];
                const rows = changes.map((change) => {
                    const kind = String(change.kind || 'changed');
                    const label = change.label || change.path || 'Rule field';
                    const op = change.operation ? ` <span class="rs-stat-pill">${esc(change.operation)}</span>` : '';
                    return `
                        <div class="rs-diff-row" data-diff-kind="${esc(kind)}" data-diff-path="${esc(change.path || '')}">
                            <div><span class="rs-diff-kind is-${esc(kind)}">${esc(kind)}</span></div>
                            <div class="rs-diff-main">
                                <div class="rs-diff-label">${esc(label)}${op}</div>
                                <div class="rs-diff-path">${esc(change.path || '')}</div>
                                <div class="rs-diff-values">
                                    ${formatDiffValue(change.old, kind, 'old')}
                                    <span class="rs-diff-arrow"><i class="fa-solid fa-arrow-right"></i></span>
                                    ${formatDiffValue(change.new, kind, 'new')}
                                </div>
                            </div>
                        </div>`;
                }).join('');
                return `
                    <section class="rs-diff-group" data-diff-group="${esc(group.key || '')}">
                        <div class="rs-diff-group-head">
                            <h6 class="rs-diff-group-title">${esc(group.label || group.key || 'Changes')}</h6>
                            <span class="rs-diff-group-count">${esc(group.count || changes.length)}</span>
                        </div>
                        <div class="rs-diff-group-list">${rows}</div>
                    </section>`;
            }).join('');
        }
        setDiffApplyVisible(hasChanges && typeof options.applyLabel === 'string', options.applyLabel);
        setDiffFootnote(options.footnote || 'Nothing is changed until you apply this preview.');
    }

    async function previewRulesVersion(versionId) {
        const id = String(versionId || '').trim();
        if (!id) return;
        const cached = findCachedVersion(id);
        const versionLabel = cached ? formatTimestamp(cached.created_at) : id;
        showRulesDiffLoading(
            'Preview version restore',
            `Compare current saved rules with the snapshot from ${versionLabel}.`,
            'Applying this preview replaces the current saved rules with this snapshot. Any unsaved edits in the studio will be discarded.'
        );
        try {
            const data = await fetchJson(versionUrl(id, '/diff'), { headers: { Accept: 'application/json' } });
            pendingDiffAction = { type: 'restore', versionId: id };
            renderRulesDiff(data.diff, {
                applyLabel: 'Restore this version',
                footnote: 'Applying restores the current saved rules from this snapshot and records a new restore snapshot.',
            });
        } catch (error) {
            pendingDiffAction = null;
            showRulesDiffError(error.message || 'Unknown error');
        }
    }

    async function performRestore(versionId) {
        const data = await fetchJson(versionUrl(versionId, '/restore'), {
            method: 'POST',
            headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
        });
        return data;
    }

    async function afterRulesApplied(message, toastType) {
        if (typeof window.showToast === 'function') {
            window.showToast(message, toastType || 'success');
        }
        if (typeof window.loadPaymentRules === 'function') {
            window.loadPaymentRules();
        }
        await refreshRulesVersionCount();
        const historyModalEl = document.getElementById('rulesVersionHistoryModal');
        if (isModalShown(historyModalEl)) {
            await loadRulesVersionHistory();
        }
    }

    async function restoreRulesVersion(versionId) {
        const id = String(versionId || '').trim();
        if (!id) return;
        const cached = findCachedVersion(id);
        const versionLabel = cached ? formatTimestamp(cached.created_at) : id;
        const confirmed = await window.showConfirmModal(
            `Restore Payment Rules from the snapshot saved ${versionLabel}? Current saved rules will be replaced and a new restore snapshot will be recorded. Unsaved studio edits will be discarded.`,
            { title: 'Restore Payment Rules Version', confirmText: 'Restore this version', variant: 'primary' }
        );
        if (!confirmed) return;
        try {
            await performRestore(id);
            closeRulesDiffModal();
            await afterRulesApplied('Payment Rules version restored successfully.');
        } catch (error) {
            if (typeof window.showToast === 'function') {
                window.showToast(`Could not restore version: ${error.message || 'Unknown error'}`, 'danger');
            }
        }
    }

    async function deleteRulesVersion(versionId) {
        const id = String(versionId || '').trim();
        if (!id) return;
        const confirmed = await window.showConfirmModal(
            'Delete this snapshot from Payment Rules version history? This does not change the current live rules.',
            { title: 'Delete Rules Snapshot', confirmText: 'Delete snapshot', variant: 'danger' }
        );
        if (!confirmed) return;
        try {
            await fetchJson(versionUrl(id, '/delete'), {
                method: 'POST',
                headers: { Accept: 'application/json' },
            });
            if (typeof window.showToast === 'function') {
                window.showToast('Payment Rules snapshot deleted.');
            }
            await loadRulesVersionHistory();
        } catch (error) {
            if (typeof window.showToast === 'function') {
                window.showToast(`Could not delete snapshot: ${error.message || 'Unknown error'}`, 'danger');
            }
        }
    }

    function exportPaymentRules() {
        const url = RULES_API.exportRules;
        fetch(url, { headers: { Accept: 'application/json' }, cache: 'no-store' })
            .then(async (response) => {
                if (!response.ok) {
                    let message = `Request failed (${response.status})`;
                    try {
                        const data = await response.json();
                        message = data.error || data.message || message;
                    } catch (_err) {
                        // Ignore non-JSON error bodies.
                    }
                    throw new Error(message);
                }
                const blob = await response.blob();
                const disposition = response.headers.get('Content-Disposition') || '';
                const match = disposition.match(/filename\*?=(?:UTF-8''|")?([^";]+)/i);
                const filename = match && match[1] ? decodeURIComponent(match[1].replace(/"/g, '').trim()) : 'payment_rules_export.json';
                const objectUrl = URL.createObjectURL(blob);
                const link = document.createElement('a');
                link.href = objectUrl;
                link.download = filename;
                link.style.display = 'none';
                document.body.appendChild(link);
                link.click();
                link.remove();
                setTimeout(() => URL.revokeObjectURL(objectUrl), 1500);
                if (typeof window.showToast === 'function') {
                    window.showToast('Exported the last saved Payment Rules as a JSON bundle.');
                }
            })
            .catch((error) => {
                if (typeof window.showToast === 'function') {
                    window.showToast(`Could not export Payment Rules: ${error.message || 'Unknown error'}`, 'danger');
                }
            });
    }

    function triggerRulesImport() {
        const input = document.getElementById('rulesImportFileInput');
        if (!input) return;
        input.value = '';
        input.click();
    }

    async function previewRulesImport(file) {
        showRulesDiffLoading(
            'Preview rules import',
            `Review changes from ${file.name} before applying them to the last saved rules.`,
            'Nothing changes on the server until you apply this import. Any unsaved edits in the studio will be discarded.'
        );
        try {
            const formData = new FormData();
            formData.append('file', file);
            formData.append('dry_run', 'true');
            const data = await fetchJson(RULES_API.importRules, {
                method: 'POST',
                body: formData,
                headers: { Accept: 'application/json' },
            });
            pendingDiffAction = { type: 'import', file };
            const hadChanges = !!(data.diff && data.diff.has_changes);
            renderRulesDiff(data.diff, {
                applyLabel: hadChanges ? 'Import & apply' : '',
                footnote: hadChanges
                    ? 'Applying imports these rules into the saved rules and records an import snapshot. Any unsaved edits will be discarded.'
                    : 'This bundle matches the current saved rules, so there is nothing to apply.',
            });
        } catch (error) {
            pendingDiffAction = null;
            showRulesDiffError(error.message || 'Unknown error');
        }
    }

    function handleRulesImportFile(input) {
        const file = input && input.files && input.files[0];
        if (!file) return;
        if (file.size > MAX_IMPORT_BYTES) {
            input.value = '';
            if (typeof window.showToast === 'function') {
                window.showToast('Import file is too large (maximum 2 MB).', 'danger');
            }
            return;
        }
        previewRulesImport(file).finally(() => {
            if (input) input.value = '';
        });
    }

    async function performImport(file) {
        const formData = new FormData();
        formData.append('file', file);
        formData.append('dry_run', 'false');
        return fetchJson(RULES_API.importRules, {
            method: 'POST',
            body: formData,
            headers: { Accept: 'application/json' },
        });
    }

    async function applyRulesDiffAction() {
        if (diffApplyBusy || !pendingDiffAction) return;
        const action = pendingDiffAction;
        setDiffApplyBusy(true);
        try {
            if (action.type === 'restore') {
                await performRestore(action.versionId);
                pendingDiffAction = null;
                closeRulesDiffModal();
                await afterRulesApplied('Payment Rules version restored successfully.');
            } else if (action.type === 'import') {
                const data = await performImport(action.file);
                pendingDiffAction = null;
                closeRulesDiffModal();
                const total = data.diff && data.diff.summary ? data.diff.summary.total : 0;
                await afterRulesApplied(`Payment Rules imported (${total} change${total === 1 ? '' : 's'} applied).`);
            }
        } catch (error) {
            if (typeof window.showToast === 'function') {
                window.showToast(`Could not apply changes: ${error.message || 'Unknown error'}`, 'danger');
            }
        } finally {
            setDiffApplyBusy(false);
        }
    }

    document.addEventListener('DOMContentLoaded', () => {
        if (document.getElementById('btnRulesVersionHistory')) {
            refreshRulesVersionCount();
        }
    });

    window.openRulesVersionHistory = openRulesVersionHistory;
    window.closeRulesVersionHistory = closeRulesVersionHistory;
    window.loadRulesVersionHistory = loadRulesVersionHistory;
    window.refreshRulesVersionCount = refreshRulesVersionCount;
    window.previewRulesVersion = previewRulesVersion;
    window.restoreRulesVersion = restoreRulesVersion;
    window.deleteRulesVersion = deleteRulesVersion;
    window.exportPaymentRules = exportPaymentRules;
    window.triggerRulesImport = triggerRulesImport;
    window.handleRulesImportFile = handleRulesImportFile;
    window.applyRulesDiffAction = applyRulesDiffAction;
    window.closeRulesDiffModal = closeRulesDiffModal;
})(window, document);
