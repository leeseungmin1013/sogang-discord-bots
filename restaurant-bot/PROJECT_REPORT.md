# 프로젝트 분석 보고서

대상 경로: `C:\Users\mega_\Documents\Codex\2026-05-03\gcp-codex-ssh-google-cloud-cli`

## 1. 요약

이 프로젝트는 이름상으로는 `gcp-codex-ssh-google-cloud-cli`이지만, 실제 핵심은 **서강대 주변 맛집 추천 Discord 봇**이다. 로컬에서는 Google Cloud CLI와 SSH 보조 스크립트를 통해 GCP VM에 접근하고, VM에서는 Python 기반 Discord 봇을 systemd 서비스로 상시 실행한다.

봇의 주요 기능은 다음과 같다.

- Discord 명령어 기반 맛집 랜덤 추천
- 지역별 맛집 목록 조회
- 맛집 상세 정보 Embed 출력
- 사용자 맛집 제보 접수
- 관리자 승인/거절 워크플로
- 관리자용 맛집 추가/수정/삭제/숨김 패널
- 선택적으로 Supabase pgvector + Gemini API를 이용한 상황 맞춤 RAG 추천

기본 데이터 저장소는 `restaurants.json`이며, Supabase/Gemini 환경변수가 설정된 경우에만 AI 추천 기능이 활성화된다.

## 2. 전체 디렉터리 구조

```text
프로젝트 루트
├─ bot.py                         # Discord 봇 본체
├─ rag_service.py                 # Supabase + Gemini RAG 추천 계층
├─ restaurants.json               # 로컬 맛집 데이터 저장소
├─ supabase_schema.sql            # Supabase 테이블 및 vector 검색 함수
├─ discord-sogang-bot.service     # VM systemd 서비스 정의
├─ deploy-remote.sh               # VM 배포 스크립트
├─ verify-remote.sh               # VM 데이터 검증 스크립트
├─ bot-ssh.ps1                    # 고정된 Discord 봇 VM SSH 스크립트
├─ gcp-login.ps1                  # GCP 로그인 보조 스크립트
├─ gcp-set-project.ps1            # GCP 프로젝트/zone 설정 스크립트
├─ gcp-ssh.ps1                    # 범용 GCP SSH 스크립트
├─ .env.example                   # 환경변수 예시
├─ requirements.txt               # Python 의존성
├─ scripts/                       # 마이그레이션/검증/Discord API 유틸
└─ .gcloud/                       # 로컬 Cloud SDK 설정, Git 제외 대상
```

## 3. 핵심 구성 요소

### 3.1 `bot.py`

`bot.py`는 Discord 봇의 메인 엔트리포인트다.

주요 역할:

- Discord 봇 생성 및 명령어 등록
- `restaurants.json` 읽기/쓰기
- 맛집 제보 파싱 및 검증
- Discord Embed 생성
- Discord Button, Select, Modal UI 처리
- 관리자 권한 확인
- 제보 승인/거절
- 맛집 추가/수정/삭제/숨김
- RAG 추천 명령을 `rag_service.py`로 위임

주요 상수:

```python
TOKEN_ENV_NAME = "DISCORD_TOKEN"
ADMIN_IDS_ENV_NAME = "ADMIN_USER_IDS"
ADMIN_CHANNEL_ID_ENV_NAME = "ADMIN_CHANNEL_ID"
DATA_FILE = Path(__file__).with_name("restaurants.json")
BACKUP_DIR = Path(__file__).with_name("backups")
```

봇은 `!` prefix를 사용한다.

```python
bot = commands.Bot(command_prefix="!", intents=intents)
```

### 3.2 `rag_service.py`

`rag_service.py`는 AI 추천 기능을 담당한다. 이 파일은 외부 패키지 없이 Python 표준 라이브러리 `urllib`로 Supabase REST API와 Gemini API를 직접 호출한다.

필요 환경변수:

```text
SUPABASE_URL
SUPABASE_SERVICE_ROLE_KEY
GEMINI_API_KEY
GEMINI_GENERATION_MODEL
GEMINI_EMBEDDING_MODEL
GEMINI_EMBEDDING_DIMENSIONS
```

기본 모델:

```python
DEFAULT_GENERATION_MODEL = "gemini-2.5-flash"
DEFAULT_EMBEDDING_MODEL = "gemini-embedding-001"
DEFAULT_EMBEDDING_DIMENSIONS = 768
```

주요 흐름:

1. 사용자 질문을 Gemini embedding으로 변환
2. Supabase RPC `match_restaurants` 호출
3. pgvector 유사도 기준으로 맛집 후보 검색
4. 검색된 맛집 정보만 Gemini generation prompt에 넣어 답변 생성
5. 추천 결과를 15분간 인메모리 캐시
6. 추천 로그를 Supabase `recommendation_logs` 테이블에 저장 시도

### 3.3 `restaurants.json`

로컬 기본 데이터 저장소다. 현재 데이터 기준으로 총 7개 맛집이 있으며 모두 `approved` 상태다.

현재 분포:

```text
지역:
- 정문 2개
- 후문 2개
- 신촌 2개
- 학식 1개

분류:
- 한식 3개
- 일식 2개
- 중식 1개
- 학식 1개
```

각 맛집은 대략 다음 구조를 가진다.

```json
{
  "id": "front-sura-001",
  "name": "수라",
  "area": "정문",
  "category": "한식",
  "signature_menu": "제육볶음",
  "description": "...",
  "image_url": "",
  "map": {
    "provider": "",
    "url": ""
  },
  "submitted_by": null,
  "status": "approved",
  "created_at": "2026-05-04T00:00:00+09:00",
  "updated_at": "2026-05-04T00:00:00+09:00"
}
```

### 3.4 `supabase_schema.sql`

Supabase에서 한 번 실행해야 하는 SQL이다.

생성 대상:

- `vector` extension
- `pgcrypto` extension
- `restaurants` table
- `recommendation_logs` table
- `match_restaurants` RPC 함수

`restaurants` 테이블은 `embedding vector(768)` 컬럼을 갖고, HNSW index를 사용한다.

```sql
create index if not exists restaurants_embedding_hnsw_idx
  on restaurants using hnsw (embedding vector_cosine_ops);
```

`match_restaurants` 함수는 특정 Discord 서버의 승인된 맛집만 대상으로 cosine distance 기반 유사도를 계산한다.

## 4. Discord 명령어

| 명령어 | 설명 |
|---|---|
| `!점메추 [지역]` | 승인된 맛집 중 랜덤 추천 |
| `!맛집 [지역]` | 승인된 맛집 목록 조회 |
| `!맛집상세 맛집ID` | 특정 맛집 상세 정보 Embed 출력 |
| `!맛집제보` | 버튼/Modal 기반 제보 UI 출력 |
| `!맛집제보 이름 \| 위치 \| 지도링크` | 텍스트 기반 간단 제보 |
| `!맛집제보 이름 \| 위치 \| 분류 \| 대표메뉴 \| 지도링크 \| 이미지URL \| 설명` | 텍스트 기반 상세 제보 |
| `!제보목록` | 관리자용 pending 제보 목록 |
| `!제보승인 맛집ID` | 관리자용 제보 승인 |
| `!제보거절 맛집ID` | 관리자용 제보 거절 |
| `!추천 상황설명` | Supabase + Gemini 기반 상황 맞춤 추천 |
| `!ai추천 상황설명` | `!추천` alias |
| `!상황추천 상황설명` | `!추천` alias |
| `!맛집관리` | 관리자용 맛집 관리 패널 |
| `!서버ID` | 관리자용 Discord guild ID 확인 |
| `!도움말` | 명령어 도움말 |

## 5. 데이터 상태 모델

맛집 데이터는 `status` 필드로 상태를 관리한다.

```text
pending   사용자 제보 후 관리자 승인 대기
approved  추천/목록에 노출되는 정상 맛집
rejected  제보 거절
hidden    데이터는 유지하지만 추천/목록에서 숨김
archived  삭제 대신 보관 처리
```

일반 추천과 목록 조회에서는 `approved`만 사용한다.

관리자 패널에서는 `archived`, `rejected`를 제외한 항목을 관리 대상으로 보여준다.

## 6. 주요 기능 흐름

### 6.1 랜덤 추천

흐름:

```text
Discord 사용자
→ !점메추 [지역]
→ restaurants.json 로드
→ approved만 필터링
→ 지역 인자가 있으면 area 일치 필터
→ random.choice
→ Discord Embed 전송
```

관련 코드:

- `bot.py`: `recommend_lunch`
- `bot.py`: `restaurant_embed`

### 6.2 맛집 목록

흐름:

```text
Discord 사용자
→ !맛집 [지역]
→ restaurants.json 로드
→ approved 필터링
→ 최대 20개 텍스트 목록 전송
```

관련 코드:

- `bot.py`: `list_restaurants`

### 6.3 맛집 제보

제보 방식은 두 가지다.

1. 텍스트 명령어
2. Discord 버튼 + Modal

텍스트 제보 형식:

```text
!맛집제보 이름 | 위치 | 지도링크
!맛집제보 이름 | 위치 | 분류 | 대표메뉴 | 지도링크 | 이미지URL | 설명
```

검증:

- 이름과 위치 필수
- 지도 링크는 네이버/카카오/구글 지도만 허용
- 이미지 URL은 jpg/jpeg/png/webp/gif 또는 Discord CDN 첨부만 허용

제보 후 상태:

```text
pending
```

관련 코드:

- `bot.py`: `parse_report`
- `bot.py`: `build_report`
- `bot.py`: `add_pending_report`
- `bot.py`: `ReportStartView`
- `bot.py`: `RestaurantReportModal`

### 6.4 관리자 승인/거절

관리자 판정 조건:

- `.env`의 `ADMIN_USER_IDS`에 포함된 사용자
- 또는 Discord `Manage Server` 권한 보유자

승인 시:

```text
pending → approved
```

거절 시:

```text
pending → rejected
```

Supabase/Gemini가 설정되어 있으면 승인/거절/수정/숨김 시 Supabase에도 upsert한다.

관련 코드:

- `bot.py`: `is_admin`
- `bot.py`: `is_admin_interaction`
- `bot.py`: `ApprovalView`
- `bot.py`: `set_report_status`
- `bot.py`: `maybe_sync_restaurant_to_supabase`

### 6.5 관리자 맛집 관리 패널

`!맛집관리` 명령은 Discord UI 패널을 출력한다.

버튼:

- 맛집 추가
- 맛집 수정
- 맛집 삭제
- 활성/비활성
- 승인 대기

삭제는 실제 제거가 아니라 `archived` 상태로 변경한다.

관련 코드:

- `bot.py`: `RestaurantManageView`
- `bot.py`: `RestaurantSelect`
- `bot.py`: `RestaurantFormModal`
- `bot.py`: `ArchiveConfirmView`

### 6.6 AI 상황 추천

`!추천`은 일반 키워드 검색이 아니라 RAG 방식이다.

흐름:

```text
Discord 사용자 질문
→ Gemini embedding 생성
→ Supabase match_restaurants RPC 호출
→ pgvector cosine similarity 검색
→ 검색된 맛집만 Gemini prompt context로 전달
→ 자연어 추천 답변 생성
→ Discord Embed 전송
→ recommendation_logs 저장
```

관련 코드:

- `bot.py`: `ai_recommend`
- `rag_service.py`: `recommend_with_rag`
- `rag_service.py`: `search_restaurants`
- `rag_service.py`: `embed_text`
- `rag_service.py`: `generate_answer`
- `rag_service.py`: `log_recommendation`

## 7. 배포 및 운영

### 7.1 GCP SSH

`bot-ssh.ps1`은 특정 VM에 바로 접속하도록 고정되어 있다.

```text
Project: my-discord-bot-495213
Zone: us-west1-b
Instance: instance-20260503-133643
```

`gcp-ssh.ps1`은 범용 SSH 스크립트이며, instance/project/zone을 인자로 받는다.

### 7.2 VM 앱 경로

```text
/home/seungminlee1013/discord-sogang-bot
```

### 7.3 systemd 서비스

서비스 파일: `discord-sogang-bot.service`

핵심 설정:

```ini
WorkingDirectory=/home/seungminlee1013/discord-sogang-bot
EnvironmentFile=/home/seungminlee1013/discord-sogang-bot/.env
ExecStart=/usr/bin/python3 /home/seungminlee1013/discord-sogang-bot/bot.py
Restart=always
RestartSec=5
```

### 7.4 배포 스크립트

`deploy-remote.sh`는 `/tmp`에 업로드된 파일들을 VM 앱 디렉터리로 설치한다.

설치 대상:

- `/tmp/bot.py`
- `/tmp/rag_service.py`
- `/tmp/requirements.txt`
- `/tmp/discord-sogang-bot.service`
- 선택적으로 `/tmp/bot.env`
- 최초 설치 시 `/tmp/restaurants.json`

배포 후:

```text
systemctl daemon-reload
systemctl enable discord-sogang-bot.service
systemctl restart discord-sogang-bot.service
systemctl status discord-sogang-bot.service
```

## 8. 환경변수

필수:

```text
DISCORD_TOKEN
```

관리자/알림:

```text
ADMIN_USER_IDS
ADMIN_CHANNEL_ID
```

RAG 추천:

```text
SUPABASE_URL
SUPABASE_SERVICE_ROLE_KEY
GEMINI_API_KEY
GEMINI_GENERATION_MODEL
GEMINI_EMBEDDING_MODEL
GEMINI_EMBEDDING_DIMENSIONS
```

선택적 DB 직접 접근:

```text
DATABASE_URL
```

## 9. 보조 스크립트

### 9.1 `scripts/migrate_json_to_supabase.py`

루트의 `restaurants.json`을 읽어서 Supabase에 upsert한다.

필요:

```text
MIGRATION_GUILD_ID
SUPABASE_URL
SUPABASE_SERVICE_ROLE_KEY
GEMINI_API_KEY
```

### 9.2 `scripts/migrate_json_to_supabase_for_guild.py`

guild ID를 인자로 받는 마이그레이션 스크립트다.

주의: 현재 이 스크립트는 `Path(__file__).resolve().parent / "restaurants.json"`을 읽는다. 즉 `scripts/restaurants.json`을 찾는다. 실제 데이터 파일은 루트 `restaurants.json`이므로 실행 시 파일을 못 찾을 가능성이 높다. `migrate_json_to_supabase.py`처럼 `parents[1] / "restaurants.json"`을 읽도록 수정하는 것이 좋다.

### 9.3 `scripts/verify_rag_query.py`

특정 guild ID와 질의를 받아 RAG 검색 결과와 생성 답변을 터미널에서 검증한다.

### 9.4 `scripts/get_discord_guilds.py`

Discord Bot token으로 봇이 들어가 있는 guild 목록을 조회한다.

### 9.5 `scripts/get_guild_from_admin_channel.py`

`ADMIN_CHANNEL_ID`에 해당하는 채널의 guild ID를 Discord API로 조회한다.

### 9.6 `scripts/check_supabase_setup.py`

Supabase REST API로 `restaurants`, `recommendation_logs` 테이블 접근 가능 여부를 확인한다.

## 10. 검증 결과

다음 명령으로 문법 검증을 수행했다.

```powershell
python -m py_compile bot.py rag_service.py
```

결과: 통과.

PowerShell 출력에서는 한글이 깨져 보였지만, Python으로 UTF-8 읽기 및 AST 파싱을 해보면 실제 파일의 명령어와 메시지는 정상 한글이다.

확인된 명령어명:

```text
점메추
맛집
맛집상세
맛집제보
제보목록
제보승인
제보거절
추천
맛집관리
서버ID
도움말
```

## 11. 장점

- Discord 명령어와 UI 컴포넌트를 모두 사용해 UX가 좋다.
- 제보 → 승인 → 추천 반영 흐름이 명확하다.
- `restaurants.json` 저장 전 자동 백업을 수행한다.
- Supabase/Gemini 설정이 없어도 기본 JSON 기능은 동작한다.
- RAG 추천 기능이 별도 모듈로 분리되어 있다.
- systemd 기반 운영 구조가 단순하고 안정적이다.
- 관리자 전용 UI가 있어 Discord 안에서 대부분의 관리가 가능하다.

## 12. 주의점 및 개선 제안

### 12.1 마이그레이션 스크립트 경로 버그

`scripts/migrate_json_to_supabase_for_guild.py`는 현재 `scripts/restaurants.json`을 읽도록 되어 있다. 실제 파일은 루트에 있으므로 아래처럼 수정하는 것이 좋다.

```python
data_file = Path(__file__).resolve().parents[1] / "restaurants.json"
```

### 12.2 단일 JSON 파일 저장소의 한계

현재 봇 내부 동시성은 `asyncio.Lock`으로 보호하지만, 외부 프로세스나 수동 편집이 동시에 발생하면 충돌할 수 있다. 운영 규모가 커지면 Supabase를 주 저장소로 전환하는 편이 좋다.

### 12.3 관리자 권한 범위 확인 필요

관리자는 `.env`의 `ADMIN_USER_IDS`뿐 아니라 Discord `manage_guild` 권한으로도 인정된다. 서버 운영 정책상 이 범위가 적절한지 확인해야 한다.

### 12.4 Supabase 동기화 방향

현재는 JSON 변경 후 Supabase에 upsert하는 구조다. Supabase가 설정된 상태에서도 JSON이 원본에 가깝다. 장기적으로는 Supabase를 primary store로 삼고 JSON은 백업/초기 seed로 격하하는 구조가 더 명확하다.

### 12.5 RAG 캐시

RAG 추천 캐시는 프로세스 메모리 `_cache`에 저장되며 15분 TTL이다. 단일 프로세스에서는 충분하지만, 다중 인스턴스나 재시작 후에는 공유되지 않는다.

## 13. 결론

이 프로젝트는 **GCP VM에서 운영되는 서강대 맛집 추천 Discord 봇**이다. 기본 기능은 로컬 JSON 기반 추천/조회/제보/관리 시스템이고, 확장 기능으로 Supabase pgvector와 Gemini API를 활용한 상황 맞춤 AI 추천을 제공한다.

현재 구조는 작은 Discord 서버용 봇으로는 충분히 실용적이다. 가장 먼저 손볼 부분은 `scripts/migrate_json_to_supabase_for_guild.py`의 `restaurants.json` 경로 문제이며, 그 다음 단계로는 Supabase를 주 저장소로 전환할지 여부를 결정하는 것이 좋다.
