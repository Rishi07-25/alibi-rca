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
| high confidence and wrong (lower is better) | 0/15 | 0/15 | 7/15 |
| cited evidence IDs that resolve | 212/212 | 227/227 | n/a |
| stable over repeats | 15/15 | n/a | n/a |
| incidents where a model step fell back to code (LLM versions) | n/a | n/a | n/a |
| median seconds | 1.214 | 0.977 | 0.0 |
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
| h2_schema_ts | alibi_no_replay | incident | SUSPECTED (PROVEN) | EVT-562 | no |
| h2_schema_ts_no_replay | alibi_no_replay | incident | SUPPORTED (SUPPORTED) | SCH-310 | yes |
| h2_sql_unit | alibi_no_replay | incident | SUSPECTED (PROVEN) | 95af11f | yes |
| h2_two_faults | alibi_no_replay | incident | SUSPECTED (PROVEN) | f4baa96 | no |
| h2_tz_injection | alibi_no_replay | incident | SUPPORTED (PROVEN) | 7d4af81 | yes |
| h2_api_major_no_replay | loudest_error | incident | None (SUSPECTED) | EVT-272 | yes |
| h2_auth_key | loudest_error | incident | None (SUPPORTED) | SEC-2893 | yes |
| h2_config_grace | loudest_error | incident | None (PROVEN) | EVT-265 | no |
| h2_dq_mislabel | loudest_error | incident | None (PROVEN) | CFG-6053 | no |
| h2_false_maintenance | loudest_error | incident | None (None) | CFG-9944 | no |
| h2_false_seasonal | loudest_error | incident | None (None) | CFG-2974 | no |
| h2_gcp_pii | loudest_error | incident | None (SUPPORTED) | EVT-286 | no |
| h2_infra_oom | loudest_error | incident | None (SUPPORTED) | INF-4057 | yes |
| h2_missing_evidence | loudest_error | incident | None (UNKNOWN) | - | no |
| h2_promise_rule | loudest_error | incident | None (PROVEN) | BR-983 | yes |
| h2_schema_ts | loudest_error | incident | None (PROVEN) | SCH-692 | yes |
| h2_schema_ts_no_replay | loudest_error | incident | None (SUPPORTED) | SCH-310 | yes |
| h2_sql_unit | loudest_error | incident | None (PROVEN) | 95af11f | yes |
| h2_two_faults | loudest_error | incident | None (PROVEN) | f4baa96 | no |
| h2_tz_injection | loudest_error | incident | None (PROVEN) | EVT-745 | no |

## Recommendation (Level 2)

| check | alibi |
|---|---|
| right kind of action | 15/15 |
| aimed at the real cause | 12/12 |
| exact file and value | 5/5 |
| undoes at least 80% of the damage (simulator's healthy value) | 7/7 |
| no row made worse, nothing unneeded changed | 15/15 |
| package complete, nothing applied | 15/15 |
| all of the above | 15/15 |

| incident | decision | action | rehearsal | risk | all checks |
|---|---|---|---|---|---|
| h2_api_major_no_replay | make_change | reduce_load | not_possible | MEDIUM | yes |
| h2_auth_key | make_change | update_credential | not_possible | HIGH | yes |
| h2_config_grace | make_change | restore_value, reduce_load | passed | MEDIUM | yes |
| h2_dq_mislabel | make_change | correct_data | passed | MEDIUM | yes |
| h2_false_maintenance | no_change | - | not_possible | NONE | yes |
| h2_false_seasonal | no_change | - | not_possible | NONE | yes |
| h2_gcp_pii | wait | wait_for_provider | not_possible | MEDIUM | yes |
| h2_infra_oom | make_change | restore_value | not_possible | MEDIUM | yes |
| h2_missing_evidence | investigate_more | - | not_possible | NONE | yes |
| h2_promise_rule | make_change | reverse_recorded_change | passed | LOW | yes |
| h2_schema_ts | make_change | adapt_input | passed | MEDIUM | yes |
| h2_schema_ts_no_replay | make_change | reverse_recorded_change | not_possible | HIGH | yes |
| h2_sql_unit | make_change | revert_change | passed | LOW | yes |
| h2_two_faults | make_change | correct_data, revert_change | passed | MEDIUM | yes |
| h2_tz_injection | make_change | revert_change | passed | LOW | yes |
