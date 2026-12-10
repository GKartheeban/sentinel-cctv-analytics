"""Retention sweeper: every 10 min, delete media older than N days; if disk is
above 85% full, delete oldest clips first until below 75%. Event rows are kept.
TODO(day 3).
"""
