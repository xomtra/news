// @ts-check
// Worker xomtra-news (ADR 075 §8): serves the signed news file and counts one download
// a day per installation without any identifier.
//
// Privacy rules this file must keep (SECURITY.md):
// - No console.* at all; observability and Logpush are off in wrangler.jsonc.
// - Analytics Engine gets exactly two blobs (version, edition) and one double (1).
//   Never the IP address, the cf object, other headers or the URL.
// - The client IP is used only as the in-memory key of the rate limiter.
import RELEASES from "../releases.txt";
import { rollup } from "./rollup.js";

export const FEED = "/v1/feed.json";
export const SIGNATURE = "/v1/feed.json.minisig";
export const UA =
  /^xomtra\/(\d+\.\d+\.\d+(?:-[0-9A-Za-z.]+)?) \((addon|compose|compose-light)\)$/;
const MAX_UA = 96;

const TYPES = {
  [FEED]: "application/json; charset=utf-8",
  [SIGNATURE]: "text/plain; charset=utf-8",
};

/** Versions listed in releases.txt; anything else is counted as "other". */
export function releases(text = RELEASES) {
  return new Set(
    text
      .split("\n")
      .map((line) => line.replace(/#.*/, "").trim())
      .filter(Boolean),
  );
}
const KNOWN = releases();

/** The (version, edition) to count, or null when the request must not be counted. */
export function countable(request, known = KNOWN) {
  if (request.method !== "GET") return null;
  if (request.headers.get("X-Xomtra-Count") !== "1") return null;
  const ua = request.headers.get("User-Agent") ?? "";
  if (ua.length > MAX_UA) return null;
  const match = UA.exec(ua);
  if (!match) return null;
  return { version: known.has(match[1]) ? match[1] : "other", edition: match[2] };
}

function plain(status, text, extra = {}) {
  return new Response(text + "\n", {
    status,
    headers: { "Content-Type": "text/plain; charset=utf-8", ...security(), ...extra },
  });
}

function security() {
  return {
    "Cache-Control": "no-store",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'",
  };
}

/** Within the limit, or the limiter is not bound (tests, local dev). Fails open: the
 * file is public and signed, a limiter outage must not take it down. */
async function withinLimit(request, env) {
  if (!env.RATE_LIMITER) return true;
  const ip = request.headers.get("CF-Connecting-IP");
  if (!ip) return true;
  try {
    const { success } = await env.RATE_LIMITER.limit({ key: ip });
    return success;
  } catch {
    return true;
  }
}

export async function handleFetch(request, env) {
  const url = new URL(request.url);
  const type = TYPES[url.pathname];
  if (!type || url.search) return plain(404, "Not found");
  if (request.method !== "GET" && request.method !== "HEAD") {
    return plain(405, "Method not allowed", { Allow: "GET, HEAD" });
  }
  if (!(await withinLimit(request, env))) {
    return plain(429, "Too many requests", { "Retry-After": "60" });
  }
  // A fresh request without the client's headers: no conditional requests, no ranges.
  const asset = await env.ASSETS.fetch(new Request(new URL(url.pathname, url.origin)));
  if (asset.status !== 200) return plain(503, "News not published yet");
  const body = await asset.arrayBuffer();
  // Only our headers: no ETag, Last-Modified or cookies the client could echo back.
  const response = new Response(request.method === "HEAD" ? null : body, {
    status: 200,
    headers: { "Content-Type": type, "Content-Length": String(body.byteLength), ...security() },
  });
  if (url.pathname === FEED) {
    const point = countable(request);
    if (point && env.NEWS_COUNTS) {
      try {
        env.NEWS_COUNTS.writeDataPoint({ blobs: [point.version, point.edition], doubles: [1] });
      } catch {
        // The count is an estimate; never fail the download because of it.
      }
    }
  }
  return response;
}

export default {
  fetch: handleFetch,
  async scheduled(controller, env, ctx) {
    ctx.waitUntil(rollup(env, new Date(controller.scheduledTime)));
  },
};
