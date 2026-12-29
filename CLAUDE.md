# AI Animation Studio — instructions for coding agents

## Current priority
The creator lifted the suspension on 2026-12-22: the roadmap runs to M9 without a stop at the
milestones (docs/plan.md section 20: L2, M4, M5, M8, M6, M7, M9), and stops when a complete episode
can be made from an empty studio through the interface. Interrupt the creator only for credentials,
a budget approval or a critical decision. Live deployment state: docs/deployment-status.md.
The creator's feedback of 2026-12-21 and its causes: docs/audit/2026-12-21-retour-createur.md (tickets ST-10 to
ST-23, by priority). fal endpoint schemas (contract of the adapters): packages/core/studio_core/providers/schemas/fal.

## What this is
An AI-native animation studio with two connected workspaces: a Creative Lab for free
experimentation (drafts only) and a Production Studio for episodes, sharing one World Engine.
Canon is an event-sourced ledger; episodes are compiled from canon into generation requests;
generators are swappable back ends; QC checks every take.
Full spec: docs/plan.md. Read sections 2, 3, 9 before changing domain code, and section 17
before any UI work. Milestone order: docs/plan.md section 20 (revision 2, ADR 0004).

## Commands
- Setup: `uv sync && pnpm install && docker compose -f infra/docker-compose.yml up -d`
- Check local services: `uv run python scripts/check_env.py`
- Migrate: `uv run alembic upgrade head`
- Demo universe: `uv run python scripts/seed_demo_universe.py` (idempotent; data in config/demo)
- GPU embeddings: `modal deploy infra/modal/embed.py`, then `uv run python scripts/smoke_embed.py a.png b.png` (paid; never in tests)
- Provider smoke: `uv run python scripts/smoke_muse_video.py` (also `smoke_muse_image.py`, `smoke_voice.py`); paid, by hand, through BudgetGuard; `--dry-run` shows the exact request and estimate without sending
- Vertical slice smoke: `uv run python scripts/smoke_vertical_slice.py --dry-run` prices the whole journey (concepts, sheet, identity, Claude judge, 6 s video); without `--dry-run` it asks once and writes `docs/smoke/<date>-vertical-slice.html`; `--fake` runs it on fakes (what `tests/integration/test_smoke_vertical_slice.py` does)
- Ways of making somebody speak (ST-43, ADR 0022): `uv run python scripts/compare_dialogue.py --dry-run` prices the four trials of
  `config/evals/dialogue.yaml`; `--shot close --image a.png` pays (by hand, after an agreed budget), `--fake` makes the page for free
- Continuity exam (ST-49, ADR 0023): `uv run python scripts/eval_continuity.py --dry-run` prices the labelled films of
  `config/evals/continuity.yaml`; without it, paid, by hand; `--exam FILE` for a real film described outside the repository
- API: `uv run uvicorn services.api.main:app --reload`
- Worker: `uv run python -m services.worker.main` (LabGenerationWorkflow on `TEMPORAL_TASK_QUEUE`; the API only starts workflows by name)
- Web: `pnpm --filter web dev`
- Golden episode: `uv run python scripts/run_golden_episode.py [--out DIR]` (an idea to its files through the API and a real
  worker, fakes only, the network refused; marker `golden`, so out of `pytest -q`; its own CI step)
- Tests: `uv run pytest -q` ; `pnpm --filter web test` ; `pnpm --filter web e2e` ; `uv run python scripts/run_golden_episode.py`
- Production rehearsal (ST-05): `pnpm --filter web e2e:prod` compiles the console and plays the creator's first evening
  (`e2e/production`) against `scripts/e2e_prod.py`: API and worker in `STUDIO_ENV=prod`, real Claude and fal adapters on
  recorded HTTP answers (`scripts/recorded_providers.py`, and `recorded_networks.py` for Buffer and Zernio; a new endpoint needs its
  answer there), then makes a place and a whole episode down to its downloaded files and to five played accounts. It starts from an empty
  `studio_e2e_prod` database: restart that script between two runs
- Visual regression: `pnpm --filter web e2e:visual:docker` ; after a deliberate UI change, `pnpm --filter web e2e:update-screenshots`. Both run in the Playwright Docker image, as CI does (text renders differently on each machine). Component gallery at `/dev/ui`, 404 when `STUDIO_ENV=prod`
- Types: `uv run python scripts/export_schemas.py` after any change in studio_core/ir
- API client: `pnpm gen:api` after any change in an API route or DTO
- Live updates without a provider: `POST /api/v1/dev/fake-jobs` plays a fake generation on the SSE stream
  (`/dev/*` routes are 404 when `STUDIO_ENV=prod`)
- Lint: `uv run ruff check . && uv run ruff format --check . && uv run mypy packages/core services` ; `pnpm lint`
- Deploy (docs/deploy.md): Vercel for `apps/web` (root directory, `vercel.json`), Fly.io for the API and the
  worker (`fly.toml` at the root, image `infra/deploy/Dockerfile`, release command `alembic upgrade head`),
  Neon (direct connection), R2 (`infra/deploy/r2-cors.json`), Temporal Cloud. Before a first real test:
  `python scripts/preflight.py` (no paid call; `--env-file` from a laptop)

The milestone test is `e2e/vertical-slice.spec.ts` (description → canon → 6 s video, every paid step priced first, budget equal to the ledger through `GET /dev/cost-ledger`); it attaches `contact-sheet.png`, uploaded by CI.
`pnpm --filter web e2e` starts the API itself (`scripts/e2e_api.py`) on a seeded `studio_e2e` database
of the compose Postgres; set `E2E_DATABASE_URL` to use another one. It also runs the Lab worker in the
same process (queue `studio-e2e`, fake back ends) on the compose Temporal and stores media in the
compose MinIO (FFmpeg needed); Mira gets three approved test images there. Claude actions answer
from the FakeLLM in `e2e_llm()` of that script (add a purpose there for a new action), and capsule
checks embed with `FingerprintEmbedder` (identity = the fake's first `identity` reference). The database is not
wiped between runs: drop `studio_e2e` to start clean.
Integration tests (`tests/integration`) start Postgres+pgvector with testcontainers; set
`TEST_DATABASE_URL` to reuse an existing database instead (it is wiped by the tests).
Storage tests start MinIO the same way; set `TEST_S3_ENDPOINT_URL` (and `TEST_S3_ACCESS_KEY_ID`,
`TEST_S3_SECRET_ACCESS_KEY`) to use a running server instead (each session uses its own bucket).
Workflow tests (`tests/workflows`) run Temporal workflows with fake back ends; set
`TEST_TEMPORAL_ADDRESS=localhost:7233` to use the compose dev server (CI does), else a local
test server is downloaded. Workflow and activity timeouts and retries: `config/workflows.yaml`.

## Hard rules
1. Never call a paid provider in tests. Use Fake* backends, FakeLLM and cassettes.
2. Every paid call goes through BudgetGuard. No direct adapter calls from workflows.
3. Nothing writes canon except ChangeSetService.apply() and the publication merge
   (BranchService.publish()). Agents only propose.
4. IR models are frozen, extra="forbid". Schema change = ADR + migration + regenerated TS types, same PR.
5. Temporal workflow code is deterministic: no I/O, no datetime.now(), no random, no LLM calls.
   All of that lives in activities.
6. Copy every provider output to our object store immediately (Meta deletes after 30 days).
7. Store the exact provider request and its sha256 before submitting
   (generations.request and generations.request_hash; a take reads them through its
   generation).
8. Thresholds, budgets, model names: config files or settings, never literals in code.
9. One ticket per commit (see docs/decisions.md for the branch policy); commit messages start with the ticket ID.
10. If something is ambiguous, pick the simplest option consistent with docs/plan.md,
    write one line in docs/decisions.md, continue.
11. Experimentation never writes canon. Lab objects are drafts; only ChangeSetService.apply()
    and BranchService.publish() move an entity to approved/canonical. Anchors and canon entry
    are human decisions in every mode (Director, Copilot, Autopilot).
12. The UI is part of the product: every main user action must be doable from the UI (no
    script, SQL or manual API call). A paid action shows its estimate before launch.

## Conventions
- Python 3.12, async everywhere in I/O code, type hints required, ruff + mypy strict in core.
- Identifiers in English. Human-readable IDs like ep14.sh04 alongside UUIDs.
- Canon reads (projections, lint, agent tools, production planner) skip entities whose
  `lifecycle` is in `models.NOT_IN_CANON` (draft, candidate); a provider job is a `generations`
  row, a take only points at one. Drafts are edited through `studio_core/lab`
  (`EntityDraftService`); the ledger moves an entity's lifecycle with the change set that
  creates it (candidate on proposal, back to draft on reject, approved/canonical on apply).
- Lab references come from `studio_core/lab/references.py` (`POST /references/plan`, settings in
  `config/lab_presets.yaml`); the server recomputes every reference's `scope`, and the provider
  text is rendered from the `PromptDoc` (`render_prompt`), which is stored as written. A canonical
  entity offers only the items of its capsule version in force (`studio_core/lab/manifests.py`).
  Video tests decode the bytes in the page (`e2e/media.ts`, `videoFrame`): storage is another origin.
- LLM calls go through `studio_core/agents/structured.run_structured` (BudgetGuard reservation per
  attempt, invalid answers sent back, then `agent_output_invalid`); prices and limits in
  `config/llm.yaml`, models in `AGENT_MODELS`. Tests inject FakeLLM (`create_app(assist_llm=...)`);
  the Claude client is never built when `STUDIO_ENV=test`. The API compiles the schema of an answer and refuses the large
  ones (ST-32): beyond `schemas` of `config/llm.yaml`, `providers/answer_schema.py` writes it in the instructions and the
  answer is checked here; price a call with `estimate_call(call, config, schema)`. `max_tokens` covers thinking too: never
  under 4000. What the canon check cannot read is a low finding, never a lost script (ST-33).
- Claude's panel: `studio_core/lab/chat.py` (`ChatService`: one structured answer per turn, purpose
  `chat.lab`, prompt `agents/prompts/chat/lab.md`, settings in `config/llm.yaml` `chat`), routes in
  `services/api/routers/chat.py` (`POST /chat` as SSE, history, card launch). A generation card is
  planned with `studio_core/lab/planning.py` (`plan_prompt`, shared with `/references/plan`) and
  only a person's « Lancer » starts it. In e2e, `e2e_llm()` answers `chat.lab` (compare, N variantes, and
  `contextual` when an image is attached). Claude's context is what is on screen until something is picked
  (ST-22): a screen declares it with `useScreenContext(items)` (`components/selection-provider.tsx`; null
  leaves it to another part of the screen), read through `contextItems` (`lib/selection.ts`); suggestion chips
  are `lib/copilot.ts`. « Change … » modifies the image shown (`GenerationAnswer.edits_image`, operator
  `edit`); a result keeps the frame of the image it starts from (`framed_like` in `providers/params.py`,
  `framedLike` in `lib/animate.ts`). A card asked in the library opens its own exploration at launch.
  A live notice refreshes queries through `gathered` and `refetchChanged` (`lib/stream.ts`: the notices of half a
  second together, a read under way never cancelled), never `invalidateQueries` alone.
- Prices: `config/pricing.yaml` (per back end, dated rates, promotions, token models with an `estimate`
  block), read by `providers/pricing.py` (`PriceBook`); never a cost field in `capabilities.yaml` for a
  real back end. A settlement carries its `basis` (estimate, provider, fake); a past error is fixed by a
  signed `adjustment` row (`BudgetGuard.adjust`, basis repricing or reconciliation, a note required),
  never by editing the ledger (ADR 0006). Reports, repricing and fal reconciliation: `studio_core/costs`,
  routes `services/api/routers/costs.py`, page `/costs`. The report (M7-05) sums every row of the ledger, Claude's
  included, by the row's own day in the budget's time zone: whatever it is grouped by, its lines add up to the ledger;
  what belongs to no object is a line of its own, what belongs to no universe is `unassigned`. A priced service that is
  not a model to pick gets its screen name from `label` in `config/pricing.yaml`. Chart: `costs/day-chart.tsx`.
- Video models: the first video entry of `config/capabilities.yaml` films the episodes (Muse Video 2). Seedance 2.5
  (`providers/seedance.py`, ADR 0017) is the second engine: it bills the seconds sent with those made
  (`with_video_usd`, `billed_seconds`, ledger unit `video_seconds`). HeyGen Video 1 (`providers/heygen.py`, ADR 0024) is
  the third: new videos only, a price that follows the request (`video` rates, `PriceBook.quote_video`), our words sent as
  written (`enhancement`). A clip of one model goes to another cut to its frame (`input_gap`, `cut_to` in `lab/resolve.py`,
  `media/framing.py`, which the montage uses too). Every video adapter passes
  `tests/unit/test_video_contract.py`: a new one adds its `Wire` there.
- Image models: the first image entry of `config/capabilities.yaml` is the default (Nano Banana 3 on
  fal, `providers/fal_nano_banana.py`, framed by `ratio`/`resolution`/`thinking`, priced per token,
  settled at the `usage.cost` fal returns; ADR 0007). `label` names a model in the UI.
  GPT Image 2.6 (`providers/fal_gpt_image.py`, two entries, Flare and Sunburst; ADR 0021) adds `quality`, which makes
  the price (`output_size_tokens` in `config/pricing.yaml`); fal does not say what a call cost, the estimate is settled.
- Which model draws (ST-35, ADR 0021): one choice for the whole studio, changed by a person at any time
  (`lab/image_model.py` over `lab/model_choice.py`, `studio_settings` key `image_model`, `GET`/`PUT /image-model`), and each
  model keeps its own settings (`MANNER`: quality, resolution, thinking). Whatever makes images reads it, never the first of the catalogue:
  `ImageModels.of()`/`current()` on the server, `useImageModel(models, operator)` (`lib/studio-model-queries.ts`) and
  `ImageModelButton` beside the launch (`components/lab/studio-model.tsx`) on screen. An image keeps its model: a
  storyboard image is current for any model (`Still.keys`). A card of Claude has its own control, for that card alone.
  A test that changes the choice goes in the `studio-wide` project of `playwright.config.ts` and puts it back
  (`picker(media)` in `e2e/studio-model.ts`).
- Which model films, by a person (ST-51, ADR 0024): the same choice for videos (`lab/video_model.py`, key `video_model`,
  `GET`/`PUT /video-model`; `useVideoModel`, `VideoModelButton`), which may also be left to the studio (`backend_id: null`,
  « Au choix du studio »: the first of the catalogue in the Lab, the router's in an episode). A clip filmed keeps its model
  and its settings (`generation_units.manner`, `CompiledUnit.by`); made again, it takes the model in force
  (`EpisodeCompiler.renewed`, `next` of `ClipOut`, `remadeBy` in `lib/episode.ts`). A model that cannot change a video leaves
  that to the first that can (`unable` in `useStudioModel`, `EpisodeCompiler.editor`), and the screen says so.
- Capsules: `studio_core/lab/capsule_build.py` (`CapsuleBuilder`: checklist from `config/capsules.yaml`,
  identity against the anchors, manifest; `PromotionService`). The embedder is injected
  (`create_app(embedder=...)`, Modal only outside tests) and paid through BudgetGuard. Only a human
  approves, retires or marks an anchor: an agent token carries the `act` claim (`ActorDep`) and gets 403.
- Canon entry: `studio_core/lab/canon_entry.py` (`CanonEntryService`) builds the change set
  (`EntityCreated` on the draft's UUID, surface attributes, `CapsuleVersionPublished` of the manifest)
  and proposes it with `hold=True`, so even a human's proposal waits for an explicit approval.
  Later versions (L2-05): `lab/versions.py` (`CapsuleVersions`: published versions, what the approved references
  would change, propose, restore as a draft), tab « Versions » (`library/versions.tsx`). A published version never
  changes, whatever becomes of its items; `HumanDep` guards every decision an agent may not take. Where a media comes
  from and what came of it: `lab/lineage.py`, `lab/lineage-graph.tsx`.
  Agents read canon through `studio_core/agents/tools.py` (`get_entity_state`, docs/plan.md 14).
  User notices: `toast()` from `apps/web/lib/toast.ts`.
- Compiler (M4): pure passes in `studio_core/compiler` (`lowering.py`, `contracts.py`, `units.py`, `references.py`
  rules-1, `dialects`, `emit.py`), settings in `config/production.yaml`; `production/compile.py` (`EpisodeCompiler`)
  runs them on the database at any time: it keeps a unit's row, takes and `reference_overrides`, and calls no
  provider. What the canon says is read at the shot's `story_pos` on the episode's branch (`Projector.worlds`).
  Build graph: `buildgraph` (`cache_key` of what the provider receives; nothing is ever marked dirty, another
  input is another key; `BuildGraph.lookup`, `invalidate`). Agents of an episode: `agents/production.py`. Production
  DTOs: `services/api/production_schemas.py`, clip routes `routers/units.py`.
- What a clip opens on (ST-37, ST-43, ADR 0022): one shot, one clip (`units.max_shots`). `rules-3` of `compiler/references.py` sends its
  validated key image alone, with the voice of whoever speaks (`_on_key_images`; without a voice of their own, their line of the storyboard)
  and what a person added since the drawing (`drawn_from`); a silent one takes the first-frame route (`only_frames` in `providers/base.py`).
  Never add a character sheet or a plate there. The Lab does the same (`lab/opening.py`, `ReferencePlanOut.opening`): the one
  image placed for a new video is its first frame and goes alone, unless a person says otherwise (`first_frame`, `bring_references`; words and
  switch in `lib/opening.ts` and `lab/reference-tray.tsx`); in a video `keyframe` means first frame, `style` an inspiration.
  A video made from references takes somebody drawn in a set first (ST-41: sheet `in_set`, `in_set_sheets`, `in_set()` and `in_their_set()` in
  `lab/references.py`, for both planners; never for an image).
  What every new video asks for (one hand, one light, a sharp set; ST-39) is worded once, in `references` of `config/lab_presets.yaml`. A clip already launched keeps `rules-1` or `rules-2` and its shots until it is filmed again
  (`compile_unit(renew=True)`, `EpisodeCompiler.renewed`, `ClipOut.next`, screen `production/next-take.tsx`); storyboard images stay in
  `rules-1`. The optional last image is not built: its trial (four, `config/evals/dialogue.yaml`) needs the creator's budget first.
- Continuity (ST-44 to ST-49, ADR 0023): what stays the same from shot to shot is written once, before any drawing: `ContinuitySheet`
  (`ir/continuity.py`: looks, rooms, one line per shot), by `agents/continuity.py` (`production.write_continuity`), refused by the pure pass
  `compiler/continuity.py` when it has a hole, kept in `episodes.build` (`BuildState.continuity`; an episode without one works as before).
  `production/continuity.py` (`ContinuityService`) writes, edits and answers its notes; a `ContinuityNote` that `stops()` holds the episode
  until a person mends it or says « C’est voulu ». Each prompt gets its line of the sheet (`compiler/sheet_words.py`), and a key image is drawn
  after the ones it must agree with (`compiler/companions.py`, pure; `Storyboards.in_turn` makes it wait, then attaches them): they are in the
  price and not in its key, and a shot never waits for a later one. Once drawn, all the images are compared together (ST-46: step
  `board_check`, `ContinuityService.compare`, pure pass `compiler/comparing.py`, prompt `production/board_check.md`): a `Reading` keeps what
  each shot showed, so only a new image or a new neighbour is looked at again; a note with `redo` names the image to draw again
  (`mend` on `POST …/steps/storyboard` sends each its own `fix`), and gate `animatic` refuses while one that `stops()` is unanswered.
  The finished film is watched as a whole (ST-48: step `film_check`, `production/film.py` `FilmCheck`, `lower_film`, prompt `production/film_check.md`,
  settings `continuity.film` of `config/production.yaml`): frames of the kept clips at their time in the film, the words heard, the silences measured;
  gate `final` refuses while a note that `stops()` is unanswered (`film_notes`); rhythm and sound never stop anybody (`TASTE`). Its price is in the clips'
  (`check_usd`); an episode without a sheet is watched only when a person asks, and so is a published one (`WATCHABLE`), which it never changes. Screen `production/film-check.tsx`. In e2e « du mauvais côté » fails once.
  How well the four eyes see (sheet, board, clips, film) is measured by `perception/continuity_set.py` and `scripts/eval_continuity.py`:
  drawings by `scripts/draw_continuity_set.cjs`, a new kind of mistake gets its film there.
  Images go to Claude through `production/looking.py`. Screen `production/continuity-sheet.tsx`, `continuity-notes.tsx`, words `lib/continuity.ts`.
- Orchestration (M5, ADR 0014): `EpisodeBuildWorkflow` and `GenerateUnitWorkflow` (`services/worker/workflows`) hold no
  state: they read the database and end when only a person can go on; a decision commits, then wakes them
  (`services/api/studio.py`: `wake`, `nudge`). `production/situation.py` says what an episode does or waits for,
  `steps.py` (`StepService`: plan, price, start) and `gates.py` are the only ways forward, `episodes.py` the decisions,
  `takes.py` the take states. A clip is launched with its key (`launched_key`), a take is kept by a person. Tests drive
  both without Temporal with `tests/conductor.py`.
- Showrunner (M5-04, M5-06): `agents/showrunner.py` asks the canon through `look_ups` in a structured answer
  (`production.write_story`; `production.talk` in the panel, which may also answer `redo`), context from
  `agents/context_pack.py`; `production/script.py` (`ScriptService`: record, lint, change set on the episode's branch,
  applied by gate 1). Beside an episode Claude's panel is `production/chat.py` (`EpisodeChat`; cards `script`, `conflict`,
  `redo`, decided by a person through `POST /chat/messages/{id}/cards/{n}/decision`; never hold a session while Claude
  thinks), screen `components/claude/episode-cards.tsx`, `lib/story-diff.ts`. Its fake is `scripts/fake_showrunner.py`.
- Episode screens (M5-08): `components/production`, words and the one next action in `lib/episode.ts` (`episodeNext`),
  data in `lib/episode-queries.ts`; tabs in `?tab=`, one `EpisodeBar`. A link to an episode is `episodeHref`.
- Quality and repairs (M6, ADR 0016): once a take is stored, `production/quality.py` (`QualityControl`) reads it with the pure
  modules of `perception` (`cuts.py`, `identity.py`, `dialogue.py`, `judge.py`: one question per predicate, « yes » is right)
  and `verdict.py` turns the answers into `qc_checks`, `defects` and `take_confidence` (None: nobody could look, a person
  decides); settings `config/qc.yaml`. The GPU tracker (`perception/tracking.py`, `infra/modal/track.py`) is optional.
  `production/repairs.py` (`Repairs.options`, `launch`) makes a child take, never touches its parent; a part filmed again
  is put back by `recipe.py`; `repair_plan.py` advises the cheapest way that has a chance. Routes `routers/takes.py`,
  words `lib/quality.ts`, screen `production/clip-card.tsx`, `take-verdict.tsx`, `repair-take.tsx`. How good Claude's eyes
  are: `scripts/eval_judge.py` (paid, by hand, `--dry-run`) on the labelled drawings of `config/evals/judge.yaml`.
  `COMPOSITE_LOOK` (ST-40): somebody looks pasted on their set; only making
  the clip again cures it. Two images a second are looked at (`judge_per_s`), Claude writes a line per image (`watched`) before it answers,
  and with a continuity sheet each thing its line says is a question (ST-47: `CONTINUITY_BREAK`; clothes, shoes and jewellery stay
  `OUTFIT_MISMATCH`), as is each neighbour (`EpisodeCompiler.surroundings`, `compiler/companions.beside`: the last image of the kept clip
  before, the key image after). In e2e a shot described with « ses deux mains » fails once, then its repair is right (`third_hand` in `fake_showrunner.py`).
- Notes on a take (M7-02): `production/notes.py` (`TakeNotes`): what a person says is wrong at a moment, in a zone or in the voice, is
  a defect of origin `human` (and a `reviews` row, verdict `fix`), repaired like the studio's; only a person says whether that repair
  is right, `wontfix` is « ce n’est pas un défaut » and no longer counts. Screen `production/note-panel.tsx`, which the viewer opens in
  place of the zone tool when `MediaItem.take` is set; the viewer opens on a comparison, a zone or a moment with `ViewerStart`.
  One stream carries the notices of every universe (`STREAM_URL`); the drawer and the toasts keep to the one on screen (`isHere`).
- A shot and its takes (M7-03, S15): `/e/{episode}/shot/{shot}` (`production/shot-screen.tsx`, `shotHref`, the take picked in
  `?take=`): each take on its own time (`take-timeline.tsx`: shots, defects, likeness; words and geometry in `lib/reading.ts`), fed by
  `production/readings.py` (`GET /takes/{id}/reading`). « Adopter une vidéo du Lab » (`production/adoption.py`, `adopt-video.tsx`)
  makes a take of a Lab generation: nothing is filmed, it is checked like the others and keeps its story (`TakeOut.adopted_from`).
  How a generation was made (prompt, request, hash) is `components/lab/origin.tsx`, everywhere. Lines of a chart use `series-1` to
  `series-4` in that order, always named, with their table.
- « À valider » (M7-01, S16): one queue read from the database, never stored: `studio_core/review.py` (`ReviewQueue`, kinds
  in the order they are asked), route `routers/review.py` (`GET /review-queue`, `/counts` for the rail and the home). Decisions
  keep their own routes. Screen `components/review`: one panel per kind over the same `Decision` bar (keys, reasons, the
  confirmation of what costs or cannot be undone); words, reasons and keys in `lib/review.ts`. A panel calls `onDone(said)` from
  `mutateAsync().then`, since a decided item leaves the screen. Every mutation reads the queue again (`Providers`). A new kind
  of decision goes there, with its `ReviewItemOut`.
- The story of a universe (M7-04, S12): `studio_core/storymap.py` (`StoryMaps`: episodes, threads, who is there, what changes, the
  versions of each capsule; what an unpublished episode brings is `planned`), route `GET /universes/{id}/story`, screen
  `components/world/story-map.tsx` and `chronology.tsx` (`?tab=story&episode=`), words and geometry in `lib/story-map.ts`. What a change
  set changes, beside what was true until then: `ledger/diff.py`, `GET /change-sets/{id}/diff`, `components/canon/canon-diff.tsx`
  (`lib/canon-diff.ts`), the one view of a proposal in « À valider » and in the script. An event is worded by `describeEvent` or, with
  whom it happens to, `tellEvent` (`lib/canon.ts`): a new event type gets its sentence there.
- The stage of a place (M9-01 to M9-03, ADR 0018): a grey model in metres (`studio_core/stages`: `model.py`, `geometry.py`, `service.py`;
  routes `routers/stages.py`, tab « Plateau » of a place, `components/stage`, `lib/stage.ts`, three.js only behind `lib/stage-3d.ts`,
  loaded dynamically). The projection is written twice and both read `tests/fixtures/stage-views.json`. The browser draws what a camera
  sees; a person gives that view to a shot (`production/staging.py`: `give_view`), which takes its lens, height and framing and has its
  image drawn on it (`stage view of <shot>`, `stage_views` in `plan_references`). A framing changed by hand leaves the camera
  (`edit_shot(view=…)`). A mark is its name: renaming one keeps whoever stands there. What the camera sees is the shot's contract
  (M9-03: `at_mark`, `left_of` in `derive_contract`), said in the prompt and checked as the shot opens (`perception/places.py`).
- What the studio learns (M9-04 to M9-06, ADR 0019): `studio_core/learning`, settings `config/learning.yaml`, from the decisions of
  a person only (`outcomes.py`), each night (`NightlyWorkflow`, kept by `services/worker/schedules.py`) or at once from « Qualité »
  (S18, `components/learning`, `lib/learning.ts`, `GET /learning`). Nothing learned is used before enough decisions, nor unless it does
  better on clips it has not seen. `take_confidence` is `raw_confidence` through the curve in force (`calibration.py`, table
  `calibrations`, never edited). Faces (M9-04): `identity_head.py` (pure, numpy) and `heads.py` (`FaceLearning`, weekly, per universe,
  from the vectors the checks keep in `identity_figures`); `read_identity(tell=…)` sees through the head in force.
  References (M9-06): `learning/references.py` (`ReferencePolicy`, pure; ways in the config) picks how a new clip's free room is
  filled, `EpisodeCompiler` keeps the way in `reference_package.planner_version`; the storyboard's images keep `rules-1`, and a clip on
  its key images leaves nothing to choose.
- Which model films (M9-07, ADR 0020): `learning/router.py` (`Router`, pure, reads `model_evals`) is asked by
  `EpisodeCompiler.route_unit` when nobody chose a model that can film the shot (`can_film`): the first model of the
  configuration until another does clearly better on that kind of shot at a close price; a clip already launched keeps its model, so read a clip's model on its row, never `route()`. Each model
  films the trial shots of `config/evals/canaries.yaml` (`learning/canaries.py`, `ModelTrials`; rows `model_trials`,
  `ModelTrialsWorkflow`), in a universe `GET /universes` hides; launched by a person (`routers/trials.py`,
  `components/learning/model-trials.tsx`, `lib/model-trials.ts`) or by the night within `studio_settings`.
- Post-production (M8, ADR 0015): pure passes in `studio_core/post` (`timeline.py` OTIO, `captions.py`, `render.py` FFmpeg:
  light previews before the final gate, files after), conducted by `production/montage.py` (`Montage`, artifact kind
  `montage`), settings in `config/production.yaml` `post`. A subtitle's text is the script's, its time is heard:
  `perception/speech.py` (`Transcriber`: fal Scribe v2, or `FakeTranscriber`), called once per clip by
  `production/perceive.py` with `config/qc.yaml`. Export then publication then `production/enrich.py` (settings `enrich`):
  frames of the clips proposed as references, with the shot they come from (`attrs.from_take`), never approved. A published
  episode keeps its files in `episodes.build.release`. Screens `production/montage-tab.tsx`, `export-tab.tsx`. In e2e a frame
  of a fake clip keeps the clip's fingerprint (`FakeStills` in `providers/fake.py`).
- Cutting on the action (TM-05, ADR 0026): a clip is told how long it really is (`tells_the_length`, `rules-3`, `UnitWords.settle_s`): its
  gesture is over before its end. Claude says where each gesture ends in the answer it already gives (`JudgeAnswer.action_over`, check
  `action`, `takes.action_ends`), and `post/timeline.py` never cuts before it (`post.hold_s`). A clip checked before that keeps its cut.
- Editing table (TM-01 to TM-06, ADR 0026): what a person makes of the film is a document, `FilmEdit` (`ir/edit.py`: pieces of image one after
  the other without a hole, sounds, titles; everything counted in images of the film), in `film_edits` (0 is the draft, then the versions; the
  last one is the film). `production/editing.py` (`FilmEdits`: table, save, use; `HumanDep`), `post/cutting.py` (the studio's montage in that
  form: nobody touched it, same keys, same files), `post/mix.py` (sound, by blocks of 10 s: the worker has 1 GB), `post/grade.py`. Routes
  `routers/film_edit.py`. Page `/e/{episode}/montage`, components `components/cutting`, one context `useDesk` (`change` for a gesture,
  `adjust` for what ends later). The browser plays it before it is made (`lib/film-player.ts`, `film-screen.ts` in WebGL, `film.ts`), with
  the server's arithmetic: both read `tests/fixtures/film-edit.json`, so a rule changes on both sides. What a person does is a pure
  function of `lib/film-edit.ts`; the draft, its history and its saving are `lib/film-draft.ts` and `autosave.ts`. Colours brought together:
  `lib/colour-match.ts`, `cutting/match-colours.tsx`, limits in `post.table.match`; what comes out is a `Grade`, never applied by itself.
- Distribution (D-01 to D-08, ADR 0025): a published episode goes to TikTok, Instagram and X through Buffer, to YouTube and Facebook through
  Zernio (`config/distribution.yaml`: networks, formats, limits, who sends). `studio_core/distribution`: contract `Publisher` (`base.py`),
  adapters `buffer.py`, `zernio.py`, played networks `fake.py` (a word in the text makes a post fail: `[refus]`, `[perdu]`…), `rules.py` (what a
  network takes, checked before any call), `files.py` (what leaves is an exact file of `episodes.build.release`, or its 16:9 version),
  `publications.py` (cards, confirmation), `sending.py` and `outcomes.py` (send, follow, reconcile), `words.py` (Claude's texts, ledger scope
  `distribution`). Conducted by `PublishWorkflow`, which waits for the hour: change it through `workflow.patched`. Nothing leaves without a
  person's confirmation of exactly what was read (`fingerprint`, `HumanDep`), and a post whose answer was lost is looked for, never sent again
  without a person when the service knows no key. Exchanges are journaled without secrets (`journal.py`); keys are env vars, never in the browser.
  Never call Buffer or Zernio for real, nor publish anything, without the creator's explicit yes for that one trial (`docs/deploy.md`,
  section 8). Their answers for the tests and the rehearsal are `scripts/recorded_networks.py`.
  Routes `routers/distribution.py` (accounts, signed webhook) and `routers/publications.py`; screens `components/distribution` (`/accounts`, tab
  « Diffusion » of an episode), words and the one next action in `lib/distribution.ts`; a stopped post is a `publication` of « À valider ».
  Browser tests start from `POST /dev/published-episodes`.
- Start and home: `/welcome` (`components/start`, S2) creates a universe (`lib/start.ts` builds the
  body: logline = first paragraph of `bible_md`, `style` = format, episode_s, guide, anchors) or
  imports the demo (`POST /universes/demo`, idempotent); `/` (`components/home`, S1) works on the
  frame's current universe and sends an empty studio to `/welcome`. e2e: `chooseUniverse()` in
  `e2e/helpers.ts` picks the universe from the top bar.
- The worker has 1 GB and a shared processor (ST-30): run FFmpeg only through `MediaTools` (`_quick`, `ffmpeg`), which
  makes commands wait their turn; read a large image once, never per frame; a step that may last more than a minute gets
  `heartbeat_timeout=heard_within(…)` in its workflow, `guarded` does the rest. Unexpected errors: `crashes.py` (Sentry, optional).
- SQL via SQLAlchemy 2 typed models; no raw SQL outside ledger/projections.py, realtime.py (`LISTEN`) and migrations.
- Errors: raise domain exceptions from studio_core/errors.py; API maps them to RFC 9457.
- Logs: structlog with episode_id/unit_id/take_id bound when known.
- Frontend: server data via TanStack Query + generated client; no fetch() in components.
  Creative objects are shown visually (thumbnails at their real ratio, players), never as JSON
  tables. Lifecycle badges and colours follow docs/plan.md section 17.4. Mentions are
  `PromptDoc` segments bound to entity ids, never plain `@Name` text: every prompt input is
  `components/prompt` `PromptEditor` (TipTap), shown back with `PromptView`. An entity in a
  list is a `components/library` `EntityCard`; list filters and sheet tabs live in the URL, and so do
  the S5 journey step (`?step=`, also saved in `explorations.step`) and its comparison (`?compare=`).
  Sheet sets and cells come from `sheets` in `config/lab_presets.yaml`; a sheet is one generation
  per cell (ADR 0008, `lab/sheets.py`), a person validates, replaces or clears a cell's image through
  `lab/sheet_cells.py` (`sheet_choices`; `approve` keeps it and makes it an approved capsule
  reference in one gesture, ST-15; `clear` undoes both), and every sheet image gets a composition check
  (`lab/sheet_checks.py`: grid, several figures, duplicate of another cell; thresholds `sheet_checks`).
  On screen there is one word, « Valider » (ST-25): a cell holds one reference, its validated image stays
  until the person answers a newer version (`SheetCellView.fresh`, « Garder l’ancienne »), a refusal is said
  on the cell. A journey step reads the whole exploration (`useGenerationFeed(…, whole)`), never one page.
  The estimate says where each reference goes in the request that would be sent
  (`lab/delivery.py`, `EstimateOut.delivery`); the composer refuses to launch if one is missing (ST-16).
  Identity without an embedder shows no score (ST-17): `coherence.compared_with` names the images
  it would use, and `assist.compare_identity` (`POST /assist/compare-identity`) has Claude describe
  face, silhouette, hair, clothes and style against the approved references, never a score.
  Any image or video opens the one viewer (ST-18): `useViewer(items, actions)` from `lib/viewer.ts`
  (`GlobalViewer` is mounted in the frame and in `/dev/ui`), wrapped in `components/media/zoomable.tsx`;
  F full screen, C side by side, G whole set, download through `?download=true`.
  « Modifier une zone » (L2-03, `media/zone-panel.tsx`, drawing in `lib/zone.ts`) sends a `Region`: the server checks the
  mask against its source and words it for a model without masks (`GenerationService.price`, `region_fallback`).
  Two media are compared in the viewer too (L2-04): `media/compare-stage.tsx` (side by side or wipe; one `PairedPlayer`,
  `lib/paired-player.ts`, for two videos) and `media/compare-changes.tsx` (`lib/compare.ts`: prompt, references, settings).
  Any image has at most one vector per model (`asset_embeddings`, ADR 0009, `assets/vectors.py`); its likeness to an
  entity's official references is `lab/identity.py` (`POST /entities/{id}/identity`, estimate first).
  An entity's card shows its thumbnail, the viewer its full image (`image_asset_id`).
  Everything a universe made (L2-11, ADR 0013): `lab/gallery.py` (`GalleryService`), screen `components/library/gallery-*.tsx`
  at `/library/gallery`, filters in `lib/gallery.ts` (URL, saved filters and API query in one place). « Plus comme
  celle-ci » compares by image with an embedder (estimate first), else by who is in it and what was asked, and says which.
  The viewer's « Ajouter aux références » (ST-19, `components/capsule/add-reference.tsx`) sends `approve: true`
  on promote (a Lab output) or on `POST /entities/{id}/capsule` (any asset): added and approved by a person at once.
  Every kind with a guided journey (character, place, prop) says its words, frame, profile rows and ticked sets in one
  table, `lib/journey-words.ts` (L2-01): never test a kind in a screen. Its sheet sets and checklist are its entry in
  `config/lab_presets.yaml` and `config/capsules.yaml`, its profile keys in `assist/structure_profile.md`. A place starts
  from `assist.location_directions` (one generation per direction, `journey/directions-panel.tsx`, shared with the
  style explorations of L2-06, whose adoption form is `world/style-editor.tsx` and rules `lab/style.py`); its lights (day,
  dusk, night) become `plate` references with `attrs.lighting`. An outfit (L2-02) is an entity made for someone
  (`brief.wearer_id`): its canon entry also publishes their next capsule version, in force from the chosen story time
  (`published_capsules(…, story_pos=)`, `at` on `POST /references/plan`); the wardrobe is `lab/wardrobe.py`
  (`GET /entities/{id}/outfits`, tab « Tenues »), and a composer picks a look with `outfits`.
  Voices (L2-07, ADR 0010): `lab/voices.py` (`VoiceStudio.spec(voice, text)` is how anything speaks: a ready voice by
  name, any other from its own clip), ready voices in `config/voices.yaml`, routes `routers/voices.py`, screen
  `components/lab/voice` (`VoiceStudio`: journey step 11, every `voice` exploration, tab « Voix »). Spoken lines reuse
  `generations.sheet` (sets `audition`, `dialogue`): a reader of sheets that wants images skips `media == "audio"`.
  Several generations launched together go through `services/api/launching.py`. A paid button over an estimate query is
  `components/lab/paid-button.tsx`; sounds in a row are `lib/sequence.ts`, one at a time (`lib/now-playing.ts`).
  Motion references (L2-08, ADR 0011): a sheet set may make clips (`media: video`, `duration_s`, `references` in
  `config/lab_presets.yaml`), role `motion`, checked by `lab/motion.py` on promotion; never test « a sheet is images » by
  the media of one set, read `SheetSetOut.media`. `supports.reference_videos` says a NEW video takes a reference video
  (Muse on fal: no, replay a movement by editing the whole clip, « Modifier la vidéo »; Seedance: yes).
  Autopilot (L2-09, ADR 0012): `lab/autopilot.py` (`AutopilotService`: estimate, `decide`, stops worded in `stop_words`)
  is conducted by `LabAutopilotWorkflow` (`services/worker/workflows/lab_autopilot.py`: ask, launch, wait); a run is an
  `autopilot_runs` row, its envelope a cap of `BudgetGuard` (`autopilot_run_id` on every reservation). A row the guard's own
  transaction refers to is locked with `with_for_update(key_share=True)`. Signals go through `POST /workflows/{id}/signal`
  (`WORKFLOW_SIGNALS`, `launcher.signal`). API and worker build services from `studio_core/deps.py` (`StudioDeps`); a set
  of generations is announced (`lab/jobs.py` `announce`) before its workflow starts. Screen: `components/lab/autopilot`
  (`EnvelopeBox`, `RunBar` replaces the `NextBar` and hosts the `NextSlot`), `lib/autopilot.ts`; a person's decision
  invalidates `["autopilot"]`. « Auto » is offered only where it conducts something (`ModeContext.conducts`).
  Workspace (ST-21, mockups in `docs/ux/st-21`): the chosen image is the stage (`lab/inspector.tsx`, `CellStage` for a
  sheet), its technical details folded; the composer is docked. A journey shows phases (`journeyPhases(kind)`,
  `JourneyPhases` and `JourneyViews`) and one `NextBar` (what is done, what is left, the one next action; words in
  `lib/journey-next.ts`): never add a « Continuer » inside a step. One main button per screen (ST-23): a step puts
  its own action in the bar with `NextSlot` (`journey/next-slot.tsx`), other launches are `quiet`;
  `e2e/creator-journeys.spec.ts` checks it at every step of both journeys, by clicks only. A change of view in the
  same page goes through `replaceUrl` (`lib/url.ts`), never `router.replace`. A launch shows through `showLaunched`
  (`lib/lab-queries.ts`): never await a list refresh in a launch mutation. Library views: `LIBRARY_VIEWS`. No milestone
  name or internal word (job, change set, manifest, back-end id, config file) on screen outside « Détails techniques »;
  an anchor is « référence officielle ». A step whose service is not configured says so and leads on, never a dead button.
  A provider error reaches the screen through `providers/explain.py` (add the sentence there), its raw text folded;
  « Activité » (`lab/jobs.py`) never shows it, and dates each card (`formatAgo`, ST-26).
  Design tokens live in `apps/web/app/globals.css`; reuse `components/studio` (LifecycleBadge,
  CostChip, RefChip…) and `components/ui` (shadcn/ui style) rather than restyling ad hoc. Show every
  new component state in `/dev/ui`.
- UI tests check the media actually displayed (sha256, size, duration, fake colour fingerprint),
  not just that an element exists (docs/plan.md section 19).
- Repository layout: `packages/core/studio_core` (all domain logic), `services/api`, `services/worker`,
  `apps/web`, `packages/ts-types` (generated, never edit), `migrations` (Alembic), `config` (YAML),
  `agents/prompts` (Jinja2 prompts of the agents).
  `services/*` and `apps/web` depend on `packages/*`, never the reverse.

## Definition of done
- Acceptance criteria of the ticket covered by tests that pass in CI.
- Golden episode still passes.
- Docs updated if behaviour or contracts changed.
