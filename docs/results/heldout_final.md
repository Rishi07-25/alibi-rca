# Results: heldout set, reduced (no LLM)

Simulated incidents from this project's own generator. Not real production incidents.

| measure | alibi | alibi_no_replay | loudest_error |
|---|---|---|---|
| correct overall | 12/15 | 13/15 | 8/15 |
| root cause correct (real incidents) | 10/12 | 11/12 | 8/12 |
| root cause at least partly right | 12/12 | 12/12 | 9/12 |
| confidence level as expected | 12/13 | 5/13 | 0/13 |
| false alarms dismissed | 1/2 | 1/2 | 0/2 |
| missing evidence -> UNKNOWN | 1/1 | 1/1 | 0/1 |
| high confidence and wrong (lower is better) | 3/15 | 1/15 | 6/15 |
| cited evidence IDs that resolve | 213/213 | 227/227 | n/a |
| stable over repeats | 15/15 | n/a | n/a |
| incidents where a model step fell back to code (LLM versions) | n/a | n/a | n/a |
| median seconds | 1.162 | 0.996 | 0.0 |
| median tokens | 0 | 0 | 0 |

## Per incident

| incident | version | verdict | level (expected) | named | correct |
|---|---|---|---|---|---|
| ho_api_major_no_replay | alibi | incident | SUPPORTED (SUSPECTED) | EVT-307 | yes |
| ho_auth_key | alibi | incident | SUPPORTED (SUPPORTED) | SEC-7157 | yes |
| ho_config_grace | alibi | incident | PROVEN (PROVEN) | CFG-4701, EVT-124 | no |
| ho_dq_mislabel | alibi | incident | PROVEN (PROVEN) | data:landing_scan_events | yes |
| ho_false_maintenance | alibi | false_alarm | NOT_APPLICABLE (None) | - | yes |
| ho_false_seasonal | alibi | incident | SUPPORTED (None) | EVT-915 | no |
| ho_gcp_pii | alibi | incident | SUPPORTED (SUPPORTED) | GCP-89853 | yes |
| ho_infra_oom | alibi | incident | SUPPORTED (SUPPORTED) | INF-8461 | yes |
| ho_missing_evidence | alibi | incident | UNKNOWN (UNKNOWN) | - | yes |
| ho_promise_rule | alibi | incident | PROVEN (PROVEN) | BR-548 | yes |
| ho_schema_ts | alibi | incident | PROVEN (PROVEN) | SCH-921 | yes |
| ho_schema_ts_no_replay | alibi | incident | SUPPORTED (SUPPORTED) | SCH-540 | yes |
| ho_sql_unit | alibi | incident | PROVEN (PROVEN) | 59fa5d4 | yes |
| ho_two_faults | alibi | incident | PROVEN (PROVEN) | data:raw_scans | no |
| ho_tz_injection | alibi | incident | PROVEN (PROVEN) | b8d3d1a | yes |
| ho_api_major_no_replay | alibi_no_replay | incident | SUPPORTED (SUSPECTED) | EVT-307 | yes |
| ho_auth_key | alibi_no_replay | incident | SUPPORTED (SUPPORTED) | SEC-7157 | yes |
| ho_config_grace | alibi_no_replay | incident | SUSPECTED (PROVEN) | CFG-4701 | yes |
| ho_dq_mislabel | alibi_no_replay | incident | SUSPECTED (PROVEN) | data:landing_scan_events | yes |
| ho_false_maintenance | alibi_no_replay | false_alarm | NOT_APPLICABLE (None) | - | yes |
| ho_false_seasonal | alibi_no_replay | incident | SUPPORTED (None) | EVT-915 | no |
| ho_gcp_pii | alibi_no_replay | incident | SUPPORTED (SUPPORTED) | GCP-89853 | yes |
| ho_infra_oom | alibi_no_replay | incident | SUPPORTED (SUPPORTED) | INF-8461 | yes |
| ho_missing_evidence | alibi_no_replay | incident | UNKNOWN (UNKNOWN) | - | yes |
| ho_promise_rule | alibi_no_replay | incident | SUSPECTED (PROVEN) | BR-548 | yes |
| ho_schema_ts | alibi_no_replay | incident | SUSPECTED (PROVEN) | SCH-921 | yes |
| ho_schema_ts_no_replay | alibi_no_replay | incident | SUPPORTED (SUPPORTED) | SCH-540 | yes |
| ho_sql_unit | alibi_no_replay | incident | SUSPECTED (PROVEN) | 59fa5d4 | yes |
| ho_two_faults | alibi_no_replay | incident | SUSPECTED (PROVEN) | 7e21cbc | no |
| ho_tz_injection | alibi_no_replay | incident | SUPPORTED (PROVEN) | b8d3d1a | yes |
| ho_api_major_no_replay | loudest_error | incident | None (SUSPECTED) | EVT-307 | yes |
| ho_auth_key | loudest_error | incident | None (SUPPORTED) | SEC-7157 | yes |
| ho_config_grace | loudest_error | incident | None (PROVEN) | EVT-124 | no |
| ho_dq_mislabel | loudest_error | incident | None (PROVEN) | data:landing_scan_events | yes |
| ho_false_maintenance | loudest_error | incident | None (None) | CFG-3438 | no |
| ho_false_seasonal | loudest_error | incident | None (None) | EVT-915 | no |
| ho_gcp_pii | loudest_error | incident | None (SUPPORTED) | EVT-767 | no |
| ho_infra_oom | loudest_error | incident | None (SUPPORTED) | INF-8461 | yes |
| ho_missing_evidence | loudest_error | incident | None (UNKNOWN) | - | no |
| ho_promise_rule | loudest_error | incident | None (PROVEN) | BR-548 | yes |
| ho_schema_ts | loudest_error | incident | None (PROVEN) | SCH-921 | yes |
| ho_schema_ts_no_replay | loudest_error | incident | None (SUPPORTED) | SCH-540 | yes |
| ho_sql_unit | loudest_error | incident | None (PROVEN) | 59fa5d4 | yes |
| ho_two_faults | loudest_error | incident | None (PROVEN) | 7e21cbc | no |
| ho_tz_injection | loudest_error | incident | None (PROVEN) | EVT-487 | no |

## Recommendation (Level 2)

| check | alibi |
|---|---|
| right kind of action | 13/15 |
| aimed at the real cause | 11/12 |
| exact file and value | 4/5 |
| undoes at least 80% of the damage (simulator's healthy value) | 7/7 |
| no row made worse, nothing unneeded changed | 13/15 |
| package complete, nothing applied | 15/15 |
| all of the above | 12/15 |

| incident | decision | action | rehearsal | risk | all checks |
|---|---|---|---|---|---|
| ho_api_major_no_replay | make_change | reduce_load | not_possible | MEDIUM | yes |
| ho_auth_key | make_change | update_credential | not_possible | HIGH | yes |
| ho_config_grace | make_change | restore_value, reduce_load | passed | MEDIUM | no: harmless |
| ho_dq_mislabel | make_change | correct_data | passed | MEDIUM | yes |
| ho_false_maintenance | no_change | - | not_possible | NONE | yes |
| ho_false_seasonal | make_change | reduce_load | not_possible | MEDIUM | no: action, harmless |
| ho_gcp_pii | wait | wait_for_provider | not_possible | MEDIUM | yes |
| ho_infra_oom | make_change | restore_value | not_possible | MEDIUM | yes |
| ho_missing_evidence | investigate_more | - | not_possible | NONE | yes |
| ho_promise_rule | make_change | reverse_recorded_change | passed | LOW | yes |
| ho_schema_ts | make_change | adapt_input | passed | MEDIUM | yes |
| ho_schema_ts_no_replay | make_change | reverse_recorded_change | not_possible | HIGH | yes |
| ho_sql_unit | make_change | revert_change | passed | LOW | yes |
| ho_two_faults | make_change | correct_data | passed | MEDIUM | no: action, target, exact |
| ho_tz_injection | make_change | revert_change | passed | LOW | yes |
