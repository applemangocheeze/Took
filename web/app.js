/* Took 프론트 (HTML·CSS·JS만 사용) — 채연 Figma 'UI 최종' 화면 기준
 * 화면 주소: #/ 홈 · #/new 새 프로젝트 · #/join/코드 입장 · #/demo 데모 방 · #/r/방id/(invite|plan|roles|materials|check|compose)
 */
const $ = (sel, el = document) => el.querySelector(sel);
const $$ = (sel, el = document) => [...el.querySelectorAll(sel)];
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const STEPS = ["조사 계획", "역할 분담", "자료 수집", "자료 점검", "발표 구성"];
const STEP_PATH = ["plan", "roles", "materials", "check", "compose"];
const ISSUE_BAD = ["조사 누락", "근거 부족", "관점 누락"];
const HEADLINE = {
  "조사 누락": "아직 조사된 자료가 부족해요.", "근거 부족": "추가로 확인할 근거가 부족해요.",
  "관점 누락": "다른 관점의 자료가 필요해요.", "자료 주의": "최신 정보인지 확인이 필요해요.", "출처 확인": "출처를 확인할 자료가 있어요.",
};

// ── 이 브라우저에 저장: 내 이름, 내가 들어간 방 ──
const store = {
  get name() { return localStorage.getItem("took_name") || ""; },
  set name(v) { localStorage.setItem("took_name", v); },
  get token() { return localStorage.getItem("took_token") || ""; },
  set token(v) { localStorage.setItem("took_token", v); },
  logout() { ["took_token", "took_name", "took_members"].forEach((k) => localStorage.removeItem(k)); },
  get members() { try { return JSON.parse(localStorage.getItem("took_members") || "{}"); } catch { return {}; } },
  setMember(roomId, memberId) { const m = store.members; m[roomId] = memberId; localStorage.setItem("took_members", JSON.stringify(m)); },
  removeMember(roomId) { const m = store.members; delete m[roomId]; localStorage.setItem("took_members", JSON.stringify(m)); },
};

let ROOM = null;   // 지금 보고 있는 방 id
let DASH = null;   // 그 방 대시보드 데이터

async function api(method, path, body, isForm = false) {
  const headers = {};
  const mid = ROOM && store.members[ROOM];
  if (mid) headers["X-Member-Id"] = mid;
  if (store.token) headers["X-User-Token"] = store.token;
  if (body && !isForm) headers["Content-Type"] = "application/json";
  const res = await fetch(path, { method, headers, body: body ? (isForm ? body : JSON.stringify(body)) : undefined });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    const msg = data?.detail?.message || data?.detail;
    throw new Error(typeof msg === "string" ? msg : "잠시 후 다시 시도해 주세요");
  }
  return data;
}

function toast(msg) {
  const t = document.createElement("div");
  t.className = "toast"; t.textContent = msg;
  document.body.appendChild(t);
  setTimeout(() => t.remove(), 2600);
}
const fmtDate = (d) => { if (!d) return "-"; const x = new Date(d); return `${x.getMonth() + 1}월 ${x.getDate()}일`; };
const fmtDot = (d) => (d ? d.replaceAll("-", ".") : "날짜 없음");
const fmtSpace = (d) => (d ? d.split("-").join(". ") : "-");
const dday = (n) => (n == null ? "" : n > 0 ? `D-${n}` : n === 0 ? "D-DAY" : `D+${-n}`);
const initial = (name) => esc((name || "?").length >= 2 ? name.slice(-2, -1) : name || "?");
const stateCls = (st) => ({ "양호": "ok", "확인 필요": "warn", "보완 필요": "bad" }[st] || "gray");
const issueCls = (t) => (ISSUE_BAD.includes(t) ? "bad" : "warn");
const inviteUrl = (code) => `${location.origin}${location.pathname}#/join/${code}`;
const kindOf = (m) => m.kind || { link: "웹", capture: "이미지", pdf: "PDF", memo: "메모" }[m.inputType] || m.inputType;
const typeTag = (m) => `<span class="tag">${esc(kindOf(m))}</span>`;
const go = (hash) => { location.hash = hash; };
function relTime(iso) {
  const d = new Date(iso), now = new Date();
  const day = new Date(now.getFullYear(), now.getMonth(), now.getDate()) - new Date(d.getFullYear(), d.getMonth(), d.getDate());
  const t = d.toLocaleTimeString("ko-KR", { hour: "numeric", minute: "2-digit" });
  return day === 0 ? `오늘 ${t}` : day === 86400000 ? `어제 ${t}` : `${d.getMonth() + 1}월 ${d.getDate()}일 ${t}`;
}

// ── 모달·패널 ──
function openLayer(html, { panel = false, onClose } = {}) {
  const layer = $("#layer");
  layer.innerHTML = panel
    ? `<div class="dim" data-close></div><div class="panel">${html}</div>`
    : `<div class="dim" data-close-out><div>${html}</div></div>`;
  layer._onClose = onClose;
  layer.onclick = (e) => {
    if (e.target.matches("[data-close]") || e.target.matches("[data-close-out]") || e.target.closest("[data-x]")) closeLayer();
  };
}
function closeLayer() {
  const layer = $("#layer"), cb = layer._onClose;
  layer.innerHTML = ""; layer._onClose = null;
  if (cb) cb();
  if (pendingRefresh) { pendingRefresh = false; route(true); }
}
function closeLayerQuiet() { const l = $("#layer"); l.innerHTML = ""; l._onClose = null; }
const layerOpen = () => !!$("#layer").innerHTML;
function progressModal(title, sub, foot = "Took 정리 중 · · ·") {
  openLayer(`<div class="modal"><div class="badge">✦</div><h3>${esc(title)}</h3><p class="muted small">${esc(sub)}</p>
    <div class="bar"><i></i></div><p class="tiny">${esc(foot)}</p></div>`);
  $("#layer").onclick = null;
}

// 로고(자료 점검 아이콘)의 문서 선만 — 배경 없이 진한 주황 선으로
const LOGO_LINES = `<svg viewBox="20 15 45 53" fill="none" stroke="#F46B45" stroke-width="4" stroke-linecap="round" stroke-linejoin="round">
  <path d="M62 31V30L50 18H23V65H62V31ZM50 18V31H62M31 38H50M31 56H50"/><path d="M32 47H33.2M49 47H47.8M39.3 47H41.7"/></svg>`;
// ── 들어가기: 이름 + 비밀번호 (when2meet처럼 — 처음이면 만들어지고, 다른 기기에서도 같은 걸로 들어옴) ──
function askName() {
  return new Promise((resolve) => {
    if (store.token && store.name) return resolve(store.name);
    openLayer(`<div class="modal"><div class="badge logo-badge">${LOGO_LINES}</div><h3>Took 들어가기</h3>
      <p class="muted small">처음이면 이 이름과 비밀번호로 새로 만들어져요.<br>다른 기기에서도 같은 이름·비밀번호로 들어오면 내 프로젝트가 그대로 보여요.</p>
      <input class="input" id="nmIn" placeholder="이름 (예: 김숭실)" value="${esc(store.name)}" maxlength="20" autocomplete="username" style="margin:20px 0 10px;text-align:center">
      <input class="input" id="pwIn" type="password" placeholder="비밀번호 (4자 이상)" autocomplete="current-password" style="margin:0 0 8px;text-align:center">
      <p class="tiny" id="lgErr" style="color:var(--bad);min-height:18px;margin:0 0 6px"></p>
      <button class="btn block" id="nmOk">들어가기</button>
      <p class="tiny" style="margin-top:12px">이름은 다른 사람과 겹칠 수 없어요. 비밀번호를 잊지 않게 해 주세요.</p></div>`);
    $("#layer").onclick = null;
    const ok = async () => {
      const name = $("#nmIn").value.trim(), password = $("#pwIn").value;
      if (!name) return ($("#lgErr").textContent = "이름을 적어 주세요");
      if (password.length < 4) return ($("#lgErr").textContent = "비밀번호는 4자 이상으로 적어 주세요");
      $("#nmOk").disabled = true;
      try {
        const r = await api("POST", "/auth", { name, password, memberIds: Object.values(store.members).filter(Boolean) });
        store.token = r.token; store.name = r.name;
        r.memberships.forEach((m) => store.setMember(m.roomId, m.memberId));
        $$("[data-me]").forEach((el) => (el.innerHTML = `<span class="avatar">${initial(r.name)}</span><span class="lbl">${esc(r.name)}</span><span class="plan-pill lbl ${USER_PLAN}" data-plan>${USER_PLAN === "pro" ? "Pro" : "Free"}</span>`));
        closeLayerQuiet(); toast(r.isNew ? `환영해요, ${r.name} 님! 계정을 만들었어요` : `다시 오셨네요, ${r.name} 님`);
        resolve(r.name);
      } catch (e) { $("#lgErr").textContent = e.message; $("#nmOk").disabled = false; }
    };
    $("#nmOk").onclick = ok;
    // 주의: 핸들러가 false를 돌려주면 브라우저가 글자 입력을 막음 → 꼭 { } 로 감싸기
    $("#nmIn").onkeydown = (e) => { if (e.key === "Enter" && !e.isComposing) $("#pwIn").focus(); };
    $("#pwIn").onkeydown = (e) => { if (e.key === "Enter") ok(); };
    (store.name ? $("#pwIn") : $("#nmIn")).focus();
  });
}
function askLogout() {
  openLayer(`<div class="modal"><div class="badge">↩</div><h3>로그아웃할까요?</h3>
    <p class="muted small">${esc(store.name)} 님의 이름과 비밀번호로 언제든 다시 들어올 수 있어요.</p>
    <div class="row" style="justify-content:center;margin-top:24px"><button class="btn" id="loOk" style="width:140px">로그아웃</button><button class="btn ghost" data-x style="width:90px">취소</button></div></div>`);
  $("#loOk").onclick = () => { store.logout(); location.hash = "#/"; location.reload(); };
}

// ── 실시간 공유 (웹소켓) ──
let ws = null, wsRoom = null, pendingRefresh = false, refreshTimer = null;
function connectWs(roomId) {
  if (wsRoom === roomId && ws && ws.readyState <= 1) return;
  if (ws) ws.close();
  wsRoom = roomId;
  ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws/rooms/${roomId}`);
  ws.onopen = () => { ws._ping = setInterval(() => ws.readyState === 1 && ws.send("ping"), 25000); };
  ws.onclose = () => { clearInterval(ws?._ping); if (wsRoom === roomId) setTimeout(() => wsRoom === roomId && connectWs(roomId), 3000); };
  ws.onmessage = () => {
    clearTimeout(refreshTimer);
    refreshTimer = setTimeout(() => {
      const typing = document.activeElement && ["INPUT", "TEXTAREA", "SELECT"].includes(document.activeElement.tagName);
      if (layerOpen() || typing) pendingRefresh = true; else route(true);
    }, 400);
  };
}

// ── 사이드바 ──
const ICON = {
  home: '<svg viewBox="0 0 24 24"><path d="M3 10.5 12 3l9 7.5V20a1 1 0 0 1-1 1h-5v-6H9v6H4a1 1 0 0 1-1-1z"/></svg>',
  plus: '<svg viewBox="0 0 24 24"><rect x="3" y="3" width="18" height="18" rx="3"/><path d="M12 8v8M8 12h8"/></svg>',
  search: '<svg viewBox="0 0 24 24"><circle cx="10" cy="10" r="6.5"/><path d="m15 15 6 6"/></svg>',
  bell: '<svg viewBox="0 0 24 24"><path d="M6 16V11a6 6 0 1 1 12 0v5l2 2H4z"/><path d="M10 21h4"/></svg>',
  gear: '<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.7 1.7 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-1.8-.3 1.7 1.7 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.7 1.7 0 0 0-1.1-1.5 1.7 1.7 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0 .3-1.8 1.7 1.7 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1a1.7 1.7 0 0 0 1.5-1.1 1.7 1.7 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.7 1.7 0 0 0 1.8.3H9a1.7 1.7 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 1 1.5 1.7 1.7 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0-.3 1.8V9a1.7 1.7 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1z"/></svg>',
  edit: '<svg viewBox="0 0 24 24"><path d="M12 20h9"/><path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4z"/></svg>',
  file: '<svg viewBox="0 0 24 24"><path d="M14 3H6a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V9z"/><path d="M14 3v6h6M8 13h8M8 17h5"/></svg>',
  help: '<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="9"/><path d="M9.5 9a2.5 2.5 0 1 1 3.5 2.3c-.6.3-1 .9-1 1.6V14M12 17h.01"/></svg>',
  dash: '<svg viewBox="0 0 24 24"><rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/></svg>',
  folder: '<svg viewBox="0 0 24 24"><path d="M3 6a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/></svg>',
  check: '<svg viewBox="0 0 24 24"><circle cx="11" cy="11" r="7"/><path d="m8 11 2 2 4-4M20 20l-4-4"/></svg>',
  slide: '<svg viewBox="0 0 24 24"><rect x="3" y="4" width="18" height="13" rx="2"/><path d="m7 13 3-3 3 2 4-4M12 17v3M8 21h8"/></svg>',
  trash: '<svg viewBox="0 0 24 24"><path d="M4 7h16M10 11v6M14 11v6M6 7l1 12a2 2 0 0 0 2 2h6a2 2 0 0 0 2-2l1-12M9 7V4h6v3"/></svg>',
  users: '<svg viewBox="0 0 24 24"><circle cx="9" cy="8" r="3.5"/><path d="M2.5 20a6.5 6.5 0 0 1 13 0M16 4.6a3.5 3.5 0 0 1 0 6.8M18.5 14.5A6.5 6.5 0 0 1 21.5 20"/></svg>',
};
let USER_PLAN = localStorage.getItem("took_plan") || "free";
function setPlan(p) {
  USER_PLAN = p; localStorage.setItem("took_plan", p);
  $$("[data-plan]").forEach((el) => { el.textContent = p === "pro" ? "Pro" : "Free"; el.className = `plan-pill lbl ${p}`; });
}
const collapsed = () => localStorage.getItem("took_side") === "closed";
function applySide() { document.body.classList.toggle("side-closed", collapsed()); }
const PANEL_ICO = '<svg viewBox="0 0 24 24"><rect x="3" y="4" width="18" height="16" rx="3"/><path d="M9.5 4v16"/></svg>';
function sideToggle() {
  return `<button class="side-toggle" id="sideT" title="${collapsed() ? "사이드바 열기" : "사이드바 접기"}">${PANEL_ICO}</button>`;
}
function bindSideToggle() {
  applySide();
  const b = $("#sideT"); if (!b) return;
  b.onclick = () => { localStorage.setItem("took_side", collapsed() ? "open" : "closed"); applySide(); b.title = collapsed() ? "사이드바 열기" : "사이드바 접기"; };
}
function renderSidebar(active) {
  const sb = $("#sidebar");
  if (!ROOM || !DASH) {
    const soon = (i, l) => `<a data-soon title="${l}"><span class="ico">${ICON[i]}</span><span class="lbl">${l}</span></a>`;
    sb.innerHTML = `<div class="logo-row"><a class="logo" href="#/"><i></i><span class="lbl">Took</span></a>${sideToggle()}</div>
      <nav class="nav"><a href="#/" class="${active === "home" ? "on" : ""}" title="홈"><span class="ico">${ICON.home}</span><span class="lbl">홈</span></a>
      <a href="#/new" class="${active === "new" ? "on" : ""}" title="새 프로젝트"><span class="ico">${ICON.plus}</span><span class="lbl">새 프로젝트</span></a></nav>
      <div class="side-bottom"><nav class="nav">${soon("search", "검색")}${soon("bell", "알림함")}${soon("gear", "설정")}${soon("help", "도움말")}</nav>
        <button class="me" data-me title="로그아웃"><span class="avatar">${initial(store.name)}</span><span class="lbl">${esc(store.name || "내 프로필")}</span><span class="plan-pill lbl ${USER_PLAN}" data-plan>${USER_PLAN === "pro" ? "Pro" : "Free"}</span></button></div>`;
    $$("[data-soon]", sb).forEach((a) => (a.onclick = () => toast("다음 버전에서 제공할 기능이에요")));
    $$("[data-me]", sb).forEach((b) => (b.onclick = askLogout));
    bindSideToggle();
    return;
  }
  const r = DASH.room;
  const nav = [["", "dash", "대시보드"], ["materials", "folder", "자료함"], ["check", "check", "자료 점검"], ["compose", "slide", "발표 구성"]];
  sb.innerHTML = `<div class="logo-row"><a class="logo" href="#/"><i></i><span class="lbl">Took</span></a>${sideToggle()}</div>
    <a class="nav-back" href="#/" title="홈으로 돌아가기">← <span class="lbl">홈으로 돌아가기</span></a>
    <a class="proj-box" href="#/r/${ROOM}/settings" title="프로젝트 설정"><b class="lbl">${esc(r.title)}</b><span><span class="ico-s">${ICON.gear}</span><span class="lbl">프로젝트 설정</span></span></a>
    <nav class="nav">${nav.map(([p, i, l]) => `<a href="#/r/${ROOM}${p ? "/" + p : ""}" class="${active === p ? "on" : ""}" title="${l}"><span class="ico">${ICON[i]}</span><span class="lbl">${l}</span></a>`).join("")}</nav>`;
  bindSideToggle();
}

// ── 라우터 ──
async function route(soft = false) {
  const hash = location.hash.replace(/^#/, "") || "/";
  const parts = hash.split("?")[0].split("/").filter(Boolean);
  const query = new URLSearchParams(hash.split("?")[1] || "");
  const main = $("#main");
  if (!soft) { closeLayerQuiet(); window.scrollTo(0, 0); }
  try {
    if (parts[0] === "r" && parts[1]) {
      ROOM = parts[1];
      if (!store.members[ROOM]) { ROOM = null; toast("이 프로젝트에 먼저 입장해 주세요"); return go("#/"); }
      DASH = await api("GET", `/rooms/${ROOM}/dashboard`);
      connectWs(ROOM);
      const page = parts[2] || "";
      renderSidebar(["plan", "roles", "invite", "settings"].includes(page) ? "" : page);
      const view = { "": pageDashboard, settings: pageSettings, invite: pageInvite, plan: pagePlan, roles: pageRoles, materials: pageMaterials,
        check: parts[3] ? pageIssue : pageCheck, compose: pageCompose }[page];
      if (!view) return go(`#/r/${ROOM}`);
      await view(main, { id: parts[3], query, soft });
    } else {
      ROOM = null; DASH = null;
      if (ws) { wsRoom = null; ws.close(); ws = null; }
      renderSidebar(parts[0] === "new" ? "new" : "home");
      if (parts[0] === "new") await pageNew(main);
      else if (parts[0] === "join" && parts[1]) await pageJoin(main, parts[1]);
      else if (parts[0] === "demo") await enterDemo();
      else await pageHome(main);
    }
  } catch (e) {
    if (String(e.message).includes("입장") || String(e.message).includes("내보냈어요")) { const r0 = ROOM; ROOM = null; store.removeMember(r0); toast(e.message); return go("#/"); }
    if (ROOM && String(e.message).includes("만료")) { store.removeMember(ROOM); toast("삭제되었거나 없는 프로젝트예요"); return go("#/"); }
    main.innerHTML = `<div class="empty">${esc(e.message)}<br><br><a class="link" href="#/">홈으로</a></div>`;
  }
}
window.addEventListener("hashchange", () => route());
window.addEventListener("DOMContentLoaded", () => route());

// ════════════════════════════════════════════════════════
// 전체 홈
// ════════════════════════════════════════════════════════
async function pageHome(main) {
  await askName();
  renderSidebar("home");
  const ids = Object.values(store.members).filter(Boolean);
  const { rooms } = await api("POST", "/my-rooms", { memberIds: ids });
  rooms.forEach((r) => !store.members[r.roomId] && store.setMember(r.roomId, r.memberId));   // 다른 기기에서 들어간 방도
  setPlan(rooms.some((r) => r.plan === "pro") ? "pro" : "free");
  main.innerHTML = `
    <div class="page-head" style="margin-top:40px">
      <div><h1 class="title">안녕하세요, <em>${esc(store.name)}</em> 님!</h1>
        <p class="sub">참여 중인 프로젝트를 확인하고 시작해 보세요.</p></div>
      <a class="btn" href="#/new">＋ &nbsp;새 프로젝트 생성</a>
    </div>
    <div class="row between" style="margin-top:60px"><div><h2 class="section-title" style="margin:0">참여 프로젝트</h2>
      <p class="section-sub" style="margin:6px 0 0">이어서 작업할 프로젝트를 선택하세요.</p></div>
      <a class="link" id="allP" style="align-self:flex-end">모든 프로젝트 보기 →</a></div>
    <div class="grid3" style="margin-top:20px">
      ${rooms.length ? rooms.map(projCard).join("") : `<div class="empty" style="grid-column:1/-1">아직 참여한 프로젝트가 없어요. 새 프로젝트를 만들거나 팀원에게 받은 초대 링크를 열어 주세요.</div>`}
    </div>`;
  $$(".proj-card[data-room]").forEach((el) => (el.onclick = (e) => {
    if (e.target.closest(".more-btn, .more-menu")) return;
    go(`#/r/${el.dataset.room}`);
  }));
  const closeMenus = () => $$(".more-menu").forEach((x) => x.classList.add("hidden"));
  document.onclick = (e) => { if (!e.target.closest(".more-btn, .more-menu")) closeMenus(); };
  $$("[data-more]").forEach((b) => (b.onclick = (e) => {
    e.stopPropagation();
    const menu = $(`[data-menu="${b.dataset.more}"]`), open = menu.classList.contains("hidden");
    closeMenus(); if (open) menu.classList.remove("hidden");
  }));
  $$(".more-menu [data-act]").forEach((b) => (b.onclick = (e) => {
    e.stopPropagation(); closeMenus();
    const room = rooms.find((x) => x.roomId === b.closest("[data-menu]").dataset.menu);
    if (b.dataset.act === "edit") return go(`#/r/${room.roomId}/settings`);
    if (b.dataset.act === "leave") { store.removeMember(room.roomId); toast("목록에서 뺐어요. 초대 링크로 다시 들어올 수 있어요"); return pageHome(main); }
    openLayer(`<div class="modal"><div class="badge" style="color:var(--bad);background:var(--bad-soft)">!</div><h3>프로젝트를 삭제할까요?</h3>
      <p class="muted small">'${esc(room.title)}'의 자료·팀원 의견·점검 결과·발표 구성이 모두 사라지고 되돌릴 수 없어요. 팀원들도 더 이상 들어올 수 없어요.</p>
      <div class="row" style="justify-content:center;margin-top:24px"><button class="btn" id="delOk" style="width:150px;background:var(--bad)">삭제하기</button><button class="btn ghost" data-x style="width:100px">취소</button></div></div>`);
    $("#delOk").onclick = async () => {
      try {
        ROOM = room.roomId; await api("DELETE", `/rooms/${room.roomId}`); ROOM = null;
        store.removeMember(room.roomId); closeLayerQuiet(); toast("프로젝트를 삭제했어요"); pageHome(main);
      } catch (err) { ROOM = null; closeLayerQuiet(); toast(err.message); }
    };
  }));
  $("#allP").onclick = () => toast(`참여 중인 프로젝트 ${rooms.length}개를 모두 보여 주고 있어요`);
}
function projCard(r) {
  return `<div class="proj-card" data-room="${r.roomId}">
    <button class="more-btn" data-more="${r.roomId}" title="더보기">⋯</button>
    <div class="more-menu hidden" data-menu="${r.roomId}">
      <button data-act="edit">수정하기</button>
      ${r.isOwner ? `<button data-act="delete" class="danger">삭제하기</button>` : `<button data-act="leave">목록에서 빼기</button>`}</div>
    <h3>${esc(r.title)}</h3><p class="small muted" style="margin-top:8px">${esc(r.courseName || "")}</p>
    <div class="tags" style="margin:22px 0 18px"><span class="pill">${dday(r.dDay) || "마감 미정"}</span><span class="pill">${esc(r.stageLabel)}</span></div>
    <div class="foot"><div class="small muted">${r.dueDate ? fmtDate(r.dueDate) + " 마감" : "마감 미정"}<br><span class="ico-s members">${ICON.users}</span>${r.memberCount}</div><span>→</span></div></div>`;
}
async function enterDemo() {
  const nm = await askName();
  const mine = Object.values(store.members).filter(Boolean);
  const { rooms } = mine.length ? await api("POST", "/my-rooms", { memberIds: mine }) : { rooms: [] };
  const existing = rooms.find((r) => r.isDemo);
  if (existing) return go(`#/r/${existing.roomId}`);
  const r = await api("POST", "/demo/enter", { displayName: nm });
  store.setMember(r.roomId, r.memberId);
  go(`#/r/${r.roomId}`);
}

// ════════════════════════════════════════════════════════
// 02 새 프로젝트 → 03 팀원 초대
// ════════════════════════════════════════════════════════
function steps(n) {
  const st = (i, l) => `<span style="${n === i ? "color:var(--primary-dark);font-weight:700" : "color:var(--text-2)"}">0${i} ${l}</span>`;
  return `<div class="row" style="gap:96px;margin:30px 0 22px;font-size:13px">${st(1, "프로젝트 정보")}${st(2, "팀원 초대")}</div>`;
}
function projectForm(v = {}) {
  return `<form class="card" id="f" style="padding:26px 26px 40px">
      <h3 style="font-size:17px;margin-bottom:28px">프로젝트 기본 정보</h3>
      <div class="grid2" style="grid-template-columns:1.6fr 1fr;gap:20px">
        <label class="field"><span>발표 주제 <i>*</i></span><input class="input soft" name="title" required value="${esc(v.title || "")}" placeholder="예: AI 기술 발전이 사회에 미치는 영향"></label>
        <label class="field"><span>강의명 &nbsp;<i>*</i></span><input class="input soft" name="courseName" required value="${esc(v.courseName || "")}" placeholder="예: 현대사회와 기술"></label>
      </div>
      <label class="field"><span>마감일 <i>*</i></span><input class="input soft" name="dueDate" required ${v.dueDate ? `type="date" value="${esc(v.dueDate)}"` : `placeholder="YYYY.MM.DD" onfocus="this.type='date'"`}></label>
      <label class="field" style="margin-bottom:12px"><span>과제 안내문 <small>선택 · 입력하거나 파일을 첨부해 주세요.</small></span>
        <textarea class="input soft" name="guideText" id="guide" placeholder="과제 요구사항, 조사 방향, 교수님 안내 등을 입력할 수 있어요.">${esc(v.guideText || "")}</textarea></label>
      <div class="row" style="gap:10px;flex-wrap:wrap;align-items:center">
        <label class="attach" style="flex:0 0 auto"><input type="file" id="gFile" accept=".pdf,.docx,.hwp,.hwpx,.txt,.md" hidden>＋ &nbsp;과제 안내문 파일 첨부 <span class="tiny">PDF · Word · 한글</span></label>
        <div id="gChip">${v.guideFileName ? guideChip(v.guideFileName) : ""}</div></div>
      <p class="small" style="color:var(--primary-dark);margin-top:16px">입력한 과제 안내문과 첨부한 파일은 Took의 조사 소주제·키워드 추천에 참고돼요.</p>
    </form>`;
}
// 과제 안내문 파일: 입력칸에 붙이지 않고 '첨부됨' 칩으로 보여 줌 (읽은 글은 AI 추천에만 씀)
let guideFile = { changed: false, name: "", text: "" };
const guideChip = (name, loading) => `<span class="file-chip guide-chip"><span class="ico-s">${ICON.file}</span><span class="grow">${esc(name)}${loading ? " · 읽는 중…" : ""}</span>${loading ? "" : `<button type="button" id="gDel" title="첨부 빼기">×</button>`}</span>`;
function bindGuideFile() {
  guideFile = { changed: false, name: "", text: "" };
  const bindDel = () => { if ($("#gDel")) $("#gDel").onclick = () => { guideFile = { changed: true, name: "", text: "" }; $("#gChip").innerHTML = ""; }; };
  bindDel();
  $("#gFile").onchange = async (e) => {
    const f = e.target.files[0]; if (!f) return;
    e.target.value = "";
    $("#gChip").innerHTML = guideChip(f.name, true);
    try {
      const fd = new FormData(); fd.append("file", f);
      const { text } = await api("POST", "/guide/extract", fd, true);
      guideFile = { changed: true, name: f.name, text };
      $("#gChip").innerHTML = guideChip(f.name); bindDel();
    } catch (err) { $("#gChip").innerHTML = ""; toast(err.message); }
  };
}
const guideFields = () => (guideFile.changed ? { guideFileName: guideFile.name, guideFileText: guideFile.text } : {});
const flowTitle = (isNew) => (isNew ? `<em>새 프로젝트</em> 생성하기` : `<em>프로젝트</em> 설정`);
async function pageNew(main) {
  await askName();
  renderSidebar("new");
  main.innerHTML = `
    <h1 class="title" style="margin-top:12px">${flowTitle(true)}</h1>
    <p class="sub" style="margin-top:14px">프로젝트 정보를 입력하면 팀원을 초대할 수 있어요.</p>${steps(1)}
    ${projectForm()}
    <div class="row" style="justify-content:flex-end;margin-top:14px"><button class="btn" form="f" type="submit" style="width:160px">프로젝트 생성 →</button></div>`;
  bindGuideFile();
  if ($("#reSug")) $("#reSug").onclick = async () => {
    progressModal("소주제를 다시 추천하고 있어요", "발표 주제와 과제 안내문을 참고하고 있어요. 자료가 담긴 소주제와 직접 만든 소주제는 그대로 둬요.");
    try { await api("POST", `/rooms/${ROOM}/plan/suggest`, {}); closeLayerQuiet(); planDraft = null; toast("소주제를 다시 추천받았어요. 확인하고 저장해 주세요"); go(`#/r/${ROOM}/plan`); }
    catch (e) { closeLayerQuiet(); toast(e.message); }
  };
  $("#f").onsubmit = async (e) => {
    e.preventDefault();
    const fd = Object.fromEntries(new FormData(e.target));
    const btn = $("button[type=submit]"); btn.disabled = true;
    try {
      const r = await api("POST", "/rooms", { ...fd, ...guideFields(), ownerName: store.name });
      store.setMember(r.roomId, r.memberId);
      go(`#/r/${r.roomId}/invite?new=1`);
    } catch (err) { toast(err.message); btn.disabled = false; }
  };
}
async function pageSettings(main, { query }) {
  const isNew = query.get("new") === "1", r = DASH.room, q = isNew ? "?new=1" : "";
  main.innerHTML = `
    <h1 class="title" style="margin-top:12px">${flowTitle(isNew)}</h1>
    <p class="sub" style="margin-top:14px">${isNew ? "프로젝트 정보를 입력하면 팀원을 초대할 수 있어요." : "프로젝트 정보를 수정하고 팀원을 초대할 수 있어요."}</p>${steps(1)}
    ${projectForm(r)}
    ${isNew ? "" : `<div class="card" style="margin-top:22px;padding:24px 26px"><div class="row between" style="align-items:flex-start;gap:16px"><div>
        <h3 style="font-size:16px">조사 소주제와 검색 키워드</h3><p class="small muted" style="margin-top:6px">자료를 찾을 때 이 키워드로 검색해 보세요.</p></div>
        <div class="row" style="gap:8px;flex-shrink:0"><a class="btn ghost sm" href="#/r/${ROOM}/plan" style="height:36px">소주제 고치기</a>
        <button class="btn soft sm" id="reSug" type="button" style="height:36px">↻ 다시 추천받기</button></div></div>
      ${DASH.subtopics.length ? DASH.subtopics.map((x, i) => `<div class="kw-row"><span class="num">${String(i + 1).padStart(2, "0")}</span><div class="grow"><b class="small" style="font-size:14px">${esc(x.title)}</b>
        <div class="kw-chips">${(x.keywords || []).length ? x.keywords.map((k) => `<span class="kw">${esc(k)}</span>`).join("") : '<span class="tiny">키워드 없음</span>'}</div></div></div>`).join("")
        : `<p class="small muted" style="margin-top:16px">아직 소주제가 없어요.</p>`}</div>
      <div class="card row between" style="margin-top:16px;padding:20px 26px"><div><h3 style="font-size:16px">팀원 관리</h3>
        <p class="small muted" style="margin-top:6px">초대 링크를 공유하고${DASH.me.role === "방 만든 사람" ? ", 팀장 넘기기·팀원 내보내기를 할 수 있어요" : " 참여 중인 팀원을 볼 수 있어요"}.</p></div>
        <a class="btn ghost sm" href="#/r/${ROOM}/invite" style="height:36px">팀원 보기 →</a></div>`}
    <div class="row" style="justify-content:flex-end;gap:12px;margin-top:14px">
      <a class="btn ghost" href="#/r/${ROOM}" style="width:138px">취소</a>
      <button class="btn" form="f" type="submit" style="width:160px">저장하고 다음 →</button></div>`;
  bindGuideFile();
  $("#f").onsubmit = async (e) => {
    e.preventDefault();
    const fd = Object.fromEntries(new FormData(e.target));
    const btn = $("button[type=submit]"); btn.disabled = true;
    try { await api("PATCH", `/rooms/${ROOM}`, { ...fd, ...guideFields() }); toast("프로젝트 정보를 저장했어요"); go(`#/r/${ROOM}/invite${q}`); }
    catch (err) { toast(err.message); btn.disabled = false; }
  };
}
async function pageInvite(main, { query }) {
  const isNew = query.get("new") === "1", q = isNew ? "?new=1" : "";
  const r = DASH.room, url = inviteUrl(r.inviteCode);
  main.innerHTML = `
    <h1 class="title" style="margin-top:12px">${flowTitle(isNew)}</h1>
    <p class="sub" style="margin-top:14px">함께 조사할 팀원에게 초대 링크를 공유해 주세요.</p>${steps(2)}
    <div class="card" style="padding:26px 22px 60px">
      <h3 style="font-size:17px">초대 링크 공유</h3><p class="small muted" style="margin:6px 0 22px">링크를 받은 팀원은 해당 프로젝트에 참여할 수 있어요.</p>
      <div class="row"><input class="input soft grow" readonly value="${esc(url)}" id="inv"><button class="btn soft" id="copy" style="width:226px;height:52px">링크 복사</button></div>
      <div class="row" style="margin:40px 0 18px;gap:50px"><b style="font-size:15px">참여 중인 팀원</b><span class="small muted">현재 ${DASH.members.length}명</span></div>
      ${DASH.members.map((m) => {
        const owner = m.role === "방 만든 사람", me = m.id === DASH.me.id;
        const canManage = DASH.me.role === "방 만든 사람" && !DASH.room.isDemo && !me;
        return `<div class="row member-row"><span class="avatar">${me ? "나" : initial(m.displayName)}</span>
        <b class="grow small">${esc(m.displayName)}${me ? " (나)" : ""}</b>
        ${canManage ? `<button class="mem-act" data-owner="${m.id}" data-name="${esc(m.displayName)}">팀장 넘기기</button>
          <button class="mem-act danger" data-kick="${m.id}" data-name="${esc(m.displayName)}">내보내기</button>` : ""}
        <span class="role-tag ${owner ? "owner" : ""}">${owner ? "팀장" : "팀원"}</span></div>`;
      }).join("")}
      <div class="row small muted" style="padding:10px 10px"><span class="avatar">＋</span>팀원이 참여하면 이곳에 표시돼요</div>
    </div>
    <p class="tiny" style="margin:22px 2px">팀원은 프로젝트 생성 이후에도 초대 링크를 통해 참여할 수 있어요.</p>
    <div class="row" style="justify-content:flex-end;gap:12px;margin-top:30px"><a class="btn ghost" href="#/r/${ROOM}/settings${q}" style="width:138px">← 이전 단계</a>
      <a class="btn" href="#/r/${ROOM}" style="width:138px">프로젝트 홈으로 →</a></div>`;
  $("#copy").onclick = () => copyText(url);
  const ask = (title, body, okLabel, danger, run) => {
    openLayer(`<div class="modal" style="width:min(380px,92vw);padding:36px 28px 24px"><h3>${title}</h3>
      <p class="small muted" style="margin:14px 0 24px;line-height:1.7">${body}</p>
      <div class="row" style="gap:8px"><button class="btn grow ${danger ? "danger-btn" : ""}" id="memOk">${okLabel}</button><button class="btn ghost" data-x style="width:90px">취소</button></div></div>`);
    $("#memOk").onclick = async () => { try { await run(); closeLayerQuiet(); route(true); } catch (e) { toast(e.message); } };
  };
  $$("[data-owner]").forEach((b) => (b.onclick = () => ask("팀장 넘기기", `<b>${b.dataset.name}</b> 님에게 팀장을 넘길까요?<br>넘기면 나는 팀원이 되고, 팀원 내보내기·프로젝트 삭제는 새 팀장만 할 수 있어요.`,
    "팀장 넘기기", false, async () => { await api("POST", `/rooms/${ROOM}/owner`, { memberId: b.dataset.owner }); toast(`${b.dataset.name} 님이 팀장이 됐어요`); })));
  $$("[data-kick]").forEach((b) => (b.onclick = () => ask("팀원 내보내기", `<b>${b.dataset.name}</b> 님을 이 프로젝트에서 내보낼까요?<br>올린 자료와 의견은 그대로 남고, 맡은 소주제에서는 빠져요. 초대 링크로 다시 들어올 수 있어요.`,
    "내보내기", true, async () => { await api("DELETE", `/rooms/${ROOM}/members/${b.dataset.kick}`); toast(`${b.dataset.name} 님을 내보냈어요`); })));
}
async function copyText(t) {
  try { await navigator.clipboard.writeText(t); toast("링크를 복사했어요"); }
  catch { const i = $("#inv"); if (i) { i.select(); document.execCommand("copy"); toast("링크를 복사했어요"); } }
}
async function pageJoin(main, code) {
  await askName();
  const info = await api("GET", `/join/${code}`);
  if (store.members[info.roomId]) return go(`#/r/${info.roomId}`);
  main.innerHTML = `
    <div style="max-width:520px;margin:60px auto">
      <h1 class="title"><em>${esc(info.title)}</em></h1>
      <p class="sub">${esc(info.courseName || "")}${info.dueDate ? ` · 마감 ${fmtDate(info.dueDate)} · ${dday(info.dDay)}` : ""}</p>
      <div class="card" style="margin-top:24px;padding:26px">
        <h3 style="font-size:17px">프로젝트에 참여하기</h3>
        <p class="small muted" style="margin:6px 0 18px">함께하는 팀원 · ${info.members.map((m) => esc(m.displayName)).join(", ")}</p>
        <div class="my-task" style="margin-bottom:18px"><span class="avatar">${initial(store.name)}</span><b>${esc(store.name)}</b><span class="small muted">(으)로 참여해요</span></div>
        <button class="btn block" id="jb">참여하기 →</button>
      </div></div>`;
  $("#jb").onclick = async () => {
    const r = await api("POST", `/join/${code}`, { displayName: store.name });
    store.setMember(r.roomId, r.memberId);
    go(`#/r/${r.roomId}`);
  };
}

// ════════════════════════════════════════════════════════
// 04·07 프로젝트 홈 (대시보드)
// ════════════════════════════════════════════════════════
function roomHead() {
  const r = DASH.room;
  return `<div class="page-head"><div><h1 class="title">${esc(r.title)}</h1>
    <p class="sub">${esc(r.courseName || "")} · 팀원 ${DASH.members.length}명 · 마감 ${fmtDate(r.dueDate)}</p></div>
    <span class="pill big">${dday(r.dDay) || "마감 미정"}</span></div>`;
}
function stepper(stage) {
  return `<div class="stepper">${STEPS.map((s, i) => {
    const n = i + 1, cls = n < stage ? "done" : n === stage ? "now" : "";
    return `<a class="step ${cls}" href="#/r/${ROOM}/${STEP_PATH[i]}"><span class="lbl">${s}</span><span class="dot">${n < stage ? "✓" : n}</span></a>`;
  }).join("")}</div>`;
}
async function pageDashboard(main) {
  const d = DASH, st = d.stage;
  const tasks = d.myTasks;
  main.innerHTML = `${roomHead()}
    <div class="card"><h3 style="font-size:15px">프로젝트 진행 현황</h3>${stepper(st)}</div>
    ${st === 1 ? `<div class="card row between" style="margin-top:20px"><div><h3 style="font-size:16px">먼저 조사 계획을 설정해 주세요</h3>
        <p class="small muted" style="margin-top:8px">과제 안내문을 바탕으로 Took이 소주제와 검색 키워드를 제안해요. 직접 작성할 수도 있어요.</p></div>
        <a class="btn" href="#/r/${ROOM}/plan" style="width:184px">조사 계획 시작 →</a></div>`
    : `<div class="drop" id="drop" style="margin-top:14px" tabindex="0"><div class="arrow">⤒</div>
        <h3 style="font-size:16px;margin-top:22px">링크를 붙여넣거나 파일을 끌어다 놓으세요</h3>
        <p class="small muted" style="margin-top:14px">URL · PDF · 이미지 · 텍스트</p></div>
      <div class="grid2" style="margin-top:22px">
        <div class="card"><h3 style="font-size:15px;margin-bottom:18px">내 담당 조사</h3>
          <div class="my-task"><span class="avatar">${initial(d.me.displayName)}</span><b>${esc(d.me.displayName)}</b>
            ${tasks.length ? `<div class="task-chips">${tasks.map((t) => `<span class="task-chip">${esc(t.title)}</span>`).join("")}</div>`
              : `<span class="small muted">아직 맡은 소주제가 없어요</span>`}</div>
          <a class="link" href="#/r/${ROOM}/roles">담당 항목 보기 →</a></div>
        <div class="card"><h3 style="font-size:15px;margin-bottom:28px">자료함 바로가기</h3>
          <p class="small muted" style="margin-bottom:14px">등록한 자료를 소주제별로 확인하고 정리하세요.</p>
          <a class="link" href="#/r/${ROOM}/materials">자료함 보기 →</a></div></div>`}`;
  bindDrop();
}

// ── 자료 등록 (드롭존 · 08 정리 중 · 09 완료 · 10 실패) ──
function bindDrop() {
  const z = $("#drop");
  document.onpaste = null;
  if (!z) return;
  z.onclick = () => openAddMaterial();
  z.ondragover = (e) => { e.preventDefault(); z.classList.add("over"); };
  z.ondragleave = () => z.classList.remove("over");
  z.ondrop = (e) => {
    e.preventDefault(); z.classList.remove("over");
    const files = [...e.dataTransfer.files];
    if (files.length) return submitMaterial({ inputType: guessType(files), files });
    const t = (e.dataTransfer.getData("text") || "").trim();
    if (t) submitMaterial(t.startsWith("http") ? { inputType: "link", url: t } : { inputType: "memo", memoText: t });
  };
  document.onpaste = (e) => {
    if (!$("#drop") || layerOpen() || ["INPUT", "TEXTAREA"].includes(document.activeElement?.tagName)) return;
    const files = [...(e.clipboardData?.files || [])];
    if (files.length) return submitMaterial({ inputType: guessType(files), files });
    const t = (e.clipboardData?.getData("text") || "").trim();
    if (t) submitMaterial(t.startsWith("http") ? { inputType: "link", url: t } : { inputType: "memo", memoText: t });
  };
}
const guessType = (files) => (files.some((f) => f.name.toLowerCase().endsWith(".pdf")) ? "pdf" : "capture");
function openAddMaterial(retryOf = null) {
  openLayer(`<div class="modal"><div class="badge">⤒</div><h3>${retryOf ? "캡처로 다시 올리기" : "자료 등록"}</h3>
    <p class="muted small">${retryOf ? "링크로 읽지 못한 자료는 화면 캡처나 PDF로 올려 주세요." : "링크를 붙여넣거나 파일을 골라 주세요."}</p>
    ${retryOf ? "" : `<textarea class="input soft" id="amText" placeholder="https:// 링크 또는 텍스트" style="margin-top:20px;min-height:84px"></textarea>`}
    <label class="attach" style="margin-top:12px"><input type="file" id="amFile" multiple accept="image/*,.pdf" hidden>＋ &nbsp;PDF · 이미지 파일 첨부</label>
    <p class="tiny" style="margin-top:6px;text-align:left">이미지 여러 장을 골라 한 자료로 묶을 수 있어요. 여러 번 눌러 더 추가해도 돼요.</p>
    <div class="file-list" id="amList"></div>
    <div class="row" style="margin-top:20px"><button class="btn grow" id="amGo">등록하기</button><button class="btn ghost" data-x>닫기</button></div>
    ${retryOf ? `<button class="link danger" id="amDel" style="margin-top:16px"><span class="ico-s">${ICON.trash}</span>잘못 올린 자료라면 지우기</button>` : ""}</div>`);
  if ($("#amDel")) $("#amDel").onclick = () => confirmDeleteMaterial(retryOf);
  const picked = [];
  const drawList = () => {
    $("#amList").innerHTML = picked.map((f, i) => `<div class="file-chip">${f.type.startsWith("image/") ? `<img src="${URL.createObjectURL(f)}">` : `<span class="pdf-ico">PDF</span>`}
      <span class="grow">${esc(f.name)}</span><button data-rmf="${i}" title="빼기">×</button></div>`).join("");
    $$("[data-rmf]").forEach((b) => (b.onclick = () => { picked.splice(+b.dataset.rmf, 1); drawList(); }));
  };
  $("#amFile").onchange = (e) => { picked.push(...e.target.files); e.target.value = ""; drawList(); };
  // 링크 하나를 붙여넣고 엔터 → 바로 등록 (메모는 엔터로 줄바꿈, Shift+엔터도 줄바꿈)
  if ($("#amText")) $("#amText").onkeydown = (e) => {
    if (e.key !== "Enter" || e.shiftKey || e.isComposing) return;
    const t = e.target.value.trim();
    if (/^https?:\/\/\S+$/.test(t) || picked.length) { e.preventDefault(); $("#amGo").click(); }
  };
  $("#amGo").onclick = () => {
    const files = [...picked];
    if (files.length) return submitMaterial({ inputType: guessType(files), files, retryOf });
    const t = ($("#amText")?.value || "").trim(); if (!t) return toast("링크나 파일을 넣어 주세요");
    submitMaterial(t.startsWith("http") ? { inputType: "link", url: t } : { inputType: "memo", memoText: t });
  };
}
function confirmDeleteMaterial(id) {
  openLayer(`<div class="modal"><div class="badge" style="color:var(--bad);background:var(--bad-soft)"><span class="ico-s" style="width:24px;height:24px;margin:0">${ICON.trash}</span></div>
    <h3>이 자료를 지울까요?</h3><p class="muted small">지운 자료와 팀원 의견은 되돌릴 수 없어요.</p>
    <div class="row" style="justify-content:center;margin-top:24px"><button class="btn danger-btn" id="dmOk" style="width:140px">삭제하기</button><button class="btn ghost" data-x style="width:90px">취소</button></div></div>`);
  $("#dmOk").onclick = async () => {
    try { await api("DELETE", `/materials/${id}`); closeLayerQuiet(); toast("자료를 지웠어요"); route(true); }
    catch (e) { toast(e.message); }
  };
}
function failModal(again) {
  openLayer(`<div class="modal"><div class="badge" style="color:var(--bad);background:var(--bad-soft)">!</div><h3>자료 등록에 실패했어요</h3>
    <p class="muted small">링크 또는 파일을 불러오지 못했어요. 다시 시도해 주세요.</p>
    <div class="pill gray" style="margin:28px 0;width:100%;justify-content:center;height:34px">접근 제한 링크 · 지원되지 않는 파일 · 일시적 오류</div>
    <div class="row" style="justify-content:center"><button class="btn" id="again" style="width:174px">다시 시도</button><button class="btn ghost" data-x style="width:82px">닫기</button></div></div>`);
  $("#again").onclick = again;
}
async function submitMaterial({ inputType, url, memoText, files = [], retryOf }) {
  const fd = new FormData();
  fd.append("inputType", inputType);
  if (url) fd.append("url", url);
  if (memoText) fd.append("memoText", memoText);
  if (retryOf) fd.append("retryOf", retryOf);
  files.forEach((f) => fd.append("files", f));
  progressModal("자료를 정리하고 있어요", "등록한 링크와 파일을 분석해 소주제별로 분류하고 있어요.");
  try {
    const r = await api("POST", `/rooms/${ROOM}/materials`, fd, true);
    if (r.status === "읽기실패") return failModal(() => openAddMaterial(r.materialId));   // 링크를 못 읽음 → 캡처로 다시
    if (r.status === "처리중") { closeLayer(); return toast(r.message); }
    const kind = { link: "링크", capture: "이미지", pdf: "PDF", memo: "텍스트" }[inputType];
    openLayer(`<div class="modal"><div class="badge">✓</div><h3>자료 정리가 완료되었어요</h3>
      <p class="muted small">등록한 자료를 분석해 소주제에 추가했어요.</p>
      <div class="kv"><div><span>분류된 소주제</span><b>${esc(r.subtopic?.title || "미분류")}</b></div><div><span>등록한 자료</span><b>${kind} ${files.length || 1}건</b></div></div>
      <button class="btn block" id="toBox">자료함에서 확인하기</button><button class="btn ghost block" style="margin-top:12px" data-x>닫기</button></div>`,
      { onClose: () => route(true) });
    $("#toBox").onclick = () => { closeLayerQuiet(); go(`#/r/${ROOM}/materials?m=${r.materialId}`); };
  } catch (e) {
    failModal(() => submitMaterial({ inputType, url, memoText, files, retryOf }));
  }
}

// ════════════════════════════════════════════════════════
// 05 조사 계획
// ════════════════════════════════════════════════════════
let planDraft = null;
async function pagePlan(main, { soft }) {
  const r = DASH.room;
  if (!soft || !planDraft || planDraft.room !== ROOM) {
    planDraft = { room: ROOM, items: DASH.subtopics.map((s) => ({ id: s.id, title: s.title, keywords: s.keywords, aiSuggested: s.aiSuggested })) };
  }
  const items = planDraft.items, aiN = items.filter((x) => x.aiSuggested).length, has = items.length > 0;
  main.innerHTML = `
    <p class="eyebrow">${esc(r.title)}</p><h1 class="title"><em>조사 계획</em> 설정</h1>
    <p class="sub">강의: ${esc(r.courseName || "-")} &nbsp;· &nbsp;발표 마감: ${fmtDate(r.dueDate)}</p>
    ${has ? "" : `<div class="card row between" style="margin-top:26px;border:1px solid var(--border)"><div><h3 style="font-size:15px">Took 조사 소주제 추천</h3>
        <p class="small muted" style="margin-top:6px">프로젝트의 발표 주제와 과제 안내문을 참고해 Took이 조사 소주제와 검색 키워드를 추천해요.</p></div>
        <button class="btn" id="sug" style="width:230px">✦ Took에게 소주제 추천받기</button></div>`}
    <div class="row between" style="margin-top:30px;align-items:flex-end"><div><h2 class="section-title" style="margin:0">${has ? "조사 소주제 및 추천 검색 키워드" : "조사 소주제"}</h2>
      <p class="section-sub" style="margin:8px 0 0">${has ? "Took의 추천은 수정할 수 있으며, 처음부터 직접 작성해도 돼요." : "Took에게 추천을 받거나 소주제를 직접 추가해 보세요."}</p></div>
      <div class="row" style="gap:14px">${aiN ? `<span class="small" style="color:var(--primary-dark);font-weight:700">✦ Took 추천 소주제 ${aiN}개</span>` : ""}
        ${has ? `<button class="btn soft sm" id="sug" style="height:36px">↻ 다시 추천받기</button>` : ""}</div></div>
    <div id="list" style="margin-top:20px">${has ? items.map(planItem).join("") :
      `<div class="empty soft-empty">아직 조사 소주제가 없어요. &nbsp;Took에게 소주제 추천받기를 누르면 추천 목록이 나타나요.</div>`}</div>
    <button class="btn ghost block" id="add" style="margin-top:12px">＋ &nbsp;${has ? "소주제 추가" : "소주제 직접 추가하기"}</button>
    <div class="row" style="justify-content:flex-end;margin-top:36px"><button class="btn" id="next" style="width:190px">역할 분담 →</button></div>`;
  if ($("#sug")) $("#sug").onclick = async () => {
    if (has) await saveDraft(false);              // 팀이 고친 내용부터 저장 (자료가 있는 소주제·직접 쓴 소주제는 그대로 남음)
    progressModal("소주제를 추천하고 있어요", "발표 주제와 과제 안내문을 참고하고 있어요. 자료가 담긴 소주제와 직접 만든 소주제는 그대로 둬요.");
    try {
      const res = await api("POST", `/rooms/${ROOM}/plan/suggest`, {});
      planDraft = { room: ROOM, items: res.subtopics.map((s) => ({ id: s.id, title: s.title, keywords: s.keywords, aiSuggested: s.aiSuggested })) };
      closeLayerQuiet(); pagePlan(main, { soft: true });
    } catch (e) { closeLayerQuiet(); toast(e.message); }
  };
  $("#add").onclick = () => { items.push({ title: "", keywords: [], editing: true }); pagePlan(main, { soft: true }); $("#list [data-i]:last-child [data-t]")?.focus(); };
  $("#next").onclick = async () => {
    if (!items.filter((x) => x.title.trim()).length) return toast("소주제를 하나 이상 정해 주세요");
    await saveDraft(true); go(`#/r/${ROOM}/roles`);
  };
  $$("#list [data-i]").forEach((row) => {
    const i = +row.dataset.i;
    $("[data-edit]", row).onclick = () => { items[i].editing = !items[i].editing; pagePlan(main, { soft: true }); };
    $("[data-del]", row).onclick = () => { items.splice(i, 1); pagePlan(main, { soft: true }); };
    const t = $("[data-t]", row), k = $("[data-k]", row);
    if (t) t.oninput = (e) => (items[i].title = e.target.value);
    if (k) k.oninput = (e) => (items[i].keywords = e.target.value.split(",").map((x) => x.trim()).filter(Boolean));
  });
}
function planItem(x, i) {
  return `<div class="card plan-item" data-i="${i}"><div class="row" style="align-items:flex-start">
    <span class="num">${String(i + 1).padStart(2, "0")}</span>
    <div class="grow">${x.editing ? `<input class="input soft" data-t value="${esc(x.title)}" placeholder="소주제 이름" style="margin-bottom:8px">
        <input class="input soft" data-k value="${esc(x.keywords.join(", "))}" placeholder="추천 검색 키워드 (쉼표로 구분)">`
      : `<b style="font-size:15px">${esc(x.title)}</b>
        <p class="tiny" style="margin-top:12px;color:var(--text-2)">추천 검색 키워드 &nbsp;${esc(x.keywords.join(", ") || "-")}</p>`}</div>
    <button class="link" data-edit style="width:60px">${x.editing ? "완료" : "수정"}</button><button class="tiny" data-del style="width:60px">삭제</button></div></div>`;
}
async function saveDraft(confirm) {
  const items = planDraft.items.filter((x) => x.title.trim()).map((x) => ({ id: x.id || null, title: x.title.trim(), keywords: x.keywords }));
  const res = await api("PUT", `/rooms/${ROOM}/subtopics`, { items, confirm });
  planDraft.items = res.subtopics.map((s) => ({ id: s.id, title: s.title, keywords: s.keywords, aiSuggested: s.aiSuggested }));
}

// ════════════════════════════════════════════════════════
// 06 역할 분담
// ════════════════════════════════════════════════════════
async function pageRoles(main) {
  const r = DASH.room, subs = DASH.subtopics;
  const done = subs.filter((s) => s.assignees.length).length;
  const options = (s) => DASH.members.filter((m) => !s.assignees.some((a) => a.id === m.id))
    .map((m) => `<option value="${m.id}">${esc(m.displayName)}${m.id === DASH.me.id ? " (나)" : ""}</option>`).join("");
  main.innerHTML = `
    <p class="eyebrow">${esc(r.title)}</p><h1 class="title"><em>역할 분담</em></h1>
    <p class="sub">강의: ${esc(r.courseName || "-")} &nbsp;· &nbsp;발표 마감: ${fmtDate(r.dueDate)}</p>
    <h2 class="section-title" style="margin-top:44px">팀원별 조사 담당을 정해 주세요</h2>
    <p class="section-sub" style="margin-bottom:40px">한 소주제를 여러 명이 함께 맡을 수 있고, 담당자를 나중에 변경할 수도 있어요.</p>
    ${subs.length ? subs.map((s, i) => `<div class="card row role-row">
      <span class="num">${String(i + 1).padStart(2, "0")}</span><b class="grow" style="font-size:14px">${esc(s.title)}</b>
      <div class="assign-box">${s.assignees.length ? `${s.assignees.map((a) => `<span class="chip">${esc(a.displayName)}<button data-rm="${s.id}" data-mem="${a.id}" title="빼기">×</button></span>`).join("")}
          <label class="plus-sel">+<select data-add="${s.id}"><option value=""></option>${options(s)}</select></label>`
        : `<select class="sel-empty" data-add="${s.id}"><option value="">담당자 선택</option>${options(s)}</select>`}</div>
      <span class="pill ${s.assignees.length ? "" : "gray"}" style="width:72px;justify-content:center;height:30px">${s.assignees.length ? "지정 완료" : "미배정"}</span></div>`).join("")
      : `<div class="empty">소주제가 없어요. <a class="link" href="#/r/${ROOM}/plan">조사 계획</a>에서 먼저 정해 주세요.</div>`}
    <div class="card row between" style="background:var(--field);margin-top:28px;height:72px">
      <b class="small">담당이 정해진 소주제 ${done}개 &nbsp;· &nbsp;미배정 ${subs.length - done}개</b>
      <span class="small muted" style="margin-right:170px">미배정 소주제는 나중에 지정할 수 있어요.</span></div>
    <div class="row" style="justify-content:flex-end;gap:12px;margin-top:28px"><a class="btn ghost" href="#/r/${ROOM}/plan" style="width:138px">← &nbsp;이전 단계</a>
      <a class="btn" href="#/r/${ROOM}" style="width:180px">저장하고 프로젝트 홈으로 →</a></div>`;
  $$("[data-add]").forEach((sel) => (sel.onchange = async () => {
    if (!sel.value) return;
    await api("POST", `/subtopics/${sel.dataset.add}/assignees`, { memberId: sel.value }); route(true);
  }));
  $$("[data-rm]").forEach((b) => (b.onclick = async () => {
    await api("DELETE", `/subtopics/${b.dataset.rm}/assignees?memberId=${b.dataset.mem}`); route(true);
  }));
}

// ════════════════════════════════════════════════════════
// 11 자료함 · 12 자료 상세
// ════════════════════════════════════════════════════════
let boxSearch = "";
async function pageMaterials(main, { query }) {
  const { materials } = await api("GET", `/rooms/${ROOM}/materials`);
  const cols = DASH.subtopics.map((s) => ({ id: s.id, title: s.title, items: materials.filter((m) => m.subtopic?.id === s.id) }));
  const loose = materials.filter((m) => !m.subtopic);
  cols.push({ id: "", title: "미분류", items: loose });
  const hay = (m) => [m.title, m.publisher, m.sourceType, m.addedBy, kindOf(m), m.publishedAt].join(" ").toLowerCase();
  main.innerHTML = `
    <h1 class="title"><em>자료함</em></h1><p class="sub">등록한 자료를 소주제별로 확인하고 정리해요.</p>
    <div class="row" style="margin:26px 0 22px"><label class="search-in"><span class="s-ico">${ICON.search}</span><input class="input soft" id="q" placeholder="자료 제목·출처·등록자 검색" value="${esc(boxSearch)}" autocomplete="off"></label>
      <span class="grow"></span><button class="btn" id="addM" style="width:216px">＋ &nbsp;자료 등록</button></div>
    <div class="board">${cols.map((c) => `<div class="col ${c.id ? "" : "loose"} ${!c.id && !c.items.length ? "empty-col" : ""}" data-sub="${c.id}">
      <div class="col-head"><b>${esc(c.title)}</b><span class="pill sm" data-cnt>${c.items.length}건</span></div>
      <div class="col-list">${c.items.map((m) => `<div class="mcard" data-m="${m.id}" data-hay="${esc(hay(m))}" draggable="true">
        <h4><span>${esc(m.title)}</span>${m.status === "읽기실패" ? '<span class="tag" style="background:var(--bad-soft);color:var(--bad)">실패</span>' : typeTag(m)}</h4>
        <div class="meta"><div>${esc(m.publisher || "출처 미상")} · ${fmtDot(m.publishedAt)}</div>
          <div class="row between" style="margin-top:8px"><span class="avatar sm" title="등록 ${esc(m.addedBy)}">${initial(m.addedBy)}</span>${m.status === "읽기실패"
            ? `<span class="row" style="gap:10px"><button class="fail-del" data-del-m="${m.id}" title="이 자료 지우기"><span class="ico-s">${ICON.trash}</span>삭제</button><span class="link tiny-link">다시 올리기 ›</span></span>`
            : `<span class="link tiny-link">상세 보기 ›</span>`}</div></div></div>`).join("")}</div>
    </div>`).join("")}</div>
    <p class="tiny" style="margin-top:20px">자료 카드를 끌어서 순서를 바꾸거나 다른 소주제로 옮길 수 있어요. 자료 상세에서 AI 요약을 확인하고 팀원의 생각을 남겨 보세요.</p>`;
  // 검색: 화면을 다시 그리지 않고 카드만 숨김 (한글 입력이 끊기지 않게)
  const filter = () => {
    const q = boxSearch.trim().toLowerCase();
    $$(".mcard").forEach((el) => el.classList.toggle("hidden", !!q && !el.dataset.hay.includes(q)));
  };
  $("#q").oninput = (e) => { boxSearch = e.target.value; filter(); };
  filter();
  $("#addM").onclick = () => openAddMaterial();
  $$(".mcard").forEach((el) => (el.onclick = () => {
    if (el._dragged) return;
    const m = materials.find((x) => x.id === el.dataset.m);
    if (m.status === "읽기실패") return openAddMaterial(m.id);
    openMaterial(m.id);
  }));
  $$("[data-del-m]").forEach((b) => (b.onclick = (e) => { e.stopPropagation(); confirmDeleteMaterial(b.dataset.delM); }));
  bindBoardDrag();
  const open = query.get("m");
  if (open) { history.replaceState(null, "", `#/r/${ROOM}/materials`); openMaterial(open); }
}
// 자료 카드 끌어서 옮기기 (노션 보드처럼): 같은 칸 순서 바꾸기 + 다른 소주제 칸으로 옮기기
function bindBoardDrag() {
  let drag = null, from = null;
  const mark = $("#dropMark") || Object.assign(document.createElement("div"), { id: "dropMark", className: "drop-mark" });
  const after = (list, y) => [...list.querySelectorAll(".mcard:not(.dragging):not(.hidden)")]
    .find((c) => { const r = c.getBoundingClientRect(); return y < r.top + r.height / 2; }) || null;
  $$(".mcard").forEach((c) => {
    c.ondragstart = (e) => {
      drag = c; from = c.closest(".col"); c.classList.add("dragging"); c._dragged = false; document.body.classList.add("board-drag");
      e.dataTransfer.effectAllowed = "move"; e.dataTransfer.setData("text/took-card", c.dataset.m);
    };
    c.ondragend = () => { c.classList.remove("dragging"); document.body.classList.remove("board-drag"); mark.remove(); $$(".col.drop-on").forEach((x) => x.classList.remove("drop-on")); setTimeout(() => (c._dragged = false), 0); drag = null; };
  });
  $$(".board .col").forEach((col) => {
    const list = $(".col-list", col);
    col.ondragover = (e) => {
      if (!drag) return;
      e.preventDefault(); e.dataTransfer.dropEffect = "move";
      $$(".col.drop-on").forEach((x) => x !== col && x.classList.remove("drop-on")); col.classList.add("drop-on");
      const ref = after(list, e.clientY);
      if (ref) list.insertBefore(mark, ref); else list.appendChild(mark);
    };
    col.ondrop = async (e) => {
      if (!drag) return;
      e.preventDefault();
      drag._dragged = true;
      list.insertBefore(drag, mark); mark.remove(); col.classList.remove("drop-on");
      const cols = from === col ? [col] : [from, col];
      cols.forEach((x) => ($("[data-cnt]", x).textContent = `${$$(".mcard", x).length}건`));
      try {
        for (const x of cols)
          await api("PUT", `/rooms/${ROOM}/materials/order`, { subtopicId: x.dataset.sub || null, ids: $$(".mcard", x).map((m) => m.dataset.m) });
        if (from !== col) toast(`'${$(".col-head b", col).textContent}'(으)로 옮겼어요`);
      } catch (err) { toast(err.message); route(true); }
    };
  });
}
// 사진 크게 보기: 옆으로 넘기기 (← → 키, 화살표 버튼, 밀기)
function lightbox(urls, start = 0) {
  let k = start;
  const el = document.createElement("div");
  el.className = "lb";
  el.innerHTML = `<button class="lb-x" title="닫기 (Esc)"><svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"><path d="M6 6l12 12M18 6L6 18"/></svg></button><span class="lb-n"></span>
    <button class="lb-arrow prev" title="이전 (←)"><svg viewBox="0 0 24 24" width="26" height="26" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M15 5l-7 7 7 7"/></svg></button><img alt=""><button class="lb-arrow next" title="다음 (→)"><svg viewBox="0 0 24 24" width="26" height="26" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M9 5l7 7-7 7"/></svg></button>`;
  document.body.appendChild(el);
  const img = $("img", el), n = $(".lb-n", el);
  const show = () => {
    img.src = urls[k]; n.textContent = `${k + 1} / ${urls.length}`;
    $(".prev", el).style.visibility = k > 0 ? "visible" : "hidden";
    $(".next", el).style.visibility = k < urls.length - 1 ? "visible" : "hidden";
  };
  const move = (d) => { const j = k + d; if (j >= 0 && j < urls.length) { k = j; show(); } };
  const close = () => { el.remove(); document.removeEventListener("keydown", key, true); };
  const key = (e) => {
    if (e.key === "Escape") { e.stopPropagation(); e.preventDefault(); close(); }
    else if (e.key === "ArrowLeft") { e.preventDefault(); move(-1); }
    else if (e.key === "ArrowRight") { e.preventDefault(); move(1); }
  };
  document.addEventListener("keydown", key, true);
  $(".prev", el).onclick = (e) => { e.stopPropagation(); move(-1); };
  $(".next", el).onclick = (e) => { e.stopPropagation(); move(1); };
  $(".lb-x", el).onclick = close;
  el.onclick = (e) => { if (e.target === el) close(); };
  let x0 = null;
  el.addEventListener("touchstart", (e) => (x0 = e.touches[0].clientX), { passive: true });
  el.addEventListener("touchend", (e) => { if (x0 === null) return; const dx = e.changedTouches[0].clientX - x0; if (Math.abs(dx) > 40) move(dx < 0 ? 1 : -1); x0 = null; });
  show();
}

async function openMaterial(id, editing = false) {
  const m = await api("GET", `/materials/${id}`);
  const mine = m.notes.find((n) => n.isMine);
  const shown = m.notes.filter((n) => n.note);
  openLayer(`<div class="panel-head"><div class="row" style="gap:8px">${typeTag(m)}
      <label class="ai-sel"><span id="subLbl">${m.subtopicByTeam ? "소주제" : "AI 분류"}</span> · <select id="mvSub"><option value="">미분류</option>${DASH.subtopics.map((s) => `<option value="${s.id}" ${m.subtopic?.id === s.id ? "selected" : ""}>${esc(s.title)}</option>`).join("")}</select></label></div>
      <button class="close" data-x>✕</button></div>
    <div class="panel-body">
      <div class="title-edit" id="ttlView"><h2 style="font-size:22px;font-weight:800;line-height:1.35">${esc(m.title)}</h2><button class="icon-btn ico-btn" id="ttlBtn" title="제목 고치기">${ICON.edit}</button></div>
      <div class="row hidden" id="ttlForm" style="gap:8px"><input class="input soft grow" id="ttlIn" value="${esc(m.title)}" maxlength="120"><button class="btn sm" id="ttlSave" style="height:40px">저장</button><button class="btn ghost sm" id="ttlCancel" style="height:40px">취소</button></div>
      <div class="grid3" style="margin:40px 0 20px;gap:10px"><div><p class="tiny">출처</p><p class="small" style="margin-top:8px">${esc(m.publisher || "출처 미상")}</p></div>
        <div><p class="tiny">날짜</p><button class="small date-edit" id="pubBtn" title="날짜 직접 입력">${m.publishedAt ? fmtSpace(m.publishedAt) : "날짜 없음 · 입력"}<span class="ico-s edit-ico">${ICON.edit}</span></button>
          <input type="date" class="input soft hidden" id="pubIn" value="${esc(m.publishedAt || "")}" style="height:34px;margin-top:4px;padding:0 8px"></div>
        <div><p class="tiny">등록자</p><div class="row" style="gap:8px;margin-top:2px"><span class="avatar">${initial(m.addedBy)}</span><span class="small">${esc(m.addedBy)}</span></div></div></div>
      ${(() => {
        const imgs = (m.files || []).filter((f) => f.mime.startsWith("image/"));
        const pdf = (m.files || []).find((f) => f.mime === "application/pdf");
        const link = m.url || pdf?.url;
        const lost = ["capture", "pdf"].includes(m.inputType) && !(m.files || []).length;
        return (imgs.length ? `<div class="gallery ${imgs.length === 1 ? "one" : ""}">${imgs.map((f, k) => `<button class="gal-btn" data-lb="${k}" title="크게 보기"><img src="${f.url}" alt="${esc(f.name)}"></button>`).join("")}</div>
            <p class="tiny" style="margin:8px 0 14px">이미지 ${imgs.length}장 · 누르면 크게 볼 수 있어요</p>` : "")
          + (pdf ? `<iframe class="pdf-view" src="${pdf.url}#view=FitH" title="${esc(pdf.name)}"></iframe>` : "")
          + (lost ? `<div class="lost-file">원본 파일이 저장되기 전에 올린 자료라 미리보기가 없어요. <button class="link" id="reup">파일 다시 올리기 →</button></div>` : "")
          + (link ? `<a class="btn ghost" href="${esc(link)}" target="_blank" rel="noopener" style="width:150px;margin-top:12px">↗ &nbsp;${pdf && !m.url ? "새 창에서 보기" : "원문 보기"}</a>` : "");
      })()}
      <hr style="border:0;border-top:1px solid var(--border);margin:22px 0">
      <div class="summary-box"><div class="row between"><h4>✦ AI 요약</h4><span class="tiny">AI 정리</span></div>
        <p class="small" style="line-height:1.7">${esc(m.summary.join(" "))}</p>
        <p class="tiny" style="border-top:1px solid #F6DDD4;margin-top:40px;padding-top:12px">↗ AI가 정리한 내용이에요. 중요한 근거는 원문에서 확인해 주세요.</p></div>
      <div class="row" style="margin:40px 0 6px"><h3 style="font-size:18px">팀원 의견</h3><span class="count">${shown.length}</span></div>
      <p class="tiny" style="color:var(--text-2)">자료를 확인하고 발표에 활용할 의견을 남겨보세요.</p>
      <div class="note" style="margin-top:18px"><b class="small">이 자료에 대한 내 의견</b>
        <textarea class="input" id="myNote" maxlength="300" style="margin-top:14px;background:#FFFDFC;border-color:var(--border)" placeholder="이 자료에서 중요하다고 생각한 점이나 발표에 활용할 내용을 남겨보세요. (엔터로 등록, Shift+엔터로 줄바꿈)"></textarea>
        <div class="row between" style="margin-top:10px"><span class="tiny" id="cnt">0/300</span><button class="btn sm" id="saveNote" style="height:36px">의견 남기기</button></div></div>
      ${shown.map((n) => `<div class="note"><div class="row"><span class="avatar">${initial(n.displayName)}</span><b class="small">${esc(n.displayName)}</b>
        <span class="tiny">${relTime(n.updatedAt)}</span><span class="grow"></span>
        ${n.isMine ? `<button class="icon-btn ico-btn" data-edit="${n.id}" title="고치기">${ICON.edit}</button><button class="icon-btn ico-btn" data-del="${n.id}" title="지우기">${ICON.trash}</button>` : ""}</div>
        <p class="small note-text" data-text="${n.id}" style="margin:12px 0 0 38px">${esc(n.note)}</p></div>`).join("")}
      <div class="del-zone" id="delZone"><button class="link danger" id="delM"><span class="ico-s">${ICON.trash}</span>이 자료 삭제하기</button></div>
    </div>`, { panel: true, onClose: () => route(true) });
  const galImgs = (m.files || []).filter((f) => f.mime.startsWith("image/")).map((f) => f.url);
  $$("[data-lb]", $("#layer")).forEach((b) => (b.onclick = () => lightbox(galImgs, +b.dataset.lb)));
  // 제목 고치기
  const ttlOpen = (on) => { $("#ttlView").classList.toggle("hidden", on); $("#ttlForm").classList.toggle("hidden", !on); if (on) { $("#ttlIn").focus(); $("#ttlIn").select(); } };
  $("#ttlBtn").onclick = () => ttlOpen(true);
  $("#ttlCancel").onclick = () => ttlOpen(false);
  const ttlSave = async () => {
    const v = $("#ttlIn").value.trim(); if (!v) return toast("제목을 적어 주세요");
    await api("PATCH", `/materials/${id}`, { title: v }); toast("제목을 고쳤어요"); openMaterial(id);
  };
  $("#ttlSave").onclick = ttlSave;
  $("#ttlIn").onkeydown = (e) => { if (e.key === "Enter" && !e.isComposing) ttlSave(); if (e.key === "Escape") ttlOpen(false); };
  // 자료 삭제 (한 번 더 확인)
  $("#delM").onclick = () => {
    $("#delZone").innerHTML = `<p class="small" style="margin-bottom:12px">이 자료와 팀원 의견이 모두 지워지고 되돌릴 수 없어요. 삭제할까요?</p>
      <div class="row" style="gap:8px"><button class="btn sm danger-btn" id="delYes" style="height:38px">삭제하기</button><button class="btn ghost sm" id="delNo" style="height:38px">취소</button></div>`;
    $("#delNo").onclick = () => openMaterial(id);
    $("#delYes").onclick = async () => { await api("DELETE", `/materials/${id}`); closeLayerQuiet(); toast("자료를 삭제했어요"); route(true); };
  };
  $("#myNote").oninput = (e) => ($("#cnt").textContent = `${e.target.value.length}/300`);
  $("#myNote").onkeydown = (e) => { if (e.key === "Enter" && !e.shiftKey && !e.isComposing && e.keyCode !== 229) { e.preventDefault(); $("#saveNote").click(); } };
  if ($("#reup")) $("#reup").onclick = () => openAddMaterial(id);
  $("#pubBtn").onclick = () => { $("#pubBtn").classList.add("hidden"); const i = $("#pubIn"); i.classList.remove("hidden"); i.focus(); i.showPicker?.(); };
  $("#pubIn").onchange = async (e) => {
    await api("PATCH", `/materials/${id}`, { publishedAt: e.target.value || "" });
    toast("날짜를 저장했어요"); openMaterial(id);
  };
  $("#saveNote").onclick = async () => {
    const v = $("#myNote").value.trim(); if (!v) return toast("의견을 적어 주세요");
    await api("POST", `/materials/${id}/notes`, { note: v }); toast("의견을 남겼어요"); openMaterial(id);
  };
  // 내 의견 고치기: 그 자리에서 바로 고치고 엔터로 저장
  $$("[data-edit]", $("#layer")).forEach((b) => (b.onclick = () => {
    const p = $(`[data-text="${b.dataset.edit}"]`), old = p.textContent;
    p.innerHTML = `<textarea class="input" maxlength="300" style="min-height:70px;background:#FFFDFC">${esc(old)}</textarea>
      <div class="row" style="gap:8px;justify-content:flex-end;margin-top:8px"><button class="btn ghost sm" data-c style="height:32px">취소</button><button class="btn sm" data-s style="height:32px">저장</button></div>`;
    const ta = $("textarea", p); ta.focus(); ta.setSelectionRange(ta.value.length, ta.value.length);
    const save = async () => { const v = ta.value.trim(); if (!v) return toast("의견을 적어 주세요"); await api("PATCH", `/notes/${b.dataset.edit}`, { note: v }); toast("의견을 고쳤어요"); openMaterial(id); };
    $("[data-s]", p).onclick = save;
    $("[data-c]", p).onclick = () => { p.textContent = old; };
    ta.onkeydown = (e) => { if (e.key === "Enter" && !e.shiftKey && !e.isComposing && e.keyCode !== 229) { e.preventDefault(); save(); } };
  }));
  $$("[data-del]", $("#layer")).forEach((b) => (b.onclick = async () => { await api("DELETE", `/notes/${b.dataset.del}`); toast("의견을 지웠어요"); openMaterial(id); }));
  $("#mvSub").onchange = async (e) => {
    await api("PATCH", `/materials/${id}`, e.target.value ? { subtopicId: e.target.value } : { unsort: true });
    $("#subLbl").textContent = "소주제";
    toast("소주제를 변경했어요");
  };
}

// ════════════════════════════════════════════════════════
// 13 자료 점검 · 13-2 도움말 · 13-3 보완 내용 상세
// ════════════════════════════════════════════════════════
async function runCheck() {
  progressModal("자료를 점검하고 있어요", "소주제별 자료를 살펴보고 확인이 필요한 부분을 찾고 있어요.", "Took 점검 중 · · ·");
  try { await api("POST", `/rooms/${ROOM}/check`, {}); closeLayerQuiet(); route(true); }
  catch (e) { closeLayerQuiet(); toast(e.message); }
}
async function pageCheck(main) {
  const c = await api("GET", `/rooms/${ROOM}/check`);
  const head = `<div class="page-head"><div><h1 class="title"><em>자료 점검</em></h1><p class="sub">조사 자료에서 확인하거나 보완할 부분을 살펴보세요.</p></div>
    <button class="btn soft" id="run" style="width:216px;height:48px">↻ &nbsp;다시 점검하기</button></div>`;
  if (!c.checkedAt) {                             // 아직 점검 전: '다시 점검하기' 없이 시작 버튼만
    main.innerHTML = head.replace(/<button class="btn soft" id="run"[\s\S]*?<\/button>/, "") +
      `<div class="empty-plain">아직 점검하지 않았어요. 자료가 모이면 점검을 시작해 보세요.<br><br>
      <button class="btn" id="run2" style="width:180px">점검 시작하기</button></div>`;
    $("#run2").onclick = runCheck; return;
  }
  const all = c.subtopics.flatMap((s) => s.issues.map((i) => ({ ...i, st: s.title })))
    .sort((a, b) => ISSUE_BAD.includes(b.issueType) - ISSUE_BAD.includes(a.issueType));
  main.innerHTML = head + `
    <div style="position:relative"><h2 class="section-title" style="margin-top:0">소주제별 조사 상태 <button class="help-btn" id="help">?</button></h2>
      <p class="section-sub">AI 점검은 정확성을 확정하지 않으며, 확인이 필요한 부분을 안내해요.</p>
      <div class="popover hidden" id="pop" style="top:-6px;left:180px"><button class="pop-x" id="popX">×</button>
        <div><span class="pop-ico ok">✓</span><div><b class="small" style="color:var(--ok)">양호</b><p class="tiny" style="color:var(--text-2)">현재 점검에서 특별한 보완 항목이 발견되지 않음</p></div></div>
        <div><span class="pop-ico warn">!</span><div><b class="small" style="color:var(--warn)">확인 필요</b><p class="tiny" style="color:var(--text-2)">오래된 자료, 불명확한 출처 등 직접 확인할 내용이 있음</p></div></div>
        <div><span class="pop-ico bad">△</span><div><b class="small" style="color:var(--bad)">보완 필요</b><p class="tiny" style="color:var(--text-2)">자료 부족, 근거 부족, 관점 누락 등 조사를 추가해야 함</p></div></div></div></div>
    <div class="grid4">${c.subtopics.map((s, i) => `<div class="status-card"><div class="row between"><span class="num">${String(i + 1).padStart(2, "0")}</span><span class="pill ${stateCls(s.state)}" style="width:76px;justify-content:center">${esc(s.state)}</span></div>
      <b style="display:block;margin-top:14px">${esc(s.title)}</b><p class="small muted" style="margin:14px 0">자료 ${s.materialCount}건</p><p class="small muted">${esc(s.comment)}</p></div>`).join("")}</div>
    ${all.length ? `<h2 class="section-title" style="margin-top:36px">확인이 필요한 항목</h2>
    <p class="section-sub">Took이 짚어 준 부족한 부분을 확인하고, 팀원이 추가 조사 여부를 판단해요.</p>
    ${all.map((i) => `<div class="issue-row" data-iss="${i.id}"><span class="pill ${issueCls(i.issueType)}">${esc(i.issueType)}</span>
      <div class="grow"><b class="small" style="font-size:13.5px">${esc(i.st)}</b><p class="tiny" style="color:var(--text-2);margin-top:2px">${esc(i.reason)}</p></div>
      <span class="link">보완 내용 보기 →</span></div>`).join("")}` : ""}`;
  $("#run").onclick = runCheck;
  $("#help").onclick = () => $("#pop").classList.toggle("hidden");
  $("#popX").onclick = () => $("#pop").classList.add("hidden");
  $$("[data-iss]").forEach((el) => (el.onclick = () => go(`#/r/${ROOM}/check/${el.dataset.iss}`)));
}
async function pageIssue(main, { id }) {
  const i = await api("GET", `/check-issues/${id}`);
  const bad = issueCls(i.issueType) === "bad";
  main.innerHTML = `
    <a class="btn ghost sm" href="#/r/${ROOM}/check" style="height:36px">← 자료 점검으로</a>
    <h1 class="title" style="margin-top:28px"><em>보완 내용 상세</em></h1>
    <p class="sub" style="margin-top:14px">${esc(i.subtopic?.title)} &nbsp;· &nbsp;${esc(i.issueType)}</p>
    <div class="card" style="margin-top:30px;padding:24px 26px">
      <div class="row between"><span class="pill ${bad ? "bad" : "warn"}" style="border:1px solid ${bad ? "#F3B7AE" : "#F1D98D"}">${esc(i.issueType)}</span><span class="tiny" style="color:var(--text-2)">자료 검토 결과 · 수집 자료 ${i.materialCount}건</span></div>
      <h2 style="font-size:20px;font-weight:800;color:${bad ? "var(--bad)" : "var(--warn)"};margin:22px 0 16px">${HEADLINE[i.issueType] || ""}</h2>
      <p class="small" style="color:var(--text-2);line-height:1.7;max-width:420px">${esc(i.reason)}</p>
      ${i.materials.length ? `<div style="border-top:1px solid var(--border);margin-top:24px;padding-top:16px"><p class="tiny" style="color:var(--text);font-weight:600">확인할 자료</p>
        ${i.materials.map((m) => `<div class="row between" style="margin-top:12px"><b class="small">${esc(m.title)} &nbsp;· &nbsp;${esc(m.publisher || m.sourceType || "출처 미상")}</b>
          <button class="link" data-mv="${m.id}">상세보기 →</button></div>`).join("")}</div>` : ""}
    </div>
    <p class="tiny" style="margin:14px 2px;color:var(--text-2)">자료를 검토하며 발견한 보완 포인트예요. 추가 조사 여부는 팀에서 결정해 주세요.</p>
    <h2 class="section-title" style="margin-top:34px">함께 확인해 볼 질문</h2>
    <div class="question" style="margin-top:16px">${esc(i.question)}</div>
    <div id="sgBox"></div>
    <h2 class="section-title" style="margin-top:40px">추가로 찾아보면 좋은 근거</h2>
    <p class="section-sub">현재 자료에서 확인되지 않은 부분을 보완할 수 있는 조사 방향이에요.</p>
    ${i.leads.map((l, n) => `<div class="card row" style="padding:20px 22px;margin-top:16px"><b style="color:var(--primary);width:36px">${String(n + 1).padStart(2, "0")}</b>
      <div><b class="small" style="font-size:13.5px">${esc(l.title)}</b><p class="tiny" style="margin-top:8px;color:var(--text-2)">${esc(l.hint)}</p></div></div>`).join("")}
    <div class="row" style="justify-content:flex-end;margin-top:34px"><button class="btn" id="addMat" style="width:222px">부족한 근거 자료 추가하기 →</button></div>
    <p class="tiny" style="margin-top:20px;color:var(--text-2)">AI의 점검은 참고용입니다. 자료를 추가한 뒤 다시 점검해 보세요.</p>`;
  $("#addMat").onclick = () => openAddMaterial();
  $$("[data-mv]").forEach((b) => (b.onclick = () => openMaterial(b.dataset.mv)));
  renderSuggestions(i);
}

// ── Pro: AI가 찾아온 근거 자료 (찾기는 AI, 담기는 팀) ──
function renderSuggestions(i) {
  const box = $("#sgBox"); if (!box) return;
  const head = `<div class="row" style="gap:8px;margin-top:40px;align-items:center"><h2 class="section-title" style="margin:0">Took이 찾아온 근거 자료</h2><span class="pill sm pro-pill">Pro</span></div>`;
  if (i.plan !== "pro") {
    box.innerHTML = head + `<div class="card sg-lock"><div class="grow"><b class="small" style="font-size:14px">빈 곳을 채울 자료를 Took이 직접 찾아와요</b>
</div>
      <button class="btn sm" id="proTry" style="height:40px;width:170px">Pro 체험하기</button></div>
`;
    $("#proTry").onclick = async () => { await api("POST", `/rooms/${ROOM}/plan`, { plan: "pro" }); toast("이 프로젝트가 Pro가 됐어요"); i.plan = "pro"; setPlan("pro"); renderSuggestions(i); };
    return;
  }
  const list = i.suggestions.filter((x) => x.state !== "skipped");
  box.innerHTML = head + `<p class="section-sub">빈 곳을 채울 만한 자료를 찾아와요. 미리보기로 읽어 보고, 담을지는 팀이 정해요.</p>
    ${list.length ? list.map((x) => `<div class="card sg-card" data-sg="${x.id}">
        <div class="row" style="gap:8px"><span class="tag sg-tag">${esc(x.kind)}</span><span class="tiny">${esc([x.publisher, x.publishedAt ? fmtDot(x.publishedAt) : ""].filter(Boolean).join(" · "))}</span></div>
        <b class="sg-title">${esc(x.title)}</b>
        <div class="row between" style="margin-top:12px;gap:12px"><span class="tiny" style="color:var(--text-2)">✦ 추천 이유 · ${esc(x.why)}</span>
          <div class="row" style="gap:8px;flex-shrink:0"><button class="btn ghost sm" data-pv="${x.id}" style="height:32px">미리보기 →</button>
          ${x.state === "added" ? `<span class="pill sm ok" style="height:32px">✓ 자료함에 담음</span>` : `<button class="btn sm" data-add="${x.id}" style="height:32px">＋ 담기</button>`}</div></div></div>`).join("")
      : `<div class="card sg-lock"><div class="grow"><b class="small" style="font-size:14px">${i.suggestions.length ? "찾아온 자료를 모두 넘겼어요" : "아직 찾아온 자료가 없어요"}</b>
          <p class="tiny" style="margin-top:8px;color:var(--text-2)">주요 언론 기사·논문·기관 자료를 넓게 찾고, 본문을 읽어 이 빈 곳을 채우는 설득력 있는 자료만 골라와요. 1분쯤 걸려요.</p></div></div>`}
    <button class="btn ${list.length ? "ghost" : ""} sm" id="sgFind" style="height:40px;margin-top:14px">${list.length ? "↻ 다른 자료 더 찾기" : "✦ Took이 근거 자료 찾아오기"}</button>
    <p class="tiny" style="margin-top:10px">AI가 찾은 자료는 참고용이에요. 원문을 확인한 뒤 담아 주세요.</p>`;
  $("#sgFind").onclick = async () => {
    progressModal("근거 자료를 찾고 있어요", "주요 언론 기사·논문·기관 자료를 찾고, 본문을 읽어 이 빈 곳을 실제로 채우는지 확인하고 있어요. 1분쯤 걸려요.", "Took이 자료 찾는 중 · · ·");
    try {
      const n = await api("POST", `/check-issues/${i.id}/find-sources`);
      closeLayerQuiet();
      const added = n.suggestions.length - i.suggestions.length;
      Object.assign(i, n); renderSuggestions(i);
      toast(added > 0 ? `자료 ${added}건을 찾아왔어요` : "알맞은 자료를 더 찾지 못했어요. 다시 눌러 보세요");
    } catch (e) { closeLayerQuiet(); toast(e.message); }
  };
  const addOne = async (id) => {
    const r = await api("POST", `/suggestions/${id}/add`);
    Object.assign(i.suggestions.find((x) => x.id === id), r);
    toast(`'${i.subtopic?.title || "소주제"}' 자료함에 담았어요`); renderSuggestions(i);
  };
  $$("[data-add]", box).forEach((b) => (b.onclick = () => addOne(b.dataset.add)));
  $$("[data-pv]", box).forEach((b) => (b.onclick = () => {
    const x = i.suggestions.find((y) => y.id === b.dataset.pv);
    $$(".sg-card", box).forEach((c) => c.classList.toggle("on", c.dataset.sg === x.id));
    openLayer(`<div class="panel-head"><b style="font-size:15px">자료 미리보기</b><div class="row" style="gap:14px">
        <a class="link small" href="${esc(x.url)}" target="_blank" rel="noopener">원문 새 창 ↗</a><button class="close" data-x>✕</button></div></div>
      <div class="panel-body sg-pv">
        <div class="row" style="gap:8px"><span class="tag">${esc(x.kind)}</span><span class="tiny">${esc([x.publisher, fmtDot(x.publishedAt)].filter(Boolean).join(" · "))}</span></div>
        <h2 style="font-size:22px;font-weight:800;line-height:1.4;margin:14px 0 22px">${esc(x.title)}</h2>
        <div class="summary-box"><h4>✦ AI 요약</h4>${x.summary.map((l) => `<p class="small" style="line-height:1.7">· ${esc(l)}</p>`).join("")}</div>
        <h4 style="margin:26px 0 10px;font-size:14px">이 자료가 채우는 빈 곳</h4>
        <div class="sg-fill">'${esc(i.subtopic?.title || "")}' — ${esc(x.why)}</div>
        <h4 style="margin:26px 0 10px;font-size:14px">본문 미리보기</h4>
        <div class="sg-body">${esc(x.body).replace(/\n+/g, "<br><br>")}…</div>
        <p class="tiny" style="margin-top:8px">원문 사이트를 그대로 띄우는 대신, 읽기 좋게 가져온 본문 일부예요.</p>
      </div>
      <div class="sg-bar">${x.state === "added" ? `<span class="pill ok grow" style="height:52px;justify-content:center">✓ 자료함에 담았어요</span>`
        : `<button class="btn grow" id="pvAdd" style="height:52px">＋ '${esc(i.subtopic?.title || "소주제")}'에 담기</button><button class="btn ghost" id="pvSkip" style="height:52px;width:110px">넘기기</button>`}</div>`,
      { panel: true, onClose: () => $$(".sg-card", box).forEach((c) => c.classList.remove("on")) });
    if ($("#pvAdd")) $("#pvAdd").onclick = async () => { await addOne(x.id); closeLayerQuiet(); };
    if ($("#pvSkip")) $("#pvSkip").onclick = async () => {
      Object.assign(x, await api("POST", `/suggestions/${x.id}/skip`)); closeLayerQuiet(); toast("넘겼어요"); renderSuggestions(i);
    };
  }));
}

// ════════════════════════════════════════════════════════
// 14 발표 구성 · 15 내보내기
// ════════════════════════════════════════════════════════
let outlineDraft = null, saveTimer = null, editingKm = false;
const draftTried = {};
// 메시지 초안에 팀원 의견을 어떻게 썼는지 그대로 보여 주기 (AI 판단 → 팀이 확인하고 되돌릴 수 있게)
function notesLabel(km) {
  const ns = km.draftNotes || [];
  if (!ns.length) return "아직 팀원 의견이 없어요";
  const used = ns.filter((n) => n.state === "used").length, skip = ns.filter((n) => n.state === "skipped").length, fresh = ns.filter((n) => n.state === "new").length;
  return `반영한 팀원 의견 ${used}건 보기 ↗`;
}
function openDraftNotes(rerender) {
  const ns = DASH.keyMessage.draftNotes || [];
  const item = (n) => `<div class="note dn ${n.state}"><div class="row"><span class="avatar">${initial(n.displayName)}</span><b class="small">${esc(n.displayName)}</b><span class="tiny">· ${esc(n.materialTitle)}</span><span class="grow"></span>
      ${n.forced ? `<span class="pill sm">팀이 반영함</span><button class="link tiny" data-inc="${n.noteId}" data-v="0">되돌리기</button>`
        : n.state === "skipped" ? `<button class="btn ghost sm" data-inc="${n.noteId}" data-v="1" style="height:30px">초안에 반영하기</button>` : ""}</div>
      <p class="small" style="margin:10px 0 0 38px">${esc(n.note)}</p>
      ${n.reason && !n.forced ? `<p class="tiny" style="margin:6px 0 0 38px">AI 판단 · ${esc(n.reason)}</p>` : ""}</div>`;
  const sec = (title, sub, list) => list.length ? `<h4 class="dn-h">${title} <span class="count">${list.length}</span></h4><p class="tiny" style="margin:-4px 0 10px">${sub}</p>${list.map(item).join("")}` : "";
  const used = ns.filter((n) => n.state === "used"), skip = ns.filter((n) => n.state === "skipped"), fresh = ns.filter((n) => n.state === "new");
  openLayer(`<div class="modal wide"><div class="row between"><h3 style="margin:0">초안에 쓴 팀원 의견</h3><button class="close" data-x>✕</button></div>
    <p class="small muted" style="margin:6px 0 18px">발표 주장에 쓸 내용이 담긴 의견만 골라 초안에 반영했어요. 이유 없는 짧은 반응은 빼고 썼어요.</p>
    <div class="sug-list">${used.length ? used.map(item).join("") : '<p class="small muted">초안에 반영한 의견이 아직 없어요.</p>'}
      ${fresh.length ? `<p class="tiny" style="margin-top:14px">초안 이후 새로 달린 의견 ${fresh.length}건은 '초안 다시 받기'를 누르면 반영할지 판단해요.</p>` : ""}</div>
    <div class="row" style="margin-top:18px"><button class="btn grow" id="dnRedo">↻ 이대로 초안 다시 받기</button><button class="btn ghost" data-x style="width:90px">닫기</button></div></div>`);
  $$("[data-inc]").forEach((b) => (b.onclick = async () => {
    await api("PATCH", `/notes/${b.dataset.inc}/include`, { include: b.dataset.v === "1" });
    const n = ns.find((x) => x.noteId === b.dataset.inc); n.forced = b.dataset.v === "1";
    toast(n.forced ? "초안을 다시 받으면 이 의견도 반영해요" : "되돌렸어요"); openDraftNotes(rerender);
  }));
  $("#dnRedo").onclick = async () => {
    progressModal("메시지 초안을 다시 만들고 있어요", "팀원 의견을 하나씩 다시 판단하고 있어요.");
    try { DASH.keyMessage = await api("POST", `/rooms/${ROOM}/key-message/draft`); closeLayerQuiet(); rerender(); toast("새 초안을 받았어요"); }
    catch (e) { closeLayerQuiet(); toast(e.message); }
  };
}
async function pageCompose(main, { soft }) {
  const km = DASH.keyMessage;
  const [out, mats] = await Promise.all([api("GET", `/rooms/${ROOM}/outline`), api("GET", `/rooms/${ROOM}/materials`)]);
  const done = mats.materials.filter((m) => m.status === "완료");
  if (!soft || !outlineDraft || outlineDraft.room !== ROOM) {
    outlineDraft = { room: ROOM, items: out.items.map((o) => ({ title: o.title, description: o.description, materialIds: o.materials.map((m) => m.id) })) };
    editingKm = false;
  }
  const confirmed = km.keyMessage && !editingKm;
  const items = outlineDraft.items;
  main.innerHTML = `
    <div class="page-head"><div><h1 class="title"><em>발표 구성</em></h1><p class="sub">수집한 조사 자료를 바탕으로 발표 흐름을 정리해 보세요.</p></div>
      <button class="btn soft" id="exp" style="width:190px">발표 개요 내보내기 ↗</button></div>
    ${confirmed ? `<div class="card soft km-card"><div class="row between"><b style="color:var(--primary-dark)">팀이 확정한 핵심 메시지</b><div class="row" style="gap:8px"><button class="btn white sm" id="reDraft" style="height:30px">↻ 다시 제안받기</button><button class="btn white sm" id="editKm" style="height:30px">메시지 수정</button></div></div>
        <p class="km-text">${esc(km.keyMessage)}</p><p class="tiny">Took의 초안과 팀원의 의견을 함께 검토하여 완성한 메시지예요.</p></div>`
    : `<div class="card soft km-card"><div class="row between"><b style="color:var(--primary-dark)">Took이 제안한 메시지 초안</b>
          <div class="row" style="gap:8px">${km.draft ? `<button class="btn white sm" id="useDraft" style="height:30px">입력칸에 넣기</button>` : ""}${km.draft ? `<button class="btn white sm" id="reDraft" style="height:30px">↻ 다른 초안 받기</button>` : ""}</div></div>
        ${km.draft ? `<p class="km-text" id="draftTxt">${esc(km.draft)}</p>
        <p class="tiny">팀원 의견과 연결 자료를 확인한 후 최종 메시지를 직접 확정해 주세요.</p>
        <a class="link small" id="seeNotes" style="display:inline-block;margin-top:14px">${notesLabel(km)}</a>`
        : done.length ? `<p class="km-text" style="color:var(--text-2)">Took이 모은 자료와 팀원 의견을 읽고 핵심 메시지 초안을 제안해요.</p>
        <button class="btn sm" id="firstDraft" style="height:40px;width:230px;margin-top:6px">✦ Took에게 메시지 초안 받기</button>`
        : `<p class="km-text" style="color:var(--text-2)">자료가 모이면 Took이 메시지 초안을 제안해요.</p>`}</div>
      <h2 class="section-title" style="margin-top:40px">발표에서 전달할 핵심 주장</h2>
      <p class="section-sub">발표에서 강조할 한 가지 주장을 정하고, 조사 근거로 뒷받침해 보세요.</p>
      <div class="card"><p class="tiny" style="color:var(--text);font-weight:600;margin-bottom:12px">우리 팀이 정한 주장</p>
        <textarea class="input bare" id="km" placeholder="Took의 초안과 팀원 의견을 참고해 우리 팀의 주장을 써 주세요.">${esc(km.keyMessage || "")}</textarea>
        <div class="row" style="justify-content:flex-end"><button class="btn sm" id="saveKm" style="height:36px;width:100px">메시지 저장</button></div></div>
      <p class="tiny" style="margin:14px 2px;color:var(--text-2)">이 문장은 팀이 직접 수정하고 확정하는 최종 발표 주장이에요.</p>`}
    <div class="row between" style="margin-top:44px;align-items:flex-end"><div><h2 class="section-title" style="margin:0">발표 목차</h2>
      <p class="section-sub" style="margin:6px 0 0">조사 소주제와 별개로 발표 순서와 흐름을 구성해요. 끌어서 순서를 바꿀 수 있어요.</p></div>
      <button class="btn soft" id="sugO" style="width:220px;height:42px">✦ Took에게 목차 제안받기</button></div>
    <div style="height:14px"></div>
    <div id="ol">${items.map((o, n) => `<div class="outline-item" data-n="${n}" draggable="true">
      <span class="handle" title="끌어서 순서 바꾸기">⋮⋮</span>
      <span class="num">${String(n + 1).padStart(2, "0")}</span>
      <div class="grow"><input class="input bare ol-t" data-t value="${esc(o.title)}" placeholder="목차 제목">
        <input class="input bare ol-d" data-d value="${esc(o.description)}" placeholder="한 줄 설명"></div>
      <span class="pill gray" style="height:30px;width:100px;justify-content:center">연결 자료 ${o.materialIds.length}건</span>
      <button class="link" data-link style="white-space:nowrap;margin:0 6px">자료 연결 ↗</button><button class="icon-btn" data-del title="삭제">×</button></div>`).join("")}</div>
    <button class="btn ghost block" id="addO" style="margin-top:22px">＋ &nbsp;발표 목차 추가</button>
    <div class="card row between" style="margin-top:22px;padding:26px 22px"><div><h3 style="font-size:15px">참고문헌</h3><p class="tiny" style="margin-top:10px;color:var(--text-2)">목차에 연결된 자료를 기준으로 출처를 정리해요.</p></div>
      <a class="link" id="refs" style="margin-right:6px">참고문헌 확인 →</a></div>`;
  const rerender = () => pageCompose(main, { soft: true });
  const saveOutline = () => api("PUT", `/rooms/${ROOM}/outline`, { items: items.filter((x) => x.title.trim()) });
  // 메시지 초안: 팀이 버튼을 눌렀을 때만 받음
  if ($("#firstDraft")) $("#firstDraft").onclick = async () => {
    progressModal("메시지 초안을 만들고 있어요", "모은 자료와 팀원 의견을 하나씩 읽고 있어요.");
    try { DASH.keyMessage = await api("POST", `/rooms/${ROOM}/key-message/draft`); closeLayerQuiet(); rerender(); toast("메시지 초안을 받았어요"); }
    catch (e) { closeLayerQuiet(); toast(e.message); }
  };
  if ($("#seeNotes")) $("#seeNotes").onclick = () => openDraftNotes(rerender);
  if ($("#saveKm")) $("#saveKm").onclick = async () => {
    const v = $("#km").value.trim(); if (!v) return toast("우리 팀의 주장을 써 주세요");
    DASH.keyMessage = await api("PUT", `/rooms/${ROOM}/key-message`, { keyMessage: v });
    editingKm = false; toast("핵심 메시지를 저장했어요"); rerender();
  };
  if ($("#editKm")) $("#editKm").onclick = () => { editingKm = true; rerender(); };
  if ($("#useDraft")) $("#useDraft").onclick = () => { $("#km").value = km.draft; $("#km").focus(); };
  if ($("#reDraft")) $("#reDraft").onclick = async () => {
    editingKm = true;
    progressModal("메시지 초안을 다시 만들고 있어요", "자료와 팀원 의견을 다시 읽고 있어요. 팀이 쓴 메시지는 그대로 남아요.");
    try { DASH.keyMessage = await api("POST", `/rooms/${ROOM}/key-message/draft`); closeLayerQuiet(); rerender(); }
    catch (e) { closeLayerQuiet(); toast(e.message); rerender(); }
  };
  $("#sugO").onclick = async () => {
    progressModal("발표 목차를 제안하고 있어요", "모은 자료와 핵심 메시지를 보고 발표 흐름을 짜고 있어요.");
    let sug;
    try { sug = (await api("POST", `/rooms/${ROOM}/outline/suggest`)).items; }
    catch (e) { closeLayerQuiet(); return toast(e.message); }
    if (!sug.length) { closeLayerQuiet(); return toast("자료가 더 모이면 제안할 수 있어요"); }
    const has = items.some((x) => x.title.trim());
    openLayer(`<div class="modal wide"><div class="row between"><h3 style="margin:0">✦ Took이 제안한 발표 목차</h3><button class="close" data-x>✕</button></div>
      <p class="small muted" style="margin:6px 0 16px">출발점이에요. 가져온 뒤 제목·설명·순서·연결 자료를 팀이 직접 고쳐 주세요.</p>
      <div class="sug-list">${sug.map((o, n) => `<div class="sug-item"><span class="num">${String(n + 1).padStart(2, "0")}</span><div class="grow"><b class="small">${esc(o.title)}</b>
        <p class="tiny" style="margin-top:4px;color:var(--text-2)">${esc(o.description)}</p></div><span class="pill gray sm">자료 ${o.materialIds.length}건</span></div>`).join("")}</div>
      <div class="row" style="margin-top:20px">${has ? `<button class="btn grow" id="sugReplace">지금 목차 대신 쓰기</button><button class="btn ghost grow" id="sugAppend">아래에 이어 붙이기</button>`
        : `<button class="btn grow" id="sugReplace">이 목차로 시작하기</button>`}</div></div>`);
    const apply = async (replace) => {
      const add = sug.map((o) => ({ title: o.title, description: o.description, materialIds: o.materialIds }));
      if (replace) items.splice(0, items.length, ...add); else items.push(...add);
      await saveOutline(); closeLayerQuiet(); toast("목차를 가져왔어요. 자유롭게 고쳐 보세요"); rerender();
    };
    $("#sugReplace").onclick = () => apply(true);
    if ($("#sugAppend")) $("#sugAppend").onclick = () => apply(false);
  };
  $("#addO").onclick = async () => { items.push({ title: "새 목차", description: "", materialIds: [] }); await saveOutline(); rerender(); };
  const autosave = () => { clearTimeout(saveTimer); saveTimer = setTimeout(saveOutline, 700); };
  let dragFrom = null;
  $$("#ol [data-n]").forEach((row) => {
    const n = +row.dataset.n;
    $("[data-t]", row).oninput = (e) => { items[n].title = e.target.value; autosave(); };
    $("[data-d]", row).oninput = (e) => { items[n].description = e.target.value; autosave(); };
    $("[data-del]", row).onclick = async () => { items.splice(n, 1); await saveOutline(); rerender(); };
    row.ondragstart = (e) => { if (e.target.tagName === "INPUT") return e.preventDefault(); dragFrom = n; row.classList.add("dragging"); };
    row.ondragend = () => row.classList.remove("dragging");
    row.ondragover = (e) => { e.preventDefault(); row.classList.add("drop-to"); };
    row.ondragleave = () => row.classList.remove("drop-to");
    row.ondrop = async (e) => {
      e.preventDefault(); row.classList.remove("drop-to");
      if (dragFrom === null || dragFrom === n) return;
      const [it] = items.splice(dragFrom, 1); items.splice(n, 0, it); dragFrom = null;
      await saveOutline(); rerender();
    };
    $("[data-link]", row).onclick = () => {
      const sel = new Set(items[n].materialIds);
      const groups = [...DASH.subtopics.map((s) => [s.title, done.filter((m) => m.subtopic?.id === s.id)]), ["미분류", done.filter((m) => !m.subtopic)]].filter((g) => g[1].length);
      openLayer(`<div class="modal wide"><div class="row between"><h3 style="margin:0">자료 연결 · ${esc(items[n].title)}</h3><button class="close" data-x>✕</button></div>
        <div class="mlist" style="margin:16px 0;max-height:50vh;overflow:auto">${groups.map(([t, ms]) => `<p class="small" style="font-weight:700;color:var(--primary-dark);margin:14px 0 2px">${esc(t)}</p>
          ${ms.map((m) => `<label><input type="checkbox" value="${m.id}" ${sel.has(m.id) ? "checked" : ""}><span class="grow">${esc(m.title)}</span><span class="tiny">${esc(m.publisher || "")}</span></label>`).join("")}`).join("") || '<p class="small muted">연결할 자료가 없어요.</p>'}</div>
        <button class="btn block" id="linkOk">연결하기</button></div>`);
      $("#linkOk").onclick = async () => {
        items[n].materialIds = $$(".mlist input:checked").map((x) => x.value);
        await saveOutline(); closeLayerQuiet(); rerender();
      };
    };
  });
  $("#refs").onclick = async () => {
    await saveOutline();
    const o = await api("GET", `/rooms/${ROOM}/outline`);
    openLayer(`<div class="modal wide"><div class="row between"><h3 style="margin:0">참고문헌</h3><button class="close" data-x>✕</button></div>
      <p class="small muted" style="margin:6px 0 14px">목차에 연결된 자료 ${o.references.length}건을 출처 기준으로 정리했어요.</p>
      ${o.references.length ? `<ol class="small" style="padding-left:20px;line-height:2">${o.references.map((r) => `<li>${esc(r)}</li>`).join("")}</ol>` : '<p class="small muted">목차에 자료를 연결하면 여기에 정리돼요.</p>'}
      <button class="btn ghost block" id="cpRef" style="margin-top:14px">복사하기</button></div>`);
    $("#cpRef").onclick = async () => { await navigator.clipboard.writeText(o.references.join("\n")); toast("참고문헌을 복사했어요"); };
  };
  $("#exp").onclick = async () => {
    await saveOutline();
    const FMT = [["pdf", "PDF", "바로 보거나 인쇄하기 좋아요"], ["docx", "Word (.docx)", "한글·워드에서 고쳐 쓰기 좋아요"], ["md", "Markdown (.md)", "노션·깃허브에 붙여 넣기 좋아요"]];
    openLayer(`<div class="modal" style="width:min(400px,92vw);padding:34px 28px 26px"><h3>발표 개요 내보내기</h3>
      <p class="muted small" style="margin:10px 0 20px">핵심 메시지, 목차별 세부 내용, 참고문헌을 한 파일로 정리해요.</p>
      <div class="fmt-list">${FMT.map(([k, l, d], n) => `<label class="fmt-opt"><input type="radio" name="fmt" value="${k}" ${n === 0 ? "checked" : ""}><span><b>${l}</b><small>${d}</small></span></label>`).join("")}</div>
      <div class="row" style="margin-top:22px;gap:8px"><button class="btn grow" id="expGo">내보내기</button><button class="btn ghost" data-x style="width:90px">취소</button></div></div>`);
    $("#expGo").onclick = async () => {
      const fmt = $("input[name=fmt]:checked").value;
      progressModal("발표 개요를 정리하고 있어요", "목차마다 연결한 자료를 읽고 세부 내용을 요약하고 있어요.");
      try {
        const ex = await api("GET", `/rooms/${ROOM}/export?fmt=${fmt}`);
        const bin = atob(ex.base64), arr = new Uint8Array(bin.length);
        for (let k = 0; k < bin.length; k++) arr[k] = bin.charCodeAt(k);
        const a = document.createElement("a");
        a.href = URL.createObjectURL(new Blob([arr], { type: ex.mime })); a.download = ex.filename; a.click();
        openLayer(`<div class="modal" style="width:min(344px,92vw);padding:40px 28px 26px"><h3>발표 개요 내보내기 완료</h3>
          <p class="muted small" style="margin:18px 0 22px">${esc(ex.filename)} 파일을 받았어요.</p>
          <div class="kv export-list"><div>✓ 팀이 확정한 핵심 메시지</div><div>✓ 발표 목차와 목차별 세부 내용</div><div>✓ 참고문헌</div></div>
          <button class="btn" data-x style="width:118px;margin-top:4px">확인</button></div>`);
      } catch (e) { closeLayerQuiet(); toast(e.message); }
    };
  };
}
