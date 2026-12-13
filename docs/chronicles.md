# Azeroth Chronicles

Development branch for the first release. Use one isolated Hub installation per realm. No changes to core game tables. Keep it hidden until the matching module schema, permissions and staging tests are in place.

Set CHRONICLES_REALM to 2 or 3 for this Hub process only. The existing snapshot reader must have read access to the local azeroth_chronicles schema alongside its normal game reads. The board checks the configured realm, realm name and module installation before returning history. A heartbeat older than 75 seconds marks records as saved history. A recent heartbeat shows the last report, not a guarantee of coverage right now. The module console is authoritative for current status.

Browse /chronicles and enter a character name. A single Player pin follows that character. By default use /chron pin followed by the number on the card in WoW, or /chron clear. Assisted boss records stay in history without affecting Player totals.

Optional browser pinning is for trusted local operators or an unlocked admin session. It uses the normal dashboard token plus the existing local or LAN administration check. Install a MySQL CLI accessible to that Hub and provide CHRONICLES_PIN_DEFAULTS as an absolute path to a private mode 0600 MySQL client defaults file outside the checkout. Use a separate, realm-local identity with only SELECT on azeroth_chronicles.installation and SELECT, INSERT, UPDATE on azeroth_chronicles.pin. Never reuse the game database account or grant access to characters or awards. Pin writes check realm and revision again. On conflict reopen the board. A connected addon requests the current pin every 30 seconds while synchronised.

To roll back, unset the two Chronicles variables, restart only the staged Hub and revoke the optional writer separately. Retain module records. There is no Hub migration of game databases or background polling service.

### Isolated Docker deployments

Set JOURNEY_HUB_CHRONICLES_REALM to the matching realm number and JOURNEY_HUB_CHRONICLES_PIN_DOCKER to an absolute path outside the installation. Store only the local chronicles_pins MySQL user's random 64-digit lowercase hexadecimal password there. Require a regular owner-only file owned by the Hub user. The restricted account connects through the container's local socket with the same limited grants above. The server uses its existing DB container and Docker context. The credential goes through stdin only. These settings take precedence over direct CLI options and survive managed Hub restarts.
