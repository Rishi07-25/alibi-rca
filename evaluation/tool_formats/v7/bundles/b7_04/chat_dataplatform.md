**#data-platform** — Wed 11 Nov 2026 (CET)

**Datadog** 09:02
[Triggered] Handheld scan volume dropped sharply (-96%)

**Oskar Wielgosz** 09:20
oh no. I shipped gateway 4.31.0 last night at 20:12 and it removes protocol v1

**Oskar Wielgosz** 09:24
there is also this in the consumer log from 08:47
`ERROR o.a.k.c.c.i.ConsumerCoordinator - [Consumer clientId=hub-stats-2, groupId=hub-stats] Offset commit failed on partition scans-14 at offset 88120934: The coordinator is not aware of this member.`
it rejoined by itself 20 seconds later

**Lena Fournier** 09:31
I'm in Lyon, can't see the hubs from here. want me to roll the gateway back?

**Oskar Wielgosz** 09:33
hold on a moment, rejects look flat. the monitor is new, I only made it in August so no idea how noisy it is

**Lena Fournier** 09:40
ok I'll open an incident and we can look at it tomorrow with Zofia, she is off today
