/** httpOnly cookie holding the API's JWT; only server code and /api/auth/* read it. */
export const SESSION_COOKIE = "antara_session";

/** `exp` of a JWT without verifying it; the API does the real check on every request. */
export function tokenExpiry(token: string): number | null {
  try {
    const payload = token.split(".")[1];
    const json = JSON.parse(atob(payload.replace(/-/g, "+").replace(/_/g, "/")));
    return typeof json.exp === "number" ? json.exp : null;
  } catch {
    return null;
  }
}
