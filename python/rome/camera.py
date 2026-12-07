"""The camera: where we view the scene from, and how that viewpoint moves.

A ``Camera`` always exposes the four fields every backend reads — ``position``,
``target``, ``up`` and ``fov`` — so any backend renders from it unchanged. On top
of those it has a *mode* that decides how they change over time:

    manual        you set position/target yourself (the default; back-compatible)
    fixed         a frozen viewpoint
    controllable  free-look you drive with mouse + WASD (optionally collides)
    follow        trails a moving object, third-person
    orbit         circles a point or object
    glide         moves along a waypoint path (orbit is the circular special case)
    plane         frames an orientable rectangle, panning across it with the cursor

Each frame ``App`` calls ``camera.update(app)`` just before drawing, which recom-
putes ``position``/``target`` for the current mode from ``app.dt`` and ``app.input``.

Switch mode at runtime with ``to_fixed()`` / ``to_controllable()`` / ``to_follow()``
/ ``to_orbit()`` / ``to_glide()`` / ``to_plane()`` (or ``set_mode``). **A switch never snaps**: the
new mode is seeded from the current view, and eased in over ``blend`` seconds, so
e.g. ``fixed → glide`` glides over from wherever you were looking.

    cam = rome.Camera.controllable(position=(0, 1.6, -6), fov=60)
    cam = rome.Camera.follow(player, offset=(0, 3, -6), stiffness=8)
    cam = rome.Camera.orbit(center=(0, 1, 0), dist=6, speed=0.3)
    cam = rome.Camera.glide([(0, 2, -8), (6, 2, 0), (0, 2, 8), (-6, 2, 0)],
                            duration=12, loop=True, look=(0, 1, 0))
    cam.to_orbit(center=player, dist=6, blend=0.8)   # cinematic hand-off
"""

from __future__ import annotations

import math
import random

Vec3 = tuple[float, float, float]

DEFAULT_BLEND = 0.3  # seconds; the default ease when switching modes
_PITCH_LIMIT = math.pi / 2 - 0.01  # just shy of straight up/down (avoids gimbal flip)


# --- small vector helpers (kept local so the module has no dependencies) -------

def _add(a: Vec3, b: Vec3) -> Vec3:
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def _sub(a: Vec3, b: Vec3) -> Vec3:
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _mul(a: Vec3, s: float) -> Vec3:
    return (a[0] * s, a[1] * s, a[2] * s)


def _lerp(a: Vec3, b: Vec3, t: float) -> Vec3:
    return (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, a[2] + (b[2] - a[2]) * t)


def _len(a: Vec3) -> float:
    return math.sqrt(a[0] * a[0] + a[1] * a[1] + a[2] * a[2])


def _norm(a: Vec3) -> Vec3:
    n = _len(a)
    return (a[0] / n, a[1] / n, a[2] / n) if n > 1e-9 else (0.0, 0.0, 0.0)


def _cross(a: Vec3, b: Vec3) -> Vec3:
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def _smoothstep(t: float) -> float:
    t = 0.0 if t < 0 else 1.0 if t > 1 else t
    return t * t * (3.0 - 2.0 * t)


def _ease_factor(stiffness: float, dt: float) -> float:
    """A frame-rate-independent lerp factor for exponential smoothing: approaches
    the target at rate `stiffness` (1/seconds) regardless of frame time."""
    if stiffness <= 0:
        return 1.0
    return 1.0 - math.exp(-stiffness * dt)


def _resolve_point(src, default: Vec3 = (0.0, 0.0, 0.0)) -> Vec3:
    """A world point from a tuple, anything with a ``.position`` (a Node), or a
    zero-arg callable returning one. ``None`` -> ``default``. Resolved every frame,
    so a camera can follow or orbit a thing that is still moving."""
    if src is None:
        return default
    if callable(src):
        return tuple(src())  # type: ignore[return-value]
    pos = getattr(src, "position", None)
    if pos is not None:
        return tuple(pos)  # type: ignore[return-value]
    return tuple(src)  # type: ignore[return-value]


def _dir_to_yaw_pitch(direction: Vec3) -> tuple[float, float]:
    """Yaw/pitch (radians) for a look direction, in the convention the forward
    vector uses: fwd = (-sin(yaw)cos(pitch), sin(pitch), cos(yaw)cos(pitch))."""
    d = _norm(direction)
    pitch = math.asin(max(-1.0, min(1.0, d[1])))
    yaw = math.atan2(-d[0], d[2])
    return yaw, pitch


def _forward(yaw: float, pitch: float) -> Vec3:
    cp = math.cos(pitch)
    return (-math.sin(yaw) * cp, math.sin(pitch), math.cos(yaw) * cp)


def _ground_basis(yaw: float) -> tuple[Vec3, Vec3]:
    """Forward and right on the ground plane for a yaw — screen-forward and
    screen-right with no vertical component (for walking)."""
    fwd = (-math.sin(yaw), 0.0, math.cos(yaw))
    right = (-math.cos(yaw), 0.0, -math.sin(yaw))
    return fwd, right


class Camera:
    """A viewpoint. Construct a plain one and set ``position``/``target`` yourself
    (``manual`` mode), or use a mode constructor (``controllable``/``follow``/…)."""

    def __init__(
        self,
        position: Vec3 = (0.0, 0.0, -5.0),
        target: Vec3 = (0.0, 0.0, 0.0),
        up: Vec3 = (0.0, 1.0, 0.0),
        fov: float = 50.0,  # vertical, degrees
    ) -> None:
        self.position: Vec3 = tuple(position)  # type: ignore[assignment]
        self.target: Vec3 = tuple(target)  # type: ignore[assignment]
        self.up: Vec3 = tuple(up)  # type: ignore[assignment]
        self.fov = fov
        self.mode = "manual"
        self._p: dict = {}  # per-mode parameters and state

        # Transition blend from the view held at the last mode switch.
        self._blend_dur = 0.0
        self._blend_t = 1.0
        self._blend_from_pos: Vec3 = self.position
        self._blend_from_target: Vec3 = self.target

        # Additive screen shake, layered on whatever the mode produces.
        self._shake_amp = 0.0
        self._shake_dur = 0.0
        self._shake_t = 0.0

    def __repr__(self) -> str:
        return (f"Camera(mode={self.mode!r}, position={self.position}, "
                f"target={self.target}, fov={self.fov})")

    # --- mode constructors ----------------------------------------------------

    @classmethod
    def fixed(cls, position: Vec3, target: Vec3 | None = None, *, look: Vec3 | None = None,
              up: Vec3 = (0.0, 1.0, 0.0), fov: float = 50.0) -> "Camera":
        """A frozen viewpoint. Give ``target`` (a point to look at) or ``look`` (a
        direction); with neither it looks toward the world origin."""
        cam = cls(position=position, up=up, fov=fov)
        cam.to_fixed(position=position, target=target, look=look, blend=0.0)
        cam.update(dt=0.0)
        return cam

    @classmethod
    def controllable(cls, position: Vec3 | None = None, *, yaw: float = 0.0,
                     pitch: float = 0.0, fov: float = 60.0, move_speed: float = 4.0,
                     look_speed: float = 0.0025, turn_speed: float = 1.5, fly: bool = False,
                     body=None, up: Vec3 = (0.0, 1.0, 0.0)) -> "Camera":
        """First-person free-look you drive — **the camera is the player**. Mouse
        looks (GPU); Q/E turn and R/F tilt as a key fallback (terminal). WASD moves;
        with ``fly`` Space/Z go up/down and you move where you look. Pass ``body`` (a
        ``rome.CharacterController``) to move through it so you collide and slide;
        the camera then sits on the body. With no ``position`` it starts at the
        body's position (or a default when there is no body), so the body is never
        moved by accident."""
        start = position
        if start is None:
            start = tuple(body.position) if body is not None else (0.0, 1.6, -6.0)
        cam = cls(position=start, up=up, fov=fov)
        cam.to_controllable(position=position, yaw=yaw, pitch=pitch, move_speed=move_speed,
                            look_speed=look_speed, turn_speed=turn_speed, fly=fly,
                            body=body, blend=0.0)
        cam.update(dt=0.0)
        return cam

    @classmethod
    def follow(cls, target, *, offset: Vec3 = (0.0, 3.0, -6.0), look_offset: Vec3 = (0.0, 1.0, 0.0),
               stiffness: float = 8.0, fov: float = 55.0, up: Vec3 = (0.0, 1.0, 0.0)) -> "Camera":
        """Trail a node (anything with ``.position``, a tuple, or a callable) from
        ``offset`` in world space, easing at ``stiffness`` (1/s; higher = tighter),
        looking at the target plus ``look_offset``."""
        cam = cls(up=up, fov=fov)
        cam.to_follow(target, offset=offset, look_offset=look_offset, stiffness=stiffness,
                      blend=0.0)
        cam._p["pos"] = _add(_resolve_point(target), tuple(offset))  # start already in place
        cam.update(dt=0.0)
        return cam

    @classmethod
    def orbit(cls, yaw: float = 0.0, pitch: float = 0.0, dist: float = 6.0,
              target: Vec3 = (0.0, 0.0, 0.0), fov: float = 50.0, *, center=None,
              speed: float = 0.0, input_control: bool = False,
              up: Vec3 = (0.0, 1.0, 0.0)) -> "Camera":
        """Circle ``center`` (or ``target``) at ``dist``, ``yaw``/``pitch`` radians
        around it. ``speed`` auto-spins (rad/s); ``input_control`` lets the mouse /
        Q-E / R-F drag the orbit. With neither it is a static angled view — the same
        thing the old ``Camera.orbit(yaw, pitch, dist)`` returned."""
        cam = cls(fov=fov, up=up)
        cam.to_orbit(center=center if center is not None else target, dist=dist, yaw=yaw,
                     pitch=pitch, speed=speed, input_control=input_control, blend=0.0)
        cam.update(dt=0.0)
        return cam

    @classmethod
    def glide(cls, path: list[Vec3], *, duration: float = 10.0, loop: bool = True,
              look="tangent", smooth: bool = True, fov: float = 50.0,
              up: Vec3 = (0.0, 1.0, 0.0)) -> "Camera":
        """Move along ``path`` (>= 2 waypoints) over ``duration`` seconds. ``look``
        is ``"tangent"`` (face the way you travel) or a point / node / callable to
        keep in view. ``smooth`` rounds corners (Catmull-Rom) vs straight segments.
        ``loop`` wraps the path into a closed circuit. An orbit is a glide on a ring."""
        cam = cls(fov=fov, up=up)
        cam.to_glide(path, duration=duration, loop=loop, look=look, smooth=smooth, blend=0.0)
        cam._p["u"] = 0.0  # a fresh glide starts at the path's beginning
        cam.update(dt=0.0)
        return cam

    @classmethod
    def plane(cls, center=(0.0, 0.0, 0.0), *, size: tuple[float, float] = (10.0, 6.0),
              normal: Vec3 = (0.0, 0.0, -1.0), up: Vec3 = (0.0, 1.0, 0.0), zoom: float = 2.0,
              stiffness: float = 0.0, fov: float = 50.0) -> "Camera":
        """Look head-on at an orientable rectangle (``size`` = width × height in world
        units, at ``center``, facing ``normal`` with in-plane ``up``) and pan across
        it following the cursor. ``zoom`` sets how much is on screen — the visible
        rectangle is ``size / zoom``, so ``zoom=1`` shows the whole plane (no room to
        pan) and larger zooms show less and pan more. The cursor's position in the
        viewport maps to where the visible rectangle sits in the plane, **clamped to
        the plane's edges** — centre the cursor to centre the view, push it to a corner
        to pan there. ``stiffness`` eases the pan (0 = snap straight to the cursor).
        For a 1:1 map give the plane your viewport's aspect (``width / height``);
        otherwise the vertical extent is framed and the horizontal follows aspect.
        Think a map, a board, a photo you scan with the mouse."""
        cam = cls(up=up, fov=fov)
        cam.to_plane(center=center, size=size, normal=normal, up=up, zoom=zoom,
                     stiffness=stiffness, blend=0.0)
        cam.update(dt=0.0)
        return cam

    # --- mode switches (no jump: seed from the current view, then blend) -------

    def set_mode(self, mode: str, *, blend: float | None = None, **params) -> "Camera":
        """Switch mode by name, forwarding ``params`` to the matching ``to_*``."""
        fn = getattr(self, f"to_{mode}", None)
        if fn is None:
            raise ValueError(f"unknown camera mode {mode!r}")
        return fn(blend=blend, **params)

    def _begin(self, mode: str, blend: float | None) -> None:
        """Common to every switch: freeze the current view as the blend origin."""
        self._blend_from_pos = self.position
        self._blend_from_target = self.target
        self._blend_dur = DEFAULT_BLEND if blend is None else max(0.0, blend)
        self._blend_t = 0.0 if self._blend_dur > 0 else 1.0
        self.mode = mode
        self._p = {}

    def to_manual(self, *, blend: float | None = None) -> "Camera":
        """Hand control back to you: ``position``/``target`` stay as you set them."""
        self._begin("manual", 0.0 if blend is None else blend)
        return self

    def to_fixed(self, *, position: Vec3 | None = None, target: Vec3 | None = None,
                 look: Vec3 | None = None, blend: float | None = None) -> "Camera":
        """Freeze. With no arguments it holds exactly the current view."""
        self._begin("fixed", blend)
        pos = tuple(position) if position is not None else self.position
        if target is not None:
            tgt = tuple(target)
        elif look is not None:
            tgt = _add(pos, _norm(look))
        elif position is not None:
            tgt = self.target  # moved the eye but kept looking where we were
        else:
            tgt = self.target
        self._p = {"pos": pos, "target": tgt}
        return self

    def to_controllable(self, *, position: Vec3 | None = None, yaw: float | None = None,
                        pitch: float | None = None, move_speed: float = 4.0,
                        look_speed: float = 0.0025, turn_speed: float = 1.5,
                        fly: bool = False, body=None, blend: float | None = None) -> "Camera":
        """Take the controls (first-person). yaw/pitch default to the current look
        direction, so you keep aiming where the camera already was. With a ``body``
        and no explicit ``position`` the camera sits on the body (it is never moved);
        an explicit ``position`` places both the camera and the body there."""
        self._begin("controllable", blend)
        if yaw is None or pitch is None:
            syaw, spitch = _dir_to_yaw_pitch(_sub(self.target, self.position))
            yaw = syaw if yaw is None else yaw
            pitch = spitch if pitch is None else pitch
        if position is not None:
            pos = tuple(position)
            if body is not None:
                body.position = pos  # explicit placement moves the body too
        elif body is not None:
            pos = tuple(body.position)  # sit on the body; don't teleport it
        else:
            pos = self.position
        self._p = {"pos": pos, "yaw": yaw, "pitch": pitch, "move_speed": move_speed,
                   "look_speed": look_speed, "turn_speed": turn_speed, "fly": fly, "body": body}
        return self

    def to_follow(self, target, *, offset: Vec3 = (0.0, 3.0, -6.0),
                  look_offset: Vec3 = (0.0, 1.0, 0.0), stiffness: float = 8.0,
                  blend: float | None = None) -> "Camera":
        """Trail ``target``. The camera starts from where it is now and eases to the
        offset, so there is no snap even with ``blend=0``."""
        self._begin("follow", blend)
        self._p = {"target": target, "offset": tuple(offset), "look_offset": tuple(look_offset),
                   "stiffness": stiffness, "pos": self.position}
        return self

    def to_orbit(self, *, center=None, dist: float | None = None, yaw: float | None = None,
                 pitch: float | None = None, speed: float = 0.0, input_control: bool = False,
                 blend: float | None = None) -> "Camera":
        """Circle ``center``. dist/yaw/pitch default to the current position relative
        to the center, so switching in keeps the exact current framing."""
        self._begin("orbit", blend)
        c = _resolve_point(center)
        rel = _sub(self.position, c)
        r = _len(rel)
        if dist is None:
            dist = r if r > 1e-6 else 6.0
        if yaw is None:
            yaw = math.atan2(rel[0], -rel[2]) if r > 1e-6 else 0.0
        if pitch is None:
            pitch = math.asin(max(-1.0, min(1.0, rel[1] / r))) if r > 1e-6 else 0.0
        self._p = {"center": center, "dist": dist, "yaw": yaw, "pitch": pitch,
                   "speed": speed, "input_control": input_control}
        return self

    def to_glide(self, path: list[Vec3], *, duration: float = 10.0, loop: bool = True,
                 look="tangent", smooth: bool = True, blend: float | None = None) -> "Camera":
        """Follow ``path``. The start parameter is seeded to the point on the path
        nearest the current position, and ``blend`` eases over any remaining gap."""
        if len(path) < 2:
            raise ValueError("a glide path needs at least two waypoints")
        self._begin("glide", blend)
        pts = [tuple(p) for p in path]
        u = self._nearest_u(pts, loop, smooth, self.position)
        self._p = {"path": pts, "duration": max(1e-3, duration), "loop": loop,
                   "look": look, "smooth": smooth, "u": u}
        return self

    def to_plane(self, *, center=(0.0, 0.0, 0.0), size: tuple[float, float] = (10.0, 6.0),
                 normal: Vec3 = (0.0, 0.0, -1.0), up: Vec3 = (0.0, 1.0, 0.0), zoom: float = 2.0,
                 stiffness: float = 0.0, blend: float | None = None) -> "Camera":
        """Frame an orientable rectangle and pan it with the cursor. The pan starts
        centred and eases to the cursor; ``blend`` smooths the hand-off from the mode
        you were in. See ``Camera.plane`` for the parameters."""
        self._begin("plane", blend)
        self._p = {"center": center, "size": (float(size[0]), float(size[1])),
                   "normal": tuple(normal), "up": tuple(up), "zoom": max(1e-3, zoom),
                   "stiffness": stiffness, "ox": 0.0, "oy": 0.0, "last": (0.5, 0.5)}
        return self

    # --- screen shake (additive, any mode) ------------------------------------

    def shake(self, amplitude: float = 0.3, duration: float = 0.4) -> "Camera":
        """Add a decaying positional jitter on top of the current mode — a hit, an
        explosion, a landing. Calling again restarts/replaces it."""
        self._shake_amp = amplitude
        self._shake_dur = max(1e-3, duration)
        self._shake_t = 0.0
        return self

    # --- queries & view control -----------------------------------------------

    def forward(self) -> Vec3:
        """The unit view direction (camera → target)."""
        return _norm(_sub(self.target, self.position))

    def ground_basis(self) -> tuple[Vec3, Vec3]:
        """``(forward, right)`` unit vectors flattened onto the ground plane, for
        camera-relative movement: `forward` is where the camera looks with the up/
        down tilt removed, `right` is screen-right. Move a character with these and
        W/S/A/D stay relative to the view in *any* mode — follow, orbit, first-person
        — so forward is always "into the screen". Looking straight down falls back to
        world +Z."""
        f = _sub(self.target, self.position)
        ground = (f[0], 0.0, f[2])
        if ground[0] * ground[0] + ground[2] * ground[2] < 1e-12:
            ground = (0.0, 0.0, 1.0)  # looking straight up/down: no ground direction
        fwd = _norm(ground)
        right = _norm(_cross(fwd, (0.0, 1.0, 0.0)))
        return fwd, right

    def turn(self, dyaw: float, dpitch: float = 0.0) -> "Camera":
        """Rotate the view by ``dyaw``/``dpitch`` radians, in the modes that carry a
        free orientation (``orbit`` and ``controllable``). A no-op for fixed / follow
        / glide / manual, so it is safe to call unconditionally."""
        p = self._p
        if self.mode in ("orbit", "controllable") and "yaw" in p:
            p["yaw"] = p["yaw"] + dyaw
            p["pitch"] = max(-_PITCH_LIMIT, min(_PITCH_LIMIT, p.get("pitch", 0.0) + dpitch))
        return self

    # --- per-frame update -----------------------------------------------------

    def update(self, app=None, dt: float | None = None, input=None, scene=None) -> None:
        """Recompute ``position``/``target`` for the current mode. ``App`` calls this
        each frame with the app; it can also be called directly with ``dt``/``input``
        for tests or a hand-rolled loop."""
        if app is not None:
            dt = app.dt if dt is None else dt
            input = getattr(app, "input", None) if input is None else input
            scene = getattr(app, "scene", None) if scene is None else scene
        dt = 0.0 if dt is None else dt

        raw_pos, raw_target = self._compute(dt, input, scene)

        if self._blend_t < 1.0 and self._blend_dur > 0:
            self._blend_t = min(1.0, self._blend_t + dt / self._blend_dur)
            s = _smoothstep(self._blend_t)
            pos = _lerp(self._blend_from_pos, raw_pos, s)
            target = _lerp(self._blend_from_target, raw_target, s)
        else:
            pos, target = raw_pos, raw_target

        if self._shake_t < 1.0 and self._shake_amp > 0:
            self._shake_t = min(1.0, self._shake_t + dt / self._shake_dur)
            decay = (1.0 - self._shake_t) * self._shake_amp
            pos = _add(pos, (random.uniform(-decay, decay), random.uniform(-decay, decay),
                             random.uniform(-decay, decay)))

        self.position, self.target = pos, target

    def _compute(self, dt: float, input, scene) -> tuple[Vec3, Vec3]:
        m = self.mode
        if m == "manual":
            return self.position, self.target
        if m == "fixed":
            return self._p["pos"], self._p["target"]
        if m == "controllable":
            return self._update_controllable(dt, input, scene)
        if m == "follow":
            return self._update_follow(dt)
        if m == "orbit":
            return self._update_orbit(dt, input)
        if m == "glide":
            return self._update_glide(dt)
        if m == "plane":
            return self._update_plane(dt, input)
        return self.position, self.target

    def _update_controllable(self, dt: float, input, scene) -> tuple[Vec3, Vec3]:
        p = self._p
        if input is not None:
            p["yaw"] += getattr(input, "mouse_dx", 0.0) * p["look_speed"]
            p["pitch"] -= getattr(input, "mouse_dy", 0.0) * p["look_speed"]
            turn = p["turn_speed"] * dt
            down = getattr(input, "down", lambda _k: False)
            p["yaw"] += turn * ((1 if down("e") else 0) - (1 if down("q") else 0))
            p["pitch"] += turn * ((1 if down("r") else 0) - (1 if down("f") else 0))
        p["pitch"] = max(-_PITCH_LIMIT, min(_PITCH_LIMIT, p["pitch"]))

        move = (0.0, 0.0, 0.0)
        if input is not None:
            down = getattr(input, "down", lambda _k: False)
            fb = (1 if down("w") else 0) - (1 if down("s") else 0)
            lr = (1 if down("d") else 0) - (1 if down("a") else 0)
            ud = (1 if down("space") else 0) - (1 if down("z") else 0)
            if p["fly"]:
                fwd = _forward(p["yaw"], p["pitch"])
                _, right = _ground_basis(p["yaw"])
                move = _add(_add(_mul(fwd, fb), _mul(right, lr)), (0.0, ud, 0.0))
            else:
                fwd, right = _ground_basis(p["yaw"])
                move = _add(_mul(fwd, fb), _mul(right, lr))
            if _len(move) > 1e-6:
                move = _mul(_norm(move), p["move_speed"] * dt)

        body = p["body"]
        if body is not None:
            if _len(move) > 1e-9 and scene is not None:
                body.move(move, scene)
            p["pos"] = tuple(body.position)
        else:
            p["pos"] = _add(p["pos"], move)

        return p["pos"], _add(p["pos"], _forward(p["yaw"], p["pitch"]))

    def _update_follow(self, dt: float) -> tuple[Vec3, Vec3]:
        p = self._p
        anchor = _resolve_point(p["target"])
        desired = _add(anchor, p["offset"])
        p["pos"] = _lerp(p["pos"], desired, _ease_factor(p["stiffness"], dt))
        return p["pos"], _add(anchor, p["look_offset"])

    def _update_orbit(self, dt: float, input) -> tuple[Vec3, Vec3]:
        p = self._p
        p["yaw"] += p["speed"] * dt
        if p["input_control"] and input is not None:
            p["yaw"] += getattr(input, "mouse_dx", 0.0) * 0.0025
            p["pitch"] -= getattr(input, "mouse_dy", 0.0) * 0.0025
            down = getattr(input, "down", lambda _k: False)
            p["yaw"] += 1.5 * dt * ((1 if down("e") else 0) - (1 if down("q") else 0))
            p["pitch"] += 1.5 * dt * ((1 if down("r") else 0) - (1 if down("f") else 0))
        p["pitch"] = max(-_PITCH_LIMIT, min(_PITCH_LIMIT, p["pitch"]))
        c = _resolve_point(p["center"])
        cp = math.cos(p["pitch"])
        pos = _add(c, (p["dist"] * cp * math.sin(p["yaw"]),
                       p["dist"] * math.sin(p["pitch"]),
                       -p["dist"] * cp * math.cos(p["yaw"])))
        return pos, c

    def _update_glide(self, dt: float) -> tuple[Vec3, Vec3]:
        p = self._p
        p["u"] += dt / p["duration"]
        if p["loop"]:
            p["u"] %= 1.0
        else:
            p["u"] = max(0.0, min(1.0, p["u"]))
        pos = self._path_point(p["path"], p["loop"], p["smooth"], p["u"])
        look = p["look"]
        if look == "tangent":
            ahead = self._path_point(p["path"], p["loop"], p["smooth"],
                                     (p["u"] + 1e-3) % 1.0 if p["loop"] else min(1.0, p["u"] + 1e-3))
            target = ahead if _len(_sub(ahead, pos)) > 1e-6 else _add(pos, (0.0, 0.0, 1.0))
        else:
            target = _resolve_point(look)
        return pos, target

    def _update_plane(self, dt: float, input) -> tuple[Vec3, Vec3]:
        p = self._p
        w, h = p["size"]
        zoom = p["zoom"]
        vw, vh = w / zoom, h / zoom          # the visible rectangle ("the screen")
        travel_x = max(0.0, w - vw)          # how far its centre may slide, each axis
        travel_y = max(0.0, h - vh)

        # Where the cursor is in the viewport (0..1, top-left). No pointer (terminal,
        # or mouse-look) holds the last position rather than snapping to the centre.
        mx, my = p["last"]
        if input is not None:
            nx = getattr(input, "mouse_nx", None)
            ny = getattr(input, "mouse_ny", None)
            if nx is not None and ny is not None:
                mx = min(1.0, max(0.0, nx))
                my = min(1.0, max(0.0, ny))
                p["last"] = (mx, my)

        # Map the cursor to the screen centre's offset within the plane, already
        # clamped to the edges because mx,my are in [0,1]. my=0 (top) -> +up.
        des_ox = (mx - 0.5) * travel_x
        des_oy = (0.5 - my) * travel_y
        f = _ease_factor(p["stiffness"], dt)
        p["ox"] += (des_ox - p["ox"]) * f
        p["oy"] += (des_oy - p["oy"]) * f

        centre = _resolve_point(p["center"])
        normal = _norm(p["normal"])
        right = _norm(_cross(p["up"], normal))      # screen-right in the plane
        up = _norm(_cross(normal, right))           # re-orthogonalised in-plane up
        screen_centre = _add(centre, _add(_mul(right, p["ox"]), _mul(up, p["oy"])))

        dist = (vh / 2.0) / math.tan(math.radians(self.fov) / 2.0)
        self.up = up
        return _add(screen_centre, _mul(normal, dist)), screen_centre

    # --- path maths (Catmull-Rom or linear through the waypoints) --------------

    @staticmethod
    def _segment(path: list[Vec3], loop: bool, u: float):
        """Map u in [0,1] to (segment index i, local f in [0,1]) and the four
        control points for a Catmull-Rom spline through the waypoints."""
        n = len(path)
        segs = n if loop else n - 1
        s = u * segs
        base = math.floor(s)
        if loop:
            i = int(base) % segs
            f = s - base
        else:
            i = min(int(base), segs - 1)
            f = s - i  # reaches 1.0 at the end of the last segment (u == 1)
        f = max(0.0, min(1.0, f))

        def pt(k: int) -> Vec3:
            if loop:
                return path[k % n]
            return path[max(0, min(n - 1, k))]

        return pt(i - 1), pt(i), pt(i + 1), pt(i + 2), f

    @classmethod
    def _path_point(cls, path: list[Vec3], loop: bool, smooth: bool, u: float) -> Vec3:
        p0, p1, p2, p3, f = cls._segment(path, loop, u)
        if not smooth:
            return _lerp(p1, p2, f)
        # Catmull-Rom (uniform), interpolating p1->p2.
        f2 = f * f
        f3 = f2 * f
        out = []
        for a, b, c, d in zip(p0, p1, p2, p3):
            out.append(0.5 * ((2 * b) + (-a + c) * f + (2 * a - 5 * b + 4 * c - d) * f2
                              + (-a + 3 * b - 3 * c + d) * f3))
        return (out[0], out[1], out[2])

    @classmethod
    def _nearest_u(cls, path: list[Vec3], loop: bool, smooth: bool, point: Vec3,
                   samples: int = 200) -> float:
        """The path parameter whose point is closest to ``point`` — so a glide picks
        up near where the camera already is instead of teleporting to the start."""
        best_u, best_d = 0.0, float("inf")
        for k in range(samples):
            u = k / samples
            d = _len(_sub(cls._path_point(path, loop, smooth, u), point))
            if d < best_d:
                best_d, best_u = d, u
        return best_u
