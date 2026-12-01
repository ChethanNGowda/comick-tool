"""Deprecated module path retained for downstream imports.

This module no longer connects to MongoDB. Use ``SQLiteDatabase`` directly.
"""
from app.database.sqlite import SQLiteDatabase

__all__ = ["SQLiteDatabase"]
