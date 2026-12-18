# Storage migration and operating notes

The current release uses PostgreSQL with pgvector for all application storage. The previous embedded database and Chroma index are retired. Their dependency audit exceptions are removed.

## Upgrade checklist

1. Stop imports. Back up the previous database, volume and source PDFs. Keep a copy of any manually corrected fields, resolved alerts and reporting totals.
2. Start with an empty PostgreSQL database. The vector extension is required in the public schema. Compose provisions a separate volume. The application will create missing tables on startup.
3. Re-import PDFs through the dashboard or `scripts/import_folder.py`. Use approved extraction providers. The original PDF text is required to recreate page-level search.
4. Reconcile vendor names, invoice numbers, total counts, yearly spend per currency, tax, largest invoices and a sample of page excerpts. Correct any failed files before relying on the results. Rerun monitoring.
5. Keep the backup until reconciliation is complete. To roll back, stop the new process and restore the earlier release with its original volume. No application migration deletes the old volume.

A database-only backup cannot reconstruct the original PDF pages. Prior IDs and anomaly resolutions are not transferred. There is no in-place conversion. For future schema changes, apply reviewed database migrations before startup. Table creation does not alter existing columns.

## Operating boundary

This is a single shared workspace. Keep it private. Before network exposure, add TLS, identity-based authorization, request and rate limits, backup and restore tests, and retention rules for extracted text, vectors and financial data. Use a least-privilege database role with the extension pre-installed. Avoid logging multipart bodies, headers, search parameters or chat content.

The uploaded PDF is temporary. The application retains extracted fields, line items, page chunks, vectors and a file digest. An interrupted upload queue can be resumed by re-selecting files. Duplicate files and duplicate vendor/number pairs do not create another record. Original PDFs and corrections should remain in the source archive.
