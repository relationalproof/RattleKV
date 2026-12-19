# Two-argument parsing tables

[Results and method](pair.md)

These are medians across matched rounds. The last two columns compare
the builds named in the heading. Wins count strictly higher throughput
or strictly lower values on other metrics. Each p99 entry is the median
of the largest generator p99 in each sample. Redis uses the single
thread configuration on one CPU and threaded reads on four CPUs.
SINTERCARD uses LIMIT 10 with the tenth match at position 21.

## Combined changes against Redis

[Raw samples](pair-copy-redis.json)

Median host CPU utilization was 99.7%.

### Commands per second

| Workload | CPUs | Depth | args-lazy | get-prefix | get-copy | Redis | get-copy vs args-lazy | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| GET | 1 | 16 | 2,579,940 | 2,645,254 | 2,604,843 | 1,141,137 | +1.0% | 6/8 |
| MSET split | 4 | 16 | 5,333,246 | 5,311,583 | 5,319,056 | 663,675 | -0.3% | 4/8 |
| SINTERCARD | 4 | 16 | 2,180,110 | 2,372,145 | 2,174,575 | 548,422 | -0.3% | 5/8 |

### Server CPU in ns per command

| Workload | CPUs | Depth | args-lazy | get-prefix | get-copy | Redis | get-copy vs args-lazy | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| GET | 1 | 16 | 278.3 | 281.4 | 265.9 | 769.0 | -4.5% | 6/8 |
| MSET split | 4 | 16 | 328.3 | 338.6 | 323.4 | 5,169.1 | -1.5% | 4/8 |
| SINTERCARD | 4 | 16 | 587.1 | 574.1 | 597.6 | 6,544.4 | +1.8% | 1/8 |

### Main thread runnable wait as a percentage of elapsed time

| Workload | CPUs | Depth | args-lazy | get-prefix | get-copy | Redis | get-copy vs args-lazy | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| GET | 1 | 16 | 3.6 | 3.1 | 3.1 | 2.2 | -12.5% | 5/8 |
| MSET split | 4 | 16 | 13.8 | 9.7 | 16.4 | 13.5 | +18.3% | 3/8 |
| SINTERCARD | 4 | 16 | 10.3 | 2.9 | 8.0 | 7.1 | -21.7% | 7/8 |

### Worst generator p99 in ms

| Workload | CPUs | Depth | args-lazy | get-prefix | get-copy | Redis | get-copy vs args-lazy | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| GET | 1 | 16 | 1.659 | 1.547 | 1.815 | 2.671 | +9.4% | 6/8 |
| MSET split | 4 | 16 | 1.887 | 1.903 | 1.851 | 8.119 | -1.9% | 4/8 |
| SINTERCARD | 4 | 16 | 2.395 | 1.603 | 2.451 | 6.619 | +2.3% | 3/8 |

## Combined changes with grouped counters

[Raw samples](pair-copy-cycles.json)

Median host CPU utilization was 98.1%.

### User instructions per command

| Workload | CPUs | Depth | args-lazy | get-prefix | get-copy | get-copy vs args-lazy | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|
| GET | 1 | 16 | 496.9 | 424.2 | 424.2 | -14.6% | 6/6 |
| MSET split | 4 | 16 | 1,696.3 | 1,708.8 | 1,654.1 | -2.5% | 6/6 |
| SINTERCARD | 4 | 16 | 5,671.0 | 5,681.8 | 5,681.4 | +0.2% | 0/6 |

### Main thread instructions per command

| Workload | CPUs | Depth | args-lazy | get-prefix | get-copy | get-copy vs args-lazy | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|
| GET | 1 | 16 | 496.9 | 424.2 | 424.2 | -14.6% | 6/6 |
| MSET split | 4 | 16 | 1,620.3 | 1,632.3 | 1,571.7 | -3.0% | 6/6 |
| SINTERCARD | 4 | 16 | 5,629.4 | 5,640.5 | 5,640.2 | +0.2% | 0/6 |

### Main thread user cycles per command

| Workload | CPUs | Depth | args-lazy | get-prefix | get-copy | get-copy vs args-lazy | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|
| GET | 1 | 16 | 718.9 | 657.4 | 646.8 | -10.0% | 4/6 |
| MSET split | 4 | 16 | 522.8 | 545.7 | 536.0 | +2.5% | 4/6 |
| SINTERCARD | 4 | 16 | 1,816.4 | 1,808.5 | 1,802.5 | -0.8% | 3/6 |

### Main thread CPU in ns per command

| Workload | CPUs | Depth | args-lazy | get-prefix | get-copy | get-copy vs args-lazy | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|
| GET | 1 | 16 | 259.2 | 256.4 | 239.6 | -7.6% | 4/6 |
| MSET split | 4 | 16 | 129.4 | 136.7 | 129.2 | -0.2% | 3/6 |
| SINTERCARD | 4 | 16 | 414.2 | 416.0 | 409.3 | -1.2% | 3/6 |

### Main thread branches per command

| Workload | CPUs | Depth | args-lazy | get-prefix | get-copy | get-copy vs args-lazy | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|
| GET | 1 | 16 | 109.2 | 93.2 | 93.2 | -14.6% | 6/6 |
| MSET split | 4 | 16 | 379.1 | 381.4 | 370.2 | -2.4% | 6/6 |
| SINTERCARD | 4 | 16 | 1,062.2 | 1,064.2 | 1,064.1 | +0.2% | 0/6 |

### Main thread branch misses per command

| Workload | CPUs | Depth | args-lazy | get-prefix | get-copy | get-copy vs args-lazy | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|
| GET | 1 | 16 | 0.22 | 0.21 | 0.21 | -6.3% | 6/6 |
| MSET split | 4 | 16 | 0.12 | 0.13 | 0.14 | +20.7% | 1/6 |
| SINTERCARD | 4 | 16 | 1.24 | 1.29 | 1.34 | +8.5% | 2/6 |

## Final comparison at two pipeline depths

[Raw samples](pair-final-redis.json)

Median host CPU utilization was 99.4%.

### Commands per second

| Workload | CPUs | Depth | args-lazy | get-copy | Redis | get-copy vs args-lazy | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|
| GET | 1 | 1 | 262,348 | 265,314 | 211,582 | +1.1% | 2/6 |
| SET | 1 | 1 | 276,577 | 286,280 | 219,481 | +3.5% | 3/6 |
| MSET hot | 1 | 1 | 288,919 | 295,949 | 210,311 | +2.4% | 4/6 |
| GET | 1 | 16 | 1,931,858 | 2,077,916 | 842,911 | +7.6% | 3/6 |
| SET | 1 | 16 | 2,610,934 | 2,528,150 | 804,606 | -3.2% | 2/6 |
| MSET hot | 1 | 16 | 2,616,399 | 2,788,579 | 827,528 | +6.6% | 3/6 |
| MSET hot | 4 | 16 | 2,741,681 | 2,617,923 | 522,724 | -4.5% | 2/6 |
| MSET split | 4 | 16 | 3,457,273 | 2,891,144 | 401,888 | -16.4% | 3/6 |

### Server CPU in ns per command

| Workload | CPUs | Depth | args-lazy | get-copy | Redis | get-copy vs args-lazy | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|
| GET | 1 | 1 | 2,038.4 | 2,027.2 | 2,877.0 | -0.6% | 3/6 |
| SET | 1 | 1 | 1,960.4 | 1,938.8 | 2,862.9 | -1.1% | 4/6 |
| MSET hot | 1 | 1 | 1,764.3 | 1,690.9 | 2,716.5 | -4.2% | 5/6 |
| GET | 1 | 16 | 355.6 | 325.6 | 953.3 | -8.4% | 5/6 |
| SET | 1 | 16 | 259.0 | 262.5 | 994.4 | +1.4% | 1/6 |
| MSET hot | 1 | 16 | 225.6 | 217.8 | 982.9 | -3.4% | 4/6 |
| MSET hot | 4 | 16 | 370.1 | 393.5 | 5,885.8 | +6.3% | 3/6 |
| MSET split | 4 | 16 | 357.9 | 352.1 | 7,159.8 | -1.6% | 4/6 |

### Main thread runnable wait as a percentage of elapsed time

| Workload | CPUs | Depth | args-lazy | get-copy | Redis | get-copy vs args-lazy | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|
| GET | 1 | 1 | 7.4 | 8.1 | 9.1 | +9.2% | 2/6 |
| SET | 1 | 1 | 7.3 | 5.5 | 6.1 | -24.4% | 4/6 |
| MSET hot | 1 | 1 | 6.7 | 6.3 | 12.6 | -5.5% | 5/6 |
| GET | 1 | 16 | 9.8 | 16.0 | 6.7 | +62.4% | 1/6 |
| SET | 1 | 16 | 8.4 | 7.2 | 13.0 | -13.5% | 3/6 |
| MSET hot | 1 | 16 | 10.1 | 8.8 | 8.7 | -13.5% | 3/6 |
| MSET hot | 4 | 16 | 23.3 | 35.8 | 28.3 | +54.0% | 2/6 |
| MSET split | 4 | 16 | 24.7 | 34.9 | 38.1 | +41.3% | 2/6 |

### Worst generator p99 in ms

| Workload | CPUs | Depth | args-lazy | get-copy | Redis | get-copy vs args-lazy | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|
| GET | 1 | 1 | 1.663 | 1.887 | 1.831 | +13.5% | 2/6 |
| SET | 1 | 1 | 1.495 | 1.371 | 1.451 | -8.3% | 3/6 |
| MSET hot | 1 | 1 | 1.331 | 1.631 | 2.259 | +22.5% | 4/6 |
| GET | 1 | 16 | 2.659 | 2.835 | 4.167 | +6.6% | 2/6 |
| SET | 1 | 16 | 2.291 | 2.063 | 4.131 | -10.0% | 3/6 |
| MSET hot | 1 | 16 | 2.383 | 2.019 | 4.567 | -15.3% | 4/6 |
| MSET hot | 4 | 16 | 2.811 | 2.951 | 10.715 | +5.0% | 3/6 |
| MSET split | 4 | 16 | 2.303 | 2.739 | 11.079 | +18.9% | 3/6 |

## Longer comparison of both prefix checks

[Raw samples](pair-confirm.json)

Median host CPU utilization was 89.4%.

### Commands per second

| Workload | CPUs | Depth | args-lazy | get-prefix | get-narrow | get-narrow vs args-lazy | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|
| GET | 1 | 16 | 2,964,285 | 3,395,554 | 3,329,671 | +12.3% | 9/12 |
| MSET split | 4 | 16 | 6,509,002 | 6,064,790 | 6,164,257 | -5.3% | 7/12 |
| SINTERCARD | 4 | 16 | 2,514,679 | 2,420,924 | 2,420,889 | -3.7% | 8/12 |

### Server CPU in ns per command

| Workload | CPUs | Depth | args-lazy | get-prefix | get-narrow | get-narrow vs args-lazy | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|
| GET | 1 | 16 | 223.4 | 195.7 | 207.4 | -7.2% | 9/12 |
| MSET split | 4 | 16 | 292.2 | 309.9 | 307.1 | +5.1% | 4/12 |
| SINTERCARD | 4 | 16 | 543.4 | 561.6 | 560.8 | +3.2% | 7/12 |

### Main thread runnable wait as a percentage of elapsed time

| Workload | CPUs | Depth | args-lazy | get-prefix | get-narrow | get-narrow vs args-lazy | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|
| GET | 1 | 16 | 1.3 | 1.1 | 1.3 | +2.3% | 10/12 |
| MSET split | 4 | 16 | 5.4 | 4.3 | 5.9 | +8.6% | 5/12 |
| SINTERCARD | 4 | 16 | 2.9 | 4.3 | 2.3 | -17.8% | 6/12 |

### Worst generator p99 in ms

| Workload | CPUs | Depth | args-lazy | get-prefix | get-narrow | get-narrow vs args-lazy | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|
| GET | 1 | 16 | 1.423 | 1.159 | 1.227 | -13.8% | 12/12 |
| MSET split | 4 | 16 | 1.379 | 1.615 | 1.391 | +0.9% | 8/12 |
| SINTERCARD | 4 | 16 | 1.895 | 1.931 | 1.591 | -16.0% | 6/12 |

## Before and after both parsing changes

[Raw samples](pair-redis.json)

Median host CPU utilization was 36.8%.

### Commands per second

| Workload | CPUs | Depth | base-2ed8e1f | args-lazy | get-prefix | Redis | get-prefix vs base-2ed8e1f | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| GET | 1 | 16 | 4,918,860 | 5,355,142 | 5,774,776 | 2,232,912 | +17.4% | 6/8 |
| MSET split | 4 | 16 | 8,772,558 | 9,019,729 | 8,811,056 | 1,707,505 | +0.4% | 1/8 |
| SINTERCARD | 4 | 16 | 3,852,440 | 4,026,940 | 4,034,053 | 1,056,668 | +4.7% | 6/8 |

### Server CPU in ns per command

| Workload | CPUs | Depth | base-2ed8e1f | args-lazy | get-prefix | Redis | get-prefix vs base-2ed8e1f | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| GET | 1 | 16 | 139.5 | 124.1 | 113.8 | 381.9 | -18.4% | 6/8 |
| MSET split | 4 | 16 | 205.1 | 207.8 | 221.4 | 2,261.9 | +7.9% | 1/8 |
| SINTERCARD | 4 | 16 | 374.2 | 363.8 | 357.4 | 3,651.7 | -4.5% | 7/8 |

### Main thread runnable wait as a percentage of elapsed time

| Workload | CPUs | Depth | base-2ed8e1f | args-lazy | get-prefix | Redis | get-prefix vs base-2ed8e1f | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| GET | 1 | 16 | 0.1 | 0.1 | 0.1 | 0.0 | -37.8% | 5/8 |
| MSET split | 4 | 16 | 6.2 | 9.3 | 8.2 | 0.2 | +31.7% | 5/8 |
| SINTERCARD | 4 | 16 | 0.1 | 0.2 | 0.4 | 0.1 | +170.9% | 5/8 |

### Worst generator p99 in ms

| Workload | CPUs | Depth | base-2ed8e1f | args-lazy | get-prefix | Redis | get-prefix vs base-2ed8e1f | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| GET | 1 | 16 | 0.523 | 0.447 | 0.419 | 1.175 | -19.9% | 4/8 |
| MSET split | 4 | 16 | 0.475 | 0.423 | 0.475 | 1.715 | +0.0% | 2/8 |
| SINTERCARD | 4 | 16 | 0.899 | 0.703 | 0.743 | 2.291 | -17.4% | 6/8 |

## Pipeline depths one and sixteen

[Raw samples](pair-parser.json)

Median host CPU utilization was 25.0%.

### Commands per second

| Workload | CPUs | Depth | args-lazy | get-prefix | Redis | get-prefix vs args-lazy | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|
| GET | 1 | 1 | 482,786 | 474,897 | 432,654 | -1.6% | 3/6 |
| SET | 1 | 1 | 478,235 | 469,434 | 427,886 | -1.8% | 1/6 |
| MSET hot | 1 | 1 | 472,116 | 478,725 | 388,075 | +1.4% | 3/6 |
| GET | 1 | 16 | 6,025,316 | 6,193,468 | 2,915,717 | +2.8% | 5/6 |
| SET | 1 | 16 | 5,897,826 | 6,058,612 | 2,603,728 | +2.7% | 4/6 |
| MSET hot | 1 | 16 | 4,807,027 | 4,716,108 | 1,598,166 | -1.9% | 3/6 |
| MSET hot | 4 | 16 | 11,217,488 | 10,590,705 | 1,744,054 | -5.6% | 2/6 |
| MSET split | 4 | 16 | 9,521,707 | 7,025,879 | 1,610,340 | -26.2% | 2/6 |

### Server CPU in ns per command

| Workload | CPUs | Depth | args-lazy | get-prefix | Redis | get-prefix vs args-lazy | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|
| GET | 1 | 1 | 1,184.2 | 1,219.8 | 1,454.6 | +3.0% | 2/6 |
| SET | 1 | 1 | 1,237.9 | 1,267.2 | 1,504.4 | +2.4% | 1/6 |
| MSET hot | 1 | 1 | 1,204.2 | 1,199.5 | 1,713.3 | -0.4% | 2/6 |
| GET | 1 | 16 | 107.8 | 100.3 | 283.5 | -7.0% | 5/6 |
| SET | 1 | 16 | 106.8 | 105.5 | 323.9 | -1.2% | 3/6 |
| MSET hot | 1 | 16 | 142.3 | 144.5 | 560.6 | +1.6% | 2/6 |
| MSET hot | 4 | 16 | 187.9 | 198.4 | 2,217.0 | +5.6% | 4/6 |
| MSET split | 4 | 16 | 199.5 | 213.0 | 2,428.1 | +6.7% | 2/6 |

### Main thread runnable wait as a percentage of elapsed time

| Workload | CPUs | Depth | args-lazy | get-prefix | Redis | get-prefix vs args-lazy | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|
| GET | 1 | 1 | 0.0 | 0.0 | 0.0 | +1.6% | 2/6 |
| SET | 1 | 1 | 0.0 | 0.1 | 0.0 | +478.2% | 1/6 |
| MSET hot | 1 | 1 | 0.0 | 0.0 | 0.0 | -33.3% | 3/6 |
| GET | 1 | 16 | 0.1 | 0.1 | 0.0 | -10.4% | 2/6 |
| SET | 1 | 16 | 0.0 | 0.0 | 0.0 | -6.7% | 3/6 |
| MSET hot | 1 | 16 | 0.1 | 0.0 | 0.0 | -66.1% | 5/6 |
| MSET hot | 4 | 16 | 3.2 | 3.9 | 0.1 | +21.5% | 2/6 |
| MSET split | 4 | 16 | 3.2 | 5.9 | 0.1 | +87.9% | 1/6 |

### Worst generator p99 in ms

| Workload | CPUs | Depth | args-lazy | get-prefix | Redis | get-prefix vs args-lazy | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|
| GET | 1 | 1 | 0.255 | 0.255 | 0.287 | +0.0% | 3/6 |
| SET | 1 | 1 | 0.267 | 0.295 | 0.291 | +10.5% | 0/6 |
| MSET hot | 1 | 1 | 0.275 | 0.259 | 0.319 | -5.8% | 1/6 |
| GET | 1 | 16 | 0.427 | 0.307 | 0.719 | -28.1% | 5/6 |
| SET | 1 | 16 | 0.331 | 0.343 | 0.795 | +3.6% | 4/6 |
| MSET hot | 1 | 16 | 0.407 | 0.427 | 1.227 | +4.9% | 2/6 |
| MSET hot | 4 | 16 | 0.459 | 0.411 | 1.195 | -10.5% | 3/6 |
| MSET split | 4 | 16 | 0.451 | 0.883 | 1.431 | +95.8% | 1/6 |

## Three builds with grouped counters

[Raw samples](pair-cycles.json)

Median host CPU utilization was 35.3%.

### User instructions per command

| Workload | CPUs | Depth | base-2ed8e1f | args-lazy | get-prefix | get-prefix vs base-2ed8e1f | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|
| GET | 1 | 16 | 494.6 | 496.9 | 424.2 | -14.2% | 9/9 |
| MSET split | 4 | 16 | 1,850.5 | 1,693.4 | 1,704.3 | -7.9% | 9/9 |
| SINTERCARD | 4 | 16 | 5,764.2 | 5,669.3 | 5,679.8 | -1.5% | 9/9 |

### Main thread instructions per command

| Workload | CPUs | Depth | base-2ed8e1f | args-lazy | get-prefix | get-prefix vs base-2ed8e1f | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|
| GET | 1 | 16 | 494.6 | 496.9 | 424.2 | -14.2% | 9/9 |
| MSET split | 4 | 16 | 1,776.7 | 1,619.9 | 1,631.3 | -8.2% | 9/9 |
| SINTERCARD | 4 | 16 | 5,724.7 | 5,629.2 | 5,640.1 | -1.5% | 9/9 |

### Main thread user cycles per command

| Workload | CPUs | Depth | base-2ed8e1f | args-lazy | get-prefix | get-prefix vs base-2ed8e1f | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|
| GET | 1 | 16 | 281.4 | 202.9 | 230.8 | -18.0% | 6/9 |
| MSET split | 4 | 16 | 364.8 | 330.1 | 344.9 | -5.5% | 7/9 |
| SINTERCARD | 4 | 16 | 1,130.5 | 1,120.5 | 1,165.2 | +3.1% | 2/9 |

### Main thread CPU in ns per command

| Workload | CPUs | Depth | base-2ed8e1f | args-lazy | get-prefix | get-prefix vs base-2ed8e1f | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|
| GET | 1 | 16 | 132.6 | 116.3 | 123.6 | -6.8% | 6/9 |
| MSET split | 4 | 16 | 80.1 | 73.3 | 76.3 | -4.7% | 6/9 |
| SINTERCARD | 4 | 16 | 237.8 | 236.3 | 246.1 | +3.5% | 2/9 |

### Main thread branches per command

| Workload | CPUs | Depth | base-2ed8e1f | args-lazy | get-prefix | get-prefix vs base-2ed8e1f | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|
| GET | 1 | 16 | 120.2 | 109.2 | 93.2 | -22.5% | 9/9 |
| MSET split | 4 | 16 | 436.7 | 379.0 | 381.1 | -12.7% | 9/9 |
| SINTERCARD | 4 | 16 | 1,093.7 | 1,062.1 | 1,064.1 | -2.7% | 9/9 |

### Main thread branch misses per command

| Workload | CPUs | Depth | base-2ed8e1f | args-lazy | get-prefix | get-prefix vs base-2ed8e1f | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|
| GET | 1 | 16 | 0.20 | 0.20 | 0.20 | -1.0% | 6/9 |
| MSET split | 4 | 16 | 0.10 | 0.10 | 0.11 | +5.4% | 2/9 |
| SINTERCARD | 4 | 16 | 1.13 | 1.39 | 1.23 | +9.4% | 4/9 |

## Comparing the two prefix checks

[Raw samples](pair-choice.json)

Median host CPU utilization was 99.5%.

### Commands per second

| Workload | CPUs | Depth | args-lazy | get-prefix | get-narrow | Redis | get-narrow vs args-lazy | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| GET | 1 | 16 | 3,248,624 | 3,320,834 | 3,353,678 | 1,352,408 | +3.2% | 5/8 |
| MSET split | 4 | 16 | 5,590,489 | 5,067,413 | 5,846,568 | 865,728 | +4.6% | 4/8 |
| SINTERCARD | 4 | 16 | 2,383,119 | 2,377,756 | 2,335,086 | 630,457 | -2.0% | 3/8 |

### Server CPU in ns per command

| Workload | CPUs | Depth | args-lazy | get-prefix | get-narrow | Redis | get-narrow vs args-lazy | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| GET | 1 | 16 | 205.7 | 204.3 | 197.6 | 628.9 | -4.0% | 4/8 |
| MSET split | 4 | 16 | 318.0 | 323.1 | 306.5 | 4,161.7 | -3.6% | 5/8 |
| SINTERCARD | 4 | 16 | 561.2 | 579.1 | 570.9 | 5,876.5 | +1.7% | 4/8 |

### Main thread runnable wait as a percentage of elapsed time

| Workload | CPUs | Depth | args-lazy | get-prefix | get-narrow | Redis | get-narrow vs args-lazy | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| GET | 1 | 16 | 2.6 | 2.4 | 2.8 | 1.4 | +6.6% | 5/8 |
| MSET split | 4 | 16 | 9.1 | 8.4 | 9.1 | 2.8 | -0.4% | 3/8 |
| SINTERCARD | 4 | 16 | 3.0 | 4.1 | 6.3 | 4.3 | +105.5% | 2/8 |

### Worst generator p99 in ms

| Workload | CPUs | Depth | args-lazy | get-prefix | get-narrow | Redis | get-narrow vs args-lazy | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| GET | 1 | 16 | 1.199 | 1.123 | 1.215 | 1.603 | +1.3% | 2/8 |
| MSET split | 4 | 16 | 1.979 | 1.915 | 1.587 | 3.603 | -19.8% | 5/8 |
| SINTERCARD | 4 | 16 | 1.663 | 1.611 | 2.167 | 4.259 | +30.3% | 2/8 |

## Alternative check counters, first run

[Raw samples](pair-narrow-first.json)

Median host CPU utilization was 99.9%.

### User instructions per command

| Workload | CPUs | Depth | args-lazy | get-prefix | get-narrow | get-narrow vs args-lazy | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|
| GET | 1 | 16 | 496.9 | 424.2 | 466.0 | -6.2% | 6/6 |
| MSET split | 4 | 16 | 1,705.9 | 1,715.8 | 1,708.6 | +0.2% | 2/6 |
| SINTERCARD | 4 | 16 | 5,670.8 | 5,684.0 | 5,678.5 | +0.1% | 1/6 |

### Main thread instructions per command

| Workload | CPUs | Depth | args-lazy | get-prefix | get-narrow | get-narrow vs args-lazy | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|
| GET | 1 | 16 | 496.9 | 424.2 | 466.0 | -6.2% | 6/6 |
| MSET split | 4 | 16 | 1,624.9 | 1,636.2 | 1,629.9 | +0.3% | 0/6 |
| SINTERCARD | 4 | 16 | 5,629.8 | 5,641.3 | 5,635.5 | +0.1% | 0/6 |

### Main thread user cycles per command

| Workload | CPUs | Depth | args-lazy | get-prefix | get-narrow | get-narrow vs args-lazy | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|
| GET | 1 | 16 | 809.2 | 644.0 | 714.5 | -11.7% | 3/6 |
| MSET split | 4 | 16 | 574.2 | 590.1 | 579.6 | +0.9% | 4/6 |
| SINTERCARD | 4 | 16 | 1,813.0 | 1,830.0 | 1,799.8 | -0.7% | 4/6 |

### Main thread CPU in ns per command

| Workload | CPUs | Depth | args-lazy | get-prefix | get-narrow | get-narrow vs args-lazy | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|
| GET | 1 | 16 | 277.1 | 241.1 | 253.5 | -8.5% | 3/6 |
| MSET split | 4 | 16 | 146.6 | 147.6 | 147.1 | +0.4% | 3/6 |
| SINTERCARD | 4 | 16 | 398.7 | 407.2 | 397.1 | -0.4% | 4/6 |

### Main thread branches per command

| Workload | CPUs | Depth | args-lazy | get-prefix | get-narrow | get-narrow vs args-lazy | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|
| GET | 1 | 16 | 109.2 | 93.2 | 105.2 | -3.7% | 6/6 |
| MSET split | 4 | 16 | 380.3 | 382.4 | 381.3 | +0.3% | 1/6 |
| SINTERCARD | 4 | 16 | 1,062.3 | 1,064.4 | 1,063.5 | +0.1% | 0/6 |

### Main thread branch misses per command

| Workload | CPUs | Depth | args-lazy | get-prefix | get-narrow | get-narrow vs args-lazy | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|
| GET | 1 | 16 | 0.22 | 0.21 | 0.21 | -3.6% | 6/6 |
| MSET split | 4 | 16 | 0.14 | 0.14 | 0.14 | -1.4% | 3/6 |
| SINTERCARD | 4 | 16 | 1.29 | 1.36 | 1.32 | +2.7% | 3/6 |

## Alternative check counters, repeat

[Raw samples](pair-narrow.json)

Median host CPU utilization was 99.9%.

### User instructions per command

| Workload | CPUs | Depth | args-lazy | get-prefix | get-narrow | get-narrow vs args-lazy | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|
| GET | 1 | 16 | 496.9 | 424.2 | 466.0 | -6.2% | 6/6 |
| MSET split | 4 | 16 | 1,702.9 | 1,714.8 | 1,724.5 | +1.3% | 2/6 |
| SINTERCARD | 4 | 16 | 5,672.4 | 5,683.1 | 5,679.1 | +0.1% | 0/6 |

### Main thread instructions per command

| Workload | CPUs | Depth | args-lazy | get-prefix | get-narrow | get-narrow vs args-lazy | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|
| GET | 1 | 16 | 496.9 | 424.2 | 466.0 | -6.2% | 6/6 |
| MSET split | 4 | 16 | 1,623.8 | 1,636.1 | 1,635.1 | +0.7% | 1/6 |
| SINTERCARD | 4 | 16 | 5,630.3 | 5,641.2 | 5,635.7 | +0.1% | 0/6 |

### Main thread user cycles per command

| Workload | CPUs | Depth | args-lazy | get-prefix | get-narrow | get-narrow vs args-lazy | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|
| GET | 1 | 16 | 1,004.0 | 790.0 | 1,014.0 | +1.0% | 2/6 |
| MSET split | 4 | 16 | 565.1 | 585.0 | 631.7 | +11.8% | 2/6 |
| SINTERCARD | 4 | 16 | 1,783.1 | 1,782.4 | 1,784.1 | +0.1% | 2/6 |

### Main thread CPU in ns per command

| Workload | CPUs | Depth | args-lazy | get-prefix | get-narrow | get-narrow vs args-lazy | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|
| GET | 1 | 16 | 319.4 | 278.4 | 323.5 | +1.3% | 2/6 |
| MSET split | 4 | 16 | 141.6 | 148.7 | 162.3 | +14.6% | 2/6 |
| SINTERCARD | 4 | 16 | 392.5 | 392.3 | 393.6 | +0.3% | 1/6 |

### Main thread branches per command

| Workload | CPUs | Depth | args-lazy | get-prefix | get-narrow | get-narrow vs args-lazy | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|
| GET | 1 | 16 | 109.2 | 93.2 | 105.2 | -3.7% | 6/6 |
| MSET split | 4 | 16 | 380.0 | 382.3 | 382.5 | +0.7% | 1/6 |
| SINTERCARD | 4 | 16 | 1,062.4 | 1,064.4 | 1,063.5 | +0.1% | 0/6 |

### Main thread branch misses per command

| Workload | CPUs | Depth | args-lazy | get-prefix | get-narrow | get-narrow vs args-lazy | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|
| GET | 1 | 16 | 0.22 | 0.21 | 0.21 | -4.2% | 5/6 |
| MSET split | 4 | 16 | 0.14 | 0.13 | 0.15 | +9.0% | 4/6 |
| SINTERCARD | 4 | 16 | 1.34 | 1.39 | 1.30 | -2.8% | 4/6 |
