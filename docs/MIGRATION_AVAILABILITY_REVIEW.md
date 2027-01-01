# Migration 0014: caregiver availability data-loss assessment

Status: engineering assessment prepared; independent approval **not granted**.

The upgrade adds non-null JSONB caregiver.availability_windows with an empty
array default. Existing rows receive unknown availability, not invented
confirmation. The downgrade would delete the column. It takes an exclusive
caregiver-table lock and refuses to proceed when any row holds a nonempty array.

## Risks and controls

- Removing populated availability destroys scheduling evidence and could change
  assignment eligibility. Never clear production availability to force downgrade.
- Even empty-column downgrade breaks newer application code expecting the column.
  Coordinate application versions before a schema rollback.
- The exclusive table lock may block other operations. Measure staging impact
  and agree a maintenance window.
- Use encrypted, access-controlled backups and protect tenant boundaries. Do not
  export sensitive operational records into CI artifacts.

## Required review

1. Confirm revision, target database, application compatibility and rollout scope.
2. Confirm encrypted backup and rehearsed point-in-time recovery.
3. Inspect aggregate counts under an authorized maintenance procedure.
4. Rehearse forward upgrade, empty downgrade, populated downgrade refusal and
   restoration on synthetic staging data.
5. Record independent reviewer, date, reviewed commit and supporting evidence.
6. Prefer a forward fix after availability is populated. A destructive rollback
   requires a separately approved export/restore plan.

Run 49169437483 verified synthetic schema upgrade/downgrade and model comparison
before the separate independent sign-off gate failed. This is not production
backup restoration evidence or authorization. Do not add an approval marker
based on this assessment alone.
