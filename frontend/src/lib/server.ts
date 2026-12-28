import { cookies } from "next/headers";
import type { User } from "./api";

const backend = process.env.BACKEND_URL ?? "http://localhost:8000";

/** The logged-in user, or null. Every API route checks the session again on its own. */
export async function getUser(): Promise<User | null> {
  const session = (await cookies()).get("jobpilot_session");
  if (!session) return null;
  const response = await fetch(`${backend}/api/auth/me`, {
    headers: { cookie: `jobpilot_session=${session.value}` },
    cache: "no-store",
  });
  if (response.status === 401) return null;
  if (!response.ok) throw new Error(`The API answered with ${response.status}`);
  return response.json();
}
