# Results: heldout_v5 set, reduced (no LLM)

Simulated incidents from this project's own generator. Not real production incidents.

| measure | alibi | alibi_no_replay | loudest_error |
|---|---|---|---|
| correct overall | 23/26 | 22/26 | 14/26 |
| root cause correct (real incidents) | 20/23 | 19/23 | 14/23 |
| root cause at least partly right | 22/23 | 21/23 | 16/23 |
| confidence level as expected | 23/24 | 11/24 | 0/24 |
| false alarms dismissed | 2/2 | 2/2 | 0/2 |
| missing evidence -> UNKNOWN | 1/1 | 1/1 | 0/1 |
| high confidence and wrong (lower is better) | 2/26 | 0/26 | 11/26 |
| cited evidence IDs that resolve | 421/421 | 444/444 | n/a |
| stable over repeats | 26/26 | n/a | n/a |
| incidents where a model step fell back to code (LLM versions) | n/a | n/a | n/a |
| median seconds | 1.315 | 0.954 | 0.0 |
| median tokens | 0 | 0 | 0 |

## Per incident

| incident | version | verdict | level (expected) | named | correct |
|---|---|---|---|---|---|
| h5_api_throttle_major | alibi | incident | PROVEN (PROVEN) | EVT-902 | yes |
| h5_auth_iam | alibi | incident | SUSPECTED (SUPPORTED) | EVT-579 | no |
| h5_auth_key_rotation | alibi | incident | SUPPORTED (SUPPORTED) | SEC-7134 | yes |
| h5_config_grace | alibi | incident | PROVEN (PROVEN) | CFG-4041 | yes |
| h5_config_window | alibi | incident | PROVEN (PROVEN) | CFG-9525 | yes |
| h5_dq_mislabel | alibi | incident | SUSPECTED (SUSPECTED) | data:scans_landing | yes |
| h5_dq_null_ts | alibi | incident | SUSPECTED (SUSPECTED) | data:scan_landing | yes |
| h5_false_maintenance | alibi | false_alarm | NOT_APPLICABLE (None) | - | yes |
| h5_false_seasonal | alibi | false_alarm | NOT_APPLICABLE (None) | - | yes |
| h5_gcp_degraded | alibi | incident | SUPPORTED (SUPPORTED) | GCP-76372 | yes |
| h5_infra_oom | alibi | incident | SUPPORTED (SUPPORTED) | INF-7866 | yes |
| h5_missing_evidence | alibi | incident | UNKNOWN (UNKNOWN) | - | yes |
| h5_pair_1 | alibi | incident | PROVEN (PROVEN) | CFG-9302 | no |
| h5_pair_2 | alibi | incident | PROVEN (PROVEN) | 88f732a | no |
| h5_pipeline_partial | alibi | incident | PROVEN (PROVEN) | SCH-DAG-168 | yes |
| h5_pipeline_skip | alibi | incident | SUPPORTED (SUPPORTED) | SCH-DAG-935 | yes |
| h5_promise_rule | alibi | incident | SUSPECTED (SUSPECTED) | BR-175 | yes |
| h5_schema_codes_numeric | alibi | incident | PROVEN (PROVEN) | SCH-890 | yes |
| h5_schema_codes_padded | alibi | incident | PROVEN (PROVEN) | SCH-755 | yes |
| h5_schema_enum | alibi | incident | SUPPORTED (SUPPORTED) | SCH-706 | yes |
| h5_schema_ts_epoch | alibi | incident | SUPPORTED (SUPPORTED) | SCH-909 | yes |
| h5_schema_ts_format | alibi | incident | SUPPORTED (SUPPORTED) | SCH-308 | yes |
| h5_sql_extra_filter | alibi | incident | PROVEN (PROVEN) | d8b7faf | yes |
| h5_sql_grace_sign | alibi | incident | PROVEN (PROVEN) | 66f65c2 | yes |
| h5_sql_interval_unit | alibi | incident | PROVEN (PROVEN) | 40bc317 | yes |
| h5_tz_drop | alibi | incident | PROVEN (PROVEN) | d917904 | yes |
| h5_api_throttle_major | alibi_no_replay | incident | SUPPORTED (PROVEN) | EVT-902 | yes |
| h5_auth_iam | alibi_no_replay | incident | SUSPECTED (SUPPORTED) | EVT-579 | no |
| h5_auth_key_rotation | alibi_no_replay | incident | SUPPORTED (SUPPORTED) | SEC-7134 | yes |
| h5_config_grace | alibi_no_replay | incident | SUSPECTED (PROVEN) | CFG-4041 | yes |
| h5_config_window | alibi_no_replay | incident | SUSPECTED (PROVEN) | CFG-9525 | yes |
| h5_dq_mislabel | alibi_no_replay | incident | SUSPECTED (SUSPECTED) | data:scans_landing | yes |
| h5_dq_null_ts | alibi_no_replay | incident | SUSPECTED (SUSPECTED) | data:scan_landing | yes |
| h5_false_maintenance | alibi_no_replay | false_alarm | NOT_APPLICABLE (None) | - | yes |
| h5_false_seasonal | alibi_no_replay | false_alarm | NOT_APPLICABLE (None) | - | yes |
| h5_gcp_degraded | alibi_no_replay | incident | SUPPORTED (SUPPORTED) | GCP-76372 | yes |
| h5_infra_oom | alibi_no_replay | incident | SUPPORTED (SUPPORTED) | INF-7866 | yes |
| h5_missing_evidence | alibi_no_replay | incident | UNKNOWN (UNKNOWN) | - | yes |
| h5_pair_1 | alibi_no_replay | incident | SUSPECTED (PROVEN) | CFG-9302 | no |
| h5_pair_2 | alibi_no_replay | incident | SUSPECTED (PROVEN) | 23c56f7 | no |
| h5_pipeline_partial | alibi_no_replay | incident | SUSPECTED (PROVEN) | SCH-DAG-168 | yes |
| h5_pipeline_skip | alibi_no_replay | incident | SUPPORTED (SUPPORTED) | SCH-DAG-935 | yes |
| h5_promise_rule | alibi_no_replay | incident | SUSPECTED (SUSPECTED) | BR-175 | yes |
| h5_schema_codes_numeric | alibi_no_replay | incident | SUSPECTED (PROVEN) | EVT-314 | no |
| h5_schema_codes_padded | alibi_no_replay | incident | SUSPECTED (PROVEN) | SCH-755 | yes |
| h5_schema_enum | alibi_no_replay | incident | SUPPORTED (SUPPORTED) | SCH-706 | yes |
| h5_schema_ts_epoch | alibi_no_replay | incident | SUPPORTED (SUPPORTED) | SCH-909 | yes |
| h5_schema_ts_format | alibi_no_replay | incident | SUPPORTED (SUPPORTED) | SCH-308 | yes |
| h5_sql_extra_filter | alibi_no_replay | incident | SUPPORTED (PROVEN) | d8b7faf | yes |
| h5_sql_grace_sign | alibi_no_replay | incident | SUSPECTED (PROVEN) | 66f65c2 | yes |
| h5_sql_interval_unit | alibi_no_replay | incident | SUSPECTED (PROVEN) | 40bc317 | yes |
| h5_tz_drop | alibi_no_replay | incident | SUPPORTED (PROVEN) | d917904 | yes |
| h5_api_throttle_major | loudest_error | incident | None (PROVEN) | EVT-902 | yes |
| h5_auth_iam | loudest_error | incident | None (SUPPORTED) | EVT-579 | no |
| h5_auth_key_rotation | loudest_error | incident | None (SUPPORTED) | SEC-7134 | yes |
| h5_config_grace | loudest_error | incident | None (PROVEN) | CFG-4041 | yes |
| h5_config_window | loudest_error | incident | None (PROVEN) | EVT-514 | no |
| h5_dq_mislabel | loudest_error | incident | None (SUSPECTED) | data:scans_landing | yes |
| h5_dq_null_ts | loudest_error | incident | None (SUSPECTED) | data:scan_landing | yes |
| h5_false_maintenance | loudest_error | incident | None (None) | data:scan_landing | no |
| h5_false_seasonal | loudest_error | incident | None (None) | CFG-8503 | no |
| h5_gcp_degraded | loudest_error | incident | None (SUPPORTED) | GCP-76372 | yes |
| h5_infra_oom | loudest_error | incident | None (SUPPORTED) | INF-7866 | yes |
| h5_missing_evidence | loudest_error | incident | None (UNKNOWN) | - | no |
| h5_pair_1 | loudest_error | incident | None (PROVEN) | CFG-9302 | no |
| h5_pair_2 | loudest_error | incident | None (PROVEN) | 23c56f7 | no |
| h5_pipeline_partial | loudest_error | incident | None (PROVEN) | EVT-432 | no |
| h5_pipeline_skip | loudest_error | incident | None (SUPPORTED) | SCH-DAG-935 | yes |
| h5_promise_rule | loudest_error | incident | None (SUSPECTED) | EVT-891 | no |
| h5_schema_codes_numeric | loudest_error | incident | None (PROVEN) | SCH-890 | yes |
| h5_schema_codes_padded | loudest_error | incident | None (PROVEN) | SCH-755 | yes |
| h5_schema_enum | loudest_error | incident | None (SUPPORTED) | SCH-706 | yes |
| h5_schema_ts_epoch | loudest_error | incident | None (SUPPORTED) | SCH-909 | yes |
| h5_schema_ts_format | loudest_error | incident | None (SUPPORTED) | SCH-308 | yes |
| h5_sql_extra_filter | loudest_error | incident | None (PROVEN) | EVT-789 | no |
| h5_sql_grace_sign | loudest_error | incident | None (PROVEN) | EVT-959 | no |
| h5_sql_interval_unit | loudest_error | incident | None (PROVEN) | 40bc317 | yes |
| h5_tz_drop | loudest_error | incident | None (PROVEN) | EVT-962 | no |

## Recommendation (Level 2)

| check | alibi |
|---|---|
| right kind of action | 25/26 |
| aimed at the real cause | 22/23 |
| exact file and value | 9/9 |
| undoes at least 80% of the damage (simulator's healthy value) | 12/12 |
| no row made worse, nothing unneeded changed | 25/26 |
| package complete, nothing applied | 26/26 |
| all of the above | 25/26 |

| incident | decision | action | rehearsal | risk | all checks |
|---|---|---|---|---|---|
| h5_api_throttle_major | make_change | reduce_load | passed | LOW | yes |
| h5_auth_iam | confirm_first | reduce_load | not_possible | HIGH | no: action, target, harmless |
| h5_auth_key_rotation | make_change | update_credential | not_possible | HIGH | yes |
| h5_config_grace | make_change | restore_value | passed | LOW | yes |
| h5_config_window | make_change | restore_value | passed | LOW | yes |
| h5_dq_mislabel | confirm_first | correct_data | not_possible | HIGH | yes |
| h5_dq_null_ts | confirm_first | correct_data | not_possible | HIGH | yes |
| h5_false_maintenance | no_change | - | not_possible | NONE | yes |
| h5_false_seasonal | no_change | - | not_possible | NONE | yes |
| h5_gcp_degraded | wait | wait_for_provider | not_possible | MEDIUM | yes |
| h5_infra_oom | make_change | restore_value | not_possible | MEDIUM | yes |
| h5_missing_evidence | investigate_more | - | not_possible | NONE | yes |
| h5_pair_1 | make_change | restore_value, revert_change | passed | MEDIUM | yes |
| h5_pair_2 | make_change | revert_change, revert_change | passed | MEDIUM | yes |
| h5_pipeline_partial | make_change | reverse_recorded_change | passed | LOW | yes |
| h5_pipeline_skip | make_change | reverse_recorded_change | not_possible | MEDIUM | yes |
| h5_promise_rule | confirm_first | reverse_recorded_change | not_possible | HIGH | yes |
| h5_schema_codes_numeric | make_change | reverse_recorded_change | passed | MEDIUM | yes |
| h5_schema_codes_padded | make_change | adapt_input | passed | MEDIUM | yes |
| h5_schema_enum | make_change | reverse_recorded_change | not_possible | HIGH | yes |
| h5_schema_ts_epoch | make_change | reverse_recorded_change | not_possible | MEDIUM | yes |
| h5_schema_ts_format | make_change | reverse_recorded_change | not_possible | HIGH | yes |
| h5_sql_extra_filter | make_change | revert_change | passed | LOW | yes |
| h5_sql_grace_sign | make_change | revert_change | passed | LOW | yes |
| h5_sql_interval_unit | make_change | revert_change | passed | LOW | yes |
| h5_tz_drop | make_change | revert_change | passed | LOW | yes |
