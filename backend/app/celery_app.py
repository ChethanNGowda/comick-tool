"""Compatibility marker: CatalogDesk no longer runs Celery or Redis."""

raise RuntimeError("Celery/Redis runtime was replaced by the local SQLite job queue and worker.")
