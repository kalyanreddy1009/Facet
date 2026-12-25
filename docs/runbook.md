# Runbook

What to do when something is wrong. `docs/setup.md` covers configuring the
host from scratch and `deploy/README.md` is its condensed reference; this is
for after it is running.

Quick orientation: the admin portal (on `127.0.0.1:9000`, reached over an SSH tunnel) shows host
capabilities, per-user status, queue metrics, retention and backup age. Most
questions below are answerable there first.

---

## Someone says "my cut is stuck"

1. **Portal → Queue.** Look at wait p50/p95 and what is running.
2. One agy binary means **one cut at a time**, ~12/hour worst case. A queue is
   normal; the UI shows position. A wait is not a fault.
3. If a job has been `running` far longer than 300 s, agy is wedged. Cancel it
   from the portal — that kills the process tree, not just the parent — and
   the next job starts.

```bash
sqlite3 ~/facet-hosts/queue.db \
  "SELECT id,status,error_kind,queued_at,started_at FROM jobs ORDER BY id DESC LIMIT 10;"
```

## Every cut is failing

Check the failure bucket on the portal — the whole point of bucketing is that
each has a different fix.

| Bucket | Means | Do this |
|---|---|---|
| `agy_missing` | not on PATH for the service | `which agy`; check the `PATH=` line in `~/.config/systemd/user/facet-api.service` |
| `timeout` | agy wedged or very slow | cancel; check quota; `FACET_AGY_TIMEOUT` |
| `no_output_file` | almost always `--add-dir` | check the job dir exists and is writable |
| `bad_json` | model returned prose | usually transient; retry |
| `interrupted` | restarted mid-run | expected after a deploy |
| `internal` | a bug | `journalctl --user -u facet-api` |

**The most common cause is authentication.** agy reads `~/.gemini` for a
specific OS user. The units run as that same account, but a shell with a
different PATH can still look fine while the service cannot find agy:

```bash
agy --version
systemctl --user show -p Environment facet-api    # PATH must include ~/.local/bin
```

Then quota — ten people share one account, which is the known ceiling of this
whole design.

## A user cannot reach their instance

Work outward:

```bash
curl -s localhost:8000/api/health            # backend up?
curl -sI localhost:3000/                     # frontend up?
systemctl --user status facet-api facet-web
grep -n "path:\|service:" /etc/cloudflared/config.yml
systemctl status cloudflared
```

Every user is served by the same two services, so if one person cannot get
in, check the Access policy and their account before the services.

If the tunnel config looks wrong, **do not edit it**. It is generated from the
user table and rewritten at each provisioning step; hand edits are overwritten.
Re-provisioning that user in the portal rewrites it.

If they get a Cloudflare login loop, the Access policy does not list the
address they are signing in with. Access sits in front of the sign-in page,
so a missing address is refused before Facet sees the request.

## Disk filling up

Portal → Storage and Retention. Retention only removes exports **not**
attached to an application; anything attached is part of the record and is
never swept, at any age. Nothing is ever deleted because a disk is filling —
if you are out of space, act deliberately:

```bash
du -sh ~/facet-hosts/users/*/       # who
du -sh ~/facet-hosts/backups/       # bundles
```

Then prune backups (keeps the newest per user regardless), or lower
`FACET_EXPORT_TTL_DAYS` and let the daily sweep catch up.

## Restoring a user

The drill runs as a self-check, so this path is exercised, not theoretical:

```bash
cd ~/Facet/backend && .venv/bin/python -m control.backup    # proves it works
```

To restore for real:

```bash
systemctl --user stop facet-api               # stop the backend before moving data

cd ~/Facet/backend && .venv/bin/python -c "
from control import backup, store
b = sorted((store.HOST_ROOT/'backups').glob('<slug>-*.tar.gz'))[-1]
print(backup.verify(b))                        # check before trusting
print(backup.restore(b, force=True))           # current contents moved aside
"

systemctl --user start facet-api
```

`force=True` moves the existing directory to `<slug>-replaced-<timestamp>`
rather than deleting it, so restoring the wrong bundle is itself undoable.

## Deleted the wrong user

Recoverable for 30 days. Portal → **Restore**. The export bundle written
before deletion is in `~/facet-hosts/exports/` regardless.

After the grace period `purge_expired` removes it permanently — then it is
backups only.

## Deploying an update

```bash
cd ~/Facet && git pull
backend/.venv/bin/pip install -r backend/requirements.txt
(cd frontend && npm run build)

systemctl --user restart facet-control facet-api facet-web
```

A restart mid-cut abandons that agy run. Startup reconciliation turns it into
a failed job with a real message rather than a spinner that never resolves,
but check the queue is idle first if you can.

## Health checks worth having

```bash
curl -s localhost:9000/api/health | jq .capabilities
curl -s -XPOST localhost:9000/api/backups/verify | jq .all_ok
```

If `all_ok` is ever false, fix it that day. The whole point of verifying is
to learn it before the day you need a restore.

## Things that are working as designed

- **A queue with people waiting.** One agy, one cut at a time.
- **Cancel refusing on a job in another process.** It cannot signal a
  subprocess it does not own; it says so rather than marking a row for work
  that carries on.
- **Steps reported `manual`.** The host lacks that tool; the exact command is
  shown. Not a failure.
- **Delete refusing while an instance serves.** Moving data from under a live
  process does not stop it — it recreates the directory. Stop it first.
- **`workspace/` never being swept.** That is the Stone. Nothing automatic
  touches it, ever.
