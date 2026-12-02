"""Took AI 처리 — 원칙: AI는 정리·질문만, 판단·주장은 팀
- extract_url: 링크 → 본문 (웹·네이버 블로그·PDF·유튜브 자막)
- classify: 본문 또는 캡처·PDF → 3줄 요약 + 소주제 + 출처 종류·발행처
- plan_research: 과제 안내문 (+팀의 한 줄 주장) → 소주제·검색 키워드 + 빠진 관점 질문
- check_questions: 점검에서 걸린 곳 → 생각해 볼 질문(근거·반대 입장·관점·연결) + 검색어
- review_key_message: 팀이 쓴 핵심 메시지 → 뒷받침·반대 자료 세기 (판정은 안 함)
- draft_key_message: 자료 요약 + 팀원 의견 → 핵심 메시지 초안 1문장 (팀이 고쳐서 확정)
환경변수 TOOK_FAKE_AI=1 이면 Gemini를 부르지 않고 가짜 결과를 돌려준다 (API 키 없이 화면·흐름 테스트용)
"""
import io
import json
import os
import re
import time

import requests

MODEL = os.environ.get("TOOK_MODEL", "gemini-3.5-flash-lite")
FAKE = os.environ.get("TOOK_FAKE_AI") == "1"
MIN_TEXT = 300
TIMEOUT = 15
HEADERS = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36",
           "Accept-Language": "ko-KR,ko;q=0.9"}
SOURCE_TYPES = ["공공기관", "학술", "언론", "블로그SNS", "위키", "영상"]

_client = None
LAST_ERROR = ""
LAST_RAW = ""


def client():
    global _client
    if _client is None:
        from google import genai
        _client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
    return _client


def ask_json(parts, video=False, temperature=0.3):
    """Gemini에 JSON 응답 요청. 503·429면 기다렸다 재시도. 반환: (dict, 실제 처리 시간)
    video=True면 영상을 낮은 화질로 읽어 비용·시간을 줄임"""
    from google.genai import types
    extra = {"media_resolution": types.MediaResolution.MEDIA_RESOLUTION_LOW} if video else {}
    cfg = types.GenerateContentConfig(response_mime_type="application/json", temperature=temperature,
                                      automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True), **extra)
    for wait in [5, 15, 30, None]:
        t = time.time()
        try:
            raw = client().models.generate_content(model=MODEL, contents=parts, config=cfg).text or "{}"
            global LAST_RAW
            LAST_RAW = raw[:800]
            data = json.loads(re.sub(r"```json|```", "", raw).strip())
            if isinstance(data, list):                     # 모델이 목록만 돌려줄 때도 받아 줌
                data = data[0] if len(data) == 1 and isinstance(data[0], dict) and "key" not in data[0] else {"items": data}
            return (data if isinstance(data, dict) else {}), time.time() - t
        except json.JSONDecodeError:
            return {}, time.time() - t
        except Exception as e:
            global LAST_ERROR
            LAST_ERROR = f"{type(e).__name__}: {str(e)[:400]}"
            print("[Gemini 오류]", LAST_ERROR, flush=True)
            busy = any(c in str(e) for c in ("503", "429", "UNAVAILABLE", "RESOURCE_EXHAUSTED"))
            no_money = "402" in str(e) or "prepayment" in str(e)       # 크레딧 소진은 기다려도 안 풀림 → 바로 실패
            if wait and busy and not no_money:
                time.sleep(wait)
                continue
            raise


# ── 링크 → 본문 ─────────────────────────────────────────
def _meta(html, name):
    m = re.search(r'<meta[^>]+(?:property|name)=["\']%s["\'][^>]+content=["\']([^"\']*)' % re.escape(name), html, re.I)
    return m.group(1).strip() if m else ""


DATE_RE = re.compile(r"(20\d{2}|19\d{2})[-./년 ]\s*(\d{1,2})[-./월 ]\s*(\d{1,2})")


def _norm_date(v):
    m = DATE_RE.search(v or "")
    if not m:
        return None
    y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
    return f"{y:04d}-{mo:02d}-{d:02d}" if 1 <= mo <= 12 and 1 <= d <= 31 else None


def page_date(html, url=""):
    """기사 발행일: 메타 태그 → 구조화 데이터 → 본문 표기 순서로 찾기"""
    for name in ("article:published_time", "og:article:published_time", "og:published_time", "pubdate", "publishdate",
                 "date", "dc.date", "dc.date.issued", "article.published", "parsely-pub-date", "sailthru.date"):
        d = _norm_date(_meta(html, name))
        if d:
            return d
    rd = _meta(html, "og:regDate")                   # 다음 뉴스: 20261020084655
    if re.fullmatch(r"\d{14}", rd or ""):
        d = _norm_date(f"{rd[:4]}-{rd[4:6]}-{rd[6:8]}")
        if d:
            return d
    for pat in (r'"datePublished"\s*:\s*"([^"]+)"', r'itemprop=["\']datePublished["\'][^>]*content=["\']([^"\']+)',
                r'data-date-time=["\']([^"\']+)', r'<time[^>]+datetime=["\']([^"\']+)'):
        m = re.search(pat, html, re.I)
        if m and _norm_date(m.group(1)):
            return _norm_date(m.group(1))
    try:
        import trafilatura
        meta = trafilatura.extract_metadata(html, default_url=url)
        if meta and meta.date:
            return _norm_date(meta.date)
    except Exception:
        pass
    m = re.search(r"(?:입력|등록|발행|게재|작성)\s*[:：]?\s*(20\d{2}[-.]\s*\d{1,2}[-.]\s*\d{1,2})", html)
    return _norm_date(m.group(1)) if m else None


def youtube_date(video_id):
    """유튜브 업로드 날짜 (영상 페이지의 uploadDate·publishDate). 막히면 다른 주소로 한 번 더"""
    pats = (r'"uploadDate"\s*:\s*"([^"]+)"', r'"publishDate"\s*:\s*"([^"]+)"',
            r'itemprop="(?:uploadDate|datePublished)"\s+content="([^"]+)"',
            r'"publishDate"\s*:\s*\{\s*"simpleText"\s*:\s*"([^"]+)"', r'"dateText"\s*:\s*\{\s*"simpleText"\s*:\s*"([^"]+)"')
    h = {**HEADERS, "Cookie": "CONSENT=YES+cb; SOCS=CAI"}
    for url in (f"https://www.youtube.com/watch?v={video_id}&hl=ko", f"https://m.youtube.com/watch?v={video_id}&hl=ko",
                f"https://www.youtube.com/shorts/{video_id}"):
        try:
            html = requests.get(url, headers=h, timeout=TIMEOUT).text
        except Exception:
            continue
        for pat in pats:
            m = re.search(pat, html)
            if m and _norm_date(m.group(1)):
                return _norm_date(m.group(1))
    print("[유튜브 날짜] 못 찾음", video_id, flush=True)
    return None


def extract_guide_text(filename, data):
    """과제 안내문 파일 → 글자. PDF · Word(docx) · 한글(hwpx, hwp) · txt"""
    import zipfile
    name = (filename or "").lower()
    strip = lambda x: re.sub(r"[ \t]+", " ", x).strip()
    if name.endswith(".pdf") or data[:4] == b"%PDF":
        from pypdf import PdfReader
        return strip("\n".join((p.extract_text() or "") for p in PdfReader(io.BytesIO(data)).pages[:15]))
    if name.endswith(".docx"):
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            xml = z.read("word/document.xml").decode("utf-8", "ignore")
        xml = re.sub(r"</w:p>", "\n", xml)
        xml = re.sub(r"<w:tab/>", " ", xml)
        return strip(html_unescape(re.sub(r"<[^>]+>", "", xml)))
    if name.endswith(".hwpx"):
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            parts = sorted(n for n in z.namelist() if re.match(r"Contents/section\d+\.xml", n))
            xml = "\n".join(z.read(n).decode("utf-8", "ignore") for n in parts)
        xml = re.sub(r"</hp:p>", "\n", xml)
        return strip(html_unescape(re.sub(r"<[^>]+>", "", xml)))
    if name.endswith(".hwp"):
        import olefile, zlib, struct
        ole = olefile.OleFileIO(io.BytesIO(data))
        compressed = bool(struct.unpack("<I", ole.openstream("FileHeader").read()[36:40])[0] & 1)
        out = []
        for entry in sorted((e for e in ole.listdir() if e[0] == "BodyText"), key=lambda e: int(e[1][7:] or 0)):
            raw = ole.openstream(entry).read()
            if compressed:
                raw = zlib.decompress(raw, -15)
            i = 0
            while i + 4 <= len(raw):
                head = struct.unpack("<I", raw[i:i + 4])[0]
                tag, size = head & 0x3FF, (head >> 20) & 0xFFF
                i += 4
                if size == 0xFFF:
                    size = struct.unpack("<I", raw[i:i + 4])[0]; i += 4
                if tag == 67:                                   # 문단 글자 (HWPTAG_PARA_TEXT)
                    out.append(_hwp_para(raw[i:i + size]))
                i += size
        text = "\n".join(x for x in out if x.strip())
        if not text and ole.exists("PrvText"):                  # 미리보기 글자로 대신
            text = ole.openstream("PrvText").read().decode("utf-16-le", "ignore")
        return strip(text)
    return strip(data.decode("utf-8", "ignore"))


def _hwp_para(b):
    """한글 문단 글자: 0~31번 제어 문자 중 표·그림 같은 것(8칸짜리)은 건너뜀"""
    import struct
    chars, k, n = [], 0, len(b) // 2
    while k < n:
        c = struct.unpack("<H", b[2 * k:2 * k + 2])[0]
        if c < 32:
            if c in (0, 10, 13) or c >= 24:
                if c == 10:
                    chars.append("\n")
                k += 1
            else:
                k += 8
            continue
        chars.append(chr(c)); k += 1
    return "".join(chars)


def html_unescape(t):
    import html as _h
    return _h.unescape(t)


NAVER_PRESS = re.compile(r'(?:media_end_head_top_logo[^>]*>\s*<img[^>]+(?:alt|title)=["\']([^"\']+)|og:article:author["\'][^>]+content=["\']([^"\'|]+))', re.I)


def _strip_tags(h):
    h = re.sub(r"(?is)<(script|style|figure|figcaption|em class=\"img_desc\")[^>]*>.*?</\1>", " ", h)
    h = re.sub(r"(?i)<br\s*/?>|</p>|</div>", "\n", h)
    return re.sub(r"[ \t]+", " ", html_unescape(re.sub(r"<[^>]+>", " ", h))).strip()


def _body_fallback(html):
    """trafilatura가 못 읽는 페이지: 네이버 뉴스(#dic_area)·<article>·본문 칸·문단 모음 순서로"""
    for pat in (r'<article[^>]+id=["\']dic_area["\'][^>]*>(.*?)</article>', r'<div[^>]+id=["\'](?:dic_area|newsct_article|articleBodyContents|articeBody|article_body|articleBody)["\'][^>]*>(.*?)</div>\s*</div>',
                r'<article[^>]*>(.*?)</article>'):
        m = re.search(pat, html, re.S | re.I)
        if m:
            t = _strip_tags(m.group(1))
            if len(t) >= MIN_TEXT:
                return t
    ps = [_strip_tags(x) for x in re.findall(r"<p[^>]*>(.*?)</p>", html, re.S | re.I)]
    t = "\n".join(x for x in ps if len(x) > 30)
    return t if len(t) >= MIN_TEXT else ""


def _publisher(html, url=""):
    m = NAVER_PRESS.search(html) if "naver.com" in url else None
    if m:
        return (m.group(1) or m.group(2) or "").strip()
    if "daum.net" in url and _meta(html, "og:article:author"):     # 다음 뉴스: 실제 언론사 이름
        return _meta(html, "og:article:author").strip()
    for name in ("og:site_name", "article:publisher", "twitter:site", "author"):
        v = _meta(html, name)
        if v and not v.startswith("http"):
            return v.split("|")[0].lstrip("@").strip()
    return ""


def extract_url(url):
    info = {"title": "", "text": "", "method": "웹페이지", "error": "", "pdf_bytes": None, "youtube": None,
            "publishedAt": None, "publisher": ""}
    vid = re.search(r"(?:youtu\.be/|[?&]v=|/shorts/)([A-Za-z0-9_-]{11})", url)
    if vid:
        info["method"] = "유튜브 자막"
        info["youtube"] = f"https://www.youtube.com/watch?v={vid.group(1)}"
        try:
            r = requests.get("https://www.youtube.com/oembed", params={"url": url, "format": "json"}, timeout=TIMEOUT)
            if r.ok:
                info["title"] = r.json().get("title", "")
                info["publisher"] = r.json().get("author_name", "")      # 채널 이름
            info["publishedAt"] = youtube_date(vid.group(1))
            from youtube_transcript_api import YouTubeTranscriptApi
            try:
                fetched = YouTubeTranscriptApi().fetch(vid.group(1), languages=["ko", "en"])
            except AttributeError:
                fetched = YouTubeTranscriptApi.get_transcript(vid.group(1), languages=["ko", "en"])
            info["text"] = " ".join((s.text if hasattr(s, "text") else s["text"]).replace("\n", " ") for s in fetched)
        except Exception as e:
            info["error"] = f"자막 없음 ({type(e).__name__})"
        return info
    m = re.match(r"https?://blog\.naver\.com/([^/?#]+)/(\d+)", url)
    fetch_url = f"https://m.blog.naver.com/{m.group(1)}/{m.group(2)}" if m else url
    try:
        r = requests.get(fetch_url, headers=HEADERS, timeout=TIMEOUT, allow_redirects=True)
        if "pdf" in r.headers.get("content-type", "").lower() or fetch_url.lower().endswith(".pdf"):
            info["method"] = "PDF"
            info["pdf_bytes"] = r.content
            try:
                from pypdf import PdfReader
                info["text"] = "\n".join((p.extract_text() or "") for p in PdfReader(io.BytesIO(r.content)).pages[:15])
            except Exception:
                pass
            return info
        import trafilatura
        html = r.text
        t = re.search(r"<title>(.*?)</title>", html, re.S | re.I)
        info["title"] = _meta(html, "og:title") or (t.group(1).strip() if t else "")
        info["text"] = trafilatura.extract(html, include_comments=False, include_tables=False) or ""
        if len(info["text"]) < MIN_TEXT:                 # 네이버 뉴스 등: 본문 칸을 직접 읽기
            info["text"] = _body_fallback(html) or info["text"]
        info["publishedAt"] = page_date(html, fetch_url)
        info["publisher"] = _publisher(html, fetch_url)
        if r.status_code >= 400:
            info["error"] = f"HTTP {r.status_code}"
    except Exception as e:
        info["error"] = f"{type(e).__name__}"
    return info


def match_subtopic(name, subtopics):
    """AI가 돌려준 소주제 이름을 실제 소주제와 맞춤 (앞 기호·띄어쓰기·일부 차이 허용)"""
    if not name or not isinstance(name, str):
        return None
    norm = lambda s: re.sub(r"[\s\-·•:'\"()\[\]0-9.]", "", s)
    n = norm(name)
    for s in subtopics:
        if norm(s) == n:
            return s
    for s in subtopics:
        if n and (n in norm(s) or norm(s) in n):
            return s
    return None


# ── 요약·분류 ───────────────────────────────────────────
def classify(topic, subtopics, text="", title="", files=None, video_url=None):
    """files: [(bytes, mime)] 캡처·PDF.
    반환: (dict(title, summary[3], subtopic, alsoFits[], related, sourceType, publisher, publishedAt, cautionFlags[]), 걸린 시간)"""
    if FAKE:
        return {"title": title or "가짜 자료 제목", "summary": ["첫째 줄", "둘째 줄", "셋째 줄"],
                "subtopic": subtopics[0] if subtopics else None, "alsoFits": [], "related": True,
                "sourceType": "언론", "publisher": "가짜일보", "publishedAt": None, "cautionFlags": []}, 0.1
    st_list = "\n".join(f"- {s}" for s in subtopics) or "- (소주제 없음)"
    prompt = f"""팀플 발표 주제는 "{topic}"이다. 아래 자료를 읽고 JSON으로만 답하라.
조사 소주제:
{st_list}
판단 절차:
1) 주제와 관련된 내용이 거의 없으면 subtopic은 null, related는 false.
2) 관련 있으면 분량이 가장 많은 소주제를 subtopic으로 고르고, 함께 다루는 다른 소주제는 alsoFits에 넣는다.
규칙:
- subtopic, alsoFits 값은 위 소주제 이름을 그대로 쓴다.
- title: 자료 제목 (없으면 내용으로 짧게 지음)
- summary: 자료 내용만 근거로 한 3줄 요약 (문자열 3개). 지어내지 마라. 평가·의견을 넣지 마라.
- sourceType: {SOURCE_TYPES} 중 하나 (출처를 보고 판단)
- publisher: 발행한 언론사·기관·학술지·채널 이름. 모르면 ""
- publishedAt: 작성·발행일을 알 수 있으면 YYYY-MM-DD, 모르면 null
- cautionFlags: 해당하면 넣음 — "정보부족"(작성자·날짜 없음), "원출처확인"(위키·블로그·SNS 글이 다른 기사·자료를 옮겨 온 경우만. 기사·논문 화면을 캡처한 것은 해당 없음)
형식: {{"title": "...", "summary": ["...", "...", "..."], "subtopic": "...", "alsoFits": [], "related": true, "sourceType": "...", "publisher": "", "publishedAt": null, "cautionFlags": []}}
자료 제목: {title}
자료 본문:
{text[:30000]}"""
    parts = []
    if files:
        from google.genai import types
        parts = [types.Part.from_bytes(data=b, mime_type=m) for b, m in files]
        prompt = prompt.replace("아래 자료를 읽고", "첨부한 캡처·파일을 읽고")
    if video_url:                                   # 자막을 못 가져온 유튜브 → Gemini가 영상을 직접 봄
        from google.genai import types
        parts = [types.Part(file_data=types.FileData(file_uri=video_url))]
        prompt = prompt.replace("아래 자료를 읽고", "첨부한 유튜브 영상을 보고 (말·자막·화면 글자 기준)")
        prompt = prompt.replace("- sourceType:", "- sourceType: 유튜브 영상이면 \"영상\"으로 하되, 방송사·공공기관 공식 채널이면 그 종류로.\n  sourceType 후보:")
    data, took = ask_json(parts + [prompt], video=bool(video_url), temperature=0)   # 같은 자료면 같은 결과
    data["subtopic"] = match_subtopic(data.get("subtopic"), subtopics)
    data["alsoFits"] = [m for m in (match_subtopic(s, subtopics) for s in (data.get("alsoFits") or [])) if m and m != data["subtopic"]]
    if data.get("sourceType") not in SOURCE_TYPES:
        data["sourceType"] = ""
    return data, took


# ── ① 조사 계획 ─────────────────────────────────────────
def plan_research(guide, team_claim=""):
    """과제 안내문 → 주제·소주제(3~5개)·검색 키워드. 팀의 한 줄 주장이 있으면 '빠진 관점' 질문도 만든다(정답 X)."""
    if FAKE:
        return {"topic": "가짜 주제", "subtopics": [{"title": t, "keywords": [f"{t} 통계", f"{t} 사례"]}
                                                 for t in ["현황", "원인", "사례", "대안"]],
                "perspectiveQuestions": ["반대 입장에서는 이 주장을 어떻게 볼까요?"] if team_claim else []}
    claim_part = f"""
팀이 먼저 쓴 한 줄 주장: "{team_claim}"
- perspectiveQuestions: 이 주장을 다룰 때 팀이 놓쳤을 수 있는 관점(이해관계자·반대 입장·다른 시기나 지역 등)을 떠올리게 하는 질문 2~3개.
  반드시 '?'로 끝나는 질문으로 쓰고, 답이나 결론은 주지 마라. 주장을 고치거나 평가하지 마라.""" if team_claim.strip() else """
- perspectiveQuestions: 빈 목록 []"""
    data, _ = ask_json([f"""너는 대학생 발표 팀플의 '조사 계획' 도우미다. 결정은 팀이 하고, 너는 출발점만 제안한다.
아래 과제 안내문을 읽고 JSON으로만 답하라.
- topic: 발표 주제 한 줄 (안내문에 있는 표현 우선)
- subtopics: 조사할 소주제 3~5개 [{{"title": 짧은 이름(10자 이내), "keywords": 이 소주제를 찾을 한국어 검색어 2~3개}}]
  발표 시간·분량·제출물 같은 운영 요구사항은 소주제로 넣지 마라.{claim_part}
형식: {{"topic": "...", "subtopics": [{{"title": "...", "keywords": ["..."]}}], "perspectiveQuestions": []}}
과제 안내문:
{guide}"""])
    data["subtopics"] = [x for x in data.get("subtopics", []) if isinstance(x, dict) and x.get("title")][:6]
    data["perspectiveQuestions"] = [q for q in data.get("perspectiveQuestions", []) if isinstance(q, str)][:3]
    return data


# ── ④ 자료 점검: 생각해 볼 질문 ─────────────────────────
QUESTION_TYPES = ["근거", "반대 입장", "관점", "연결"]


def check_questions(topic, issues):
    """issues: [{"key", "subtopic", "issueType", "reason", "items": [(sourceType, title)]}]
    → {key: {"question", "questionType", "leads": [{"title", "hint"}]}}. 판정은 코드가 이미 했고, AI는 질문·검색어만 만든다."""
    if not issues:
        return {}
    if FAKE:
        fake_type = {"조사 누락": "근거", "근거 부족": "근거", "관점 누락": "관점", "자료 주의": "연결", "출처 확인": "연결"}
        return {i["key"]: {"question": f"{i['subtopic']}에서 '{i['reason']}'인데, 팀은 어떻게 생각하나요?",
                           "questionType": fake_type.get(i["issueType"], "근거"),
                           "leads": [{"title": f"{i['subtopic']} 관련 통계", "hint": "공공기관·학술 자료에서 수치를 찾아보세요."},
                                     {"title": f"{i['subtopic']} 다른 입장", "hint": "반대하거나 다르게 보는 쪽의 자료를 찾아보세요."}]}
                for i in issues}
    body = "\n".join(
        f"[{i['key']}] 소주제: {i['subtopic']} / 문제: {i['issueType']} / 이유: {i['reason']}\n"
        + ("\n".join(f"  - [{s or '출처미상'}] {t}" for s, t in i["items"]) or "  - (자료 없음)")
        for i in issues)
    data, _ = ask_json([f"""너는 대학생 발표 팀플의 '자료 점검' 도우미다. 발표 주제는 "{topic}"이다.
아래 항목은 규칙으로 이미 걸러진 곳이다. 판정은 끝났으니 다시 판단하지 말고, 팀이 스스로 생각하게 돕는 질문만 만든다.
항목마다:
- key: 대괄호 안의 값 그대로
- questionType: {QUESTION_TYPES} 중 하나
  · 근거 = 주장을 뒷받침할 자료·수치가 있는지 묻기 (조사 누락·근거 부족일 때 주로)
  · 반대 입장 = 반대하거나 다르게 보는 쪽의 근거를 묻기
  · 관점 = 빠진 이해관계자·시기·지역·출처 종류를 묻기 (관점 누락일 때 주로)
  · 연결 = 이 자료가 발표 흐름·다른 소주제와 어떻게 이어지는지, 원출처는 무엇인지 묻기 (자료 주의·출처 확인일 때 주로)
- question: 팀원에게 던지는 질문 1개. 반드시 '?'로 끝난다. 무엇이 빠졌는지 구체적으로 짚되 정답·결론·추천 자료는 주지 마라. 탓하거나 재촉하는 말투 금지.
- leads: 팀이 스스로 더 찾아볼 근거의 '방향' 2개. [{{"title": 찾을 근거 이름(15자 이내), "hint": 어떤 종류의 자료를 어디서 찾으면 되는지 한 줄}}]
  특정 결론이나 수치를 미리 말하지 마라. 방향만 준다.
형식: {{"items": [{{"key": "...", "questionType": "...", "question": "...", "leads": [{{"title": "...", "hint": "..."}}]}}]}}
{body}"""])
    out = {}
    items = data.get("items") or next((v for v in data.values() if isinstance(v, list)), [])
    if not items and data.get("key"):
        items = [data]
    for x in items:
        if not isinstance(x, dict):
            continue
        qt = x.get("questionType") if x.get("questionType") in QUESTION_TYPES else "근거"
        leads = [l for l in (x.get("leads") or []) if isinstance(l, dict) and l.get("title")][:3]
        out[x.get("key")] = {"question": x.get("question", ""), "questionType": qt, "leads": leads}
    return out


# ── ⑤ 핵심 메시지 근거 검토 ─────────────────────────────
def review_key_message(key_message, materials):
    """materials: [{"id", "title", "summary"}] → {"support": [id], "counter": [id], "question": "..."}
    AI는 맞다·틀리다를 말하지 않고, 어떤 자료가 뒷받침/반대하는지만 고른다."""
    if FAKE:
        ids = [m["id"] for m in materials]
        return {"support": ids[:2], "counter": [], "question": "반대 근거가 없는데, 다르게 보는 쪽은 뭐라고 할까요?"}
    if not materials:
        return {"support": [], "counter": [], "question": "아직 정리된 자료가 없어요. 이 메시지를 뒷받침할 자료는 무엇일까요?"}
    body = "\n".join(f"[{m['id']}] {m['title']} — {m['summary'].replace(chr(10), ' / ')}" for m in materials[:40])
    data, _ = ask_json([f"""너는 대학생 발표 팀플의 '근거 검토' 도우미다. 아래는 팀이 직접 쓴 발표 핵심 메시지와 팀이 모은 자료다.
핵심 메시지가 옳은지 판정하거나 고쳐 쓰지 마라. 자료 요약만 근거로 아래를 고른다.
- support: 핵심 메시지를 직접 뒷받침하는 자료 id 목록
- counter: 핵심 메시지와 반대되거나 한계를 보여 주는 자료 id 목록
- question: 팀이 발표 전에 스스로 답해 볼 질문 1개 ('?'로 끝남, 정답 제시 금지)
형식: {{"support": [], "counter": [], "question": "..."}}
핵심 메시지: "{key_message}"
자료:
{body}"""])
    valid = {m["id"] for m in materials}
    return {"support": [i for i in data.get("support", []) if i in valid],
            "counter": [i for i in data.get("counter", []) if i in valid and i not in data.get("support", [])],
            "question": data.get("question", "")}


# ── ⑤ 핵심 메시지 초안 ──────────────────────────────────
def _looks_like_opinion(t):
    """가짜 AI 모드용: 이유 없는 짧은 반응(ㅋㅋ·좋은듯)은 빼기"""
    core = re.sub(r"[ㅋㅎㅠㅜ.!?~\s]", "", t)
    return len(core) >= 10


def draft_key_message(topic, materials, notes):
    """materials: [{"title","summary"}]
    notes: [{"id","material","author","text","forced"}]  (forced = 팀이 꼭 반영하라고 한 의견)
    → (초안 한 문장, {note_id: (반영 여부, 이유)})  — 의견마다 판단을 남겨 화면에 그대로 보여 줌"""
    if FAKE or not materials:
        dec = {n["id"]: (True, "팀이 반영하기로 함") if n["forced"] else
               ((True, "자료 활용 방향이 담김") if _looks_like_opinion(n["text"]) else (False, "이유 없는 짧은 반응"))
               for n in notes}
        return f"{topic}은(는) 우리 사회에 기회와 과제를 함께 가져오므로, 근거를 바탕으로 균형 있게 살펴봐야 한다.", dec
    mats = "\n".join(f"- {m['title']}: {m['summary'].replace(chr(10), ' / ')}" for m in materials[:30])
    key = {f"o{i + 1}": n for i, n in enumerate(notes[:60])}
    nts = "\n".join(f"[{k}] (자료: {n['material']}){' [팀이 꼭 반영]' if n['forced'] else ''} {n['text']}" for k, n in key.items()) or "(없음)"
    data, _ = ask_json([f"""너는 대학생 발표 팀플 도우미다. 발표 주제는 "{topic}"이다.
1단계 — 팀원 의견을 하나씩 보고, 발표 주장을 정하는 데 쓸 '의견'인지 판단하라.
- use=true: 자료의 의미·중요성, 발표에서의 활용 방향, 찬성·반대 입장, 근거의 강약 등 내용이 있는 의견
- use=false: 이유 없는 짧은 반응·감탄·잡담·장난 (예: "ㅋㅋ", "좋은듯", "별론 듯", 의미 없는 단어)
- "[팀이 꼭 반영]" 표시가 있으면 반드시 use=true
- reason: 판단 이유를 15자 이내로 (예: "활용 방향이 담김", "이유 없는 짧은 반응")
2단계 — 자료 요약과 use=true 의견만 근거로 발표의 핵심 메시지 '초안' 한 문장을 쓴다.
- 자료에 있는 내용만 근거로 쓴다. 지어내지 마라. use=false 의견은 초안에 영향을 주면 안 된다.
- 60자 안팎의 한국어 한 문장, '~다'로 끝낸다. 단정적인 수치나 과장은 피한다.
형식: {{"notes": [{{"id": "o1", "use": true, "reason": "..."}}], "message": "..."}}
자료:
{mats}
팀원 의견:
{nts}"""], temperature=0)
    dec = {}
    for x in data.get("notes") or []:
        n = key.get(str(x.get("id")))
        if n:
            dec[n["id"]] = (True if n["forced"] else bool(x.get("use")), str(x.get("reason") or "")[:30])
    for k, n in key.items():                         # AI가 빠뜨린 의견은 '판단 못 함'으로 표시
        dec.setdefault(n["id"], (n["forced"], "팀이 반영하기로 함" if n["forced"] else "AI가 판단하지 못함"))
    return (data.get("message") or "").strip(), dec


# ── ⑤ 발표 목차 제안 ───────────────────────────────────
def suggest_outline(topic, key_message, subtopics, materials):
    """→ [{"title","description","materialIds"}] 4~6개. 팀이 고쳐서 쓰는 출발점."""
    valid = {m["id"] for m in materials}
    if FAKE or not materials:
        base = ["도입: 왜 이 주제인가"] + [f"{t}" for t in subtopics[:4]] + ["정리: 우리 팀의 주장"]
        return [{"title": t, "description": "", "materialIds": [m["id"] for m in materials if m.get("subtopic") == t][:3]} for t in base]
    body = "\n".join(f"[{m['id']}] ({m['subtopic'] or '미분류'}) {m['title']} — {m['summary'].replace(chr(10), ' / ')}" for m in materials[:40])
    data, _ = ask_json([f"""너는 대학생 발표 팀플 도우미다. 발표 주제는 "{topic}"이다.
팀의 핵심 메시지: "{key_message or '(아직 없음)'}"
조사 소주제: {', '.join(subtopics) or '(없음)'}
팀이 모은 자료를 보고 발표 목차 '초안'을 4~6개 제안하라. 팀이 고쳐서 쓸 출발점이다.
- 도입 → 본론(근거) → 정리 흐름. 핵심 메시지가 있으면 그 주장을 뒷받침하는 순서로.
- title: 18자 이내, description: 이 목차에서 말할 내용 한 줄(40자 이내)
- materialIds: 이 목차에 쓸 자료 id (아래 대괄호 값 그대로, 0~4개). 자료에 없는 내용을 지어내지 마라.
형식: {{"items": [{{"title": "...", "description": "...", "materialIds": []}}]}}
자료:
{body}"""])
    items = data.get("items") or next((v for v in data.values() if isinstance(v, list)), [])
    out = []
    for x in items[:7]:
        if isinstance(x, dict) and x.get("title"):
            out.append({"title": str(x["title"])[:40], "description": str(x.get("description") or "")[:80],
                        "materialIds": [i for i in (x.get("materialIds") or []) if i in valid][:6]})
    return out


# ── ⑤ 개요 내보내기: 목차마다 '무슨 내용을 말할지' 자료를 요약해 채우기 ──
def outline_details(topic, key_message, items):
    """items: [{"key","title","description","materials":[{"title","summary"}]}] → {key: [세부 내용 2~4줄]}"""
    if FAKE:
        return {it["key"]: [s for m in it["materials"] for s in (m["summary"] or "").split("\n")[:1] if s][:3] or [it.get("description") or ""]
                for it in items}
    body = "\n\n".join(f"[{it['key']}] 목차: {it['title']}" + (f" ({it['description']})" if it.get("description") else "") + "\n"
                       + ("\n".join(f"  - 자료 「{m['title']}」: {(m['summary'] or '').replace(chr(10), ' / ')}" for m in it["materials"])
                          or "  - (연결된 자료 없음)") for it in items)
    data, _ = ask_json([f"""대학생 발표 "{topic}"의 개요를 정리한다. 팀의 핵심 메시지: "{key_message or '(없음)'}"
목차마다 '발표에서 말할 세부 내용'을 2~4줄로 써라.
- 연결된 자료의 실제 내용(수치·사례·주장)을 요약해서 쓴다. 자료 제목을 나열하지 마라.
- 한 줄은 50자 이내, '~임/~함' 같은 개조식 말투.
- 자료에 없는 수치·사실을 지어내지 마라. 자료가 없으면 목차 설명을 바탕으로 말할 방향만 1~2줄.
형식: {{"o1": ["...", "..."], "o2": ["..."]}}
{body}"""], temperature=0.2)
    out = {}
    for it in items:
        v = data.get(it["key"])
        out[it["key"]] = [str(x)[:90] for x in v if str(x).strip()][:4] if isinstance(v, list) else []
    return out


# ── Pro: 빈 곳을 채울 근거 자료 찾아오기 (구글 검색 → 본문 읽기 → 요약·추천 이유) ──
SKIP_HOSTS = ("blog.naver.com", "m.blog.naver.com", "tistory.com", "brunch.co.kr", "velog.io", "post.naver.com",
              "youtube.com", "youtu.be", "instagram.com", "facebook.com", "namu.wiki")


def _resolve(uri):
    """검색 결과 주소(구글 중계 주소)를 실제 기사 주소로"""
    try:
        r = requests.get(uri, headers=HEADERS, timeout=TIMEOUT, allow_redirects=False)
        if r.status_code in (301, 302, 303, 307, 308) and r.headers.get("Location"):
            return r.headers["Location"]
    except Exception:
        pass
    return uri


GROUNDING_OK = True
FIND_TRACE = {}


def _bing_news(query):
    """빙 뉴스 RSS → [(언론사 기사 주소, 제목)] (관련도순)"""
    try:
        from urllib.parse import quote, unquote
        xml = requests.get(f"https://www.bing.com/news/search?q={quote(query)}&format=rss&setlang=ko&cc=KR",
                           headers=HEADERS, timeout=TIMEOUT).text
    except Exception:
        return []
    out = []
    for item in re.findall(r"<item>(.*?)</item>", xml, re.S)[:12]:
        t = re.search(r"<title>(.*?)</title>", item, re.S)
        l = re.search(r"<link>(.*?)</link>", item, re.S)
        if not (t and l):
            continue
        link = l.group(1).replace("&amp;", "&")
        m = re.search(r"[?&]url=([^&]+)", link)
        u = unquote(m.group(1)) if m else link
        title = re.sub(r"<!\[CDATA\[|\]\]>|&[a-z#0-9]+;", "", t.group(1)).strip()
        if u.startswith("http") and u not in [x[0] for x in out]:
            out.append((u, title))
    return out


def _gnews(query):
    """구글 뉴스 RSS → [("gnews:<id>", 제목 - 언론사)] (관련도 높음, 주소는 고른 뒤에 풂)"""
    try:
        from urllib.parse import quote
        xml = requests.get(f"https://news.google.com/rss/search?q={quote(query + ' when:3y')}&hl=ko&gl=KR&ceid=KR:ko",
                           headers=HEADERS, timeout=TIMEOUT).text
    except Exception:
        return []
    out = []
    for item in re.findall(r"<item>(.*?)</item>", xml, re.S)[:12]:
        t = re.search(r"<title>(.*?)</title>", item, re.S)
        l = re.search(r"<link>https://news\.google\.com/rss/articles/([^<?]+)", item)
        if t and l:
            out.append(("gnews:" + l.group(1), re.sub(r"<!\[CDATA\[|\]\]>|&[a-z#0-9]+;", "", t.group(1)).strip()))
    return out


def _gnews_url(gid):
    """구글 뉴스 기사 id → 실제 언론사 기사 주소"""
    try:
        sg = ts = None
        for pg in (f"https://news.google.com/articles/{gid}?hl=ko&gl=KR&ceid=KR:ko",
                   f"https://news.google.com/rss/articles/{gid}?hl=ko&gl=KR&ceid=KR:ko"):
            page = requests.get(pg, headers=HEADERS, cookies={"CONSENT": "YES+"}, timeout=TIMEOUT).text
            m1, m2 = re.search(r'data-n-a-sg="([^"]+)"', page), re.search(r'data-n-a-ts="([^"]+)"', page)
            if m1 and m2:
                sg, ts = m1.group(1), m2.group(1)
                break
        if not sg:
            SEARCH_TRACE["gnewsErr"] = f"no sg (page {len(page)})"
            return ""
        inner = json.dumps(["garturlreq", [["X", "X", ["X", "X"], None, None, 1, 1, "US:en", None, 1, None, None, None, None, None, 0, 1],
                                           "X", "X", 1, [1, 1, 1], 1, 1, None, 0, 0, None, 0], gid, int(ts), sg])
        r = requests.post("https://news.google.com/_/DotsSplashUi/data/batchexecute",
                          data={"f.req": json.dumps([[["Fbv4je", inner, None, "generic"]]])},
                          headers={**HEADERS, "Content-Type": "application/x-www-form-urlencoded;charset=UTF-8"}, timeout=TIMEOUT)
        body = r.text.split("\n\n", 1)[1]
        return json.loads(json.loads(body)[0][2])[1]
    except Exception as e:
        SEARCH_TRACE["gnewsErr"] = f"{type(e).__name__}: {str(e)[:80]} / {getattr(locals().get('r'), 'status_code', '')}"
        return ""


SEARCH_TRACE = {}


def _same_title(a, b):
    a, b = re.sub(r"\W", "", a), re.sub(r"\W", "", b)
    if not a or not b:
        return False
    common = sum(1 for k in range(len(a) - 1) if a[k:k + 2] in b)
    return common >= 0.6 * (len(a) - 1)


def _real_url(hit):
    """(주소, 제목) → 읽을 수 있는 기사 주소. 구글 뉴스 기사면 같은 제목을 다음 뉴스에서 찾고, 안 되면 구글 주소 풀기"""
    u, title = hit
    if not u.startswith("gnews:"):
        return u
    t = re.sub(r"\s+-\s+[^-]+$", "", title).strip()          # 끝의 ' - 언론사' 떼기
    short = re.sub(r"[\[\(].*?[\]\)]|[\"'“”‘’…·]", " ", t)       # 따옴표·괄호를 빼고 앞부분만으로 한 번 더
    short = " ".join(short.split()[:6])
    for q in dict.fromkeys([t, short]):
        for du, dt in _daum_news(q)[:6]:
            if _same_title(t, dt) or _same_title(short, dt):
                return du
    return _gnews_url(u[6:])


def _news_search(query):
    for name, fn in (("google", _gnews), ("bing", _bing_news), ("daum", _daum_news)):
        found = fn(query)
        SEARCH_TRACE[name] = SEARCH_TRACE.get(name, 0) + len(found)
        if found:
            return found
    return []


def _daum_news(query):
    """다음 뉴스 검색 결과 → [(기사 주소, 제목)] (다음에 실린 기사만: 언론사·날짜를 정확히 읽을 수 있음)"""
    try:
        from urllib.parse import quote
        html = requests.get(f"https://search.daum.net/search?w=news&q={quote(query)}", headers=HEADERS, timeout=TIMEOUT).text
    except Exception:
        return []
    out = []
    for m in re.finditer(r"<a\b([^>]*tit_main[^>]*)>(.*?)</a>", html, re.S):
        h = re.search(r'href="(https?://v\.daum\.net/v/\d+)"', m.group(1))
        if h:
            u = h.group(1).replace("http://", "https://")
            t = re.sub(r"<[^>]+>|&[a-z#0-9]+;", "", m.group(2)).strip()
            if u not in [x[0] for x in out]:
                out.append((u, t))
    return out[:10]


# ── 학술·공공 자료 검색 ─────────────────────────────
PUBLIC_HOST = re.compile(r"(\.go\.kr|\.re\.kr|\.or\.kr|\.ac\.kr|kosis\.kr|kdi\.re\.kr|kocca\.kr|kca\.go\.kr|korcham\.net|"
                         r"kiet\.re\.kr|kisdi\.re\.kr|keei\.re\.kr|seoul\.go\.kr|si\.re\.kr|nl\.go\.kr|nanet\.go\.kr)$")
ACADEMIC_HOST = re.compile(r"(kci\.go\.kr|riss\.kr|dbpia\.co\.kr|scienceon\.kisti\.re\.kr|koreascience\.kr|doi\.org|"
                           r"e-jcr\.org|kiss\.kstudy\.com|earticle\.net|sciencedirect\.com|springer\.com|tandfonline\.com|"
                           r"wiley\.com|mdpi\.com|jstor\.org|researchgate\.net|semanticscholar\.org)$")


ORG_NAMES = {"si.re.kr": "서울연구원", "kca.go.kr": "한국소비자원", "kdi.re.kr": "한국개발연구원", "kiet.re.kr": "산업연구원",
             "kisdi.re.kr": "정보통신정책연구원", "kocca.kr": "한국콘텐츠진흥원", "korcham.net": "대한상공회의소", "kosis.kr": "통계청 KOSIS",
             "visitkorea.or.kr": "한국관광공사", "seoul.go.kr": "서울특별시", "nanet.go.kr": "국회도서관", "nl.go.kr": "국립중앙도서관",
             "kiid.or.kr": "한국실내디자인학회", "kipa.re.kr": "한국행정연구원", "krivet.re.kr": "한국직업능력연구원", "kistep.re.kr": "한국과학기술기획평가원",
             "nia.or.kr": "한국지능정보사회진흥원", "kisa.or.kr": "한국인터넷진흥원", "msit.go.kr": "과학기술정보통신부", "motie.go.kr": "산업통상자원부",
             "kli.re.kr": "한국노동연구원", "kif.re.kr": "한국금융연구원", "krihs.re.kr": "국토연구원", "kdevelop.ac.kr": "", "riss.kr": "RISS"}


def _host(u):
    return re.sub(r"^https?://([^/:?#]+).*", r"\1", u).lower()


def _openalex(query, lang_ko=True):
    """OpenAlex(전 세계 논문 색인, 무료) → 초록이 있는 논문 후보"""
    try:
        r = requests.get("https://api.openalex.org/works", params={
            "search": query, "per-page": 12, "filter": "has_abstract:true,from_publication_date:2012-01-01",
            "select": "id,doi,title,publication_date,primary_location,authorships,abstract_inverted_index,type,language,cited_by_count",
            "mailto": "took-team@example.com"}, headers=HEADERS, timeout=TIMEOUT)
        works = r.json().get("results", [])
    except Exception:
        return []
    out = []
    for w in works:
        inv = w.get("abstract_inverted_index") or {}
        pos = sorted((i, word) for word, idx in inv.items() for i in idx)
        abstract = " ".join(word for _, word in pos)
        loc = w.get("primary_location") or {}
        src = (loc.get("source") or {}).get("display_name") or ""
        url = loc.get("landing_page_url") or w.get("doi") or w.get("id")
        if not (w.get("title") and abstract and url):
            continue
        authors = [a.get("author", {}).get("display_name") for a in (w.get("authorships") or [])][:3]
        authors = [a for a in authors if a and "@" not in a and not re.search(r"\.(com|net|org|kr)$", a)]
        out.append({"url": url, "title": re.sub(r"<[^>]+>", "", w["title"]).strip(), "kind": "학술",
                    "publisher": ", ".join(authors) or src, "venue": src,
                    "publishedAt": w.get("publication_date"), "text": abstract, "cited": w.get("cited_by_count") or 0})
    return out


def _naver_web(query):
    """네이버 웹 검색 → 공공기관·학술 사이트 링크만 (보고서·통계·논문)"""
    try:
        from urllib.parse import quote
        html = requests.get(f"https://search.naver.com/search.naver?where=web&query={quote(query)}", headers=HEADERS, timeout=TIMEOUT).text
    except Exception:
        return []
    texts = {}                                    # 같은 주소의 링크 글자를 모아 가장 긴 것(=문서 제목)을 씀
    for attrs, inner in re.findall(r"<a\b([^>]*)>(.*?)</a>", html, re.S):
        h = re.search(r'href="(https?://[^"]+)"', attrs)
        if not h:
            continue
        u = h.group(1).replace("&amp;", "&")
        t = re.sub(r"\s+", " ", re.sub(r"<[^>]+>|&[a-z#0-9]+;", " ", inner)).replace("새 창 열림", "").strip()
        texts.setdefault(u, []).append(t)
    out = []
    for u, ts in texts.items():
        host = _host(u)
        if "naver" in host:
            continue
        kind = "학술" if ACADEMIC_HOST.search(host) else "공공기관" if PUBLIC_HOST.search(host) or u.lower().split("?")[0].endswith(".pdf") else ""
        title = max(ts, key=len)
        if not kind or len(title) < 10 or "›" in title or re.fullmatch(r"[\d.\s]+", title):
            continue
        out.append({"url": u, "title": title[:120], "kind": kind, "publisher": "", "publishedAt": None, "text": ""})
    return out[:10]


def _riss(query):
    """RISS(국내 학위·학술 논문) 검색 결과 → 상세 페이지 후보"""
    try:
        from urllib.parse import quote
        html = requests.get(f"https://www.riss.kr/search/Search.do?isDetailSearch=N&searchGubun=true&viewYn=OP&query={quote(query)}"
                            f"&colName=re_a_kor&pageScale=10", headers=HEADERS, timeout=TIMEOUT).text
    except Exception:
        return []
    out, seen = [], set()
    for attrs, inner in re.findall(r"<a\b([^>]*)>(.*?)</a>", html, re.S):
        h = re.search(r'href="([^"]*DetailView[^"]*control_no=[^"]+)"', attrs)
        if not h:
            continue
        u = h.group(1).replace("&amp;", "&")
        u = u if u.startswith("http") else "https://www.riss.kr" + u
        cn = re.search(r"control_no=([A-Za-z0-9]+)", u)
        title = re.sub(r"\s+", " ", re.sub(r"<[^>]+>|&[a-z#0-9]+;", " ", inner)).strip()
        if not cn or cn.group(1) in seen or len(title) < 8:
            continue
        seen.add(cn.group(1))
        out.append({"url": u, "title": title[:150], "kind": "학술", "publisher": "", "publishedAt": None, "text": ""})
    return out[:8]


def _riss_read(c):
    """RISS 상세 페이지 → 초록·저자·발행연도"""
    try:
        html = requests.get(c["url"], headers=HEADERS, timeout=TIMEOUT).text
    except Exception:
        return c
    txt = re.sub(r"<script.*?</script>|<style.*?</style>", " ", html, flags=re.S)
    m = re.search(r"(국문\s*초록|초록|Abstract)[^<]*</[^>]+>(.*?)(</div>\s*</div>|목차|참고문헌)", txt, re.S)
    body = re.sub(r"<[^>]+>", " ", m.group(2)) if m else ""
    body = re.sub(r"\s+", " ", body).strip()
    if len(body) < 150:
        import trafilatura
        body = trafilatura.extract(html) or ""
    au = re.search(r"저자.*?<p[^>]*>(.*?)</p>", txt, re.S)
    yr = re.search(r"발행연도.*?(\d{4})", re.sub(r"<[^>]+>", " ", txt), re.S)
    pub = re.search(r"(학술지명|발행기관|학위수여대학)\s*</span>\s*<div[^>]*>\s*<p[^>]*>(.*?)</p>", txt, re.S)
    return {**c, "text": body[:4000], "publisher": re.sub(r"<[^>]+>|\s+", " ", (au.group(1) if au else "")).strip()[:60]
            or (re.sub(r"<[^>]+>", "", pub.group(2)).strip() if pub else "RISS"),
            "publishedAt": yr.group(1) if yr else None}


def _wanted_kinds(issue_type, have_types):
    """빈 곳에 맞는 자료 종류: 관점 누락이면 지금 없는 종류만, 그 밖에는 학술·공공 먼저"""
    if issue_type == "관점 누락":                     # 한 곳 출처뿐 → 다른 곳 자료라면 종류는 상관없음
        return ["언론", "학술", "공공기관"]
    return ["언론", "학술", "공공기관"]           # 주요 언론의 심층 기사 + 논문 + 기관 자료를 고르게


GAP_GUIDE = {
    "관점 누락": "지금 자료가 모두 한 곳({have})에서 나와 한쪽 시각뿐이다. 다른 언론사·연구·기관의 자료로 다른 관점을 더해야 한다.",
    "근거 부족": "주장을 뒷받침할 근거(수치·연구 결과·공식 통계)가 부족하다.",
    "조사 누락": "이 소주제에 정리된 자료가 아직 없다. 소주제의 핵심을 설명할 기본 근거가 필요하다.",
    "자료 주의": "오래된 자료가 있어 최근 자료로 확인해야 한다.",
    "출처 확인": "원출처가 불분명한 자료가 있어 1차 출처(연구·기관 자료)로 확인해야 한다.",
}


def find_sources(topic, subtopic, reason, question, leads, exclude_urls=(), want=3, issue_type="", have_types=()):
    """→ [{url,title,publisher,publishedAt,sourceType,summary[3],why,body}]  (팀이 '담기'를 눌러야 자료함에 들어감)
    빈 곳에 맞는 종류(학술·공공기관 우선)를 여러 곳에서 넓게 찾고, 본문·초록을 읽어 그 빈 곳을 실제로 채우는 것만 남김."""
    kinds = _wanted_kinds(issue_type, have_types)
    if FAKE:
        return [{"url": f"https://example.com/paper/{i}", "title": f"가짜 학술 논문 {i}", "publisher": "가짜학회", "publishedAt": "2024-05-0" + str(i),
                 "sourceType": kinds[0], "summary": ["첫째 줄", "둘째 줄", "셋째 줄"], "why": f"'{subtopic}'에 {kinds[0]} 관점을 더해요",
                 "body": "가짜 초록입니다. " * 30} for i in range(1, want + 1)]
    from concurrent.futures import ThreadPoolExecutor
    global LAST_ERROR
    lead_txt = "; ".join(f"{l.get('title')}({l.get('hint')})" for l in (leads or []) if isinstance(l, dict))
    gap = GAP_GUIDE.get(issue_type, "").format(have=", ".join(have_types) or "-")
    FIND_TRACE.clear(); FIND_TRACE.update(kinds=kinds, issue=issue_type)

    # 1) 검색어: 빈 곳(이유·질문)에 딱 맞게, 논문용(한·영)과 보고서용을 따로
    qd, _ = ask_json([f"""대학생 발표 주제 "{topic}"의 소주제 "{subtopic}"에서 부족한 점을 채울 자료를 찾는다.
문제 종류: {issue_type} — {gap}
부족한 이유: {reason}
팀이 답해야 할 질문: {question}
찾아볼 방향: {lead_txt}
필요한 자료 종류: {', '.join(kinds)}
위 빈 곳을 '직접' 채울 자료를 찾기 위한 검색어를 만들어라.
- paper_ko: 국내 논문 검색용 한국어 검색어 3개 (학술 용어, 2~4단어. 예: "팝업스토어 소비자 경험", "체험 마케팅 재방문 의도")
- paper_en: 해외 논문 검색용 영어 검색어 2개 (예: "pop-up store consumer experience")
- report: 공공기관·연구원 보고서·통계 검색용 한국어 검색어 2개 (예: "팝업스토어 소비자 인식 조사 보고서")
- news: 뉴스 검색어 2개 (2~3단어)
형식: {{"paper_ko": [], "paper_en": [], "report": [], "news": []}}"""], temperature=0)
    g = lambda k: [q for q in (qd.get(k) or []) if isinstance(q, str) and q.strip()]
    pk, pe, rp, nw = g("paper_ko")[:3] or [f"{topic} {subtopic}"], g("paper_en")[:2], g("report")[:2], g("news")[:2]
    FIND_TRACE.update(queries={"ko": pk, "en": pe, "report": rp, "news": nw})

    # 2) 여러 곳에서 후보 모으기
    jobs = []
    if "학술" in kinds:
        jobs += [(_openalex, q) for q in pk + pe] + [(_riss, q) for q in pk[:2]] + [(_naver_web, q + " 논문") for q in pk[:2]]
    if "공공기관" in kinds:
        jobs += [(_naver_web, q) for q in rp] + [(_naver_web, q + " 보고서 pdf") for q in pk[:2]] + [(_naver_web, q + " site:go.kr") for q in rp[:1]] \
            + [(_naver_web, q + " 연구원 보고서") for q in rp[:1]]
    if "언론" in kinds:
        jobs += [(_news_search, q) for q in nw]
    cands, seen = [], set(u.split("#")[0] for u in exclude_urls)
    with ThreadPoolExecutor(8) as ex:
        for fn, res in zip([j[0] for j in jobs], ex.map(lambda j: j[0](j[1]), jobs)):
            for c in res:
                if isinstance(c, tuple):                                   # 뉴스 검색은 (주소, 제목)
                    c = {"url": c[0], "title": c[1], "kind": "언론", "publisher": "", "publishedAt": None, "text": ""}
                key = c["url"].split("#")[0]
                if key in seen or any(h in key for h in SKIP_HOSTS):
                    continue
                seen.add(key); cands.append(c)
    by_kind = {}
    for c in cands:
        by_kind[c["kind"]] = by_kind.get(c["kind"], 0) + 1
    FIND_TRACE.update(cands=len(cands), byKind=by_kind,
                      publicSample=[(c["title"][:40], _host(c["url"])) for c in cands if c["kind"] == "공공기관"][:12])
    if not cands:
        return []

    # 3) 제목으로 1차 고르기 — 종류별로 따로 골라 한쪽으로 쏠리지 않게
    groups = {k: [c for c in cands if c["kind"] == k][:40] for k in kinds}
    lst = "\n\n".join(f"[{k}]\n" + "\n".join(f"{k[0]}{n}. {c['title']}" for n, c in enumerate(g)) for k, g in groups.items() if g)
    pick, _ = ask_json([f"""발표 주제 "{topic}", 소주제 "{subtopic}".
채워야 할 빈 곳: {issue_type} — {reason}. 질문: {question}
아래 후보를 종류별로 보고, 종류마다 이 빈 곳을 채울 가능성이 높은 것을 관련 높은 순으로 3~4개씩 골라라 (그 종류에 후보가 있으면 반드시 고른다).
- 설득력 있는 자료: 주요 언론(종합일간지·경제지·방송사·통신사)의 심층·분석 기사, 국내 논문, 기관 보고서·통계.
- 국내 자료를 우선하고, 해외 논문은 꼭 맞는 것만.
- 주제·대상이 다른 것, 단순 행사 홍보·연예 기사, 목록·검색 페이지, 기관 홈 첫 화면은 빼라.
형식: {{"pick": ["{kinds[0][0]}3", "{kinds[0][0]}0", ...]}}  (앞 글자 + 번호 그대로)
{lst}"""], temperature=0)
    chosen = []
    for tok in (pick.get("pick") or []):
        tok = str(tok).strip()
        for k, g in groups.items():
            if tok.startswith(k[0]) and tok[1:].isdigit() and int(tok[1:]) < len(g) and g[int(tok[1:])] not in chosen:
                if sum(1 for c in chosen if c["kind"] == k) < 4:
                    chosen.append(g[int(tok[1:])])
    FIND_TRACE.update(picked=len(chosen), pickedKinds=[c["kind"] + ("·ko" if re.search(r"[가-힣]", c["title"]) else "·en") for c in chosen])

    # 4) 본문·초록 읽기
    def read(c):
        if c["text"]:
            return c
        if "riss.kr" in c["url"]:
            return _riss_read(c)
        u = _real_url((c["url"], c["title"])) if c["url"].startswith("gnews:") else c["url"]
        if not u:
            return c
        i = extract_url(u)
        h = _host(u)
        org = next((v for k, v in ORG_NAMES.items() if h.endswith(k)), "")
        return {**c, "url": u, "text": i.get("text") or "", "title": c["title"] if c["kind"] != "언론" else (i.get("title") or c["title"]),
                "publisher": c["publisher"] or org or i.get("publisher") or h.replace("www.", ""), "publishedAt": c["publishedAt"] or i.get("publishedAt")}
    with ThreadPoolExecutor(8) as ex:
        got = list(ex.map(read, chosen))
    ok = [c for c in got if len(c.get("text") or "") >= (150 if c["kind"] == "학술" else MIN_TEXT)]
    FIND_TRACE.update(readable=len(ok), readKinds=[c["kind"] for c in ok])
    if not ok:
        return []

    # 5) 읽고 판단: 이 빈 곳을 '실제로' 채우는지, 어떻게 채우는지
    body = "\n\n".join(f"[s{k + 1}] 종류: {c['kind']} / 제목: {c['title']} / 출처: {c.get('venue') or c['publisher']}\n내용: {c['text'][:1800]}"
                         for k, c in enumerate(ok))
    data, _ = ask_json([f"""대학생 발표 주제 "{topic}", 소주제 "{subtopic}".
이 소주제의 문제: {issue_type} — {gap}
부족한 이유(점검 결과 그대로): {reason}
팀이 답해야 할 질문: {question}
아래 자료마다 판단하라. JSON으로만 답한다.
- score: 1~5. 5 = 위 '부족한 이유'와 '질문'을 이 자료로 바로 채울 수 있음. 주제·대상이 다르면 1~2.
- title: 자료 제목 (영어 논문이면 원제 그대로)
- summary: 핵심 3줄 (한국어, 각 45자 이내, 자료에 있는 내용만. 수치·연구 결과가 있으면 포함)
- why: 이 자료가 위 '부족한 이유'를 어떻게 채우는지 한 줄 (35자 이내). 부족한 이유와 직접 이어지게 쓴다.
    예) 관점 누락(한 언론사 기사뿐): "한 언론사 기사뿐인 소주제에 다른 시각의 연구 근거를 더해요"
    예) 근거 부족: "재방문 의도 설문 결과로 '한계'를 수치로 보여줘요"
- sourceType: 학술|공공기관|언론|블로그SNS|위키 중 하나 (논문·학위논문·학술지 = 학술, 정부·연구원·공공기관 보고서·통계 = 공공기관)
형식: {{"items": [{{"id": "s1", "score": 5, "title": "...", "summary": ["...","...","..."], "why": "...", "sourceType": "학술"}}]}}
자료:
{body}"""], temperature=0)
    by = {str(x.get("id")): x for x in (data.get("items") or []) if isinstance(x, dict)}
    scored = []
    for k, c in enumerate(ok):
        x = by.get(f"s{k + 1}") or {}
        try:
            sc = int(x.get("score") or 0)
        except (TypeError, ValueError):
            sc = 0
        st = x.get("sourceType") or c["kind"]
        pub = (c["publisher"] or c.get("venue") or "").strip()
        if sc < 3 or (issue_type == "관점 누락" and pub and pub in (have_types or [])):    # 같은 곳 자료는 다시 추천하지 않음
            continue
        rank = (kinds.index(st) if st in kinds else len(kinds)) + (0 if re.search(r"[가-힣]", c["title"]) else 0.5)   # 같은 점수면 국내 자료 먼저
        scored.append((-sc, rank, -c.get("cited", 0), {
            "url": c["url"], "title": x.get("title") or c["title"], "publisher": c["publisher"] or c.get("venue") or "",
            "publishedAt": c.get("publishedAt"), "sourceType": st, "summary": [str(y) for y in (x.get("summary") or [])][:3],
            "why": x.get("why") or "", "body": c["text"][:2500]}))
    scored.sort(key=lambda t: t[:3])
    good = [t[3] for t in scored if -t[0] >= 4]
    out, used = [], set()
    for x in good:                                    # 1) 종류마다 가장 좋은 것 하나씩 (기사·논문·기관이 섞이게)
        if x["sourceType"] not in used:
            out.append(x); used.add(x["sourceType"])
    out += [x for x in good if x not in out]          # 2) 나머지 좋은 것
    if len(out) < want:                               # 3) 그래도 모자라면, 아직 없는 종류의 3점짜리
        out += [t[3] for t in scored if -t[0] == 3 and t[3]["sourceType"] not in used][:want - len(out)]
    out = out[:want]
    FIND_TRACE.update(kept=len(out))
    return out


def health():
    """AI 연결 확인 (키는 보여주지 않음): 짧은 요청 1번"""
    info = {"model": MODEL, "fake": FAKE, "keySet": bool(os.environ.get("GEMINI_API_KEY")), "lastError": LAST_ERROR[:200], "findTrace": FIND_TRACE}
    if FAKE or not info["keySet"]:
        return info
    t = time.time()
    try:
        r = client().models.generate_content(model=MODEL, contents=['{"ok": true} 를 그대로 출력'])
        info.update(ok=True, reply=(r.text or "")[:50], sec=round(time.time() - t, 1))
    except Exception as e:
        info.update(ok=False, error=f"{type(e).__name__}: {str(e)[:400]}", sec=round(time.time() - t, 1))
    return info
