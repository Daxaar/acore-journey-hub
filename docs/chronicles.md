# Azeroth Chronicles

Development branch for the first release. Use one isolated Hub installation per realm. No changes to core game tables. Keep it hidden until the matching module schema, permissions and staging tests are in place.

Set CHRONICLES_REALM to 2 or 3 for this Hub process only. The existing snapshot reader must have read access to the local azeroth_chronicles schema alongside its normal game reads. The board checks the configured realm, realm name and module installation before returning history. A heartbeat older than 75 seconds marks records as saved history. A recent heartbeat shows the last report, not a guarantee of coverage right now. The module console is authoritative for current status.

Browse /chronicles and enter a character name to see progress, award dates and separate Player and Assisted history. In-game tracking is managed by the addon and requires no Hub database writer. The board reports the latest realm coverage gap when available. The Hub read account requires SELECT on the module tables it queries.

The previous tracking endpoint and connection to the restricted tracking user are retired in this Hub. Keep the old tracking rows for the first import by each character's updated addon. The old server protocol remains available to older clients during the transition. Revoke the former Hub tracking writer and retire its launcher settings after rollout verification and the chosen rollback window. Award progress, recovery coverage and definition data use their existing storage.
