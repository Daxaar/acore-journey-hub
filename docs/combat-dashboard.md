# Combat Dashboard

Combat Dashboard lives in Journey Hub and uses the optional AzerothCore module mod-combat-monitor. Enable it independently for each realm. Keep the exporter and archive paths private to that realm.

Create a local combat-dashboard.json in the Hub installation with an enabled flag set to true and directory set to the absolute host-visible exporter directory. The worldserver and Hub must see the same directory. The Hub service account needs read access to telemetry and permission to create control leases there. Use a single Hub writer per exporter. The feature is disabled when this configuration is absent. UI and API configuration for a deployment can be tested from the host's loopback address.

Set class_snapshot to the absolute path of an optional Bot Monitor snapshot to colour online characters. Optional local files under combat-dashboard-assets are spell-names.json (string spell ID to name), spell-icons.json (string spell ID to Hub icon name), and character-classes.json (string character GUID counter to numeric class). The existing Hub icon endpoint serves installed icons. Offline class and spell metadata are installation-specific and should not be included in release packages.

Capture archives are stored in combat-dashboard.sqlite3 in the Hub installation. Back it up with SQLite's backup API. This file and the optional metadata are local data. Review moves from standalone preview explicitly; do not share a mutable archive or watch directory between Hub instances.

Start a character, party or raid watch from the Dashboard. Pause display to keep the Hub recorder running without repainting the meters. Stop to replay the recording or use Save permanently to archive it. Captures can be partial if the producer drops a batch or if the Hub falls behind. Raid performance and completeness have not been benchmarked. Ability attribution uses packets visible to the watched player and can differ from totals reported by server hooks.
