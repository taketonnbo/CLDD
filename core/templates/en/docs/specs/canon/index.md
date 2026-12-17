# Canon Index

This directory stores the **Canon (To-Be / authoritative requirements and invariants)** for CLDD (Collation-Driven Development).

## Governance Rules

- **Write Separation**: Files under `docs/specs/canon/` are strictly Read-Only for AI agents. Only humans (project owners) may finalize changes. Propose new or revised requirements as RFC drafts under `docs/specs/canon_draft/`.
- **Requirement IDs (3-digit format)**: Assign a permanent, unique ID to every requirement: `CN-<AREA>-NNN` for standard requirements and `CN-<AREA>-INV-NNN` for invariants (never reuse retired IDs).
- **One-Way Dependency**: References always point from Variant (As-Is) to Canon (To-Be). Never link from Canon to Variant documents.

---

## Area Codes and Canon Files

### Common Canon (`common/`)

| Area Code | Scope | Canon File |
| :---: | :--- | :--- |
| `APP` | Project Constitution (mission, non-functional requirements, global constraints) | (TBD) |

### Functional Requirements (`requirements/`)

| Area Code | Scope | Canon File |
| :---: | :--- | :--- |
| (TBD) | — | — |
