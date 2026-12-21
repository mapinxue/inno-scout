import { NextRequest, NextResponse } from "next/server";

const API_ORIGIN = (process.env.SCOUT_API_URL || "http://scout:8080").replace(/\/$/, "");
const INTERNAL_TOKEN = (process.env.INTERNAL_API_TOKEN || "").trim();
const SESSION_COOKIE = "inno_scout_session";
const SESSION_MAX_AGE = 60 * 60 * 24 * 7;

async function proxy(
  req: NextRequest,
  context: { params: Promise<{ path: string[] }> },
): Promise<NextResponse> {
  const { path } = await context.params;
  const joinedPath = path.join("/");
  const search = req.nextUrl.search || "";
  const targetUrl = `${API_ORIGIN}/api/${joinedPath}${search}`;

  const headers = new Headers();
  const contentType = req.headers.get("content-type");
  if (contentType) headers.set("content-type", contentType);
  const authorization = req.headers.get("authorization");
  if (authorization) headers.set("authorization", authorization);
  if (INTERNAL_TOKEN) headers.set("x-internal-token", INTERNAL_TOKEN);

  const sessionCookie = req.cookies.get(SESSION_COOKIE)?.value;
  if (sessionCookie) {
    headers.set("x-session-token", sessionCookie);
  }

  const hasBody = req.method !== "GET" && req.method !== "HEAD";
  const reqBuf = hasBody ? await req.arrayBuffer() : null;
  const body = reqBuf && reqBuf.byteLength > 0 ? new Uint8Array(reqBuf) : undefined;

  try {
    const upstream = await fetch(targetUrl, {
      method: req.method,
      headers,
      body,
      cache: "no-store",
    });

    const respBytes = await upstream.arrayBuffer();
    const isAuthTokenRoute =
      joinedPath === "auth/login" || joinedPath === "auth/verify-2fa";

    // 登录 / 2FA 校验成功时：将 session_token 写入 HttpOnly Cookie 并从 JSON 中剥离
    if (isAuthTokenRoute && upstream.ok) {
      try {
        const respText = new TextDecoder().decode(respBytes);
        const data = JSON.parse(respText) as Record<string, unknown>;
        const sessionToken =
          typeof data.session_token === "string" ? data.session_token : null;
        if (sessionToken) {
          delete data.session_token;
          const res = NextResponse.json(data, { status: upstream.status });
          res.cookies.set(SESSION_COOKIE, sessionToken, {
            httpOnly: true,
            sameSite: "lax",
            secure: process.env.COOKIE_SECURE === "true",
            path: "/",
            maxAge: SESSION_MAX_AGE,
          });
          return res;
        }
      } catch {
        // fall through to raw response
      }
    }

    const respHeaders = new Headers();
    const upstreamType = upstream.headers.get("content-type");
    if (upstreamType) respHeaders.set("content-type", upstreamType);
    const upstreamDisposition = upstream.headers.get("content-disposition");
    if (upstreamDisposition) respHeaders.set("content-disposition", upstreamDisposition);
    const upstreamLength = upstream.headers.get("content-length");
    if (upstreamLength) respHeaders.set("content-length", upstreamLength);

    const res = new NextResponse(respBytes, {
      status: upstream.status,
      headers: respHeaders,
    });

    if (joinedPath === "auth/logout" || upstream.status === 401) {
      res.cookies.delete(SESSION_COOKIE);
    }

    return res;
  } catch (err) {
    return NextResponse.json(
      { detail: `无法连接后端巡查服务: ${err instanceof Error ? err.message : String(err)}` },
      { status: 502 },
    );
  }
}

export const GET = proxy;
export const POST = proxy;
export const PUT = proxy;
export const DELETE = proxy;
