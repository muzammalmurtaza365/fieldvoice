# Releasing and rolling back

| Task | Command |
|---|---|
| Build both images | `deploy/build.sh <tag>` (use the commit hash as the tag) |
| First release on a new server | `deploy/release.sh deploy <tag> --first` |
| Release | `deploy/release.sh deploy <tag>` |
| Roll back | `deploy/release.sh rollback` |
| See what is live | `deploy/release.sh status` |
| Recover after a killed deploy | `deploy/release.sh unlock` |

Settings are read from `deploy/production.env`; copy `deploy/example.env` to create it.

## How a release works

1. Refuse if the new release removes something the live one still uses.
2. Migrate. Give up and retry if a table is busy, instead of blocking traffic.
3. Refuse if data the new release reads has not been copied yet.
4. Start the idle slot and test it directly.
5. Stop the old worker taking new jobs, switch nginx, and confirm the public version. Undo the switch if it is wrong.
6. Let the old slot finish its requests, then keep it stopped for a rollback.

If any step before 5 fails, the live release has not been touched.

## Rolling back

**A rollback changes the code, never the schema.** Every migration must therefore work with the previous release too. `check_migrations` and the previous release's tests enforce this.

You can go back one release. A rollback is refused if the older release needs a column that has been dropped; fix forward instead.

Restoring a backup is the last resort, because it loses everything written since. Take one before any release that drops a column.

## Changing data safely

To rename or replace a column, use one release per step. Each step can be rolled back.

| Release | Change |
|---|---|
| 1 | Add the new column (nullable). Write both, read the old one. Then run the `Backfill` |
| 2 | Read the new column, still write both. Make the old one nullable. Mark the `Backfill` as `required` |
| 3 | `RemoveFieldFromState`: stop using the old column |
| 4 | `DropColumn` |

Run a backfill with `python manage.py backfill <name>`. It works in batches and can be stopped and run again.

- **Run it again after any rollback to the release before step 1.** That release updates only the old column, so copied values go stale. A deploy of step 2 is refused until this is done.
- **Never copy old to new after step 3.** The command refuses, because it would overwrite newer values.

## When a release stops

| Message | What to do |
|---|---|
| The table stayed busy | Find the long transaction in `pg_stat_activity`, end it, and deploy again |
| A constraint "is violated by some row" | Fix the rows and deploy again. The rule already applies to new writes |
| Run these backfills first | Run the named backfill and deploy again |
| Cannot share the database | A release was skipped, or a column is being dropped too early. Release the missing step first |
| Another release is running | Wait. If it was killed, run `unlock` |

An interrupted index build leaves an invalid index. Deploying again rebuilds it.
