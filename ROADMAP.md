# Roadmap

This document describes future review decisions. No item authorizes infrastructure changes or scheduled activity.

| Priority | Decision | Evidence needed before release |
| --- | --- | --- |
| 1 | Resolve the operator endpoint exposure | Independent disposition of AWS-0040 and AWS-0041. Test private administrator and emergency access before removing the existing path. Review subnet launch dependencies separately. |
| 2 | Establish independent evidence custody | Preserve the original archives and digests. Review a separate security account, rotation authority and verification process. Historical signatures with a deleted key remain unverifiable. |
| 3 | Reassess predictive quality | Repeat the fixed benchmark and a new held-out evaluation. Report recall, false positives, abstention and lead time. Current recall misses the 80% objective. |
| 4 | Evaluate controlled recovery | Require scoped namespace access, independent approval, bounded actions, rollback and verified audit evidence before live Kubernetes remediation or FIS. |
| 5 | Review stateful recovery | Independently establish ledger continuity, restore authorization, tested cleanup and cost limits before any live RDS drill. Preserve the production freshness gate. |
| 6 | Assess hosted inference | Review provider eligibility, privacy boundaries, budget and fallback tests. Keep recommendations advisory-only. |

The [v1.0.0 notes](docs/releases/v1.0.0.md) describe what is available today.
