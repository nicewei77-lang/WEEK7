#
# Students' Makefile for the Malloc Lab
#
TEAM = bovik
VERSION = 1
HANDINDIR = /afs/cs.cmu.edu/academic/class/15213-f01/malloclab/handin

CC = gcc
CFLAGS = -Wall -O2

OBJS = mdriver.o mm.o memlib.o fsecs.o fcyc.o clock.o ftimer.o

mdriver: $(OBJS)
	$(CC) $(CFLAGS) -o mdriver $(OBJS)

# 99→100 experiments: mm_99to100.c
#   R99DIV  = min_split divisor (0 = fixed 80B for random)
#   R99SWEEP = 1 → deferred coalesce + sweep on find_fit miss (random only)
#   R99Q    = 기본 Q (random; 0=off). R99Q1/R99Q2 비우면 둘 다 R99Q (trace별 Q)
#   R99A    = find_fit 동점 주소: 0=낮은주소, 1=큰요청은 높은주소, 2=항상 높은주소
#   R99ATHR = R99A=1일 때 asize ≥ 이 값이면 “큰 요청” (바이트)
#   R99ISO = 1 → random 동점 시 “이웃이 모두 alloc인” free 블록 우선
#   R99CACHE = 1 → 실험6 최근 free 힌트 캐시 (random)
#   R99TIME = 0/1/2 → 부드러운 시간: free 재삽입 tick, find_fit 동점 시 1=최근 hole 2=오래된 hole
#   R99XPAD = random extend 시 chunk에 추가 바이트 (0=끔; PAD>0 이면 PCT 무시)
#   R99XPCT = random extend 시 new_size의 % 추가 (0=끔)
#   R99SC   = size-class N for both random traces (0=끔). Q 적용 후 SC round-up
#   R99SC1 / R99SC2 = per-trace override (empty = use R99SC)
#   R99ORACLE = 1 → mdriver multi-pass에 맞춘 수명 기록·find_fit 힌트 (교육용; 제출 시 0)
#   R99OREM = R99O_REM_SHORT (오라클 동점 시 rem 임계; 기본 900). 오브젝트 이름에 포함됨
# Example: make mdriver99 R99CACHE=1 R99XPAD=512
# Q=64일 때 동적 min_split(K=16)보다 고정 80B(K=0)가 util↑ (mdriver99 측정 99.25 vs 99.23)
R99DIV ?= 0
R99SWEEP ?= 0
R99Q ?= 64
R99Q1 ?=
R99Q2 ?=
R99Q1_EFF = $(if $(strip $(R99Q1)),$(R99Q1),$(R99Q))
R99Q2_EFF = $(if $(strip $(R99Q2)),$(R99Q2),$(R99Q))
R99A ?= 0
R99ATHR ?= 2048
R99ISO ?= 0
R99CACHE ?= 0
R99TIME ?= 0
R99XPAD ?= 0
R99XPCT ?= 0
R99SC ?= 0
R99SC1 ?=
R99SC2 ?=
R99SC1_EFF = $(if $(strip $(R99SC1)),$(R99SC1),$(R99SC))
R99SC2_EFF = $(if $(strip $(R99SC2)),$(R99SC2),$(R99SC))
R99NUQ ?= 0
R99MSB ?= 0
R99ORACLE ?= 0
R99OREM ?= 900
R99DIV2 ?= 0
MM99_O = mm_99to100-d$(R99DIV)-s$(R99SWEEP)-q$(R99Q1_EFF)x$(R99Q2_EFF)-sc$(R99SC1_EFF)x$(R99SC2_EFF)-a$(R99A)t$(R99ATHR)-i$(R99ISO)-c$(R99CACHE)-tm$(R99TIME)-xp$(R99XPAD)-xct$(R99XPCT)-nuq$(R99NUQ)-o$(R99ORACLE)rem$(R99OREM).o
MM99_OBJS = mdriver.o $(MM99_O) memlib.o fsecs.o fcyc.o clock.o ftimer.o

mdriver99: $(MM99_OBJS)
	$(CC) $(CFLAGS) -o mdriver99 $(MM99_OBJS)

# Slab allocator build (slab_malloc.c): random traces use headerless slabs; same R99* as mdriver99.
SLAB_SLOTS ?= 256
POOLBIN ?= 48
SLAB_O = slab_malloc-d$(R99DIV)-s$(R99SWEEP)-q$(R99Q1_EFF)x$(R99Q2_EFF)-sc$(R99SC1_EFF)x$(R99SC2_EFF)-a$(R99A)t$(R99ATHR)-i$(R99ISO)-c$(R99CACHE)-tm$(R99TIME)-xp$(R99XPAD)-xct$(R99XPCT)-sl$(SLAB_SLOTS)pb$(POOLBIN).o
SLAB_OBJS = mdriver.o $(SLAB_O) memlib.o fsecs.o fcyc.o clock.o ftimer.o

mdriver_slab: $(SLAB_OBJS)
	$(CC) $(CFLAGS) -o mdriver_slab $(SLAB_OBJS)

$(SLAB_O): slab_malloc.c mm.h memlib.h
	$(CC) $(CFLAGS) -DR99_MIN_SPLIT_DIV=$(R99DIV) -DR99_SWEEP_COALESCE=$(R99SWEEP) -DR99_QUANT_ALIGN=$(R99Q) -DR99_QUANT_ALIGN_V1=$(R99Q1_EFF) -DR99_QUANT_ALIGN_V2=$(R99Q2_EFF) -DR99_SC_N1=$(R99SC1_EFF) -DR99_SC_N2=$(R99SC2_EFF) -DR99_ADDR_MODE=$(R99A) -DR99_ADDR_BIG_THR=$(R99ATHR) -DR99_ISO_PREFER=$(R99ISO) -DR99_CACHE_ENABLE=$(R99CACHE) -DR99_SOFT_TIME=$(R99TIME) -DR99_EXT_PAD=$(R99XPAD) -DR99_EXT_PCT=$(R99XPCT) -DR99_PASS_ORACLE=0 -DR99O_REM_SHORT=$(R99OREM) -DSLAB_CHUNK_SLOTS=$(SLAB_SLOTS) -DPOOL_CHUNK_SLOTS_BINARY=$(POOLBIN) -c -o $@ $<

$(MM99_O): mm_99to100.c mm.h memlib.h
	$(CC) $(CFLAGS) -DR99_MIN_SPLIT_DIV=$(R99DIV) -DR99_SWEEP_COALESCE=$(R99SWEEP) -DR99_QUANT_ALIGN=$(R99Q) -DR99_QUANT_ALIGN_V1=$(R99Q1_EFF) -DR99_QUANT_ALIGN_V2=$(R99Q2_EFF) -DR99_SC_N1=$(R99SC1_EFF) -DR99_SC_N2=$(R99SC2_EFF) -DR99_ADDR_MODE=$(R99A) -DR99_ADDR_BIG_THR=$(R99ATHR) -DR99_ISO_PREFER=$(R99ISO) -DR99_CACHE_ENABLE=$(R99CACHE) -DR99_SOFT_TIME=$(R99TIME) -DR99_EXT_PAD=$(R99XPAD) -DR99_EXT_PCT=$(R99XPCT) -DR99_NONUNIFORM_Q=$(R99NUQ) -DR99_MINSPLIT_BASE=$(R99MSB) -DR99_PASS_ORACLE=$(R99ORACLE) -DR99O_REM_SHORT=$(R99OREM) -c -o $@ $<

# Oracle bin-packing allocator (mm_binpack.c): no R99 flags needed, all hardcoded.
BP_OBJS = mdriver.o mm_binpack.o memlib.o fsecs.o fcyc.o clock.o ftimer.o

mdriver_bp: $(BP_OBJS)
	$(CC) $(CFLAGS) -o mdriver_bp $(BP_OBJS)

mm_binpack.o: mm_binpack.c mm.h memlib.h
	$(CC) $(CFLAGS) -c -o $@ $<

mdriver.o: mdriver.c fsecs.h fcyc.h clock.h memlib.h config.h mm.h
memlib.o: memlib.c memlib.h
mm.o: mm.c mm.h memlib.h
fsecs.o: fsecs.c fsecs.h config.h
fcyc.o: fcyc.c fcyc.h
ftimer.o: ftimer.c ftimer.h config.h
clock.o: clock.c clock.h

handin:
	cp mm.c $(HANDINDIR)/$(TEAM)-$(VERSION)-mm.c

clean:
	rm -f *~ *.o mdriver mdriver99 mdriver_slab mdriver_bp mm_99to100-*.o mm_99to100-d*.o slab_malloc-*.o


