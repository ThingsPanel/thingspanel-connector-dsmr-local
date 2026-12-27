# P010: real isolated ThingsPanel v1.4.10 acceptance

**Not yet executed.** The two local protocol paths and SDK/mock MQTT were already passed; none of those are real platform acceptance. This harness waits for the shared TP819 lab maintainer. Only the project `tp819-lab-v1410` network `tp819-lab-v1410_thingspanel_network` (`172.31.219.0/24`), frontend loopback `http://127.0.0.1:58140` and the simulator are permitted. Do not point it at tp-base, a production URL, or another running project. No shared services/volumes/network/tenant are restarted or deleted. No remote push.

## Readiness and local staging

After the maintainer explicitly announces the isolated official stack is ready, choose a unique run ID (e.g. `p010-20261227a`):

```bash
python3 lab/stage.py --run-id p010-20261227a --confirm-isolated-lab-ready
```

This builds local linux/arm64 connector and fixture images from the committed tree, starts **only** a nonroot, read-only, capability-dropped simulator with lab labels, no host ports, and writes the immutable local image ID and entry under `/Volumes/KIOXIA/code/tp819-lab-v1410/p010-runs/<run-id>/`. It validates exact Compose network/project/subnet and allows only the simulator's assigned IP /32 in the P010 manifest. The simulator listens on 1502/TCP and 8080/WS (/ws); its phase file is mounted read-only, so a failure/recovery never manipulates someone else's container. The harness fixture's two serial IDs and voltages are synthetic.

### Catalog signing & installation gate (maintainer)

The staged `entry.json` is an **unsigned** service plugin catalog entry with actual local image ID; placeholder ID is never used. Ask the common lab catalog maintainer to preserve existing P001 and other entries, merge precisely this entry into the isolated catalog and re-sign. Do not write the shared catalog concurrently.

Example (illustrative shell, replace version and enumerate existing entries explicitly):

```bash
LAB=/Volumes/KIOXIA/code/tp819-lab-v1410
# Maintainer only, after serializing catalog operations:
python3 "$LAB/tools/plugin_catalog.py" publish \
  --key "$LAB/lab-trust/lab-only-signing-key.pem" \
  --out "$LAB/lab-catalog-staging" --version <next-version> --valid-days 30 \
  --plugin-file <existing-P001-entry> --plugin-file "$LAB/p010-runs/p010-20261227a/entry.json"
python3 "$LAB/tools/plugin_catalog.py" verify \
  --trust-root "$LAB/lab-trust/lab-only-root.pem" \
  --catalog "$LAB/lab-catalog-staging/plugin-catalog.json"
# Maintainer atomically puts the verified catalog+sig into the lab Agent source.
```

Retain all existing catalog entries if there are additional plugins. Never copy the private signing key or trust materials into this repository. The verifier calls the real signed catalog from the backend and refuses installation if ID/version is different; if another version/installation already exists, it stops rather than replacing it. The Admin API uses `POST /api/v1/plugin/installs` and an idempotency key, then waits for matching enabled/healthy installation. The tenant API must report the matching registered service and actual configuration form.

## Run real acceptance

The lab maintainer provides private lab-only login files or tokens. Login files are mode 0600 under the private lab directory and contain only the lab email/password. Export **paths** (no passwords or tokens in arguments/terminal history/repository), or populate `TP819_LAB_ADMIN_TOKEN` and `TP819_LAB_TENANT_TOKEN` through the existing secure runtime if provided.

```bash
export TP819_LAB_ADMIN_CREDENTIALS_FILE=<private-lab-admin-json-path>
export TP819_LAB_TENANT_CREDENTIALS_FILE=<private-lab-tenant-json-path>
python3 lab/verify.py --run-id p010-20261227a --confirm-isolated-lab-ready
```

This also verifies that the frontend loopback port is published by the isolated Compose project itself and disables HTTP redirects and proxies. It will create two named access points, device configurations, and bound devices specifically for this run. All IDs are recorded in private `owned.json`. Use official SDK service/access discovery, platform binding API, current and history readback, and device online status. A matching platform device profile (not just fixture output) is mandatory. API compatibility failure, missing required device config, missing protocol_config/identity or inability to read actual history is a **blocker**, not a pass. Do not directly modify the DB to make the test pass.

## Exact assertions

| Device | Phase | import W | export W | net W | import kWh | L1 A | L1 V |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| TCP | baseline | 1250 | 0 | 1250 | 3.5 | 5 | 230 |
| TCP | recovery | 500 | 100 | 400 | 3.75 | 2 | 232 |
| Homey WS | baseline | 125 | 250 | -125 | 7.25 | 0 | 231 |
| Homey WS | recovery | 50 | 400 | -350 | 7.75 | 0 | 233 |

Both devices must be online after their respective fresh matching report; update timestamps must advance during unchanged input, and unavailable L2/L3 or export cumulative values must be absent (not zero-filled). TCP failure must mark only TCP offline, stop TCP telemetry timestamp advancements, and leave WS online with advancing timestamps. TCP recovery and WS failure then prove WS offline and TCP remains fresh; WS recovery must restore both. History queried from `GET /api/v1/telemetry/datas/history` with actual platform device IDs, key=power_net_w and epoch-second window must contain distinct baseline and recovery values at increasing timestamps for **each** device. No direct MQTT injection from the harness: production plugin reads fixture and publishes itself.

Per-device scoping: different discovered numbers, bound platform IDs and deliberately distinct expected readings. Cross-tenant ACL/multi-tenant security is not claimed by this two-device trial; would require separately authorized distinct tenant credentials and negative authorization tests.

## Cleanup and artifacts

The verifier deletes only its named and recorded device/access/config IDs. It checks device/access identity and refuses deletion of objects with unrelated devices. Following TCP deletion, it waits at least two sync intervals; verifies the fixture TCP counter no longer advances and WS counter/current readback do advance. The plugin installation and catalog remain for the common lab maintainer. On any unexpected failure, the run stays non-passed with evidence and preserves its resources for diagnosis. Remediate then clean only the exact run's objects:

```bash
python3 lab/verify.py --run-id p010-20261227a --confirm-isolated-lab-ready --cleanup-only
```

An ambiguous create (API accepted but response interrupted) may leave an exact run-name object without adopted ID. Review the run-specific names and verify ownership before deleting it. Never delete by broad prefix.

`stage.json`, `entry.json`, `owned.json`, `evidence.json` are private under the lab run dir; no credentials are written. `evidence.json` contains platform installation ID/version/health, discovery, real values/timestamps/status, stored history, unbind isolation, and cleanup. Share only the evidence record after checking for secrets. A successful result is **real isolated platform acceptance with synthetic upstream meters**; DSMR or Homey physical hardware, production ACL, and public release remain separately unverified.

The maintainer may remove the simulator **after** API cleanup, verifying labels and exact name from stage.json:

```bash
docker inspect --format '{{index .Config.Labels "tp819.lab"}} {{index .Config.Labels "tp819.plugin"}} {{index .Config.Labels "tp819.run"}}' <exact-P010-fixture-name>
# Only if labels match tp819-lab-v1410, dsmr-local, and exact run ID:
docker rm -f <exact-P010-fixture-name>
```
