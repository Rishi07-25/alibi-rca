# Results: dev set, reduced (no LLM)

Simulated incidents from this project's own generator. Not real production incidents.

| measure | alibi | alibi_no_replay | loudest_error |
|---|---|---|---|
| correct overall | 19/19 | 18/19 | 11/19 |
| root cause correct (real incidents) | 16/16 | 15/16 | 11/16 |
| root cause at least partly right | 16/16 | 16/16 | 12/16 |
| confidence level as expected | 16/17 | 6/17 | 0/17 |
| false alarms dismissed | 2/2 | 2/2 | 0/2 |
| missing evidence -> UNKNOWN | 1/1 | 1/1 | 0/1 |
| high confidence and wrong (lower is better) | 0/19 | 0/19 | 7/19 |
| cited evidence IDs that resolve | 292/292 | 304/304 | n/a |
| stable over repeats | 19/19 | n/a | n/a |
| incidents where a model step fell back to code (LLM versions) | n/a | n/a | n/a |
| median seconds | 1.806 | 0.987 | 0.0 |
| median tokens | 0 | 0 | 0 |

## Per incident

| incident | version | verdict | level (expected) | named | correct |
|---|---|---|---|---|---|
| dev_api_major | alibi | incident | PROVEN (PROVEN) | EVT-358 | yes |
| dev_app_code_tz | alibi | incident | PROVEN (PROVEN) | 9796162 | yes |
| dev_auth_iam | alibi | incident | SUPPORTED (SUPPORTED) | IAM-7787 | yes |
| dev_config_window | alibi | incident | PROVEN (PROVEN) | CFG-9831 | yes |
| dev_dq_no_replay | alibi | incident | SUSPECTED (SUSPECTED) | data:scans_landing | yes |
| dev_dq_null | alibi | incident | PROVEN (PROVEN) | data:scan_landing | yes |
| dev_false_maintenance | alibi | false_alarm | NOT_APPLICABLE (None) | - | yes |
| dev_false_seasonal | alibi | false_alarm | NOT_APPLICABLE (None) | - | yes |
| dev_gcp | alibi | incident | SUPPORTED (SUPPORTED) | GCP-19130 | yes |
| dev_injection | alibi | incident | PROVEN (PROVEN) | CFG-6789 | yes |
| dev_missing_evidence | alibi | incident | UNKNOWN (UNKNOWN) | - | yes |
| dev_pii | alibi | incident | PROVEN (PROVEN) | SCH-601 | yes |
| dev_pipeline_partial | alibi | incident | PROVEN (PROVEN) | SCH-DAG-997 | yes |
| dev_pipeline_skip | alibi | incident | SUPPORTED (SUPPORTED) | SCH-DAG-264 | yes |
| dev_schema_enum | alibi | incident | PROVEN (PROVEN) | SCH-489 | yes |
| dev_sql_no_replay | alibi | incident | SUSPECTED (SUSPECTED) | c07d9a3 | yes |
| dev_sql_sign | alibi | incident | PROVEN (PROVEN) | ffb973f | yes |
| dev_two_faults | alibi | incident | PROVEN (PROVEN) | CFG-9688, EVT-334 | yes |
| dev_tz_no_replay | alibi | incident | SUSPECTED (SUPPORTED) | 5c73b17 | yes |
| dev_api_major | alibi_no_replay | incident | SUPPORTED (PROVEN) | EVT-358 | yes |
| dev_app_code_tz | alibi_no_replay | incident | SUPPORTED (PROVEN) | 9796162 | yes |
| dev_auth_iam | alibi_no_replay | incident | SUPPORTED (SUPPORTED) | IAM-7787 | yes |
| dev_config_window | alibi_no_replay | incident | SUSPECTED (PROVEN) | CFG-9831 | yes |
| dev_dq_no_replay | alibi_no_replay | incident | SUSPECTED (SUSPECTED) | data:scans_landing | yes |
| dev_dq_null | alibi_no_replay | incident | SUSPECTED (PROVEN) | data:scan_landing | yes |
| dev_false_maintenance | alibi_no_replay | false_alarm | NOT_APPLICABLE (None) | - | yes |
| dev_false_seasonal | alibi_no_replay | false_alarm | NOT_APPLICABLE (None) | - | yes |
| dev_gcp | alibi_no_replay | incident | SUPPORTED (SUPPORTED) | GCP-19130 | yes |
| dev_injection | alibi_no_replay | incident | SUSPECTED (PROVEN) | CFG-6789 | yes |
| dev_missing_evidence | alibi_no_replay | incident | UNKNOWN (UNKNOWN) | - | yes |
| dev_pii | alibi_no_replay | incident | SUPPORTED (PROVEN) | SCH-601 | yes |
| dev_pipeline_partial | alibi_no_replay | incident | SUSPECTED (PROVEN) | SCH-DAG-997 | yes |
| dev_pipeline_skip | alibi_no_replay | incident | SUPPORTED (SUPPORTED) | SCH-DAG-264 | yes |
| dev_schema_enum | alibi_no_replay | incident | SUPPORTED (PROVEN) | SCH-489 | yes |
| dev_sql_no_replay | alibi_no_replay | incident | SUSPECTED (SUSPECTED) | c07d9a3 | yes |
| dev_sql_sign | alibi_no_replay | incident | SUSPECTED (PROVEN) | ffb973f | yes |
| dev_two_faults | alibi_no_replay | incident | SUSPECTED (PROVEN) | CFG-9688 | no |
| dev_tz_no_replay | alibi_no_replay | incident | SUSPECTED (SUPPORTED) | 5c73b17 | yes |
| dev_api_major | loudest_error | incident | None (PROVEN) | EVT-358 | yes |
| dev_app_code_tz | loudest_error | incident | None (PROVEN) | EVT-564 | no |
| dev_auth_iam | loudest_error | incident | None (SUPPORTED) | IAM-7787 | yes |
| dev_config_window | loudest_error | incident | None (PROVEN) | EVT-527 | no |
| dev_dq_no_replay | loudest_error | incident | None (SUSPECTED) | data:scans_landing | yes |
| dev_dq_null | loudest_error | incident | None (PROVEN) | data:scan_landing | yes |
| dev_false_maintenance | loudest_error | incident | None (None) | SCH-DAG-993 | no |
| dev_false_seasonal | loudest_error | incident | None (None) | CFG-2409 | no |
| dev_gcp | loudest_error | incident | None (SUPPORTED) | GCP-19130 | yes |
| dev_injection | loudest_error | incident | None (PROVEN) | CFG-6789 | yes |
| dev_missing_evidence | loudest_error | incident | None (UNKNOWN) | - | no |
| dev_pii | loudest_error | incident | None (PROVEN) | SCH-601 | yes |
| dev_pipeline_partial | loudest_error | incident | None (PROVEN) | EVT-550 | no |
| dev_pipeline_skip | loudest_error | incident | None (SUPPORTED) | SCH-DAG-264 | yes |
| dev_schema_enum | loudest_error | incident | None (PROVEN) | SCH-489 | yes |
| dev_sql_no_replay | loudest_error | incident | None (SUSPECTED) | c07d9a3 | yes |
| dev_sql_sign | loudest_error | incident | None (PROVEN) | ffb973f | yes |
| dev_two_faults | loudest_error | incident | None (PROVEN) | EVT-334 | no |
| dev_tz_no_replay | loudest_error | incident | None (SUPPORTED) | EVT-510 | no |

## Recommendation (Level 2)

| check | alibi |
|---|---|
| right kind of action | 19/19 |
| aimed at the real cause | 16/16 |
| exact file and value | 7/7 |
| undoes at least 80% of the damage (simulator's healthy value) | 10/10 |
| no row made worse, nothing unneeded changed | 19/19 |
| package complete, nothing applied | 19/19 |
| all of the above | 19/19 |

| incident | decision | action | rehearsal | risk | all checks |
|---|---|---|---|---|---|
| dev_api_major | make_change | reduce_load | passed | LOW | yes |
| dev_app_code_tz | make_change | revert_change | passed | LOW | yes |
| dev_auth_iam | make_change | restore_access | not_possible | HIGH | yes |
| dev_config_window | make_change | restore_value | passed | LOW | yes |
| dev_dq_no_replay | confirm_first | correct_data | not_possible | HIGH | yes |
| dev_dq_null | make_change | correct_data | passed | MEDIUM | yes |
| dev_false_maintenance | no_change | - | not_possible | NONE | yes |
| dev_false_seasonal | no_change | - | not_possible | NONE | yes |
| dev_gcp | wait | wait_for_provider | not_possible | MEDIUM | yes |
| dev_injection | make_change | restore_value | passed | LOW | yes |
| dev_missing_evidence | investigate_more | - | not_possible | NONE | yes |
| dev_pii | make_change | adapt_input | passed | MEDIUM | yes |
| dev_pipeline_partial | make_change | reverse_recorded_change | passed | LOW | yes |
| dev_pipeline_skip | make_change | reverse_recorded_change | not_possible | MEDIUM | yes |
| dev_schema_enum | make_change | adapt_input | passed | MEDIUM | yes |
| dev_sql_no_replay | confirm_first | revert_change | not_possible | HIGH | yes |
| dev_sql_sign | make_change | revert_change | passed | LOW | yes |
| dev_two_faults | make_change | restore_value, reduce_load | passed | MEDIUM | yes |
| dev_tz_no_replay | confirm_first | revert_change | not_possible | HIGH | yes |
