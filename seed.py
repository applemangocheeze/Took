"""시연용 데모 프로젝트 — 서버가 켜질 때 데모 방이 없으면 자동으로 만든다.
AI를 부르지 않고 미리 써 둔 내용으로 채운다 (영상 찍을 때 기다리지 않게).
자료 제목·발행처는 화면 시연용 예시이며 실제 문헌이 아니다.
"""
from datetime import date, timedelta

from sqlmodel import Session, select

from db import (CheckIssue, Material, MaterialNote, Member, OutlineItem, OutlineMaterial, Room, Subtopic,
                SubtopicAssignee, engine, to_text)

DEMO_INVITE = "demo-ai-society"


def seed_demo():
    with Session(engine) as s:
        if s.exec(select(Room).where(Room.isDemo == True)).first():  # noqa: E712
            return
        room = Room(title="AI와 사회 변화", topic="AI와 사회 변화", courseName="현대사회와 AI",
                    guideText="AI 기술 발전이 사회에 미치는 영향을 조사하고 10분 내외로 발표하시오. 사례 2개 이상, 참고문헌 필수.",
                    dueDate=date.today() + timedelta(days=5), inviteCode=DEMO_INVITE, isDemo=True, planConfirmed=True,
                    teamClaim="AI는 일자리를 없애기보다 일의 형태를 바꾼다",
                    perspectiveHints=to_text(["AI 도입으로 손해를 보는 쪽은 이 주장을 어떻게 볼까요?",
                                              "기업이 아닌 노동자·소비자 입장에서는 무엇이 달라 보일까요?"]),
                    aiEditCount=2,
                    keyMessageDraft="AI 확산은 산업의 생산성과 직업 구조를 변화시키며, 책임 있는 활용을 위한 사회적 대응이 필요하다.",
                    draftNoteCount=4)
        s.add(room); s.flush()
        ms = [Member(roomId=room.id, displayName=n, role=r) for n, r in
              [("박서연", "방 만든 사람"), ("박채연", "팀원"), ("김민지", "팀원"), ("이준호", "팀원")]]
        s.add_all(ms); s.flush()
        seo, chae, min_, jun = ms
        subs = [Subtopic(roomId=room.id, title=t, keywords=to_text(k), aiSuggested=a, orderNo=i)
                for i, (t, k, a) in enumerate([
                    ("AI 기술 발전과 활용 현황", ["생성형 AI 도입률", "산업별 AI 활용"], True),
                    ("AI가 일자리에 미치는 영향", ["업무 자동화 고용", "직업 전망 AI"], False),
                    ("AI 활용의 사회·윤리적 쟁점", ["AI 편향", "개인정보 AI 규제"], True)], 1)]
        s.add_all(subs); s.flush()
        a, b, c = subs
        for st, mem in [(a, seo), (a, chae), (b, min_), (c, jun)]:
            s.add(SubtopicAssignee(subtopicId=st.id, memberId=mem.id))

        def mat(st, who, title, kind, pub, day, src, summ, flags="", key=False):
            m = Material(roomId=room.id, subtopicId=st.id if st else None, addedByMemberId=who.id, inputType=kind,
                         title=title, publisher=pub, publishedAt=day, sourceType=src, summary="\n".join(summ),
                         cautionFlags=flags, status="완료", isKey=key, processingSec=4.6)
            s.add(m); s.flush()
            return m

        m1 = mat(a, seo, "생성형 AI 활용 산업 현황", "link", "산업연구원(예시)", "2026-10-14", "공공기관",
                 ["제조·금융·유통 분야에서 생성형 AI 도입이 빠르게 늘고 있다.", "도입 목적은 문서 작업 자동화와 고객 응대가 가장 많다.",
                  "중소기업은 비용과 인력 문제로 도입이 늦다."], key=True)
        m2 = mat(a, chae, "생성형 AI 기술 동향 보고서", "pdf", "정보화진흥 기관(예시)", "2025-08-20", "공공기관",
                 ["언어·이미지 생성 모델의 성능이 해마다 크게 좋아지고 있다.", "기업용 AI 서비스 시장이 커지고 있다.",
                  "데이터·전력 비용이 새로운 부담으로 떠오른다."])
        m3 = mat(a, chae, "회사에서 챗GPT 써 본 후기", "link", "개인 블로그(예시)", None, "블로그SNS",
                 ["직장인이 보고서 초안 작성에 AI를 쓴 경험을 정리했다.", "시간은 줄었지만 사실 확인이 필요했다고 한다.",
                  "다른 기사의 통계를 출처 없이 인용했다."], flags="원출처확인")
        m4 = mat(b, min_, "AI 확산과 노동시장 변화", "pdf", "노동 연구기관(예시)", "2026-11-18", "학술",
                 ["AI는 직업 전체를 대체하기보다 직무 일부를 바꾸고 있다.", "숙련 직군에서도 보완과 대체가 함께 나타난다.",
                  "재교육 정책이 고용 충격을 줄이는 열쇠로 꼽힌다."], key=True)
        m5 = mat(b, min_, "자동화 기술과 미래 직업", "pdf", "국책연구소(예시)", "2021-03-11", "공공기관",
                 ["자동화 확률이 높은 직업군을 분석했다.", "단순 반복 업무일수록 자동화 가능성이 높다.",
                  "새로운 직업이 생기는 속도도 함께 살펴야 한다."], flags="오래됨")
        m6 = mat(b, jun, "AI 시대, 사라지는 직업과 생기는 직업", "link", "경제신문(예시)", "2026-09-02", "언론",
                 ["AI 관련 신규 채용이 늘고 있다는 기사다.", "콜센터·번역 일자리는 줄고 있다.",
                  "기업 인터뷰 위주라 노동자 입장은 적다."])
        m7 = mat(c, jun, "AI 편향과 개인정보 보호", "link", "정책브리핑(예시)", "2026-05-18", "공공기관",
                 ["채용·대출 심사에서 AI 편향 사례가 보고됐다.", "학습 데이터에 개인정보가 섞이는 문제가 있다.",
                  "정부는 AI 기본법 하위 규정을 준비하고 있다."])
        m8 = mat(a, seo, "AI 윤리 강연 영상", "link", "강연 채널(예시)", "2025-12-01", "영상",
            ["AI 윤리의 기본 원칙을 소개하는 강연이다.", "책임성·투명성·공정성을 다룬다.", "사례는 해외 위주다."])

        for m, who, note, rev in [
            (m4, min_, "직무별 영향이 다르다는 근거로 활용할 수 있을 것 같아요.", True),
            (m4, seo, "국내 사례와 비교하면 발표 근거가 더 설득력 있을 것 같아요.", True),
            (m1, seo, "도입률 수치는 발표 첫 장 도입에 쓰면 좋겠어요.", True),
            (m5, min_, "2021년 자료라 최신 수치로 바꿔야 할지 고민돼요.", False),
            (m6, jun, "", True)]:
            s.add(MaterialNote(materialId=m.id, memberId=who.id, note=note, reviewed=rev))

        def issue(st, state, itype, reason, qtype, q, leads, decision=None, by=None):
            s.add(CheckIssue(roomId=room.id, subtopicId=st.id, state=state, issueType=itype, reason=reason,
                             questionType=qtype, question=q, keywords=to_text(leads), decision=decision,
                             decidedBy=by.id if by else None))
        issue(a, "확인 필요", "출처 확인", "'회사에서 챗GPT 써 본 후기' 다른 자료를 옮긴 글이라 원출처 확인이 필요해요",
              "연결", "이 후기에 나온 통계는 원래 어디서 나온 수치일까요?",
              [{"title": "후기 속 통계의 원출처", "hint": "같은 수치를 발표한 기관 보고서나 기사를 찾아보세요."},
               {"title": "직장인 AI 활용 조사", "hint": "공공기관·연구소의 설문 결과를 찾아보세요."}])
        issue(b, "확인 필요", "자료 주의", "'자동화 기술과 미래 직업' 발행된 지 오래됐어요",
              "근거", "2021년 분석이 생성형 AI가 나온 지금도 그대로 맞을까요?",
              [{"title": "최근 자동화 전망", "hint": "2025년 이후 발표된 연구·보고서를 찾아보세요."},
               {"title": "같은 기관의 후속 연구", "hint": "같은 연구소가 낸 최신 자료가 있는지 확인해 보세요."}],
              decision="추가 조사", by=min_)
        issue(c, "보완 필요", "근거 부족", "자료 1건 (기준 2건)",
              "반대 입장", "AI 규제가 혁신을 늦춘다고 보는 쪽은 어떤 근거를 들까요?",
              [{"title": "국내 AI 규제 사례", "hint": "AI 기본법·가이드라인 관련 공공기관 자료를 찾아보세요."},
               {"title": "규제 반대 입장", "hint": "산업계·학계에서 규제의 부작용을 다룬 자료를 찾아보세요."}])
        for i, (t, d, ms_) in enumerate([("AI와 일상의 변화", "도입 · 발표 주제 소개", [m1, m2]),
                                          ("산업과 일자리의 변화", "AI 기술 발전과 고용 변화", [m4, m5, m6]),
                                          ("AI 활용의 윤리적 쟁점", "편향 · 개인정보 · 책임성", [m7, m8]),
                                          ("책임 있는 AI 활용을 위한 제안", "핵심 시사점과 결론", [m4])], 1):
            o = OutlineItem(roomId=room.id, orderNo=i, title=t, description=d)
            s.add(o); s.flush()
            for mm in ms_:
                s.add(OutlineMaterial(outlineItemId=o.id, materialId=mm.id))
        s.commit()
