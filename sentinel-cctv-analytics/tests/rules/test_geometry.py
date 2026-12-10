from sentinel.rules.geometry import point_in_polygon, segments_intersect, side_of_line

SQUARE = [(0, 0), (10, 0), (10, 10), (0, 10)]


def test_point_in_polygon_inside_and_outside():
    assert point_in_polygon((5, 5), SQUARE)
    assert not point_in_polygon((15, 5), SQUARE)
    assert not point_in_polygon((-1, -1), SQUARE)


def test_point_in_concave_polygon():
    # U-shape: the notch (5, 8) is outside
    u_shape = [(0, 0), (10, 0), (10, 10), (7, 10), (7, 4), (3, 4), (3, 10), (0, 10)]
    assert point_in_polygon((1, 8), u_shape)
    assert not point_in_polygon((5, 8), u_shape)


def test_side_of_line_and_dead_band():
    a, b = (0, 0), (10, 0)
    assert side_of_line(a, b, (5, 5)) == 1
    assert side_of_line(a, b, (5, -5)) == -1
    assert side_of_line(a, b, (5, 2), band_px=3) == 0  # within the dead band
    assert side_of_line(a, b, (5, 4), band_px=3) == 1


def test_segments_intersect_rejects_walking_around_line_end():
    a, b = (0, 0), (10, 0)
    assert segments_intersect((5, -5), (5, 5), a, b)  # straight across
    assert not segments_intersect((15, -5), (15, 5), a, b)  # past the end of the segment
    assert segments_intersect((10, -5), (10, 5), a, b)  # touching the endpoint counts
