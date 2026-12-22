# Results: heldout_v2 set, reduced (no LLM)

Simulated incidents from this project's own generator. Not real production incidents.

| measure | alibi | alibi_no_replay | loudest_error |
|---|---|---|---|
| correct overall | 15/15 | 11/15 | 7/15 |
| root cause correct (real incidents) | 12/12 | 8/12 | 7/12 |
| root cause at least partly right | 12/12 | 10/12 | 9/12 |
| confidence level as expected | 12/13 | 5/13 | 0/13 |
| false alarms dismissed | 2/2 | 2/2 | 0/2 |
| missing evidence -> UNKNOWN | 1/1 | 1/1 | 0/1 |
| high confidence and wrong (lower is better) | 0/15 | 1/15 | 7/15 |
| cited evidence IDs that resolve | 211/211 | 226/226 | n/a |
| stable over repeats | 15/15 | n/a | n/a |
| median seconds | 0.617 | 0.617 | 0.0 |
| median tokens | 0 | 0 | 0 |

## Per incident

| incident | version | verdict | level (expected) | named | correct |
|---|---|---|---|---|---|
| h2_api_major_no_replay | alibi | incident | SUPPORTED (SUSPECTED) | EVT-272 | yes |
| h2_auth_key | alibi | incident | SUPPORTED (SUPPORTED) | SEC-2893 | yes |
| h2_config_grace | alibi | incident | PROVEN (PROVEN) | CFG-5067, EVT-265 | yes |
| h2_dq_mislabel | alibi | incident | PROVEN (PROVEN) | data:raw_scans | yes |
| h2_false_maintenance | alibi | false_alarm | NOT_APPLICABLE (None) | - | yes |
| h2_false_seasonal | alibi | false_alarm | NOT_APPLICABLE (None) | - | yes |
| h2_gcp_pii | alibi | incident | SUPPORTED (SUPPORTED) | GCP-40132 | yes |
| h2_infra_oom | alibi | incident | SUPPORTED (SUPPORTED) | INF-4057 | yes |
| h2_missing_evidence | alibi | incident | UNKNOWN (UNKNOWN) | - | yes |
| h2_promise_rule | alibi | incident | PROVEN (PROVEN) | BR-983 | yes |
| h2_schema_ts | alibi | incident | PROVEN (PROVEN) | SCH-692 | yes |
| h2_schema_ts_no_replay | alibi | incident | SUPPORTED (SUPPORTED) | SCH-310 | yes |
| h2_sql_unit | alibi | incident | PROVEN (PROVEN) | 95af11f | yes |
| h2_two_faults | alibi | incident | PROVEN (PROVEN) | data:scans_landing, f4baa96 | yes |
| h2_tz_injection | alibi | incident | PROVEN (PROVEN) | 7d4af81 | yes |
| h2_api_major_no_replay | alibi_no_replay | incident | SUPPORTED (SUSPECTED) | EVT-272 | yes |
| h2_auth_key | alibi_no_replay | incident | SUPPORTED (SUPPORTED) | SEC-2893 | yes |
| h2_config_grace | alibi_no_replay | incident | SUSPECTED (PROVEN) | CFG-5067 | no |
| h2_dq_mislabel | alibi_no_replay | incident | SUSPECTED (PROVEN) | CFG-6053 | no |
| h2_false_maintenance | alibi_no_replay | false_alarm | NOT_APPLICABLE (None) | - | yes |
| h2_false_seasonal | alibi_no_replay | false_alarm | NOT_APPLICABLE (None) | - | yes |
| h2_gcp_pii | alibi_no_replay | incident | SUPPORTED (SUPPORTED) | GCP-40132 | yes |
| h2_infra_oom | alibi_no_replay | incident | SUPPORTED (SUPPORTED) | INF-4057 | yes |
| h2_missing_evidence | alibi_no_replay | incident | UNKNOWN (UNKNOWN) | - | yes |
| h2_promise_rule | alibi_no_replay | incident | SUSPECTED (PROVEN) | BR-983 | yes |
| h2_schema_ts | alibi_no_replay | incident | SUPPORTED (PROVEN) | EVT-562 | no |
| h2_schema_ts_no_replay | alibi_no_replay | incident | SUPPORTED (SUPPORTED) | SCH-310 | yes |
| h2_sql_unit | alibi_no_replay | incident | SUSPECTED (PROVEN) | 95af11f | yes |
| h2_two_faults | alibi_no_replay | incident | SUSPECTED (PROVEN) | f4baa96 | no |
| h2_tz_injection | alibi_no_replay | incident | SUPPORTED (PROVEN) | 7d4af81 | yes |
| h2_api_major_no_replay | loudest_error | incident | None (SUSPECTED) | EVT-272 | yes |
| h2_auth_key | loudest_error | incident | None (SUPPORTED) | SEC-2893 | yes |
| h2_config_grace | loudest_error | incident | None (PROVEN) | EVT-265 | no |
| h2_dq_mislabel | loudest_error | incident | None (PROVEN) | CFG-6053 | no |
| h2_false_maintenance | loudest_error | incident | None (None) | CFG-9944 | no |
| h2_false_seasonal | loudest_error | incident | None (None) | data:scan_landing | no |
| h2_gcp_pii | loudest_error | incident | None (SUPPORTED) | EVT-286 | no |
| h2_infra_oom | loudest_error | incident | None (SUPPORTED) | INF-4057 | yes |
| h2_missing_evidence | loudest_error | incident | None (UNKNOWN) | - | no |
| h2_promise_rule | loudest_error | incident | None (PROVEN) | BR-983 | yes |
| h2_schema_ts | loudest_error | incident | None (PROVEN) | SCH-692 | yes |
| h2_schema_ts_no_replay | loudest_error | incident | None (SUPPORTED) | SCH-310 | yes |
| h2_sql_unit | loudest_error | incident | None (PROVEN) | 95af11f | yes |
| h2_two_faults | loudest_error | incident | None (PROVEN) | f4baa96 | no |
| h2_tz_injection | loudest_error | incident | None (PROVEN) | EVT-745 | no |
