import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { DatabaseSync } from "node:sqlite";
import test from "node:test";
import worker from "./worker.mjs";

const schema = readFileSync(new URL("./schema.sql", import.meta.url), "utf8");
const midnight = Date.parse("2028-03-01T00:00:00Z");
const endpoint = "https://stats.example/v1/activity";
const report = '{"version":"2.0.1","regular":false}';

function setup(t) {
    const db = new DatabaseSync(":memory:");
    t.after(() => db.close());
    db.exec(schema);
    const keys = [];
    const env = {
        ALLOWED_VERSIONS: "2.0.1, 2.1.0,9999.9999.9999",
        LIMITER: {
            async limit({ key }) {
                keys.push(key);
                return { success: true };
            },
        },
        DB: {
            prepare(sql) {
                const query = db.prepare(sql);
                return {
                    bind(...args) {
                        return {
                            async run() {
                                query.run(...args);
                                return { success: true };
                            },
                        };
                    },
                };
            },
        },
    };
    const rows = () => db.prepare("SELECT * FROM activity_totals ORDER BY day, version")
        .all().map((row) => Object.values(row));
    const clock = t.mock.method(Date, "now", () => midnight);
    const at = (time) => clock.mock.mockImplementation(() => time);
    return { db, env, keys, rows, at };
}

function post(body = report, headers = {}, url = endpoint) {
    const request = new Request(url, {
        method: "POST",
        body,
        duplex: "half",
        headers: {
            "CF-Connecting-IP": "192.0.2.20",
            "Content-Type": "application/json",
            "Content-Length": String(Buffer.byteLength(report)),
        },
    });
    if (typeof body === "string") request.headers.set("Content-Length", String(Buffer.byteLength(body)));
    for (const [name, value] of Object.entries(headers)) {
        if (value === null) request.headers.delete(name);
        else request.headers.set(name, value);
    }
    return request;
}

async function expect(env, request, status) {
    const response = await worker.fetch(request, env);
    assert.equal(response.status, status);
    assert.equal(response.headers.get("Cache-Control"), "no-store");
    assert.equal(response.headers.has("Location"), false);
    assert.equal(await response.text(), "");
}

test("repeated and concurrent reports only change counters for their UTC day and version", async (t) => {
    const { db, env, rows, at } = setup(t);
    at(midnight - 1);
    await expect(env, post(), 204);
    at(midnight);
    const regular = '{"version":"2.0.1","regular":true}';
    await Promise.all([report, regular, regular, report].map((body) => expect(env, post(body), 204)));
    await expect(env, post('{"version":"2.1.0","regular":true}'), 204);
    await expect(env, post('{"version":"9999.9999.9999","regular":false}'), 204);
    db.exec(schema);
    assert.deepEqual(rows(), [
        ["2028-02-29", "2.0.1", 1, 0],
        ["2028-03-01", "2.0.1", 4, 2],
        ["2028-03-01", "2.1.0", 1, 1],
        ["2028-03-01", "9999.9999.9999", 1, 0],
    ]);
    const tables = db.prepare("SELECT name FROM sqlite_schema WHERE type = 'table'").all();
    assert.deepEqual(tables.map((t) => t.name), ["activity_totals"]);
});

test("only the write endpoint accepts requests, without redirects or public reads", async (t) => {
    const { env, rows } = setup(t);
    for (const method of ["GET", "HEAD", "OPTIONS", "PUT", "DELETE"]) {
        await expect(env, new Request(endpoint, { method }), 405);
    }
    for (const path of ["/", "/report", "/v1/activity/", "/v1/activity?x=1"]) {
        await expect(env, post(report, {}, new URL(path, endpoint)), 404);
    }
    await expect(env, post(report, {}, "http://stats.example/v1/activity"), 400);
    assert.deepEqual(rows(), []);
    await expect(env, post(report, {}, "http://127.0.0.1:8787/v1/activity"), 204);
});

test("noncanonical bodies, unapproved versions and unexpected headers are rejected", async (t) => {
    const { env, rows, keys } = setup(t);
    for (const body of [
        "", "{", report + "\n", "\uFEFF" + report, report.replace("2.0.1", "2.0.0"),
        '{"regular":false,"version":"2.0.1"}', '{"version":"2.0.1","regular":null}',
        '{"version":"2.0.1","regular":0}', '{"version":"2.0.1","regular":"true"}',
        '{"version":"2.0.1","id":"private","regular":false}',
        '{"version":"2.0.1","regular":false,"regular":true}',
        '{"version":"2.0.1","regular":false,"day":"2020-01-01"}',
    ]) {
        await expect(env, post(body), 400);
    }
    for (const length of [null, "035", "34", "false", "0", "90000000"]) {
        await expect(env, post(report, { "Content-Length": length }), 400);
    }
    await expect(env, post(report, { "Transfer-Encoding": "chunked" }), 400);
    await expect(env, post(report, { "Content-Encoding": "gzip" }), 415);
    await expect(env, post(report, { "Content-Type": "text/plain" }), 415);
    assert.deepEqual(rows(), []);
    assert.deepEqual(keys, []);
});

test("read across chunks but stop immediately if the stream exceeds the claimed length", async (t) => {
    const { env, rows } = setup(t);
    const chunks = ReadableStream.from([Buffer.from(report.slice(0, 5)), Buffer.from(report.slice(5))]);
    await expect(env, post(chunks), 204);
    let cancelled = false;
    const overflow = new ReadableStream({
        start(controller) {
            controller.enqueue(Buffer.from(report));
            controller.enqueue(new Uint8Array(1024));
        },
        cancel() { cancelled = true; },
    });
    await expect(env, post(overflow), 400);
    assert.equal(cancelled, true);
    assert.deepEqual(rows(), [["2028-03-01", "2.0.1", 1, 0]]);
});

test("rate keys rotate, use the edge header, and rejected reports do not count", async (t) => {
    const { env, rows, keys, at } = setup(t);
    await expect(env, post(), 204);
    at(midnight + 59_999);
    await expect(env, post(report, { "X-Forwarded-For": "192.0.2.21" }), 204);
    await expect(env, post(report, { "CF-Connecting-IP": "2001:db8::1" }), 204);
    at(midnight + 60_000);
    await expect(env, post(), 204);
    assert.equal(keys.length, 4);
    assert.equal(keys[0], keys[1]);
    assert.notEqual(keys[0], keys[2]);
    assert.notEqual(keys[0], keys[3]);
    assert.doesNotMatch(keys.join(" "), /192\.0\.2|2001:db8/);
    env.LIMITER.limit = async () => ({ success: false });
    await expect(env, post(), 429);
    assert.deepEqual(rows(), [["2028-03-01", "2.0.1", 4, 0]]);
});

test("misconfiguration, missing edge data and infrastructure errors fail closed", async (t) => {
    const { env, rows } = setup(t);
    for (const ALLOWED_VERSIONS of [undefined, "", "2.0.1,", "2.0.1,2.0.2-private", "10000.0.1"]) {
        await expect({ ...env, ALLOWED_VERSIONS }, post(), 503);
    }
    await expect(env, post(report, { "CF-Connecting-IP": null, "X-Forwarded-For": "192.0.2.1" }), 503);
    await expect({ ...env, LIMITER: undefined }, post(), 503);
    await expect({ ...env, DB: undefined }, post(), 503);
    env.DB.prepare = () => { throw new Error("sensitive data"); };
    await expect(env, post(), 503);
    assert.deepEqual(rows(), []);
});

test("daily cleanup retains exactly the last 30 UTC days even without traffic", async (t) => {
    const { db, env, rows } = setup(t);
    const insert = db.prepare("INSERT INTO activity_totals VALUES (?, '2.0.1', 1, 0)");
    for (const day of ["2026-01-02", "2028-01-31", "2028-02-01", "2028-03-01"]) insert.run(day);
    await worker.scheduled({ scheduledTime: midnight }, env);
    assert.deepEqual(rows(), [["2028-02-01", "2.0.1", 1, 0], ["2028-03-01", "2.0.1", 1, 0]]);
    await worker.scheduled({ scheduledTime: Date.parse("2028-03-31T00:00:00Z") }, env);
    assert.deepEqual(rows(), []);
});
