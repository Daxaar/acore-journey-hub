# Maintaining this dashboard

- **AzerothCore databases, game-server files and game services are always off limits for changes.** The Hub may only issue read-only game queries. Hub backup/update/restore tools must operate solely on the Hub installation and its local databases, never export/restore game databases or modify/restart game servers.
- **API-first & OpenAPI (standing design rule).** Design every new Hub feature around clean, client-agnostic, resource-oriented HTTP/JSON endpoints first; treat the Hub web UI as the first of potentially many future clients. Keep static DBC-derived lookup files (such as `assets/profession-metadata.json`) owned and cached in memory by the server and served through API resources rather than exposing raw asset files to frontends. Document every new or updated API endpoint in `openapi_spec.py` (`GET /api/openapi.json`, rendered by the zero-CDN `/api/docs` explorer—note `static/api-docs.js` renders **Try it out** inputs for `in: "query"` parameters only) so tools such as Postman can import and test endpoints in isolation. See `docs/api.md`.

- **Incremental API migration.** When a feature touches existing Hub code, look for practical opportunities to move that behaviour behind reusable, client-independent API resources and make the UI consume them. Document and test changed contracts in OpenAPI. Preserve existing consumers and keep migration within the feature’s scope. A wholesale rewrite is unnecessary.
- **A2 Hub testing.** Develop in `/home/darren/repos/acore-journey-hub`. Deploy intended Hub changes directly to the active A2 installation at `/home/darren/journey-hub` (port `8765`) for testing. Back up affected installation files and restart the Hub if required. Verify the changed page and its API on A2. Use an isolated preview when the task calls for one.
- Treat any separate `character-hub-live` directory as read-only. Keep A3 on port `8766` separate from A2 testing.

- Before editing, make a timestamped backup under `backups/`, excluding other backups, build output,
  caches and private tool directories. Capture every running SQLite database with its online backup API,
  including `activity.sqlite3` and the independent `journal.sqlite3` (stories and screenshots).
- Preserve existing local groups, watch lists, notes, settings, history and network/client configuration.
- New installations must have no seeded characters, groups or watched bots. Keep the empty-state setup usable.
- After every code or UI change, run appropriate checks and `python3 package_release.py`. Verify the clean
  public package has been regenerated before reporting completion. Include new source files in the builder's
  explicit allowlist as necessary. Never add local state, generated game assets, logs or backups to that list.
- The public installation guide is `PUBLIC_README.md`; packaging copies it to the release README.md.
- Do not publish or push to GitHub unless explicitly requested. Creating local release artifacts is authorized.
- Keep Gear Planner immediately after Armory & Bags in page navigation, and always keep Settings last when adding tabs.
- Link displayed game records with known types and IDs to their Wowhead WotLK pages; preserve dashboard detail actions and use the shared wowheadLink helper for new UI.
- Quest names should open the dashboard quest log in All Quests world-search mode, with a separate ↗ Wowhead link; use questLinks for new quest references.
- Keep tooltip text plain; database and dashboard links belong on the underlying page, not inside tooltips.
