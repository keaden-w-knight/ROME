"""Demo of the `plane` camera mode: scan a framed rectangle with the mouse.

A grid of colour-graded tiles is laid out as a flat "board" on the z = 0 plane.
The camera frames that board with `rome.Camera.plane(...)` and pans across it
following the cursor — clamped to the board's edges, so the view never slides off.
Move the mouse to a corner to pan there; centre it to centre the view.

    .venv/Scripts/python examples/plane_camera.py

Needs the GPU (vulkan) backend — the plane mode follows the mouse pointer, which a
terminal has no way to report.

    mouse        pan across the board
    Z / X        zoom in / out (less / more of the board on screen)
    C / V        slower / snappier pan easing
    R            recentre
    Esc          quit
"""

from __future__ import annotations

import sys
from pathlib import Path

# Run straight from a source checkout without installing.
_src = Path(__file__).resolve().parent.parent / "python"
if _src.is_dir():
    sys.path.insert(0, str(_src))

import rome  # noqa: E402

COLS, ROWS = 12, 8          # the board, in tiles
GAP = 2.0                   # world units between tile centres
TILE = 0.8                  # tile half-ish size (scale)


def build_board() -> rome.Scene:
    """A COLS x ROWS grid of tiles on z = 0, colour-graded corner to corner so it
    is obvious which part of the board you are looking at."""
    scene = rome.Scene()
    x0 = -(COLS - 1) * GAP / 2.0
    y0 = -(ROWS - 1) * GAP / 2.0
    for r in range(ROWS):
        for c in range(COLS):
            u, v = c / (COLS - 1), r / (ROWS - 1)
            color = (0.25 + 0.7 * u, 0.30 + 0.5 * v, 0.9 - 0.6 * u)
            # raise the four corners a touch so the edges read in 3D as you pan
            corner = (c in (0, COLS - 1)) and (r in (0, ROWS - 1))
            scene.add(rome.Mesh.cube(), position=(x0 + c * GAP, y0 + r * GAP, 0.0),
                      scale=TILE * (1.6 if corner else 1.0), color=color)
    scene.lights = [
        rome.Light.directional(direction=(-0.3, -0.5, -1.0), intensity=0.9),
        rome.Light.point(position=(0.0, 0.0, -8.0), color=(1.0, 0.95, 0.85),
                         intensity=0.8, range=40.0),
    ]
    scene.ambient = 0.25
    return scene


def board_size() -> tuple[float, float]:
    """The plane that frames the whole board, with a tile of margin all round."""
    return ((COLS - 1) * GAP + 2 * GAP, (ROWS - 1) * GAP + 2 * GAP)


def main() -> int:
    scene = build_board()
    cam = rome.Camera.plane(center=(0.0, 0.0, 0.0), size=board_size(),
                            normal=(0.0, 0.0, -1.0), up=(0.0, 1.0, 0.0),
                            zoom=2.4, stiffness=8.0, fov=55.0)

    app = rome.App(scene=scene, camera=cam, width=1280, height=720,
                   title="ROME - plane camera", clear_color=(0.04, 0.04, 0.06))
    print(f"rome {rome.__version__} on {app.info()}")
    print("Move the mouse to pan the board. Z/X zoom, C/V easing, R recentre, Esc quit.")

    state = {"zoom": 2.4, "stiffness": 8.0}

    def reframe() -> None:
        # Re-enter plane mode with the new parameters (eased, so it never snaps).
        app.camera.to_plane(center=(0.0, 0.0, 0.0), size=board_size(),
                            normal=(0.0, 0.0, -1.0), up=(0.0, 1.0, 0.0),
                            zoom=state["zoom"], stiffness=state["stiffness"], blend=0.4)

    @app.on("key_down")
    def on_key(e):
        if e.key == "escape":
            e.app.close()
        elif e.key == "z":
            state["zoom"] = min(6.0, state["zoom"] + 0.3); reframe()
        elif e.key == "x":
            state["zoom"] = max(1.0, state["zoom"] - 0.3); reframe()
        elif e.key == "v":
            state["stiffness"] = min(30.0, state["stiffness"] + 2.0); reframe()
        elif e.key == "c":
            state["stiffness"] = max(0.0, state["stiffness"] - 2.0); reframe()
        elif e.key == "r":
            reframe()

    app.run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
