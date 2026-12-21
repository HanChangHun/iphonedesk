import assert from "node:assert/strict";
import test from "node:test";
import { renderDashboard } from "./dashboard.mjs";

const now = new Date("2026-12-21T23:59:59Z");
const today = { day: "2026-12-21", version: "2.0.1", active: 2, regular: 0 };

test("the activity day switches at 09:00 KST and a missing day is distinct from zero repeat use", () => {
  const before = renderDashboard([today], now);
  assert.match(before, /2026-12-22 08:59 KST/);
  assert.match(before, /2026-12-21 UTC/);
  assert.match(before, /<dd>2<\/dd>.*<dd>0<\/dd>.*<dd>0\.0%<\/dd>/s);
  const after = renderDashboard([today], new Date("2026-12-22T00:00:00Z"));
  assert.match(after, /2026-12-22 09:00 KST/);
  assert.match(after, /2026-12-22 UTC · 아직 수신한 보고가 없습니다/);
  assert.equal(after.match(/<dd>—<\/dd>/g).length, 3);
  assert.match(after, /12\.22 화.*?보고 없음.*?12\.21 월.*?<td>0\.0%<\/td>/s);
});

test("daily totals and version shares use weighted counts within each inclusive window", () => {
  const html = renderDashboard([
    today,
    { ...today, version: "2.0.10", active: 4, regular: 2 },
    { ...today, day: "2026-12-15", active: 6, regular: 2 },
    { ...today, day: "2026-12-14", active: 1, regular: 1 },
    { ...today, day: "2026-11-22", active: 1, regular: 1 },
    { ...today, day: "2026-11-21", version: "1.2.3" },
    { ...today, day: "2026-12-22", version: "3.4.5" },
  ], now);
  assert.match(html, /<dd>6<\/dd>.*<dd>2<\/dd>.*<dd>33\.3%<\/dd>/s);
  const [week, month] = html.split('<div class="month">');
  assert.match(week, /2026-12-15 ~ 2026-12-21/);
  assert.match(week, /v2\.0\.10.*v2\.0\.1<\/th>\s*<td>8<\/td><td>2<\/td><td>25\.0%/s);
  assert.match(month, /2026-11-22 ~ 2026-12-21/);
  assert.match(month, /v2\.0\.1<\/th>\s*<td>10<\/td><td>4<\/td><td>40\.0%/);
  assert.doesNotMatch(html, /v1\.2\.3|v3\.4\.5/);
});

test("no reports renders a clear empty state for each period without fabricated counts", () => {
  const html = renderDashboard([], now);
  assert.match(html, /최근 7일 동안 수신한 보고가 없습니다/);
  assert.match(html, /최근 30일 동안 수신한 보고가 없습니다/);
  assert.doesNotMatch(html, /<table|가상 데이터/);
});

test("snapshots are self-contained and expose only the expected fields", () => {
  const html = renderDashboard([{ ...today, extra: "SENSITIVE" }], now, { synthetic: true });
  assert.match(html, /가상 데이터 미리보기/);
  assert.match(html, /default-src 'none'/);
  assert.doesNotMatch(html, /SENSITIVE|<script|<link|https?:|url\(/i);
  assert.throws(() => renderDashboard([today, today], now), /Duplicate/);
  for (const partial of [
    { day: "<script>" }, { version: "1.0.0</th>" }, { active: "1" },
    { regular: -1 }, { regular: 3 }, { active: Number.MAX_VALUE },
  ]) {
    assert.throws(() => renderDashboard([{ ...today, ...partial }], now), /Invalid/);
  }
});
