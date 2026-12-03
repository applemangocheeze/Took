"""Took 백엔드 (FastAPI) — ERD v4 · 크리틱 반영판
원칙: AI는 정리·질문, 판단·주장은 팀
실행: uvicorn main:app --reload  →  http://127.0.0.1:8000/docs
누가 보냈는지는 요청 머리(header)의 X-Member-Id 로 구분 (방 만들기·입장 응답에 들어 있음)

5단계와 API
  홈·생성      POST /my-rooms, POST /rooms, GET·POST /join/{inviteCode}
  ① 조사 계획   POST /rooms/{id}/plan/suggest (AI 추천), PUT /rooms/{id}/subtopics
  ② 역할 분담   POST·DELETE /subtopics/{id}/assignees
  ③ 자료 수집   POST /rooms/{id}/materials, GET·PATCH /materials/{id}, PUT /materials/{id}/note
  ④ 자료 점검   POST·GET /rooms/{id}/check, PATCH /check-issues/{id}, GET /rooms/{id}/questions
  ⑤ 발표 구성   PUT /rooms/{id}/key-message, PUT·GET /rooms/{id}/outline, GET /rooms/{id}/export
  홈            GET /rooms/{id}/dashboard,  실시간  WS /ws/rooms/{id}
"""
import asyncio
import hashlib
import hmac
import secrets
import json
import os
import re
import threading
import time
from datetime import date, datetime, timezone
from typing import Dict, List, Optional, Set

from fastapi import Depends, FastAPI, Header, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from sqlmodel import Session, select

import ai
import seed
from db import (CheckIssue, Material, MaterialFile, MaterialNote, Member, OutlineItem, OutlineMaterial, Room,
                SourceSuggestion, Subtopic, SubtopicAssignee, User, get_session, init_db, to_list, to_text)

# ── 점검 기준 (가설 · 테스트②로 확정 예정) ─────────────────
MIN_COUNT = 2                                   # 완료 자료 2건 이상
MIN_TRUST = 1                                   # 공신력 출처 1건 이상
TRUST = {"언론", "학술", "공공기관"}
OLD_YEARS = 3                                   # 3년 넘으면 '오래됨'
CAUTION = {"오래됨": "발행된 지 오래됐어요", "원출처확인": "다른 자료를 옮긴 글이라 원출처 확인이 필요해요",
           "정보부족": "작성자·날짜 정보가 없어요"}
DECISIONS = ["추가 조사", "충분", "팀과 검토"]
STATE_COMMENT = {"양호": "주요 근거가 비교적 고르게 수집됐어요.", "확인 필요": "일부 자료의 출처와 발행일을 확인해 주세요.",
                 "보완 필요": "빠진 관점과 관련 사례를 추가해 주세요."}
MAX_FILE_MB = 20

app = FastAPI(title="Took API", version="0.4")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

WEB_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "web")
@app.get("/favicon.ico", include_in_schema=False)
def favicon():                                   # 사파리 등은 사이트 맨 앞 주소의 아이콘을 먼저 찾음
    from fastapi.responses import FileResponse
    return FileResponse(os.path.join(WEB_DIR, "favicon.ico"), media_type="image/x-icon")


if os.path.isdir(WEB_DIR):                       # 프론트 파일(web 폴더)이 있으면 /app 에서 바로 열림
    app.mount("/app", StaticFiles(directory=WEB_DIR, html=True), name="web")


@app.middleware("http")
async def no_stale_app(request: Request, call_next):
    """화면 파일(/app)은 매번 새 버전인지 확인하게 (예전 화면이 캐시에 남지 않게)"""
    resp = await call_next(request)
    if request.url.path.startswith("/app"):
        resp.headers["Cache-Control"] = "no-cache"
    return resp


@app.get("/health/ai", summary="AI(Gemini) 연결 확인 — 키 설정 여부·모델·마지막 오류")
def health_ai():
    return ai.health()


@app.get("/health/search", include_in_schema=False)
def health_search(q: str = "팝업스토어 소비자", site: str = ""):
    """서버에서 어떤 검색 사이트에 닿는지 확인 (키·개인정보 없음)"""
    import re
    import requests as rq
    from urllib.parse import quote
    qq = quote(q)
    targets = {
        "ddg": f"https://html.duckduckgo.com/html/?q={qq}",
        "ddg_lite": f"https://lite.duckduckgo.com/lite/?q={qq}",
        "openalex": f"https://api.openalex.org/works?search={qq}&per-page=5",
        "riss": f"https://www.riss.kr/search/Search.do?isDetailSearch=N&searchGubun=true&viewYn=OP&query={qq}&colName=re_a_kor",
        "dbpia": f"https://www.dbpia.co.kr/search/topSearch?searchOption=all&query={qq}",
        "kci": f"https://www.kci.go.kr/kciportal/po/search/poTotalSearList.kci?sereArticleSearchBean.keyword={qq}",
        "scienceon": f"https://scienceon.kisti.re.kr/srch/selectPORSrchArticleList.do?searchKeyword={qq}",
        "daum_web": f"https://search.daum.net/search?w=web&q={qq}",
        "scholar": f"https://scholar.google.com/scholar?hl=ko&q={qq}",
        "bing_web": f"https://www.bing.com/search?q={qq}",
        "brave": f"https://search.brave.com/search?q={qq}",
        "semantic": f"https://api.semanticscholar.org/graph/v1/paper/search?query={qq}&limit=3",
        "crossref": f"https://api.crossref.org/works?query={qq}&rows=3",
        "naver_web": f"https://search.naver.com/search.naver?where=web&query={qq}",
        "kosis": f"https://kosis.kr/search/search.do?query={qq}",
    }
    def one(kv):
        k, u = kv
        try:
            r = rq.get(u, headers=ai.HEADERS, timeout=12)
            links = re.findall(r'href="(https?://[^"#]+)"', r.text)
            hosts = sorted({re.sub(r"^https?://([^/]+).*", r"\1", l) for l in links})[:25]
            return k, {"status": r.status_code, "len": len(r.text), "hosts": hosts}
        except Exception as e:
            return k, {"err": f"{type(e).__name__}"}
    from concurrent.futures import ThreadPoolExecutor
    if site:                                     # 한 사이트의 링크(주소·글자) 모양 보기
        r = rq.get(targets[site], headers=ai.HEADERS, timeout=15)
        anchors = re.findall(r"<a\b([^>]*)>(.*?)</a>", r.text, re.S)
        out = []
        for attrs, inner in anchors:
            t = re.sub(r"<[^>]+>", "", inner).strip()
            if len(t) >= 8 and re.search(r"[가-힣]", t):
                h = re.search(r'href="([^"]*)"', attrs)
                c = re.search(r'class="([^"]*)"', attrs)
                out.append([t[:60], (h.group(1) if h else "")[:120], (c.group(1) if c else "")[:40]])
        return {"status": r.status_code, "anchors": out[:60]}
    with ThreadPoolExecutor(8) as ex:
        return dict(ex.map(one, targets.items()))


@app.get("/", include_in_schema=False)
def _home():
    return RedirectResponse("/app/" if os.path.isdir(WEB_DIR) else "/docs")


# ── 실시간 공유: 방마다 웹소켓 묶음 → 바뀌면 "다시 불러와" 신호 ──
class Hub:
    def __init__(self):
        self.rooms: Dict[str, Set[WebSocket]] = {}
        self.loop: Optional[asyncio.AbstractEventLoop] = None

    async def send(self, room_id, msg):
        for ws in list(self.rooms.get(room_id, ())):
            try:
                await ws.send_json(msg)
            except Exception:
                self.rooms[room_id].discard(ws)

    def notify(self, room_id, kind, **extra):
        msg = {"type": kind, "roomId": room_id, **extra}
        try:
            asyncio.get_running_loop().create_task(self.send(room_id, msg))
        except RuntimeError:                         # 일반 함수(스레드) 안에서 불렸을 때
            if self.loop:
                asyncio.run_coroutine_threadsafe(self.send(room_id, msg), self.loop)


hub = Hub()


@app.on_event("startup")
async def _startup():
    init_db()
    seed.seed_demo()
    hub.loop = asyncio.get_running_loop()
    if not ai.FAKE:
        threading.Thread(target=backfill_dates, daemon=True).start()


def backfill_dates():
    """발행일·발행처를 못 찾은 예전 링크 자료를 다시 찾아 채움 (AI 안 씀, 페이지만 다시 읽음)"""
    from db import engine
    try:
        with Session(engine) as s:
            todo = s.exec(select(Material).where(Material.inputType == "link", Material.status == "완료",
                                                 Material.publishedAt == None).limit(200)).all()  # noqa: E711
            rooms, filled = set(), 0
            for m in todo:
                if not m.url:
                    continue
                info = ai.extract_url(m.url)
                if info.get("publishedAt"):
                    m.publishedAt = info["publishedAt"]
                    if info.get("publisher") and not m.publisher:
                        m.publisher = info["publisher"]
                    s.add(m); s.commit(); rooms.add(m.roomId); filled += 1
            for r in rooms:
                hub.notify(r, "materials")
            print(f"[날짜 채우기] 날짜 없는 링크 {len(todo)}건 중 {filled}건 채움", flush=True)
    except Exception as e:
        print("[날짜 채우기 오류]", type(e).__name__, e, flush=True)


@app.websocket("/ws/rooms/{roomId}")
async def ws_room(ws: WebSocket, roomId: str):
    await ws.accept()
    hub.rooms.setdefault(roomId, set()).add(ws)
    try:
        while True:
            await ws.receive_text()                  # 클라이언트 ping 용
    except WebSocketDisconnect:
        hub.rooms[roomId].discard(ws)


# ── 공통 도우미 ─────────────────────────────────────────
def err(code, error, message):
    raise HTTPException(status_code=code, detail={"error": error, "message": message})


def room_member(s: Session, room_id: str, member_id: Optional[str]):
    room = s.get(Room, room_id)
    if not room:
        err(404, "room_not_found", "링크가 만료됐어요")
    m = s.get(Member, member_id) if member_id else None
    if not m or m.roomId != room_id:
        err(403, "not_member", "이름을 입력하고 입장해 주세요")
    if m.role == REMOVED:
        err(403, "removed", "팀장이 이 프로젝트에서 내보냈어요. 다시 참여하려면 초대 링크로 들어와 주세요")
    return room, m


REMOVED = "내보냄"                                 # 팀장이 내보낸 팀원 (올린 자료·의견은 이름과 함께 남김)


def active_members(s, room_id):
    return [m for m in s.exec(select(Member).where(Member.roomId == room_id).order_by(Member.joinedAt)).all() if m.role != REMOVED]


def subtopics_of(s, room_id):
    return s.exec(select(Subtopic).where(Subtopic.roomId == room_id).order_by(Subtopic.orderNo)).all()


def flags_of(m):
    fs = [f for f in (m.cautionFlags or "").split(",") if f]
    if "정보부족" in fs and (m.publishedAt or m.publisher):     # 나중에 날짜·출처를 채웠으면 경고도 지움
        fs.remove("정보부족")
    # 원출처 확인은 블로그·SNS·위키가 남의 글을 옮긴 경우만. 캡처·언론·학술·기관 자료는 해당 없음
    if "원출처확인" in fs and (m.inputType == "capture" or m.sourceType not in ("블로그SNS", "위키")):
        fs.remove("원출처확인")
    return fs


def d_day(room):
    return (room.dueDate - date.today()).days if room.dueDate else None


# ════════════════════════════════════════════════════════
# ① 조사 계획 · 입장
# ════════════════════════════════════════════════════════
class RoomIn(BaseModel):
    title: str                                   # 발표 주제
    courseName: str = ""
    guideText: str = ""
    guideFileName: str = ""
    guideFileText: str = ""
    dueDate: Optional[date] = None
    ownerName: str                               # 카카오 로그인 대신 이름으로


# ════════════════════════════════════════════════════════
# 계정: 이름 + 비밀번호 (when2meet처럼 — 처음이면 만들고, 있으면 들어가기)
# ════════════════════════════════════════════════════════
def norm_name(n):
    return " ".join((n or "").split()).lower()


def hash_pw(pw, salt=None):
    salt = salt or secrets.token_hex(8)
    return salt + "$" + hashlib.pbkdf2_hmac("sha256", pw.encode(), salt.encode(), 120_000).hex()


def check_pw(pw, stored):
    salt, _, _h = (stored or "").partition("$")
    return bool(salt) and hmac.compare_digest(hash_pw(pw, salt), stored)


def current_user(s, token):
    if not token:
        return None
    return s.exec(select(User).where(User.token == token)).first()


def memberships(s, user):
    out = {}
    for m in s.exec(select(Member).where(Member.userId == user.id).order_by(Member.joinedAt)).all():
        if s.get(Room, m.roomId) and m.role != REMOVED:
            out.setdefault(m.roomId, m.id)
    return [{"roomId": r, "memberId": m} for r, m in out.items()]


class AuthIn(BaseModel):
    name: str
    password: str
    memberIds: List[str] = []                    # 이 브라우저에 있던 예전 참여 정보 → 계정에 붙이기


@app.post("/auth", summary="이름+비밀번호로 들어가기 (처음 쓰는 이름이면 새로 만들기)")
def auth(body: AuthIn, s: Session = Depends(get_session)):
    name = " ".join(body.name.split())
    if not name or len(name) > 20:
        err(400, "bad_name", "이름은 1~20자로 적어 주세요")
    if len(body.password) < 4:
        err(400, "bad_password", "비밀번호는 4자 이상으로 적어 주세요")
    user = s.exec(select(User).where(User.loginName == norm_name(name))).first()
    is_new = user is None
    if is_new:
        user = User(nickname=name, loginName=norm_name(name), pwHash=hash_pw(body.password), token=secrets.token_urlsafe(24))
        s.add(user); s.flush()
    elif not check_pw(body.password, user.pwHash):
        err(401, "wrong_password", "이미 있는 이름이에요. 비밀번호가 맞는지 확인하거나, 처음이라면 다른 이름을 써 주세요")
    for mid in dict.fromkeys(body.memberIds):        # 이 브라우저에서 쓰던 방들을 내 계정으로
        m = s.get(Member, mid)
        if m and not m.userId:
            m.userId = user.id; s.add(m)
    s.commit()
    return {"token": user.token, "name": user.nickname, "isNew": is_new, "memberships": memberships(s, user)}


@app.get("/me", summary="내 계정 · 참여한 프로젝트 (다른 기기에서도 같은 목록)")
def me(s: Session = Depends(get_session), x_user_token: str = Header(None)):
    user = current_user(s, x_user_token) or err(401, "need_login", "다시 들어와 주세요")
    return {"name": user.nickname, "memberships": memberships(s, user)}


@app.post("/rooms", summary="새 프로젝트 만들기 (발표 주제·강의명·마감일·안내문)")
def create_room(body: RoomIn, s: Session = Depends(get_session), x_user_token: str = Header(None)):
    room = Room(title=body.title.strip(), topic=body.title.strip(), courseName=body.courseName.strip(),
                guideText=body.guideText, dueDate=body.dueDate,
                guideFileName=body.guideFileName, guideFileText=body.guideFileText)
    s.add(room); s.flush()
    user = current_user(s, x_user_token)
    owner = Member(roomId=room.id, displayName=(user.nickname if user else body.ownerName.strip()) or "나", role="방 만든 사람",
                   userId=user.id if user else None)
    s.add(owner); s.commit()
    return {"roomId": room.id, "inviteCode": room.inviteCode, "memberId": owner.id}


class RoomPatch(BaseModel):
    title: Optional[str] = None
    courseName: Optional[str] = None
    dueDate: Optional[date] = None
    guideText: Optional[str] = None
    guideFileName: Optional[str] = None          # 바뀐 때만 보냄 ("" = 파일 빼기)
    guideFileText: Optional[str] = None


@app.patch("/rooms/{roomId}", summary="프로젝트 정보 수정 (발표 주제·강의명·마감일·안내문)")
def patch_room(roomId: str, body: RoomPatch, s: Session = Depends(get_session), x_member_id: str = Header(None)):
    room, _ = room_member(s, roomId, x_member_id)
    if body.title is not None and body.title.strip():
        room.title = room.topic = body.title.strip()
    if body.courseName is not None:
        room.courseName = body.courseName.strip()
    if body.dueDate is not None:
        room.dueDate = body.dueDate
    if body.guideText is not None:
        room.guideText = body.guideText
    if body.guideFileName is not None:
        room.guideFileName = body.guideFileName
        room.guideFileText = body.guideFileText or ""
    s.add(room); s.commit()
    hub.notify(roomId, "room")
    return {"roomId": room.id, "title": room.title, "courseName": room.courseName, "dueDate": room.dueDate,
            "guideText": room.guideText, "guideFileName": room.guideFileName}


@app.delete("/rooms/{roomId}/members/{memberId}", summary="팀원 내보내기 (팀장만 · 올린 자료와 의견은 남음)")
def remove_member(roomId: str, memberId: str, s: Session = Depends(get_session), x_member_id: str = Header(None)):
    room, me = room_member(s, roomId, x_member_id)
    if room.isDemo:
        err(403, "demo", "데모 프로젝트에서는 팀원을 내보낼 수 없어요")
    if me.role != "방 만든 사람":
        err(403, "owner_only", "팀장만 팀원을 내보낼 수 있어요")
    m = s.get(Member, memberId)
    if not m or m.roomId != roomId or m.role == REMOVED:
        err(404, "member_not_found", "팀원을 찾을 수 없어요")
    if m.id == me.id:
        err(400, "self", "팀장은 스스로 나갈 수 없어요. 먼저 팀장을 넘겨 주세요")
    for a in s.exec(select(SubtopicAssignee).where(SubtopicAssignee.memberId == m.id)).all():
        s.delete(a)                              # 맡은 소주제에서는 빠짐
    m.role = REMOVED
    s.add(m); s.commit()
    hub.notify(roomId, "members")
    return {"removed": m.id}


class OwnerIn(BaseModel):
    memberId: str


@app.post("/rooms/{roomId}/owner", summary="팀장 넘기기 (팀장만)")
def transfer_owner(roomId: str, body: OwnerIn, s: Session = Depends(get_session), x_member_id: str = Header(None)):
    room, me = room_member(s, roomId, x_member_id)
    if room.isDemo:
        err(403, "demo", "데모 프로젝트에서는 팀장을 바꿀 수 없어요")
    if me.role != "방 만든 사람":
        err(403, "owner_only", "팀장만 팀장을 넘길 수 있어요")
    m = s.get(Member, body.memberId)
    if not m or m.roomId != roomId or m.role == REMOVED or m.id == me.id:
        err(404, "member_not_found", "팀원을 찾을 수 없어요")
    m.role, me.role = "방 만든 사람", "팀원"
    s.add(m); s.add(me); s.commit()
    hub.notify(roomId, "members")
    return {"owner": m.id}


@app.delete("/rooms/{roomId}", summary="프로젝트 삭제 (방 만든 사람만 · 자료·의견·점검 결과 모두 삭제)")
def delete_room(roomId: str, s: Session = Depends(get_session), x_member_id: str = Header(None)):
    room, me = room_member(s, roomId, x_member_id)
    if room.isDemo:
        err(403, "demo_room", "데모 프로젝트는 삭제할 수 없어요")
    if me.role != "방 만든 사람":
        err(403, "not_owner", "프로젝트를 만든 사람만 삭제할 수 있어요")
    sub_ids = [x.id for x in subtopics_of(s, roomId)]
    mat_ids = [x.id for x in s.exec(select(Material).where(Material.roomId == roomId)).all()]
    out_ids = [x.id for x in s.exec(select(OutlineItem).where(OutlineItem.roomId == roomId)).all()]
    steps = [  # 자식 → 부모 순서로 지움 (PostgreSQL 외래키)
        select(OutlineMaterial).where(OutlineMaterial.outlineItemId.in_(out_ids or [""])),
        select(OutlineItem).where(OutlineItem.roomId == roomId),
        select(SourceSuggestion).where(SourceSuggestion.roomId == roomId),
        select(CheckIssue).where(CheckIssue.roomId == roomId),
        select(MaterialNote).where(MaterialNote.materialId.in_(mat_ids or [""])),
        select(MaterialFile).where(MaterialFile.materialId.in_(mat_ids or [""])),
        select(Material).where(Material.roomId == roomId),
        select(SubtopicAssignee).where(SubtopicAssignee.subtopicId.in_(sub_ids or [""])),
        select(Subtopic).where(Subtopic.roomId == roomId),
        select(Member).where(Member.roomId == roomId),
    ]
    for q in steps:
        for row in s.exec(q).all():
            s.delete(row)
        s.flush()
    s.delete(room); s.commit()
    hub.notify(roomId, "deleted")
    return {"deleted": roomId}


class SuggestIn(BaseModel):
    teamClaim: str = ""                          # 팀이 먼저 쓰는 한 줄 주장 (선택)


@app.post("/rooms/{roomId}/plan/suggest", summary="① AI 조사 소주제 추천 (소주제 + 검색 키워드 + 빠진 관점 질문)")
def suggest_plan(roomId: str, body: SuggestIn = SuggestIn(), s: Session = Depends(get_session),
                 x_member_id: str = Header(None)):
    room, _ = room_member(s, roomId, x_member_id)
    guide = "\n\n".join(x for x in (room.guideText.strip(), room.guideFileText.strip()) if x) \
        or f"발표 주제: {room.topic}\n강의: {room.courseName}"
    try:
        plan = ai.plan_research(guide, body.teamClaim)
    except Exception:
        err(503, "ai_busy", "Took이 잠시 바빠요. 조금 뒤 다시 눌러 주세요")
    used = {m.subtopicId for m in s.exec(select(Material).where(Material.roomId == roomId)).all()}
    keep = [x for x in subtopics_of(s, roomId) if not x.aiSuggested or x.id in used]   # 팀이 쓴 것·자료 있는 것은 유지
    drop = [x for x in subtopics_of(s, roomId) if x not in keep]
    for x in drop:
        for a in s.exec(select(SubtopicAssignee).where(SubtopicAssignee.subtopicId == x.id)).all():
            s.delete(a)
        for c in s.exec(select(CheckIssue).where(CheckIssue.subtopicId == x.id)).all():
            s.delete(c)
    s.flush()
    for x in drop:
        s.delete(x)
    s.flush()
    have = {x.title for x in keep}
    n = len(keep)
    for it in plan.get("subtopics", []):
        if it["title"] in have:
            continue
        n += 1
        s.add(Subtopic(roomId=roomId, title=it["title"], keywords=to_text(it.get("keywords", [])), aiSuggested=True, orderNo=n))
    if body.teamClaim.strip():
        room.teamClaim = body.teamClaim.strip()
    room.perspectiveHints = to_text(plan.get("perspectiveQuestions", []))
    s.add(room); s.commit()
    hub.notify(roomId, "subtopics")
    return {"subtopics": subtopics_out(s, roomId), "perspectiveQuestions": to_list(room.perspectiveHints)}


def subtopics_out(s, roomId):
    return [{"id": x.id, "title": x.title, "keywords": to_list(x.keywords), "aiSuggested": x.aiSuggested,
             "assignees": assignee_names(s, x.id)} for x in subtopics_of(s, roomId)]


class SubtopicIn(BaseModel):
    id: Optional[str] = None                     # 기존 소주제면 id, 새로 추가면 비움
    title: str
    keywords: List[str] = []


class SubtopicsIn(BaseModel):
    items: List[SubtopicIn]
    confirm: bool = True                         # '역할 분담 →' 누르면 조사 계획 확정


@app.put("/rooms/{roomId}/subtopics", summary="① 소주제 확정·수정 (팀이 고친 건 'AI 제안 수정'으로 셈)")
def set_subtopics(roomId: str, body: SubtopicsIn, s: Session = Depends(get_session), x_member_id: str = Header(None)):
    room, _ = room_member(s, roomId, x_member_id)
    old = {x.id: x for x in subtopics_of(s, roomId)}
    for i, it in enumerate(body.items, 1):
        st = old.pop(it.id, None) if it.id else None
        if st is None:
            st = Subtopic(roomId=roomId, title=it.title, keywords=to_text(it.keywords), orderNo=i)
        else:
            if st.aiSuggested and (st.title != it.title or to_list(st.keywords) != it.keywords):
                st.aiSuggested = False
                room.aiEditCount += 1
            st.title, st.keywords, st.orderNo = it.title, to_text(it.keywords), i
        s.add(st)
    for st in old.values():                      # 지운 소주제: 자료는 미분류로, 담당·점검 정리
        if st.aiSuggested:
            room.aiEditCount += 1
        for m in s.exec(select(Material).where(Material.subtopicId == st.id)).all():
            m.subtopicId = None; s.add(m)
        for a in s.exec(select(SubtopicAssignee).where(SubtopicAssignee.subtopicId == st.id)).all():
            s.delete(a)
        for c in s.exec(select(CheckIssue).where(CheckIssue.subtopicId == st.id)).all():
            s.delete(c)
        s.flush()                                # 자식(자료·담당·점검)을 먼저 정리한 뒤 소주제 삭제
        s.delete(st)
    if body.confirm:
        room.planConfirmed = True
    s.add(room); s.commit()
    hub.notify(roomId, "subtopics")
    return {"subtopics": subtopics_out(s, roomId)}


@app.get("/join/{inviteCode}", summary="초대 링크 열기 (방 이름·팀원 보여주기)")
def join_info(inviteCode: str, s: Session = Depends(get_session)):
    room = s.exec(select(Room).where(Room.inviteCode == inviteCode)).first()
    if not room:
        err(404, "room_not_found", "링크가 만료됐어요")
    members = active_members(s, room.id)
    return {"roomId": room.id, "title": room.title, "courseName": room.courseName, "topic": room.topic,
            "dueDate": room.dueDate, "dDay": d_day(room),
            "members": [{"id": m.id, "displayName": m.displayName, "role": m.role} for m in members]}


@app.post("/guide/extract", summary="과제 안내문 파일(PDF·Word·한글·TXT) → 글자")
async def guide_extract(request: Request):
    form = await request.form()
    f = form.get("file")
    if not f or isinstance(f, str):
        err(400, "file_required", "파일을 골라주세요")
    data = await f.read()
    try:
        text = ai.extract_guide_text(f.filename, data)
    except Exception:
        err(400, "unreadable", "파일을 읽지 못했어요. 내용을 복사해서 붙여넣어 주세요")
    if not text.strip():
        err(400, "empty", "파일에서 글자를 찾지 못했어요. 내용을 복사해서 붙여넣어 주세요")
    return {"text": text[:8000]}


class DemoIn(BaseModel):
    displayName: str = "체험 사용자"


@app.post("/demo/enter", summary="데모 프로젝트 둘러보기 (이름만 넣으면 데모 방에 팀원으로 입장)")
def demo_enter(body: DemoIn = DemoIn(), s: Session = Depends(get_session), x_user_token: str = Header(None)):
    room = s.exec(select(Room).where(Room.isDemo == True)).first()  # noqa: E712
    if not room:
        seed.seed_demo()
        room = s.exec(select(Room).where(Room.isDemo == True)).first()  # noqa: E712
    user = current_user(s, x_user_token)
    if user:
        old = s.exec(select(Member).where(Member.roomId == room.id, Member.userId == user.id)).first()
        if old:
            return {"roomId": room.id, "memberId": old.id, "title": room.title}
    m = Member(roomId=room.id, displayName=(user.nickname if user else body.displayName.strip()) or "체험 사용자",
               userId=user.id if user else None)
    s.add(m); s.commit()
    hub.notify(room.id, "members")
    return {"roomId": room.id, "memberId": m.id, "title": room.title}


STEPS = ["조사 계획", "역할 분담", "자료 수집", "자료 점검", "발표 구성"]


def stage_of(s, room):
    """지금 몇 단계인지 (1~5)"""
    subs = subtopics_of(s, room.id)
    if not room.planConfirmed or not subs:
        return 1
    if not s.exec(select(SubtopicAssignee).where(SubtopicAssignee.subtopicId.in_([x.id for x in subs]))).first():
        return 2
    if not s.exec(select(CheckIssue).where(CheckIssue.roomId == room.id)).first():
        return 3
    if not room.keyMessage and not s.exec(select(OutlineItem).where(OutlineItem.roomId == room.id)).first():
        return 4
    return 5


class MyRoomsIn(BaseModel):
    memberIds: List[str]                         # 이 브라우저에 저장된 내 참여 정보


@app.post("/my-rooms", summary="홈: 참여 프로젝트 목록 (브라우저에 저장된 memberId로 찾음)")
def my_rooms(body: MyRoomsIn, s: Session = Depends(get_session), x_user_token: str = Header(None)):
    out = []
    user = current_user(s, x_user_token)
    ids = list(body.memberIds) + ([x["memberId"] for x in memberships(s, user)] if user else [])
    seen = set()
    for mid in dict.fromkeys(ids):
        m = s.get(Member, mid)
        room = s.get(Room, m.roomId) if m else None
        if not room or room.id in seen or m.role == REMOVED:
            continue
        seen.add(room.id)
        st = stage_of(s, room)
        out.append({"roomId": room.id, "memberId": m.id, "title": room.title, "courseName": room.courseName,
                    "dueDate": room.dueDate, "dDay": d_day(room), "stage": st, "stageLabel": STEPS[st - 1],
                    "memberCount": len(active_members(s, room.id)),
                    "isDemo": room.isDemo, "isOwner": m.role == "방 만든 사람" and not room.isDemo, "plan": room.plan or "free"})
    out.sort(key=lambda r: (r["dDay"] is None, r["dDay"] if r["dDay"] is not None else 0))
    return {"rooms": out}


class JoinIn(BaseModel):
    displayName: str


@app.post("/join/{inviteCode}", summary="초대 링크로 입장 (이름만)")
def join(inviteCode: str, body: JoinIn, s: Session = Depends(get_session), x_user_token: str = Header(None)):
    room = s.exec(select(Room).where(Room.inviteCode == inviteCode)).first()
    if not room:
        err(404, "room_not_found", "링크가 만료됐어요")
    user = current_user(s, x_user_token)
    if user:                                     # 이미 참여한 사람은 그대로 들어가기 (다른 기기에서 와도)
        old = s.exec(select(Member).where(Member.roomId == room.id, Member.userId == user.id)).first()
        if old:
            if old.role == REMOVED:              # 내보내진 사람이 초대 링크로 다시 오면 팀원으로 복귀
                old.role = "팀원"; s.add(old); s.commit(); hub.notify(room.id, "members")
            return {"roomId": room.id, "memberId": old.id, "title": room.title}
    m = Member(roomId=room.id, displayName=(user.nickname if user else body.displayName.strip()) or "팀원",
               userId=user.id if user else None)
    s.add(m); s.commit()
    hub.notify(room.id, "members")
    return {"roomId": room.id, "memberId": m.id, "title": room.title}


# ════════════════════════════════════════════════════════
# ② 역할 분담 (소주제마다 여러 명)
# ════════════════════════════════════════════════════════
class AssignIn(BaseModel):
    memberId: Optional[str] = None               # 비우면 나


def target_member(s, st, me, member_id):
    if not member_id or member_id == me.id:
        return me
    t = s.get(Member, member_id)
    if not t or t.roomId != st.roomId:
        err(400, "bad_member", "팀원을 다시 골라주세요")
    return t


@app.post("/subtopics/{subtopicId}/assignees", summary="② 담당자 지정 (나 또는 다른 팀원, 여러 명 가능)")
def take_subtopic(subtopicId: str, body: AssignIn = AssignIn(), s: Session = Depends(get_session),
                  x_member_id: str = Header(None)):
    st = s.get(Subtopic, subtopicId) or err(404, "subtopic_not_found", "소주제를 찾을 수 없어요")
    _, me = room_member(s, st.roomId, x_member_id)
    m = target_member(s, st, me, body.memberId)
    if not s.get(SubtopicAssignee, (st.id, m.id)):
        s.add(SubtopicAssignee(subtopicId=st.id, memberId=m.id)); s.commit()
    hub.notify(st.roomId, "assignees")
    return {"subtopicId": st.id, "assignees": assignee_names(s, st.id)}


@app.delete("/subtopics/{subtopicId}/assignees", summary="② 담당자 빼기 (?memberId= 비우면 나)")
def leave_subtopic(subtopicId: str, memberId: Optional[str] = None, s: Session = Depends(get_session),
                   x_member_id: str = Header(None)):
    st = s.get(Subtopic, subtopicId) or err(404, "subtopic_not_found", "소주제를 찾을 수 없어요")
    _, me = room_member(s, st.roomId, x_member_id)
    m = target_member(s, st, me, memberId)
    a = s.get(SubtopicAssignee, (st.id, m.id))
    if a:
        s.delete(a); s.commit()
    hub.notify(st.roomId, "assignees")
    return {"subtopicId": st.id, "assignees": assignee_names(s, st.id)}


def assignee_names(s, subtopic_id):
    rows = s.exec(select(SubtopicAssignee).where(SubtopicAssignee.subtopicId == subtopic_id)).all()
    return [{"id": r.memberId, "displayName": s.get(Member, r.memberId).displayName} for r in rows]


# ════════════════════════════════════════════════════════
# ③ 자료 수집
# ════════════════════════════════════════════════════════
MATERIAL_FORM = {"requestBody": {"required": True, "content": {"multipart/form-data": {"schema": {
    "type": "object", "required": ["inputType"],
    "properties": {
        "inputType": {"type": "string", "description": "link | capture | pdf | memo"},
        "url": {"type": "string"},
        "memoText": {"type": "string"},
        "retryOf": {"type": "string", "description": "읽기 실패한 자료 id (캡처로 다시 올릴 때)"},
        "files": {"type": "array", "items": {"type": "string", "format": "binary"},
                  "description": "캡처·PDF (링크만 올릴 땐 비워두기)"}}}}}}}


@app.post("/rooms/{roomId}/materials", status_code=201, summary="③ 자료 던지기 (링크·캡처·PDF·메모) → 요약·소주제·출처",
          openapi_extra=MATERIAL_FORM)
async def add_material(roomId: str, request: Request, x_member_id: str = Header(None), s: Session = Depends(get_session)):
    form = await request.form()                  # 폼을 직접 읽음 (Swagger 빈 파일 칸 '' 무시)
    inputType = (form.get("inputType") or "").strip()
    url = (form.get("url") or "").strip() or None
    memoText = (form.get("memoText") or "").strip() or None
    retryOf = (form.get("retryOf") or "").strip() or None
    files = [f for f in form.getlist("files") if not isinstance(f, str) and getattr(f, "filename", "")]
    if inputType not in ("link", "capture", "pdf", "memo"):
        err(400, "bad_input_type", "inputType은 link·capture·pdf·memo 중 하나예요")
    room, member = room_member(s, roomId, x_member_id)
    subs = subtopics_of(s, roomId)
    t0 = time.time()
    mat = s.get(Material, retryOf) if retryOf else None
    if not mat or mat.roomId != roomId:
        mat = Material(roomId=roomId, addedByMemberId=member.id, inputType=inputType, url=url)
    mat.inputType = inputType

    payload, uploads = [], []
    for f in files:
        data = await f.read()
        if len(data) > MAX_FILE_MB * 1024 * 1024:
            err(400, "file_too_large", "파일을 나눠 올려주세요")
        mime = f.content_type or ("application/pdf" if f.filename.lower().endswith(".pdf") else "image/png")
        payload.append((data, mime))
        uploads.append((f.filename, mime, data))

    text, title, video_url, info = "", "", None, {}
    if inputType == "link":
        if not url:
            err(400, "url_required", "링크를 넣어주세요")
        info = await run_in_threadpool(ai.extract_url, url)
        text, title = info["text"], info["title"]
        if info.get("pdf_bytes") and not uploads:          # PDF 링크 → 원본도 저장해 상세에서 바로 보기
            name = url.split("?")[0].rstrip("/").split("/")[-1] or "document.pdf"
            uploads = [(name if name.lower().endswith(".pdf") else name + ".pdf", "application/pdf", info["pdf_bytes"])]
        if len(text) < ai.MIN_TEXT and info.get("pdf_bytes"):
            payload = [(info["pdf_bytes"], "application/pdf")]
        elif len(text) < ai.MIN_TEXT and info.get("youtube"):
            video_url = info["youtube"]                    # 자막이 없거나 막힘 → 영상 자체를 AI에게
        elif len(text) < ai.MIN_TEXT:                    # 본문을 못 읽음 → 캡처 요청
            mat.title, mat.status = title or url, "읽기실패"
            mat.processingSec = round(time.time() - t0, 1)
            s.add(mat); s.commit()
            hub.notify(roomId, "materials")
            return {"materialId": mat.id, "status": "읽기실패", "message": "캡처를 올려주세요",
                    "title": mat.title, "processingSec": mat.processingSec}
    elif inputType == "memo":
        text = memoText or ""
    elif not payload:
        err(400, "file_required", "캡처나 PDF 파일을 올려주세요")

    try:
        r, _ = await run_in_threadpool(ai.classify, room.topic, [x.title for x in subs], text, title, payload or None, video_url)
    except Exception as e:                               # AI 오류 → 읽기 실패로 두고 캡처·재시도 안내
        ai.LAST_ERROR = f"classify {type(e).__name__}: {str(e)[:300]}"
        print("[자료 정리 오류]", ai.LAST_ERROR, flush=True)
        mat.title = mat.title or title or (url or "자료")
        mat.status = "읽기실패"; mat.processingSec = round(time.time() - t0, 1)
        s.add(mat); s.flush(); save_files(s, mat, uploads); s.commit()
        hub.notify(roomId, "materials")
        return {"materialId": mat.id, "status": "읽기실패", "message": "자료를 정리하지 못했어요. 캡처를 올려주세요",
                "title": mat.title, "processingSec": mat.processingSec}

    by_name = {x.title: x for x in subs}
    main = by_name.get(r.get("subtopic")) if r.get("related", True) else None
    mat.title = r.get("title") or title or (url or "메모")
    mat.summary = "\n".join(r.get("summary", [])[:3])
    mat.subtopicId = main.id if main else None
    mat.sourceType = r.get("sourceType", "")
    mat.publisher = info.get("publisher") or r.get("publisher") or ""      # 페이지·채널 정보가 있으면 우선
    mat.publishedAt = info.get("publishedAt") or r.get("publishedAt")      # 기사 메타데이터·유튜브 업로드일 우선
    flags = list(r.get("cautionFlags") or [])
    if mat.publishedAt and mat.publisher and "정보부족" in flags:
        flags.remove("정보부족")
    if mat.publishedAt and mat.publishedAt[:4].isdigit() and date.today().year - int(mat.publishedAt[:4]) >= OLD_YEARS:
        flags.append("오래됨")
    mat.cautionFlags = ",".join(dict.fromkeys(flags))
    mat.status = "완료"
    mat.processingSec = round(time.time() - t0, 1)
    s.add(mat); s.flush(); save_files(s, mat, uploads); s.commit()
    hub.notify(roomId, "materials", materialId=mat.id)
    return {"materialId": mat.id, "status": "완료", **material_out(s, mat, member.id)}


def save_files(s, mat, uploads):
    """올린 캡처·PDF 원본 저장 (다시 올리면 바꿔 끼움)"""
    if not uploads:
        return
    for old in s.exec(select(MaterialFile).where(MaterialFile.materialId == mat.id)).all():
        s.delete(old)
    s.flush()
    for i, (name, mime, data) in enumerate(uploads):
        s.add(MaterialFile(materialId=mat.id, orderNo=i, filename=name or f"file{i + 1}", mime=mime, size=len(data), data=data))


BLOG_HOSTS = ("blog.naver.com", "m.blog.naver.com", "tistory.com", "brunch.co.kr", "velog.io", "medium.com", "post.naver.com")


def kind_of(m):
    """자료 종류 꼬리표: 뉴스·유튜브·블로그·논문·기관·웹·이미지·PDF·메모"""
    if m.inputType == "capture":
        return "이미지"
    if m.inputType == "pdf":
        return "PDF"
    if m.inputType == "memo":
        return "메모"
    u = (m.url or "").lower()
    if "youtube.com" in u or "youtu.be" in u:
        return "유튜브"
    if any(h in u for h in BLOG_HOSTS) or m.sourceType == "블로그SNS":
        return "블로그"
    if u.endswith(".pdf"):
        return "PDF"
    return {"언론": "뉴스", "학술": "논문", "공공기관": "기관", "위키": "위키", "영상": "영상"}.get(m.sourceType, "웹")


def files_of(s, material_id):
    rows = s.exec(select(MaterialFile.id, MaterialFile.filename, MaterialFile.mime, MaterialFile.size)
                  .where(MaterialFile.materialId == material_id).order_by(MaterialFile.orderNo)).all()
    return [{"id": r[0], "name": r[1], "mime": r[2], "size": r[3], "url": f"/files/{r[0]}"} for r in rows]


def material_out(s, m, me=None, detail=True):
    names = {x.id: x.displayName for x in s.exec(select(Member).where(Member.roomId == m.roomId)).all()}
    st = s.get(Subtopic, m.subtopicId) if m.subtopicId else None
    out = {"id": m.id, "title": m.title, "inputType": m.inputType, "url": m.url, "status": m.status,
           "subtopic": {"id": st.id, "title": st.title} if st else None,
           "sourceType": m.sourceType, "publisher": m.publisher, "publishedAt": m.publishedAt,
           "cautionFlags": [{"flag": f, "message": CAUTION.get(f, f)} for f in flags_of(m)],
           "isKey": m.isKey, "addedBy": names.get(m.addedByMemberId), "kind": kind_of(m),
           "subtopicByTeam": m.subtopicEdited,
           "createdAt": m.createdAt.isoformat() if m.createdAt else None}
    notes = sorted(s.exec(select(MaterialNote).where(MaterialNote.materialId == m.id)).all(),
                   key=lambda n: (n.createdAt or n.updatedAt).replace(tzinfo=None))
    out["reviewedCount"] = sum(n.reviewed for n in notes)
    out["noteCount"] = sum(bool(n.note.strip()) for n in notes)
    if detail:
        out["summary"] = [x for x in m.summary.split("\n") if x]
        out["processingSec"] = m.processingSec
        out["files"] = files_of(s, m.id)
        out["notes"] = [{"id": n.id, "memberId": n.memberId, "displayName": names.get(n.memberId), "note": n.note,
                         "reviewed": n.reviewed, "isMine": n.memberId == me,
                         "updatedAt": n.updatedAt.isoformat()} for n in notes]
    return out


@app.get("/files/{fileId}", summary="③ 올린 캡처·PDF 원본 보기 (새 창)")
def get_file(fileId: str, s: Session = Depends(get_session)):
    f = s.get(MaterialFile, fileId) or err(404, "file_not_found", "파일을 찾을 수 없어요")
    from urllib.parse import quote
    return Response(content=f.data, media_type=f.mime or "application/octet-stream",
                    headers={"Content-Disposition": f"inline; filename*=UTF-8''{quote(f.filename or 'file')}",
                             "Cache-Control": "private, max-age=3600"})


@app.get("/rooms/{roomId}/materials", summary="③ 자료 목록 (소주제로 거르기: ?subtopicId= / 미분류: ?subtopicId=none)")
def list_materials(roomId: str, subtopicId: Optional[str] = None, s: Session = Depends(get_session),
                   x_member_id: str = Header(None)):
    room_member(s, roomId, x_member_id)
    q = select(Material).where(Material.roomId == roomId)
    if subtopicId == "none":
        q = q.where(Material.subtopicId == None)  # noqa: E711
    elif subtopicId:
        q = q.where(Material.subtopicId == subtopicId)
    mats = sorted(s.exec(q.order_by(Material.createdAt.desc())).all(),
                  key=lambda m: -1 if m.boardOrder is None else m.boardOrder)   # 끌어서 정한 순서, 새 자료는 맨 위
    return {"materials": [material_out(s, m, x_member_id, detail=False) for m in mats]}


class BoardOrderIn(BaseModel):
    subtopicId: Optional[str] = None             # 비우면 미분류 칸
    ids: List[str]


@app.put("/rooms/{roomId}/materials/order", summary="③ 자료함에서 끌어서 순서·소주제 바꾸기 (한 칸의 자료 id를 위에서부터)")
def board_order(roomId: str, body: BoardOrderIn, s: Session = Depends(get_session), x_member_id: str = Header(None)):
    room, _ = room_member(s, roomId, x_member_id)
    if body.subtopicId:
        st = s.get(Subtopic, body.subtopicId)
        if not st or st.roomId != roomId:
            err(400, "bad_subtopic", "소주제를 다시 골라주세요")
    for i, mid in enumerate(dict.fromkeys(body.ids)):
        m = s.get(Material, mid)
        if not m or m.roomId != roomId:
            continue
        if m.subtopicId != (body.subtopicId or None):
            m.subtopicId = body.subtopicId or None
            m.subtopicEdited = True
            room.aiEditCount += 1
        m.boardOrder = i
        s.add(m)
    s.add(room); s.commit()
    hub.notify(roomId, "materials")
    return {"ok": True}


@app.get("/materials/{materialId}", summary="③ 자료 상세 (요약·출처·주의 + 팀원의 생각)")
def get_material(materialId: str, s: Session = Depends(get_session), x_member_id: str = Header(None)):
    mat = s.get(Material, materialId) or err(404, "material_not_found", "자료를 찾을 수 없어요")
    room_member(s, mat.roomId, x_member_id)
    return material_out(s, mat, x_member_id)


class MaterialPatch(BaseModel):
    subtopicId: Optional[str] = None
    unsort: bool = False
    isKey: Optional[bool] = None
    publishedAt: Optional[str] = None            # 날짜를 못 찾았을 때 팀이 직접 입력 (YYYY-MM-DD, ""면 지움)
    publisher: Optional[str] = None
    title: Optional[str] = None                  # 자동으로 들어간 제목을 팀이 고치기


@app.patch("/materials/{materialId}", summary="③ 소주제 옮기기(=AI 분류 수정) · ⭐ 핵심 자료")
def patch_material(materialId: str, body: MaterialPatch, s: Session = Depends(get_session), x_member_id: str = Header(None)):
    mat = s.get(Material, materialId) or err(404, "material_not_found", "자료를 찾을 수 없어요")
    room, _ = room_member(s, mat.roomId, x_member_id)
    before = mat.subtopicId
    if body.unsort:
        mat.subtopicId = None
    elif body.subtopicId:
        st = s.get(Subtopic, body.subtopicId)
        if not st or st.roomId != mat.roomId:
            err(400, "bad_subtopic", "소주제를 다시 골라주세요")
        mat.subtopicId = st.id
    if mat.subtopicId != before:
        room.aiEditCount += 1; s.add(room)
        mat.subtopicEdited = True                    # 팀이 직접 바꿈 → 화면에서 'AI 분류' 대신 '소주제'로 표시
    if body.isKey is not None:
        mat.isKey = body.isKey
    if body.publishedAt is not None:
        mat.publishedAt = ai._norm_date(body.publishedAt) if body.publishedAt.strip() else None
    if body.publisher is not None:
        mat.publisher = body.publisher.strip()[:80]
    if body.title is not None and body.title.strip():
        mat.title = body.title.strip()[:120]
    s.add(mat); s.commit()
    hub.notify(mat.roomId, "materials", materialId=mat.id)
    return material_out(s, mat, x_member_id)


@app.delete("/materials/{materialId}", summary="③ 자료 삭제 (팀원 의견·원본 파일·목차 연결도 함께)")
def delete_material(materialId: str, s: Session = Depends(get_session), x_member_id: str = Header(None)):
    mat = s.get(Material, materialId) or err(404, "material_not_found", "자료를 찾을 수 없어요")
    room_member(s, mat.roomId, x_member_id)
    for model in (MaterialFile, MaterialNote, OutlineMaterial):
        for row in s.exec(select(model).where(model.materialId == materialId)).all():
            s.delete(row)
    s.flush()
    rid = mat.roomId
    s.delete(mat); s.commit()
    hub.notify(rid, "materials")
    return {"ok": True}


class NoteIn(BaseModel):
    note: Optional[str] = None
    reviewed: Optional[bool] = None


@app.put("/materials/{materialId}/note", summary="③ 팀원의 생각 쓰기 · 원문 검토 완료 체크 (내 것)")
def put_note(materialId: str, body: NoteIn, s: Session = Depends(get_session), x_member_id: str = Header(None)):
    mat = s.get(Material, materialId) or err(404, "material_not_found", "자료를 찾을 수 없어요")
    _, m = room_member(s, mat.roomId, x_member_id)
    n = s.exec(select(MaterialNote).where(MaterialNote.materialId == mat.id, MaterialNote.memberId == m.id)).first() \
        or MaterialNote(materialId=mat.id, memberId=m.id)
    if body.note is not None:
        n.note = body.note.strip()
    if body.reviewed is not None:
        n.reviewed = body.reviewed
    n.updatedAt = datetime.now(timezone.utc)
    s.add(n); s.commit()
    hub.notify(mat.roomId, "notes", materialId=mat.id)
    return material_out(s, mat, m.id)


class NoteText(BaseModel):
    note: str


@app.post("/materials/{materialId}/notes", summary="③ 의견 남기기 (한 사람이 여러 개 남길 수 있음)")
def add_note(materialId: str, body: NoteText, s: Session = Depends(get_session), x_member_id: str = Header(None)):
    mat = s.get(Material, materialId) or err(404, "material_not_found", "자료를 찾을 수 없어요")
    _, m = room_member(s, mat.roomId, x_member_id)
    if not body.note.strip():
        err(400, "empty_note", "의견을 적어 주세요")
    s.add(MaterialNote(materialId=mat.id, memberId=m.id, note=body.note.strip()[:300])); s.commit()
    hub.notify(mat.roomId, "notes", materialId=mat.id)
    return material_out(s, mat, m.id)


def my_note(s, note_id, x_member_id):
    n = s.get(MaterialNote, note_id) or err(404, "note_not_found", "의견을 찾을 수 없어요")
    mat = s.get(Material, n.materialId)
    _, m = room_member(s, mat.roomId, x_member_id)
    if n.memberId != m.id:
        err(403, "not_mine", "내가 남긴 의견만 고치거나 지울 수 있어요")
    return n, mat, m


@app.patch("/notes/{noteId}", summary="③ 내 의견 고치기")
def edit_note(noteId: str, body: NoteText, s: Session = Depends(get_session), x_member_id: str = Header(None)):
    n, mat, m = my_note(s, noteId, x_member_id)
    if not body.note.strip():
        err(400, "empty_note", "의견을 적어 주세요")
    n.note = body.note.strip()[:300]; n.updatedAt = datetime.now(timezone.utc)
    s.add(n); s.commit()
    hub.notify(mat.roomId, "notes", materialId=mat.id)
    return material_out(s, mat, m.id)


@app.delete("/notes/{noteId}", summary="③ 내 의견 지우기")
def remove_note(noteId: str, s: Session = Depends(get_session), x_member_id: str = Header(None)):
    n, mat, m = my_note(s, noteId, x_member_id)
    s.delete(n); s.commit()
    hub.notify(mat.roomId, "notes", materialId=mat.id)
    return material_out(s, mat, m.id)


# ════════════════════════════════════════════════════════
# ④ 자료 점검 — 판정은 코드 규칙, AI는 질문·검색어만
# ════════════════════════════════════════════════════════
def rule_issues(st, mats):
    """소주제 하나 → [(state, issueType, reason)] (빈 목록이면 양호)"""
    done = [m for m in mats if m.status == "완료"]
    trust = [m for m in done if m.sourceType in TRUST]
    out = []
    if not done:
        out.append(("보완 필요", "조사 누락", "아직 정리된 자료가 없어요"))
    elif len(done) < MIN_COUNT or len(trust) < MIN_TRUST:
        why = []
        if len(done) < MIN_COUNT:
            why.append(f"자료 {len(done)}건 (기준 {MIN_COUNT}건)")
        if len(trust) < MIN_TRUST:
            why.append("언론·학술·공공기관 자료가 없어요")
        out.append(("보완 필요", "근거 부족", " · ".join(why)))
    elif len(done) >= 2 and len({(m.publisher or "").strip() for m in done}) == 1 and (done[0].publisher or "").strip():
        # 출처 종류가 같아도(예: 모두 언론) 여러 곳이면 괜찮음. 한 곳(같은 언론사·기관)에서만 나왔을 때만 관점 누락
        out.append(("보완 필요", "관점 누락", f"자료 {len(done)}건이 모두 '{done[0].publisher.strip()}' 한 곳에서 나왔어요"))
    old = [m for m in done if "오래됨" in flags_of(m)]
    now_y = date.today().year
    if is_current_topic(st.title):                   # '현황·동향·시장·트렌드' 소주제는 2년 지난 자료도 오래된 것으로 봄
        old += [m for m in done if m not in old and (m.publishedAt or "")[:4].isdigit() and now_y - int(m.publishedAt[:4]) >= CURRENT_YEARS]
    if old:
        tail = " (현황을 다루는 소주제라 최근 자료가 필요해요)" if is_current_topic(st.title) else ""
        out.append(("확인 필요", "자료 주의", " · ".join(f"'{m.title[:20]}' {(m.publishedAt or '')[:4]}년 자료예요" if (m.publishedAt or "")[:4].isdigit()
                                                      else f"'{m.title[:20]}' {CAUTION['오래됨']}" for m in old[:3]) + tail))
    src = [(m, f) for m in done for f in flags_of(m) if f == "원출처확인"]   # 날짜·작성자 없는 자료(PDF 등)는 점검에서 문제 삼지 않음
    if src:
        out.append(("확인 필요", "출처 확인", " · ".join(f"'{m.title[:20]}' {CAUTION[f]}" for m, f in src[:3])))
    return out


CURRENT_YEARS = 2
CURRENT_WORDS = ("현황", "동향", "시장", "트렌드", "최근", "실태", "현재")


def is_current_topic(title):
    return any(w in (title or "") for w in CURRENT_WORDS)


def flagged_ids(mats, itype, st=None):
    want = {"자료 주의": {"오래됨"}, "출처 확인": {"원출처확인"}}.get(itype)
    ids = [m.id for m in mats if want and want & set(flags_of(m))]
    if itype == "자료 주의" and st is not None and is_current_topic(st.title):
        y = date.today().year
        ids += [m.id for m in mats if m.id not in ids and m.status == "완료" and (m.publishedAt or "")[:4].isdigit()
                and y - int(m.publishedAt[:4]) >= CURRENT_YEARS]
    return ids


def overall_state(issues):
    states = {i[0] if isinstance(i, tuple) else i.state for i in issues}
    return "보완 필요" if "보완 필요" in states else "확인 필요" if "확인 필요" in states else "양호"


def issue_out(s, c, names=None):
    st = s.get(Subtopic, c.subtopicId) if c.subtopicId else None
    return {"id": c.id, "subtopic": {"id": st.id, "title": st.title} if st else None, "state": c.state,
            "issueType": c.issueType, "reason": c.reason, "question": c.question, "questionType": c.questionType,
            "leads": [l if isinstance(l, dict) else {"title": l, "hint": ""} for l in to_list(c.keywords)],
            "decision": c.decision,
            "decidedBy": (names or {}).get(c.decidedBy), "active": c.active}


class CheckIn(BaseModel):
    subtopicIds: Optional[List[str]] = None


@app.post("/rooms/{roomId}/check", summary="④ 자료 점검 실행 (양호 / 보완 필요 / 확인 필요 + 생각해 볼 질문)")
def run_check(roomId: str, body: CheckIn = CheckIn(), s: Session = Depends(get_session), x_member_id: str = Header(None)):
    room, _ = room_member(s, roomId, x_member_id)
    subs = subtopics_of(s, roomId)
    if not subs:
        err(400, "no_subtopics", "소주제를 먼저 정해 주세요")
    if body.subtopicIds:
        subs = [x for x in subs if x.id in body.subtopicIds]
    mats = s.exec(select(Material).where(Material.roomId == roomId)).all()
    t0 = time.time()

    found, need_q = [], []                       # found: (subtopic, state, type, reason, 기존 이슈 or None)
    for st in subs:
        ms = [m for m in mats if m.subtopicId == st.id]
        olds = {c.issueType: c for c in s.exec(select(CheckIssue).where(CheckIssue.subtopicId == st.id)).all()}
        hits = rule_issues(st, ms)
        for state, itype, reason in hits:
            old = olds.pop(itype, None)
            found.append((st, state, itype, reason, old))
            if not old or old.reason != reason or not old.question:
                need_q.append({"key": f"q{len(need_q) + 1}", "id": f"{st.id}|{itype}", "subtopic": st.title, "issueType": itype, "reason": reason,
                               "items": [(m.sourceType, m.title) for m in ms if m.status == "완료"]})
        for c in olds.values():                  # 이번엔 안 걸림 → 판단이 있으면 기록만 남기고, 없으면 지움
            if c.decision:
                c.active = False; s.add(c)
            else:
                s.delete(c)
    try:
        q = ai.check_questions(room.topic, need_q)
    except Exception as e:
        ai.LAST_ERROR = f"check_questions {type(e).__name__}: {str(e)[:300]}"
        print("[점검 질문 오류]", ai.LAST_ERROR, flush=True)
        q = {}
    by_id = {n["id"]: q.get(n["key"]) for n in need_q}       # AI에겐 q1·q2 같은 짧은 번호만 줌
    for st, state, itype, reason, old in found:
        c = old or CheckIssue(roomId=roomId, subtopicId=st.id, issueType=itype, state=state)
        qa = by_id.get(f"{st.id}|{itype}")
        if qa or not c.question:
            qa = qa or {}
            c.question = qa.get("question") or f"{st.title}: {reason}. 팀은 어떻게 볼까요?"
            c.questionType = qa.get("questionType") or "근거"
            c.keywords = to_text(qa.get("leads") or [{"title": k, "hint": "이 검색어로 찾아보세요."} for k in to_list(st.keywords)])
        if old and old.reason != reason:         # 상황이 바뀌면 판단을 다시 받음
            c.decision, c.decidedBy, c.decidedAt = None, None, None
        c.state, c.reason, c.active = state, reason, True
        s.add(c)
    room.checkedAt = datetime.now(timezone.utc)
    s.add(room)
    s.commit()
    hub.notify(roomId, "check")
    result = check_result(s, roomId)
    result["processingSec"] = round(time.time() - t0, 1)
    return result


def check_result(s, roomId):
    names = {x.id: x.displayName for x in s.exec(select(Member).where(Member.roomId == roomId)).all()}
    issues = s.exec(select(CheckIssue).where(CheckIssue.roomId == roomId).order_by(CheckIssue.createdAt)).all()
    out = []
    mats = s.exec(select(Material).where(Material.roomId == roomId, Material.status == "완료")).all()
    for st in subtopics_of(s, roomId):
        mine = [c for c in issues if c.subtopicId == st.id and c.active]
        state = overall_state(mine)
        out.append({"id": st.id, "title": st.title, "state": state,
                    "materialCount": sum(m.subtopicId == st.id for m in mats),
                    "comment": STATE_COMMENT[state],
                    "issues": [issue_out(s, c, names) for c in mine]})
    room = s.get(Room, roomId)
    last = (room.checkedAt if room else None) or max((c.createdAt for c in issues), default=None)
    return {"checkedAt": last.isoformat() if last else None, "subtopics": out,
            "summary": {k: sum(x["state"] == k for x in out) for k in ("양호", "보완 필요", "확인 필요")},
            "undecided": sum(1 for c in issues if c.active and not c.decision)}


@app.post("/rooms/{roomId}/check/reset", summary="자료 점검 처음 상태로 (점검 결과·팀 판단·Took이 찾아온 자료 추천을 지움)")
def reset_check(roomId: str, s: Session = Depends(get_session), x_member_id: str = Header(None)):
    room, _ = room_member(s, roomId, x_member_id)
    for c in s.exec(select(CheckIssue).where(CheckIssue.roomId == roomId)).all():
        for g in s.exec(select(SourceSuggestion).where(SourceSuggestion.issueId == c.id)).all():
            s.delete(g)
        s.delete(c)
    room.checkedAt = None
    s.add(room); s.commit()
    hub.notify(roomId, "check")
    return {"reset": True}


@app.get("/rooms/{roomId}/check", summary="④ 마지막 점검 결과 보기 (AI 다시 안 부름)")
def get_check(roomId: str, s: Session = Depends(get_session), x_member_id: str = Header(None)):
    room_member(s, roomId, x_member_id)
    return check_result(s, roomId)


class DecisionIn(BaseModel):
    decision: Optional[str]                      # 추가 조사 | 충분 | 팀과 검토 | null(취소)


@app.patch("/check-issues/{issueId}", summary="④ 팀원의 판단 (추가 조사 / 충분 / 팀과 검토)")
def decide(issueId: str, body: DecisionIn, s: Session = Depends(get_session), x_member_id: str = Header(None)):
    c = s.get(CheckIssue, issueId) or err(404, "issue_not_found", "점검 결과를 찾을 수 없어요")
    _, m = room_member(s, c.roomId, x_member_id)
    if body.decision is not None and body.decision not in DECISIONS:
        err(400, "bad_decision", "추가 조사·충분·팀과 검토 중에서 골라주세요")
    c.decision = body.decision
    c.decidedBy = m.id if body.decision else None
    c.decidedAt = datetime.now(timezone.utc) if body.decision else None
    s.add(c); s.commit()
    hub.notify(c.roomId, "check")
    return issue_out(s, c, {m.id: m.displayName})


@app.get("/check-issues/{issueId}", summary="④ 보완 내용 상세 (이유·확인할 자료·생각해 볼 질문·찾아볼 근거)")
def issue_detail(issueId: str, s: Session = Depends(get_session), x_member_id: str = Header(None)):
    c = s.get(CheckIssue, issueId) or err(404, "issue_not_found", "점검 결과를 찾을 수 없어요")
    room_member(s, c.roomId, x_member_id)
    names = {x.id: x.displayName for x in s.exec(select(Member).where(Member.roomId == c.roomId)).all()}
    mats = [m for m in s.exec(select(Material).where(Material.subtopicId == c.subtopicId)).all() if m.status == "완료"]
    pick = set(flagged_ids(mats, c.issueType, s.get(Subtopic, c.subtopicId) if c.subtopicId else None))
    show = [m for m in mats if m.id in pick] if pick else mats
    out = issue_out(s, c, names)
    out["materialCount"] = len(mats)
    out["materials"] = [{"id": m.id, "title": m.title, "publisher": m.publisher, "sourceType": m.sourceType,
                         "url": m.url, "cautionFlags": flags_of(m)} for m in show]
    room = s.get(Room, c.roomId)
    out["plan"] = room.plan
    out["suggestions"] = [suggestion_out(x) for x in s.exec(select(SourceSuggestion).where(SourceSuggestion.issueId == c.id)
                                                             .order_by(SourceSuggestion.createdAt)).all()]
    return out


# ── Pro: AI가 근거 자료 찾아오기 → 미리보기 → 팀이 담기 ──
def suggestion_out(x):
    kind = {"언론": "뉴스", "학술": "논문", "공공기관": "기관", "영상": "영상"}.get(x.sourceType, "웹")
    return {"id": x.id, "url": x.url, "title": x.title, "publisher": x.publisher, "publishedAt": x.publishedAt, "kind": kind,
            "sourceType": x.sourceType, "summary": [y for y in x.summary.split("\n") if y], "why": x.why, "body": x.body,
            "state": x.state, "materialId": x.materialId}


class PlanIn(BaseModel):
    plan: str


@app.post("/rooms/{roomId}/plan", summary="요금제 바꾸기 (시연용 — 실제 결제 없이 팀을 Pro로)")
def set_plan(roomId: str, body: PlanIn, s: Session = Depends(get_session), x_member_id: str = Header(None)):
    room, _ = room_member(s, roomId, x_member_id)
    if body.plan not in ("free", "pro"):
        err(400, "bad_plan", "free 또는 pro예요")
    room.plan = body.plan; s.add(room); s.commit()
    hub.notify(roomId, "room")
    return {"plan": room.plan}


@app.post("/check-issues/{issueId}/find-sources", summary="④ Pro: 빈 곳을 채울 근거 자료를 AI가 찾아오기 (담기는 팀이)")
async def find_sources(issueId: str, s: Session = Depends(get_session), x_member_id: str = Header(None)):
    c = s.get(CheckIssue, issueId) or err(404, "issue_not_found", "점검 결과를 찾을 수 없어요")
    room, _ = room_member(s, c.roomId, x_member_id)
    if room.plan != "pro":
        err(402, "pro_only", "Took 자료 찾기는 Pro 플랜에서 쓸 수 있어요")
    st = s.get(Subtopic, c.subtopicId) if c.subtopicId else None
    have = {m.url for m in s.exec(select(Material).where(Material.roomId == room.id)).all() if m.url}
    have |= {x.url for x in s.exec(select(SourceSuggestion).where(SourceSuggestion.roomId == room.id)).all()}
    try:
        sub_mats = [m for m in s.exec(select(Material).where(Material.subtopicId == c.subtopicId)).all() if m.status == "완료"] if c.subtopicId else []
        sub_types = sorted({(m.publisher or "").strip() for m in sub_mats if (m.publisher or "").strip()}) if c.issueType == "관점 누락" \
            else sorted({m.sourceType for m in sub_mats if m.sourceType})
        found = await run_in_threadpool(lambda: ai.find_sources(room.topic, st.title if st else "", c.reason, c.question,
                                        to_list(c.keywords) if c.keywords else [], list(have),
                                        issue_type=c.issueType, have_types=sub_types))
    except Exception as e:
        ai.LAST_ERROR = f"find_sources {type(e).__name__}: {str(e)[:200]}"
        print("[자료 찾기 오류]", ai.LAST_ERROR, flush=True)
        err(503, "ai_busy", "자료를 찾지 못했어요. 잠시 후 다시 눌러 주세요")
    for f in found:
        s.add(SourceSuggestion(roomId=room.id, issueId=c.id, url=f["url"], title=f["title"], publisher=f["publisher"],
                               publishedAt=f["publishedAt"], sourceType=f["sourceType"], summary="\n".join(f["summary"]),
                               why=f["why"], body=f["body"]))
    s.commit()
    return issue_detail(issueId, s, x_member_id)


@app.post("/suggestions/{sgId}/add", summary="④ Pro: 찾아온 자료를 그 소주제 자료함에 담기")
async def add_suggestion(sgId: str, s: Session = Depends(get_session), x_member_id: str = Header(None)):
    x = s.get(SourceSuggestion, sgId) or err(404, "suggestion_not_found", "자료를 찾을 수 없어요")
    room, member = room_member(s, x.roomId, x_member_id)
    c = s.get(CheckIssue, x.issueId)
    if x.state == "added" and x.materialId:
        return suggestion_out(x)
    mat = Material(roomId=room.id, addedByMemberId=member.id, inputType="link", url=x.url, title=x.title,
                   summary=x.summary, publisher=x.publisher, publishedAt=x.publishedAt, sourceType=x.sourceType,
                   subtopicId=c.subtopicId if c else None, status="완료")
    flags = []
    if not (x.publisher and x.publishedAt):
        flags.append("정보부족")
    if x.publishedAt and x.publishedAt[:4].isdigit() and date.today().year - int(x.publishedAt[:4]) >= OLD_YEARS:
        flags.append("오래됨")
    mat.cautionFlags = ",".join(flags)
    s.add(mat); s.flush()
    x.state, x.materialId = "added", mat.id
    s.add(x); s.commit()
    hub.notify(room.id, "materials", materialId=mat.id)
    return suggestion_out(x)


@app.post("/suggestions/{sgId}/skip", summary="④ Pro: 찾아온 자료 넘기기")
def skip_suggestion(sgId: str, s: Session = Depends(get_session), x_member_id: str = Header(None)):
    x = s.get(SourceSuggestion, sgId) or err(404, "suggestion_not_found", "자료를 찾을 수 없어요")
    room_member(s, x.roomId, x_member_id)
    if x.state != "added":
        x.state = "skipped"; s.add(x); s.commit()
    return suggestion_out(x)


@app.get("/rooms/{roomId}/questions", summary="④→⑤ 발표 전 답해 볼 질문 모음")
def questions(roomId: str, s: Session = Depends(get_session), x_member_id: str = Header(None)):
    room, _ = room_member(s, roomId, x_member_id)
    issues = s.exec(select(CheckIssue).where(CheckIssue.roomId == roomId, CheckIssue.question != "")).all()
    titles = {x.id: x.title for x in subtopics_of(s, roomId)}
    out = [{"from": "자료 점검", "subtopic": titles.get(c.subtopicId), "questionType": c.questionType,
            "question": c.question, "decision": c.decision} for c in issues]
    out += [{"from": "조사 계획", "subtopic": None, "questionType": "관점", "question": q, "decision": None}
            for q in to_list(room.perspectiveHints)]
    review = json.loads(room.keyMessageReview) if room.keyMessageReview else {}  # noqa
    if review.get("question"):
        out.append({"from": "핵심 메시지", "subtopic": None, "questionType": "반대 입장",
                    "question": review["question"], "decision": None})
    return {"questions": out}


# ════════════════════════════════════════════════════════
# ⑤ 발표 구성 — 핵심 메시지는 팀이 쓰고, AI는 근거만 셈
# ════════════════════════════════════════════════════════
class KeyMessageIn(BaseModel):
    keyMessage: str
    review: bool = False                         # True면 AI 근거 검토도 함 (지금 화면에선 안 씀)


@app.post("/rooms/{roomId}/key-message/reset", summary="⑤ 핵심 메시지를 처음 상태로 (초안·확정 메시지·근거 검토를 지움, 목차는 그대로)")
def key_message_reset(roomId: str, s: Session = Depends(get_session), x_member_id: str = Header(None)):
    room, _ = room_member(s, roomId, x_member_id)
    room.keyMessage = room.keyMessageReview = room.keyMessageDraft = room.draftNotes = ""
    room.draftNoteCount = 0
    s.add(room); s.commit()
    hub.notify(roomId, "keyMessage")
    return {"reset": True}


@app.post("/rooms/{roomId}/key-message/draft", summary="⑤ AI가 제안한 메시지 초안 (자료 요약 + 팀원 의견 참고)")
def key_message_draft(roomId: str, s: Session = Depends(get_session), x_member_id: str = Header(None)):
    room, _ = room_member(s, roomId, x_member_id)
    mats = s.exec(select(Material).where(Material.roomId == roomId, Material.status == "완료")).all()
    names = {x.id: x.displayName for x in s.exec(select(Member).where(Member.roomId == roomId)).all()}
    rows = [(n, mt) for n, mt in s.exec(select(MaterialNote, Material).join(Material).where(Material.roomId == roomId)).all() if n.note.strip()]
    notes = [{"id": n.id, "material": mt.title, "author": names.get(n.memberId, ""), "text": n.note.strip(), "forced": n.teamInclude}
             for n, mt in rows]
    try:
        room.keyMessageDraft, dec = ai.draft_key_message(room.topic, [{"title": x.title, "summary": x.summary} for x in mats], notes)
    except Exception:
        err(503, "ai_busy", "Took이 잠시 바빠요. 조금 뒤 다시 눌러 주세요")
    room.draftNotes = json.dumps([{"noteId": k, "used": u, "reason": r} for k, (u, r) in dec.items()], ensure_ascii=False)
    room.draftNoteCount = sum(1 for u, _ in dec.values() if u)
    s.add(room); s.commit()
    hub.notify(roomId, "keyMessage")
    return key_message_out(s, room)


class IncludeIn(BaseModel):
    include: bool


@app.patch("/notes/{noteId}/include", summary="⑤ AI가 뺀 의견을 팀이 '초안에 반영하기' (또는 되돌리기)")
def note_include(noteId: str, body: IncludeIn, s: Session = Depends(get_session), x_member_id: str = Header(None)):
    n = s.get(MaterialNote, noteId) or err(404, "note_not_found", "의견을 찾을 수 없어요")
    mat = s.get(Material, n.materialId)
    room, _ = room_member(s, mat.roomId, x_member_id)
    n.teamInclude = body.include
    s.add(n); s.commit()
    hub.notify(room.id, "keyMessage")
    return {"noteId": n.id, "forced": n.teamInclude}


@app.get("/rooms/{roomId}/notes", summary="⑤ 팀원 의견 모아 보기 (초안 참고용)")
def all_notes(roomId: str, s: Session = Depends(get_session), x_member_id: str = Header(None)):
    room_member(s, roomId, x_member_id)
    names = {x.id: x.displayName for x in s.exec(select(Member).where(Member.roomId == roomId)).all()}
    rows = s.exec(select(MaterialNote, Material).join(Material).where(Material.roomId == roomId)).all()
    return {"notes": [{"materialId": mt.id, "materialTitle": mt.title, "displayName": names.get(n.memberId), "note": n.note}
                      for n, mt in rows if n.note]}


@app.put("/rooms/{roomId}/key-message", summary="⑤ 핵심 메시지 저장 → AI 근거 검토 (뒷받침 n건 · 반대 n건)")
def key_message(roomId: str, body: KeyMessageIn, s: Session = Depends(get_session), x_member_id: str = Header(None)):
    room, _ = room_member(s, roomId, x_member_id)
    room.keyMessage = body.keyMessage.strip()
    mats = s.exec(select(Material).where(Material.roomId == roomId, Material.status == "완료")).all()
    review = {"support": [], "counter": [], "question": ""}
    if room.keyMessage and body.review:
        try:
            review = ai.review_key_message(room.keyMessage, [{"id": m.id, "title": m.title, "summary": m.summary} for m in mats])
        except Exception:
            review["question"] = "AI 검토가 잠시 안 돼요. 잠시 후 다시 저장해 주세요"
    room.keyMessageReview = json.dumps(review, ensure_ascii=False)
    s.add(room); s.commit()
    hub.notify(roomId, "keyMessage")
    return key_message_out(s, room)


def draft_notes_out(s, room):
    """초안에 반영한/안 한 의견 + 초안 이후 새로 달린 의견 (화면에 그대로 보여 줌)"""
    dec = {d["noteId"]: d for d in (json.loads(room.draftNotes) if room.draftNotes else [])}
    names = {x.id: x.displayName for x in s.exec(select(Member).where(Member.roomId == room.id)).all()}
    out = []
    for n, mt in s.exec(select(MaterialNote, Material).join(Material).where(Material.roomId == room.id)).all():
        if not n.note.strip():
            continue
        d = dec.get(n.id)
        out.append({"noteId": n.id, "displayName": names.get(n.memberId, ""), "materialId": mt.id, "materialTitle": mt.title,
                    "note": n.note, "forced": n.teamInclude,
                    "state": "new" if not d else ("used" if d["used"] else "skipped"), "reason": d["reason"] if d else ""})
    return out


def key_message_out(s, room):
    r = json.loads(room.keyMessageReview) if room.keyMessageReview else {"support": [], "counter": [], "question": ""}
    pick = lambda ids: [{"id": m.id, "title": m.title} for m in (s.get(Material, i) for i in ids) if m]  # noqa: E731
    sup, cnt = pick(r.get("support", [])), pick(r.get("counter", []))
    return {"keyMessage": room.keyMessage, "draft": room.keyMessageDraft, "draftNoteCount": room.draftNoteCount,
            "draftNotes": draft_notes_out(s, room),
            "support": sup, "counter": cnt, "question": r.get("question", ""),
            "label": f"뒷받침 자료 {len(sup)}건, 반대 근거 {len(cnt)}건" if room.keyMessage else ""}


class OutlineItemIn(BaseModel):
    title: str
    description: str = ""
    materialIds: List[str] = []


class OutlineIn(BaseModel):
    items: List[OutlineItemIn]


@app.post("/rooms/{roomId}/outline/suggest", summary="⑤ AI 발표 목차 제안 (저장은 안 함 — 팀이 고르고 고쳐서 저장)")
def outline_suggest(roomId: str, s: Session = Depends(get_session), x_member_id: str = Header(None)):
    room, _ = room_member(s, roomId, x_member_id)
    mats = s.exec(select(Material).where(Material.roomId == roomId, Material.status == "완료")).all()
    subs = subtopics_of(s, roomId)
    names = {x.id: x.title for x in subs}
    try:
        items = ai.suggest_outline(room.topic or room.title, room.keyMessage or room.keyMessageDraft or "",
                                   [x.title for x in subs],
                                   [{"id": m.id, "title": m.title, "summary": m.summary, "subtopic": names.get(m.subtopicId, "")} for m in mats])
    except Exception:
        err(503, "ai_busy", "Took이 잠시 바빠요. 조금 뒤 다시 눌러 주세요")
    return {"items": items}


@app.put("/rooms/{roomId}/outline", summary="⑤ 발표 목차 저장 (목차마다 쓸 자료 연결)")
def put_outline(roomId: str, body: OutlineIn, s: Session = Depends(get_session), x_member_id: str = Header(None)):
    room_member(s, roomId, x_member_id)
    olds = s.exec(select(OutlineItem).where(OutlineItem.roomId == roomId)).all()
    for o in olds:                               # 연결(자식)을 먼저 지우고 → 목차(부모)를 지움
        for link in s.exec(select(OutlineMaterial).where(OutlineMaterial.outlineItemId == o.id)).all():
            s.delete(link)
    s.flush()
    for o in olds:
        s.delete(o)
    s.flush()
    for i, it in enumerate(body.items, 1):
        o = OutlineItem(roomId=roomId, orderNo=i, title=it.title, description=it.description)
        s.add(o); s.flush()
        for mid in dict.fromkeys(it.materialIds):
            m = s.get(Material, mid)
            if m and m.roomId == roomId:
                s.add(OutlineMaterial(outlineItemId=o.id, materialId=mid))
    s.commit()
    hub.notify(roomId, "outline")
    return outline_out(s, roomId)


def _ref_date(m):
    """기사·영상·블로그는 연.월.일, 논문·보고서·책은 발행연도"""
    d = m.publishedAt or ""
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", d) and m.sourceType in ("언론", "블로그SNS", "영상", "위키"):
        return d.replace("-", ".")
    return d[:4] if d[:4].isdigit() else ""


def reference_line(m, same_author=False):
    """참고문헌 한 줄 (수업 참고자료 작성법 방식)
    논문: 저자, 「논문 제목」, 『학술지』, 발행연도.   보고서·책: 기관, 『제목』, 발행연도.
    기사·영상·웹: 언론사(작성처), 「제목」, 날짜. URL"""
    title = (m.title or "제목 없음").strip().rstrip(".")
    who = (m.publisher or "").strip().rstrip(".,")
    latin = not re.search(r"[가-힣]", title)
    who_s = "______" if same_author and who else who
    date_s = _ref_date(m)
    if latin:                                        # 영문 자료: Author, "Title," Year.
        line = ", ".join(p for p in [who_s, (f'"{title}," {date_s}' if date_s else f'"{title}"')] if p)
    else:
        if m.sourceType == "공공기관" or (m.inputType == "pdf" and m.sourceType != "학술"):
            t = f"『{title}』"                         # 보고서·책: 겹낫표
        else:
            t = f"「{title}」"                         # 논문·기사·글: 홑낫표
        line = ", ".join(p for p in [who_s, t, date_s] if p)
    line = line.rstrip(",") + "."
    if m.url and m.sourceType != "학술":
        line += f" {m.url}"
    return line


def reference_lines(ms):
    """가나다순으로 정렬하고, 같은 저자가 이어지면 두 번째부터 '______'로"""
    out, prev = [], None
    for m in sorted(ms, key=ref_sort_key):
        who = (m.publisher or "").strip()
        out.append(reference_line(m, same_author=bool(who) and who == prev))
        prev = who
    return out


def ref_sort_key(m):
    """한글 저자 먼저 가나다순 → 영문 저자 ABC순 (같은 저자는 연도순)"""
    lead = ((m.publisher or "").strip() or (m.title or "")).strip()
    return (0 if re.match(r"[가-힣]", lead) else 1, lead.lower(), m.publishedAt or "", m.title or "")


@app.get("/rooms/{roomId}/outline", summary="⑤ 발표 목차 + 참고문헌 자동 정리")
def get_outline(roomId: str, s: Session = Depends(get_session), x_member_id: str = Header(None)):
    room_member(s, roomId, x_member_id)
    return outline_out(s, roomId)


def outline_out(s, roomId):
    items, used = [], {}
    for o in s.exec(select(OutlineItem).where(OutlineItem.roomId == roomId).order_by(OutlineItem.orderNo)).all():
        ms = [s.get(Material, l.materialId) for l in
              s.exec(select(OutlineMaterial).where(OutlineMaterial.outlineItemId == o.id)).all()]
        ms = [m for m in ms if m]
        for m in ms:
            used[m.id] = m
        items.append({"id": o.id, "orderNo": o.orderNo, "title": o.title, "description": o.description,
                      "materials": [{"id": m.id, "title": m.title, "sourceType": m.sourceType} for m in ms]})
    refs = sorted(used.values(), key=ref_sort_key)
    return {"items": items, "references": reference_lines(refs)}


def export_data(s, room):
    """내보내기 내용: 핵심 메시지 · 목차(세부 내용은 연결 자료를 AI가 요약) · 참고문헌"""
    km = key_message_out(s, room)
    rows = []
    for o in s.exec(select(OutlineItem).where(OutlineItem.roomId == room.id).order_by(OutlineItem.orderNo)).all():
        ms = [s.get(Material, l.materialId) for l in s.exec(select(OutlineMaterial).where(OutlineMaterial.outlineItemId == o.id)).all()]
        rows.append((o, [m for m in ms if m]))
    items = [{"key": f"o{k + 1}", "title": o.title, "description": o.description or "",
              "materials": [{"title": m.title, "summary": "\n".join(to_list(m.summary)) if not isinstance(m.summary, str) else m.summary}
                            for m in ms]} for k, (o, ms) in enumerate(rows)]
    try:
        det = ai.outline_details(room.topic or room.title, km["keyMessage"], items) if items else {}
    except Exception as e:
        ai.LAST_ERROR = f"outline_details {type(e).__name__}: {str(e)[:200]}"
        det = {}
    outline = [{"no": o.orderNo, "title": o.title, "description": o.description or "",
                "details": det.get(it["key"]) or ([o.description] if o.description else [])} for (o, _), it in zip(rows, items)]
    used = {m.id: m for _, ms in rows for m in ms}
    refs = reference_lines(used.values())
    return {"title": room.title, "course": room.courseName or "", "due": str(room.dueDate or "-"),
            "keyMessage": km["keyMessage"] or "(아직 없음)", "outline": outline, "references": refs}


def export_md(d):
    lines = [f"# {d['title']}", f"{d['course']} · 마감 {d['due']}", "", "## 핵심 메시지", d["keyMessage"], "", "## 발표 목차"]
    for it in d["outline"]:
        lines.append(f"{it['no']}. **{it['title']}**")
        lines += [f"   - {x}" for x in it["details"]]
    lines += ["", "## 참고문헌"] + d["references"]
    return "\n".join(lines) + "\n"


def export_docx(d):
    import io
    from docx import Document
    from docx.oxml.ns import qn
    from docx.shared import Pt, Cm, RGBColor
    doc = Document()
    st = doc.styles["Normal"]
    st.font.name = "Malgun Gothic"; st.font.size = Pt(11)
    st.element.rPr.rFonts.set(qn("w:eastAsia"), "맑은 고딕")
    for sec in doc.sections:
        sec.left_margin = sec.right_margin = Cm(2.5)
    def head(text, size):
        p = doc.add_paragraph(); r = p.add_run(text); r.bold = True; r.font.size = Pt(size)
        r.font.color.rgb = RGBColor(0x1F, 0x1A, 0x17); p.paragraph_format.space_before = Pt(14); p.paragraph_format.space_after = Pt(6)
    head(d["title"], 18)
    doc.add_paragraph(f"{d['course']} · 마감 {d['due']}").runs[0].font.color.rgb = RGBColor(0x7A, 0x72, 0x6C)
    head("핵심 메시지", 13)
    doc.add_paragraph(d["keyMessage"])
    head("발표 목차", 13)
    for it in d["outline"]:
        p = doc.add_paragraph(); r = p.add_run(f"{it['no']}. {it['title']}"); r.bold = True
        p.paragraph_format.space_before = Pt(8); p.paragraph_format.space_after = Pt(2)
        for x in it["details"]:
            q = doc.add_paragraph(x, style="List Bullet"); q.paragraph_format.left_indent = Cm(1.2)
    head("참고문헌", 13)
    for ref in d["references"]:
        p = doc.add_paragraph(ref)
        p.paragraph_format.left_indent = Cm(1.27); p.paragraph_format.first_line_indent = Cm(-1.27)   # 내어쓰기
        p.paragraph_format.space_after = Pt(4)
    buf = io.BytesIO(); doc.save(buf)
    return buf.getvalue()


def export_pdf(d):
    import io
    from xml.sax.saxutils import escape as xe
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import cm
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.cidfonts import UnicodeCIDFont
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer
    from reportlab.pdfbase.ttfonts import TTFont
    fdir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fonts")
    try:                                         # 프리텐다드를 PDF 안에 넣음 (어느 컴퓨터에서 열어도 한글이 보이게)
        pdfmetrics.registerFont(TTFont("Pre", os.path.join(fdir, "Pretendard-Regular.ttf")))
        pdfmetrics.registerFont(TTFont("PreB", os.path.join(fdir, "Pretendard-Bold.ttf")))
        F, FB = "Pre", "PreB"
    except Exception:
        pdfmetrics.registerFont(UnicodeCIDFont("HYGothic-Medium"))
        F = FB = "HYGothic-Medium"
    base = ParagraphStyle("b", fontName=F, fontSize=10.5, leading=17, wordWrap="CJK")
    sub = ParagraphStyle("s", parent=base, textColor="#7A726C")
    h1 = ParagraphStyle("h1", parent=base, fontName=FB, fontSize=19, leading=26, spaceAfter=4)
    h2 = ParagraphStyle("h2", parent=base, fontName=FB, fontSize=13.5, leading=20, spaceBefore=16, spaceAfter=6, textColor="#D9573B")
    item = ParagraphStyle("i", parent=base, fontName=FB, fontSize=11.5, spaceBefore=8, spaceAfter=2)
    bul = ParagraphStyle("u", parent=base, leftIndent=18, bulletIndent=6)
    ref = ParagraphStyle("r", parent=base, leftIndent=24, firstLineIndent=-24, spaceAfter=4)   # 내어쓰기
    story = [Paragraph(xe(d["title"]), h1), Paragraph(xe(f"{d['course']} · 마감 {d['due']}"), sub),
             Paragraph("핵심 메시지", h2), Paragraph(xe(d["keyMessage"]), base), Paragraph("발표 목차", h2)]
    for it in d["outline"]:
        story.append(Paragraph(xe(f"{it['no']}. {it['title']}"), item))
        story += [Paragraph(xe(x), bul, bulletText="•") for x in it["details"]]
    story.append(Paragraph("참고문헌", h2))
    story += [Paragraph(xe(r), ref) for r in d["references"]]
    buf = io.BytesIO()
    SimpleDocTemplate(buf, pagesize=A4, leftMargin=2.3 * cm, rightMargin=2.3 * cm, topMargin=2.2 * cm, bottomMargin=2.2 * cm,
                      title=d["title"]).build(story)
    return buf.getvalue()


@app.get("/rooms/{roomId}/export", summary="⑤ 발표 개요 내보내기 (md · docx · pdf)")
def export(roomId: str, fmt: str = "md", s: Session = Depends(get_session), x_member_id: str = Header(None)):
    import base64
    room, _ = room_member(s, roomId, x_member_id)
    d = export_data(s, room)
    name = re.sub(r'[\\/:*?"<>|]', "", room.title or "발표")[:60] + "_발표개요"
    if fmt == "docx":
        return {"filename": name + ".docx", "mime": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                "base64": base64.b64encode(export_docx(d)).decode()}
    if fmt == "pdf":
        return {"filename": name + ".pdf", "mime": "application/pdf", "base64": base64.b64encode(export_pdf(d)).decode()}
    md = export_md(d)
    return {"filename": name + ".md", "mime": "text/markdown", "markdown": md, "base64": base64.b64encode(md.encode()).decode()}


# ════════════════════════════════════════════════════════
# 홈 대시보드
# ════════════════════════════════════════════════════════
@app.get("/rooms/{roomId}/dashboard", summary="홈 대시보드 (D-day · 소주제별 상태·담당 · 팀이 직접 한 것)")
def dashboard(roomId: str, s: Session = Depends(get_session), x_member_id: str = Header(None)):
    room, me = room_member(s, roomId, x_member_id)
    members = active_members(s, roomId)
    mats = s.exec(select(Material).where(Material.roomId == roomId).order_by(Material.createdAt.desc())).all()
    issues = s.exec(select(CheckIssue).where(CheckIssue.roomId == roomId, CheckIssue.active == True)).all()  # noqa: E712
    notes = s.exec(select(MaterialNote).join(Material).where(Material.roomId == roomId)).all()
    subs = []
    for st in subtopics_of(s, roomId):
        ms = [m for m in mats if m.subtopicId == st.id]
        mine = [c for c in issues if c.subtopicId == st.id]
        types = {}
        for m in ms:
            if m.status == "완료" and m.sourceType:
                types[m.sourceType] = types.get(m.sourceType, 0) + 1
        subs.append({"id": st.id, "title": st.title, "keywords": to_list(st.keywords), "aiSuggested": st.aiSuggested,
                     "assignees": assignee_names(s, st.id),
                     "materialCount": sum(m.status == "완료" for m in ms), "keyCount": sum(m.isKey for m in ms),
                     "sourceTypes": types,
                     "checkState": overall_state(mine) if mine or issues else None,   # 점검 전이면 null
                     "liveState": overall_state(rule_issues(st, ms)),                 # 지금 자료 기준 규칙 판정
                     "teamDecisions": [c.decision for c in mine if c.decision]})
    st_no = stage_of(s, room)
    my_subs = [x for x in subs if any(a["id"] == me.id for a in x["assignees"])]
    return {
        "room": {"id": room.id, "title": room.title, "courseName": room.courseName, "topic": room.topic,
                 "dueDate": room.dueDate, "dDay": d_day(room), "inviteCode": room.inviteCode,
                 "teamClaim": room.teamClaim, "guideText": room.guideText, "guideFileName": room.guideFileName, "planConfirmed": room.planConfirmed,
                 "perspectiveQuestions": to_list(room.perspectiveHints), "isDemo": room.isDemo},
        "stage": st_no, "steps": STEPS,
        "myTasks": [{"id": x["id"], "title": x["title"], "materialCount": x["materialCount"],
                     "assignees": [a["displayName"] for a in x["assignees"]],
                     "status": "추가 조사 필요" if x["liveState"] == "보완 필요" else
                               "확인 필요" if x["liveState"] == "확인 필요" else "충분해요"} for x in my_subs],
        "me": {"id": me.id, "displayName": me.displayName, "role": me.role},
        "members": [{"id": m.id, "displayName": m.displayName, "role": m.role} for m in members],
        "subtopics": subs,
        "counts": {"materials": sum(m.status == "완료" for m in mats),
                   "unsorted": sum(1 for m in mats if m.subtopicId is None and m.status == "완료"),
                   "failed": sum(m.status == "읽기실패" for m in mats),
                   "undecidedIssues": sum(1 for c in issues if not c.decision)},
        "teamWork": {"reviewed": sum(n.reviewed for n in notes),            # 원문 확인 n
                     "notes": sum(bool(n.note) for n in notes),              # 의견 n
                     "decisions": sum(1 for c in issues if c.decision),      # 점검 판단 n
                     "aiEdits": room.aiEditCount},                           # AI 제안 수정·거절 n
        "recentMaterials": [material_out(s, m, me.id, detail=False) for m in mats[:5]],
        "keyMessage": key_message_out(s, room),
    }
