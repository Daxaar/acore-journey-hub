# Journey Hub API & OpenAPI Guide

AzerothCore Journey Hub follows an **API-first** architecture for new and updated capabilities:

- **Client-agnostic resources:** New endpoints model domain resources (e.g., `/api/professions/catalog`, `/api/professions/recipes`) rather than single-page blobs, so the Hub web UI, Postman, scripts, or future external clients can consume the same contract.
- **Server-owned data & caching:** Static DBC-derived lookup datasets (such as `assets/profession-metadata.json`) stay on the server, cached in memory by the backend and served through clean JSON APIs. Frontends never depend on raw asset files or internal storage layout.
- **Read-only game databases:** Game-database reads remain strictly read-only. Write endpoints keep existing session (`X-Dashboard-Token`) and host/origin boundaries.
- **Incremental OpenAPI coverage:** Every new or updated endpoint is documented in `openapi_spec.py` (`GET /api/openapi.json`) and tested with unit tests. Legacy endpoints are added opportunistically when touched.

## Live OpenAPI Specification & Browser Explorer

Every running Journey Hub instance serves:

- **`GET /api/openapi.json`** — Machine-readable **OpenAPI 3.0.3** JSON specification (dynamically populated with the current instance's host/port in `servers`).
- **`GET /api/docs`** — Zero-CDN interactive API explorer rendered directly from `/api/openapi.json`, with built-in **Try it out** requests and **Copy curl** support. Works completely offline under the Hub's strict `default-src 'self'` CSP.

## Testing in Postman

1. Start (or confirm access to) the target Journey Hub instance (for example A2 on `http://127.0.0.1:8765`, or its configured LAN host if enabled).
2. In Postman, open **Import** and paste the OpenAPI URL:
   ```text
   http://127.0.0.1:8765/api/openapi.json
   ```
   *(If importing from another machine on your LAN, replace `127.0.0.1` with an address listed in `network.json` `allowed_hosts`, because the Hub validates the HTTP `Host` header.)*
3. Postman creates a collection with pre-populated query parameters, descriptions, and response schemas.
4. Try isolated calls such as:
   - `GET /api/server-identity`
   - `GET /api/capabilities`
   - `GET /api/professions/catalog`
   - `GET /api/professions/recipes?skill=164` (all Blacksmithing recipes)
   - `GET /api/professions/recipes?skill=164&source=2` (Blacksmithing Vendor recipes in Chronicles)
   - `GET /api/professions/recipes?skill=165&quality=4` (Leatherworking recipes crafting Epic items)
   - `GET /api/professions/recipes?skill=164&q=murloc` (search by spell name, crafted item name, or spell ID)
   - `GET /api/professions/crafted-items?skill=202&q=sheep` (deduplicated craftable output items, incl. Enchanting vellum scrolls)
   - `GET /api/chronicles/groups` (all achievement series & sequential chains on this realm, optional `?category=boss`)
   - `GET /api/chronicles/instances` (all selectable Classic/TBC/WotLK dungeons and raids on this realm)
   - `GET /api/chronicles/instances?expansion=0&type=dungeon` (Classic dungeons only)
   - `GET /api/chronicles/instance-bosses?map_id=36&difficulty=0` (ordered Deadmines bosses with final-boss marker)

## Quick `curl` Smoke Checks

```bash
curl -sS 'http://127.0.0.1:8765/api/openapi.json' | head -c 400
curl -sS 'http://127.0.0.1:8765/api/professions/catalog'
curl -sS 'http://127.0.0.1:8765/api/professions/recipes?skill=164&source=2'
curl -sS 'http://127.0.0.1:8765/api/professions/crafted-items?skill=333&group=Enchanting%20Scrolls'
curl -sS 'http://127.0.0.1:8765/api/chronicles/groups?category=boss'
curl -sS 'http://127.0.0.1:8765/api/chronicles/instances?expansion=0&type=dungeon'
curl -sS 'http://127.0.0.1:8765/api/chronicles/instance-bosses?map_id=36&difficulty=0'
```

## Conventions for Adding New Endpoints

1. Prefer clean, plural resource paths under `/api/` and explicit query-parameter validation (reject unknown parameters with HTTP `400` and `{"error": "..."}`). Note: `static/api-docs.js` currently renders **Try it out** form inputs for `in: "query"` parameters only (not path parameters), so use query parameters unless extending the explorer.
2. Keep server-side caching inside the owning provider (e.g., `SkillsProvider`) and return flat, self-describing JSON objects.
3. Document the path, parameters, examples, status codes, and response schemas in `openapi_spec.py`.
4. Add unit tests covering happy paths, error cases, and OpenAPI schema parity (see `tests/test_openapi.py`).

## Quest discovery

Use `GET /api/quest-catalogue?q=Defias` for individual quests or
`GET /api/quest-chains?q=155&sort=longest` for chains containing a match.
Search checks titles and exact quest IDs. The optional class filter uses the
same class-specific mask as the Quest Log. Pages start at zero and contain
up to 30 results. A chain ID is the lowest member ID in this realm snapshot.

Pass `id` instead of list filters for detail, e.g. `/api/quest-chains?id=65`.
Each layer contains parallel steps. Unresolved cycles are listed separately.
Null starting levels are unavailable or scaling. Follow the source and target
IDs of each link. Suggested links, conditions and breadcrumbs carry evidence
but do not establish a required hand-in. Pass `hide_seasonal=1` on every request
to exclude seasonal quests and mixed chains, including links into them.

Add `name` for a saved group member or watched bot on this Hub. Other names
return 403. With a character, all progress filters and detail requests exclude
incompatible faction, race and class restrictions and unreachable follow-ups.
Use the same name for chain links and detail because the lowest visible ID can
change. Level, reputation and other temporary requirements may still apply.
Without a character, `faction=both` (default), `alliance` or `horde` includes
shared quests. A known character overrides this parameter. Responses include
the effective `faction` and nullable `quest_side` for quests and chain starts.
Repeat the same faction on detail requests.
Use `progress=all|not_started|in_progress|completed|incomplete`.
Incomplete includes known unstarted and partial progress. Missing history
returns unknown in All and `history_available=false` on both list and detail responses. A ready quest
remains in progress until hand-in. The chain's completed count excludes untaken
alternatives, which can coexist with a completed route. Character data is
read fresh per request and never stored in the shared catalogue.
