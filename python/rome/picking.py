"""Mouse picking: turn a cursor position into the node under it.

A ray is cast from the camera through the pixel the cursor is over, and tested
against each interactive node's bound — the same sphere/AABB ``rome.physics`` uses
for collision, chosen per node by ``collision_shape``. The nearest hit wins.

In first person the cursor is captured for mouse-look, so there is no pointer to
cast through; ``pick_along_view`` instead casts down the camera's forward vector
(the crosshair) within an adjustable reach, so you interact with what you look at.

This is backend-agnostic maths; the App feeds it the camera, the cursor (normal-
ised 0..1 across the window) and the viewport aspect, and dispatches the hover /
click events. See ``rome.events`` for the event list.
"""

from __future__ import annotations

import math

from .physics import _mesh_local_bounds, world_bounds

Vec3 = tuple[float, float, float]


def _sub(a: Vec3, b: Vec3) -> Vec3:
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _cross(a: Vec3, b: Vec3) -> Vec3:
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def _dot(a: Vec3, b: Vec3) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _norm(a: Vec3) -> Vec3:
    n = math.sqrt(_dot(a, a))
    return (a[0] / n, a[1] / n, a[2] / n) if n > 1e-9 else (0.0, 0.0, 0.0)


def ray_from_camera(camera, nx: float, ny: float, aspect: float):
    """A world-space ray (origin, direction) through the cursor. ``nx``/``ny`` are
    0..1 across the window with a top-left origin (the usual cursor convention);
    ``aspect`` is viewport width / height. ``fov`` is the camera's vertical FOV."""
    forward = _norm(_sub(camera.target, camera.position))
    right = _norm(_cross(forward, camera.up))
    up = _cross(right, forward)
    t = math.tan(math.radians(camera.fov) / 2.0)
    # cursor (0..1, top-left) -> normalised device coords (+x right, +y up)
    ndc_x = 2.0 * nx - 1.0
    ndc_y = 1.0 - 2.0 * ny
    direction = (
        forward[0] + ndc_x * aspect * t * right[0] + ndc_y * t * up[0],
        forward[1] + ndc_x * aspect * t * right[1] + ndc_y * t * up[1],
        forward[2] + ndc_x * aspect * t * right[2] + ndc_y * t * up[2],
    )
    return tuple(camera.position), _norm(direction)


def ray_hit(origin: Vec3, direction: Vec3, bound) -> float | None:
    """Distance along ``direction`` to the first intersection with ``bound`` (a
    ``world_bounds`` tuple), or ``None``. ``direction`` is assumed unit length."""
    if bound[0] == "sphere":
        return _ray_sphere(origin, direction, bound[1], bound[2])
    return _ray_aabb(origin, direction, bound[1], bound[2])


def _ray_sphere(o: Vec3, d: Vec3, centre: Vec3, radius: float) -> float | None:
    oc = _sub(o, centre)
    b = _dot(d, oc)
    c = _dot(oc, oc) - radius * radius
    disc = b * b - c
    if disc < 0:
        return None
    sq = math.sqrt(disc)
    t = -b - sq
    if t < 0:
        t = -b + sq  # origin inside the sphere: take the exit point
    return t if t >= 0 else None


def _ray_aabb(o: Vec3, d: Vec3, bmin: Vec3, bmax: Vec3) -> float | None:
    tmin, tmax = -math.inf, math.inf
    for i in range(3):
        if abs(d[i]) < 1e-12:
            if o[i] < bmin[i] or o[i] > bmax[i]:
                return None  # parallel to this slab and outside it
            continue
        inv = 1.0 / d[i]
        t1 = (bmin[i] - o[i]) * inv
        t2 = (bmax[i] - o[i]) * inv
        if t1 > t2:
            t1, t2 = t2, t1
        tmin = max(tmin, t1)
        tmax = min(tmax, t2)
        if tmin > tmax:
            return None
    if tmax < 0:
        return None
    return tmin if tmin >= 0 else tmax  # tmin<0 means the origin is inside


def pickable(node) -> bool:
    """Whether a node takes part in picking: visible and either flagged
    ``interactive`` or carrying a mouse listener of its own."""
    from .events import MOUSE_NODE_EVENTS

    if not node.visible:
        return False
    return node.interactive or node.events.handles(*MOUSE_NODE_EVENTS)


def _nearest(scene, origin: Vec3, direction: Vec3, cache: dict, max_distance: float):
    """The nearest interactive node a ray hits, within ``max_distance``, and its
    distance — or ``(None, None)``. Shared by cursor and view-vector picking."""
    best_node, best_t = None, math.inf
    for node in scene.nodes:
        if not pickable(node):
            continue
        bound = world_bounds(node, _mesh_local_bounds(node.mesh, cache))
        t = ray_hit(origin, direction, bound)
        if t is not None and t <= max_distance and t < best_t:
            best_node, best_t = node, t
    return (best_node, best_t) if best_node is not None else (None, None)


def pick(scene, camera, nx: float, ny: float, aspect: float, cache: dict | None = None,
         max_distance: float = math.inf):
    """The nearest interactive node under the cursor and its distance, or
    ``(None, None)``. ``cache`` holds per-mesh local bounds across frames (the App
    reuses one); pass your own to avoid recomputing bounds every call.
    ``max_distance`` caps how far along the ray a hit counts."""
    if cache is None:
        cache = {}
    origin, direction = ray_from_camera(camera, nx, ny, aspect)
    return _nearest(scene, origin, direction, cache, max_distance)


def pick_along_view(scene, camera, max_distance: float = math.inf, cache: dict | None = None):
    """The nearest interactive node along the camera's **view vector** — a ray from
    the eye straight down ``camera.forward()`` (the screen centre / crosshair), or
    ``(None, None)``. For first-person interaction, where the cursor is captured for
    mouse-look and there is no pointer to cast through: you interact with whatever
    you are looking at. ``max_distance`` is the reach — only something within it
    fires. Needs no viewport aspect (the centre ray is exactly the view vector)."""
    if cache is None:
        cache = {}
    origin = tuple(camera.position)
    direction = _norm(_sub(camera.target, camera.position))
    return _nearest(scene, origin, direction, cache, max_distance)
