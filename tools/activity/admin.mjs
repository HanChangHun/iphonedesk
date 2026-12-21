// Administration runs on the publisher's machine, never in the Worker or desktop app.
import { execFileSync } from "node:child_process";
import { mkdirSync, readFileSync, renameSync, rmSync, writeFileSync } from "node:fs";
import { homedir } from "node:os";
import { join } from "node:path";
import { randomUUID } from "node:crypto";
import { renderDashboard } from "./dashboard.mjs";

const root = import.meta.dirname;
const template = JSON.parse(readFileSync(join(root, "wrangler.jsonc"), "utf8"));
const database = template.d1_databases[0].database_name;
export const QUERY = `SELECT day, version, active, regular FROM activity_totals
    WHERE day BETWEEN date('now', '-29 days') AND date('now')
    ORDER BY day, version`;

export function parseRows(response) {
    if (!Array.isArray(response) || response.length !== 1 ||
        response[0]?.success !== true || !Array.isArray(response[0].results)) {
        throw new Error("D1 did not return a complete report.");
    }
    return response[0].results;
}

function wrangler(args, json = false) {
    // Keep credentials in Wrangler. Only capture machine-readable output.
    const result = execFileSync(process.execPath, [
        join(root, "node_modules/wrangler/bin/wrangler.js"), ...args, ...(json ? ["--json"] : []),
    ], {
        cwd: root,
        windowsHide: true,
        env: { ...process.env, CI: "true", WRANGLER_SEND_METRICS: "false", WRANGLER_HIDE_BANNER: "true" },
        stdio: ["ignore", json ? "pipe" : "inherit", "inherit"],
        encoding: "utf8",
    });
    if (json) return JSON.parse(result);
}

export function accountId(user, selected) {
    const accounts = user.accounts ?? [];
    const id = selected || (accounts.length === 1 && accounts[0].id);
    if (!user.loggedIn || !/^[a-f0-9]{32}$/.test(id) || !accounts.some(a => a.id === id)) {
        throw new Error("Select one accessible account with CLOUDFLARE_ACCOUNT_ID.");
    }
    return id;
}

export function remoteConfig(deploy, run = wrangler, selected = process.env.CLOUDFLARE_ACCOUNT_ID) {
    const config = structuredClone(template);
    config.account_id = accountId(run(["whoami"], true), selected);
    const file = join(root, ".wrangler-" + randomUUID() + ".json");
    const write = () => writeFileSync(file, JSON.stringify(config), { mode: 0o600 });
    const invoke = (args, json) => run([...args, "--config", file], json);
    const lookup = () => invoke(["d1", "list"], true).find(item => item.name === database);
    try {
        write();
        let db = lookup();
        if (!db && deploy) {
            invoke(["d1", "create", database, "--no-update-config"]);
            db = lookup();
        }
        if (!db || !/^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i.test(db.uuid)) {
            throw new Error("No iPhoneDesk activity database found in this account.");
        }
        config.d1_databases[0].database_id = db.uuid;
        write();
        const command = ["d1", "execute", "DB", "--remote"];
        if (deploy) {
            const schema = readFileSync(join(root, "schema.sql"), "utf8");
            invoke([...command, "--command", schema, "--yes"]);
        }
        const rows = parseRows(invoke([...command, "--command", QUERY], true));
        if (deploy) invoke(["deploy", "--no-autoconfig"]);
        return rows;
    } finally {
        rmSync(file, { force: true });
    }
}

function demoRows(now) {
    const rows = [];
    for (let age = 0; age < 30; age++) {
        if (age === 4 || age === 18) continue;
        const day = new Date(now.getTime() - age * 86400000).toISOString().slice(0, 10);
        const active = 36 - age + (age * 7 % 9);
        rows.push({ day, version: "2.0.1", active, regular: Math.floor(active * (0.46 - age / 100)) });
        if (age < 6) rows.push({ day, version: "2.0.2", active: 12 - age * 2, regular: 6 - age });
    }
    return rows;
}

function main(command) {
    if (!["dashboard", "demo", "deploy"].includes(command)) {
        throw new Error("Choose dashboard, demo, or deploy.");
    }
    const synthetic = command === "demo";
    const rows = synthetic ? null : remoteConfig(command === "deploy");
    const now = new Date();
    const html = renderDashboard(rows ?? demoRows(now), now, { synthetic });
    const dir = join(process.env.LOCALAPPDATA || homedir(), "iPhoneDesk-activity");
    mkdirSync(dir, { recursive: true, mode: 0o700 });
    const output = join(dir, synthetic ? "demo.html" : "dashboard.html");
    const temp = output + "." + randomUUID();
    try {
        writeFileSync(temp, html, { flag: "wx", mode: 0o600 });
        renameSync(temp, output);
    } finally {
        rmSync(temp, { force: true });
    }
    console.log(output);
}

if (import.meta.main) {
    try {
        main(process.argv[2]);
    } catch (error) {
        console.error(error.status ? "Wrangler failed. Check the account, permissions and npm run login." : error.message);
        process.exitCode = 1;
    }
}
