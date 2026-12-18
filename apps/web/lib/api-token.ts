/**
 * Short-lived HS256 JWT for calls from the console's server to the API.
 * The API verifies it (services/api/deps.py: require_user). Server-side only:
 * API_JWT_SECRET must never reach the browser.
 */
import { SignJWT } from "jose";

export const API_AUDIENCE = "studio-api";

export async function mintApiToken(
  email: string,
  secret: string | undefined = process.env.API_JWT_SECRET,
  ttlSeconds = 300,
): Promise<string> {
  if (!secret || secret.length < 32) {
    throw new Error("API_JWT_SECRET is missing or shorter than 32 characters");
  }
  return new SignJWT({ email })
    .setProtectedHeader({ alg: "HS256" })
    .setSubject(email)
    .setAudience(API_AUDIENCE)
    .setIssuedAt()
    .setExpirationTime(`${ttlSeconds}s`)
    .sign(new TextEncoder().encode(secret));
}
