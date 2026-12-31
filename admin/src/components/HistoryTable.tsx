import type { HistoryRecord } from '@/lib/api';

interface HistoryTableProps {
  records: HistoryRecord[];
  loading?: boolean;
}

const EMPTY_VALUE = '\u2014';

function formatTimestamp(value: string): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleString();
}

function formatDuration(value: number | null): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return EMPTY_VALUE;
  return `${value.toLocaleString()} ms`;
}

export function describeActionKind(record: HistoryRecord): {
  label: string;
  badgeClass: string;
  isRuleChange: boolean;
} {
  const fn = (record.input_filename || '').toLowerCase();
  if (
    fn.startsWith('rule_') ||
    fn.startsWith('cond_rule_') ||
    fn.startsWith('report_rule_') ||
    fn.startsWith('operation_')
  ) {
    return { label: 'Rule Change', badgeClass: 'badge-danger', isRuleChange: true };
  }
  if (fn.startsWith('template_')) {
    return { label: 'Template', badgeClass: 'badge-muted', isRuleChange: true };
  }
  if (fn.startsWith('file_delete_') || fn.startsWith('slot_') || fn.startsWith('ir_status_cb_delete')) {
    return { label: 'Delete / Slot', badgeClass: 'badge-danger', isRuleChange: false };
  }
  return { label: record.activity_type, badgeClass: 'badge-muted', isRuleChange: false };
}

export function HistoryTable({ records, loading = false }: HistoryTableProps) {
  if (loading && records.length === 0) {
    return (
      <div className="section">
        <div className="empty">Loading report history...</div>
      </div>
    );
  }

  if (records.length === 0) {
    return (
      <div className="section">
        <div className="empty">No report history records found for this selection.</div>
      </div>
    );
  }

  return (
    <div className="section">
      <div className="section-title">
        Report History
        <span className="badge badge-muted" style={{ marginLeft: 'auto' }}>
          {records.length} shown
        </span>
      </div>
      <div className="table-wrap">
        <table className="history-table">
          <thead>
            <tr>
              <th>User</th>
              <th>Activity Type</th>
              <th>Report / File Name</th>
              <th>Date &amp; Time</th>
              <th>Status</th>
              <th>Duration</th>
              <th>Category</th>
            </tr>
          </thead>
          <tbody>
            {records.map((r) => {
              const actionKind = describeActionKind(r);
              return (
                <tr key={r.activity_id}>
                  <td>
                    <span title={r.user_id}>{r.username || r.user_id}</span>
                  </td>
                  <td>
                    <span className={`badge ${actionKind.badgeClass}`}>{actionKind.label}</span>
                  </td>
                  <td>{r.input_filename || EMPTY_VALUE}</td>
                  <td>
                    <time dateTime={r.timestamp} title={r.timestamp}>
                      {formatTimestamp(r.timestamp)}
                    </time>
                  </td>
                  <td>
                    <span
                      className={`badge ${r.status === 'Success' ? 'badge-success' : 'badge-danger'}`}
                    >
                      {r.status}
                    </span>
                  </td>
                  <td>{formatDuration(r.duration_ms)}</td>
                  <td>
                    <span
                      className={`badge ${r.category === 'Payment' ? 'badge-success' : 'badge-muted'}`}
                    >
                      {r.category}
                    </span>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}
