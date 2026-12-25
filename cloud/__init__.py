"""Local jobs, storage, database, queue, logging, and worker layer.

This package defines abstract interfaces (Storage, Database, JobQueue) with
LOCAL-only implementations so a future cloud backend can plug in later
without changing core/ or pages/.
"""
