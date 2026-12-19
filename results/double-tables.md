# Dispatch buffer comparison tables

See the [analysis and reproduction commands](double.md) for setup,
workloads and limitations. All cells report medians. Wins count rounds
where Double had higher throughput or a lower value for the other
metrics. A lower busiest-thread share means a more even distribution.
Owner time uses milliseconds from Linux schedstat divided by elapsed
milliseconds. Runnable wait excludes sleep on the channel.

## Four modes on CPU 8

Host CPU utilization ranged from 13.4% to 99.7% with a median of 62.6%.

### Store owner time in Dispatch

| Workload | Depth | On CPU | Runnable wait |
|---|---:|---:|---:|
| INCR | 1 | 56.6% | 18.8% |
| MSET hot | 1 | 52.8% | 17.9% |
| INCR | 16 | 68.5% | 5.8% |
| MSET hot | 16 | 66.3% | 8.9% |
| MSET split | 16 | 44.1% | 35.9% |
| GET | 16 | 77.7% | 1.5% |
| SET | 16 | 65.3% | 5.2% |

### Store owner time in Double

| Workload | Depth | On CPU | Runnable wait |
|---|---:|---:|---:|
| INCR | 1 | 54.1% | 9.3% |
| MSET hot | 1 | 53.5% | 15.5% |
| INCR | 16 | 73.5% | 4.7% |
| MSET hot | 16 | 82.7% | 2.5% |
| MSET split | 16 | 73.6% | 8.2% |
| GET | 16 | 64.8% | 4.9% |
| SET | 16 | 73.2% | 4.8% |

### Commands per second

| Workload | Depth | Redis | RedisIO4 | Dispatch | Double | vs Dispatch | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|
| INCR | 1 | 317,384 | 474,104 | 475,821 | 715,714 | +50.4% | 7/8 |
| MSET hot | 1 | 287,076 | 424,583 | 458,955 | 562,233 | +22.5% | 6/8 |
| INCR | 16 | 2,064,650 | 2,329,355 | 4,584,911 | 5,218,508 | +13.8% | 6/8 |
| MSET hot | 16 | 1,105,692 | 1,374,638 | 4,416,531 | 7,434,340 | +68.3% | 6/8 |
| MSET split | 16 | 1,285,881 | 1,180,626 | 3,689,198 | 4,577,375 | +24.1% | 5/8 |
| GET | 16 | 1,686,811 | 1,752,637 | 9,196,344 | 6,805,909 | -26.0% | 4/8 |
| SET | 16 | 1,568,595 | 1,397,181 | 6,296,367 | 8,058,033 | +28.0% | 5/8 |

### Busiest thread share of server CPU

| Workload | Depth | Redis | RedisIO4 | Dispatch | Double | vs Dispatch | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|
| INCR | 1 | 100.0% | 27.3% | 34.6% | 34.5% | -0.5% | 4/8 |
| MSET hot | 1 | 100.0% | 26.1% | 33.0% | 33.8% | +2.6% | 4/8 |
| INCR | 16 | 100.0% | 25.9% | 47.5% | 47.3% | -0.4% | 4/8 |
| MSET hot | 16 | 100.0% | 25.5% | 45.7% | 44.5% | -2.7% | 5/8 |
| MSET split | 16 | 100.0% | 27.1% | 44.9% | 43.8% | -2.4% | 6/8 |
| GET | 16 | 100.0% | 27.5% | 34.7% | 34.6% | -0.2% | 4/8 |
| SET | 16 | 100.0% | 28.2% | 36.0% | 37.9% | +5.5% | 4/8 |

### Server CPU in microseconds per command

| Workload | Depth | Redis | RedisIO4 | Dispatch | Double | vs Dispatch | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|
| INCR | 1 | 1.707 | 6.189 | 3.134 | 2.846 | -9.2% | 7/8 |
| MSET hot | 1 | 2.083 | 7.132 | 3.306 | 3.021 | -8.6% | 6/8 |
| INCR | 16 | 0.390 | 1.468 | 0.285 | 0.255 | -10.4% | 6/8 |
| MSET hot | 16 | 0.671 | 2.668 | 0.298 | 0.250 | -16.0% | 7/8 |
| MSET split | 16 | 0.633 | 3.077 | 0.265 | 0.289 | +9.0% | 2/8 |
| GET | 16 | 0.537 | 2.172 | 0.198 | 0.219 | +10.5% | 5/8 |
| SET | 16 | 0.486 | 2.634 | 0.218 | 0.227 | +4.2% | 5/8 |

### Worst generator p99 in milliseconds

| Workload | Depth | Redis | RedisIO4 | Dispatch | Double | vs Dispatch | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|
| INCR | 1 | 1.275 | 1.451 | 1.727 | 1.339 | -22.5% | 6/8 |
| MSET hot | 1 | 1.147 | 1.207 | 1.599 | 1.491 | -6.8% | 4/8 |
| INCR | 16 | 1.991 | 2.243 | 1.867 | 1.551 | -16.9% | 4/8 |
| MSET hot | 16 | 3.879 | 2.663 | 1.691 | 0.511 | -69.8% | 5/8 |
| MSET split | 16 | 3.067 | 6.915 | 2.191 | 1.775 | -19.0% | 5/8 |
| GET | 16 | 2.079 | 5.347 | 0.347 | 1.435 | +313.5% | 3/8 |
| SET | 16 | 3.955 | 7.847 | 1.207 | 1.063 | -11.9% | 4/8 |

## Four modes on CPU 9

Host CPU utilization ranged from 6.1% to 80.7% with a median of 24.3%.

### Store owner time in Dispatch

| Workload | Depth | On CPU | Runnable wait |
|---|---:|---:|---:|
| INCR | 1 | 91.4% | 0.0% |
| MSET hot | 1 | 85.2% | 0.0% |
| INCR | 16 | 90.2% | 0.0% |
| MSET hot | 16 | 88.5% | 0.0% |
| MSET split | 16 | 88.9% | 0.1% |
| GET | 16 | 87.6% | 0.1% |
| SET | 16 | 82.0% | 0.0% |

### Store owner time in Double

| Workload | Depth | On CPU | Runnable wait |
|---|---:|---:|---:|
| INCR | 1 | 92.8% | 0.0% |
| MSET hot | 1 | 88.9% | 0.0% |
| INCR | 16 | 95.5% | 0.0% |
| MSET hot | 16 | 95.3% | 0.0% |
| MSET split | 16 | 94.5% | 0.0% |
| GET | 16 | 90.6% | 0.0% |
| SET | 16 | 89.6% | 0.1% |

### Commands per second

| Workload | Depth | Redis | RedisIO4 | Dispatch | Double | vs Dispatch | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|
| INCR | 1 | 456,160 | 1,082,676 | 1,315,811 | 1,327,889 | +0.9% | 6/8 |
| MSET hot | 1 | 392,267 | 777,681 | 1,312,657 | 1,305,546 | -0.5% | 2/8 |
| INCR | 16 | 3,484,728 | 4,734,822 | 11,401,905 | 12,831,038 | +12.5% | 6/8 |
| MSET hot | 16 | 1,654,021 | 1,896,280 | 10,560,498 | 12,196,948 | +15.5% | 8/8 |
| MSET split | 16 | 1,632,268 | 1,896,863 | 10,549,714 | 11,894,431 | +12.7% | 8/8 |
| GET | 16 | 3,076,169 | 4,123,517 | 15,967,994 | 16,132,233 | +1.0% | 4/8 |
| SET | 16 | 2,657,023 | 3,374,594 | 16,112,864 | 16,592,942 | +3.0% | 6/8 |

### Busiest thread share of server CPU

| Workload | Depth | Redis | RedisIO4 | Dispatch | Double | vs Dispatch | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|
| INCR | 1 | 100.0% | 25.3% | 33.4% | 34.1% | +2.0% | 2/8 |
| MSET hot | 1 | 100.0% | 25.2% | 32.4% | 33.3% | +2.7% | 2/8 |
| INCR | 16 | 100.0% | 25.0% | 45.5% | 44.7% | -1.9% | 7/8 |
| MSET hot | 16 | 100.0% | 25.0% | 43.9% | 42.5% | -3.3% | 8/8 |
| MSET split | 16 | 100.0% | 25.0% | 44.0% | 42.0% | -4.4% | 8/8 |
| GET | 16 | 100.0% | 25.0% | 32.1% | 32.3% | +0.6% | 3/8 |
| SET | 16 | 100.0% | 25.0% | 31.9% | 32.1% | +0.7% | 3/8 |

### Server CPU in microseconds per command

| Workload | Depth | Redis | RedisIO4 | Dispatch | Double | vs Dispatch | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|
| INCR | 1 | 1.356 | 2.795 | 2.081 | 2.069 | -0.5% | 5/8 |
| MSET hot | 1 | 1.711 | 4.214 | 2.068 | 2.071 | +0.1% | 1/8 |
| INCR | 16 | 0.230 | 0.773 | 0.172 | 0.167 | -2.8% | 6/8 |
| MSET hot | 16 | 0.538 | 2.029 | 0.191 | 0.184 | -3.5% | 7/8 |
| MSET split | 16 | 0.547 | 2.028 | 0.191 | 0.187 | -1.8% | 6/8 |
| GET | 16 | 0.268 | 0.897 | 0.171 | 0.173 | +1.2% | 3/8 |
| SET | 16 | 0.318 | 1.111 | 0.164 | 0.168 | +2.6% | 2/8 |

### Worst generator p99 in milliseconds

| Workload | Depth | Redis | RedisIO4 | Dispatch | Double | vs Dispatch | Wins |
|---|---:|---:|---:|---:|---:|---:|---:|
| INCR | 1 | 0.271 | 0.103 | 0.059 | 0.055 | -6.8% | 4/8 |
| MSET hot | 1 | 0.319 | 0.135 | 0.063 | 0.055 | -12.7% | 6/8 |
| INCR | 16 | 0.563 | 0.311 | 0.151 | 0.131 | -13.2% | 6/8 |
| MSET hot | 16 | 1.187 | 0.711 | 0.167 | 0.155 | -7.2% | 6/8 |
| MSET split | 16 | 1.207 | 0.715 | 0.179 | 0.163 | -8.9% | 5/8 |
| GET | 16 | 0.639 | 0.319 | 0.079 | 0.063 | -20.3% | 6/8 |
| SET | 16 | 0.735 | 0.439 | 0.083 | 0.063 | -24.1% | 6/8 |

## Longer pipelines on CPU 8

Host CPU utilization ranged from 19.9% to 54.4% with a median of 26.2%.

### Store owner time in Dispatch

| Workload | Depth | On CPU | Runnable wait |
|---|---:|---:|---:|
| INCR | 16 | 78.5% | 15.1% |
| MSET hot | 16 | 66.0% | 29.1% |

### Store owner time in Double

| Workload | Depth | On CPU | Runnable wait |
|---|---:|---:|---:|
| INCR | 16 | 65.8% | 32.8% |
| MSET hot | 16 | 80.0% | 16.6% |

### Commands per second

| Workload | Depth | Dispatch | Double | vs Dispatch | Wins |
|---|---:|---:|---:|---:|---:|
| INCR | 16 | 9,596,636 | 8,644,963 | -9.9% | 6/12 |
| MSET hot | 16 | 7,718,643 | 9,254,280 | +19.9% | 8/12 |

### Busiest thread share of server CPU

| Workload | Depth | Dispatch | Double | vs Dispatch | Wins |
|---|---:|---:|---:|---:|---:|
| INCR | 16 | 46.2% | 44.8% | -2.9% | 11/12 |
| MSET hot | 16 | 43.9% | 42.3% | -3.9% | 11/12 |

### Server CPU in microseconds per command

| Workload | Depth | Dispatch | Double | vs Dispatch | Wins |
|---|---:|---:|---:|---:|---:|
| INCR | 16 | 0.174 | 0.171 | -1.6% | 9/12 |
| MSET hot | 16 | 0.191 | 0.189 | -1.3% | 6/12 |

### Worst generator p99 in milliseconds

| Workload | Depth | Dispatch | Double | vs Dispatch | Wins |
|---|---:|---:|---:|---:|---:|
| INCR | 16 | 1.019 | 0.987 | -3.1% | 6/12 |
| MSET hot | 16 | 1.767 | 0.707 | -60.0% | 9/12 |

## Longer pipelines on CPU 9

Host CPU utilization ranged from 24.5% to 69.9% with a median of 35.7%.

### Store owner time in Dispatch

| Workload | Depth | On CPU | Runnable wait |
|---|---:|---:|---:|
| INCR | 16 | 91.1% | 0.2% |
| MSET hot | 16 | 89.3% | 0.1% |

### Store owner time in Double

| Workload | Depth | On CPU | Runnable wait |
|---|---:|---:|---:|
| INCR | 16 | 97.1% | 0.0% |
| MSET hot | 16 | 95.0% | 0.2% |

### Commands per second

| Workload | Depth | Dispatch | Double | vs Dispatch | Wins |
|---|---:|---:|---:|---:|---:|
| INCR | 16 | 10,500,032 | 12,075,533 | +15.0% | 9/12 |
| MSET hot | 16 | 9,958,686 | 10,095,923 | +1.4% | 6/12 |

### Busiest thread share of server CPU

| Workload | Depth | Dispatch | Double | vs Dispatch | Wins |
|---|---:|---:|---:|---:|---:|
| INCR | 16 | 45.3% | 44.6% | -1.5% | 8/12 |
| MSET hot | 16 | 44.3% | 42.9% | -3.2% | 11/12 |

### Server CPU in microseconds per command

| Workload | Depth | Dispatch | Double | vs Dispatch | Wins |
|---|---:|---:|---:|---:|---:|
| INCR | 16 | 0.188 | 0.183 | -2.4% | 7/12 |
| MSET hot | 16 | 0.202 | 0.210 | +4.2% | 6/12 |

### Worst generator p99 in milliseconds

| Workload | Depth | Dispatch | Double | vs Dispatch | Wins |
|---|---:|---:|---:|---:|---:|
| INCR | 16 | 0.271 | 0.211 | -22.1% | 7/12 |
| MSET hot | 16 | 0.235 | 0.267 | +13.6% | 5/12 |
