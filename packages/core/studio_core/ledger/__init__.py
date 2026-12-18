"""World Ledger: append-only canon events, projections, branches, change sets, lint.

Only `ChangeSetService.apply()` (and the publication merge) write events; everything else
reads projections computed by replaying the log (docs/plan.md, section 8).
"""
