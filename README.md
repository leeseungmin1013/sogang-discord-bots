# Sogang Discord Bots

서강대 서버 운영을 위한 Discord 봇 모음입니다.

## Projects

- `restaurant-bot/`: 서강대 주변 맛집 추천, 맛집 제보/승인, 관리자 관리 패널, Supabase + Gemini 기반 상황 추천
- `study-bot/`: 비공개 스터디 채널/역할 생성, 모집글 참가 버튼, 스터디 목록/수정/마감/종료 관리

각 봇의 자세한 실행 및 배포 방법은 하위 폴더의 `README.md`를 확인하세요.

## Secrets

실제 `.env`, GCP 로컬 설정, Python 가상환경, SQLite DB, 캐시 파일은 저장소에 올리지 않습니다. 필요한 환경변수는 각 봇의 `.env.example`을 기준으로 설정합니다.
