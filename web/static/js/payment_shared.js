// Payment module shared helpers (loaded before update + Rules Studio scripts)
(function (window) {
    'use strict';

    function escapeHtml(value) {
        return String(value === null || value === undefined ? '' : value).replace(/[&<>"']/g, ch => ({
            '&': '&amp;',
            '<': '&lt;',
            '>': '&gt;',
            '"': '&quot;',
            "'": '&#39;'
        }[ch]));
    }

    window.escapeHtml = escapeHtml;
})(window);
