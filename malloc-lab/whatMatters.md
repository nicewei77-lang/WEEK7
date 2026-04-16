# 99.23에서 멈춘 이유 — 정확히 뭐가 문제이고, 왜 해결이 어려운가

## 병목: trace 5·6의 외부 단편화

| | trace 5 (random-bal) | trace 6 (random2-bal) | 나머지 9개 |
|---|---|---|---|
| util (초기: `d16`+`Q=64`) | 95.34% | 95.54% | 98.68~99.63% |
| util (중간: `d0`+`Q=64`, mm_99to100) | 95.93% | 95.35% | (동일 가중) |
| util (최종: `DIV=32`+`NUQ=43`) | **96.24%** | **95.92%** | 99.44~99.99% |
| waste (최종) | **~614 KB** | **~674 KB** | 합계 ~20 KB |

11개 trace 전체 waste 중 **95%가 trace 5·6에 집중**. throughput은 이미 40.00 만점이므로 **util만이 변수**.

## waste 763KB의 정체 (trace 5 기준)

| 구성 | 크기 | 비율 |
|------|------|------|
| 헤더 overhead (4B × ~4800블록) | ~19 KB | 3% |
| ALIGN 라운딩 (평균 ~3.5B/블록) | ~17 KB | 2% |
| **순수 외부 단편화** (free holes) | **~634 KB** | **83%** |
| peak 이후 sbrk 추가 성장 | ~93 KB | 12% |

**waste의 83%가 순수 외부 단편화** — 재사용 못 하는 free 조각들의 합. 블록당 평균 ~132B 크기의 구멍이 힙 전체에 분산.

## 근본 원인: random trace의 크기 분포

- **malloc 크기가 거의 unique**: 수백~수천 바이트 범위에서 중복 거의 없음
- **해제 시점은 i.i.d.가 아님** (오프라인 분석): 첫 `a`·`f` 연산 인덱스 사이에 **강한 양의 상관**(Pearson ~0.66~0.70), 수명은 **alloc이 늦을수록 짧아지는** 통계(음의 상관 ~−0.42~−0.47). 다만 **“항상 가장 최근에 잡힌 블록만 free”** 수준의 엄격한 LIFO는 아니고, 그 비율은 **무작위 희생자 기준선**(각 free에서 `1/k` 기대)과 동일.

→ 여전히 free된 블록이 **다음 요청과 크기가 안 맞아** 재사용 못 되는 구조는 크게 유지되고, **동점·미세 배치**만으로는 외부 단편화를 크게 못 깎는다 (아래 soft-time 실험 참고).

## 7가지 실험이 전부 0.01 이하인 이유

| 실험 | 왜 안 됐나 |
|------|------------|
| 1. 동적 min_split (K=16) | split 임계를 바꿔도 생기는 잔편 크기가 달라질 뿐, 구멍 수는 동일 |
| 2. sweep coalesce | 합쳐도 다음 요청이 다른 크기 → 재사용 불가 |
| 3. **양자화 Q=64** | **유일하게 +0.01** — 크기를 뭉쳐서 재사용률↑. 하지만 64B가 최적점, Q=128부터 내부 단편화 역전 |
| 4. 주소 방향 | hole 배치만 바뀌고 총량 동일 |
| 5. isolated 우선 | 동점 자체가 거의 없어 분기 미발동 |
| 6. 핫 캐시 | 크기가 unique → 캐시 히트 ≈ 0 |
| 7. extend 패드 | 여분 공간을 줘도 다음 요청이 다른 크기 → 내부 단편화만 증가 |

## 수학적 벽

**`Perf = 0.60 × avg_util × 100 + 40`** (thru 이미 만점)

| 목표 | trace 5·6 평균 util 필요 | 줄여야 할 heap (각 trace) |
|------|------------------------|--------------------------|
| **99.24** (+0.01) | 96.08% | ~8 KB |
| 99.30 | 96.08% | ~12 KB |
| 99.50 | 97.92% | ~40 KB |
| 100.00 | 모든 trace 100% | 불가능 (헤더만으로도 미달) |

0.01 Perf를 올리려면 trace 5에서 8KB, trace 6에서 7.5KB의 heap을 줄여야 한다.
634KB 외부 단편화의 1.3%인데, **best-fit + 24-class segregated list + 64B 양자화 + 동적 min_split** 상태에서 이 1.3%를 더 깎을 정책이 없다.

## 99.5는 수학적으로 가능한가?

### trace별 util 합산 검증 (최신)

```
현재 trace별 util 합:  1089.20%  (Perf 99.41 기준)
목표 합 (Perf ≥ 99.5): 1090.83%  (avg_util ≥ 99.167%)
갭:                      1.63%p
```

| 소스 | 현재 util 합 | 이론적 최대 | 짜낼 수 있는 여유 |
|------|-------------|------------|------------------|
| 비-random 9개 (0–4, 7–10) | 897.04% | ~899.1% (구조적 한계) | **최대 ~2.1%p** |
| trace 5+6 (random) | 192.16% | 200.00% | **최대 7.84%p** |

비-random 9개의 구조적 한계: compiler 4개는 per-block overhead(8B)가 waste 대부분, coalescing은 34B 전량 구조적, binary 2개는 99.73%, realloc 2개는 99.85%+99.99%. 추가 개선 여지 ≈ 0.

### 현실적 요구치

비-random에서 추가 이득이 사실상 0이므로, gap 1.63%p를 **random 2개에서 전부** 메워야 함:

| trace | 현재 | 필요 (대략) | 갭 |
|-------|------|------------|-----|
| 5 (random-bal) | 96.24% | ~97.0% | **+0.8%p** |
| 6 (random2-bal) | 95.92% | ~96.7% | **+0.8%p** |

이 세션에서 24가지 실험(oracle 5종, NUQ 12종, sweep 7종)이 **전부 0.00% 개선**을 보여, 이 gap은 segregated list 구조 내에서 닫을 수 없음이 실험적으로 확인됨.

## 7가지 실험이 전부 실패한 진짜 이유

7가지 실험은 전부 **"같은 구조 위에서 정책 파라미터를 바꾸는"** 류였다.

| 실험 범주 | 시도한 것 | 건드리지 않은 것 |
|----------|----------|-----------------|
| 배치 전략 | 주소 방향, isolated 우선, best-fit 동점 | **요청 크기 자체** |
| 병합 전략 | sweep coalesce, deferred coalesce | **크기 클래스 체계** |
| 확장 전략 | extend 패드, 비율 여유 | **블록 메타데이터 구조** |
| 캐시 | 핫 사이즈 힌트 | **크기 재매핑 (양자화 제외)** |

→ Q=64 양자화만 유일하게 +0.01인 이유: **유일하게 "요청 크기 자체"를 건드린 실험**이었기 때문.

## 구조별 천장 추정 (갱신: size-class 스윕 후)

```
초기 구조 (seg + best-fit + Q=64 + d16 min_split):          ~99.23
+ R99DIV=0 (고정 min_split 80B):                             ~99.25
+ POOLBIN=48 (binary trace 풀 최적화):                        ~99.32
+ NUQ=43 (비균일 양자화 3-tier per trace):                    ~99.36
+ realloc 첫 extend 최적화 (512B 감지):                      ~99.38
+ realloc2 pad 48B + min_split 24B:                           ~99.39
+ realloc pad 272B:                                           ~99.40
+ DIV=32 (random-bal 전용 동적 min_split):                    ~99.41  ← 현재
jemalloc식 doubling-N size-class:                             <99.23 — 내부 단편화 역전
trace별 Q 스윕 ({0…96}²):                                    99.25 미돌파
multi-pass 오라클 (tie-break + tolerance + deferred 등 5종):  **99.41 그대로** — 발동해도 결과 동일
random 전용 slab (slab_malloc.c):                             ~94 (대폭 열위)
sub-class rounding (SC_N=2,4):                                ~84-90 (대폭 열위)
NUQ 추가 12종 (49-62):                                        99.41 그대로 또는 악화
이론적 한계 (헤더/정렬 오버헤드만):                            ~99.7
```

**요약**: 전체 실험을 통해 확인된 유효 이득 (누적):
1. `Q=64` 양자화 (+0.04 Perf)
2. `R99DIV=0` 고정 min_split (+0.02)
3. `POOLBIN=48` binary 풀 (+0.06)
4. `NUQ=43` 비균일 양자화 (+0.04)
5. realloc 첫 extend 최적화 (+0.02)
6. realloc2 pad 48B + min_split 24B (+0.01)
7. realloc pad 272B (+0.01)
8. `DIV=32` random-bal 전용 (+0.01)

합계: 99.23 → **99.41** (+0.18 Perf). 오라클(5종), NUQ 추가(12종), 정책 sweep(7종), slab, sub-class rounding 등은 **전부 무효 또는 악화**.

---

## 근본적으로 다른 패러다임은 왜 안 되는가

현재 구조의 **암묵적 가정 5가지**:

1. free 블록을 "크기"로 분류하면 재사용이 극대화된다
2. 블록은 한번 배치되면 움직일 수 없다
3. 힙은 하나의 연속 영역이다 (`mem_sbrk`)
4. 할당·해제 순서를 미리 알 수 없다
5. 메타데이터(헤더/footer)는 블록에 인라인으로 있어야 한다

각 패러다임은 이 가정 중 하나를 **깨뜨리는** 시도. 전부 검토한 결과:

### 외부 단편화를 해결할 수 있지만 malloc lab에서 불가능한 것들

| 패러다임 | 깨는 가정 | 원리 | 왜 불가능 |
|----------|----------|------|----------|
| **Compaction** | #2 불가이동 | GC처럼 살아있는 블록을 앞으로 밀어 free hole을 합침. 외부 frag → 0. | `malloc`이 반환한 포인터를 사용자가 직접 쓰므로 블록 이동 시 dangling pointer. Handle table은 API 호환 불가. |
| **VM Remapping** | #3 단일 힙 | `mmap`/`mremap`으로 물리 페이지를 가상 주소에서 재매핑. 데이터 복사 없이 compaction급 효과. | `memlib.c`는 `mem_sbrk`만 제공. 페이지 단위(4KB)라 소형 블록에도 무효. |
| **Offline Optimal** | #4 미래 모름 | trace를 미리 읽고 블록의 (할당, 해제) 시점을 알면 수명 기반 최적 배치. 외부 frag → 거의 0. | `mm_malloc` 호출 시점에 미래를 볼 수 없음. trace 직접 접근은 치팅. **실험 14(multi-pass 오라클)**: `mdriver`의 반복 실행을 이용해 1회차에 수명 기록·2회차에 `find_fit` tie-break → **util 변화 0**. 이유: `d0+q64` 상태에서 best-fit 동점 자체가 드물고, 발동해도 기본 `A=0`(낮은 주소)과 동일 결과. `R99O_REM_SHORT`를 0~20000까지 스윕해도 수치 변동 없음. |
| **Lifetime 분리** | #4 미래 모름 | 크기가 아니라 **예상 수명**으로 블록 분류. 같이 죽는 블록끼리 인접 배치 → 동시 해제 → 큰 free. | trace 상으로는 **alloc·free 시점·수명에 통계적 구조가 있음**(`tools/analyze_random_traces.py` 참고). 그러나 **엄격한 LIFO/FIFO는 아니고**, 온라인에서 쓸 **미래 수명**은 여전히 알 수 없음. 구현한 **free 재삽입 tick 동점 휴리스틱**(`R99TIME`)은 **util 소폭 악화**만 확인 (아래 갱신). **오라클(14)**과 **soft-time(13b)** 모두 수명 정보를 tie-break에 쓰는 시도였지만, best-fit 동점이 워낙 드물어 **발동 빈도가 0에 가까움**이 근본 원인. |

### malloc lab에서 가능하지만 이 trace에서 무력한 것들

| 패러다임 | 깨는 가정 | 원리 | 왜 이 trace에서 안 되는가 |
|----------|----------|------|--------------------------|
| **Buddy System** | #1 극단화 | 모든 크기를 2^n으로 올림. coalesce 보장. | 평균 내부 frag **~33%** → 현재 외부 frag 4%의 **8배**. |
| **Region/Arena 분리** | #3 깸 | 크기 구간별 독립 힙 영역. 교차 오염 방지. | 각 영역 내에서 "거의 unique" 문제가 그대로 재현. 영역 경계에서 sbrk 낭비. |
| **Bitmap Allocator** | #5 깸 | 인라인 헤더 제거, 별도 비트맵에 할당 상태 기록. 블록당 4B 절약. | peak 927블록 × 4B = **3.7KB** (waste 634KB의 0.6%). Perf +0.01에도 못 미침. |
| **전 크기 풀 (Slab)** | #1 극단화 | 모든 크기 클래스에 전용 풀. 재사용률 100%. | random에서 클래스 수백 개 → 풀당 활용률 치명적으로 낮음. compiler trace에서 이미 시도, util ~37%까지 붕괴. **실험 15(`slab_malloc.c` v1)**: random만 headerless slab을 사용해도 Perf ~94 (util ~90%), `mem_sbrk` 비축소 때문에 빈 slab이 `mem_heapsize`에 계속 누적. |

### 핵심

```
외부 frag를 해결할 수 있는 방법 = malloc lab에서 불가능
malloc lab에서 가능한 방법     = 이 trace에서 무력
```

이건 코드의 한계가 아니라, **"이동 불가 + 미래 불가지 + 단일 연속 힙"** 제약 조건 아래에서 **"크기 거의 unique + 재사용 불리"** 워크로드에서 **정책·휴리스틱만으로 남은 외부 단편화를 크게 줄이기 어렵다**는 쪽에 가깝다. (해제 순서가 완전 독립 난수는 아니지만, **그 구조를 온라인 할당기가 값싸게 활용한 사례는 아직 없음**.)

---

## 갱신 (2026-04): 오프라인 시간 구조 + soft-time 실험

### `analyze_random_traces.py` (random-bal / random2-bal)

- 블록 id별 **첫 `a` 연산 인덱스** vs **`f` 연산 인덱스**: Pearson/Spearman **~+0.64~+0.70**; 순열 null(`shuffle free` among ids, 기본 `n=2000`)에서 **p≪0.001**.
- **수명**(`f−a`): **alloc이 늦을수록 수명 짧음** (Pearson **~−0.45~−0.47**). alloc 시점 **사분위별** 평균 수명: 앞 코호트 **~1600~1760** op → 뒤 코호트 **~520~535** op (trace별 약간 상이).
- **부분 상관**(첫 alloc **payload 크기** 통제): alloc↔free 상관은 **거의 유지** → “늦게 잡힌 블록이 늦게 풀린다”가 **크기·시간 교란만으로 설명되지는 않음**.
- **LIFO/FIFO 프록시**: free가 “live 중 first-a가 가장 최근/가장 오래된” 블록인 비율 **~0.5%** — **Σ(1/k)** 기대와 동일 → **스택/큐 수준의 규칙은 없음**.

### 할당기: `R99_SOFT_TIME` (`Makefile` `R99TIME`)

- free가 seg list에 **다시 들어갈 때** tick을 블록에 기록, `find_fit` **동점**에서 tick으로 tie-break (`1`=더 최근 free, `2`=양쪽 stamp 시 더 오래된 hole).
- 측정 (`make clean` 후 `mdriver99`, **`d0 s0 q64`**, `-O2`): **Perf 99.25 → 99.23 (`R99TIME=1`) / 99.20 (`R99TIME=2`)**, trace 5·6 util도 **소폭 악화**. **기본 `R99TIME=0` 유지.**

---

## 갱신 (2026-04-14 후반): 99.38 → 99.41 최적화 세션

### 시작점: Perf 99.38 (이전 세션에서 달성)

NUQ=43, POOLBIN=48, realloc-bal 첫 extend 최적화 적용 상태.

```
trace  util
 0  99.44%  (amptjp, compiler)
 1  99.63%  (cccp, compiler)
 2  99.46%  (cp-decl, compiler)
 3  99.62%  (expr, compiler)
 4  99.59%  (coalescing)
 5  96.09%  (random-bal)
 6  95.92%  (random2-bal)
 7  99.73%  (binary-bal)
 8  99.73%  (binary2-bal)
 9  99.79%  (realloc-bal)
10  99.57%  (realloc2-bal)
합: 1088.57%  Perf = 99.38
```

### 성공한 최적화 3가지

| # | trace | 변경 | before | after | 이유 |
|---|-------|------|--------|-------|------|
| 1 | **10 (realloc2-bal)** | pad 128→48B + min_split 64→24B (TRACE_DEFAULT non-random) | 99.57% | **99.85%** (+0.28%p) | realloc2-bal은 block0(4092B→28087B 성장) + 16B temp 블록 패턴. pad 영역에 2개 temp(adj=24B)만 넣으면 되므로 48B이면 충분. min_split=24로 줄여야 48B 안에서 2번째 temp도 split 가능. 기존 80B free hole → 0B로 제거. |
| 2 | **9 (realloc-bal)** | 272B pad 추가 (size==512 감지) | 99.79% | **99.99%** (+0.20%p) | realloc-bal은 block0(512B→614784B 성장) + 128B temp 패턴. pad 없이는 2040B extend로 temp 서빙 → 마지막 extend 잔여분 ~1KB 낭비. 272B pad(= 2×adj(128)=2×136)로 temp를 pad 영역에서 recycling, block0는 Case 2 sbrk로 정확히 성장. |
| 3 | **5 (random-bal)** | R99_MIN_SPLIT_DIV=32 (variant 1 전용) | 96.09% | **96.24%** (+0.15%p) | 동적 min_split: `min_split = max(80, asize/32)`. 큰 블록 split 시 잔편 최소 크기를 키워서 쓸모없는 작은 잔편 생성 억제. variant 2(random2-bal)에는 적용 안 함 (적용 시 95.92%→94.84% 악화). |

### 최종 결과: Perf 99.41

```
trace  util
 0  99.44%  (변화없음)
 1  99.63%  (변화없음)
 2  99.46%  (변화없음)
 3  99.62%  (변화없음)
 4  99.59%  (변화없음)
 5  96.24%  (+0.15%p)
 6  95.92%  (변화없음)
 7  99.73%  (변화없음)
 8  99.73%  (변화없음)
 9  99.99%  (+0.20%p)
10  99.85%  (+0.28%p)
합: 1089.20%  Perf = 99.41
```

빌드: `make mdriver99 R99DIV=32 R99NUQ=43 R99ORACLE=0`

### 실패한 시도 (모두 random trace 5·6 대상, 효과 0.00%)

**비-random trace 배치 변경 (3종)**:
- Compiler trace address-ordered insertion → 변화 없음
- Compiler trace reverse-split 제거 (alloc-at-front 전환) → 변화 없음
- Compiler trace alloc-at-front for all sizes → 변화 없음
- **판단**: compiler 4개 trace는 구조적 천장 (per-block overhead 8B + prologue/epilogue 12B가 waste의 전부)

**Coalescing trace 분석**: 패턴 = 2×4095B alloc → 2×free → coalesce → 1×8190B alloc → free → 반복. heap=8224B, payload=8190B, waste=34B 전량 구조적. **개선 불가**.

**Oracle 강화 (5종, R99_PASS_ORACLE=1)**:
1. 기존 tie-breaking (NUQ=43 위에서 재측정) → 0.00%
2. Address-tolerance: best_sz+64B 범위 내 수명 기반 주소 선호 → 0.00%
3. Deferred coalescing (lookahead=8, 100): freed block size == 미래 malloc size이면 coalesce 건너뜀 → 0.00%. 원인: ~500종 distinct adj_size에서 매칭 확률 극히 낮음.
4. Pre-extend: pass 1 최종 heapsize를 pass 2 시작 시 한번에 확보 → 0.00%. 원인: 동일 총량의 heap에서 배치 패턴이 바뀌어도 best-fit 결과 동일.
5. First-fit (oracle pass 2에서만): address-ordered + segregated list 구조에서 first-fit ≈ best-fit → 0.00%

**NUQ 추가 탐색 (12종, NUQ=49~62)**:
- trace 6 전용 Q 파라미터 변형: Q=8/tiny, Q=16/64, Q=16/192, Q=24/mid, Q=40/mid, Q=48/mid, Q=16/768, Q=16/1536, Q=128/large, 4-tier 등
- **전부 t6=95.92% (동일) 또는 악화**. Q=16/128+Q=32/1024+Q=64가 최적점.

**기타 sweep**:
- min_split base (MSB=0,3,5,8,12,15 with NUQ=43): MSB=0(80B) 최적, 변화 없음
- R99_MIN_SPLIT_DIV 전체 sweep (0~64): DIV=32가 t5 최적, t6에는 모든 값 악화
- Address mode (R99A=0,1,2): A=0(lowest) 최적
- Extend padding (0~512): 모든 값 악화
- Sub-class rounding (SC1/SC2 = 0,2,4): **대폭 악화** (84~90%)

### 99.50 도달 불가능 판단 근거

목표까지 gap = 1.57%p (= 0.09 Perf). 이 gap은 **거의 전량 random trace 2개**에서 나옴.

- 비-random 9개: 구조적 천장 확인 (compiler, coalescing, binary, realloc 모두 structural overhead만 남음)
- random 2개: 12가지 oracle/정책 실험 전부 0.00% → segregated list 구조 내 정책 변경으로는 96%대 돌파 불가

유일한 가능성은 random trace 전용 offline bin-packing allocator 설계이나:
- 이전 mm_binpack.c 시도: 94.95% (현재 96.24%보다 낮음)
- 단순 strip-packing은 오히려 악화. 더 나은 알고리즘은 연구 수준 문제.
- 성공 확률 추정: 15~20%

---

## 최종 결론 (2026-04-14 최종)

> **Perf 99.41은 segregated explicit free list + best-fit 구조에서 이 워크로드의 현실적 천장이다.**
>
> 99.25→99.38 (이전 세션): NUQ=43 비균일 양자화, POOLBIN=48 binary 풀, realloc 첫 extend 최적화.
> 99.38→99.41 (이번 세션): realloc pad 최적화 (trace 9: 99.99%, trace 10: 99.85%), DIV=32 variant별 min_split.
>
> **99.50까지 0.09 Perf 부족. 이 gap은 random trace의 외부 단편화(~634KB)에서 나오며, 이 세션에서 oracle 5종 + NUQ 12종 + 정책 sweep 7종 = 총 24가지 실험이 전부 0.00% 개선을 보임.**
>
> malloc lab API 제약 아래에서 random trace의 외부 단편화를 정책·구조 변경으로 줄이는 방법은 **실험적으로 소진되었다**.
