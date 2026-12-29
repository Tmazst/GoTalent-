# Phase 3 — Project applications and KYC UX improvements

## KYC feedback
Registration creates an applicant profile, not a KYC submission. A successful KYC submission now displays its persisted receipt number, date, and explicit "Received successfully" status; failures display prominent field-specific errors and instruct the user to reselect files. The admin queue separates not-submitted accounts from pending, verified, returned and rejected submissions. Guardian fields respond to age (server-side rules remain definitive). Local browser image preparation resizes JPEG/PNG images when supported; the server still checks type, size and pixels. File readiness and upload-in-progress are distinct from server confirmation. Existing missing submission on the VPS has not been diagnosed because the live database/logs were not accessed.

## Project workflow
Synthetic verified KYC is required before creating or editing a test project. The new form captures title, fictional public name, category, introduction, description, progress, barriers, expected outcome, budget and supporting evidence. Save draft, edit, submit, track, request corrections, reject, approve, explicit admin publication and unpublication are supported. Up to eight budget items must exactly match the funding target on submission. Initial test amount limits E0.01–E1,000,000 are technical safeguards, not an approved fundraising policy.

Up to three JPEG/PNG evidence images are stored outside static storage, separate from identity evidence. Images can be removed while editable. For video and other evidence, an optional HTTPS link is recorded privately as plain text; the server never fetches it. Direct video/PDF upload is deferred to reduce VPS resource use and address media-handling security. Project reviewers can review and approve; only admins/super-admins can publish. Publication requires manual confirmation of safe fictional text; optional first image publication needs prior applicant cover consent and explicit admin confirmation. Only public, approved listings and explicitly permitted covers are exposed; KYC records and external evidence URLs never appear on public pages. Audit events and review history are maintained; editable proposal and budget revisions are not individually snapshotted. Project submissions are synthetic only, and real payments remain disabled.

## Feature flag
PROJECT_TEST_SUBMISSIONS_ENABLED defaults to false. Enable only on the protected development site for fictional tests; KYC_TEST_UPLOADS_ENABLED must also be enabled to test new KYC submissions. Do not collect real personal data or accept donations. The initial project schema migration adds fields and a KYC submission link without deleting existing rows.

## Validated
26 automated tests passed (including 5 new tests for KYC state feedback and project workflow). JavaScript syntax checked with node --check. MySQL migration SQL compiled offline; SQLite migration from seeded Phase 2 to Phase 3 succeeded. Existing Flask-Migrate helper emits a non-blocking deprecation warning. The actual VPS MySQL migration, real mobile-browser image-preparation/visual interaction, production security and data-retention policies remain unverified.

## Deployment
Back up the existing database, stop only gotalent.service, pull the development branch as gotalent, apply migration 91d2e7ac9f30, add PROJECT_TEST_SUBMISSIONS_ENABLED=true in the protected development .env, restart and verify. No new Python dependencies. Use fictional sample images and names. Do not expose the site publicly or change other VPS services.
