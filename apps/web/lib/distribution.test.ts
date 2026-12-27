import { describe, expect, it } from "vitest";
import {
  ACCOUNT_STATE,
  type EpisodeDistribution,
  type Publication,
  type Service,
  cardFollow,
  cardState,
  changed,
  distributionNext,
  eventWords,
  formatWhen,
  fromLocalInput,
  isEditable,
  listed,
  nextHour,
  over,
  problemWords,
  publicationNotice,
  quotaText,
  serviceProblem,
  tagsOf,
  toLocalInput,
} from "./distribution";

const SERVICE: Service = {
  id: "buffer",
  label: "Buffer",
  site: "https://buffer.com",
  networks: ["tiktok", "instagram", "x"],
  ready: true,
  played: false,
  checked_at: null,
  problem: null,
  said: null,
  quota: null,
};

describe("the accounts", () => {
  it("lists names as a sentence does", () => {
    expect(listed([])).toBe("");
    expect(listed(["YouTube"])).toBe("YouTube");
    expect(listed(["TikTok", "Instagram", "X"])).toBe("TikTok, Instagram et X");
  });

  it("says what stands in the way of a service, and nothing before it has a key", () => {
    expect(serviceProblem(SERVICE)).toBeNull();
    expect(serviceProblem({ ...SERVICE, problem: "key" })).toMatch(/refuse la clé/);
    expect(serviceProblem({ ...SERVICE, problem: "down" })).toMatch(/n’a pas répondu/);
    expect(serviceProblem({ ...SERVICE, ready: false, problem: "key" })).toBeNull();
  });

  it("counts what a service still takes", () => {
    expect(quotaText(null)).toBeNull();
    expect(quotaText({ left: 2950, limit: 3000, days: 30 })?.replace(/\s/g, " ")).toBe(
      "2 950 demandes restantes sur 3 000, par période de 30 jours",
    );
    expect(quotaText({ left: 5, limit: 60, days: null })).toBe("5 demandes restantes sur 60");
  });

  it("names where a closed account is connected again", () => {
    expect(ACCOUNT_STATE.reconnect.hint("YouTube", "Zernio")).toMatch(
      /YouTube n’accepte plus.*chez Zernio/,
    );
  });
});

const account = { id: "a1", network: "x", service: "buffer", name: "@lephare" };
const card = (more: Partial<Publication> = {}): Publication =>
  ({
    id: "p1",
    network: "x",
    account,
    state: "draft",
    refusals: [],
    visibility: "public",
    due_at: null,
    problem: null,
    published_at: null,
    ...more,
  }) as unknown as Publication;
const problem = (error: string, more: object = {}) =>
  ({ error, message: null, said: null, again_at: null, ...more }) as Publication["problem"];
const all = (cards: Publication[], without: unknown[] = []): EpisodeDistribution =>
  ({ files: [], cards, without }) as unknown as EpisodeDistribution;
const missing = {
  code: "kids",
  field: "kids" as const,
  message: "YouTube demande si la vidéo est conçue pour les enfants : à vous de répondre.",
};

describe("the words of a card", () => {
  it("counts a text as the networks do", () => {
    expect(over("a".repeat(280), 280)).toBe(false);
    expect(over(`${"a".repeat(279)}🌙`, 280)).toBe(true); // an emoji is two
    expect(over("tout ce qu’on veut", 0)).toBe(false); // no limit
  });

  it("reads the words between the commas, once each, without their #", () => {
    expect(tagsOf(" #phare, animation,, phare\nmer ")).toEqual(["phare", "animation", "mer"]);
    expect(tagsOf("")).toEqual([]);
  });

  it("says why a post stopped, in whose hands it is, and never the raw answer", () => {
    const said = problemWords(card({ problem: problem("access", { said: "invalid_grant" }) }));
    expect(said.title).toBe("X n’accepte plus l’accès à ce compte");
    expect(said.hint).toContain("Reconnectez-le chez Buffer");
    expect(`${said.title} ${said.hint}`).not.toContain("invalid_grant");
    expect(problemWords(card({ problem: problem("check", { message: "Trop long." }) })).hint).toBe(
      "Trop long.",
    );
    // Whether something is online is never guessed.
    for (const error of ["uncertain", "silent"])
      expect(problemWords(card({ problem: problem(error) })).hint).toContain(
        "rien n’est renvoyé avant votre réponse",
      );
    expect(problemWords(card({ problem: problem("un mot nouveau") })).title).toBe(
      "L’envoi a échoué",
    );
  });
});

describe("where a card is", () => {
  it("says it in a few words", () => {
    const label = (more: Partial<Publication>) => cardState(card(more)).label;
    expect(label({})).toBe("Prêt à partir");
    expect(label({ refusals: [missing] })).toBe("À compléter");
    expect(label({ state: "scheduled" })).toBe("Départ imminent");
    expect(label({ state: "scheduled", due_at: "2027-01-05T17:00:00Z" })).toBe("Programmé");
    expect(label({ state: "sent" })).toBe("Mise en ligne en cours");
    expect(label({ state: "published" })).toBe("En ligne");
    // A draft left on Facebook is not online: it is never said to be.
    expect(label({ state: "published", visibility: "draft" })).toBe("Brouillon déposé");
    expect(label({ state: "failed" })).toBe("Pas parti");
  });

  it("says when it is tried again", () => {
    const again = card({
      state: "sending",
      problem: problem("down", { again_at: "2027-01-05T17:00:00Z" }),
    });
    expect(cardState(again).label).toBe("Nouvel essai prévu");
    expect(cardFollow(again)).toMatch(/^Buffer ne répond pas\. Le studio réessaie mardi 5 janvier/);
  });

  it("says that a lost answer is looked for, not sent again", () => {
    const lost = card({
      state: "sending",
      problem: problem("uncertain", { again_at: "2027-01-05T17:00:00Z" }),
    });
    expect(cardState(lost).label).toBe("Vérification en cours");
    expect(cardFollow(lost)).toContain("cherche si la vidéo est arrivée sur X");
  });

  it("shows a change at once, and leaves the rest to the server", () => {
    const wide = { key: "wide", label: "Version 16:9", asset: { id: "w" }, making: false };
    const before = card({ title: "Avant", file_key: "direct" });
    const after = changed(before, { visibility: "private", file_key: "wide" }, [wide] as never);
    expect(after).toMatchObject({ title: "Avant", visibility: "private", file: { id: "w" } });
    expect(changed(before, { due_at: null, thumbnail_at_s: 2 }, []).thumbnail_at_s).toBeUndefined();
  });

  it("can only be changed before it leaves", () => {
    const states = ["draft", "failed", "scheduled", "sending", "sent", "published", "attention"];
    expect(
      states.filter((state) => isEditable(card({ state: state as Publication["state"] }))),
    ).toEqual(["draft", "failed"]);
  });
});

describe("the hour of a card", () => {
  it("goes from the device to the server and back", () => {
    const iso = "2027-01-05T17:30:00.000Z";
    expect(fromLocalInput(toLocalInput(iso))).toBe(iso);
    expect(toLocalInput(null)).toBe("");
    expect(fromLocalInput("")).toBeNull();
    expect(formatWhen(iso)).toMatch(/^mardi 5 janvier à \d\d:30$/);
  });

  it("starts from a full hour, never from one that is about to pass", () => {
    expect(nextHour(Date.parse("2027-01-05T17:20:00Z"))).toBe("2027-01-05T18:00:00.000Z");
    expect(nextHour(Date.parse("2027-01-05T17:55:00Z"))).toBe("2027-01-05T19:00:00.000Z");
  });
});

describe("the one next action", () => {
  it("leads from the accounts to the next episode", () => {
    expect(distributionNext(all([])).action).toBe("connect");
    const start = distributionNext(all([], [account, account]));
    expect([start.action, start.done]).toEqual(["prepare", "L’épisode peut partir sur 2 comptes"]);
    const some = distributionNext(all([card(), card({ network: "youtube", refusals: [missing] })]));
    expect([some.action, some.blocked, some.done]).toEqual(["review", false, "1 envoi prêt sur 2"]);
    expect(some.left).toMatch(/^YouTube demande/); // its name once
    expect(distributionNext(all([card({ refusals: [missing] })])).blocked).toBe(true);
    expect(distributionNext(all([card({ state: "sent" })])).done).toBe("1 envoi en route");
    const over = distributionNext(
      all([card({ state: "published" }), card({ state: "published", network: "tiktok" })]),
    );
    expect([over.action, over.done]).toEqual(["another", "Diffusé sur X et TikTok"]);
  });

  it("names what waits for an answer before what goes on by itself", () => {
    const next = distributionNext(
      all([card({ state: "sent" }), card({ state: "attention", problem: problem("uncertain") })]),
    );
    expect(next).toMatchObject({
      action: null,
      done: "1 envoi vous attend",
      left: "X : le studio ne sait pas si c’est en ligne.",
    });
  });
});

describe("notices and journal", () => {
  it("tells the ends of a sending, not its steps", () => {
    const of = (state: string, network = "tiktok") => publicationNotice({ state, network })?.text;
    expect(of("published")).toBe("TikTok : c’est en ligne");
    expect(of("failed")).toBe("TikTok : l’envoi n’est pas parti");
    expect(of("sending")).toBeUndefined();
    expect(of("published", "")).toBeUndefined();
  });

  it("words the decisions and the states, not the exchanges", () => {
    const line = (kind: string, data: object, actor = "me") =>
      eventWords({ kind, data, actor, at: "" } as never);
    expect(line("decision", { what: "confirmed" })).toBe("Diffusion confirmée");
    expect(line("decision", { what: "changed" }, "claude:me")).toBe("Textes écrits par Claude");
    expect(line("state", { state: "published" })).toBe("En ligne");
    expect(line("exchange", { status: 200 })).toBeNull();
  });
});
