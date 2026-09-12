"""Ingestion, calibration, validation and feature construction.

Every function takes explicit paths, so the same code runs from a checkout, a Kaggle
kernel or an Airflow task. `config.Settings` resolves paths at the CLI boundary.
"""
