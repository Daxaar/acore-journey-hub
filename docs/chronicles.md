# Azeroth Chronicles

Development branch for the first release. Use one isolated Hub installation per realm. No changes to core game tables. Keep it hidden until the matching module schema, permissions and staging tests are in place.

Set CHRONICLES_REALM to 2 or 3 for this Hub process only. The existing snapshot reader must have read access to the local azeroth_chronicles schema alongside its normal game reads. The board checks the configured realm, realm name and module installation before returning history. A heartbeat older than 75 seconds marks records as saved history. A recent heartbeat shows the last report, not a guarantee of coverage right now. The module console is authoritative for current status.

Browse /chronicles and enter a character name. Choose Track or Stop Tracking on any available card. The same list follows that character in the in-game browser and tracker. Each completed card shows its original award time in UTC. Assisted boss records remain separate from Player totals.

Optional browser tracking uses the normal dashboard token and approved Hub hosts, including configured LAN addresses. It uses only the isolated tracking DB account and does not require Combat Dashboard administration. Install a MySQL CLI accessible to that Hub and provide CHRONICLES_PIN_DEFAULTS as an absolute path to a private mode 0600 MySQL client defaults file outside the checkout. Use a realm-local identity with only SELECT on azeroth_chronicles.installation and SELECT, INSERT, UPDATE on azeroth_chronicles.pin. Apply sql/003_tracking.sql and sql/004_recovery.sql to the module database before enabling this Hub. The Hub reader needs SELECT on coverage_gap. The board displays the most recent realm coverage gap, including its UTC range and number of missed events. Tracking writes check realm and revision again. Refresh after a conflicting change. An open board refreshes while visible, and the addon asks for the latest tracking revision every eight seconds.

To roll back, unset the two Chronicles variables, restart only the staged Hub and revoke the optional writer separately. Retain module records. There is no Hub migration of game databases or background polling service.

### Isolated Docker deployments

Set JOURNEY_HUB_CHRONICLES_REALM to the matching realm number and JOURNEY_HUB_CHRONICLES_PIN_DOCKER to an absolute path outside the installation. Store only the local chronicles_pins MySQL user's random 64-digit lowercase hexadecimal password there. Require a regular owner-only file owned by the Hub user. The restricted account connects through the container's local socket with the same limited grants above. The server uses its existing DB container and Docker context. The credential goes through stdin only. These settings take precedence over direct CLI options and survive managed Hub restarts.
