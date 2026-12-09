"""Pure geometry helpers used by the rules. No numpy, no OpenCV: easy to test."""

from __future__ import annotations

Point = tuple[float, float]


def point_in_polygon(p: Point, polygon: list[Point]) -> bool:
    """Ray casting. Points exactly on an edge may go either way; rules add hysteresis."""
    x, y = p
    inside = False
    n = len(polygon)
    for i in range(n):
        x1, y1 = polygon[i]
        x2, y2 = polygon[(i + 1) % n]
        if (y1 > y) != (y2 > y):
            x_cross = x1 + (y - y1) * (x2 - x1) / (y2 - y1)
            if x < x_cross:
                inside = not inside
    return inside


def cross(a: Point, b: Point, p: Point) -> float:
    """Z of (B - A) x (P - A). Positive = P is left of A->B (in maths axes).

    Note: image y grows downwards, so "left" on screen is mirrored. The config's
    `in_side` uses this same convention, so it stays consistent.
    """
    return (b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0])


def side_of_line(a: Point, b: Point, p: Point, band_px: float = 0.0) -> int:
    """+1 left, -1 right, 0 inside the dead band around the line."""
    seg_len = ((b[0] - a[0]) ** 2 + (b[1] - a[1]) ** 2) ** 0.5
    if seg_len == 0:
        return 0
    dist = cross(a, b, p) / seg_len  # signed perpendicular distance in px
    if abs(dist) <= band_px:
        return 0
    return 1 if dist > 0 else -1


def segments_intersect(p1: Point, p2: Point, q1: Point, q2: Point) -> bool:
    """True if segment p1-p2 crosses segment q1-q2 (touching counts)."""
    d1 = cross(q1, q2, p1)
    d2 = cross(q1, q2, p2)
    d3 = cross(p1, p2, q1)
    d4 = cross(p1, p2, q2)
    if ((d1 > 0) != (d2 > 0)) and ((d3 > 0) != (d4 > 0)) and d1 != 0 and d2 != 0:
        return True

    def on_seg(a: Point, b: Point, c: Point) -> bool:
        return min(a[0], b[0]) <= c[0] <= max(a[0], b[0]) and min(a[1], b[1]) <= c[1] <= max(a[1], b[1])

    return (
        (d1 == 0 and on_seg(q1, q2, p1))
        or (d2 == 0 and on_seg(q1, q2, p2))
        or (d3 == 0 and on_seg(p1, p2, q1))
        or (d4 == 0 and on_seg(p1, p2, q2))
    )
