# 부동산 매물 쇼츠 제작기 (로컬)

개업공인중개사가 의뢰받은 매물(아파트·오피스텔·빌라·상가·토지 등)의 실내 사진(최대 10장)과 확인된 매물 정보로 YouTube Shorts용 세로 영상(1080×1920, 30fps, H.264 MP4 + AAC 소리, 배경 음악·아나운서 음성 선택 가능, 약 45~65초)을 만들고, 아파트는 같은 단지의 **현재 호가**와 **최근 신고 실거래**를 비교해 카드로 넣는 Windows 로컬 앱이다.

- 스택: React + TypeScript + Remotion + Zod + Vitest (+ Vite, Node API, SQLite). UI는 shadcn/ui 방식(Tailwind CSS v4 + Radix UI)이다.
- **다중 사용자:** 아이디·비밀번호 로그인, 관리자(admin) 화면, 사용자별 매물 목록과 작업 상태(저장·진행중·완료·삭제), 사용자별 AI 공급자·API 키(9장).
- **매물 유형:** 아파트·오피스텔·빌라(다세대)·상가·토지·기타를 지원한다(직거래는 미지원, 검증에서 차단). **유형별 필수 표시 항목은 국토교통부고시 제2024-748호 제5·6조 기준으로 검증**한다(표: [docs/kr-listing-ad-rules.md §3-1](docs/kr-listing-ad-rules.md), 구현: [src/lib/property.ts](src/lib/property.ts)). 예: 아파트·오피스텔·빌라는 지번·건물의 동·방·욕실·관리비·주실 기준 방향, 상가는 건축물 용도·욕실(화장실)·**주된 출입구 기준 방향**(방 수·관리비는 생략 가능), 토지는 지목·면적·가격·거래 형태. 아파트가 아닌 유형은 단독주택 여부·용도 분류 같은 앱이 구분하지 못하는 예외가 있어 **검증이 항상 ‘수동 검토 필요’ 경고를 낸다**. **주변 매물 비교 카드는 아파트만** 지원한다(다른 유형은 카드를 생략하고 필수 표시는 유지).
- 지도는 **제외**. 배경 음악·아나운서 음성은 선택 기능이다(6장 ‘영상 소리’). YouTube 게시는 사용자가 직접 누르는 **비공개 업로드**만 지원한다(11장, 자동·예약 공개 없음).
- 실제 매물 자료와 사진은 기본적으로 외부 API로 보내지 않고 Git에 커밋하지 않는다 (`data/`, `out/`, `.env` 는 `.gitignore`). 선택 기능인 ‘AI 사진 설명’(8장)을 켜고 사진별로 전송을 허용한 경우에만, 처리한 사본이 선택한 공급자에 전송된다.
- 이 앱은 광고의 적법성이나 가격의 적정성을 **보증하지 않는다.** 규칙 근거는 [docs/kr-listing-ad-rules.md](docs/kr-listing-ad-rules.md).

## 1. 설치 (Windows PowerShell)

필요: Node.js 22.15 이상(시작 스크립트의 `--use-system-ca`·`--env-file-if-exists` 옵션 때문), 렌더용 브라우저 — Windows는 설치된 Google Chrome 또는 Edge, Linux 서버는 Remotion이 내려받는 Chrome Headless Shell 또는 직접 설치한 Google Chrome(10장 참고).

**Windows에서 더블클릭으로 설치·실행:**

1. GitHub 저장소에서 **Code → Download ZIP**으로 내려받아 압축을 푼다.
2. `package.json`이 있는 폴더에서 [설치.bat](./설치.bat)을 더블클릭한다. Node.js가 없으면 `Y`를 눌러 WinGet으로 **Node.js 24 LTS**를 설치한다(Windows 설치 확인 창이 뜰 수 있다). 설치가 끝나면 창을 닫고 [설치.bat](./설치.bat)을 다시 실행한다. WinGet이 없거나 설치가 실패하면 [Node.js 공식 사이트](https://nodejs.org/en/download)에서 24 LTS를 직접 설치한다. 이미 호환 버전이 설치돼 있으면 그대로 쓴다.
   앱의 첫 설치 때 메모장이 열리면 `ADMIN_INITIAL_PASSWORD=` 뒤에 영문과 숫자를 섞은 10자 이상의 임시 비밀번호를 적고 저장한다. 기존 `.env` 파일은 덮어쓰지 않는다.
3. [실행.bat](./실행.bat)을 더블클릭하고, 준비가 되면 브라우저에서 <http://127.0.0.1:5273>을 연다. `admin`과 임시 비밀번호로 로그인하고 첫 로그인 때 비밀번호를 변경한다. 다음부터는 `실행.bat`만 열면 된다. 사용 중에는 실행 창을 닫지 않고, 종료는 `Ctrl+C`로 한다.

**PowerShell에서 직접 설치하려면** 프로젝트 폴더로 이동해서 아래 명령을 실행하고, 4장의 앱 실행 안내를 따른다.

```powershell
cd C:\Temp\real-estate
npm install
```

`.npmrc` 에 `legacy-peer-deps=true` 가 있다(Vite 8 과 `@vitejs/plugin-react` 4 의 peer 범위 불일치 때문). AI 사진 설명의 사진 처리(메타데이터 제거)에 `sharp` 를 사용한다.

렌더 시 Remotion이 Chrome Headless Shell을 내려받는다. 사내망 인증서 등으로 다운로드가 막히면 설치된 Chrome/Edge를 자동으로 사용하며, 다른 브라우저를 쓰려면 환경 변수를 지정한다.

```powershell
$env:BROWSER_EXECUTABLE = "C:\Program Files\Google\Chrome\Application\chrome.exe"
```

영상은 선택한 글씨체를 사용한다. 기본은 **빙그레 삼양체**이고, 미리보기 탭의 **‘영상 글씨체’** 에서 매물마다 ‘빙그레 삼양체’ / ‘시스템 고딕(맑은 고딕 → Noto Sans KR)’ 중에서 고를 수 있다(승인 대상 버전에는 포함되지 않는 표시 방식). 외부 웹폰트는 내려받지 않는다.

**빙그레 삼양체 설치:** 글꼴 파일(`BinggraeSamanco.ttf`, `BinggraeSamanco-Bold.ttf`, 각 약 8.7MB)을 `public/fonts/` 에 둔다. 이 파일들은 **라이선스를 확인하기 전에는 Git 에 올리지 않도록** `.gitignore` 에 제외해 두었다(빙그레 서체의 사용·재배포 조건은 제공처에서 확인한다). 파일이 없으면 시스템 고딕으로 대체되며, 서버에 배포할 때도 이 폴더를 함께 복사해야 한다. 글씨체를 더 추가하려면 [src/lib/fonts.ts](src/lib/fonts.ts) 의 `FONT_OPTIONS` 에 항목을 넣는다.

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

처음 한 번 첫 관리자 계정을 환경 변수로 지정한다(사용자가 한 명도 없을 때 서버 시작 시 생성됨). 기본 비밀번호는 없다.

```powershell
cd C:\Temp\real-estate
Copy-Item .env.example .env        # .env 의 ADMIN_INITIAL_PASSWORD= 뒤에 영문+숫자 10자 이상을 적는다
npm run dev
```

또는 PowerShell 환경 변수로 지정한다: `$env:ADMIN_INITIAL_PASSWORD = "초기비밀번호123"; npm run dev`

- UI: <http://127.0.0.1:5273> (Vite), API: `http://127.0.0.1:8787` (로컬 전용, 다른 출처 요청 거부)
- 로그인(`admin` + 위 비밀번호) → 첫 로그인 때 **비밀번호 변경이 강제**된다. 이후 ‘사용자’ 메뉴에서 일반 사용자를 추가한다(9장).
- 화면: ‘내 매물’(목록·상태), 편집(① 매물·사무소 ② 사진(업로드·순서·한 번에 사진 확인) ③ 주변 매물 비교 ④ 검증·승인·내보내기 ⑤ 미리보기(영상 Player + YouTube 제목·설명란 초안)), ‘설정’(AI·계정), ‘사용자’(관리자 전용). 편집 화면 상단의 **‘차단 N’ 알람**(저장하면 배너와 알림도 표시)을 누르면 게시 차단 사유가 카드로 나오고 ‘고치러 가기’로 해당 탭으로 이동한다.
- ‘가상 샘플로 시작’으로 가상 샘플을 내 매물로 복사해 열어 볼 수 있다. 데이터는 `data/app.db`(SQLite)와 `data/users/<사용자>/`(사진·결과 영상)에 저장된다. 이전 버전의 `data/projects/*.json`, `public/local-media/` 는 **자동 이전되지 않는다**(필요하면 편집 화면 ‘더보기 → JSON 입력/보기’로 JSON 을 붙여 넣고 사진을 다시 올린다).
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

**렌더 엔진 (`--engine chrome|fast`, 환경 변수 `RENDER_ENGINE`, 기본 fast):** 앱의 MP4 내보내기 버튼도 이 CLI 를 실행하므로 같은 엔진을 쓴다. 서버에서 방식을 바꾸려면 서버를 시작할 때 `RENDER_ENGINE=chrome` 처럼 지정한다(화면에서 고르는 기능은 없다). 엔진을 따로 지정하지 않은 경우 `fast` 가 실패하면 자동으로 `chrome` 으로 한 번 다시 렌더한다(게시 검증 실패는 다시 시도하지 않는다).
- `chrome`(기존 방식): Remotion 이 프레임마다 Chrome 으로 화면을 그려 캡처한다.
- `fast`(기본): 글씨·카드만 Chrome 이 **정지 화면(투명 PNG)으로 한 번에** 그리고, 사진의 확대·이동·장면 전환·워터마크 합성은 `sharp`, 인코딩과 음악·음성 섞기는 Remotion 에 들어 있는 FFmpeg 가 한다(서버에 FFmpeg 를 따로 설치하지 않는다). 사진은 원본에서 한 번만 고품질로 줄여 두고 프레임마다 소수점 단위로 이동(bicubic)해 움직임이 부드럽고, 미리보기와 같은 계산식([src/lib/fastPlan.ts](src/lib/fastPlan.ts))을 쓴다. 소리는 음량을 -16 LUFS 로 맞추고, 색은 BT.709 로 표시한다. 게시 검증(`planRender`)은 두 엔진이 같다.
- 환경 변수(선택): `RENDER_PRESET`(x264 preset, 기본 medium), `RENDER_ENCODE_THREADS`, `RENDER_FRAME_CONCURRENCY`(동시에 만드는 프레임 수, 기본 1~2), `RENDER_INTERPOLATOR`(사진 이동 보간: `bicubic` 기본 / `bilinear` 는 CPU 를 약 20% 덜 쓰지만 세밀한 질감이 약 15~30% 흐려진다).
- 두 엔진 비교: `powershell -File scripts/measure-render.ps1 -Engine fast|chrome -Out out/x.mp4`(시간·CPU 시간·메모리 최대), `node scripts/compare-videos.mjs a.mp4 b.mp4`(같은 시각 프레임의 차이). 이 PC(12 논리 코어, 다른 프로그램이 CPU 를 쓰는 상태)에서 샘플 영상 49.8초를 잰 값: 기존 엔진 약 247초·CPU 429초·메모리 최대 3.3GB, fast 약 158초·CPU 434초·메모리 최대 1.7GB, 두 영상의 평균 프레임 차이 1~2/255(PSNR 38~41dB). **CPU 시간은 같고 메모리가 절반이며 코어가 많을수록 시간이 줄어든다**는 뜻이다. 서버에서는 직접 재야 한다.

**사진 자막:** 사진 자막은 배지 배경 없이 글씨만, 가운데 정렬(62px)로 나온다.

**영상 소리 (미리보기 탭 → ‘영상 소리’):**
- **배경 음악:** `public/music` 의 mp3/wav/m4a/ogg 중에서 고르고 볼륨을 정한다(기본 18%, 영상 길이만큼 반복하고 처음·끝은 부드럽게 줄임, 음성이 있으면 한 단계 낮춤). 기본으로 들어 있는 `bright-morning.wav`, `calm-evening.wav` 는 **코드로 직접 합성한 단순한 곡**이라(`npm run music` 으로 다시 만들 수 있음) 저작권 문제는 없지만 작곡된 음악 수준은 아니다. 더 좋은 음악은 **사용 권한이 확인된** 파일을 `public/music` 에 넣으면 목록에 나타난다(저작권이 있는 음악은 권한 확인 없이 쓰지 말 것).
- **아나운서 음성:** 화면에 나오는 사실(인트로·사진 라벨/자막·거래 조건·매물 상세·승인된 비교 카드·중개사무소)만 장면별로 짧게 읽는다. 새 문구(우위·확정 표현)를 만들지 않으며, 소재지·사용승인일 등 긴 항목과 괄호 보충 설명은 읽지 않고 화면으로 보여 준다. 목소리는 두 가지다.
  - **내 PC 한국어 음성**(Windows 의 Microsoft Heami 등): 로컬에서만 합성하며 데이터가 밖으로 나가지 않는다. Windows 에서만 되고, 한국어 음성이 설치되어 있어야 한다.
  - **OpenAI 음성**: 사용자 본인의 OpenAI 키로 낭독문(주소·금액·중개사무소명·연락처 포함)을 OpenAI 로 보낸다. 처음 한 번 전송 확인이 필요하다. (사내망에서 api.openai.com 이 막혀 있으면 쓸 수 없다. 이 경로는 모의 테스트만 했고 실제 호출은 확인하지 못했다.)
- **‘음성 만들기’** 를 눌러 장면별 음성을 **미리 합성해 저장**한다. 미리보기와 MP4 렌더 중에는 음성 합성을 호출하지 않는다. 음성은 낭독문+목소리의 해시로 매칭되어, 매물 정보·자막이 바뀐 장면은 소리 없이 나오고 경고가 표시되니 ‘음성 만들기’를 다시 누른다. 음성이 있는 장면은 음성이 끝날 때까지 길이가 늘어나서 영상이 45~55초 권장 길이를 넘을 수 있다(보통 60~70초, Shorts 한도 3분 이내).
- 소리 설정은 승인 대상 버전에 포함되지 않는다(바꿔도 승인이 무효화되지 않음). 음악·음성 파일이 없으면 렌더가 실패하지 않고 그 소리만 빼고 렌더한다.

**사진 장면 연출:** 사진은 화면 전체를 꽉 채우고(`object-fit: cover`, 가로 사진은 좌우가 잘림) 사진마다 확대·축소·좌우·상하·대각 이동 중 하나가 랜덤으로 적용된다([src/lib/motion.ts](src/lib/motion.ts)). 난수는 사진 ID 기반의 고정 시드라 같은 사진 구성이면 미리보기와 MP4 가 항상 같고, 인접한 사진은 같은 모션을 반복하지 않는다. 배율이 이동량보다 항상 커서 가장자리가 비지 않으며, 장면 사이는 12프레임 크로스페이드로 이어진다. 글자·필수표시가 읽히도록 위·아래에 어두운 그라데이션을 깔지만 사진 자체는 보정하지 않는다. 자르는 정도가 크므로 중요한 부분(예: 가로 사진의 양끝)이 잘릴 수 있다는 점을 사진 선택 때 고려한다.

## 7. 검증·승인 규칙 요약

- `validateListingForExport(project)` → `{ blockingErrors, warnings }` ([src/lib/validate.ts](src/lib/validate.ts)). 앱 서버·CLI·Remotion 컴포지션 모두 [src/lib/exportGuard.ts](src/lib/exportGuard.ts) 의 `planRender` 를 거친다.
- 승인 전/차단 사유가 있으면 ‘검토용 · 게시 금지’ 워터마크 미리보기만 가능. 테스트 데이터는 승인과 무관하게 ‘테스트용 · 게시 금지’.
- 승인은 매물·가격·거래 상태·사진·비교 자료·표시 조건의 버전 해시를 기록하며, 하나라도 바뀌면 자동 무효화된다. 계약 완료·의뢰 철회는 게시용 내보내기를 막고 기존 게시물 수정·삭제 확인을 안내한다.
- 비교 기본값(±5㎡, 실거래 90일, 유효 3건, 호가 확인일 7일)은 **법정 기준이 아닌 변경 가능한 앱 기본값**이다. 유효 3건 미만이면 앱에 ‘비교 자료 부족’을 표시하고 기본 영상에서 카드를 생략한다. 상세 규칙은 [docs/kr-listing-ad-rules.md](docs/kr-listing-ad-rules.md) 6장.

## 8. AI 사진 설명 (선택 기능, 기본 꺼짐)

사진별 **영상 자막 초안**(30자 이내 한 문장)과 편집 화면용 설명을 AI가 작성한다. AI는 사진 자막 초안만 만들며 매물 정보·비교 카드·법정 표시사항은 수정하지 못한다. 공급자는 **OpenAI · Google Gemini · Anthropic Claude** 중 사용자가 고르고, **관리자만** 추가로 **OpenAI 호환 API**(8-4)를 설정할 수 있다(공급자 인터페이스 `VisionCaptionProvider` 와 등록 구조는 [server/ai/registry.ts](server/ai/registry.ts)).

> 공급자별 기본 모델 ID(`gpt-5.4-mini`, Gemini·Claude 의 기본값)와 요청 형식은 실제 키로 호출해 확인하지 못했다. 연결 테스트가 실패하면 설정 화면에서 모델 ID 를 계정에서 쓸 수 있는 값으로 바꾼다. **무료 Gemini 키는 입력 데이터가 Google 제품 개선에 쓰일 수 있으므로 실제 매물 사진에 쓰지 말고 가상 샘플로만 시험한다.**

### 8-1. API 키 설정 (사용자별, 화면에서 입력)

API 키는 **로그인한 사용자가 ‘설정 → AI 사진 설명’ 화면에서 직접 입력**한다. 서버가 AES-256-GCM 으로 암호화해 DB 에 저장하며(암호화 키는 서버 환경 변수 `APP_SECRET` 에서 파생), 저장한 뒤에는 화면·API·로그 어디에도 원문을 돌려주지 않는다(‘설정됨/미설정’만 표시). 브라우저 번들·localStorage·프로젝트 JSON·Git 에도 저장하지 않는다. 키는 사용자별로 분리되어 다른 사용자(관리자 포함)가 볼 수 없다.

- 이전 버전의 `OPENAI_API_KEY` 등 **환경 변수 키는 더 이상 사용하지 않는다.**
- 서버 시작 스크립트는 `--use-system-ca` 로 실행되어 Windows 인증서 저장소(사내 TLS 검사 인증서 포함)를 신뢰한다(Node 22.15 이상).
- `.env` 값을 바꾸면 서버를 다시 시작한다. 같은 이름의 `$env:` 값이 있으면 그 값이 `.env` 보다 우선한다.
- `APP_SECRET` 을 바꾸거나 잃어버리면 저장된 키를 복호화할 수 없어 사용자가 다시 입력해야 한다. 개발 환경에서 비워 두면 `data/.dev-app-secret` 이 자동 생성된다.

### 8-2. 앱 설정 위치와 연결 테스트

1. 사이드바 **‘설정’ → ‘AI 사진 설명’**.
2. ‘AI 사진 설명 사용’ 켜기(기본 꺼짐), **AI 공급자** 선택(OpenAI / Google Gemini / Anthropic Claude), **모델 ID**(OpenAI 시작값 `gpt-5.4-mini`, 변경 가능 — 바꾸면 연결 테스트 상태가 초기화된다). 공급자를 바꾸면 모델·연결 테스트·외부 전송 확인이 초기화된다.
3. **API 키 입력란**에 본인 키를 붙여넣고 ‘키 저장’ → 상태가 **설정됨**으로 바뀐다(원문은 다시 표시되지 않음). 그다음 **‘연결 테스트’** — 매물 사진이 아닌 개인정보 없는 도형 이미지 1장으로 인증·이미지 입력·구조화된 응답까지 확인한다. 실패하면 인증 실패 / 모델 오류 / 사용량 제한 / 네트워크 오류 / 시간 초과를 구분해 안내한다.

### 8-3. 사진 한 장 생성

1. ‘사진’ 탭 위쪽의 **‘사진 확인’ 안내문**을 읽고 **한 번만 체크**한다. 영상에 쓰는 모든 사진의 ‘실제 사진·생성형 보정 없음·사용 권한·개인정보(얼굴·우편물·차량번호·도어락) 확인’이 한꺼번에 기록된다(체크를 풀면 전부 확인 전으로 돌아가고, 확인 뒤에 추가·교체한 사진이 있으면 다시 체크해야 한다). 개인정보가 보이는 사진은 ‘영상에 사용’을 해제하거나 가린 사본을 올린다(원본은 변경하지 않는다).
2. 사진의 **‘이 사진을 AI 공급자에 전송 허용’** 을 체크한다 (기본 불허).
3. **‘AI 설명 생성’** → 처음 한 번 전송 내용 안내가 뜨며 **‘확인하고 계속’** 을 눌러야 전송된다(공급자를 바꾸면 다시 확인).
4. 결과는 **초안**으로만 표시된다. ‘편집’으로 고치고, **‘자막에 적용’** 을 눌러야 영상 자막에 반영된다. 이미 직접 쓴 자막이 있으면 덮어쓸지 확인하며, ‘확인 필요’ 초안은 ‘검토했음’을 체크해야 적용된다. 자막이 바뀌면 **기존 승인이 무효**가 되므로 다시 검토·승인한다.
5. ‘다시 생성’은 초안을 새로 만든다. ‘설명 없는 사진 일괄 생성’은 자막·설명·초안이 없고 전송 가능한 사진만(최대 10장, 동시 2건) 처리하며, 실패한 사진만 ‘실패한 사진만 다시 시도’로 재실행할 수 있다.

전송되는 것: 메타데이터(EXIF 위치정보 등)를 제거하고 긴 변 1280px 이하로 줄인 **사본** 1장과 사용자가 고른 공간 라벨(예: 거실)뿐이다. 주소·연락처·매물 JSON·비교 데이터는 보내지 않고, OpenAI 요청은 `store:false`(응답 저장 안 함, 단 공급자의 오남용 감시 로그는 최대 30일 보관될 수 있음), 웹 검색·도구 없이 보낸다. **미리보기와 MP4 렌더에서는 AI를 호출하지 않는다.** 키가 없거나 요청이 실패해도 수동 편집·기존 렌더는 그대로 쓸 수 있다.

### 8-3-1. 매물 메모로 새 매물 시작 (AI 기초 데이터)

‘새 매물 → 매물 메모로 시작’에서 중개사가 적은 메모(예: `엠베시애비뉴빌 동빙고동1-70 302호 / 전용 68평 / 방4화3 / 주차2대 / (월세: 보증금2억/1200)/즉시입주 / 관리비 50만원`)를 붙여 넣으면 AI 가 항목별 **초안**을 만든다.

- **전송 내용과 동의:** 메모의 주소·금액이 선택한 공급자로 전송된다(최대 3,000자). 사진 전송 확인과 **별개의 ‘매물 메모 전송’ 확인**을 처음 한 번(공급자를 바꾸면 다시) 받는다. 전화번호·이메일은 자동으로 지우고 보내며, 사진·다른 매물 정보는 보내지 않는다. 메모 원문은 서버·프로젝트에 저장하지 않는다.
- **초안일 뿐이다:** 결과는 항목별 표(메모 근거 인용, ‘메모 그대로 / 환산 / AI 추정’ 배지)로 보여 주고, 사용자가 체크한 항목만 새 매물에 들어간다. 메모에 없는 시·도/시·군·구(AI 추정), 즉시입주, 전용 여부가 불명확한 평수, 원문과 금액이 안 맞는 항목은 기본으로 체크되지 않는다.
- **코드로 다시 검산:** 금액(‘3천3백’, ‘2억’ 등)과 평→㎡ 환산(1평=3.3058㎡)은 모델 값에 의존하지 않고 코드가 원문과 대조한다. ‘전용 68평’은 224.79㎡로 환산되지만 평수는 공급면적일 수 있어 확인 안내를 붙인다.
- **자동으로 채우지 않는 것:** 층·호수(‘302호’로 층을 추정하지 않음), 중개의뢰 확인, 거래 가능 상태, 사무소 정보, 승인, 관리비 비목·정액 여부. 한 매물에는 하나의 거래 형태만 입력할 수 있어 메모에 여러 조건(월세·연세·‘렌트’ 등)이 있으면 첫 지원 조건만 제안하고 나머지는 ‘항목에 넣지 못한 메모’로 보여 주며, 체크하면 새 매물의 **‘매물 메모’(내부 참고용)** 로 저장된다(편집 화면 매물 탭에서 수정 가능). 이 메모는 영상·설명란·승인 버전에 쓰이지 않으며, 영상에 넣으려면 ‘자막 문구’에 직접 옮겨 적는다(우위·미확인 문구는 검증에서 차단). 메모에 유형 낱말(오피스텔·빌라·상가·토지 등)이 있으면 ‘매물 유형’도 제안한다(이름으로 짐작한 유형은 ‘AI 추정’으로 기본 해제).

### 8-3-2. 사진 AI 분석 (공간 라벨 + 자막 초안 + 메모 사실)

‘사진 → 사진 AI 분석’은 사진별로 **공간 라벨 제안**(거실·주방·침실·욕실·현관·발코니·드레스룸·기타 실내)과 자막·설명 초안을 한 번에 만든다.

- 라벨은 초안으로만 저장되고 ‘AI 라벨 적용’이나 ‘AI 초안 일괄 적용’을 눌러야 바뀐다. 사용자가 이미 정한 라벨(기타 실내가 아닌 값)과 직접 쓴 자막은 일괄 적용이 덮어쓰지 않는다. ‘확인 필요’ 초안은 일괄 적용에서 제외되어 사진별로 검토한다.
- 메모를 AI 로 정리해 시작한 매물은 사진 관련 사실(‘욕실 3개’, ‘방 4개’ 등 메모의 사실)이 저장되어, 해당 공간 사진을 분석할 때 **그 공간의 사실만** 함께 보낸다(주소·가격·연락처는 보내지 않음). 모델이 사용한 사실은 ‘메모 기재 사용’으로 표시되고 사진으로 확인된 사실이 아니므로 항상 ‘확인 필요’가 된다. 목록에 없는 문장은 버린다.
- 자막·라벨이 바뀌면 기존 게시 승인은 무효가 된다.

### 8-4. OpenAI 호환 API (관리자 전용)

OpenAI SDK 호환 **Chat Completions** 형식(`POST {베이스 URL}/chat/completions`, `Authorization: Bearer <키>`)을 쓰는 사내·사설 게이트웨이는 **관리자 계정만** 설정할 수 있다(일반 사용자 화면에는 나타나지 않고 서버도 거부한다).

1. 관리자로 로그인 → ‘설정’ 아래쪽 **‘OpenAI 호환 API’** 카드에 베이스 URL(https 만 허용, 예: `https://gateway.example.com/api/v2`), 표시 이름, JSON 모드(게이트웨이가 `response_format` 을 거부하면 `prompt`)를 입력하고 ‘호환 API 설정 저장’.
2. 저장하면 공급자 목록에 ‘표시 이름 (관리자 전용)’ 이 생기고 키 입력란이 나타난다. 키를 저장하고 그 공급자를 선택해 연결 테스트를 한다.

- 요청에는 처리한 사진 1장과 공간 라벨만 들어가고 `store`·도구 파라미터는 보내지 않는다. 보관·로그·학습 정책은 게이트웨이 운영 주체의 정책을 따른다. 응답은 Zod 로 다시 검증한다.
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
| API 키가 설정되지 않았습니다 | ‘설정 → AI 사진 설명’ 에서 선택한 공급자의 키를 입력·저장 (환경 변수 키는 사용하지 않음) |
| 인증에 실패했습니다 | 키 오타·폐기 여부, 프로젝트의 모델 사용 권한 확인 |
| 모델을 사용할 수 없습니다 | 설정의 모델 ID 확인(계정에서 쓸 수 있는 모델로 변경) 후 연결 테스트 |
| 사용량 제한에 도달했습니다 | 잠시 후 재시도, 요청 한도·결제 한도 확인 |
| 네트워크 오류 / 시간 초과 | 인터넷·프록시·방화벽 확인 후 재시도. 사내망이면 8-5 (`AI_PAC_URL`). `SELF_SIGNED_CERT_IN_CHAIN` 등 인증서 오류는 `npm run dev` 로 시작했는지(`--use-system-ca`) 확인 |
| 모델 응답이 요구한 형식과 달라 사용할 수 없습니다 | 다시 생성하거나 직접 작성 (자막은 공백 포함 30자 이하 한 문장이어야 함) |
| 외부 전송 조건을 충족하지 않습니다 | ‘사진 확인’ 체크, ‘검토 끝난 사진 전송 허용’ 확인 |
| 확인 필요 초안 | 사진과 대조해 ‘검토했음’ 체크 후 적용하거나 직접 수정 |

### 8-7. 검증 방법: 모의 테스트와 실호출은 다르다

- **모의 테스트(자동)**: `npm test` 는 공급자 호출(fetch)을 모의 처리한다. 키·네트워크 없이 키 미설정, 잘못된 모델, 타임아웃, 잘못된 JSON, 수동 설명 보존, 교체된 사진의 응답 폐기, 동의 없는 전송 차단, 자막 변경 후 승인 무효화 등을 검증한다. 이는 **실제 OpenAI 호출이 성공했다는 뜻이 아니다.**
- **화면 흐름 확인(키 없이, 로컬 모의 서버)**: 개발 전용 모의 서버로 OpenAI 공급자의 UI 흐름만 확인할 수 있다 (실제 OpenAI 아님, `NODE_ENV=production` 에서는 무시됨). 키 입력란에는 아무 문자열(`mock-not-real`)을 저장한다.
  ```powershell
  npm run mock:openai                 # 창 1: 로컬 모의 서버 (MOCK_MODE=auth|rate|model|badjson|slow 로 오류도 재현)
  $env:OPENAI_RESPONSES_URL_LOCAL_TEST = "http://127.0.0.1:8799/v1/responses"   # 루프백 주소만 허용됨
  npm run dev                         # 창 2 → 설정에서 OpenAI 키 입력란에 mock-not-real 저장
  ```
- **실호출 확인 절차**: ① 설정 화면에서 실제 키 저장 → ② AI 켜기 → ③ ‘연결 테스트’ 성공 확인(테스트 이미지만 전송) → ④ 가상 샘플 사진에 ‘전송 허용’을 체크하고 1장 생성 → ⑤ 초안 형식(30자 이내, 한국어)과 `needsReview` 를 사람이 확인. 실제 매물 사진은 개인정보 검토와 전송 허용을 마친 뒤에만 사용한다.

## 9. 사용자·관리자·매물 상태

- **로그인:** 아이디(영문 소문자·숫자·`.`·`_`·`-`, 3~32자)와 비밀번호(영문+숫자 10자 이상). 세션은 HttpOnly 쿠키이며 7일 미사용 또는 30일 후 만료된다. 같은 아이디·접속지에서 5회 실패하면 15분간 로그인이 잠긴다. 비밀번호는 scrypt 로 해시해 저장한다.
- **관리자(admin):** 사이드바 ‘사용자’ 에서 계정 추가(임시 비밀번호 발급 — 사용자는 첫 로그인 때 변경해야 함), 역할 변경, 비활성화/활성화, 임시 비밀번호 재발급을 한다. 마지막 관리자와 본인 계정은 비활성화·강등할 수 없다. **관리자도 다른 사용자의 매물·사진·API 키는 볼 수 없다**(매물 개수만 표시).
- **내 매물:** 사용자는 본인이 만든 매물만 본다(다른 사용자의 매물 주소로 접근하면 404). 매물별 작업 상태는 **저장 · 진행중 · 완료 · 삭제** 이며 목록 또는 편집 화면에서 바꾼다. ‘삭제’는 휴지통(복원 가능)이고, 삭제 상태에서만 ‘영구 삭제’(사진·결과 영상 포함)가 가능하다. 작업 상태는 승인·검증과 별개이며 ‘완료’로 바꿔도 게시용 검증은 그대로 적용된다.
- **AI 공급자:** 사용자마다 OpenAI / Gemini / Claude 중 선택하고 본인 키를 입력한다(8장). 관리자만 OpenAI 호환 API 를 추가로 설정한다.
- 사진 저장 한도는 사용자당 기본 500MB(`MAX_USER_MEDIA_MB`). 사진은 로그인한 소유자만 `/api/media/…` 로 볼 수 있다.

## 10. 서버 배포 (Cafe24 안내)

> **Cafe24 ‘뉴아우토반’ 호스팅은 PHP/MariaDB 공유 호스팅이라 이 앱(Node.js + Chrome 기반 Remotion 렌더)을 실행할 수 없다.** 관리자 권한이 있는 가상 서버(**Cafe24 ‘이지업 서버호스팅’**, Node.js VPS 호스팅, 일반 VPS/클라우드)를 사용한다. 영상 렌더는 CPU·메모리를 많이 쓰므로 메모리 4GB 이상을 권장하고, 2GB 서버는 아래 ‘EASY A(1CPU 2GB) 로 시작할 때’ 를 따른다. 상품 사양·요금은 신청 전에 Cafe24 에서 직접 확인한다(이지업은 서버가 일본에 있고, 서비스 만료 7일 뒤 데이터가 삭제되며, 백업 책임은 사용자에게 있다).

Linux VPS 기준 개요 (Node.js 22.15 이상, 렌더용 브라우저, 한글 폰트(예: Noto Sans KR) 설치 필요):

**EASY A(1CPU 2GB) 로 시작할 때** (OS 는 Ubuntu 24.04 권장). 이 앱의 fast 엔진은 샘플 영상 49.8초 렌더에 메모리를 최대 약 1.7GB 쓰므로(위 렌더 엔진 항목의 측정값) 2GB 서버에서는 렌더 중 메모리가 부족할 수 있다. 렌더가 강제 종료되는 것을 막는 안전장치로 스왑을 만들고, 렌더 동시 실행을 1개로 둔다. 1코어라 같은 길이 영상에 7분 이상 걸릴 수 있다(CPU 시간 434초 기준 추정이므로 서버에서 직접 잰다). 스왑을 자주 쓰는 상태가 계속되면 4GB 이상(EASY B)으로 올린다.

```bash
free -h && swapon --show                      # 스왑이 이미 있는지 확인 (없으면 아래 진행)
sudo fallocate -l 4G /swapfile                # 2GB 로 하려면 2G. 실패하면: sudo dd if=/dev/zero of=/swapfile bs=1M count=4096
sudo chmod 600 /swapfile                      # root 만 읽고 쓰기 (필수)
sudo mkswap /swapfile && sudo swapon /swapfile
echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab   # 재부팅 후에도 유지. 한 번만 실행한다(중복 등록 방지)
echo 'vm.swappiness=10' | sudo tee /etc/sysctl.d/99-swap.conf && sudo sysctl --system   # 선택: 메모리가 부족할 때 위주로 사용
free -h                                       # Swap 이 4.0Gi 인지 확인
```

디스크(50GB) 여유는 `df -h` 로 확인한다. `.env` 에는 `RENDER_CONCURRENCY=1` 을 둔다(기본값도 1).

**렌더용 브라우저 (둘 중 하나):** 브라우저는 `BROWSER_EXECUTABLE` → Windows 기본 설치 경로의 Chrome/Edge → Remotion 의 Chrome Headless Shell 다운로드 순서로 찾는다. Linux 에는 Windows 경로가 없으므로 아래 A 또는 B 를 쓴다.

- **A (권장) Chrome Headless Shell:** `BROWSER_EXECUTABLE` 을 비워 두면 첫 렌더 때 Remotion 이 내려받는다. 미리 받으려면 `npm ci` 후 `npx remotion browser ensure`. 실행에 필요한 라이브러리(Ubuntu/Debian 예):
  ```bash
  sudo apt install -y libnss3 libdbus-1-3 libatk1.0-0 libatk-bridge2.0-0 libgbm-dev \
    libasound2 libxrandr2 libxkbcommon-dev libxfixes3 libxcomposite1 libxdamage1 \
    libpango-1.0-0 libcairo2 libcups2 fonts-noto-cjk
  ```
  (Ubuntu 24.04 이상은 `libasound2` 대신 `libasound2t64`)
- **B Google Chrome 직접 설치:** 공식 `.deb`(`google-chrome-stable_current_amd64.deb`)를 설치하고 `.env` 에 `BROWSER_EXECUTABLE=/usr/bin/google-chrome` 을 지정한다. Ubuntu 의 `apt install chromium` 은 snap 패키지라 샌드박스 때문에 렌더가 실패할 수 있어 권장하지 않는다.

1. 소스를 서버에 두고 `npm ci` → `npm run build`(`dist/app` 생성).
2. 환경 변수(`.env` 파일 권한 600):
   ```
   NODE_ENV=production
   APP_ORIGIN=https://shorts.example.com     # 공개 주소 (Host/Origin 검증)
   APP_SECRET=<32자 이상 무작위 문자열>        # API 키 암호화용. DB 와 따로 백업
   ADMIN_USERNAME=admin
   ADMIN_INITIAL_PASSWORD=<임시 비밀번호>      # 첫 기동 때만 사용, 첫 로그인에서 변경
   TRUST_PROXY=1                              # Nginx 뒤에서만
   HOST=127.0.0.1
   PORT=8787
   DATA_DIR=/var/lib/real-estate
   # BROWSER_EXECUTABLE=/usr/bin/google-chrome # 위 B 방식일 때만. A 방식은 비워 둔다
   ```
3. PM2 로 상시 실행: `pm2 start npm --name real-estate -- run start` (`npm run start` 는 정적 파일 `dist/app` 과 API 를 한 포트에서 서빙한다). 재부팅 후 자동 시작: `pm2 save` 후 `pm2 startup` 이 출력하는 명령을 실행한다. 호스팅 패키지가 만든 샘플 앱이 있으면 PM2 목록(`pm2 ls`)에서 지운다(`pm2 delete <이름>`).
4. Nginx 리버스 프록시 + HTTPS(Let’s Encrypt 등). 화면(`dist/app`)과 API 를 모두 이 앱이 서빙하므로 `/` 전체를 프록시한다(`/api/` 만 프록시하는 샘플 설정이면 바꾼다). 운영에서는 쿠키에 `Secure`, 응답에 HSTS·CSP 가 붙는다. 영상 업로드·다운로드를 위해 `client_max_body_size` 를 넉넉히 설정한다. 예:
   ```nginx
   server {
     listen 80;
     server_name shorts.example.com;          # APP_ORIGIN 의 도메인
     client_max_body_size 200m;
     location / {
       proxy_pass http://127.0.0.1:8787;
       proxy_set_header Host $host;
       proxy_set_header X-Forwarded-For $remote_addr;
       proxy_set_header X-Forwarded-Proto $scheme;
       proxy_read_timeout 300s;
     }
   }
   ```
   저장 후 `sudo nginx -t && sudo systemctl reload nginx`, HTTPS 는 `sudo certbot --nginx -d shorts.example.com` 으로 적용한다(certbot 설치 필요, 도메인이 서버 IP 를 가리켜야 한다). Cafe24 가 SSL 을 설치해 주는 서비스는 유료다.
5. 백업: `DATA_DIR`(특히 `app.db`, `users/`)과 `APP_SECRET`.

- 운영 모드는 `APP_ORIGIN`·`APP_SECRET` 이 없으면 시작하지 않는다.
- Linux 서버에서 `npm run start` 의 `--use-system-ca` 는 무해하다. 사내망(PAC) 설정은 필요 없으면 비워 둔다.
- 이 프로그램 외에 서버 OS 보안 업데이트, 방화벽, 로그 관리, 개인정보 처리 방침 등 운영 책임은 운영자에게 있다. 사진은 서버 디스크에 저장되므로 개인정보(주소·사진) 처리 기준을 확인한다.
- UI 템플릿은 공식 shadcn/ui(MIT) 패턴을 직접 구현했다. shadcn.io 의 유료(Pro) 블록은 사용하지 않았으며([THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)), 상업 서비스에 shadcn.io 의 별도 템플릿을 쓰려면 해당 사이트의 라이선스를 확인한다.

## 11. YouTube Shorts 게시 (선택, 비공개 업로드)

승인된 매물의 **게시용 MP4** 를 사용자 본인의 YouTube 채널에 **항상 비공개(private)로** 올린다. 공개 전환은 YouTube Studio 에서 사람이 직접 한다. 앱은 광고의 적법성·YouTube 정책 적합성을 보증하지 않는다.

### 11-1. 준비 (관리자, 서버에 한 번)
1. [Google Cloud 콘솔](https://console.cloud.google.com/)에서 프로젝트를 만들고 **YouTube Data API v3** 를 사용 설정한다.
2. ‘OAuth 동의 화면’을 구성한다. 사용자 유형 ‘외부’, 범위 `https://www.googleapis.com/auth/youtube`(업로드·비공개 전환·삭제에 필요). 게시 인원이 소수이면 앱을 ‘테스트’ 상태로 두고 **테스트 사용자**에 사용자 구글 계정을 추가한다. 테스트 상태에서는 연결(갱신 토큰)이 약 7일 뒤 만료되어 다시 연결해야 할 수 있다. ‘프로덕션’으로 게시하면 만료는 없어지지만 미인증 앱 경고가 표시된다(범위가 민감 범위라 정식 공개에는 Google 의 앱 인증이 필요할 수 있음). 최신 조건은 Google 문서를 확인한다.
3. ‘사용자 인증 정보’에서 **OAuth 클라이언트 ID(웹 애플리케이션)** 를 만들고, **승인된 리디렉션 URI** 에 앱 ‘설정 → YouTube 채널 연결’ 카드에 표시되는 주소를 등록한다 (개발: `http://127.0.0.1:5273/api/youtube/callback`, 운영: `https://내도메인/api/youtube/callback`).
4. `.env` 에 `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` 을 적고 서버를 다시 시작한다 (`.env.example` 참고). 비밀 값은 Git 에 올리지 않는다.

### 11-2. 사용 (각 사용자)
1. ‘설정 → YouTube 채널 연결 → 내 YouTube 채널 연결’ → Google 로그인·권한 허용. 연결 정보(갱신 토큰)는 서버에 암호화해 저장하며 화면·API 로는 내려가지 않는다.
2. 매물을 승인하고 ‘검증·승인·내보내기’에서 **게시용 MP4 내보내기**를 한다.
3. 같은 화면 아래 ‘YouTube Shorts 게시’에서 ‘비공개로 YouTube에 업로드’ → 확인 체크 후 업로드. 제목·설명은 승인된 같은 데이터로 서버가 만들며(끝에 `#Shorts` 추가) 사용자가 바꿀 수 없다.
4. YouTube Studio 에서 영상·제목·설명을 확인한 뒤 직접 공개로 전환한다.

### 11-3. 업로드가 막히는 경우
승인 전·테스트 데이터·검증 차단(예: 계약 완료), 채널 미연결, **게시용 렌더 이후 매물 정보가 바뀐 경우**(다시 내보내야 함), 설명란이 YouTube 한도(5,000바이트)를 넘는 경우, 자동 생성 문구에 금지 표현이 있는 경우, 삭제 상태 매물. 사유는 화면에 목록으로 나온다.

### 11-4. 게시 이후 관리
- 게시 후 가격·사진·거래 상태·비교 자료·조건이 바뀌면 기존 영상에 ‘수정·삭제 확인 필요’가 표시된다. 계약 완료·의뢰 철회 상태에서 올린 영상이 남아 있으면 담당자 확인 문구가 표시된다.
- ‘비공개로 되돌리기’와 ‘영상 삭제’(되돌릴 수 없음)를 앱에서 할 수 있다. YouTube 에 영상이 남아 있는 매물은 영구 삭제할 수 없다. 사용자가 Studio 에서 공개로 바꾼 상태는 앱이 알 수 없다.
- 채널 연결을 해제하면 Google 에 권한 취소를 요청한다. 구글 계정의 ‘서드파티 앱 액세스’에서도 직접 제거할 수 있다.

### 11-5. 한도·주의
- 업로드는 프로젝트 기본 한도(문서 기준 일 100건 수준)에 따르며, 한도 초과·권한 만료·네트워크 오류는 구분해 안내한다. 한도는 Google 정책에 따라 바뀔 수 있으니 [공식 문서](https://developers.google.com/youtube/v3/guides/quota_and_compliance_audits)를 확인한다.
- 사내망에서는 AI 호출과 같은 PAC/프록시 설정(8-5)을 사용한다.
- **실제 Google 계정으로는 아직 업로드를 확인하지 못했다.** 자동 테스트는 Google 호출을 모의 처리한다. 처음에는 가상 샘플이 아닌 실제 승인 매물이 필요하므로, 개인 테스트 채널로 한 건을 비공개 업로드해 보고 삭제하는 절차를 권한다.

## 12. 폴더 구조

```
src/lib/            스키마, 검증, 승인, 비교 엔진·카드, CSV 가져오기, 스토리보드, YouTube 초안, 앱 공용 타입(app-types)
src/lib/ai/         AI 사진 설명 공통 로직 (응답 스키마, 초안·자막 적용 규칙, 일괄 실행)
src/remotion/       Remotion 컴포지션 (ListingShort)
src/app/            React UI (Vite, Tailwind v4 + shadcn/ui): pages/, components/ui/, 편집 탭
src/render/         Remotion 번들·렌더 공통 모듈
server/             API 서버: 인증(auth)·DB(db, SQLite)·키 금고(vault)·프로젝트(projects)·HTTP 보안(http)
server/ai/          공급자(OpenAI·Gemini·Claude·호환)·레지스트리·설정·사진 처리·서비스
scripts/            render / import-molit / make-samples / stills / mock-openai (+ CLI 가드 테스트)
samples/, public/sample-media/   가상 샘플
docs/               광고 규칙 정리
```
