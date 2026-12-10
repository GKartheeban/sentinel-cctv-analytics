"""Dynamic batcher: collect frames across cameras until max_batch or deadline.

Round-robin across cameras so one busy camera cannot starve the rest; cameras
with an armed intrusion rule get priority under overload. TODO(day 2).
"""
