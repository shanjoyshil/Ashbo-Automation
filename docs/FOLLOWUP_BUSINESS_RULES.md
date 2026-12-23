# Follow-up Business Rules

## 1. Purpose

The Follow-up Tracking system exists to prevent operational emails and cases from being missed. It will automatically identify incoming requests, create follow-up cases, track current steps, detect overdue items, and make pending work visible to the operations team.

This system is **not** an email-processing automation platform. It is a **business workflow and follow-up tracker**. Many actions will remain manual. Automation can be added later where appropriate.

This document captures the business rules that will govern the system. Rules are marked as confirmed only if explicitly provided. Everything else is preliminary and must be validated with the operations team.

## 2. Process Types

- **Card Update**
- **Prepaid Activation**
- **Postpaid Activation**

## 3. What the Tracking System Must Know

For each case, the tracking system must maintain the following information:

| Field | Purpose |
|-------|---------|
| Case ID / reference | Unique identifier for the case |
| Process type | Card Update / Prepaid Activation / Postpaid Activation |
| Original email / reference | Link to the original request email |
| MSISDN / customer identifier | Primary customer identifier |
| Current workflow step | Which step in the business workflow the case is currently in |
| Current status | One of the defined statuses |
| Next action | What needs to happen next |
| Responsible person / team | Who is responsible for the next action |
| Waiting since | Timestamp when the case entered the current waiting state |
| Last action time | Timestamp of the last status change or action |
| Reminder / follow-up state | Whether a reminder has been sent, how many times, etc. |
| Completion / decline state | Whether the case is completed, declined, or still active |
| Basic audit history | Timestamped record of status changes and key events |

## 4. Common Case Information

A follow-up case should capture the following information:

| Field | Required | Notes |
|-------|----------|-------|
| Case ID / reference | Yes | Unique identifier |
| MSISDN | To be confirmed | May be required for all types |
| Customer information | To be confirmed | Name, account details, etc. |
| Requester / sender | Yes | Email sender |
| Email subject | Yes | Original email subject |
| Received time | Yes | When the request email arrived |
| Process type | Yes | Card Update / Prepaid / Postpaid |
| Current status | Yes | One of the defined statuses |
| Current stage | Yes | Current workflow stage |
| Assigned person/team | To be confirmed | Who is responsible |
| Last action time | Yes | Timestamp of last status change |
| Next expected action | To be confirmed | What needs to happen next |
| Waiting since | To be confirmed | How long in current waiting state |
| SLA / due time | To be confirmed | Expected completion deadline |
| Remarks | Optional | Operator notes |
| Attachments / related files | Optional | Related documents |

## 5. Generic Lifecycle

Preliminary model — subject to change after real business rules are provided:

```text
Email Received
  ↓
Case Created
  ↓
Request Validated
  ↓
Action Required
  ↓
Action Performed
  ↓
Waiting for Reply
  ↓
Reply Received
  ↓
Final Verification
  ↓
Completed
```

Notes:
- Not every case will pass through every stage
- Some stages may repeat
- "Waiting" and "Action Required" are distinct states

## 6. Prepaid Activation Workflow

Preliminary example based on initial understanding. NOT final.

```text
Incoming Prepaid Activation Email
  ↓
Information Check (manual)
  ↓
Deduction
  ↓
Tanvir Bhai Approval
  ↓
Esypay Approved Check
  ↓
Activation Email Sent
  ↓
CBS Upload Request Sent
  ↓
Waiting for CBS Reply
  ↓
CBS Reply Received
  ↓
CBS Reply Forwarded to Customer/Requester
  ↓
Completed
```

### Tracking Requirements

The system must track:
- Which cases are in "Information Check" (waiting for manual cross-check or missing info)
- Which cases are waiting for deduction batch creation / Esypay upload
- Which cases are waiting for Tanvir Bhai approval
- Which cases are waiting for CBS reply from Tanvir Bhai
- Which cases have completed
- Which cases have been declined
- How long each case has been in each waiting state
- Who is responsible for the next action at each step

### Manual vs. Automated

At this stage, the following are **manual business activities**:
- Reading the email body and attachment
- Cross-checking information between body and attachment
- Creating and uploading deduction batches to Esypay
- Sending emails (activation, CBS request, decline, etc.)
- Calling Tanvir Bhai for reminders

The tracking system **monitors** these activities but does not necessarily perform them automatically.

### Required Business Rules

The following rules must be provided before implementation:

- What are the exact workflow steps and their order?
- What are the valid statuses for each step?
- What is the final completion condition?
- What happens when deduction fails?
- What happens when CBS does not reply?
- What are the waiting conditions and expected responses?
- Who is responsible for each step?
- What reminders or follow-ups are needed?

## 7. Postpaid Activation Workflow

Preliminary example based on initial understanding. NOT final.

```text
Incoming Postpaid Activation Email
  ↓
Validation
  ↓
Deduction / Dollar Deduction
  ↓
Posting
  ↓
Posting Reply
  ↓
Requester / Customer Reply
  ↓
Completion
```

### Required Business Rules

The following rules must be provided before implementation:

- What validation rules apply?
- What documents or information are required?
- When is deduction performed?
- What type of deduction is applied?
- When is dollar deduction required instead of local deduction?
- What are the posting rules?
- What triggers posting?
- What reply is expected after posting?
- Is CBS involved?
- What is the expected customer/requester reply format?
- What happens if deduction fails?
- What happens if posting fails?
- What are the waiting conditions?
- What are the escalation conditions?
- What is the final completion condition?

## 8. Card Update Workflow

Preliminary placeholder. NOT final.

Card Update may share some steps with Postpaid Activation, but this must NOT be treated as confirmed.

### Required Business Rules

The following questions must be answered:

- What triggers a Card Update case?
- What information is required?
- What checks are performed?
- What actions are performed?
- Is deduction required?
- Is dollar deduction required?
- Is posting required?
- Is CBS involved?
- What replies are expected?
- What is the final completion condition?

## 9. Status Definitions

Preliminary statuses — subject to change.

| Status | Meaning |
|--------|---------|
| `NEW` | Case created, not yet reviewed |
| `IN_REVIEW` | Being reviewed by operator |
| `WAITING_FOR_INFORMATION` | Waiting for requester/customer |
| `ACTION_REQUIRED` | Needs manual action |
| `DEDUCTION_PENDING` | Deduction queued |
| `DEDUCTION_DONE` | Deduction completed |
| `ACTIVATION_PENDING` | Activation queued |
| `ACTIVATION_DONE` | Activation completed |
| `CBS_PENDING` | Waiting for CBS |
| `CBS_REPLY_RECEIVED` | CBS response received |
| `POSTING_PENDING` | Posting queued |
| `POSTING_DONE` | Posting completed |
| `REPLY_PENDING` | Waiting for reply |
| `COMPLETED` | Successfully finished |
| `FAILED` | Failed or rejected |
| `ESCALATED` | Escalated to supervisor |

Notes:
- Not all statuses apply to all process types
- Some statuses may be merged or removed after real rules are provided

## 10. Waiting States

The tracking system must distinguish between:

- Work that OUR team needs to perform
- Work waiting for another team
- Work waiting for CBS
- Work waiting for requester/customer
- Work completed
- Work failed
- Work overdue

The system should make it obvious: "Who needs to do something next?"

## 11. Missed Follow-up Detection

The system should detect cases where:
- An email was received but no action was taken
- An expected reply was not received
- CBS reply is overdue
- Posting reply is overdue
- Requester/customer reply is pending
- A case has remained in one stage too long
- A case has no next action assigned

## 12. Audit Trail

The system should eventually maintain a timeline recording:
- timestamp
- action
- status change
- user/operator
- remarks

## 13. Automation Principles

The future system should:
- Automatically detect incoming emails
- Automatically create/update follow-up cases
- Automatically identify process type where possible
- Track current stage
- Track next action
- Detect waiting states
- Detect overdue cases
- Prevent duplicate cases
- Maintain audit history
- Make pending work visible on dashboard

Automation of business actions (sending emails, uploading batches, etc.) can be added progressively after the tracking foundation is solid.

## 14. Open Business Questions

1. What exact information is required in a Card Update request?
2. What exact information is required in a Prepaid Activation request?
3. What exact information is required in a Postpaid Activation request?
4. What validation rules apply to each process type?
5. When and how is deduction performed for Prepaid Activation?
6. When and how is deduction performed for Postpaid Activation?
7. When and how is dollar deduction performed for Postpaid Activation?
8. What is the exact CBS workflow for Prepaid Activation?
9. Is CBS involved in Postpaid Activation?
10. Is CBS involved in Card Update?
11. What replies are sent at each stage for each process type?
12. What is the expected reply format from CBS?
13. What is the expected reply format from requester/customer?
14. What are the SLA/response time expectations for each stage?
15. Who is responsible for each stage?
16. What escalation paths exist?
17. What happens when a case fails at each stage?
18. What is the completion condition for each process type?
19. Can a case be reopened after completion?
20. What reports or dashboards are needed?

## 15. Confirmed vs Unconfirmed Rules

### Confirmed Rules

Only rules explicitly provided in business discussions.

### Unconfirmed / To Be Defined

Everything in this document remains unconfirmed until validated with the operations team.
