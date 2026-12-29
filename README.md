# 아파트 매물 쇼츠 제작기 (로컬)

개업공인중개사가 의뢰받은 **아파트 매매·전세·월세** 매물의 실내 사진(최대 10장)과 확인된 매물 정보로 YouTube Shorts용 세로 영상(1080×1920, 30fps, H.264 MP4, 무음, 약 45~55초)을 만들고, 같은 단지의 **현재 호가**와 **최근 신고 실거래**를 비교해 카드로 넣는 Windows 로컬 앱이다.

- 스택: React + TypeScript + Remotion + Zod + Vitest (+ Vite, 로컬 Node API)
- 오피스텔·상가·토지·직거래는 이번 버전에서 **미지원**(검증에서 차단).
- 지도, AI 음성, 로그인, 클라우드 DB, YouTube 자동 게시·삭제는 **제외**.
- 실제 매물 자료와 사진은 기본적으로 외부 API로 보내지 않고 Git에 커밋하지 않는다 (`data/`, `public/local-media/`, `out/` 는 `.gitignore`). 선택 기능인 ‘AI 사진 설명’(8장)을 켜고 사진별로 전송을 허용한 경우에만, 처리한 사본이 선택한 공급자에 전송된다.
- 이 앱은 광고의 적법성이나 가격의 적정성을 **보증하지 않는다.** 규칙 근거는 [docs/kr-listing-ad-rules.md](docs/kr-listing-ad-rules.md).

## 1. 설치 (Windows PowerShell)

필요: Node.js 20 이상(개발 환경 v22), Windows에 설치된 Google Chrome 또는 Edge(또는 Remotion이 내려받는 Chrome Headless Shell).

```powershell
cd C:\Temp\real-estate
npm install
```

`.npmrc` 에 `legacy-peer-deps=true` 가 있다(Vite 8 과 `@vitejs/plugin-react` 4 의 peer 범위 불일치 때문). AI 사진 설명의 사진 처리(메타데이터 제거)에 `sharp` 를 사용한다.

렌더 시 Remotion이 Chrome Headless Shell을 내려받는다. 사내망 인증서 등으로 다운로드가 막히면 설치된 Chrome/Edge를 자동으로 사용하며, 다른 브라우저를 쓰려면 환경 변수를 지정한다.

```powershell
$env:BROWSER_EXECUTABLE = "C:\Program Files\Google\Chrome\Application\chrome.exe"
```

영상은 시스템에 설치된 한글 폰트(맑은 고딕 → Noto Sans KR 순)를 사용하며 외부 웹폰트를 내려받지 않는다.

> Remotion은 팀 규모에 따라 유료 라이선스가 필요할 수 있다. 사용 전 <https://www.remotion.dev/license> 를 확인한다.

## 2. 샘플 입력

개발용 샘플(가상 데이터, 직접 그린 단색 도형 이미지 — 사용 권한 문제 없음)은 저장소에 포함되어 있고 다시 만들 수도 있다.

```powershell
npm run samples        # public/sample-media/*.png, samples/*.csv, samples/project-*.json 재생성
```

| 파일 | 설명 |
| --- | --- |
| `samples/project-with-compare.json` | 비교 카드가 있는 샘플(유효 실거래 5건, 호가 3건) |
| `samples/project-insufficient-compare.json` | 표본 3건 미만이라 비교 카드가 빠지는 샘플 |
| `samples/molit-apt-sale.csv`, `molit-apt-sale-few.csv`, `molit-apt-rent.csv` | 국토교통부 형식을 흉내 낸 가상 CSV (안내 행·취소·다른 단지·오류 행 포함) |
| `samples/asking.csv` | 호가 CSV (앱 조회/영상 재사용 허용을 별도 열로 기록) |

샘플 프로젝트는 모두 `isTestData: true` 이므로 승인과 무관하게 항상 **‘테스트용 · 게시 금지’** 워터마크가 붙고 게시용 내보내기는 차단된다.

매물 JSON 형식은 [src/lib/schema.ts](src/lib/schema.ts) 의 `ProjectSchema` 가 기준이다(매물 `listing`, 중개사무소 `office`, 사진 `photos`, 비교 `comparison`, 승인 `approval`). 금액은 **만원** 단위(`…Manwon`), 관리비는 **원** 단위이며, 값이 없으면 필드를 비워 둔다(0으로 쓰지 않는다).

## 3. 국토교통부 실거래 CSV 가져오기

국토교통부 실거래가 공개시스템에서 아파트 매매 또는 전월세 CSV를 내려받아 가져온다. API 키는 필요 없다(공공데이터포털 API 연동은 `src/lib/compare/molit.ts` 의 공급부를 교체해 붙일 수 있게 분리해 두었다).

```powershell
# 파일만 검사하고 요약 출력 (읽을 수 없는 행은 줄 번호와 사유 출력)
npm run import:molit -- --csv samples/molit-apt-sale.csv

# 프로젝트 JSON 에 병합 (같은 파일을 다시 가져오면 건너뜀). 확인일/조회일은 --date, 기본은 오늘(KST)
npm run import:molit -- --csv C:\path\to\실거래.csv --project samples\project-with-compare.json --out data\my-project.json --date 2026-12-29

# 호가 CSV
npm run import:molit -- --csv samples/asking.csv --kind asking --project data\my-project.json
```

앱의 ‘주변 매물 비교’ 탭에서도 같은 CSV를 선택해 미리보기(읽은 행/읽을 수 없는 행과 사유)를 확인한 뒤 가져올 수 있다. CSV 열 이름은 공식 문서에서 확인하지 못해 방어적으로 읽는다(필수 열이 없거나 금액 단위가 만원이 아니면 파일 전체 거부). CP949(EUC-KR)와 UTF-8을 모두 읽는다.

## 4. 앱 실행

```powershell
npm run dev
```

- UI: <http://127.0.0.1:5273> (Vite), API: `http://127.0.0.1:8787` (로컬 전용, 다른 출처 요청 거부)
- 탭: ① 매물·사무소 ② 사진(업로드·순서·권한·개인정보 검토) ③ 주변 매물 비교 ④ 검증·승인·내보내기 ⑤ 미리보기(영상 Player + YouTube 제목·설명란 초안)
- ‘샘플 불러오기’로 가상 샘플을 열어 볼 수 있다. 프로젝트는 `data/projects/<id>.json` 에, 업로드한 사진은 `public/local-media/` 에 저장된다.
- ‘네이버 부동산 원문 열기’는 사용자가 입력한 **허용 도메인(HTTPS)** 링크를 새 탭으로 여는 기능뿐이다. 서버는 해당 URL을 조회·파싱하지 않는다.

### Studio 미리보기 (Remotion)

```powershell
npm run studio
# 특정 프로젝트로 보기 (props JSON 형식: { "project": {...}, "requestedMode": "review" })
npx remotion studio src/remotion/index.ts --props=C:\path\to\props.json
```

Studio 기본 프로젝트는 가상 샘플이다. 컴포지션은 승인·검증 결과를 스스로 다시 계산하므로 Studio나 `remotion render` 로 직접 렌더해도 승인 전에는 워터마크가 항상 붙는다.

## 5. 테스트

```powershell
npm test            # Vitest (스키마·검증·비교 엔진·CSV·승인·CLI 가드)
npm run typecheck   # tsc --noEmit
```

## 6. MP4 렌더 (CLI)

```powershell
# 검토용(기본): 항상 워터마크 ‘검토용 · 게시 금지’ (테스트 데이터는 ‘테스트용 · 게시 금지’)
npm run render -- --project samples/project-with-compare.json --mode review --out out/with-compare-review.mp4
npm run render -- --project samples/project-insufficient-compare.json --mode review --out out/insufficient-review.mp4

# 게시용: 앱과 같은 validateListingForExport() 를 통과해야만 렌더한다. 실패하면 종료 코드 2, 파일 미생성
npm run render -- --project data\my-project.json --mode publish --out out\my-listing.mp4
```

앱의 ‘게시용 MP4 내보내기’ 버튼도 같은 CLI 진입점을 별도 프로세스로 실행한다. 비교 카드가 있는 영상은 인트로 3초 → 사진 → 거래조건 → 매물 상세 → 비교 카드(7초) → 중개사무소·문의 순이며, 표본이 부족하면 카드만 빠지고 매물·중개사무소 필수 표시는 유지된다.

확인용 장면 이미지: `npm run stills -- --project <project.json> [--outdir out/stills]`.

## 7. 검증·승인 규칙 요약

- `validateListingForExport(project)` → `{ blockingErrors, warnings }` ([src/lib/validate.ts](src/lib/validate.ts)). 앱 서버·CLI·Remotion 컴포지션 모두 [src/lib/exportGuard.ts](src/lib/exportGuard.ts) 의 `planRender` 를 거친다.
- 승인 전/차단 사유가 있으면 ‘검토용 · 게시 금지’ 워터마크 미리보기만 가능. 테스트 데이터는 승인과 무관하게 ‘테스트용 · 게시 금지’.
- 승인은 매물·가격·거래 상태·사진·비교 자료·표시 조건의 버전 해시를 기록하며, 하나라도 바뀌면 자동 무효화된다. 계약 완료·의뢰 철회는 게시용 내보내기를 막고 기존 게시물 수정·삭제 확인을 안내한다.
- 비교 기본값(±5㎡, 실거래 90일, 유효 3건, 호가 확인일 7일)은 **법정 기준이 아닌 변경 가능한 앱 기본값**이다. 유효 3건 미만이면 앱에 ‘비교 자료 부족’을 표시하고 기본 영상에서 카드를 생략한다. 상세 규칙은 [docs/kr-listing-ad-rules.md](docs/kr-listing-ad-rules.md) 6장.

## 8. AI 사진 설명 (선택 기능, 기본 꺼짐)

사진별 **영상 자막 초안**(30자 이내 한 문장)과 편집 화면용 설명을 AI가 작성한다. AI는 사진 자막 초안만 만들며 매물 정보·비교 카드·법정 표시사항은 수정하지 못한다. 이번 단계의 기본 공급자는 **OpenAI**이고, 선택적으로 **OpenAI 호환 게이트웨이**(8-4)를 환경 변수로 추가할 수 있다(공급자 인터페이스 `VisionCaptionProvider` 와 등록 구조는 [server/ai/registry.ts](server/ai/registry.ts)). 구현되지 않은 공급자(예: Gemini)와 설정되지 않은 게이트웨이는 설정 화면에 나타나지 않는다.

### 8-1. API 키 설정

키는 **로컬 백엔드 환경 변수**(`OPENAI_API_KEY`, 호환 게이트웨이는 `OPENAI_COMPAT_API_KEY`)에서만 읽는다. 브라우저 번들·localStorage·프로젝트 JSON·Git·로그에 저장되지 않으며, 키를 읽거나 돌려주는 API도 없다(설정 화면에는 ‘설정됨/미설정’만 표시). 설정하는 방법은 두 가지다.

**방법 A. 로컬 `.env` 파일 (권장: 매번 입력할 필요 없음)** — `npm run server` / `npm run dev` 가 프로젝트 루트의 `.env` 를 자동으로 읽는다(Node 22.9 이상의 `--env-file-if-exists`).

```powershell
cd C:\Temp\real-estate
Copy-Item .env.example .env      # 그다음 .env 를 열어 OPENAI_API_KEY= 뒤에 키를 적는다
npm run dev
```

- `.env` 는 `.gitignore` 로 Git 에서 제외된다. 키를 `.env.example`(저장소에 올라가는 예시 파일)이나 소스·README 에 적지 마세요.
- 형식은 따옴표 없이 `이름=값` 한 줄씩. 비워 둔 값(`OPENAI_API_KEY=`)은 미설정으로 취급한다. PowerShell 의 `$env:` 로 이미 설정한 값이 있으면 그 값이 `.env` 보다 우선한다.
- 서버 시작 스크립트는 `--use-system-ca` 로 실행되어 Windows 인증서 저장소(사내 TLS 검사 인증서 포함)를 신뢰한다(Node 22.15 이상). `NODE_OPTIONS` 를 `.env` 에 적어도 이미 시작된 프로세스에는 적용되지 않기 때문에 시작 명령에 직접 넣었다.
- 사내 PC 가 아니라 공용 PC 라면 `.env` 에 키를 남기지 말고 방법 B 를 쓰세요.

**방법 B. PowerShell 환경 변수 (창을 닫으면 사라짐)**

```powershell
cd C:\Temp\real-estate
$env:OPENAI_API_KEY = "sk-..."     # 현재 PowerShell 창에서만 유효
npm run dev                         # 같은 창에서 서버를 (다시) 시작
```

환경 변수와 `.env` 는 서버를 시작할 때 읽으므로 값을 바꾸면 서버를 다시 시작한다.

### 8-2. 앱 설정 위치와 연결 테스트

1. 상단 **‘설정’ 탭 → ‘AI 사진 설명’** (기존에 설정 화면이 없어 새 탭으로 추가했다).
2. ‘AI 사진 설명 사용’ 체크 (기본 꺼짐), 공급자 OpenAI, **모델 ID**(시작값 `gpt-5.4-mini`, 변경 가능 — 바꾸면 연결 테스트 상태가 초기화된다).
3. ‘API 키’가 **설정됨**인지 확인 후 **‘연결 테스트’** — 매물 사진이 아닌 개인정보 없는 도형 이미지 1장으로 인증·이미지 입력·구조화된 응답까지 확인한다. 실패하면 인증 실패 / 모델 오류 / 사용량 제한 / 네트워크 오류 / 시간 초과를 구분해 안내한다.

### 8-3. 사진 한 장 생성

1. ‘사진’ 탭에서 사진의 **개인정보 검토**(‘노출 없음’ + 얼굴·우편물·차량번호·도어락 4개 체크)를 마친다. 노출이 있는 사진은 가린 사본을 올리고 ‘가린 사본을 검토함’을 체크해야 한다(원본은 변경하지 않는다).
2. 사진의 **‘이 사진을 AI 공급자에 전송 허용’** 을 체크한다 (기본 불허).
3. **‘AI 설명 생성’** → 처음 한 번 전송 내용 안내가 뜨며 **‘확인하고 계속’** 을 눌러야 전송된다(공급자를 바꾸면 다시 확인).
4. 결과는 **초안**으로만 표시된다. ‘편집’으로 고치고, **‘자막에 적용’** 을 눌러야 영상 자막에 반영된다. 이미 직접 쓴 자막이 있으면 덮어쓸지 확인하며, ‘확인 필요’ 초안은 ‘검토했음’을 체크해야 적용된다. 자막이 바뀌면 **기존 승인이 무효**가 되므로 다시 검토·승인한다.
5. ‘다시 생성’은 초안을 새로 만든다. ‘설명 없는 사진 일괄 생성’은 자막·설명·초안이 없고 전송 가능한 사진만(최대 10장, 동시 2건) 처리하며, 실패한 사진만 ‘실패한 사진만 다시 시도’로 재실행할 수 있다.

전송되는 것: 메타데이터(EXIF 위치정보 등)를 제거하고 긴 변 1280px 이하로 줄인 **사본** 1장과 사용자가 고른 공간 라벨(예: 거실)뿐이다. 주소·연락처·매물 JSON·비교 데이터는 보내지 않고, OpenAI 요청은 `store:false`(응답 저장 안 함, 단 공급자의 오남용 감시 로그는 최대 30일 보관될 수 있음), 웹 검색·도구 없이 보낸다. **미리보기와 MP4 렌더에서는 AI를 호출하지 않는다.** 키가 없거나 요청이 실패해도 수동 편집·기존 렌더는 그대로 쓸 수 있다.

### 8-4. OpenAI 호환 게이트웨이(사내/사설 API) 추가

OpenAI SDK 호환 **Chat Completions** 형식(`POST {BASE_URL}/chat/completions`, `Authorization: Bearer <키>`)을 쓰는 게이트웨이를 두 번째 공급자로 선택할 수 있다. 전송처·키·모델을 모두 **백엔드 환경 변수**로 지정하며, `OPENAI_COMPAT_BASE_URL` 이 없으면 공급자가 등록되지 않아 설정 화면에 나타나지 않는다.

```powershell
$env:OPENAI_COMPAT_BASE_URL = "https://gateway.example.com/api/v2"   # https 만 허용 (루프백 http 는 개발용)
$env:OPENAI_COMPAT_API_KEY  = "..."                                   # 화면·로그·저장 금지
$env:OPENAI_COMPAT_LABEL    = "사내 게이트웨이"                        # 선택: 설정 화면 표시 이름
$env:OPENAI_COMPAT_DEFAULT_MODEL = "gpt-5.1"                          # 선택: 기본 gpt-5.1 (게이트웨이 문서의 예시 모델명, 이미지 입력 지원은 미확인)
$env:OPENAI_COMPAT_JSON_MODE = "json_schema"                          # 선택: 게이트웨이가 response_format 을 거부하면 "prompt"
npm run dev
```

- 설정 탭에서 공급자를 선택하면 모델 ID가 `OPENAI_COMPAT_DEFAULT_MODEL` 로 바뀌고, 연결 테스트·외부 전송 확인을 다시 거친다. 전송처 호스트와 데이터 취급 안내가 설정 화면과 전송 확인창에 표시된다.
- 요청에는 처리한 사진 1장과 공간 라벨만 들어가고 `store`·도구 파라미터는 보내지 않는다. 보관·로그·학습 정책은 게이트웨이 운영 주체의 정책을 따른다. 응답은 OpenAI와 동일하게 Zod 로 다시 검증한다.
- **조직(회사)의 AI 플랫폼으로 개인 사업(부동산 중개) 자료와 매물 사진을 보내는 것이 허용되는지 먼저 확인하세요.** 사내망 전용 주소는 해당 네트워크에서만 접속된다. 사내 프록시(PAC)와 인증서 설정은 아래 8-5를 따른다.
- 모델의 이미지 입력·구조화 출력 지원 여부는 문서에 없어 확인하지 못했다. 연결 테스트가 이 둘을 함께 확인한다(실패 시 `MODEL`/`INVALID_RESPONSE`/`PROVIDER_ERROR` 로 구분 표시).

### 8-5. 사내망(PAC 프록시) 설정

Node.js의 `fetch`는 Windows 시스템 프록시나 PAC를 자동으로 따르지 않는다. 사내망에서는 아래 백엔드 환경 변수로 AI 호출 경로를 지정한다. OpenAI와 호환 게이트웨이 모두 같은 설정을 쓰며, 설정 탭에 현재 경로(직접 연결 / 고정 프록시 / PAC)가 표시된다.

```powershell
# PAC 주소 확인 (Windows 인터넷 옵션의 '자동 구성 스크립트'에 해당)
(Get-ItemProperty 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Internet Settings').AutoConfigURL
```

`.env`(8-1 방법 A)에 아래처럼 적거나, 같은 이름으로 `$env:이름 = "값"` 을 설정한다. 어느 쪽이든 서버를 다시 시작해야 한다.

```
AI_PAC_URL=http://wpad.example.com/proxy.pac
# 또는 PAC 대신 고정 프록시:  AI_PROXY_URL=http://proxy.example.com:8080
# 사내 TLS 검사 인증서는 시작 스크립트의 --use-system-ca 가 Windows 인증서 저장소로 처리한다.
# 저장소에 없는 인증서 파일이면: NODE_EXTRA_CA_CERTS=C:\certs\corp-root-ca.pem
```

- 직접 `node server/index.ts` 처럼 시작 스크립트를 거치지 않고 실행한다면 `$env:NODE_OPTIONS = "--use-system-ca"` 를 설정해야 한다.
- 우선순위: `AI_PAC_URL` > `AI_PROXY_URL` > `HTTPS_PROXY` > 직접 연결. 루프백 주소(127.0.0.1, localhost)는 항상 직접 연결한다.
- PAC는 요청 주소마다 `FindProxyForURL`로 평가하고 10분간 캐시한다. 반환값이 여러 개면(`PROXY a; PROXY b; DIRECT`) 순서대로 시도하며 연결에 실패하면 다음으로 넘어간다.
- 프록시에 기본 인증이 필요하면 `http://사용자:비밀번호@host:port` 형식을 쓸 수 있다(로그·화면에는 표시되지 않음).
- **지원하지 않는 것:** SOCKS 프록시, NTLM/Kerberos(통합 Windows 인증) 프록시. PAC가 SOCKS만 반환하면 `PAC_UNSUPPORTED` 로 안내된다. 인증이 필요한 사내 프록시라면 인증 없이 열어 둔 프록시 주소나 로컬 인증 프록시(예: Px, CNTLM)를 `AI_PROXY_URL` 로 지정하는 방법이 있다.
- 연결 테스트가 `네트워크 오류` 로 실패하면: PAC 주소 접속 여부 → PAC가 대상 호스트에 프록시를 지정하는지 → 인증서(`NODE_EXTRA_CA_CERTS`) 순서로 확인한다. PAC 로드/해석 실패는 오류 메시지에 `프록시(PAC) 설정 오류` 로 구분되어 나온다.

### 8-6. 오류 해결

| 안내 | 원인 / 조치 |
| --- | --- |
| API 키가 설정되지 않았습니다 | `.env` 의 `OPENAI_API_KEY=`(호환 게이트웨이는 `OPENAI_COMPAT_API_KEY=`) 값을 채우거나 `$env:` 로 설정한 뒤 서버(`npm run dev`) 다시 시작 |
| 인증에 실패했습니다 | 키 오타·폐기 여부, 프로젝트의 모델 사용 권한 확인 |
| 모델을 사용할 수 없습니다 | 설정의 모델 ID 확인(계정에서 쓸 수 있는 모델로 변경) 후 연결 테스트 |
| 사용량 제한에 도달했습니다 | 잠시 후 재시도, 요청 한도·결제 한도 확인 |
| 네트워크 오류 / 시간 초과 | 인터넷·프록시·방화벽 확인 후 재시도. 사내망이면 8-5 (`AI_PAC_URL`). `SELF_SIGNED_CERT_IN_CHAIN` 등 인증서 오류는 `npm run dev` 로 시작했는지(`--use-system-ca`) 확인 |
| 모델 응답이 요구한 형식과 달라 사용할 수 없습니다 | 다시 생성하거나 직접 작성 (자막은 공백 포함 30자 이하 한 문장이어야 함) |
| 외부 전송 조건을 충족하지 않습니다 | 사진의 개인정보 검토·전송 허용 체크 확인 |
| 확인 필요 초안 | 사진과 대조해 ‘검토했음’ 체크 후 적용하거나 직접 수정 |

### 8-7. 검증 방법: 모의 테스트와 실호출은 다르다

- **모의 테스트(자동)**: `npm test` 는 공급자 호출(fetch)을 모의 처리한다. 키·네트워크 없이 키 미설정, 잘못된 모델, 타임아웃, 잘못된 JSON, 수동 설명 보존, 교체된 사진의 응답 폐기, 동의 없는 전송 차단, 자막 변경 후 승인 무효화 등을 검증한다. 이는 **실제 OpenAI 호출이 성공했다는 뜻이 아니다.**
- **화면 흐름 확인(키 없이, 로컬 모의 서버)**: 개발 전용 모의 서버로 UI 흐름만 확인할 수 있다 (실제 OpenAI 아님).
  ```powershell
  npm run mock:openai                 # 창 1: 로컬 모의 서버 (MOCK_MODE=auth|rate|model|badjson|slow 로 오류도 재현)
  $env:OPENAI_API_KEY = "mock-not-real"
  $env:OPENAI_RESPONSES_URL_LOCAL_TEST = "http://127.0.0.1:8799/v1/responses"   # 루프백 주소만 허용됨
  npm run dev                         # 창 2
  ```
- **실호출 확인 절차**: ① 8-1 로 실제 키 설정 후 서버 시작 → ② 설정 탭에서 AI 켜기 → ③ ‘연결 테스트’ 성공 확인(테스트 이미지만 전송) → ④ 가상 샘플 사진(`samples` 의 테스트 이미지)에 ‘전송 허용’을 체크하고 1장 생성 → ⑤ 초안 형식(30자 이내, 한국어)과 `needsReview` 를 사람이 확인. 실제 매물 사진은 개인정보 검토와 전송 허용을 마친 뒤에만 사용한다.

## 9. 폴더 구조

```
src/lib/            스키마, 검증, 승인, 비교 엔진·카드, CSV 가져오기, 스토리보드, YouTube 초안
src/lib/ai/         AI 사진 설명 공통 로직 (응답 스키마, 초안·자막 적용 규칙, 일괄 실행)
src/remotion/       Remotion 컴포지션 (ListingShort)
src/app/            React UI (Vite)
src/render/         Remotion 번들·렌더 공통 모듈
server/             로컬 API (127.0.0.1 전용)
server/ai/          공급자(OpenAI)·레지스트리·설정·사진 처리·서비스
scripts/            render / import-molit / make-samples / stills / mock-openai (+ CLI 가드 테스트)
samples/, public/sample-media/   가상 샘플
docs/               광고 규칙 정리
```
