import { jwtVerify } from "jose";
import { describe, expect, it } from "vitest";
import { API_AUDIENCE, mintApiToken } from "./api-token";

const SECRET = "s".repeat(40);

describe("mintApiToken", () => {
  it("mints a short HS256 token the API can verify", async () => {
    const token = await mintApiToken("creator@example.com", SECRET, 60);
    const { payload, protectedHeader } = await jwtVerify(token, new TextEncoder().encode(SECRET), {
      audience: API_AUDIENCE,
    });
    expect(protectedHeader.alg).toBe("HS256");
    expect(payload.sub).toBe("creator@example.com");
    expect(payload.email).toBe("creator@example.com");
    expect((payload.exp ?? 0) - (payload.iat ?? 0)).toBe(60);
  });

  it("refuses a missing or weak secret", async () => {
    await expect(mintApiToken("a@b.c", undefined)).rejects.toThrow(/API_JWT_SECRET/);
    await expect(mintApiToken("a@b.c", "short")).rejects.toThrow(/API_JWT_SECRET/);
  });
});
