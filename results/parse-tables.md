# RESP parser placement tables

See the [analysis and reproduction commands](parse.md). The last
columns compare Parsed with Double. Each change uses the ratio of
medians. Wins count matched rounds with higher throughput or a lower
value for the other metrics. A lower busiest-thread share indicates
more even CPU distribution. Main thread CPU is execution time from
Linux schedstat. Runnable wait excludes sleep on the reply channel.
The p99 measure takes the largest of the four per-generator p99s before
aggregating rounds.

## Four modes over eight rounds

Host CPU utilization ranged from 20.7% to 100.0% with a median of 68.8%.

### Store owner time in Double

| Workload | Depth | On CPU | Runnable wait |
|---|---:|---:|---:|
| INCR | 1 | 50.3% | 22.2% |
| MSET hot | 1 | 52.9% | 26.6% |
| INCR | 16 | 83.0% | 7.4% |
| MSET hot | 16 | 70.8% | 11.3% |
| MSET split | 16 | 67.2% | 19.1% |
| GET | 16 | 66.3% | 16.9% |
| SET | 16 | 64.1% | 19.0% |

### Store owner time in Parsed

| Workload | Depth | On CPU | Runnable wait |
|---|---:|---:|---:|
| INCR | 1 | 49.7% | 21.3% |
| MSET hot | 1 | 58.3% | 20.4% |
| INCR | 16 | 79.1% | 9.7% |
| MSET hot | 16 | 60.5% | 21.9% |
| MSET split | 16 | 59.5% | 21.7% |
| GET | 16 | 66.9% | 14.8% |
| SET | 16 | 63.5% | 18.7% |

### Commands per second

| Workload | Depth | Redis | RedisIO4 | Double | Parsed | vs Double | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|
| INCR | 1 | 305,863 | 402,162 | 430,820 | 421,811 | -2.1% | 2/8 |
| MSET hot | 1 | 316,035 | 459,329 | 600,687 | 783,847 | +30.5% | 6/8 |
| INCR | 16 | 2,315,227 | 2,900,657 | 7,017,330 | 7,486,889 | +6.7% | 3/8 |
| MSET hot | 16 | 1,057,534 | 1,139,241 | 5,753,848 | 5,997,879 | +4.2% | 4/8 |
| MSET split | 16 | 972,298 | 927,165 | 5,196,086 | 5,004,413 | -3.7% | 5/8 |
| GET | 16 | 1,768,333 | 1,842,255 | 9,084,023 | 7,606,983 | -16.3% | 3/8 |
| SET | 16 | 1,227,256 | 1,320,177 | 5,573,495 | 4,839,211 | -13.2% | 3/8 |

### Busiest thread share of server CPU

| Workload | Depth | Redis | RedisIO4 | Double | Parsed | vs Double | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|
| INCR | 1 | 100.0% | 26.7% | 32.1% | 32.6% | +1.8% | 5/8 |
| MSET hot | 1 | 100.0% | 26.3% | 32.4% | 31.5% | -2.9% | 7/8 |
| INCR | 16 | 100.0% | 25.8% | 44.4% | 43.9% | -1.1% | 6/8 |
| MSET hot | 16 | 100.0% | 25.5% | 43.5% | 34.3% | -21.1% | 8/8 |
| MSET split | 16 | 100.0% | 26.1% | 43.2% | 36.1% | -16.5% | 8/8 |
| GET | 16 | 100.0% | 25.7% | 35.8% | 37.5% | +4.7% | 3/8 |
| SET | 16 | 100.0% | 25.3% | 43.0% | 40.8% | -5.1% | 7/8 |

### Server CPU in microseconds per command

| Workload | Depth | Redis | RedisIO4 | Double | Parsed | vs Double | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|
| INCR | 1 | 1.915 | 7.571 | 3.297 | 3.067 | -7.0% | 2/8 |
| MSET hot | 1 | 1.978 | 6.822 | 2.970 | 2.686 | -9.5% | 6/8 |
| INCR | 16 | 0.306 | 1.187 | 0.225 | 0.243 | +8.0% | 4/8 |
| MSET hot | 16 | 0.713 | 3.285 | 0.285 | 0.277 | -2.9% | 4/8 |
| MSET split | 16 | 0.826 | 4.886 | 0.294 | 0.328 | +11.5% | 3/8 |
| GET | 16 | 0.498 | 1.985 | 0.222 | 0.241 | +8.6% | 3/8 |
| SET | 16 | 0.732 | 2.939 | 0.270 | 0.310 | +14.7% | 3/8 |

### Worst generator p99 in milliseconds

| Workload | Depth | Redis | RedisIO4 | Double | Parsed | vs Double | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|
| INCR | 1 | 1.195 | 1.639 | 1.591 | 1.659 | +4.3% | 4/8 |
| MSET hot | 1 | 0.839 | 1.167 | 1.007 | 0.335 | -66.7% | 4/8 |
| INCR | 16 | 1.039 | 1.443 | 0.511 | 0.779 | +52.4% | 2/8 |
| MSET hot | 16 | 2.075 | 2.547 | 1.175 | 0.695 | -40.9% | 4/8 |
| MSET split | 16 | 2.627 | 5.951 | 1.435 | 1.595 | +11.1% | 5/8 |
| GET | 16 | 1.735 | 2.443 | 0.451 | 0.591 | +31.0% | 5/8 |
| SET | 16 | 2.047 | 2.683 | 1.199 | 1.279 | +6.7% | 4/8 |

### Main thread CPU in nanoseconds per command

| Workload | Depth | Redis | RedisIO4 | Double | Parsed | vs Double | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|
| INCR | 1 | 1915.3 | 1409.7 | 1023.8 | 1005.5 | -1.8% | 2/8 |
| MSET hot | 1 | 1978.3 | 1406.2 | 962.7 | 849.9 | -11.7% | 7/8 |
| INCR | 16 | 306.4 | 298.0 | 99.2 | 112.6 | +13.5% | 5/8 |
| MSET hot | 16 | 713.1 | 721.3 | 129.3 | 92.9 | -28.1% | 7/8 |
| MSET split | 16 | 826.2 | 675.1 | 128.8 | 120.6 | -6.4% | 7/8 |
| GET | 16 | 498.4 | 494.1 | 78.1 | 88.4 | +13.1% | 4/8 |
| SET | 16 | 732.3 | 713.8 | 116.6 | 127.0 | +8.9% | 3/8 |

## Longer shared-key workloads over twelve rounds

Host CPU utilization ranged from 45.4% to 99.4% with a median of 96.3%.

### Store owner time in Double

| Workload | Depth | On CPU | Runnable wait |
|---|---:|---:|---:|
| INCR | 16 | 67.9% | 15.8% |
| MSET hot | 16 | 63.4% | 24.3% |

### Store owner time in Parsed

| Workload | Depth | On CPU | Runnable wait |
|---|---:|---:|---:|
| INCR | 16 | 64.3% | 19.8% |
| MSET hot | 16 | 57.2% | 22.2% |

### Commands per second

| Workload | Depth | Double | Parsed | vs Double | Wins |
|---|---:|---:|---:|---:|---:|
| INCR | 16 | 4,411,472 | 4,177,863 | -5.3% | 6/12 |
| MSET hot | 16 | 3,797,615 | 4,102,847 | +8.0% | 7/12 |

### Busiest thread share of server CPU

| Workload | Depth | Double | Parsed | vs Double | Wins |
|---|---:|---:|---:|---:|---:|
| INCR | 16 | 48.1% | 46.0% | -4.5% | 11/12 |
| MSET hot | 16 | 45.3% | 37.6% | -17.0% | 12/12 |

### Server CPU in microseconds per command

| Workload | Depth | Double | Parsed | vs Double | Wins |
|---|---:|---:|---:|---:|---:|
| INCR | 16 | 0.320 | 0.328 | +2.7% | 5/12 |
| MSET hot | 16 | 0.350 | 0.356 | +1.8% | 5/12 |

### Worst generator p99 in milliseconds

| Workload | Depth | Double | Parsed | vs Double | Wins |
|---|---:|---:|---:|---:|---:|
| INCR | 16 | 1.787 | 1.935 | +8.3% | 7/12 |
| MSET hot | 16 | 2.007 | 2.063 | +2.8% | 4/12 |

### Main thread CPU in nanoseconds per command

| Workload | Depth | Double | Parsed | vs Double | Wins |
|---|---:|---:|---:|---:|---:|
| INCR | 16 | 154.7 | 152.2 | -1.6% | 6/12 |
| MSET hot | 16 | 163.0 | 136.2 | -16.5% | 12/12 |
