# Estimation

**1081.0 h** over 6 modules and 34 tasks  ·  confidence **medium**  ·  grounded 31/34 (ratio 0.912)  ·  status **validated**

## Supplier Management — 166 h

- **Supplier data model and DB schema** — 37 h, reliability 0.286
  Design relational schema for suppliers including name, CIF (tax ID), contacts, IBAN, linked cost centers, attachments, source provenance and audit metadata.
- **Supplier CRUD APIs with validation** — 36 h, reliability 0.286
  Implement REST endpoints for create/read/update/delete with server-side validation (CIF format, IBAN check, uniqueness) and error reporting.
- **Supplier UI (list, detail, edit, search)** — 28 h, reliability 0.329
  Build web UI screens for supplier list, detail, create/edit, search and filtering; include attachment management and quick link to related invoices.
- **Bulk import / Excel migration for suppliers** — 22 h, reliability 0.389
  Implement import tool to map current Excel columns to the supplier model, validate rows, provide preview/error report and create/merge records.
- **Duplicate detection and merge/resolve tool** — 43 h, reliability 0.267
  Implement duplicate detection (fuzzy name, CIF, IBAN) with UI to review and merge or mark exceptions.
- **Supplier change audit trail** — no historical analog (ungrounded — needs review)
  Persist immutable audit records for supplier create/modify/delete and attachment changes (user, timestamp, diff) for compliance.

## Invoice Processing & Extraction — 210 h

- **PDF upload UI and bulk import** — 25 h, reliability 0.462
  Implement single and bulk PDF upload UI (drag/drop, zip/CSV mapping), client-side validation (file type/size) and upload progress.
- **Secure storage and metadata indexing** — 32 h, reliability 0.252
  Store source PDFs in Azure Blob Storage; record metadata and extracted fields in Azure SQL (or equivalent) with strong access controls and linkage to supplier records.
- **Automated extraction pipeline (Form Recognizer)** — 40 h, reliability 0.278
  Integrate Azure Form Recognizer (or equivalent) to extract invoice number, supplier, invoice date, total amount and confidence scores; persist raw OCR output and structured fields.
- **Asynchronous processing and retry (queue)** — 37 h, reliability 0.442
  Implement background pipeline using Azure Service Bus / Functions (or Durable Functions) for extraction jobs, retries, throttling and scaling to handle peak load.
- **Flagging and manual review UI** — 26 h, reliability 0.342
  Flag invoices when required fields are missing or extraction confidence is low; provide a reviewer UI showing PDF, extracted fields, edit/correct, approve corrected values and re-run extraction.
- **Bulk invoice migration and duplicate detection** — 50 h, reliability 0.267
  Provide import and reconciliation job for legacy Excel invoices, detect duplicates (supplier+invoice number+amount, fuzzy matches), surface conflicts for resolution.

## Approval Workflow — 129 h

- **Approval engine with threshold rules** — no historical analog (ungrounded — needs review)
  Implement workflow enforcing two-level rules: invoices above 5,000 EUR require area manager approval; invoices above 20,000 EUR require financial director approval; support configurable approver resolution by area and cost center.
- **Approver worklist and actions UI** — 28 h, reliability 0.277
  Build approver inbox with approve/reject/return actions, ability to add comments and attachments, view invoice PDF and history, and mark delegation/substitute approvers.
- **Audit log of approvals** — no historical analog (ungrounded — needs review)
  Persist immutable approval history entries with user id, role, decision, timestamp, comments and link to invoice record for traceability.
- **Invoice lifecycle state machine** — 38 h, reliability 0.244
  Implement state transitions (draft, submitted, pending-approval, approved-level-1, approved-level-2, exported, rejected) with guards and visible state in UI.
- **Notification and reminder hooks** — 24 h, reliability 0.311
  Implement notification hooks (email/Teams/webhook) for submission, approval requests, reminders and escalation for overdue approvals; templates configurable by admin.
- **Return/rework and dispute handling** — 39 h, reliability 0.233
  Provide mechanism to return invoices to submitter for correction, track rework cycles and surface disputes in the history.

## ERP Integration (SAP) — 205 h

- **SAP integration requirements workshop** — 45 h, reliability 0.264
  Run sessions with client SAP/IT to define required payload format(s), transport method (IDoc/CSV/SFTP/API/OData) and acknowledgment semantics.
- **Export generator and mapping engine** — 46 h, reliability 0.227
  Implement configurable mapping to generate SAP payloads from approved invoice records (fields mapping, cost center mapping, VAT treatment), with validation rules and dry-run mode.
- **Secure transport and delivery** — 45 h, reliability 0.277
  Implement secure transfer (SFTP client or mutual-TLS HTTPS call) with retries, logging and alerting; use managed identities or certificate-based auth as required.
- **Reconciliation and error handling** — 47 h, reliability 0.388
  Process SAP acknowledgments/errors, mark invoices as exported/failed, provide retry and manual re-export paths and record reconciliation events.
- **Admin export dashboard and audit** — 22 h, reliability 0.46
  Admin UI to view export history, payloads, delivery status, error details and to manually trigger or re-submit exports.

## Reporting & Dashboard — 156 h

- **Aggregation layer and materialized views** — 23 h, reliability 0.358
  Design and implement aggregated tables or scheduled ETL to compute totals by supplier, month and cost center for performant reporting.
- **Dashboard UI and visualizations** — 36 h, reliability 0.434
  Build a simple dashboard with basic charts (time series, supplier ranking, cost center breakdown), filters (date range, supplier, cost center) and drill-down to invoice lists.
- **Ad-hoc reports and exports** — 22 h, reliability 0.553
  Provide CSV/PDF export for report queries, scheduled report delivery and on-demand downloadable datasets for accounting.
- **Access controls and data masking for PII** — 36 h, reliability 0.369
  Enforce role-based visibility on reports and apply masking or redaction of personal data where required by data protection rules.
- **Performance tuning and caching for reports** — 39 h, reliability 0.432
  Implement query optimization, indexes and caching layer for dashboard responsiveness at expected load.

## Platform, Security & Azure Deployment — 215 h

- **Architecture and IaC provisioning** — 38 h, reliability 0.339
  Define target architecture and provide Infrastructure-as-Code (ARM/Bicep or Terraform) to provision App Service/AKS, Azure SQL, Blob Storage, Service Bus, Cognitive Services (Form Recognizer) and Key Vault.
- **Authentication, authorization and RBAC** — 35 h, reliability 0.463
  Integrate with Azure AD for SSO, implement role-based access controls for application functions and approver roles, and apply least-privilege for service identities.
- **Data protection: encryption and key management** — 36 h, reliability 0.323
  Implement encryption at rest and in transit (TDE, Blob encryption), use Key Vault for keys/secrets, and ensure managed identities for secret access.
- **Monitoring, logging and incident runbooks** — 26 h, reliability 0.31
  Configure Azure Monitor / Log Analytics for telemetry, access and audit logs, alerts for failures or suspicious activity and runbooks for backup/restore and common incidents.
- **Compliance and data protection controls** — 30 h, reliability 0.297
  Implement GDPR controls: data minimization, retention policy, pseudonymization options for reports, produce a compliance checklist/DPIA input and record processing activities.
- **CI/CD, capacity planning and HA operations** — 50 h, reliability 0.314
  Implement CI/CD pipelines (GitHub Actions/Azure DevOps), testing and staging deployments, plan scaling for 2–3k invoices/month (queue depth, worker sizing), backups and high-availability configuration.

## Reliability

The estimate has a medium overall confidence with a relatively high grounded task ratio of 0.912, indicating that most tasks are backed by historical matches. However, there are several weak points that need attention: tasks related to Supplier Management and Approval Workflow modules have both low reliability scores and lack historical grounding. Additionally, the ERP Integration has some tasks with low reliability, which calls for a careful review.

### Weak points

- **Supplier Management / Supplier data model and DB schema** (medium): Low reliability with a score of 0.286.
- **Supplier Management / Supplier CRUD APIs with validation** (medium): Low reliability with a score of 0.286.
- **Supplier Management / Supplier change audit trail** (medium): No historical match, ungrounded.
- **Approval Workflow / Approval engine with threshold rules** (medium): No historical match, ungrounded.
- **Approval Workflow / Audit log of approvals** (medium): No historical match, ungrounded.
- **Approval Workflow / Return/rework and dispute handling** (medium): Low reliability with a score of 0.233.
- **ERP Integration (SAP) / Export generator and mapping engine** (medium): Low reliability with a score of 0.227.
