# Follow-up Tracking System — Architecture

## 1. Objective

Build a **workflow and follow-up tracking system** for operational email-driven processes. The system creates and tracks a **Case** for each incoming request email, monitors its progress through business workflow steps, and makes sure no case is missed, forgotten, or left without clear ownership.

This is **not** an automation platform. Business actions (sending emails, uploading files, calling people) remain manual. The system only **records** what happened and **surfaces** what needs to happen next.

## 2. Scope

**In scope:**
- Case creation from incoming request emails
- Case tracking through process-specific workflow steps
- Waiting-state monitoring and follow-up reminders
- Ownership and responsibility tracking
- Dashboard showing all cases, their statuses, and required actions
- Audit history of case transitions

**Out of scope (for now):**
- Automating email sending
- Automating file uploads (Esypay, CBS, etc.)
- Automating phone calls
- Making business decisions (approve/decline)
- Cross-checking email body vs attachment automatically

## 3. What the System Tracks

For every case, the system maintains:

| Category | Fields |
|----------|--------|
| Identity | Case ID, Process Type, Original Email Reference (EntryID / Message-ID), Email Subject, Received Time |
| Customer | MSISDN / Customer Identifier, Requester / Sender |
| Workflow | Current Step, Current Status, Next Action, Responsible Person / Team |
| Timing | Created At, Last Action At, Waiting Since, Completion Time, Decline Time |
| Follow-up | Reminder Count, Last Reminder At, Next Reminder At, Follow-up State |
| Outcome | Completion State (Completed / Declined / Pending), Decline Reason |
| Notes | Operator Notes, Priority |
| History | Audit trail of all status changes and manual actions |

## 4. What Remains Manual

The following business activities are **not** automated by this system:

- Reading and validating email content and attachments
- Cross-checking body vs attachment
- Creating and uploading deduction batches
- Sending any emails (activation, CBS request, decline, etc.)
- Calling people for reminders
- Uploading to Esypay or CBS
- Approving or declining business requests

Operators perform these actions externally and then **record** the result in the tracking system.

## 5. Case Model

```python
@dataclass
class Case:
    case_id: str
    process_type: str  # "prepaid_activation", "postpaid_activation", "card_update"
    original_email_ref: str  # Outlook EntryID or Message-ID
    email_subject: str
    msisdn: Optional[str]
    requester: Optional[str]
    current_step: str  # e.g., "validation", "waiting_tanvir_approval"
    current_status: str  # e.g., "pending", "in_progress", "waiting", "completed", "declined"
    next_action: Optional[str]
    responsible_person: Optional[str]
    created_at: datetime
    last_action_at: Optional[datetime]
    waiting_since: Optional[datetime]
    completion_time: Optional[datetime]
    decline_reason: Optional[str]
    reminder_count: int = 0
    last_reminder_at: Optional[datetime] = 0
    next_reminder_at: Optional[datetime]
    priority: str = "normal"
    notes: Optional[str] = 0
    audit_history: list[AuditEntry] = field(default_factory=list)
```

## 6. Workflow Model

### 6.1 Process Definition

Each process defines its workflow as an ordered list of **Steps**:

```python
@dataclass
class WorkflowStep:
    step_id: str  # e.g., "validation", "deduction", "tanvir_approval"
    name: str  # Human-readable name
    statuses: list[str]  # Valid statuses while in this step
    next_steps: dict[str, str]  # transition: condition -> next_step_id
    responsible_role: Optional[str]  # e.g., "operator", "tanvir_bhai"
    is_waiting: bool  # True if this step waits for external input
    reminder_rules: Optional[ReminderRules] = None
```

### 6.2 Process Registry

```python
class ProcessRegistry:
    _processes: dict[str, ProcessDefinition] = {}

    def register(self, process: ProcessDefinition) -> None: ...
    def get(self, process_type: str) -> ProcessDefinition: ...
    def get_step(self, process_type: str, step_id: str) -> WorkflowStep: ...
    def get_valid_transitions(self, process_type: str, current_step: str) -> list[str]: ...
```

### 6.3 Prepaid Activation Example

```python
prepaid_activation = ProcessDefinition(
    process_type="prepaid_activation",
    name="Prepaid Activation",
    steps=[
        WorkflowStep(step_id="incoming", name="Incoming Email", ...),
        WorkflowStep(step_id="validation", name="Information Check", ...),
        WorkflowStep(step_id="ready_for_deduction", name="Ready for Deduction", ...),
        WorkflowStep(step_id="deduction_batch_created", name="Deduction Batch Created", ...),
        WorkflowStep(step_id="uploaded_esypay", name="Uploaded to Esypay", ...),
        WorkflowStep(step_id="waiting_tanvir_approval", name="Waiting for Tanvir Bhai Approval", is_waiting=True, ...),
        WorkflowStep(step_id="approved", name="Approved", ...),
        WorkflowStep(step_id="declined", name="Declined", ...),
        WorkflowStep(step_id="activation_email_sent", name="Activation Email Sent", ...),
        WorkflowStep(step_id="cbs_request_sent", name="CBS Upload Request Sent", ...),
        WorkflowStep(step_id="waiting_cbs", name="Waiting for CBS", is_waiting=True, ...),
        WorkflowStep(step_id="cbs_uploaded", name="CBS Uploaded", ...),
        WorkflowStep(step_id="cbs_reply_forwarded", name="CBS Reply Forwarded", ...),
        WorkflowStep(step_id="completed", name="Completed", ...),
    ],
)
```

## 7. Follow-up / Reminder Model

### 7.1 Reminder Rules per Step

```python
@dataclass
class ReminderRules:
    initial_wait_minutes: int  # e.g., 60 for CBS
    reminder_interval_minutes: Optional[int]  # e.g., None = operator judgment
    max_reminders: Optional[int]  # e.g., None = unlimited
    escalation_path: Optional[list[str]]  # e.g., ["supervisor"]
    auto_escalate: bool = False  # True if system should auto-escalate
```

### 7.2 Follow-up State

```python
@dataclass
class FollowUpState:
    case_id: str
    waiting_for: str  # e.g., "Tanvir Bhai", "Requester"
    waiting_since: datetime
    reminder_count: int
    last_reminder_at: Optional[datetime]
    next_reminder_at: Optional[datetime]
    reminder_rule: ReminderRules
    is_overdue: bool = False
```

### 7.3 Reminder Tracking

The system tracks:
- When a case entered a waiting state
- How many reminders have been issued
- When the last reminder was issued
- When the next reminder is due
- Whether the case is overdue

**The system does not send reminders automatically.** It surfaces them on the dashboard and allows the operator to record that a reminder was given.

## 8. Audit History

Every case maintains an append-only audit trail:

```python
@dataclass
class AuditEntry:
    timestamp: datetime
    action: str  # e.g., "step_changed", "reminder_given", "note_added"
    from_step: Optional[str]
    to_step: Optional[str]
    from_status: Optional[str]
    to_status: Optional[str]
    responsible_person: Optional[str]
    notes: Optional[str]
    operator: Optional[str]  # Who recorded this action
```

Example entries:
- `2026-08-20 09:00` — Case created (from incoming email)
- `2026-08-20 09:05` — Step changed: `incoming` → `validation`
- `2026-08-20 09:35` — Step changed: `validation` → `ready_for_deduction`
- `2026-08-20 10:00` — Reminder given to Tanvir Bhai
- `2026-08-20 10:35` — Step changed: `waiting_cbs` → `completed`

## 9. Dashboard Concept

The dashboard is the primary interface for the operations team.

### 9.1 Summary Cards

- Total Cases
- Pending
- In Progress
- Waiting
- Completed
- Declined
- Overdue / Follow-up Required

### 9.2 Case Table

Columns:
- Case ID
- Process
- MSISDN
- Current Step
- Status
- Next Action
- Responsible
- Waiting Since
- Last Action
- Follow-up State
- Created

### 9.3 Filtering & Search

- Filter by process type
- Filter by status
- Filter by responsible person
- Search by MSISDN, Case ID, or subject
- Sort by waiting time, created time, priority

### 9.4 Case Detail View

For each case, show:
- Full case information
- Complete audit history
- Current waiting state and follow-up schedule
- Editable next action and responsible person
- Operator notes
- Ability to advance the case to the next workflow step

## 10. Multi-Process Architecture

### 10.1 Process Independence

Each process (Prepaid Activation, Postpaid Activation, Card Update) defines its own:
- Workflow steps
- Valid transitions
- Status values
- Reminder rules

The tracking infrastructure is shared and process-agnostic.

### 10.2 Folder Structure

```
processes/
    prepaid_activation/
        __init__.py
        definition.py       # WorkflowStep definitions, transitions, reminder rules
        models.py           # Process-specific case extensions (if needed)
    postpaid_activation/
        __init__.py
        definition.py
        models.py
    card_update/
        __init__.py
        definition.py
        models.py
    registry.py             # ProcessRegistry: registers all processes
```

### 10.3 Shared Infrastructure

```
core/
    models.py               # Base Case, AuditEntry, FollowUpState
    exceptions.py           # Shared exceptions
    config.py               # Global configuration
    utils.py                # Shared utilities
    logging.py              # Logging setup
    jobs/
        models.py           # JobState, JobManager (existing, reusable)
        manager.py          # GenericJobManager (existing, reusable)

tracking/
    __init__.py
    case_store.py           # Case CRUD, persistence interface
    case_service.py         # Business logic: create case, advance step, add audit entry
    workflow_engine.py      # Validates transitions against process definition
    reminder_service.py     # Computes reminder schedules, surfaces overdue cases
    dashboard_service.py    # Aggregates data for dashboard views
    export.py               # Case export (Excel, CSV)
```

## 11. Data Flow

```text
Incoming Email
  ↓
[Operator / Future Automation] Identifies process type
  ↓
Case Created (tracking system)
  ↓
Operator performs manual business action
  ↓
Operator records step change in tracking system
  ↓
System validates transition against process definition
  ↓
System updates case state, adds audit entry
  ↓
If step is waiting → System computes follow-up schedule
  ↓
Dashboard reflects current state
  ↓
Operator sees next action, responsible person, waiting time
  ↓
Operator performs next manual action
  ↓
Repeat until case reaches terminal state (Completed / Declined)
```

## 12. Future Extensibility

- **New process types**: Register a new process definition in `processes/registry.py`. No changes to core tracking logic.
- **New workflow steps**: Add steps to the process definition. Existing cases are unaffected.
- **New statuses**: Extend the process definition's status list.
- **New reminder rules**: Configure per-step in the process definition.
- **New dashboard views**: Extend `dashboard_service.py` without changing case model.
- **Persistence swap**: Replace `case_store.py` implementation (file, DB, API) without changing business logic.
- **Automation hooks**: Later, add optional automation triggers alongside manual recording.

## 13. Recommended Folder Structure

```
IR and monitoring check/
├── core/
│   ├── models.py               # Base Case, AuditEntry, FollowUpState
│   ├── exceptions.py           # Shared exceptions
│   ├── config.py               # Global config
│   ├── utils.py                # Shared utilities
│   ├── logging.py              # Logging setup
│   └── jobs/
│       ├── models.py           # JobState, JobManager (existing)
│       └── manager.py          # GenericJobManager (existing)
├── processes/
│   ├── registry.py             # ProcessRegistry
│   ├── prepaid_activation/
│   │   ├── __init__.py
│   │   ├── definition.py       # Workflow steps, transitions, reminder rules
│   │   └── models.py           # Process-specific extensions (optional)
│   ├── postpaid_activation/
│   │   ├── __init__.py
│   │   ├── definition.py
│   │   └── models.py
│   └── card_update/
│       ├── __init__.py
│       ├── definition.py
│       └── models.py
├── tracking/
│   ├── __init__.py
│   ├── case_store.py           # Case persistence (CRUD)
│   ├── case_service.py         # Case business logic
│   ├── workflow_engine.py      # Transition validation
│   ├── reminder_service.py     # Follow-up scheduling
│   ├── dashboard_service.py    # Dashboard data aggregation
│   └── export.py               # Export to Excel/CSV
├── web/
│   ├── app.py                  # Flask app factory
│   └── routes/
│       ├── followup.py         # Follow-up dashboard routes
│       └── ...                 # Existing routes
├── templates/
│   ├── followup/
│   │   ├── dashboard.html
│   │   ├── case_detail.html
│   │   └── case_list.html
│   └── ...                     # Existing templates
├── tests/
│   ├── tracking/
│   │   ├── test_case_service.py
│   │   ├── test_workflow_engine.py
│   │   ├── test_reminder_service.py
│   │   └── test_dashboard_service.py
│   ├── processes/
│   │   ├── test_prepaid_activation.py
│   │   ├── test_postpaid_activation.py
│   │   └── test_card_update.py
│   └── ...                     # Existing tests
├── docs/
│   ├── FOLLOWUP_TRACKING_ARCHITECTURE.md  # This document
│   ├── FOLLOWUP_PREPAID_ACTIVATION.md
│   └── ...                     # Existing docs
├── data/                       # Runtime data (cases DB, exports)
├── logs/                       # Application logs
├── requirements.txt
├── pyproject.toml
└── README.md
```

## 14. Implementation Phases

### Phase 1: Foundation (Week 1)

**Goal:** Establish tracking data model and persistence.

- [ ] Define `Case`, `AuditEntry`, `FollowUpState` in `core/models.py`
- [ ] Implement `tracking/case_store.py` (file-based persistence, e.g., JSON or SQLite)
- [ ] Implement `tracking/case_service.py` (create case, advance step, add audit entry)
- [ ] Implement `processes/registry.py` and `processes/prepaid_activation/definition.py`
- [ ] Write unit tests for case model and case service
- [ ] Write unit tests for Prepaid Activation process definition

**Deliverable:** Working case model and persistence, Prepaid Activation definition loaded.

### Phase 2: Workflow Engine & Validation (Week 2)

**Goal:** Validate workflow transitions and enforce process rules.

- [ ] Implement `tracking/workflow_engine.py` (transition validation)
- [ ] Implement `tracking/reminder_service.py` (follow-up scheduling)
- [ ] Add transition tests for Prepaid Activation
- [ ] Add CLI or script for operators to create and advance cases manually

**Deliverable:** Operators can create cases and advance them through the Prepaid Activation workflow via CLI or simple UI.

### Phase 3: Dashboard (Week 3)

**Goal:** Build the operational dashboard.

- [ ] Implement `tracking/dashboard_service.py` (aggregation, filtering)
- [ ] Add Flask routes in `web/routes/followup.py`
- [ ] Build dashboard templates (`followup/dashboard.html`, `followup/case_detail.html`, `followup/case_list.html`)
- [ ] Add case creation form (manual entry for now)
- [ ] Add case detail view with audit history
- [ ] Add case list with filtering and sorting

**Deliverable:** Functional web dashboard for tracking Prepaid Activation cases.

### Phase 4: Polish & Hardening (Week 4)

**Goal:** Production readiness.

- [ ] Add case export (Excel/CSV)
- [ ] Add search and advanced filtering
- [ ] Add overdue detection and visual indicators
- [ ] Add operator notes and priority
- [ ] Improve error handling and logging
- [ ] Add integration tests for end-to-end case lifecycle
- [ ] Document operator workflow

**Deliverable:** Production-ready follow-up tracking system for Prepaid Activation.

### Phase 5: Extend to Other Processes (Week 5+)

**Goal:** Add Postpaid Activation and Card Update.

- [ ] Define `postpaid_activation/definition.py`
- [ ] Define `card_update/definition.py`
- [ ] Add process-specific statuses and steps
- [ ] Extend dashboard to support process filtering
- [ ] Validate multi-process coexistence

**Deliverable:** Multi-process follow-up tracking system.
