"""Memory guard: reads container memory use every 2 s and reports pressure.

Prefers the cgroup v2 limit (/sys/fs/cgroup/memory.max) over host RAM, because
the container limit is what triggers the OOM killer. TODO(day 3).
"""
