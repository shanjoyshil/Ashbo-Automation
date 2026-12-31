# Follow-up Management — Workflow Discovery

## 1. Objective

Operational emails for Card Update, Prepaid Activation, and Postpaid Activation arrive continuously. Manual tracking causes missed follow-ups, unclear ownership, and overdue cases.

The **primary purpose** of this system is **case tracking and follow-up monitoring**, not full automation.

The system must:
- receive or ingest incoming request emails
- identify the process type
- create a follow-up case for each request
- track the current workflow step for each case
- identify what action is required next
- identify who/which team is responsible for the next action
- detect cases that are waiting too long or are overdue
- prevent emails/cases from being missed or forgotten
- provide a clear operational dashboard showing all cases and their statuses
- **eventually** automate parts of the workflow where appropriate

Many business actions will remain manual. The system's first responsibility is to **track and monitor** the workflow and make sure no case is forgotten.

## 2. Initial Process Types

- **Card Update** — Request to update card details/status
- **Prepaid Activation** — New prepaid connection activation workflow
- **Postpaid Activation** — New postpaid connection activation workflow

## 3. Common Workflow Concept

A generic case lifecycle applicable to all process types:

```text
Incoming
  ↓
Identified
  ↓
Validation
  ↓
Processing
  ↓
Waiting
  ↓
Action Required
  ↓
Completed
```

Notes:
- Not every case passes through every stage
- Some stages may repeat
- "Waiting" and "Action Required" are distinct states

## 4. Generic Status Definitions

These status values should apply across all process types:

| Status | Meaning |
|--------|---------|
| `incoming` | Request received, not yet processed |
| `identified` | Process type recognized, case created |
| `validating` | Under validation |
| `processing` | Active processing |
| `waiting` | Waiting for external input/team |
| `action_required` | Needs manual action from operator |
| `completed` | Successfully finished |
| `rejected` | Failed or rejected |
| `overdue` | Past expected completion time |

## 5. Process-Specific Considerations

### Prepaid Activation
Likely stages: Information Check → Deduction → Tanvir Bhai Approval → Esypay Approved → Activation Email → CBS Upload Request → Waiting for CBS → CBS Uploaded → CBS Reply Forwarded → Completed

Key properties:
- May involve CBS (Core Banking System) interaction
- Has customer/requester reply step
- May require deduction before activation
- Cross-check between email body and attachment is a **manual business activity** at this stage

### Postpaid Activation
Likely stages: Deduction → Dollar Deduction → Posting → Posting Reply → Customer/Requester Reply → Other operational checks → Completed

Key properties:
- Multiple deduction types (local vs dollar)
- Posting step required
- Additional operational checks beyond prepaid

### Card Update
Broadly similar to parts of Postpaid Activation but with its own rules.

Key properties:
- May share validation and posting steps with Postpaid
- Has its own business rules for card-specific validation
- May have different approval flow

## 6. Future Architecture Requirements

The system must support:

- Common workflow step definitions shared across processes
- Process-specific step sequences
- Conditional branching (different steps for different conditions)
- Waiting states with timeout/overdue detection
- Manual action states assigned to specific teams/operators
- Automatic action states (system-driven, added progressively)
- Completion and failure/rejection states
- Audit trail of step transitions
- Case search and filtering by process type, status, date, assignee
- Dashboard with process-type filters and overdue indicators

## 7. Non-Goals

- Do NOT implement in this phase
- Do NOT modify existing business logic
- Do NOT create database tables yet
- Do NOT create Flask routes yet
