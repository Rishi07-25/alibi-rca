# Results: heldout_v2 set, with model gemini-3.6-flash, 8 attempted incident run(s)

Simulated incidents. This set had already been run in reduced (no-LLM) mode before these model runs. Incidents were run in a fixed order chosen by a recorded seed before any model result was seen.

| measure | alibi_llm |
|---|---|
| correct overall | 7/8 |
| root cause correct (real incidents) | 5/6 |
| root cause at least partly right | 5/6 |
| confidence level as expected | 4/6 |
| false alarms dismissed | 2/2 |
| missing evidence -> UNKNOWN | n/a |
| high confidence and wrong (lower is better) | 0/8 |
| cited evidence IDs that resolve | 110/110 |
| stable over repeats | n/a |
| incidents where a model step fell back to code (LLM versions) | 2/8 |
| median seconds | 114.312 |
| median tokens | 11058 |

## Per incident

| incident | version | verdict | level (expected) | named | correct |
|---|---|---|---|---|---|
| h2_false_seasonal | alibi_llm | false_alarm | NOT_APPLICABLE (None) | - | yes |
| h2_gcp_pii | alibi_llm | incident | SUPPORTED (SUPPORTED) | GCP-40132 | yes |
| h2_dq_mislabel | alibi_llm | incident | SUSPECTED (PROVEN) | CFG-6053 | no |
| h2_config_grace | alibi_llm | incident | PROVEN (PROVEN) | CFG-5067, EVT-265 | yes |
| h2_false_maintenance | alibi_llm | false_alarm | NOT_APPLICABLE (None) | - | yes |
| h2_infra_oom | alibi_llm | incident | SUPPORTED (SUPPORTED) | INF-4057 | yes |
| h2_api_major_no_replay | alibi_llm | incident | SUPPORTED (SUSPECTED) | EVT-272 | yes |
| h2_promise_rule | alibi_llm | incident | PROVEN (PROVEN) | BR-983 | yes |

alibi_llm: not run yet: h2_schema_ts_no_replay, h2_sql_unit, h2_auth_key, h2_tz_injection, h2_two_faults, h2_missing_evidence, h2_schema_ts; requests 33; tokens 54040+16701; estimated $0.1032
