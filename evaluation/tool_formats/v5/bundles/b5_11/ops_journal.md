# Streaming ops journal (times EEST, UTC+3)

| when | who | what |
|---|---|---|
| 2026-05-28 10:30 | jonna.l | kafka-3: disk swapped, back in sync after 40 min |
| 2026-06-03 13:15 | eetu.r | shop.purchases: 12 -> 24 partitions |
| 2026-06-08 16:40 | aino.k | session-loader 3.9.1 to prod (faster Parquet writer, zstd) |
| 2026-06-09 14:05 | atlantis | infra PR 4127 applied |
| 2026-06-09 14:58 | jonna.l | kafka-2: kernel patch, reboot. Offline 14:58 - 15:03, under-replicated partitions 0 again at 15:09 |
| 2026-06-09 15:31 | aino.k | rows for the noon run look low. Loader says OK. Is it the reboot? |
| 2026-06-09 21:40 | aino.k | evening run low as well, players online are normal (412k at 21:00, same as last Tuesday) |
| 2026-06-10 09:55 | jonna.l | night and morning runs the same. Collecting files |
