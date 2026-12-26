"""A small parcel platform that really runs, for the live demo. The agent never imports it.

It keeps its pipeline in a Git repository, works through one hour of parcels at a time, writes logs and metrics, and
raises an alert when the on-time rate drops. Faults come from ``live/faults.py``, a separate program that Alibi is not
told about. Alibi reaches the platform only through a read-only evidence endpoint.
"""
