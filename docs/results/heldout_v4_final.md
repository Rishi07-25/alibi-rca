# Results: heldout_v4 set, reduced (no LLM)

Simulated incidents from this project's own generator. Not real production incidents.

| measure | alibi | alibi_no_replay | loudest_error |
|---|---|---|---|
| correct overall | 15/15 | 11/15 | 7/15 |
| root cause correct (real incidents) | 13/13 | 9/13 | 7/13 |
| root cause at least partly right | 13/13 | 12/13 | 10/13 |
| confidence level as expected | 14/14 | 4/14 | 0/14 |
| false alarms dismissed | 1/1 | 1/1 | 0/1 |
| missing evidence -> UNKNOWN | 1/1 | 1/1 | 0/1 |
| high confidence and wrong (lower is better) | 0/15 | 1/15 | 7/15 |
| cited evidence IDs that resolve | 241/241 | 252/252 | n/a |
| stable over repeats | 15/15 | n/a | n/a |
| incidents where a model step fell back to code (LLM versions) | n/a | n/a | n/a |
| median seconds | 1.756 | 0.894 | 0.0 |
| median tokens | 0 | 0 | 0 |

## Per incident

| incident | version | verdict | level (expected) | named | correct |
|---|---|---|---|---|---|
| h4_auth_iam | alibi | incident | SUPPORTED (SUPPORTED) | IAM-1352 | yes |
| h4_codes_numeric | alibi | incident | PROVEN (PROVEN) | SCH-306 | yes |
| h4_codes_padded | alibi | incident | PROVEN (PROVEN) | SCH-298 | yes |
| h4_config_window | alibi | incident | PROVEN (PROVEN) | CFG-4691 | yes |
| h4_dq_null | alibi | incident | PROVEN (PROVEN) | data:raw_scans | yes |
| h4_false_maintenance | alibi | false_alarm | NOT_APPLICABLE (None) | - | yes |
| h4_infra_oom | alibi | incident | SUPPORTED (SUPPORTED) | INF-4853 | yes |
| h4_missing_evidence | alibi | incident | UNKNOWN (UNKNOWN) | - | yes |
| h4_numeric_no_replay | alibi | incident | SUPPORTED (SUPPORTED) | SCH-516 | yes |
| h4_partial | alibi | incident | PROVEN (PROVEN) | SCH-DAG-818 | yes |
| h4_sql_filter | alibi | incident | PROVEN (PROVEN) | 56d47b1 | yes |
| h4_sql_unit | alibi | incident | PROVEN (PROVEN) | 3067ba6, EVT-193 | yes |
| h4_ts_epoch | alibi | incident | PROVEN (PROVEN) | SCH-589 | yes |
| h4_two_epoch_config | alibi | incident | PROVEN (PROVEN) | SCH-954, CFG-7538 | yes |
| h4_two_sql_api | alibi | incident | PROVEN (PROVEN) | 1167179, EVT-947 | yes |
| h4_auth_iam | alibi_no_replay | incident | SUPPORTED (SUPPORTED) | IAM-1352 | yes |
| h4_codes_numeric | alibi_no_replay | incident | SUSPECTED (PROVEN) | SCH-306 | yes |
| h4_codes_padded | alibi_no_replay | incident | SUPPORTED (PROVEN) | SCH-298 | yes |
| h4_config_window | alibi_no_replay | incident | SUSPECTED (PROVEN) | CFG-4691 | yes |
| h4_dq_null | alibi_no_replay | incident | SUPPORTED (PROVEN) | EVT-956 | no |
| h4_false_maintenance | alibi_no_replay | false_alarm | NOT_APPLICABLE (None) | - | yes |
| h4_infra_oom | alibi_no_replay | incident | SUPPORTED (SUPPORTED) | INF-4853 | yes |
| h4_missing_evidence | alibi_no_replay | incident | UNKNOWN (UNKNOWN) | - | yes |
| h4_numeric_no_replay | alibi_no_replay | incident | SUPPORTED (SUPPORTED) | SCH-516 | yes |
| h4_partial | alibi_no_replay | incident | SUSPECTED (PROVEN) | SCH-DAG-818 | yes |
| h4_sql_filter | alibi_no_replay | incident | SUPPORTED (PROVEN) | 56d47b1 | yes |
| h4_sql_unit | alibi_no_replay | incident | SUSPECTED (PROVEN) | 3067ba6 | no |
| h4_ts_epoch | alibi_no_replay | incident | SUSPECTED (PROVEN) | SCH-589 | yes |
| h4_two_epoch_config | alibi_no_replay | incident | SUSPECTED (PROVEN) | CFG-7538 | no |
| h4_two_sql_api | alibi_no_replay | incident | SUSPECTED (PROVEN) | EVT-947 | no |
| h4_auth_iam | loudest_error | incident | None (SUPPORTED) | burst:ingest_dockhand_hyd:1 | no |
| h4_codes_numeric | loudest_error | incident | None (PROVEN) | SCH-306 | yes |
| h4_codes_padded | loudest_error | incident | None (PROVEN) | SCH-298 | yes |
| h4_config_window | loudest_error | incident | None (PROVEN) | CFG-4691 | yes |
| h4_dq_null | loudest_error | incident | None (PROVEN) | EVT-956 | no |
| h4_false_maintenance | loudest_error | incident | None (None) | 207ebff | no |
| h4_infra_oom | loudest_error | incident | None (SUPPORTED) | INF-4853 | yes |
| h4_missing_evidence | loudest_error | incident | None (UNKNOWN) | - | no |
| h4_numeric_no_replay | loudest_error | incident | None (SUPPORTED) | SCH-516 | yes |
| h4_partial | loudest_error | incident | None (PROVEN) | EVT-577 | no |
| h4_sql_filter | loudest_error | incident | None (PROVEN) | 56d47b1 | yes |
| h4_sql_unit | loudest_error | incident | None (PROVEN) | EVT-193 | no |
| h4_ts_epoch | loudest_error | incident | None (PROVEN) | SCH-589 | yes |
| h4_two_epoch_config | loudest_error | incident | None (PROVEN) | CFG-7538 | no |
| h4_two_sql_api | loudest_error | incident | None (PROVEN) | EVT-947 | no |

## Recommendation (Level 2)

| check | alibi |
|---|---|
| right kind of action | 15/15 |
| aimed at the real cause | 13/13 |
| exact file and value | 6/6 |
| undoes at least 80% of the damage (simulator's healthy value) | 10/10 |
| no row made worse, nothing unneeded changed | 15/15 |
| package complete, nothing applied | 15/15 |
| all of the above | 15/15 |

| incident | decision | action | rehearsal | risk | all checks |
|---|---|---|---|---|---|
| h4_auth_iam | make_change | restore_access | not_possible | HIGH | yes |
| h4_codes_numeric | make_change | reverse_recorded_change | passed | MEDIUM | yes |
| h4_codes_padded | make_change | adapt_input | passed | MEDIUM | yes |
| h4_config_window | make_change | restore_value | passed | LOW | yes |
| h4_dq_null | make_change | correct_data | passed | MEDIUM | yes |
| h4_false_maintenance | no_change | - | not_possible | NONE | yes |
| h4_infra_oom | make_change | restore_value | not_possible | MEDIUM | yes |
| h4_missing_evidence | investigate_more | - | not_possible | NONE | yes |
| h4_numeric_no_replay | make_change | reverse_recorded_change | not_possible | HIGH | yes |
| h4_partial | make_change | reverse_recorded_change | passed | LOW | yes |
| h4_sql_filter | make_change | revert_change | passed | LOW | yes |
| h4_sql_unit | make_change | revert_change, reduce_load | passed | MEDIUM | yes |
| h4_ts_epoch | make_change | adapt_input | passed | MEDIUM | yes |
| h4_two_epoch_config | make_change | adapt_input, restore_value | passed | MEDIUM | yes |
| h4_two_sql_api | make_change | revert_change, reduce_load | passed | MEDIUM | yes |
