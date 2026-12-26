CREATE OR REPLACE TABLE mart.orders_hourly AS
SELECT TIMESTAMP_TRUNC(created_at, HOUR) AS hour, COUNT(*) AS orders
FROM raw.orders
WHERE DATE(created_at) = CURRENT_DATE()
GROUP BY 1
