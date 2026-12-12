"""Bounded live-plot history, independent of recording."""

import numpy as np


WINDOW_SECONDS = (5, 10, 30, 60)
# One 17-byte UART packet takes 170 bits. Allow an extra row for each gap marker.
HISTORY_CAPACITY = 2 * (1_000_000 // 170 + 1) * max(WINDOW_SECONDS)


class PlotHistory:
    def __init__(self, capacity=HISTORY_CAPACITY):
        self.data = np.empty((capacity, 4), dtype=np.float64)
        self.clear()

    def clear(self):
        self.end = 0
        self.size = 0

    def append(self, rows):
        capacity = len(self.data)
        rows = np.asarray(rows, dtype=np.float64)[-capacity:]
        count = len(rows)
        first = min(capacity - self.end, count)
        self.data[self.end:self.end + first] = rows[:first]
        self.data[:count - first] = rows[first:]
        self.end = (self.end + count) % capacity
        self.size = min(capacity, self.size + count)

    @property
    def latest(self):
        return float(self.data[self.end - 1, 0]) if self.size else 0.0

    def window(self, start):
        # A window can span the circular buffer boundary. Each piece is sorted.
        first = (self.end - self.size) % len(self.data)
        if first < self.end or not self.size:
            pieces = (self.data[first:self.end],)
        else:
            pieces = (self.data[first:], self.data[:self.end])
        return np.concatenate([piece[np.searchsorted(piece[:, 0], start):] for piece in pieces])


def auto_limit(peaks):
    peak = max(max(peaks) * 1.1, 0.5)
    decade = 10 ** int(np.floor(np.log10(peak)))
    return next(step * decade for step in (1, 2, 5, 10) if step * decade >= peak)
