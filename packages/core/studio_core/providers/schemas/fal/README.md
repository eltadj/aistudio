# fal endpoint schemas

OpenAPI documents of the fal queue endpoints the studio calls, as fal published them on
2026-12-21 (voices: 2026-12-22, transcription, Seedance, GPT Image 2.6, and the
lip-sync and voice endpoints compared by ST-43: 2026-12-23, HeyGen Video 1: 2026-12-26; `https://fal.ai/api/openapi/queue/openapi.json?endpoint_id=<endpoint>`), one file
per endpoint (`/` replaced by `_`). Tests validate every request an adapter builds against the
input schema of its endpoint (ST-10). Refresh a file by hand when fal changes an endpoint, and
note the date in docs/decisions.md.
