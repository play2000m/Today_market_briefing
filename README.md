# 📱 오늘의 증시 브리핑 — 플레이스토어 무료 출시 패키지

미국증시·국내증시·경제지표를 한 화면에서 보는 작은 웹앱과, 그것을 **구글 플레이스토어 안드로이드 앱(.aab)** 으로 출시하고 **Google AdMob 배너 광고**로 수익화하기 위한 안내서입니다. 서버·클라우드 비용은 0원이고, 시세는 하루 3번 자동으로 갱신됩니다.

> 이 저장소: `https://github.com/play2000m/Today_market_briefing`
> 웹 주소(GitHub Pages): `https://play2000m.github.io/Today_market_briefing/`
> 개인정보처리방침: `https://play2000m.github.io/Today_market_briefing/privacy.html`
> (다른 아이디·다른 저장소 이름으로 만들었다면 위 주소와 `web/index.html`의 `REMOTE_DATA_URL`을 그에 맞게 바꿔 주세요.)

---

## 전체 그림 (30초 요약)

```
[GitHub Actions]  하루 3번 자동 실행 (무료)
      │  scripts/fetch_market.py → 네이버 증권 공개 API에서 시세·지표 수집
      ▼
[web/data/market.json]  ← 시세 데이터 파일 (자동 커밋)
      │
      ▼
[GitHub Pages]  https://play2000m.github.io/Today_market_briefing/  (무료 웹 호스팅)
      │  web/index.html 이 market.json 을 읽어서 화면에 그림
      ▼
[안드로이드 앱 (Capacitor)]  앱에 담긴 페이지가 위 GitHub Pages의 최신 데이터를 읽음
      └─ 하단 Google AdMob 배너 광고 → 수익
```

| 항목 | 비용 |
|---|---|
| GitHub 저장소 (Public) | 0원 |
| GitHub Actions (자동 갱신) | 0원 (무료 한도 안에서 충분) |
| GitHub Pages (웹 호스팅) | 0원 |
| Google AdMob | 0원 |
| Google Play 콘솔 가입 | **$25 1회** (평생) |

### 폴더 구조

```
playstore-market-hub/
├─ .github/workflows/update-market.yml   자동 갱신 + GitHub Pages 배포
├─ scripts/
│  ├─ fetch_market.py                    시세·지표 수집 스크립트 (파이썬 표준 라이브러리만 사용)
│  ├─ events.json                        경제지표·실적 일정 목록 (여기만 고치면 D-day·지난 기록 자동 계산)
│  └─ us_earnings.json                   미국 주요 기업 실적 일정·최근 발표 결과
├─ web/
│  ├─ index.html                         앱 화면 (미국증시 · 국내증시 · 경제지표 3개 탭)
│  ├─ privacy.html                       개인정보처리방침 (플레이 콘솔 제출용)
│  └─ data/market.json                   화면에 보여 줄 데이터 (자동 갱신)
├─ README.md                             이 문서
└─ .gitignore
```

### 자동 갱신 시간 (한국시간 KST)

| 시각 | 요일 | 모드 | 하는 일 |
|---|---|---|---|
| 06:10 | 화~토 | `us` | 미국증시 정규장 마감 직후 (뉴욕 3대 지수·VIX·금리·환율·WTI) + 미국 주요 기업 실적 + 미국 시총 1~10위 |
| 15:50 | 월~금 | `kr` | 국내증시 정규장 마감 후 (코스피·코스닥·수급·시총 1~10위) |
| 22:50 | 매일 | `macro` | 미국 경제지표 + 경제지표 캘린더 (당월·다음달 예정, 지난 발표 기록) |
| 09:00 | 매일 | `macro` | 아침 점검 갱신 (D-day 카운트·당일 캘린더 정리) |

- 모드마다 자기 영역만 새로 씁니다. 예를 들어 `macro`(경제지표) 실행은 **미국·국내 증시 수치를 절대 건드리지 않고** 기존 `market.json` 값을 그대로 보존합니다.
- GitHub Actions의 예약(cron)은 UTC 기준이라 파일에는 `10 21 * * 1-5`(06:10 KST), `50 6 * * 1-5`(15:50 KST), `50 13 * * *`(22:50 KST), `0 0 * * *`(09:00 KST)로 적혀 있습니다.
- 무료 Actions 예약은 정각에 몰리지 않게 분산되어 **몇 분~수십 분 늦게** 돌 수 있습니다.
- `main` 브랜치에 파일을 올리면(push)도 한 번 실행되어(`all` 모드) 웹에 바로 반영됩니다. (Actions가 자동으로 남기는 시세 커밋은 다시 실행을 유발하지 않습니다.)
- Actions 탭에서 **Run workflow** 버튼으로 언제든 수동 실행할 수 있고, `all` / `us` / `kr` / `macro` 모드를 골라 돌릴 수 있습니다.
- 직접 실행할 때: `python3 scripts/fetch_market.py --mode us` 또는 `MARKET_MODE=macro python3 scripts/fetch_market.py` (옵션 없으면 `all`).

---

## ① GitHub 무료 계정 만들고 올리기 (서버비 0원 자동 업데이트 시작)

### 1. 계정 만들기
1. <https://github.com> 접속 → **Sign up** → 이메일·비밀번호·사용자 이름(예: `play2000m`) 입력 → 이메일 인증.

### 2. 저장소(repository) 만들기
1. 오른쪽 위 **+** → **New repository**.
2. **Repository name**: `Today_market_briefing`
3. **Public** 선택 (무료 GitHub Pages와 무료 Actions 예약 실행은 Public 저장소에서 가장 편합니다).
4. **Create repository** 클릭.

### 3. 파일 올리기 — 두 가지 방법 중 하나

**방법 A — GitHub 웹에서 폴더째 끌어다 놓기 (가장 쉬움)**
1. 새 저장소 화면에서 **uploading an existing file** 링크 클릭.
2. 이 폴더(`playstore-market-hub`) 안의 **모든 파일과 폴더**를 한꺼번에 끌어다 놓기.
   - ⚠️ `.github` 폴더는 숨김 폴더라 파일 선택 창에는 안 보입니다. **탐색기에서 `.github` 통째로 드래그**하면 포함됩니다.
   - `.github`가 빠졌다면: 저장소 → **Add file → Create new file** → 파일 이름에 `.github/workflows/update-market.yml` 입력 → 내용 붙여넣기 → **Commit changes**.
3. 아래 **Commit changes** 클릭.

**방법 B — GitHub Desktop (폴더 구조가 그대로 유지되어 안전)**
1. <https://desktop.github.com> 설치 → GitHub 계정으로 로그인.
2. **File → Add local repository** → 이 폴더 선택 → **Publish repository** → 이름 `Today_market_briefing`, **Keep this code private** 체크 해제 → Publish.

### 4. GitHub Pages 켜기 (웹 주소 만들기)
1. 저장소 → **Settings** → 왼쪽 **Pages**.
2. **Build and deployment → Source**를 **GitHub Actions** 로 선택. (따로 저장할 버튼은 없고 즉시 적용됩니다.)

### 5. Actions에 커밋·푸시 권한 주기
1. 저장소 → **Settings** → **Actions** → **General**.
2. **Workflow permissions** → **Read and write permissions** 선택 → **Save**.
   - 이걸 안 하면 Actions가 `market.json`을 저장(push)하지 못해 빨간 X가 뜹니다.

### 6. 한 번 수동 실행해서 확인하기
1. 저장소 → **Actions** 탭 → 왼쪽 **Update market data (증시 브리핑 자동 갱신)** 클릭.
2. **Run workflow** → Branch `main` 그대로 → 초록색 **Run workflow** 버튼.
3. 1~2분 뒤 초록 체크가 뜨면 성공. 웹 주소를 열어 보세요.
   - 앱: `https://play2000m.github.io/Today_market_briefing/`
   - 데이터: `https://play2000m.github.io/Today_market_briefing/data/market.json`
   - 개인정보처리방침: `https://play2000m.github.io/Today_market_briefing/privacy.html`
4. 첫 배포 직후에는 주소가 열리기까지 1~3분 걸릴 수 있습니다.

이제부터는 **아무것도 안 해도** 위 시간표대로 Actions가 알아서 시세를 받아 저장하고 Pages를 다시 배포합니다.

### 7. 내용을 직접 고치고 싶을 때
- **경제지표 일정**: `scripts/events.json` — `{"date":"YYYY-MM-DD","time":"HH:MM","name":"..."}` 형식. 여러 날에 걸친 일정은 `"end":"YYYY-MM-DD"` 추가, 지난 일정의 결과는 `"result":"..."`로 적습니다. 예정 표에는 당월·다음달 일정만 나오고, 지난 날짜는 `hub_macro_past`("지난 발표 기록 보기")로 자동 분리되며 D-day는 실행할 때마다 다시 계산됩니다.
- **미국 실적**: `scripts/us_earnings.json` — 같은 형식. 날짜가 지나면 자동으로 '최근 발표'로 옮겨지고 결과(`"result"`)를 적으면 화면에 표시됩니다.
- **뉴스 · 강세/약세 업종 · 해설**: `web/data/market.json`의 `hub_us_news`, `hub_kr_news`, `hub_kr_themes`, `hub_macro_*` 를 직접 수정.
  (스크립트가 자동으로 새로 쓰는 것은 숫자·지수·수급·시총·D-day와, 숫자로 만드는 헤드라인·요약 문구입니다. 뉴스와 해설 문장은 직접 편집하는 영역이라 자동으로 지워지지 않습니다.)
- 저장(Commit)하면 Actions가 다시 돌면서 GitHub Pages에 반영됩니다. (또는 Actions → Run workflow)

---

## ② 안드로이드 앱(.aab)으로 묶기 — Capacitor + AdMob

웹 화면을 그대로 안드로이드 앱 안에 넣고, 하단에 **진짜 AdMob 배너**를 띄웁니다. 앱은 GitHub Pages의 최신 데이터를 읽으므로 **앱을 다시 배포하지 않아도 시세가 매일 바뀝니다.**

### 준비물
- **Node.js LTS** — <https://nodejs.org> 에서 LTS 버전 설치 (다음, 다음 클릭)
- **Android Studio** (최신) — <https://developer.android.com/studio> 설치.
  처음 실행하면 SDK Manager 안내가 나오는데 기본 선택 그대로 **Next → Finish**.
- 이 저장소를 내 컴퓨터에 받아 둔 폴더 (GitHub Deskop의 **Clone repository** → `playstore-market-hub`를 로컬에 받거나, 저장소 페이지 **Code → Download ZIP** 후 압축 해제)
- Git Bash (Windows) 또는 터미널 (macOS). PowerShell도 됩니다.

### 1. Capacitor 프로젝트 만들기
터미널에서 **저장소 폴더 안**으로 이동한 뒤 아래를 차례대로 실행합니다.

```bash
cd playstore-market-hub

npm init -y
npm install @capacitor/core @capacitor/cli @capacitor/android @capacitor-community/admob

# 앱 이름과 앱 ID 설정 (앱 ID는 세상에서 유일해야 하며 출시 후 바꾸기 어렵습니다)
npx cap init "오늘의 증시 브리핑" com.play2000m.markethub --web-dir=web

# 안드로이드 프로젝트 생성
npx cap add android
```

- `com.play2000m.markethub` 는 넣고 싶은 본인만의 ID로 바꿔도 됩니다(예: `com.내영문이름.markethub`). 소문자·숫자·점만 사용.
- 질문이 나오면: App name `오늘의 증시 브리핑`, App ID `com.play2000m.markethub`, webDir `web`.
- `npx cap init` 이 만든 `capacitor.config.json` 은 그대로 두면 됩니다 (`"webDir": "web"` 인지 확인).
- `web/index.html` 안의 `REMOTE_DATA_URL` 이 본인 GitHub Pages 주소인지 확인하세요:
  ```js
  var REMOTE_DATA_URL = "https://play2000m.github.io/Today_market_briefing/data/market.json";
  ```

> 💡 왜 이렇게 하나요? 앱 안의 웹 화면은 https://... 가 아니라 `https://localhost`(Capacitor 내부 주소)에서 열립니다. 그래서 안드로이드 앱에서 실행될 때는 위 `REMOTE_DATA_URL`의 JSON을 직접 읽도록 `web/index.html`에 미리 장치해 두었습니다. GitHub Pages는 어디서든 읽을 수 있도록(CORS `*`) 열려 있습니다.

### 2. Google AdMob 가입·광고 단위 만들기
1. <https://admob.google.com> → Google 계정으로 로그인 → **앱 → 앱 추가**.
2. 플랫폼 **Android** → 앱 이름 `오늘의 증시 브리핑` (Play 콘솔에 올리기 전이면 "아직 출시되지 않은 앱" 선택).
3. **광고 단위 → 배너** 클릭 → 이름(예: `메인 하단 배너`) → 만들기.
4. 숫자 두 개를 메모해 둡니다.
   - **AdMob 앱 ID**: `ca-app-pub-################~##########` (가운데 **물결 `~`**)
   - **배너 광고 단위 ID**: `ca-app-pub-################/##########` (가운데 **슬래시 `/`**)

### 3. ID 넣는 곳 — 딱 두 군데

**① AdMob 앱 ID → `android/app/src/main/AndroidManifest.xml`**

`<application ...>` 태그 안에 아래 `<meta-data>`를 추가합니다.

```xml
<application
    android:allowBackup="true"
    android:icon="@mipmap/ic_launcher"
    android:label="@string/app_name"
    android:roundIcon="@mipmap/ic_launcher_round"
    android:supportsRtl="true"
    android:theme="@style/AppTheme">

    <!-- ▼▼ 여기부터 ▼▼ AdMob 앱 ID (물결 ~ 포함) -->
    <meta-data
        android:name="com.google.android.gms.ads.APPLICATION_ID"
        android:value="ca-app-pub-0000000000000000~0000000000" />
    <!-- ▲▲ 여기까지 ▲▲ -->

    <activity ...>
```

**② 배너 광고 단위 ID → `web/index.html` 맨 아래 `<script>`**

```html
<script>
  var ADMOB_BANNER_ID = "ca-app-pub-0000000000000000/0000000000"; // ← 여기에 배너 광고 단위 ID
```

> 🧪 **처음 테스트할 때는 Google 공식 테스트 ID를 쓰세요** (내 광고를 직접 클릭하면 정책 위반으로 계정이 정지될 수 있습니다).
> - 테스트 앱 ID: `ca-app-pub-3940256099942544~3347511713`
> - 테스트 배너 ID: `ca-app-pub-3940256099942544/6300978111`
>
> 테스트가 끝나고 실제로 출시할 때만 위 두 곳을 **내 AdMob ID**로 바꿉니다.

> 웹 버전(GitHub Pages)에서는 AdMob 스크립트가 아무 일도 하지 않고, 하단에 점선으로 된 "하단 배너 광고 영역 (Google AdMob 320×50)" 자리표시자가 그대로 보입니다. 안드로이드 앱에서만 진짜 배너가 뜨고, 그때는 자리표시자가 자동으로 숨겨집니다(`html.native-ad`).

### 4. 폰에서 미리 확인하기
1. 안드로이드 폰을 USB로 연결하고 **개발자 옵션 → USB 디버깅** 켜기.
2. 터미널에서:
   ```bash
   npx cap sync android
   npx cap open android
   ```
   Android Studio가 열리면 위쪽 기기 목록에서 내 폰(또는 에뮬레이터)을 고르고 초록 ▶ **Run** 버튼.
3. 앱이 열리고 하단에 `Test Ad` 라고 쓰인 배너가 뜨면 성공입니다.

### 5. 출시용 서명 키 만들고 .aab 뽑기
1. Android Studio 메뉴: **Build → Generate Signed Bundle / APK…**
2. **Android App Bundle** 선택 → **Next**.
3. **Create new…** 클릭해서 키 저장소(keystore) 만들기:
   - Key store path: 예) `C:\keys\markethub-release.jks`
   - 비밀번호 2개, 별칭(alias), **이름·조직·도시·국가** 입력 → OK.
4. 방금 만든 키와 비밀번호 입력 → **Next**.
5. Build Variants: **release** → **Finish**.
6. 완성 파일: `android/app/build/outputs/bundle/release/app-release.aab`

> ⚠️ **키 파일(.jks)과 비밀번호는 평생 보관하세요.** 잃어버리면 같은 앱을 업데이트할 수 없습니다.
> ⚠️ **.jks 파일·비밀번호는 절대 GitHub(Public 저장소)에 올리지 마세요.** (`.gitignore`에 이미 막아 두었습니다.)
> 콘솔 명령으로 빌드하고 싶다면 `cd android && ./gradlew bundleRelease` (Windows는 `gradlew.bat bundleRelease`) — 단, 서명 설정이 된 뒤에만 정상 서명됩니다.

---

## ③ 구글 플레이 콘솔($25) 등록 · 비공개 테스트 · 출시 체크리스트

### 1. 개발자 계정 만들기
1. <https://play.google.com/console> → Google 계정으로 로그인.
2. 개발자 계정 유형(개인) 선택 → 이름·주소·전화번호 입력.
3. **$25 1회 결제** (평생, 연장 없음) → 본인 확인(신분증/주소 확인) 완료까지 몇 시간~1영업일.

### 2. 앱 만들기
1. **앱 만들기** → 앱 이름 `오늘의 증시 브리핑`, 기본 언어 **한국어(대한민국)**, **앱**, **무료**.
2. 선언 내용 확인 체크 → **앱 만들기**.

### 3. 스토어 등록정보 준비물 체크리스트

| 항목 | 규격 | 예시 / 팁 |
|---|---|---|
| 앱 이름 | 30자 이내 | 오늘의 증시 브리핑 |
| 짧은 설명 | 80자 이내 | 미국증시·국내증시·경제지표를 한 화면에서. 하루 3번 자동으로 바뀌는 증시 브리핑 |
| 자세한 설명 | 4,000자 이내 | 아래 예시 참고 |
| 앱 아이콘 | 512×512 PNG (투명 배경 불가) | 검정/아이보리 배경에 차트 아이콘 |
| 그래픽 이미지 | 1024×500 PNG/JPG | 상단 배너용 |
| 휴대전화 스크린샷 | 2~8장 (세로) | 앱에서 캡처해서 올리기 (미국증시·국내증시·경제지표 3장이면 충분) |
| 개인정보처리방침 URL | 필수 | `https://play2000m.github.io/Today_market_briefing/privacy.html` |

**자세한 설명 예시**
> 미국증시 마감 브리핑, 국내증시 마감 브리핑, 경제지표 일정을 한 화면에서 확인하는 참고용 정보 앱입니다.
> - 미국증시: 다우존스·S&P 500·나스닥, VIX, 미국채 10·30년 금리, 원/달러 환율, WTI 유가, 미국 시총 1~10위 종목
> - 국내증시: 코스피·코스닥, 투자자별 매매동향(개인·외국인·기관), 시가총액 1~10위 종목
> - 경제지표: 주요 지표·실적 발표 일정과 D-day
> 시세는 하루 3번 자동으로 갱신됩니다. 본 앱은 공개된 시세와 일정을 요약해 제공하는 참고용 정보 앱이며, 특정 종목의 매수·매도를 권유하지 않습니다.

> 🔒 **개인정보처리방침 이메일**: `web/privacy.html`의 `여기에_본인_이메일_주소_입력` 부분을 본인 이메일로 바꾸고 저장(Commit)하면 `https://play2000m.github.io/Today_market_briefing/privacy.html` 에 자동 반영됩니다. 플레이 콘솔은 실제로 열리는 이 주소가 필요합니다.

### 4. 앱 콘텐츠 설문 (왼쪽 메뉴 → **정책 → 앱 콘텐츠**)

| 설문 | 어떻게 답하나 |
|---|---|
| 개인정보처리방침 | 위 URL 입력 |
| 앱 액세스 권한 | 로그인 없음 → **모든 기능이 제한 없이 제공됩니다** 선택 |
| 광고 포함 | **예** (AdMob 배너가 들어가요) |
| 콘텐츠 등급 | 설문지 작성 → 주로 '아니요' → 등급 확인. 투자 정보 앱이므로 만 18세 이상 |
| 타깃층 | **만 18세 이상** (투자 정보 앱, 아동 대상 아님) |
| 데이터 보안 | 아래 참고 |
| 금융 기능 | 해당 없음(대출·송금·거래 없음). '금융 정보/뉴스' 앱으로 분류되면 면책 문구를 이미 앱에 넣어 두었음 |

**데이터 보안(old 항목) 답변 요령** — 앱이 직접 개인정보를 모으진 않지만 AdMob SDK가 광고 목적으로 정보를 처리합니다.
- "앱이 데이터를 수집하거나 공유하나요?" → **예**
- 데이터 유형: **기기 또는 기타 ID → 광고 ID** 체크
- 목적: **광고 또는 마케팅**
- 수집/공유: **수집됨·공유됨** (AdMob SDK가 광고 파트너와 공유)
- "수집한 데이터가 암호화되나요?" → 전송 중 암호화(HTTPS) **예**
- "이용자가 데이터 삭제를 요청할 수 있나요?" → 해당 없음/아니요 (앱 계정 없음)
> 마지막에는 콘솔에 표시되는 문구를 그대로 따르세요. Google의 공식 안내: <https://support.google.com/googleplay/android-developer/answer/10787469>

### 5. 비공개 테스트 (개인 개발자 계정 필수 단계)
새 개인 개발자 계정은 **일정 인원 이상의 테스터와 14일 이상 비공개 테스트**를 거쳐야 정식 출시할 수 있습니다. (최근 기준 **테스터 12명 · 14일 연속** — 인원은 콘솔에 표시되는 최신 기준을 확인하세요.)

1. 왼쪽 **테스트 → 비공개 테스트** → **새 트랙 만들기**.
2. **테스터** 탭 → **이메일 목록 만들기** → 테스터의 Google 계정 이메일을 12개 이상 입력(가족·친구·교회 목장 등) → 저장.
3. **릴리스 → 새 릴리스 만들기** → `app-release.aab` 업로드 → 릴리스 이름(예: `1.0.0`) → **다음 → 저장 → 검토 및 출시**.
   - 처음 업로드 후 Google의 자동 검토(몇 시간)가 끝나야 테스트 링크가 열립니다.
4. **테스터** 탭의 **참여 링크 복사** → 테스터들에게 카톡 등으로 보내기 → 각자 링크를 열어 **참여** → Play 스토어에서 앱 설치.
5. 14일 동안 테스터들이 앱을 지우지 않고 유지해야 합니다.
6. 14일이 지나면 **프로덕션** 메뉴의 출시 요청 버튼이 열립니다.

> ⏩ 참고: 비공개 테스트를 건너뛰고 싶다면 **내부 테스트**(테스터 100명 이하, 즉시 사용)로 먼저 충분히 점검한 뒤 비공개 테스트 기간을 채우는 것이 보통입니다.

### 6. 프로덕션 출시
1. **프로덕션 → 새 버전 만들기** → 같은 `app-release.aab` 업로드 → 출시 노트 작성(예: `첫 출시`) → **검토를 위해 전송**.
2. Google 검토는 보통 **1~7일** 걸립니다. 승인되면 누구나 Play 스토어에서 받을 수 있습니다.

### 7. 출시 후 — AdMob 수익금 받기
1. AdMob → **결제** → 지급 정보(은행 계좌·수취인), **본인 확인(PIN 우편)**, **세금 정보(미국 세금 신고서, W-8BEN)** 입력.
2. 수익은 **$100을 넘으면** 매월 21일경 등록한 계좌로 입금됩니다.
3. 광고 ID(앱 ID)와 Play 콘솔의 앱이 연결되면 AdMob에서 "앱 확인" 안내가 뜰 수 있는데, 안내에 따라 Play 스토어 링크를 연결해 주세요.

---

## 문제 해결 (FAQ)

| 증상 | 원인 / 해결 |
|---|---|
| Actions가 빨간 X(실패) | ① **Settings → Actions → General → Workflow permissions**가 **Read and write**인지 확인. ② Actions → 실패한 실행 클릭 → 로그에서 `fetch_market.py` 메시지 확인. 네이버 API가 잠시 막혔을 때는 자동으로 기존 값을 유지하므로 다음 실행에서 회복됩니다. |
| 웹 주소가 404 | **Settings → Pages → Source**가 **GitHub Actions**인지 확인 → Actions 탭에서 워크플로를 **Run workflow**로 한 번 실행 → 1~3분 뒤 새로고침. |
| 정해진 시각에 안 도는 것 같음 | GitHub Actions 무료 예약은 정각을 피해서 설정되어 있고(06:10/15:50), 부하에 따라 **몇 분~수십 분 늦게** 시작될 수 있습니다. |
| 앱에 "데이터를 불러오지 못했어요" | 인터넷 연결 확인. 그래도 안 되면 브라우저에서 `https://play2000m.github.io/Today_market_briefing/data/market.json` 이 열리는지 확인하고, `web/index.html`의 `REMOTE_DATA_URL` 주소가 본인 저장소와 같은지 확인 후 `npx cap sync android` 다시 실행. |
| 광고 배너가 안 뜸 | ① `AndroidManifest.xml`의 **앱 ID**(물결 `~`)와 `web/index.html`의 **배너 ID**(슬래시 `/`)를 서로 바꿔 넣지 않았는지 확인. ② 새 AdMob 광고 단위는 게재까지 몇 시간 걸릴 수 있음. ③ 테스트 중에는 테스트 ID 사용. |
| WTI에 "전일 대비 —" 로 나옴 | 네이버가 로그인 없이 WTI 전일 대비 값을 주지 않을 때가 있습니다. 종가는 정상 표시되고, 다음 갱신 때 값이 들어오면 등락도 자동으로 붙습니다. |
| 뉴스가 며칠 전 기사 그대로 | 뉴스·업종 테마·해설은 자동 수집 대상이 아니라서 직접 편집하는 영역입니다. `web/data/market.json`에서 고치거나 지우세요. |
| 시세 사이트 주소가 바뀜 | `scripts/fetch_market.py` 맨 위의 `URL_...` 상수만 바꾸면 됩니다. |

---

## 데이터 출처 · 주의

- 미국 3대 지수·VIX, 국내 지수, 투자자별 매매동향, 국내 시가총액 1~10위 종목, 환율·미국채 금리·WTI: **네이버 증권 공개 API** (`polling.finance.naver.com`, `stock.naver.com`, `m.stock.naver.com`)
- 미국 시가총액 1~10위 종목: **Yahoo Finance** 공개 시세 (`query1.finance.yahoo.com`)
- Fear & Greed: **CNN Markets** 공개 데이터
- 화면에 보이는 모든 수치는 지연되거나 정정될 수 있으며, **투자 권유가 아닌 참고용 정보**입니다.
- `scripts/fetch_market.py`는 파이썬 **표준 라이브러리만** 사용합니다 (`pip install` 없음, 유료 API 키 없음).
