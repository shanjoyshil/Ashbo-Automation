# Dashboard UI Design

## 1. Current UI

The current dashboard (`web/templates/dashboard.html`) displays 9 process cards in a single flat grid:
- 4 active processes: Credit Limit, IR Status, Current Balance, Prebar
- 5 placeholder processes: Credit Limit Enhancement, Welcome, Prebar → Taxing File, Prebar → Null, Prebar → Bill Cycle

**Main UI problems:**
- No visual distinction between active and placeholder modules
- Oversized emoji icons (2rem) without consistent meaning
- Placeholder cards look identical to active cards
- No action buttons — entire card is clickable, which is unclear
- Descriptions are inconsistent in quality and usefulness
- Single flat grid makes it hard to scan active vs upcoming work
- No section headers to group related modules
- Hover lift effect is too pronounced for an internal business system

## 2. Design Goal

The new dashboard should be:
- Simple
- Professional
- Clean
- Modern
- Easy to understand
- Easy to scan
- Responsive
- Suitable for an internal business/operations system

## 3. Proposed Layout

```
------------------------------------------------
Header
------------------------------------------------

Credit / Operations Automation System
Operations Dashboard

------------------------------------------------
Main Processes
------------------------------------------------

[ Credit Limit ]    [ IR Status ]    [ Current Balance ]

[ Prebar ]

------------------------------------------------
Coming Soon
------------------------------------------------

[ Credit Limit Enhancement ]    [ Welcome ]

[ Prebar → Taxing File ]    [ Prebar → Null ]    [ Prebar → Bill Cycle ]
```

## 4. Visual Style

**Modern Professional Enterprise Dashboard**

- **Background**: Light neutral gray `#f5f6fa`
- **Typography**: Bootstrap defaults, strong hierarchy
  - Page title: `h2`, semibold
  - Section headers: `h6`, uppercase, muted, letter-spacing
  - Card titles: `h5`, semibold
  - Descriptions: `small`, muted
- **Colors**:
  - Primary: `#1a237e` (existing navbar)
  - Active cards: White background, subtle shadow
  - Placeholder cards: Light gray `#f8f9fa` background, dashed border
- **Cards**:
  - Border-radius: `8px`
  - Padding: `1.25rem`
  - Shadow: `0 1px 3px rgba(0,0,0,0.08)`
  - Hover: subtle shadow increase, no transform
- **Buttons**:
  - Active: primary style, "Open" label
  - Placeholder: disabled, "Coming Soon" label
- **Icons**: Small emoji or text indicators, max `1.25rem`
- **Borders**: Subtle `1px solid #dee2e6` for placeholder cards
- **Spacing**: Consistent `gap-3` between cards, `mb-4` between sections
- **Hover effects**: Subtle shadow only, no vertical translation

## 5. Process Card Standard

**Active Process Card:**
```
[Icon]
Process Name
Short one-line description.

[Open →]
```

**Placeholder Card:**
```
[Icon]
Process Name
Short one-line description.

[Coming Soon]
```

Card structure:
- Icon area: small, top-aligned
- Title: `h5`, semibold, dark
- Description: `small`, muted, max 2 lines
- Action area: button or badge at bottom

## 6. Future Process Support

New processes will follow the same card pattern:
- Active: white card with "Open" button
- Placeholder: gray card with "Coming Soon" badge

Adding a new process requires only:
1. Adding a new card HTML block
2. Using the correct `url_for()` endpoint

## 7. Responsive Design

- Desktop: 3 columns for active processes
- Tablet: 2 columns
- Mobile: 1 column

Use Bootstrap grid: `col-12 col-md-6 col-lg-4`

## 8. Scope

Only the Dashboard UI will be redesigned.

Do NOT redesign:
- Credit Limit page
- IR Status page
- Current Balance page
- Prebar page
- Backend
- Business logic
