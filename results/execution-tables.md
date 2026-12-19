# Command execution benchmark tables

[Findings and method](execution.md)

All cells show medians across rounds. Changes compare the last server
column with the named baseline. Wins count rounds with strictly higher
throughput or strictly lower values of the other metrics. The p99 row
uses the highest p99 across four generators in each sample. SINTERCARD
uses LIMIT 10 with the tenth match at position 21.

## One CPU, six longer rounds

Host CPU utilization ranged from 56.9% to 100.0% with a median of 95.8%.

### Commands per second

| Workload | Depth | Redis | OldSingle | Single | vs OldSingle | Wins |
|---|---:|---:|---:|---:|---:|---:|
| INCR | 16 | 2,256,177 | 2,915,458 | 3,870,611 | +32.8% | 6/6 |
| MSET hot | 16 | 809,413 | 2,630,256 | 2,696,466 | +2.5% | 2/6 |
| SINTERCARD | 16 | 605,343 | 1,371,125 | 1,491,191 | +8.8% | 4/6 |

### Busiest thread share of server CPU

| Workload | Depth | Redis | OldSingle | Single | vs OldSingle | Wins |
|---|---:|---:|---:|---:|---:|---:|
| INCR | 16 | 100.0% | 100.0% | 100.0% | +0.0% | 0/6 |
| MSET hot | 16 | 100.0% | 100.0% | 100.0% | +0.0% | 0/6 |
| SINTERCARD | 16 | 100.0% | 100.0% | 100.0% | +0.0% | 0/6 |

### Server CPU in microseconds per command

| Workload | Depth | Redis | OldSingle | Single | vs OldSingle | Wins |
|---|---:|---:|---:|---:|---:|---:|
| INCR | 16 | 0.344 | 0.223 | 0.143 | -36.0% | 6/6 |
| MSET hot | 16 | 0.972 | 0.247 | 0.231 | -6.7% | 5/6 |
| SINTERCARD | 16 | 1.441 | 0.511 | 0.491 | -4.0% | 5/6 |

### Worst generator p99 in milliseconds

| Workload | Depth | Redis | OldSingle | Single | vs OldSingle | Wins |
|---|---:|---:|---:|---:|---:|---:|
| INCR | 16 | 1.843 | 1.923 | 1.595 | -17.1% | 6/6 |
| MSET hot | 16 | 5.483 | 1.735 | 1.943 | +12.0% | 2/6 |
| SINTERCARD | 16 | 5.035 | 3.151 | 2.811 | -10.8% | 3/6 |

## Four CPUs, twelve longer rounds

Host CPU utilization ranged from 41.4% to 99.9% with a median of 69.0%.

### Store owner time in OldDouble

| Workload | Depth | On CPU | Runnable wait |
|---|---:|---:|---:|
| INCR | 16 | 80.1% | 10.3% |
| MSET hot | 16 | 74.8% | 13.3% |

### Store owner time in Double

| Workload | Depth | On CPU | Runnable wait |
|---|---:|---:|---:|
| INCR | 16 | 66.9% | 14.2% |
| MSET hot | 16 | 73.5% | 12.6% |

### Commands per second

| Workload | Depth | OldDouble | Double | vs OldDouble | Wins |
|---|---:|---:|---:|---:|---:|
| INCR | 16 | 7,174,261 | 8,410,598 | +17.2% | 11/12 |
| MSET hot | 16 | 5,558,647 | 6,207,548 | +11.7% | 7/12 |

### Busiest thread share of server CPU

| Workload | Depth | OldDouble | Double | vs OldDouble | Wins |
|---|---:|---:|---:|---:|---:|
| INCR | 16 | 46.6% | 34.7% | -25.6% | 12/12 |
| MSET hot | 16 | 44.2% | 41.1% | -7.1% | 12/12 |

### Server CPU in microseconds per command

| Workload | Depth | OldDouble | Double | vs OldDouble | Wins |
|---|---:|---:|---:|---:|---:|
| INCR | 16 | 0.250 | 0.221 | -11.7% | 12/12 |
| MSET hot | 16 | 0.292 | 0.266 | -8.9% | 6/12 |

### Worst generator p99 in milliseconds

| Workload | Depth | OldDouble | Double | vs OldDouble | Wins |
|---|---:|---:|---:|---:|---:|
| INCR | 16 | 1.143 | 0.911 | -20.3% | 9/12 |
| MSET hot | 16 | 1.451 | 1.223 | -15.7% | 6/12 |

### Main thread CPU in nanoseconds per command

| Workload | Depth | OldDouble | Double | vs OldDouble | Wins |
|---|---:|---:|---:|---:|---:|
| INCR | 16 | 113.6 | 75.6 | -33.5% | 12/12 |
| MSET hot | 16 | 126.9 | 109.5 | -13.7% | 9/12 |

## All six modes, six shorter rounds

Host CPU utilization ranged from 33.1% to 100.0% with a median of 97.5%.

### Store owner time in OldDouble

| Workload | Depth | On CPU | Runnable wait |
|---|---:|---:|---:|
| INCR | 1 | 42.4% | 28.4% |
| MSET hot | 1 | 42.9% | 28.5% |
| INCR | 16 | 47.2% | 23.7% |
| MSET hot | 16 | 44.9% | 27.6% |
| MSET split | 16 | 61.5% | 17.5% |
| GET | 16 | 65.8% | 18.4% |
| SET | 16 | 57.9% | 22.3% |
| SINTERCARD | 16 | 77.3% | 13.3% |

### Store owner time in Double

| Workload | Depth | On CPU | Runnable wait |
|---|---:|---:|---:|
| INCR | 1 | 37.4% | 32.4% |
| MSET hot | 1 | 31.5% | 29.1% |
| INCR | 16 | 34.8% | 25.8% |
| MSET hot | 16 | 58.3% | 23.0% |
| MSET split | 16 | 43.1% | 32.4% |
| GET | 16 | 61.1% | 17.7% |
| SET | 16 | 56.2% | 28.4% |
| SINTERCARD | 16 | 61.2% | 23.0% |

### Commands per second

| Workload | Depth | Redis | RedisIO4 | OldSingle | Single | OldDouble | Double | vs OldDouble | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| INCR | 1 | 269,353 | 211,095 | 307,948 | 304,815 | 374,889 | 321,360 | -14.3% | 4/6 |
| MSET hot | 1 | 240,073 | 87,174 | 268,795 | 278,382 | 330,009 | 313,168 | -5.1% | 2/6 |
| INCR | 16 | 1,662,214 | 655,247 | 2,285,130 | 3,750,265 | 2,588,336 | 2,791,380 | +7.8% | 4/6 |
| MSET hot | 16 | 813,912 | 485,994 | 2,179,303 | 2,865,899 | 2,560,659 | 3,813,943 | +48.9% | 3/6 |
| MSET split | 16 | 672,406 | 412,622 | 2,402,738 | 2,642,944 | 3,647,900 | 2,533,653 | -30.5% | 2/6 |
| GET | 16 | 991,172 | 668,526 | 2,288,801 | 1,671,042 | 3,064,565 | 4,511,817 | +47.2% | 2/6 |
| SET | 16 | 786,734 | 508,917 | 1,941,379 | 1,993,694 | 3,465,543 | 3,830,072 | +10.5% | 3/6 |
| SINTERCARD | 16 | 521,407 | 265,628 | 1,250,541 | 1,241,500 | 1,850,269 | 1,514,639 | -18.1% | 1/6 |

### Busiest thread share of server CPU

| Workload | Depth | Redis | RedisIO4 | OldSingle | Single | OldDouble | Double | vs OldDouble | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| INCR | 1 | 100.0% | 28.9% | 100.0% | 100.0% | 34.1% | 33.7% | -1.0% | 4/6 |
| MSET hot | 1 | 100.0% | 28.2% | 100.0% | 100.0% | 34.3% | 33.4% | -2.5% | 3/6 |
| INCR | 16 | 100.0% | 31.3% | 100.0% | 100.0% | 48.8% | 37.4% | -23.2% | 6/6 |
| MSET hot | 16 | 100.0% | 29.0% | 100.0% | 100.0% | 43.8% | 42.0% | -4.1% | 5/6 |
| MSET split | 16 | 100.0% | 27.5% | 100.0% | 100.0% | 44.9% | 42.2% | -6.0% | 5/6 |
| GET | 16 | 100.0% | 26.8% | 100.0% | 100.0% | 48.8% | 44.4% | -9.0% | 3/6 |
| SET | 16 | 100.0% | 27.3% | 100.0% | 100.0% | 46.9% | 46.4% | -1.0% | 4/6 |
| SINTERCARD | 16 | 100.0% | 30.1% | 100.0% | 100.0% | 65.9% | 63.9% | -3.0% | 5/6 |

### Server CPU in microseconds per command

| Workload | Depth | Redis | RedisIO4 | OldSingle | Single | OldDouble | Double | vs OldDouble | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| INCR | 1 | 2.057 | 12.695 | 1.761 | 1.626 | 3.414 | 3.373 | -1.2% | 4/6 |
| MSET hot | 1 | 2.627 | 31.799 | 1.811 | 1.769 | 3.695 | 3.467 | -6.2% | 4/6 |
| INCR | 16 | 0.427 | 4.120 | 0.226 | 0.148 | 0.373 | 0.297 | -20.4% | 6/6 |
| MSET hot | 16 | 0.965 | 6.328 | 0.258 | 0.232 | 0.355 | 0.353 | -0.5% | 2/6 |
| MSET split | 16 | 1.057 | 6.884 | 0.259 | 0.233 | 0.375 | 0.399 | +6.4% | 3/6 |
| GET | 16 | 0.888 | 4.880 | 0.325 | 0.381 | 0.393 | 0.348 | -11.5% | 3/6 |
| SET | 16 | 1.014 | 6.177 | 0.333 | 0.333 | 0.374 | 0.328 | -12.5% | 4/6 |
| SINTERCARD | 16 | 1.563 | 10.691 | 0.529 | 0.511 | 0.617 | 0.642 | +4.0% | 1/6 |

### Worst generator p99 in milliseconds

| Workload | Depth | Redis | RedisIO4 | OldSingle | Single | OldDouble | Double | vs OldDouble | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| INCR | 1 | 1.599 | 3.875 | 1.239 | 1.619 | 1.987 | 2.331 | +17.3% | 1/6 |
| MSET hot | 1 | 1.467 | 8.027 | 1.807 | 1.911 | 2.523 | 2.627 | +4.1% | 4/6 |
| INCR | 16 | 2.943 | 12.363 | 2.775 | 1.899 | 2.791 | 3.379 | +21.1% | 2/6 |
| MSET hot | 16 | 3.751 | 14.967 | 3.247 | 1.879 | 3.463 | 2.503 | -27.7% | 3/6 |
| MSET split | 16 | 5.167 | 10.239 | 2.887 | 2.119 | 2.283 | 3.547 | +55.4% | 1/6 |
| GET | 16 | 3.015 | 12.091 | 1.739 | 3.471 | 2.491 | 2.091 | -16.1% | 1/6 |
| SET | 16 | 5.095 | 9.935 | 2.731 | 2.847 | 2.403 | 2.323 | -3.3% | 3/6 |
| SINTERCARD | 16 | 4.895 | 15.591 | 3.619 | 4.179 | 2.923 | 4.275 | +46.3% | 3/6 |

### Main thread CPU in nanoseconds per command

| Workload | Depth | Redis | RedisIO4 | OldSingle | Single | OldDouble | Double | vs OldDouble | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| INCR | 1 | 2057.0 | 3116.1 | 1761.1 | 1626.2 | 1152.1 | 1136.5 | -1.4% | 4/6 |
| MSET hot | 1 | 2626.9 | 5777.6 | 1811.0 | 1769.2 | 1241.0 | 1076.9 | -13.2% | 4/6 |
| INCR | 16 | 427.4 | 828.4 | 225.9 | 148.1 | 171.7 | 109.4 | -36.3% | 6/6 |
| MSET hot | 16 | 964.7 | 1481.9 | 258.4 | 231.6 | 163.8 | 148.8 | -9.2% | 3/6 |
| MSET split | 16 | 1057.0 | 1749.4 | 258.7 | 232.8 | 168.6 | 165.0 | -2.2% | 4/6 |
| GET | 16 | 888.3 | 1304.8 | 325.3 | 380.5 | 192.6 | 151.9 | -21.1% | 4/6 |
| SET | 16 | 1014.0 | 1421.6 | 333.4 | 333.0 | 170.6 | 155.0 | -9.1% | 3/6 |
| SINTERCARD | 16 | 1563.4 | 2232.1 | 528.9 | 511.0 | 414.6 | 403.7 | -2.6% | 3/6 |
