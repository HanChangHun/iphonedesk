// Only aggregate values are embedded. Native radio buttons switch periods offline.
const DAY = 86_400_000;
const count = n => n.toLocaleString("ko-KR");
const share = ({ active, regular }) => active ? (regular / active * 100).toFixed(1) + "%" : "—";

function add(total, { active, regular }) {
  total.active += active;
  total.regular += regular;
  if (!Number.isSafeInteger(total.active)) throw new RangeError("Activity count overflow");
}

function timeline(rows, now) {
  const days = new Map();
  for (let i = 0; i < 30; i++) {
    const date = new Date(now.getTime() - i * DAY);
    const day = date.toISOString().slice(0, 10);
    days.set(day, { day, weekday: "일월화수목금토"[date.getUTCDay()], versions: new Map(), active: 0, regular: 0 });
  }
  for (const { day, version, active, regular } of rows) {
    // Treat D1 results as untrusted. No other columns enter the generated file.
    if (typeof day !== "string" || !/^\d{4}-\d{2}-\d{2}$/.test(day) ||
        typeof version !== "string" || !/^\d{1,4}\.\d{1,4}\.\d{1,4}$/.test(version) ||
        !Number.isSafeInteger(active) || !Number.isSafeInteger(regular) || regular < 0 || regular > active) {
      throw new TypeError("Invalid activity row");
    }
    const total = days.get(day);
    if (!total) continue;
    if (total.versions.has(version)) throw new Error("Duplicate activity row");
    total.versions.set(version, { active, regular });
    add(total, { active, regular });
  }
  return [...days.values()];
}

function dailyTable(days) {
  const peak = Math.max(1, ...days.map(d => d.active));
  const body = days.map(({ day, weekday, versions, active, regular }) => {
    const date = day.slice(5).replace("-", ".");
    const label = `<th scope="row"><time datetime="${day}">${date} ${weekday}</time></th>`;
    if (!versions.size) return `<tr>${label}<td colspan="4" class="muted">보고 없음</td></tr>`;
    return `<tr>${label}
      <td aria-hidden="true" class="plot"><div class="bar" style="width:${active / peak * 100}%">
        <div style="width:${active ? regular / active * 100 : 0}%"></div></div></td>
      <td>${count(active)}</td><td>${count(regular)}</td><td>${share({ active, regular })}</td>
    </tr>`;
  }).join("");
  return `<table aria-label="최근 ${days.length}일의 일별 설치 수">
    <thead><tr><th scope="col">날짜</th><th aria-hidden="true"></th>
      <th scope="col"><i></i>활성</th><th scope="col"><i class="solid"></i>반복</th>
      <th scope="col">반복 비율</th></tr></thead><tbody>${body}</tbody>
  </table>`;
}

function versionTable(days) {
  const totals = new Map();
  for (const { versions } of days) {
    for (const [version, row] of versions) {
      if (!totals.has(version)) totals.set(version, { active: 0, regular: 0 });
      add(totals.get(version), row);
    }
  }
  const versions = [...totals.keys()].sort((a, b) => b.localeCompare(a, "en", { numeric: true }));
  const body = versions.map(version => {
    const row = totals.get(version);
    return `<tr><th scope="row">v${version}</th>
      <td>${count(row.active)}</td><td>${count(row.regular)}</td><td>${share(row)}</td></tr>`;
  }).join("");
  return `<table aria-label="최근 ${days.length}일의 버전별 보고 건수">
    <thead><tr><th scope="col">버전</th><th scope="col">활성</th>
      <th scope="col">반복</th><th scope="col">반복 비율</th></tr></thead><tbody>${body}</tbody>
  </table>`;
}

function period(days) {
  const range = `<p class="range">${days.at(-1).day} ~ ${days[0].day} UTC</p>`;
  if (!days.some(d => d.versions.size)) {
    return `${range}<p class="panel empty">최근 ${days.length}일 동안 수신한 보고가 없습니다.</p>`;
  }
  return `${range}<div class="columns">
    <section class="panel"><h2>일별 설치 수</h2>${dailyTable(days)}</section>
    <section class="panel"><h2>버전별 보고 건수</h2>${versionTable(days)}
      <p>선택한 기간의 일별 보고를 합산했습니다. 같은 설치에서 사흘 동안 보고하면 3건으로 셉니다.</p>
    </section>
  </div>`;
}

export function renderDashboard(rows, now = new Date(), { synthetic = false } = {}) {
  const days = timeline(rows, now);
  const today = days[0];
  const reported = today.versions.size > 0;
  const generated = new Date(now.getTime() + 9 * 3_600_000).toISOString().slice(0, 16).replace("T", " ");
  const title = synthetic ? "가상 데이터 미리보기" : "비공개 사용 통계";
  return `<!doctype html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>iPhoneDesk · ${title}</title>
<style>${styles}</style>
</head>
<body>
<main>
  <header>
    <div class="brand">
      <svg width="32" height="32" viewBox="0 0 100 100" aria-hidden="true">
        <path d="M43 86H33A12 12 0 0 1 21 74V26A12 12 0 0 1 33 14H58A12 12 0 0 1 70 26V47" fill="none" stroke-linecap="round" stroke="currentColor" stroke-width="9"/>
        <rect x="37" y="24" width="17" height="6" rx="3" fill="currentColor"/>
        <path d="M49 45L79 66 66.5 66.8 74.3 80.3 67 84.5 59.2 71 52.2 81.3Z" fill="var(--accent)"/>
      </svg>
      iPhoneDesk <span>${title}</span>
    </div>
    <time datetime="${now.toISOString()}">${generated} KST 생성</time>
  </header>
  <section class="overview">
    <h1>오늘의 사용 통계</h1>
    <p>${today.day} UTC · ${reported ? "파일을 만든 시점까지 집계했습니다." : "아직 수신한 보고가 없습니다."}</p>
    <dl>
      <div><dt>활성 설치 수</dt><dd>${reported ? count(today.active) : "—"}</dd></div>
      <div><dt>반복 사용 설치 수</dt><dd>${reported ? count(today.regular) : "—"}</dd></div>
      <div><dt>반복 사용 비율</dt><dd>${share(today)}</dd></div>
    </dl>
    <p>하루에 iPhone 화면을 5분 이상 표시하면 활성 설치로 셉니다. 그중 해당 날짜를 포함해 최근 7일 중 3일 이상 이 기준을 채우면 반복 사용으로 셉니다.</p>
  </section>
  <fieldset>
    <legend>조회 기간</legend>
    <input type="radio" name="period" id="week" checked><label for="week">최근 7일</label>
    <input type="radio" name="period" id="month"><label for="month">최근 30일</label>
    <div class="week">${period(days.slice(0, 7))}</div>
    <div class="month">${period(days)}</div>
  </fieldset>
  <footer>
    <p>집계일은 한국 시각 오전 9시(UTC 자정)에 바뀝니다. 보고가 없는 날에도 앱을 사용한 사람이 있을 수 있습니다.</p>
    <p>통계 공유에 동의한 설치에서 서버에 도착한 보고만 집계합니다. 한 사람이 여러 PC나 설치판과 포터블판을 함께 쓸 수 있어 순사용자 수는 알 수 없습니다.</p>
  </footer>
</main>
</body>
</html>`;
}

const styles = `
:root {
  color-scheme: light dark;
  --bg: #f7f7fc; --surface: #fff; --ink: #17152a; --muted: #605d73; --line: #e5e3ef;
  --accent: #6937ce; --tint: #f0ebff; --bar: #c8b6f6; --button: #fff;
  background: var(--bg); color: var(--ink); font: 15px/1.6 system-ui, "Malgun Gothic", sans-serif;
  font-variant-numeric: tabular-nums; word-break: keep-all; overflow-wrap: anywhere;
}
@media (prefers-color-scheme: dark) {
  :root {
    --bg: #15141e; --surface: #201f2c; --ink: #f4f2ff; --muted: #c0bbd2; --line: #393646;
    --accent: #bb9dff; --tint: #302649; --bar: #60548d; --button: #1c103c;
  }
}
* { box-sizing: border-box; }
body, h1, h2, p, dd, fieldset { margin: 0; }
main { width: min(1080px, 94%); margin: auto; padding: 24px 0; }
header, .brand { display: flex; align-items: center; flex-wrap: wrap; gap: 6px; }
header { justify-content: space-between; color: var(--muted); font-size: .88rem; }
.brand { color: var(--ink); font-weight: 750; font-size: 1.3rem; letter-spacing: -.035em; }
.brand span { margin-left: 6px; color: var(--accent); font-size: .93rem; letter-spacing: normal; }
.panel, .overview { background: var(--surface); border: 1px solid var(--line); border-radius: 18px; padding: clamp(14px, 2.4vw, 26px); }
.overview { margin: 22px 0; }
h1, h2 { letter-spacing: -.03em; font-size: 1.25rem; }
p, .muted, thead { color: var(--muted); font-size: .9rem; }
dl { display: grid; grid-template-columns: repeat(3, 1fr); margin: 22px 0; }
dl div + div { border-left: 1px solid var(--line); padding-left: 10%; }
dt { font-weight: 600; }
dd { font-size: clamp(1.6rem, 4vw, 2.75rem); line-height: 1.25; font-weight: 710; letter-spacing: -.035em; }
dl div:last-child dd { color: var(--accent); }
fieldset { min-width: 0; border: 0; padding: 0; }
legend, input { position: absolute; clip-path: inset(50%); width: 1px; height: 1px; overflow: hidden; }
label { display: inline-block; padding: 8px 16px; border-radius: 10px; font-weight: 600; cursor: pointer; }
label:hover { background: var(--tint); }
input:checked + label { background: var(--accent); color: var(--button); }
input:focus-visible + label { outline: 3px solid var(--accent); outline-offset: 3px; }
#week:checked ~ .month, #month:checked ~ .week { display: none; }
.range { margin: 10px 0 14px; }
.columns { display: grid; grid-template-columns: 1.5fr 1fr; align-items: start; gap: 16px; }
.empty { text-align: center; padding: 46px 12px; }
table { width: 100%; border-collapse: collapse; text-align: right; margin-top: 12px; }
td, th { font-weight: 500; padding: 10px 3px; border-bottom: 1px solid var(--line); }
th:first-child { text-align: left; }
tbody tr:last-child > * { border: none; }
tbody tr:hover { background: var(--tint); }
table + p { margin-top: 12px; }
.plot { width: 37%; padding-inline: 12px; }
i, .bar, .bar div { display: inline-block; border-radius: 4px; background: var(--bar); }
i { width: 10px; height: 10px; margin-right: 5px; }
.bar, .bar div { display: block; height: 14px; }
.solid, .bar div { background: var(--accent); }
footer { margin: 20px 4px; }
@media (max-width: 880px) { .columns { grid-template-columns: 1fr; } }
@media (max-width: 560px) {
  :root { font-size: 14px; }
  dl { display: block; margin: 12px 0; }
  dl div { display: flex; align-items: center; justify-content: space-between; gap: 8px; padding: 6px 0; }
  dl div + div { padding-left: 0; border: 0; }
  .plot { width: 21%; padding-inline: 5px; }
  i { display: none; }
  td, th { font-size: .92rem; }
}
`;
