import { describe, expect, it } from "vitest";
import { ACCOUNT_STATE, type Service, listed, quotaText, serviceProblem } from "./distribution";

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
