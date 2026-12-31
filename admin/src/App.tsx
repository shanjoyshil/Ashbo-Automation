import { BrowserRouter, Navigate, Outlet, Route, Routes, useLocation } from 'react-router-dom';
import { AdminLayout } from '@/components/AdminLayout';
import { AuthProvider, useAuth } from '@/lib/auth';
import { Dashboard } from '@/pages/Dashboard';
import { Login } from '@/pages/Login';
import { Users } from '@/pages/Users';

/**
 * Route guard: waits for session bootstrap, then requires an active admin
 * profile confirmed by /api/me. The Admin API enforces the same rule on every
 * request, so this is a UX gate and not the security boundary.
 */
function ProtectedRoute() {
  const { user, loading } = useAuth();
  const location = useLocation();

  if (loading) {
    return (
      <div className="page-loader" role="status">
        Checking your session...
      </div>
    );
  }

  if (!user || user.role !== 'admin' || user.is_active !== true) {
    return <Navigate to="/login" replace state={{ from: location.pathname }} />;
  }

  return <Outlet />;
}

function AppRoutes() {
  return (
    <Routes>
      <Route path="/" element={<Navigate to="/dashboard" replace />} />
      <Route path="/login" element={<Login />} />
      <Route element={<ProtectedRoute />}>
        <Route element={<AdminLayout />}>
          <Route path="/dashboard" element={<Dashboard />} />
          <Route path="/users" element={<Users />} />
        </Route>
      </Route>
      <Route path="*" element={<Navigate to="/dashboard" replace />} />
    </Routes>
  );
}

export default function App() {
  return (
    <BrowserRouter>
      <AuthProvider>
        <AppRoutes />
      </AuthProvider>
    </BrowserRouter>
  );
}
