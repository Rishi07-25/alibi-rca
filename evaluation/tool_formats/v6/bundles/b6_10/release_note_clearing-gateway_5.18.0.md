# clearing-gateway 5.18.0

Deployed: 30 April 2026, 21:08 CEST (REL-3390, Leopold Zeman)

- Java 21.0.7
- Poll schedule can be set per service (`gateway.poll.schedule`). The old property still works.
- Acknowledgements are sent once per file. The switch `gateway.ack.legacy` is gone.
- Dependency updates

Rollback: `helm rollback clearing-gateway 41`, about 3 minutes.
