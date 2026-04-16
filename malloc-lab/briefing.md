# Malloc Lab 브리핑

최종 결과: Perf **99.41** (73에서 시작)

---

## 1. Trace 파일은 이렇게 생겼다

mdriver는 `.rep` trace 파일을 읽어서 우리가 만든 `mm_malloc`, `mm_free`, `mm_realloc`을 호출한다. trace 형식:

```
39837156        ← 힙 최대 크기 (드라이버 내부용)
2400            ← 총 블록 ID 수 (alloc 요청 수)
4800            ← 총 연산 수 (alloc + free + realloc)
1               ← weight
a 0 5580        ← malloc(5580), 블록 ID=0에 할당
a 1 12722       ← malloc(12722), 블록 ID=1
f 0             ← free(블록 0)
r 0 640         ← realloc(블록 0, 640)
```

- `a id size` = malloc(size), 결과를 블록 id에 기록
- `f id` = free(블록 id)
- `r id size` = realloc(블록 id, size)

처음에 빈 힙이 있고, trace 연산을 순서대로 수행한다. **미래 요청을 모른 채** 매 연산을 처리해야 한다. 모든 trace는 마지막에 남은 블록을 전부 free하고 끝난다. 하지만 sbrk로 늘어난 힙은 줄어들지 않으므로, util 분모(힙 크기)는 **trace 실행 중 최대치 그대로** 남는다.

---

## 2. 11개 Trace 요약 — 각 trace는 뭘 시험하나

| # | 이름 | 패턴 | 핵심 |
|---|------|------|------|
| 0-3 | compiler (amptjp, cccp, cp-decl, expr) | 다양한 크기의 alloc→free, 실제 컴파일러 워크로드 기록 | 큰 블록 위주, first-fit으로도 util 99% |
| 4 | coalescing | `a(4095) a(4095) f f a(8190)` 반복 | 4095 두 개 free 후 8190 하나를 합쳐서 서빙해야 함 |
| 5-6 | random | 크기 1K~32KB, alloc/free 섞임, 크기 거의 unique | 외부 단편화의 주 무대. util 96%가 한계 |
| 7-8 | binary | `a(64) a(448)` 2000쌍 → 448 전부 free → 64 전부 free → `a(512)` 2000개 | 같은 크기끼리 모아야 coalesce 가능 |
| 9-10 | realloc | block0을 512→640→768→...계속 확장 + 임시 128B alloc/free | 에필로그 근처에서 sbrk 확장이 핵심 |

---

### Trace별 타임라인 — 무슨 일이 일어나는지

**binary trace** (trace 7):
```
Phase 1: malloc(64), malloc(448) × 2000쌍 = 4000블록 할당
          힙: [64A][448A][64A][448A][64A][448A]...

Phase 2: 448B 블록 2000개 전부 free (홀수 ID만)
          힙: [64A][448F][64A][448F][64A][448F]...

Phase 3: 64B 블록 2000개 전부 free (짝수 ID만)
          힙: [64F][448F][64F][448F]... → coalesce → [큰 free]

Phase 4: malloc(512) × 2000개
          이 큰 free 영역에서 512B를 연속 서빙해야 util이 높다
```

**realloc trace** (trace 9):
```
반복 패턴:
  r 0 (512→640)     block0을 128B 키움
  a 1 128            임시 블록 128B 할당
  f 이전 임시블록     이전 임시 블록 해제
  r 0 (640→768)     block0을 또 키움
  ...계속

block0이 에필로그 바로 앞에 있으면:
  [block0.....][epilogue]
  → sbrk(128)로 에필로그를 밀어내고 block0 확장. memcpy 없음. O(1).

block0 옆이 막혀 있으면:
  [block0][뭔가][epilogue]
  → 새 위치에 malloc → 전체 memcpy → 이전 block0 free → 힙 팽창
```

**coalescing trace** (trace 4):
```
반복:
  a 0 4095    a 1 4095    f 0    f 1    a 2 8190
              ↓
  [4095A][4095A]  →  [4095F][4095F]  →  [8190F]  →  [8190A]
  두 개가 붙어있어야 합쳐서 8190을 서빙 가능
```

**random trace** (trace 5-6):
```
a 0 5580    a 1 12722    a 2 7364    ...    (크기 전부 다름)
... 2400개 할당 중간중간 free ...
f 269    a 1644 23264    f 710    a 1645 6323    ...

할당과 해제가 섞이면서 힙에 크고 작은 구멍이 뚫림.
요청 크기가 거의 unique → free된 구멍에 딱 맞는 새 요청이 거의 없음.
→ 외부 단편화가 누적되는 구조.
```

---

## 3. 점수 공식 — 뭘 최적화해야 하나

```
Perf = 60 × avg_util + 40 × min(avg_thru / 600K, 1.0)
```

- **util** (60점): `max_total_payload / heap_size` — 아래 상세 설명
- **thru** (40점): ops/sec — 초당 몇 개 연산을 처리했나. 600K 이상이면 만점

### util 계산 — trace 실행 중에 무슨 일이 일어나나

mdriver는 trace의 모든 연산을 순서대로 실행하면서 **그 순간 살아있는 payload 합계**를 추적한다:

```
연산             total_size (살아있는 payload 합계)
a 0 5580         5580         ← malloc: +5580
a 1 12722       18302         ← malloc: +12722
a 2 7364        25666
f 0             20086         ← free: -5580
a 3 23102       43188         ← ★ 이 순간이 최대라면 max_total_size = 43188
f 1             30466         ← free: -12722
...
```

- `malloc(size)` → `total_size += size`
- `free(ptr)` → `total_size -= size`
- `realloc(ptr, newsize)` → `total_size += (newsize - oldsize)`

trace가 끝나면:
```
util = max_total_size / mem_heapsize()
       ─────────────   ──────────────
       trace 실행 중    trace 끝난 후
       payload 최대합   힙의 최종 크기
```

**분자** (`max_total_size`): 이상적인 할당기가 필요한 **최소한**의 힙 크기. 단편화도 헤더도 없는 완벽한 상태.

**분모** (`mem_heapsize()`): 우리 할당기가 실제로 sbrk한 힙의 **최종** 크기. 한번 늘어난 힙은 줄어들지 않는다.

```
예시:
  이상적:  [payload만 빽빽하게 43188B]
  현실:    [payload][헤더][구멍][payload][구멍][헤더][payload....]  = 51000B
  util = 43188 / 51000 = 84.7%

  차이 7812B = 헤더(3%) + 정렬(2%) + 외부 단편화(83%) + sbrk 성장(12%)
```

**util이 낮아지는 세 가지 원인**:
1. **외부 단편화**: free 후 남은 구멍이 흩어져 있어 재사용 불가 → sbrk 추가 → 분모 증가
2. **내부 단편화**: 정렬/헤더 때문에 요청보다 큰 블록 할당 → 분자는 요청 크기만 카운트하므로 직접 영향은 없지만, 블록이 커지면 힙 사용량이 늘어 분모 증가
3. **sbrk 과잉 확장**: 필요 이상으로 sbrk하면 분모만 커짐

**핵심**: segregated list를 쓰면 thru는 거의 무조건 만점(40/40). 이후 게임은 **util 한 줄 싸움**.

---

## 4. 가장 큰 점수 변화 3가지

### (1) Implicit → Segregated List: +11점 (73→84)

**Implicit list의 문제**: malloc 시 힙의 모든 블록(할당+free)을 순회하며 빈 공간 탐색. 블록 12,000개면 매번 12,000개 순회.

**Segregated list란**: free 블록만 크기별 버킷에 나눠 관리하는 구조.

```
seg_lists[24]:  크기 클래스별 doubly-linked free list 배열

  seg[0] → [24B free] ↔ [28B free] ↔ NULL          크기 16~31B
  seg[1] → [40B free] ↔ [56B free] ↔ NULL          크기 32~63B
  seg[2] → [72B free] ↔ [96B free] ↔ [120B free]   크기 64~127B
  seg[3] → [200B free] ↔ NULL                       크기 128~255B
  ...
  seg[23] → [큰 free들]                              크기 2^27B+
```

**크기 클래스 결정** (`get_class`):
```c
size >>= 4;  // 최소 16B → 2^4로 나눔
while (size > 1) { size >>= 1; idx++; }
// 결과: [16-31]→0, [32-63]→1, [64-127]→2, [128-255]→3, ...
```

**free 블록 구조** (최소 24B):
```
┌─────────┬────────┬────────┬─────────┐
│Header 4B│Pred 8B │Succ 8B │Footer 4B│
│size|...0│← 이전  │→ 다음  │size|...0│
└─────────┴────────┴────────┴─────────┘
```
Pred/Succ 포인터로 doubly-linked → insert O(1), remove O(1).

**핵심 연산**:
```
malloc(100) → asize = 104B → get_class(104) = 2 (64~127B 버킷)
  seg[2]에서 104B 이상인 블록 탐색 (best-fit)
  없으면 seg[3], seg[4]... 상위 버킷으로 올라감
  찾으면 remove_node → place (split 가능)

free(ptr) → coalesce 후 → get_class(크기) → 해당 버킷에 insert_node
```

**implicit과 비교**:

| | Implicit | Segregated |
|---|---|---|
| find_fit | 힙 전체 순회 O(n) | 버킷 내만 탐색 O(1)~O(수십) |
| free 블록 접근 | 할당 블록도 건너뜀 | free만 보임 |
| 최소 블록 | 16B | 24B (Pred/Succ 8B×2 추가) |
| 구현 복잡도 | 낮음 | 높음 |

**결과**: trace 7/8에서 12,000개 블록을 매번 순회하던 것이 해당 버킷만 보면 되므로 **146 Kops → 50,000 Kops (343배)**. thru가 27→40 만점.

**대가**: Pred/Succ 포인터 추가로 최소 블록이 16B→24B. util이 77%→74%로 오히려 하락. 하지만 thru 만점 달성(+13점)이 util 하락(-2점)을 압도해서 순 이득 +11점.

### (2) Place 방향 분리: +12점 (86→98)

`place()`에서 작은 블록은 free 영역의 **앞쪽**, 큰 블록은 **뒤쪽(에필로그 쪽)**에 배치:

```
방향 분리 O:  [64A][64A][64A]...[free][448A][448A]...[epi]
               ↑ 작은 것 모임         ↑ 큰 것 모임
              → 64 전부 free하면 전부 coalesce → 큰 free 하나

방향 분리 X:  [64A][448A][64A][448A][64A][448A]...[epi]
              → 64 free해도 448이 사이를 막음 → coalesce 불가
```

- binary trace: util 55% → **95%** (같은 크기끼리 모여서 coalesce 가능)
- realloc trace: util 35% → **99%** (block0이 에필로그 옆에 위치해서 sbrk 확장 가능)

### (3) Footer 제거 (prev_alloc bit): +1점 (98→99)

할당 블록의 footer 4B를 제거. 대신 다음 블록 헤더의 bit[1]에 "이전 블록이 할당 상태인가"를 기록:

```
헤더 32비트: [size 29비트] [prev_alloc 1비트] [alloc 1비트]
                            ↑ 정렬 때문에 항상 0인 비트를 활용
```

블록당 4B 절약. 4800블록이면 ~19KB 절약.

---

## 5. 핵심 인사이트 — 기억할 것들

### 자료구조

- **Segregated list = 해시 테이블**: `get_class()`가 해시 함수. 크기를 버킷 인덱스로 변환. 버킷 수보다 **해시 함수의 분포**가 중요.
- **Doubly-linked list의 가치**: coalesce 시 `remove_node` O(1). 이것 때문에 최소 블록이 16B→24B로 커지지만, O(1) 삭제를 사는 것은 가치 있는 trade-off.

### 메모리 관리

- **Coalesce가 전부**: 인접 free 블록을 합치지 못하면 외부 단편화 누적. place 방향 분리는 "나중에 coalesce가 잘 되도록 배치를 제어"하는 것.
- **"안 하는 것"이 최적화**: realloc에서 shrink split을 **제거**하자 util이 35%→99%. 잘라내면 다음 realloc에서 다시 키워야 하니까.
- **확장 가능한 방향에 배치하라**: 성장하는 블록(realloc)은 힙의 끝(에필로그 근처)에 놓아야 sbrk로 확장 가능. 중간에 놓으면 매번 전체 memcpy.
- **외부 단편화가 진짜 적**: 메타데이터(헤더/footer) 최적화의 천장은 5%. **83%는 순수 외부 단편화**. 구멍을 줄이는 것이 본질.

### 방법론

- **목적 함수부터 분석**: `Perf = 60×util + 40`. thru 만점 이후엔 util만 변수. "어떤 trace가 몇 %인지"로 코드 한 줄 안 쓰고 전략 수립 가능.
- **Amdahl's Law**: 빠른 곳을 더 빠르게 해도 의미 없다. 가장 느린 trace, 가장 낮은 util을 공략해야 한다.
- **측정이 먼저**: mdriver의 정수% 출력으로는 전략 불가. 소수점 출력을 추가한 뒤에야 "어디가 병목인지" 보였다.

---

## 6. Trace 5/6 (random) — 왜 외부 단편화를 없앨 수 없었나

최종 결과에서도 trace 5는 96.24%, trace 6은 95.92%. 다른 trace가 전부 99%+인데 여기만 96%. 이유를 그림으로 본다.

### 외부 단편화가 생기는 과정

random trace는 크기가 전부 다르다 (1KB~32KB, 중복 거의 없음). alloc과 free가 섞여 들어온다:

```
Step 1: 다양한 크기 할당
  [5580A][12722A][7364A][23102A][11642A][17524A] ...

Step 2: 중간중간 free → 구멍 발생
  [5580A][  free  ][7364A][  free  ][11642A][  free  ] ...
              ↑ 12722B       ↑ 23102B          ↑ 17524B

Step 3: 새 요청이 들어옴 — 크기가 다르다
  요청: malloc(15000)
  구멍들: 12722B, 23102B, 17524B
          ↑ 12722 < 15000 → 못 씀!
                   ↑ 23102에 넣음 → 8102B 자투리 남음

Step 4: 자투리가 누적
  [...][5580A][ free ][7364A][15000A][8102F][11642A][  free  ] ...
                                      ↑ 이 8102B 구멍에
                                        딱 맞는 요청이 올까?
                                        크기가 전부 unique니까 거의 안 옴.
```

이 과정이 4800번 반복되면:

```
최종 힙:
  [A][1247F][A][3891F][A][A][502F][A][8102F][A][2190F][A][A][6744F]...
       ↑         ↑         ↑        ↑         ↑           ↑
    크고 작은 구멍들이 힙 전체에 흩어짐 = 외부 단편화

  payload 합계: ~770KB
  힙 전체 크기: ~806KB
  구멍 합계:    ~36KB (= 사용 불가한 free 공간)
```

### 왜 해결이 안 되는가 — 세 가지 벽

**벽 1: 크기가 unique → 구멍 재사용 불가**

```
free된 구멍: 12722B
새 요청:     15000B, 8340B, 21577B, ...

12722B 구멍에 딱 맞는 요청이 올 확률 ≈ 0
→ best-fit으로 넣어도 자투리 발생
→ 자투리도 다음 요청과 크기 불일치
→ 구멍이 계속 쪼개지면서 누적
```

이게 **양자화(Q=64)**로 완화한 부분이다. 요청 크기를 64B 배수로 올리면:

```
양자화 전: 12722, 15000, 8340 → 전부 다른 크기
양자화 후: 12736, 15040, 8384 → 종류가 줄어서 매칭 확률 ↑

하지만 올림 때문에 내부 단편화도 ↑
Q=64가 "내부 frag 증가 < 외부 frag 감소"인 유일한 교차점
Q=128부터는 내부 frag가 더 커서 역효과
```

**벽 2: 블록 이동 불가 → 구멍을 합칠 수 없다**

```
이상적 해결 (compaction):
  [A][free][A][free][A][free]  →  [A][A][A][       free       ]
  할당 블록을 앞으로 밀어서 구멍을 하나로 모음

현실: malloc이 반환한 포인터를 사용자가 들고 있음
  char *p = malloc(100);  // p = 0x1000
  // compaction으로 블록을 0x800으로 옮기면?
  *p = 'x';  // ← 0x1000은 이미 다른 곳 → 크래시!

  → 한번 준 주소는 못 바꿈 → 구멍을 모을 수 없음
```

**벽 3: 미래를 모름 → 최적 배치 불가**

```
지금 12722B 구멍이 있다. 어떻게 할까?
  A) 지금 들어온 11000B 요청에 쓴다 → 1722B 자투리
  B) 나중에 12700B 요청이 오면 거의 딱 맞는데... 올까?

온라인 allocator는 미래 요청을 모르니까 A를 선택할 수밖에 없다.
oracle(미래를 아는 할당기)을 만들어 실험해봤지만 — 효과 0%.
best-fit 동점 자체가 거의 없어서 "다른 선택"을 할 기회가 없었다.
```

### 정리: random trace의 불가능성

```
해결 방법          외부 frag 해결?    malloc lab에서 가능?
─────────────────────────────────────────────────────
Compaction         O                 X (포인터 이동 불가)
VM Remapping       O                 X (sbrk만 있음)
Offline Optimal    O                 X (미래를 모름)
양자화             △ (완화만)         O → +0.04 Perf
─────────────────────────────────────────────────────
```

**결론**: random trace에서 96%는 이 세 가지 제약 아래의 실질적 천장. "해결할 수 있는 방법은 이 환경에서 쓸 수 없고, 쓸 수 있는 방법은 완화만 가능하다."

---

## 7. 실패에서 배운 것

| 시도 | 결과 | 교훈 |
|------|------|------|
| Next fit | -15점 | 이미 빠른 곳을 더 빠르게 해도 점수 불변. 느린 곳이 전체를 지배 |
| Sweep coalesce | 효과 0 | 합쳐도 다음 요청 크기가 달라서 재사용 불가 |
| 핫 캐시 | 효과 0 | random trace의 크기가 unique → 캐시 히트율 ≈ 0% |
| Slab allocator | Perf 94 | sbrk가 줄어들지 않아서 빈 slab이 heapsize에 누적 |
| Oracle (미래 정보 사용) | 효과 0 | best-fit 동점이 없어서 "다른 선택"을 할 기회 자체가 없음 |

**공통 교훈**: "더 좋은 정보"나 "더 빠른 실행"이 아니라, **배치(place)와 크기 조정(양자화)**만이 유효했다.

---

## 8. 구현 체크리스트 — 동료에게 추천하는 순서

```
1. Implicit list + first-fit + coalesce     → 기본 동작 확인 (~73점)
2. Segregated explicit free list            → thru 만점 달성 (~84점)
3. best-fit (버킷 내 최소 블록 선택)         → util 소폭 개선 (~86점)
4. realloc Case 2/3 최적화                  → realloc trace 개선
5. place 방향 분리 (asize >= 96이면 뒤쪽)   → 가장 큰 단일 개선 (~98점)
6. prev_alloc bit (footer 제거)             → 블록당 4B 절약 (~99점)
```

2번까지 하면 84점, 5번까지 하면 98점. **가장 ROI가 높은 건 5번 (place 방향 분리)**.
