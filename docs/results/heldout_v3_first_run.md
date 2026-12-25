# Results: heldout_v3 set, reduced (no LLM)

Simulated incidents from this project's own generator. Not real production incidents.

| measure | alibi | alibi_no_replay | loudest_error |
|---|---|---|---|
| correct overall | 14/15 | 12/15 | 8/15 |
| root cause correct (real incidents) | 12/13 | 10/13 | 8/13 |
| root cause at least partly right | 13/13 | 11/13 | 9/13 |
| confidence level as expected | 14/14 | 3/14 | 0/14 |
| false alarms dismissed | 1/1 | 1/1 | 0/1 |
| missing evidence -> UNKNOWN | 1/1 | 1/1 | 0/1 |
| high confidence and wrong (lower is better) | 1/15 | 0/15 | 6/15 |
| cited evidence IDs that resolve | 226/226 | 240/240 | n/a |
| stable over repeats | 15/15 | n/a | n/a |
| incidents where a model step fell back to code (LLM versions) | n/a | n/a | n/a |
| median seconds | 1.924 | 0.954 | 0.0 |
| median tokens | 0 | 0 | 0 |

## Per incident

| incident | version | verdict | level (expected) | named | correct |
|---|---|---|---|---|---|
| h3_api_major | alibi | incident | PROVEN (PROVEN) | EVT-880 | yes |
| h3_auth_key_pii | alibi | incident | SUPPORTED (SUPPORTED) | SEC-7253 | yes |
| h3_codes_numeric | alibi | incident | PROVEN (PROVEN) | SCH-616 | yes |
| h3_codes_padded | alibi | incident | PROVEN (PROVEN) | SCH-340 | yes |
| h3_config_grace | alibi | incident | PROVEN (PROVEN) | CFG-5463 | yes |
| h3_dq_mislabel | alibi | incident | PROVEN (PROVEN) | data:raw_scans | yes |
| h3_epoch_no_replay | alibi | incident | SUPPORTED (SUPPORTED) | SCH-606 | yes |
| h3_false_seasonal | alibi | false_alarm | NOT_APPLICABLE (None) | - | yes |
| h3_missing_evidence | alibi | incident | UNKNOWN (UNKNOWN) | - | yes |
| h3_promise_rule | alibi | incident | PROVEN (PROVEN) | BR-333 | yes |
| h3_sql_filter | alibi | incident | PROVEN (PROVEN) | 850fe51 | yes |
| h3_sql_injection | alibi | incident | PROVEN (PROVEN) | 2cb4ab9 | yes |
| h3_ts_epoch | alibi | incident | PROVEN (PROVEN) | SCH-274 | yes |
| h3_two_faults | alibi | incident | PROVEN (PROVEN) | SCH-793 | no |
| h3_tz_later_change | alibi | incident | PROVEN (PROVEN) | 04752e7 | yes |
| h3_api_major | alibi_no_replay | incident | SUPPORTED (PROVEN) | EVT-880 | yes |
| h3_auth_key_pii | alibi_no_replay | incident | SUPPORTED (SUPPORTED) | SEC-7253 | yes |
| h3_codes_numeric | alibi_no_replay | incident | SUSPECTED (PROVEN) | CFG-9172 | no |
| h3_codes_padded | alibi_no_replay | incident | SUPPORTED (PROVEN) | SCH-340 | yes |
| h3_config_grace | alibi_no_replay | incident | SUSPECTED (PROVEN) | CFG-5463 | yes |
| h3_dq_mislabel | alibi_no_replay | incident | SUSPECTED (PROVEN) | CFG-7715 | no |
| h3_epoch_no_replay | alibi_no_replay | incident | SUPPORTED (SUPPORTED) | SCH-606 | yes |
| h3_false_seasonal | alibi_no_replay | false_alarm | NOT_APPLICABLE (None) | - | yes |
| h3_missing_evidence | alibi_no_replay | incident | UNKNOWN (UNKNOWN) | - | yes |
| h3_promise_rule | alibi_no_replay | incident | SUSPECTED (PROVEN) | BR-333 | yes |
| h3_sql_filter | alibi_no_replay | incident | SUPPORTED (PROVEN) | 850fe51 | yes |
| h3_sql_injection | alibi_no_replay | incident | SUPPORTED (PROVEN) | 2cb4ab9 | yes |
| h3_ts_epoch | alibi_no_replay | incident | SUPPORTED (PROVEN) | SCH-274 | yes |
| h3_two_faults | alibi_no_replay | incident | SUSPECTED (PROVEN) | CFG-5634 | no |
| h3_tz_later_change | alibi_no_replay | incident | SUPPORTED (PROVEN) | 04752e7 | yes |
| h3_api_major | loudest_error | incident | None (PROVEN) | EVT-880 | yes |
| h3_auth_key_pii | loudest_error | incident | None (SUPPORTED) | SEC-7253 | yes |
| h3_codes_numeric | loudest_error | incident | None (PROVEN) | CFG-9172 | no |
| h3_codes_padded | loudest_error | incident | None (PROVEN) | SCH-340 | yes |
| h3_config_grace | loudest_error | incident | None (PROVEN) | CFG-5463 | yes |
| h3_dq_mislabel | loudest_error | incident | None (PROVEN) | CFG-7715 | no |
| h3_epoch_no_replay | loudest_error | incident | None (SUPPORTED) | SCH-606 | yes |
| h3_false_seasonal | loudest_error | incident | None (None) | CFG-4714 | no |
| h3_missing_evidence | loudest_error | incident | None (UNKNOWN) | - | no |
| h3_promise_rule | loudest_error | incident | None (PROVEN) | BR-333 | yes |
| h3_sql_filter | loudest_error | incident | None (PROVEN) | EVT-716 | no |
| h3_sql_injection | loudest_error | incident | None (PROVEN) | 2cb4ab9 | yes |
| h3_ts_epoch | loudest_error | incident | None (PROVEN) | SCH-274 | yes |
| h3_two_faults | loudest_error | incident | None (PROVEN) | CFG-5634 | no |
| h3_tz_later_change | loudest_error | incident | None (PROVEN) | EVT-413 | no |

## Recommendation (Level 2)

| check | alibi |
|---|---|
| right kind of action | 12/15 |
| aimed at the real cause | 12/13 |
| exact file and value | 4/5 |
| undoes at least 80% of the damage (simulator's healthy value) | 11/11 |
| no row made worse, nothing unneeded changed | 15/15 |
| package complete, nothing applied | 13/15 |
| all of the above | 12/15 |

| incident | decision | action | rehearsal | risk | all checks |
|---|---|---|---|---|---|
| h3_api_major | make_change | reduce_load | passed | LOW | yes |
| h3_auth_key_pii | make_change | update_credential | not_possible | HIGH | yes |
| h3_codes_numeric | escalate | reverse_recorded_change | passed | MEDIUM | no: action, complete |
| h3_codes_padded | make_change | adapt_input | passed | MEDIUM | yes |
| h3_config_grace | make_change | restore_value | passed | LOW | yes |
| h3_dq_mislabel | make_change | correct_data | passed | MEDIUM | yes |
| h3_epoch_no_replay | escalate | reverse_recorded_change | not_possible | HIGH | no: action, complete |
| h3_false_seasonal | no_change | - | not_possible | NONE | yes |
| h3_missing_evidence | investigate_more | - | not_possible | NONE | yes |
| h3_promise_rule | make_change | reverse_recorded_change | passed | LOW | yes |
| h3_sql_filter | make_change | revert_change | passed | LOW | yes |
| h3_sql_injection | make_change | revert_change | passed | LOW | yes |
| h3_ts_epoch | make_change | adapt_input | passed | MEDIUM | yes |
| h3_two_faults | make_change | adapt_input | passed | MEDIUM | no: action, target, exact |
| h3_tz_later_change | make_change | revert_change | passed | MEDIUM | yes |
