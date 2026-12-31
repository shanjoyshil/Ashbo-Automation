import { useCallback, useEffect, useState, type FormEvent } from 'react';
import {
  apiCreateUser,
  apiDeleteUser,
  apiListUsers,
  apiResetPassword,
  apiSetUserActive,
  getErrorMessage,
  normalizeUsername,
  portalEmailFor,
  type AdminUser,
  type UserRole,
} from '@/lib/api';
import { useAuth } from '@/lib/auth';
import { isValidUsername, validatePassword } from '@/lib/validation';

export function Users() {
  const { user: currentUser } = useAuth();
  const [users, setUsers] = useState<AdminUser[]>([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState('');
  const [notice, setNotice] = useState('');
  const [actionError, setActionError] = useState('');

  const [createUsername, setCreateUsername] = useState('');
  const [createPassword, setCreatePassword] = useState('');
  const [createRole, setCreateRole] = useState<UserRole>('user');
  const [creating, setCreating] = useState(false);

  const [busyUserId, setBusyUserId] = useState<string | null>(null);

  const [resetTarget, setResetTarget] = useState<AdminUser | null>(null);
  const [resetPassword, setResetPassword] = useState('');
  const [resetConfirm, setResetConfirm] = useState('');
  const [resetError, setResetError] = useState('');
  const [resetting, setResetting] = useState(false);

  const loadUsers = useCallback(async (showSpinner: boolean) => {
    if (showSpinner) setLoading(true);
    setLoadError('');
    try {
      const res = await apiListUsers();
      setUsers(res.users);
    } catch (err) {
      setLoadError(getErrorMessage(err, 'Could not load users.'));
    } finally {
      if (showSpinner) setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadUsers(true);
  }, [loadUsers]);

  const clearMessages = () => {
    setNotice('');
    setActionError('');
  };

  const handleCreate = async (e: FormEvent) => {
    e.preventDefault();
    clearMessages();

    const username = normalizeUsername(createUsername);
    if (!isValidUsername(username)) {
      setActionError(
        'Username must be 3-32 characters using letters, numbers, dots, underscores, or hyphens, and must start and end with a letter or number.',
      );
      return;
    }
    const passwordProblem = validatePassword(createPassword);
    if (passwordProblem) {
      setActionError(passwordProblem);
      return;
    }

    setCreating(true);
    try {
      const { user } = await apiCreateUser({
        username,
        password: createPassword,
        role: createRole,
      });
      setNotice(
        `${user.role === 'admin' ? 'Admin' : 'User'} "${user.username}" (${user.email}) created.`,
      );
      setCreateUsername('');
      setCreatePassword('');
      setCreateRole('user');
      await loadUsers(false);
    } catch (err) {
      setActionError(getErrorMessage(err, 'Could not create user.'));
    } finally {
      setCreating(false);
    }
  };

  const handleDelete = async (target: AdminUser) => {
    if (busyUserId || target.id === currentUser?.id) return;
    const roleLabel = target.role === 'admin' ? 'admin' : 'user';
    if (
      !window.confirm(
        `Permanently delete ${roleLabel} "${target.username}" (${target.email})? This cannot be undone.`,
      )
    ) {
      return;
    }

    clearMessages();
    setBusyUserId(target.id);
    try {
      await apiDeleteUser(target.id);
      setUsers((current) => current.filter((u) => u.id !== target.id));
      setNotice(`Account "${target.username}" was permanently deleted.`);
    } catch (err) {
      setActionError(getErrorMessage(err, 'Could not delete user.'));
    } finally {
      setBusyUserId(null);
    }
  };

  const handleToggle = async (target: AdminUser) => {
    if (target.role !== 'user' || busyUserId) return;
    if (
      target.is_active &&
      !window.confirm(`Disable "${target.username}"? They will not be able to sign in until re-enabled.`)
    ) {
      return;
    }

    clearMessages();
    setBusyUserId(target.id);
    try {
      const res = await apiSetUserActive(target.id, !target.is_active);
      setUsers((current) => current.map((u) => (u.id === res.user.id ? res.user : u)));
      setNotice(`User "${res.user.username}" was ${res.user.is_active ? 'enabled' : 'disabled'}.`);
    } catch (err) {
      setActionError(getErrorMessage(err, 'Could not update user status.'));
    } finally {
      setBusyUserId(null);
    }
  };

  const openReset = (target: AdminUser) => {
    clearMessages();
    setResetTarget(target);
    setResetPassword('');
    setResetConfirm('');
    setResetError('');
  };

  const closeReset = () => {
    if (resetting) return;
    setResetTarget(null);
    setResetPassword('');
    setResetConfirm('');
    setResetError('');
  };

  const handleReset = async (e: FormEvent) => {
    e.preventDefault();
    if (!resetTarget) return;
    setResetError('');

    const passwordProblem = validatePassword(resetPassword);
    if (passwordProblem) {
      setResetError(passwordProblem);
      return;
    }
    if (resetPassword !== resetConfirm) {
      setResetError('Passwords do not match.');
      return;
    }

    setResetting(true);
    try {
      await apiResetPassword(resetTarget.id, resetPassword);
      setNotice(`Password updated for "${resetTarget.username}".`);
      setResetTarget(null);
      setResetPassword('');
      setResetConfirm('');
    } catch (err) {
      setResetError(getErrorMessage(err, 'Could not reset password.'));
    } finally {
      setResetting(false);
    }
  };

  const createdEmailPreview = createUsername.trim() ? portalEmailFor(createUsername) : '';

  return (
    <>
      <header className="page-header">
        <div>
          <h1>User Management</h1>
          <p className="sub">
            Create normal users or admins, reset passwords, disable accounts, or permanently delete
            users. You cannot delete your own account.
          </p>
        </div>
        <button
          type="button"
          className="btn btn-outline"
          onClick={() => {
            clearMessages();
            void loadUsers(true);
          }}
          disabled={loading}
        >
          {loading ? 'Refreshing...' : 'Refresh'}
        </button>
      </header>

      {loadError && (
        <div className="alert alert-error" role="alert">
          {loadError}
        </div>
      )}
      {actionError && (
        <div className="alert alert-error" role="alert">
          {actionError}
        </div>
      )}
      {notice && (
        <div className="alert alert-success" role="status">
          {notice}
        </div>
      )}

      <div className="section">
        <div className="section-title">Users</div>
        <div className="table-wrap">
          <table className="users-table">
            <thead>
              <tr>
                <th>Username</th>
                <th>Email</th>
                <th>Role</th>
                <th>Status</th>
                <th>Actions</th>
              </tr>
            </thead>
            <tbody>
              {loading ? (
                <tr>
                  <td colSpan={5} className="empty-cell">
                    Loading users...
                  </td>
                </tr>
              ) : users.length === 0 && !loadError ? (
                <tr>
                  <td colSpan={5} className="empty-cell">
                    No users found.
                  </td>
                </tr>
              ) : (
                users.map((u) => {
                  const isAdmin = u.role === 'admin';
                  const isSelf = u.id === currentUser?.id;
                  const activeAdminCount = users.filter((item) => item.role === 'admin' && item.is_active).length;
                  const isLastActiveAdmin = isAdmin && u.is_active && activeAdminCount <= 1;
                  const rowBusy = busyUserId === u.id;
                  return (
                    <tr key={u.id}>
                      <td>
                        {u.username || '\u2014'}
                        {isSelf && <span className="badge badge-muted" style={{ marginLeft: '6px' }}>You</span>}
                      </td>
                      <td>{u.email || '\u2014'}</td>
                      <td>
                        <span className={`badge ${isAdmin ? 'badge-danger' : 'badge-muted'}`}>
                          {u.role}
                        </span>
                      </td>
                      <td>
                        <span className={`badge ${u.is_active ? 'badge-success' : 'badge-danger'}`}>
                          {u.is_active ? 'Active' : 'Disabled'}
                        </span>
                      </td>
                      <td>
                        {isSelf ? (
                          <span className="protected-label">Current Admin</span>
                        ) : isAdmin ? (
                          <div className="row-actions">
                            <button
                              type="button"
                              className="btn btn-sm btn-outline-danger"
                              onClick={() => void handleDelete(u)}
                              disabled={rowBusy || resetting || isLastActiveAdmin}
                              title={isLastActiveAdmin ? 'Cannot delete the last active admin' : 'Delete admin account'}
                            >
                              {rowBusy ? 'Deleting...' : 'Delete'}
                            </button>
                          </div>
                        ) : (
                          <div className="row-actions">
                            <button
                              type="button"
                              className="btn btn-sm btn-outline"
                              onClick={() => openReset(u)}
                              disabled={rowBusy || resetting}
                            >
                              Reset Password
                            </button>
                            <button
                              type="button"
                              className={`btn btn-sm ${u.is_active ? 'btn-outline-danger' : 'btn-outline'}`}
                              onClick={() => void handleToggle(u)}
                              disabled={rowBusy || resetting}
                            >
                              {rowBusy ? 'Saving...' : u.is_active ? 'Disable' : 'Enable'}
                            </button>
                            <button
                              type="button"
                              className="btn btn-sm btn-outline-danger"
                              onClick={() => void handleDelete(u)}
                              disabled={rowBusy || resetting}
                            >
                              {rowBusy ? 'Deleting...' : 'Delete'}
                            </button>
                          </div>
                        )}
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>
      </div>

      <div className="section create-section">
        <div className="section-title">Create Account</div>
        <form onSubmit={handleCreate}>
          <div className="form-grid">
            <div className="field">
              <label htmlFor="create-username">Username</label>
              <input
                id="create-username"
                type="text"
                value={createUsername}
                onChange={(e) => setCreateUsername(e.target.value)}
                placeholder="e.g. user1"
                autoComplete="off"
                disabled={creating}
              />
            </div>
            <div className="field">
              <label htmlFor="create-password">Temporary password</label>
              <input
                id="create-password"
                type="password"
                value={createPassword}
                onChange={(e) => setCreatePassword(e.target.value)}
                placeholder="At least 8 characters, letter + number"
                autoComplete="new-password"
                disabled={creating}
              />
            </div>
            <div className="field">
              <label htmlFor="create-role">Role</label>
              <select
                id="create-role"
                value={createRole}
                onChange={(e) => setCreateRole(e.target.value as UserRole)}
                disabled={creating}
              >
                <option value="user">Normal User</option>
                <option value="admin">Admin</option>
              </select>
            </div>
            <button type="submit" className="btn btn-primary" disabled={creating}>
              {creating ? 'Creating...' : createRole === 'admin' ? 'Create Admin' : 'Create User'}
            </button>
          </div>
          <p className="hint">
            {createdEmailPreview ? (
              <>
                Login email: <strong>{createdEmailPreview}</strong>
              </>
            ) : (
              'Login email is generated from the username.'
            )}{' '}
            Normal users sign in to the local portal with this username and password; admins can
            also access this Admin Panel.
          </p>
        </form>
      </div>

      {resetTarget && (
        <div
          className="modal-backdrop"
          onClick={(e) => {
            if (e.target === e.currentTarget) closeReset();
          }}
        >
          <div
            className="modal"
            role="dialog"
            aria-modal="true"
            aria-labelledby="reset-password-title"
          >
            <h2 id="reset-password-title">Reset Password</h2>
            <p className="sub">
              Set a new temporary password for <strong>{resetTarget.username}</strong>.
            </p>
            {resetError && (
              <div className="alert alert-error" role="alert">
                {resetError}
              </div>
            )}
            <form onSubmit={handleReset}>
              <div className="field">
                <label htmlFor="reset-password">New password</label>
                <input
                  id="reset-password"
                  type="password"
                  value={resetPassword}
                  onChange={(e) => setResetPassword(e.target.value)}
                  placeholder="At least 8 characters, letter + number"
                  autoComplete="new-password"
                  autoFocus
                  disabled={resetting}
                />
              </div>
              <div className="field">
                <label htmlFor="reset-confirm">Confirm new password</label>
                <input
                  id="reset-confirm"
                  type="password"
                  value={resetConfirm}
                  onChange={(e) => setResetConfirm(e.target.value)}
                  autoComplete="new-password"
                  disabled={resetting}
                />
              </div>
              <div className="modal-actions">
                <button
                  type="button"
                  className="btn btn-outline"
                  onClick={closeReset}
                  disabled={resetting}
                >
                  Cancel
                </button>
                <button type="submit" className="btn btn-primary" disabled={resetting}>
                  {resetting ? 'Updating...' : 'Update Password'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </>
  );
}
