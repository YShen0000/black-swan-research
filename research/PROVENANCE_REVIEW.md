# Registry Provenance Review

## 2026-12-31 snapshot

This review records the current reproducibility boundary of the experiment registry. It does not rewrite historical experiment records or promote any strategy.

### Verified counts

- Registry: `87` experiments across `9` branches and `147` route nodes.
- Experiments whose registry `source_commit` is `working-tree`: `36`.
- Working-tree records by status: `17` audited, `11` blocked, `4` candidate, `1` exploration, `3` rejected.
- Promotion gate candidates checked: `6`; promotion allowed: `0`.

### Promotion blockers

| Experiment | Status | Blocking evidence |
|---|---|---|
| `CN14` | `forward_locked` | No verified temporal causal artifact and hash |
| `CN32` | `candidate` | No verified temporal causal artifact and hash |
| `CN75` | `candidate` | Source commit is not pinned; no verified temporal causal artifact and hash |
| `CN76` | `candidate` | Source commit is not pinned; no verified temporal causal artifact and hash |
| `CN82` | `candidate` | Source commit is not pinned; no verified temporal causal artifact and hash |
| `CN83` | `candidate` | Source commit is not pinned; no verified temporal causal artifact and hash |

### Decision

- Historical `working-tree` values remain unchanged because replacing them with the current commit would create false provenance.
- These records may remain visible for research history and comparison, but none may be promoted to paper or live use.
- New candidate experiments must be run from a clean, committed worktree and must include the required temporal evidence artifact before promotion.
- CN82/CN83 remain fixed historical/forward-observation candidates; do not rerun parameter searches to repair provenance.

### Recheck

The source of truth is `organization.audit()` and `registry.provenance_audit()`. Re-run the control-plane audit after any registry or source change; this document is a dated review record, not a replacement for the machine check.
