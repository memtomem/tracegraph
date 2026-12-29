# Tracegraph handoff

## 현재 전달 상태 — 2026-12-29, `402e008` 위의 0.13.0 준비 기준 (Asia/Seoul)

0.12.0(`382eba1`) 뒤의 변경을 0.13.0으로 묶었다. **아직 태그와 배포 전이다.**

| PR | merge | 내용 |
| --- | --- | --- |
| #252 | `e31c421` | 0.12.0 배포 기록(문서만) |
| #250 | `d7f76ea` | #248: 임시 경로 길이에 따라 실패하던 테스트 수정(테스트만) |
| #251 | `e75f3c7` | #243: `check`·`summarize`가 값을 모르는 필드를 match가 실제로 가능할 때만 센다 |
| #254 | `ee11bc7` | #242: step이 빠졌을 수 있는 capture gap을 모든 보기가 알린다 |
| #255 | `886e757` | #249: CLI 테스트가 임시 경로 길이에 기대지 않게 한다(테스트만) |
| #257 | `8139942` | #256: step이 빠졌을 수 있으면 `analyze --baseline`이 개수·토큰·비용·시간 차이를 내지 않는다 |
| #258 | `cabd8df` | #253: macOS가 `/dev/fd`를 잘못 보고해도 입력 덮어쓰기를 막는다 |
| #259 | `e49cce1` | #205: `check --rule run-complete`와 artifact schema 10(`schedule_graph.pending_tasks`) |
| #262 | `9594806` | #260: `/DEV/fd/N` 같은 표기로도 입력을 덮어쓰지 못하게 한다 |
| #263 | `402e008` | #261: resume이 시작하지 않을 task를 `scheduled` step으로 만들지 않는다. 새 gap `langgraph.untriggered_task` |

- **0.13.0은 minor다.** 새 규칙 `run-complete`, artifact schema 10, 새 capture gap이 있고 `check`의 답이 바뀔 수 있다. report와
  review-candidate의 schema 버전, `pyproject.toml`의 의존성 범위는 0.12.0과 같다.
- **#261까지 기다린 것은 소유자 결정이다(2026-12-27).** #205와 #261이 모두 `ingest --graph` artifact의 digest를 바꾸므로, 한 번에
  내면 사용자가 다시 ingest하는 일도 한 번이다.
- **업그레이드 주의**는 `CHANGELOG.md` `## 0.13.0`의 "Before you upgrade"에 있다. PyPI의 0.12.0과 이 base를 나란히 설치해 확인했다.
- **다음 단계:** 준비 PR 병합, merge 커밋의 `tests` 통과, `test-v0.13.0` 리허설, `v0.13.0` 배포(`docs/releasing.md`). 배포 뒤 이 절에 결과를 적는다.

### 검증 증거

| 항목 | 결과 |
| --- | --- |
| 전체 스위트 | 준비 PR의 작업 트리(`402e008` + 버전·문서)에서 4427 passed, 20 skipped(macOS, 3.12, 파일을 8개로 나눠 동시에, `perf`는 따로 실행). 그 뒤에는 문서 문구만 바꿨다 |
| 0.12.0과 비교 | 무작위 trace 3000쌍에서 `PASS`·`FAIL`이던 답이 바뀐 경우 0건(#260·#261 병합 전 `e49cce1`에서 측정) |
| 리뷰 | 변경 기록은 Codex 3라운드(지적 6건, 5건, 4건). 모두 문구였고, 릴리스가 만들지 않는 손으로 고친 artifact에 대한 1건을 빼고 고쳤다 |

### 남은 결정과 후속 항목

1. **열린 이슈 2개(2026-12-29).** #264(Python 3.13 이상, 긴 작업 디렉터리에서 `summarize --out link/..`가 입력을 덮어쓸 수 있다. 0.12.0에도
   있던 문제다), #265(macOS에서 `analyze /DEV/fd/N`이 다시 읽을 수 없는 명령을 제안한다. 덮어쓰기는 없다). 둘 다 0.13.0에 넣지 않았다.
2. **`meteorjson` 유지보수 기한**과 **`LadybugStore`를 직접 호출할 때의 서로게이트**는 아래 0.12.0 절의 항목 2·3과 같다.

---

## 이전 전달 상태 — 2026-12-26, `382eba1`(v0.12.0) 기준 (Asia/Seoul)

0.11.0(`a1a13cf`) 뒤의 변경을 0.12.0으로 묶었다. #234까지의 PR은 아래 0.11.0 절의 표에 있고, 그 뒤에 착지한 것은 다음과 같다.

| PR | merge | 내용 |
| --- | --- | --- |
| #237 | `b6b39d2` | 0.11.0 뒤 변경 기록(문서만) |
| #239 | `e7687fa` | Claude Code quick start와 Collector 설정 `examples/otel-collector-claude-code.yaml` |
| #241 | `0118b6b` | #216: 부호 있는 64비트를 넘는 토큰 합계를 내지 않는다. 전에는 아주 긴 합계에서 traceback으로 끝났다 |
| #240 | `7b64dfb` | #238: 빈 `parentSpanId`를 건너뛰고 `parent_span_id`를 읽는다. Phoenix의 `parent_id`·`parentId`도 같다 |
| #244 | `9793476` | #230: `query`의 `no matches`와 `diff`가 놓쳤을 수 있는 것을 stderr에 알린다 |
| #245 | `4e76140` | #215: `--backend ladybug`가 짝 없는 서로게이트를 exit 2로 거부한다 |
| #246 | `ef5cdd6` | lock에서 `orjson`을 뺐다(Dependabot #16·#17·#18, 셋 다 fixed). 배포 패키지는 그대로다 |
| #247 | `382eba1` | 0.12.0 준비: 버전·lock, `CHANGELOG.md` `## 0.12.0 - 2026-12-26`, README·USAGE_KO·quick start 문구, 이 절 |

- **0.12.0 공개 완료(2026-12-26).** `agent-tracegraph` 0.12.0이 PyPI 최신이다. `test-v0.12.0`과 `v0.12.0`이 모두 `382eba1`을
  가리킨다. [GitHub Release v0.12.0](https://github.com/memtomem/tracegraph/releases/tag/v0.12.0)은 prerelease로 게시했다
  (2026-12-26 04:30:12Z).
- **0.12.0은 minor다.** 새 옵션(`ingest-otlp --out-dir`, `--allow-missing-parents`)과 새 capture gap `otlp.missing_span_parent`가 있고,
  전에 읽던 입력 일부를 거부한다. artifact·report·review-candidate schema 버전과 `pyproject.toml`의 의존성 범위는 0.11.0과 같다.
- **업그레이드 주의**는 `CHANGELOG.md` `## 0.12.0`의 "Before you upgrade"에 있다. 배포된 0.11.0과 준비 빌드를 나란히 설치해 확인했다.

### 검증 증거

| 항목 | 결과 |
| --- | --- |
| 0.12.0 배포 | 리허설 run [51895290550](https://github.com/memtomem/tracegraph/actions/runs/51895290550), 배포 run [51895835685](https://github.com/memtomem/tracegraph/actions/runs/51895835685), 둘 다 success. wheel `f7b08e9f522438b1b2749fb83e0da35ec9718f132e8cd267b7646c6b484b1c5d`, sdist `ec5397dd83160feb042454397feffd694a8923061124ed8d6f70cd6e7a42f45d`가 리허설 build·TestPyPI·배포 build·PyPI에서 같다. 두 인덱스 모두 두 파일의 provenance가 200이고 패키지 설명이 태그의 README와 같다 |
| 새로 설치한 환경(Python 3.12) | TestPyPI와 PyPI 파일 각각으로 core·cypher에서 `verify_wheel.py` PASS. `--out-dir`, `--allow-missing-parents`, `query` 경고, `analyze --baseline` 거부, 서로게이트 거부도 그 wheel로 확인했다 |
| 전체 스위트 | `8044ddb`에서 3976 passed, 19 skipped(macOS, 3.12, `perf` 포함). 그 뒤 #247에는 문서 문구만 바꾼 커밋 하나가 더 있고, 그 head(`e9ee6cd`)의 PR check 21개와 merge 커밋의 `tests`가 통과했다 |
| 리뷰 | 변경 기록은 Codex 2라운드(지적 13건, 3건), 릴리스 노트도 2라운드(9건, 1건). 모두 문구였고 고쳤다. 변경 기록 2라운드의 3건은 1라운드에서 고쳐 쓴 문장에서 나왔다. #245는 병합한 뒤 Codex가 봤다 |

### 남은 결정과 후속 항목

1. **열린 이슈 5개(2026-12-26).** #205(LangGraph 완료 여부 `check` 규칙), #242(`inspect`·`explain`·`analyze`가 step을 숨길 수 있는
   gap의 일부만 알린다), #243(실패일 수 있는 step이 없어도 `check`·`summarize`가 match가 숨었을 수 있다고 본다. PR #251이 열려 있다),
   #248(임시 경로 길이에 따라 실패하는 테스트. PR #250이 열려 있다), #249(같은 원인의 CLI 테스트 6개).
2. **`meteorjson` 유지보수 기한.** README가 약속한 기한은 2027-05-31이다(아래 0.11.0 절의 항목 4).
3. **`LadybugStore`를 직접 호출할 때의 서로게이트.** `find_matches`의 predicate나 `upsert_edges`의 끝점에 짝 없는 서로게이트가 있으면 여전히
   `RuntimeError`다. CLI 명령은 이 경로에 닿지 않는다. #245가 범위 밖으로 적었고, 이슈로 등록하지 않았다.

---

## 이전 전달 상태 — 2026-12-25, `a1a13cf`(v0.11.0) 기준, 0.11.0 뒤 변경과 열린 이슈는 `d55a2e5`(#234)까지 갱신 (Asia/Seoul)

0.10.0(`263f980`) 뒤에 제품 PR 4건(#208·#210·#212·#214), 테스트 PR 1건(#218), 문서·lock PR 5건(#201·#202·#206·#209·#211),
보안 권고 수정 1건이 착지했다. 0.11.0 준비 PR(#219, `a1a13cf`)로 배포했다. 이 절은 준비 PR이 쓴 내용에 배포 기록과 0.11.0 뒤 변경을 덧붙였다.
#208·#210과 문서·lock PR의 내용은 아래 0.10.0 절에 있다.

- **다음 세션 시작점:** `tracegraph-mvp`의 최신 커밋. 0.11.0에 들어간 제품 코드의 마지막 변경은 `40e5195`(GHSA-p537-6gx2-cw8p
  수정 병합)이다. `pyproject.toml`의 의존성 범위는 0.10.0과 같다.
- **0.11.0 공개 완료(2026-12-25).** `agent-tracegraph` 0.11.0이 PyPI 최신이다. `test-v0.11.0`과 `v0.11.0`이 모두 `a1a13cf`를
  가리킨다. 업그레이드 주의는 [GitHub Release v0.11.0](https://github.com/memtomem/tracegraph/releases/tag/v0.11.0)의 "Before you
  upgrade"에 있다. GitHub Release를 게시한 뒤(2026-12-24 19:42:54Z) 권고문 GHSA-p537-6gx2-cw8p을 공개했다(19:46:47Z, 영향
  `= 0.10.0`, 수정 `0.11.0`, severity low). 검증은 아래 "검증 증거"의 "0.11.0 배포" 행.
- **0.11.0은 minor다.** #210이 stderr 경고와 `--strict` 거부를, #214가 Claude Code span을 읽는 결과를 바꿨다. artifact·report·
  review-candidate schema 버전은 그대로다. 전체 목록은 `CHANGELOG.md`의 `## 0.11.0`이다.

### 0.10.0 절 이후 착지한 변경

| PR | merge | 내용 |
| --- | --- | --- |
| #212 | `c5139aa` | #207: checkpoint metadata의 깊이를 별도 SQL 대신 saver가 읽는 행에서 잰다 |
| #214 | `d5a46b4` | #213: OTLP 어댑터가 Claude Code의 span을 이름과 `span.type`으로 알아본다. 실행 span이 `tool_name`을 이름으로 갖는 `TOOL` step이다 |
| #218 | `887bfc5` | langgraph-checkpoint 4.4의 msgpack 확장 code 8을 테스트가 받아들인다(테스트만). 2026-12-15·22에 실패한 upstream drift가 이 커밋에서 통과했다 |
| 권고문 fork PR #1 | `40e5195` | GHSA-p537-6gx2-cw8p: msgpack 상한을 2048/256에서 1024/128로 낮춘다. 권고문 화면에서 병합했고, 트리는 리뷰한 `fdb6ffe`와 같다 |
| #219 | `a1a13cf` | 0.11.0 준비: 버전·lock, `CHANGELOG.md` `## 0.11.0 - 2026-12-25`, 이 절 |

### 0.11.0 뒤 착지한 변경(#234까지, 0.12.0에 포함)

| PR | merge | 내용 |
| --- | --- | --- |
| #220 | `fce1bb6` | #217: `analyze` 터미널 출력이 조건이 맞으면 실패한 Claude Code 모델 요청과, 그 요청을 감싸며 함께 실패로 표시된 interaction을 한 항목으로 묶는다(조건은 `CHANGELOG.md`의 #217 항목). JSON report와 실패 분류는 그대로다 |
| #221 | `d82066d` | 0.11.0 배포 기록(문서만) |
| #226 | `6bfb136` | #224: `ingest-otlp --out-dir DIR`가 export를 한 번 읽어 trace마다 artifact 하나를 쓴다. 못 읽는 trace는 stderr에 이유를 적고 나머지를 쓴다. `--strict`에서는 못 읽는 trace가 하나라도 있으면 아무것도 쓰지 않고 exit 2 |
| #227 | `5c84891` | #225: OTLP JSON Lines를 CR·LF에서만 나눈다. 문자열 안의 U+2028·U+2029·U+0085 때문에 파일 전체를 거부하던 문제다(#223은 중복으로 닫음) |
| #228 | `981f1b3` | `--out-dir`에서 개수만 다른 경고를 합계와 trace 수를 적은 한 줄로 묶는다. 실측 capture에서 34줄이 1줄이 됐다 |
| #232 | `aba6dbc` | #222: 한 OTLP 객체에 `resourceSpans`와 `resource_spans`(또는 `scopeSpans`와 `scope_spans`)가 함께 있으면 거부한다. 빈 배열도 값으로 치고 `null`은 치지 않는다 |
| #233 | `29a9d43` | #231: 같은 키를 반복한 JSON 객체를 거부한다. OTLP·Phoenix export와 artifact에 적용한다. checkpoint DB 안의 JSON과 호출자가 이미 decode한 객체는 검사하지 않는다 |
| #236 | `23b70e0` | #235: `analyze --baseline`이 두 trace 모두 모델 호출 step(`LLM`·`EMBEDDING`·`RERANKER`)에만 usage가 있고 그 step이 모두 값을 가질 때도 token·cost delta를 낸다. 전에는 모든 step에 값이 있어야 했다. usage가 다른 곳에 숨어 있을 수 있으면 예전 규칙을 따른다. report schema는 그대로다 |
| #234 | `d55a2e5` | #229: `ingest-otlp`·`analyze`·`check`의 `--allow-missing-parents`는 부모 span이 export에 없는 OTLP trace를 읽고 capture gap `otlp.missing_span_parent`를 남긴다. 옵션이 없으면 전처럼 거부한다. 이 gap이 있으면 결과가 바뀔 수 있는 `check` 규칙은 `INSUFFICIENT_EVIDENCE`를 내고, `analyze --baseline`은 비교를 거부한다(exit 2). 옵션을 줘도 거부하는 경우는 PR 본문에 있다 |

**입력 호환성:** #232·#233 때문에 전에는 읽던 파일이 거부될 수 있다. #233 본문에 따르면 실제 Claude Code capture 문서 9,402개와
저장소의 JSON 파일 22개에는 반복 키가 없었다. #227 뒤로 `OTLPSpanAdapter.from_json`에 여러 JSONL 레코드를 담은 `bytes`를 넘기면
`TypeError`다(선언된 타입은 원래 `str`).

### 이번 구간의 결정(2026-12-24~25)

1. **msgpack 상한 1024/128(소유자 결정).** 기존 상한은 ormsgpack 1.12.2에서 쟀다. 상한에 맞춘 값이 1.13.0에서 약 1.2 MiB, 1.13.1에서
   최대 약 1.5 MiB의 스택을 써서, 1 MiB 스레드에서는 상한 안의 값도 프로세스를 죽일 수 있었다. 1024/128에서 잰 모양은 1.13.1에서
   최대 0.75 MiB다(Python 3.12·3.14, macOS·Linux). 1024/256은 최대 1 MiB라 여유가 없어 택하지 않았다. 대가로 dataclass나
   frozenset이 129겹 이상 중첩된 정상 상태도 거부한다. Windows는 재지 않았다.
2. **비공개 권고문으로 처리(소유자 결정).** 0.10.0 문서가 1 MiB를 약속했기 때문이다. 심각도 low.
3. **Claude Code만 읽는다(소유자 결정).** OTel GenAI 규약의 일반 매핑은 두 번째 실제 생산자의 trace가 생길 때까지 하지 않는다.

### 검증 증거

| 항목 | 결과 |
| --- | --- |
| 새 스택 테스트 20개, ormsgpack 1.13.1·langgraph-checkpoint 4.4.1 | Python 3.12·3.13·3.14의 macOS·Linux에서 모두 통과. 옛 상한에서는 환경마다 19~20개 실패 |
| lock 환경의 같은 테스트 | 6개 건너뜀(NumPy 없음, 4.3.1은 code 8을 모름). lock은 ormsgpack 1.12.2라 1.13은 주간 upstream drift에서만 돈다. drift는 ormsgpack을 직접 지정하지 않고 다른 패키지를 올리면서 함께 올라가며, 버전 출력에도 넣지 않는다 |
| 0.11.0 변경 기록 | 0.10.0과 0.11.0 빌드를 나란히 설치해 비교했다. claims review 1라운드의 지적 7건을 재현하거나 확인해 반영했다 |
| 0.11.0 배포 | 리허설 run [51652319823](https://github.com/memtomem/tracegraph/actions/runs/51652319823), 배포 run [51653611355](https://github.com/memtomem/tracegraph/actions/runs/51653611355), 둘 다 success. wheel `e73edde62d80395581ffea59503aaafe7e36b2c939d01578b4cff937b78e81cd`, sdist `2c8eecfef8d888457ac3c05f062784004f2bb7bf28d4ce24c081c63ff3836561`가 리허설 build·TestPyPI·배포 build·PyPI에서 같다. 두 인덱스 모두 두 파일의 provenance가 200이다. PyPI에서 새로 설치한 core·cypher 환경(Python 3.12)에서 `verify_wheel.py` PASS |
| 0.11.0 뒤 PR의 전체 스위트(각 PR 본문, #220~#233은 macOS) | #220 3655 passed(3.12, `perf` 포함 여부 미기재), #226 3682(3.12·3.14 각각, `perf` 14개 별도), #227 3691(3.12·3.14 각각, `perf` 14개 별도), #228 3698, #232 3724, #233 3759(이 셋은 3.12, `perf` 포함), #236 3795·#234 3818(둘 다 OS·Python 버전과 `perf` 포함 여부는 본문 미기재). 모두 19 skipped. #228·#232는 그 뒤 바뀐 테스트 파일 하나만 다시 돌렸다 |
| 0.11.0 뒤 PR의 CI | #220·#221·#226·#227·#228·#232·#233·#236·#234 모두 PR check 19개 pass, merge 커밋의 `tests` push run success |
| `--out-dir` 실측(#226 본문) | capture 두 개에서 885개 중 856개, 408개 중 392개 trace를 썼고, 모든 파일이 단일 trace 직렬화와 같았다. 마지막 커밋(오류 문구·문서·테스트) 전의 측정이다. #233 전후에도 856개 artifact가 같았다 |
| `--allow-missing-parents` 실측(#234 본문) | 실제 Claude Code trace 1,834개, 비교 기준 `aba6dbc`. 기준에서 읽던 1,770개는 옵션을 줘도 artifact가 같았고, 거부하던 64개(모두 부모 누락)는 옵션을 주면 모두 읽혔다. 따로 잰 표본 1,521개에서는 부모 누락으로 거부된 57개 중 50개가 이미 끝난 turn이었다. 이런 turn은 옵션 없이는 나중에 다시 실행해도 읽히지 않는다(`CHANGELOG.md`) |

### 남은 결정과 후속 항목

1. **다음 릴리스(#234 시점의 기록, 현재 상태는 위 0.12.0 절):** 0.11.0 이후 미배포 제품 변경은 #220·#226·#227·#228·#232·#233·#236·#234의 8건이다(`CHANGELOG.md`의 `## Unreleased`).
   절차는 [릴리스 런북](releasing.md)이고, `pypi` 환경 승인은 소유자가 한다.
2. **열린 이슈 4개(#234 시점).** #205(LangGraph 완료 여부 `check` 규칙), #215(`--backend ladybug`의 lone surrogate traceback),
   #216(토큰 합이 4300자리를 넘으면 traceback), #230(capture gap이 step을 숨길 수 있을 때 `query`·`diff`가 알리지 않음).
3. **Claude Code 실측(2026-12-24, 한 대, 약 19시간, 완결된 trace 588개).** 실패한 도구 호출 50건에서 `analyze`·`summarize`는 "도구 이름 ×
   실패 수" 표보다 더 알려 준 것이 없었다. 명령 종류와 이후 성공 여부를 더하는 후보는 기각했다.
   2026-12-25에 완결된 trace 1,070개로 재니 같은 명령(첫 단어 기준)이 나중에 성공한 비율이 실패한 호출 92건 뒤 51.1%, 성공한 Bash
   호출 6,097건 뒤 51.4%로 같았고, 실패가 가장 많은 `cd`의 실패율(1.4%)도 전체(1.5%)와 비슷했다.
4. **`orjson` Dependabot 경고 3건(critical·high·medium)은 lock에서 `orjson`을 빼서 고쳤다(2026-12-26).** `orjson`에는 3.13.0까지 수정 버전이
   없다. `langsmith` 0.18.3, `langgraph-sdk` 0.4.17, `langgraph-checkpoint-sqlite` 3.2.0이 대신 쓰는 포크 `meteorjson` 3.13.0(Trail of Bits)은 세 건을
   고쳤다. `langsmith`를 0.8.x에 두던 #118의 결정은 여기서 끝난다. `langsmith`는 0.16.11에서 `orjson`을 `meteorjson`으로 바꿨다. tracegraph 코드는 둘 다 쓰지 않고,
   0.11.0을 새로 설치하면 전부터 `orjson`이 없었다. `meteorjson`의 유지보수는 2027-05-31까지라고 README에 적혀 있다.

---

## 이전 전달 상태 — 2026-11-14, `263f980`(v0.10.0) 기준, 0.10.0 뒤 변경과 열린 이슈는 `c924341`(#210)까지 갱신 (Asia/Seoul)

0.9.1(`89c80c2`) 뒤에 제품 PR 4건(#192·#196·#197·#198), 문서 PR 3건(#190·#191·#199), 보안 권고 수정 1건이 착지했고,
0.10.0 준비 PR(#200, `263f980`)로 배포했다. 이 절은 준비 PR이 쓴 내용에 배포 기록과 0.10.0 뒤의 변경(#201·#202·#206·#208·#209·#210)을
덧붙였다. 0.9.1 절은 아래 "이전 전달 상태"로 내렸다.

- **다음 세션 시작점:** `tracegraph-mvp`의 최신 커밋. 제품 코드의 기준은 `c924341`(PR #210, #204 수정 병합)이다. 0.10.0에
  들어간 제품 코드의 마지막 변경은 `0f03081`(GHSA-8hc3-mf6m-fh5r 수정 병합)이다. 시작 전에 `git switch tracegraph-mvp && git pull --ff-only`로 맞춘다. 0.9.1부터 0.10.0까지 `uv.lock`의 의존성은 바뀌지
  않았고, 0.10.0 준비 PR(#200)은 그 안의 프로젝트 버전만 0.10.0으로 바꿨다. 0.10.0 뒤에는 Dependabot 경고 1건을 `uv.lock`만
  바꿔 고쳤다(#202). 2026-11-14 병합 뒤 열린 Dependabot 경고는 0건이다. 새 lock으로 venv를 맞추려면
  `uv sync --locked --extra cypher --group dev`.
- **0.10.0 공개 완료(2026-11-14).** `agent-tracegraph` 0.10.0이 PyPI 최신이다. `test-v0.10.0`과 `v0.10.0`이 모두
  `263f980`(PR #200)을 가리킨다. 업그레이드 주의는
  [GitHub Release v0.10.0](https://github.com/memtomem/tracegraph/releases/tag/v0.10.0)의 "Before you upgrade"에 있다.
  GitHub Release를 만든 직후(07:18:52Z) 권고문 GHSA-8hc3-mf6m-fh5r을 공개했다(영향 `<= 0.9.1`, 수정 `0.10.0`, severity
  low). 검증은 아래 "검증 증거"의 "0.10.0 배포" 행.
- **0.10.0은 minor다.** #195가 `ingest`의 stderr `note:`와 `analyze` 경고를 더해 CLI 출력이 바뀌었으므로, 0.8.0·0.9.0과 같은
  기준(출력 문구가 바뀌면 patch가 아니라 minor)을 따른다. artifact·report·review-candidate schema 버전은 그대로다. 전체
  목록은 `CHANGELOG.md`의 `## 0.10.0`이다. 놓치기 쉬운 동작 변경:
  - **조작된 checkpoint DB의 프로세스 붕괴 방지(GHSA-8hc3-mf6m-fh5r).** LangGraph 직렬화기는 msgpack 확장 payload마다
    `ormsgpack.unpackb`를 새로 부르고 ormsgpack의 1022단계 한도는 호출마다 따로라, 확장을 겹겹이 쌓으면 C 스택이 넘쳐
    Python 예외 없이 프로세스가 죽었다(8 MiB 스택에서 3.12·3.13은 누적 약 7.6만 단계부터 SIGSEGV, 3.14는 더 깊이에서
    SIGABRT). `input_validation.check_msgpack_depth`가 디코딩 전에 값을 한 번 선형으로 훑어, 한 경로의 컨테이너가 확장을
    가로질러 2048단계(`MAX_MSGPACK_DEPTH`)를 넘거나 확장이 256단계(`MAX_MSGPACK_EXT_DEPTH`)를 넘으면
    `checkpoint history cannot be decoded (msgpack nesting too deep)`(exit 2)로 거부한다. 검사는
    `sqlite_snapshot._scanning_serde`의 `loads_typed` 안에서 돌아 saver가 실제로 디코딩하는 값만 정확히 본다. 상한 2048/256은
    소유자가 측정표를 보고 정했다(배열·맵·깊은 맵 키·확장 code 0–7·NumPy 분기가 Linux 3.12·3.13·3.14에서 1 MiB 스택에도
    디코딩됨). 직접 만든 saver를 `LangGraphCheckpointAdapter`에 넘기는 라이브러리 호출자는 보호되지 않는다(`SECURITY.md`).
  - **stdin이 읽는 파일을 출력으로 쓰지 않음(#193, PR #196).** 입력이 `-`이거나 `/dev/stdin`·`/dev/fd/0` 같은 descriptor
    경로일 때도 출력과 같은 파일인지 device·inode로 비교해 exit 2로 거부한다. 경로를 열지 않고 metadata만 본다.
  - **`--graph` 없는 LangGraph 읽기의 공시(#195, PR #197).** `ingest`는 stderr `note:`를, `analyze`는
    `LANGGRAPH_NO_SCHEDULE_GRAPH_WARNING`을 더한다. 멈춘 실행이 끝난 실행처럼 읽힐 수 있다는 문구다.
  - **경로·입력 오류 정리(#192, #194).** 명령줄에 준 너무 긴 경로나 3.12의 symlink loop가 대부분 traceback(exit 1) 대신
    usage error(exit 2)가 된다. 예외: `validate`는 너무 긴 이름을 `INVALID`(exit 1)로 보고하고, 디렉터리 안의 loop `*.json`은
    경고 후 건너뛰어 성공할 수 있다. `ingest_snapshot`은 쓸 수 없는 `timeout`(NaN·bool·숫자 아님·float으로 바꿀 수 없을
    만큼 큰 int)을 `ValueError`로 거부하고, 그 마감 시간이 어댑터 쿼리까지 덮는다. 측정한 경우 목록은 `CHANGELOG.md`의 해당 항목에 있다.
- **0.10.0 뒤 미배포 변경 2건(#203 PR #208, #204 PR #210).** 둘 다 `CHANGELOG.md`의 `## Unreleased`에 있다.
  - **#203(`### Fixed`):** `ingest --sqlite`가
    JSON checkpoint 본문과 write의 깊이를 SQL 미리 검사 대신 `_scanning_serde`의 `loads_typed` 안에서(msgpack 값과 같은 자리에서)
    재므로, saver가 실제로 디코딩하는 값을 검사한다. thread 컬럼이 대소문자를 구분하지 않고 저장된 id와 요청한 id의 대소문자가
    다를 때 놓치던 깊은 JSON write를 이제 모든 Python 버전에서
    `checkpoint history cannot be decoded (JSON nesting too deep)`(exit 2)로 거부한다. 전에는 3.12·3.13이
    `cannot be decoded (RecursionError)`, 3.14는 해당 thread에 checkpoint가 없다고 보고했다(둘 다 exit 2). saver가 직렬화기 밖에서
    읽는 checkpoint metadata는 여전히 미리 검사한다. 너무 깊은 msgpack 값과 JSON 본문·write가 한 thread에 함께 있으면 saver가 먼저
    디코딩하는 쪽의 사유를 보고한다(전에는 늘 JSON 쪽).
  - **#204(`### Changed`):** `summarize`와 `export-review-candidates`는 디렉터리 입력 안의 `*.json`이 `--out` 파일의
    hardlink라서 run에서 뺄 때, 0.10.0처럼 조용히 빼지 않고 stderr에
    `⚠ left out N file(s) that are the --out file under another name (a hardlink): …`로 그 파일을 알린다. `--strict`면
    skipped 파일 거부 다음 순서로 exit 2로 거부하고 아무것도 쓰지 않는다. 경고는 그 파일의 링크 수가 2 이상이고
    디렉터리 쪽 이름이 `--out`과 다른 실제 디렉터리에 있을 때만 나온다(이름은 비교하지 않는다). 그래서 `--out` 파일
    자체는 symlink·symlink된 디렉터리·대소문자나 Unicode 별칭 어느 쪽으로 닿든 조용히 빠지고, `--out`과 같은 디렉터리에
    다른 이름으로 있는 hardlink도 조용히 빠진다. 이름이 하나뿐인 파일은 `/dev/fd` 경로처럼 어떤 경로로 닿든 알리지 않는다
    (아래 "이번 구간의 결정" 9번).
- **열린 이슈 2개(#205·#207).** #203~#205는 2026-11-14 이 구간의 미등록 후속 항목을 옮긴 것이고, #207은 #203의 계획
  리뷰에서 나와 같은 날 따로 등록했다. #203은 PR #208로, #204는 PR #210으로 닫혔다(아래 "남은 결정과 후속 항목" 3번). 그 전에 #194는 PR #198로
  닫혔고, #180·#181은 2026-11-14에 소유자 결정으로 not planned로 닫았다(아래 "이번 구간의 결정" 4·5번).

### `89c80c2` 이후 착지한 변경

| PR | merge | 내용 |
| --- | --- | --- |
| #190 | `5df1c1c` | 0.9.1 배포 기록(문서만) |
| #191 | `08139e5` | #188을 닫은 기록(문서만) |
| #192 | `646f5de` | 경로·마감 시간·입력 검증 강화와 OTLP 부모 탐색·LangGraph 이름 해석·normalize·check·motif의 반복 작업 제거. artifact·report 바이트 불변. CHANGELOG 항목은 #199로 따로 썼다 |
| #196 | `76abee6` | #193: `_file_identity`(st_dev, st_ino)로 `-`와 descriptor 경로까지 출력 충돌을 비교한다. 경로는 열지 않는다 |
| #197 | `ba4ea4f` | #195: `--graph` 없는 LangGraph `ingest`의 stderr `note:`와 `analyze` 경고 |
| #198 | `bffe1a4` | #194: 기존 timeout 검사를 `except OverflowError`로 감싼다. CHANGELOG는 #192의 timeout 검사와 묶어 0.9.1 대비로 썼다 |
| #199 | `67449a3` | #192의 CHANGELOG 항목(문서만). 문장마다 v0.9.1과 측정해 비교했다 |
| 권고문 fork PR #1 | `0f03081` | GHSA-8hc3-mf6m-fh5r: `check_msgpack_depth`와 `_scanning_serde`. 권고문 화면에서 병합해 커밋 하나("Merge commit from fork")로 들어왔고, 트리는 리뷰한 브랜치 끝(`0124afa`)과 같다 |
| #200 | `263f980` | 0.10.0 준비: 버전·lock, `CHANGELOG.md` `## 0.10.0 - 2026-11-14`(릴리스 claims review 4라운드, 3라운드 지적은 이 PR에서 반영), 이 절 |
| #201 | `5999602` | 0.10.0 배포 기록(문서만) |
| #202 | `cd1b83b` | Dependabot 1건(GHSA-5cjw-f85j-cv6r low): `uv.lock`만 `tornado` 6.6→6.6.1. #185와 같이 `ipykernel`·`nbclient`를 거친 dev group 의존성이라 배포 패키지와 무관하다 |
| #206 | `90d31e1` | 이 절을 #203~#205 등록과 #202 lock 갱신으로 고친 기록(문서만) |
| #208 | `a50b084` | #203: JSON checkpoint 본문과 write의 깊이 검사를 `_scanning_serde`의 `loads_typed`로 옮기고, `_JSON_TEXTS`에는 metadata 쿼리만 남겼다. `CHANGELOG.md` `## Unreleased` 항목 포함 |
| #209 | `4b704af` | 이 절을 #206·#208과 #207 등록으로 고친 기록(문서만) |
| #210 | `c924341` | #204: `_beside_out`·`_warn_linked`·`_strict_refused_linked`. 디렉터리 안의 `--out` hardlink를 경고하고 `--strict`에서 거부한다. `CHANGELOG.md` `## Unreleased` `### Changed` 항목 포함 |

### 이번 구간의 결정(2026-11-09~14)

1. **#193(PR #196):** 처음 버전은 경로를 열어 `fstat`했는데, FIFO를 열면 기다리던 writer가 깨어 pipe가 끊기고 terminal을
   열면 controlling terminal이 될 수 있어서, metadata만 보는 방식으로 바꿨다.
2. **#195(PR #197):** 소유자가 선택지 A+B를 골랐다. C(opt-in `check` 규칙)는 후속으로 남기고(2026-11-14 #205로 등록), D(capture gap)는
   하지 않는다.
3. **#194(PR #198):** 소유자가 `inf`를 "마감 없음"으로 계속 받기로 했다. `float()`로 바꾸는 도우미를 두었더니 리뷰마다
   `__float__`·`__radd__`를 바꾼 숫자 subclass에서 새 지적이 나와(roadmap 계획 리뷰 2라운드와 그 설계의 diff 리뷰 2라운드
   모두 이 함수에 지적), 도우미를 지우고 기존 검사를
   `except OverflowError`로 감싸는 최소 수정으로 줄였다. dunder를 바꾼 subclass는 범위 밖이다(HEAD와 같은 동작).
4. **#180:** 소유자가 선택지 1(`tool_key`를 raw로 두고 공시 유지)을 골라 not planned로 닫았다. 두 소비자 reader가
   `^\S+::\S+$`로 검증하고 UUIDv5 id에 넣으므로 값 전체를 alias로 바꾸면 거부되고 id도 바뀐다.
5. **#181:** 소유자가 가설 검증만 먼저 하기로 했다. golden 픽스처 14개에서 `summarize`가 매치를 거의 묶지 못했고(`error`
   9개 → 8그룹), 픽스처가 일부러 서로 다른 시나리오라 이 코호트로는 가설을 판단할 수 없어 not planned로 닫았다. 같은
   에이전트를 여러 번 돌린 실제 코호트나 사용자 요청이 생기면 다시 연다.
6. **GHSA-8hc3:** 계획 리뷰에서 "확장 payload가 깨지면 그 확장만 버리고 다음 형제로 이어서 훑는다"(decoder가 그렇게
   읽으므로), "확장 code 0–7만이 아니라 모든 code로 내려간다"(`langgraph-checkpoint` 하한에 상한이 없음)로 정했다. 첫
   구현은 `_JSON_TEXTS`처럼 saver의 쿼리를 흉내 낸 SQL로 행을 골랐는데, `checkpoints.thread_id TEXT COLLATE NOCASE`인 DB에서
   saver가 저장된 `T`로 writes를 읽는 동안 SQL은 요청한 `t`로 골라 쓰기 하나를 놓쳤다(재현: 수정 후에도 SIGSEGV). 그래서
   검사를 직렬화기의 `loads_typed` 안으로 옮겼다. 어댑터는 디코딩 실패를 `cannot be decoded (<type>)`으로만 알리므로
   거부 사유를 복사본과 공유하는 목록에 남기고 `ingest_snapshot`이 그 사유로 다시 던진다.
7. **#192의 CHANGELOG(PR #199)와 릴리스 claims review:** #192가 CHANGELOG 없이 병합되어 따로 썼다. 릴리스 단위 claims
   review 4라운드(2026-11-14)에서 나온 누락(입력 경로, `validate`, 3.12 디렉터리 loop, 더 많은 명령의 loop 입력, 성능
   항목)과 #194 항목의 "as before" 문장을 모두 bash로 측정한 뒤 반영했다.
8. **#203(PR #208):** writes 쿼리가 각 checkpoint에 저장된 키를 쓰도록 SQL만 고치는 쪽이 diff는 작았지만, saver의 쿼리를
   손으로 흉내 내는 방식이 GHSA-8hc3 작업에 이어 이번에도 같은 경우를 놓쳤으므로 버리고, 검사를 직렬화기 안으로 옮겼다. 계획
   리뷰 1라운드에서 마감 시간 오류가 깊이 거부로 고정될 문제와 재작성할 테스트, 그리고 `checkpoints`가 view일 때의 틈이 나왔고,
   2라운드에서 제안한 view 검사가 FTS5 virtual table을 놓친다는 지적이 나왔다. 두 형태를 재현한 뒤 소유자가 view·virtual
   table 검사를 이 PR에서 빼 #207로 등록하기로 했다.
9. **#204(PR #210):** 소유자가 선택지 1(경고, `--strict`면 거부)을 골랐다. 남은 문제는 디렉터리 안 파일이 `--out` 항목
   자체인지, 다른 이름(hardlink)인지 가르는 판정이었다. 계획 리뷰 1라운드에서 macOS의 대소문자 별칭이 "다른 이름"으로
   오판되는 문제가 나왔고, 그 수정(NFC+casefold 이름 비교)이 2라운드에서 `\u1c89.json`/`\u1c8a.json`(APFS가 같은 이름으로
   보는 쌍)을 오판했다. 같은 단위에서 두 라운드 연속 지적이 나와, 소유자가 이름 비교를 버리고 실제 디렉터리만 비교하기로
   했다. 대가로 `--out`과 같은 디렉터리의 다른 이름 hardlink는 조용히 남는다. 구현 리뷰 1·2라운드에서는 `/dev/fd/N` 별칭이
   디렉터리 쪽과 `--out` 쪽에서 차례로 오판됐다(2라운드 지적은 1라운드 fd 수정이 덜 덮은 짝). 소유자가 fd 예외를 링크 수
   검사(`st_nlink < 2`면 조용히 뺌)로 바꾸기로 했다. 진짜 hardlink가 따로 있는 파일을 fd나 bind mount 별칭으로 가리키면 그
   별칭 이름으로 경고될 수 있다는 점은 받아들였다.

### 검증 증거

PR별 수치는 각 PR 본문에 적힌 것만 옮겼다. "0.10.0 배포" 행은 배포 run 로그, 두 인덱스의 JSON API와 provenance 응답,
배포 후 깨끗한 설치에서 옮겼다. #206·#208·#209·#210의 CI 결과는 `gh pr checks`에서 옮겼다.

| 검증 | 결과 |
| --- | --- |
| 전체 테스트 | #192: `-m "not perf"` `[cypher]` 3222 passed / 12 skipped(3.12·3.13), perf 14 passed. #196: `suite-run`(not perf) 3258 passed / 12 skipped CLEAN. #197: 3223 passed / 12 skipped CLEAN. #198: `suite-run` 3283 passed / 12 skipped CLEAN. GHSA 수정: `suite-run` 3379 passed / 12 skipped CLEAN(#198·#199 위로 rebase 후), 새 테스트는 3.13.2·3.14.4에서 각 142 passed |
| 골든 | #198·GHSA 수정: golden 265개가 `ba4ea4f`와 바이트 단위로 같다. #197: LangGraph report 4개는 경고 한 줄만 추가, OTLP 10개·Phoenix 1개는 바이트 동일 |
| 회귀 테스트 판별력 | #192·#196·#197·#198·GHSA 수정 모두 PR 본문에 변이 결과가 있다. GHSA 수정: 변이 17종(walker 9, 직렬화기 8)을 새 테스트가 모두 잡고, 수정을 뺀 코드에서는 CLI 테스트가 SIGSEGV(-11)를 잡는다 |
| 리뷰 게이트 | #198: plan 2·diff 2, 최소 수정으로 바꾼 뒤 커밋 후 리뷰 **SHIP**. GHSA 수정: plan 2, diff 1라운드는 리뷰어 쪽 콘텐츠 필터로 중단(마지막 단계가 collation 문제로 이어짐), 재시도 1라운드 NEEDS-FIX, 2라운드 **SHIP**. #199: claims review 2라운드 **SHIP**. 릴리스 claims review: 4라운드, 마지막 **SHIP**. #192·#196·#197 본문에는 리뷰 기록이 없다 |
| 0.10.0 배포 | 리허설 run [43568160808](https://github.com/memtomem/tracegraph/actions/runs/43568160808), 배포 run [43568705268](https://github.com/memtomem/tracegraph/actions/runs/43568705268), 둘 다 success. wheel `64071fc141e9b3d0faf8e65487ba32aef36ef88be25cc6fae1ca1fca4e4c5b82`, sdist `a4a79a40d2d3d78b281783e377f7e91618f5e85fd5da1fdd828a605259a67678`가 리허설 build·TestPyPI·배포 build·PyPI에서 같다. 두 인덱스 모두 provenance 200(wheel·sdist). PyPI 파일을 받아 digest를 확인한 뒤 깨끗한 Python 3.12.11 core·cypher 설치에서 `uv pip check` 통과, `tracegraph --version` 0.10.0, `verify_wheel` PASS(cypher는 backend parity도 PASS). 이 unlocked 설치는 `uv.lock`(4.3.1, 1.12.2)보다 새 `langgraph-checkpoint` 4.3.2와 `ormsgpack` 1.13.1을 받았다(`langgraph-checkpoint-sqlite`는 lock과 같은 3.1.3) |
| 0.10.0 뒤 lock 갱신 | PR 본문 기준. #202: 두 lockfile을 `tomllib`로 비교해 바뀐 패키지는 `tornado` 하나, `uv lock --check` 통과, 새 lock의 venv에서 `suite-run` 3379 passed / 12 skipped CLEAN, `tests/test_notebooks.py` 2 passed(skip 아님, tornado 6.6.1 import), golden은 CLI가 tornado를 import하지 않아 생략, 커밋 리뷰 1라운드 SHIP |
| 0.10.0 뒤 #203 수정 | PR 본문 기준. #208: worktree venv(3.12.11)에서 `suite-run` 3384 passed / 12 skipped CLEAN(base 3379), `ruff@0.14.2`·`mypy`·`git diff --check` clean. 영향받은 테스트 파일 3개는 3.13.2·3.14.4에서 각 289 passed. 새 행동 테스트 4개는 base(`90d31e1`) 소스에서 3.12.11·3.13.2·3.14.4 모두 실패하고 이 브랜치에서 통과한다(str·bytes가 아닌 값의 테스트는 의도대로 base에서도 통과). 변이 7종(`PYTHONDONTWRITEBYTECODE=1`)을 모두 잡는다. 골든은 본문 미기재. 리뷰: plan 2라운드(1라운드 major 3, 2라운드 major 1), 커밋 `9aa91b8` 리뷰 1라운드 **SHIP**(지적 없음). PR check 19개 모두 success |
| 0.10.0 뒤 #204 수정 | PR 본문 기준. #210: main venv(3.12.11)에서 `suite-run` 3418 passed / 12 skipped CLEAN(base 3384), `ruff@0.14.2`·`mypy`·`git diff --check` clean. 영향받은 테스트 파일 4개는 3.13.2·3.14.4에서 각 220 passed. 새 테스트 34개 중 16개는 base 소스에서 실패하고, 18개는 조용히 남아야 하는 동작을 고정해 base에서도 통과한다. 변이 11종(`PYTHONDONTWRITEBYTECODE=1`)을 모두 잡는다. `golden.sh` base 대비 252개 동일. Linux bind mount는 측정하지 않았다. 리뷰: plan 3라운드(NEEDS-FIX, NEEDS-FIX, **SHIP**), diff 3라운드(NEEDS-FIX, NEEDS-FIX, **SHIP**, 커밋한 트리 `094b6d9`). PR check 19개 모두 success |
| 0.10.0 뒤 문서 | #206: claims review 3라운드(NEEDS-FIX, NEEDS-FIX, **SHIP**), `git diff --check` clean. #209: claims review 2라운드(둘 다 **SHIP**, 지적 없음), `git diff --check` clean. 두 PR 모두 PR check 19개 success |

### 남은 결정과 후속 항목

1. **다음 릴리스:** 0.10.0 이후 배포 패키지의 소스에서 바뀐 것은 #208의 `src/tracegraph/sqlite_snapshot.py`와 #210의
   `src/tracegraph/cli.py`이고, `CHANGELOG.md`의 `## Unreleased`에 `### Changed`(#204)와 `### Fixed`(#203) 항목이 하나씩 있다.
   나머지는 이 문서(#201·#206·#209), 테스트(#208·#210), 사용자 문서 `README.md`·`docs/USAGE_KO.md`(#210), dev group 의존성의
   lock(#202)이고 `pyproject.toml`은 그대로라 의존성
   범위는 0.10.0과 같다. 버전 번호는 정하지 않았다. #208은 새 문구를 더하지 않지만(`checkpoint history cannot be decoded
   (JSON nesting too deep)`은 0.10.0에도 있다) 위 "0.10.0 뒤 미배포 변경"의 #203 입력에서 보고하는 거부 사유가 바뀐다. #210은
   stderr 경고와 `--strict` 거부 문구를 새로 더한다. 0.8.0·0.9.0·0.10.0은 출력 문구가 바뀌면 minor로 올렸다. 릴리스 절차는 [릴리스 런북](releasing.md)이고, `pypi` 환경 승인은 소유자만 할 수 있다.
2. **권고문:** GHSA-8hc3-mf6m-fh5r은 2026-11-14 07:18:52Z에 공개했다. upstream(LangGraph ext hook·ormsgpack) 보고 여부는
   미정이다.
3. **열린 후속 이슈 2개(2026-11-14 등록, 소유자 결정 전).** 측정 조건과 결과, 선택지는 각 이슈 본문에 있다. 같은 날 등록한
   #203(`_JSON_TEXTS`의 JSON 미리 검사가 thread 컬럼의 collation을 거쳐 saver가 읽는 write를 놓침)은 PR #208로, #204(디렉터리
   입력 안에서 `--out`과 hardlink인 artifact가 경고 없이 run에서 빠짐)는 PR #210으로 닫혔다.
   - #205: #195의 선택지 C(opt-in `check` 규칙).
   - #207: `checkpoints`가 view나 virtual table이면 metadata 미리 검사와 saver가 서로 다른 행을 읽을 수 있다(#203 계획 리뷰에서
     발견).

---

## 이전 전달 상태 — 2026-11-05, `89c80c2`(v0.9.1) 기준 (Asia/Seoul)

v0.9.1은 0.9.0 위에 의존성 하한만 바꾼 patch다. 이 절의 0.9.0 기록(2026-10-24, `c3c3896`)은 그대로 두고, 그 뒤의 변경과
0.9.1 배포를 덧붙였다.

- **다음 세션 시작점:** `tracegraph-mvp`의 최신 커밋. 제품 코드의 기준은 `c9cd600`(PR #177 병합)이다. 시작 전에
  `git switch tracegraph-mvp && git pull --ff-only`로 맞춘다. `c4be406`(v0.8.0)부터 0.9.0까지 `uv.lock`의 의존성은 바뀌지
  않았고, 0.9.0 준비 PR(#178, `c3c3896`)은 그 안의 프로젝트 버전만 0.9.0으로 바꿨다. 0.9.0 뒤에는 Dependabot 경고 5건을
  `uv.lock`만 바꿔 고쳤다(#183, #185). 2026-11-04 병합 뒤 열린 Dependabot 경고는 0건이다. 그 뒤 #184 수정이
  `pyproject.toml`의 하한을 `langgraph-checkpoint>=4.3.0`, `langgraph-checkpoint-sqlite>=3.1.2`로 올렸고, 0.9.1 준비 PR(#189,
  `89c80c2`)이 `CHANGELOG.md`의 `## Unreleased`를 `## 0.9.1 - 2026-11-04`로 옮겼다. 새 lock으로 venv를 맞추려면
  `uv sync --locked --extra cypher --group dev`.
- **0.9.1 공개 완료(2026-11-05 Asia/Seoul).** `agent-tracegraph` 0.9.1이 PyPI 최신이다. `test-v0.9.1`과 `v0.9.1`이 모두
  `89c80c2`(PR #189)를 가리킨다. `git diff v0.9.0 v0.9.1 -- src/ README.md`는 비어 있다. 업그레이드 주의(좁아진 설치 범위,
  pin 측정 결과)는 [GitHub Release v0.9.1](https://github.com/memtomem/tracegraph/releases/tag/v0.9.1)의 "Before you upgrade"에
  있다. 검증은 아래 "검증 증거"의 "0.9.1 배포" 행.
- **0.9.0 공개 완료(2026-10-24).** `agent-tracegraph` 0.9.0을 공개했다. `test-v0.9.0`과 `v0.9.0`이 모두
  `c3c3896`(PR #178)을 가리킨다. 업그레이드 주의는
  [GitHub Release v0.9.0](https://github.com/memtomem/tracegraph/releases/tag/v0.9.0)의 "Before you upgrade"에 있다.
  PR #178이 `CHANGELOG.md`의 `## Unreleased`를 `## 0.9.0 - 2026-10-24`로 옮겼다. 새 `EdgeOrigin`
  두 개(`graph_parent_heuristic`, `checkpoint_subgraph_return`), 새 capture gap 코드(`langgraph.ambiguous_subgraph_return`),
  내용 기준 artifact schema v8·v9, CLI 출력 문구 변경이 있어 0.8.0 때와 같은 기준(출력 문구가 바뀌면 patch가 아니라
  minor)으로 minor다. 놓치기 쉬운 동작 변경은 다음과 같다. 전체 목록은 `CHANGELOG.md`의 `## 0.9.0`이다:
  - **시작 순서로 고른 OTLP·Phoenix loop 부모의 per-edge origin과 schema v8(#142, PR #148).** `graph.node.parent_id`가
    가리키는 노드의 여러 실행 중 시작 시각(`by_timing`)이나 시작 번호(`by_order`)로 고른 부모 edge는 `graph_parent` 대신
    `graph_parent_heuristic`(`EdgeOrigin.GRAPH_PARENT_HEURISTIC`)으로 기록된다. `EXPLICIT_ORIGINS`에서 빠지므로
    `analyze`가 primary와 propagated 실패를 나눌 때 선언된 조상으로 치지 않고, `summarize`는 선언된 `graph_parent`와
    따로 묶는다. `normalize._ORIGIN_PRIORITY`에서는 여전히 우선순위 0이라 `TREE_PARENT`와
    `requires_origin_priority_projection`은 바뀌지 않는다. incident memo는 해당 edge만
    `"preceded by (graph parent, chosen heuristically)"`로 쓰고, 이 origin이 하나도 없이 `otlp.graph_parent_by_timing`만
    있는 0.8.0 이하 artifact는 기존 `"possibly chosen heuristically"` 문구를 유지한다. span이 고른 부모로 in-trace
    `SPAN_LINK`도 선언했으면 링크가 선택을 뒷받침한 것으로 보아 edge는 `graph_parent`로 남고
    `otlp.graph_parent_by_timing` 개수에서 빠진다. 이 origin이 하나라도 있는 artifact만 `schema_version: 8`(더 높은
    버전을 요구하는 특성이 없을 때)로 찍히고, 0.8.0 이하 reader는 버전으로 거부한다.
  - **`explain`·`query --explain`의 lossy 체인 fan-in 문구 통일(#143, PR #149·#151).** `README.md`·`docs/USAGE_KO.md`·
    `analysis/explain.py`가 raw `CAUSED_BY` 그래프를 "every real predecessor"가 아니라 "every recorded predecessor"로
    설명하고, projection 손실(`projection_lossy`)과 수집 충실도를 구분한다(PR #149). CLI의 `explain`과
    `query --explain`도 휴리스틱 부모 코드 유무와 관계없이 모든 lossy 체인에서
    `"more than one recorded cause … this raw chain lists every recorded ancestor"` 문구를 쓰고, `query --explain`은
    `"in this match"` 대신 `"in this chain"`이라고 쓴다(PR #151). 휴리스틱 부모 경고가 붙는 조건은 그대로다.
  - **LangGraph subgraph 복귀 edge(`checkpoint_subgraph_return`), schema v9, persistent subgraph, time travel·fork
    경계(#150·#155·#154·#158, PR #156·#157·#159·#160).**
    - **Per-edge origin과 schema v9(#150, PR #156):** 부모 namespace가 subgraph 실행 뒤 재개될 때 그 subgraph의 마지막
      checkpoint를 거치는 복귀 edge가 `checkpoint_parent` 대신
      `checkpoint_subgraph_return`(`EdgeOrigin.CHECKPOINT_SUBGRAPH_RETURN`)으로 기록된다. `EXPLICIT_ORIGINS`에 남고
      트리 우선순위도 0이라 `TREE_PARENT`와 실패 분류는 그대로다. incident memo는 다른 명시 origin처럼 `caused by`로 쓰고
      `origin: checkpoint_subgraph_return`을 함께 적으며, `summarize`는 별도 origin으로 묶는다. 복귀 지점도 invocation 전체의 마지막 checkpoint가 아니라 **그 부모
      이어짐보다 앞서 기록된** 마지막 subgraph checkpoint로 고쳐, 나중에 subgraph에 `update_state`를 해도 재수집 때 복귀가
      풀리지 않는다. 이 origin이 있는 artifact는 `schema_version: 9`로 찍힌다.
    - **Subgraph launcher에서 갈라진 time travel(#155, PR #157):** 선언된 부모가 subgraph를 띄운 launcher
      checkpoint인 비-loop checkpoint(`source != "loop"`, 예: `update`, `fork`)는, subgraph 노드의 task가 launcher에서
      `_pull_task_ids`로 계산한 pull task로 인식될 때 그 노드 이름에 대한 `versions_seen`이 launcher와 다를 때만
      subgraph를 거쳐 이어진다(`update_state(..., as_node=END)`와 이어진 뒤의 `__copy__`는 옮기고, 다른 노드 이름의
      `update_state`와 replay fork는 옮기지 않는다). `Send` push task와 pull로 인식되지 않는 task는 비교 없이 예전처럼
      잇는다(`_applied_subgraph_task`).
    - **Persistent subgraph(`compile(checkpointer=True)`) 다중 실행과 중첩(#154, PR #159):** task id 없이 노드
      경로(`child`, `mid|inner`)만 쓰는 persistent subgraph namespace에서, `metadata.parents`가 이전에 보지 못한 부모
      checkpoint를 가리키면 새 실행을 시작하고 그 부모를 두 번째 `checkpoint_parent`로 받는다(이전 실행의 마지막
      checkpoint 뒤에도 이어진다. 오류 상속 계산에서는 이 진입 edge를 뺀다). 이미 본 부모를 가리키면 진행 중인 실행을
      잇는다. #155의 `versions_seen` 검사는 persistent namespace에도 적용된다. launcher 탐색(`_closest_parent_ns`)은
      조상 namespace의 세그먼트를 노드 이름으로 비교하고(`mid`와 `mid:<task_id>`는 모두 `mid`), pull-task
      판별(`_applied_subgraph_task`)은 마지막 세그먼트가 아니라 launcher namespace 바로 아래 첫 세그먼트를 쓴다.
    - **기록이 갈라지지 않는 `__copy__` subgraph 복귀 보류(#158, PR #160):** subgraph launcher에서 나온
      `__copy__`(`source="fork"`로 판별)는 #155 검사를 통과한 뒤, 같은 `(launcher, ns)`에서 앞선 step이 고른
      복귀 지점이 없거나 모두 그 후보 subgraph checkpoint일 때만 그 후보를 거친다(복귀하지 않은 앞선 step은 따지지
      않는다). 앞선 step이 다른 지점으로 복귀해 checkpoint 기록만으로는 갈림 시점의 subgraph 출력을 알 수 없으면, 복귀를
      연결하지 않고 선언된 launcher를 부모로 유지하며 새 capture gap
      `langgraph.ambiguous_subgraph_return`을 기록한다(`check`는 다중 step 경로 규칙과 `topology-unchanged`를
      `INSUFFICIENT_EVIDENCE`로 판정).
  - **Review-candidate reader의 알 수 없는 필드 무시와 입력 값 비노출(#126, PR #161).** `ReviewCandidateReport`와
    `ReviewCandidate`가 `extra="ignore", hide_input_in_errors=True`로 읽는다(알 수 없는 필드를 버리는 동작은
    SyncMill·Toolgraph reader의 `extra="ignore"`와 같다). 알 수 없는 키는 버려지고, 검증 실패 메시지에 거부된 입력 값이 찍히지 않으며, `build_report`는 candidate
    `ValidationError`를 `ReviewCandidate for trace '<id>'` 제목으로 다시 만든다.
    `contracts/review-candidates.schema.json`(schema v1)은 바이트 단위로 그대로다.
  - **`analyze`와 incident memo의 기록된 task 표식(#127, PR #162).** `trace.status`는 그대로 `"error"` 또는 `"ok"`로
    두고(`diagnose.TRACE_STATUS_SCOPE`: `"trace status reports whether a recorded step failed, not whether the run completed"`),
    trace가 가진 기록된 task 표식(`source=interrupt` step, `source=scheduled` step, `langgraph.undecided_interrupt`
    capture gap)의 개수를 `diagnose.recorded_task_markers(nt)`로 세어 `analyze` warnings(current·baseline 각각)와
    incident memo의 `Recorded Task Markers` 줄에 중립적인 기록 개수로 적는다. 세 표식이 모두 0개인 trace의 출력은 바이트
    단위로 같다.
  - **JSON 중첩 깊이 9000 상한과 문서 디코딩 재귀 방어(#167·#168, PR #169·#171·#172).**
    - **JSON 깊이 상한(#167, PR #169):** Python 3.12·3.13의 `json`은 약 10,000단계 근처에서 깊은 JSON을 거부하지만
      3.14는 C 스택이 허용하는 만큼 받아들이는 버전 간 차이를 없애기 위해, `input_validation.loads`가 파싱 전에
      `check_text_depth`로 JSON 텍스트를 훑어 깊이 `MAX_JSON_DEPTH`(9000)를 넘는 배열·객체 중첩을 모든 Python 버전에서
      `ValueError("JSON nesting too deep")`로 거부한다. `ingest --sqlite`도 snapshot 시간 예산
      안에서 `sqlite_snapshot._check_json_depth`로 metadata, JSON checkpoint 본문, 기존 checkpoint에 속한 JSON write의
      깊이를 검사한다.
    - **깊은 문서 처리 중 `RecursionError`의 `ValueError` 변환(#168, PR #171):** 이미 디코딩된 Python 객체를 받는 라이브러리
      진입점이나 재귀 한도를 넘게 중첩된 값으로 디코딩되는 조작된 SQLite checkpoint 본문처럼 텍스트 JSON 게이트를 거치지 않는
      경로에서 깊은 구조 때문에 `RecursionError`가 나면, `input_validation.refuses_deep_nesting` 데코레이터가
      `artifact.from_obj`, `OTLPSpanAdapter.from_documents`/`discover`/`ingest`,
      `PhoenixExportAdapter.__init__`/`ingest`, `LangGraphCheckpointAdapter.discover`/`ingest` 경계에서 `ValueError`로
      바꿔 CLI가 raw traceback(exit 1) 대신 usage/input 에러(exit 2)로 끝난다.
  - **긴 `PathPattern`의 `RecursionError` 해소(#170, PR #174).** 순수 Python forward matcher(`analysis/patterns._advance`)가
    predicate마다 한 번씩 재귀해 predicate 약 1000개부터 `find_matches`·`iter_matches`·`search`가 `RecursionError`를
    냈다. 이제 lazy 후보 iterator(`_candidates`)의 명시적 스택으로 걷고, 매칭 시점의 step 이름을 path 옆 `names` 리스트에
    둔다(`Step`이 mutable이라 path에서 이름을 다시 읽으면 동등하지 않다). 매칭 결과, `iter_matches`의 yield 순서, gap BFS의
    지연 실행은 그대로다. CLI `query`·`analyze`는 짧은 preset만 써서 영향이 없었다.
  - **`--backend ladybug`는 첫 predicate 뒤에 gap이 없고 predicate 6개 이하인 패턴만 Cypher로 실행한다(#173·#176, PR #177).** bounded gap은
    `CAUSED_BY*lo..hi`로 컴파일되는데 LadybugDB가 그 범위의 인과 경로를 모두 열거해, step마다 원인이 여럿이면 경로 수가
    지수적으로 는다(#176: preset `tool-retry-failure-near`가 원인 2개짜리 200-step trace에서 120초 안에 끝나지 않았고,
    기본 백엔드는 0.02초). 긴 패턴은 계획 비용이 predicate 수에 따라 커진다(#173: 1-step trace에서 32개 17.5초, 1000개
    `RuntimeError`). 이제 `store.ladybug._runs_natively`가 첫 predicate 뒤에 gap이 있거나 `MAX_NATIVE_PREDICATES`(6)를 넘는 패턴을 순수 Python
    fallback으로 보내고 `fell_back_to_python`을 켠다. 결과는 같다. `compile_to_cypher`는 그대로다. `query
    tool-retry-failure-near --backend ladybug`는 이제 stderr에 fallback 안내를 내고, 안내 문구는 `LadybugDB does not run
    patterns with a gap or more than 6 predicates; …`로 바뀌었다(이전에는 `pattern not Cypher-compilable (unbounded gap)`).
- **열린 이슈 2개(#180·#181, 2026-11-04 등록).** 이전 구간의 미등록 후속 항목을 옮긴 것이다(아래 "남은 결정과 후속
  항목" 1번). 같은 날 #183의 lock 갱신 중에 찾은 #184는 하한 상향으로 고쳐 PR #187로 닫았고, 그 수정이 남긴 한계를
  옮긴 #188은 2026-11-05에 문서화된 한계로 닫았다(not planned, 1번). 0.9.0 시점(2026-10-24)에는 열린 이슈가 없었다: `2026-10-20`에 남아 있던 보류 결정·후속 이슈(#126~#129, #142, #143)와 이번 구간에 등록한
  이슈(#150, #152, #154, #155, #158, #164, #167, #168, #170, #173, #176)는 모두 닫혔다. #173은 #170 계획 리뷰에서, #176은
  #173 측정 중에 찾아 등록했다.

### `c4be406` 이후 착지한 변경

| PR | merge | 내용 |
| --- | --- | --- |
| #147 | `9df9093` | 0.8.0 릴리스 기록(문서만) |
| #148 | `c80bb96` | #142: 시작 시각·시작 번호로 고른 OTLP·Phoenix loop 부모를 `graph_parent_heuristic` origin으로 기록하고 `EXPLICIT_ORIGINS`에서 뺀다. in-trace `SPAN_LINK`가 같은 부모를 가리키면 `graph_parent`로 두고 `otlp.graph_parent_by_timing`에서 뺀다. 내용 기준 artifact schema v8 |
| #149 | `05d57e6` | #143(문서): raw `CAUSED_BY` 그래프 설명을 "every real predecessor"에서 "every recorded predecessor"로 고치고, projection 손실과 수집 충실도를 구분한다. `CONTRIBUTING.md`의 타이밍·순서 규칙도 실제 동작에 맞췄다(문서·독스트링만) |
| #151 | `c911fa3` | #143(CLI): `explain`과 `query --explain`이 모든 lossy 체인에서 "more than one recorded cause" 문구를 쓰고, `query --explain`은 "in this chain"으로 통일한다 |
| #153 | `ea93ffc` | #152: `examples/getting_started_ko.ipynb`를 0.8.0 기준으로 다시 실행해 출력 셀을 갱신했다(문서·노트북만) |
| #156 | `f113f54` | #150: LangGraph subgraph 복귀 edge를 `checkpoint_subgraph_return` origin으로 기록하고, 복귀 지점을 부모 이어짐보다 앞서 기록된 마지막 subgraph checkpoint로 고른다. 내용 기준 artifact schema v9 |
| #157 | `a323ebc` | #155: 선언된 부모가 subgraph를 띄운 launcher checkpoint인 비-loop checkpoint는, subgraph 노드의 task가 `_pull_task_ids`로 인식한 pull task이면 `versions_seen[node]`가 launcher와 다를 때만 subgraph를 거쳐 이어진다(`Send`·미인식 task는 예전처럼 잇는다) |
| #159 | `a3bfb7c` | #154: `compile(checkpointer=True)`의 persistent subgraph에서 새 launcher를 만나면 새 실행을 시작하고 그 부모를 두 번째 `checkpoint_parent`로 받는다(오류 상속에서는 제외). #155의 `versions_seen` 게이트를 persistent·중첩 namespace에도 적용한다 |
| #160 | `972e7d6` | #158: `__copy__` fork는 같은 `(launcher, ns)`에서 앞선 step이 고른 복귀 지점이 없거나 모두 그 후보 subgraph checkpoint일 때만 그 후보를 거친다. 그렇지 않으면 복귀를 보류하고 `langgraph.ambiguous_subgraph_return`을 공시한다 |
| #161 | `709da55` | #126: `ReviewCandidateReport`와 `ReviewCandidate`가 `extra="ignore", hide_input_in_errors=True`로 읽고, candidate 검증 오류 제목을 `ReviewCandidate for trace '<id>'`로 통일한다 |
| #162 | `67ce4f1` | #127: `diagnose.recorded_task_markers`로 `interrupted`·`scheduled`·`undecided interrupt` 기록 개수를 `analyze` 경고와 memo의 `Recorded Task Markers` 줄에 표시하고 `TRACE_STATUS_SCOPE`로 trace status의 범위를 밝힌다 |
| #163 | `bc01888` | #128: `test.yml`에 Python 3.13·3.14 `[cypher]` 전체 스위트 job과 패키지 classifier를 추가했다. 두 job을 required check에 넣는 일은 PR이 병합 후 선택적 소유자 작업으로 남겼고, 2026-10-24 현재 branch protection required check는 그 둘을 포함해 총 10개다 |
| #165 | `2817518` | #164: `test_interrupt_beside_a_raising_sibling`에서 `__interrupt__` write가 저장된 뒤에만 형제 노드가 예외를 던지도록 동기화해 Python 3.13 SQLite 타이밍 경합을 없앴다 |
| #166 | `04e7b30` | #129: `contracts/phoenix-runtime.json`의 E2E Phoenix 서버 이미지를 `18.0.0`에서 `20.24.0`으로 올렸다(`px` CLI는 `1.18.8` 유지) |
| #169 | `a79c06c` | #167: `input_validation.loads`가 파싱 전에 `check_text_depth`로 JSON 중첩 깊이 9000 초과를 거부하고, `ingest --sqlite`도 `sqlite_snapshot._check_json_depth`로 같은 상한을 적용한다 |
| #171 | `47e5349` | #168: `input_validation.refuses_deep_nesting`으로 `artifact.from_obj`와 세 어댑터의 `from_documents`·`__init__`·`discover`·`ingest` 경계에서 `RecursionError`를 `ValueError`로 바꾼다 |
| #172 | `7729d2f` | `test_json_depth_cap.py`의 `INSERT INTO writes`가 컬럼 이름을 명시하도록 고쳐 `langgraph-checkpoint-sqlite` 3.1.2의 `writes.task_path` 컬럼 추가(upstream-drift run `39982273053`)에 대응했다 |
| #174 | `7c16ee0` | #170: `analysis/patterns._advance`를 predicate마다 재귀하는 대신 lazy 후보 iterator의 명시적 스택으로 바꾸고, back-reference는 매칭 시점에 저장한 이름과 비교한다. 매칭 결과와 yield 순서는 그대로다 |
| #175 | `64f6cae` | 이 전달 상태 절(문서만)과 `.gitignore`의 memtomem 로컬 디렉터리 |
| #177 | `c9cd600` | #173·#176: `LadybugStore`가 첫 predicate 뒤에 gap이 없고 predicate 6개 이하인 패턴만 Cypher로 실행하고 나머지는 순수 Python fallback으로 보낸다. CLI fallback 안내 문구를 고쳤다 |
| #178 | `c3c3896` | 0.9.0 준비: 버전·lock, CHANGELOG 날짜와 릴리스 단위 claims review 4라운드 반영, 이 절의 #177 기록 |
| #179 | `2595b9b` | 이 절에 0.9.0 배포 기록(문서만) |
| #182 | `c7d84af` | 이 절의 열린 이슈를 #180·#181로 갱신(문서만) |
| #183 | `be85ad4` | Dependabot 2건(GHSA-6q48-6c7w-9gw2 critical, GHSA-6hmw-9432-67qq medium): `uv.lock`만 `certifi` 2026.10.23, `langgraph-checkpoint-sqlite` 3.1.3으로 올렸다. sqlite 3.1.2 이상이 `langgraph-checkpoint>=4.3.0`을 요구해 `langgraph-checkpoint`도 4.1.1→4.3.1. `pyproject.toml` 하한은 그대로(아래 "남은 결정과 후속 항목" 1번의 #184) |
| #185 | `4e44e82` | Dependabot 3건(GHSA-pcg2-g6cj-q92c, GHSA-r4j5-9xpp-3985 medium, GHSA-pw9p-v7r6-gx4p low): `uv.lock`만 `tornado` 6.5.10→6.6. tornado는 `ipykernel`·`nbclient`를 거친 dev group 의존성이라 배포 패키지와 무관하다 |
| #187 | `afcf7f7` | #184: `pyproject.toml` 하한을 `langgraph-checkpoint>=4.3.0`, `langgraph-checkpoint-sqlite>=3.1.2`로 올리고 `tests/test_langgraph_unrebuildable_error.py`를 추가했다. 4.3.0 전에는 허용 타입인데 다시 만들 수 없는 오류 채널 값이 `None`으로 읽혀 실패가 공시 없이 사라졌다 |
| #189 | `89c80c2` | 0.9.1 준비: 버전·lock, `CHANGELOG.md` `## 0.9.1 - 2026-11-04`(릴리스 노트 claims review 3라운드로 #184 항목을 고친 메커니즘만으로 좁힘), 이 절 |

### 이번 구간의 결정(2026-10-20~24, PR #148~#178)

1. **#142(PR #148):** 이슈의 옵션 1(`otlp.graph_parent_by_timing` 코드가 있으면 모든 `graph_parent` edge를 명시된 조상에서
   제외)은 선언된 체인 `plan→exec→report` 옆에 무관한 타이밍 loop가 있는 trace에서 실패 분류를 `[x]`/`[y]`에서
   `[y, x]`/`[]`로 바꾸므로 기각하고, 옵션 2(`graph_parent_heuristic` per-edge origin + schema v8 조건부 스탬핑)를 택했다.
   계획 리뷰 1라운드에서 `add()`의 `(effect, cause)` 중복 제거 때문에 타이밍으로 고른 부모로의 선언된 `SPAN_LINK`가 조용히
   버려지는 문제가 드러나, in-trace `SPAN_LINK`가 같은 부모를 가리키면 `GRAPH_PARENT`로 유지하고
   `otlp.graph_parent_by_timing` 개수에서 빼는 corroboration 규칙을 더했다(`SPAN_LINK`로 승격하면 우선순위가 2가 되어 트리
   부모가 바뀌므로 `GRAPH_PARENT` 유지).
2. **#143(PR #149·#151):** 소유자가 옵션 1(설계 문구를 실제 동작에 맞춰 "every recorded predecessor"로 고침)을 택했다.
   런타임 출력이 바뀌지 않는 문서·독스트링 수정(PR #149)과 기존 lossy trace 출력 한 줄이 바뀌는 CLI fan-in 문구 수정(PR
   #151)을 별도 PR로 나눠 착지시켰다.
3. **#150·#155·#154·#158(PR #156·#157·#159·#160):** LangGraph subgraph 복귀 edge를 `checkpoint_subgraph_return`(schema v9
   조건부 스탬핑)으로 분리하면서, 계획·구현 리뷰에서 호출자가 직접 쓴 이어짐(`source != "loop"`)과 persistent subgraph의
   반례들을 실제 LangGraph 이력으로 측정해 네 단계로 좁혀 풀었다:
   - #150(PR #156): 호출자가 쓴 checkpoint를 가려내는 후보 규칙 세 가지(loop step만 복귀, `channel_versions`로 fork
     짝짓기, LOOP-leaf 선택)가 실제 이력에서 깨져 모두 걷어 내고, per-edge origin과 시간순 직전 subgraph checkpoint
     선택만 먼저 넣었다. 호출자가 쓴 checkpoint 판별은 #155로 넘겼다.
   - #155(PR #157): launcher checkpoint에서 `_pull_task_ids`로 계산한 pull task id와 `versions_seen[node]` 진행 여부를
     결합해, 인식된 pull task에서는 `versions_seen[node]`가 launcher와 다른 비-loop checkpoint만 subgraph를 거치게
     했다. 다른 노드 이름의 `update_state`와 replay fork는 선언된 부모를 유지하고, subgraph 노드 자신으로 한
     `update_state`는 구분할 수 없어 여전히 복귀로 잇는다(알려진 한계). `Send`·미인식 task는 예전처럼 잇는다.
   - #154(PR #159): `compile(checkpointer=True)` persistent subgraph가 모든 실행을 한 체인으로 쌓는 특성에 맞춰, 새
     launcher를 만나면 두 번째 `checkpoint_parent`를 추가(오류 상속에서는 제외)해 실행별 경계를 복원했다.
   - #158(PR #160): `__copy__` fork가 나중에 `update_state`로 바뀐 subgraph checkpoint를 거치면 기록에 없는 경로를
     만들므로, 같은 `(launcher, ns)`에서 앞선 step이 고른 복귀 지점이 없거나 모두 그 후보일 때만 연결하고 아니면 복귀를 보류한 채
     `langgraph.ambiguous_subgraph_return`을 공시하도록 했다.
4. **#126(PR #161):** `contracts/review-candidates.schema.json`은 이미 `"additionalProperties": true`였고
   SyncMill·Toolgraph reader도 `extra="ignore"`를 쓰고 있었으므로, 계약 스키마는 바꾸지 않고 `tracegraph`
   reader(`ReviewCandidateReport`, `ReviewCandidate`)만 `extra="ignore", hide_input_in_errors=True`로 맞췄다.
5. **#127(PR #162):** 미완료 실행을 위해 trace header를 세 값(`unset` 포함)으로 만드는 안은, Phoenix ingest가 상태를
   보고하지 않은 span에 이미 `UNSET`을 쓰므로 "상태 없음"과 "미완료"가 섞이고 artifact 버전과 header migration이
   필요하므로 채택하지 않고, `trace.status`는 "기록된 step의 실패 여부"로 범위를 명시(`TRACE_STATUS_SCOPE`)한
   뒤 `interrupted`·`scheduled`·`undecided interrupt` 표식 개수를 `analyze` 경고와 incident memo에 중립적으로 보고하는
   방식을 택했다.
6. **#128·#164(PR #163·#165):** Python 3.13·3.14 `[cypher]` 스위트를 CI에 추가하면서 발견된
   `test_interrupt_beside_a_raising_sibling`의 3.13 SQLite 간헐 실패(600회 중 7회)는 제품 버그가 아니라 테스트의 스레드
   경합(형제 노드가 `__interrupt__` write보다 먼저 예외를 던져 취소시키는 경우)임을 확인하고 `put_writes` 동기화로
   고쳤다(#165).
7. **#129(PR #166):** E2E Phoenix 서버 핀을 `18.0.0`에서 `20.24.0`으로 올렸다. 원격 E2E 워크플로([run
   39808960992](https://github.com/memtomem/tracegraph/actions/runs/39808960992), linux/amd64, 20.24.0)가 통과했고,
   로컬 재현에서 18.0.0과 20.24.0이 모두 통과했으며, run 고유 값을 마스킹하면 CI 20.24.0 run의 증거 파일 7개가 로컬
   18.0.0 run의 것과 일치했다.
8. **#167·#168·#170(PR #169·#171·#172):** 깊게 중첩된 JSON을 Python 3.12·3.13은 거부하고 3.14는 받아들이는 차이(#167)는
   `input_validation.loads`의 파싱 전 텍스트 깊이 스캔(9000 상한)과 `sqlite_snapshot._check_json_depth`로 막고, 텍스트
   JSON 게이트를 거치지 않는 디코딩된 객체·SQLite checkpoint 입력 경로(#168)는 어댑터·artifact 진입점의
   `refuses_deep_nesting` 데코레이터로 막았다. #168 계획 리뷰에서 찾은 `patterns._advance`의 predicate 개수 비례 재귀는
   CLI에서는 닿지 않는 별도 문제로 보아 #170으로 분리 등록했다.
9. **#170·#173(PR #174):** 소유자가 옵션 1(명시적 스택으로 반복문 전환)을 택했다. 옵션 2(`PathPattern`의 predicate 수
   상한)는 지금 동작하는 패턴을 거부하고 임의의 상한을 공개 API에 넣어야 해서 택하지 않았다. 계획 리뷰 1라운드에서
   path로 이름을 다시 읽는 설계가 `Step`이 mutable이라 동등하지 않음이 드러나 매칭 시점 이름을 저장하는 `names` 리스트로
   바꿨고, gap BFS의 지연 실행을 고정하는 테스트를 더했다. 같은 리뷰에서 `LadybugStore`의 네이티브 경로가 긴 패턴에서
   느려지고 `RuntimeError`를 내는 문제가 드러나 #173으로 분리 등록했다.
10. **#173·#176(PR #177):** #173 측정 중 bounded gap 쿼리가 경로 열거 때문에 지수적으로 느려지는 #176(CLI `query
    tool-retry-failure-near --backend ladybug`로 닿음)이 드러나, 소유자가 새 이슈로 기록하고 #173을 넓혀 함께 고치기로
    했다. 임계치 6은 3000-step chain과 DAG 양쪽에서 Cypher가 fallback보다 빨랐던 가장 큰 predicate 수다. 엔진의
    `RuntimeError`를 잡아 fallback하는 이슈의 옵션 2는, 엔진이 타입 없는 `builtins.RuntimeError`만 내서 메시지 비교가
    필요하므로 택하지 않았다. `compile_to_cypher`는 공개 API라 그대로 두고 실행 여부를 store가 정한다. bounded gap을
    Cypher로 실행하고 안내를 띄우지 않던 기존 설계를 뒤집은 변경이다.
11. **0.9.0 릴리스(PR #178):** 소유자가 2026-10-24에 릴리스를 지시했다. PR마다 쓴 CHANGELOG 항목을 한 릴리스로 묶자
    나중 PR이 틀리게 만든 주장과 0.8.0 기준으로 처음부터 사실이 아닌 "as before" 주장이 드러나, claims review를 4라운드
    돌렸다(13 → 4 → 6 → 0건, 2·3라운드 지적은 앞 라운드에서 고쳐 쓴 문장이 아니라 원래 문장에서 나왔다). 3라운드는 0.8.0과
    비교하거나 바뀌지 않았다고 말하는 문장만 대상으로, 재현할 수 있는 곳은 양쪽 트리에서 재현했다. 리뷰가 끝난 뒤에만 태그를 달았다.
    [GitHub Release v0.9.0](https://github.com/memtomem/tracegraph/releases/tag/v0.9.0)(prerelease) 노트도 게시 전에
    claims review를 3라운드 돌렸다(13 → 3 → 0건). 1라운드는 요약에서 빠진 조건과 "Before you upgrade"에서 빠진 변경이었고,
    2라운드 3건 중 1건은 1라운드에 고쳐 쓴 `__copy__` 문장이었다.

### 검증 증거

PR별 검증 수치는 각 PR 본문에 적힌 것만 옮겼다. "0.9.0 배포", "0.9.0 뒤 lock 갱신", "0.9.1 배포"를 뺀 행은 PR #147~#178
구간만 다룬다. 두 "배포" 행은 배포 run과 배포 후 측정에서 옮겼다. 측정 환경은 PR 본문마다 다르고(#166의 원격 E2E는 linux/amd64), 상세 수치와 변이(mutation)·리뷰 표는 해당 PR 본문에 있다.

| 검증 | 결과 |
| --- | --- |
| 전체 테스트 `pytest` | PR별 통과 수(#163·#166 전체 스위트는 skipped 수 미기재, 나머지는 모두 12 skipped): #148·#149 2791, #151·#153 2792, #156 2809, #157 2816, #159 2829, #160 2837, #161 2841, #162 2850, #163 2852(Python 3.12·3.13·3.14 `[cypher]`, 3.14 core는 2762), #165 2850(경합 테스트를 3.12·3.13·3.14 각각 SQLite 600회 + in-memory 600회, 버전마다 1200회 모두 통과), #166 2852, #169 2898, #171 2912(3.13.2·3.14.4에서도 신규 14개 통과), #172 2912(최신 upstream `langgraph 1.2.16`·`langgraph-checkpoint 4.3.0`·`langgraph-checkpoint-sqlite 3.1.2`에서 `-m "not perf"` 2900 passed), #174 3217(신규 305개, `tests/test_patterns.py`는 3.13.2·3.14.4에서 각 1232 passed), #177 **3227 passed, 12 skipped**(Ladybug·CLI·compile 테스트는 3.13.2·3.14.4에서 각 378 passed) |
| lint·타입 | PR 본문 기준: `ruff` 통과는 #147·#153·#175를 뺀 모든 PR, `mypy` 통과는 #148·#156·#157·#159·#160·#161·#162·#163·#169·#171·#174·#177, `git diff --check` 통과는 #149·#169·#174·#175·#177에 적혀 있다 |
| 0.9.0 뒤 lock 갱신 | PR 본문 기준. #183: 새 lock의 venv에서 `suite-run` 3227 passed / 12 skipped CLEAN, 같은 코드를 이전·새 환경에서 돌린 golden 265개 바이트 단위 일치(각 실행이 의존성 버전을 출력하고 이 worktree의 `src`를 import), 리뷰 1라운드 SHIP. #185: `suite-run` 3227 passed / 12 skipped CLEAN, `tests/test_notebooks.py` 2 passed(skip 아님), golden은 CLI가 tornado를 import하지 않아 생략, 리뷰 1라운드 SHIP |
| 골든·A/B 하네스 | #148·#156·#157(252개), #159·#160(golden 252개 + `ab-explain` 426개), #161·#162·#169·#171·#174·#177(265개) 바이트 단위 일치. #151은 의도된 lossy fan-in 한 줄만 변경(28개 `explain` + 6개 `query --explain`) |
| 회귀 테스트 판별력 | #148(7개 변이), #156(5개), #157(6개), #159(6개), #160(수정 전 코드 + 변이 4개), #161(4개), #162(4개), #169(13개), #171(데코레이터 8개 개별 제거), #174(6개), #177(4개) 모두 신규 테스트가 검출 |
| 0.9.0 배포 | 리허설 run [40063647251](https://github.com/memtomem/tracegraph/actions/runs/40063647251), 배포 run [40064065262](https://github.com/memtomem/tracegraph/actions/runs/40064065262). wheel `441d704f5ce901c61db4de566b11064f58fae9a76887da1e9a9184d86bf711b5`, sdist `103a9411cb55d63b636b7c89d6a1c6c53013bce8da0c5fcafe6ec3cb22d92b28`가 리허설 build·TestPyPI·배포 build·PyPI에서 같다. 두 인덱스 모두 provenance 200, 설명은 각 태그의 `README.md`와 같다. 깨끗한 Python 3.12.11 core·cypher 설치에서 `verify_wheel` PASS(cypher는 backend parity도 PASS), `uvx --refresh --from agent-tracegraph==0.9.0 tracegraph --version`도 0.9.0을 출력했다. 배포된 0.8.0 `validate`는 0.9.0 코드가 쓴 schema 1·2·7 artifact를 받고, `graph_parent_heuristic`·`checkpoint_subgraph_return` artifact는 `unsupported artifact schema_version 8`/`9 (this build reads 1, 2, 3, 4, 5, 6, 7)`로 거부한다 |
| 0.9.1 배포 | 리허설 run [41929669043](https://github.com/memtomem/tracegraph/actions/runs/41929669043), 배포 run [41930880887](https://github.com/memtomem/tracegraph/actions/runs/41930880887). wheel `41a50ce8e86c603e3d4814e5c239697787e3a8bf0a094561386ecb0aa2b3ce00`, sdist `9ff488fa92c6e06cf2029fcee399f27ba6c8a0c146e587759e7d0c2f8220001f`가 리허설 build·TestPyPI·배포 build·PyPI에서 같다. 두 인덱스 모두 provenance 200(wheel·sdist), 설명은 각 태그의 `README.md`와 같다. 깨끗한 Python 3.12.11 core·cypher 설치(TestPyPI 파일, PyPI 파일 각각)에서 `uv pip check` 통과, `verify_wheel` PASS(cypher는 backend parity도 PASS), `uvx --refresh --from agent-tracegraph==0.9.1 tracegraph --version`도 0.9.1을 출력했다. `uv pip compile` 측정: 0.9.1은 `langgraph-checkpoint==4.1.1`·`==4.2.0`·`langgraph-checkpoint-sqlite==3.1.1` pin과 풀리지 않고 `langgraph-checkpoint==4.3.0`·`langgraph-checkpoint-sqlite==3.1.2` pin과 풀리며, 0.9.0은 다섯 pin 모두와 풀린다. GitHub Release 노트는 claims review 1라운드 SHIP |
| 리뷰 게이트 | PR 본문에 적힌 라운드 수(#148 plan 2·diff 2, #149 plan 2·diff 3, #151 diff 2, #156 plan 2·diff 4, #157 plan 2·diff 2, #159 4라운드, #160 3라운드, #161 plan 2·diff 3, #162 plan 3·diff 2, #163 plan 2·diff 2, #165 diff 2, #166 plan 2·diff 2, #169 plan 5·diff 3, #171 plan 2·diff 2, #174 plan 2·diff 2, #175 claims-check 5라운드, #177 plan 2·diff 2). 마지막 라운드 **SHIP**이 본문에 적힌 것은 #148·#149·#151·#156·#157·#159·#160·#161·#163·#165·#166·#169·#171·#174·#177이다. #175는 마지막 라운드가 NEEDS-FIX(Minor 2, 1개 반영·1개 기각)였다. #162는 라운드와 수정 내용만 있고 최종 판정이 없으며, #147·#153·#172 본문에는 리뷰 기록이 없다 |

### 남은 결정과 후속 항목

1. **#184는 PR #187(`afcf7f7`)로 고쳐 닫혔고 0.9.1로 배포했다. #188은 닫았고, 열린 이슈 #180·#181은 소유자 결정 전이다:**
   - #184: `langgraph-checkpoint` 4.3.0 전의 `JsonPlusSerializer`는 허용 타입인데 다시 만들 수 없는 값(macOS·Linux에서
     읽은 Windows 경로 등)을 `None`으로 읽었다. 실제 `StateGraph`와 `SqliteSaver`로 만든 checkpoint의 오류 채널 값을
     `WindowsPath`로 바꿔 측정하면, sqlite 3.1.1을 고정한 채 checkpoint 4.2.0에서는 trace가 `ok`(실패 소실, capture gap 없음),
     4.3.0에서는 `fetch`가 error다. 하한을 `langgraph-checkpoint>=4.3.0`(sqlite advisory를 고친 첫
     `langgraph-checkpoint-sqlite` 3.1.2가 요구하는 하한과 같다)과 `langgraph-checkpoint-sqlite>=3.1.2`로 올렸고,
     `tests/test_langgraph_unrebuildable_error.py`가 이 경우(msgpack의 허용 생성자 호출)를 고정한다. 바뀐 것은 이 경우뿐이다.
     다른 방식으로 디코딩에 실패한 값(예전 `json` 형식 checkpoint의 `WindowsPath`는 4.3.1에서도 `None`, 측정)과, 저장된
     인자 자체가 비어 있거나 falsey인 값(예: `Decimal`의 `""`)은 여전히 오류가 아닌 것으로 나온다. 0.9.0은 `langgraph-checkpoint==4.1.1`·
     `==4.2.0` pin과 함께 설치되지만 새 하한으로 빌드한 wheel은 그렇지 않다(`uv pip compile` 측정). 0.6.1의 sqlite 하한과
     같은 종류의 설치 호환성 변경이고, 소유자가 0.6.1처럼 patch(0.9.1)로 정했다. 남은 한계와 "다시 만들지 못함"의
     공시는 #188로 옮겼다.
   - #188(닫음, not planned, 2026-11-05): falsey payload·`json` 형식 한계와 공시(#184의 선택지 B). 소유자가 선택지 1(문서화된
     한계로 둠)을 골랐다. 선택지 2는 계획 리뷰 전에 프로토타입으로 시험했다(stock strict hook을 감싸 결과가 허용 클래스의
     인스턴스가 아니면 표시, `lc:2` reviver override). 재현한 결함: 정상 상태 값 `re.compile("abc")`에서 ingest가
     `ValueError: ext_hook failed`로 중단되고(`re.compile`은 클래스가 아니라 허용된 함수), 바깥 허용 생성자 안의 실패는
     upstream 재귀를 타서 표시되지 않는다. 리뷰가 4.3.1 소스에서 짚은 나머지(결과 타입으로 복원 성공을 판별할 수 없음,
     메서드 허용 목록 분리, 대체 메시지의 `unknown_fields` 필요)까지 막으면 upstream ext hook을 다시 구현하게 되고, 그래도
     `ingest --sqlite`만 덮는다. 다시 다룬다면 upstream의 serde event(`register_serde_event_listener`)를 받아 capture gap으로
     공시하는 길이다. 경위는 #188의 닫는 코멘트에 있다.
   - #180: `export-review-candidates`의 `tool_key`가 raw span 이름이다(아래 3번의 나머지 절반). SyncMill·Toolgraph
     reader가 `tool_key`를 `^\S+::\S+$`로 검증하고 candidate UUIDv5 id에 넣으므로, 값 전체를 `safe-v1` alias로
     바꾸면 두 reader가 거부하고 id도 바뀐다. 선택지 3개가 이슈 본문에 있다.
   - #181: `summarize` 후속(gap preset 3개 거부, `--backend` 없음, time-to-prioritize 가설 미검증). 우선순위 낮음.
2. **다음 릴리스:** 0.9.1 이후 바뀐 것은 이 배포 기록 문서뿐이다. 릴리스 절차는 [릴리스 런북](releasing.md)이고,
   `pypi` 환경 승인은 소유자만 할 수 있다. `CHANGELOG.md`의 `## 0.9.1 - 2026-11-04`는 준비 PR 날짜이고, 태그와
   배포는 2026-11-05(Asia/Seoul)에 했다.
3. **기존 보류 항목 정리 상태:**
   - 아래 `2026-10-14` 절 5번과 `2026-09-15` 절 3·4·5·7·8번 가운데 이슈로 옮긴 #122(`phoenix diagnose` 종료 코드),
     #123(`from_file` 크기 제한 문서화), #124·#136(Phoenix 숫자 타임스탬프와 loop 부모), #125(`--redact-errors`),
     #126(review-candidates `extra="ignore"`), #127(`analyze`·memo의 기록된 task 표식), #128(Python 3.13·3.14 CI),
     #129(Phoenix E2E 서버 20.24.0 핀)는 모두 해결됐다.
   - Review candidate의 `tool_key` redaction 여부(PR #161에서 분리된 나머지 절반)는 #180, `summarize` 후속(아래
     `2026-10-19` 절 3번)은 #181로 옮겼다.
   - 알려진 한계 #90·#96은 2026-10-19에 고치지 않고 문서화하기로 결정해 닫혔다(PR #97·#98). README의
     `Analysis and output guarantees` 절에 있다.

---

## 이전 전달 상태 — 2026-10-20, `c4be406`(v0.8.0) 기준 (Asia/Seoul)

- **다음 세션 시작점:** `tracegraph-mvp`의 최신 커밋. 제품 코드의 기준은 `4931a33`(PR #114 병합)다. 시작 전에
  `git switch tracegraph-mvp && git pull --ff-only`로 맞춘다. PR #118(`a0d157e`)이 `uv.lock`을 바꿨으므로 그 뒤
  `uv sync --locked --extra cypher`로 venv도 맞춘다. 2026-10-19~20 세션처럼 worktree가 main venv를 공유하면 그
  venv도 맞춰야 한다. 이 Mac에서 sync 전 main venv의 langgraph는 1.2.2였다.
- **0.8.0 공개 완료(2026-10-20).** `agent-tracegraph` 0.8.0이 PyPI 최신이다. `test-v0.8.0`과 `v0.8.0`이 모두
  `c4be406`(PR #146)을 가리킨다. 업그레이드 주의는
  [GitHub Release v0.8.0](https://github.com/memtomem/tracegraph/releases/tag/v0.8.0)의 "Before you upgrade"에
  있다. PR #145가 `## Unreleased`를 `## 0.8.0 - 2026-10-20`으로 옮겼고, PR #146이 #136 예시를 각각 독립된
  export로 고쳤다. memo·`analyze`·CLI 출력 문구와 Phoenix loop 부모 선택이 바뀌므로 patch가 아니라 minor다.
  사용자에게 보이는 변경은 셋이다:
  - **Phoenix loop 부모(#136, PR #139).** 0.7.0부터 읽을 수 없게 된 `10**17` 미만 숫자 시각이라도, span과 모든
    후보가 그런 숫자로 시작하면 그 숫자로 가장 가까운 앞 후보를 부모로 고른다. 0.7.0이 거부하던 예(a·b가
    1783987200·1783987201, c가 1783987202에 `parent_id` 없음)는 다시 b를 부모로 받아들인다. 0.7.0이 c의
    `parent_id`로 대신하던 export에서는 고르는 부모가 달라질 수 있고, 그에 따라 세 가지가 달라질 수 있다. 아래
    예는 각각 위 예에 적은 것만 더한 별개의 export다.
    - 새 선택이 인과 순환을 만들면 거부된다: root span r(1783987199)을 더하고 c의 `parent_id`를 r, b의
      `parent_id`를 c로 하면 0.7.0은 r을 부모로 두고 exit 0이었고, 지금은 b를 골라 `ingest-phoenix`·`analyze`가
      2, `phoenix diagnose`가 1로 끝난다(0.6.1도 거부했다).
    - edge가 `graph_parent`가 되므로 `analyze`가 명시된 조상으로 읽어 실패 분류가 바뀔 수 있다(#142): c의
      `parent_id`를 b로 하고 b·c를 실패시키면 0.7.0은 둘 다 primary, 지금은 b가 primary이고 c가 propagated다.
    - step 번호가 바뀔 수 있다: 시작 시각 없는 x, y(`parent_id` x), z를 더하고 b의 `parent_id`를 y, c의
      `parent_id`를 z로 하면 0.7.0은 c를 3, b를 5로, 지금은 b를 4, c를 5로 번호 붙인다.

    시각 자체는 계속 읽을 수 없는 것으로 공개하고, 고른 것은 기존 `otlp.graph_parent_by_timing`으로 센다.
  - **`analyze`와 incident memo(#138, PR #141).** 두 휴리스틱 부모 코드가 있으면 `analyze`가 그 쪽에 경고를
    붙이고, memo가 fidelity disclosure를 붙인다. `otlp.graph_parent_by_timing`이 있는 trace의 memo는 causal
    ancestry graph에 적는 모든 `graph_parent` edge를 "caused by" 대신 "preceded by (graph parent, possibly chosen heuristically)"로 쓴다.
  - **`explain`·`query --explain`·`inspect`(#140, PR #144).** 같은 경고를 붙이고, 그런 trace에서는 fan-in 문구가
    "real causes"와 "trust this raw chain"을 쓰지 않는다. 코드가 없는 trace의 출력은 바이트 단위로 같다.
  artifact schema는 v7 그대로이고, 새 capture gap 코드도 없다.
- **0.7.0 공개 완료(2026-10-20).** `test-v0.7.0`과 `v0.7.0`이 모두
  `2ea927c`(PR #135)를 가리킨다. 업그레이드 주의는
  [GitHub Release v0.7.0](https://github.com/memtomem/tracegraph/releases/tag/v0.7.0)의 "Before you upgrade"에
  있다. PR #134가 `## Unreleased`를 `## 0.7.0 - 2026-10-20`으로 옮겼고, PR #135가 #124의 영향을 보탰다. #122의
  종료 코드 변경 때문에 patch가 아니라 minor다. 사용자에게 보이는 변경은 셋이다:
  - **`phoenix diagnose` 종료 코드(#122, PR #131).** `px`가 없거나, 응답을 쓸 수 없거나, trace가 없으면 2가 아니라
    1로 끝나고 stderr에 `FAIL <reason>`을 쓴다. 2는 잘못된 인자와 출력 경로에만 남는다. 2로 Phoenix 장애를 감지하던
    wrapper는 1을 봐야 한다.
  - **`--redact-errors`(#125, PR #133).** `ingest-otlp`와 `ingest`에서 오류 메시지를 artifact에 남기지 않는다. 실패한
    step은 `error` 상태를 유지하고 `unknown_fields`에 `error_msg`를 넣는다. 기본값은 그대로다.
  - **Phoenix 숫자 시각(#124, PR #132).** `10**17`보다 작은 숫자는 나노초로 읽지 않고, 읽을 수 없는 시각으로
    `otlp.unreadable_timestamp`에 공개한다. Phoenix `trace get`의 ISO 문자열은 그대로다. 그런 숫자가 든
    export는 step 순서, 같은 `graph.node.id`를 가진 여러 span 중 고른 부모, 수용 여부 자체가 0.6.1과 다를 수
    있다. 예: `graph.node.id` `loop`인 a·b(시작 1783987200·1783987201)와, 1783987202에 시작하고
    `graph.node.parent_id` `loop`에 `parent_id`가 없는 c. 0.6.1은 b를 c의 부모로 골라 exit 0이었고, 지금은
    `ingest-phoenix`·`analyze`가 2, `phoenix diagnose`가 1로 끝난다.
    0.7.0 claims 리뷰 두 라운드가 찾았고(거부, 부모 변경, 순환 fallback 거부, 독립 span 순서 변경), 모두
    게시된 0.6.1과 main을 나란히 돌려 재현했다. 상대 순서를 부모 선택에 쓰는 개선은 #136이다.
  artifact schema는 v7 그대로이고, 새 capture gap 코드도 없다.
- **0.6.1 공개 완료(2026-10-20).** `test-v0.6.1`과 `v0.6.1`이 모두
  `b6b3a7b`(PR #120)를 가리킨다. 업그레이드 주의는
  [GitHub Release v0.6.1](https://github.com/memtomem/tracegraph/releases/tag/v0.6.1)의 "Before you upgrade"에
  있다. `## 0.6.1 - 2026-10-20`의 변경은 하나다: `langgraph-checkpoint-sqlite` 하한이 `>=2`에서 `>=3.1.1`로
  올랐다(GHSA-47pj-3jcm-6whg). `git diff v0.6.0 v0.6.1 -- src/ README.md`는 비어 있다. 이 advisory는 store
  경로에 관한 것이고 tracegraph는 `SqliteSaver`를 쓴다. PR #118에는 새 lock에서 전체 테스트 통과와 fixture 출력
  일치가 기록돼 있다. lock은 Dependabot 경고 8건을 모두 넘겼다(전부 `fixed`, 열린 경고 0개).
- **0.6.0 공개 완료(2026-10-20).** `test-v0.6.0`과 `v0.6.0`이
  모두 `218abe6`(PR #116)을 가리킨다. 업그레이드 주의는
  [GitHub Release v0.6.0](https://github.com/memtomem/tracegraph/releases/tag/v0.6.0)의 "Before you upgrade"에
  있다. release-prep PR이 `## Unreleased`를 `## 0.6.0 - 2026-10-20`으로 옮겼다. 거기에는 아래 이전 절의 항목(#85·#79·#82·#93·#60, #90·#96 문서)과 이번 세션의
  수정 7개가 있다. 0.6.0에서 놓치기 쉬운 동작 변경은 다음과 같다. 전체 목록은 `CHANGELOG.md`의 `## 0.6.0`이다:
  - **cost 상한(PR #108).** 끝까지 풀어 쓴 길이가 64자(`model.MAX_COST_CHARS`)를 넘는 cost는 `analyze`가 합산하지
    않고, 총액을 보류하면서 상한을 밝히는 별도 note를 붙인다. OTLP ingest는 그런 값을 정규화해 저장하지 않고, 읽을 수
    없는 값으로 다뤄 `otlp.unreadable_total_cost`·`otlp.unreadable_component_cost`로 공개한다. model 자체는 cost
    문자열의 길이를 검사하지 않는다. `model`에 `MAX_COST_CHARS`와
    `cost_is_bounded`가 새로 생겼다. load 시점에 artifact를 거부하지는 않는다.
  - **cost 합계와 baseline delta가 정확해졌다(PR #113).** 정밀도 160에 `Inexact`를 trap한다. 유효숫자가 28자리를
    넘는 합계는 이제 반올림하지 않은 값이 나온다. 그래도 반올림이 필요하면 총액(또는 delta만)을 note와 함께 보류한다.
    `1.00 + 1.00`은 여전히 `2.00`이다.
  - **CLI 출력.** 두 모듈 콘솔이 `emoji=False`라서 `:ok:` 같은 이름이 그대로 나온다(PR #106). `main()`이 열린
    stdout·stderr를 `errors="backslashreplace"`로 다시 설정하므로, 인코딩할 수 없는 문자는 crash 대신 escape로
    나온다(PR #107).
  - **해시.** `redacted:` alias, 기본 artifact 파일 이름, memo run digest가 `surrogatepass`로 인코딩한다(PR #107).
    lone surrogate가 없는 문자열은 이전과 같은 바이트다. UTF-8이 아닌 `--graph` 경로는 `_tracegraph_graph_fs_`
    접두어 이름을 받는다(PR #112). 이전에 load되던 경로의 이름은 그대로다.
  - **예외 메시지.** schema-v1 `from_obj()`의 edge 읽기 실패 메시지가 상수 `artifact edges could not be read`가
    됐다(PR #105). 예외 텍스트는 이제 `__cause__`에만 있다. v1 migration은 `KeyboardInterrupt`를 제외한
    `BaseException`도 `ValueError`로 거부한다(PR #114). 잡은 예외를 메시지에 쓰는 네 곳은 새 `tracegraph._errors`
    helper를 거친다. 보통 예외의 메시지는 이전과 같다.
- **열린 이슈 5개(#126~#129, #143).** #126~#129는 보류 결정을 이슈로 옮긴 것이다(#122~#129, 2026-10-20).
  #122~#125는 고쳤다. #126 review-candidates `extra="allow"`, #127 중단된 run의 trace status, #128 Python
  3.13·3.14 matrix, #129 Phoenix E2E 서버 pin이 남았다. #136·#138·#140은 고쳤다(0.8.0). #142는 #140의 옵션 2로,
  시작 순서로 고른 `graph_parent`를 `analyze`가 명시된 조상으로 보아 실패를 propagated로 분류하는 문제다(PR #148로
  고침, 미배포). #143은 `README.md`·`docs/USAGE_KO.md`·`analysis/explain.py`의 "every real predecessor" 문구와, 코드가
  없는 trace의 `query --explain` 문구 "in this match … real causes"다. 문서 부분은 소유자 선택(옵션 1)대로 "recorded
  predecessor"로 고쳤고, 기록된 edge와 원본이 선언한 edge의 차이, projection 손실과 수집 충실도의 차이를 적었다.
  `CONTRIBUTING.md`의 "never from timing, ordering" 규칙도 실제 동작에 맞췄다: 선언된 후보 중 선택만 허용하고,
  새로 추가하는 선택은 edge나 `trace.capture`에 표시해야 한다. 기존 LangGraph subgraph 복귀 edge는 표시가 없는
  예외로 문서에 적었다. CLI 문구(`cli.py`의 heuristic 없는 lossy 줄)는 heuristic 고지가 없는 lossy trace의 출력이
  모두 바뀌므로 별도 PR로 남겼고, #143은 그래서 열려 있다. #126~#129는 소유자 결정을 기다린다.

### `ebf09a2` 이후 착지한 변경

| PR | merge | 내용 |
| --- | --- | --- |
| #104 | `519c9a8` | 2026-10-19 절 handoff(문서만) |
| #105 | `3173a65` | #103: v1 migration의 edge 읽기 실패 메시지를 상수로 바꿨다. `__str__`도, metaclass를 거친 type 이름도 포맷하지 않는다 |
| #106 | `dcfa47c` | #102: CLI 모듈 콘솔 두 개를 `Console(emoji=False)`로 만들었다. `summarize`의 `functools.partial`은 지웠다 |
| #107 | `386b1ff` | #101: `diagnose._safe`·`artifact.default_path`·`memo.compute_run_digest`가 `surrogatepass`로 해시한다. LangGraph `_hash_task_id`는 인코딩 실패 시 `None`을 낸다. `main()`이 출력 스트림을 `backslashreplace`로 설정하고, 닫힌 스트림은 건너뛴다 |
| #108 | `acb9015` | #100: `model.cost_is_bounded`(64자)를 OTLP `_as_decimal`과 metrics가 공유한다. 1e1000000의 `decimal.Overflow`, report의 100만 자 합계, OTLP의 10바이트 → 1억 자 저장을 막았다 |
| #113 | `dc49aab` | #111: cost 합계와 delta를 `diagnose._COST_CONTEXT`(정밀도 160, `Inexact` trap)에서 계산한다. #100 CHANGELOG의 "65자·71자"를 "127자·133자"로 정정했다 |
| #112 | `27a1ab2` | #110: `graph_ref._module_name`이 strict UTF-8 해시를 유지하고, 실패할 때만 `os.fsencode` 바이트를 별도 접두어로 해시한다 |
| #114 | `4931a33` | #109: `tracegraph/_errors.py`(`type_name`, `describe`)를 `model._validated_copy`·`langgraph_checkpoint`의 두 곳·`graph_ref`가 쓴다. v1 migration은 shape 검사를 guard 안으로 옮기고 `KeyboardInterrupt`를 제외한 `BaseException`을 잡는다 |
| #115 | `381ede3` | 2026-10-20 절 handoff(문서만) |
| #116 | `218abe6` | 0.6.0 준비: 버전 0.5.0 → 0.6.0, `uv.lock`, CHANGELOG 날짜와 릴리스 전체 기준의 문장 정정, 이 문서 |
| #117 | `7340258` | 0.6.0 릴리스 기록과 lone surrogate `check` 측정(문서만) |
| #118 | `a0d157e` | Dependabot 8건: lock에서 anyio 4.14.2·urllib3 2.8.0·langsmith 0.8.18(0.8.x 유지)·langgraph-sdk 0.4.8·langgraph-checkpoint-sqlite 3.1.1, SDK 때문에 langgraph 1.2.14·langchain-core 1.6.10. `pyproject`의 sqlite 하한 `>=3.1.1`과 CHANGELOG `## Unreleased` |
| #119 | `f57fa00` | #117·#118 기록(문서만) |
| #120 | `b6b3a7b` | 0.6.1 준비: 버전 0.6.0 → 0.6.1, `uv.lock`, CHANGELOG 날짜. 항목에서 lock·테스트 문장을 빼고 설치 범위가 좁아진 점을 적었다 |
| #121 | `f79d096` | 0.6.1 릴리스 기록(문서만) |
| #130 | `93abfe3` | #123: 파일을 통째로 읽는 라이브러리 loader 다섯 개를 문서에 적었다(문서만) |
| #131 | `b0ffe4b` | #122: `px`를 쓸 수 없을 때 `phoenix diagnose`가 exit 1과 `FAIL <reason>`을 낸다 |
| #132 | `78b8bfa` | #124: Phoenix 숫자 시각은 `10**17` 이상만 나노초로 읽고, 그 아래는 `otlp.unreadable_timestamp` |
| #133 | `e1f0796` | #125: `ingest-otlp`·`ingest`의 `--redact-errors`, `LangGraphCheckpointAdapter`·`ingest_snapshot`의 `include_error_messages`. 아래 2026-09-15 절의 3번을 결정했다 |
| #134 | `35dfc75` | 0.7.0 준비: 버전 0.6.1 → 0.7.0, `uv.lock`, CHANGELOG 날짜. #125 항목의 `timeout` 결과를 방향별로 잰 대로 적었다 |
| #135 | `2ea927c` | 0.7.0 노트에 #124의 영향(step 순서, loop 부모, 수용 여부가 달라질 수 있음)과 잰 예 하나를 보탰다(문서만). 릴리스 커밋 |
| #137 | `f2ecf79` | 0.7.0 릴리스 기록(문서만) |
| #139 | `1c538cd` | #136: 단위를 모르는 Phoenix 시작 숫자로 loop 부모를 고른다(`_tracegraph_start_order`, `otlp.graph_parent_by_timing`으로 센다) |
| #141 | `c992382` | #138: `analyze` 경고와 memo disclosure, `model.HEURISTIC_EDGE_GAP_CODES` |
| #144 | `3038fe4` | #140: `explain`·`query --explain`·`inspect`의 휴리스틱 부모 경고와 fan-in 문구. 옵션 2는 #142, 문서 문구는 #143 |
| #145 | `0026cf1` | 0.8.0 준비: 버전 0.7.0 → 0.8.0, `uv.lock`, CHANGELOG 날짜. #136 항목에 0.7.0과 달라지는 경우(순환 거부, 실패 분류, step 번호)를 잰 대로 적었다 |
| #146 | `c4be406` | 0.8.0 노트의 #136 예시 세 개를 각각 독립된 export로 고쳤다(문서만). 릴리스 커밋 |

### 이번 세션의 결정(2026-10-19~20, PR #105~#114)

1. **#100:** 이슈의 선택지 셋 모두 증폭 경로를 다루지 않았다. report에서는 `9e999999`가 100만 자 합계가 됐고,
   OTLP ingest에서는 10바이트 `"1e99999999"`가 1억 자가 됐다. 그래서 소유자가 공유 상한을 골랐다. 상한은 지수가
   아니라 풀어 쓴 길이(64자)이고, `as_tuple()`로 포맷하지 않고 계산한다. load 시 거부는 하지 않는다.
2. **#101:** `_safe`만 고치면 `analyze`·`summarize`만 살아나고 `inspect`·`explain`·`query`는 stdout 쓰기에서 여전히
   exit 1이었다. 그래서 소유자가 해시 지점 전부 + 출력 스트림 설정을 골랐다. 이슈 본문은 "The same helper runs in
   `check`, the incident memo and `summarize`"라고 했지만, memo 경로에서 `_safe` 호출을 세어 보니 0회였다. memo가
   실패한 원인은 `compute_run_digest`였다(PR #107의 mutation 표).
3. **#103:** 승인된 옵션 1(type 이름만 포맷)은 metaclass `__name__` 회귀를 새로 만들었다. 구현 리뷰 1라운드가
   찾았고, 기준 코드는 그 경우에 새지 않았다. 그래서 메시지를 상수로 바꿨고, 이 이탈은 PR #105 본문에 적었다.
4. **#109~#111:** 리뷰와 측정 중에 범위 밖에서 찾은 결함이다. 등록할지 보고만 할지 물었을 때 소유자가 등록을 골랐다.
   각각 재현한 뒤 등록했고, 이어서 고쳤다.
   - #111은 옵션 1+2다. 정밀도 160은 측정한 최소값(10^6 step에서 132자리)이 아니라 여유분이다.
   - #110은 strict UTF-8을 유지한다. 그냥 `fsencode`를 쓰면 Latin-1 같은 파일시스템 인코딩에서 기존 이름이 바뀌고(계획
     리뷰 1라운드), 별도 접두어가 없으면 Shift-JIS에서 두 파일이 이름을 공유한다(2라운드).
   - #109는 옵션 1+3이다. CLI의 `str(exc)` 지점들은 tracegraph가 직접 낸 `ValueError`만 포맷하므로 범위 밖으로 두었다.
5. **CI:** #106(`a40cd0e`)의 첫 CI에서 두 run(push `39278866531`, pull_request `39278871657`)의 job 3개가 cancelled됐다.
   `lint` 2개는 10m0s·7m50s, `installed wheel (core)`는 13m33s가 지난 뒤였다. push run의 `lint`는 ruff와 mypy가
   성공한 뒤 `Post Install uv`가 끝나지 않은 채였다. wheel job은 step이 모두 15:33:25 UTC까지 success로 끝났는데도
   job은 cancelled였다. 실패한 step이 없으므로 코드 문제로 보지 않았다. 두 run에 `gh run rerun --failed`를 했고, 둘 다
   attempt 2에서 success였다. 나머지 PR은 이 세션의 `gh run watch`에서 첫 실행이 통과했다.

### 검증 증거

환경: macOS/arm64. PR 생성 시 수치는 각 PR 본문에 있다. rebase 뒤 수치는 이 세션의 suite-run 출력이며 PR 본문에는 없다.
첫 행의 `4931a33` suite-run만 이 문서를 위해 다시 돌렸다.

| 검증 | 결과 |
| --- | --- |
| 전체 테스트 `pytest` | PR 생성 시: #105 2600, #106 2602, #107 2607, #108 2633, #113 2653, #112 2651(12 skipped), #114 2666 passed. merge 직전 rebase 뒤(head SHA): #107 `fd83dc6` 2613, #108 `c342837` 2648, #112 `6a9aa54` 2656(12 skipped), #114 `a41f6b2` 2674(12 skipped), 모두 CLEAN. #106의 rebase 뒤에는 `tests/test_cli.py`·`tests/test_validation.py`(477 passed)만 돌렸다. `4931a33`에서 suite-run **2674 passed, 12 skipped, CLEAN**. 늘어난 skip 1개는 macOS에서 건너뛰는 #110의 Linux 전용 테스트다. CI(Linux)에서는 실행된다 |
| lint·타입 | PR마다 `uvx ruff@0.14.2 check src tests scripts examples`와 mypy 통과 |
| 골든 하네스 | #105~#108은 `519c9a8`, #112~#114는 `acb9015`와 비교해 커밋된 fixture 출력 265개 중 다른 파일 0개. 대조군 `0bbe9e6`→`43f5ccb`는 39개가 달라 하네스가 살아 있음을 확인했다. 출력 디렉터리는 절대 경로로 넘겨야 한다. 상대 경로를 주면 스크립트가 파일 1개만 쓰고 exit 1로 끝난다 |
| 회귀 테스트 판별력 | PR마다 확인한 방식이 다르다(각 PR 본문). #105: 기준 코드에서 `str` 케이스, type-name 방식에서 `type-name` 케이스가 실패. #106: 기준 코드에서 4개 실패. #107·#114: 지점을 하나씩 되돌리면 그 지점의 테스트만 실패, #114는 단순 helper로 바꾸면 10개 실패. #108: 어댑터·metrics 수정을 빼면 12개, metrics 검사만 빼면 5개 실패. #113: 기준 코드에서 정확 합계 4개 실패. #112: Linux 테스트가 Docker에서 기준 `graph_ref.py`로 실패 |
| CI | #107·#114는 check 17개, 나머지는 15개 모두 통과(#106은 재실행 뒤) |
| 리뷰 게이트 | 계획은 #100~#103 묶음과 #109~#111 묶음으로 각각 2라운드씩 받았다(둘 다 NEEDS-FIX → 반영 → 소유자 승인). 구현: #105 2라운드(NEEDS-FIX → SHIP), #106 1라운드(SHIP), #107 2라운드(NEEDS-FIX: 닫힌 스트림 → SHIP), #108 2라운드(SHIP, Minor 1건 반영 → SHIP), #112·#113 1라운드(SHIP), #114 2라운드(NEEDS-FIX → SHIP). merge 직전 rebase의 충돌은 이 세션의 rebase 출력 기준으로 CHANGELOG(#106·#107·#108·#112·#114. #105·#113은 먼저 머지해 rebase가 없었다)와 `tests/test_cli.py`(#107)뿐이었다. #112와 #114가 함께 고친 `graph_ref.py`는 자동으로 합쳐졌다. rebase 뒤에는 다시 리뷰하지 않았다 |

기록 위치: 결정 근거와 측정은 PR #105~#108·#112~#114와 이슈 #100~#103·#109~#111의 본문에 있다. 리뷰 원문은
저장소에 보존하지 않았다. 이 세션의 임시 디렉터리(`/private/tmp/claude-501/` 아래 세션 `6010de39-…`의
`scratchpad/devtrio*`)에 있으며, 임시 경로이므로 오래 남는다고 가정하지 않는다.

### 완료 기록과 남은 결정·후속 항목

1. **0.6.0 릴리스: 완료(2026-10-20).** 새 명령(`summarize`)과 새 JSON 계약이 있어 minor다. [릴리스
   런북](releasing.md)대로 했다.
   - TestPyPI 예행: [run 39348336333](https://github.com/memtomem/tracegraph/actions/runs/39348336333).
     production: [run 39349638025](https://github.com/memtomem/tracegraph/actions/runs/39349638025).
   - wheel `fb131cc9…7343`, sdist `4fc5a65f…6b84`. production build의 digest, TestPyPI 파일, PyPI 파일이
     바이트 단위로 같고(각 출처에서 직접 읽어 diff), 두 파일 모두 PyPI provenance가 HTTP 200이다.
   - PyPI에서 받은 wheel의 깨끗한 core·`[cypher]` 설치(Python 3.12.11)에서 `scripts/verify_wheel.py` 통과(cypher
     backend parity 포함). PyPI description은 `v0.6.0`의 `README.md`와 바이트 단위로 같다. 게시된 wheel로
     `summarize --out`을 돌려 `tracegraph.motif-summary` v1이 나오는 것을 확인했다.
   - 게시된 0.5.0의 `validate`가 0.6.0이 ingest한 Phoenix·LangGraph artifact(schema v7)를 받아들인다. 노트의
     "0.5.x reads what this release writes"는 이 측정에 근거한다.
   - [GitHub Release v0.6.0](https://github.com/memtomem/tracegraph/releases/tag/v0.6.0)은 prerelease로
     만들었다. 노트는 claims 리뷰 2라운드를 거쳤다(7건, 2건. 2라운드 2건은 모두 1라운드 수정에서 나왔다).
     1라운드는 CHANGELOG에 있지만 노트의 "Before you upgrade"에서 빠진 동작 변경 3개를 찾았다:
     `langgraph.rewritten_error_channel` 갭과 `check`의 방향성, writer의 NaN 거부, v1 `from_obj()`의
     `BaseException` 처리.
2. **lone surrogate와 `check`: 측정 완료(2026-10-20, 게시된 wheel로).** 0.6.0으로 ingest한 Phoenix artifact
   (capture 레코드 있음)의 TOOL 이름을 `"search\ud800"`으로 바꾼 쌍으로, 규칙 4개를 양방향으로 돌렸다.
   - 0.6.0: 규칙 4개 × 방향 2개, 8개 조합 모두 traceback 없이 판정이 나온다. alias는
     `"redacted:" + hashlib.sha256("search\ud800".encode("utf-8", "surrogatepass")).hexdigest()`와 같고,
     `check --json-out`과 `analyze`가 같은 값을
     낸다. `failures-not-increased`·`pattern-not-increased:tool-failure`가 FAIL인 것은 이름이 바뀌어 새 시그니처가
     생겼기 때문이다(surrogate 없는 대조군 base vs base는 PASS). `topology-unchanged`의 exit 3은 대조군에서도 같다.
   - 대조군 0.5.0: crash가 아니라 거부였다. surrogate가 current 쪽에 있으면 count 규칙 둘이 exit 2로 끝난다(`cannot
     check these inputs: 'utf-8' codec can't encode character '\ud800' ...`). baseline 쪽에 있으면 판정이 나온다.
     즉 #107은 `check`에서 유효한 입력의 exit 2 거부를 고쳤다. 같은 입력에서 0.5.0 `analyze`는 실제로
     `UnicodeEncodeError` traceback으로 끝난다(exit 1). 그러니 CHANGELOG #101의 "ends a command in a traceback"은
     `analyze`에는 맞고, `check`에는 정확하지 않다(고치지 않음).
3. **알려진 한계(문서화, 고치지 않음):** #90·#96. README와 CHANGELOG의 Known limitations에 있다.
4. **`summarize` 후속(등록 안 함):** 아래 2026-10-19 절 3번 그대로다.
5. **기존 보류 결정**(아래 2026-10-14 절의 5번, 2026-09-15 절의 3·4·5·7·8번)은 그대로다.
6. **0.6.1 릴리스: 완료(2026-10-20).** 소유자가 patch로 정했다. [릴리스 런북](releasing.md)대로 했다.
   - 준비 PR #120의 로컬 게이트: `pytest` 2674 passed / 12 skipped, `twine@7.0.0 check` 통과, sdist 40 members
     모두 허용 목록 안. 리뷰 1라운드가 PR #118에서 넘어온 lock·테스트 문장을 릴리스 항목에서 빼게 했고, "contract
     변경 없음"을 설치 호환성 변경으로 고치게 했다.
   - TestPyPI 예행: [run 39361634216](https://github.com/memtomem/tracegraph/actions/runs/39361634216).
     production: [run 39362073086](https://github.com/memtomem/tracegraph/actions/runs/39362073086).
   - wheel `c7d6a4d2…ae35`, sdist `e48727e5…9bb5`. 예행 build, TestPyPI 파일, production build, PyPI 파일이
     바이트 단위로 같고(각 출처에서 직접 읽어 diff), 두 파일 모두 PyPI provenance가 HTTP 200이다.
   - PyPI에서 받은 wheel의 깨끗한 core·`[cypher]` 설치(Python 3.12.11)에서 `scripts/verify_wheel.py` 통과(cypher
     backend parity 포함). PyPI description은 `v0.6.1`의 `README.md`와 바이트 단위로 같다.
   - 설치 범위는 `uv pip compile`(PyPI)로 쟀다. `0.6.0`과 `langgraph-checkpoint-sqlite==3.1.0`은 해석되고 `0.6.1`과는
     안 된다. `0.6.0`과 `==3.0.0`도 안 되므로 CHANGELOG는 `==3.1.0`만 예로 든다. `0.6.1`에서 sqlite `==3.1.2`와
     `langgraph-checkpoint==4.1.1`을 함께 고정하면 해석되지 않는다(3.1.2는 `langgraph-checkpoint>=4.3.0`).
   - [GitHub Release v0.6.1](https://github.com/memtomem/tracegraph/releases/tag/v0.6.1)은 prerelease로
     만들었다. 노트는 claims 리뷰 2라운드를 거쳤다(1건, 0건). 1라운드의 1건은 "3.1.1 이상으로 올리라"는 조언이
     위 3.1.2 조합에서 틀린다는 것이었다.
   - 게시 직후 `uvx --from agent-tracegraph==0.6.1`의 "no version"은 uv 캐시였다. simple index에는 이미 있었고
     `--refresh`로 바로 설치됐다.
7. **0.7.0 릴리스: 완료(2026-10-20).** #122가 종료 코드를 바꾸므로 minor다. [릴리스 런북](releasing.md)대로 했다.
   - 준비 PR #134의 로컬 게이트: `pytest` 2712 passed / 12 skipped, `twine@7.0.0 check` 통과, sdist 40 members
     모두 허용 목록 안. 게시된 0.6.1의 `validate`가 0.7.0이 쓴 artifact 5개(OTLP 기본·`--redact-errors`,
     LangGraph `--redact-errors`, Phoenix ISO·숫자 시각)를 모두 받아들인다(schema v7).
   - CHANGELOG claims 리뷰는 3라운드였다(major 1, 3, 0). 1라운드는 #124가 loop 부모 선택을 바꾸는 영향이 빠진
     것을 찾았다(PR #135). 2라운드의 3건은 모두 1라운드 수정이 쓴 전칭 규칙의 반례였다(순환 fallback 거부,
     독립 span 순서 변경, 자기 자신은 후보가 아님). 그래서 규칙을 빼고 "달라질 수 있다"와 잰 예 하나로 바꿨다.
     모든 반례는 게시된 0.6.1과 main을 나란히 돌려 재현했고, `diagnose`는 가짜 `px`로 쟀다.
   - TestPyPI 예행: [run 39403306518](https://github.com/memtomem/tracegraph/actions/runs/39403306518).
     production: [run 39404330691](https://github.com/memtomem/tracegraph/actions/runs/39404330691).
   - wheel `3a9fde8d…ade4`, sdist `0065090f…4cf0`. 예행 build, TestPyPI 파일, production build, PyPI 파일이
     바이트 단위로 같고(각 출처에서 직접 읽어 diff), 두 index 모두 두 파일의 provenance가 HTTP 200이다.
   - TestPyPI와 PyPI에서 받은 wheel의 깨끗한 core·`[cypher]` 설치(Python 3.12.11)에서 `scripts/verify_wheel.py`
     통과(cypher backend parity 포함). 두 index의 description 모두 `v0.7.0`의 `README.md`와 바이트 단위로 같다.
     게시된 wheel로 `ingest-otlp --redact-errors`를 돌려 실패 step의 `error_msg`가 null이고 `unknown_fields`가
     `["error_msg"]`인 것을 확인했다.
   - [GitHub Release v0.7.0](https://github.com/memtomem/tracegraph/releases/tag/v0.7.0)은 prerelease로
     만들었다. 노트는 claims 리뷰 2라운드를 거쳤다(1건, 0건). 1라운드의 1건은 요약이 CHANGELOG의 범위를 빠뜨린
     것이었다: 10^17 하한은 숫자뿐 아니라 숫자 문자열과 `int()`가 읽는 부호·공백·밑줄 문자열에도 적용된다.
     "0.6.1에서는 1970년 근처 시각"이 그 문자열에도 맞는지는 `git show v0.6.1:`의 `_nanos`로 확인했다.
8. **0.8.0 릴리스: 완료(2026-10-20).** Phoenix loop 부모 선택과 출력 문구가 바뀌므로 minor다.
   [릴리스 런북](releasing.md)대로 했다.
   - 준비 PR #145의 로컬 게이트: `pytest` 2769 passed / 12 skipped, `twine@7.0.0 check` 통과, sdist 40 members
     모두 허용 목록 안. 게시된 0.7.0의 `validate`가 0.8.0이 쓴 artifact 4개(OTLP 두 휴리스틱 코드 각각과 둘 다
     없는 것, 0.7.0이 거부하는 Phoenix 숫자 시각 예)를 모두 받아들인다(schema v7).
   - CHANGELOG claims 리뷰는 커밋 전 2라운드(major 1·minor 1, major 2·minor 2)와 머지 뒤 #136 집중 1라운드(major 1·minor 1)였다. 찾은 것:
     0.7.0이 받던 export의 순환 거부, 실패 분류 변화, step 번호 변화, 그리고 예시가 한 export처럼 읽히는 문제
     (PR #146). 커밋 전 2라운드의 4건 중 1건은 1라운드 수정이 쓴 전칭 규칙이었다. 모두 게시된 0.7.0과 main을 나란히
     돌려 재현했고, `diagnose`는 가짜 `px`로 쟀다.
   - TestPyPI 예행: [run 39435637600](https://github.com/memtomem/tracegraph/actions/runs/39435637600).
     첫 publish는 attestation 생성 중 GitHub OIDC 토큰 요청이 503으로 실패했다(업로드 전, 두 index 모두 404
     확인). 같은 run의 실패 job만 다시 돌려(attempt 2) 성공했다. 로그의 `repository_url: https://upload.pypi.org/legacy/`
     는 action의 옛 입력 이름의 기본값이고, 실제 입력 `repository-url`은 TestPyPI였다.
     production: [run 39436761467](https://github.com/memtomem/tracegraph/actions/runs/39436761467).
   - wheel `7e868a1e…877d`, sdist `7f369b84…3fdf`. 예행 build, TestPyPI 파일, production build, PyPI 파일이
     바이트 단위로 같고, 두 index 모두 두 파일의 provenance가 HTTP 200이다. wheel은 PR #145 시점 로컬 빌드와도
     같다(#146은 문서만 바꿨다).
   - TestPyPI와 PyPI에서 받은 wheel의 깨끗한 core·`[cypher]` 설치(Python 3.12.11)에서 `scripts/verify_wheel.py`
     통과(cypher backend parity 포함). 두 index의 description 모두 `v0.8.0`의 `README.md`와 바이트 단위로 같다.
     게시 직후 `uvx --refresh --from agent-tracegraph==0.8.0`은 "no version"이었다. simple index에 0.8.0이
     보인 뒤 다시 돌려 설치됐다.
   - [GitHub Release v0.8.0](https://github.com/memtomem/tracegraph/releases/tag/v0.8.0)은 prerelease로
     만들었다. 노트는 claims 리뷰 2라운드를 거쳤다(major 2·minor 2, minor 2). 1라운드: "모든 causal chain 뷰"는
     과장(경고 없는 `query`가 있다), "모든 시각이 한 단위"라는 가정이 빠짐, `check`가 그 edge를 휴리스틱으로
     보아 `topology-unchanged:shape`가 `INSUFFICIENT_EVIDENCE`(exit 3, 직접 잼), "in this chain" 문구 변경 누락.
     2라운드: `phoenix diagnose`도 경고를 붙인다, 0.6.1과의 step 순서 단서.

---

## 이전 전달 상태 — 2026-10-19, `ebf09a2` 기준 (Asia/Seoul)

- **다음 세션 시작점:** `tracegraph-mvp`의 최신 커밋. 제품 코드의 기준은 `ebf09a2`(PR #99 병합)다. 시작 전에
  `git switch tracegraph-mvp && git pull --ff-only`로 맞춘다.
- **PyPI 최신은 여전히 0.5.0이다.** `## Unreleased`에 #85·#79·#82·#93·#60과 #90·#96 문서가 쌓였고, 아직
  릴리스하지 않았다. 다음 릴리스에서 놓치기 쉬운 동작 변경은 다음과 같다. 전체 목록은 `CHANGELOG.md`의 `## Unreleased`다:
  - `artifact.dumps()`가 model로 검증한 복사본을 직렬화한다(PR #94). 생성 뒤의 변경 가운데 model이 거부하는
    것(잘못된 타입, `None`이 된 container)은 `ValueError`로 거부되고, 변환 가능한 값(`seq="0"`)은 reader가 읽는
    값으로 쓰인다. model이 받는 변경(dangling edge, stale trace status)은 structure를 검사하지 않으므로 그대로
    직렬화된다. 6000 step에서 0.15 s → 0.20 s.
  - `analyze()`·`check.evaluate()`·`build_incident_memo()`도 같은 복사본을 분석한다(PR #95). `analyze()`와 memo는
    구조가 맞는 non-canonical trace를 여전히 받고, `check.evaluate()`는 여전히 canonical 형식을 요구한다. 그 복사본은
    이제 Python-mode dump에서 만든다. JSON mode였을 때 `trace.run_id = nan`이 `null`로 바뀌어 `dumps()`와 writer가
    값을 지웠는데, 지금은 거부한다. `-W error`에서 변환 가능한 값이 거부되던 것도 없어졌다. 6000 step 기준
    비용: `analyze()` 0.25–0.27 s → 0.30–0.32 s, baseline 비교 0.57–0.58 → 0.69–0.70 s, `check.evaluate()`
    0.65–0.67 → 0.78–0.79 s, memo 0.016 → 0.044 s.
  - LangGraph: subgraph 주변에서 부모 그래프의 오류를 다시 기록하지 않는다(PR #91). 어떤 step이 error인지와
    disclosure가 바뀌므로, 해당 shape의 artifact digest가 바뀐다.
  - `query --limit`이 한 trace 안의 match를 모두 들고 있지 않는다(PR #92). 출력과 total은 그대로다.
  - 새 명령 `tracegraph summarize`(PR #99)와 새 JSON 계약 `tracegraph.motif-summary` schema v1.
- **열린 이슈 4개, 모두 이번 세션에 등록한 결함:** #100(`decimal.Overflow`), #101(`_safe`의 lone surrogate),
  #102(CLI 출력의 emoji 치환), #103(`_migrate_v1`의 `{exc}`). 소유자 결정을 기다리는 이슈는 없다.

### `361ad03` 이후 착지한 변경

| PR | merge | 내용 |
| --- | --- | --- |
| #89 | `8be2da8` | 0.5.0 릴리스 기록(문서만) |
| #91 | `aa769f6` | #85: subgraph의 `__start__`, persistent subgraph 재진입, subgraph 뒤의 부모 checkpoint가 이미 있던 오류를 다시 기록하지 않는다. fork copy는 오류를 기록하지 않는다. 남은 fork-of-input + resume 모양은 #90으로 등록 |
| #92 | `9d79a9e` | #79: `query --limit`이 trace 안에서도 cap 아래의 match만 남긴다(matcher를 generator로, `heapq.nsmallest`). total은 exact. 3.1M match 체인 `--limit 1`: 976 → 70 MiB(memory backend). LadybugDB Cypher는 결과를 엔진이 buffer해서 높게 남는다 |
| #94 | `2eaa403` | #82: `artifact.dumps()`가 model이 거부하는 입력에 `ValueError`만 낸다. model로 검증한 복사본을 직렬화하고 structure는 검사하지 않는다(`analyze()`가 non-canonical baseline을 digest하므로) |
| #95 | `a161122` | #93: `analyze()`·`check.evaluate()`·`build_incident_memo()`가 검증된 복사본을 분석해, model이 거부하는 입력에 `ValueError`만 낸다. model 검증을 통과한 입력의 `decimal.Overflow`는 #100이다. 복사본은 `model._validated_copy`로 옮겨 Python-mode dump + `warnings=False`로 만들고, dump와 validate 모두에서 다른 예외를 `ValueError`(type 이름만)로 바꾼다 |
| #97 | `f441388` | #90: 문서만. resume된 subgraph input의 fork copy가 오류를 다시 기록하는 것을 알려진 한계로 적었다 |
| #98 | `9354644` | #96: 문서만. 같은 한계의 `Send` payload 변형과 네 번째 시도가 실패한 이유 |
| #99 | `ebf09a2` | #60: `tracegraph summarize <preset> <artifacts...>`. preset match를 `motif-signature/v1`로 묶고 coverage를 항상 보인다. 인접 preset만 받는다 |

### 이번 세션의 결정(2026-10-19, PR #94~#99)

1. **#82:** 이슈의 옵션 1을 model 검사로만 좁혔다. `dumps()`에 `validate_normalized`까지 넣는 프로토타입은
   테스트 5개를 깨뜨렸다. 둘은 `analyze()`의 baseline digest 경로이고, 셋은 손상 fixture를 쓰는 reader 테스트다.
2. **#93:** 옵션 1에 memo를 더했다(소유자 승인). 실패 대부분이 structural gate 뒤의 분석 코드에서 나서 옵션 2로는 부족했다.
   공유 helper가 #94와 #95에 걸쳐 지적 5건을 모았고(실패하는 iterator, `__str__`, JSON-mode NaN, `-W error`,
   validate 단계 누출). 소유자가 대체안을 승인해(세션 기록) pydantic 호출 한 줄과 예외 정규화 지점 하나로 다시 썼다.
3. **#90과 #96: 고치지 않고 문서로 남겼다.** "이 fork가 input의 복사본인가"를 가리는 네 가지 방법이 모두
   공개 `Pregel` 그래프의 반례로 깨졌고, 매번 진짜 실패를 숨기는 방향이었다. content로 분류한 세 방법은
   `__start__` 값, `versions_seen`, `__start__` task id를 봤다. 네 번째는 원래 input과 verbatim으로 매칭하는 방법이었다.
   중복 기록이 실패를 숨기는 것보다 낫다는 판단이다. 더 좁은 경로(`schedule_graph`로 `StateGraph`를 받은 경우에만
   켜기)는 측정하지 않았다. #98 본문에 있다.
4. **#60:** 이슈가 "Later / validate demand first"를 권했지만 소유자가 지금 만들기로 했다. v1은 인접 preset만
   받는다(gap 경로의 edge 증거가 기록되지 않음). signature에 safe-v1 이름을 넣는다(경로 모양 이름도 `analyze`처럼
   통과). 리뷰에서 정한 규칙: `check`의 규칙으로 확정된 match만 묶는다. 모르는 필드는 `null`과 별도 `unknown`
   목록으로 적는다. coverage는 `check._could_be_hidden`을 재사용한다. `heuristic_edges`는 gap code에서 직접 분류한
   4-state disclosure다(`check._gap_hides`는 may-hide 규칙이라 맞지 않았다).
5. **#54:** 2026-10-18에 PR #87 본문의 "whether to close #54"가 closing keyword로 읽혀 의도치 않게 닫혔다.
   범위는 #80과 #92로 다 했으므로 닫힌 채로 두고, 경위를 코멘트로 남겼다.

### 검증 증거

환경: macOS/arm64. PR별 수치는 각 PR 본문의 그 PR head 결과다. 첫 행의 `ebf09a2` suite-run 결과만 이 문서를 위해 다시 돌렸다.

| 검증 | 결과 |
| --- | --- |
| 전체 테스트 `pytest` | PR별 1578(#91) → 2451(#92) → 2472(#94) → 2572(#95) → 2596(#99 생성 시) passed, 11 skipped. `ebf09a2`에서 suite-run **2598 passed, 11 skipped, CLEAN** |
| lint·타입 | 코드 PR마다 `uvx ruff@0.14.2 check src tests scripts examples`와 mypy를 CI 방식으로 돌려 통과 |
| 골든 하네스 | #91·#92·#94·#95·#99에서 직전 merge와 비교해 커밋된 fixture 출력 265개 중 다른 파일 0개. #94·#95 본문은 두 실행이 서로 다른 소스를 import했는지도 따로 확인했다고 적고 있다 |
| 회귀 테스트 판별력 | 코드 PR마다 변경을 하나씩 되돌리는 mutation으로 새 테스트가 빨개짐을 확인(각 PR 본문) |
| CI | #91은 check 17개, 나머지는 15개 모두 통과 |
| 리뷰 게이트 | #91 계획 2·commit 3(마지막 NEEDS-FIX는 #90으로 등록). #92 계획 2·diff 2(SHIP). #94 계획 2·구현 2·PR 1(SHIP). #95 계획 2·구현 2(SHIP), PR 리뷰 없이 소유자 merge. #97 계획 3(매번 기준이 깨짐)·문서 1·PR 1(SHIP). #98 계획 1(네 번째 접근을 깨뜨림), 문서만. #99 계획 3(NEEDS-FIX → DISCUSS → NEEDS-FIX)·구현 2(둘 다 NEEDS-FIX)·PR 3(셋 다 NEEDS-FIX, 마지막은 Minor 문서 1건). 마지막 지적을 고친 `6bf5c1d`는 다시 리뷰하지 않아 SHIP 판정이 없다 |

기록 위치: 결정 근거와 측정은 PR #91·#92·#94·#95·#97·#98·#99와 이슈 #90·#93·#96의 본문, #54의 코멘트에 있다.
리뷰 원문은 저장소에 보존하지 않았다. 이 세션의 임시 디렉터리(`/private/tmp/claude-501/` 아래 세션 `9275dc9c-…`의
`scratchpad/i82`·`i93`·`i90`·`i96`·`i60/logs/`)와 저장소의 `.dev-trio/log/default/`(PR 범위 리뷰)에 나뉘어 있다.
임시 경로이므로 오래 남는다고 가정하지 않는다.

### 남은 결정과 후속 항목

1. **등록만 한 결함 4개**(각 이슈 본문에 재현과 선택지가 있다):
   - #100: 모델 검증을 통과한 `total_cost="1e1000000"`이 `analyze`를 `diagnose.py:436`의 `decimal.Overflow`로 죽인다.
   - #101: `diagnose._safe`가 lone surrogate 이름에서 `UnicodeEncodeError`를 낸다(`analyze` exit 1).
   - #102: `query`·`inspect`·`explain`·`analyze`가 `:ok:` 같은 이름을 emoji로 출력한다. `summarize`만 `emoji=False`다.
   - #103: `artifact.from_obj()`의 v1 migration이 `{exc}`를 포맷하다 `ValueError`가 아닌 예외를 내보낼 수 있다.
2. **알려진 한계(문서화, 고치지 않음):** #90·#96. README와 CHANGELOG의 Known limitations에 있다.
3. **`summarize` 후속(등록 안 함):** gap preset 3개의 edge 증거를 구분하는 방법, `--backend ladybug`. 이슈의
   제품 검증 가설(time-to-prioritize 측정)은 하지 않았다.
4. **다음 릴리스:** `## Unreleased`가 쌓여 있다. 릴리스할지와 버전(새 명령과 새 JSON 계약이 있으므로 minor)은
   소유자가 정한다. 절차는 [릴리스 런북](releasing.md)이다.
5. **기존 보류 결정**(아래 2026-10-14 절의 5번, 2026-09-15 절의 3·4·5·7·8번)은 그대로다.

---

## 이전 전달 상태 — 2026-10-18, `361ad03` 기준 (Asia/Seoul)

- **다음 세션 시작점:** `tracegraph-mvp`의 최신 커밋. 제품 코드의 기준은 `361ad03`(PR #86 병합)이고,
  그 위의 `c4d3b7d`(PR #88)는 버전·`uv.lock`·CHANGELOG·이 문서만 바꿨고 제품 소스는 그대로다. 시작 전에
  `git switch tracegraph-mvp && git pull --ff-only`로 맞춘다.
- **0.5.0 공개 완료(2026-10-18).** `agent-tracegraph` 0.5.0이 PyPI 최신이다. `test-v0.5.0`과 `v0.5.0`이
  모두 `c4d3b7d`를 가리킨다. 0.4.0은 artifact v1~v5만 읽으므로 v7을 쓰는 이 릴리스는 minor다. 범위는
  `CHANGELOG.md`의 `0.5.0 - 2026-10-18`, 업그레이드 주의는
  [GitHub Release v0.5.0](https://github.com/memtomem/tracegraph/releases/tag/v0.5.0)의 "Before you upgrade"에 있다.
  릴리스 검증은 아래 "남은 결정과 후속 항목" 5번에 적었다. 그다음 릴리스에 들어갈 변경은 아직 없다.
- **0.5.0에서 놓치기 쉬운 동작 변경**(아래 `b18fd1a` 기준 절의 것에 더해). 전체 목록은
  `CHANGELOG.md` `0.5.0 - 2026-10-18`의 해당 항목이다:
  - library writer `artifact.save()`/`save_atomic()`가 reader가 거부할 trace를 쓰지 않고 `ValueError`
    (pydantic `ValidationError` 포함)를 낸다(PR #83). 잘못된 타입의 `seq`는 이전엔 raw `TypeError`였고,
    provenance 위반도 writer에서는 `check_provenance` 문구 대신 `ValidationError`로 나온다.
  - 새 capture gap 코드 4개(schema는 v7 그대로). 이런 입력에서는 artifact와 그 보고서 digest가 바뀐다.
    `check`에 주는 영향은 코드마다 다르다:
    - `otlp.unresolved_span_link`·`otlp.unscoped_span_link`(PR #84): `_MAY_OMIT_STEPS`. count rule은
      gap 쪽으로 one-sided가 되고, topology는 어느 쪽에 gap이 있어도 INSUFFICIENT_EVIDENCE다.
    - `otlp.foreign_trace_link`(PR #84): 판정에 영향 없음.
    - `langgraph.rewritten_error_channel`(PR #86): count rule만 one-sided, success 의존 pattern은
      INSUFFICIENT_EVIDENCE, topology는 영향 없음.
  - `query`에서 interrupt와 `MemoryError`는 읽던 artifact에서 바로 드러나고, `--limit` 밖 match는
    label을 만들지 않아 거기서 나던 label 오류도 더는 나지 않는다(PR #80).
  - `--strict`(PR #81)는 opt-in이라 기본 동작은 그대로다. 켜면 건너뛴 파일이 있을 때 exit 2이고 export는 아무것도 쓰지 않는다.
- **열린 이슈 5개:** 소유자 결정 대기 #79·#82·#85, 일부 해결 #54(닫을지 결정 필요), 기능 제안 #60.

### `b18fd1a` 이후 착지한 변경

| PR | merge | 내용 |
| --- | --- | --- |
| #77 | `06daf97` | `b18fd1a` 기준 절의 handoff 문서(문서만) |
| #78 | `66d66c9` | #52: `repeated-agent-failure`의 unbounded two-step 경로가 이름이 맞을 수 없는 endpoint를 순회 없이 건너뛰고, 역방향 탐색을 seq window로 제한. star 모양의 longest-path DP도 부모 edge 완화로 바꿨다. n=4000 distinct 이름 체인 5.821 s → 0.0024 s |
| #80 | `13a10b7` | #54의 corpus 절반: `query`가 artifact를 하나씩 읽고 출력할 match만 남긴다. 200개 artifact `--limit 1` 1370 MiB → 70 MiB. 출력과 exit는 옛 CLI와 154개 호출에서 같다. trace 안의 절반은 #79로 분리 |
| #81 | `f4f44a3` | #50: `query`·`export-review-candidates`에 opt-in `--strict`. 디렉터리에서 건너뛴 파일이 하나라도 있으면 exit 2, export는 아무것도 쓰지 않는다. 기본 동작은 그대로 |
| #83 | `737e889` | #67: 두 writer가 model round-trip → `validate_normalized` → 검증된 복사본 직렬화 순으로 확인한 뒤에만 쓴다. `dumps()`만 남은 `TypeError`는 #82로 등록 |
| #84 | `d5e31e4` | #49: OTLP importer가 cause로 기록하지 못한 span link를 종류별 stderr 한 줄과 capture gap으로 공시. 앞의 두 코드는 `check`의 `_MAY_OMIT_STEPS`에 들어간다 |
| #86 | `361ad03` | #47: 오류 채널이 이미 set인 동안 node가 그 채널을 다시 쓰면 공시만 한다(`langgraph.rewritten_error_channel`). 실패 기록 규칙은 그대로. `check`는 count rule을 gap 쪽으로 one-sided로, success 의존 pattern을 INSUFFICIENT_EVIDENCE로 읽는다. subgraph `__start__`의 중복 기록은 #85로 등록 |
| #87 | `9bb37a5` | 이 절의 handoff 문서(문서만) |
| #88 | `c4d3b7d` | 0.5.0 준비: 버전 0.4.0 → 0.5.0, CHANGELOG 날짜, 리뷰 3라운드가 찾은 릴리스 노트 오류 4건 수정 |

### 이번 세션의 결정(2026-10-18, PR #78~#86)

1. **#50:** 이슈의 옵션 1, opt-in `--strict`. `validate`는 이미 모든 무효 파일을 보고하고 exit 1이므로
   flag를 받지 않는다. 우선순위는 명시한 손상 파일 → strict 거부 → "no valid artifacts" → 첫 중복
   trace_id → `query`가 들고 있던 matching 실패.
2. **#67:** 두 writer 모두 쓰기 전에 검사. 처음 고른 `validate_structure`는 commit 리뷰가 store는
   거부하지만 이 검사는 통과하는 canonical 위반 4개를 보여 줘서 `validate_normalized`로 넓혔다
   (6000 step에서 +0.061 s).
3. **#49:** 옵션 1, `Disclosures.add`로 ingest 시 공시. 새 header 필드는 없고 `links_preserved`도
   바꾸지 않는다. `traceId`가 없는 link는 그 span이 local일 수 있어 foreign과 다른 코드로 나눴다.
4. **#47: 공시만 한다.** 반복 실패를 기록하려던 규칙(이슈의 version-only, 그 뒤 value-change
   `226d406`)은 리뷰 다섯 라운드 연속으로 정상 node에 실패를 지어내는 모양이 하나씩 더 나왔다
   (subgraph 경계, caller input, fork copy, success 의존 pattern, reducer). 소유자가 범위를 공시만으로
   좁혔다(`16d7b90`). checkpoint는 어떤 node가 raise했는지 기록하지 않으므로 이 범위로 다시 열지 않는다.
5. **#54 분리:** corpus 절반은 PR #80으로 처리했고, trace 안의 match 열거 제한은 #79로 옮겼다.
   #54는 열어 둔 채다.

### 검증 증거

환경: macOS/arm64. 수치는 각 PR 본문에 적은 그 PR head의 결과이고, 이 문서를 위해 다시 돌리지 않았다.

| 검증 | 결과 |
| --- | --- |
| 전체 테스트 `pytest` | PR별 1418(#78) → 1445(#80) → 1457(#81) → 1485(#83) → 1508(#84) → **1541**(#86) passed, 11 skipped. #86은 LangGraph 1.2.15 / checkpoint 4.3.0에서도 `-m "not perf"` 1533 passed |
| 성능 guard | #78이 `-m perf` doubling guard 4개를 더했다(옛 matcher에서 모두 실패) |
| lint·타입 | 모든 PR에서 ruff와 mypy를 CI 방식으로 돌려 통과 |
| 골든 하네스 | 모든 PR에서 직전 merge와 비교해 커밋된 fixture 출력 265개 중 다른 파일 0개. 대조군 `0bbe9e6`→`43f5ccb`는 39개가 달랐다(#78에서 확인). 절차는 아래 `b18fd1a` 기준 절에 있다 |
| 회귀 테스트 판별력 | PR마다 mutation을 넣어 새 테스트가 빨개짐을 확인(각 PR 본문의 Mutations 목록) |
| CI | #78·#80·#81·#83·#84는 check 15개, #86은 17개 모두 통과. merge 커밋 `361ad03`의 push `tests` 실행도 통과 |
| 리뷰 게이트 | #78 3라운드, #80 5라운드(계획 2, diff 2, commit 1), #81 2라운드, #83 4라운드, #84 4라운드(계획 2, diff·commit 각 1), #86 8라운드(계획 2, diff 2, commit 1, 최종 1, PR 범위 2). 마지막 라운드는 #81·#83·#84·#86이 SHIP이다. #78은 commit 라운드가 문서 문구 2건으로 NEEDS-FIX였고 `6ca360f`에서 고쳤으며, #80은 commit 라운드가 지적한 메모리 문구 2건을 `41bc87a`에서 고쳤다(판정은 본문에 없다). |

기록 위치: 결정 근거와 측정은 PR #78·#80·#81·#83·#84·#86의 본문과 이슈 #79·#82·#85의 본문에 있다.
이 PR들의 리뷰 원문은 저장소에 보존하지 않았다. 저장소의 `.dev-trio/log/default/`가 아니라 그 작업 세션의 임시
디렉터리(`/private/tmp/claude-501/` 아래 세션 `13efa5c6-…`의 `scratchpad/devtrio-log/default/`)에 있고, 임시 경로이므로
오래 남는다고 가정하지 않는다.

### 남은 결정과 후속 항목

1. **소유자 결정 대기:**
   - #79(trace 안의 match 열거 제한): `--limit`을 exact로 유지하며 materialize하지 않고 세기,
     total을 계산하지 않는 명시적 bounded 모드 추가, 또는 한계를 문서로만 두기. 선택지는 이슈 본문에 있다.
   - #82(`artifact.dumps()`의 `TypeError`): writer와 같은 round-trip을 `dumps()`에도 넣기, 또는
     `TypeError`만 `ValueError`로 바꿔 던지기, 또는 `dumps()`를 입력을 신뢰하는 serializer로 문서화하기
     (#67의 CHANGELOG 항목은 지금 `dumps()`를 model·structure 검사 없는 serializer로 적고 있다).
   - #85(subgraph `__start__`에서 전파된 오류를 다시 기록): #47 이전부터 있던 결함이다.
2. **#54 닫기:** corpus 절반은 PR #80으로 끝났고 남은 절반은 #79에 있다. 닫을지는 소유자가 정한다.
3. **기능 제안:** #60(명시한 trace 묶음의 반복 인과 패턴 요약). 이슈가 #54의 bounded query와 함께
   설계하라고 하므로 #79 결정 뒤가 맞다.
4. **기존 보류 결정**(아래 2026-10-14 절의 5번, 2026-09-15 절의 3·4·5·7·8번)은 그대로다.
5. **0.5.0 릴리스: 완료(2026-10-18).** [릴리스 런북](releasing.md)대로 했다.
   - 준비 PR #88의 로컬 게이트: `pytest` 1541 passed, `twine@7.0.0 check` 통과, sdist 38 members 모두 허용
     목록 안. 리뷰 3라운드가 PR마다 쌓인 CHANGELOG 문장 중 릴리스 전체로는 틀린 것 4개를 찾았다(#63의
     "still unbounded", `check`의 provenance 설명, 노트북의 "every core command", `inspect`의 "unchanged").
   - TestPyPI 예행: [run 39132870808](https://github.com/memtomem/tracegraph/actions/runs/39132870808).
     production: [run 39136213678](https://github.com/memtomem/tracegraph/actions/runs/39136213678).
   - wheel `c69a3080…f092`, sdist `56cbef8d…0371`. 예행 build, TestPyPI 파일, production build,
     PyPI 파일이 바이트 단위로 같고, 두 파일 모두 `release.yml`·`pypi` environment의 publish
     attestation이 있다.
   - TestPyPI와 PyPI에서 받은 wheel의 깨끗한 core·`[cypher]` 설치(Python 3.12.11)에서
     `scripts/verify_wheel.py` 통과(cypher backend parity 포함). PyPI description은 `v0.5.0`의
     `README.md`와 바이트 단위로 같고 페이지는 HTTP 200, `uvx --from agent-tracegraph==0.5.0`은 바로 설치됐다.
   - [GitHub Release v0.5.0](https://github.com/memtomem/tracegraph/releases/tag/v0.5.0)은 prerelease로
     만들었다. 노트는 claims 리뷰 2라운드를 거쳤다(12건, 7건. 2라운드 7건 중 3건은 1라운드 수정에서 나왔다).

---

## 이전 전달 상태 — 2026-10-18, `b18fd1a` 기준 (Asia/Seoul)

- **다음 세션 시작점:** `tracegraph-mvp` @ `06daf97`(이 절을 올린 docs PR #77의 병합). 제품 코드의
  기준은 `b18fd1a`(PR #76 병합)이고, 이 문서는 그 위에 문서만 더한다. 시작 전에
  `git switch tracegraph-mvp && git pull --ff-only`로 맞춘다. PyPI 최신은
  여전히 0.4.0이다. 0.4.0 이후 `tracegraph-mvp`에 들어간 변경(PR #41, PR #44, 그리고 아래 표)은 `CHANGELOG.md`의 Unreleased에
  있고, artifact가 v6·v7로 올라가며 새 보고서 계약 `tracegraph.check` v1이 생겼으므로 다음 릴리스는
  0.5.0이다(릴리스는 아직 소유자 지시 대기).
- **0.5.0 노트에 꼭 들어갈 동작 변경:** 아래 PR #70·#71로 artifact 입력에 다른 trace를 고르는
  `analyze --trace`/`--baseline-trace`와 `ingest-phoenix --trace`가 exit 0에서 exit 2가 됐다.
  PR #76으로 `phoenix doctor`/`diagnose`의 `px` stdout에도 `TRACEGRAPH_MAX_ARTIFACT_BYTES`가 적용된다.
- **열린 이슈 7개:** 소유자 결정 대기 #47·#49·#50·#67, 성능 #52·#54, 기능 제안 #60.

### 2026-10-14 이후 착지한 변경

| PR | merge | 내용 |
| --- | --- | --- |
| #48, #51 | `f6e90c4`, `b6b4480` | 한국어 getting-started 노트북 `examples/getting_started_ko.ipynb`와 리뷰 후속 |
| — | `609882f` | 구현·제품 사용성 리뷰 기록 `docs/reviews/2026-10-16-*.md`(이슈 #52~#60의 출처) |
| — | `1ee2cf3` | 이슈 #58: `analyze`·`phoenix diagnose` 뒤의 조사 안내(정확한 step id, `explain` 명령 또는 저장 템플릿). PR 없이 직접 커밋돼 이슈는 2026-10-18에 조건별 확인 댓글과 함께 닫았다 |
| #61, #62 | `81e2bfb`, `706b73d` | stdin·`/dev/fd`·`/proc/<pid>/fd` 같은 descriptor alias 입력은 재생 템플릿으로 안내. 디렉터리 descriptor로 가는 symlink는 남은 한계(결정 기록) |
| #63 | `0bbe9e6` | OTLP export를 `analyze`로 바로 진단, stdin도 `TRACEGRAPH_MAX_ARTIFACT_BYTES`로 제한(#53의 stdin 절반) |
| #65 | `43f5ccb` | capture provenance(`trace.capture.gaps`, step `unknown_fields`), artifact `schema_version` 7 |
| #66, #68 | `45a25e9`, `a86dde9` | `tracegraph check`(PASS 0 / FAIL 1 / INSUFFICIENT_EVIDENCE 3 / 사용 오류 2)와 step을 빠뜨릴 수 있는 capture gap의 일관 처리 |
| #70 | `3173c95` | #64: artifact 입력의 selector는 그 artifact의 trace id와 같아야 함(`analyze`, `check` 공용 loader) |
| #71 | `591fa81` | #69: 같은 규칙을 Phoenix artifact를 받은 `ingest-phoenix`에 적용(`_require_selected_trace`) |
| #72 | `cebe39a` | #56: 실행할 수 없는 `px`(권한·디렉터리·형식 오류)가 traceback 대신 `doctor`는 `FAIL`/exit 1, `diagnose`는 사용 오류/exit 2. 고정 문구에 OS 오류 부분만 `os.strerror(errno)`로 넣고, 실행 거부(`EACCES`/`ENOEXEC`)면 실행 파일 확인 안내를 덧붙인다 |
| #74 | `0e3f3a8` | #73: `killed_run` fixture가 sleep 대신 x의 write가 SQLite에 기록될 때까지 기다림(테스트만) |
| #75 | `3639633` | #55: `SECURITY.md`에 `ingest --graph` 신뢰 경계와 입력 세 종류 표, stdin 크기 제한 정정(문서만) |
| #76 | `b18fd1a` | #53: `px` stdout을 이름 없는 임시 파일로 받아 크기 polling, stderr 버림, UTF-8 아님 보고, 위치 읽기 |

### 이번 세션의 결정(2026-10-18)

1. **#64·#69 selector 규칙:** 옵션 1(일치하지 않으면 exit 2)을 골랐다. artifact에 selector를 아예
   거부하는 옵션 2는 `check`가 이미 받아들이던 일치 selector와 어긋나서 버렸다.
2. **#46 not planned:** `__pregel_tasks`가 Topic 채널 값이 된 것은 LangGraph `4e8fbe4525`
   (2025-05-25)부터이고, `Topic.checkpoint()`는 그보다 앞선 `f2ec99b9a8`(2024-08-27)부터 list를 쓴다.
   tuple 형태를 쓴 공식 버전이 없어서 닫았다. 옛 형태는 이슈가 말한 `(flag, packets)`가 아니라
   `(seen, values)`다. 아래 2026-10-14 절의 15번이 이 건이다.
3. **#53 `px` 출력:** stdout은 기존 `TRACEGRAPH_MAX_ARTIFACT_BYTES`(기본 256 MiB, `0`은 해제),
   stderr는 DEVNULL. 처음 계획한 pipe + reader 스레드 설계는 계획 리뷰 2라운드의 Major 4건이 모두
   reader에 몰려 버리고, 임시 파일 + 한 스레드 polling으로 바꿨다. 그 뒤 리뷰가 `px`의 자손 프로세스
   문제를 거듭 지적했고, 프로세스 그룹 kill은 이미 회수한 리더의 pgid가 재사용되면 무관한 그룹을
   죽일 수 있어 버렸다(macOS Python에는 회수 없이 종료를 확인할 `os.waitid`가 없다). **자손 격리는
   범위 밖**으로 정했다. `px`는 사용자가 설치한 신뢰 실행 파일이고(`--graph` 모듈과 같은 경계), #53
   이전의 `subprocess.run`도 자손을 가두지 않았다. 대신 캡처는 종료를 관측한 시점의 크기까지
   `os.pread`로 읽어(POSIX) 자손의 늦은 write가 덮어쓰지 못하게 했다. 이 범위로 다시 열지 않는다.
4. **#58 completed, #73 신규 등록 후 해결.** #73의 원인은 측정으로 확인했다(sleep 0이면 10/10 실패,
   CI의 `[]`와 같은 모양).

### 검증 증거

환경: macOS/arm64, Python 3.12.11, `b18fd1a`.

| 검증 | 결과 |
| --- | --- |
| 전체 테스트 `pytest -q -m "not perf"` | **1366 passed**, 11 skipped |
| 성능 guard `pytest -m perf` | **4 passed** |
| lint `uvx ruff@0.14.2 check src tests scripts examples` | 통과 |
| 타입 `mypy`(CI와 같은 `--extra cypher --group typing` 환경) | 0 errors |
| 골든 하네스 | 코드를 바꾼 PR #70·#71·#72·#76 모두 직전 merge와 비교해 커밋된 fixture 출력 265개 중 다른 파일 0개. **세션 중 PR 본문에 적은 비교는 무효였다**: 스크립트에 `<checkout>/src`를 넘겨 두 실행 모두 현재 checkout을 import한 자기 비교였다. 위 수치는 2026-10-18에 저장소 루트를 넘겨 다시 잰 것이고, 대조군 #65(`0bbe9e6`→`43f5ccb`, artifact v7)는 같은 방법으로 39개 파일이 달라 하네스가 변화를 잡는 것을 확인했다(잘못된 형태로는 0개). #74(테스트만)·#75(문서만)는 돌리지 않았다 |
| 회귀 테스트 판별력 | 테스트를 더한 PR마다 새 테스트가 수정 전 소스에서 실패함을 확인(seam이 옮겨져서만 실패하는 것은 PR 본문에 따로 적었다) |
| CI | PR #70·#71·#72·#74·#75·#76 모두 check 15개 통과(required 8개 포함), `b18fd1a`의 `tests` 통과 |
| 리뷰 게이트 | PR당 4~8라운드(계획, 구현, PR 범위). #75는 계획 없이 문서 리뷰 3라운드 + PR 범위 1라운드, #76은 설계 교체와 범위 결정을 거쳐 8라운드. 모든 지적을 반영하거나 결정으로 범위를 정했다 |

골든 비교 절차. 저장소 밖 스크립트 `~/.claude/plans/tracegraph-golden/golden.sh <checkout-root> <out-dir>`를
쓴다. **첫 인자는 checkout 루트이고 `src`가 아니다.** 스크립트가 `PYTHONPATH="$1/src"`를 만들기 때문에,
`.../src`를 넘기면 없는 경로가 되어 editable 설치된 현재 checkout을 import한다. 스크립트는 한쪽 출력만
만들고, out-dir을 지운 뒤 다시 쓴다. fixture와 Python은 현재 checkout의 것을 쓴다. 비교 결과가 모두 같으면
대조군 쌍부터 돌려 하네스를 의심한다:

```bash
git worktree add /tmp/tg-base <base-sha>
PYTHONPATH=/tmp/tg-base/src .venv/bin/python -c 'import tracegraph; print(tracegraph.__file__)'  # /tmp/tg-base 아래여야 한다
~/.claude/plans/tracegraph-golden/golden.sh /tmp/tg-base /tmp/g-base
~/.claude/plans/tracegraph-golden/golden.sh "$PWD" /tmp/g-new
diff -r /tmp/g-base /tmp/g-new && echo identical
git worktree remove --force /tmp/tg-base
# 대조군: 0bbe9e6 → 43f5ccb(artifact v7)는 39개 파일이 달라야 한다
```

기록 위치: 결정 근거는 PR #70·#71·#72·#74·#75·#76의 본문과 이슈 닫는 댓글(#46, #58)에 있다. 이번 세션의 계획·범위
결정·재현 스크립트는 저장소 밖 `~/.claude/plans/tracegraph-2026-10-18/`(`scope53.md`가 #53의
자손 범위 결정, `probes/`에 재현 스크립트)에 있다. 리뷰 원문은 커밋하지 않은 로컬
`.dev-trio/log/default/`(PR 범위 리뷰)에 있고, 세션 중의 계획·구현 리뷰 로그는 세션 임시 디렉터리에
있었으므로 남지 않는다.

### 남은 결정과 후속 항목

1. **소유자 결정 대기:** #47(오류 채널이 남아 있는 동안의 반복 실패), #49(사라진 span link의 무공시),
   #50(`query <dir>`이 손상 artifact를 건너뛰어 CI gate가 통과하고, 2026-10-16 댓글대로
   `export-review-candidates`도 손상 입력을 건너뛴 채 빈 보고서를 exit 0으로 낸다), #67(library writer가 CLI가 거부할
   artifact를 쓸 수 있음). 선택지는 각 이슈 본문에 있다.
2. **성능:** #52(이름이 맞을 수 없는데도 반복 agent 매칭이 이차), #54(`query --limit` 전에 모든 match를
   만듦). 소유자 결정 없이 진행할 수 있다.
3. **기능 제안:** #60(명시한 trace 묶음의 반복 인과 패턴 요약).
4. **기존 보류 결정**(아래 2026-10-14 절의 5번, 2026-09-15 절의 3·4·5·7·8번)은 그대로다.
5. **0.5.0 릴리스:** [릴리스 런북](releasing.md)대로. `scripts/verify_wheel.py`에는 새 ingest가
   v7과 `capture`를 선언하는지 보는 smoke가 이미 있으니, 공개된 wheel로 그 smoke가 통과하는지
   확인할 것.

---

## 이전 전달 상태 — 2026-10-14 (Asia/Seoul)

- **다음 세션 시작점:** `tracegraph-mvp` @ `3a955a1`(PR #44 병합), 작업 트리 깨끗. PyPI 최신은
  0.4.0이다. 그 뒤 착지한 미릴리스 변경은 PR #41(11번), PR #43(13번, 테스트만), PR #44(14번,
  artifact v6)다. 다음 릴리스는 artifact 계약이 바뀌므로 0.4.1이 아니라 0.5.0이 맞다(소유자 결정
  대기). 열린 이슈는 없다.
- **상태:** [PR #28](https://github.com/memtomem/tracegraph/pull/28)로 착지했다(merge `23e94697`, 2026-10-13). 기준 커밋은 `e5d86c1`(PR #27 병합)이고, 그 위 커밋 19개다.
  브랜치 16개를 한 줄로 쌓아 최상단 `docs/unset-status-by-source` 하나로 PR을 열었고, merge
  commit으로 합쳐 아래 표의 커밋이 그대로 남아 있다.
- **릴리스:** `agent-tracegraph` 0.3.0을 PyPI에 공개했다(2026-10-13). 준비 커밋은
  [PR #29](https://github.com/memtomem/tracegraph/pull/29)(merge `008502d`)이고, `test-v0.3.0`과
  `v0.3.0`이 모두 이 커밋을 가리킨다. 아래 7번 항목에 검증 결과를 적었다.
- **0.3.1 릴리스:** [PR #31](https://github.com/memtomem/tracegraph/pull/31)(merge `be1930c`,
  후속 3번)과 [PR #32](https://github.com/memtomem/tracegraph/pull/32)(merge `f325e82`, 후속 4번)을
  0.3.1로 PyPI에 공개했다(2026-10-13). 준비 커밋은
  [PR #34](https://github.com/memtomem/tracegraph/pull/34)(merge `54ab5e1`, PR #33 포함)이고,
  `test-v0.3.1`과 `v0.3.1`이 모두 이 커밋을 가리킨다. 아래 8번 항목에 검증 결과를 적었다.
- **0.4.0 릴리스:** [PR #36](https://github.com/memtomem/tracegraph/pull/36)(merge `b248954`)이
  더한 `interrupt()`로 멈춘 LangGraph task 보고와 artifact `schema_version` 5를 0.4.0으로 PyPI에
  공개했다(2026-10-14). 0.3.1은 v5 artifact를 읽지 못하므로 minor다. 준비 커밋은
  [PR #39](https://github.com/memtomem/tracegraph/pull/39)(merge `3451374`)이고, `test-v0.4.0`과
  `v0.4.0`이 모두 이 커밋을 가리킨다. 범위는 아래 9번, 릴리스 검증은 10번 항목에 적었다.
- **계기:** 0.2.0 공개 이후 첫 전체 cold 리뷰. 탐색 결과를 재현으로 확인하고, 계획을 리뷰
  게이트 2라운드에 통과시킨 뒤 소유자 결정(0.3.0, D2 식별자 필터, D3 포함, 집계 범위·서버
  핀·Python matrix 보류)을 받아 구현했다.
- **공개 계약:** 커밋된 모든 fixture에서 canonical artifact, 분석 보고서, review 후보의 바이트는
  그대로다. 그 밖의 입력에서는 바뀔 수 있다. 예를 들어 자유 텍스트 annotation이 있는 Phoenix
  export를 다시 가져오면 artifact 바이트와 digest가 달라진다(D2). PR #28의 바뀐 출력과 호환성
  영향은 `CHANGELOG.md`의 `0.3.0 - 2026-10-13`에, 그 뒤 PR #31·#32의 것은 `0.3.1 - 2026-10-13`에
  있다.

### 브랜치와 범위

| 순서 | 브랜치 | head | 내용 |
| --- | --- | --- | --- |
| 1 | `fix/artifact-load-boundary` | `c839d70` | `schema_version` 정수 강제, envelope이 본문보다 낮은 버전을 선언하면 거부, v4 판정을 TREE_PARENT edge만으로, NaN/Infinity 거부, LadybugDB INT64 범위 밖 `seq`를 사용 오류로, InMemoryStore dangling edge 거부 |
| 2 | `docs/changelog-backfill` | `60b3e88` | 0.2.0 이후 누락된 계약 변경 3건(schema v4, Phoenix naive→UTC, `export-incident-memo`) 기록, README Status를 기능·한계 표로 |
| 3 | `fix/adapter-ingest-boundary` | `d9f1037` | 읽을 수 없는 timestamp는 "사용 불가 + stderr 공시", 잘못된 id·bool status 거부, bool 토큰 수 무시, raw OTLP의 evaluation 주입 차단, LangGraph 파생 id 충돌 거부와 task 이름 해석 실패 공시 |
| 4 | `fix/cli-render-escape` | `b5288ce` | `diff`·`validate`·출력 경로 escape, `diff --structure`의 빈 label 짝짓기 제거, 이름 없는 step 라벨을 kind로 통일, memo `links_preserved` 표기 통일 |
| 5 | `fix/diagnose-metric-deltas` | `5c545e8` | 토큰·비용 delta도 duration처럼 양쪽 전 step 커버리지일 때만 발행, 통화 혼재 공시 |
| 6 | `fix/untimed-spans-never-pick-a-parent` | `ee4f0d5` | 시작 시각이 없거나 읽을 수 없는 span은 반복 `graph.node.parent_id`의 "가장 가까운 앞선 실행" 선택에 참여하지 않음 |
| 7 | `refactor/consolidate-writers-and-dead-code` | `9f8938c` | atomic writer 4벌 통합(쓰기 실패 시 임시 파일이 남던 2곳 수정), 공유 상수, 도달 불가 코드 삭제 |
| 8 | `refactor/normalize-and-analysis-helpers` | `5683fcb` | `raw_layer`, `ProjectionRule`, `incoming_edges_by_step`, `ancestor_ids`, `pattern_findings` |
| 9 | `refactor/cli-phoenix-layer` | `1f98e73` | px 명령 인자, 로드 오류, Match 생성 중복 제거. Phoenix 계층 모듈 분리는 이득이 없어 하지 않음 |
| 10 | `chore/mypy-gate` | `376c26e` | mypy 오류 26건→0, CI lint job에 mypy gate(`typing` 그룹), px 인자 고정 테스트 보강 |
| 11 | `chore/ladybug-0.21` | `dee60e0` | `[cypher]` extra `ladybug>=0.18,<0.22`, lockfile 0.21.2 |
| 12 | `chore/phoenix-cli-1.18` | `301d014` | CI 핀 Phoenix CLI 1.18.8. 런타임 하한 1.0.4는 그대로 |
| 13 | `ci/upstream-drift` | `613e764` | 최신 langgraph·langgraph-checkpoint·ladybug·px로 주간 실행하는 별도 workflow |
| 14 | `fix/phoenix-annotation-body-free` | `72770a5` | Phoenix artifact에서 자유 텍스트 annotation name/label 제거(D2) |
| 15 | `docs/handoff-2026-10-13` | `23b3571` | 이 인계 기록. 코드 변경 없음 |
| 16 | `docs/unset-status-by-source` | `c89315a` | D3 (a): OTLP와 Phoenix의 UNSET 해석 차이를 README·`USAGE_KO.md`·adapter 주석에 기록, 이 문서의 D3 항목 갱신. 동작 변경 없음 |

### 검증 증거

환경: macOS/arm64, Python 3.12.11. 모두 최상단 코드 커밋(`72770a5`)에서 이 세션에 실행했다. 그 위의 15번 브랜치는 이 문서만 바꾼다.

| 검증 | 결과 |
| --- | --- |
| 전체 테스트 `pytest -q` | **709 passed** (기준 620) |
| 성능 guard `pytest -m perf` | **4 passed** |
| lint `uvx ruff@0.14.2 check src tests scripts examples` | 통과 |
| 타입 `uv sync --locked --extra cypher --group typing && uv run --no-sync mypy` | **0 errors** (기준 26). 오류를 일부러 넣으면 rc=1 확인 |
| `uv lock --check` | 최신 |
| 골든 하네스 | 모든 커밋 fixture의 artifact·보고서·memo·review 후보·CLI 출력 172개 파일을 `e5d86c1`과 비교. artifact·분석 보고서·후보는 **바이트 동일**. 바뀐 것은 브랜치 4의 의도된 출력뿐(CLI 11개, memo 14개) |
| LadybugDB 0.21.2 환경의 골든 | 0.18.1과 동일 |
| 최신 업스트림(langgraph 1.2.15, langgraph-checkpoint 4.3.0, langgraph-checkpoint-sqlite 3.1.2, ladybug 0.21.2), `drift.yml`과 같은 설치 절차 | **705 passed**, 4 deselected (perf 제외. 잠긴 환경과 같은 수) |
| Phoenix CLI 1.18.8 | CI의 read-contract 단계와 `scripts/verify_phoenix_cli_contract.py` 통과 |
| drift 탐지력 | task-id 재계산 상수 하나를 바꾸면 native-failure 테스트 10개 실패 |
| 회귀 테스트 판별력 | 새 테스트는 수정 전 소스에서 실패, 경계·인과 가드는 하나씩 제거해 해당 테스트가 실패함을 확인 |
| 리뷰 게이트 | 계획 2라운드, 브랜치마다 diff 1~3라운드. 모든 지적을 반영하거나 아래 후속 항목으로 보류. 브랜치 7·8·9는 SHIP |

골든 하네스는 저장소 밖 임시 스크립트로 돌렸고 커밋하지 않았다.

원격 증거(PR #28 head `c89315a`와 merge `23e94697`):

- PR·push CI 전체 job 통과: lint(mypy 포함), core, Cypher, perf, 설치 wheel core·Cypher,
  Phoenix CLI 1.18.8 계약. drift workflow의 최신 업스트림·최신 px job, CLA도 통과.
- [Phoenix + SyncMill E2E](https://github.com/memtomem/tracegraph/actions/runs/38359701650)
  attempt 3 통과(Phoenix CLI 1.18.8, server 18.0.0). attempt 1·2는 SyncMill checkout에서
  `could not read Username`으로 실패했다. 원인은 2026-07-14에 설정한 `SYNCMILL_REPO_TOKEN`의
  만료였고, 소유자가 갱신한 뒤 통과했다. 이 token은 만료 주기마다 갱신해야 한다.
- merge `23e94697`의 [tests](https://github.com/memtomem/tracegraph/actions/runs/38377765113) 7개 job 통과.

editable 설치를 공유하는 git worktree에서 테스트할 때는 `PYTHONPATH=src`가 필요하다.
그렇지 않으면 다른 checkout의 소스를 import한다.

### 남은 결정과 후속 항목

1. **D3 — OTLP UNSET 보존: 결정됨(2026-10-13), (a) 현행 유지와 차이 문서화.** 승인 후
   측정으로 전제가 뒤집혀 보존은 구현하지 않았다. OTel에서
   UNSET은 성공 span의 기본 상태이고 SyncMill도 그렇게 낸다. `unset`을 보존하면
   `gate-failure-after-success`(`{status=ok}`)가 계약 fixture `compete-gate-reject`에서 사라지고
   계약 테스트 1개가 실패하며 artifact 11개·보고서 13개가 바뀐다. 선택지: (a) 현행 유지와
   차이 문서화, (b) Phoenix도 UNSET→OK, (c) UNSET 보존 + 프리셋이 unset을 성공으로
   취급하고 버전 bump. 소유자가 (a)를 골랐고 브랜치 16이 차이를 문서화했다. SyncMill fixture
   10개를 UNSET 보존으로 다시 읽으면 trace status는 모두 같고, preset 결과가 달라지는 것은
   `compete-gate-reject`의 `gate-failure-after-success` 하나다. 서로 다른 경로로 읽은 실행을
   baseline으로 비교하면 `ok`→`unset` behavior change가 생기므로(`route-fallback` 대
   `route-success`에서 `syncmill.run` 1건 측정) 문서는 같은 경로끼리 비교하라고 적었다. 같은 실행을 Phoenix로 읽으면
   이 preset이 나오지 않는 것은 그대로이며, 이를 바꾸려면 (b)나 (c)를 다시 열어야 한다.
2. **반복 `graph.node.parent_id`의 시간 기반 선택.** 리뷰어가 두 번 "timing으로 인과를 정한다"고
   지적했다. 기존 설계 결정으로 유지했고, 시각 없는 span만 제외했다(브랜치 6). 2026-10-13
   소유자 결정: 실제 루프 trace로 측정하기 전까지 현행 유지. 지금까지 측정한 trace 중 이 분기를
   탄 것은 없다. 다른 producer나 설정까지 배제하는 근거는 아니다. 커밋된 OTLP fixture 11개의 `graph.node.parent_id` span 42개는 모두
   후보가 하나였고, SyncMill 계약은 `graph.node.id`를 trace 안에서 유일하게 정한다.
   저장소 밖 scratch 환경에서 `openinference-instrumentation-langchain` 0.1.79로 LangGraph
   1.2.15의 agent↔tool 루프와 `Send` fan-out 하나씩을 계측한 trace에는 `graph.node.*` 속성이 아예 없어, 모든 edge가
   `SPAN_PARENT_FALLBACK`이었다. 다시 열 조건은 node id를 반복해서 내보내는 producer의 실제
   trace다. 그때의 선택지는 구조 조상 확인, origin 강등, `parentSpanId`로 되돌림이다. origin
   강등은 새 origin 값을 만들면 artifact 스키마 버전이 필요하고, 기존 값을 재사용하면 그 값의
   의미와 projection 호환성을 먼저 확인해야 한다.
3. **부분 커버리지 합계와 거부된 텔레메트리 값: 해결(PR #31, merge `be1930c`).**
   - 부분 합계는 이미 공시되고 있었다. 토큰·비용 합계가 하나라도 있으면 보고서에 "coverage
     may be partial" 경고가 붙고, delta는 모든 step이 값을 보고할 때만 낸다. 바꾸지 않았다.
   - 버려지던 값은 실제 버그였다. importer가 읽을 수 없는 `llm.cost.total`을 버려서 보고서가
     나머지 비용만 더한 과소 합계를 경고 없이 냈다. 이제 고정 표식 `"unreadable"`을 저장해 합계를
     보류한다. 토큰 수, 개별 비용, 통화, Phoenix 점수는 그대로 unavailable이지만 stderr로
     공시한다. `intValue` 소수의 절삭(`1.5`→`1`)도 고쳤다.
   - 커밋된 fixture 전체의 artifact·보고서·메모·후보·CLI stdout은 `fe6aefb`와 바이트가 같다.
     Phoenix fixture의 `llm.cost.prompt = "SECRET COST TEXT"` 때문에 그 fixture를 읽는 명령의
     stderr에 공시 한 줄이 추가됐다(값은 출력하지 않는다).
4. **LangGraph checkpoint 형태 검증: 해결(PR #32, merge `f325e82`).**
   - fuzz(실제 이력에서 필드 하나씩 바꾼 64가지)로 약 30가지 traceback과 조용한 결과 변경
     (부모 버림→root, `step` `true`/`1.5`→1, 잘못된 쓰기 무시)을 측정했다.
   - 계획 리뷰 2라운드가 손으로 짠 형태 검사의 빈틈을 4건씩 더 찾아, 소유자 결정으로
     LangGraph가 선언한 `Checkpoint`/`CheckpointMetadata` 타입을 pydantic strict로 검증하는
     방식으로 바꿨다. 어댑터가 읽는 필드만 검사한다(`counters_since_delta_snapshot`은 선언은
     tuple이지만 saver가 list로 돌려주므로 제외). 디코딩 중 예외는 사용 오류로 바꾸고, 잘못된
     쓰기는 개수를 stderr로 공시한다.
   - langgraph-checkpoint 4.1.0(하한)과 4.3.0(최신)에서 동작을 확인했고, golden은 `be1930c`와
     차이 0건이다.
5. **보류된 계획 항목.** Phoenix 서버 핀 20.21.0(E2E 필요), Python 3.13/3.14 matrix(branch
   protection의 required check 이름 변경 필요), 토큰·비용 집계 범위 축소, adapter
   `from_file`의 크기 제한.
6. **기존 보류 결정**(아래 2026-09-15 절의 3·4·5·7·8번)은 그대로다.
7. **0.3.0 릴리스: 완료(2026-10-13).** [릴리스 런북](releasing.md)의 절차를 따랐고, 마지막의
   프로젝트 페이지 확인만 아래처럼 브라우저 없이 했다.
   - TestPyPI 예행: [run 38380512000](https://github.com/memtomem/tracegraph/actions/runs/38380512000).
     production: [run 38381060049](https://github.com/memtomem/tracegraph/actions/runs/38381060049).
   - wheel `03fecb59…6348`, sdist `0c56e110…2a56`. TestPyPI 파일, production build, PyPI 파일이
     바이트 단위로 같고, 두 파일 모두 `release.yml`·`pypi` environment의 publish attestation이 있다.
   - PyPI에서 받은 wheel의 깨끗한 core·`[cypher]` 설치에서 `scripts/verify_wheel.py` 통과.
   - [GitHub Release v0.3.0](https://github.com/memtomem/tracegraph/releases/tag/v0.3.0)은
     prerelease로 만들었다.
   - 프로젝트 페이지: PyPI JSON의 description이 `v0.3.0`의 `README.md`와 바이트 단위로 같고
     (`text/markdown`), project URL 4개와 페이지가 HTTP 200을 돌려준다. 렌더링 결과를 눈으로
     보는 확인은 하지 않았다.
8. **0.3.1 릴리스: 완료(2026-10-13).** 0.3.0과 같은 절차를 따랐다.
   - TestPyPI 예행: [run 38400016801](https://github.com/memtomem/tracegraph/actions/runs/38400016801).
     production: [run 38404287958](https://github.com/memtomem/tracegraph/actions/runs/38404287958).
   - wheel `d2c955ee…0e97`, sdist `7d23fa70…7fbf`. TestPyPI 파일, production build, PyPI 파일이
     바이트 단위로 같고, 두 파일 모두 `release.yml`·`pypi` environment의 publish attestation이 있다.
   - PyPI에서 받은 wheel의 깨끗한 core·`[cypher]` 설치에서 `scripts/verify_wheel.py` 통과.
     PyPI description은 `v0.3.1`의 `README.md`와 같고 페이지는 HTTP 200이다.
   - 업로드 직후 `uvx --from agent-tracegraph==0.3.1`이 "no version"으로 한 번 실패했다. JSON API에는
     이미 있었고 약 15초 뒤 재시도에서 설치됐다. simple index 반영 지연이다.
   - [GitHub Release v0.3.1](https://github.com/memtomem/tracegraph/releases/tag/v0.3.1)은
     prerelease로 만들었다.
9. **P1b — `interrupt()`로 멈춘 task 보고: 범위를 좁혀 착지(PR #36, merge `b248954`, 2026-10-14).**
   - thread의 가장 최근 root checkpoint에서 pending write가 정확히 `{__interrupt__}`인 task만
     `unset` step(`source=interrupt`)으로 보고한다. 이 step은 "기록된 이력 안에서 멈춘 채 resume도
     결과도 없다"는 뜻이며, 지금 LangGraph가 재개할 task라는 주장이 아니다. 다른 그래프로 다시
     실행한 thread가 checkpoint를 남기지 않고 끝나는 경우를 재현했다.
   - interrupt가 resume·오류와 함께 기록되고 결과가 없으면 checkpoint만으로는 판정할 수 없어
     ingest 때 공시만 한다. LangGraph 1.2.2에서는 resume 뒤 아무것도 쓰지 않은 task와 두 번째
     `interrupt()`에 걸린 task가 같은 write를 남긴다. 1.2.15는 앞의 경우에 `__no_writes__`를 남겨
     완료로 읽힌다.
   - 소유자 결정: 새 `StepSource.INTERRUPT`와 내용 기준 artifact v5(D-A), trace status 유지(D-B).
     다른 artifact의 바이트는 그대로이고, 0.3.1은 v5를 이름으로 거부한다.
   - 처음 계획은 그래프 없이 trigger 채널로 예약된 task를 추론했는데, 리뷰 2라운드가 같은
     단위에서 완료된 실행을 미완료로 읽는 경우를 계속 찾았다(직렬화된 barrier, 예약 채널 이름의
     user state key, 같은 thread의 그래프 교체, 반복 subgraph namespace). 시작하지 않은 task
     (recursion limit, kill, `interrupt_before`/`after`)는 컴파일된 그래프가 필요해
     [이슈 #37](https://github.com/memtomem/tracegraph/issues/37)로 남겼다. subgraph 안의 interrupt는
     root의 subgraph 노드로만 보고한다.
   - 검증: 테스트 928개(신규 35개, InMemorySaver·SqliteSaver), 의도적 회귀 6개 모두 검출, 커밋된
     fixture 출력 121개가 `b05d919`와 바이트 단위로 같다. 최신 LangGraph 1.2.15·checkpoint 4.3.0에서도
     전체 테스트가 통과한다. 리뷰 게이트는 좁힌 계획 2라운드, 구현 2라운드(SHIP, SHIP).
   - 원래 P1b 계획 파일(`2-tracegraph-transient-bonbon.md`)은 사라져 복구하지 못했다. 다시 세운
     계획과 재현 스크립트는 저장소 밖 `~/.claude/plans/p1b-pending-tasks.md`, `p1b-probes/`에 있다.
10. **0.4.0 릴리스: 완료(2026-10-14).** 0.3.1과 같은 절차를 따랐다.
   - TestPyPI 예행: [run 38478479784](https://github.com/memtomem/tracegraph/actions/runs/38478479784).
     production: [run 38479504984](https://github.com/memtomem/tracegraph/actions/runs/38479504984).
   - wheel `dad06577…c347`, sdist `c5bceb9b…dad8`. 예행 build, TestPyPI 파일, production build,
     PyPI 파일이 바이트 단위로 같고, 두 파일 모두 `release.yml`·`pypi` environment의 publish
     attestation이 있다.
   - TestPyPI와 PyPI에서 받은 wheel의 깨끗한 core·`[cypher]` 설치에서 `scripts/verify_wheel.py`
     통과(cypher backend parity 포함). PyPI description은 `v0.4.0`의 `README.md`와 같고 페이지는
     HTTP 200이다. TestPyPI wheel로 `interrupt()`에서 멈춘 SQLite thread를 ingest하면
     `schema_version` 5와 `source=interrupt` step이 나온다.
   - 업로드 직후 `uvx --from agent-tracegraph==0.4.0`이 한 번 "unsatisfiable"로 실패하고 15초 뒤
     재시도에서 설치됐다. 0.3.1 때와 같은 simple index 반영 지연이다.
   - [GitHub Release v0.4.0](https://github.com/memtomem/tracegraph/releases/tag/v0.4.0)은
     prerelease로 만들었다.
   - 관찰: `inspect` 트리는 `unset` step에 표식을 붙이지 않아 interrupt step이 노드 이름만으로
     보였다. 11번에서 해결했다.
11. **`inspect`의 interrupt 표시: 착지, 미릴리스(PR #41, merge `9d28b13`, 2026-10-14).**
   `source=interrupt` step을 노란색 `⏸ interrupted`로 표시하고, 하나 이상이면 요약 줄에
   `· N interrupted`를 붙인다. 다른 `unset` step(Phoenix `unset`, 취소된 task)은 그대로이고,
   interrupt step이 없는 trace의 출력은 바이트 단위로 같다(커밋된 fixture 출력 121개 확인).
   `CHANGELOG.md`의 Unreleased에 있으며 다음 릴리스(0.4.1)에 들어간다. 리뷰 2라운드(NEEDS-FIX:
   테스트의 터미널 폭 의존 → console 폭 고정, SHIP).
12. **`CLAAssistant`를 required check로: 완료(2026-10-14).** 소유자가 branch protection을 바꿔
   `tracegraph-mvp`의 required check가 8개가 됐다(`app_id` 15368, GitHub Actions). PR #41이 이 규칙
   아래 첫 병합이다. 운영 주의: 외부 기여자의 서명 댓글은 PR head에서 check를 다시 돌리지
   않으므로, 서명 뒤 Actions에서 `CLAAssistant`를 재실행해야 병합할 수 있다. `dependabot[bot]`은
   allowlist에 있다.
13. **좁은 터미널에서 실패하던 테스트: 해결(2026-10-14).** 실제 범위는 `test_cli.py` 13개가 아니라
   전체 suite였다. `COLUMNS=40`에서 85개(`test_checkpoint_shape_boundary.py` 60개 포함),
   `TERMINAL_WIDTH=40`에서 77개가 실패했다. pytest capture 아래에서는 실제 터미널이 보이지 않아
   폭은 80이고, 이 두 환경변수만 그것을 바꾼다(40열 pty에서 `COLUMNS` 없이 돌리면 수정 전에도
   전부 통과). 대부분은 typer가 에러마다 새로 만드는 콘솔이라 fixture로는 닿지 않으므로,
   `tests/conftest.py`가 import 시점에 `COLUMNS=80`을 고정하고 `TERMINAL_WIDTH`를 지운다(`TERM=dumb`과
   같은 방식). 네 조합(40, 200, `TERMINAL_WIDTH=40`, 둘 다)에서 937개 통과. 다른 폭이 필요한
   테스트는 PR #41의 `_inspect_at_width`처럼 `Console(width=...)`를 직접 만든다.
14. **이슈 #37 — 예약됐지만 기록이 없는 task 보고: 착지, 미릴리스(PR #44, merge `3a955a1`, 2026-10-14).**
   - `ingest --graph path/to/file.py:attr`(`langgraph.json` 형식) 또는 `pkg.module:attr`로 컴파일된
     그래프를 받아, LangGraph 공개 API `get_state`가 가장 최근 root checkpoint에서 예약하는 task 중
     write가 하나도 없는 것을 `unset` step(`source=scheduled`)으로 보고한다. `Send`는 packet마다 하나.
     끝남·실패·멈춤은 여전히 checkpoint의 write로 판정하므로 `task`·`interrupt` step과 겹치지 않는다.
   - **계약(소유자 결정):** 수용 기준을 "thread를 쓴 그래프 기준"으로 다시 정했다. head 하나를 보는
     consistency gate는 리뷰 2라운드에서 양방향으로 실패했다(과거 `versions_seen` 때문에 정상 그래프
     거부, trigger를 추가한 그래프 통과). 대신 그래프 구조 지문을 `trace.schedule_graph`에 남긴다
     (예약 task가 없어도). 새 `StepSource.SCHEDULED`, 내용 기준 artifact v6, trace status 유지.
     `--graph` 없이 만든 artifact와 출력은 바이트가 같다(커밋된 fixture 출력 252개 확인).
   - 비공개 `prepare_next_tasks`는 버렸다. migration·delta 채널 복원·null write를 다시 구현해야 했고,
     "사용자 코드 안 돌림"이라는 장점도 사실이 아니었다(managed value, 채널 `from_checkpoint`).
   - 신뢰 경계: 모듈 import(top-level 코드)와, 읽는 동안 그래프의 state callback(mapper·validator,
     reducer, custom channel, managed value, cache-key 함수)이 실행된다. 노드는 실행되지 않는다.
   - 공시만 하는 경우: head에 적용 안 된 `Command(goto)` 입력, 그래프에 없는 노드로 가는 `Send`.
   - 검증: 테스트 1033개(신규 96개, 1.2.2·1.2.15·`COLUMNS=40`), 의도적 회귀 8개 중 7개 검출(놓친
     1개는 명시적 head id가 같은 위험을 이중으로 막는 장치). 리뷰: 계획 2라운드, 구현 2라운드.
   - 재현 스크립트와 계획: `~/.claude/plans/p37-scheduled-tasks.md`, `~/.claude/plans/p37-probes/`
     (저장소 밖).
15. **범위 밖 기존 결함(미해결, 이슈 미등록).** 오류 task 경로의 `_undecodable_sends`
   (`adapters/langgraph_checkpoint.py`)가 tasks 채널을 평면 리스트로 읽는다. 옛 Topic 인코딩
   `(flag, packets)`에서는 packet 3개를 "2 Send packet(s) could not be decoded (langgraph is not
   installed)"로 잘못 공시한다. 오래된 checkpoint에만 해당한다. PR #44의 `_send_packets`처럼 그래프
   채널에 디코딩을 맡기면 되지만, 그 경로에는 그래프가 없으므로 별도 판단이 필요하다.

---

## 이전 전달 상태 — 2026-09-15 (Asia/Seoul)

아래 본문은 당시 기록이다. 이후 PR #27로 착지했다(`e5d86c1`). 현재 상태와 미해결 목록은 문서 상단을 따른다.


- **문서 작성 시점의 상태:** Phase 1은 기본 브랜치에 병합·푸시 완료. Phase 2.1(TREE_PARENT Origin 우선순위)은 로컬 구현·검증 완료이며, 아래 기록은 커밋 전 작업 트리를 기준으로 한다.
- Phase 2.1 전달 대상은 소스 3개·테스트 1개·문서 2개, 총 6개 파일이다. 이 기록 시점에는 미커밋·미푸시이고 PR·해당 변경의 원격 CI는 대기 상태다. 이후 착지 결과는 이 문서를 포함한 Git 이력과 PR의 최종 SHA로 확인한다.
- 기준 커밋: `8f6c3fa` (Merge feat/phoenix-utc-and-incident-memo), 브랜치 `feat/tree-parent-origin-preference`.
- 이번 범위:
  1. **Phoenix naive timestamp UTC 정규화** (`src/tracegraph/adapters/phoenix_export.py`):
     - timezone-naive datetime을 UTC로 명시 해석하여 `TZ` 환경(로컬 `Asia/Seoul` vs UTC CI)에 따른 `artifact_digest` 불일치를 원천 차단. 기존 `Z` 접미사 타임스탬프는 100% 바이트 불변.
  2. **memtomem LTM incident memo export** (`src/tracegraph/analysis/memo.py`, CLI `export-incident-memo`):
     - 엄격한 allowlist 적용: 원시 `run_id` 대신 결정론적 해시 별칭 `run_digest`(`sha256:...[:16]`), 원시 step/UUID 대신 시퀀스 기반 별칭(`step_<N>_<kind>`), `error_msg`/평가 레이블/페이로드 원천 배제(비밀·토큰 누출 방지).
     - 아티팩트 다이제스트 정규식 검증(`^sha256:[0-9a-f]{64}$`)으로 YAML 주입 방지 및 등록된 프리셋 패턴 한정 출력.
     - 진실한 인과 표현: containment(`span_parent_fallback`) 및 미확인(`legacy_unknown`/None) 에지는 인과 전파 증거가 아니므로 `caused by`가 아닌 `preceded by (containment only)` 등으로 한정 공시.
     - 선형 스케일링: 오류 단계별 선조 중복 순회를 배제하고 단일 `### Causal Ancestry Graph`에 $O(V+E)$로 출력. `analyze()`의 2차 다중 primary failure 탐색을 우회하고 `validate_structure()` 및 `_patterns()`를 직접 호출.
     - 원자적 파일 저장: `NamedTemporaryFile` 진입 즉시 파일명을 확보하여 쓰기/fsync 실패 시 임시 파일 누수 없이 안전 정리.
  3. **`TREE_PARENT` EdgeOrigin 우선순위 및 스키마 v4 도입** (`src/tracegraph/normalize.py`, `src/tracegraph/artifact.py`, `src/tracegraph/store/ladybug.py`):
     - 단일 부모 projection 시 structural execution parent(`GRAPH_PARENT`, `CHECKPOINT_PARENT`: 우선순위 0)가 containment(`SPAN_PARENT_FALLBACK`: 1), cross-reference(`SPAN_LINK`: 2), legacy(`LEGACY_UNKNOWN`/None: 3)보다 우선하도록 변경. 동일 순위 내에서는 기존의 `(seq, ts, step_id)` 시간순 tie-breaker 유지.
     - 하위 호환성 canonical 검증: `validate_normalized()`가 현재의 origin 우선순위 projection뿐 아니라 이전 구현의 temporal-only projection으로 생성된 레거시 아티팩트도 canonical 형태로 인정하여 안전하게 로드.
     - `LadybugStore` 바이트 라운드트립 보존: 레거시 아티팩트 로드 시 `_legacy_projection` 모드를 기억하여 `trace()` 및 `export_artifact()`가 원본 레거시 아티팩트와 바이트 단위로 동일하게 재생성.
     - 아티팩트 `schema_version: 4` 조건부 스탬핑: EdgeOrigin 우선순위에 의해 트리가 변경되는 아티팩트만 `schema_version: 4`로 스탬핑하여 구버전 판독기(1~3 지원)가 명확한 스키마 불일치로 거부하도록 보장. 기존 아티팩트 및 영향 없는 아티팩트는 2 또는 3을 유지하여 기존 골든 다이제스트 바이트 불변성 보장.

### 검증 증거 (2026-09-15)

환경: macOS/arm64, Python 3.12.11.

| 검증 | 명령 | 결과 |
| --- | --- | --- |
| 전체 테스트 | `uv run --no-sync pytest -q` | **620 passed** in 9.99s (이 세션에서 재검증) |
| 성능 guard | `uv run --no-sync pytest -q -m perf` | **4 passed, 616 deselected** in 2.48s |
| Codex 코드 리뷰 | `codex-20260915-164249-65907` | **SHIP** (Major 0, Blocker 0, Nit 1). 소스·테스트 4개 파일 대상이며 테스트는 실행하지 않은 리뷰. README 지적은 후속 반영했고, 이후 작성한 handoff는 이 리뷰 범위 밖이다. |
| lint | `uvx ruff@0.14.2 check src tests scripts examples` | **All checks passed** |
| diff 검증 | `git diff --check` | **Clean** (공백/줄바꿈 결함 없음) |
| 크로스 버전 호환성 | `test_cross_version_schema_signaling_for_origin_priority_and_legacy` | **PASS** (schema 4 스탬핑, 구버전 판독기 거부, 레거시 호환 로드 검증) |
| 레거시 라운드트립 | `test_legacy_temporal_artifact_loads_validates_and_roundtrips` | **PASS** (InMemoryStore 및 LadybugStore 바이트 다이제스트 불변 검증) |

추가 호환성 확인: 기준 HEAD `8f6c3fa`의 실제 `normalize.py`·`artifact.py`를 별도로 로드해
v2/v3 아티팩트를 생성했다. 현재 판독·canonical 검증·Ladybug 재직렬화의 바이트 보존과
기준 HEAD 판독기의 신규 v4 거부를 모두 확인했다. 위 로컬 검증 후에는 문서만 정리했다.
리뷰의 `.final.md`, `.review.json`, `.manifest.json`은 모두 같은 invocation의 `SHIP`으로 일치했다.

원격·실서버 증거는 별도다:

- Phase 1 `8f6c3fa`의 [원격 tests 실행](https://github.com/memtomem/tracegraph/actions/runs/34901110223)은 **성공**했다. Phase 2.1 변경의 CI 증거는 아니다.
- Phase 2.1의 원격 CI와 설치 wheel 검증은 이 기록 시점에 **미실행**이다. PR의 정확한 최종 head에서 확인해야 한다.
- 이번 변경의 실제 Phoenix + SyncMill E2E는 **미실행**이다. [이전 성공 실행](https://github.com/memtomem/tracegraph/actions/runs/34825105597)은 `20d159b` 기준이다.

### 남은 결정 필요 항목 (Tier 2 — 공개 계약 변경)

1. ~~**Phoenix naive ISO의 UTC 해석**~~ — **해결됨 (2026-09-14, `130cb20` / `8f6c3fa`)**: naive datetime을 UTC로 명시 정규화 (`parsed.replace(tzinfo=timezone.utc)`).
2. **TREE_PARENT 선택** — **로컬 구현·검증 완료, 착지 대기 (2026-09-15, 브랜치 `feat/tree-parent-origin-preference`)**: EdgeOrigin 우선순위(GRAPH/CHECKPOINT > SPAN_PARENT_FALLBACK > SPAN_LINK > LEGACY) 도입, 레거시 canonical 검증 호환, LadybugStore 라운드트립 보존, 아티팩트 `schema_version: 4` 조건부 스탬핑.
3. ~~**privacy 기본값**~~ — **결정됨 (2026-10-20, #125)**: 기본값은 유지하고 `ingest-otlp`와 `ingest`에 `--redact-errors`를 추가했다. 기본값을 뒤집으면 `timeout` preset 판정과 `analyze`/`ingest-otlp` 바이트 동일성이 함께 바뀐다. (원래 질문: OTLP `include_error_messages`의 기본값을 `False`로 바꿀지, `--redact-errors` 옵션을 추가할지. README의 범위 설명 정정은 이전 작업에서 완료했다.)
4. **review-candidates 스키마**: candidate 수준이 `additionalProperties: true`라 body 필드가 v1으로 검증된다.
5. **`phoenix` 종료 코드**: 같은 환경 실패에 `doctor`는 1, `diagnose`는 2를 쓴다.
6. ~~**LICENSE 부재**~~ — **결정됨(2026-09-12, PR #23)**: Apache-2.0 + DAPADA CLA. 배포명은 `agent-tracegraph`.
7. **Trace-level `status: unset` for incomplete runs**: `interrupt()`나 recursion limit으로 중단된 미완료 실행에 대한 3-way 상태 도입 (아티팩트 스키마 및 마이그레이션 필요).
8. **Phoenix 숫자 타임스탬프**: 숫자 입력을 나노초로 가정하며 하한 검증이 없다. naive ISO의 UTC 정규화와 별개의 미해결 계약 항목이다.

---

## 이전 전달 상태 — 2026-09-10 (Asia/Seoul)

아래 본문은 당시 검증·판단 기록이다. 현재 상태와 미해결 목록은 문서 상단을 따른다.

- **상태: 착지 완료.** [PR #20](https://github.com/memtomem/tracegraph/pull/20)이 병합 커밋
  `6da0886`으로 기본 브랜치 `tracegraph-mvp`에 병합됐다 (2026-09-10 02:55 UTC). 기준은 `0d5091c`,
  커밋 5개다. 아래 "검증 증거"는 병합 **전** 기록이고, 병합 후 원격 CI 결과는 그 아래 별도로 적었다.
- 이번 범위: 전체 코드 리뷰에서 재현된 correctness 결함, 회귀 테스트 45개, lint gate·패키징 위생.
- 공개 계약을 바꾸는 항목은 **수행하지 않았다**. 아래 "남은 결정 필요 항목"을 참조한다. 독립 리뷰어도
  이 6건 때문에 PR을 막을 필요는 없다고 판단했다.

### 수정한 결함

| 위치 | 결함 |
| --- | --- |
| `analysis/diagnose.py` | preset 간 중복 제거가 step tuple만 사용해 `tool-failure`/`error` 발견이 사라지고 `pattern_count_deltas`가 왜곡됐다. 키를 `(pattern_id, match)`로 바꿨다. |
| `analysis/diagnose.py` | 음수 `wall_duration_ms`, 부분 커버리지, 파싱 불가 `total_cost`를 조용히 흡수했다. 이제 값을 보류하고 `warnings`로 공개한다. |
| `analysis/diagnose.py` | redaction 경고가 보고서에 도달하지 않은 이름 때문에도 발생했다. 완성된 보고서에 alias가 실제로 있을 때만 공개한다. |
| `analysis/diagnose.py` | `analyze()`가 검증되지 않은 trace에서 `KeyError`를 냈다. `validate_structure()`로 `ValueError`를 보장한다. |
| `analysis/ahu.py` | root에서 도달 불가능한 component를 조용히 버려, 서로 다른 trace가 `identical`로 보고됐다. 이제 `ValueError`다. 미사용 `_render`도 삭제했다. |
| `cli.py` | `explain`/`query`가 대괄호를 포함한 이름에서 `MarkupError`로 죽고, `inspect`는 이름·오류 텍스트를 조용히 삭제했다. 모든 경로를 `escape()`한다. |
| `cli.py` | `--json-out`/`--save-artifact` 대상이 쓰기 불가일 때 raw traceback을 냈다. 이제 exit 2의 usage error다. |
| `cli.py` | `inspect` 트리 정렬이 seq 동률에서 hash 순서였다. 정규 `(seq, step_id)` 키로 바꿨다. |
| `artifact.py` | `from_obj`가 v1 migration의 전체 복사 때문에 예외를 흘렸다. JSON round-trip은 `TypeError`를, `copy.deepcopy`는 깊게 중첩된 무시 필드에서 `RecursionError`를 냈다. 이제 migration이 수정하는 컨테이너(envelope·header·CAUSED_BY edge)만 복사한다. |
| `adapters/otlp_spans.py` | `traceId` 없는 span을 조용히 버려 자식 span이 잘못된 오류를 냈다. 이제 거부한다. |
| `analysis/ahu.py` | TREE_PARENT 검사가 순회 **뒤에** 있어, root에서 도달 가능한 cycle(자기 간선 등)은 검사에 닿기 전에 무한 순회했다. 세 진입점 모두 순회 전에 `validate_tree`와 중복 step_id를 검사한다. |
| `analysis/diagnose.py` | 커버리지 경고가 end 타임스탬프만 봤다. 누락된 start도 동일하게 duration을 왜곡하므로 함께 공개한다. |
| `analysis/diagnose.py` | baseline 메트릭 요약이 disclosure note를 버려, 신뢰할 수 없는 baseline 값으로 계산한 delta가 경고 없이 실렸다. `baseline:` 접두어로 전달한다. |
| `analysis/diagnose.py` | 음수 검사가 전체 envelope(`max(ends) - min(starts)`)만 봐서, 자기 시작보다 먼저 끝나는 **개별 구간**을 놓쳤다. `[0s,2s]`와 `[10s,1s]`이면 envelope은 멀쩡한 +2s이고 10s 시작은 답에 등장조차 않는다. 이제 구간별로 검사한다. |
| `analysis/diagnose.py` | 두 하한(lower bound)의 차이는 차이의 하한이 아니다. 어느 한쪽이라도 커버리지가 불완전하면 `wall_duration_ms` delta는 크기도 부호도 알 수 없으므로 **보류**한다. 이전 라운드에서 추가한 테스트가 오히려 이 잘못된 값을 고정하고 있었다. |
| `cli.py` | `inspect`/`validate`의 헤더가 `trace_id`·`source_kind`를 escape 없이 넣어, 대괄호가 든 정상 artifact에서 `MarkupError`로 죽었다. step 이름만 escape하고 헤더를 빠뜨렸다. |
| `adapters/langgraph_checkpoint.py` | subgraph entry parent 선택이 `saver.list()` 페이징 순서에 의존했고, namespace 하나당 entry·terminal을 **한 쌍만** 유지해 두 번 진입한 namespace에서 continuation 간선이 사라졌다. namespace의 체크포인트를 invocation 단위로 묶어 각 entry를 자기 invocation의 terminal과 짝지운다. |
| `store/ladybug.py` | 호출자의 `Trace`를 참조로 보관해 `InMemoryStore`와 갈렸다. deep-copy로 맞췄다. `COMMIT`을 `try` 안으로 옮기고 `QueryResult`를 닫는다. |
| `normalize.py` | TREE_PARENT cycle 오류 메시지가 hash 순서에 의존했다. 정규 순서로 고정했다. |

### 당시 검증 증거

환경: macOS/arm64, Python 3.12.11.

| 검증 | 명령 | 결과 |
| --- | --- | --- |
| 전체 테스트 | `uv run --no-sync pytest -q` | **494 passed** (기존 449 + 신규 45) |
| 성능 guard | `uv run --no-sync pytest -q -m perf` | **4 passed** |
| 회귀 테스트 판별력 | 신규 테스트를 수정 전 소스에 실행 | 대부분 실패 (일부는 기존 동작의 커버리지 보강) |
| Codex 리뷰 게이트 | `ask-codex.sh` 작업 트리 3라운드 | **NEEDS-FIX**(Major 4) → SHIP(Nit 1) → **SHIP**(지적 0) |
| Codex 리뷰 게이트 | 커밋된 범위 재검토 | **NEEDS-FIX**(Major 1: 반복 진입 namespace) → 수정 |
| Codex 리뷰 게이트 | 4·5라운드 | **NEEDS-FIX**(중첩 subgraph 복귀를 진입으로 오분류) → **SHIP** |
| Codex 리뷰 게이트 | 전체 커밋 범위 재검토 | **NEEDS-FIX**(deepcopy의 `RecursionError`, 커버리지 테스트 판별력) → 수정 |
| Codex 리뷰 게이트 | 8~10라운드 | migration 입력 shape 관련 소소한 지적 → SHIP. 이전 라운드 결과를 프롬프트에 계속 넣은 탓에 같은 함수만 파고든 것으로, 프롬프트가 만든 편향이었다. |
| Codex 리뷰 게이트 | **선입견 없는 재검토** | **NEEDS-FIX**(duration delta 과신, CLI 헤더 escape 누락) → 수정. 8~10라운드 전체보다 가치 있었다. |
| Codex 리뷰 게이트 | PR #20 전체 재검토 | **NEEDS-FIX**(개별 구간 역전 미검출, Ladybug lifecycle 테스트 부재) → 수정 |
| artifact 바이트 불변 | fixture 13개를 adapter로 재수집해 SHA-256 비교 | **전부 동일**, canonical form도 동일 |
| 보고서 변화 | 동일 fixture의 analysis report 비교 | 5개에서 이전에 삼켜졌던 `error` finding 1건씩 **추가**, 삭제·경고 변화 없음 |
| lint | `uvx ruff@0.14.2 check src tests scripts examples` | **All checks passed** |
| 설치된 wheel | core wheel 환경에서 `scripts/verify_wheel.py --extra core` | **PASS**, `candidate_golden: byte-identical` |

`_iso_ts`의 나노초→마이크로초 변환은 **되돌렸다**. 리뷰가 제기한 float 정밀도 손실은 현재 epoch에서
재현되지 않았고, 정수 연산으로 바꾸면 sub-microsecond 나머지를 가진 실제 OTLP 타임스탬프에서
artifact 바이트가 달라진다(`...000000501` → `.000001`). 실익 없는 계약 변경이므로 원래 식을 유지한다.

**병합 후 원격 CI: 전체 통과.** PR #20의 최종 head `98b358f`에서 14개 check 전부 pass —
`pure-python core`, `with [cypher] extra (LadybugDB)`, `installed wheel (core/cypher)`,
`Phoenix CLI contract`, `perf regression guards`, 그리고 이번에 추가한 `lint`.
한 차례 `lint` 실패가 있었으나 코드가 아니라 `Install uv` 단계의 `fetch failed`(일시적 네트워크)였고,
동일 커밋 재실행으로 통과했다. **setup 단계에서 죽은 job은 검사 목록에서 해당 도구의 실패처럼 보이지만
diff와 무관하다** — 로그가 도구 실행 전에 끝나는 것이 판별점이다.

실제 Phoenix + SyncMill E2E는 이번에도 **미실행**이다. 로컬·CI 통과를 실제 서버 검증으로 표기하지 않는다.

### 남은 결정 필요 항목 (Tier 2 — 공개 계약 변경)

1. **Phoenix 타임스탬프**: naive ISO를 로컬 타임존으로 해석해 `artifact_digest`가 기계마다 달라진다
   (`TZ=Asia/Seoul`과 UTC CI가 9시간 차이). UTC로 고정하면 digest가 바뀌므로 fixture 재생성이 필요하다.
   숫자 타임스탬프도 나노초로 가정하며 하한 검증이 없다.
2. **TREE_PARENT 선택**: 가장 이른 원인을 고르므로 `SPAN_LINK`가 containment parent를 이긴다.
   `EdgeOrigin` 우선순위를 도입하면 link를 가진 모든 artifact의 derived layer가 바뀐다.
3. **privacy 기본값**: OTLP `include_error_messages`의 기본값을 `False`로 바꿀지, `--redact-errors`
   옵션을 추가할지. 이번에는 README의 범위 설명만 정정했다. (이후 #125에서 `--redact-errors`로 결정됨.)
4. **review-candidates 스키마**: candidate 수준이 `additionalProperties: true`라 body 필드가 v1으로 검증된다.
5. **`phoenix` 종료 코드**: 같은 환경 실패에 `doctor`는 1, `diagnose`는 2를 쓴다.
6. ~~**LICENSE 부재**~~ — **결정됨(2026-09-12, PR #23)**: Apache-2.0 + DAPADA CLA.
   배포명은 `agent-tracegraph`이고 import 패키지·CLI·스키마 `kind` 상수는 `tracegraph` 그대로다.


## 이전 전달 상태 — 2026-09-08 (Asia/Seoul)

- 기준 HEAD: `d048f400fdd39bb37c9608e45ee5931cba058b46`, 브랜치 `tracegraph-mvp`.
- 아래 결과는 이 HEAD 위의 전달 변경을 **커밋 전에** 검증한 기록이다.
  최종 커밋 SHA는 이 문서를 포함한 Git 이력에서 확인한다. push·릴리스는 수행하지 않았다.
- 이번 범위: CI import 복구, 설치된 wheel 검증 자동화, 문서 상태 연결.
- 제품 소스·의존성·lockfile·fixture·공개 데이터 계약은 변경하지 않았다.

### 당시 해결한 문제와 변경

2026-09-08의 [기준 HEAD CI](https://github.com/memtomem/tracegraph/actions/runs/34198950320)는
core `389 passed, 2 failed`, Cypher `430 passed, 2 failed`였다. 실패한 두 테스트는
`examples`와 `scripts`를 저장소 루트에서 import할 수 있다고 가정했다.
`pytest`에서는 실패하고 `python -m pytest`에서는 통과하는 차이를 로컬에서도 재현했다.
과거의 Actions billing 차단과는 다른 문제다.

- WAL snapshot 테스트의 예제 import를 기존 테스트와 같은 `from tiny_agent import run`으로 정렬했다.
- E2E report assertion 테스트는 테스트 파일 기준 절대 경로에서 검증 스크립트를 `importlib`로 읽는다.
  `sys.path`에 저장소 루트를 추가하거나 테스트 내용을 건너뛰지 않는다.
- [일반 CI](../.github/workflows/test.yml)에 Linux/Python 3.12의 `installed wheel (core/cypher)`
  두 job을 추가했다. wheel/sdist 빌드 → lockfile에서 runtime 의존성 export → hash 검증 설치 →
  wheel `--no-deps` 설치 → 의존성 검사 → CLI smoke 순서다.
- [wheel verifier](../scripts/verify_wheel.py)는 임시 디렉터리에서 설치된 console entrypoint를 실행한다.
  격리 Python 프로세스로 import 위치가 환경의 `site-packages`인지, core에 Ladybug가 없는지 확인한다.
  v1 fixture 읽기, v2 ingest, baseline 진단, diff의 동일/상이 종료 코드, query의 매치/미매치,
  candidate golden의 exact bytes/digest, report privacy, Cypher 설명·매치 및 artifact round-trip을 검증한다.
  이 검증기는 설치 환경에 개발 의존성을 요구하지 않는다. 공개 JSON schema는 계속 저장소-vendored 계약이다.

### 당시 검증 증거

환경: macOS/arm64, Python 3.12.11. 아래 결과는 위 기준 HEAD와 이번 작업 트리 변경의 조합이다.

| 검증 | 명령 / 방법 | 결과 |
| --- | --- | --- |
| 기존 실패 2개 | `pytest`와 `python -m pytest`로 두 node ID 실행 | 각각 **2 passed** |
| 독립 core + 설치 wheel | 잠긴 dev 의존성, Ladybug 미설치 확인 후 `pytest -q -m 'not perf'` | **391 passed, 3 skipped, 4 deselected** |
| 기존 Cypher 개발 환경 | `.venv/bin/pytest -q -m 'not perf'` | **432 passed, 4 deselected** |
| 성능 | `.venv/bin/pytest -q -m perf` | **4 passed, 432 deselected** |
| wheel/sdist | `uv build --out-dir /private/tmp/tracegraph-wheel-20260908/dist` | **PASS** |
| core runtime-only wheel 환경 | 해당 환경 Python으로 `scripts/verify_wheel.py --extra core` | **PASS**, Ladybug 없음 |
| Cypher runtime-only wheel 환경 | 해당 환경 Python으로 `scripts/verify_wheel.py --extra cypher` | **PASS**, backend parity 포함 |

전체 테스트의 첫 sandbox 실행은 로컬 HTTP 바인딩 제한으로 3개 실패했다.
동일 테스트를 권한이 허용된 환경에서 재실행한 결과가 위 Cypher 432개 통과다.
uv 캐시 접근 역시 권한 확장 후 검증했다. 이를 제품 실패나 외부 서버 검증으로 해석하지 않는다.

원격 상태는 별도다:

- **수정본의 GitHub Actions: 미실행.** 로컬 통과를 새 원격 CI 성공으로 표기하지 않는다.
- **수정본의 실제 Phoenix + SyncMill E2E: 미실행.** 최근 확인한
  [2026-09-07 성공 실행](https://github.com/memtomem/tracegraph/actions/runs/34099825293)은
  이전 Tracegraph SHA `e1a4d44aad5dcd5da736d75f48974173241422e6`의 증거다.
- 업로드 이후에는 해당 커밋 SHA의 core/Cypher/perf/Phoenix CLI/wheel job 결과를 기록한다.
  실제 서버 E2E를 실행하면 Tracegraph·SyncMill SHA, Phoenix image digest, px pin도 함께 기록한다.
  절차는 [E2E runbook](phoenix-syncmill-e2e.md)과 [runtime pin runbook](phoenix-cli-contract.md)을 따른다.

#### 당시 Wheel 검증 재실행

Linux/macOS에서 저장소 루트의 Bash로 실행한다. `uv`와 Python 3.12가 필요하다.
`WHEEL_EXTRA=cypher`로 바꾸면 선택 backend도 검증한다. 임시 설치 경로는 공유 작업 트리와 분리된다.

```bash
set -euo pipefail
WHEEL_EXTRA=core
WHEEL_ROOT=$(mktemp -d)
uv build --out-dir "$WHEEL_ROOT/dist"
if [ "$WHEEL_EXTRA" = cypher ]; then
  uv export --locked --no-dev --no-emit-project --extra cypher --output-file "$WHEEL_ROOT/requirements.txt"
else
  uv export --locked --no-dev --no-emit-project --output-file "$WHEEL_ROOT/requirements.txt"
fi
uv venv --python 3.12 "$WHEEL_ROOT/venv"
uv pip sync --python "$WHEEL_ROOT/venv/bin/python" --require-hashes "$WHEEL_ROOT/requirements.txt"
uv pip install --python "$WHEEL_ROOT/venv/bin/python" --no-deps "$WHEEL_ROOT"/dist/*.whl
uv pip check --python "$WHEEL_ROOT/venv/bin/python"
VERSION="$("$WHEEL_ROOT/venv/bin/python" -c "import tomllib,pathlib; print(tomllib.loads(pathlib.Path('pyproject.toml').read_text())['project']['version'])")"
uvx twine@7.0.0 check "$WHEEL_ROOT"/dist/*
"$WHEEL_ROOT/venv/bin/python" scripts/verify_artifacts.py "$WHEEL_ROOT/dist" "$VERSION"
"$WHEEL_ROOT/venv/bin/python" scripts/verify_wheel.py --extra "$WHEEL_EXTRA" --expected-version "$VERSION"
```

`--expected-version`은 배포명 조회가 조용히 실패하는 경우를 막는다. 이름이 틀리면
`PackageNotFoundError`가 삼켜져 정상 설치가 `0.0.0.dev0`을 보고한다.

## 다음 작업과 계약 경계

### 2026-09-08 리뷰 후속 수정

`7ba259b` 리뷰에서 발견된 두 항목을 해당 커밋 위 작업 트리에서 수정했다.

- Wheel verifier는 `diff` 차이/`query` 미매치의 exit 1 외에도 각각 `NOT IDENTICAL`/
  `no matches` 출력 줄을 확인한다. stdout/stderr의 traceback은 실패로 처리하며,
  출력 계약 없이 nonzero를 성공으로 지정하는 것도 거부한다.
- 재실행 명령과 CI에서 빈 Bash 배열을 제거하고 core/Cypher export를 분기했다.
  macOS 기본 Bash 3.2의 `set -u` 아래에서도 빈 배열 확장 오류가 발생하지 않는다.
- 실제 child process의 정상·빈 출력·잘못된 출력·traceback·잘못된 exit를 검사하는
  신규 회귀 **13개 통과**, 기존 리뷰 회귀와 함께 **69개 통과**.
- 수정된 verifier로 기존 독립 core/Cypher wheel 환경의 smoke **모두 통과**.
  제품 소스와 패키지 의존성은 이 후속 수정에서도 바꾸지 않았다.
- Bash 3.2에서 문서/CI 각각 core/Cypher의 **4개 shell 경로 통과**.
  이 검사는 uv stub으로 export 인자와 shell 동작을 검증했으며 새 설치 실행 증거는 아니다.

### 릴리스 경로 — 2026-09-12

PR #22(native 실패 수집)와 PR #23(license·CLA·PyPI 메타데이터)에 이어 태그 기반 배포
워크플로를 추가했다. **이 PR 자체는 아무것도 배포하지 않는다.** 배포에는 소유자의 태그 push와
아래 일회성 설정이 모두 필요하다.

- `test-v*` → TestPyPI 예행, `v*` → PyPI. Trusted Publishing이며 장기 토큰은 없다.
- 빌드 전 게이트: 태그 커밋이 기본 브랜치에 있고 그 커밋에 대한 `tests` push 실행이 이미
  성공했는지 확인한다. 대기(polling)하지 않으므로, CI가 끝나기 전에 태그를 밀면 실패하고
  Actions UI에서 재실행하라고 안내한다.
- 절차와 소유자 일회성 설정은 [릴리스 런북](releasing.md), 공개 전환 점검은
  [공개 체크리스트](public-release-checklist.md)에 있다.
- `twine check`는 게이트로 복귀했다. twine 6이 거부하던 `Metadata-Version: 2.5`를
  twine 7.0.0이 수용하며, 배포 액션도 내부적으로 twine 7.0.0을 쓴다. 버전 핀은 유지한다.

### 기능 개선 백로그

| 우선순위 | 후속 범위 | 설계·수용 기준 |
| --- | --- | --- |
| ~~P1~~ (완료) | LangGraph native 예외 관측 | **해결.** `pending_writes.__error__`를 읽어 실패한 task마다 파생 `task` step을 만든다. task id를 checkpoint 데이터에서 재계산해 실패 노드를 지목하므로 이전 정상 checkpoint에 잘못 귀속하지 않는다. 증거가 없으면 이름을 비워 둔다. **중단·재개 구분은 이 범위에 없다**: 미완료 작업(interrupt·recursion limit·crash) 보고는 후속 작업으로 남아 있다. |
| ~~P1b~~ (일부 완료) | 미완료(pending) task 보고 | **`interrupt()`로 멈춘 task는 해결**(PR #36, 위 9번). 시작하지 않은 task(recursion limit, kill, static breakpoint)는 [이슈 #37](https://github.com/memtomem/tracegraph/issues/37)의 opt-in 컴파일 그래프가 필요하다. 수용 기준은 그대로다: 완료된 실행을 미완료로 표시하지 않는다. |
| P2 | 관측 범위 구조화 | 외부/누락 링크의 수·사유와 지표별 coverage를 보존한다. 현재 일반 경고는 이미 있으므로 경고 추가만으로 완료 처리하지 않는다. |
| P3 | 자원 제한 | stdin·px stdout/stderr byte cap 및 batch·매치 계산 예산. `query --limit`의 표시량 제한과 계산량 제한을 구분한다. |
| P4 | U1 사후 분석 예제 | 정상·state-channel 오류·native 예외·복구/중단·fan-in을 다룬다. 상위 8월 handoff의 "문서·예제만으로 즉시 가능"은 native 예외 감지 공백을 고려해 조정한다. |
| P5 | D2 agent 식별 축 | producer의 agent/slot 식별 근거, privacy, 이름 기반 패턴의 버전 정책을 먼저 고정하고 SyncMill과 교차 검증한다. |

후속 기능은 이번 수정에 포함하지 않았다. Pattern DSL, OTLP 재출력, raw DAG 비교, 서버·자체 UI,
추가 backend는 위 신뢰도 작업 이후 평가한다.

유지할 계약:

- raw multi-parent `CAUSED_BY`가 정본이며 `TREE_PARENT`는 손실 가능한 비교·표시용 projection이다.
- artifact reader는 v1~v4를 읽는다. writer는 파일의 TREE_PARENT가 origin 우선순위 projection이고 그것이 시간순 projection과 다를 때 v4, 그 외 task step이 있으면 v3, 나머지는 v2를 쓴다. reader는 본문이 요구하는 것보다 낮은 envelope을 거부한다. 레거시 v2/v3 canonical 아티팩트의 재직렬화 바이트를 보존하며, analysis report v2와 candidate v1은 유지한다.
  report schema는 추가 필드를 거부하므로 관측 필드 추가 전에 버전·reader 호환성을 설계한다.
- 자동 retry는 명시적 producer marker만 사용한다. heuristic은 governance export에 사용하지 않는다.
- `safe-v1`은 구조 식별자를 유지하는 본문 제거 정책이며 익명화가 아니다.
  raw artifact를 report privacy 때문에 재작성하지 않고 candidate digest는 입력 파일의 exact bytes에 묶는다.
- 실행·enforcement는 SyncMill, 사전 정책 근거는 Toolgraph, 사후 분석은 Tracegraph의 역할이다.

## 기록 찾아가기

- [2026-09-07 구현 리뷰](reviews/2026-09-07-implementation-review.md): 원검토와 F-01~10 해결 기록.
  앞부분의 재현 결과와 line anchor는 당시 SHA 기준이며, 현재 미해결 목록으로 재사용하지 않는다.
- [입문자 가이드](USAGE_KO.md), [생태계 연계](ecosystem-integration-plan.md): 사용법과 생산자/소비자 계약.
- [Feasibility](FEASIBILITY.md): 초기 전략·시장 가설을 기록한 배경 문서이며 현재 경쟁 현황의 검증 자료는 아니다.
- `.dev-trio`와 `mm` 과거 메모리는 설계 이유를 복원하는 자료다. remote 부재, Kùzu 사용,
  PR #19 진행 중, Actions billing 차단, `d048f40` 미푸시 등의 과거 상태를 현재 사실로 복사하지 않는다.
