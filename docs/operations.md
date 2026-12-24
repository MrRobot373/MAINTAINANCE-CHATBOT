# Operations guide

Settings are listed in the [README](../README.md#settings).

## Deploy on Render

1. Create the service from `render.yaml`. For an existing service, copy its build command, start command and variables.
2. Set `ADMIN_PASSWORD`. The first start creates the admin account from it; later changes to it have no effect.
3. Add a disk: uncomment the `plan`, `disk` and `DATA_DIR` lines in `render.yaml`. **Without a disk, accounts, keys,
   vehicles and manuals are erased on every deploy and restart.** Disks need a paid plan.
4. Open the site, sign in, add an NVIDIA key and press **Test connection**.

The server needs to reach `integrate.api.nvidia.com`, and `archive.org` for the sample manuals.

## Deploy with Docker

```bash
docker build -t gms-maintenance .
docker run -d --restart unless-stopped -p 10000:10000 -v gms-data:/data \
  -e ADMIN_USERNAME=admin -e ADMIN_PASSWORD='choose-a-long-one' gms-maintenance
```

Put it behind HTTPS, then set `COOKIE_SECURE=true` and `TRUSTED_PROXY_HOPS=1`.

## Size

In tests, indexing five manuals peaked at about 320 MB of memory, and 60 answers at once used about 275 MB. 512 MB works;
1 GB leaves room for more and larger manuals. Run **one** instance with **one** worker: limits, indexing and the search
index live in that process.

## Back up and restore

Everything is in `DATA_DIR`: the database, manuals, pictures and, unless you set `SECRET_KEY` yourself, `secret_key`.

1. Stop the app, so the copy is consistent.
2. Copy the whole folder. If you set `SECRET_KEY`, keep a copy of it somewhere safe too.
3. Start the app.

To restore, put the folder back and start the app with the same `SECRET_KEY`. With a different one, everyone has to sign
in again and API keys must be re-entered; nothing else is lost.

## Update

Back up, deploy the new version and check `/healthz`. The database is upgraded on start. To go back to an older version,
restore the backup as well.

## No admin can sign in

On the server, with the same `DATA_DIR` as the app:

```bash
python -m maintbot.reset_password admin
docker exec CONTAINER python -m maintbot.reset_password admin   # with Docker
```

It prints a temporary password and reactivates the account.

## Troubleshooting

| Problem | Likely cause |
| --- | --- |
| *No accounts exist yet* on the sign-in page | `ADMIN_USERNAME` or `ADMIN_PASSWORD` was not set at the first start |
| Accounts and manuals vanished | No disk, or `DATA_DIR` does not point to it |
| Signing in returns to the sign-in page | `COOKIE_SECURE=true` on a site without HTTPS |
| Everyone shares one sign-in limit | `TRUSTED_PROXY_HOPS` is too low for the proxies in front |
| Every answer says the AI is unavailable | See **API keys** in the [admin guide](admin-guide.md#api-keys-and-model) |
| A manual stays at *Indexing* | It continues after a restart. After two interrupted tries it is marked as failed |

Logs go to standard output. Each question logs its result, duration and source numbers, never its text.
