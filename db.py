"""Took 데이터베이스 (ERD v4 · 크리틱 반영)
- 기본은 이 폴더의 took_data.db 파일(SQLite) → 설치 없이 바로 실행
- 배포(Render)에서는 DATABASE_URL로 PostgreSQL을 씀 → 서버를 다시 켜도 데이터가 남음
- 예전 took.db(ERD v2)는 표 구조가 달라서 건드리지 않고 새 파일을 씀
"""
import json
import os
import secrets
import uuid
from datetime import date, datetime, timezone
from typing import Optional

from sqlalchemy import Column, LargeBinary, inspect, text
from sqlmodel import Field, Session, SQLModel, create_engine

DATABASE_URL = os.environ.get("DATABASE_URL", "sqlite:///took_data.db")
for _p in ("postgres://", "postgresql://"):               # Render·Supabase 주소 → psycopg(3) 드라이버로
    if DATABASE_URL.startswith(_p):
        DATABASE_URL = "postgresql+psycopg://" + DATABASE_URL[len(_p):]
if DATABASE_URL.startswith("sqlite"):
    engine = create_engine(DATABASE_URL, connect_args={"check_same_thread": False})
else:                                                    # PostgreSQL: 서버를 다시 켜도 데이터가 남음
    engine = create_engine(DATABASE_URL, pool_pre_ping=True, pool_recycle=300)


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:10]}"


def now():
    return datetime.now(timezone.utc)


def to_list(text: str):
    """DB에 JSON 글자로 넣어 둔 목록 → 파이썬 목록"""
    try:
        v = json.loads(text or "[]")
        return v if isinstance(v, list) else []
    except json.JSONDecodeError:
        return [x for x in (text or "").split(",") if x]


def to_text(items) -> str:
    return json.dumps(list(items or []), ensure_ascii=False)


class User(SQLModel, table=True):                 # 계정: 이름 + 비밀번호 (when2meet처럼, 이름은 겹치면 안 됨)
    id: str = Field(default_factory=lambda: new_id("u"), primary_key=True)
    kakaoId: Optional[str] = Field(default=None, unique=True)
    nickname: str = ""                           # 화면에 보일 이름
    loginName: str = Field(default="", index=True)   # 겹침 검사용 (앞뒤 공백·대소문자 정리)
    pwHash: str = ""                             # 비밀번호는 그대로 저장하지 않음 (salt$pbkdf2)
    token: str = ""                              # 이 계정으로 들어온 기기들이 함께 쓰는 열쇠


class Room(SQLModel, table=True):                 # 팀플방
    id: str = Field(default_factory=lambda: new_id("r"), primary_key=True)
    ownerUserId: Optional[str] = Field(default=None, foreign_key="user.id")
    title: str = ""
    topic: str = ""
    courseName: str = ""
    guideText: str = ""
    plan: str = "free"                           # free | pro (팀 단위 구독 · Pro면 AI 자료 찾기)
    guideFileName: str = ""                      # 첨부한 과제 안내문 파일 이름 (화면에 그대로 보여 줌)
    guideFileText: str = ""                      # 그 파일에서 읽은 글 (AI 추천에만 씀, 입력칸엔 안 넣음)
    dueDate: Optional[date] = None
    inviteCode: str = Field(default_factory=lambda: secrets.token_urlsafe(6), unique=True)
    teamClaim: str = ""                          # 조사 계획 때 팀이 먼저 쓴 한 줄 주장
    perspectiveHints: str = "[]"                 # AI가 제안한 '빠진 관점' 질문 (JSON 목록)
    keyMessage: str = ""                         # 핵심 메시지 (팀 작성)
    keyMessageReview: str = ""                   # AI 근거 검토 결과 (JSON)
    keyMessageDraft: str = ""                    # AI가 제안한 메시지 초안
    checkedAt: Optional[datetime] = None          # 마지막으로 자료 점검을 돌린 때 (모두 양호여도 기록)
    draftNotes: str = ""                         # 초안 만들 때 의견마다 반영 여부·이유 (JSON) — 화면에 그대로 보여 줌
    draftNoteCount: int = 0                      # 초안 만들 때 참고한 팀원 의견 수
    aiEditCount: int = 0                         # 팀이 AI 제안을 고치거나 거절한 횟수
    planConfirmed: bool = False                  # 조사 계획(소주제) 확정 여부 → 진행 단계 계산
    isDemo: bool = False                         # 시연용 데모 방
    createdAt: datetime = Field(default_factory=now)


class Member(SQLModel, table=True):               # 참여자 (팀원은 이름만 입력)
    id: str = Field(default_factory=lambda: new_id("mb"), primary_key=True)
    roomId: str = Field(foreign_key="room.id", index=True)
    userId: Optional[str] = Field(default=None, foreign_key="user.id")
    displayName: str
    role: str = "팀원"                              # 방 만든 사람 | 팀원
    joinedAt: datetime = Field(default_factory=now)


class Subtopic(SQLModel, table=True):             # 조사 소주제
    id: str = Field(default_factory=lambda: new_id("st"), primary_key=True)
    roomId: str = Field(foreign_key="room.id", index=True)
    title: str
    keywords: str = "[]"                         # 검색 키워드 (JSON 목록)
    aiSuggested: bool = False                    # AI가 제안한 그대로인지
    orderNo: int = 0


class SubtopicAssignee(SQLModel, table=True):     # 소주제 담당 (여러 명 가능)
    subtopicId: str = Field(foreign_key="subtopic.id", primary_key=True)
    memberId: str = Field(foreign_key="member.id", primary_key=True)


class Material(SQLModel, table=True):             # 자료
    id: str = Field(default_factory=lambda: new_id("m"), primary_key=True)
    roomId: str = Field(foreign_key="room.id", index=True)
    subtopicId: Optional[str] = Field(default=None, foreign_key="subtopic.id")   # 비어 있으면 미분류
    addedByMemberId: str = Field(foreign_key="member.id")
    inputType: str = "link"                      # link | capture | pdf | memo
    url: Optional[str] = None
    title: str = ""
    summary: str = ""                            # 3줄 요약 (줄바꿈으로 구분)
    publisher: str = ""                          # 발행처 (언론사·기관·저자) → 참고문헌에 씀
    publishedAt: Optional[str] = None            # YYYY-MM-DD
    sourceType: str = ""                         # 공공기관 | 학술 | 언론 | 블로그SNS | 위키 | 영상
    cautionFlags: str = ""                       # 오래됨,정보부족,원출처확인
    status: str = "처리중"                         # 처리중 | 완료 | 읽기실패
    isKey: bool = False
    subtopicEdited: bool = False                 # 팀이 소주제를 직접 바꿨는지 (→ 'AI 분류' 표시 안 함)
    processingSec: float = 0
    boardOrder: Optional[int] = None             # 자료함에서 끌어서 정한 순서 (비어 있으면 최신순으로 맨 위)
    createdAt: datetime = Field(default_factory=now)


class MaterialFile(SQLModel, table=True):         # 올린 캡처·PDF 원본 (상세에서 보기·새 창 열기)
    id: str = Field(default_factory=lambda: new_id("f") + secrets.token_hex(6), primary_key=True)
    materialId: str = Field(foreign_key="material.id", index=True)
    orderNo: int = 0
    filename: str = ""
    mime: str = ""
    size: int = 0
    data: bytes = Field(sa_column=Column(LargeBinary))


class MaterialNote(SQLModel, table=True):         # 팀원의 생각 + 원문 검토 완료 (자료×사람 1개)
    id: str = Field(default_factory=lambda: new_id("n"), primary_key=True)
    materialId: str = Field(foreign_key="material.id", index=True)
    memberId: str = Field(foreign_key="member.id")
    note: str = ""
    reviewed: bool = False
    teamInclude: bool = False                    # AI가 빼도 팀이 '초안에 반영하기'를 누른 의견
    updatedAt: datetime = Field(default_factory=now)
    createdAt: Optional[datetime] = Field(default_factory=now)   # 처음 남긴 때 (고쳐도 순서 유지)


class SourceSuggestion(SQLModel, table=True):     # Pro: AI가 빈 곳을 채우려고 찾아온 자료 후보 (담을지는 팀이)
    id: str = Field(default_factory=lambda: new_id("sg"), primary_key=True)
    roomId: str = Field(foreign_key="room.id", index=True)
    issueId: str = Field(index=True)
    url: str = ""
    title: str = ""
    publisher: str = ""
    publishedAt: Optional[str] = None
    sourceType: str = ""
    summary: str = ""                            # 3줄 (줄바꿈)
    why: str = ""                                # 어떤 빈 곳을 채우는지 한 줄
    body: str = ""                               # 읽기 모드 본문 (미리보기용, 일부)
    state: str = "new"                           # new | added | skipped
    materialId: Optional[str] = None
    createdAt: datetime = Field(default_factory=now)


class CheckIssue(SQLModel, table=True):           # 자료 점검 결과 1건
    id: str = Field(default_factory=lambda: new_id("ci"), primary_key=True)
    roomId: str = Field(foreign_key="room.id", index=True)
    subtopicId: Optional[str] = Field(default=None, foreign_key="subtopic.id")
    state: str                                   # 보완 필요 | 확인 필요
    issueType: str                               # 조사 누락 | 근거 부족 | 관점 누락 | 자료 주의 | 출처 확인
    reason: str = ""                             # 왜 부족한지 (코드 규칙으로 만든 문장)
    question: str = ""                           # 생각해 볼 질문 (AI)
    questionType: str = ""                       # 근거 | 반대 입장 | 관점 | 연결
    keywords: str = "[]"                         # 추가로 찾아보면 좋은 근거 (AI, JSON [{title, hint}])
    decision: Optional[str] = None               # 추가 조사 | 충분 | 팀과 검토
    decidedBy: Optional[str] = Field(default=None, foreign_key="member.id")
    decidedAt: Optional[datetime] = None
    active: bool = True                          # 가장 최근 점검에서도 걸렸는지 (해결되면 False, 기록은 남김)
    createdAt: datetime = Field(default_factory=now)


class OutlineItem(SQLModel, table=True):          # 발표 목차 (⑤ 발표 구성)
    id: str = Field(default_factory=lambda: new_id("o"), primary_key=True)
    roomId: str = Field(foreign_key="room.id", index=True)
    orderNo: int
    title: str
    description: str = ""                        # 한 줄 설명 (예: 도입 · 발표 주제 소개)


class OutlineMaterial(SQLModel, table=True):      # 발표 목차 ↔ 자료 (→ 참고문헌)
    outlineItemId: str = Field(foreign_key="outlineitem.id", primary_key=True)
    materialId: str = Field(foreign_key="material.id", primary_key=True)


def init_db():
    SQLModel.metadata.create_all(engine)
    add_missing_columns()


def add_missing_columns():
    """이미 만들어진 DB 표에 새로 생긴 칸을 자동으로 추가 (데이터는 그대로)"""
    insp = inspect(engine)
    with engine.begin() as conn:
        for table in SQLModel.metadata.sorted_tables:
            if not insp.has_table(table.name):
                continue
            have = {c["name"] for c in insp.get_columns(table.name)}
            for col in table.columns:
                if col.name in have:
                    continue
                ctype = col.type.compile(dialect=engine.dialect)
                default = ""
                if ctype.upper().startswith("BOOL"):
                    default = " DEFAULT FALSE" if engine.dialect.name != "sqlite" else " DEFAULT 0"
                elif ctype.upper().startswith(("INT", "FLOAT", "DOUBLE", "REAL")):
                    default = " DEFAULT 0"
                elif ctype.upper().startswith(("VARCHAR", "TEXT")):
                    default = " DEFAULT ''"
                conn.execute(text(f'ALTER TABLE "{table.name}" ADD COLUMN "{col.name}" {ctype}{default}'))
                print(f"[DB] {table.name}.{col.name} 칸 추가", flush=True)


def get_session():
    with Session(engine) as s:
        yield s
