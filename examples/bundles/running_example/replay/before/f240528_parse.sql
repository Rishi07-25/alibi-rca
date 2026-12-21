CREATE OR REPLACE TABLE fact_deliveries AS
SELECT parcel_id, hub,
       CASE WHEN fmt = 'v1' THEN TRY_CAST(scan_ts_local AS TIMESTAMP) - INTERVAL 330 MINUTE
            ELSE TRY_CAST(scan_ts_local AS TIMESTAMP) END AS delivered_utc
FROM landing_scan_events
WHERE event = 'DELIVERED';
