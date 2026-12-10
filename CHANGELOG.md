## v0.1.24 - Transactions roster (2026-12-10)

- Load transaction participants through indexed actor and counterparty lookups while retaining read-only database access.
- Filter the character picker by the selected group and preserve the historical-participants toggle.

## v0.1.22 - Shared realm Hub (2026-12-08)

- Detect optional server capabilities from local exporter configuration and readable ledger tables; retain a single set of navigation templates.
- Support optional realm-local market catalogue filtering, preserving the pilot intersection and last-good publication.
- Configure generated prices.csv file permissions independently of private archive/status data, with secure defaults.
- Retain separate per-realm storage and deployment configuration; no game schema changes.

## v0.1.21 - Quest Chain Visualisation and resilient combat recording (2026-12-08)

- Discover connected quest chains from realm-local AzerothCore quest relationships and availability conditions, with explicit AND/OR, breadcrumb, alternative and optional relationships.
- Inspect saved character/group progression, possible next quests and known blockers. Preserve existing World Search and quest details; unresolved runtime/Individual Progression restrictions remain explicitly unknown.
- Float, resize, pan, zoom or dock the chain view, and remember the preferred layout. Group Status and chain node tooltips wait 350 ms on hover.
- Combat Dashboard recorder owns the short server lease with browser-presence grace, configurable inactivity timeout and persisted stop reasons.

## v0.1.20 - Combat Dashboard LAN access (2026-12-04)

- Allow read-only Combat Dashboard data on configured LAN hosts and protect monitoring and capture-management writes with the existing Guild Tax management key and Hub session token.
- Remember LAN access for seven days with a revocable, browser-specific HttpOnly cookie; Lock revokes the server-side session. Localhost administration is unchanged.
- Move the management key and access controls into the Dashboard heading and document fresh-install key setup.
- The public package includes no management keys, private settings or remembered sessions.

## v0.1.19 - Combat Dashboard (2026-11-30)

- Monitor a character, party or raid with configurable meters, threat, health and sampled casts.
- Record in the background, then replay, rename, merge and archive captures.
- Filter replays by target or detected dungeon boss encounter. Partial recordings retain their gaps.

## v0.1.18 - Auction House market integration (2026-11-25)

- Browse the Forever Auction House and open Market Preview from the navigation.
- See feed freshness, price coverage, sales activity, and import trends, and download archived Forever snapshots.
- Publish eligible Forever prices with an Anniversary fallback and keep archived prices available during outages.

## v0.1.17 - Gear Planner upgrades (2026-11-25)

- Show equipped items alongside suggested upgrades.
- Filter for upgrades a character can equip immediately.
- Include dungeon boss loot with a dungeon source filter and level checks.

## v0.1.16 - Guild Tax and Live World filters (2026-11-22)

- View guild contribution totals, character breakdowns and transfer diagnostics.
- Manage guild tax rates individually or in bulk with a separate admin key. Run the in-game config reload after saving.
- Filter Live World by guild and faction. Filters apply on dropdown change, Enter or leaving an input.
- Reduce the map hover label size and hide the zone outline on pointer focus.

## v0.1.15 — Live World maps (2026-11-21)

- Browse continent and zone maps with live, class-coloured character dots and zoomable clusters.
- Optionally display fully explored map tiles from a configured local Wrath client. Use a schematic when artwork is unavailable. Client textures are excluded from releases.
- Pan by dragging, zoom with Ctrl+wheel, and right-click a zone to return to its continent.
- See zone population and recommended levels where available. Open a character’s Armory from the map.
- Sort zone and character tables and track observed XP gains and XP/hour using existing snapshots.
- Warm common maps in the background using a bounded Hub cache.

## v0.1.14 — Live World (2026-11-20)

- Selecting a Live World character now opens the existing Armory model/equipment inspector below the table; position refreshes preserve the inspector.

- Optional Bot Monitor integration: zone population, live character coordinates, class colours, XP, movement/combat state and active quest-log drill-down.
- Runtime capture/interval controls, stale-data handling and per-snapshot overhead metrics; private shared-file transport, no game SQL or new network service.

# Changelog

## 0.1.13 — 2026-11-20

Added a read-only Wrath-style mailbox viewer and sent-mail postage observations. Transactions gains editable dungeon/zone dropdowns and server-side sorting across all pages and exports. Mail attachments align in columns, and the unused Professions Create button is removed. Requires transaction-journal mail migration 003 for the new transaction fields.

## 0.1.12 — 2026-11-19

Added Transactions with opt-in character monitoring, recorded counterparties, loot and money sources, vendor and Auction House observations, item tooltips/icons, filtered totals, complete JSON export and confirmed character-history removal through the companion module.

## 0.1.11 — 2026-11-18

Switch between grouped Auction House prices and Wrath listings with individual stacks, bids, buyouts, sellers and time remaining. The Wrath view can use a locally supplied client font.

## 0.1.10 — 2026-11-16

Save named combat windows or copy them into separate logs, exclude participants from saved reports, and browse complete breakdowns with class colours and an inline ability filter. What’s Training recognises saved Dual Wield skill and defaults to All unlearned.

## 0.1.9 — 2026-11-15

Compact guild bank slots, selected-group bag search, and configurable combat sessions. Combat Log also supports direct client-folder import, readable dates and a plain-English timeline.

## 0.1.8 — 2026-11-13

Added Combat Log for original Wrath logs, with saved imports, rename and delete, time windows, group and character metrics, interactive charts and Deadmines boss filtering.

## 0.1.7 — 2026-11-12

Character roster cards show saved XP and progress toward the next level using the realm’s XP threshold. The bar appears above the quest and rested XP row and is omitted at max level or when XP data is unavailable.

## 0.1.6 — 2026-10-31

Added automated Hub-only update, full file/SQLite backups, restore and failure rollback through update.py. Updates preserve settings and local data, restart only this Hub and never modify AzerothCore databases or game servers. Deployment ZIPs now contain the acore-journey-hub folder; existing installed folders retain their names. Playerbot Watch notes support one optional image with full-size viewing.

## 0.1.5 — 2026-10-31

Renamed the product and repository to AzerothCore Journey Hub. Updated page branding, code namespaces, documentation, release names and screenshots. New environment settings use JOURNEY_HUB_; existing CHARACTER_HUB_ and LEMMINGS_ variables remain compatible. Local installation folders, saved configuration and data stay unchanged.

## 0.1.4 — 2026-10-31

Groups support ten characters across roster-backed pages, deletion asks for confirmation, and rested XP uses item-style tooltips. Setup now guides Docker and native-server users through a saved private connection file; direct MySQL metadata reads local server DBCs without Docker. Installation has one canonical release-first guide, with current feature usage in separate FEATURES.md. Existing container configuration and environment overrides remain supported.

## 0.1.3 — 2026-10-31

Added an optional Wrath of the Lich King theme with original frozen-citadel artwork, icy blue accents, steel panels and matching navigation states. Quest objective, quest-starting and provided-item links now use shared item tooltips while preserving Wowhead navigation. Existing themes and preferences are preserved. The clean deployment archive includes deploy.py, setup.sh, start.sh and the isolated preview.py script.

## 0.1.2 — 2026-10-30

Added orange profession-rank training indicators and character badges, using server skill and character-level requirements through Grand Master. Character training tooltips now match item tooltip styling and support keyboard focus. Added an isolated preview script with port-conflict detection and source verification, plus agent instructions requiring a preview link and treating the live installation as read-only.

## 0.1.1 — 2026-10-30

Decorative navigation tabs with consistent positions across pages; dedicated Inventory for carried bags, personal bank and guild bank; Auction House naming and shared content width. Includes What’s Training and shared server-backed item tooltips. Removed the retired Crafting Rebalance feature.

- Added decorative page tabs and a separate Inventory page for bags and banks. Removed the retired Crafting Rebalance catalogue and review feature; normal profession recipes remain available.

## 0.1.0 — 2026-10-29

First generic Journey Hub preview release. Retains existing dashboard features, removes guild-specific startup branding and roster discovery, adds portable configuration and versioned release archives. Existing installations remain separate and unchanged.

Shared server-backed item tooltips now cover equipment, bags/banks, quests, professions, auctions, crafting and gear planning. Recipe cast/tool/reagent context, spell and glyph effects, requirements, gems/sockets, set descriptions and saved-instance details are displayed where resolvable. Added conservative spell-text parsing, bounded cached lookups and browser/API regressions.

Added What’s Training: class-trainer progression, rank/known-state handling, exact-level/range and name filters, ability tooltips and shared group navigation. Class/race, skill and prerequisite checks use saved server data; client-dependent values are labelled. Includes synthetic browser and read-only API regressions.

### Crafted bag market fallback (0.1.23)
Optional `crafted_bags` worker policy: `metadata` points to the realm-local profession-metadata.json, `cooldowns` optionally points to a JSON object mapping spell ID to recovery milliseconds, `bot_ids` lists the established AH seller IDs for non-bag input estimates. Disabled by default. Existing reliable feeds remain primary, with a material-cost floor. Valuation uses actual vendor offers, independent feed prices, recursive recipe cost and median established bot non-bag listings as bounded fallback; no player asks or calculated bag prices are fed back into the model. Recipe availability uses trainers, vendor reputation/stock and positive independent direct creature loot chance; unknown grouped/reference/conditional paths are not assigned made-up probabilities. Recipe multiplier bounded, 15% crafting margin, cooldown premium capped 35%, maximum fallback 1,000g. Missing evidence leaves normal pricing. Realm catalogue limits output IDs. Status records copper values and individual modifiers, visible on Market Preview search. Existing auctions expire naturally; the same override affects bot buying and selling. Remove `crafted_bags` from policy to revert after the next successful generation.
