# Azeroth Chronicles

Development branch for the first release. Use one isolated Hub installation per realm. No changes to core game tables. Keep it hidden until the matching module schema, permissions and staging tests are in place.

Set CHRONICLES_REALM to 2 or 3 for this Hub process only. The existing snapshot reader must have read access to the local azeroth_chronicles schema alongside its normal game reads. The board checks the configured realm, realm name and module installation before returning history. A heartbeat older than 75 seconds marks records as saved history. A recent heartbeat shows the last report, not a guarantee of coverage right now. The module console is authoritative for current status.

Browse /chronicles and enter a character name to see progress, award dates and separate Player and Assisted history. In-game tracking is managed by the addon and requires no Hub database writer. The board reports the latest realm coverage gap when available. The Hub read account requires SELECT on the module tables it queries.

The previous tracking endpoint and connection to the restricted tracking user are retired in this Hub. Keep the old tracking rows for the first import by each character's updated addon. The old server protocol remains available to older clients during the transition. Revoke the former Hub tracking writer and retire its launcher settings after rollout verification and the chosen rollback window. Award progress, recovery coverage and definition data use their existing storage.

## Fishing achievements with daily time windows

In **Manage achievements**, choose **Create achievement** and select **Fish caught in a time window**, or choose **Duplicate** beside a timed achievement such as **Fish Before Breakfast**. A duplicate starts with the source's title, description, goal, points and times. Rename it, update its description and change the times as needed. For **Fish after Dinner**, set the start to 19:00 and end to 22:00. Queue the change for the next worldserver startup.

The window uses server time. It includes the start and excludes the end. An end earlier than the start wraps past midnight. Start and end must differ. A copy with a different window is queued as a new achievement. Existing achievements keep their original windows, progress and awards. **Change requirement** adjusts the threshold on an existing achievement.

## Apply changes now on A2

Queue edits or category order changes, review Recent changes, then choose **Apply changes now**. This publishes the pending batch on A2. Check individual results for rejected requests. A stale selection needs a refresh. If a timeout occurs, check the history before resubmitting. Pending requests still apply at startup. A3 uses its own startup queue.

The matching A2 module uses a private chronicles-live folder beside the transaction monitoring file, mounted at /logs/chronicles-live in worldserver. The enabled marker opts in before startup. The Hub needs a fresh worldserver status and catalogue writer access. The module handles all definition changes.

## Catalogue ownership

Manage achievements on A2. A3 accepts changes only through A2 sync. Both Hub installations require the same private, randomly generated 32-byte or longer signing key (hex text) in chronicles-sync.key beside chronicles_sync.py, readable only by the Hub account. Keep it outside source control and release packages. Rotate both copies together. A3 rejects unsigned batches even when the caller has a valid dashboard session. Retain the A3 catalogue writer for incoming batches. Keep the existing A2 destination and A3 progress and revision checks.

The character board shows Player awards first. Within each group it follows the Manage category and display order, using ID times 100 for a zero position and ID to break ties. Assisted credit alone does not count as a Player award.

When creating or duplicating an achievement, choose Place before to save its position with the new definition. A2 applies both together.

Sync to A3 includes verified queued A2 reorders even before A2 restarts. Other pending changes, including new definitions, must first apply on A2. If earlier pending changes prevent verifying the order, apply the A2 queue and review again. All changed positions for existing achievements travel automatically, even with no boxes ticked. Select new achievements and other content separately. A3 applies queued requests on its next worldserver startup. Review again after startup to confirm the catalogues match.
