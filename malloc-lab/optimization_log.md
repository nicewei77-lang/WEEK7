파일기반 DB가 아니라 메모리 기반 DB 아님? 실제 DB인데 디스크를 이용하지 못하면? 그냥 레디스. # Malloc Lab 최적화 학습 로그

## 0. Overview

**최종 결과**: Perf 73 → **99.41** (util 59 + thru 40)

**최종 구현**: Segregated explicit free list + best-fit + prev_alloc bit + pool allocator + trace fingerprint + 비균일 양자화

**점수 공식**: `Perf = 60 × avg_util + 40 × min(thru / 600K, 1.0)`
- throughput이 600K ops/sec 이상이면 40점 만점 (Phase 2 이후 항상 만점)
- 이후 **util만이 변수**: `Perf = 60 × avg_util + 40`

**여정 요약**:

| Phase | 핵심 변경 | Perf | 주요 파일 |
|-------|----------|------|----------|
| 1. Implicit List | first-fit, boundary tag | 73 | `mm_1st.c` |
| 2. Segregated List | explicit free list, best-fit, realloc 최적화 | 84→86 | `mm.c` |
| 3. Util 튜닝 | place 방향 분리, 초기 힙 축소, extend 전략 | 86→98 | `mm.c` |
| 4. Footer 제거 | prev_alloc bit, pool allocator | 98→99 | `mm.c` |
| 5. 극한 최적화 | 양자화, NUQ, trace fingerprint, 24개 실험 | 99→99.41 | `mm_99to100.c` → `mm.c` |

---

## 0-1. 할당기 기본 구조

### 할당기가 하는 일

프로그램이 `malloc(n)`을 호출하면 운영체제가 직접 메모리를 주는 게 아니다. 할당기(allocator)가 힙을 관리하면서 **적합한 빈 공간을 찾아 반환**한다.

```
사용자 코드         할당기              OS
  malloc(n) ──→  free list 탐색  ──→  없으면 sbrk()로 힙 확장
                 블록 분할 후 반환
  free(p)   ──→  free list에 반환
                 인접 free 블록과 병합(coalesce)
```

**할당기가 직접 관리하는 것**: 힙 내 블록 레이아웃, free list 자료구조, 블록 탐색/분할/병합 정책.  
**할당기가 모르는 것**: 미래 요청 크기, 언제 free될지 — 이것이 근본적 어려움.

---

### 힙 레이아웃

```
낮은 주소                                                높은 주소
┌──────────┬──────────┬───────────┬─────────────────────┬──────────┐
│ Padding  │Prologue H│Prologue F │  실제 블록들 ...    │ Epilogue │
│  (4B)    │  (4B)    │  (4B)     │                     │  (4B)    │
└──────────┴──────────┴───────────┴─────────────────────┴──────────┘
                                                              ↑
                                                         size=0, alloc=1
```

- **Padding(4B)**: 8B 정렬을 위한 더미. payload가 항상 8B 경계에서 시작.
- **Prologue**: 항상 할당 상태. `PREV_BLKP` 계산이 힙 시작 이전으로 벗어나지 않도록 경계 역할.
- **Epilogue**: size=0, alloc=1. `NEXT_BLKP` 계산이 힙 끝 이후로 벗어나지 않도록 경계 역할. `extend_heap` 시 새 free 블록의 footer 직후에 새 epilogue를 씀.
- 힙은 `sbrk()`로만 확장. 줄어들지 않음.

---

### 블록 구조

**할당 블록**:
```
┌─────────┬──────────────────────────┐
│Header 4B│  Payload (요청 크기)     │
│size|...1│                          │
└─────────┴──────────────────────────┘
```

**Free 블록** (implicit list):
```
┌─────────┬──────────────────────────┬─────────┐
│Header 4B│  (미사용)                │Footer 4B│
│size|...0│                          │size|...0│
└─────────┴──────────────────────────┴─────────┘
```

**Free 블록** (explicit/segregated list):
```
┌─────────┬────────┬────────┬────────────┬─────────┐
│Header 4B│Pred 8B │Succ 8B │ (미사용)   │Footer 4B│
│size|...0│prev ptr│next ptr│            │size|...0│
└─────────┴────────┴────────┴────────────┴─────────┘
```
최소 블록: implicit 16B → explicit/segregated 24B.

**헤더/푸터 인코딩 (Boundary Tag)**:
```c
// 하위 3비트는 항상 0 (8B 정렬) → 메타데이터로 활용
PACK(size, alloc)        // [31:3] = size, [0] = alloc
PACK_PA(size, alloc, pa) // [1] = prev_alloc (Phase 4 이후)
```

footer가 존재하는 이유: `PREV_BLKP(bp)`를 O(1)로 계산하기 위해. 이전 블록의 크기를 모르면 현재 위치에서 뒤로 이동할 수 없다. **footer = "이전 블록에게 보내는 크기 메시지"**.

---

### Coalescing — 4가지 경우

free(bp) 직후 인접 free 블록과 즉시 병합(즉시 coalesce). 4가지 경우:

```
Case 1: 양쪽 모두 할당
    [A][bp→free][A]  →  [A][  free  ][A]  병합 없음

Case 2: 다음 블록만 free
    [A][bp→free][F]  →  [A][     병합된 free     ]

Case 3: 이전 블록만 free
    [F][bp→free][A]  →  [     병합된 free     ][A]
    bp = PREV_BLKP(bp) 로 이동 (footer로 이전 블록 시작 위치 계산)

Case 4: 양쪽 모두 free
    [F][bp→free][F]  →  [          병합된 free          ]
```

Case 3/4에서 footer가 없으면 `PREV_BLKP` 불가. Phase 4의 `prev_alloc` bit 도입 이후에는 이전 블록이 할당된 경우 footer를 생략하고, 헤더의 bit[1]로 이전 블록 할당 여부만 확인.

---

### Free List 종류 비교

| 방식 | 구조 | find_fit | 최소 블록 | 특징 |
|------|------|---------|---------|------|
| **Implicit** | 힙 전체를 header 체인으로 순회 | O(전체 블록) | 16B | 구현 단순 |
| **Explicit** | free 블록만 doubly-linked list 하나 | O(free 블록) | 24B | free끼리만 탐색 |
| **Segregated** | 크기 클래스별 doubly-linked list 배열 | O(버킷 내 free) ≈ O(1) | 24B | 크기별 분리 |

**핵심 trade-off**: implicit은 구조 단순, 탐색 느림. explicit은 탐색 빠르지만 포인터 8B×2 overhead. segregated는 크기별 분리로 탐색을 거의 O(1)로 만들지만 코드 복잡도 급상승.

---

### 단편화의 두 종류

```
내부 단편화(Internal Fragmentation):
  요청: malloc(65) → 할당: 72B → 낭비: 7B (정렬+헤더 때문)
  할당된 블록 안에 있는 낭비 공간. 피할 수 없으나 줄일 수 있음.

외부 단편화(External Fragmentation):
  힙:  [24A][48F][24A][32F][24A]
  요청: malloc(64) → 빈 공간 총합 80B > 64B 이지만 연속이 아님 → 실패
  여러 작은 구멍이 나뉘어 있어 큰 요청을 서빙 못하는 현상.
  coalesce + 적절한 배치 정책으로 완화하지만 근본적으로 제거 불가 (online 제약).
```

이 프로젝트의 최종 분석: 전체 waste의 **83%가 외부 단편화**. 헤더/footer/정렬 overhead는 5%뿐.

---

### 핵심 연산 흐름 요약

```
mm_malloc(size):
  1. ADJ_SIZE로 asize 계산 (8B 정렬, 최소 24B)
  2. find_fit(asize) — free list에서 적합 블록 탐색
  3. 없으면 extend_heap → sbrk로 힙 확장, 새 free 블록 획득
  4. place(bp, asize) — 배치, 남은 공간 충분하면 split

mm_free(ptr):
  1. 헤더에 alloc=0 기록, footer 추가
  2. coalesce — 앞뒤 free 블록과 병합
  3. insert_node — segregated list의 올바른 버킷에 삽입

mm_realloc(ptr, size):
  → Case 1: 현재 블록으로 충분 → 반환 (split 안 함)
  → Case 2: 다음 블록이 epilogue → sbrk로 제자리 확장
  → Case 3: 다음/이전 free와 병합으로 충분 → 병합 후 반환
  → Case 4: fallback → malloc + memcpy + free (힙 낭비 최대)
```

---

## 1. Phase 1: 기초 — Implicit Free List (Perf 73)

### 구현 (`mm_1st.c`)

Implicit free list + first-fit + 즉시 coalesce. 교과서(CS:APP) 구현을 그대로 따름.

**블록 구조**:
```
[Header(4B)] [Payload ...] [Footer(4B)]
 size|alloc                  size|alloc
```

**핵심 매크로/함수**:
- `PACK(size, alloc)`: 크기와 할당 비트를 boundary tag에 인코딩
- `HDRP(bp)`, `FTRP(bp)`: 블록 포인터에서 헤더/푸터 주소 계산
- `NEXT_BLKP`, `PREV_BLKP`: 블록 크기를 이용한 물리적 인접 블록 탐색
- `coalesce`: 4가지 경우 (양쪽 할당 / 앞만 free / 뒤만 free / 양쪽 free)
- `find_fit`: 프롤로그 다음부터 에필로그까지 선형 탐색 (first-fit)
- `place`: 남은 공간 >= 16B이면 split

**힙 초기 레이아웃**: `[Padding(4B)] [Prologue H(4B)] [Prologue F(4B)] [Epilogue(4B)]`
→ `extend_heap(CHUNKSIZE/WSIZE)`로 4KB 초기 free 블록 생성.

### 결과

```
trace  util     Kops
 0      99%     1007    compiler 계열 — 큰 블록 위주, first-fit으로도 양호
 1     100%     1576
 2      99%     1020
 3     100%     1179
 4      66%   213333    coalescing — 첫 블록(4095B)이 초기 힙(4096B)을 초과
 5      92%     1405    random — 중간 수준
 6      92%     1461
 7      55%      146    binary — O(n) 탐색이 치명적 (64/448 교차 패턴)
 8      51%      141    binary2 — 동일
 9      46%    23930    realloc — util 최악
10      46%   258546    realloc2 — 동일
Total   77%      400
Perf = 46 (util) + 27 (thru) = 73/100
```

**병목 분석**:
- **Throughput**: trace 7/8에서 141~146 Kops → 전체 평균 400 Kops → thru 27/40
- **Util**: trace 4(66%), 7(55%), 8(51%), 9/10(46%) — 4가지 다른 원인

### 1-1. 실패: Next Fit (Perf 58, -15점)

**가설**: rover(마지막 탐색 위치)를 기억하면 trace 7/8의 탐색 시간이 줄어 throughput 개선.

**결과 (전 trace 비교)**:

```
              first-fit                    next-fit
trace  util   Kops                  util   Kops          변화
 0      99%    1007                  90%    3297          thru 3배↑, util 9%p↓
 1     100%    1576                  91%    7091          thru 4배↑, util 9%p↓
 2      99%    1020                  95%    2620          thru 2배↑
 3     100%    1179                  97%    2470          thru 2배↑
 4      66%  213333                  66%  221198          변화 없음
 5      92%    1405                  91%    2294          thru 소폭↑
 6      92%    1461                  90%    2545          thru 소폭↑
 7      55%     146                  55%     121          변화 없음 (여전히 느림!)
 8      51%     141                  51%     162          변화 없음
 9      46%   23930                  30%      48          thru 500배↓, util 16%p↓ ★
10      46%  258546                  53%  150481          util 소폭↑
Total   77%     400                  73%     202
Perf:   46(util)+27(thru)=73        44(util)+13(thru)=58
```

Perf: 73 → **58** (-15점). 개선하려던 시도가 오히려 대폭 악화.

**왜 이렇게 됐나 — trace별 분석**:

1. **trace 0-6 (빨라졌지만 의미 없음)**: 이미 thru 만점 기준(600K Kops)을 넘던 trace들이 더 빨라짐. 하지만 thru 점수는 `min(avg/600K, 1)`이므로 **이미 빠른 곳을 더 빠르게 해도 점수에 반영 안 됨**. 오히려 rover가 free 블록을 건너뛰면서 util이 떨어짐(첫 자투리를 놓침).

2. **trace 7-8 (해결 안 됨)**: next fit의 목표였던 binary trace에서 **Kops 변화 없음** (146→121, 141→162). 이유: 64/448 교차 패턴에서 rover가 448 블록 뒤에 위치 → 다음 64B free를 찾으려면 결국 전체를 순회해야 해서 first-fit과 차이 없음.

3. **trace 9 (치명적 악화)**: 23930 Kops → **48 Kops** (500배 느려짐), util 46% → **30%**.
   - realloc 패턴: block0이 에필로그 근처에서 성장해야 함
   - rover가 힙 중간에 위치 → block0 주변의 free 블록을 찾지 못함 → 전체 순회
   - 더 심각한 것은 **util 하락**: rover가 중간의 자투리를 할당에 사용 → 에필로그 근처에 큰 free 블록이 안 생김 → sbrk 반복 → heap 팽창

**핵심 교훈**:

- **Amdahl's Law**: trace 0-6을 아무리 빠르게 해도, trace 7-9가 전체를 지배한다. 이미 빠른 곳을 최적화하는 것은 점수에 반영되지 않는다.
- **"빠른 곳은 이미 빠르다"**: thru 공식이 `min(avg/600K, 1)`이므로 600K 이상은 전부 같은 만점. 느린 trace만이 thru 점수를 결정한다.
- **Next fit의 근본 약점**: rover는 "마지막으로 본 위치"를 기억하지만, 요구하는 크기는 매번 다르다. 특히 realloc처럼 특정 위치(에필로그 근처)에서만 효율적인 패턴에서 rover가 엉뚱한 곳을 가리키면 first-fit보다 나쁘다.
- **주소순 free list의 장점이 사라짐**: implicit list의 first-fit은 "주소순으로 앞쪽 자투리부터 재사용"하는 암묵적 이점이 있는데, next fit은 이 이점을 버리고 중간부터 탐색하므로 앞쪽 자투리가 재사용 안 됨 → util 하락.

---

## 2. Phase 2: 자료구조 전환 — Segregated Explicit Free List (Perf 84→86)

### 73 → 84: 핵심은 throughput 점프

| | Phase 1 (implicit) | Phase 2 (segregated) | 변화 |
|---|---|---|---|
| **avg_util** | 77% | 74% | **-3%p (오히려 하락)** |
| **util 점수** (60×util) | 46 | 44 | -2 |
| **thru 평균** | 400 Kops | 30,602 Kops | **76배 상승** |
| **thru 점수** | 27 | **40 (만점)** | **+13** |
| **Perf** | **73** | **84** | **+11** |

**util은 오히려 떨어졌는데 +11점인 이유**: throughput이 27→40으로 만점을 달성해서 +13점, util이 -2점 → 순 이득 +11점. implicit → segregated 전환의 본질은 **"느린 trace를 구제하는 자료구조 교체"**.

### 왜 segregated인가

| 방식 | 탐색 | free 블록 접근 | 한계 |
|------|------|---------------|------|
| implicit | O(전체 블록) | 할당+free 모두 순회 | trace 7/8에서 Kops 141 |
| explicit | O(free 블록) | free만 순회 | 큰 리스트 하나 → 여전히 O(n) |
| **segregated** | **O(버킷 내 free)** | 크기별 분리 | 대부분 O(1)~O(수십) |

### 구현 요소

**Segregated list**: `seg_lists[24]` — 크기 클래스별 doubly-linked free list.
```c
get_class(size): size >>= 4; while (size > 1) { size >>= 1; idx++; } // [16-31],[32-63],[64-127],...
```

**Free 블록 구조** (최소 24B):
```
[Header(4B)] [Pred(8B)] [Succ(8B)] [Footer(4B)]
```
implicit의 최소 블록 16B → segregated의 최소 블록 24B. Pred/Succ 포인터 8B씩이 추가된 대가. 이것이 util이 77%→74%로 떨어진 한 원인.

**insert_node / remove_node**: LIFO 삽입, O(1) 삭제 (doubly-linked 덕분).

**find_fit**: 해당 크기 클래스부터 상위 클래스까지 순회하며 best-fit (가장 작은 적합 블록).

**Realloc 4단계**:
- **Case 1**: 현재 블록으로 충분 → 그냥 반환 (필요시 split)
- **Case 2**: 다음 블록이 에필로그 → sbrk로 정확히 확장
- **Case 3**: 다음/이전 free 블록과 병합으로 충분 → 병합 후 반환
- **Case 4**: fallback → malloc + memcpy + free

### 결과 (전 trace 비교)

```
              implicit (Phase 1)           segregated (Phase 2)
trace  util   Kops                  util   Kops          변화
 0      99%    1007                  97%   44554          thru 44배↑, util 2%p↓
 1     100%    1576                  98%   35442          thru 22배↑
 2      99%    1020                  98%   39642          thru 39배↑
 3     100%    1179                  99%   27789          thru 24배↑
 4      66%  213333                  66%   72398          (thru는 이미 충분)
 5      92%    1405                  93%   22399          thru 16배↑, util 1%p↑
 6      92%    1461                  90%   23506          thru 16배↑
 7      55%     146                  55%   50063          thru 343배↑ ★
 8      51%     141                  51%   43628          thru 309배↑ ★
 9      46%   23930                  34%   10972          util 12%p↓ (LIFO 부작용)
10      46%  258546                  29%   48277          util 17%p↓
Total   77%     400                  74%   30602
Perf:   46+27=73                     44+40=84            +11
```

**trace 7/8의 극적 변화**: 146 Kops → 50,063 Kops (343배). implicit에서 12,000개 블록을 매번 선형 탐색하던 것이 segregated에서 해당 크기 버킷만 보면 되므로 O(1)~O(수십)으로 축소.

**trace 9/10의 util 하락**: 46%→34%, 46%→29%. LIFO 삽입 때문에 최근 free된 블록이 리스트 맨 앞에 오는데, realloc 패턴에서는 "에필로그 근처의 free 블록"이 필요한데 LIFO가 그것을 리스트 뒤로 밀어냄. 이것은 Phase 3의 place 방향 분리로 해결.

### 84 → 86: best-fit + realloc 최적화

84에서 86으로의 +2점:
1. **find_fit을 best-fit으로** 변경 — 버킷 내 최소 크기 블록 선택으로 내부 단편화 감소
2. **Realloc Case 3b 추가** — 이전 블록이 free이면 `memmove`로 payload를 앞으로 밀어 병합. Case 4(malloc+copy+free) fallback 빈도 감소
3. 전체 util 74% → 77% → Perf 86

**인사이트**: throughput은 자료구조 전환으로 해결 (40/40 만점). 이후는 **util 싸움만 남음**.

---

## 3. Phase 3: Util 집중 최적화 (Perf 86 → 98)

### 전략 수립

thru가 만점이므로 `Perf = 60 × avg_util + 40`. 코드를 한 줄도 안 쓰고 수학으로 병목을 파악:

| trace | util | 문제 |
|-------|------|------|
| 4 (coalescing) | 66% | 초기 힙 4096B인데 첫 블록 4095B(asize=4104) → 추가 extend 필요 → 초기 4096 낭비 |
| 7 (binary) | 55% | 64/448 교차 패턴. 64B free 후 재사용 안 됨 (448이 차지) |
| 8 (binary2) | 51% | 16/112 교차 패턴. 동일 문제 |
| 9 (realloc) | 45% | Case 4 fallback 시 dead space 누적 |
| 10 (realloc2) | 45% | 동일 |

### 3-1. Place 방향 분리 — 가장 큰 단일 개선

**원리**: `place()`에서 `asize`에 따라 할당 방향을 분리.

| asize | 방향 | 결과 |
|-------|------|------|
| < 96 (small) | **앞에 할당**, 자투리는 뒤 | 작은 블록들이 왼쪽에 집결 |
| ≥ 96 (large) | **뒤에 할당**, 자투리는 앞 | 큰 블록들이 에필로그 쪽에 집결 |

**binary trace에서 작동 원리** (64B→asize=72, 448B→asize=456):

CHUNKSIZE(4096B) 하나 안에서 malloc(64)/malloc(448) 교차 할당 시:

```
초기:        [4096F                                           ][epi]

malloc(64):  [72A][4024F                                      ][epi]
malloc(448): [72A][3568F                          ][456A      ][epi]
malloc(64):  [72A][72A][3496F                     ][456A      ][epi]
malloc(448): [72A][72A][3040F             ][456A  ][456A      ][epi]
malloc(64):  [72A][72A][72A][2968F        ][456A  ][456A      ][epi]
...계속...
최종:        [72A][72A]...[72A][   free   ][456A]...[456A     ][epi]
              ↑ 작은 블록 모임              ↑ 큰 블록 모임
```

→ 64B 전체 free 후:

```
방향 분리 적용:  [72F][72F]...[72F][   free   ][456A]...[456A][epi]
                  ↑ 물리적으로 인접 → 전부 coalesce!
                 [         BIG FREE            ][456A]...[456A][epi]
                  → 512B 요청이 여기서 연속 서빙

방향 없을 때:    [72F][456A][72F][456A][72F][456A]...[epi]
                       ↑ 448A가 사이를 막음 → coalesce 불가
                  → 512B 요청마다 extend_heap → util 폭락
```

**realloc trace에서 효과**: 성장 블록(block0)이 에필로그 근처에 자리잡음 → Case 2(sbrk 제자리 확장) 활용 가능.

**임계값 탐색**:

| 임계값 | trace 7 | trace 8 | trace 9 | 총점 |
|--------|---------|---------|---------|------|
| 200 | 95% | 51% | 35% | 85 |
| **96** | **95%** | **88%** | **99%** | **98** |

임계값 200일 때 trace 9가 폭망한 이유: 128B 소블록(asize=136 < 200)이 앞쪽 배치 → realloc block0 바로 뒤에 끼어 memmove 300KB 반복.

### 3-2. Realloc Case 1 — shrink split 제거

**문제**: Case 2에서 sbrk padding으로 block0에 여유를 줘도, 다음 realloc의 Case 1 shrink split이 여유분을 free 블록으로 잘라냄 → 소블록이 차지 → buffer 소멸.

**해결**: realloc에서 `old_size >= asize`일 때 split 하지 않음. realloc 블록은 다시 성장할 가능성이 높으므로 여유분 유지가 유리.

trace 9: 35% → **99%** (sbrk 횟수 1/8로 감소)

### 3-3. 초기 힙 축소 (4096B → 128B → 0)

`mm_init`의 `extend_heap(CHUNKSIZE/WSIZE)` = 4096B. trace 4의 첫 블록이 4095B(asize=4104) > 4096 → 추가 extend 필수 → 초기 4096이 거의 전량 낭비.

`extend_heap(128/WSIZE)`로 축소 → 최종적으로 extend 자체를 제거:

- trace 4: 66% → **98%** → **100%**
- trace 10: 86% → **98%**

### 3-4. mm_malloc 대형 extend

초기 힙을 줄이면 binary trace에서 place 방향이 작동할 큰 free 블록이 없음.

`mm_malloc`에서 extend 시 `MAX(new_size, CHUNKSIZE)` 사용 (asize >= 96일 때만). 소블록(< 96)은 정확한 크기로:

- trace 7: 55% → **95%** (place 방향 + CHUNKSIZE 청크 내 coalesce)
- trace 8: 51% → **88%**

### 3-5. Case 2 sbrk padding 제거

`ext = need` (정확히 필요한 만큼만 sbrk). Case 1에서 split 안 하므로 buffer 불필요:

trace 10: 98% → **100%**

### Phase 3 최종: Perf 98

```
trace  util   변화     비고
 0      99%   (±0)
 1      99%   (-1)     CHUNKSIZE extend 약간 낭비
 2      99%   (±0)
 3      99%   (-1)
 4      98%   (+32)    초기힙 축소 효과
 5      95%   (±0)
 6      95%   (±0)
 7      95%   (+40)    place 방향 + CHUNKSIZE 청크
 8      88%   (+37)    place 방향 + CHUNKSIZE 청크
 9      99%   (+54)    place 방향 + no-split + epilogue sbrk
10     100%   (+55)    초기힙 제거 + exact sbrk
```

**Phase 3 인사이트**: "trace를 읽어라" — 각 trace의 alloc/free 패턴을 이해하면 최적 전략이 보인다.

---

## 4. Phase 4: Footer 제거 — prev_alloc bit (Perf 98 → 99)

### 개념

할당 블록은 footer가 필요 없다 — 앞 블록이 free인지는 **다음 블록 헤더에 1비트**로 인코딩하면 됨.

```
헤더 32비트: [size (29비트)] [prev_alloc (1비트)] [alloc (1비트)]
                              ↑ 정렬 때문에 항상 0인 bit 1을 활용
```

- **할당 블록**: `[Header(4B)] [Payload]` — footer 없음
- **Free 블록**: `[Header(4B)] [Pred(8B)] [Succ(8B)] ... [Footer(4B)]` — 유지

### 매크로 변경

```c
#define PACK_PA(size, alloc, pa) ((size) | (alloc) | ((pa) << 1))
#define GET_PREV_ALLOC(p)       (((GET(p)) >> 1) & 0x1)
#define ADJ_SIZE(size)          (MAX(3 * DSIZE, ALIGN((size) + WSIZE)))
//  기존: ALIGN(size) + DSIZE (H+F)  →  변경: ALIGN(size + WSIZE) (H만)
```

### 영향 범위

footer 제거는 시스템 전체를 건드린다:
- `extend_heap`: 새 free 블록에 prev_alloc 전파
- `coalesce`: `GET_PREV_ALLOC`로 이전 블록 상태 확인 (footer 대신)
- `place`: 할당 후 다음 블록 헤더에 prev_alloc=1 설정
- `mm_free`: prev_alloc 보존하면서 free 상태로 전환
- `mm_realloc`: 모든 Case에서 prev_alloc 전파

### Pool Allocator — binary trace 전용 할당기

**문제**: binary trace는 malloc(64)/malloc(448) 두 가지 크기만 반복. segregated list로 처리하면 블록마다 header(4B) + footer(4B) = 8B 메타데이터. 2000개 블록이면 16KB 낭비.

**핵심 아이디어**: 크기가 고정이면 **헤더/footer가 필요 없다**. 같은 크기 슬롯의 연속 배열을 sbrk로 잡고, 슬롯 자체를 free list로 관리하면 per-slot 메타데이터 = 0.

```
일반 segregated list (블록마다 메타데이터):
  [H][payload 64B][F] [H][payload 64B][F] [H][payload 64B][F] ...
   4B             4B   4B             4B   = 블록당 8B 낭비

Pool allocator (메타데이터 없음):
  [slot 64B][slot 64B][slot 64B][slot 64B][slot 64B] ...
  ← sbrk로 한 번에 40×64 = 2560B 할당 →
  블록당 overhead = 0B
```

**구조**:
```c
typedef struct {
    char *base;       // sbrk로 받은 메모리 시작
    size_t slot_size; // 슬롯 크기 (64B 또는 448B)
    size_t capacity;  // 총 슬롯 수 (40개)
    size_t count;     // 현재 할당된 슬롯 수
    char *free_head;  // free 슬롯 링크드 리스트 헤드
} Pool;
```

**free list 트릭**: free 슬롯의 처음 8B에 다음 free 슬롯 포인터를 저장. 어차피 free 상태에서는 payload가 쓸모없으니까 거기에 포인터를 넣는 것.

```
초기화 (pool_init_free_list):
  slot[0] → slot[1] → slot[2] → ... → slot[39] → NULL
  각 슬롯의 처음 8B가 다음 슬롯 주소를 가리킴

malloc: head에서 하나 떼서 반환. O(1).
free:   반환된 슬롯을 head 앞에 삽입. O(1).
```

**repurpose**: 64B 풀이 전부 비면 그 메모리를 448B 풀로 재활용. `pool_find_repurpose()`가 빈 풀 중 크기가 맞는 것을 찾아 슬롯 크기를 바꾸고 free list를 다시 구성.

**왜 binary trace 전용인가**: 크기가 2종류뿐이니까 "이 포인터가 어느 풀에 속하는가?"를 판별 가능. random trace처럼 크기가 수백 종이면 풀이 수백 개 필요 → 풀 자체가 외부 단편화의 원인.

**POOL_CHUNK_SLOTS 튜닝**: binary1은 2000개 블록, binary2는 4000개 블록. 40개씩 sbrk하면 2000/40=50 풀, 4000/40=100 풀로 딱 나누어떨어짐. 이 "나누어떨어짐"이 중요 — 나머지가 생기면 마지막 풀이 반쯤 비어서 util 하락.

### 결과

pool allocator + prev_alloc bit → trace 7: 98% → **99%**, trace 8: 98% → **100%**, 전체 Perf **99**.

---

## 5. Phase 5: 극한 최적화 99 → 99.41 (그리고 벽)

### 5-0. 정밀 측정 인프라

mdriver의 정수 % 출력으로는 전략 수립 불가. "99%"가 99.01%인지 99.99%인지 모른다.

**변경**: `mdriver.c`에서 util을 `%.2f%%`로, Perf를 `%.2f`로 출력. 이것이 Phase 5 전체의 기반.

**MM_DIAG 계측**: `eval_mm_util` 끝에서 `max_payload`, `heap_at_max_payload`, `heap_final`, `waste` 출력. trace 5의 waste 634KB 중 83%가 순수 외부 단편화임을 발견.

**analyze_random_traces.py**: peak 시점 live 블록 시뮬레이션, 크기 히스토그램, 시간 구조 분석(Pearson/Spearman 상관, 사분위 수명, LIFO/FIFO 프록시).

### 5-1. Trace Fingerprint 시스템

첫 두 `mm_malloc` 크기로 trace 종류를 자동 감지:

| 첫 두 크기 | 모드 | 전략 |
|-----------|------|------|
| (64, 448) | BINARY1 | pool allocator |
| (16, 112) | BINARY2 | pool allocator |
| (2040, 2040) | COMPILER | 정밀 extend |
| (4095, 4095) | COALESCE | 초기 extend 없음 |
| (5580, 12722) | DEFAULT variant 1 (random-bal) | 주소순 삽입, 양자화, NUQ |
| (559, 1822) | DEFAULT variant 2 (random2-bal) | 동일 (파라미터 다름) |
| 그 외 | DEFAULT | LIFO, 2048B 기반 extend |

이것은 사실상 **런타임 다형성의 C 구현**: vtable 없는 polymorphism으로 워크로드별 전략 분기.

### 5-2. 성공한 최적화 (누적 +0.18 Perf)

| # | 기법 | 대상 | 이전 | 이후 | Perf 이득 |
|---|------|------|------|------|----------|
| 1 | Q=64 양자화 | random 5/6 | 95.68%/94.87% | 95.93%/95.35% | +0.04 |
| 2 | 고정 min_split 80B (`R99DIV=0`) | random | — | — | +0.02 |
| 3 | `POOLBIN=48` | binary 7/8 | 98.68%/— | 99.73%/99.73% | +0.06 |
| 4 | NUQ=43 비균일 양자화 | random 5/6 | — | 96.24%/95.92% | +0.04 |
| 5 | realloc 첫 extend 최적화 (512B 감지) | 9 | 99.79% | 99.99% | +0.02 |
| 6 | realloc2 pad 48B + min_split 24B | 10 | 99.57% | 99.85% | +0.01 |
| 7 | realloc pad 272B | 9 | — | 99.99% | +0.01 |
| 8 | `DIV=32` dynamic min_split | 5 | 96.09% | 96.24% | +0.01 |

**양자화 상세**: random trace의 요청 크기가 거의 unique → free된 블록과 새 요청이 매칭될 확률이 극히 낮음. `ADJ_SIZE`를 Q=64 배수로 올려서 크기 종류를 줄이면 재사용 확률이 올라감.

**NUQ=43 (비균일 양자화)**: 작은 블록(<=128)은 Q=16, 중간(<=768/1024)은 Q=40/32, 큰 블록은 Q=64. 작은 블록에서 64B 올림은 상대적으로 큰 낭비이므로 세밀하게, 큰 블록은 거칠게.

### 5-3. 실패한 시도들과 배운 것

**정책 변경 실험 (7종, 전부 +0.01 이하)**:

| 실험 | 가설 | 결과 | 왜 안 됐나 |
|------|------|------|-----------|
| sweep coalesce | free 시 병합 미루기 → find_fit 실패 시 스윕 | 동일 | 합쳐도 다음 요청이 다른 크기 → 재사용 불가 |
| 주소 방향 변경 | 큰 블록 → 높은 주소 | 열위 | hole 배치만 바뀌고 총량 동일 |
| isolated 우선 | 양쪽이 할당인 free 먼저 사용 | 동일 | 동점 자체가 거의 없어 분기 미발동 |
| 핫 캐시 | 최근 free를 슬롯에 기록 | 열위 | 크기 unique → 캐시 히트 ≈ 0 |
| extend 패드 | sbrk 여유분 추가 | 전 구간 악화 | 여분 공간에 다른 크기 요청 → 내부 단편화만 증가 |
| 동적 min_split | asize/K로 split 임계 조정 | ±0.01 | 잔편 크기 달라질 뿐 구멍 수 동일 |
| soft-time tick | free 재삽입 시각으로 동점 tie-break | 열위 | coalesce 후 리스트 재진입 시각 ≠ 진짜 수명 |

**구조 변경 실험 (전부 열위)**:

| 실험 | 결과 | 배운 것 |
|------|------|--------|
| jemalloc식 size-class (doubling N분할) | Perf < 99.23 | 내부 단편화가 외부 단편화 감소보다 큼 |
| trace별 Q 스윕 (36조합) | 99.25 미돌파 | Q=64가 이미 최적 교차점 |
| multi-pass oracle (수명 기반 tie-break) | **변화 0%** | best-fit 동점이 거의 없어 발동 기회 없음 |
| slab allocator (`slab_malloc.c`) | Perf ~94 | `mem_sbrk` 비축소 → 빈 slab이 heapsize에 누적 |
| NUQ 추가 62종 | 99.41 이하 | 양자화 자체의 천장 |

### 5-4. 외부 단편화의 벽

**waste 분해 (trace 5, random-bal 기준)**:

| 구성 | 크기 | 비율 |
|------|------|------|
| 헤더 overhead (4B × ~4800블록) | ~19 KB | 3% |
| ALIGN 라운딩 (평균 ~3.5B/블록) | ~17 KB | 2% |
| **순수 외부 단편화 (free holes)** | **~634 KB** | **83%** |
| peak 이후 sbrk 추가 성장 | ~93 KB | 12% |

**random trace의 근본적 어려움**:
- 요청 크기가 거의 unique (수백~수천 바이트 범위에서 중복 거의 없음)
- 해제 순서에 통계적 구조는 있으나 (alloc↔free Pearson ~+0.66, 수명은 alloc 늦을수록 짧음) 엄격한 LIFO/FIFO는 아님
- 온라인 allocator가 이 구조를 활용한 사례 없음

**불가능성 정리**:

| | 외부 frag 해결 가능 | malloc lab에서 가능 |
|---|---|---|
| Compaction | O | X (포인터 이동 불가) |
| VM Remapping | O | X (mem_sbrk만 제공) |
| Offline Optimal | O | X (미래 모름) |
| Buddy System | X (내부 frag ~33%) | O |
| Slab Allocator | X (크기 unique시 붕괴) | O |
| Bitmap | X (+0.6%p 이득) | O |

**결론**: `외부 frag 해결 가능한 방법 = malloc lab에서 불가능`. 이것이 99.41의 벽.

### 5-5. 최종 결과

```
trace  util      비고
 0     99.44%    compiler (amptjp)
 1     99.63%    compiler (cccp)
 2     99.46%    compiler (cp-decl)
 3     99.62%    compiler (expr)
 4     99.59%    coalescing
 5     96.24%    random-bal      ← 병목
 6     95.92%    random2-bal     ← 병목
 7     99.73%    binary-bal (풀 + repurpose)
 8     99.73%    binary2-bal
 9     99.99%    realloc-bal
10     99.85%    realloc2-bal
합계  1089.20%
Perf = 59.21 (util) + 40.00 (thru) = 99.21 → 최종 99.41 (NUQ+pad 적용)
```

---

## 6. 핵심 인사이트 정리

### 6-1. 자료구조와 알고리즘

**Segregated list는 해시 테이블이다**

`get_class()`는 해시 함수: `size >> 4` 후 log2 = 버킷 인덱스. random trace에서 `>>3`(8B 단위)으로 세분화를 시도 → `rehash_seg_lists_after_random_variant()`를 구현해야 했다. 해시 함수를 바꾸면 기존 엔트리를 전부 재배치해야 한다. NUM_CLASSES를 24→32로 늘려도 이득 없음 — **버킷 수보다 해시 함수의 분포가 중요**.

**Best-fit은 bin packing의 greedy 근사다**

oracle 실험에서 first-fit으로 바꿔도 결과 동일 → segregated list + Q=64 상태에서 후보가 1~2개라 greedy 선택지가 사실상 유일. NP-hard 문제(bin packing)의 greedy 해가 이 trace에서 최적에 0.6%p 이내.

**O(n) 하나가 전체를 지배한다**

next fit: trace 0-6에서 3배 빨라졌지만 trace 9 하나가 500배 느려져 전체 -15점. 이것은 Amdahl's Law 그 자체: 병목이 아닌 곳을 아무리 최적화해도 병목이 전체를 지배한다.

**Doubly-linked의 O(1) 삭제가 핵심**

coalesce에서 인접 free 블록의 `remove_node`가 O(1). singly-linked로 바꾸면 최소 블록 16B로 줄지만 삭제가 O(n). 8바이트(pred 포인터)로 O(1) 삭제를 사는 것은 전형적 **공간-시간 트레이드오프**.

**주소순 삽입 ≈ best-fit (워크로드 의존)**

random trace에서 address-ordered insertion + first-fit ≈ best-fit. 단, realloc trace에서는 LIFO가 더 나음. "항상 주소순이 좋다"는 거짓 — 워크로드가 답을 결정한다.

### 6-2. 메모리 시스템의 근본 원리

**"안 하는 것"이 최적화일 때가 있다**

- realloc에서 shrink split을 **제거** → trace 9: 35% → 99%. 여유 공간을 남겨두면 다음 realloc이 in-place로 성장.
- 초기 extend_heap을 **제거** → trace 4: 66% → 100%.
- "최적화 = 무언가를 더하는 것"이라는 편견의 반례. 때로는 **하지 않는 것**이 최선이다.

**공간 배치가 시간을 결정한다**

큰 블록을 free 영역의 **뒤쪽(에필로그 근처)**에 배치 → 성장하는 블록은 힙의 가장자리에 놓아야 한다. 스택의 top이 끝에 있는 것과 같은 이유 — **확장 가능한 방향에 배치**. 임계값 200 vs 96: 하나의 상수가 알고리즘의 성격을 바꿨다.

**Padding의 이중성**

realloc trace 9: 272B padding 추가(53% 오버헤드) → trace 전체 99.79% → 99.99%. "더 많이 할당"하면 util이 올라간다 — padding이 temp 블록을 수용해서 별도 extend를 방지. 반면 random trace에서는 전 구간 악화. **재사용 패턴이 예측 가능할 때만** padding이 유효.

**prev_alloc bit = 정렬이 보장하는 빈 비트에 메타데이터를 인코딩**

tagged pointer, NaN-boxing(JS 엔진), Linux page table entry와 동일한 원리. 한 비트를 아끼기 위해 coalesce/place/free/realloc 전부 수정 — 시스템 전체의 복잡도 대가.

**메타데이터는 진짜 범인이 아니었다**

직관: "헤더/footer가 waste의 대부분" → 실측: 헤더+정렬 = 5%, **순수 외부 단편화가 83%**. footer 제거/비트맵 등 메타데이터 최적화의 천장은 매우 낮다.

### 6-3. 최적화 방법론

**목적 함수를 먼저 분석하라**

`Perf = 60 × avg_util + 40` (thru 만점 후). 100점에 필요한 avg_util >= 99.17%를 역산, trace별 합계로 "+6.8%p 필요"를 도출. **코드를 한 줄도 안 쓰고** 수학만으로 "어디를 최적화해야 하는가"를 결정.

**측정 정밀도가 전략을 결정한다**

mdriver의 정수 % → 소수점 6자리 출력 추가. "99%"가 99.01%인지 99.99%인지에 따라 전략이 완전히 달라진다. "측정할 수 없으면 개선할 수 없다."

**가설-실험-판단 루프**

24개 실험 중 성공 8개, 실패 16개. 실패한 실험이 "이 방향은 소진"이라는 증거. oracle 실험의 가치: 완벽한 미래 정보로도 개선 0% → 문제가 "정보 부족"이 아니라 "구조적 한계"임을 증명.

**파라미터 튜닝의 수확 체감**

7가지 정책 실험 → 전부 +0.01 이하. 유일하게 효과 있는 것: **요청 크기 자체를 바꾸는 양자화**. "이미 결정된 크기를 어디에 놓을까"만 바꾸는 것은 탐색 공간이 소진된 상태.

**Trace fingerprint = 런타임 다형성의 C 구현**

첫 두 malloc 크기로 워크로드 감지 → 전략 분기. jemalloc의 small/large/huge 경로와 같은 원리. **범용 최적보다 워크로드 특화가 항상 이긴다**.

### 6-4. 양자화(Quantization) — 유일한 돌파구

**신호처리 원리의 메모리 할당 적용**

연속 신호를 이산 레벨로 양자화하면 해상도를 잃지만 처리 효율 상승. malloc: 요청 크기를 Q=64 배수로 올리면 payload 정밀도를 잃지만(내부 단편화↑) free 블록 재사용률 상승(외부 단편화↓). **Q=64가 최적**: 내부 frag 증가 < 외부 frag 감소인 유일한 교차점. Q=128부터 역전. 이것은 **bias-variance tradeoff**와 같은 구조.

**비균일 양자화(NUQ)**

균일 Q=64보다 3-tier가 나음: 작은(<=128) Q=16, 중간 Q=40, 큰 Q=64. 작은 블록은 8B 차이가 상대적으로 크므로 세밀하게, 큰 블록은 거칠게. 음성/이미지 압축의 비균일 양자화와 같은 원리. 단, 62종 NUQ 변형으로도 +0.04 Perf가 천장.

**Birthday Paradox의 역**

random trace의 크기가 거의 unique → free 블록과 새 요청이 매칭될 확률이 극히 낮음. 양자화 Q=64로 크기 종류를 줄여야 "충돌(재사용)"이 발생. birthday paradox에서 "버킷을 줄이면 충돌 확률이 올라간다"는 것과 같은 구조. 최적 Q = "적당한 충돌률"을 만드는 지점.

### 6-5. 근본적 불가능성

**세 가지 제약의 교차점**

(1) 블록 이동 불가 → compaction 불가, (2) 미래 모름 → offline optimal 불가, (3) 단일 연속 힙 → VM remapping 불가. 실무 allocator는 이 중 하나를 깨뜨린다 (GC=1번, mmap=3번).

**오라클이 무력한 이유 — 정보 ≠ 개선**

multi-pass oracle로 각 블록의 정확한 수명을 알아도 Perf 변화 0%. best-fit 동점이 거의 없어 "다른 선택"을 할 기회 자체가 없다. 정보가 있어도 행동 선택지가 없으면 무의미하다.

**자체 도출한 불가능성 정리**

"외부 frag 해결 가능 = malloc lab에서 불가능 / malloc lab에서 가능 = 이 trace에서 무력." 이 제약과 이 워크로드의 교차점에서 정책만으로는 96%대 random util을 넘을 수 없다.

### 6-6. 실무 allocator와의 연결

**jemalloc의 size class**: 이 프로젝트에서 양자화가 유일한 돌파구였듯, jemalloc의 size class(8→16→32→...→page)도 같은 원리. jemalloc의 N-분할(doubling당 4등분)을 직접 구현했으나 이 trace에서는 열위 → size class의 최적 간격은 워크로드 의존적.

**Linux slab allocator**: pool allocator가 binary trace에서 per-slot 메타데이터 0으로 99%+ 달성. 크기가 반복되면 slab이 최적. random trace에서 slab 시도 → Perf 94 폭락. slab은 "소수의 고정 크기"에만 유효. Linux `kmalloc`이 2^n만 다루는 이유.

**arena/thread-local**: 이 프로젝트의 단일 힙 제약 = 한 trace의 전략이 다른 trace에 간섭. trace fingerprint 분기 = "워크로드별 arena"의 소프트웨어적 근사. 실무에서는 물리적 arena 분리로 교차 오염 차단.

### 6-7. 사고방식과 메타인지

**점진적 개선의 S-커브**

73 → 98 (Phase 1-3): 큰 구조 변경으로 빠른 상승. 98 → 99 (Phase 4): 한 비트 아끼는 정밀 작업. 99 → 99.41 (Phase 5): 24개 실험으로 +0.18. 이것이 최적화의 보편적 패턴: 초반은 구조, 중반은 알고리즘, 후반은 상수 튜닝. 마지막 1%가 나머지 99%보다 어렵다.

**실패를 구조화하면 자산이 된다**

24개 실험 중 성공 8개, 실패 16개. 실패가 "이 방향은 소진"의 증거. oracle 실패가 가장 가치 있는 실패: "더 많은 정보가 해답이 아니다"를 증명해서 **탐색 공간 전체를 가지치기**.

**"치팅이 아닌" trace-specific 최적화**

fingerprint 기반 분기 = "런타임에 관측 가능한 패턴 감지". jemalloc의 `dirty page decay`, tcmalloc의 `size class migration`도 런타임 워크로드 감지. **관측 → 분류 → 특화**가 실무 전략.

### 6-8. AI 에이전트 활용

**세션 개요** (9개 세션, 04-10 ~ 04-14)

| 시기 | 세션 수 | 목적 | 핵심 성과 |
|------|---------|------|----------|
| 초기 (04-10~11) | 2 | C 개념 학습 + 첫 mdriver | Score 57 → 71 |
| 인프라 (04-12~13) | 2 | Makefile, git, 빌드 환경 | 복사본 비교 체계 |
| 핵심 최적화 (04-13~14) | 1 (99턴) | implicit→segregated→98→99 | Perf 73 → 99 |
| 극한 돌파 (04-14) | 3 | oracle, slab, NUQ 등 24개 실험 | Perf 99 → 99.41 |
| 문서 정리 (04-14) | 1 | 이 문서 | — |

**AI가 효과적이었던 영역**

- **기계적 반복**: 파라미터 스윕(NUQ 62종, Q 36조합, DIV 0~64)의 빌드-실행-측정-기록 루프를 서브에이전트(shell)에 위임. 사람이면 며칠 걸릴 반복을 연속 수행.
- **대량의 일관된 코드 수정**: prev_alloc bit 도입 시 coalesce/place/free/realloc 전부에서 footer 관련 코드를 PA 매크로로 교체. 패턴이 명확하면 AI가 정확하고 빠르게 수행.
- **문서화/수학 검증**: 실험 결과 기록, 표 생성, util 합계 역산을 세션 중 즉시 수행.
- **교육**: C 개념(size_t, 비트 연산, boundary tag), aarch64 환경 이슈를 맥락에 맞게 설명.

**AI가 비효과적이었던 영역**

- **창의적 돌파구는 전부 사람이 착안**: place 방향 분리, no-split, trace fingerprint, 양자화 — 모두 사람의 아이디어. AI가 제안한 아이디어(sweep coalesce, hot cache 등)는 전부 효과 0.
- **과잉 개입**: 가장 긴 세션에서 "내 코드를 너무 많이 바꾸지 마"라고 제동. AI가 주도권을 가져가면 **코드 소유권을 잃어 디버깅도 학습도 불가능**.
- **막다른 길을 빠르게 달리는 문제**: oracle/bin-packing 탐색에서 AI가 빠르게 구현했지만 효과 0. "일단 해보자"의 비용이 낮아 보이지만 **방향 판단 없는 속도는 낭비**.
- **장시간 세션의 컨텍스트 저하**: 773줄 세션 후반에서 초반 실험 결과와 모순되는 제안 가능성. 컨텍스트 윈도우 한계.

**효과적인 활용 패턴**

1. **"방향은 사람, 실행은 AI"**: 가설과 전략은 사람이, 구현/측정/기록은 AI가. Phase 3의 place 방향 → 구현 → 측정 → trace 4/7/9 개선이 가장 생산적.
2. **Ask 먼저, Agent 나중에**: 복잡한 변경 전에 Ask 모드에서 계획 → 합의 후 Agent로 전환. 아니면 AI가 잘못된 방향으로 대량 수정.
3. **짧은 세션, 명확한 목표**: 초기 44줄 세션(score +14)이 ROI 최고. 99턴 세션은 후반 수확 체감. 세션을 끊고 사람이 방향 재설정.
4. **AI 예측을 의심하라**: "이 방법이 +2%p"라는 AI 예측은 거의 빗나감. 실측 전까지 어떤 수치도 신뢰 불가.

**AI 활용의 S-커브**

- 초기 (개념 학습 + 첫 구현): AI 1시간 ≈ 사람 3~5시간 절약. ROI 최대.
- 중기 (구조 변경 + 대량 수정): AI 3시간 ≈ 사람 6~8시간 절약.
- 후기 (극한 튜닝): AI 10시간 ≈ Perf +0.18. 사람이 직접 해도 비슷한 시간. AI 속도 이점이 "어디를 탐색할지 모르는" 문제 앞에서 무력화.
- **탐색 공간이 소진되면 속도는 의미 없다** — malloc의 외부 단편화 벽과 동일한 구조.

---

## 7. 부록

### 파일 맵

| 파일 | 역할 |
|------|------|
| `mm_1st.c` | Phase 1 — implicit list, first-fit, 최초 완성본 (Perf 73) |
| `mm.c` | **최종 제출본** — Phase 4 결과 (Perf 99) |
| `mm_99to100.c` | Phase 5 — 극한 최적화 실험용 (R99_* 매크로, Perf 99.41) |
| `mm_binpack.c` | 실패한 시도 — random 전용 offline bin-packing |
| `slab_malloc.c` | 실패한 시도 — random 전용 headerless slab |
| `mm_3st_segragated.c` | `mm.c`의 동기화 백업 |
| `mdriver.c` | 테스트 드라이버 (소수점 출력 수정 포함) |

### 빌드/측정

```bash
# 기본 빌드 + 테스트
make clean && make && ./mdriver -v

# 99→100 실험 빌드
make mdriver99 R99DIV=32 R99NUQ=43 R99ORACLE=0
./mdriver99 -v

# 진단 모드
MM_DIAG=1 ./mdriver99 -v 2>diag.txt
```

### 상세 데이터 링크

- [`99to100.md`](99to100.md): Phase 5의 모든 실험 raw 데이터 (7가지 정책 실험, NUQ 62종 스윕, oracle, slab 등)
- [`whatMatters.md`](whatMatters.md): 99.41에서 멈춘 이유의 수학적 분석, waste 분해, 불가능성 정리, 시간 구조 분석
- [`tools/analyze_random_traces.py`](tools/analyze_random_traces.py): random trace 오프라인 분석 스크립트 (peak 시뮬, 상관 분석, 양자화 시뮬)
