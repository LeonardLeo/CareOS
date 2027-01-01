# Reliability acceptance record

Checkpoint: 1 January 2027, branch `portfolio/careos-reliability-audit`.
This is a new explicit engineering maturity rubric, not an earlier recorded
score and not a compliance certificate. Each of the 20 criteria is worth
one point: 1 for verified evidence within the stated scope, 0.5 for partial
or predecessor-only evidence, and 0 for an unmet or unevidenced condition.
Reassess using exact commit and run identifiers. Do not award a point solely
because code, a plan or a document exists.

Threshold: 18/20. Independent migration, security/compliance and authorization
gates remain mandatory regardless of any numerical score. Portfolio acceptance
does not require deployment, and is separate from production readiness.

| Criterion | Score before combined CI | Evidence or gap |
| --- | ---: | --- |
| Scope and governance | 1 | Draft PR; explicit review-only boundaries; no merge or deployment |
| Architecture and modularity | 1 | Existing API, admin, caregiver and public-site separation; reproducible CI workflows |
| Scheduling integrity | 1 | Existing guarded visit generation, assignment and release regression evidence |
| Offline EVV safety | 1 | Previous real-browser tests, recovery routes and guarded accepted evidence |
| Correction and exception workflows | 1 | Verified independent review and reconciliation journeys; execution intentionally blocked |
| History and audit linkage | 1 | Immutable revisions, source linkage, history and stale-token protections exercised |
| Authorization and tenant isolation | 1 | Required isolation/RBAC job passed on the predecessor |
| Dependency checks | 1 | Predecessor Python and three JavaScript audits reported zero known vulnerabilities at that run |
| Current full backend regression | 0.5 | 721 tests and 11 subtests on b5ed906; new isolated tests passing; combined CI pending |
| Current real browser/build regression | 0.5 | Ten technical jobs passed on b5ed906; combined head pending |
| Migration lifecycle and approval | 0.5 | Technical upgrade/downgrade/model checks passed; independent sign-off failed |
| Synthetic financial evidence | 1 | 68 focused tests/44 subtests, strict digest and bounded source/archive reconstruction; not billing certification |
| Notification reliability | 0.5 | Local queue/retry/register; no contracted end-to-end channel verification |
| Representative performance | 0.5 | Bounded synthetic workloads; production-shaped query, concurrency and latency evidence outstanding |
| Accessibility | 0.5 | Responsive and localization evidence; complete keyboard and assistive-technology checks outstanding |
| Visual/product QA | 0.5 | Prior screenshots inspected; final comprehensive independent desktop/mobile review outstanding |
| Real-device and field reliability | 0 | No iOS/Android physical-device exercise or GPS/connectivity evidence |
| Recovery and incident readiness | 0 | Draft runbook does not establish an exercised restore or staffed incident process |
| Independent specialist approval | 0 | Healthcare counsel and relevant specialist reviews outstanding |
| Reproducible handoff and release evidence | 0.5 | Branch/CI provenance and documentation; final independently reviewed acceptance package outstanding |
| **Total** | **13/20** | Combined CI can contribute one additional point if all technical jobs pass |

## Route to the threshold

- Exact combined-head backend and browser verification: +1.
- Representative synthetic database and concurrency profiling with measured
  budgets and actual query plans: +0.5.
- Complete keyboard, zoom, screen-reader and narrow-screen verification,
  with remediation and a verified visual review: +1.
- Independent migration approval after reviewing exact migration operations:
  +0.5. Never fabricate sign-off or bypass this gate.
- Physical-device and offline recovery exercises with explicit limitations:
  +1.
- Synthetic incident and isolated backup/restore exercise, recorded with
  independent observation: +1.

These six items would close the five-point gap from the baseline to 18/20.
Notification delivery, handoff and independent specialist review remain
separate outstanding work; a score cannot override their required launch
gates. If any criterion regresses, subtract its point rather than leaving
the score unchanged.

Evidence: predecessor [50404140054](https://github.com/LeonardLeo/CareOS/actions/runs/50404140054);
local source validation recorded in FINANCIAL_RECONCILIATION_LAB.md;
current draft PR [2](https://github.com/LeonardLeo/CareOS/pull/2).
