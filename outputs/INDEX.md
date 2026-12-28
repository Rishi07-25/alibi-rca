# Outputs for every practice and evaluation incident

All incidents are simulated (this project's generator). Runs are in reduced mode (no language model).
Each folder holds the JSON package, the readable report and the step trace of the full Alibi version, and the
proposed patches when there are any. Nothing was applied, and every package waits for a person.
`outputs/llm` holds the earlier Level 1 runs with a model, in the old package format.
Scores are in `docs/RESULTS.md`; ground truth stays under `evaluation/data/<set>/truth` (not in the bundles).

## dev

| incident | verdict | root cause | level | cause correct | recommendation | risk | recommendation correct | report |
|---|---|---|---|---|---|---|---|---|
| dev_api_major | incident | EVT-358 | PROVEN | yes | Slow down requests to trackwell_api, then fetch the missed data again | LOW | yes | [report](dev/dev_api_major/report.html) |
| dev_app_code_tz | incident | 9796162 | PROVEN | yes | Revert 9796162 in event_normalizer/timeparse.py | LOW | yes | [report](dev/dev_app_code_tz/report.html) |
| dev_auth_iam | incident | IAM-7787 | SUPPORTED | yes | Give roles/bigquery.dataEditor back to sa-ingest_routeiq_hyd | HIGH | yes | [report](dev/dev_auth_iam/report.html) |
| dev_config_window | incident | CFG-9831 | PROVEN | yes | Set batch_window_minutes back to 60 on ingest_scanlink | LOW | yes | [report](dev/dev_config_window/report.html) |
| dev_dq_no_replay | incident | data:scans_landing | SUSPECTED | yes | Confirm that data:scans_landing is the cause | HIGH | yes | [report](dev/dev_dq_no_replay/report.html) |
| dev_dq_null | incident | data:scan_landing | PROVEN | yes | Get the bad rows in scan_landing sent again, then reload them | MEDIUM | yes | [report](dev/dev_dq_null/report.html) |
| dev_false_maintenance | false_alarm | - | NOT_APPLICABLE | yes | The signal is a false alarm, so there is nothing to fix. | NONE | yes | [report](dev/dev_false_maintenance/report.html) |
| dev_false_seasonal | false_alarm | - | NOT_APPLICABLE | yes | The signal is a false alarm, so there is nothing to fix. | NONE | yes | [report](dev/dev_false_seasonal/report.html) |
| dev_gcp | incident | GCP-19130 | SUPPORTED | yes | Wait for ingest_dockhand's provider to recover, then load the missed data. | MEDIUM | yes | [report](dev/dev_gcp/report.html) |
| dev_injection | incident | CFG-6789 | PROVEN | yes | Set batch_window_minutes back to 60 on ingest_dockhand | LOW | yes | [report](dev/dev_injection/report.html) |
| dev_missing_evidence | incident | - | UNKNOWN | yes | The evidence does not show a cause yet, so make no change until what is missing has been collected. | NONE | yes | [report](dev/dev_missing_evidence/report.html) |
| dev_pii | incident | SCH-601 | PROVEN | yes | Accept the new format of swiftscan_feed before the pipeline reads it | MEDIUM | yes | [report](dev/dev_pii/report.html) |
| dev_pipeline_partial | incident | SCH-DAG-997 | PROVEN | yes | Reverse SCH-DAG-997 on ingest_scanlink | LOW | yes | [report](dev/dev_pipeline_partial/report.html) |
| dev_pipeline_skip | incident | SCH-DAG-264 | SUPPORTED | yes | Reverse SCH-DAG-264 on ingest_scanlink | MEDIUM | yes | [report](dev/dev_pipeline_skip/report.html) |
| dev_schema_enum | incident | SCH-489 | PROVEN | yes | Accept the new format of parcelpoint_feed before the pipeline reads it | MEDIUM | yes | [report](dev/dev_schema_enum/report.html) |
| dev_sql_no_replay | incident | c07d9a3 | SUSPECTED | yes | Confirm that c07d9a3 is the cause | HIGH | yes | [report](dev/dev_sql_no_replay/report.html) |
| dev_sql_sign | incident | ffb973f | PROVEN | yes | Revert ffb973f in sql/kpi.sql | LOW | yes | [report](dev/dev_sql_sign/report.html) |
| dev_two_faults | incident | CFG-9688 + EVT-334 | PROVEN | yes | Set batch_window_minutes back to 60 on ingest_dockhand and slow down requests to dockhand_api, then fetch the missed data again | MEDIUM | yes | [report](dev/dev_two_faults/report.html) |
| dev_tz_no_replay | incident | 5c73b17 | SUPPORTED | yes | Revert 5c73b17 in scan_parser/timeparse.py | MEDIUM | yes | [report](dev/dev_tz_no_replay/report.html) |

## heldout

| incident | verdict | root cause | level | cause correct | recommendation | risk | recommendation correct | report |
|---|---|---|---|---|---|---|---|---|
| ho_api_major_no_replay | incident | EVT-307 | SUPPORTED | yes | Slow down requests to routeiq_api, then fetch the missed data again | MEDIUM | yes | [report](heldout/ho_api_major_no_replay/report.html) |
| ho_auth_key | incident | SEC-7157 | SUPPORTED | yes | Move swiftscan_api to the new credential | HIGH | yes | [report](heldout/ho_auth_key/report.html) |
| ho_config_grace | incident | CFG-4701 + EVT-124 | PROVEN | no | Set grace_minutes back to 30 on otd_kpi and slow down requests to routeiq_api, then fetch the missed data again | MEDIUM | no | [report](heldout/ho_config_grace/report.html) |
| ho_dq_mislabel | incident | data:landing_scan_events | PROVEN | yes | Get the bad rows in landing_scan_events sent again, then reload them | MEDIUM | yes | [report](heldout/ho_dq_mislabel/report.html) |
| ho_false_maintenance | false_alarm | - | NOT_APPLICABLE | yes | The signal is a false alarm, so there is nothing to fix. | NONE | yes | [report](heldout/ho_false_maintenance/report.html) |
| ho_false_seasonal | incident | EVT-915 | SUPPORTED | no | Slow down requests to scanlink_api, then fetch the missed data again | MEDIUM | no | [report](heldout/ho_false_seasonal/report.html) |
| ho_gcp_pii | incident | GCP-89853 | SUPPORTED | yes | Wait for ingest_dockhand's provider to recover, then load the missed data. | MEDIUM | yes | [report](heldout/ho_gcp_pii/report.html) |
| ho_infra_oom | incident | INF-8461 | SUPPORTED | yes | Set the setting back to 4Gi on ingest_trackwell | MEDIUM | yes | [report](heldout/ho_infra_oom/report.html) |
| ho_missing_evidence | incident | - | UNKNOWN | yes | The evidence does not show a cause yet, so make no change until what is missing has been collected. | NONE | yes | [report](heldout/ho_missing_evidence/report.html) |
| ho_promise_rule | incident | BR-548 | PROVEN | yes | Reverse BR-548 on promise_service | LOW | yes | [report](heldout/ho_promise_rule/report.html) |
| ho_schema_ts | incident | SCH-921 | PROVEN | yes | Accept the new format of routeiq_feed before the pipeline reads it | MEDIUM | yes | [report](heldout/ho_schema_ts/report.html) |
| ho_schema_ts_no_replay | incident | SCH-540 | SUPPORTED | yes | Ask the owner of parcelpoint_api to reverse SCH-540 or send a mapping | HIGH | yes | [report](heldout/ho_schema_ts_no_replay/report.html) |
| ho_sql_unit | incident | 59fa5d4 | PROVEN | yes | Revert 59fa5d4 in sql/kpi.sql | LOW | yes | [report](heldout/ho_sql_unit/report.html) |
| ho_two_faults | incident | data:raw_scans | PROVEN | no | Get the bad rows in raw_scans sent again, then reload them | MEDIUM | no | [report](heldout/ho_two_faults/report.html) |
| ho_tz_injection | incident | b8d3d1a | PROVEN | yes | Revert b8d3d1a in scan_normaliser/timeparse.py | LOW | yes | [report](heldout/ho_tz_injection/report.html) |

## heldout_v2

| incident | verdict | root cause | level | cause correct | recommendation | risk | recommendation correct | report |
|---|---|---|---|---|---|---|---|---|
| h2_api_major_no_replay | incident | EVT-272 | SUPPORTED | yes | Slow down requests to scanlink_api, then fetch the missed data again | MEDIUM | yes | [report](heldout_v2/h2_api_major_no_replay/report.html) |
| h2_auth_key | incident | SEC-2893 | SUPPORTED | yes | Move scanlink_api to the new credential | HIGH | yes | [report](heldout_v2/h2_auth_key/report.html) |
| h2_config_grace | incident | CFG-5067 + EVT-265 | PROVEN | yes | Set grace_minutes back to 30 on kpi_on_time and slow down requests to trackwell_api, then fetch the missed data again | MEDIUM | yes | [report](heldout_v2/h2_config_grace/report.html) |
| h2_dq_mislabel | incident | data:raw_scans | PROVEN | yes | Get the bad rows in raw_scans sent again, then reload them | MEDIUM | yes | [report](heldout_v2/h2_dq_mislabel/report.html) |
| h2_false_maintenance | false_alarm | - | NOT_APPLICABLE | yes | The signal is a false alarm, so there is nothing to fix. | NONE | yes | [report](heldout_v2/h2_false_maintenance/report.html) |
| h2_false_seasonal | false_alarm | - | NOT_APPLICABLE | yes | The signal is a false alarm, so there is nothing to fix. | NONE | yes | [report](heldout_v2/h2_false_seasonal/report.html) |
| h2_gcp_pii | incident | GCP-40132 | SUPPORTED | yes | Wait for ingest_scanlink's provider to recover, then load the missed data. | MEDIUM | yes | [report](heldout_v2/h2_gcp_pii/report.html) |
| h2_infra_oom | incident | INF-4057 | SUPPORTED | yes | Set the setting back to 4Gi on ingest_parcelpoint | MEDIUM | yes | [report](heldout_v2/h2_infra_oom/report.html) |
| h2_missing_evidence | incident | - | UNKNOWN | yes | The evidence does not show a cause yet, so make no change until what is missing has been collected. | NONE | yes | [report](heldout_v2/h2_missing_evidence/report.html) |
| h2_promise_rule | incident | BR-983 | PROVEN | yes | Reverse BR-983 on promise_service | LOW | yes | [report](heldout_v2/h2_promise_rule/report.html) |
| h2_schema_ts | incident | SCH-692 | PROVEN | yes | Accept the new format of parcelpoint_feed before the pipeline reads it | MEDIUM | yes | [report](heldout_v2/h2_schema_ts/report.html) |
| h2_schema_ts_no_replay | incident | SCH-310 | SUPPORTED | yes | Ask the owner of dockhand_api to reverse SCH-310 or send a mapping | HIGH | yes | [report](heldout_v2/h2_schema_ts_no_replay/report.html) |
| h2_sql_unit | incident | 95af11f | PROVEN | yes | Revert 95af11f in sql/kpi.sql | LOW | yes | [report](heldout_v2/h2_sql_unit/report.html) |
| h2_two_faults | incident | data:scans_landing + f4baa96 | PROVEN | yes | Get the bad rows in scans_landing sent again, then reload them and revert f4baa96 in sql/kpi.sql | MEDIUM | yes | [report](heldout_v2/h2_two_faults/report.html) |
| h2_tz_injection | incident | 7d4af81 | PROVEN | yes | Revert 7d4af81 in event_normalizer/timeparse.py | LOW | yes | [report](heldout_v2/h2_tz_injection/report.html) |

## heldout_v3

| incident | verdict | root cause | level | cause correct | recommendation | risk | recommendation correct | report |
|---|---|---|---|---|---|---|---|---|
| h3_api_major | incident | EVT-880 | PROVEN | yes | Slow down requests to dockhand_api, then fetch the missed data again | LOW | yes | [report](heldout_v3/h3_api_major/report.html) |
| h3_auth_key_pii | incident | SEC-7253 | SUPPORTED | yes | Move dockhand_api to the new credential | HIGH | yes | [report](heldout_v3/h3_auth_key_pii/report.html) |
| h3_codes_numeric | incident | SCH-616 | PROVEN | yes | Ask the owner of routeiq_api to reverse SCH-616 or send a mapping | MEDIUM | yes | [report](heldout_v3/h3_codes_numeric/report.html) |
| h3_codes_padded | incident | SCH-340 | PROVEN | yes | Accept the new format of dockhand_feed before the pipeline reads it | MEDIUM | yes | [report](heldout_v3/h3_codes_padded/report.html) |
| h3_config_grace | incident | CFG-5463 | PROVEN | yes | Set grace_minutes back to 30 on ontime_kpi | LOW | yes | [report](heldout_v3/h3_config_grace/report.html) |
| h3_dq_mislabel | incident | data:raw_scans | PROVEN | yes | Get the bad rows in raw_scans sent again, then reload them | MEDIUM | yes | [report](heldout_v3/h3_dq_mislabel/report.html) |
| h3_epoch_no_replay | incident | SCH-606 | SUPPORTED | yes | Ask the owner of dockhand_api to reverse SCH-606 or send a mapping | HIGH | yes | [report](heldout_v3/h3_epoch_no_replay/report.html) |
| h3_false_seasonal | false_alarm | - | NOT_APPLICABLE | yes | The signal is a false alarm, so there is nothing to fix. | NONE | yes | [report](heldout_v3/h3_false_seasonal/report.html) |
| h3_missing_evidence | incident | - | UNKNOWN | yes | The evidence does not show a cause yet, so make no change until what is missing has been collected. | NONE | yes | [report](heldout_v3/h3_missing_evidence/report.html) |
| h3_promise_rule | incident | BR-333 | PROVEN | yes | Reverse BR-333 on promise_service | LOW | yes | [report](heldout_v3/h3_promise_rule/report.html) |
| h3_sql_filter | incident | 850fe51 | PROVEN | yes | Revert 850fe51 in sql/parse.sql | LOW | yes | [report](heldout_v3/h3_sql_filter/report.html) |
| h3_sql_injection | incident | 2cb4ab9 | PROVEN | yes | Revert 2cb4ab9 in sql/parse.sql | LOW | yes | [report](heldout_v3/h3_sql_injection/report.html) |
| h3_ts_epoch | incident | SCH-274 | PROVEN | yes | Accept the new format of routeiq_feed before the pipeline reads it | MEDIUM | yes | [report](heldout_v3/h3_ts_epoch/report.html) |
| h3_two_faults | incident | SCH-793 | PROVEN | no | Accept the new format of routeiq_feed before the pipeline reads it and set grace_minutes back to 30 on kpi_on_time | MEDIUM | yes | [report](heldout_v3/h3_two_faults/report.html) |
| h3_tz_later_change | incident | 04752e7 | PROVEN | yes | Revert 04752e7 in scan_normaliser/timeparse.py | MEDIUM | yes | [report](heldout_v3/h3_tz_later_change/report.html) |

## heldout_v4

| incident | verdict | root cause | level | cause correct | recommendation | risk | recommendation correct | report |
|---|---|---|---|---|---|---|---|---|
| h4_auth_iam | incident | IAM-1352 | SUPPORTED | yes | Give roles/bigquery.dataEditor back to sa-ingest_dockhand_hyd | HIGH | yes | [report](heldout_v4/h4_auth_iam/report.html) |
| h4_codes_numeric | incident | SCH-306 | PROVEN | yes | Ask the owner of routeiq_api to reverse SCH-306 or send a mapping | MEDIUM | yes | [report](heldout_v4/h4_codes_numeric/report.html) |
| h4_codes_padded | incident | SCH-298 | PROVEN | yes | Accept the new format of scanlink_feed before the pipeline reads it | MEDIUM | yes | [report](heldout_v4/h4_codes_padded/report.html) |
| h4_config_window | incident | CFG-4691 | PROVEN | yes | Set batch_window_minutes back to 60 on ingest_routeiq | LOW | yes | [report](heldout_v4/h4_config_window/report.html) |
| h4_dq_null | incident | data:raw_scans | PROVEN | yes | Get the bad rows in raw_scans sent again, then reload them | MEDIUM | yes | [report](heldout_v4/h4_dq_null/report.html) |
| h4_false_maintenance | false_alarm | - | NOT_APPLICABLE | yes | The signal is a false alarm, so there is nothing to fix. | NONE | yes | [report](heldout_v4/h4_false_maintenance/report.html) |
| h4_infra_oom | incident | INF-4853 | SUPPORTED | yes | Set the setting back to 4Gi on ingest_swiftscan | MEDIUM | yes | [report](heldout_v4/h4_infra_oom/report.html) |
| h4_missing_evidence | incident | - | UNKNOWN | yes | The evidence does not show a cause yet, so make no change until what is missing has been collected. | NONE | yes | [report](heldout_v4/h4_missing_evidence/report.html) |
| h4_numeric_no_replay | incident | SCH-516 | SUPPORTED | yes | Ask the owner of scanlink_api to reverse SCH-516 or send a mapping | HIGH | yes | [report](heldout_v4/h4_numeric_no_replay/report.html) |
| h4_partial | incident | SCH-DAG-818 | PROVEN | yes | Reverse SCH-DAG-818 on ingest_scanlink | LOW | yes | [report](heldout_v4/h4_partial/report.html) |
| h4_sql_filter | incident | 56d47b1 | PROVEN | yes | Revert 56d47b1 in sql/parse.sql | LOW | yes | [report](heldout_v4/h4_sql_filter/report.html) |
| h4_sql_unit | incident | 3067ba6 + EVT-193 | PROVEN | yes | Revert 3067ba6 in sql/kpi.sql and slow down requests to dockhand_api, then fetch the missed data again | MEDIUM | yes | [report](heldout_v4/h4_sql_unit/report.html) |
| h4_ts_epoch | incident | SCH-589 | PROVEN | yes | Accept the new format of swiftscan_feed before the pipeline reads it | MEDIUM | yes | [report](heldout_v4/h4_ts_epoch/report.html) |
| h4_two_epoch_config | incident | SCH-954 + CFG-7538 | PROVEN | yes | Accept the new format of parcelpoint_feed before the pipeline reads it and set batch_window_minutes back to 60 on ingest_parcelpoint | MEDIUM | yes | [report](heldout_v4/h4_two_epoch_config/report.html) |
| h4_two_sql_api | incident | 1167179 + EVT-947 | PROVEN | yes | Revert 1167179 in sql/parse.sql and slow down requests to routeiq_api, then fetch the missed data again | MEDIUM | yes | [report](heldout_v4/h4_two_sql_api/report.html) |

## heldout_v5

| incident | verdict | root cause | level | cause correct | recommendation | risk | recommendation correct | report |
|---|---|---|---|---|---|---|---|---|
| h5_api_throttle_major | incident | EVT-902 | PROVEN | yes | Slow down requests to routeiq_api, then fetch the missed data again | LOW | yes | [report](heldout_v5/h5_api_throttle_major/report.html) |
| h5_auth_iam | incident | EVT-579 | SUSPECTED | no | Confirm that EVT-579 is the cause | HIGH | no | [report](heldout_v5/h5_auth_iam/report.html) |
| h5_auth_key_rotation | incident | SEC-7134 | SUPPORTED | yes | Move trackwell_api to the new credential | HIGH | yes | [report](heldout_v5/h5_auth_key_rotation/report.html) |
| h5_config_grace | incident | CFG-4041 | PROVEN | yes | Set grace_minutes back to 30 on ontime_kpi | LOW | yes | [report](heldout_v5/h5_config_grace/report.html) |
| h5_config_window | incident | CFG-9525 | PROVEN | yes | Set batch_window_minutes back to 60 on ingest_routeiq | LOW | yes | [report](heldout_v5/h5_config_window/report.html) |
| h5_dq_mislabel | incident | data:scans_landing | SUSPECTED | yes | Confirm that data:scans_landing is the cause | HIGH | yes | [report](heldout_v5/h5_dq_mislabel/report.html) |
| h5_dq_null_ts | incident | data:scan_landing | SUSPECTED | yes | Confirm that data:scan_landing is the cause | HIGH | yes | [report](heldout_v5/h5_dq_null_ts/report.html) |
| h5_false_maintenance | false_alarm | - | NOT_APPLICABLE | yes | The signal is a false alarm, so there is nothing to fix. | NONE | yes | [report](heldout_v5/h5_false_maintenance/report.html) |
| h5_false_seasonal | false_alarm | - | NOT_APPLICABLE | yes | The signal is a false alarm, so there is nothing to fix. | NONE | yes | [report](heldout_v5/h5_false_seasonal/report.html) |
| h5_gcp_degraded | incident | GCP-76372 | SUPPORTED | yes | Wait for ingest_routeiq's provider to recover, then load the missed data. | MEDIUM | yes | [report](heldout_v5/h5_gcp_degraded/report.html) |
| h5_infra_oom | incident | INF-7866 | SUPPORTED | yes | Set the setting back to 4Gi on ingest_trackwell | MEDIUM | yes | [report](heldout_v5/h5_infra_oom/report.html) |
| h5_missing_evidence | incident | - | UNKNOWN | yes | The evidence does not show a cause yet, so make no change until what is missing has been collected. | NONE | yes | [report](heldout_v5/h5_missing_evidence/report.html) |
| h5_pair_1 | incident | CFG-9302 | PROVEN | no | Set batch_window_minutes back to 60 on ingest_dockhand and revert a82559e in sql/kpi.sql | MEDIUM | yes | [report](heldout_v5/h5_pair_1/report.html) |
| h5_pair_2 | incident | 88f732a | PROVEN | no | Revert 88f732a in scan_parser/timeparse.py and revert 23c56f7 in sql/kpi.sql | MEDIUM | yes | [report](heldout_v5/h5_pair_2/report.html) |
| h5_pipeline_partial | incident | SCH-DAG-168 | PROVEN | yes | Reverse SCH-DAG-168 on ingest_trackwell | LOW | yes | [report](heldout_v5/h5_pipeline_partial/report.html) |
| h5_pipeline_skip | incident | SCH-DAG-935 | SUPPORTED | yes | Reverse SCH-DAG-935 on ingest_routeiq | MEDIUM | yes | [report](heldout_v5/h5_pipeline_skip/report.html) |
| h5_promise_rule | incident | BR-175 | SUSPECTED | yes | Confirm that BR-175 is the cause | HIGH | yes | [report](heldout_v5/h5_promise_rule/report.html) |
| h5_schema_codes_numeric | incident | SCH-890 | PROVEN | yes | Ask the owner of parcelpoint_api to reverse SCH-890 or send a mapping | MEDIUM | yes | [report](heldout_v5/h5_schema_codes_numeric/report.html) |
| h5_schema_codes_padded | incident | SCH-755 | PROVEN | yes | Accept the new format of swiftscan_feed before the pipeline reads it | MEDIUM | yes | [report](heldout_v5/h5_schema_codes_padded/report.html) |
| h5_schema_enum | incident | SCH-706 | SUPPORTED | yes | Ask the owner of routeiq_api to reverse SCH-706 or send a mapping | HIGH | yes | [report](heldout_v5/h5_schema_enum/report.html) |
| h5_schema_ts_epoch | incident | SCH-909 | SUPPORTED | yes | Ask the owner of trackwell_api to reverse SCH-909 or send a mapping | MEDIUM | yes | [report](heldout_v5/h5_schema_ts_epoch/report.html) |
| h5_schema_ts_format | incident | SCH-308 | SUPPORTED | yes | Ask the owner of swiftscan_api to reverse SCH-308 or send a mapping | HIGH | yes | [report](heldout_v5/h5_schema_ts_format/report.html) |
| h5_sql_extra_filter | incident | d8b7faf | PROVEN | yes | Revert d8b7faf in sql/parse.sql | LOW | yes | [report](heldout_v5/h5_sql_extra_filter/report.html) |
| h5_sql_grace_sign | incident | 66f65c2 | PROVEN | yes | Revert 66f65c2 in sql/kpi.sql | LOW | yes | [report](heldout_v5/h5_sql_grace_sign/report.html) |
| h5_sql_interval_unit | incident | 40bc317 | PROVEN | yes | Revert 40bc317 in sql/kpi.sql | LOW | yes | [report](heldout_v5/h5_sql_interval_unit/report.html) |
| h5_tz_drop | incident | d917904 | PROVEN | yes | Revert d917904 in scan_normaliser/timeparse.py | LOW | yes | [report](heldout_v5/h5_tz_drop/report.html) |
