import assert from "node:assert/strict";
import { existsSync, readFileSync } from "node:fs";
import test from "node:test";
import { accountId, parseRows, QUERY, remoteConfig } from "./admin.mjs";

const id = "1".repeat(32);
const other = "2".repeat(32);
const user = { loggedIn: true, accounts: [{ id }] };
const db = { name: "iphonedesk-activity", uuid: "00000000-0000-0000-0000-000000000001" };

test("an implicit account must be unique, explicit selection must be accessible", () => {
    const multiple = { ...user, accounts: [...user.accounts, { id: other }] };
    assert.equal(accountId(user), id);
    assert.equal(accountId(multiple, other), other);
    assert.throws(() => accountId(multiple));
    assert.throws(() => accountId(user, other));
    assert.throws(() => accountId({ ...user, loggedIn: false }, id));
});

test("a failed query must never appear as an empty dashboard", () => {
    for (const response of [null, [], [{}], [{ success: false, results: [] }], [{ success: true }]]) {
        assert.throws(() => parseRows(response));
    }
    assert.deepEqual(parseRows([{ success: true, results: [] }]), []);
});

function fake(t, present) {
    const calls = [];
    let file;
    t.after(() => assert.ok(file && !existsSync(file)));
    function run(args, json) {
        if (args[0] === "whoami") return user;
        assert.equal(args.at(-2), "--config");
        file = args.at(-1);
        const config = JSON.parse(readFileSync(file, "utf8"));
        assert.equal(config.account_id, id);
        assert.equal(config.observability.enabled, false);
        assert.equal(config.logpush, false);
        assert.equal(config.preview_urls, false);
        assert.deepEqual(config.triggers.crons, ["0 0 * * *"]);
        assert.deepEqual(Object.keys(config.vars), ["ALLOWED_VERSIONS"]);
        const action = args[0] === "deploy" ? "deploy" : args[1];
        calls.push(action);
        if (action === "list") return present ? [db] : [];
        if (action === "create") {
            assert.ok(args.includes("--no-update-config"));
            assert.equal(args[2], db.name);
            present = true;
            return;
        }
        assert.equal(config.d1_databases[0].database_id, db.uuid);
        if (action === "deploy") return;
        assert.equal(action, "execute");
        assert.ok(args.includes("--remote"));
        const sql = args[args.indexOf("--command") + 1];
        if (json) {
            assert.equal(sql, QUERY);
            return [{ success: true, results: [] }];
        }
        assert.match(sql, /^CREATE TABLE IF NOT EXISTS activity_totals/);
    }
    return { calls, run };
}

test("dashboard never creates resources, deploys, or writes data", t => {
    const { calls, run } = fake(t, true);
    assert.deepEqual(remoteConfig(false, run, id), []);
    assert.deepEqual(calls, ["list", "execute"]);
});

test("missing remote DB fails the dashboard without writing anything", t => {
    const { calls, run } = fake(t, false);
    assert.throws(() => remoteConfig(false, run, id), /No iPhoneDesk/);
    assert.deepEqual(calls, ["list"]);
});

test("deploy looks up the D1 ID after creation and provisions before deploying", t => {
    for (const present of [true, false]) {
        const { calls, run } = fake(t, present);
        remoteConfig(true, run, id);
        assert.deepEqual(calls, ["list", ...present ? [] : ["create", "list"], "execute", "execute", "deploy"]);
    }
});
