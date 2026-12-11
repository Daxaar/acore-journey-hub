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

## JSON export schema version 2

Choose a saved capture and select **Download JSON**. The export preserves the original event list, with capture timing, integrity and provenance alongside it. Timestamps are UTC epoch milliseconds. Historical browser captures keep their original `time` and `partial` fields, with unavailable timing and integrity details set to null. Browser-only files retain their original format until saved on the Hub.

- `started_ms`, `ended_ms`, `partial` and `stop_reason` describe the known recording lifecycle.
- `dropped_events` is the observed increase in the exporter's bounded-queue drop counter. `sequence_missing_events` counts holes in the sequence seen by the Hub. These signals are distinct and can overlap. Null means the archive lacks a measurement. Neither counter measures time spent between health samples.
- `segments` contains source IDs, event bounds, observed gaps or overlapping bounds and available source integrity fields for new merges. Older merges lack provenance. Gaps compare event bounds and may include quiet gameplay. The merge keeps one copy of identical events. Legacy origins cannot disambiguate genuinely identical events.
- `telemetry_fields_observed` lists non-null event keys by event type. This describes the returned events. Individual records may omit keys. A present zero remains zero.
- With exporter schema 1.4, `health_sample.party_sample` adds health, mana when applicable, active power and percentages, alive/combat state and race/class/level. The existing health percentage remains in `amount` (basis points). Resource values use raw core units. An alive-state transition can be inferred across samples. Explicit resurrection and out-of-combat gaps between samples are unavailable.
- Where packet detail is visible to the watched client, `ability_heal` adds total, overhealing, periodic and self-heal fields. Its existing `amount` is effective healing. Count either the application stream (`effective_heal`, `damage_observed`) or the matching ability detail stream for a given analysis. Summing the streams can double count. Packet visibility limits attribution.
- Assigned bot roles, decision context, talents, gear, stats, aura changes, reliably classified creatures and encounter boundaries, detailed damage outcomes and failed healing casts still need validated source hooks. Existing GUID fields identify individual units. Some spell names can be resolved from the Hub's existing spell metadata by ID.

### Playerbot decision context

A low-cost option is an opt-in diagnostic at the successful heal action boundary. It could attach action/trigger identifiers already present in memory, target health and an explicitly assigned healer snapshot when available. A nearby combat sample can support an inference about healer availability, with sampling time and uncertainty recorded. The confidence is weaker than a direct decision hook. Scope and profile any Playerbot hook separately before implementing it. Continuous strategy tracing is disproportionate for this question.

### Opening party snapshots

Exporter 1.5 emits a `party_snapshot` event for each online member at the start of a Hub recording, at most one member per existing 250 ms update. Snapshot events use the same bounded queue and writer as combat events. Capture starts immediately. A member can be missed if offline, the session ends early, or the queue rejects its snapshot. The Hub recording ID binds these events to the originating watch, and lease renewal keeps the same ID. Gear changes, talent swaps, aura changes and joins after the opening pass do not trigger another snapshot.

- `source_name` and `source_unit` identify the member. `control_type` uses Playerbots' runtime classification. AddClass bots, self-bots and unclassified bots have distinct labels. Without Playerbots, visibly connected clients can still be identified and headless sessions remain unknown.
- `assigned_role` reflects exactly one tank, healer or damage bit in the stored group role mask. A missing or ambiguous role is null. Combat strategies are a separate list and never substitute for a group assignment.
- `items` lists equipped slot, item ID, quality, raw item level and effective level including quality/level adjustments. `average_equipped_item_level` averages raw item level over occupied equipment slots.
- Talent IDs and tree-point totals describe the active spec. Stats include all primary attributes, armor and selected combat rating bonuses. Auras include spell ID, stack count and caster GUID, capped at 128 per member with a truncation flag.
- The snapshot uses in-memory player and bot objects. It adds no queries, synchronous file writes or extra sampling ticks. Exporter 1.4 and older can continue normal telemetry with a tokenized watch but will not produce snapshots. Existing captures never gain historical metadata retroactively.

### Automatic capture names

Leave Capture name blank to use the watched character and the dungeon's short name, such as **Pin RFK** or **Pin WC**. The exporter reports the current instance from the existing online roster. When dungeon information is unavailable, the default is the character name plus Party or Solo. Custom names and existing recordings keep their labels.
