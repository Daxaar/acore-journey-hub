# Combat Dashboard

Combat Dashboard lives in Journey Hub and uses the optional AzerothCore module [mod-combat-monitor](https://github.com/Daxaar/mod-combat-monitor) (currently a private repository; GitHub access is required). Enable it independently for each realm. Keep the exporter and archive paths private to that realm.

Create a local combat-dashboard.json in the Hub installation with an enabled flag set to true and directory set to the absolute host-visible exporter directory. The worldserver and Hub must see the same directory. The Hub service account needs read access to telemetry and permission to create control leases there. Use a single Hub writer per exporter. The feature is disabled when this configuration is absent. UI and API configuration for a deployment can be tested from the host's loopback address.

Set class_snapshot to the absolute path of an optional Bot Monitor snapshot to colour online characters. Optional local files under combat-dashboard-assets are spell-names.json (string spell ID to name), spell-icons.json (string spell ID to Hub icon name), and character-classes.json (string character GUID counter to numeric class). The existing Hub icon endpoint serves installed icons. Offline class and spell metadata are installation-specific and should not be included in release packages.

Capture archives are stored in combat-dashboard.sqlite3 in the Hub installation. Back it up with SQLite's backup API. This file and the optional metadata are local data. Review moves from standalone preview explicitly; do not share a mutable archive or watch directory between Hub instances.

Start a character, party or raid watch from the Dashboard. Pause display to keep the Hub recorder running without repainting the meters. The Hub owns the short renewable worldserver lease. The selected inactivity timeout (default 30 minutes, 0 disables it) applies to time without damage, healing or death events, not session age. Navigating between Hub pages or switching browser tabs keeps recording; a page departure gives 30 seconds for the next Hub page to reconnect. Browser shutdown notifications are best effort, so if no departure arrives the Hub stops after 30 minutes without tab presence. Stop monitoring ends immediately; capture stop reasons are stored in the archive. Reopening the Dashboard shows live meters from reconnection, while the full capture remains on the Hub. Stop to replay the recording or use Save permanently to archive it. Captures can be partial if the producer drops a batch or if the Hub falls behind. Raid performance and completeness have not been benchmarked. Ability attribution uses packets visible to the watched player and can differ from totals reported by server hooks.


### Boss encounter replay

Generate optional combat-dashboard-assets/encounters.json by running prepare_combat_encounters.py with the realm's DBC directory, a tab-separated creature credit file, and the output path. The credit file contains encounter ID, NPC entry, and heroic NPC entry (zero if absent). Use a read-only world query:

```sql
SELECT e.entry, e.creditEntry, COALESCE(t.difficulty_entry_1, 0)
FROM instance_encounters e
LEFT JOIN creature_template t ON t.entry=e.creditEntry
WHERE e.creditType=0;
```

Select a recorded boss to replay the estimated encounter window, including healing and damage involving adds during that window. Estimates use boss combat activity and deaths. Longer phases without observed activity, missing telemetry, and scripted encounters can affect detection.

### LAN access

Read-only Combat Dashboard data is accessible from configured allowed LAN hosts. Starting, renewing or stopping monitoring and saving, merging, renaming or deleting captures over LAN require the existing Guild Tax management key (configured through `JOURNEY_HUB_GUILD_TAX_ADMIN_KEY_FILE` or the private Guild Tax administrator settings). Enter it in the Management key field and unlock. A browser-specific HttpOnly session cookie remembers access for seven days from unlock (not extended by use); the server stores only a keyed digest of the random token. Click Lock to revoke it immediately. The management key itself is not stored in browser storage; changing the key invalidates existing sessions. Localhost retains the existing access policy. All write requests also require the Hub session token. Use only a trusted LAN or a protected connection because plain HTTP does not encrypt the key.

#### First-time LAN administrator setup

The public release contains no management key or saved sessions. Localhost administration continues to work without one; allowed LAN hosts can view data but cannot administer captures until a key is configured. If Guild Tax administration is already configured, reuse that key file. Otherwise, on the Hub host, create a private random key (do not overwrite an existing key):

```sh
mkdir -p "$HOME/.config/journey-hub"
chmod 700 "$HOME/.config/journey-hub"
(umask 077; set -C; python3 -c 'import secrets; print(secrets.token_urlsafe(32))' > "$HOME/.config/journey-hub/guild-tax-admin.key")
export JOURNEY_HUB_GUILD_TAX_ADMIN_KEY_FILE="$HOME/.config/journey-hub/guild-tax-admin.key"
```

Start the Hub from that environment, or set the variable in its persistent service configuration. Alternatively, use the private `.guild-tax-admin.json` in the Hub installation with `key_file` set to the absolute path of the key file; preserve any existing Guild Tax `config` field. Restrict the private settings and key files to the Hub service account (mode 0600). Read the key locally when needed and enter it in the Management key field. Never include either private file in source control or distribute the key with a release.
