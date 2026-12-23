CREATE OR REPLACE TABLE raw_scans AS
SELECT parcel_id, hub, event, fmt, scan_ts_local
FROM routeiq_feed
WHERE ingest_lag_min <= (SELECT CAST(value AS INTEGER) FROM alibi_config WHERE key = 'batch_window_minutes');
