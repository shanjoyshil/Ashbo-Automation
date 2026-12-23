/* ============================================================================
   Global Enterprise UI Core (Toast Notifications, Confirm Modal, Loading States)
   ============================================================================ */
(function () {
    'use strict';

    function inferToastType(message, explicitType) {
        if (explicitType) {
            const t = String(explicitType).toLowerCase();
            if (t === 'error') return 'danger';
            if (['success', 'danger', 'warning', 'info'].includes(t)) return t;
        }
        const msg = String(message || '').toLowerCase();
        if (
            msg.includes('fail') ||
            msg.includes('error') ||
            msg.includes('invalid') ||
            msg.includes('cannot') ||
            msg.includes('missing') ||
            msg.includes('denied') ||
            msg.includes('wrong')
        ) {
            return 'danger';
        }
        if (
            msg.includes('please ') ||
            msg.includes('select ') ||
            msg.includes('enter ') ||
            msg.includes('warning') ||
            msg.includes('no ')
        ) {
            return 'warning';
        }
        if (
            msg.includes('success') ||
            msg.includes('saved') ||
            msg.includes('completed') ||
            msg.includes('copied') ||
            msg.includes('deleted') ||
            msg.includes('reset') ||
            msg.includes('uploaded') ||
            msg.includes('updated')
        ) {
            return 'success';
        }
        return 'info';
    }

    function escapeToastText(str) {
        const div = document.createElement('div');
        div.textContent = String(str ?? '');
        return div.innerHTML;
    }

    window.showToast = function (message, type, durationMs) {
        const container = document.getElementById('portalToastContainer');
        if (!container) {
            console.log('[Portal Toast]', message);
            return;
        }
        const level = inferToastType(message, type);
        const iconMap = {
            success: 'fa-circle-check',
            danger: 'fa-circle-xmark',
            warning: 'fa-triangle-exclamation',
            info: 'fa-circle-info',
        };
        const iconCls = iconMap[level] || 'fa-circle-info';

        const toastEl = document.createElement('div');
        toastEl.className = `toast portal-toast toast-${level}`;
        toastEl.setAttribute('role', 'alert');
        toastEl.setAttribute('aria-live', 'assertive');
        toastEl.setAttribute('aria-atomic', 'true');
        toastEl.innerHTML = `
            <div class="toast-body">
                <i class="fa-solid ${iconCls} toast-icon"></i>
                <div class="flex-grow-1">${escapeToastText(message)}</div>
                <button type="button" class="btn-close btn-sm ms-2" data-bs-dismiss="toast" aria-label="Close"></button>
            </div>
        `;
        container.appendChild(toastEl);

        if (window.bootstrap && bootstrap.Toast) {
            const instance = new bootstrap.Toast(toastEl, { delay: durationMs || 4200 });
            toastEl.addEventListener('hidden.bs.toast', () => toastEl.remove());
            instance.show();
        } else {
            toastEl.classList.add('show');
            setTimeout(() => toastEl.remove(), durationMs || 4200);
        }
    };

    window.showConfirmModal = function (message, options) {
        const opts = options || {};
        const modalEl = document.getElementById('portalConfirmModal');
        if (!modalEl || !window.bootstrap || !bootstrap.Modal) {
            return Promise.resolve(true);
        }

        const titleEl = document.getElementById('portalConfirmTitle');
        const msgEl = document.getElementById('portalConfirmMessage');
        const okBtn = document.getElementById('portalConfirmOkBtn');
        const cancelBtn = document.getElementById('portalConfirmCancelBtn');

        titleEl.textContent = opts.title || 'Confirm Action';
        msgEl.textContent = String(message || 'Are you sure you want to proceed?');
        okBtn.textContent = opts.confirmText || 'Confirm';
        cancelBtn.textContent = opts.cancelText || 'Cancel';
        okBtn.className = `btn btn-sm fw-semibold ${opts.variant === 'primary' ? 'btn-primary' : 'btn-danger'}`;

        return new Promise((resolve) => {
            let settled = false;
            const modal = bootstrap.Modal.getOrCreateInstance(modalEl);

            function cleanup() {
                okBtn.removeEventListener('click', onConfirm);
                modalEl.removeEventListener('hidden.bs.modal', onHidden);
            }

            function onConfirm() {
                settled = true;
                cleanup();
                modal.hide();
                resolve(true);
            }

            function onHidden() {
                cleanup();
                if (!settled) resolve(false);
            }

            okBtn.addEventListener('click', onConfirm);
            modalEl.addEventListener('hidden.bs.modal', onHidden);
            modal.show();
        });
    };

    window.setButtonLoading = function (btn, isLoading, loadingText) {
        if (!btn) return;
        if (isLoading) {
            if (!btn.dataset.origHtml) {
                btn.dataset.origHtml = btn.innerHTML;
            }
            btn.disabled = true;
            btn.innerHTML = `<span class="spinner-border spinner-border-sm me-1" role="status" aria-hidden="true"></span>${escapeToastText(loadingText || 'Processing...')}`;
        } else {
            btn.disabled = false;
            if (btn.dataset.origHtml) {
                btn.innerHTML = btn.dataset.origHtml;
                delete btn.dataset.origHtml;
            }
        }
    };

    // Intercept <form data-confirm="..."> submissions cleanly with Bootstrap modal
    document.addEventListener('submit', async function (ev) {
        const form = ev.target;
        if (!(form instanceof HTMLFormElement)) return;
        const confirmMsg = form.getAttribute('data-confirm');
        if (!confirmMsg || form.dataset.portalConfirmed === '1') return;

        ev.preventDefault();
        const confirmed = await window.showConfirmModal(confirmMsg, {
            title: form.getAttribute('data-confirm-title') || 'Confirm Action',
            confirmText: form.getAttribute('data-confirm-btn') || 'Yes, Continue',
        });
        if (confirmed) {
            form.dataset.portalConfirmed = '1';
            form.submit();
        }
    });

    // Live /health status pill updater
    async function refreshPortalHealth() {
        const pill = document.getElementById('portalHealthPill');
        const label = document.getElementById('portalHealthText');
        if (!pill || !label) return;
        try {
            const resp = await fetch('/health', { cache: 'no-store' });
            const data = await resp.json();
            if (resp.ok && data.status === 'ok') {
                pill.classList.remove('is-down');
                pill.classList.add('is-ok');
                label.textContent = 'System Online';
            } else {
                pill.classList.remove('is-ok');
                pill.classList.add('is-down');
                label.textContent = 'Degraded';
            }
        } catch (_err) {
            pill.classList.remove('is-ok');
            pill.classList.add('is-down');
            label.textContent = 'Offline';
        }
    }

    document.addEventListener('DOMContentLoaded', function () {
        refreshPortalHealth();
    });

    // Global Quick-Search keyboard shortcut: Ctrl+K or '/' (when not typing in an input)
    document.addEventListener('keydown', function (ev) {
        const tag = (ev.target && ev.target.tagName) ? ev.target.tagName.toLowerCase() : '';
        const isTyping = tag === 'input' || tag === 'textarea' || tag === 'select' || (ev.target && ev.target.isContentEditable);
        const isCtrlK = (ev.ctrlKey || ev.metaKey) && ev.key.toLowerCase() === 'k';
        const isSlash = !isTyping && ev.key === '/';

        if (!isCtrlK && !isSlash) return;

        const searchEl = document.querySelector(
            'input[type="search"]:not([disabled]), input[placeholder*="Search" i]:not([disabled]), #searchInput, #msisdnSearchInput, #paymentSearchInput'
        );
        if (searchEl && searchEl.offsetParent !== null) {
            ev.preventDefault();
            searchEl.focus();
            if (typeof searchEl.select === 'function') searchEl.select();
        }
    });
})();
