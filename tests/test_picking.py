"""Mouse picking and the hover/click event dispatch.

Pure-Python and headless: the ray maths runs directly, and the App's dispatch is
driven with hand-built InputState frames and a stubbed framebuffer size, so no
window or native build is needed. Run: ``python tests/test_picking.py``.
"""

import sys


def main() -> int:
    import rome
    from rome.input import InputState
    from rome.picking import pick, pick_along_view, ray_from_camera, ray_hit

    cam = rome.Camera(position=(0, 0, -5), target=(0, 0, 0), fov=50)

    # --- ray maths -------------------------------------------------------------
    o, d = ray_from_camera(cam, 0.5, 0.5, 1.0)  # dead-centre cursor
    assert o == (0, 0, -5)
    assert abs(d[0]) < 1e-9 and abs(d[1]) < 1e-9 and d[2] > 0.99  # straight down +z
    off, doff = ray_from_camera(cam, 0.9, 0.5, 1.0)  # cursor to the right of screen
    # screen-right is world -x for this camera (verified against the renderer: a +x
    # object draws on the left), so the ray leans -x — consistent with what's drawn.
    assert doff[0] < -0.05

    assert ray_hit((0, 0, -5), (0, 0, 1), ("sphere", (0, 0, 0), 1.0)) is not None
    assert ray_hit((0, 0, -5), (0, 0, 1), ("sphere", (5, 0, 0), 1.0)) is None
    assert ray_hit((0, 0, -5), (0, 0, 1), ("aabb", (-1, -1, -1), (1, 1, 1))) is not None
    assert ray_hit((0, 0, -5), (0, 1, 0), ("aabb", (-1, -1, -1), (1, 1, 1))) is None

    # --- pick: nearest interactive node under the cursor -----------------------
    scene = rome.Scene()
    near = scene.add(rome.Mesh.cube(), position=(0, 0, 0), interactive=True)
    far = scene.add(rome.Mesh.cube(), position=(0, 0, 8), interactive=True)
    scene.add(rome.Mesh.cube(), position=(0, 0, 4))  # not interactive -> ignored
    hit, dist = pick(scene, cam, 0.5, 0.5, 1.0)
    assert hit is near and dist > 0  # the closer of the two interactive cubes
    miss, _ = pick(scene, cam, 0.95, 0.05, 1.0)  # cursor in the corner, empty space
    assert miss is None

    # a node with a mouse listener is pickable without the interactive flag
    scene2 = rome.Scene()
    listened = scene2.add(rome.Mesh.cube(), position=(0, 0, 0))
    listened.on("click", lambda e: None)
    assert pick(scene2, cam, 0.5, 0.5, 1.0)[0] is listened
    plain = rome.Scene()
    plain.add(rome.Mesh.cube(), position=(0, 0, 0))
    assert pick(plain, cam, 0.5, 0.5, 1.0)[0] is None

    # --- pick_along_view: cast down the camera's forward (first-person crosshair) -
    hit, dist = pick_along_view(scene, cam)  # cam looks +z; near cube is ahead
    assert hit is near and dist > 0
    assert abs(dist - 4.42) < 0.2  # eye at z=-5 to the near cube's front face
    assert pick_along_view(scene, cam, max_distance=2.0) == (None, None)  # out of reach
    assert pick_along_view(scene, cam, max_distance=5.0)[0] is near        # within reach
    behind = rome.Scene()
    behind.add(rome.Mesh.cube(), position=(0, 0, -8), interactive=True)  # behind the eye
    assert pick_along_view(behind, cam) == (None, None)  # the view vector never hits it

    # --- dispatch through App: hover / down / up / click -----------------------
    app = rome.App(backend="ascii")
    app._backend.framebuffer_size = lambda: (800, 800)  # give picking an aspect
    app._backend.render = lambda *a, **k: None
    app.camera = cam
    app.scene = rome.Scene()
    a = app.scene.add(rome.Mesh.cube(), position=(0, 0, 0), interactive=True)
    log = []
    for t in ("mouse_enter", "mouse_leave", "mouse_over", "mouse_down", "mouse_up", "click"):
        a.on(t, (lambda ty: (lambda e: log.append(("node", ty, e.button))))(t))
    app_log = []
    for t in ("mouse_down", "mouse_up", "click"):
        app.on(t, (lambda ty: (lambda e: app_log.append((ty, e.node is a, e.button))))(t))

    def frame(nx, ny, pressed=(), released=(), held=()):
        app.input = InputState(mouse_nx=nx, mouse_ny=ny, mouse_x=nx * 800, mouse_y=ny * 800,
                               mouse_pressed=frozenset(pressed), mouse_released=frozenset(released),
                               mouse_buttons=frozenset(held))
        app._dispatch_mouse()

    frame(0.5, 0.5)  # cursor onto the cube
    assert ("node", "mouse_enter", None) in log and ("node", "mouse_over", None) in log
    log.clear()
    frame(0.5, 0.5, pressed=["left"], held=["left"])  # press on the cube
    assert ("node", "mouse_down", "left") in log
    assert ("mouse_down", True, "left") in app_log
    log.clear()
    frame(0.5, 0.5, released=["left"])  # release on the same cube -> click
    assert ("node", "mouse_up", "left") in log and ("node", "click", "left") in log
    assert ("click", True, "left") in app_log
    log.clear()
    frame(0.95, 0.05)  # cursor off the cube -> leave
    assert ("node", "mouse_leave", None) in log

    # press on the cube, release over empty space -> up but NOT a click
    log.clear(); app_log.clear()
    frame(0.5, 0.5, pressed=["left"], held=["left"])
    frame(0.95, 0.05, released=["left"])
    assert not any(e[1] == "click" for e in log if e[0] == "node")
    assert ("click", False, "left") not in app_log and ("click", True, "left") not in app_log

    # click on empty space -> app-level down with node=None, no node events
    log.clear(); app_log.clear()
    frame(0.95, 0.05, pressed=["right"], held=["right"])
    assert ("mouse_down", False, "right") in app_log
    assert not log  # nothing fired on the cube

    # losing the pointer with view-vector picking off ends a stale hover
    log.clear()
    app.look_pick = False
    frame(0.5, 0.5)  # hover on again (cursor present)
    app.input = InputState()  # mouse_nx is None, but mouse_look is off
    app._dispatch_mouse()
    assert ("node", "mouse_leave", None) in log
    app.look_pick = True

    # --- first person: no pointer, pick along the view vector (crosshair) --------
    def fpframe(pressed=(), released=(), held=()):
        # InputState() has mouse_nx None -> no pointer, as mouse-look leaves it.
        app.input = InputState(mouse_pressed=frozenset(pressed),
                               mouse_released=frozenset(released),
                               mouse_buttons=frozenset(held))
        app._dispatch_mouse()

    # mouse-look off: no pointer means no interaction at all (just a stale-hover end)
    log.clear(); app._hover = None; app._mouse_look = False
    fpframe()
    assert not log

    # mouse-look on: the camera looks at the cube, so the crosshair hovers it
    app._mouse_look = True
    log.clear(); app._hover = None
    fpframe()
    assert ("node", "mouse_enter", None) in log and ("node", "mouse_over", None) in log
    log.clear()
    fpframe(pressed=["left"], held=["left"])  # look + press -> down on the cube
    assert ("node", "mouse_down", "left") in log
    fpframe(released=["left"])               # release while still looking -> click
    assert ("node", "mouse_up", "left") in log and ("node", "click", "left") in log

    # out of reach: the same aim, but the cube is beyond look_pick_range
    log.clear(); app._hover = None
    app.look_pick_range = 2.0  # the cube's face is ~4.42 units away
    fpframe()
    assert not any(e[1] == "mouse_enter" for e in log)
    app.look_pick_range = float("inf")

    # view-vector picking switched off: no hover even in first person
    log.clear(); app._hover = None
    app.look_pick = False
    fpframe()
    assert not log
    app.look_pick = True

    print("picking: all checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
