import { cookies } from "next/headers";
import { redirect } from "next/navigation";
import type { ProjectRecord } from "@/types/patrol";

const API_ORIGIN = (process.env.SCOUT_API_URL || "http://scout:8080").replace(/\/$/, "");
const INTERNAL_TOKEN = (process.env.INTERNAL_API_TOKEN || "").trim();
const SESSION_COOKIE = "inno_scout_session";

export interface AuthMe {
  username: string;
  role: string;
  is_admin: boolean;
  totp_enabled: boolean;
}

export interface ServerFetchOptions {
  redirectOnUnauthorized?: boolean;
}

/**
 * Server-side fetch helper for App Router Server Components.
 * Reads the session cookie from the incoming request and forwards it to the
 * backend API together with the optional internal service token.
 */
export async function serverFetchJson<T>(
  apiPath: string,
  opts?: ServerFetchOptions,
): Promise<T | null> {
  const redirectOnUnauthorized = opts?.redirectOnUnauthorized !== false;
  const cookieStore = await cookies();
  const sessionToken = cookieStore.get(SESSION_COOKIE)?.value;

  if (!sessionToken && redirectOnUnauthorized) {
    redirect("/login");
  }

  const headers = new Headers();
  if (INTERNAL_TOKEN) headers.set("x-internal-token", INTERNAL_TOKEN);
  if (sessionToken) headers.set("x-session-token", sessionToken);

  let res: Response;
  try {
    res = await fetch(`${API_ORIGIN}${apiPath}`, {
      headers,
      cache: "no-store",
    });
  } catch {
    // Backend momentarily unreachable: degrade gracefully during render.
    return null;
  }

  if (res.status === 401 && redirectOnUnauthorized) {
    redirect("/login");
  }

  if (!res.ok) {
    return null;
  }

  try {
    return (await res.json()) as T;
  } catch {
    return null;
  }
}

interface AuthMeResponse {
  user?: AuthMe;
  username?: string;
  role?: string;
  is_admin?: boolean;
  totp_enabled?: boolean;
}

interface ProjectsResponse {
  projects?: ProjectRecord[];
}

export interface DashboardShellData {
  user: AuthMe | null;
  projects: ProjectRecord[];
}

/**
 * Loads the current user and project list in parallel for the dashboard shell.
 */
export async function getDashboardShellData(): Promise<DashboardShellData> {
  const [meRaw, projectsRaw] = await Promise.all([
    serverFetchJson<AuthMeResponse>("/api/auth/me"),
    serverFetchJson<ProjectsResponse>("/api/projects"),
  ]);

  let user: AuthMe | null = null;
  if (meRaw) {
    const source = meRaw.user ?? meRaw;
    if (typeof source.username === "string") {
      user = {
        username: source.username,
        role: typeof source.role === "string" ? source.role : "member",
        is_admin:
          typeof source.is_admin === "boolean"
            ? source.is_admin
            : source.role === "admin",
        totp_enabled: Boolean(source.totp_enabled),
      };
    }
  }

  const projects = Array.isArray(projectsRaw?.projects)
    ? projectsRaw.projects
    : Array.isArray(projectsRaw)
      ? (projectsRaw as unknown as ProjectRecord[])
      : [];

  return { user, projects };
}
