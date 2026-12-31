# Prepaid Activation — Workflow Documentation

## 1. Purpose

This document defines the Prepaid Activation workflow as tracked by the Follow-up Tracking System. It describes the states, transitions, waiting conditions, and manual/system responsibilities for Prepaid Activation cases.

This is a **tracking** document. Business actions remain manual unless explicitly automated in a later phase.

## 2. Trigger

A Prepaid Activation case is created when an operational request email arrives.

Typical subject:
```
Prepaid IR Activation:- <MSISDN>
```

Typical email contents:
- Subscriber Name
- MSISDN / Service Number
- Card Number
- Expiry Date
- Bank Name
- Deductible Amount
- Email address
- Attachment

## 3. Workflow Diagram

```text
Incoming Email
  ↓
Information Check
  ↓
  ├── Incomplete Information
  │     ↓
  │   Waiting for Requester
  │     ↓
  │   [Resume when information received]
  ↓
Ready for Deduction
  ↓
Deduction Batch Created
  ↓
Uploaded to Esypay
  ↓
Waiting for Tanvir Bhai Approval
  ↓
  ├── Declined
  │     ↓
  │   Declined → Completed
  ↓
  └── Approved
        ↓
  Check Esypay Status
        ↓
  ├── Not Approved
  │     ↓
  │   Declined → Completed
  ↓
  └── Approved
        ↓
  Activation Email Sent
        ↓
  CBS Upload Request Sent
        ↓
  Waiting for CBS
        ↓
  ├── CBS Reply Received
  │     ↓
  │   CBS Reply Forwarded
  │     ↓
  │   Completed
  ↓
  └── No CBS Reply
        ↓
  Follow up with Tanvir Bhai
        ↓
  [Repeat until CBS reply arrives]
```

## 4. Workflow Steps

| Step ID | Name | Status | Waiting | Responsible |
|---------|------|--------|---------|-------------|
| `incoming` | Incoming Email | pending | No | operator |
| `validation` | Information Check | in_progress | No | operator |
| `waiting_requester` | Waiting for Requester Information | waiting | Yes | requester |
| `ready_for_deduction` | Ready for Deduction | pending | No | operator |
| `deduction_batch_created` | Deduction Batch Created | in_progress | No | operator |
| `uploaded_esypay` | Uploaded to Esypay | in_progress | No | operator |
| `waiting_tanvir_approval` | Waiting for Tanvir Bhai Approval | waiting | Yes | tanvir_bhai |
| `approved` | Approved | in_progress | No | operator |
| `declined` | Declined | declined | No | operator |
| `activation_email_sent` | Activation Email Sent | in_progress | No | operator |
| `cbs_request_sent` | CBS Upload Request Sent | in_progress | No | operator |
| `waiting_cbs` | Waiting for CBS | waiting | Yes | tanvir_bhai |
| `cbs_uploaded` | CBS Uploaded | in_progress | No | tanvir_bhai |
| `cbs_reply_forwarded` | CBS Reply Forwarded | in_progress | No | operator |
| `completed` | Completed | completed | No | system |

## 5. Waiting States

The system tracks the following waiting states:

| Waiting For | Step ID | Expected Response | Follow-up Behavior |
|-------------|---------|-------------------|-------------------|
| Requester | `waiting_requester` | Missing information provided | Operator resumes workflow when information arrives |
| Tanvir Bhai (approval) | `waiting_tanvir_approval` | Batch approved or declined | No automatic escalation |
| Tanvir Bhai (CBS) | `waiting_cbs` | CBS reply ("Uploaded in CBS") | Wait ~1 hour, then phone reminder; repeat |

## 6. Follow-up Behavior

The system **tracks** follow-up requirements. It does **not** send reminders automatically.

For `waiting_cbs`:
- The case enters a waiting state
- The operator may record follow-up actions manually (e.g., "Called Tanvir Bhai")
- The system surfaces cases that require follow-up
- There is no fixed final deadline
- There is no automatic escalation

For `waiting_requester`:
- The case enters a waiting state
- The operator may record follow-up actions manually
- The system surfaces cases waiting for requester response

## 7. Decline Paths

A case can be declined at multiple points:

1. **Tanvir Bhai declines the batch**
   - Step: `waiting_tanvir_approval` → `declined`
   - Operator sends decline email
   - Case status: `declined`
   - Case is completed

2. **Esypay does not show Approved**
   - Step: `approved` → `declined`
   - Operator sends decline/rejection email
   - Case status: `declined`
   - Case is completed

Both paths result in the same terminal state: `declined`.

## 8. Completion Condition

The case is considered `completed` when:
- The CBS reply has been forwarded to the customer/requester (`cbs_reply_forwarded` → `completed`), OR
- The case has been declined (`declined` → terminal)

No additional verification, database updates, or follow-up actions are performed after completion.

## 9. Manual vs System Responsibility

| Action | Responsibility |
|--------|---------------|
| Reading email body and attachment | Manual (operator) |
| Cross-checking body vs attachment | Manual (operator) |
| Creating deduction batch | Manual (operator) |
| Uploading batch to Esypay | Manual (operator) |
| Tanvir Bhai approval | Manual (Tanvir Bhai) |
| Checking Esypay status | Manual (operator) |
| Sending activation email | Manual (operator) |
| Sending CBS upload request | Manual (operator) |
| Tanvir Bhai CBS upload | Manual (Tanvir Bhai) |
| Calling Tanvir Bhai for reminders | Manual (operator) |
| Forwarding CBS reply | Manual (operator) |
| Recording case state in tracking system | Manual (operator) |
| Advancing workflow step | Manual (operator) |
| Setting next action | Manual (operator) |
| Recording follow-up | Manual (operator) |
| Adding notes | Manual (operator) |

The tracking system:
- Displays current case state
- Surfaces next actions
- Surfaces waiting cases and follow-up requirements
- Records audit history
- Provides dashboard visibility

## 10. Required Case Information

| Field | Source | Notes |
|-------|--------|-------|
| Case ID | System generated | Unique identifier |
| Process type | Fixed | `prepaid_activation` |
| Original email reference | Email | Outlook EntryID or Message-ID |
| Email subject | Email | Original subject line |
| MSISDN | Email body/subject | Customer identifier |
| Requester | Email | Sender email address |
| Current step | Tracking system | Current workflow step |
| Current status | Tracking system | pending / in_progress / waiting / completed / declined |
| Next action | Operator | What needs to happen next |
| Responsible person | Operator | Who is responsible for next action |
| Waiting since | Tracking system | When case entered current waiting state |
| Follow-up state | Tracking system | Reminder count, last reminder, etc. |
| Notes | Operator | Free-text notes |
| Audit history | Tracking system | Append-only record of all actions |

## 11. Audit Events

The system records the following events in the audit trail:

| Event | Trigger |
|-------|---------|
| `case_created` | Case is created |
| `step_changed` | Workflow step is advanced |
| `status_changed` | Case status is manually updated |
| `next_action_set` | Next action is set |
| `follow_up_recorded` | Follow-up is recorded |
| `note_added` | Note is added |
| `case_completed` | Case is marked completed |
| `case_declined` | Case is declined |

Each audit entry records:
- Timestamp
- Action type
- From step / To step (if applicable)
- From status / To status (if applicable)
- Responsible person
- Notes
- Operator

## 12. Future Extension Points

The tracking system is designed to support additional processes without modifying the generic tracking engine:

- **Postpaid Activation**: Will define its own workflow steps, statuses, and transitions
- **Card Update**: Will define its own workflow steps, statuses, and transitions
- **New processes**: Can be added by registering a new `ProcessDefinition` in `processes/registry.py`

The generic tracking infrastructure (`tracking/`) remains unchanged.
