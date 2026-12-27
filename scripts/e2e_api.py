"""Start the studio API for the Playwright suite, on a dedicated and freshly seeded database.

    uv run python scripts/e2e_api.py [--port 8123]

Creates the database named by E2E_DATABASE_URL if it is missing (default: studio_e2e on the
compose Postgres), migrates it, seeds the demo universe (idempotent), then serves the API.
When the object store answers, Mira also gets three approved reference images (synthetic, see
`seed_reference_images`), so the Lab plans real references for @Mira. Claude's actions answer
from a FakeLLM (`e2e_llm`): a profile for any description, a voice brief, tags for any image,
the art director of Claude's panel (comparisons, variants), and the script and the shots of an
episode (`fake_showrunner.py`).
References are scored by the `FingerprintEmbedder` (free; an image made from a reference scores
high against it, another concept low). When Temporal answers, a Lab worker with the fake back
ends runs in the same process, on its own task queue, so a launch from the interface produces
its outputs live. Without them, only those tests fail.
The other settings get harmless defaults; Playwright passes the same API_JWT_SECRET to Next
(apps/web/playwright.config.ts).
"""

from __future__ import annotations

import argparse
import asyncio
import os
import re
import subprocess
import sys
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING, Any

import psycopg
from psycopg import sql
from sqlalchemy.engine import make_url

if TYPE_CHECKING:
    from studio_core.providers.fake import FakeLLM
    from studio_core.providers.llm import LLMCall

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DB = "postgresql+psycopg://studio:studio@localhost:5432/studio_e2e"
DEFAULTS = {
    "STUDIO_ENV": "test",
    "LOG_JSON": "false",
    "S3_ENDPOINT_URL": "http://localhost:9000",
    "S3_ACCESS_KEY_ID": "studio",
    "S3_SECRET_ACCESS_KEY": "studio-secret",
    "S3_BUCKET": "studio",
    "TEMPORAL_ADDRESS": "localhost:7233",
    # Its own queue: a development worker on the same Temporal never takes e2e launches.
    "TEMPORAL_TASK_QUEUE": "studio-e2e",
    "API_JWT_SECRET": "e2e-api-jwt-secret-not-for-production-0123456789",
    "ALLOWED_EMAILS": "creator@example.com",
}
CREATOR = "creator@example.com"
# Mira's references: (role, view_yaw, colour). Solid colours: what matters is their sha256,
# which the fake back ends paint into their outputs (docs/plan.md, section 19).
MIRA_VIEWS = (
    ("anchor", 0, (196, 72, 48)),
    ("view", -45, (48, 120, 196)),
    ("view", 45, (72, 160, 88)),
)
TEMPORAL_CONNECT_S = 10


def ensure_database(url: str) -> None:
    target = make_url(url)
    admin = target.set(drivername="postgresql", database="postgres")
    dsn = admin.render_as_string(hide_password=False)
    with psycopg.connect(dsn, autocommit=True) as conn:
        exists = conn.execute(
            "SELECT 1 FROM pg_database WHERE datname = %s", (target.database,)
        ).fetchone()
        if not exists:
            conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(target.database)))


def warn(message: str) -> None:
    print(f"e2e_api: {message}", file=sys.stderr, flush=True)


async def seed_reference_images() -> None:
    """Mira's three approved references (anchor face, three-quarters left and right), once."""
    from sqlalchemy import func, select

    from studio_core.assets import AssetService, S3ObjectStore
    from studio_core.assets.capsules import Actor, CapsuleService
    from studio_core.config import load_assets_config
    from studio_core.db import models
    from studio_core.db.session import Database
    from studio_core.media import MediaTools
    from studio_core.media.synth import solid_png
    from studio_core.settings import load_settings

    settings = load_settings()
    db = Database(settings.database_url, pool_size=2)
    store = S3ObjectStore.from_settings(settings)
    config = load_assets_config(settings.config_dir)
    actor = Actor("human", CREATOR)
    try:
        async with db.session() as s:
            mira = await s.scalar(
                select(models.Entity)
                .join(models.Universe, models.Universe.id == models.Entity.universe_id)
                .where(models.Universe.slug == "moon-laundromat", models.Entity.slug == "mira")
            )
            if mira is None:
                warn("Mira is not in the demo universe: no reference images")
                return
            approved = await s.scalar(
                select(func.count())
                .select_from(models.CapsuleItem)
                .where(
                    models.CapsuleItem.entity_id == mira.id,
                    models.CapsuleItem.status == "approved",
                )
            )
            if approved:
                return
            assets = AssetService(
                s,
                store,
                config,
                presign_ttl_s=settings.s3_presign_ttl_s,
                media=MediaTools(config.media),
            )
            capsule = CapsuleService(s)
            for role, yaw, colour in MIRA_VIEWS:
                stored = await assets.put(solid_png(768, 1024, colour), mime="image/png")
                item = await capsule.add(
                    mira.id,
                    stored.asset.id,
                    role=role,
                    actor=actor,
                    view_yaw=yaw,
                    outfit_slug="yellow-raincoat",
                )
                await capsule.approve(item.id, actor=actor, anchor=role == "anchor")
    finally:
        await db.dispose()


def e2e_llm() -> FakeLLM:
    """Claude in the e2e suite (never the real client): the art director structures any
    description into Arthur's profile and writes his voice brief, the archivist tags every
    image it is shown."""
    from fake_showrunner import with_showrunner

    from studio_core.providers.fake import FakeLLM

    profile = {
        "name": "Arthur Penn",
        "names": ["Arthur", "Penn le veilleur"],
        "logline": "Veilleur de nuit qui parle aux machines",
        "core": [
            {"key": "silhouette", "value": "voûté, 1,68 m"},
            {"key": "face", "value": "rond, sourcils broussailleux"},
        ],
        "surface": [{"key": "outfit", "value": "pull moutarde trop grand, pantoufles"}],
        "palette": ["#C9A227", "#3B4A5A", "#F2E8D5"],
        "personality": "Doux, patient, un peu distrait",
        "voice_brief": "Old, warm, slightly hoarse male voice",
        "donts": ["jamais de lunettes"],
        "tags": ["âgé", "doux", "nuit"],
        "generation_prompt": (
            "An old night watchman of a laundromat, hunched, round face, bushy eyebrows, "
            "oversized mustard sweater, slippers"
        ),
    }

    place = {
        **profile,
        "name": "La Lavomatique",
        "names": ["Laverie du port"],
        "logline": "Une laverie automatique ouverte toute la nuit, au bord du port",
        "core": [
            {"key": "architecture", "value": "rez-de-chaussée en briques, grande vitrine"},
            {"key": "elements", "value": "douze machines alignées, porte vitrée, néon rose"},
        ],
        "surface": [{"key": "time", "value": "nuit, pluie fine"}],
        "personality": "",
        "voice_brief": "",
        "donts": ["jamais de personnage"],
        "tags": ["laverie", "nuit"],
        "generation_prompt": (
            "A 24-hour laundromat by the harbour, brick ground floor, large shop window, "
            "twelve washing machines in a row, pink neon"
        ),
    }

    prop = {
        **profile,
        "name": "La Lanterne de Penn",
        "names": ["La veilleuse"],
        "logline": "Une lanterne de laiton qui ne s'éteint jamais tout à fait",
        "core": [
            {"key": "shape", "value": "cylindre bombé, anse arrondie"},
            {"key": "size", "value": "28 cm, tient dans une main"},
        ],
        "surface": [{"key": "condition", "value": "laiton terni, verre fêlé"}],
        "personality": "",
        "voice_brief": "",
        "donts": ["jamais neuve"],
        "tags": ["lanterne", "laiton"],
        "generation_prompt": (
            "A bulbous brass lantern with a round handle, tarnished metal, one cracked glass "
            "pane, on a neutral background"
        ),
    }

    outfit = {
        **profile,
        "name": "Le Ciré jaune",
        "names": ["La tenue de pluie"],
        "logline": "Un ciré de marin trop grand, pour les nuits de tempête",
        "core": [
            {"key": "pieces", "value": "ciré long à capuche, bottes de caoutchouc"},
            {"key": "materials", "value": "toile huilée jaune"},
        ],
        "surface": [{"key": "condition", "value": "ruisselant"}],
        "personality": "",
        "voice_brief": "",
        "donts": ["jamais de parapluie"],
        "tags": ["pluie", "jaune"],
        "generation_prompt": (
            "a long yellow oilskin raincoat with a hood and rubber boots, full body, on a "
            "neutral background"
        ),
    }

    def structure(call: LLMCall) -> dict[str, Any]:
        """Arthur's profile for a character, the laundromat's for a place (ST-20), the
        lantern's for a prop (L2-01), the raincoat's for an outfit (L2-02)."""
        known = {
            "Structure this location": place,
            "Structure this prop": prop,
            "Structure this outfit": outfit,
        }
        return next((p for words, p in known.items() if words in call.prompt), profile)

    def tags(call: LLMCall) -> dict[str, Any]:
        return {
            "items": [
                {
                    "index": n,
                    "tags": ["pull-moutarde", "planche"],
                    "view_yaw": None,
                    "expression": None,
                    "pose": None,
                    "framing": None,
                    "lighting": "night",
                }
                for n in range(1, len(call.images) + 1)
            ]
        }

    def chat(call: LLMCall) -> dict[str, Any]:
        """The art director in Claude's panel: compares the attached images when asked, turns
        a request about the first one into a card (`contextual`), proposes N variants (default
        3) of the first entity it is shown, else just answers."""
        message = call.prompt.rsplit("<message>", 1)[-1].split("</message>", 1)[0].strip()
        lowered = message.lower()
        count = len(call.images)
        if "compar" in lowered and count >= 2:
            return {
                "text": " ; ".join(
                    f"l’image {n} est {'plus lisible' if n == 1 else 'plus sombre'}"
                    for n in range(1, count + 1)
                ).capitalize()
                + ".",
                "comparison": {
                    "criteria": ["lisibilité", "lumière"],
                    "items": [
                        {
                            "image": n,
                            "strengths": f"image {n} : silhouette nette",
                            "weaknesses": f"image {n} : fond chargé",
                        }
                        for n in range(1, count + 1)
                    ],
                    "verdict": "L’image 1 sert mieux la planche.",
                    "preferred_image": 1,
                },
                "generation": None,
            }
        if count and (asked := contextual(lowered, call.prompt)) is not None:
            return asked
        if "variante" in lowered:
            wanted = re.search(r"(\d+)\s*variante", lowered)
            n = min(int(wanted.group(1)) if wanted else 3, 4)
            entity = re.search(r"^- \[\[([^\]]+)\]\]:", call.prompt, re.MULTILINE)
            subject = f"[[{entity.group(1)}]]" if entity else "A night watchman"
            scenes = [
                ("Pluie", "under heavy rain at night"),
                ("Néon", "lit by a pink neon sign"),
                ("Aube", "at dawn in the empty laundromat"),
                ("Vapeur", "in the steam of the dryers"),
            ]
            return {
                "text": f"Voici {n} pistes à lancer quand vous voulez.",
                "comparison": None,
                "generation": {
                    "media": "image",
                    "edits_image": None,
                    "rationale": "Trois ambiances de nuit autour de la laverie",
                    "variants": [
                        {"label": label, "prompt": f"{subject} {scene}, cinematic light"}
                        for label, scene in scenes[:n]
                    ],
                },
            }
        return {
            "text": f"Je vois {count} image(s) dans votre sélection.",
            "comparison": None,
            "generation": None,
        }

    def dialogue(call: LLMCall) -> dict[str, Any]:
        """As many lines as asked, each one different, the two speakers in turn."""
        count = int(re.search(r"exactly (\d+) lines", call.prompt).group(1))  # type: ignore[union-attr]
        return {
            "lines": [
                {"speaker": n % 2 + 1, "text": DIALOGUE[n % len(DIALOGUE)]} for n in range(count)
            ]
        }

    def words(call: LLMCall) -> dict[str, Any]:
        """A post for each network the prompt asks for (D-07)."""
        asked = re.findall(r"^- `(\w+)` \(", call.prompt, flags=re.MULTILINE)
        return {
            "posts": [
                {
                    "network": network,
                    "title": "Qui a éteint le phare ?" if network == "youtube" else "",
                    "text": "Une bougie, un escalier, et plus personne là-haut."
                    + ("" if network == "youtube" else " #animation"),
                    "tags": ["phare", "animation"] if network == "youtube" else [],
                }
                for network in asked
            ]
        }

    def ranking(call: LLMCall) -> dict[str, Any]:
        """The concepts, the last one first: a choice one can tell from « the first image »."""
        order = range(len(call.images), 0, -1)
        return {
            "ranking": [
                {"index": n, "reason": f"Image {n} : la silhouette et les couleurs demandées."}
                for n in order
            ]
        }

    return with_showrunner(
        FakeLLM()
        .on(purpose="chat.lab", respond=chat)
        .on(purpose="assist.structure_profile", respond=structure)
        .on(purpose="assist.location_directions", respond=DIRECTIONS)
        .on(purpose="assist.style_directions", respond=STYLES)
        .on(purpose="assist.style_guide", respond={"guide": STYLE_GUIDE})
        .on(purpose="assist.suggest_tags", respond=tags)
        .on(
            purpose="assist.voice_brief",
            respond={
                "description": "An old man's warm, slightly hoarse voice, slow and kind",
                "sample_text": (
                    "La laverie ne dort jamais, et moi non plus. Je plie les draps, "
                    "j'écoute tourner les machines, et j'attends le matin."
                ),
            },
        )
        .on(purpose="assist.voice_dialogue", respond=dialogue)
        .on(purpose="distribution.texts", respond=words)
        .on(purpose="assist.compare_identity", respond=IDENTITY)
        .on(purpose="assist.rank_concepts", respond=ranking)
    )


def contextual(message: str, prompt: str) -> dict[str, Any] | None:
    """A request about the image on screen (ST-22), as the prompt asks Claude to answer it:
    change something in it, show it another way, another version, animate it."""
    entity = re.search(r"^- \[\[([^\]]+)\]\]:", prompt, re.MULTILINE)
    who = f"[[{entity.group(1)}]]" if entity else "the same subject"

    def card(text: str, variants: list[tuple[str, str]], **fields: Any) -> dict[str, Any]:
        return {
            "text": text,
            "comparison": None,
            "generation": {
                "media": "image",
                "edits_image": None,
                "rationale": "",
                "variants": [{"label": label, "prompt": written} for label, written in variants],
                **fields,
            },
        }

    if "anime" in message:
        return card(
            "Je pars de cette image : un mouvement léger, caméra fixe.",
            [("Respiration", "[[ref:1]] breathes softly, steam drifts by, static camera")],
            media="video",
        )
    if "profil" in message:
        return card(
            "Le même personnage, vu de profil.",
            [("De profil", f"{who} in left profile view, same clothes and style as [[ref:1]]")],
        )
    if "version" in message:
        return card(
            "Deux autres versions qui gardent ce qu’on reconnaît.",
            [
                ("Sous la pluie", "The same subject as [[ref:1]] on a rainy night"),
                ("Au petit matin", "The same subject as [[ref:1]] at dawn, soft light"),
            ],
        )
    if "change" in message:
        return card(
            "Deux tenues à essayer, tout le reste ne bouge pas.",
            [
                ("Cuir noir", "Replace the jacket with a black leather one. Nothing else changes."),
                ("Ciré jaune", "Replace the jacket with a yellow raincoat. Nothing else changes."),
            ],
            edits_image=1,
        )
    return None


# Four directions for a place that each change a different axis (ST-20).
STYLES = {
    "directions": [
        {
            "axis": "line",
            "title": "Encre épaisse",
            "pitch": "Un contour noir irrégulier porte tout le dessin.",
            "prompt": "A girl folding sheets in a night laundromat, thick uneven black ink "
            "outlines, flat colour, sparse hatched shadows, comic drawing",
        },
        {
            "axis": "colour",
            "title": "Gouache nocturne",
            "pitch": "Deux couleurs seulement : bleu nuit et rose néon.",
            "prompt": "A girl folding sheets in a night laundromat, gouache masses without any "
            "outline, limited palette of deep blue and neon pink",
        },
        {
            "axis": "light",
            "title": "Théâtre d'ombres",
            "pitch": "Une lampe unique découpe des silhouettes.",
            "prompt": "Paper silhouettes of a child and washing machines behind a lit screen, "
            "one hard lamp, long shadows, shadow theatre",
        },
        {
            "axis": "texture",
            "title": "Pâte à modeler",
            "pitch": "Tout est modelé à la main, on voit les doigts.",
            "prompt": "Clay puppets and felt laundry on a tiny handmade set, visible "
            "fingerprints, stop motion photography, soft daylight",
        },
    ]
}
DIALOGUE = (
    "Vous fermez à quelle heure, d’habitude ?",
    "Jamais. La nuit, il y a toujours quelqu’un qui a une tache à cacher.",
    "Et ce soir, c’est moi.",
    "Alors asseyez-vous. Le programme long dure deux heures.",
    "Deux heures, c’est parfait pour disparaître.",
    "Personne ne disparaît ici. On ressort juste un peu plus propre.",
)
STYLE_GUIDE = (
    "Contour à l'encre noire, irrégulier, plus épais vers le bas. Aplats de couleur sans dégradé : "
    "bleu nuit, ocre, une touche de rose néon. Lumière basse, ombres hachurées. Grain de papier "
    "visible. Éviter les reflets lisses et les contours fins."
)

DIRECTIONS = {
    "directions": [
        {
            "axis": "architecture",
            "title": "Brique et vitrine",
            "pitch": "Un vieil immeuble de briques, la vitrine comme un écran.",
            "prompt": "A 24-hour laundromat in an old red brick building, huge shop window "
            "glowing, twelve washing machines in a row, wide establishing shot, no people",
        },
        {
            "axis": "composition",
            "title": "Vue plongeante",
            "pitch": "Vue d'en haut : les machines dessinent une grille.",
            "prompt": "Top-down view of a laundromat interior, machines forming a strict grid "
            "pattern on checkered tiles, symmetrical framing, no people",
        },
        {
            "axis": "mood",
            "title": "Abandon",
            "pitch": "Une laverie oubliée, poussière et linge oublié.",
            "prompt": "Abandoned dusty laundromat, forgotten clothes in open dryers, peeling "
            "posters, melancholic quiet atmosphere, wide shot, no people",
        },
        {
            "axis": "light",
            "title": "Néon sous la pluie",
            "pitch": "La nuit, un seul néon rose éclaire la rue mouillée.",
            "prompt": "Night street with rain, single pink neon sign reflecting on wet asphalt "
            "in front of a small laundromat, cinematic contrast, no people",
        },
    ]
}


# What the fake art director sees when it compares an image with the references (ST-17).
IDENTITY = {
    "aspects": [
        {"aspect": "face", "verdict": "same", "note": "Même visage rond et mêmes yeux."},
        {"aspect": "silhouette", "verdict": "same", "note": "Même carrure, même posture."},
        {"aspect": "hair", "verdict": "differs", "note": "Cheveux plus courts que sur l'ancre."},
        {"aspect": "clothes", "verdict": "unclear", "note": "Le cadrage coupe les vêtements."},
        {"aspect": "style", "verdict": "same", "note": "Même trait et même palette."},
    ],
    "summary": "Vérifiez la coiffure : elle est plus courte que sur l'ancre.",
}


async def serve(host: str, port: int) -> None:
    """The API, and the Lab worker beside it when Temporal answers."""
    import uvicorn

    from services.api.main import create_app
    from services.worker.main import build_worker, studio_deps
    from studio_core.assets import FingerprintEmbedder, S3ObjectStore
    from studio_core.clients import open_publishers
    from studio_core.config import load_distribution_config
    from studio_core.db.session import Database
    from studio_core.lab.launcher import connect_temporal
    from studio_core.providers.fake import FakeStills
    from studio_core.settings import load_settings

    settings = load_settings()
    llm, embedder = e2e_llm(), FingerprintEmbedder()
    # The same networks for the API, which shows the accounts, and the worker, which publishes.
    # An answer that never came is looked for within seconds, not minutes.
    config = load_distribution_config(settings.config_dir)
    delivery = config.delivery.model_copy(
        update={"retry_s": 1, "first_look_s": 1, "slowest_look_s": 2}
    )
    publishers = open_publishers(settings, config.model_copy(update={"delivery": delivery}))
    app = create_app(assist_llm=llm, embedder=embedder, publishers=publishers)
    server = uvicorn.Server(uvicorn.Config(app, host=host, port=port, log_level="info"))
    try:
        client = await asyncio.wait_for(connect_temporal(settings), TEMPORAL_CONNECT_S)
    except Exception as exc:  # unreachable, refused, timed out: the API still serves
        warn(f"Temporal unreachable at {settings.temporal_address} ({exc!r}): no Lab worker")
        await server.serve()
        return
    db = Database(settings.database_url, pool_size=4)
    try:
        store = S3ObjectStore.from_settings(settings)
        deps = studio_deps(settings, db, store, llm=llm, embedder=embedder, publishers=publishers)
        assert deps.media is not None
        deps = replace(deps, media=FakeStills(deps.media.config))
        async with build_worker(client, settings.temporal_task_queue, deps):
            await server.serve()
    finally:
        await db.dispose()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8123)
    args = parser.parse_args(argv)

    url = os.environ.get("E2E_DATABASE_URL", DEFAULT_DB)
    env = {**DEFAULTS, **os.environ, "DATABASE_URL": url}
    os.environ.update(env)
    os.chdir(ROOT)
    sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]

    ensure_database(url)
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], check=True, env=env)

    from seed_demo_universe import DEFAULT_FILE, run

    if asyncio.run(run(DEFAULT_FILE, url)) != 0:
        return 1
    try:
        asyncio.run(seed_reference_images())
    except Exception as exc:  # no object store: the Lab tests fail, the others still run
        warn(f"no reference images for Mira ({exc!r})")
    asyncio.run(serve(args.host, args.port))
    return 0


if __name__ == "__main__":
    sys.exit(main())
