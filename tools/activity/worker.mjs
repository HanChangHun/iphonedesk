// Write-only counterpart to tools/connection_stats.py. The owner queries D1 directly.
const COUNT = `
    INSERT INTO activity_totals (day, version, active, regular) VALUES (?, ?, 1, ?)
    ON CONFLICT (day, version) DO UPDATE SET
        active = active + 1, regular = regular + excluded.regular`;
const PRUNE = "DELETE FROM activity_totals WHERE day < ?";
const DAY_MS = 86_400_000;

function utcDay(time) {
    return new Date(time).toISOString().slice(0, 10);
}

function reply(status) {
    return new Response(null, { status, headers: { "Cache-Control": "no-store" } });
}

// Only accept exact bytes the client can produce. No extra fields, duplicate keys,
// arbitrary version strings, or user-supplied timestamps and counters.
function candidates(versions, length) {
    const bodies = new Map();
    for (const item of versions.split(",")) {
        const version = item.trim();
        if (!/^\d{1,4}\.\d{1,4}\.\d{1,4}$/.test(version)) {
            throw new Error("Invalid ALLOWED_VERSIONS");
        }
        for (const regular of [false, true]) {
            const body = JSON.stringify({ version, regular });
            if (String(body.length) === length) {
                bodies.set(body, [version, Number(regular)]);
            }
        }
    }
    return bodies;
}

async function readBody(stream, size) {
    let body = "";
    for await (const bytes of stream) {
        // Even with a false Content-Length, never assemble more than 44 bytes.
        if (body.length + bytes.length > size) return null;
        body += String.fromCharCode(...bytes);
    }
    return body.length === size ? body : null;
}

async function limitKey(ip, time) {
    // Cloudflare sees the source address. Give only a rotating minute bucket to
    // its approximate rate limiter. Neither IP nor bucket goes to D1.
    const bytes = new TextEncoder().encode(`${Math.floor(time / 60_000)}:${ip}`);
    const digest = await crypto.subtle.digest("SHA-256", bytes);
    return btoa(String.fromCharCode(...new Uint8Array(digest)));
}

async function collect(request, env) {
    const received = Date.now();
    const url = new URL(request.url);
    const local = ["localhost", "127.0.0.1", "[::1]"].includes(url.hostname);
    if (url.protocol !== "https:" && !local) return reply(400);
    if (url.href !== url.origin + "/v1/activity") return reply(404);
    if (request.method !== "POST") return reply(405);
    const headers = request.headers;
    if (headers.get("Content-Type") !== "application/json" || headers.has("Content-Encoding")) {
        return reply(415);
    }
    const length = headers.get("Content-Length");
    const bodies = candidates(env.ALLOWED_VERSIONS, length);
    if (!bodies.size || !request.body || headers.has("Transfer-Encoding")) return reply(400);
    const report = bodies.get(await readBody(request.body, Number(length)));
    if (!report) return reply(400);

    const ip = headers.get("CF-Connecting-IP");
    if (!ip || ip.length > 45) return reply(503);
    const limit = await env.LIMITER.limit({ key: await limitKey(ip, received) });
    if (limit.success !== true) return reply(429);

    const result = await env.DB.prepare(COUNT).bind(utcDay(received), ...report).run();
    return reply(result.success === true ? 204 : 503);
}

export default {
    async fetch(request, env) {
        try {
            return await collect(request, env);
        } catch {
            // Keep request data and internal errors out of responses and application logs.
            return reply(503);
        }
    },

    async scheduled(controller, env) {
        // Run even on quiet days. The window includes the current UTC day.
        const cutoff = utcDay(controller.scheduledTime - 29 * DAY_MS);
        const result = await env.DB.prepare(PRUNE).bind(cutoff).run();
        if (!result.success) throw new Error("Activity cleanup failed");
    },
};
