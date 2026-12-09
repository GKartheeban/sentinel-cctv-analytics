"""Fixed-size shared-memory ring of frames between processes.

Allocated once; slots are overwritten in a circle (latest frame wins), so RAM
never grows. Only a tiny descriptor (camera, slot, seq, ts) crosses a queue.
"""

from __future__ import annotations

from multiprocessing import shared_memory

import numpy as np


class FrameRing:
    def __init__(self, name: str, slots: int, shape: tuple[int, int, int], create: bool):
        self.slots, self.shape = slots, shape
        nbytes = slots * int(np.prod(shape))
        self.shm = shared_memory.SharedMemory(name=name, create=create, size=nbytes)
        self.frames = np.ndarray((slots, *shape), dtype=np.uint8, buffer=self.shm.buf)
        self.seq = np.zeros(slots, dtype=np.int64)  # TODO: move into shm too
        self.next_slot = 0

    def write(self, image: np.ndarray, seq: int) -> int:
        """Copy one frame into the next slot. Returns the slot index."""
        slot = self.next_slot
        self.frames[slot][...] = image
        self.seq[slot] = seq
        self.next_slot = (slot + 1) % self.slots
        return slot

    def close(self, unlink: bool = False) -> None:
        self.shm.close()
        if unlink:
            self.shm.unlink()
