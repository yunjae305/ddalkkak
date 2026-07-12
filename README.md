# 딸깍 (DDalKKak)

건국대학교 글로컬캠퍼스의 학과별 공지사항을 한곳에서 조회하고 검색할 수 있도록 만든 팀 프로젝트입니다.

여러 학과 홈페이지에 흩어진 공지 데이터를 수집해 JSON 형태로 관리하고, FastAPI 기반 API를 통해 학부·학과별 조회와 통합 검색 기능을 제공합니다.

> 현재 저장소는 학습 및 시연 목적의 프로토타입입니다. 일부 기능과 배포 구성은 운영 환경 수준으로 완성되지 않았습니다.

## 주요 기능

- 6개 학부, 31개 학과 공지사항 통합 관리
- 학부별 학과 목록 조회
- 학과별 공지사항 조회
- 전체 공지사항 조회
- 제목 기반 키워드 검색
- 공지사항 상세 내용 수집 및 핵심 정보 추출
- 회원가입, 로그인, 즐겨찾기 기능
- Firebase Realtime Database 연동 시도
- 모바일과 데스크톱을 고려한 반응형 화면

## 서비스 구조

```mermaid
flowchart LR
    A[학과 홈페이지] --> B[공지사항 크롤러]
    B --> C[공지 JSON 데이터]
    C --> D[FastAPI Backend]
    D --> E[Frontend]
    D --> F[Firebase Realtime Database]
    E --> G[공지 조회·검색·즐겨찾기]
```

## 기술 스택

| 구분 | 기술 |
|---|---|
| Backend | Python, FastAPI, Uvicorn |
| Crawling | Requests, BeautifulSoup4 |
| Data | JSON, Firebase Realtime Database |
| Frontend | HTML, CSS, JavaScript |
| Deployment | Docker, Docker Compose, Nginx, AWS EC2 구성 시도 |

## 수집 대상

- 디자인대학: 6개 학과
- 과학기술대학: 5개 학과
- 의과대학: 2개 학과
- 의료생명대학: 7개 학과
- 인문사회융합대학: 10개 학과
- KU자유전공학부: 1개 학부

총 6개 학부, 31개 학과의 공지 데이터를 대상으로 구성했습니다.

## API

### 공지사항

| Method | Endpoint | 설명 |
|---|---|---|
| GET | `/api/colleges` | 전체 학부 목록 조회 |
| GET | `/api/departments/{college}` | 특정 학부의 학과 목록 조회 |
| GET | `/api/notices/{college}/{department}` | 특정 학과 공지사항 조회 |
| GET | `/api/all-notices` | 전체 공지사항 조회 |
| GET | `/api/notice/{college}/{department}/{notice_id}` | 공지사항 상세 조회 |
| POST | `/api/notice-content` | 원문 URL에서 상세 내용 수집 |
| GET | `/api/search?q=검색어` | 공지사항 제목 검색 |

### 사용자와 즐겨찾기

| Method | Endpoint | 설명 |
|---|---|---|
| POST | `/api/register` | 회원가입 |
| POST | `/api/login` | 로그인 |
| POST | `/api/logout` | 로그아웃 |
| GET | `/api/user` | 로그인 상태 조회 |
| GET | `/api/profile` | 사용자 프로필 조회 |
| GET | `/api/bookmarks` | 즐겨찾기 목록 조회 |
| POST | `/api/bookmarks` | 즐겨찾기 추가 또는 제거 |
| DELETE | `/api/bookmarks/{bookmark_id}` | 즐겨찾기 삭제 |

## 프로젝트 구조

```text
DDalKKak/
├── backend/
│   ├── app.py                 # FastAPI 서버와 API
│   ├── firebase_config.py     # Firebase 연결 설정
│   └── requirements.txt
├── frontend/
│   └── index.html             # 웹 인터페이스
├── kku_glocal_crawler.py      # 학과별 공지 수집
├── kku_glocal_all_notices.json
├── docker-compose.yml
├── deploy.sh
├── deploy-aws.sh
├── setup-ssl.sh
└── README.md
```

## 로컬 실행

### 1. 백엔드 실행

```bash
python -m venv .venv

# Windows
.venv\Scripts\activate

# macOS / Linux
source .venv/bin/activate

pip install -r backend/requirements.txt
uvicorn backend.app:app --reload --port 8001
```

백엔드 기본 주소는 `http://localhost:8001`입니다.

FastAPI 문서는 다음 주소에서 확인할 수 있습니다.

```text
http://localhost:8001/docs
```

### 2. 프론트엔드 실행

`frontend/index.html`을 브라우저에서 열거나 정적 파일 서버를 사용합니다.

```bash
python -m http.server 5500 --directory frontend
```

## Docker 실행

```bash
./deploy.sh
```

서비스 상태와 로그는 다음 명령으로 확인할 수 있습니다.

```bash
docker-compose ps
docker-compose logs -f
```

## 데이터 처리 방식

공지 데이터는 `kku_glocal_all_notices.json`에서 불러옵니다.

검색 API는 학부와 학과를 순회하며 제목에 검색어가 포함된 공지를 반환합니다. 공지 상세 조회 시에는 원문 페이지에서 본문 후보 선택자를 순서대로 탐색하고, 마감일·장소·비용·연락처와 같은 정보를 정규표현식으로 추출합니다.

## 현재 한계와 개선 방향

- 공지 데이터가 JSON 파일 중심이어서 데이터가 증가하면 조회 비용이 커질 수 있습니다.
- 공지사항 ID가 배열 인덱스에 의존하는 부분은 고유 게시물 ID 또는 URL 기반 키로 개선할 필요가 있습니다.
- 인증과 세션 기능은 시연용 구현으로, 운영 환경에서는 비밀번호 해시와 안전한 세션 관리가 필요합니다.
- 임의 URL 수집 기능은 허용 도메인 검증 등 SSRF 방어가 필요합니다.
- 실제 서비스 운영 전 CORS, 쿠키 보안 옵션, 입력값 검증을 강화해야 합니다.

## 프로젝트에서 다룬 내용

- 서로 다른 학과 홈페이지의 공지 데이터 통합
- JSON 기반 데이터 구조 설계
- FastAPI를 활용한 조회·검색 API 구성
- 공지 원문 파싱과 핵심 정보 추출
- Firebase 연동과 사용자 기능 구현 시도
- Docker, Nginx, AWS EC2 기반 배포 구조 학습
