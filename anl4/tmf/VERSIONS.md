# TM Forum tier-1 pins and scope

Pinned 2026-12-11. Re-check against the TM Forum Open API table before
certification (open check D7).

| Area | API | Version | Base path |
| --- | --- | --- | --- |
| Resource inventory | TMF639 | v4.0.0 | `/tmf-api/resourceInventoryManagement/v4` |
| Resource catalog | TMF634 | v4.0.0 | `/tmf-api/resourceCatalogManagement/v4` |
| Geographic site | TMF675 | v4.0.0 | `/tmf-api/geographicSiteManagement/v4` |
| Geographic address | TMF673 | v4.0.0 | `/tmf-api/geographicAddressManagement/v4` |
| Alarm management | TMF642 | v4.0.0 | `/tmf-api/alarmManagement/v4` |
| Service problem | TMF656 | v4.0.0 | `/tmf-api/serviceProblemManagement/v4` |
| Resource order | TMF652 | v4.0.0 | `/tmf-api/resourceOrderManagement/v4` |
| Event hub | TMF688 | v4.0.0 | `/tmf-api/eventManagement/v4` |

Exposed behaviour:

- TMF630: `offset`, `limit`, `fields`, `filter` (`field=value`, `field!=value`,
  comma lists), `sort`, `X-Total-Count`, `Content-Range`.
- TMF639/642/656 are read-only over the managed inventory and the managed
  incident tracker. TMF656 accepts a `PATCH` for `status`, `reason`,
  `impactImportanceFactor`, `priority`, `description` and `note`.
- Payloads are checked against the published v4 Swagger documents by
  `python -m anl4.tmf.conformance` (see `deploy/` and the README). It reports
  operation gaps (the facade is read-only for resources except TMF652 orders)
  and any field the schema does not define.
- Writes use TMF652 orders. Tier 1 supports `add` and `delete` of a `GNodeB`
  with a `UeBlock`; other actions/resources return a failed order.
- TMF688 publishes `resourceOrderStateChange`,
  `resourceCreationNotification` and `resourceDeletionNotification` to
  registered callbacks.
- TMF634/673/675 are minimal read-only views over the same inventory.

Orders and event-hub registrations persist under
`.anl4-runtime/tmf/<stack>.json`. On startup an order that was still
`acknowledged` or `inProgress` is marked `failed` with a restart reason rather
than being replayed; idempotent order replay is tier-2 work.

**CTK:** not available in this offline environment. The conformance kit has not
been run; D7 remains open. Models are hand-written for the fields this project
exposes, not generated from the published OpenAPI documents.