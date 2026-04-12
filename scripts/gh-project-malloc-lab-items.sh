#!/usr/bin/env bash
# CSAPP Malloc Lab — README + traces/README 순서로 GitHub Project(사용자 #8)에 드래프트 이슈 추가
# 사용 전: gh auth login -h github.com -s project
# 대상: https://github.com/users/nicewei77-lang/projects/8/views/1

set -euo pipefail

OWNER="nicewei77-lang"
PROJ="8"

add_item() {
  local title="$1"
  local body="$2"
  gh project item-create "$PROJ" --owner "$OWNER" --title "$title" --body "$body"
}

# 통일 본문: ### 출처 / ### 핵심 / ### 실행·참고 (해당 시)

add_item "[CSAPP Malloc Lab] 01 — 핸드아웃: 수정 파일과 역할" "$(cat <<'MD'
### 출처
- `malloc-lab/README.md` — **Main Files**

### 핵심
- 제출·수정 대상은 **`mm.c`** (및 인터페이스 `mm.h`)뿐이다.
- `mdriver.c`는 채점·테스트용 드라이버이며, `short{1,2}-bal.rep`는 시작용 아주 작은 트레이스다.
- `Makefile`로 드라이버를 빌드한다.

### 실행·참고
- 나머지 지원 파일(`memlib`, `config.h`, 타이머 관련 등)은 드라이버·힙 모델용이며 핸드아웃 설명을 따른다.
MD
)"

add_item "[CSAPP Malloc Lab] 02 — 빌드: make로 mdriver 만들기" "$(cat <<'MD'
### 출처
- `malloc-lab/README.md` — **Building and running the driver**

### 핵심
- 셸에서 **`make`**로 드라이버를 빌드한다.

### 실행·참고
```bash
make
```
MD
)"

add_item "[CSAPP Malloc Lab] 03 — 실행: 짧은 트레이스로 mdriver 검증 (-V)" "$(cat <<'MD'
### 출처
- `malloc-lab/README.md` — **Building and running the driver**

### 핵심
- 아주 작은 트레이스로 동작을 확인할 때 **`mdriver -V -f short1-bal.rep`**를 사용한다.
- **`-V`**는 추적·요약 정보를 출력한다.

### 실행·참고
```bash
mdriver -V -f short1-bal.rep
```
- 시작용으로 `short2-bal.rep`도 함께 참고한다.
MD
)"

add_item "[CSAPP Malloc Lab] 04 — 참고: mdriver 플래그 목록 (-h)" "$(cat <<'MD'
### 출처
- `malloc-lab/README.md` — **Building and running the driver**

### 핵심
- 드라이버 옵션 전체는 **`mdriver -h`**로 확인한다.

### 실행·참고
```bash
mdriver -h
```
MD
)"

add_item "[CSAPP Malloc Lab] 05 — Traces: 디렉터리 파일 역할" "$(cat <<'MD'
### 출처
- `malloc-lab/traces/README` — **§1. Files**

### 핵심
- **`*.rep`**: 원본 트레이스.
- **`*-bal.rep`**: 원본의 **balanced** 버전(각 allocate에 대응하는 free가 있음).
- **`gen_XXX.pl`**: `*.rep` 생성용 Perl 스크립트.
- **`checktrace.pl`**: 일관성 검사 및 balanced 버전 출력.
- **`Makefile`**: 트레이스 생성·빌드.

### 실행·참고
- balanced 트레이스 정의는 README의 Note와 §3 형식 설명을 함께 본다.
MD
)"

add_item "[CSAPP Malloc Lab] 06 — Traces: make로 트레이스 재생성" "$(cat <<'MD'
### 출처
- `malloc-lab/traces/README` — **§2. Building the traces**

### 핵심
- 트레이스를 처음부터 다시 만들려면 **`traces` 디렉터리에서 `make`**를 실행한다.

### 실행·참고
```bash
cd malloc-lab/traces && make
```
MD
)"

add_item "[CSAPP Malloc Lab] 07 — Traces: .rep 파일 형식 (헤더 + a/r/f)" "$(cat <<'MD'
### 출처
- `malloc-lab/traces/README` — **§3. Trace file format**

### 핵심
- ASCII 파일. 맨 앞 **4줄 헤더**:
  - suggested heap size (미사용)
  - `num_ids`
  - `num_ops`
  - weight (미사용)
- 이후 **`num_ops`줄**: 요청 한 줄씩.
  - **`a <id> <bytes>`** — `malloc`
  - **`r <id> <bytes>`** — `realloc`
  - **`f <id>`** — `free`

### 실행·참고
- README에 있는 8줄짜리 예제 트레이스로 헤더·명령 대응을 확인한다.
MD
)"

add_item "[CSAPP Malloc Lab] 08 — Trace: short{1,2}-bal.rep" "$(cat <<'MD'
### 출처
- `malloc-lab/traces/README` — **§4. Description of traces** (첫 항목)

### 핵심
- **아주 작은 합성 트레이스**로 디버깅에 쓴다.

### 실행·참고
- 상위 README의 `mdriver -V -f short1-bal.rep`와 연계해 본다.
MD
)"

add_item "[CSAPP Malloc Lab] 09 — Trace: amptjp, cccp, cp-decl, expr" "$(cat <<'MD'
### 출처
- `malloc-lab/traces/README` — **§4. Description of traces**

### 핵심
- **`{amptjp,cccp,cp-decl,expr}-bal.rep`**: **실제 프로그램**에서 생성된 트레이스다.

### 실행·참고
- 실제 워크로드에 가까운 패턴으로 allocator 동작을 점검한다.
MD
)"

add_item "[CSAPP Malloc Lab] 10 — Trace: binary, binary2" "$(cat <<'MD'
### 출처
- `malloc-lab/traces/README` — **§4. Description of traces**

### 핵심
- **작은 덩어리와 큰 덩어리를 번갈아** 할당하는 패턴이다.
- 작은 크기(16 또는 64)는 **2의 거듭제곱**, 큰 쪽(112 또는 448)은 **2의 거듭제곱이 아니게** 잡혀 **buddy 계열에 불리**하다.
- 단순한 전략도 first-fit 등으로 이 시나리오에서 나을 수 있다고 설명한다.

### 실행·참고
- `binary-bal.rep`, `binary2-bal.rep` 등 balanced 버전으로 평가된다.
MD
)"

add_item "[CSAPP Malloc Lab] 11 — Trace: coalescing" "$(cat <<'MD'
### 출처
- `malloc-lab/traces/README` — **§4. Description of traces**

### 핵심
- 같은 크기(4095) 블록 두 개를 반복 할당·해제한 뒤, **2배 크기(8190)** 블록을 바로 할당·해제한다.
- **인접 free 블록 병합(coalescing)**과 “메모리를 실제로 돌려주는지”를 본다.
- 헤더/풋터 오버헤드가 작은 **트리·분리 적합(segregated fit)** 계열에 유리한 크기 선택이라고 설명한다.

### 실행·참고
- `coalescing-bal.rep`로 검증한다.
MD
)"

add_item "[CSAPP Malloc Lab] 12 — Trace: random, random2" "$(cat <<'MD'
### 출처
- `malloc-lab/traces/README` — **§4. Description of traces**

### 핵심
- **무작위 할당·해제**로 알고리즘 **정확성**과 **강건성**을 시험한다.

### 실행·참고
- `random-bal.rep`, `random2-bal.rep` 등을 사용한다.
MD
)"

add_item "[CSAPP Malloc Lab] 13 — Trace: realloc, realloc2" "$(cat <<'MD'
### 출처
- `malloc-lab/traces/README` — **§4. Description of traces**

### 핵심
- **이전에 할당한 블록을 realloc**하는 요청이 **다른 할당**과 섞여 있다.
- **내부 단편화**와 naive한 realloc(항상 새 블록만 잡는 구현)이 불리할 수 있음을 시험한다.

### 실행·참고
- `realloc-bal.rep`, `realloc2-bal.rep`로 확인한다.
MD
)"

echo "Done. Added 13 draft items to project #$PROJ ($OWNER)."
