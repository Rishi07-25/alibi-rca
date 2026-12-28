import csv
import io

from dagster import (
    AssetExecutionContext,
    AssetSelection,
    DynamicPartitionsDefinition,
    RunRequest,
    SensorEvaluationContext,
    asset,
    define_asset_job,
    sensor,
)

from ridgeline.resources import S3, Warehouse

PREFIX = "sis/enrolment/"
enrol_files = DynamicPartitionsDefinition(name="enrol_files")


@asset(partitions_def=enrol_files, group_name="registrar")
def enrolment_event(context: AssetExecutionContext, s3: S3, wh: Warehouse) -> None:
    """One row per add or drop, as sent by the student information system."""
    key = context.partition_key
    body = s3.read_text(bucket="ridgeline-landing", key=key)
    rows = list(csv.DictReader(io.StringIO(body)))
    wh.append("registrar.enrolment_event", rows, extra={"source_key": key})
    context.add_output_metadata({"rows": len(rows), "source_key": key})


@asset(deps=[enrolment_event], group_name="registrar")
def seat_count_daily(wh: Warehouse) -> None:
    wh.execute("""
        create or replace table registrar.seat_count_daily as
        select term, crn, college,
               sum(case action when 'ADD' then 1 when 'DROP' then -1 end) as seats
        from registrar.enrolment_event
        where term = current_term()
        group by term, crn, college
    """)


@asset(deps=[seat_count_daily], group_name="reporting")
def section_capacity_report(wh: Warehouse) -> None:
    wh.execute_file("sql/section_capacity_report.sql")


enrolment_job = define_asset_job(
    "enrolment_job",
    selection=AssetSelection.assets(enrolment_event).downstream(),
    partitions_def=enrol_files,
)


@sensor(job=enrolment_job, minimum_interval_seconds=300)
def new_enrolment_file(context: SensorEvaluationContext, s3: S3):
    seen = set(context.instance.get_dynamic_partitions("enrol_files"))
    for key in s3.list_keys(bucket="ridgeline-landing", prefix=PREFIX, suffix=".csv"):
        if key not in seen:
            context.instance.add_dynamic_partitions("enrol_files", [key])
            yield RunRequest(partition_key=key)
