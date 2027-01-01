# Incident response runbook (review draft)

**Status:** Engineering draft for a synthetic Phase 1 exercise. Not an approved
clinical continuity, breach notification, or live operations procedure.
Required owners, contact channels and qualified reviews are not yet assigned.
Do not deploy, process real records, contact agencies or operate third-party
systems using this draft.

## Before authorising live use

The accountable service owner must record named primary and backup responders,
a tested off-hours contact route, affected-agency contacts, security and
healthcare-compliance counsel contacts, and vendor security contacts where
applicable. Confirm approved evidence storage, access controls, retention,
communications, backup and restore objectives, and escalation authority.
Where a contracted processor is involved, review the relevant contract and BAA.
Counsel must determine notification duties and deadlines for the applicable
jurisdiction and facts. This draft does not set legal notification deadlines.

| Role | Responsibility |
| --- | --- |
| Incident lead | Assign case ID, establish scope, coordinate decisions and continuity |
| Engineering responder | Preserve safe diagnostics, investigate, contain and validate recovery |
| Security lead | Evaluate access or data exposure; constrain evidence access |
| Agency operational lead | Coordinate an independently approved continuity process |
| Compliance/legal lead | Determine regulatory and contractual duties; approve communications |
| Independent reviewer | Check containment, restoration, residual risk and closure evidence |

An engineer cannot independently declare a data exposure reportable or
non-reportable, approve a production migration, alter accepted EVV, authorise
payment, or treat an internal gateway receipt as external delivery.

## Triage and response

1. Create an incident ID. Record detection time (UTC), source, reporter role,
   observed symptoms, environment, affected capabilities and known unknowns.
   Do not include names, home addresses, clinical notes, secrets, tokens or
   payloads in ordinary logs, chat or tickets.
2. Classify the preliminary incident. Suspected unauthorized access, tenant
   isolation failure, or disclosure is a security escalation even before
   exposure is confirmed. A scheduled visit or EVV availability issue may
   require immediate escalation to agency continuity owners. A delayed gateway
   acknowledgment must not be equated with a caregiver receiving a notice.
3. Notify the assigned incident lead and qualified owners through the approved
   independent channel. If the primary contact is unavailable, use the
   designated backup. Escalate suspected exposure to security and counsel;
   do not wait for a final root cause before escalation.
4. Preserve existing evidence under approved access restrictions. Record
   version, request/trace IDs, sanitized metrics, relevant audit references,
   and CI/run IDs. Preserve original device and offline records. Do not clear
   browser storage as a troubleshooting shortcut. Do not collect raw device
   evidence without an approved custody procedure.
5. Select the least disruptive, authorised containment. Session revocation,
   destination disablement, or isolation of affected access can be considered
   under the approved procedure. Record actor, reason, scope, time, expected
   impact and independent approval where required. Preserve review and
   recovery paths; never rewrite accepted EVV or financial records to
   reconcile an incident.
6. Reproduce using synthetic fixtures in an isolated environment. Identify
   the version and failure boundary. Correct the defect on the approved
   branch, test negative cases and record evidence. Deployment, rollback,
   backup restoration and destructive changes require their separate
   approvals. Never restore data over a live environment to test recovery.
7. Verify containment and recovery against the affected capability. Check
   tenant isolation, credentials/session boundaries, evidence integrity,
   pending offline transitions, delivery state and failure queues as
   relevant. A passing isolated fixture is not proof of production recovery.
8. Record residual risk, known unverified conditions and the accountable
   owner's decision. Independently review closure; keep unresolved risks
   open. Follow approved customer and regulatory communications only after
   the appropriate decision by designated owners.

## Engineering tabletop cases

Run these with synthetic tenant accounts only. No actual patient, agency,
payer, employee or bank information. No live external delivery.

| Exercise | Evidence required to pass |
| --- | --- |
| Tenant boundary failure | Restricted access fails; incident route rehearsed; sanitized evidence retained; no cross-tenant content copied |
| Offline caregiver loss or revocation | Revoked session rejected; unsent records preserved; supported recovery/refusal route shown; remote deletion not claimed |
| Failed scheduling mutation | No false success on transaction failure; old and new assignments and historical source remain reviewable; continuity owner contacted in simulation |
| Failed gateway destination | Failure remains visible; retry does not silently close warning; acknowledgment distinguished from delivery to caregiver |
| Migration or data recovery failure | Isolated backup/restore exercise with known counts and referential checks; no live restore; independent approval gate remains enabled |
| Synthetic reconciliation alteration | Changed source row, order or manifest digest fails verification; no operational financial mutation |

For each exercise record date, exact source revision, environment, synthetic
fixture IDs, observer, expected and observed results, evidence references,
defects and independent reviewer. A planned exercise is not a completed test.

## Communications and closure

Maintain a restricted incident record. Draft communications must distinguish
confirmed facts, suspected impact and unknowns. Customer updates require
the assigned communication owner; notification obligations require the
qualified legal/compliance decision. Do not promise recovery times that have
not been measured. Record contact route, recipient role and approval without
copying sensitive contents into broad engineering channels.

Post-incident review records the causal chain, affected capabilities,
containment/recovery evidence, unresolved uncertainty, corrective actions,
owners, repeat-exercise requirements and independent closure. Do not record
that this runbook is approved or that a recovery exercise passed until those
events have occurred.
