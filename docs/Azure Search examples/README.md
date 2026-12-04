# Azure Search examples

- `current-config/` - **start here.** The live configuration of our pilot (two pipelines, Blob and SharePoint, one knowledge base) exported from the running Search service, secrets and names redacted, with an explanation of why we build these objects ourselves, how to create them, and links to the guides.
- `sharepoint-tested/` - standalone scripts we used to test the SharePoint pipeline (no Blob copy, no custom skill). The pilot now creates the same objects in `src/ingestion/provision_kb.py`.
- `sharepoint-test-files/` - the PDFs used for the SharePoint test.
- `customer-narrative.md` - what the customer has, why pages are missing, what to do.
- `email-to-customer.md` - shorter draft email.

REST API version: `2026-05-01-preview`.
