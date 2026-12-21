import assert from "node:assert/strict";
import { execFile } from "node:child_process";
import { existsSync, readFileSync } from "node:fs";
import { resolve } from "node:path";
import test from "node:test";
import { promisify } from "node:util";
import { Miniflare, convertV4MiniflareOptions } from "miniflare";
import { renderDashboard } from "./dashboard.mjs";
import { QUERY, parseRows } from "./admin.mjs";

const root = resolve(import.meta.dirname, "../..");
const config = JSON.parse(readFileSync(new URL("wrangler.jsonc", import.meta.url), "utf8"));

// Run the actual desktop sender on loopback only. No device or user profile is needed.
const client = `
import sys
from iphonedesk import metrics
print(metrics.VERSION, metrics.COLLECTOR_HOST)
client = metrics.Sharing(local_port=int(sys.argv[1]))
client.enable(True)
for regular in (False, True):
    client.submit(client.permission, regular)
    with client._lock:
        worker = client._worker
    if worker is not None:
        worker.join(10)
`;

test("desktop reports travel through workerd, D1 and the private dashboard", async t => {
    const [rate] = config.ratelimits;
    const mf = new Miniflare(convertV4MiniflareOptions({
        host: "127.0.0.1",
        modules: true,
        scriptPath: resolve(import.meta.dirname, config.main),
        compatibilityDate: config.compatibility_date,
        bindings: config.vars,
        d1Databases: [config.d1_databases[0].binding],
        ratelimits: { [rate.name]: { namespace_id: rate.namespace_id, simple: rate.simple } },
        cf: false,
    }));
    t.after(() => mf.dispose());
    const address = await mf.ready;
    const db = await mf.getD1Database("DB");
    const schema = readFileSync(new URL("schema.sql", import.meta.url), "utf8");
    await db.prepare(schema).run();
    const venv = resolve(root, ".venv/Scripts/python.exe");
    const python = existsSync(venv) ? venv : "python";
    const { stdout } = await promisify(execFile)(python, ["-B", "-c", client, address.port],
        { cwd: resolve(root, "app"), timeout: 20_000 });
    const [version, host] = stdout.trim().split(" ");
    assert.ok(config.vars.ALLOWED_VERSIONS.split(",").map(s => s.trim()).includes(version));
    assert.ok(host?.startsWith(config.name + "."));
    assert.match(host, /^[a-z0-9-]+[.][a-z0-9-]+[.]workers[.]dev$/);
    const rows = parseRows([await db.prepare(QUERY).all()]);
    assert.equal(rows.reduce((n, r) => n + r.active, 0), 2);
    assert.equal(rows.reduce((n, r) => n + r.regular, 0), 1);
    assert.ok(renderDashboard(rows).includes("v" + version));
    const endpoint = new URL("/v1/activity", address);
    assert.equal((await fetch(endpoint)).status, 405);
    assert.equal((await fetch(new URL("/dashboard", address))).status, 404);
    await db.prepare("INSERT INTO activity_totals VALUES ('2020-01-01', '1.0.0', 1, 0)").run();
    await (await mf.getWorker()).scheduled({ scheduledTime: Date.now(), cron: config.triggers.crons[0] });
    assert.deepEqual((await db.prepare("SELECT * FROM activity_totals ORDER BY day, version").all()).results, rows);
});
