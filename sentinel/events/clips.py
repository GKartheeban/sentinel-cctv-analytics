"""Clip recorder: 5 s pre-event JPEG ring + 5 s post-event, encoded with FFmpeg.

Bounded pool of 2 encoders; when full, the oldest request is dropped and the
event is marked clip_skipped. TODO(day 2).
"""
