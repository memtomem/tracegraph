# tracegraph 입문자용 사용 가이드

이 문서는 tracegraph를 처음 써 보는 사용자가 로컬에서 샘플 trace를 만들고,
원인 분석과 실행 구조 비교까지 한 번에 따라 해 볼 수 있도록 정리한 가이드입니다.

tracegraph는 LangGraph checkpoint나 OpenInference/OTLP span export를 읽어서
"무엇이 무엇 때문에 실행됐는가"를 causal graph로 정리합니다. 핵심 사용 흐름은
다음 네 단계입니다.

1. trace를 만든다.
2. tracegraph artifact JSON으로 변환한다.
3. `analyze` 또는 `inspect`, `explain`, `diff`로 분석한다.
4. 여러 artifact에서 `query`로 패턴을 찾는다.

같은 흐름을 실제 출력과 해석, 실무 응용 예시와 함께 직접 실행해 보려면 저장소 checkout에서
실습 노트북 [`examples/getting_started_ko.ipynb`](../examples/getting_started_ko.ipynb)를 여세요.

## 설치

개발 환경에서는 저장소 루트에서 `uv`를 사용합니다.

```bash
uv sync
```

선택 사항인 LadybugDB/Cypher 백엔드까지 확인하려면 extra를 포함합니다.

```bash
uv sync --extra cypher
```

CLI가 보이는지 확인합니다.

```bash
uv run tracegraph --help
```

## 빠른 시작: 샘플 LangGraph trace 만들기

저장소에는 작은 LangGraph agent 예제가 들어 있습니다. 이 예제는 두 개의 thread를
만듭니다.

- `A`: tool 단계에서 에러가 나고 `handle_error` 경로를 탑니다.
- `B`: 정상 경로로 바로 `respond`까지 갑니다.

```bash
uv run python examples/tiny_agent.py
```

그러면 현재 디렉터리에 `trace.db`가 생깁니다. 이 SQLite checkpoint DB에서 각
thread를 tracegraph artifact로 변환합니다.

```bash
uv run tracegraph ingest --sqlite trace.db --thread A --out A.json
uv run tracegraph ingest --sqlite trace.db --thread B --out B.json
```

artifact가 올바른지 먼저 검사할 수 있습니다.

```bash
uv run tracegraph validate A.json B.json
```

step id를 찾지 않고 바로 실패를 진단하려면 다음 명령을 사용합니다.

```bash
uv run tracegraph analyze A.json
uv run tracegraph analyze A.json --baseline B.json --json-out analysis.json
```

`analyze`는 실제 실패 step, 그 앞의 인과관계, 반복 tool 패턴, 시간·token·cost·평가
요약을 한 번에 보여 줍니다. 정상/실패 차이가 발견되어도 분석 자체가 성공하면 exit
code는 0이며, CI 판정은 기존 `diff`와 `query`를 계속 사용합니다.

### 진단에서 증거 조사로 이동하기

실패 후보에는 전체 `step_id`가 표시됩니다. 같은 이름의 tool이 여러 번 실행돼도
이 ID로 구분할 수 있습니다. `Next investigation steps`에는 다음 안내가 나옵니다.

| 분석 입력 | 다음 단계 |
| --- | --- |
| artifact 파일 | 해당 파일과 전체 step ID를 넣은 `tracegraph explain -- ...` 명령 |
| Phoenix export 파일 | 선택 trace를 `ingest-phoenix`로 저장한 뒤 `explain`하는 템플릿 |
| stdin의 artifact | 원래 입력을 선택한 파일로 다시 보존한 뒤 `explain`하는 템플릿 |
| stdin의 Phoenix export | 원래 입력을 다시 공급하여 `ingest-phoenix --file=-`로 저장하는 템플릿 |
| `phoenix diagnose --save-artifact ...` | 저장 성공 후 실제 artifact 경로로 `explain`하는 명령 |
| artifact를 저장하지 않은 `phoenix diagnose` | 이번에 선택된 trace ID와 project를 유지해 저장하는 재조회 템플릿 |

`CHOOSE_NEW_ARTIFACT_PATH`는 존재하는 파일명이 아니라 사용자가 새 경로로 바꿔야 하는
자리표시자입니다. 안내만으로 파일을 저장하거나 명령을 실행하지 않습니다. 이미 소비된 stdin은
복구할 수 없으며, Phoenix 재조회 시 데이터가 바뀌었다면 다시 진단하여 step ID를 확인해야 합니다.
`/dev/stdin`, `/dev/fd/...`, `/proc/<pid>/fd/...`처럼 프로세스의 파일 디스크립터를 가리키는
경로(그리고 그런 경로로 향하는 심볼릭 링크)와 pipe도 재입력이 필요한 스트림으로 안내합니다.
디렉터리 디스크립터(`/proc/self/fd/N/`)를 가리키는 심볼릭 링크 아래의 파일은 감지하지 않습니다.
복사 가능한 명령은 POSIX 셸용으로 인자를 인용합니다. 제어문자가 있는 인자는 실행용 명령 대신
이스케이프된 argv 값으로 표시합니다. ID·경로·명령의 `:ok:` 같은 문자열은 emoji로 바꾸지 않고,
좁은 터미널에서도 복사할 값 중간에 줄바꿈을 삽입하지 않습니다.

후보가 생략되면 전체 후보를 보는 데 필요한 `--limit` 값을 안내합니다. JSON 보고서를 저장하지
않았으면 `--json-out` 사용법을, 저장에 성공했으면 실제 경로를 안내합니다. ID는 익명화되지 않으며
`explain`은 artifact의 원시 이름과 오류를 표시할 수 있으므로 공유 전에 확인하세요. 표시된 선행
관계만으로 예외 전파나 근본 원인이 확정되는 것은 아닙니다.
직접 관측한 실패, edge origin에 따른 인과·containment 구분과 누락 telemetry 표시는 기존 분석
출력을 유지합니다. 새 조사 안내가 인과관계를 추가 추론하거나 근본 원인을 확정하지는 않습니다.

## trace 구조 보기: inspect

`inspect`는 trace의 실행 흐름을 트리 형태로 보여 줍니다.

```bash
uv run tracegraph inspect A.json
```

입문 단계에서는 다음만 보면 됩니다.

- 빨간색 또는 `error`: 실패한 단계입니다.
- `lossy-projection`: 원인이 여러 개인 step을 트리로 접으면서 일부 원인이 생략됐다는 표시입니다.
- 마지막 요약 줄: step 수, tool 수, error 수, lossy projection 수입니다.

주의할 점은 `inspect`가 보기 편한 트리 화면이라는 것입니다. 실제 원인 분석은
아래의 `explain`처럼 raw causal graph를 사용합니다.

## 실패 원인 따라가기: explain

`explain`은 특정 step에서 시작해 그 step의 기록된 원인들을 거꾸로 따라갑니다.

먼저 `inspect` 출력이나 JSON에서 실패 step id를 확인한 뒤 실행합니다.

```bash
uv run tracegraph explain A.json <step_id>
```

step id 전체가 길다면 유일한 suffix만 넣어도 됩니다.

```bash
uv run tracegraph explain A.json <step_id_suffix>
```

출력의 `←` 방향은 "이전 원인"을 뜻합니다. 예를 들어 `call_tool ← plan ← input`
처럼 보이면 `call_tool` 실패가 `plan`, `input`에서 이어진 실행 경로 위에 있다는
뜻입니다.

ingest 단계에서 부모를 시작 순서로 고르거나 span parent로 대신한 trace라면(capture 기록의
`otlp.graph_parent_by_timing`, `otlp.graph_parent_fallback`), 원인이 하나 이상인 체인 아래에
그 체인이 추론된 것일 수 있다는 경고가 붙습니다. 어느 edge가 그렇게 골라졌는지는 기록에
없으므로 경고는 trace 단위입니다.

## 두 실행 비교하기: diff

`diff`는 두 artifact의 실행 구조가 같은지 비교합니다. 샘플에서는 `A`가 에러 처리
분기를 타고, `B`는 정상 경로를 타기 때문에 구조가 다릅니다.

```bash
uv run tracegraph diff A.json B.json
```

결과가 다르면 `NOT IDENTICAL`과 함께 어디서 갈라졌는지 보여 줍니다. 이 명령은
구조가 다를 때 exit code `1`로 종료하므로 CI에서 회귀 감지용으로 쓰기 좋습니다.

판정은 기록된 step만 다룹니다. step이 빠졌을 수 있는 실행이 있으면 어느 쪽인지와 그 이유(capture gap)를 stderr로
알리며, exit code는 바뀌지 않습니다. 기록된 step 사이의 원인 edge에 관한 gap(예: `otlp.graph_parent_fallback`)은
알리지 않습니다. 이런 것까지 고려해 판정하려면 `check`를 쓰세요.
`inspect`·`explain`·`query --explain`(보여 주는 매치마다)·`analyze`와 incident memo도 step을 빠뜨렸을 수 있는 gap을
알립니다. memo는 이 버전이 모르는 gap은 이름 대신 개수만 적습니다.

label은 무시하고 topology만 비교하려면 `--structure`를 붙입니다.

```bash
uv run tracegraph diff --structure A.json B.json
```

## 변경을 baseline과 검사하기: check

`check`는 지정한 현재 실행 하나를 지정한 baseline 하나와, 지정한 규칙으로 판정합니다.
기본 규칙은 없고 baseline도 대신 고르지 않습니다.

```bash
uv run tracegraph check B.json --baseline A.json \
  --rule failures-not-increased --rule pattern-not-increased:tool-failure --json-out check.json
```

exit code가 판정입니다. `0`은 PASS, `1`은 FAIL(규칙 위반이 확실함: 실패·매치 증가, 트리
변경, 또는 실행할 task가 남음), `3`은 INSUFFICIENT_EVIDENCE(판정할 증거가
부족하고 FAIL은 없음), `2`는 잘못된 입력·설정이며 이때는 보고서를 쓰지 않습니다.

- `failures-not-increased`: step의 `(kind, name)`별 오류 수와 전체 오류 수가 늘지 않았는지 봅니다.
- `pattern-not-increased:<preset>`: preset의 확정된 매치 수가 늘지 않았는지 봅니다.
- `topology-unchanged` / `topology-unchanged:shape`: 파생 트리를 label 포함 / 모양만 비교합니다.
- `run-complete`: 현재 실행에 더 실행할 task가 없는지 봅니다. baseline은 보지 않습니다(아래).

실행 간에 "이 step이 저 step"이라는 기록은 어느 source에도 없으므로 개수로 비교합니다. 같은
이름의 step 둘이 실패를 서로 바꾼 경우는 잡지 못하며, 위치 기준 비교는 `analyze --baseline`이
보여 줍니다. 모르는 증거는 0으로 세지 않습니다. 선택한 규칙이 세는 step의 `unset` status, adapter가
대신 채운 값(`unknown_fields`)이나 없는 이름, step을 artifact에서 빠뜨렸을 수 있는 capture gap이 현재 쪽에 있으면
PASS를, baseline 쪽에 있으면 FAIL을 낼 수 없어 INSUFFICIENT_EVIDENCE가 됩니다. topology 규칙은 개수가
아니라 트리를 비교하므로, step을 빠뜨렸을 수 있는 gap이 어느 쪽에 있든 관측된 트리가 같아도 판정 불가입니다. 규칙이 셀 수 없는
미지는 판정을 막지 않습니다. 예를 들어 `unset` CHAIN은 `pattern-not-increased:tool-failure`를
막지 않고, 보관하지 않은 오류 메시지는 `timeout`만 막습니다. 모르는 값은 기록된 인과 edge로 이어진
step들이 전체로 match가 될 수 있을 때만 여러 step preset을 막습니다. 실패가 필요한 preset은 실패가 없는 실행의 모르는 step 때문에 막히지 않습니다. source가 다르거나 수집 provenance가
없는(artifact v7 이전) 쌍은 둘을 비교하는 모든 규칙에서(`run-complete`는 baseline을 보지 않지만, 현재 실행은 provenance가 있는 LangGraph 실행이어야 합니다), 인과 설정이 다르거나 ingest 때 인과 edge를 추정으로
고른 쌍은 인과 구조를 읽는 규칙(여러 step preset, topology)에서 판정 불가입니다. 이름이 없는 step은
이름을 비교하는 곳에서 모두 미지로 다루고, LangGraph checkpoint 이름은 추론값이므로 LangGraph
실행에서는 label 포함 topology 규칙이 판정 불가이고 `:shape`은 판정합니다. 입력은 파일·stdin 하나씩이며 디렉터리는 받지 않습니다. 입력이 그 실행의 완전한
기록이라고 가정하므로, 실패한 span이 빠졌는데 그 span을 가리키는 것이 export에 하나도 없으면 정상 실행과 구별되지
않습니다. 흔적이 남는 누락은 capture gap으로 기록되고, 그 누락이 바꿀 수 있는 규칙은 판정
불가(`INSUFFICIENT_EVIDENCE`)가 됩니다. link가 빠진 span을 가리키는 경우, 그리고 `--allow-missing-parents`로 읽은
trace에서 parent가 빠진 span을 가리키는 경우입니다(옵션이 없으면 그 trace는 exit 2로 거부됩니다).

`run-complete`는 `ingest --graph`로 만든 LangGraph artifact에서만 판정합니다. 이때 thread의 가장 새 root
checkpoint에서 LangGraph가 나열하는 task 수를 기록하고, 규칙은 그 수를 봅니다. baseline은 명령에 여전히
필요하지만 이 규칙의 결과를 바꾸지 않습니다.

- PASS: 실행할 task가 남지 않았습니다. 예전 실패나 중단을 재개·처리했거나 fork로 지나간 경우도 같습니다.
- FAIL: task가 남았습니다. recursion limit, 프로세스 종료, breakpoint, `interrupt()`, 예외로 멈춘 경우입니다.
  일부러 멈춘 실행도 LangGraph가 멈춰 둔 task를 나열하면 똑같이 FAIL이므로, 그런 실행에는 이 규칙을 고르지 마세요.
- INSUFFICIENT_EVIDENCE: `--graph` 없이 ingest했거나, artifact v10 이전 버전으로 만들었거나, LangGraph checkpoint
  ingest가 아니거나, 수를 기록하지 않는 그래프·thread입니다. 나열된 task가 없지만 task를 가릴 수 있는 capture
  gap이 있을 때도 같습니다.

LangGraph의 목록이 실제로 실행할 task와 다른 것이 확인된 그래프에는 수를 기록하지 않습니다. `StateGraph` 없이 만든
`Pregel`(functional API 포함), 이름 있는 키가 아니라 값 하나를 입력으로 받는 노드가 있는 그래프(`StateGraph(int)`),
아무도 쓰기 전부터 켜져 있는 trigger가 있는 그래프(예: 빈 노드 목록을 기다리는 join, `add_edge([], "b")`)입니다. 목록에 resume해도
시작되지 않을 task(`langgraph.untriggered_task`)가 있거나, root checkpoint가 없거나 ingest 도중 가장 새 checkpoint가 지워진 thread에도 기록하지 않습니다. 나열된 task가 없는데
가장 새 root checkpoint에 적용되지 않은 task 결과가 남아 있을 때도 같습니다. 병렬 쓰기 충돌로 실패한 실행 일부가 이렇게
남습니다. Python API에서 saver가 선택 필드인 `pending_writes`를 빼고 주면 그런 결과가 있는지 알 수 없으므로 역시 기록하지
않습니다.

PASS는 마지막 호출이 정상 반환했거나 실패한 step이 없다는 뜻이 아닙니다. 마지막 노드가 recursion limit에 딱 맞춰
끝나면 `GraphRecursionError`가 나도 남은 task는 없습니다. `failures-not-increased`도 이 경우는 잡지 못합니다.
step에 기록된 오류를 비교하는데 실패한 step이 없기 때문입니다. 두 규칙 모두 호출이 성공했음을 보여 주지는 않습니다. 답은 넘긴
그래프를 기준으로 합니다. 멈춰 있는 노드가 없는 다른 그래프를 넘기면 멈춘 실행도 PASS가 될 수 있으니, 그 thread를 실행한 그래프를 넘기세요.

`--json-out` 보고서는 `tracegraph.check` v1(`contracts/check-report.schema.json`)이며 두 입력의
정규화 artifact digest와 규칙 id·버전·인자를 담습니다.

## 여러 trace에서 패턴 찾기: query

먼저 기본 제공 preset을 확인합니다.

```bash
uv run tracegraph presets
```

가장 많이 쓰는 시작점은 tool 실패 찾기입니다.

```bash
uv run tracegraph query tool-failure A.json B.json
```

디렉터리를 넘기면 그 안의 `*.json` artifact를 함께 읽습니다.

```bash
uv run tracegraph query tool-failure traces/
```

디렉터리 안의 `*.json` 중 artifact가 아닌 파일은 경고만 남기고 건너뜁니다. 그래서 실패가 담긴
artifact가 깨져 있으면 "매치 없음"(exit 1)으로 끝날 수 있습니다. CI에서 "이 패턴이 없어야 한다"를
검사할 때는 `--strict`를 붙이세요. 건너뛴 파일이 하나라도 있으면 exit 2로 실패합니다.
`export-review-candidates`도 같은 옵션을 받습니다. `summarize`와 `export-review-candidates`는
디렉터리 안의 파일이 다른 디렉터리에 있는 `--out` 파일의 hardlink이면 그 파일을 경고와 함께 빼고,
`--strict`에서는 exit 2로 실패합니다.

```bash
uv run tracegraph query tool-failure --strict traces/
```

결과가 너무 많으면 `--limit`으로 개수를 제한합니다.

```bash
uv run tracegraph query tool-failure --limit 10 traces/
```

패턴에 걸린 step의 원인까지 같이 보고 싶으면 `--explain`을 붙입니다.

```bash
uv run tracegraph query tool-failure --explain A.json B.json
```

### 반복되는 실패 모양 묶어 보기: summarize

match가 많을 때 어떤 실패 모양이 반복되는지부터 보고 싶으면 `summarize`로 묶어 봅니다. 같은
preset으로 걸린 match들을 관찰된 모양별로 group으로 모읍니다. 모양은 각 step의 kind·status·source·이름과
step 사이 edge의 origin, 그리고 trace의 source와 causal fidelity로 정해집니다(`motif-signature/v1`).
ingest 때 timing 등으로 추정해서 고른 edge가 있다고 공개한 trace도 따로 묶습니다. 이 정보는 trace
단위라서 어느 edge인지는 알 수 없습니다. capture 기록이 없거나, 추정 edge gap 없이 이 버전이 모르는
gap code만 있으면 `unknown`으로 따로 묶습니다. 추정 edge gap이 하나라도 있으면 `disclosed`입니다.

```bash
uv run tracegraph summarize tool-retry-failure traces/ -o motifs.json
```

각 group은 match 수와 trace 수를 따로 보여 주고, 직접 열어 볼 수 있는 대표 예시(artifact digest와
step id)를 최대 3개 붙입니다. 끝에 나오는 coverage는 항상 함께 보세요. 건너뛴 파일 수, match를
가렸을 수 있는 trace 수(기록된 인과 edge를 그대로 두고 판단), capture 기록이 없는 trace 수, 대체된 값에 기대서 group에서 뺀 match 수가
나옵니다. 이 숫자들은 비율이 아니고, group이 없다고 해서 문제가 없다는 뜻도 아닙니다. 같은
group이라고 원인이 같다는 뜻도 아닙니다. 현재 버전은 gap이 없는 preset만 받습니다. gap 구간의
경로는 match에 기록되지 않기 때문입니다.

## Phoenix trace를 한 명령으로 진단하기

Phoenix는 trace 화면과 평가를 담당하고, tracegraph는 그 trace에서 실패 인과관계와
반복 동작을 추가로 분석합니다. 먼저 공식 안내에 따라 LangGraph OpenInference 계측과
Phoenix CLI인 `px`를 설정합니다.

- [Phoenix LangGraph 계측](https://arize.com/docs/phoenix/integrations/python/langgraph/langgraph-tracing)
- [Phoenix CLI](https://arize.com/docs/phoenix/sdk-api-reference/typescript/arizeai-phoenix-cli)

`px` 1.0.4 이상이 PATH에 있고 Phoenix 인증이 설정돼 있다면 먼저 연결 상태를
확인하고, trace id 없이도 최근 실패를 진단할 수 있습니다.

```bash
uv run tracegraph phoenix doctor
uv run tracegraph phoenix diagnose
uv run tracegraph phoenix diagnose --project my-agent
uv run tracegraph phoenix diagnose <trace-id>
```

trace id를 생략하면 최근 20개 중 가장 최신 실패 trace를 선택합니다. 실패 trace가
없으면 그 사실을 알리고 가장 최신 정상 trace를 진단합니다. 특정 trace를 지정하면
최근 목록 조회 없이 해당 trace만 가져옵니다. Phoenix project를 명시할 때는
`--project`를 사용하고, endpoint와 인증정보는 `px` profile 또는 환경 변수에서
관리합니다. tracegraph는 API key를 인자로 받거나 출력하지 않습니다.

자동 retry 진단은 upstream producer가 기록한 `retry:` CHAIN marker만 신뢰합니다.
SyncMill의 명시적 retry telemetry는 이 계약을 기록하지만, 일반 OTLP 또는 LangGraph
checkpoint producer가 marker를 기록하지 않으면 반복된 tool 호출을 retry로 자동 표시하지
않습니다. 이 경우 `tracegraph query tool-repeat-failure-heuristic <artifact>`로 추론 신호를
직접 조회할 수 있습니다. 이 heuristic 결과는 governance review candidate로 내보낼 수
없습니다.

정상 실행을 명시적으로 비교하려면 baseline trace id를 넘깁니다. 진단 대상은 자동으로
고를 수 있지만 baseline은 의미가 같은 실행인지 추측하지 않고 항상 명시적으로 받습니다.

```bash
uv run tracegraph phoenix diagnose <failed-trace-id> --baseline <successful-trace-id>
```

재현 가능한 body-free 결과를 남기려면 다음 옵션을 사용합니다.

```bash
uv run tracegraph phoenix diagnose <trace-id> \
  --save-artifact safe-trace.json \
  --json-out analysis.json
```

Phoenix raw export에는 prompt와 output이 포함될 수 있지만 `phoenix diagnose`는 이를
메모리에서 바로 제거하며 raw 응답을 저장하지 않습니다. 조회는 annotation을 포함한
read-only `px trace list/get`만 사용하고 Phoenix 데이터를 수정하는 annotate, note,
delete 명령은 호출하지 않습니다. artifact와 report에는 구조
식별자, identifier 형태의 step 이름, kind/status/time, token, 명시적 cost, 평가의 name/label/score만
남습니다. 평가 name과 label도 step 이름처럼 identifier 형태일 때만 남기고, 자유 텍스트 label은
버립니다. name이 identifier 형태가 아닌 평가는 통째로 버립니다. prompt, message, tool 인자/결과, 검색 문서, raw error, 평가 explanation,
사용자·세션·프로젝트 식별자는 저장하지 않습니다.

Phoenix export는 parent 관계를 제공하지만 원래 OTLP span link는 복원하지 못합니다.
따라서 결과에 `parent_only`가 표시되며, 이는 “fan-in이 없다”가 아니라 “추가 원인이
export에서 유실됐을 수 있다”는 뜻입니다.

status가 UNSET이고 exception event가 없는 span도 경로마다 다르게 읽습니다(message나 type이
있는 exception event가 붙으면 두 경로 모두 `error`). `ingest-otlp`는 이를 `ok`로
기록합니다. UNSET은 OpenTelemetry의 기본 status이고 SyncMill도 성공 span을 UNSET으로 남기기
때문입니다. Phoenix 경로는 `unset`을 그대로 둡니다. trace status는 같지만 step status는
표시되는 곳마다 다르고, `ok` step을 요구하는 preset은 `unset` step에 맞지 않습니다. 그래서
UNSET으로 남은 agent 시도가 실패한 `gate:` tool의 직접 원인인 SyncMill 실행은
`ingest-otlp`에서는 `gate-failure-after-success`로 보고되고 Phoenix에서는 보고되지 않습니다.
baseline은 같은 경로로 읽은 실행과 비교하십시오. 섞으면 경로 때문에만 status가 다른 step이
behavior change(`ok`→`unset` 또는 그 반대)로 보고될 수 있습니다.

Phoenix에서 직접 내려받은 JSON도 사용할 수 있습니다.

```bash
uv run tracegraph ingest-phoenix --file phoenix-trace.json --out safe-trace.json
uv run tracegraph analyze phoenix-trace.json
px trace get <trace-id> --format raw --no-progress \
  | uv run tracegraph analyze -
```

## OTLP/OpenInference span export 사용하기

LangGraph checkpoint가 아니라 OTLP JSON 또는 Collector JSONL span export가 있다면
`analyze`에 바로 넘겨 진단할 수 있고, artifact로 보관하려면 `ingest-otlp`를 씁니다.

```bash
uv run tracegraph analyze otlp_trace.json
uv run tracegraph ingest-otlp --file otlp_trace.json --out otlp.json
uv run tracegraph inspect otlp.json
```

`analyze`는 입력을 형태로만 판별합니다. `schema_version`이 있으면 artifact, `resourceSpans`가
있으면 OTLP, `spans`(또는 최상위 `traces`/`data`)가 있으면 Phoenix입니다. 두 형태를 함께 가진
입력은 추측하지 않고 거절합니다. 단일 객체라면 각 형식을 명시적으로 읽는
`ingest-otlp`/`ingest-phoenix`를 안내하고, 리스트·JSONL·Phoenix envelope라면 한 형식의
레코드만 별도 파일로 추출하라고 안내합니다. 레코드가 유효한지는 adapter가 판정하므로 직접
진단과 명시적 ingest 명령이 받아들이는 입력은 같습니다. 직접 진단은 `ingest-otlp`와 같은 adapter 설정을 쓰므로 보고서가 artifact를 거친
결과와 바이트 단위로 같고, `--json-out`을 요청하지 않으면 파일을 쓰지 않습니다. OTLP artifact는
기본적으로 오류 문자열을 그대로 보존합니다(보고서는 `safe-v1`). `ingest-otlp --redact-errors`와
`ingest --redact-errors`는 오류 문자열을 artifact에 남기지 않습니다. 실패한 step은 `error` 상태를
유지하고 `unknown_fields`에 `error_msg`가 들어가므로, 메시지를 읽는 규칙(`timeout` preset)은 이를
"없음"이 아니라 "알 수 없음"으로 봅니다. 그래서 이렇게 만든 artifact의 보고서는 직접 진단과 다를 수
있습니다. 이름은 계속 기록됩니다. span·노드 이름은 받은 그대로이고, Claude Code 도구 step은
`tool_name` 속성 값입니다(아래 "Claude Code trace 읽기").

파일 안에 trace가 여러 개 있으면 `--trace`로 trace id를 지정합니다. 지정하지 않으면 발견된
trace id 목록과 함께 종료 코드 2로 끝납니다(전부 읽는 `ingest-otlp --out-dir`은 아래에 있습니다). artifact는 trace를 하나만 담으므로, artifact에
`--trace`(baseline이면 `--baseline-trace`)를 주면 그 artifact의 trace id와 같아야 합니다. 다르면
보고서나 artifact를 쓰지 않고 종료 코드 2로 끝납니다(`analyze`, `check`, `ingest-phoenix` 공통).

```bash
uv run tracegraph analyze otlp_trace.json --trace agent-trace-1
uv run tracegraph ingest-otlp --file otlp_trace.json --trace agent-trace-1 --out otlp.json
```

export에 든 trace를 전부 artifact로 만들려면 `--out-dir`에 전용 디렉터리를 줍니다.

```bash
uv run tracegraph ingest-otlp --file otlp_trace.json --out-dir runs/
```

trace마다 파일 하나를 쓰고, 같은 이름의 파일은 `--out`처럼 교체하며, 지우는 파일은 없습니다. 읽을 수 없는 trace는
id와 이유를 stderr에 알리고 나머지를 계속합니다. `--strict`를 붙이면 하나라도 읽을 수 없을 때 아무것도 쓰지 않고
exit 2로 끝납니다. export에 없는 parent를 가리키는 span이 있는 trace는 읽을 수 없는 trace로 빠집니다. 아직 실행
중인 trace가 그렇습니다. root span이 마지막에 오기 때문이며, 나중에 같은 명령을 다시 실행하면 됩니다. 다만
기다려도 해결되지 않는 경우가 있습니다. 한 표본(Mac 한 대, 약 32시간, trace 1,521개)에서 이렇게 거부된 57개 중
50개는 이미 끝난 턴이었고, root는 있는데 도구 span 하나가 끝내 export되지 않았습니다. `--allow-missing-parents`를
붙이면 그런 trace도 읽고, step이 빠졌다는 것을 기록합니다(아래 Claude Code 절). 전에 읽혔다가 이번에 읽을 수 없게 된 trace의 이전 artifact는 남고 `query`가 계속 읽으며, 명령이 이를 알려 줍니다.
`--redact-errors`를 새로 붙일 때는 새 디렉터리를 쓰세요. 남아 있던 artifact에는 오류 문자열이 그대로 있습니다.
같은 trace를 담은 파일이 다른 이름으로 함께 있으면 `query`와 `summarize`가 그 디렉터리를 거부합니다.

저장소의 샘플 OTLP 파일은 다음 명령으로 만들 수 있습니다.

```bash
uv run python examples/otlp_agent_trace.py
uv run tracegraph ingest-otlp --file otlp_trace.json --out otlp.json
```

OTLP 예제는 원인이 여러 개인 fan-in 구조를 포함하므로 `lossy-projection` 표시와
raw causal graph 기반 `explain`의 차이를 확인하기 좋습니다.

Phoenix와 tracegraph가 같은 실행을 받으면서 span link까지 보존해야 한다면
`examples/otel-collector-phoenix-tracegraph.yaml`의 이중 pipeline 예제를 사용합니다.
Phoenix pipeline은 정상 관찰 데이터를 받고, tracegraph pipeline은 body allowlist를
적용한 뒤 JSONL로 저장합니다. 이 allowlist는 OpenInference 속성만 남기고 `status.message`를
지우므로, 이 경로를 지난 Claude Code span은 `span.type`, `tool_name`, 토큰 수, `cost_usd`를 잃고
인식되지 않은 span처럼 읽힙니다. Claude Code에는 `examples/otel-collector-claude-code.yaml`을 쓰세요(아래 절).

### Claude Code trace 수집하기

내 컴퓨터에서 Claude Code trace를 모아 실패한 도구 호출을 찾는 순서입니다. 출력 예시와 각 단계의 이유는
[Claude Code quick start](claude-code-quick-start.md)(영문)에 있습니다. Docker, 이 저장소의 체크아웃,
tracegraph 0.12.0 이상이 필요합니다. macOS의 Docker Desktop에서 확인한 절차입니다.

**1. Collector를 켭니다.** Claude Code가 보내는 모든 span에는 이메일 주소와 계정·조직·세션 id가 들어
있습니다. 이 설정은 그것을 디스크에 쓰기 전에 버리고 tracegraph가 읽는 속성만 남깁니다. 저장소 루트에서
실행합니다.

```bash
export TRACES="$HOME/claude-code-traces/first"
mkdir -p -m 700 "$HOME/claude-code-traces" && mkdir -m 700 "$TRACES"
docker run -d --rm --name claude-code-traces \
  --user "$(id -u):$(id -g)" \
  -p 127.0.0.1:4318:4318 \
  -v "$PWD/examples/otel-collector-claude-code.yaml:/etc/otelcol-contrib/config.yaml:ro" \
  -v "$TRACES:/out" \
  otel/opentelemetry-collector-contrib:0.167.0
```

디렉터리를 먼저 만드세요. Collector가 쓰는 파일은 다른 사용자도 읽을 수 있는 권한이고, 디렉터리 권한이 접근을
막으므로 파일을 밖으로 옮기지 마세요. 이 포트는 암호를 묻지 않으므로 `127.0.0.1`을 지우지 마세요.

**2. 프롬프트 하나를 보냅니다.** 일부러 실패하는 명령을 하나 넣었습니다.

```bash
cat > "$TRACES/telemetry.json" <<'JSON'
{
  "env": {
    "CLAUDE_CODE_ENABLE_TELEMETRY": "1",
    "CLAUDE_CODE_ENHANCED_TELEMETRY_BETA": "1",
    "OTEL_TRACES_EXPORTER": "otlp",
    "OTEL_METRICS_EXPORTER": "none",
    "OTEL_LOGS_EXPORTER": "none",
    "OTEL_EXPORTER_OTLP_TRACES_PROTOCOL": "http/json",
    "OTEL_EXPORTER_OTLP_TRACES_ENDPOINT": "http://127.0.0.1:4318/v1/traces"
  }
}
JSON
env -u TRACEPARENT -u TRACESTATE \
  claude -p "Run exactly these two Bash commands, one after the other, each once: sh -c 'exit 3' and then echo done. Then stop." \
  --allowedTools Bash --settings "$TRACES/telemetry.json" < /dev/null
```

**3. 읽습니다.** `query`가 실패한 도구와 trace id를 알려 줍니다. `no matches`와 exit 1은 실패한 도구 호출을
찾지 못했다는 뜻입니다. 뒤에 경고가 나오면, 실패가 기록에서 빠졌을 수 있는 trace의 수입니다. 그 id로 `analyze`를 실행하면 보고서 마지막 줄에 복사해 쓸 `explain` 명령이 나옵니다.

```bash
tracegraph ingest-otlp --file "$TRACES/claude-code.otlp.jsonl" --out-dir "$TRACES/runs"
tracegraph query tool-failure "$TRACES/runs"
tracegraph analyze "$TRACES/runs/<trace-id>.json"
```

**4. 모든 세션에서 모으려면** `telemetry.json`의 `env` 안에 있는 항목을 `~/.claude/settings.json`의 `env`에 합칩니다. 이 설정을
읽는 모든 세션에 적용되며, 이미 열려 있는 세션은 다시 시작해야 합니다. 새로 쌓인 것을 보려면 `ingest-otlp`를
다시 실행합니다. 한 컴퓨터에서 하루 프롬프트 885개가 12 MB였고, `ingest-otlp`는 기본값으로 256 MiB를 넘는 파일을
거부합니다. 새 파일로 시작하려면 Collector를 멈추고 `TRACES`를 **새 디렉터리**로 바꿔 1번을 다시 실행하세요.
파일 이름만 바꾸고 같은 디렉터리에서 다시 켜면, Docker Desktop에서 Collector가 이름을 바꾼 옛 파일에 계속 쓰는
것이 관측됐습니다. 재부팅하면 Collector는 저절로 켜지지 않으며, 꺼져 있는 동안의 span은 사라지고,
그 포트를 연 다른 프로그램이 있으면 거르지 않은 span을 받습니다. 더 모으지 않을 때는 6번을 따르세요.

**5. 디스크에 남는 것**은 span 이름, id, 시각, 상태와 오류 문자열, 도구 이름, 토큰 수, 비용입니다. 확인한 파일에는
프롬프트, 명령, 도구 출력이 없었습니다. `--redact-errors`는 artifact에서만 오류 문자열을 빼고 Collector 파일은
바꾸지 않습니다. MCP 도구 이름에는 서버 이름이 들어 있으니 보고서를 공유하기 전에 확인하세요.

**6. 그만둘 때는 이 순서로 합니다.** Collector를 먼저 끄면 세션들이 거르지 않은 span을 그 포트로 계속 보내고,
다음에 그 포트를 여는 프로그램이 받게 됩니다.

1. `~/.claude/settings.json`의 `env`에 추가했던 키를 지웁니다.
2. 열려 있는 세션을 다시 시작합니다.
3. `docker stop claude-code-traces`
4. 필요 없어지면 `~/claude-code-traces` 아래에 만든 디렉터리를 지웁니다. artifact도 그 안에 있습니다.

### Claude Code trace 읽기

Claude Code는 자기 trace를 OTLP로 내보낼 수 있습니다(공식
[monitoring 문서](https://code.claude.com/docs/en/monitoring-usage)가 span을 설명하며 이 기능을
beta라고 부릅니다). `ingest-otlp`와 `analyze`는 그 span을 변환 없이 읽습니다.

| span | kind | step 이름 | 텔레메트리(span이 보냈을 때) |
|---|---|---|---|
| `claude_code.interaction` | `AGENT` | span 이름 | |
| `claude_code.llm_request` | `LLM` | span 이름 | `gen_ai.usage.input_tokens`·`gen_ai.usage.output_tokens`를 prompt·completion 토큰으로, 둘 다 읽히면 그 합을 total로, `cost_usd`를 USD 비용으로 |
| `claude_code.tool` | `CHAIN` | span 이름 | |
| `claude_code.tool.blocked_on_user` | `CHAIN` | span 이름 | |
| `claude_code.tool.execution` | `TOOL` | `tool_name` 속성 | |

이렇게 읽는 조건은 세 가지입니다. span 이름이 위 표에 있고, 문자열로 보낸 `span.type` 속성이
이름에서 `claude_code.`를 뺀 값과 같고, `openinference.span.kind`가 없어야 합니다.
`openinference.span.kind`와 마찬가지로 규약을 읽는 것이라, 어느 프로그램이 내보냈는지는 확인하지
않습니다. 그 밖의 span과 OpenInference kind를 선언한 span(값이 무엇이든)은 전과 같이 읽습니다.

토큰과 비용은 따로 고릅니다. 요청 span에 tracegraph가 읽는 OpenInference 토큰 속성 값이 하나라도
있으면 토큰은 그것만 읽고, OpenInference 비용 속성이나 `llm.cost.currency` 값이 있으면 비용은 그것만
읽습니다. 그래서 토큰 판독도 비용 판독도 두 규약을 섞지 않으며 `cost_usd`에 다른 속성의 통화를 붙이지
않습니다. 고른 속성만 봅니다. 고른 값이 왔는데 읽을 수 없으면 OpenInference와 같은 방식으로
공시하고(`otlp.unreadable_token_count`, `otlp.unreadable_total_cost`), 고르지 않은 값은 무시합니다.
Claude Code의 두 토큰 수는 OTLP 정수로, `cost_usd`는 OTLP 숫자로 와야 합니다. 다른 값 타입에 담긴 숫자 문자열, boolean,
64비트를 넘는 정수는 읽을 수 없는 값입니다. OpenInference 값은 다른 span에서와 같이 너그럽게 읽습니다.

이 텔레메트리 속성은 Claude Code 2.1.354가 보내는 것을 관측한 것입니다. 공식 문서는 `cost_usd`를
span이 아니라 요청 event의 속성으로 적고 있고, 실패한 요청에는 셋 다 없었으며, 측정한 요청에서 input
수는 캐시 토큰을 포함했습니다.

`analyze --baseline`은 두 경우에 토큰·비용 차이(delta)를 냅니다. 두 trace의 모든 step에 값이 있을 때, 또는
두 trace 모두 사용량이 모델 호출 step(`LLM`, `EMBEDDING`, `RERANKER`)에만 있고 그 step마다 값이 있을
때입니다. 토큰 합계는 부호 있는 64비트 안에 들어야 합니다. Claude Code trace는 두 번째 경우이므로, 값을 보내지 않은 실패 요청이 있으면 차이를 내지
않습니다. 다른 종류의 step에 토큰 수·비용·통화 중 하나라도 있으면 토큰과 비용 모두에 두 번째 경우를 적용하지
않습니다. 다른 곳의 사용량이 가려졌을 수 있을 때도 같습니다. 종류를 읽지 못했거나 `UNKNOWN`인 step, 빠졌을 수
있는 step, 버려진 토큰 수·세부 비용·통화가 있거나 아티팩트에 capture 기록이 없는 경우입니다. 두 번째 경우로만
나온 차이에는 양쪽에서 비교한 step 수를 알리는 경고가 붙습니다. 이 값은 기록된 값의 차이입니다. 한 step이 다른
step의 사용량을 되풀이해 보고하면 그 사용량은 두 번 세고, 자기 step이 없는 모델 호출은 보이지 않습니다. 두 경우
모두 비용 차이는 양쪽 통화가 알려져 있고 같으며 차이를 정확히 계산할 수 있어야 나옵니다.

어느 한쪽 trace에 step이 빠졌을 수 있다는 capture gap이나 이 버전이 모르는 gap이 있으면 `analyze --baseline`은 토큰·비용·시간·패턴 수의
차이를 내지 않습니다. 빠진 step 때문에 생긴 차이일 수 있기 때문입니다. 화면에는 `unavailable`로 나오고, JSON
보고서에서는 `metric_deltas`의 값이 모두 `null`, `pattern_count_deltas`가 빈 객체입니다. 빈 객체는 0이 아니라 알 수
없다는 뜻입니다. 구조와 동작 변화는 기록된 step만 비교해 계속 보여 줍니다. step이 실제로 빠졌다는 뜻인
`otlp.missing_span_parent`가 있으면 비교를 거부합니다.

Claude Code는 실패한 도구 호출을 execution span에 기록하고 바깥 호출 span(`claude_code.tool`)은
unset으로 둡니다. 그래서 execution span이 `TOOL` step이고, `tool-failure`·`summarize`·`check`는
실패한 호출을 그 도구 이름으로 셉니다. 실패한 요청은 status가 `error`인 `LLM` step입니다. status는
다른 span과 똑같이 span status와 exception event로만 정합니다. `tool_name`이 없거나 비어 있거나
문자열로 오지 않은 도구 step은 이름이 없고 `unknown_fields`에 `name`이 들어갑니다. 그런 step은 다른
step과 "같은 도구"가 될 수 없고, `summarize`는 그런 실패를 `unknown name`으로 묶으며, `check`는 그
실패를 총수에는 넣지만 어느 도구의 것인지 가리지 못합니다. 실패가 없는 실행과 비교하면
`failures-not-increased`가 FAIL이고(모두 알려진 baseline보다 실패가 많을 때도 같습니다), 실패 수가
같은 실행이나 자기 자신과 비교하면 `INSUFFICIENT_EVIDENCE`입니다. 다만 실패 수가 같아도 이름을 아는
도구의 실패가 모두 알려진 baseline보다 늘었으면 그것만으로 FAIL입니다.
preset은 이 step들도 다른 step처럼 kind와 이름으로 맞춥니다.

측정한 export의 모양과 거기서 따라 나오는 것:

- **edge가 containment입니다.** span parent 말고는 원인이 실려 있지 않아서 모든 edge의
  origin이 `span_parent_fallback`이고, `analyze`는 실패를 전파된 것으로 판정하지 않고
  각각 조사 후보로 냅니다. 터미널에서는 한 가지 경우만 한 항목으로 묶습니다. 요청이 실패하면 Claude
  Code는 그 요청을 감싼 interaction도 실패로 표시하므로, interaction을 요청 아래에 "also
  marked failed"로 보이고 step id와 `explain` 명령은 따로 남깁니다. interaction
  바로 안에 실패한 요청이 하나뿐이고, 그 요청에 기록된 원인이 이 포함 관계뿐이며, interaction에 오류
  메시지가 없을 때만 묶습니다(메시지가 있으면 별개의 실패일 수 있습니다). `--redact-errors`는
  메시지를 지우므로 그런 artifact에서는 메시지를 확인하지 않습니다. 이름과 kind로 맞추므로 같은 이름과
  kind를 가진 OpenInference span도 묶이지만, Phoenix 입력은 묶지 않습니다. JSON
  보고서에는 둘 다 primary로 남습니다. 패턴은 이 edge를 따라 다른 edge와 똑같이 맞습니다.
  `tool-retry-failure`에는 `retry:` 표식 step이 필요한데 이 export에는 없고, 반복
  heuristic은 한 도구의 호출이 서로 중첩된 경우에 맞을 수 있습니다.
- **span link가 다른 trace를 가리킵니다.** 요청 span마다 다른 trace의 span을 가리키는 link가
  있습니다. tracegraph는 그런 link에 원인을 기록하지 않고 ingest 때 알립니다
  (`otlp.foreign_trace_link`). 같은 trace 안에 있는 다른 span을 가리키는 link는 다른 span에서와 같이 원인입니다.
- **span이 export되지 않은 parent를 가리킬 수 있습니다.** Claude Code는 턴이 끝날 때
  `claude_code.interaction` span을 내보내는 것으로 관측됐고, 그 전에는 그 바로 아래 span들이 export에 없는
  parent를 가리킵니다. 그런데 위 표본에서는 그런 trace의 대부분이 끝난 턴이었습니다. 마지막 도구 호출에
  승인된 `claude_code.tool.blocked_on_user` span만 있고 `claude_code.tool` span과 execution span이 없어서,
  그 호출이 실행됐는지 trace로는 알 수 없습니다. Claude Code가 그 span을 빼는 이유는 확인되지 않았습니다.
  그런 span이 있는 trace는 전과 같이 불완전한 export로 거부되며, `ingest-otlp`·`analyze`·`check`에
  `--allow-missing-parents`를 주면 읽습니다. 다만 `parentSpanId`와 `parent_span_id`를
  둘 다 채운 span에서 `parentSpanId`가 가리키는 parent가 없으면 옵션을 줘도 거부합니다. 읽을 때는:
  - 그 span은 parent 없이 남습니다. 대신하는 edge를 만들지 않으므로, span link가 원인을 주지 않는 한 root
    옆에 따로 섭니다.
  - trace에 `otlp.missing_span_parent` gap이 그런 span 수만큼 기록되고,
    `inspect`·`explain`·`query --explain`·`analyze`와 incident memo가 step이 빠졌다고 알립니다. 어느 step이 parent를 잃었는지는 기록되지 않으며, duration은
    하한입니다. `diff`와, 매치가 없을 때의 `query`는 step이 빠졌을 수 있다고 알립니다.
  - `check`는 빠진 step이 바꿀 수 있는 모든 rule에 `INSUFFICIENT_EVIDENCE`를 냅니다.
  - `analyze --baseline`은 어느 한쪽에 이 gap이 있으면 비교를 거부하고(exit 2) `check`를 안내합니다.
  - `graph.node.parent_id`를 선언한 span이 하나라도 있는 trace는 그래도 거부됩니다. span이 빠진 상태에서는
    node id가 어느 span을 가리키는지 알 수 없기 때문입니다.
- **검토 후보는 fail-closed 그대로입니다.** 실패한 도구 step이 이제 `tool-failure`에 맞으므로, 그런
  실행에서 `export-review-candidates tool-failure`는 더 이상 빈 보고서를 내지 않습니다. trace에
  `syncmill.run_id`가 없으면 `has no run_id`로 종료 코드 2가 됩니다. run id가 있을 때는 `Bash`처럼
  이름은 있지만 `server::tool` 형태가 아닌 도구가 `without a server-qualified tool_key`로, 이름이 없는
  도구가 `an unnamed or non-TOOL endpoint`로 거부됩니다. 실패한 도구 호출이 없는 실행은 전처럼 빈
  보고서를 냅니다.

도구 step의 `tool_name`은 `--redact-errors`와 관계없이 받은 그대로 artifact에 저장되고,
`inspect`·`explain`·`query`·`diff`는 가리지 않고 출력합니다. MCP 도구라면 서버 이름이 들어
있습니다(`mcp__<server>__<tool>`). 보고서에는 `safe-v1`의 이름 규칙이 적용됩니다. ASCII 영문자·숫자와
`_.:/#@-`로 된 200자 이하의 이름은 그대로 남고(보통의 MCP 도구 이름이 여기에 해당합니다) 그 밖의
이름은 별칭으로 바뀝니다. 그러니 보고서를 공유하기 전에 도구 이름을 확인합니다. 호출의 나머지 두 span에 있는 `tool_name`은 읽지 않습니다.

이 판독이 생기기 전에 ingest한 artifact와 그 뒤에 ingest한 artifact는 같은 span을 다르게
기술하므로, 비교하기 전에 양쪽을 다시 ingest합니다. 도구 호출이 실패한 실행의 export 하나를 두
방식으로 읽어 잰 결과: `check` 규칙은 하나도 FAIL하지 않습니다. 열두 규칙 중 어느 쪽이
current이든 여덟 개가 PASS입니다.
`failures-not-increased`, `pattern-not-increased:tool-failure`, `pattern-not-increased:error`,
`topology-unchanged`는 양방향 모두 `INSUFFICIENT_EVIDENCE`입니다. 나머지 preset 규칙은
양방향 모두 PASS입니다.
`topology-unchanged:shape`는 PASS입니다. `diff`는 이름이 바뀐 execution step을 보고하고
(`--structure`는 보고하지 않습니다), `analyze --baseline`은 그 실행의 step 열 개를 한쪽에서 없어지고
다른 쪽에서 새로 생긴 것으로 보고하며 `tool-failure` 매치를 하나 더 셉니다.

## LadybugDB/Cypher 백엔드 사용하기

기본 분석은 pure Python in-memory 백엔드로 동작합니다. 선택 설치한 LadybugDB 백엔드는
패턴 검색과 원인 추적을 가속하는 선택 백엔드입니다.

```bash
uv sync --extra cypher
uv run tracegraph query tool-failure --backend ladybug A.json B.json
uv run tracegraph explain --backend ladybug A.json <step_id>
```

중요한 점은 JSON artifact가 항상 원본이라는 것입니다. LadybugDB DB는 다시 만들 수 있는
캐시/가속기이고, 분석 의미는 기본 백엔드와 같아야 합니다.

`query --backend ladybug`가 Cypher로 실행하는 패턴은 gap이 없고 predicate가 6개 이하인
패턴뿐입니다. 그 밖의 패턴(`tool-retry-failure-near`처럼 gap이 있는 preset 포함)은 pure
Python matcher로 실행하고, stderr에 `LadybugDB does not run patterns with a gap or more than 6
predicates` 안내를 출력합니다. 결과는 같습니다. gap이 있으면 LadybugDB가 그 범위 안의 인과
경로를 모두 열거하는데, step마다 원인이 여럿이면 경로 수가 지수적으로 늘기 때문입니다.

LadybugDB는 짝이 없는 서로게이트 문자(JSON `"\ud800"`)를 저장할 수 없습니다. step의 이름·id·`ts`·오류 메시지나 trace의 id·source kind에
이 문자가 있는 artifact는 거부하며(exit 2), 디렉터리 안에 하나만 있어도 건너뛰지 않고 명령 전체가
실패합니다. 기본 백엔드는 이런 artifact도 읽습니다.

## 리뷰 후보·인시던트 메모 내보내기

두 명령 모두 artifact를 읽기만 하고, 원본 대신 정해진 필드만 담은 파일을 새로 씁니다.

```bash
# 거버넌스 검토 후보 (일치하는 경우가 없어도 정상 보고서입니다)
uv run tracegraph export-review-candidates tool-retry-failure traces/ -o candidates.json

# 장기 기억 저장소용 인시던트 사후 분석 메모 (Markdown)
uv run tracegraph export-incident-memo A.json -o incident.md
```

`export-review-candidates`는 후보마다 `run_id`, `pattern_id`, `pattern_version`,
`tool_key`, `artifact_digest` 다섯 필드만 씁니다. `run_id`가 없거나 도구 이름이
`server::tool` 형태가 아닌 artifact가 하나라도 일치하면 전체를 실패시키고 기존 출력
파일을 건드리지 않습니다.

`export-incident-memo`는 `safe-v1` 보고서보다 더 좁습니다. step 이름, 오류 메시지,
평가 label을 쓰지 않고, step은 `step_<번호>_<종류>` 별칭으로, run id는 잘린 SHA-256
`run_digest`로만 나타냅니다. 나머지는 trace 상태, causal fidelity, step·오류 수, 프리셋
패턴 id와 버전, edge origin, fidelity 공시 같은 구조 메타데이터입니다. 포함 관계만 보여 주는 edge나 출처를 모르는 edge는
"caused by"가 아니라 "preceded by"로 적습니다. 메모에는 입력 artifact 파일 바이트의
SHA-256이 함께 기록됩니다.

## 자주 헷갈리는 개념

### artifact

`ingest`나 `ingest-otlp`가 만드는 JSON 파일입니다. tracegraph의 시스템 오브
레코드입니다. 다른 저장소 백엔드는 이 파일에서 다시 만들 수 있어야 합니다.

### raw causal graph

기록된 인과관계를 모두 보존하는 graph입니다. 한 step에 원인이 여러 개면 여러 개를
그대로 둡니다. `explain`과 `query`는 이 계층을 봅니다.

"기록된"은 ingest adapter가 만든 edge라는 뜻이고, 원본이 직접 선언한 관계와 항상 같지는
않습니다. adapter가 재구성하는 edge가 있습니다. OTLP와 Phoenix는 같은 node가 여러 번 실행되면
시작 시각이나 시작 순서로 그중 하나를 부모로 고르고, 고르지 못하면 `parentSpanId`를 씁니다.
LangGraph는 subgraph에서 돌아오는 edge를, 부모 그래프가 이어지기 전에 그 subgraph 호출이 쓴 마지막
checkpoint로 잇습니다.
빠지는 edge도 있습니다. trace 안의 span을 가리키지 못하는 OTLP span link, 그리고 부모만 읽는
Phoenix export의 link 전부입니다. 알려진 한계 일부는 trace 단위(`trace.capture`의 gap,
`causal_fidelity`, `links_preserved`)나 edge 단위(`origin`, 예: LangGraph 복귀 edge의
`checkpoint_subgraph_return`)로 기록되며, gap 목록이 비어 있다고 수집이 완전하다는 뜻은 아닙니다.
`analyze`는 이 edge를 선언된 원인으로 보고, derived tree에서도 선언된 checkpoint 부모와 같은 순위입니다.
subgraph를 시작한 checkpoint에서 호출자가 쓴 checkpoint(`update_state`, replay fork)는
`versions_seen`에 subgraph 노드의 task를 적용한 흔적이 있을 때만 이렇게 이어집니다. 그래서 다른
노드로 고친 update나 replay는 선언된 부모를 그대로 쓰고, 끝난 subgraph의 출력을 적용하는
`update_state(..., as_node=END)`나 continuation의 복사본은 subgraph로 돌아옵니다. checkpoint가 보여
주지 못하는 경우에는 여전히 틀릴 수 있습니다. subgraph 노드 자신으로 한 `update_state`(metadata에
`as_node`가 남지 않음), subgraph 자체가 interrupt된 동안 `as_node=END`로 task를 정리한 경우, 그
checkpoint에 새 입력을 넣은 경우, `Send`나 adapter가 task id를 다시 계산하지 못하는 노드(일반 채널로
실행되는 노드, 일부 barrier 구성) 주변의 time travel, 그리고
subgraph가 끝난 뒤 부모 그래프가 이어지기 전에 쓰인 subgraph checkpoint(실행 중인 노드가 자기
subgraph를 고친 경우, 형제 task가 interrupt된 동안 밖에서 끝난 subgraph를 `update_state`한 경우)입니다.
persistent subgraph(`compile(checkpointer=True)`)는 부모 그래프가 여러 번 실행되어도 namespace 하나를
계속 쓰며, 각 실행은 checkpoint의 `metadata.parents`에 기록된 launcher로 구분합니다. 이전 실행의
checkpoint를 호출자가 고치면 그 수정은 진행 중인 실행에 속합니다. subgraph는 namespace의 최신
checkpoint에서 이어지기 때문입니다. continuation의 `__copy__`는 앞선 checkpoint가 적용한 출력을 담지만,
그것이 어느 것인지는 기록되지 않습니다. 그 launcher에서 앞서 쓰인 checkpoint들이 복사본 직전의 subgraph
checkpoint와 다른 곳으로 돌아왔다면(그 사이에 subgraph checkpoint를 고쳤거나 launcher를 두 번 resume한
경우), 복사본은 그 돌아오는 edge 없이 선언된 부모를 유지하고 `langgraph.ambiguous_subgraph_return` gap이
기록됩니다. 그러면 `check`의 여러 step에 걸친 path 규칙과 topology 규칙은 증거 부족으로 판정합니다. launcher에서 쓴
`update_state`는 고쳐졌든 아니든 그 직전의 subgraph checkpoint로 돌아옵니다. 또 launcher 자체를 고친 뒤 interrupt된 실행을 subgraph의 `update_state`로 끝내면,
continuation은 고친 launcher를 부모로 두고 subgraph로 돌아오지 않습니다.

### derived tree

사람이 보기 좋고 구조 비교가 쉬운 단일 부모 트리입니다. 원인이 여러 개인 step은
하나의 부모만 고르므로 정보가 줄어들 수 있습니다. 이런 step에는
`projection_lossy=True`가 붙습니다. 이 표시는 기록된 부모가 둘 이상이라 트리에서 빠진 것이
있다는 뜻이며, 기록된 edge가 얼마나 정확한지(수집 충실도)는 말해 주지 않습니다.

### interrupt step

LangGraph 노드가 `interrupt()`로 멈춘 뒤 resume도 결과도 기록되지 않았다면, thread의 가장
최근 root checkpoint 아래에 source가 `interrupt`이고 status가 `unset`인 step이 생깁니다.
이 step은 "기록된 이력 안에서 멈춘 채 끝났다"는 뜻이며, 지금 LangGraph가 이 task를 재개할
것이라는 뜻은 아닙니다. interrupt와 함께 resume이나 오류가 기록되었는데 결과가 없으면
checkpoint만으로는 아직 멈춰 있는지 알 수 없으므로 step을 만들지 않고 ingest 때 공시합니다.
recursion limit, 프로세스 종료, `interrupt_before`/`interrupt_after` breakpoint처럼 예약된
task가 아무것도 기록하지 않은 경우는 그래프 없이는 보고되지 않습니다(아래 scheduled step).
그래프 없이 수집하면 `ingest`가 stderr에 이 사실을 알리는 `note:`를 출력합니다. `analyze`도
그래프를 기록하지 않은 LangGraph trace에 대해 같은 내용을 경고로 덧붙입니다. 이렇게 멈춘
실행은 끝까지 실행된 실행과 같은 모습으로 읽힐 수 있기 때문입니다.
interrupt step이 있는 artifact는 `schema_version` 5를 선언하므로 0.3.1 이하 버전은 이 파일을
읽지 않습니다.

### scheduled step

`ingest`에 thread를 쓴 컴파일된 그래프를 `--graph`로 넘기면, 예약됐지만 아무것도 기록하지
않은 task를 보고합니다.

```bash
uv run tracegraph ingest --sqlite trace.db --thread A --out A.json --graph path/to/agent.py:graph
uv run tracegraph ingest --sqlite trace.db --thread A --out A.json --graph pkg.module:graph
```

LangGraph의 `get_state`가 그 그래프로 thread의 가장 최근 root checkpoint에서 예약하는 task를
알려 주고, 그중 그 checkpoint에 write가 하나도 없는 task가 source `scheduled`, status `unset`인
step이 됩니다. 끝났는지·실패했는지·멈췄는지는 여전히 checkpoint의 write로 판정하므로 `task`나
`interrupt` step과 겹치지 않습니다. 실행 도중 죽은 task도 아무것도 기록하지 않으므로, 이 step은
"시작하지 않았다"는 뜻이 아닙니다.

- **결과는 넘긴 그래프에 대한 답입니다.** 다른 그래프는 같은 checkpoint에서 다른 task를 예약할
  수 있고, checkpoint 하나로는 어느 그래프가 썼는지 증명할 수 없습니다. 그래서 artifact에
  그래프의 구조 지문(`trace.schedule_graph`)을 남깁니다. 예약된 task가 없어도 남기므로 그래프로
  확인한 artifact와 확인하지 않은 artifact가 구분됩니다.
- **공시만 하는 경우:** 그 checkpoint에 저장됐지만 아직 적용되지 않은 `Command(goto=...)` 입력과,
  그래프에 없는 노드로 가는 `Send` packet은 LangGraph 자신의 답에서 빠지므로 ingest 때 경고로
  알립니다. 반대로 resume해도 시작되지 않을 task(예: 노드가 없는 join 뒤의 노드)가 그 답에 들어 있기도 합니다.
  이런 task는 step으로 만들지 않고 `langgraph.untriggered_task` gap으로 개수만 남깁니다.
- **코드가 실행됩니다.** 모듈을 import하므로 top-level 코드가 돌고, checkpoint를 읽는 동안 그래프의
  state callback(schema mapper·validator, reducer, custom channel, managed value, cache-key 함수)이
  실행됩니다. 노드는 실행되지 않습니다. `--graph`를 직접 줄 때만 쓰며 추론하지 않습니다.
- `--graph`로 새로 읽은 artifact는 남은 task 수(`schedule_graph.pending_tasks`, 기록을 남긴 task도 포함)를
  담고 `schema_version` 10을 선언하므로 0.12.0 이하 버전이 읽지 않습니다. 수를 기록하지 않는 그래프·thread는
  예전처럼 7(또는 9)입니다. trace status는 그대로입니다.

### trace status와 기록된 task 표식

trace status는 "기록된 step 중 실패한 것이 있는가"이고, 실행이 끝났는지는 말하지 않습니다.
그래서 `interrupt()`로 멈춘 run이나 recursion limit으로 멈춘 run도 실패한 step이 없으면 `ok`입니다. 대신 `analyze`는
경고로(`--json-out`의 `warnings`에도), `export-incident-memo`는 Summary의 한 줄로 기록된 task
표식(recorded task markers)을 보여 줍니다.

```
current: recorded task markers: 1 interrupted · 1 scheduled; trace status reports whether a recorded step failed, not whether the run completed.
```

- `interrupted`는 interrupt step, `scheduled`는 scheduled step의 개수이고, `undecided interrupt`는
  resume이나 오류와 함께 기록됐지만 결과는 없는 interrupt의 개수입니다. 이런 task에는 interrupt·scheduled step이
  생기지 않으므로 `langgraph.undecided_interrupt` capture gap에서 셉니다(오류 step은 남을 수 있습니다). 한 task가 두 번 세어지지 않습니다. `inspect`는 앞의 두 개만 보여 줍니다.
- **표식은 기록이지 완료 여부가 아닙니다.** 가장 최근 root checkpoint가 기록한 것을 root task
  단위로 셉니다. checkpoint를 남기지 않고 끝난 수정된 그래프 뒤에도 interrupt 기록은 남고,
  resume된 subgraph가 부모의 기록을 남길 수 있으며, 안쪽 task 여러 개가 멈춰도 subgraph task
  하나로 셉니다. `scheduled`는 넘긴 그래프에 대한 답입니다.
- 형식이 맞지 않는 pending write는 무시되고 공시되므로 표식을 가릴 수 있습니다. `--graph`를 주면
  적용되지 않은 `Command(goto=...)` 입력과 그래프에 없는 노드로 가는 `Send` packet은 scheduled로
  세지 않고 공시합니다.
- 실패도 interrupt도 기록하지 않은 정지(root 그래프의 recursion limit, 프로세스 종료, static
  breakpoint)는 `--graph` 없이는 표식이 없습니다.
- `check` 규칙 중 완료 여부를 판정하는 것은 `run-complete`뿐이며, 이 표식이 아니라 LangGraph가 나열한 task 수를
  봅니다.

### 수집 provenance (capture)

새로 ingest한 artifact는 adapter가 관측하지 못한 것을 함께 기록하고 `schema_version` 7을
선언합니다(origin이 `graph_parent_heuristic`인 edge가 있으면 8, `checkpoint_subgraph_return`인 edge가
있으면 9, `pending_tasks`를 기록하면 10, 아래 참조). 그 이전 릴리스가 만든 artifact는 읽고 다시 저장해도 이전 릴리스가 쓰던 그대로입니다
(v2–v6은 바이트까지 같고, v1은 지금처럼 v2로 migration됩니다). provenance가 새로 붙지는 않습니다.

- `trace.capture.gaps`: ingest 경고 하나마다 고정 코드와 개수가 남습니다. 읽을 때는 형식에 맞는
  코드라면 처음 보는 코드도 그대로 보존합니다(예:
  `langgraph.malformed_pending_writes`, `otlp.graph_parent_by_timing`). 경고 문장은 지금처럼
  stderr에만 나가고, 코드에는 checkpoint id·task id·producer 값이 들어가지 않습니다. 놓친 것이
  없으면 `{"gaps": []}`로 남으므로 "기록했고 공시할 것이 없었음"과 "기록하지 않음"이
  구분됩니다. step 하나의 값을 대신 채운 경우는 gap이 아니라 아래 `unknown_fields`에 남습니다.
- `steps[].unknown_fields`: adapter가 값을 대신 채운 필드입니다. `kind`·`name`(인식되는
  OpenInference kind도 없고 Claude Code 규약도 따르지 않는 span, 쓸 수 있는 이름이 없는 span,
  `tool_name`을 읽을 수 없는 Claude Code 도구 step, 식별자 형태가 아니라 버려진 Phoenix 이름, 귀속하지 못한 LangGraph task), `error_msg`(OTLP의 `"error"` 대체 문구, 보관하지 않은 메시지,
  LangGraph의 "직렬화되지 않은 예외" 표시)가 있습니다.
- LangGraph checkpoint는 자기를 쓴 노드를 기록하지 않습니다. 이름은 부모 checkpoint의 routing
  채널에서 추론하므로(병렬이면 여러 후보 중 첫 번째, `Send`·update면 없음) input checkpoint와 그
  입력을 적용하는 loop checkpoint를 뺀 모든 checkpoint step에 이름이 있든 없든 `kind`·`name`이
  표시됩니다. 표시된 이름은 화면용으로 그대로 남습니다. LangGraph task id로 이름을 확인한
  task·interrupt·scheduled step은 표시하지 않습니다.
- OTLP의 `graph.node.parent_id`를 시작 시각으로 골랐거나 따르지 못하고 `parentSpanId`를 쓴
  경우에도 gap으로 남고, stderr 경고가 새로 한 줄 나옵니다. Phoenix export에서 그 span과 후보가 모두
  10^17보다 작은 숫자로 시작하면(단위를 알 수 없어 시각으로는 읽지 않는 값), 그 숫자의 순서로 가장
  가까운 앞 후보를 고르고 같은 `otlp.graph_parent_by_timing` gap에 셉니다. export 전체가 한 단위를
  쓴다고 가정한다는 경고가 따로 한 줄 나옵니다. 이렇게 고른 edge의 origin은 `graph_parent`가 아니라
  `graph_parent_heuristic`이고(그 artifact는 `schema_version` 8), `analyze`는 primary/propagated를
  나눌 때 이 edge를 선언된 원인으로 보지 않습니다. 그 span이 고른 부모를 link로도 가리키면 선언된
  것으로 보아 `graph_parent`로 남기고 gap에 세지 않습니다. 이전 릴리스가 만든 artifact는 어느
  edge를 골랐는지 기록이 없으므로 지금까지처럼 읽습니다.
- LangGraph 오류 채널이 이미 오류를 담고 있는데 노드가 그 채널을 다시 쓰면
  `langgraph.rewritten_error_channel` gap이 됩니다. 다시 실패한 것인지, state 전체를 돌려주는 노드가
  값을 넘긴 것인지(reducer가 있으면 이때도 값이 바뀝니다) checkpoint만으로는 구분할 수 없어서
  실패로 기록하지 않습니다. `check`는 이 gap이 있는 쪽의 개수 규칙을 한쪽으로만 판정하고, 성공을
  조건으로 하는 pattern(`gate-failure-after-success` 등)은 어느 쪽에 gap이 있든 판정 불가로 둡니다.
  topology 규칙은 영향을 받지 않습니다. 모든 시도를 기록하려면 재시도 전에 오류 키를 비우세요
  (`{"error": None}`). 다만 채널에 reducer가 있으면 `None`으로 비워지는지는 그 reducer에 달려
  있습니다.
- OTLP span link 중 원인으로 기록하지 못한 것도 종류별로 gap이 됩니다. 이 trace를 가리키지만
  export에 없는 span을 가리키는 link는 `otlp.unresolved_span_link`, trace를 지정하지 않은 link는
  `otlp.unscoped_span_link`, 다른 trace를 가리키는 link는 `otlp.foreign_trace_link`입니다. 앞의
  두 개는 이 trace의 span이 export에서 빠졌을 수 있다는 뜻이라 `check`에서 step이 빠졌을 수 있는
  gap과 똑같이 다룹니다. `--allow-missing-parents`로 읽은 trace의 `otlp.missing_span_parent`도
  같습니다. trace를 넘는 원인은 어차피 비교하지 않으므로 `otlp.foreign_trace_link`는 판정에
  영향을 주지 않습니다.
- 새로 ingest한 artifact의 digest와, 그것으로 만든 분석 보고서·incident memo의 digest가
  바뀝니다. 보고서·memo 형식, 그 밖의 CLI 출력, exit code는 그대로입니다.

### step id

각 실행 단계의 고유 id입니다. `explain`에는 전체 id 또는 유일하게 구분되는 suffix를
넣을 수 있습니다.

## 외부 실행 근거 연결

Toolgraph preflight를 함께 계측하는 경우 `toolgraph.preflight.artifact_digest`,
`toolgraph.graph_generation`, `toolgraph.preflight.verdict`를 한 묶음으로 기록합니다.
tracegraph는 이를 외부 판정 근거로
보존하지만 실패 원인 edge로 승격하지 않습니다. 실행 결과나 patch는 본문이나 로컬
경로 대신 `syncmill.artifact_digest=sha256:...`만 기록합니다.

SyncMill exporter는 선택 기능이며 비활성 상태에서는 no-op이어야 합니다. Collector나
파일 exporter가 실패해도 agent 실행 결과를 실패로 바꾸지 않는 reference 구현은
`examples/syncmill_instrumentation_contract.py`에서 확인할 수 있습니다.

## 문제 해결

### `validate`가 실패합니다

artifact가 tracegraph의 canonical form과 다르다는 뜻입니다. 손으로 JSON을 수정했거나
다른 버전/도구가 일부 edge를 누락했을 수 있습니다. 가능한 경우 원본 checkpoint나
OTLP export에서 다시 `ingest`하세요.

### `query`가 exit code 1로 끝납니다

에러가 아니라 "매치가 없다"는 의미입니다. CI에서 "특정 실패 패턴이 없어야 한다"는
조건을 확인할 때 이 동작을 활용할 수 있습니다.

다만 `no matches`는 기록된 것 안에 없다는 뜻입니다. 매치가 하나도 없을 때, 보이지 않는 매치가 있을 수 있는
trace가 있으면 그 수를 stderr로 알립니다. step이나 실패가 빠졌을 수 있거나, 패턴이 읽는 값을 알 수 없는
경우입니다(예: `--redact-errors`로 읽은 trace에 `timeout`). exit code는 그대로 1입니다. 매치가 하나라도 있으면
나머지 trace에 대해서는 알리지 않습니다. 기록된 step 사이의 원인 edge에 관한 gap(예:
`otlp.graph_parent_fallback`)은 매치가 없을 때도 알리지 않습니다. 이런 점까지 판정에 넣으려면 `check`를 쓰세요.

### `--backend ladybug`가 동작하지 않습니다

선택 dependency가 설치되지 않았을 가능성이 큽니다.

```bash
uv sync --extra cypher
```

그래도 안 되면 기본 백엔드로 먼저 같은 artifact가 분석되는지 확인하세요.

```bash
uv run tracegraph query tool-failure A.json B.json
```

## 추천 학습 순서

`examples/getting_started_ko.ipynb`의 저장된 CLI 출력은 이전 버전입니다.
현재는 `analyze` 출력의 `Next investigation steps`에 있는 `explain` 명령을 복사해 사용하세요.
`step_id:` 줄은 표시용 JSON 문자열이며 셸용 인용이 아닙니다. 이를 명령에 그대로 붙이면
`$HOME` 같은 문자열이 셸에서 확장될 수 있으므로, 인자가 안전하게 인용된 안내 명령을 사용하세요.

1. `examples/tiny_agent.py`로 `A.json`, `B.json`을 만든다.
2. `inspect A.json`으로 에러 step을 찾는다.
3. `explain A.json <step_id>`로 실패 원인을 따라간다.
4. `analyze A.json --baseline B.json`으로 자동 진단과 동작 차이를 본다.
5. `diff A.json B.json`으로 정상 실행과 실패 실행의 구조 차이를 본다.
6. `query tool-failure A.json B.json`으로 여러 trace 검색을 해 본다.
7. Phoenix trace id로 `phoenix diagnose`를 실행한다.
8. `examples/otlp_agent_trace.py`로 fan-in 예제를 만들고 `lossy-projection`을 확인한다.
