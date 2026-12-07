"""Camera module: the modes, the no-jump switching, and the App wiring.

Pure-Python and headless — it builds no window. The App-wiring check constructs
an App with the ascii backend but stubs its render, so no terminal is needed.
Run directly: ``python tests/test_camera.py``.
"""

import math
import sys


def main() -> int:
    import rome
    from rome.camera import (
        Camera, _PITCH_LIMIT, _cross, _dir_to_yaw_pitch, _forward, _len, _mul, _norm, _sub,
    )

    def vclose(a, b, t=1e-4):
        return _len(_sub(tuple(a), tuple(b))) <= t

    class FakeInput:
        def __init__(self, held=(), dx=0.0, dy=0.0):
            self._h = set(held)
            self.mouse_dx = dx
            self.mouse_dy = dy

        def down(self, k):
            return k in self._h

    class FakeNode:
        def __init__(self, p):
            self.position = p

    # --- backward compatibility ------------------------------------------------
    c = rome.Camera(position=(1, 2, 3), target=(4, 5, 6), fov=55)
    assert c.position == (1, 2, 3) and c.target == (4, 5, 6) and c.fov == 55
    assert c.mode == "manual"
    c.update(dt=0.1)  # manual update is a no-op
    assert c.position == (1, 2, 3) and c.target == (4, 5, 6)

    # the old Camera.orbit(yaw, pitch, dist) snapshot, now computed immediately
    yaw, pitch, dist = 0.6, 0.4, 6.0
    ce = math.cos(pitch)
    old = (dist * ce * math.sin(yaw), dist * math.sin(pitch), -dist * ce * math.cos(yaw))
    c = rome.Camera.orbit(yaw=yaw, pitch=pitch, dist=dist)
    assert vclose(c.position, old), c.position
    assert vclose(c.target, (0, 0, 0))

    # --- fixed -----------------------------------------------------------------
    c = rome.Camera.fixed(position=(5, 5, 5), target=(0, 0, 0))
    for _ in range(10):
        c.update(dt=0.1)
    assert vclose(c.position, (5, 5, 5)) and vclose(c.target, (0, 0, 0))
    assert vclose(rome.Camera.fixed(position=(0, 0, 0), look=(0, 0, 1)).target, (0, 0, 1))

    # --- controllable ----------------------------------------------------------
    c = rome.Camera.controllable(position=(0, 0, 0), yaw=0.0, pitch=0.0, move_speed=2.0, fly=True)
    assert vclose(c.target, (0, 0, 1))  # yaw0/pitch0 looks +z
    c.update(dt=0.5, input=FakeInput(held=["w"]))
    assert vclose(c.position, (0, 0, 1), 1e-3)  # moved 2*0.5 along +z
    held_pos = c.position
    c.update(dt=0.5, input=FakeInput(dx=100))  # mouse turns, eye stays
    assert vclose(c.position, held_pos)
    assert not vclose(c.target, _forward(0, 0))

    body = rome.CharacterController((0, 1, 0), radius=0.3, plane_lock=True)
    c = rome.Camera.controllable(body=body, yaw=0.0, pitch=0.0, move_speed=4.0)
    c.update(dt=0.25, input=FakeInput(held=["w"]), scene=rome.Scene())
    assert vclose(c.position, tuple(body.position))  # eye tracks the collision body
    assert _len(_sub(tuple(body.position), (0, 1, 0))) > 0.1

    # --- follow ----------------------------------------------------------------
    node = FakeNode((0, 0, 0))
    c = rome.Camera.follow(node, offset=(0, 3, -6), stiffness=8.0)
    assert vclose(c.position, (0, 3, -6))  # snaps into place on construction
    node.position = (10, 0, 0)
    start = c.position
    c.update(dt=0.016)
    assert 0 < _len(_sub(c.position, start)) < 2.0  # eases a frame's worth, no snap
    for _ in range(600):
        c.update(dt=0.016)
    assert vclose(c.position, (10, 3, -6), 1e-2) and vclose(c.target, (10, 1, 0), 1e-2)

    # --- orbit (spin + a moving center) ----------------------------------------
    center = FakeNode((0, 0, 0))
    c = rome.Camera.orbit(center=center, dist=5, yaw=0.0, pitch=0.0, speed=1.0)
    y0 = c._p["yaw"]
    c.update(dt=1.0)
    assert abs(c._p["yaw"] - (y0 + 1.0)) < 1e-9
    assert abs(_len(_sub(c.position, (0, 0, 0))) - 5) < 1e-4
    center.position = (10, 0, 0)
    c.update(dt=0.0)
    assert vclose(c.target, (10, 0, 0)) and abs(_len(_sub(c.position, (10, 0, 0))) - 5) < 1e-3

    # --- glide -----------------------------------------------------------------
    path = [(0, 2, -8), (8, 2, 0), (0, 2, 8), (-8, 2, 0)]
    c = rome.Camera.glide(path, duration=4.0, loop=True, look="tangent")
    assert vclose(c.position, (0, 2, -8), 1e-6)  # starts at path[0]
    c.update(dt=1.0)
    assert vclose(c.position, (8, 2, 0), 0.5)  # ~a quarter of the way round
    c.update(dt=3.0)
    assert vclose(c.position, (0, 2, -8), 0.5)  # looped back
    c2 = rome.Camera.glide([(0, 0, 0), (0, 0, 10)], duration=1.0, loop=False, look=(0, 0, 0))
    c2.update(dt=5.0)
    assert vclose(c2.position, (0, 0, 10), 1e-6)  # non-loop clamps to the end

    # --- no-jump switching -----------------------------------------------------
    # fixed -> glide: the path misses the current eye, so the blend must ease in
    c = rome.Camera.fixed(position=(3, 3, 3), target=(0, 0, 0))
    before = c.position
    c.to_glide(path, duration=6, blend=0.5)
    c.update(dt=0.016)
    assert _len(_sub(c.position, before)) < 0.5  # tiny first step, not a teleport
    for _ in range(60):
        c.update(dt=0.016)
    on_path = min(_len(_sub(c.position, Camera._path_point(path, True, True, k / 400)))
                  for k in range(400))
    assert on_path < 0.3  # settled onto the path after the blend

    # switch -> controllable keeps the current aim
    c = rome.Camera.fixed(position=(0, 0, 0), target=(1, 0, 0))
    yaw, pitch = _dir_to_yaw_pitch((1, 0, 0))
    c.to_controllable(blend=0.0)
    assert abs(c._p["yaw"] - yaw) < 1e-6 and abs(c._p["pitch"] - pitch) < 1e-6
    c.update(dt=0.0)
    yp = _dir_to_yaw_pitch(_sub(c.target, c.position))
    assert vclose(c.position, (0, 0, 0)) and abs(yp[0] - yaw) < 1e-5 and abs(yp[1] - pitch) < 1e-5

    # switch -> orbit keeps the current framing
    c = rome.Camera.fixed(position=(0, 0, -5), target=(0, 0, 0))
    c.to_orbit(center=(0, 0, 0), blend=0.0)
    c.update(dt=0.0)
    assert vclose(c.position, (0, 0, -5), 1e-4)

    # --- shake decays back to the base view ------------------------------------
    c = rome.Camera.fixed(position=(0, 0, 0), target=(0, 0, 1))
    c.shake(0.5, 0.2)
    moved = 0.0
    for _ in range(20):
        c.update(dt=0.02)
        moved = max(moved, _len(c.position))
    assert moved > 0.0
    for _ in range(10):
        c.update(dt=0.05)
    assert vclose(c.position, (0, 0, 0), 1e-6)

    # set_mode dispatch
    c = rome.Camera.fixed(position=(1, 1, 1), target=(0, 0, 0))
    c.set_mode("orbit", center=(0, 0, 0), blend=0.0)
    assert c.mode == "orbit"

    # --- ground_basis: camera-relative movement --------------------------------
    # looking flat down +z: forward is +z, right is screen-right (world -x here)
    c = rome.Camera.fixed(position=(0, 0, 0), target=(0, 0, 1))
    fwd, right = c.ground_basis()
    assert vclose(fwd, (0, 0, 1)) and vclose(right, (-1, 0, 0)), (fwd, right)
    # pitched down: the up/down tilt is flattened out, length stays unit
    c = rome.Camera.fixed(position=(0, 5, 0), target=(0, 0, 5))
    fwd, right = c.ground_basis()
    assert abs(fwd[1]) < 1e-9 and vclose(fwd, (0, 0, 1)), fwd
    assert abs(_len(fwd) - 1) < 1e-6 and abs(_len(right) - 1) < 1e-6
    # right is orthogonal to forward and both lie on the ground plane
    assert abs(fwd[0] * right[0] + fwd[2] * right[2]) < 1e-6
    assert right[1] == 0.0
    # looking straight down has no ground direction: falls back to world +z
    c = rome.Camera.fixed(position=(0, 5, 0), target=(0, 0, 0))
    fwd, _ = c.ground_basis()
    assert vclose(fwd, (0, 0, 1)), fwd
    # forward() keeps the tilt that ground_basis drops
    c = rome.Camera.fixed(position=(0, 5, 0), target=(0, 0, 5))
    assert c.forward()[1] < 0 and abs(_len(c.forward()) - 1) < 1e-6

    # --- turn: rotates orbit / controllable, no-op elsewhere -------------------
    c = rome.Camera.orbit(center=(0, 0, 0), dist=5, yaw=0.0, pitch=0.0)
    c.turn(0.5, 0.2)
    assert abs(c._p["yaw"] - 0.5) < 1e-9 and abs(c._p["pitch"] - 0.2) < 1e-9
    c.turn(0.0, 100.0)  # pitch clamps, never flips over
    assert abs(c._p["pitch"]) <= _PITCH_LIMIT + 1e-9
    cc = rome.Camera.controllable(position=(0, 0, 0), yaw=0.1, pitch=0.0)
    cc.turn(0.3)
    assert abs(cc._p["yaw"] - 0.4) < 1e-9
    f = rome.Camera.fixed(position=(1, 1, 1), target=(0, 0, 0))  # no free orientation
    f.turn(1.0, 1.0)  # safe to call unconditionally; nothing changes
    f.update(dt=0.0)
    assert vclose(f.position, (1, 1, 1)) and vclose(f.target, (0, 0, 0))

    # --- first-person body is never teleported by the camera -------------------
    body = rome.CharacterController((2, 1, 2), radius=0.3, plane_lock=True)
    c = rome.Camera.controllable(body=body)  # no position: sit on the body
    assert vclose(tuple(body.position), (2, 1, 2))  # body stayed put
    assert vclose(c.position, (2, 1, 2))  # camera adopted the body's position
    c.to_controllable(body=body, blend=0.0)  # a live switch must not move the body
    assert vclose(tuple(body.position), (2, 1, 2))
    c.to_controllable(position=(5, 1, 5), body=body, blend=0.0)  # explicit places both
    assert vclose(tuple(body.position), (5, 1, 5)) and vclose(c._p["pos"], (5, 1, 5))

    # --- plane: frame a rectangle, pan it with the cursor ----------------------
    class Pointer:
        def __init__(self, nx, ny):
            self.mouse_nx, self.mouse_ny = nx, ny

    import math as _m

    def dot(a, b):
        return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]

    # default plane: centre origin, faces -z, size 10x6, zoom 2 -> visible 5x3
    c = rome.Camera.plane(size=(10, 6), zoom=2.0, fov=50.0)
    dist = (3.0 / 2.0) / _m.tan(_m.radians(50.0) / 2.0)
    # cursor centred -> screen centred on the plane, camera straight out along +normal
    c.update(dt=0.0, input=Pointer(0.5, 0.5))
    assert vclose(c.target, (0, 0, 0)) and vclose(c.position, (0, 0, -dist), 1e-4)
    assert vclose(c.up, (0, 1, 0))
    # cursor bottom-right -> screen pans screen-right (world -x) and down (world -y)
    c.update(dt=0.0, input=Pointer(1.0, 1.0))
    assert c.target[0] < 0 and c.target[1] < 0, c.target
    assert vclose(c.target, (-2.5, -1.5, 0))  # full travel = (size-visible)/2 each axis
    assert vclose(_sub(c.position, c.target), _mul((0, 0, -1), dist), 1e-4)  # still head-on
    # cursor top -> screen pans up
    c.update(dt=0.0, input=Pointer(0.5, 0.0))
    assert c.target[1] > 0 and vclose(c.target, (0, 1.5, 0))
    # the pan is clamped to the plane: never past half the spare size
    c.update(dt=0.0, input=Pointer(2.0, -1.0))  # cursor outside the viewport, clamped
    assert abs(c.target[0]) <= 2.5 + 1e-9 and abs(c.target[1]) <= 1.5 + 1e-9
    # no pointer holds the last position instead of snapping back to centre
    held = c.target
    c.update(dt=0.0, input=FakeInput())  # has no mouse_nx -> hold
    assert vclose(c.target, held)

    # zoom = 1 shows the whole plane: no room to pan, cursor is ignored
    c = rome.Camera.plane(size=(10, 6), zoom=1.0)
    c.update(dt=0.0, input=Pointer(1.0, 1.0))
    assert vclose(c.target, (0, 0, 0))

    # stiffness eases the pan in rather than snapping
    c = rome.Camera.plane(size=(10, 6), zoom=2.0, stiffness=5.0)
    c.update(dt=0.05, input=Pointer(1.0, 0.5))  # ask for full-right pan
    assert 0 < c.target[0] * -1 < 2.5  # moved toward -x (screen-right) but not all the way
    for _ in range(300):
        c.update(dt=0.05, input=Pointer(1.0, 0.5))
    assert vclose(c.target, (-2.5, 0, 0), 1e-2)  # settles at the clamped edge

    # orientable: a tilted plane keeps camera head-on, basis orthonormal
    c = rome.Camera.plane(center=(1, 2, 3), size=(8, 8), normal=(1, 1, 0), up=(0, 1, 0), zoom=2)
    c.update(dt=0.0, input=Pointer(0.5, 0.5))
    n = _norm((1, 1, 0))
    assert vclose(c.target, (1, 2, 3))  # centred cursor -> plane centre
    to_eye = _norm(_sub(c.position, c.target))
    assert vclose(to_eye, n, 1e-4)  # camera sits out along the plane normal
    assert abs(dot(c.up, n)) < 1e-6  # up lies in the plane

    # switching into plane is a mode change like any other
    c = rome.Camera.fixed(position=(0, 0, -5), target=(0, 0, 0))
    c.to_plane(size=(10, 6), blend=0.0)
    assert c.mode == "plane"
    c.set_mode("plane", size=(4, 4), zoom=2, blend=0.0)
    assert c.mode == "plane"

    # --- App wiring: draw() advances the camera's mode -------------------------
    app = rome.App(backend="ascii")
    app._backend.render = lambda *a, **k: None  # stub draw; no terminal needed
    app.dt = 0.1
    app.input = FakeInput()
    node = FakeNode((0, 0, 0))
    app.camera = rome.Camera.follow(node, offset=(0, 2, -5), stiffness=10)
    begin = app.camera.position
    node.position = (6, 0, 0)
    for _ in range(120):
        app.draw()
    assert _len(_sub(app.camera.position, begin)) > 1.0
    assert vclose(app.camera.position, (6, 2, -5), 0.05)
    app.camera = rome.Camera(position=(1, 2, 3), target=(0, 0, 0))  # manual unaffected
    for _ in range(5):
        app.draw()
    assert app.camera.position == (1, 2, 3)

    print("camera: all checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
