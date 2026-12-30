# Phase 2 — Applicant eligibility and test KYC

The existing applicant account and profile are retained. The new /applicant/kyc screen provides legal name, date of birth, citizenship, region, national ID sample and profile sample photo. Eswatini calendar age is validated server-side (16–38 inclusive). Ages 16–17 require a parent or legal guardian name, relationship and signed sample consent image. This is a proposed pilot workflow, not confirmation of legal consent requirements.

KYC_TEST_UPLOADS_ENABLED is false by default. When explicitly enabled in the protected development site, every submission requires acknowledgement of fictional data and is recorded as is_test=true. Never use a test verification as genuine identity verification or a condition for real financial operations. The feature flag is not an automated guarantee that submitted data are fictional. Real KYC remains out of scope until the data handling, consent, retention, access and security arrangements have been approved.

Each submission has a private evidence and personal-details snapshot, preserving corrections history. Statuses: pending, verified (test), changes requested, rejected. Changes requested allows a fresh submission; rejection and approval remain closed. Admin and super-admin roles (not finance or project reviewers) can review and obtain private evidence; applicants can download only their own evidence. Approval requires manual evidence confirmation and rechecks eligibility. No self-review, duplicate pending submissions or repeated review decisions. Audit logs record submissions, downloads and review actions without document content. A new additive migration creates kyc_submission; older unused KYCDocument and GuardianConsent model tables remain unchanged for compatibility. No accounts or existing records are removed.

Uploads use random names, private per-file permissions, bounded static JPEG/PNG image decoding, re-encoding without metadata, 2 MB input and 6 MP pixel limits. The three evidence images fit within the 8 MB total request limit. No PDF/video upload, automated ID recognition, SMS/WhatsApp or email contact verification, external identity API, encryption-at-rest integration, retention/deletion workflow, malware scanning service or password reset delivery is implemented. No real data should be uploaded. Evidence files are outside the static directory. Database errors may leave private orphan files for manual reconciliation; do not delete files without matching database records. Backups and production privacy review are required.

## Routes

- /applicant/kyc
- /admin/kyc
- /admin/kyc/<submission_id>
- /kyc/evidence/<submission_id>/<kind> (authorized download only)

## VPS upgrade

Use the repository owner, leave .env and instance data untracked, and preserve the existing database. Back up gotalent_db using the dedicated account before migration. Check RAM, use binary wheels, stop only gotalent.service while applying the migration, then restart it. For the protected preview only, add KYC_TEST_UPLOADS_ENABLED=true to .env to enable fictional submissions. Leave all payment flags disabled. Migration head c3b4e207a912 extends adacc5a8769d. Verify public homepage, applicant registration, KYC and administrator review with synthetic data. No VPS changes performed by the GitHub implementation.

## Validation results (local)

21 automated tests passed (including 7 new KYC tests); MySQL DDL and complete migration SQL compiled offline. SQLite migration from a seeded Phase 1 database to Phase 2 succeeded, preserving all 10 categories and 5 roles. The existing migration helper emits one non-blocking deprecation warning. The actual VPS MySQL migration, resolved browser layout checks, and production security assessment have not been performed. The browser audit remains outstanding.
