# Discord Study Bot

Discord 서버 멤버가 스터디를 만들고, 모집글의 버튼으로 자유롭게 참가할 수 있게 해주는 별도 Discord 봇입니다.

## 주요 기능

- `/스터디생성`: 비공개 스터디 역할과 채널 생성, 모집글 게시
- 모집글 `참가하기` 버튼: 참가자에게 비공개 채널 접근 역할 부여
- `/스터디목록`: 서버 내 스터디 목록 조회
- `/스터디정보`: 스터디 상세 정보와 참여 멤버 조회
- `/스터디수정`: 방장 또는 관리자가 스터디 이름, 설명, 정원 수정
- `/스터디초대재생성` 또는 `/스터디초대`: 기존 스터디의 모집글을 다시 생성
- `/스터디마감`: 모집 마감, 기존 채널은 유지
- `/스터디종료`: 채널과 역할 정리
- `/스터디탈퇴`: 참가자 역할 제거 및 DB에서 탈퇴 처리
- `/스터디동기화`: slash command 재동기화

## Discord Bot 권한

새 Discord Application/Bot을 만들고 기존 미식봇과 다른 Bot Token을 사용하세요.

OAuth2 scopes:

```text
bot
applications.commands
```

Bot permissions:

```text
View Channels
Send Messages
Embed Links
Read Message History
Manage Channels
Manage Roles
Use Slash Commands
```

Developer Portal의 Bot 설정:

```text
Server Members Intent: ON
Message Content Intent: slash command만 쓰면 필수 아님
```

서버 설정에서 봇 역할을 `study-*` 역할보다 위에 두어야 역할 부여/삭제가 정상 동작합니다.

## 로컬 실행

```powershell
python -m venv .venv
.\.venv\Scripts\pip install -r requirements.txt
Copy-Item .env.example .env
# .env에 DISCORD_TOKEN 입력
.\.venv\Scripts\python bot.py
```

## VM 배포 구조

권장 VM 경로:

```text
/home/seungminlee1013/discord-study-bot
```

systemd 서비스:

```text
discord-study-bot.service
```

배포 스크립트는 VM 안에 `/home/seungminlee1013/discord-study-bot/.venv`를 만들고, systemd도 이 가상환경의 Python으로 봇을 실행합니다.

기존 미식봇과 분리됩니다.

```text
/home/seungminlee1013/discord-sogang-bot     # 기존 미식봇
/home/seungminlee1013/discord-study-bot      # 새 스터디봇
```

## DB

SQLite 파일:

```text
study.sqlite3
```

테이블:

```text
studies
members
```

상태:

```text
open     모집 중
closed   모집 마감
ended    종료됨
```

## 운영 명령

```bash
sudo systemctl status discord-study-bot.service
sudo journalctl -u discord-study-bot.service -f
sudo systemctl restart discord-study-bot.service
```
