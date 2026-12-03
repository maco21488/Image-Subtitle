"""Bezier pen path used by the mask Pen tool."""

import math


def mirrored_handle(node):
    """Incoming handle: the outgoing one reflected through the anchor (smooth node)."""
    ax, ay, ox, oy = node
    return 2 * ax - ox, 2 * ay - oy


def flatten(nodes, closed=True, max_step=3.0):
    """Polyline through (ax, ay, out_x, out_y) nodes; a node whose handle sits on its anchor is a corner."""
    if len(nodes) < 2:
        return [[float(n[0]), float(n[1])] for n in nodes]
    points = []
    count = len(nodes)
    segments = count if closed else count - 1
    for index in range(segments):
        start, end = nodes[index], nodes[(index + 1) % count]
        p0 = (start[0], start[1])
        p1 = (start[2], start[3])
        p2 = mirrored_handle(end)
        p3 = (end[0], end[1])
        hull = sum(math.dist(a, b) for a, b in ((p0, p1), (p1, p2), (p2, p3)))
        steps = max(2, int(math.ceil(hull / max_step)))
        for step in range(steps):
            t = step / steps
            u = 1 - t
            points.append([
                u ** 3 * p0[0] + 3 * u * u * t * p1[0] + 3 * u * t * t * p2[0] + t ** 3 * p3[0],
                u ** 3 * p0[1] + 3 * u * u * t * p1[1] + 3 * u * t * t * p2[1] + t ** 3 * p3[1],
            ])
    if not closed:
        points.append([float(nodes[-1][0]), float(nodes[-1][1])])
    return points
