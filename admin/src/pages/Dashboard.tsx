import { useEffect, useMemo, useState } from 'react';
import { describeActionKind, HistoryTable } from '@/components/HistoryTable';
import {
  apiHistory,
  apiListUsers,
  getErrorMessage,
  type AdminUser,
  type HistoryCategory,
  type HistoryRecord,
} from '@/lib/api';

function csvCell(value: unknown): string {
  const raw = value === null || value === undefined ? '' : String(value);
  const safe = /^[=+\-@\t\r]/.test(raw) ? `'${raw}` : raw;
  return `"${safe.replace(/"/g, '""')}"`;
}

const CATEGORY_COPY: Record<HistoryCategory, { title: string; sub: string }> = {
  IR: {
    title: 'IR Dashboard',
    sub: 'Recent IR report activity across users. History older than 30 days is removed automatically.',
  },
  Payment: {
    title: 'Payment Dashboard',
    sub: 'Recent Payment report activity across users. History older than 30 days is removed automatically.',
  },
  System: {
    title: 'System / Auth Activity',
    sub: 'Recent Login and Logout activity across users. History older than 30 days is removed automatically.',
  },
};

export function Dashboard() {
  const [category, setCategory] = useState<HistoryCategory>('IR');
  const [users, setUsers] = useState<AdminUser[]>([]);
  const [userFilter, setUserFilter] = useState('');
  const [dateFrom, setDateFrom] = useState('');
  const [dateTo, setDateTo] = useState('');
  const [statusFilter, setStatusFilter] = useState<'' | 'Success' | 'Failed'>('');
  const [searchQuery, setSearchQuery] = useState('');
  const [records, setRecords] = useState<HistoryRecord[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [refreshKey, setRefreshKey] = useState(0);

  // User filter options are optional; history still loads if this fails.
  useEffect(() => {
    let cancelled = false;
    apiListUsers()
      .then((res) => {
        if (!cancelled) setUsers(res.users);
      })
      .catch(() => {
        if (!cancelled) setUsers([]);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError('');

    apiHistory({
      category,
      userId: userFilter || undefined,
      dateFrom: dateFrom || undefined,
      dateTo: dateTo || undefined,
    })
      .then((res) => {
        if (!cancelled) setRecords(res.records);
      })
      .catch((err) => {
        if (!cancelled) {
          setRecords([]);
          setError(getErrorMessage(err, 'Could not load report history.'));
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });

    return () => {
      cancelled = true;
    };
  }, [category, userFilter, dateFrom, dateTo, refreshKey]);

  const filteredRecords = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    return records.filter((r) => {
      if (statusFilter && r.status !== statusFilter) return false;
      if (q) {
        const actionLabel = describeActionKind(r).label.toLowerCase();
        const hay = `${r.username || ''} ${r.user_id} ${r.activity_type} ${actionLabel} ${r.input_filename || ''} ${r.status}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }, [records, statusFilter, searchQuery]);

  const stats = useMemo(() => {
    const total = filteredRecords.length;
    const successful = filteredRecords.filter((r) => r.status === 'Success').length;
    const failed = filteredRecords.filter((r) => r.status === 'Failed').length;
    const durations = filteredRecords
      .map((r) => r.duration_ms)
      .filter((d): d is number => typeof d === 'number' && Number.isFinite(d));
    const avgDuration =
      durations.length > 0
        ? Math.round(durations.reduce((sum, value) => sum + value, 0) / durations.length)
        : null;
    return { total, successful, failed, avgDuration };
  }, [filteredRecords]);

  const handleExportCsv = () => {
    const header = ['User', 'Action', 'Activity Type', 'Report / File / Rule', 'Timestamp', 'Status', 'Duration (ms)', 'Category'];
    const lines = [
      header.map(csvCell).join(','),
      ...filteredRecords.map((r) =>
        [
          r.username || r.user_id,
          describeActionKind(r).label,
          r.activity_type,
          r.input_filename || '',
          r.timestamp,
          r.status,
          r.duration_ms ?? '',
          r.category,
        ]
          .map(csvCell)
          .join(','),
      ),
    ];
    const blob = new Blob([lines.join('\r\n')], { type: 'text/csv;charset=utf-8;' });
    const url = URL.createObjectURL(blob);
    try {
      const a = document.createElement('a');
      a.href = url;
      const stamp = new Date().toISOString().slice(0, 10);
      a.download = `audit_history_${category.toLowerCase()}_${stamp}.csv`;
      document.body.appendChild(a);
      a.click();
      a.remove();
    } finally {
      URL.revokeObjectURL(url);
    }
  };

  const copy = CATEGORY_COPY[category];

  return (
    <>
      <header className="page-header">
        <div>
          <h1>{copy.title}</h1>
          <p className="sub">{copy.sub}</p>
        </div>
        <div className="row-actions">
          <button
            type="button"
            className="btn btn-outline"
            onClick={handleExportCsv}
            disabled={loading || filteredRecords.length === 0}
          >
            Export CSV
          </button>
          <button
            type="button"
            className="btn btn-outline"
            onClick={() => setRefreshKey((key) => key + 1)}
            disabled={loading}
          >
            {loading ? 'Refreshing...' : 'Refresh'}
          </button>
        </div>
      </header>

      <div className="cards">
        <div className="card">
          <div className="label">Total records</div>
          <div className="value">{stats.total}</div>
        </div>
        <div className="card">
          <div className="label">Successful</div>
          <div className="value value-success">{stats.successful}</div>
        </div>
        <div className="card">
          <div className="label">Failed</div>
          <div className="value value-danger">{stats.failed}</div>
        </div>
        <div className="card">
          <div className="label">Avg duration</div>
          <div className="value">
            {stats.avgDuration === null ? '\u2014' : `${stats.avgDuration.toLocaleString()} ms`}
          </div>
        </div>
      </div>

      <div className="toolbar">
        <div className="tabs" role="tablist" aria-label="Report category">
          {(['IR', 'Payment', 'System'] as const).map((tab) => (
            <button
              key={tab}
              type="button"
              role="tab"
              aria-selected={category === tab}
              className={`tab${category === tab ? ' active' : ''}`}
              onClick={() => setCategory(tab)}
            >
              {tab} Dashboard
            </button>
          ))}
        </div>

        <div className="filter-control">
          <label htmlFor="history-user-filter">User</label>
          <select
            id="history-user-filter"
            value={userFilter}
            onChange={(e) => setUserFilter(e.target.value)}
          >
            <option value="">All users</option>
            {users.map((u) => (
              <option key={u.id} value={u.id}>
                {u.username || u.email || u.id}
              </option>
            ))}
          </select>
          <label htmlFor="history-date-from">From</label>
          <input
            id="history-date-from"
            type="date"
            value={dateFrom}
            onChange={(e) => setDateFrom(e.target.value)}
          />
          <label htmlFor="history-date-to">To</label>
          <input
            id="history-date-to"
            type="date"
            value={dateTo}
            onChange={(e) => setDateTo(e.target.value)}
          />
          <label htmlFor="history-status-filter">Status</label>
          <select
            id="history-status-filter"
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value as '' | 'Success' | 'Failed')}
          >
            <option value="">All</option>
            <option value="Success">Success</option>
            <option value="Failed">Failed</option>
          </select>
          <label htmlFor="history-search">Search</label>
          <input
            id="history-search"
            type="search"
            placeholder="User, file, or rule..."
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
          />
          {(dateFrom || dateTo || userFilter || statusFilter || searchQuery) && (
            <button
              type="button"
              className="btn btn-sm btn-outline"
              onClick={() => {
                setUserFilter('');
                setDateFrom('');
                setDateTo('');
                setStatusFilter('');
                setSearchQuery('');
              }}
            >
              Clear
            </button>
          )}
        </div>
      </div>

      {error && (
        <div className="alert alert-error" role="alert">
          {error}
        </div>
      )}

      <HistoryTable records={filteredRecords} loading={loading} />
    </>
  );
}
