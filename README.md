# Took (툭) — 발표형 팀플 웹 서비스

**AI가 정리하고 질문하면, 팀이 판단해 발표를 완성하는 서비스**
숭실대 창의프로젝트1 · 12조 우끼끼 (박서연·박채연)

원칙: **AI는 정리·질문만, 판단·주장은 팀**
5단계: ① 조사 계획 → ② 역할 분담 → ③ 자료 수집 → ④ 자료 점검 → ⑤ 발표 구성

## 내 컴퓨터에서 실행
    cd "/Users/parkseoyeon/Desktop/Took_작업/5_서버"
    pip3 install -r requirements.txt
    export GEMINI_API_KEY="실제키"
    uvicorn main:app --reload
- 화면: http://127.0.0.1:8000  (자동으로 /app 으로 이동)
- API 문서: http://127.0.0.1:8000/docs
- 키 없이 흐름만 보려면 `export GEMINI_API_KEY` 대신 `export TOOK_FAKE_AI=1`
- 데이터: 이 폴더의 `took_data.db` (지우면 초기화, 데모 방은 서버 켤 때 다시 생김). 배포 서버는 PostgreSQL 사용

## 폴더 구성
| 파일 | 하는 일 |
|---|---|
| `main.py` | 서버 API (FastAPI) + 실시간 공유(WebSocket) + 점검 규칙 |
| `ai.py` | Gemini 호출: 자료 요약·분류, 조사 소주제 추천, 생각해 볼 질문, 핵심 메시지 근거 검토 |
| `db.py` | DB 표 (ERD v4) |
| `seed.py` | 시연용 데모 방 'AI와 사회 변화' (자료 제목·발행처는 예시) |
| `web/` | 화면 (HTML·CSS·JS). 색은 `web/style.css` 맨 위 `:root`에서 바꿈 |
| `render.yaml` | Render 무료 배포 설정 |

## 로그인 없이 쓰는 방식
- 방 만든 사람·팀원 모두 이름만 입력 (카카오 로그인은 다음 단계)
- 참여 정보는 브라우저(localStorage)에 저장 → 같은 브라우저로 다시 열면 이어서 작업
- 초대 링크: `/app/#/join/초대코드`

## 점검 규칙 (코드가 판정, AI는 질문만)
| 상태 | 유형 | 기준 |
|---|---|---|
| 보완 필요 | 조사 누락 | 완료 자료 0건 |
| 보완 필요 | 근거 부족 | 자료 2건 미만 또는 언론·학술·공공기관 0건 |
| 보완 필요 | 관점 누락 | 자료가 모두 한 종류 출처 |
| 확인 필요 | 자료 주의 | 발행 3년 이상 |
| 확인 필요 | 출처 확인 | 원출처 확인 필요·작성 정보 없음 |

기준 숫자는 `main.py` 맨 위 `MIN_COUNT`, `MIN_TRUST`, `OLD_YEARS`.
다시 점검하면 이유가 그대로인 곳은 팀 판단 유지, 바뀌면 다시 판단받음.

## 배포 (Render 무료)
1. 이 폴더를 GitHub 저장소에 올림 (`.gitignore`가 DB·키를 빼 줌)
2. render.com → GitHub로 가입 → New → Blueprint → 저장소 선택
3. `GEMINI_API_KEY` 칸에 키 입력 → Apply
4. 몇 분 뒤 `https://took-xxxx.onrender.com` 링크로 접속
- 무료 서버는 15분 쓰지 않으면 잠들어서 첫 접속이 30~60초 걸림 → 발표·촬영 직전에 한 번 열어 두기
- 데이터는 Render 무료 PostgreSQL(`took-db`)에 저장 → 서버를 다시 켜도 남음 (무료 DB는 만든 날부터 30일)
- 내 컴퓨터에서 실행할 땐 `DATABASE_URL`이 없으면 이 폴더의 `took_data.db`(SQLite)를 씀
