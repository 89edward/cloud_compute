# 작업 폴더 크기 — 무엇이 1GB를 차지하는가

> 측정 2026-12-03 · Windows 10 x64 · Node 20
> 지시서 `사이트파일경량화.md` U-0 의 "고치기 전" 기록이다.

## 어떻게 쟀나

폴더를 받아 압축을 푼 직후에는 **ZIP 안에 `node_modules` 가 없다.** 받은 ZIP 자체는
약 170KB 다. 크기는 `start.cmd` 를 처음 실행할 때 `npm install` 이 패키지를 받으면서
생긴다. 그래서 "폴더 크기"는 **첫 실행을 마친 뒤의 크기**를 말한다.

```
압축 푼 직후        : 약 0.2MB  (지침 파일 + 브릿지 소스 + references)
start.cmd 첫 실행 뒤 : 1.1GB
```

AI 세 개를 연결해도 이 값은 거의 변하지 않는다. Claude Code · Codex 어댑터는
`npm install` 단계에서 이미 받아지고, Antigravity 는 `agy acp` 로 PC 에 설치된
프로그램을 부르기 때문에 폴더에 쌓이지 않는다. **1.1GB 는 연결 때문이 아니라
첫 설치 때문에 생긴다.**

## 폴더별 크기 (큰 순서)

```
acp-term/node_modules                      1.1GB
├─ @openai                                 524MB   codex-acp 가 끌고 오는 것
├─ @anthropic-ai                           417MB   claude-agent-acp 가 끌고 오는 것
├─ node-pty                                 64MB   터미널 탭용 PTY
│  └─ prebuilds/                            58MB   win32-x64 30MB · win32-arm64 28MB · darwin 0.2MB
├─ pdfjs-dist                               38MB   업로드한 PDF 에서 글자 뽑기
├─ @napi-rs/canvas-win32-x64-msvc           37MB   pdfjs-dist 의 선택 의존성 (그림 그리기용)
├─ @agentclientprotocol                     18MB   sdk 5.5MB · codex-acp 7.7MB · claude-agent-acp 4.4MB
├─ zod                                       7.7MB
└─ 그 밖                                     약 10MB

acp-term/vendor                             396KB   xterm · marked · DOMPurify (화면용)
acp-term/*.js                               104KB   브릿지 소스
```

## 읽는 법

**1. 94%가 어댑터 두 개의 의존성이다.** `@openai` + `@anthropic-ai` = 941MB.
`@agentclientprotocol/codex-acp` 와 `claude-agent-acp` 자체는 합쳐서 12MB 밖에
안 되는데, 그것들이 각 회사의 공식 SDK 전체를 끌고 온다.

**2. 이 941MB 는 폴더마다 똑같이 생긴다.** 폴더를 세 개 만들면 PC 에 같은 내용이
세 벌 깔린다. 어댑터는 폴더와 상관없는 "PC 에 설치된 프로그램"에 가까우므로
폴더 안에 둘 이유가 없다.

**3. node-pty 의 58MB 는 대부분 안 쓰는 플랫폼용이다.** win32-arm64(28MB) 와
darwin(0.2MB) 은 일반 Windows PC 에서 절대 안 쓰인다.

**4. pdfjs-dist 가 `@napi-rs/canvas`(37MB)를 함께 끌고 온다.** 우리는 PDF 에서
글자만 뽑고 그림은 그리지 않으므로 이 37MB 는 전부 낭비다.

## 줄이는 방향 (U-2)

| 대상 | 지금 | 바꾼 뒤 | 방법 |
|---|---|---|---|
| 어댑터 2개 + 의존성 | 953MB (폴더마다) | **0** (폴더) / PC 에 한 벌 | `%LOCALAPPDATA%\AgentFolderMaker\adapters\` 로 옮긴다 |
| pdfjs-dist + canvas | 75MB (폴더마다) | **0** (폴더) / PC 에 한 벌 | 같은 공용 위치. `--omit=optional` 로 canvas 는 받지 않는다 |
| node-pty | 64MB | 약 36MB | 지금 PC 플랫폼 외의 prebuilds 를 지운다 |
| 화면 파일 · vendor | 396KB | **0** | U-1 에서 사이트로 옮긴다 |
| ACP SDK + zod + ws | 14MB | 14MB | 그대로 둔다 |

예상 결과는 **약 50MB** 로, 목표 65MB 안에 들어온다.

바꾼 뒤의 실측값은 U-2 를 마친 뒤 아래에 덧붙인다.

## 바꾼 뒤 (U-2 완료)

> 측정 2026-12-03 · 같은 PC · 받은 ZIP 의 `acp-term/` 을 빈 폴더에 풀고
> `npm install --no-audit --no-fund` 한 직후를 쟀다. 참고 자료(`references/`)와
> 대화 기록(`.chat/`)은 제외다.

```
압축 푼 직후        : 약 0.2MB
start.cmd 첫 실행 뒤 : 46.0MB     (목표 65MB 이하 · 통과)
```

폴더별:

```
acp-term/node_modules                       45.8MB
├─ node-pty                                 34.4MB   터미널 탭용 PTY
│  └─ prebuilds/win32-x64                   29.7MB   이 PC 것만 남겼다
├─ zod                                       5.9MB   ACP SDK 가 쓴다
├─ @agentclientprotocol/sdk                  5.0MB
├─ node-addon-api                            0.4MB
└─ ws                                        0.2MB

acp-term/*.js + package.json + start.cmd     0.2MB
```

AI 세 개를 다 연결한 뒤에도 **이 값은 그대로다.** 어댑터는 폴더가 아니라
`%LOCALAPPDATA%\AgentFolderMaker\adapters\` 에 받기 때문이다. 첫 PDF 를 채팅창에
올릴 때 받는 pdfjs 도 같은 자리로 간다.

| 대상 | 전 | 후 | 어떻게 |
|---|---|---|---|
| 어댑터 2개 + 의존성 | 953MB | **0** (폴더) | `packages.js` 가 PC 공용 자리에 한 번만 받는다 |
| pdfjs-dist + canvas | 75MB | **0** (폴더) | 같은 자리. 첫 PDF 를 올릴 때 받는다 |
| node-pty | 62.6MB | 34.4MB | `trim.js` (postinstall) 가 다른 플랫폼 바이너리를 지운다 |
| 화면 파일 · vendor | 396KB | **0** | U-1 에서 사이트로 옮겼다 |
| ACP SDK + zod + ws | 11MB | 11MB | 그대로 |
| **합계** | **1.1GB** | **46.0MB** | |

### 두 번째 폴더부터

PC 공용 자리에 이미 어댑터가 있으므로 **설치 없이 바로 연결된다.** 그 자리를
지우면 다음 실행 때 다시 받는다 (`packages.ensure`). 받지 못하면 예전처럼
`npx -y` 로 띄운다.

#### 실제로 재 봤다 (2026-12-03)

운영 사이트에서 폴더를 **두 개 따로 받아** 같은 PC 에서 차례로 돌렸다. 공용 자리
(`%LOCALAPPDATA%\AgentFolderMaker\adapters`)는 시작할 때 없었다.

| 한 일 | 걸린 시간 | 그 뒤 폴더 크기 |
|---|---|---|
| 첫 폴더 `npm install` (postinstall 의 `trim.js` 포함) | 3.7초 | **46.0MB** |
| 첫 폴더에서 어댑터 받기 (`claude-agent-acp`) | 11.6초 | **46.0MB** (그대로) |
| 두 번째 폴더 `npm install` | 3.2초 | **46.0MB** |
| 두 번째 폴더에서 어댑터 찾기 | **0.00초** (안 받음) | **46.0MB** |
| 공용 자리를 치운 뒤 다시 받기 | 8.9초 | **46.0MB** |

읽는 법:

- `trim.js` 가 `removed 3 unused prebuild(s), keeping win32-x64` 를 찍었다. 다른
  플랫폼 PTY 바이너리가 실제로 지워진다.
- 어댑터는 **439.7MB** 다. 그게 폴더 안이 아니라 공용 자리로 갔기 때문에 폴더는
  어댑터를 받은 뒤에도 46.0MB 그대로다. 폴더 안에 `.adapters` 는 생기지 않는다.
- 두 번째 폴더는 **설치를 기다리지 않는다.** `ensure` 가 진행 알림조차 부르지
  않고 공용 자리를 그대로 쓴다.
- 공용 자리를 치우면 `ensure` 가 다시 받는다. 지워도 괜찮다는 README 의 말이 맞다.
- 폴더 두 개를 합쳐도 46.0 × 2 + 439.7 = **531.7MB** 다. U-2 전이었다면 폴더마다
  어댑터가 따로 들어가 약 971MB 였다.

### 테스트로 지키는 것

`tests/test_packaging.py` 의 `test_the_folder_stays_under_65mb_after_the_first_run`
이 폴더에 남는 패키지가 세 개(ACP SDK · ws · node-pty)뿐인지, `postinstall` 이
걸려 있는지, 설치 자리가 폴더 밖인지를 본다. 무거운 패키지를 다시 `package.json`
에 넣으면 그 테스트가 떨어진다.
