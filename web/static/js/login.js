/* Branded portal login: progressive enhancement, validation, loading state,
   password visibility toggle, and Admin Panel session handoff.
   No passwords or tokens are stored in browser storage. */
(function () {
  'use strict';

  var body = document.body;
  var form = document.getElementById('loginForm');
  if (!form) return;

  var identifier = document.getElementById('loginIdentifier');
  var password = document.getElementById('loginPassword');
  var remember = document.getElementById('rememberMe');
  var nextInput = document.getElementById('nextUrl');
  var submit = document.getElementById('loginSubmit');
  var submitLabel = submit ? submit.querySelector('.auth-submit-label') : null;
  var submitSpinner = submit ? submit.querySelector('.auth-submit-spinner') : null;
  var errorBox = document.getElementById('loginError');
  var errorText = document.getElementById('loginErrorText');
  var noticeBox = document.getElementById('loginNotice');
  var loading = document.getElementById('authLoading');
  var loadingText = document.getElementById('authLoadingText');
  var toggle = document.getElementById('togglePassword');
  var toggleIcon = document.getElementById('togglePasswordIcon');
  var statusText = document.getElementById('authLoadingStatus');

  var LOGIN_URL = body.getAttribute('data-login-url') || '/login';
  var HANDOFF_URL = body.getAttribute('data-handoff-url') || '/login/supabase';
  var submitting = false;

  function setError(message) {
    if (!errorBox || !errorText) return;
    if (message) {
      errorText.textContent = message;
      errorBox.hidden = false;
      if (identifier) identifier.classList.remove('is-invalid');
      if (password) password.classList.add('is-invalid');
      if (errorBox.scrollIntoView) errorBox.scrollIntoView({ block: 'nearest' });
    } else {
      errorText.textContent = '';
      errorBox.hidden = true;
      if (password) password.classList.remove('is-invalid');
    }
  }

  function setStatusText(message) {
    if (statusText) statusText.textContent = message || '';
  }

  function setLoading(active, text) {
    if (loadingText && text) loadingText.textContent = text;
    else if (loadingText && !active) loadingText.textContent = 'Signing you in...';
    if (loading) loading.hidden = !active;
    document.body.classList.toggle('auth-busy', Boolean(active));
  }

  function setSubmitting(active) {
    submitting = Boolean(active);
    if (submit) {
      submit.disabled = submitting;
      submit.setAttribute('aria-busy', submitting ? 'true' : 'false');
    }
    if (identifier) identifier.disabled = submitting;
    if (password) password.disabled = submitting;
    if (remember) remember.disabled = submitting;
    if (toggle) toggle.disabled = submitting;
    if (submitSpinner) submitSpinner.hidden = !submitting;
    if (submitLabel) submitLabel.textContent = submitting ? 'Signing in...' : 'Sign in';
    form.classList.toggle('is-submitting', submitting);
  }

  function validate() {
    var id = identifier ? identifier.value.trim() : '';
    var pw = password ? password.value : '';
    if (!id && !pw) return 'Enter your username or email and password.';
    if (!id) return 'Enter your username or email.';
    if (!pw) return 'Enter your password.';
    return '';
  }

  /* Password visibility toggle */
  if (toggle && password && toggleIcon) {
    toggle.addEventListener('click', function () {
      var show = password.type === 'password';
      password.type = show ? 'text' : 'password';
      toggle.setAttribute('aria-pressed', show ? 'true' : 'false');
      toggle.setAttribute('aria-label', show ? 'Hide password' : 'Show password');
      toggle.setAttribute('title', show ? 'Hide password' : 'Show password');
      toggleIcon.classList.toggle('fa-eye', !show);
      toggleIcon.classList.toggle('fa-eye-slash', show);
      password.focus();
    });
  }

  function parseJsonSafely(response) {
    return response.json().catch(function () { return {}; }).then(function (data) {
      return { ok: response.ok, status: response.status, data: data || {} };
    });
  }

  function finishSuccess(result, useReplace) {
    if (loadingText) loadingText.textContent = 'Signed in. Redirecting...';
    var target = result.data.redirect;
    if (useReplace) window.location.replace(target);
    else window.location.assign(target);
  }

  /* AJAX sign-in with loading state; plain HTML form POST remains as fallback. */
  form.addEventListener('submit', function (event) {
    if (submitting) {
      event.preventDefault();
      return;
    }
    var problem = validate();
    if (problem) {
      event.preventDefault();
      setError(problem);
      if (identifier && !identifier.value.trim()) identifier.focus({ preventScroll: true });
      else if (password) password.focus({ preventScroll: true });
      if (errorBox && errorBox.scrollIntoView) errorBox.scrollIntoView({ block: 'nearest' });
      return;
    }
    if (!window.fetch || !window.URLSearchParams) return; // native fallback

    event.preventDefault();
    setError('');
    if (noticeBox) noticeBox.hidden = true;
    setStatusText('Checking your credentials...');
    setSubmitting(true);
    setLoading(true, 'Signing you in...');

    fetch(LOGIN_URL, {
      method: 'POST',
      credentials: 'same-origin',
      headers: {
        'Content-Type': 'application/json',
        'Accept': 'application/json',
        'X-Requested-With': 'XMLHttpRequest'
      },
      body: JSON.stringify({
        username: identifier.value.trim(),
        password: password.value,
        remember: remember ? remember.checked : true,
        next: nextInput ? nextInput.value : ''
      })
    }).then(parseJsonSafely).then(function (result) {
      if (result.ok && result.data.success && result.data.redirect) {
        finishSuccess(result, false);
        return;
      }
      setLoading(false);
      setSubmitting(false);
      if (password) password.value = '';
      setError(result.data.error || 'Unable to sign in. Please try again.');
      if (password) password.focus({ preventScroll: true });
      if (errorBox && errorBox.scrollIntoView) errorBox.scrollIntoView({ block: 'nearest' });
    }).catch(function () {
      setLoading(false);
      setSubmitting(false);
      setError('Unable to reach the portal server. Check your connection and try again.');
    });
  });

  /* ----- Admin Panel session handoff (tokens arrive in the URL fragment) ----- */

  function readHandoffFromHash() {
    var raw = (window.location.hash || '').replace(/^#/, '');
    if (!raw) return null;
    var params;
    try {
      params = new URLSearchParams(raw);
    } catch (err) {
      return null;
    }
    var access = params.get('access_token');
    var refresh = params.get('refresh_token');
    if (!access || !refresh) return null;
    return {
      access_token: access,
      refresh_token: refresh,
      remember: params.get('remember') !== '0'
    };
  }

  function scrubFragment() {
    try {
      if (window.history && window.history.replaceState) {
        window.history.replaceState(null, document.title, window.location.pathname + window.location.search);
      }
    } catch (err) {
      /* ignore */
    }
  }

  function completeHandoff(handoff) {
    scrubFragment();
    setError('');
    if (noticeBox) noticeBox.hidden = true;
    setStatusText('Verifying your secure session...');
    setSubmitting(true);
    setLoading(true, 'Restoring your session...');

    fetch(HANDOFF_URL, {
      method: 'POST',
      credentials: 'same-origin',
      headers: {
        'Content-Type': 'application/json',
        'Accept': 'application/json',
        'X-Requested-With': 'XMLHttpRequest'
      },
      body: JSON.stringify(handoff)
    }).then(parseJsonSafely).then(function (result) {
      if (result.ok && result.data.success && result.data.redirect) {
        finishSuccess(result, true);
        return;
      }
      setLoading(false);
      setSubmitting(false);
      setError(result.data.error || 'We could not restore your session. Please sign in again.');
      if (identifier) identifier.focus();
    }).catch(function () {
      setLoading(false);
      setSubmitting(false);
      setError('Unable to reach the portal server. Please sign in again.');
    });
  }

  var handoff = readHandoffFromHash();
  if (handoff) {
    completeHandoff(handoff);
  } else {
    if (identifier && !identifier.value) {
      try { identifier.focus(); } catch (err) { /* ignore */ }
    } else if (identifier && identifier.value && password) {
      try { password.focus(); } catch (err) { /* ignore */ }
    }
  }
})();
