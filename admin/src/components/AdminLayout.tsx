import { useEffect, useState } from 'react';
import { NavLink, Outlet, useLocation } from 'react-router-dom';
import { apiDownloadPortal, getErrorMessage } from '@/lib/api';
import { useAuth } from '@/lib/auth';

export function AdminLayout() {
  const { user, logout } = useAuth();
  const [menuOpen, setMenuOpen] = useState(false);
  const [loggingOut, setLoggingOut] = useState(false);
  const [downloading, setDownloading] = useState(false);
  const [downloadError, setDownloadError] = useState('');
  const location = useLocation();

  useEffect(() => {
    setMenuOpen(false);
  }, [location.pathname]);

  const handleDownloadPortal = async () => {
    if (downloading) return;
    setDownloadError('');
    setDownloading(true);
    try {
      await apiDownloadPortal();
    } catch (err) {
      setDownloadError(getErrorMessage(err, 'Could not download portal ZIP.'));
    } finally {
      setDownloading(false);
    }
  };

  const handleLogout = async () => {
    if (loggingOut) return;
    setLoggingOut(true);
    try {
      await logout();
    } finally {
      setLoggingOut(false);
    }
  };

  const navClass = ({ isActive }: { isActive: boolean }) => (isActive ? 'active' : '');

  return (
    <div className="layout">
      {menuOpen && (
        <div
          className="sidebar-overlay"
          aria-hidden="true"
          onClick={() => setMenuOpen(false)}
        />
      )}

      <aside className={`sidebar${menuOpen ? ' open' : ''}`} aria-label="Admin navigation">
        <div className="brand">
          <span>Admin Portal</span>
          <span className="brand-sub">IR &amp; Payment Reports</span>
        </div>
        <nav aria-label="Main">
          <ul className="nav">
            <li>
              <NavLink to="/dashboard" className={navClass}>
                Dashboard
              </NavLink>
            </li>
            <li>
              <NavLink to="/users" className={navClass}>
                User Management
              </NavLink>
            </li>
          </ul>
        </nav>
        <div className="sidebar-footer">
          {user && (
            <div className="sidebar-user" title={user.email}>
              <div className="sidebar-user-name">{user.username || 'Administrator'}</div>
              <div className="sidebar-user-email">{user.email}</div>
            </div>
          )}
          {downloadError && (
            <div className="alert alert-error" role="alert" style={{ marginBottom: 8, fontSize: 12 }}>
              {downloadError}
            </div>
          )}
          <button
            type="button"
            className="logout-btn"
            style={{ marginBottom: 8 }}
            onClick={handleDownloadPortal}
            disabled={downloading}
          >
            {downloading ? 'Downloading...' : 'Download Local App (ZIP)'}
          </button>
          <button
            type="button"
            className="logout-btn"
            onClick={handleLogout}
            disabled={loggingOut}
          >
            {loggingOut ? 'Logging out...' : 'Logout'}
          </button>
        </div>
      </aside>

      <div className="main">
        <div className="mobile-bar">
          <button
            type="button"
            className="menu-btn"
            aria-label="Open navigation"
            aria-expanded={menuOpen}
            onClick={() => setMenuOpen(true)}
          >
            Menu
          </button>
          <span className="mobile-brand">Admin Portal</span>
        </div>
        <Outlet />
      </div>
    </div>
  );
}
