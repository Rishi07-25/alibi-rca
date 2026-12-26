from airflow import DAG
from airflow.operators.python import PythonOperator

with DAG("partner_manifest", schedule="5 0 * * *") as dag:
    pull = PythonOperator(task_id="pull_manifest", python_callable=None)
    load = PythonOperator(task_id="load_manifest", python_callable=None)
    pull >> load
