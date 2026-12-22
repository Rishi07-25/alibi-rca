# Outputs for every practice and evaluation incident

All incidents are simulated (this project's generator). Runs are in reduced mode (no language model).
Each folder holds the JSON package, the readable report and the step trace of the full Alibi version.
Scores are in `docs/RESULTS.md`; ground truth stays under `evaluation/data/<set>/truth` (not in the bundles).

## dev

| incident | verdict | root cause | level | severity | correct | report |
|---|---|---|---|---|---|---|
| dev_api_major | incident | EVT-358 | PROVEN | SEV1 | yes | [report](dev/dev_api_major/report.html) |
| dev_app_code_tz | incident | 9796162 | PROVEN | SEV1 | yes | [report](dev/dev_app_code_tz/report.html) |
| dev_auth_iam | incident | IAM-7787 | SUPPORTED | SEV2 | yes | [report](dev/dev_auth_iam/report.html) |
| dev_config_window | incident | CFG-9831 | PROVEN | SEV1 | yes | [report](dev/dev_config_window/report.html) |
| dev_dq_no_replay | incident | data:scans_landing | SUSPECTED | SEV1 | yes | [report](dev/dev_dq_no_replay/report.html) |
| dev_dq_null | incident | data:scan_landing | PROVEN | SEV1 | yes | [report](dev/dev_dq_null/report.html) |
| dev_false_maintenance | false_alarm | - | NOT_APPLICABLE | SEV4 | yes | [report](dev/dev_false_maintenance/report.html) |
| dev_false_seasonal | false_alarm | - | NOT_APPLICABLE | SEV4 | yes | [report](dev/dev_false_seasonal/report.html) |
| dev_gcp | incident | GCP-19130 | SUPPORTED | SEV1 | yes | [report](dev/dev_gcp/report.html) |
| dev_injection | incident | CFG-6789 | PROVEN | SEV1 | yes | [report](dev/dev_injection/report.html) |
| dev_missing_evidence | incident | - | UNKNOWN | SEV1 | yes | [report](dev/dev_missing_evidence/report.html) |
| dev_pii | incident | SCH-601 | PROVEN | SEV1 | yes | [report](dev/dev_pii/report.html) |
| dev_pipeline_partial | incident | SCH-DAG-997 | PROVEN | SEV1 | yes | [report](dev/dev_pipeline_partial/report.html) |
| dev_pipeline_skip | incident | SCH-DAG-264 | SUPPORTED | SEV1 | yes | [report](dev/dev_pipeline_skip/report.html) |
| dev_schema_enum | incident | SCH-489 | PROVEN | SEV1 | yes | [report](dev/dev_schema_enum/report.html) |
| dev_sql_no_replay | incident | c07d9a3 | SUSPECTED | SEV1 | yes | [report](dev/dev_sql_no_replay/report.html) |
| dev_sql_sign | incident | ffb973f | PROVEN | SEV1 | yes | [report](dev/dev_sql_sign/report.html) |
| dev_two_faults | incident | CFG-9688 + EVT-334 | PROVEN | SEV1 | yes | [report](dev/dev_two_faults/report.html) |
| dev_tz_no_replay | incident | 5c73b17 | SUPPORTED | SEV1 | yes | [report](dev/dev_tz_no_replay/report.html) |

## heldout

| incident | verdict | root cause | level | severity | correct | report |
|---|---|---|---|---|---|---|
| ho_api_major_no_replay | incident | EVT-307 | SUSPECTED | SEV1 | yes | [report](heldout/ho_api_major_no_replay/report.html) |
| ho_auth_key | incident | SEC-7157 | SUPPORTED | SEV2 | yes | [report](heldout/ho_auth_key/report.html) |
| ho_config_grace | incident | CFG-4701 + EVT-124 | PROVEN | SEV1 | no | [report](heldout/ho_config_grace/report.html) |
| ho_dq_mislabel | incident | data:landing_scan_events | PROVEN | SEV1 | yes | [report](heldout/ho_dq_mislabel/report.html) |
| ho_false_maintenance | false_alarm | - | NOT_APPLICABLE | SEV4 | yes | [report](heldout/ho_false_maintenance/report.html) |
| ho_false_seasonal | incident | data:raw_scans | SUSPECTED | SEV1 | no | [report](heldout/ho_false_seasonal/report.html) |
| ho_gcp_pii | incident | GCP-89853 | SUPPORTED | SEV1 | yes | [report](heldout/ho_gcp_pii/report.html) |
| ho_infra_oom | incident | INF-8461 | SUPPORTED | SEV1 | yes | [report](heldout/ho_infra_oom/report.html) |
| ho_missing_evidence | incident | - | UNKNOWN | SEV2 | yes | [report](heldout/ho_missing_evidence/report.html) |
| ho_promise_rule | incident | BR-548 | PROVEN | SEV1 | yes | [report](heldout/ho_promise_rule/report.html) |
| ho_schema_ts | incident | SCH-921 | PROVEN | SEV1 | yes | [report](heldout/ho_schema_ts/report.html) |
| ho_schema_ts_no_replay | incident | SCH-540 | SUPPORTED | SEV1 | yes | [report](heldout/ho_schema_ts_no_replay/report.html) |
| ho_sql_unit | incident | 59fa5d4 | PROVEN | SEV2 | yes | [report](heldout/ho_sql_unit/report.html) |
| ho_two_faults | incident | data:raw_scans | PROVEN | SEV1 | no | [report](heldout/ho_two_faults/report.html) |
| ho_tz_injection | incident | b8d3d1a | PROVEN | SEV1 | yes | [report](heldout/ho_tz_injection/report.html) |

## heldout_v2

| incident | verdict | root cause | level | severity | correct | report |
|---|---|---|---|---|---|---|
| h2_api_major_no_replay | incident | EVT-272 | SUPPORTED | SEV1 | yes | [report](heldout_v2/h2_api_major_no_replay/report.html) |
| h2_auth_key | incident | SEC-2893 | SUPPORTED | SEV2 | yes | [report](heldout_v2/h2_auth_key/report.html) |
| h2_config_grace | incident | CFG-5067 + EVT-265 | PROVEN | SEV1 | yes | [report](heldout_v2/h2_config_grace/report.html) |
| h2_dq_mislabel | incident | data:raw_scans | PROVEN | SEV1 | yes | [report](heldout_v2/h2_dq_mislabel/report.html) |
| h2_false_maintenance | false_alarm | - | NOT_APPLICABLE | SEV4 | yes | [report](heldout_v2/h2_false_maintenance/report.html) |
| h2_false_seasonal | false_alarm | - | NOT_APPLICABLE | SEV4 | yes | [report](heldout_v2/h2_false_seasonal/report.html) |
| h2_gcp_pii | incident | GCP-40132 | SUPPORTED | SEV1 | yes | [report](heldout_v2/h2_gcp_pii/report.html) |
| h2_infra_oom | incident | INF-4057 | SUPPORTED | SEV1 | yes | [report](heldout_v2/h2_infra_oom/report.html) |
| h2_missing_evidence | incident | - | UNKNOWN | SEV3 | yes | [report](heldout_v2/h2_missing_evidence/report.html) |
| h2_promise_rule | incident | BR-983 | PROVEN | SEV1 | yes | [report](heldout_v2/h2_promise_rule/report.html) |
| h2_schema_ts | incident | SCH-692 | PROVEN | SEV1 | yes | [report](heldout_v2/h2_schema_ts/report.html) |
| h2_schema_ts_no_replay | incident | SCH-310 | SUPPORTED | SEV1 | yes | [report](heldout_v2/h2_schema_ts_no_replay/report.html) |
| h2_sql_unit | incident | 95af11f | PROVEN | SEV2 | yes | [report](heldout_v2/h2_sql_unit/report.html) |
| h2_two_faults | incident | data:scans_landing + f4baa96 | PROVEN | SEV1 | yes | [report](heldout_v2/h2_two_faults/report.html) |
| h2_tz_injection | incident | 7d4af81 | PROVEN | SEV1 | yes | [report](heldout_v2/h2_tz_injection/report.html) |
