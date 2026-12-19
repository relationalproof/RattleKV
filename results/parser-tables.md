# Parser and workload comparisons

[Interpretation and setup](parser.md)

Each table uses medians of all rounds in the named run. The change
and wins columns compare the two builds named in the heading. Wins
count strictly higher throughput or strictly lower values for the
other metrics in matched rounds. Each p99 entry uses the slowest
generator's p99 per sample. SINTERCARD uses LIMIT 10 with the tenth
match at position 21. The Redis column uses single-threaded Redis on
one CPU and RedisIO4 on four CPUs.

## Earlier builds on the original CPUs

[Raw samples](recheck.json)

Median host CPU utilization was 99.9%.

### Commands per second

| Workload | CPUs | Depth | base-3fdb694 | base-2ed8e1f | base-2ed8e1f vs base-3fdb694 | Wins |
|---|---:|---:|---:|---:|---:|---:|
| GET | 1 | 16 | 1,419,647 | 1,627,105 | +14.6% | 6/8 |
| MSET split | 4 | 16 | 2,384,841 | 3,254,312 | +36.5% | 4/8 |
| SINTERCARD | 4 | 16 | 1,727,704 | 1,835,318 | +6.2% | 6/8 |

### Server CPU in ns per command

| Workload | CPUs | Depth | base-3fdb694 | base-2ed8e1f | base-2ed8e1f vs base-3fdb694 | Wins |
|---|---:|---:|---:|---:|---:|---:|
| GET | 1 | 16 | 429.2 | 424.8 | -1.0% | 7/8 |
| MSET split | 4 | 16 | 446.2 | 373.5 | -16.3% | 7/8 |
| SINTERCARD | 4 | 16 | 636.9 | 611.2 | -4.0% | 7/8 |

### Main thread runnable wait as a percentage of elapsed time

| Workload | CPUs | Depth | base-3fdb694 | base-2ed8e1f | base-2ed8e1f vs base-3fdb694 | Wins |
|---|---:|---:|---:|---:|---:|---:|
| GET | 1 | 16 | 23.7 | 13.1 | -44.6% | 5/8 |
| MSET split | 4 | 16 | 17.0 | 25.4 | +48.8% | 4/8 |
| SINTERCARD | 4 | 16 | 21.3 | 21.1 | -0.7% | 3/8 |

### Worst generator p99 in ms

| Workload | CPUs | Depth | base-3fdb694 | base-2ed8e1f | base-2ed8e1f vs base-3fdb694 | Wins |
|---|---:|---:|---:|---:|---:|---:|
| GET | 1 | 16 | 3.435 | 3.087 | -10.1% | 4/8 |
| MSET split | 4 | 16 | 3.511 | 2.783 | -20.7% | 5/8 |
| SINTERCARD | 4 | 16 | 3.111 | 2.959 | -4.9% | 5/8 |

## Three builds and Redis with CPU 10 as the main thread

[Raw samples](parser-recheck.json)

Median host CPU utilization was 50.1%.

### Commands per second

| Workload | CPUs | Depth | base-3fdb694 | base-2ed8e1f | args-lazy | Redis | args-lazy vs base-3fdb694 | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| GET | 1 | 16 | 5,077,548 | 5,580,112 | 5,312,425 | 2,231,101 | +4.6% | 4/8 |
| MSET split | 4 | 16 | 6,386,256 | 7,045,725 | 7,557,196 | 1,201,353 | +18.3% | 5/8 |
| SINTERCARD | 4 | 16 | 3,811,706 | 3,872,354 | 3,542,183 | 845,234 | -7.1% | 3/8 |

### Server CPU in ns per command

| Workload | CPUs | Depth | base-3fdb694 | base-2ed8e1f | args-lazy | Redis | args-lazy vs base-3fdb694 | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| GET | 1 | 16 | 136.9 | 116.5 | 125.0 | 381.4 | -8.7% | 4/8 |
| MSET split | 4 | 16 | 241.8 | 227.3 | 214.4 | 2,974.5 | -11.3% | 7/8 |
| SINTERCARD | 4 | 16 | 380.2 | 371.3 | 399.7 | 4,298.5 | +5.1% | 3/8 |

### Main thread runnable wait as a percentage of elapsed time

| Workload | CPUs | Depth | base-3fdb694 | base-2ed8e1f | args-lazy | Redis | args-lazy vs base-3fdb694 | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| GET | 1 | 16 | 0.2 | 0.2 | 0.2 | 0.0 | -1.7% | 5/8 |
| MSET split | 4 | 16 | 10.3 | 17.3 | 11.0 | 0.9 | +6.9% | 1/8 |
| SINTERCARD | 4 | 16 | 0.8 | 1.4 | 2.1 | 0.5 | +149.1% | 4/8 |

### Worst generator p99 in ms

| Workload | CPUs | Depth | base-3fdb694 | base-2ed8e1f | args-lazy | Redis | args-lazy vs base-3fdb694 | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| GET | 1 | 16 | 0.679 | 0.403 | 0.459 | 1.291 | -32.4% | 5/8 |
| MSET split | 4 | 16 | 0.931 | 1.055 | 0.899 | 5.847 | -3.4% | 3/8 |
| SINTERCARD | 4 | 16 | 1.411 | 1.763 | 1.335 | 7.783 | -5.4% | 6/8 |

## Parser workloads with CPU 9 as the main thread

[Raw samples](parser-timing.json)

Median host CPU utilization was 89.7%.

### Commands per second

| Workload | CPUs | Depth | base-2ed8e1f | args-lazy | Redis | args-lazy vs base-2ed8e1f | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|
| GET | 1 | 1 | 247,604 | 229,574 | 200,005 | -7.3% | 4/6 |
| SET | 1 | 1 | 297,361 | 290,447 | 219,979 | -2.3% | 2/6 |
| MSET hot | 1 | 1 | 286,747 | 254,843 | 229,484 | -11.1% | 2/6 |
| GET | 1 | 16 | 2,148,669 | 1,718,513 | 884,612 | -20.0% | 3/6 |
| SET | 1 | 16 | 2,338,848 | 2,224,717 | 788,768 | -4.9% | 3/6 |
| MSET hot | 1 | 16 | 2,562,149 | 2,727,779 | 806,462 | +6.5% | 4/6 |
| MSET hot | 4 | 16 | 3,340,340 | 3,623,370 | 558,133 | +8.5% | 3/6 |
| MSET split | 4 | 16 | 3,562,172 | 3,315,741 | 751,147 | -6.9% | 2/6 |

### Server CPU in ns per command

| Workload | CPUs | Depth | base-2ed8e1f | args-lazy | Redis | args-lazy vs base-2ed8e1f | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|
| GET | 1 | 1 | 2,060.9 | 2,014.6 | 2,974.7 | -2.2% | 4/6 |
| SET | 1 | 1 | 1,885.8 | 1,902.4 | 2,895.4 | +0.9% | 2/6 |
| MSET hot | 1 | 1 | 1,643.1 | 1,670.9 | 2,603.8 | +1.7% | 2/6 |
| GET | 1 | 16 | 338.6 | 345.8 | 922.0 | +2.1% | 3/6 |
| SET | 1 | 16 | 287.8 | 301.8 | 1,006.9 | +4.9% | 4/6 |
| MSET hot | 1 | 16 | 227.0 | 211.6 | 895.3 | -6.8% | 5/6 |
| MSET hot | 4 | 16 | 331.6 | 324.9 | 5,579.5 | -2.0% | 3/6 |
| MSET split | 4 | 16 | 300.5 | 306.4 | 4,538.3 | +2.0% | 1/6 |

### Main thread runnable wait as a percentage of elapsed time

| Workload | CPUs | Depth | base-2ed8e1f | args-lazy | Redis | args-lazy vs base-2ed8e1f | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|
| GET | 1 | 1 | 13.4 | 17.1 | 10.8 | +27.5% | 1/6 |
| SET | 1 | 1 | 3.2 | 6.9 | 6.4 | +112.2% | 2/6 |
| MSET hot | 1 | 1 | 7.2 | 15.7 | 7.3 | +117.5% | 1/6 |
| GET | 1 | 16 | 6.7 | 15.6 | 9.5 | +132.6% | 2/6 |
| SET | 1 | 16 | 9.8 | 8.9 | 10.6 | -9.1% | 2/6 |
| MSET hot | 1 | 16 | 12.7 | 9.0 | 7.5 | -29.5% | 4/6 |
| MSET hot | 4 | 16 | 22.3 | 23.7 | 20.0 | +6.4% | 3/6 |
| MSET split | 4 | 16 | 24.0 | 32.4 | 13.6 | +34.9% | 3/6 |

### Worst generator p99 in ms

| Workload | CPUs | Depth | base-2ed8e1f | args-lazy | Redis | args-lazy vs base-2ed8e1f | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|
| GET | 1 | 1 | 1.759 | 2.715 | 1.999 | +54.3% | 1/6 |
| SET | 1 | 1 | 1.239 | 1.483 | 1.523 | +19.7% | 2/6 |
| MSET hot | 1 | 1 | 1.327 | 2.067 | 1.351 | +55.8% | 2/6 |
| GET | 1 | 16 | 2.035 | 3.027 | 3.535 | +48.7% | 3/6 |
| SET | 1 | 16 | 2.191 | 2.319 | 3.967 | +5.8% | 5/6 |
| MSET hot | 1 | 16 | 2.039 | 2.171 | 3.579 | +6.5% | 1/6 |
| MSET hot | 4 | 16 | 2.139 | 2.183 | 7.111 | +2.1% | 5/6 |
| MSET split | 4 | 16 | 2.083 | 2.371 | 5.559 | +13.8% | 2/6 |

## Parser workloads with CPU 14 as the main thread

[Raw samples](parser-repeat.json)

Median host CPU utilization was 71.4%.

### Commands per second

| Workload | CPUs | Depth | base-2ed8e1f | args-lazy | Redis | args-lazy vs base-2ed8e1f | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|
| GET | 1 | 1 | 167,307 | 162,994 | 160,345 | -2.6% | 3/6 |
| SET | 1 | 1 | 156,769 | 174,305 | 143,370 | +11.2% | 4/6 |
| MSET hot | 1 | 1 | 198,515 | 185,296 | 179,201 | -6.7% | 2/6 |
| GET | 1 | 16 | 1,665,695 | 1,595,477 | 1,126,844 | -4.2% | 3/6 |
| SET | 1 | 16 | 1,915,607 | 2,037,856 | 1,005,309 | +6.4% | 4/6 |
| MSET hot | 1 | 16 | 1,979,390 | 1,839,475 | 946,786 | -7.1% | 2/6 |
| MSET hot | 4 | 16 | 3,455,018 | 3,461,888 | 1,077,673 | +0.2% | 3/6 |
| MSET split | 4 | 16 | 5,923,535 | 5,796,285 | 1,165,753 | -2.1% | 4/6 |

### Server CPU in ns per command

| Workload | CPUs | Depth | base-2ed8e1f | args-lazy | Redis | args-lazy vs base-2ed8e1f | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|
| GET | 1 | 1 | 3,342.7 | 3,445.7 | 3,756.8 | +3.1% | 4/6 |
| SET | 1 | 1 | 3,529.9 | 3,291.5 | 4,252.1 | -6.8% | 4/6 |
| MSET hot | 1 | 1 | 2,804.1 | 2,975.0 | 3,328.4 | +6.1% | 3/6 |
| GET | 1 | 16 | 450.6 | 451.7 | 815.2 | +0.2% | 4/6 |
| SET | 1 | 16 | 359.6 | 350.7 | 894.7 | -2.5% | 3/6 |
| MSET hot | 1 | 16 | 318.3 | 333.3 | 891.1 | +4.7% | 3/6 |
| MSET hot | 4 | 16 | 438.6 | 421.4 | 3,589.4 | -3.9% | 5/6 |
| MSET split | 4 | 16 | 348.1 | 357.5 | 3,215.8 | +2.7% | 4/6 |

### Main thread runnable wait as a percentage of elapsed time

| Workload | CPUs | Depth | base-2ed8e1f | args-lazy | Redis | args-lazy vs base-2ed8e1f | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|
| GET | 1 | 1 | 0.1 | 0.4 | 0.4 | +203.3% | 1/6 |
| SET | 1 | 1 | 1.1 | 0.6 | 0.6 | -40.1% | 3/6 |
| MSET hot | 1 | 1 | 0.0 | 0.3 | 0.0 | +2515.0% | 2/6 |
| GET | 1 | 16 | 0.7 | 0.2 | 0.7 | -76.9% | 3/6 |
| SET | 1 | 16 | 1.0 | 0.1 | 0.1 | -84.6% | 4/6 |
| MSET hot | 1 | 16 | 1.0 | 1.7 | 0.0 | +76.8% | 2/6 |
| MSET hot | 4 | 16 | 16.5 | 24.5 | 5.1 | +48.7% | 3/6 |
| MSET split | 4 | 16 | 5.0 | 7.6 | 0.4 | +52.1% | 2/6 |

### Worst generator p99 in ms

| Workload | CPUs | Depth | base-2ed8e1f | args-lazy | Redis | args-lazy vs base-2ed8e1f | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|
| GET | 1 | 1 | 1.231 | 1.391 | 1.307 | +13.0% | 0/6 |
| SET | 1 | 1 | 1.275 | 1.155 | 1.411 | -9.4% | 3/6 |
| MSET hot | 1 | 1 | 1.127 | 1.015 | 1.107 | -9.9% | 3/6 |
| GET | 1 | 16 | 1.743 | 1.855 | 2.535 | +6.4% | 2/6 |
| SET | 1 | 16 | 1.615 | 1.423 | 2.531 | -11.9% | 5/6 |
| MSET hot | 1 | 16 | 1.599 | 1.627 | 2.483 | +1.8% | 2/6 |
| MSET hot | 4 | 16 | 2.035 | 2.219 | 3.147 | +9.0% | 3/6 |
| MSET split | 4 | 16 | 0.727 | 1.067 | 2.439 | +46.8% | 1/6 |

## Eager array trial

[Raw samples](parser-steps.json)

Median host CPU utilization was 98.5%.

### User instructions per command

| Workload | CPUs | Depth | base-2ed8e1f | header | args-batch | args-batch vs base-2ed8e1f | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|
| GET | 1 | 1 | 681.2 | 687.4 | 729.9 | +7.1% | 0/3 |
| SET | 1 | 1 | 736.0 | 725.9 | 768.6 | +4.4% | 0/3 |
| MSET hot | 1 | 1 | 1,974.5 | 1,901.6 | 1,854.4 | -6.1% | 3/3 |
| GET | 1 | 16 | 494.5 | 492.0 | 472.2 | -4.5% | 3/3 |
| SET | 1 | 16 | 544.5 | 530.0 | 510.2 | -6.3% | 3/3 |
| MSET hot | 1 | 16 | 1,777.5 | 1,703.0 | 1,587.5 | -10.7% | 3/3 |
| MSET hot | 4 | 16 | 1,874.6 | 1,796.1 | 1,680.3 | -10.4% | 3/3 |
| MSET split | 4 | 16 | 1,865.8 | 1,800.4 | 1,685.8 | -9.6% | 3/3 |

## Lazy array trial

[Raw samples](parser-lazy.json)

Median host CPU utilization was 95.7%.

### User instructions per command

| Workload | CPUs | Depth | base-2ed8e1f | header | args-lazy | args-lazy vs base-2ed8e1f | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|
| GET | 1 | 1 | 681.3 | 687.2 | 688.9 | +1.1% | 0/3 |
| SET | 1 | 1 | 731.1 | 721.9 | 726.5 | -0.6% | 3/3 |
| MSET hot | 1 | 1 | 1,965.4 | 1,899.7 | 1,918.9 | -2.4% | 3/3 |
| GET | 1 | 16 | 494.5 | 492.1 | 496.9 | +0.5% | 0/3 |
| SET | 1 | 16 | 544.5 | 530.0 | 534.9 | -1.8% | 3/3 |
| MSET hot | 1 | 16 | 1,777.7 | 1,702.9 | 1,620.9 | -8.8% | 3/3 |
| MSET hot | 4 | 16 | 1,871.1 | 1,795.6 | 1,704.4 | -8.9% | 3/3 |
| MSET split | 4 | 16 | 1,871.0 | 1,792.6 | 1,716.1 | -8.3% | 3/3 |

## Control counts on CPU 10

[Raw samples](parser-controls.json)

Median host CPU utilization was 90.2%.

### User instructions per command

| Workload | CPUs | Depth | base-2ed8e1f | header | args-lazy | args-lazy vs base-2ed8e1f | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|
| GET | 1 | 16 | 494.5 | 492.0 | 496.9 | +0.5% | 0/3 |
| MSET split | 4 | 16 | 1,861.5 | 1,784.8 | 1,708.1 | -8.2% | 3/3 |
| SINTERCARD | 4 | 16 | 5,769.1 | 5,755.4 | 5,676.3 | -1.6% | 3/3 |

## Grouped counters on CPU 10

[Raw samples](parser-cycles.json)

Median host CPU utilization was 22.7%.

### User instructions per command

| Workload | CPUs | Depth | base-2ed8e1f | header | args-lazy | args-lazy vs base-2ed8e1f | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|
| GET | 1 | 16 | 494.5 | 492.0 | 496.9 | +0.5% | 0/6 |
| MSET split | 4 | 16 | 1,847.7 | 1,772.4 | 1,689.0 | -8.6% | 6/6 |
| SINTERCARD | 4 | 16 | 5,764.5 | 5,749.6 | 5,667.6 | -1.7% | 6/6 |

### Main thread instructions per command

| Workload | CPUs | Depth | base-2ed8e1f | header | args-lazy | args-lazy vs base-2ed8e1f | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|
| GET | 1 | 16 | 494.5 | 492.0 | 496.9 | +0.5% | 0/6 |
| MSET split | 4 | 16 | 1,777.8 | 1,702.0 | 1,620.4 | -8.9% | 6/6 |
| SINTERCARD | 4 | 16 | 5,724.7 | 5,711.0 | 5,629.7 | -1.7% | 6/6 |

### Main thread user cycles per command

| Workload | CPUs | Depth | base-2ed8e1f | header | args-lazy | args-lazy vs base-2ed8e1f | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|
| GET | 1 | 16 | 175.6 | 183.8 | 182.8 | +4.1% | 2/6 |
| MSET split | 4 | 16 | 376.7 | 366.9 | 343.8 | -8.7% | 6/6 |
| SINTERCARD | 4 | 16 | 1,111.1 | 1,135.4 | 1,103.1 | -0.7% | 4/6 |

### Main thread CPU in ns per command

| Workload | CPUs | Depth | base-2ed8e1f | header | args-lazy | args-lazy vs base-2ed8e1f | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|
| GET | 1 | 16 | 105.5 | 109.5 | 108.4 | +2.7% | 3/6 |
| MSET split | 4 | 16 | 82.7 | 79.6 | 75.0 | -9.3% | 5/6 |
| SINTERCARD | 4 | 16 | 234.0 | 239.1 | 231.9 | -0.9% | 3/6 |

### Main thread branches per command

| Workload | CPUs | Depth | base-2ed8e1f | header | args-lazy | args-lazy vs base-2ed8e1f | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|
| GET | 1 | 16 | 120.2 | 108.3 | 109.2 | -9.2% | 6/6 |
| MSET split | 4 | 16 | 437.0 | 384.8 | 379.3 | -13.2% | 6/6 |
| SINTERCARD | 4 | 16 | 1,093.7 | 1,067.7 | 1,062.3 | -2.9% | 6/6 |

### Main thread branch misses per command

| Workload | CPUs | Depth | base-2ed8e1f | header | args-lazy | args-lazy vs base-2ed8e1f | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|
| GET | 1 | 16 | 0.20 | 0.20 | 0.20 | -0.3% | 4/6 |
| MSET split | 4 | 16 | 0.09 | 0.10 | 0.09 | +0.3% | 3/6 |
| SINTERCARD | 4 | 16 | 1.45 | 1.29 | 1.21 | -16.1% | 4/6 |
