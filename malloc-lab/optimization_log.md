Results for mm malloc:
trace  valid  util     ops      secs  Kops
 0       yes   99%    5694  0.005657  1007
 1       yes  100%    5848  0.003710  1576
 2       yes   99%    6648  0.006520  1020
 3       yes  100%    5380  0.004562  1179
 4       yes   66%   14400  0.000068213333
 5       yes   92%    4800  0.003416  1405
 6       yes   92%    4800  0.003285  1461
 7       yes   55%   12000  0.082269   146
 8       yes   51%   24000  0.170730   141
 9       yes   46%   14401  0.000602 23930
10       yes   46%   14401  0.000056258546
Total          77%  112372  0.280875   400



Perf index = 46 (util) + 27 (thru) = 73/100

/* 
    * Compute and print the performance index 
    */
if (errors == 0) {
avg_mm_throughput = ops/secs;

p1 = UTIL_WEIGHT * avg_mm_util;
if (avg_mm_throughput > AVG_LIBC_THRUPUT) {
    p2 = (double)(1.0 - UTIL_WEIGHT);
} 
else {
    p2 = ((double) (1.0 - UTIL_WEIGHT)) * 
    (avg_mm_throughput/AVG_LIBC_THRUPUT);
}

perfindex = (p1 + p2)*100.0;
printf("Perf index = %.0f (util) + %.0f (thru) = %.0f/100\n",
        p1*100, 
        p2*100, 
        perfindex);
} 
 * (UTIL_WEIGHT) and throughput (1 - UTIL_WEIGHT) to the performance
 * index. 
 */
#define UTIL_WEIGHT .60

Perf index = 60 × util + 40 × min(thru / AVG_LIBC_THRUPUT, 1.0)

주소순: 앞쪽에 모인 자투리들이 재사용이 잘 됨 (다음 요청도 앞쪽부터 보니까 자투리 만나면 쓰임)
LIFO: 앞쪽에 모인 자투리가 리스트 뒤로 밀려남 (새 free가 앞에 꽂히니까) → 재사용 안 됨 → 누적

[act 1]
병합시 rover처리: rover는 bp < rover < next bp 일 때 rover = bp
rover 갱신은 언제: 다음 블록부터 한다 - 마지막 탐색 블록은 이미 할당되었다 / init, find_fit시마다

 rover를 기억해도 요구하는 메모리 크기는 매번 달라질텐데 의미가 있나?
    "요청 크기가 매번 달라도 의미 있다. 단, 두 가지 조건이 충족될 때:"
        남은 free 블록이 충분히 크다 (split 후 자투리가 작지 않다)
        요청 크기 분포가 어느 정도 일관성 있다 (극단적으로 들쑥날쑥하지 않다)
rover가 힙 마지막 블록이면? - 그럴 수 없음

cp mm_1_nFit.c mm.c
make clean && make && ./mdriver -v

trace  valid  util     ops      secs  Kops
 0       yes   90%    5694  0.001727  3297
 1       yes   91%    5848  0.000825  7091
 2       yes   95%    6648  0.002537  2620
 3       yes   97%    5380  0.002178  2470
 4       yes   66%   14400  0.000065221198
 5       yes   91%    4800  0.002092  2294
 6       yes   90%    4800  0.001886  2545
 7       yes   55%   12000  0.099334   121
 8       yes   51%   24000  0.147992   162
 9       yes   30%   14401  0.298842    48
10       yes   53%   14401  0.000096150481
Total          73%  112372  0.557575   202

Perf index = 44 (util) + 13 (thru) = 58/100

## 시도 1: implicit + next fit (실패)
파일: mm_v1_implicit_nextfit.c
가설: 71 → 72~74 예상
결과: 71 → 58 (-13점)
배운 것:
  1. next fit이 trace 7-8엔 큰 효과 없음 (Kops 미미)
  2. next fit이 trace 9 realloc 패턴에 치명적 (500배 느려짐, util 16%p 감소)
  3. trace 0-6에서 빨라진 건 점수에 영향 없음 (이미 thru 만점 구간)
  4. "느린 trace에 평균이 좌우된다"는 가설 재확인 - trace 9 하나가 평균 박살냄
다음 가설:
  - next fit은 realloc 패턴에 약함. explicit list로 가야 함.
  - explicit list는 자료구조 자체가 free 블록만 보니까 next fit의 약점이 사라짐

  Results for mm malloc:
trace  valid  util     ops      secs  Kops
 0       yes   97%    5694  0.000128 44554
 1       yes   98%    5848  0.000165 35442
 2       yes   98%    6648  0.000168 39642
 3       yes   99%    5380  0.000194 27789
 4       yes   66%   14400  0.000199 72398
 5       yes   93%    4800  0.000214 22399
 6       yes   90%    4800  0.000204 23506
 7       yes   55%   12000  0.000240 50063
 8       yes   51%   24000  0.000550 43628
 9       yes   34%   14401  0.001313 10972
10       yes   29%   14401  0.000298 48277
Total          74%  112372  0.003672 30602

Perf index = 44 (util) + 40 (thru) = 84/100