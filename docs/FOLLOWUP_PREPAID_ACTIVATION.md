# Prepaid Activation — Business Workflow

## 1. Purpose

This document captures the real operational workflow for Prepaid Activation. It is the source of truth for implementation. Nothing is considered confirmed unless explicitly stated. Unknown items are marked as "To Be Defined".

## 2. Trigger

**Confirmed:**
- Prepaid Activation cases typically arrive through emails with a subject similar to: `"Prepaid IR Activation:- <MSISDN>"`
- The exact subject format may vary; it is NOT yet a mandatory fixed rule

**Email body typically contains:**
- Subscriber Name
- MSISDN / Service Number
- Card Number
- Expiry Date
- Bank Name
- Deductible Amount
- Email address

**Attachments:**
- A file attachment is normally included with the email

**To be defined:**
- Exact sender pattern(s)
- Exact attachment format
- How multiple emails in a batch are identified

## 3. Required Information

| Information | Required? | Example | Source | Notes |
|---|---|---|---|---|
| Case ID / reference | To be confirmed | — | — | — |
| MSISDN | To be confirmed | Extracted from subject/body | Email | — |
| Subscriber Name | To be confirmed | — | Email body | — |
| Card Number | To be confirmed | — | Email body / attachment | — |
| Expiry Date | To be confirmed | — | Email body / attachment | — |
| Bank Name | To be confirmed | — | Email body / attachment | — |
| Deductible Amount | Confirmed | — | Email body | Used for deduction |
| Requester / sender | To be confirmed | — | Email | — |
| Email subject | Confirmed | "Prepaid IR Activation:- <MSISDN>" | Email | Format may vary |
| Received time | To be confirmed | — | Email | — |
| Process type | To be confirmed | Prepaid Activation | — | — |
| Current status | To be confirmed | — | — | — |
| Current stage | To be confirmed | — | — | — |
| Assigned person/team | To be confirmed | — | — | — |
| Last action time | To be confirmed | — | — | — |
| Next expected action | To be confirmed | — | — | — |
| Waiting since | To be confirmed | — | — | — |
| SLA / due time | To be confirmed | — | — | — |
| Remarks | Optional | — | — | — |
| Attachments / related files | Optional | Included with email | Email | Must be cross-checked against body |

## 4. Complete Workflow

**Confirmed sequence so far:**

```text
Email Received
  ↓
Identify Prepaid Activation
  ↓
Read Body
  ↓
Check Attachment
  ↓
Cross-match Body vs Attachment
  ↓
Deductible Amount Identified
  ↓
Add to Deduction Batch
  ↓
Upload Batch to Esypay
  ↓
Tanvir Bhai Approval
  ↓
Check Esypay Status
  ↓
  ├── Approved → Send Activation Email → CBS Upload Request → Wait CBS Reply → Forward CBS Reply → Completed
  ↓
  └── Not Approved → Decline Email → Completed
```

**Exception path — Incomplete information from requester:**

```text
Read Body / Cross-match Body vs Attachment
  ↓
Incomplete Information Detected
  ↓
Send Email to Requester Asking for Missing Information
  ↓
Wait for Requester to Provide Required Information
  ↓
Required Information Received
  ↓
Resume Workflow from Detection Point
```

**Exception path — CBS reply not received:**

```text
Send CBS Upload Request to Tanvir Bhai
  ↓
Wait 1 Hour
  ↓
No CBS Reply
  ↓
Phone Call Reminder to Tanvir Bhai
  ↓
Wait Additional Time
  ↓
Still No CBS Reply
  ↓
Phone Call Reminder Again
  ↓
Continue waiting and calling Tanvir Bhai until CBS reply is received
```

**Confirmed rule:**
There is no fixed final deadline or automatic escalation for CBS follow-up.

**Exception path — Deduction fails:**

```text
Deduction Batch Submitted
  ↓
Deduction Fails
  ↓
Send Decline Email to Requester/Customer
  ↓
Case Completed
```

### Step 1 — Email Received

**Purpose:**
A Prepaid Activation request email arrives.

**Input:**
Incoming email with subject like `"Prepaid IR Activation:- <MSISDN>"`

**Action:**
To be defined.

**Expected Result:**
Case is flagged as potential Prepaid Activation.

**Next Step:**
Identify Prepaid Activation

**Failure Condition:**
To be defined.

**Waiting Condition:**
To be defined.

### Step 2 — Identify Prepaid Activation

**Purpose:**
Confirm that the incoming email is a Prepaid Activation request.

**Input:**
Incoming email

**Action:**
To be defined.

**Expected Result:**
Process type is identified as Prepaid Activation.

**Next Step:**
Read Body

**Failure Condition:**
To be defined.

**Waiting Condition:**
To be defined.

### Step 3 — Read Body

**Purpose:**
Extract information from the email body.

**Input:**
Email body

**Action:**
Extract: Subscriber Name, MSISDN, Card Number, Expiry Date, Bank Name, Deductible Amount, Email address

**Expected Result:**
Body information is captured.

**Next Step:**
Check Attachment

**Failure Condition:**
To be defined.

**Waiting Condition:**
To be defined.

### Step 4 — Check Attachment

**Purpose:**
Retrieve the attachment included with the email.

**Input:**
Email attachment

**Action:**
To be defined.

**Expected Result:**
Attachment is available for cross-matching.

**Next Step:**
Cross-match Body vs Attachment

**Failure Condition:**
To be defined.

**Waiting Condition:**
To be defined.

### Step 5 — Cross-match Body vs Attachment

**Purpose:**
Verify that the information in the email body matches the attached file.

**Input:**
Email body data + attachment data

**Action:**
Cross-check relevant fields between body and attachment. This is a **manual business activity** at this stage.

**Confirmed rule:**
The case proceeds only when the relevant information between the email body and attachment matches.

**Expected Result:**
Match confirmed, or mismatch identified.

**Next Step:**
Deductible Amount Identified

**Failure Condition:**
Mismatch between body and attachment.

**Waiting Condition:**
To be defined.

### Step 5a — Incomplete Information Detected

**Purpose:**
Handle cases where the requester has not provided all required information.

**Input:**
Email body and/or attachment with missing required fields

**Action:**
Send email to requester asking for the missing/required information.

**Confirmed rule:**
If the customer/requester sends incomplete information, we send an email to the requester asking for the missing/required information. We do not proceed with the activation workflow until the required information is received.

**Expected Result:**
Requester receives request for missing information.

**Next Step:**
Wait for Requester to Provide Required Information

**Failure Condition:**
To be defined.

**Waiting Condition:**
Waiting for requester to provide required information.

### Step 5b — Requester Provides Required Information

**Purpose:**
Receive the missing information from the requester and resume the workflow.

**Input:**
Requester's reply with required information

**Action:**
Capture the provided information and resume workflow.

**Confirmed rule:**
Once the required information is received, the workflow resumes from the point where it was paused.

**Expected Result:**
All required information is now available.

**Next Step:**
Deductible Amount Identified

**Failure Condition:**
To be defined.

**Waiting Condition:**
To be defined.

### Step 6 — Deductible Amount Identified

**Purpose:**
Confirm the deductible amount to be used in the deduction process.

**Input:**
Email body + matching attachment

**Action:**
Use the deductible amount specified in the request.

**Confirmed rule:**
The deductible amount specified in the request is used for the deduction process.

**Expected Result:**
Deductible amount is confirmed.

**Next Step:**
Add to Deduction Batch

**Failure Condition:**
To be defined.

**Waiting Condition:**
To be defined.

### Step 7 — Add to Deduction Batch

**Purpose:**
Add the case to a deduction batch and upload it to Esypay for processing.

**Input:**
Confirmed deductible amount

**Action:**
Add case to deduction batch and upload the batch to Esypay.

**Confirmed rules:**
- Deduction requests are submitted in batches
- The deduction batch is uploaded to Esypay
- Tanvir Bhai reviews and approves the deduction batch
- After Tanvir Bhai approves the batch, the deduction status is checked in Esypay
- If Esypay shows the deduction as "Approved", the deduction is considered successful

**Expected Result:**
Case is added to a batch and uploaded to Esypay.

**Next Step:**
Check Esypay Status

**Failure Condition:**
Esypay does not show "Approved" status.

**Waiting Condition:**
Waiting for Tanvir Bhai approval and Esypay status update.

### Step 7a — Check Esypay Status

**Purpose:**
Verify that the deduction was successful in Esypay.

**Input:**
Tanvir Bhai approved the deduction batch

**Action:**
Check the deduction status in Esypay.

**Confirmed rule:**
After Tanvir Bhai approves the batch, we check the status in Esypay. If Esypay shows "Approved", the deduction is successful.

**Expected Result:**
Esypay shows "Approved" status.

**Next Step:**
Send Activation Email to Customer/Requester

**Failure Condition:**
Esypay does not show "Approved" status.

**Waiting Condition:**
To be defined.

### Step 7b — Deduction Fails (Branch)

**Purpose:**
Handle the case where deduction fails in Esypay.

**Input:**
Esypay does not show "Approved" status

**Action:**
Send decline/rejection email to requester/customer informing them that the card/credit card has been declined.

**Confirmed rule:**
If deduction fails, we do not proceed with the activation workflow. We send a decline/rejection email to the requester/customer. The email may contain: recipient/requester name, "Card has been declined" / "Credit card has been declined", decline reason when available, and reference. After sending the decline email, the case is considered completed. There are no further activation, CBS, or follow-up steps for that case.

**Expected Result:**
Requester/customer receives decline email. Case is closed.

**Next Step:**
Completed

**Failure Condition:**
To be defined.

**Waiting Condition:**
To be defined.

### Step 8 — Tanvir Bhai Approval

**Purpose:**
Obtain approval from Tanvir Bhai for the deduction batch.

**Input:**
Deduction batch

**Action:**
Submit batch to Tanvir Bhai for approval.

**Confirmed rule:**
Every deduction batch is approved by Tanvir Bhai.

**Expected Result:**
Batch is approved or declined.

**Next Step:**
Branch: Declined or Approved

**Failure Condition:**
To be defined.

**Waiting Condition:**
Waiting for Tanvir Bhai approval.

### Step 8a — Declined (Branch)

**Purpose:**
Handle a declined deduction batch.

**Input:**
Tanvir Bhai declines the batch

**Action:**
- Follow decline handling process
- Send decline email

**Confirmed rule:**
If Tanvir Bhai declines the batch, a decline email is sent, and the Prepaid Activation case is considered completed at that point.

**Expected Result:**
Case is closed as completed after decline.

**Next Step:**
Completed

**Failure Condition:**
To be defined.

**Waiting Condition:**
To be defined.

### Step 8b — Approved (Branch)

**Purpose:**
Handle an approved deduction batch.

**Input:**
Tanvir Bhai approves the batch

**Action:**
1. Send activation email to customer/requester
2. Send email to Tanvir Bhai requesting CBS upload
3. Wait for Tanvir Bhai's CBS reply/response
4. When CBS reply is received, forward it to customer/requester
5. Case is completed

**Confirmed rules:**
- After approval, an activation email is sent to the customer/requester
- An email is sent to Tanvir Bhai requesting CBS upload
- We wait for Tanvir Bhai's CBS reply/response
- When Tanvir Bhai sends the CBS reply, we send that CBS reply back to the customer/requester
- After forwarding the CBS reply to the customer/requester, the Prepaid Activation case is considered completed
- The CBS step is used to credit/deposit the deducted amount into the customer's account

**Expected Result:**
Customer/requester receives activation email and later receives CBS reply.

**Next Step:**
Completed

**Failure Condition:**
To be defined.

**Waiting Condition:**
Waiting for Tanvir Bhai's CBS reply.

### Step 9 — Send Activation Email to Customer/Requester

**Purpose:**
Notify the customer/requester that the deduction has been approved and activation is proceeding.

**Input:**
Tanvir Bhai approval

**Action:**
Send activation email to customer/requester.

**Confirmed rule:**
After Tanvir Bhai approves the batch, an activation email is sent to the customer/requester.

**Expected Result:**
Customer/requester receives activation email.

**Next Step:**
Send CBS Upload Request to Tanvir Bhai

**Failure Condition:**
To be defined.

**Waiting Condition:**
To be defined.

### Step 10 — Send CBS Upload Request to Tanvir Bhai

**Purpose:**
Request CBS upload from Tanvir Bhai.

**Input:**
Tanvir Bhai approval + activation email sent

**Action:**
Send email to Tanvir Bhai requesting CBS upload.

**Confirmed rule:**
After approval, an email is sent to Tanvir Bhai requesting CBS upload.

**Email template (example):**

> Dear Tanvir Bhai,
>
> Please upload in CBS of attached file.

The required file is attached to this email.

**Expected Result:**
Tanvir Bhai receives CBS upload request.

**Next Step:**
Wait for Tanvir Bhai's CBS Reply

**Failure Condition:**
To be defined.

**Waiting Condition:**
To be defined.

### Step 11 — Wait for Tanvir Bhai's CBS Reply

**Purpose:**
Wait for Tanvir Bhai to respond with CBS result.

**Input:**
CBS upload request sent to Tanvir Bhai

**Action:**
Wait for Tanvir Bhai's CBS reply/response.

**Confirmed rule:**
We wait for Tanvir Bhai's CBS reply/response. The expected CBS completion/response indication is: "Uploaded in CBS".

**Expected Result:**
Tanvir Bhai sends CBS reply with the message: "Uploaded in CBS".

**Next Step:**
Forward CBS Reply to Customer/Requester

**Failure Condition:**
To be defined.

**Waiting Condition:**
Waiting for Tanvir Bhai's CBS reply.

### Step 12 — Forward CBS Reply to Customer/Requester

**Purpose:**
Send Tanvir Bhai's CBS reply back to the customer/requester.

**Input:**
Tanvir Bhai's CBS reply received

**Action:**
Forward CBS reply to customer/requester.

**Confirmed rule:**
When Tanvir Bhai sends the CBS reply, we send that CBS reply back to the customer/requester. After this step, the case is considered completed. There are no additional follow-up steps after this.

**Expected Result:**
Customer/requester receives CBS reply.

**Next Step:**
Completed

**Failure Condition:**
To be defined.

**Waiting Condition:**
To be defined.

## 5. Deduction

### Deduction Rules

**Confirmed rules:**
- Deduction requests are submitted in batches
- The deduction batch is uploaded to Esypay
- Tanvir Bhai reviews and approves the deduction batch
- After Tanvir Bhai approves the batch, the deduction status is checked in Esypay
- If Esypay shows the deduction as "Approved", the deduction is considered successful
- The deductible amount specified in the request is used for the deduction process

**To be defined:**
- When exactly deduction happens in the workflow
- What confirms deduction success beyond Esypay "Approved" status
- What happens if deduction is partially successful
- Whether retry is possible
- Whether manual intervention is required
- Exact process/rules for creating the deduction batch

## 6. Activation

### Activation Rules

To be defined.

- When activation happens:
- What must be checked before activation:
- What information is required:
- What system/process performs activation:
- How success is confirmed:
- What happens if activation fails:
- Retry behavior:
- Manual intervention:

## 7. Activation Email / Reply

To be defined.

- When the activation email/reply is sent:
- Who receives it:
- What information it contains:
- Whether it is automatic or manual:
- What happens if activation has not actually completed:

## 8. CBS Process

### CBS Workflow

**Confirmed:**

```text
Approved Deduction
  ↓
Send CBS Upload Request to Tanvir Bhai (with attached file)
  ↓
Tanvir Bhai performs CBS upload/deployment
  ↓
Tanvir Bhai replies: "Uploaded in CBS"
  ↓
Forward CBS reply to customer/requester
  ↓
Case Completed
```

**Confirmed rules:**
- After a successful deduction, the CBS step is performed
- The CBS step is used to credit/deposit the deducted amount into the customer's account
- We send Tanvir Bhai an email requesting the CBS upload
- The CBS upload request email typically says: "Dear Tanvir Bhai, Please upload in CBS of attached file." and includes the required file as an attachment
- Tanvir Bhai performs the CBS upload/deployment
- After completing it, Tanvir Bhai sends a reply indicating: "Uploaded in CBS"
- We then forward Tanvir Bhai's CBS reply to the original customer/requester
- After forwarding the CBS reply, the Prepaid Activation case is completed
- If the CBS reply does not arrive, we wait 1 hour, then call Tanvir Bhai as a reminder. If there is still no reply, we continue waiting and calling until the CBS reply is received. There is no fixed final deadline or automatic escalation.

**Open Questions:**
- What does CBS stand for, and what are its full technical/operational details?
- What exact fields or data are included in the file attached to the CBS upload request?
- What happens if CBS rejects or fails the upload request?

## 9. Waiting States

To be defined.

Identify every point where the case can stop because we are waiting for:

| Waiting For | Expected Response | Next Action | SLA | Escalation |
|---|---|---|---|---|
| Tanvir Bhai approval | Batch approved or declined | Proceed or send decline email | To be defined | To be defined |
| Tanvir Bhai CBS reply | CBS reply/response from Tanvir Bhai | Forward CBS reply to customer/requester | 1 hour initial, then additional waiting periods | Phone call reminder after 1 hour; repeat call after additional waiting time; no automatic escalation currently used |
| Requester | Required information from requester | Resume workflow | To be defined | To be defined |
| Customer | To be defined | To be defined | To be defined | To be defined |
| Another internal team | To be defined | To be defined | To be defined | To be defined |
| System response | To be defined | To be defined | To be defined | To be defined |

## 10. Failure Scenarios

To be defined.

| Failure | What happens now? | Retry? | Escalation? | Final Status |
|---|---|---|---|---|
| Deduction fails | Send decline/rejection email to requester/customer with decline reason when available; case is completed | No retry | Not currently used | Completed |
| Activation fails | Not applicable — activation failure is not currently handled as a separate exception | N/A | N/A | N/A |
| CBS does not reply | Wait 1 hour, then call Tanvir Bhai as reminder; continue waiting and calling until CBS reply received | N/A — ongoing follow-up | Not currently used | Case remains pending until CBS reply received |
| CBS rejects request | To be defined | To be defined | To be defined | To be defined |
| Requester sends incomplete info | Send email to requester asking for missing information; wait for requester to provide required information; resume workflow once received | N/A — waiting for requester | To be defined | Case remains pending until required information is received |

## 11. Completion Condition

**Confirmed:**
- If Tanvir Bhai declines the batch, the case is considered completed after the decline email is sent.
- If Tanvir Bhai approves the batch: after the CBS reply is forwarded to the customer/requester, the case is considered completed. No additional verification, database updates, or follow-up actions are performed after this point.
- If deduction fails: after the decline/rejection email is sent to the requester/customer, the case is considered completed.

**To be defined:**
- Are there any other completion conditions?
- Can a case be reopened after completion?

## 12. Follow-up / Reminder Rules

**Confirmed:**
- After sending the CBS upload request to Tanvir Bhai, we wait 1 hour for the CBS reply.
- If the CBS reply has not arrived after 1 hour, we give Tanvir Bhai a reminder by phone/call.
- After the first phone reminder, we wait for an additional period.
- If the CBS reply still has not arrived after that additional waiting period, we call Tanvir Bhai again.
- If Tanvir Bhai still does not send the CBS reply, we continue following up with him by phone until we receive the CBS reply.
- The case remains pending during the CBS follow-up period.
- There is no fixed final deadline after which the case is automatically marked as overdue or failed.
- No automatic escalation to another person is used.

**To be confirmed:**
- Exact duration of the additional waiting period after the first phone reminder: NOT fixed, depends on the situation
- How many times the call/reminder cycle repeats
- Whether we send a reminder email in addition to the phone call
- Whether the case becomes overdue after a certain period
- What happens if there is still no CBS reply after repeated reminders
- Reminder frequency after the second call
- Escalation path beyond Tanvir Bhai

## 13. Case Timeline

Preliminary format — to be implemented later.

```text
[Timestamp] [Event] [Status] [Actor] [Remarks]
```

Example:
- `2026-08-20 09:00` | Email received | NEW | System | Prepaid IR Activation email received
- `2026-08-20 09:05` | Case created | IDENTIFIED | System | Case # created
- `2026-08-20 09:10` | Body read | VALIDATING | Operator | Extracted fields
- `2026-08-20 09:15` | Attachment checked | VALIDATING | Operator | Attachment retrieved
- `2026-08-20 09:20` | Cross-match done | VALIDATING | Operator | Body matches attachment
- `2026-08-20 09:25` | Added to batch | BATCHED | Operator | Batch submitted to Tanvir Bhai
- `2026-08-20 09:30` | Tanvir Bhai approved | APPROVED | Tanvir Bhai | Batch approved
- `2026-08-20 09:32` | Esypay status checked | VERIFYING | Operator | Esypay shows "Approved"
- `2026-08-20 09:35` | Activation email sent | ACTIVATION_SENT | Operator | Sent to customer/requester
- `2026-08-20 09:40` | CBS upload request sent | CBS_REQUESTED | Operator | Sent to Tanvir Bhai
- `2026-08-20 10:00` | Waiting for CBS reply | WAITING | Operator | Waiting for Tanvir Bhai
- `2026-08-20 10:30` | CBS reply received | CBS_REPLY_RECEIVED | Tanvir Bhai | CBS reply forwarded to customer
- `2026-08-20 10:35` | CBS reply forwarded | REPLY_SENT | Operator | CBS reply sent to customer/requester
- `2026-08-20 10:35` | Case completed | COMPLETED | System | Case closed after CBS reply forwarded — no further action
- `2026-08-20 11:35` | No CBS reply after 1 hour | WAITING | Operator | Phone call reminder to Tanvir Bhai
- `2026-08-20 09:15` | Incomplete information detected | WAITING_FOR_INFORMATION | Operator | Email sent to requester for missing info
- `2026-08-20 09:20` | Requester provided missing info | INFORMATION_RECEIVED | Requester | Workflow resumed
- `2026-08-20 09:25` | Deduction failed | FAILED | System | Decline email sent to requester
- `2026-08-20 09:26` | Case completed | COMPLETED | System | Case closed after deduction failure decline

## 14. Automation Opportunities

### Can Eventually Be Automated
To be defined after workflow is confirmed.

### Requires Human Decision
To be defined after workflow is confirmed.

### Unknown
To be defined.

## 15. Confirmed Business Rules

1. Prepaid Activation emails typically have subjects similar to: `"Prepaid IR Activation:- <MSISDN>"`
2. Email body contains: Subscriber Name, MSISDN, Card Number, Expiry Date, Bank Name, Deductible Amount, Email address
3. A file attachment is normally included with the email
4. The operator cross-checks email body information against the attached file (manual business activity)
5. The case proceeds only when relevant information between email body and attachment matches
6. The deductible amount specified in the request is used for the deduction process
7. The deduction batch is uploaded to Esypay
8. Tanvir Bhai reviews and approves the deduction batch
9. After Tanvir Bhai approves the batch, the deduction status is checked in Esypay
10. If Esypay shows the deduction as "Approved", the deduction is considered successful
11. If Tanvir Bhai declines the batch: decline email is sent, case is considered completed
12. After Tanvir Bhai approves the batch:
    - An activation email is sent to the customer/requester
    - An email is sent to Tanvir Bhai requesting CBS upload
    - We wait for Tanvir Bhai's CBS reply/response
    - When Tanvir Bhai sends the CBS reply, we send that CBS reply back to the customer/requester
    - After forwarding the CBS reply, the case is considered completed
13. The CBS step is used to credit/deposit the deducted amount into the customer's account
14. The CBS upload request email to Tanvir Bhai typically says: "Dear Tanvir Bhai, Please upload in CBS of attached file." and includes the required file as an attachment
15. The expected CBS completion/response indication from Tanvir Bhai is: "Uploaded in CBS"
16. After sending the CBS upload request to Tanvir Bhai, we wait 1 hour for the CBS reply
17. If the CBS reply has not arrived after 1 hour, we give Tanvir Bhai a reminder by phone/call
18. After the first phone reminder, we wait for an additional period
19. If the CBS reply still has not arrived after that additional waiting period, we call Tanvir Bhai again
20. If Tanvir Bhai still does not send the CBS reply, we continue following up with him by phone until we receive the CBS reply
21. The case remains pending during the CBS follow-up period
22. There is no fixed final deadline after which the case is automatically marked as overdue or failed
23. No automatic escalation to another person is used
24. If the customer/requester sends incomplete information, we send an email asking for the missing/required information
25. The workflow does not proceed until the required information is received from the requester
26. If deduction fails: we send a decline/rejection email to the requester/customer; the email may contain recipient name, "Card has been declined" / "Credit card has been declined", decline reason when available, and reference; after sending the decline email, the case is considered completed
27. There is no separate "Activation Failed" scenario in the current Prepaid Activation business process. If deduction is successful, activation proceeds normally and is expected to complete.

## 16. Current Confirmed Workflow

### Confirmed End-to-End Flow

```text
Request Email Received
  ↓
Identify Prepaid Activation
  ↓
Read Body
  ↓
Check Attachment
  ↓
Cross-match Body vs Attachment (manual business activity)
  ↓
  ├── Mismatch / Incomplete Information
  │     ↓
  │   Send Email to Requester Asking for Missing Information
  │     ↓
  │   Wait for Requester to Provide Required Information
  │     ↓
  │   Resume Workflow from Cross-match
  ↓
Deductible Amount Identified
  ↓
Add to Deduction Batch
  ↓
Upload Batch to Esypay
  ↓
Tanvir Bhai Approval
  ↓
  ├── Declined
  │     ↓
  │   Send Decline Email → Completed
  ↓
  └── Approved
        ↓
  Check Esypay Status
        ↓
  ├── Not Approved (Deduction Fails)
  │     ↓
  │   Send Decline/Rejection Email → Completed
  ↓
  └── Approved (Deduction Successful)
        ↓
  Send Activation Email to Customer/Requester
        ↓
  Send CBS Upload Request to Tanvir Bhai (with attached file)
        ↓
  Tanvir Bhai Performs CBS Upload/Deployment
        ↓
  Tanvir Bhai Replies: "Uploaded in CBS"
        ↓
  Forward CBS Reply to Customer/Requester
        ↓
  Completed
```

### CBS Reply Not Received (Exception Path)

```text
Send CBS Upload Request to Tanvir Bhai
  ↓
Wait 1 Hour
  ↓
No CBS Reply
  ↓
Phone Call Reminder to Tanvir Bhai
  ↓
Wait Additional Time
  ↓
Still No CBS Reply
  ↓
Phone Call Reminder Again
  ↓
Continue waiting and calling until CBS reply is received
```

**Confirmed:**
- The case remains pending during this period.
- There is no fixed final deadline after which the case is automatically marked as overdue or failed.
- No automatic escalation to another person is used.

### What the Tracking System Must Know

For each Prepaid Activation case, the tracking system must monitor:

- Case ID / reference
- Process type: Prepaid Activation
- Original email / reference
- MSISDN / customer identifier
- Current workflow step (e.g., Information Check, Waiting for Tanvir Bhai Approval, Waiting for CBS Reply, etc.)
- Current status
- Next action
- Responsible person / team
- Waiting since
- Last action time
- Reminder / follow-up state
- Completion / decline state
- Basic audit history

Note: The system tracks these items. It does not necessarily automate the underlying business activities (e.g., sending emails, cross-checking fields, uploading batches) unless explicitly decided later.

## 17. Remaining Critical Business Rules

These are the genuinely unknown rules that must be known before designing automation for the Prepaid Activation process.

### P0 — Required Before Automation Architecture / Design

1. What is the exact process/rules for creating the deduction batch?
2. Who is responsible for each step?
3. What are the SLA/response time expectations for each stage?

### P1 — Required Before Implementation

4. Who creates the deduction batch?
5. Who sends the decline email?
6. What is the exact decline handling process? What does the decline email contain?
7. How are deduction batches formed? By time? By count? By operator?
8. What is the exact content/format of the activation email sent to the customer/requester after approval?
9. What does the CBS reply contain beyond "Uploaded in CBS"? What is its full format?
10. What happens if the customer/requester does not respond after receiving the CBS reply?
11. Can a case be reopened after completion?
12. Are there any other completion conditions besides the ones already confirmed?

### P2 — Can Be Decided Later

13. What exact fields are cross-checked between the email body and the attachment? (Manual business activity; tracking relevance only)
14. What exact fields or data are included in the file attached to the CBS upload request?
15. What reports or dashboards are needed?
16. What reminders/notifications are required?
17. Can any steps be fully automated?
18. What historical data needs to be migrated?
19. What is the expected case volume?

## 18. Unconfirmed Rules

Everything else in this document remains unconfirmed until validated with the operations team.

## 19. Open Questions

All critical unknowns specific to Prepaid Activation are consolidated in Section 17. Generic cross-process questions are tracked in `FOLLOWUP_BUSINESS_RULES.md`.
