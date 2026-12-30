# Migration Map

**Finished.** All seven steps are done: documentation, audit, walking skeleton, profile isolation,
one record workflow, the other record types, then imports, body map, analytics and AI. The Streamlit
app is deleted. See `docs/current_system.md`, and `docs/target_architecture.md` for what changed from
the plan.

## Deferred decisions and their triggers

| Decision | Trigger that forces it |
|---|---|
| Moving real data to PostgreSQL | First multi-tenant user, or observed write contention |
| Sync transport | A provider needing to pull from the patient (ADR-0004) |
| EHR read (SMART on FHIR, US Core) | Per-vendor app registration |
| EHR write-back | A vendor that supports it |
| Encryption at rest, key management | Before real user data leaves a developer machine |
| Audit logs | Was due with profile isolation and was not built. Due before the first sharing feature |
| Consent records | With the first sharing feature |
| Mobile: responsive or native | The web client has a narrow layout; native is undecided |
| HIPAA scope, single or multi-tenant | Product decisions |
