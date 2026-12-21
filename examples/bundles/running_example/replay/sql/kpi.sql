CREATE OR REPLACE TABLE ontime_kpi AS
SELECT pr.hub,
       AVG(CASE WHEN d.delivered_utc IS NOT NULL
                 AND d.delivered_utc <= CAST(pr.promised_by_utc AS TIMESTAMP)
                     + to_minutes((SELECT CAST(value AS BIGINT) FROM alibi_config WHERE key = 'grace_minutes'))
                THEN 1.0 ELSE 0.0 END) AS on_time_share
FROM promises pr LEFT JOIN fact_deliveries d USING (parcel_id)
GROUP BY pr.hub;
