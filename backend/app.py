import json
import re
import threading
import time
from datetime import date, datetime
from pathlib import Path
from typing import Dict, List, Optional

import requests
import schedule
from bs4 import BeautifulSoup
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from backend.firebase_config import get_db


app = FastAPI(title="DDalKKak API", version="1.2.0")

BASE_DIR = Path(__file__).resolve().parent.parent
NOTICE_FILE_PATH = BASE_DIR / "kku_glocal_all_notices.json"
OFFICIAL_NOTICE_CACHE_FILE_PATH = BASE_DIR / "official_notice_cache.json"

NOTICE_CACHE: Dict[str, object] = {"mtime": None, "data": {}}
OFFICIAL_NOTICE_CACHE: Dict[str, object] = {"fetched_at": 0.0, "data": {}}
OFFICIAL_NOTICE_CACHE_TTL_SECONDS = 300
OFFICIAL_NOTICE_DISK_CACHE_TTL_SECONDS = 21600
OFFICIAL_NOTICE_MIN_DATE = date(2025, 3, 1)
OFFICIAL_NOTICE_REFRESH_LOCK = threading.Lock()

OFFICIAL_NOTICE_COLLEGE = "건국대 공식공지"
OFFICIAL_NOTICE_SOURCES = {
    "학사공지": {"menu_id": "1740", "board_seq": "18"},
    "장학공지": {"menu_id": "1750", "board_seq": "1"},
    "취업공지": {"menu_id": "1770", "board_seq": "19"},
    "입찰공지": {"menu_id": "1780", "board_seq": "21"},
    "일반공지": {"menu_id": "1790", "board_seq": "22"},
    "채용공지": {"menu_id": "1800", "board_seq": "23"},
}
OFFICIAL_NOTICE_LIST_URL = "https://www.kku.ac.kr/ajax/FR_SVC/BBSViewList2.do"

NOTICE_EXCLUDED_TITLES = {"HOME", "글로컬캠퍼스", "서울캠퍼스"}
HTTP_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/91.0.4472.124 Safari/537.36"
    )
}
CONTENT_SELECTORS = [
    ".board_view_content",
    ".view_content",
    ".content_view",
    ".board-content",
    ".post-content",
    ".article-content",
    ".notice-content",
    ".view-content",
    ".txt_area",
    ".board_txt",
    ".post_view",
    ".board_view",
]
UNWANTED_TEXTS = [
    "본문 바로가기",
    "주메뉴 바로가기",
    "MAIL",
    "학사정보",
    "교직원포탈",
    "KU Service",
    "Popup",
]

SUMMARY_PATTERNS = {
    "deadline": [
        re.compile(pattern)
        for pattern in (
            r"마감.*?([0-9]{4}[.-][0-9]{1,2}[.-][0-9]{1,2})",
            r"접수.*?([0-9]{4}[.-][0-9]{1,2}[.-][0-9]{1,2})",
            r"신청.*?([0-9]{4}[.-][0-9]{1,2}[.-][0-9]{1,2})",
            r"까지.*?([0-9]{4}[.-][0-9]{1,2}[.-][0-9]{1,2})",
            r"([0-9]{1,2}월\s*[0-9]{1,2}일.*?까지)",
            r"([0-9]{1,2}/[0-9]{1,2}.*?까지)",
        )
    ],
    "reward": [
        re.compile(pattern)
        for pattern in (
            r"(장학금\s*[0-9,]+\s*원)",
            r"(상금\s*[0-9,]+\s*원)",
            r"(포인트\s*[0-9,]+)",
            r"(학점\s*[0-9]+)",
            r"(수료증)",
            r"(인증서)",
            r"(봉사시간\s*[0-9]+\s*시간)",
        )
    ],
    "cost": [
        re.compile(pattern)
        for pattern in (
            r"(참가비\s*[0-9,]+\s*원)",
            r"(수강료\s*[0-9,]+\s*원)",
            r"(비용\s*[0-9,]+\s*원)",
            r"(무료참가)",
            r"(무료)",
        )
    ],
    "contact": [
        re.compile(pattern)
        for pattern in (
            r"(문의.*?[0-9]{2,4}-[0-9]{3,4}-[0-9]{4})",
            r"(연락처.*?[0-9]{2,4}-[0-9]{3,4}-[0-9]{4})",
            r"([a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,})",
        )
    ],
}
IMPORTANT_DATE_PATTERN = re.compile(
    r"([0-9]{4}[.-][0-9]{1,2}[.-][0-9]{1,2}|[0-9]{1,2}월\s*[0-9]{1,2}일)"
)
LOCATION_KEYWORDS = ["장소", "위치", "강의실", "건물", "캠퍼스", "호", "층"]
KEY_POINT_KEYWORDS = ["필수", "중요", "주의", "반드시", "권장"]

SUMMARY_SENTENCE_KEYWORDS = [
    "신청",
    "접수",
    "모집",
    "대상",
    "일시",
    "일정",
    "기간",
    "방법",
    "장소",
    "문의",
    "운영",
    "참여",
    "안내",
    "혜택",
    "장학",
    "지원",
    "교육",
    "행사",
    "프로그램",
    "설명회",
    "수강",
]
SUMMARY_STOPWORDS = {
    "공지",
    "공지사항",
    "안내",
    "및",
    "관련",
    "통해",
    "대한",
    "경우",
    "진행",
    "예정",
    "학생",
    "신청",
    "접수",
}
SUMMARY_NOISE_PATTERNS = [
    re.compile(pattern, re.IGNORECASE)
    for pattern in (
        r"^https?://",
        r"^(붙임|첨부)\s*\d*",
        r"^(본문|주메뉴)\s*바로가기",
        r"^(TEL|FAX|MAIL)\b",
        r"^Copyright",
    )
]
LOCATION_PATTERNS = [
    re.compile(pattern, re.IGNORECASE)
    for pattern in (
        r"(?:장소|위치|진행장소|교육장소|행사장소|운영장소)\s*[:：]\s*(.+)",
        r"(?:장소|위치|진행장소|교육장소|행사장소|운영장소)\s+(.+)",
        r"(온라인\s*(?:ZOOM|줌|Webex|Teams)?(?:\s*진행)?)",
        r"((?:[가-힣A-Za-z0-9]+\s*){0,4}(?:캠퍼스|관|건물|강의실|호관|호실|세미나실|회의실|줌|ZOOM|Webex|Teams))",
    )
]
REQUIREMENT_KEYWORDS = [
    "대상",
    "신청대상",
    "참여대상",
    "지원자격",
    "자격",
    "제출서류",
    "준비물",
    "유의사항",
]
SPLIT_SENTENCE_PATTERN = re.compile(r"(?<=[.!?])\s+|\n+")
WORD_PATTERN = re.compile(r"[0-9A-Za-z가-힣]{2,}")

SESSIONS: Dict[str, str] = {}


try:
    db = get_db()
    print("Firebase connected")
except Exception as exc:  # pragma: no cover - depends on local secrets
    print(f"Firebase unavailable: {exc}")
    db = None


app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class UserRegister(BaseModel):
    username: str
    password: str
    name: str
    email: str
    department: str
    student_id: Optional[str] = ""


class UserLogin(BaseModel):
    username: str
    password: str


class NoticeContent(BaseModel):
    url: str = ""
    content_html: Optional[str] = ""
    content_text: Optional[str] = ""


class BookmarkData(BaseModel):
    id: str
    title: str
    college: str
    department: str
    date: str
    link: str


USERS = {
    "admin": "admin123",
    "student": "student123",
}

USER_PROFILES = {
    "admin": {
        "name": "관리자",
        "email": "admin@kku.ac.kr",
        "department": "AI학과",
        "student_id": "ADMIN001",
        "join_date": "2024-01-01",
    },
    "student": {
        "name": "학생",
        "email": "student@kku.ac.kr",
        "department": "컴퓨터공학과",
        "student_id": "202012345",
        "join_date": "2024-03-01",
    },
}

USER_BOOKMARKS: Dict[str, List[dict]] = {}


def create_session_response(username: str) -> JSONResponse:
    session_id = f"session_{username}_{int(time.time())}"
    SESSIONS[session_id] = username
    response = JSONResponse(
        {"success": True, "message": "로그인 성공", "user": username}
    )
    response.set_cookie("session_id", session_id, httponly=True)
    return response


def normalize_notice_date(date_text: Optional[str]) -> str:
    if not date_text:
        return ""
    return str(date_text).replace(".", "-").strip("-")


def parse_notice_date(date_text: Optional[str]) -> Optional[date]:
    normalized_date = normalize_notice_date(date_text)
    if not normalized_date:
        return None

    match = re.search(r"([0-9]{4})-([0-9]{1,2})-([0-9]{1,2})", normalized_date)
    if not match:
        return None

    try:
        year, month, day = (int(value) for value in match.groups())
        return date(year, month, day)
    except ValueError:
        return None


def normalize_content(raw_text: str) -> str:
    lines = [line.strip() for line in str(raw_text).splitlines() if line.strip()]
    return "\n".join(lines)


def normalize_html_content(raw_html: str) -> str:
    if not raw_html:
        return ""
    soup = BeautifulSoup(raw_html, "html.parser")
    return normalize_content(soup.get_text(separator="\n", strip=True))


def build_official_notice_link(menu_id: str, board_seq: str, bbs_seq: str, page_no: str) -> str:
    return (
        "https://www.kku.ac.kr/cms/FR_CON/BoardView.do"
        f"?MENU_ID={menu_id}"
        "&CONTENTS_NO="
        "&SITE_NO=2"
        "&P_TAB_NO="
        "&TAB_NO="
        f"&BOARD_SEQ={board_seq}"
        "&BOARD_CATEGORY_NO="
        f"&BBS_SEQ={bbs_seq}"
        f"&pageNo={page_no}"
    )


def build_official_notice_page_url(menu_id: str) -> str:
    return f"https://www.kku.ac.kr/cms/FR_CON/index.do?MENU_ID={menu_id}#page1"


def load_notices(force_refresh: bool = False) -> dict:
    try:
        current_mtime = NOTICE_FILE_PATH.stat().st_mtime
    except FileNotFoundError:
        NOTICE_CACHE["mtime"] = None
        NOTICE_CACHE["data"] = {}
        return {}

    if (
        not force_refresh
        and NOTICE_CACHE["mtime"] == current_mtime
        and NOTICE_CACHE["data"]
    ):
        return NOTICE_CACHE["data"]  # type: ignore[return-value]

    with NOTICE_FILE_PATH.open("r", encoding="utf-8") as notice_file:
        data = json.load(notice_file)

    NOTICE_CACHE["mtime"] = current_mtime
    NOTICE_CACHE["data"] = data
    return data


def fetch_official_notice_source(category_name: str, source: dict) -> List[dict]:
    referer_url = build_official_notice_page_url(source["menu_id"])
    ajax_headers = {
        **HTTP_HEADERS,
        "Referer": referer_url,
        "Origin": "https://www.kku.ac.kr",
        "X-Requested-With": "XMLHttpRequest",
    }
    base_payload = {
        "MENU_ID": source["menu_id"],
        "SITE_NO": "2",
        "BOARD_SEQ": source["board_seq"],
        "S_CATE_SEQ": "",
        "P_TAB_NO": "",
        "TAB_NO": "",
        "SEARCH_FLD": "SUBJECT",
        "SEARCH": "",
    }

    normalized_notices = []
    seen_notice_ids = set()

    with requests.Session() as session:
        warmup_response = session.get(referer_url, headers=HTTP_HEADERS, timeout=10)
        warmup_response.raise_for_status()

        page_no = 1
        total_pages = 1
        while page_no <= total_pages:
            payload = {**base_payload, "pageNo": str(page_no)}
            response = session.post(
                OFFICIAL_NOTICE_LIST_URL,
                headers=ajax_headers,
                data=payload,
                timeout=10,
            )
            response.raise_for_status()

            response_data = response.json().get("data", {})
            notice_list = response_data.get("list", [])
            if not notice_list:
                break

            total_record_count = int(response_data.get("totalRecordCount") or 0)
            if total_record_count > 0:
                total_pages = max(1, (total_record_count + 9) // 10)

            reached_cutoff = False
            current_page_no = str(response_data.get("currentPageNo", page_no))
            for notice in notice_list:
                bbs_seq = str(notice.get("BBS_SEQ", ""))
                if not bbs_seq or bbs_seq in seen_notice_ids:
                    continue

                seen_notice_ids.add(bbs_seq)
                notice_date = parse_notice_date(notice.get("WRITE_DATE"))
                notice_yn = notice.get("NOTICE_YN", "N")
                if notice_date and notice_date < OFFICIAL_NOTICE_MIN_DATE:
                    if notice_yn != "Y":
                        reached_cutoff = True
                    continue

                normalized_notices.append(
                    {
                        "id": f"{source['menu_id']}-{bbs_seq}",
                        "title": notice.get("SUBJECT", "").strip(),
                        "writer": notice.get("WRITER_NM", "공지사항"),
                        "department": category_name,
                        "category": category_name,
                        "date": normalize_notice_date(notice.get("WRITE_DATE")),
                        "views": int(notice.get("HITS") or 0),
                        "link": build_official_notice_link(
                            source["menu_id"],
                            source["board_seq"],
                            bbs_seq,
                            current_page_no,
                        ),
                        "content_html": notice.get("CONTENTS", ""),
                        "content_text": normalize_content(notice.get("SUB_CONTENTS", "")),
                        "notice_yn": notice_yn,
                    }
                )

            if reached_cutoff:
                break

            page_no += 1

    return normalized_notices


def build_official_notice_dataset() -> dict:
    return {
        OFFICIAL_NOTICE_COLLEGE: {
            category_name: fetch_official_notice_source(category_name, source)
            for category_name, source in OFFICIAL_NOTICE_SOURCES.items()
        }
    }


def set_official_notice_cache(data: dict, fetched_at: float) -> dict:
    OFFICIAL_NOTICE_CACHE["fetched_at"] = fetched_at
    OFFICIAL_NOTICE_CACHE["data"] = data
    return data


def load_official_notice_cache_file() -> Optional[tuple[float, dict]]:
    if not OFFICIAL_NOTICE_CACHE_FILE_PATH.exists():
        return None

    try:
        with OFFICIAL_NOTICE_CACHE_FILE_PATH.open("r", encoding="utf-8") as cache_file:
            payload = json.load(cache_file)
    except (OSError, json.JSONDecodeError):
        return None

    fetched_at = float(payload.get("fetched_at") or 0.0)
    data = payload.get("data")
    if not isinstance(data, dict) or not data:
        return None

    return fetched_at, data


def save_official_notice_cache_file(data: dict, fetched_at: float) -> None:
    payload = {"fetched_at": fetched_at, "data": data}
    with OFFICIAL_NOTICE_CACHE_FILE_PATH.open("w", encoding="utf-8") as cache_file:
        json.dump(payload, cache_file, ensure_ascii=False)


def refresh_official_notices_cache() -> dict:
    with OFFICIAL_NOTICE_REFRESH_LOCK:
        official_data = build_official_notice_dataset()
        fetched_at = time.time()
        set_official_notice_cache(official_data, fetched_at)
        save_official_notice_cache_file(official_data, fetched_at)
        return official_data


def refresh_official_notices_cache_in_background() -> None:
    if not OFFICIAL_NOTICE_REFRESH_LOCK.acquire(blocking=False):
        return

    def _refresh() -> None:
        try:
            official_data = build_official_notice_dataset()
            fetched_at = time.time()
            set_official_notice_cache(official_data, fetched_at)
            save_official_notice_cache_file(official_data, fetched_at)
        except Exception as exc:
            print(f"official notice background refresh failed: {exc}")
        finally:
            OFFICIAL_NOTICE_REFRESH_LOCK.release()

    threading.Thread(target=_refresh, daemon=True).start()


def load_official_notices(force_refresh: bool = False) -> dict:
    now = time.time()
    cached_data = OFFICIAL_NOTICE_CACHE.get("data")
    cached_at = float(OFFICIAL_NOTICE_CACHE.get("fetched_at") or 0.0)
    if (
        not force_refresh
        and cached_data
        and now - cached_at < OFFICIAL_NOTICE_CACHE_TTL_SECONDS
    ):
        return cached_data  # type: ignore[return-value]

    if not force_refresh:
        disk_cache = load_official_notice_cache_file()
        if disk_cache:
            disk_cached_at, disk_cached_data = disk_cache
            set_official_notice_cache(disk_cached_data, disk_cached_at)
            if now - disk_cached_at < OFFICIAL_NOTICE_DISK_CACHE_TTL_SECONDS:
                return disk_cached_data

            refresh_official_notices_cache_in_background()
            return disk_cached_data

    return refresh_official_notices_cache()


def load_all_notices_data(force_refresh: bool = False) -> dict:
    try:
        return load_official_notices(force_refresh=force_refresh)
    except Exception as exc:
        print(f"official notices unavailable, falling back to local data: {exc}")
        return load_notices(force_refresh=force_refresh)


def is_visible_notice(notice: dict) -> bool:
    return notice.get("title", "").strip() not in NOTICE_EXCLUDED_TITLES


def get_department_notices(college: str, department: str) -> List[dict]:
    notices = load_all_notices_data()
    department_notices = notices.get(college, {}).get(department, [])
    return [notice for notice in department_notices if is_visible_notice(notice)]


def iter_visible_notices():
    notices = load_all_notices_data()
    for college, departments in notices.items():
        for department, department_notices in departments.items():
            for index, notice in enumerate(department_notices):
                if is_visible_notice(notice):
                    yield college, department, index, notice


def clean_summary_line(line: str) -> str:
    normalized = re.sub(r"\s+", " ", str(line)).strip()
    normalized = normalized.strip("-*•·■□▶▷☞※")
    normalized = normalized.strip(" '\"")
    return normalized


def is_noise_summary_line(line: str) -> bool:
    if len(line) < 8 or len(line) > 180:
        return True

    if not re.search(r"[가-힣A-Za-z0-9]", line):
        return True

    if "안녕하세요" in line or "감사합니다" in line:
        return True

    return any(pattern.search(line) for pattern in SUMMARY_NOISE_PATTERNS)


def extract_location_from_line(line: str) -> Optional[str]:
    if not any(keyword in line for keyword in ("장소", "위치", "온라인", "ZOOM", "Zoom", "Webex", "Teams")):
        return None

    for pattern in LOCATION_PATTERNS:
        match = pattern.search(line)
        if not match:
            continue

        location = clean_summary_line(match.group(1))
        location = re.split(r"\s{2,}|(?:문의|대상|신청|기간|일시)\s*[:：]", location)[0]
        if 3 <= len(location) <= 80:
            return location

    return None


def extract_contact_from_line(line: str) -> Optional[str]:
    if "문의" not in line and "연락처" not in line and "@" not in line:
        return None

    phone_match = re.search(r"([0-9]{2,4}\)?[-)\s]?[0-9]{3,4}-[0-9]{4})", line)
    if phone_match:
        return phone_match.group(1)

    email_match = re.search(
        r"([a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,})",
        line,
    )
    if email_match:
        return email_match.group(1)

    return clean_summary_line(line)[:80]


def summarize_notice_sentences(content: str, limit: int = 3) -> List[str]:
    candidates = []
    seen = set()

    for chunk in SPLIT_SENTENCE_PATTERN.split(content):
        line = clean_summary_line(chunk)
        if not line or line in seen or is_noise_summary_line(line):
            continue
        seen.add(line)
        candidates.append(line)

    if not candidates:
        return []

    frequencies: Dict[str, int] = {}
    for line in candidates:
        for token in WORD_PATTERN.findall(line.lower()):
            if token in SUMMARY_STOPWORDS:
                continue
            frequencies[token] = frequencies.get(token, 0) + 1

    scored_candidates = []
    for index, line in enumerate(candidates):
        tokens = {
            token for token in WORD_PATTERN.findall(line.lower()) if token not in SUMMARY_STOPWORDS
        }
        if not tokens:
            continue

        score = sum(frequencies.get(token, 0) for token in tokens)
        score += sum(2 for keyword in SUMMARY_SENTENCE_KEYWORDS if keyword in line)
        if IMPORTANT_DATE_PATTERN.search(line):
            score += 3
        if ":" in line or " - " in line:
            score += 1
        if len(line) <= 90:
            score += 1

        scored_candidates.append((score, index, line))

    selected = sorted(scored_candidates, key=lambda item: (-item[0], item[1]))[:limit]
    return [line for _, _, line in sorted(selected, key=lambda item: item[1])]


def extract_notice_summary(content: str) -> dict:
    summary = {
        "overview": [],
        "deadline": None,
        "location": None,
        "reward": None,
        "cost": None,
        "contact": None,
        "requirements": [],
        "important_dates": [],
        "key_points": [],
    }
    if not content:
        return summary

    for raw_line in content.splitlines():
        line = clean_summary_line(raw_line)
        if not line or is_noise_summary_line(line):
            continue

        for field in ("deadline", "reward", "cost", "contact"):
            if summary[field]:
                continue
            for pattern in SUMMARY_PATTERNS[field]:
                match = pattern.search(line)
                if match:
                    summary[field] = match.group(1)
                    break

        if not summary["contact"]:
            summary["contact"] = extract_contact_from_line(line)

        if not summary["location"]:
            summary["location"] = extract_location_from_line(line)

        if (
            any(keyword in line for keyword in REQUIREMENT_KEYWORDS)
            and line not in summary["requirements"]
            and len(summary["requirements"]) < 3
        ):
            summary["requirements"].append(line[:120])

        for date_text in IMPORTANT_DATE_PATTERN.findall(line):
            if (
                date_text not in summary["important_dates"]
                and len(summary["important_dates"]) < 3
            ):
                summary["important_dates"].append(date_text)

        if (
            any(keyword in line for keyword in KEY_POINT_KEYWORDS)
            and len(line) < 120
            and line not in summary["key_points"]
            and len(summary["key_points"]) < 3
        ):
            summary["key_points"].append(line)

    summary["overview"] = summarize_notice_sentences(content, limit=3)
    if not summary["key_points"]:
        summary["key_points"] = summary["overview"][:3]

    return summary


def crawl_notice_content(url: str) -> dict:
    try:
        response = requests.get(url, headers=HTTP_HEADERS, timeout=10)
        response.raise_for_status()
        response.encoding = "utf-8"

        soup = BeautifulSoup(response.text, "html.parser")
        for element in soup(
            ["nav", "header", "footer", "aside", "script", "style", "noscript"]
        ):
            element.decompose()

        content = ""
        for selector in CONTENT_SELECTORS:
            content_elem = soup.select_one(selector)
            if not content_elem:
                continue
            content = normalize_content(content_elem.get_text(strip=True, separator="\n"))
            if len(content) > 100:
                break

        if len(content) < 50:
            content = normalize_content(soup.get_text(strip=True, separator="\n"))

        for unwanted in UNWANTED_TEXTS:
            content = content.replace(unwanted, "")

        return {
            "content": content[:1000] if content else "내용을 찾을 수 없습니다.",
            "summary": extract_notice_summary(content),
        }
    except Exception as exc:
        return {
            "content": f"내용을 불러오는 중 오류가 발생했습니다: {exc}",
            "summary": {},
        }


def update_notices_data() -> None:
    print(f"[{datetime.now()}] notice data refresh started")
    try:
        load_all_notices_data(force_refresh=True)
        print(f"[{datetime.now()}] notice data refresh completed")
    except Exception as exc:
        print(f"[{datetime.now()}] notice data refresh failed: {exc}")


def run_scheduler() -> None:
    while True:
        schedule.run_pending()
        time.sleep(60)


def get_current_user(request: Request) -> Optional[str]:
    session_id = request.cookies.get("session_id")
    if session_id and session_id in SESSIONS:
        return SESSIONS[session_id]
    return None


def create_user_in_db(username: str, user_data: dict) -> bool:
    if not db:
        return False
    try:
        db.reference(f"users/{username}").set(user_data)
        return True
    except Exception as exc:
        print(f"create_user_in_db failed: {exc}")
        return False


def get_user_from_db(username: str) -> Optional[dict]:
    if not db:
        return None
    try:
        user_data = db.reference(f"users/{username}").get()
        return user_data if user_data else None
    except Exception as exc:
        print(f"get_user_from_db failed: {exc}")
        return None


def add_bookmark_to_db(username: str, bookmark: dict) -> bool:
    if not db:
        return False
    try:
        bookmark_key = str(int(time.time() * 1000))
        db.reference(f"bookmarks/{username}/{bookmark_key}").set(
            {
                "bookmark_id": bookmark["id"],
                "id": bookmark["id"],
                "title": bookmark["title"],
                "college": bookmark["college"],
                "department": bookmark["department"],
                "date": bookmark["date"],
                "link": bookmark["link"],
                "added_date": bookmark["added_date"],
            }
        )
        return True
    except Exception as exc:
        print(f"add_bookmark_to_db failed: {exc}")
        return False


def get_bookmarks_from_db(username: str) -> List[dict]:
    if not db:
        return []
    try:
        bookmarks_data = db.reference(f"bookmarks/{username}").get()
        if isinstance(bookmarks_data, dict):
            return list(bookmarks_data.values())
        return []
    except Exception as exc:
        print(f"get_bookmarks_from_db failed: {exc}")
        return []


def remove_bookmark_from_db(username: str, bookmark_id: str) -> None:
    if not db:
        return
    try:
        bookmarks_ref = db.reference(f"bookmarks/{username}")
        bookmarks_data = bookmarks_ref.get()
        if not isinstance(bookmarks_data, dict):
            return
        for key, value in bookmarks_data.items():
            if value.get("bookmark_id") == bookmark_id or value.get("id") == bookmark_id:
                bookmarks_ref.child(key).delete()
                return
    except Exception as exc:
        print(f"remove_bookmark_from_db failed: {exc}")


@app.get("/api/colleges")
async def get_colleges():
    return {"success": True, "colleges": list(load_all_notices_data().keys())}


@app.get("/api/departments/{college}")
async def get_departments(college: str):
    departments = load_all_notices_data().get(college)
    if departments is None:
        raise HTTPException(status_code=404, detail="대학을 찾을 수 없습니다.")
    return {
        "success": True,
        "college": college,
        "departments": list(departments.keys()),
    }


@app.get("/api/notices/{college}/{department}")
async def get_notices(college: str, department: str):
    notices = get_department_notices(college, department)
    if not notices and department not in load_all_notices_data().get(college, {}):
        raise HTTPException(status_code=404, detail="학과를 찾을 수 없습니다.")
    return {
        "success": True,
        "college": college,
        "department": department,
        "notices": notices,
    }


@app.get("/api/all-notices")
async def get_all_notices():
    return {"success": True, "data": load_all_notices_data()}


@app.get("/api/notice/{college}/{department}/{notice_id}")
async def get_notice_detail(college: str, department: str, notice_id: int):
    notices = load_all_notices_data().get(college, {}).get(department)
    if notices is None or not 0 <= notice_id < len(notices):
        raise HTTPException(status_code=404, detail="공지사항을 찾을 수 없습니다.")
    return {
        "success": True,
        "college": college,
        "department": department,
        "notice_id": notice_id,
        "notice": notices[notice_id],
    }


@app.post("/api/notice-content")
async def get_notice_content(data: NoticeContent):
    if not data.url and not data.content_html and not data.content_text:
        raise HTTPException(status_code=400, detail="URL이 필요합니다.")

    if data.content_html:
        content = normalize_html_content(data.content_html)
        result = {
            "content": content[:1000] if content else "",
            "summary": extract_notice_summary(content),
        }
    elif data.content_text:
        content = normalize_content(data.content_text)
        result = {
            "content": content[:1000] if content else "",
            "summary": extract_notice_summary(content),
        }
    else:
        result = crawl_notice_content(data.url)

    return {
        "success": True,
        "content": result.get("content", ""),
        "summary": result.get("summary", {}),
    }


@app.get("/api/search")
async def search_notices(q: str = ""):
    normalized_query = q.strip().lower()
    if not normalized_query:
        raise HTTPException(status_code=400, detail="검색어를 입력해주세요.")

    results = []
    for college, department, index, notice in iter_visible_notices():
        title = notice.get("title", "")
        if normalized_query in title.lower():
            results.append(
                {
                    **notice,
                    "college": college,
                    "department": department,
                    "notice_id": index,
                }
            )

    return {
        "success": True,
        "query": q,
        "count": len(results),
        "results": results,
    }


@app.post("/api/register")
async def register(user_data: UserRegister):
    if db:
        existing_user = get_user_from_db(user_data.username)
        if existing_user:
            raise HTTPException(status_code=400, detail="이미 사용 중인 아이디입니다.")
    elif user_data.username in USERS:
        raise HTTPException(status_code=400, detail="이미 사용 중인 아이디입니다.")

    today = datetime.utcnow().strftime("%Y-%m-%d")
    user_profile = {
        "username": user_data.username,
        "password": user_data.password,
        "name": user_data.name,
        "email": user_data.email,
        "department": user_data.department,
        "student_id": user_data.student_id or "",
        "join_date": today,
    }

    if db:
        create_user_in_db(user_data.username, user_profile)

    USERS[user_data.username] = user_data.password
    USER_PROFILES[user_data.username] = {
        "name": user_data.name,
        "email": user_data.email,
        "department": user_data.department,
        "student_id": user_data.student_id or "",
        "join_date": today,
    }
    return {"success": True, "message": "회원가입이 완료되었습니다."}


@app.post("/api/login")
async def login(user_data: UserLogin):
    user_from_db = get_user_from_db(user_data.username) if db else None
    if user_from_db and user_from_db.get("password") == user_data.password:
        return create_session_response(user_data.username)

    if USERS.get(user_data.username) == user_data.password:
        return create_session_response(user_data.username)

    raise HTTPException(status_code=401, detail="아이디 또는 비밀번호가 올바르지 않습니다.")


@app.post("/api/logout")
async def logout(request: Request):
    session_id = request.cookies.get("session_id")
    if session_id and session_id in SESSIONS:
        del SESSIONS[session_id]
    response = JSONResponse({"success": True, "message": "로그아웃 되었습니다."})
    response.delete_cookie("session_id")
    return response


@app.get("/api/user")
async def get_user(request: Request):
    current_user = get_current_user(request)
    if current_user:
        return {"success": True, "user": current_user, "logged_in": True}
    return {"success": True, "logged_in": False}


@app.get("/api/profile")
async def get_profile(request: Request):
    current_user = get_current_user(request)
    if not current_user:
        raise HTTPException(status_code=401, detail="로그인이 필요합니다.")
    return {
        "success": True,
        "profile": {"username": current_user, **USER_PROFILES.get(current_user, {})},
    }


@app.get("/api/bookmarks")
async def get_bookmarks(request: Request):
    current_user = get_current_user(request)
    if not current_user:
        raise HTTPException(status_code=401, detail="로그인이 필요합니다.")

    bookmarks = get_bookmarks_from_db(current_user) if db else []
    if not bookmarks:
        bookmarks = USER_BOOKMARKS.get(current_user, [])
    return {"success": True, "bookmarks": bookmarks}


@app.post("/api/bookmarks")
async def toggle_bookmark(bookmark_data: BookmarkData, request: Request):
    current_user = get_current_user(request)
    if not current_user:
        raise HTTPException(status_code=401, detail="로그인이 필요합니다.")

    bookmarks = (
        get_bookmarks_from_db(current_user)
        if db
        else USER_BOOKMARKS.get(current_user, [])
    )
    existing_bookmark = next(
        (
            bookmark
            for bookmark in bookmarks
            if bookmark.get("bookmark_id") == bookmark_data.id
            or bookmark.get("id") == bookmark_data.id
        ),
        None,
    )

    if existing_bookmark:
        if db:
            remove_bookmark_from_db(current_user, bookmark_data.id)
        USER_BOOKMARKS[current_user] = [
            bookmark
            for bookmark in USER_BOOKMARKS.get(current_user, [])
            if bookmark.get("id") != bookmark_data.id
        ]
        return {
            "success": True,
            "action": "removed",
            "message": "즐겨찾기에서 제거되었습니다.",
        }

    today = datetime.utcnow().strftime("%Y-%m-%d")
    bookmark = {
        "id": bookmark_data.id,
        "title": bookmark_data.title,
        "college": bookmark_data.college,
        "department": bookmark_data.department,
        "date": bookmark_data.date,
        "link": bookmark_data.link,
        "added_date": today,
    }
    if db:
        add_bookmark_to_db(current_user, bookmark)
    USER_BOOKMARKS.setdefault(current_user, []).append(bookmark)
    return {
        "success": True,
        "action": "added",
        "message": "즐겨찾기에 추가되었습니다.",
    }


@app.delete("/api/bookmarks/{bookmark_id}")
async def remove_bookmark(bookmark_id: str, request: Request):
    current_user = get_current_user(request)
    if not current_user:
        raise HTTPException(status_code=401, detail="로그인이 필요합니다.")

    if db:
        remove_bookmark_from_db(current_user, bookmark_id)
    USER_BOOKMARKS[current_user] = [
        bookmark
        for bookmark in USER_BOOKMARKS.get(current_user, [])
        if bookmark.get("id") != bookmark_id
    ]
    return {"success": True, "message": "즐겨찾기에서 제거되었습니다."}


if __name__ == "__main__":
    schedule.every().day.at("00:00").do(update_notices_data)
    scheduler_thread = threading.Thread(target=run_scheduler, daemon=True)
    scheduler_thread.start()
    print("Daily notice refresh scheduled for 00:00")

    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=8001)
