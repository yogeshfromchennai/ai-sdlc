# {req}: {title}

Type: feature · Status: draft · Stage: requirements · Priority: must / should / could

<!--
Short format. Write only what a later agent or reviewer needs to decide or build. One line per bullet; "n/a: <reason>"
for anything that does not apply. Product-wide facts (personas, data fields, integrations, regulations) live in
docs/product/: link to them, add what is new there, never copy them here.
-->

## 1. Business context
- Problem: <!-- who, what it costs them, why now; one or two sentences -->
- Success metric: <!-- metric, baseline → target, how measured -->
- Stakeholders: <!-- who asked, who approves -->

## 2. Users and functional requirements
- Users and roles:
- In scope:
- Out of scope:
- Business rules: <!-- BR-1, BR-2 …, one line each; only rules that are not obvious from the ACs -->

### Acceptance criteria
<!-- Main path, the errors that matter, real edge cases. One short line per Given / When / Then. -->
- **AC-1** (must)
  - Given
  - When
  - Then

## 3. Non-functional requirements
<!-- Only targets that differ from the product defaults, as numbers. "Product defaults" is a valid answer. -->
-

## 4. Process and user experience
<!-- The flow after the change and the failure flow, or "n/a: API only". -->
-

## 5. Data and integrations
<!-- New or changed fields (name, type, sensitivity) and integrations (direction, what happens when they fail). -->
-

## 6. Security, privacy and compliance
<!-- Only what this item changes: access rules, sensitive data, obligations, audit events. -->
-

## 7. Testing and acceptance
- Test strategy:
- UAT scenarios: <!-- 1-3 -->

## 8. Delivery
- Size: S / M / L
- Risk: low / medium / high, because
- Assumptions and dependencies:

## Open questions
<!--
Only questions that block approval or change scope; at most 10. Answer on the **Answer:** line and tick the box,
then `/sdlc-reject <REQ> Apply my answers` and `/sdlc-run <REQ>`.
-->
- [ ] **Q1 (AC-?, blocking|non-blocking):** <question, with options (a) / (b) / (c) where possible>
  **Answer:**

## Resolved decisions
<!-- Filled by the req-analyst from answered questions: "Q1: decision → affects AC-2". -->
-
