"""The ROME command line: scaffold a new game project.

    rome new mygame                 # prompts fill in the rest
    rome new mygame --backend ascii
    rome backends                   # list available backends

A generated project owns its scene, player control and loop, and imports ROME to
render. The layout:

    mygame/
      main.py            entry point: load config, build scene, run the loop
      game/
        world.py         build the scene (and load anything in assets/)
        player.py        player/camera control from input
      assets/            drop .obj models and other assets here
      config/game.toml   title, backend, window size, camera
      README.md
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .backends import DEFAULT_BACKEND, available_backends

# --- templates (token-substituted, not str.format, so code braces are safe) ---

_MAIN = '''\
"""__NAME__ — a ROME game. You own this file; ROME just renders."""
from __future__ import annotations

import tomllib
from pathlib import Path

import rome

from game.player import Player
from game.world import build_scene

ROOT = Path(__file__).parent


def load_config() -> dict:
    with (ROOT / "config" / "game.toml").open("rb") as f:
        return tomllib.load(f)


def main() -> None:
    cfg = load_config()
    scene = build_scene(ROOT, cfg)
    p = cfg["player"]
    player = Player(position=tuple(p["start"]), speed=p["speed"], radius=p.get("radius", 0.4))
    scene.add_node(player.node)  # make the avatar visible in the scene

    # The camera watches the player. Each mode is a different way to watch; the C
    # key cycles them and every switch *eases* over — it never snaps. Movement is
    # always in the camera's frame (game/player.py), so the controls feel the same
    # in every mode. See the Camera module (docs/CAMERA.md).
    cam = cfg.get("camera", {})
    offset = tuple(cam.get("follow_offset", [0.0, 3.0, -7.0]))
    orbit_dist = cam.get("orbit_distance", 8.0)
    turn_rate = cam.get("turn_speed", 2.0)
    modes = ["follow", "orbit", "first"]
    state = {"mode": 0}

    camera = rome.Camera.follow(player.node, offset=offset, fov=p["fov"])
    app = rome.App(
        scene=scene,
        camera=camera,
        backend=cfg["render"]["backend"],
        width=cfg["window"]["width"],
        height=cfg["window"]["height"],
        title=cfg["game"]["title"],
    )
    # First-person interaction: with the cursor captured, picking follows the
    # crosshair (camera view vector). This is how far it reaches — look at the
    # clickable cube from within this distance and it still hovers / clicks.
    app.look_pick_range = cam.get("look_reach", 6.0)

    def apply_mode(name: str, blend: float = 0.6) -> None:
        first = name == "first"
        # First-person captures the cursor to aim. Picking then follows the
        # crosshair (the view vector) instead of the pointer, so the clickable cube
        # still hovers and clicks when you look at it (see app.look_pick_range).
        app.set_mouse_look(first)
        player.node.visible = not first  # don't render your own head in first person
        if name == "follow":
            app.camera.to_follow(player.node, offset=offset, blend=blend)
        elif name == "orbit":
            app.camera.to_orbit(center=player.node, dist=orbit_dist, pitch=0.5, blend=blend)
        elif name == "first":
            # The camera IS the player: it sits on the body and looks with the mouse.
            # move_speed=0 because game/player.py does the moving (camera-relative).
            app.camera.to_controllable(body=player.body, move_speed=0.0,
                                       look_speed=p["sensitivity"], blend=0.4)

    title = cfg["game"]["title"]
    print(f"{title} — {app.info()}   (WASD move, Q/E turn view, C camera, "
          f"click the cube — look at it in first person)")

    # Refresh an FPS readout in the title a couple of times a second.
    stats = {"time": 0.0, "frames": 0}

    def update(app: rome.App) -> None:
        # Q/E rotate the orbit view (keys, so the mouse stays free to click). In
        # first-person the controllable camera turns with the mouse and Q/E itself.
        if app.camera.mode == "orbit":
            if app.input.down("q"):
                app.camera.turn(-turn_rate * app.dt)
            if app.input.down("e"):
                app.camera.turn(turn_rate * app.dt)
        player.update(app.dt, app.input, app.scene, app.camera)
        stats["time"] += app.dt
        stats["frames"] += 1
        if stats["time"] >= 0.5:
            app.set_title(f"{title} — {stats['frames'] / stats['time']:.0f} fps"
                          f" — camera: {modes[state['mode']]}")
            stats["time"] = 0.0
            stats["frames"] = 0

    @app.on("key_down")
    def on_key(event):
        if event.key == "escape":
            event.app.close()
        elif event.key == "c":  # cycle the camera mode (eased, no jump)
            state["mode"] = (state["mode"] + 1) % len(modes)
            apply_mode(modes[state["mode"]])
        elif event.key == "space":  # the starter HUD-marker example
            if marker:
                event.app.hud.items.remove(marker.pop())
            else:
                marker.append(event.app.hud.add(rome.Mesh.sphere(), x=0.5, y=0.08, size=0.04,
                                                color=(1.0, 0.9, 0.3)))

    marker = []

    # A click on empty space (no node) — the app fires mouse events too. The
    # clickable cube wires its own hover/click in game/world.py.
    app.on("mouse_down", lambda e: print("clicked empty space") if e.node is None else None)

    app.run(update)


if __name__ == "__main__":
    main()
'''

_WORLD = '''\
"""Build the scene. Replace this with your own world / zone loading."""
from __future__ import annotations

from pathlib import Path

import rome


def build_scene(root: Path, cfg: dict) -> rome.Scene:
    scene = rome.Scene()

    # A ground to walk on, and a few objects to walk around. The obstacles are
    # `solid=True` so the player (a rome.CharacterController) bumps and slides
    # along them instead of walking through; `static_body=True` means they never
    # move. Drop `solid=` to make something walk-through-able scenery.
    scene.add(rome.Mesh.plane(), scale=14.0, color=(0.28, 0.30, 0.34))
    scene.add(rome.Mesh.sphere(), position=(-2.5, 1.2, 3.0), scale=1.2,
              color=(0.80, 0.40, 0.40), collision=True, solid=True, static_body=True)
    scene.add(rome.Mesh.cube(), position=(2.5, 1.2, 4.0), rotation=(0.0, 0.5, 0.0), scale=1.2,
              color=(0.45, 0.60, 0.88), collision=True, solid=True, static_body=True)
    scene.add(rome.Mesh.cube(), position=(0.0, 1.2, 7.0), scale=1.4,
              color=(0.5, 0.8, 0.5), collision=True, solid=True, static_body=True)

    # A clickable cube. `interactive=True` opts it into mouse picking, so ROME
    # casts a ray from the camera and fires events on it. Hover highlights it; a
    # click toggles it on/off. The ray goes through the cursor in follow/orbit, and
    # down the crosshair (view vector) in first person — so looking at the cube
    # within reach works too. (GPU backend. See docs/EVENTS.md and docs/CAMERA.md.)
    idle, hover, on = (0.55, 0.55, 0.60), (1.0, 0.85, 0.30), (0.30, 0.85, 0.45)
    button = scene.add(rome.Mesh.cube(), position=(4.0, 1.0, 1.0), scale=0.8,
                       color=idle, interactive=True, name="button")

    def toggle(e):
        e.node.active = not getattr(e.node, "active", False)
        print("cube is now", "ON" if e.node.active else "off")

    button.on("mouse_enter", lambda e: setattr(e.node, "color", hover))
    button.on("mouse_leave", lambda e: setattr(e.node, "color", on if getattr(e.node, "active", False) else idle))
    button.on("click", toggle)

    # Any .obj / .glb / .gltf dropped in assets/ is loaded automatically.
    assets = root / "assets"
    if assets.is_dir():
        for path in sorted(assets.iterdir()):
            if path.suffix.lower() in (".obj", ".glb", ".gltf"):
                scene.add(rome.Mesh.load(str(path)), position=(0.0, 1.0, 0.0))

    # Lights: a soft "sun" (directional) plus a warm point light over the scene.
    # Try rome.Light.spot(...) too. Lights are GPU-only; the terminal uses its
    # own shading. Tune scene.ambient / specular / shininess to taste.
    scene.lights = [
        rome.Light.directional(direction=(-0.4, -0.9, 0.3), intensity=0.8),
        rome.Light.point(position=(2.0, 4.0, 3.0), color=(1.0, 0.9, 0.7), intensity=1.0, range=18.0),
    ]
    scene.ambient = 0.14

    return scene
'''

_PLAYER = '''\
"""The player: a visible avatar you move with WASD, **relative to the camera**.

Movement goes through a rome.CharacterController — a kinematic sphere that slides
along solid nodes instead of walking through them (set `solid=True` on the things
that should block it; see game/world.py). `plane_lock` keeps it at a fixed height,
so this is a flat walker; drop it (and feed gravity) for falling.

The controls are in the *camera's* frame: whatever way the camera faces is forward
(W), its screen-right is sideways (D). That comes straight from the camera via
`camera.ground_basis()`, so the feel is the same in every view — follow, orbit, or
first-person. The camera itself lives in main.py; see docs/CAMERA.md.
"""
from __future__ import annotations

import math

import rome


class Player:
    def __init__(
        self,
        position: tuple[float, float, float] = (0.0, 1.0, 0.0),
        speed: float = 4.0,
        radius: float = 0.4,
    ) -> None:
        self.body = rome.CharacterController(position, radius=radius, plane_lock=True)
        self.speed = speed
        self.yaw = 0.0  # facing, updated from the travel direction
        # A visible avatar so you can see yourself in the follow / orbit views. A
        # sphere's world radius is ~0.577*scale (the mesh is unit-diagonal), so
        # scale it back up to the collision radius.
        self.node = rome.Node(mesh=rome.Mesh.sphere(), position=tuple(position),
                              scale=radius / 0.577, color=(0.92, 0.55, 0.28))
        self._sync()

    @property
    def position(self) -> tuple[float, float, float]:
        return self.body.position

    def _sync(self) -> None:
        self.node.position = tuple(self.body.position)
        self.node.rotation = (0.0, self.yaw, 0.0)

    def update(self, dt: float, input: rome.InputState, scene: rome.Scene,
               camera: rome.Camera) -> None:
        # Move in the camera's frame: forward is where it looks (flattened to the
        # ground), right is its screen-right. So W is always "into the screen".
        fwd, right = camera.ground_basis()
        f = (1.0 if input.down("w") else 0.0) - (1.0 if input.down("s") else 0.0)
        s = (1.0 if input.down("d") else 0.0) - (1.0 if input.down("a") else 0.0)
        move = (fwd[0] * f + right[0] * s, 0.0, fwd[2] * f + right[2] * s)
        mag = math.hypot(move[0], move[2])
        if mag > 1e-6:
            step = self.speed * dt / mag  # normalise so diagonals aren't faster
            move = (move[0] * step, 0.0, move[2] * step)
            self.yaw = math.atan2(-move[0], move[2])  # face the way we travel
        else:
            move = (0.0, 0.0, 0.0)
        # Hand the intended move to the controller; it slides us out of any solid.
        self.body.move(move, scene)
        self._sync()
'''

_CONFIG = """\
# __NAME__ configuration.

[game]
title = "__NAME__"

[render]
# "vulkan" (GPU window) or "ascii" (terminal). See: rome backends
backend = "__BACKEND__"

[window]
# For the vulkan backend these are pixels; for ascii, character columns/rows.
width = __WIDTH__
height = __HEIGHT__

[player]
# Starting position (x, y, z), camera field of view, move speed, first-person
# mouse-look sensitivity, and the collision radius (how close to a solid you get).
start = [0.0, 1.0, 0.0]
fov = 60.0
speed = 4.0
sensitivity = 0.0025
radius = 0.4

[camera]
# How the camera watches the player; main.py cycles follow/orbit/first with C.
# follow_offset is where the follow camera sits relative to the player;
# orbit_distance is how far the orbit view sits; turn_speed is the Q/E view-rotation
# rate (radians/second) in orbit mode; look_reach is how far the first-person
# crosshair picks (interact with what you look at, within this many units).
follow_offset = [0.0, 3.0, -7.0]
orbit_distance = 8.0
turn_speed = 2.0
look_reach = 6.0
"""

_README = """\
# __NAME__

A game built on [ROME](https://github.com/keaden-w-knight/ROME).

```bash
python main.py
```

## Controls

| | |
|---|---|
| **W/A/S/D** or **arrows** | move, relative to the camera (W = into the screen) |
| **Q / E** | rotate the view (orbit mode; and first-person, with the mouse) |
| **mouse** | look (first-person) |
| **C** | change camera: follow → orbit → first-person |
| **click the cube** | toggle it (GPU backend; aim with the cursor, or the crosshair in first person) |
| **Esc** | quit |

## Project layout

- `main.py` — entry point: loads config, builds the scene, picks the camera, runs the loop.
- `game/world.py` — builds the scene (meshes + lights + a clickable cube); loads `assets/`.
- `game/player.py` — the movable avatar (a `CharacterController`).
- `assets/` — drop `.obj` / `.glb` / `.gltf` models here (auto-loaded).
- `config/game.toml` — title, backend, window size, player and camera settings.

Switch renderer in `config/game.toml`: `backend = "vulkan"` (GPU window) or
`"ascii"` (terminal). Run `rome backends` to list them.

## Camera

The player and the camera are separate: `game/player.py` moves an avatar, and
`main.py` points a `rome.Camera` at it. Press **C** to cycle how it watches —
**follow**, **orbit**, and **first-person** (where the camera *is* the player) —
and notice each switch *eases* over rather than snapping.

Movement is always in the **camera's frame**: `game/player.py` reads
`camera.ground_basis()`, so W goes where the camera looks and D is its screen-right,
whichever mode you are in. The full set of modes, the no-jump switching, and the
first-person recipe are in **[docs/CAMERA.md](docs/CAMERA.md)**.

## Building a scene (`game/world.py`)

Everything lives on a `rome.Scene`. Add meshes with `scene.add(...)`, lights with
`scene.lights` (or `scene.add_light(...)`).

### Meshes

```python
scene.add(mesh, position=(x, y, z), rotation=(rx, ry, rz), scale=1.0, color=(r, g, b))
```

Built-in meshes, plus files:

| Mesh | |
|---|---|
| `rome.Mesh.cube()` | unit cube |
| `rome.Mesh.sphere(segments=32, rings=20)` | UV sphere |
| `rome.Mesh.plane()` | flat square facing up (+Y); scale it for a ground |
| `rome.Mesh.load("assets/model.obj")` | OBJ or glTF 2.0 (`.glb` / `.gltf`) |
| `rome.Mesh.from_arrays(positions, normals=None, indices=None)` | geometry you built yourself — numpy arrays or lists, flat or per-vertex; normals/indices optional |

`position` is world XYZ, `rotation` is Euler **radians** (applied Y→X→Z), `scale`
is uniform, `color` is linear RGB in 0..1 (GPU only; the terminal is grayscale).

### Lights (GPU backend)

```python
scene.lights = [
    rome.Light.directional(direction=(-0.4, -0.9, 0.3), color=(1, 1, 1), intensity=0.8),
    rome.Light.point(position=(2, 4, 3), color=(1, 0.9, 0.7), intensity=1.0, range=18),
    rome.Light.spot(position=(0, 6, 0), direction=(0, -1, 0), inner_angle=20, outer_angle=30),
]
scene.ambient = 0.14      # constant fill
scene.specular = 0.4      # highlight strength
scene.shininess = 32.0    # highlight tightness
```

| Light | What it is |
|---|---|
| `directional` | a sun — a direction, no position, no falloff |
| `point` | a bulb — a position, radiates all ways, distance falloff (`range`) |
| `spot` | a cone — position + direction + `inner_angle`/`outer_angle` (degrees) |

Up to 8 lights. The terminal (ASCII) backend ignores lights and uses its own
fixed shading.

## Player (`game/player.py`)

An FPS free-look camera: WASD/arrows move on the ground plane, the mouse turns
(yaw/pitch). `main.py` calls `app.set_mouse_look(True)` to capture the cursor on
the GPU backend. Edit `Player.update(...)` to change how movement feels, or
replace the class entirely for a different control scheme. Tune the start
position, FOV, speed, and mouse sensitivity in `config/game.toml` under
`[player]`.

## HUD overlay

`app.hud.add(mesh, x, y, size, rotation, color)` draws a mesh in screen space on
top of the 3D scene — `x`/`y` are 0..1 with (0,0) top-left. Good for markers,
reticles, or 3D icons. Both backends: the GPU draws it as an always-on-top pass,
the terminal composites it as glyphs over the frame.

## Events

Register listeners to react to input and frames without touching the loop:

```python
@app.on("key_down")
def on_key(event):
    if event.key == "space":
        ...
```

`main.py` ships a Space-to-toggle-a-HUD-marker example. See **[docs/EVENTS.md](docs/EVENTS.md)**
for the full event list and keep it updated as you add your own.

## Collision

Opt a node in with `collision=True` and give it `layers`; two nodes are only
tested when they **share a layer** (so bullets-vs-enemies never costs you a
walls-vs-walls check). Pick a bound per object with `collision_shape`:

```python
player = scene.add(rome.Mesh.sphere(), collision=True, collision_shape="sphere",
                   layers=("player",))
pickup = scene.add(rome.Mesh.cube(), collision=True, layers=("player", "items"))
```

| Field | Meaning |
|---|---|
| `collision` | `False` by default; `True` to take part in collision tests |
| `collision_shape` | `"aabb"` (box, the default) or `"sphere"` |
| `layers` | any hashables; only nodes sharing one are tested (default `(0,)`) |
| `visible` | `False` hides a node from drawing — **it still collides** |

Listen on the **node itself** (not `app`): `collision` fires once when two nodes
begin overlapping, `collision_exit` once when they separate. The event carries
`node` (the one you attached to), `other` (what it hit), and `others` (everything
it overlaps this frame).

```python
pickup.on("collision", lambda e: e.node.collect() if e.other is player else None)
enemy.on("collision_exit", lambda e, hud: hud.clear(), app.hud)  # event + "this"
```

### Physics response (solid bodies)

Events tell you a hit *happened*; mark a node `solid=True` and it's also **pushed
apart** from other solids and exchanges momentum. Solid movers are driven by
`velocity` (the engine integrates it each tick, plus `app.physics.gravity`), so
you set velocity instead of position for them. A `static_body` is solid but never
moves (walls, floors) — movers bounce off it correctly.

```python
app.physics.gravity = (0.0, -9.8, 0.0)

floor = scene.add(rome.Mesh.cube(), position=(0,-3,0), scale=6.0,
                  collision=True, solid=True, static_body=True)
ball  = scene.add(rome.Mesh.sphere(), position=(0,5,0), collision_shape="sphere",
                  collision=True, solid=True, velocity=(2,0,0),
                  mass=1.0, restitution=0.7, friction=0.3)  # bouncy, a bit grippy
```

| Field | Meaning |
|---|---|
| `solid` | push apart + momentum (needs `collision=True` to also fire events) |
| `static_body` | solid but immovable — infinite mass (walls, floors) |
| `velocity` | `(x,y,z)` per second; integrated each tick for solid movers |
| `angular_velocity` | Euler `(x,y,z)` rad/sec; off-centre hits spin a body up |
| `mass` | heavier bodies shove lighter ones more (ignored for a static body) |
| `restitution` | bounciness `0` (dead stop) .. `1` (full bounce) |
| `friction` | tangential friction `0`..`1` (slows sliding along a surface) |
| `angular_damping` | per-second spin decay (`0` spins forever) |

An off-centre impact imparts spin, and `angular_velocity` tumbles a body on its
own. Spin is integrated as a quaternion (exact for any axis — a body tumbling
about a diagonal returns cleanly after a full turn) and written back to the Euler
`rotation` the renderers read. The inertia is a **scalar** approximation (sphere
vs box), and the only residual limit is gimbal lock in the Euler *representation*
near pitch ±90° — plenty for game tumbling, short of a rigid-body reference.

Tune the solver on `app.physics`: `gravity`, `solver_iterations` (stiffer stacks),
`position_correction`/`slop` (how hard penetration is pushed out), `max_dt` (caps
the step), and `ccd`/`max_substeps` (continuous collision so a fast body can't jump
through a thin wall: a sphere is **swept** to its exact first point of contact,
anything else is substepped; on by default, idle until something moves fast). A
**non-solid** collider is a pure *trigger* — it fires events but never pushes.

Resting bodies **sleep** (`sleeping`, `sleep_linear`/`sleep_angular`/`sleep_time`):
a solid mover that stays still long enough is frozen — skipped by the solver, so a
settled pile costs nothing and stops jittering — until a moving body touches it.
Sleep propagates by island: a hit on one body in a resting stack wakes the whole
stack. `node.awake` reads (or forces) the state; it's `False` while asleep.

The player (`game/player.py`) is a `rome.CharacterController` rather than a dynamic
body: a kinematic sphere that slides along solids. Move it with `body.move(delta,
scene)` — it sweeps each move to its exact first contact, so even one big step
can't tunnel a wall. That's the right tool for a character; dynamic solids are for
props, projectiles and debris.
"""

_EVENTS_DOC = """\
# Events in __NAME__

ROME fires events every frame; register listeners to react — the place to change
how the player interacts with the scene without touching the loop.

```python
@app.on("key_down")
def on_key(event):
    if event.key == "space":
        ...  # event.app gives you the scene, camera, hud, player, etc.
```

Listeners are just callables — a **lambda** works, no named function needed.
Modelled on JS `addEventListener`: the listener gets the **event** by default, and
if you pass a value as the 3rd argument to `on(...)` it's handed to the listener
as a second parameter (a "this"/context), so a lambda can carry state inline:

```python
app.on("key_down", lambda e: e.app.close())                 # event only
app.on("key_down", lambda e, player: player.jump(), player)  # event + "this"
```

Remove a listener with `app.events.off("update", fn)`.

## Built-in event types

| Type         | Fired when                      | Fields           |
|--------------|---------------------------------|------------------|
| `update`     | every frame                     | `dt`             |
| `key_down`   | a key is pressed this frame     | `key`            |
| `key_up`     | a key is released               | `key`            |
| `mouse_move` | the mouse moved (GPU backend)   | `dx`, `dy`       |
| `quit`       | the app is closing              | —                |

The app also fires the mouse interaction events (`mouse_down`/`mouse_up`/`click`
and `mouse_enter`/`mouse_leave`/`mouse_over`) — see **Mouse interaction** below.

Every event also carries `app` (reach the scene / camera / hud) and `input` (the
current `InputState`). Key names: lowercase letters, `escape`, `space`, `enter`;
arrow keys report as `w`/`a`/`s`/`d`.

## Node (collision) events

These fire on a **node**, registered with `node.on(...)` rather than `app.on(...)`,
once per frame the state changes (see the Collision section of the README):

| Type             | Fired when                          | Fields                   |
|------------------|-------------------------------------|--------------------------|
| `collision`      | two nodes begin overlapping         | `node`, `other`, `others`|
| `collision_exit` | two overlapping nodes separate      | `node`, `other`, `others`|

`node` is the node the listener is on, `other` is the collider, and `others` is
every node it overlaps this frame. Same lambda / optional-`this` shape as above.

## Mouse interaction (hover / click)

GPU backend. Mark a node `interactive=True` (or just give it one of these
listeners) and ROME casts a ray from the camera each frame, firing on the node it
hits. The app fires the same button/hover events too, with `node` set (or `None`
for empty space), for a single global handler.

**The ray follows the cursor when there is one, and the crosshair when there is
not.** In follow / orbit (cursor free) it goes through the pointer. In first
person — mouse-look captured, so no pointer — it goes down the camera's **view
vector**, so you interact with whatever you are looking at, within
`app.look_pick_range` (the reach; default unlimited). Set `app.look_pick = False`
to switch the first-person crosshair off.

| Type          | Fired when                                | Fields                 |
|---------------|-------------------------------------------|------------------------|
| `mouse_enter` | the aim moves onto a node                 | `node`, `x`, `y`       |
| `mouse_leave` | the aim moves off a node                  | `node`, `x`, `y`       |
| `mouse_over`  | every frame the aim is on a node          | `node`, `x`, `y`       |
| `mouse_down`  | a button goes down on the aimed node      | `node`, `button`       |
| `mouse_up`    | a button is released on the aimed node    | `node`, `button`       |
| `click`       | down and up on the *same* node            | `node`, `button`       |

`button` is `"left"` / `"middle"` / `"right"`; `x`/`y` is the cursor in pixels
(`None` in first person — the aim is the crosshair, not a pointer).

```python
box = scene.add(rome.Mesh.cube(), interactive=True)
box.on("mouse_enter", lambda e: setattr(e.node, "color", (1, 1, 0.3)))
box.on("mouse_leave", lambda e: setattr(e.node, "color", (0.6, 0.6, 0.6)))
box.on("click", lambda e: print("clicked", e.button))
app.on("mouse_down", lambda e: None if e.node else print("clicked empty space"))
```

Also on the frame's `InputState`: `input.mouse_x/-y` (pixels), `input.mouse_nx/-ny`
(0..1, `None` with no pointer), `input.mouse_down("left")`, `input.mouse_clicked(...)`.
`rome.pick(scene, camera, nx, ny, aspect)` casts through a cursor directly;
`rome.pick_along_view(scene, camera, max_distance)` casts down the view vector.

## Your game's events

As you add your own interactions, list them here so they stay documented:

| Type | What it does |
|------|--------------|
| `space` (key_down) | toggles a HUD marker (the starter example in `main.py`) |
"""

_CAMERA_DOC = """\
# Camera

A `rome.Camera` always exposes the four things every backend reads — `position`,
`target`, `up`, `fov` — and on top of them a **mode** that recomputes them each
frame. `App` calls `camera.update(app)` just before drawing, so follow / orbit /
glide / controllable all reflect this frame's movement and input before anything
is drawn. The starter (`main.py`) cycles follow → orbit → first-person with the
**C** key.

## Modes

| Mode | What it does |
|------|--------------|
| `manual` | you set `position` / `target` yourself (the default — a plain `rome.Camera(...)`) |
| `fixed` | a frozen viewpoint |
| `controllable` | free-look you drive (mouse + WASD); free-fly, or collide via a `CharacterController` |
| `follow` | trails a node third-person, eased |
| `orbit` | circles a point or node — auto-spin and/or input-driven |
| `glide` | moves along a waypoint path (orbit is the circular special case) |
| `plane` | frames an orientable rectangle and pans it with the cursor |

```python
import rome

cam = rome.Camera.fixed(position=(8, 6, -8), target=(0, 1, 0))
cam = rome.Camera.controllable(position=(0, 1.6, -6), fov=60)      # mouse + WASD free-look
cam = rome.Camera.controllable(body=player.body)                  #   …collide via a controller
cam = rome.Camera.follow(player.node, offset=(0, 3, -6), stiffness=8)
cam = rome.Camera.orbit(center=player.node, dist=6, pitch=0.5, speed=0.3)
cam = rome.Camera.glide([(0, 2, -8), (6, 2, 0), (0, 2, 8), (-6, 2, 0)],
                        duration=12, loop=True, look="tangent")
cam = rome.Camera.plane(center=(0, 1, 0), size=(16, 9), zoom=2)    # scan a rectangle with the mouse

app = rome.App(scene=scene, camera=cam)
```

`follow` / `orbit` / `fixed` take a point, a **node** (anything with `.position`),
or a zero-argument callable — so the camera tracks a thing that is still moving.
`glide`'s `look` is `"tangent"` (face the way you travel) or a point/node to watch.

## Switching without a jump

Call `to_fixed()` / `to_controllable()` / `to_follow()` / `to_orbit()` / `to_glide()`
(or `set_mode(name, ...)`) to change mode at runtime. It never snaps:

- the new mode is **seeded** from the current view (switching to `controllable`
  keeps your current aim; to `orbit`, your current distance and angle), and
- an optional **blend** eases from the old view to the new over `blend` seconds
  (default 0.3) — this is what smooths a `fixed → glide` hand-off, where the path
  need not pass through where you were.

```python
cam.to_orbit(center=player.node, dist=8, speed=0.4, blend=0.6)   # eased
cam.to_follow(player.node, blend=0.0)                            # instant (still seeded)
```

`cam.shake(amplitude, duration)` layers a decaying jitter on top of any mode — for
a hit, an explosion, a landing.

## The plane mode: scan a rectangle with the cursor

`Camera.plane` frames an **orientable rectangle** head-on and pans across it as you
move the mouse — a map, a board, a photo, an inspection view. You give the plane a
`center`, a `size` (width × height in world units), a `normal` it faces and an
in-plane `up`; `zoom` sets how much is on screen.

```python
cam = rome.Camera.plane(center=(0, 1, 0), size=(16, 9), normal=(0, 0, -1),
                        up=(0, 1, 0), zoom=2.0, stiffness=8.0)
```

The visible rectangle (the "screen") is `size / zoom`, so `zoom=1` shows the whole
plane with no room to pan and larger zooms show less and pan further. The cursor's
spot in the viewport maps to where that screen sits in the plane — centre the cursor
to centre the view, push it into a corner to pan there — **clamped to the plane's
edges**, so the view never slides off the rectangle. `stiffness` eases the pan
(`0` snaps straight to the cursor). For a 1:1 map make the plane your viewport's
aspect (`width / height`); otherwise the vertical extent is framed and the
horizontal follows the aspect. With no pointer (a terminal) it holds where it was.

## Moving relative to the camera

A player should move the way the camera faces, whatever mode it is in — pressing
*forward* goes where you are looking, not along a world axis — so that switching
follow → orbit → first-person never flips the controls. Ask the camera for its
**ground basis**: the forward and right directions flattened onto the ground
plane (y = 0, so looking down a slope never slows you):

```python
fwd, right = camera.ground_basis()
move = (fwd[0] * forward_input + right[0] * strafe_input,
        0.0,
        fwd[2] * forward_input + right[2] * strafe_input)
player.body.move(normalize(move) * speed * dt, scene)
```

`camera.forward()` is the unflattened aim (a full 3-D direction) when you want it.
Keeping movement in the Player and *reading* the camera this way means the two
never fight: in first-person the camera sits on the body (below) and the Player
still does the moving.

## Rotating the view: `turn()`

`camera.turn(dyaw, dpitch=0.0)` rotates an `orbit` or `controllable` camera by a
delta, pitch clamped so it never flips over. The starter uses it two ways: **Q / E**
spin the orbit camera, and a first-person camera reads the mouse itself. Because
both modes carry the same `yaw` / `pitch`, one call steers either.

## First-person — the camera *is* the player

`controllable` with a `body=` is the first-person mode: the camera rides the
collision body and looks where the mouse points.

```python
cam = rome.Camera.controllable(body=player.body, fov=70, move_speed=0.0)
app.set_mouse_look(True)      # capture the cursor for aiming
player.node.visible = False   # you are inside the avatar — hide it
```

Pass `move_speed=0.0` so the camera only *looks* (yaw / pitch) and the Player
keeps doing the moving through its ground basis — otherwise both would move the
body and it would travel twice as fast. Omit `body=` for a free-fly camera that
moves itself. Giving `position=` to `to_controllable()` at runtime places the
body there; leaving it off seats the camera on wherever the body already is,
**without teleporting the player** — which is what makes a live switch into
first-person seamless.

Mouse-look captures the cursor, so there is no pointer — but **picking still
works**: it follows the crosshair (the view vector) instead, firing hover / click
on whatever you look at within `app.look_pick_range`. The starter keeps its
clickable cube live in first person this way. See **Mouse interaction** in
[docs/EVENTS.md](docs/EVENTS.md).
"""

_GITIGNORE = """\
__pycache__/
*.py[cod]
.venv/
venv/
"""

_ASSETS_README = "Drop .obj models and other assets here; world.py loads *.obj automatically.\n"


def _write(path: Path, text: str, name: str, backend: str, width: int, height: int) -> None:
    text = (
        text.replace("__NAME__", name)
        .replace("__BACKEND__", backend)
        .replace("__WIDTH__", str(width))
        .replace("__HEIGHT__", str(height))
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def cmd_new(args: argparse.Namespace) -> int:
    name = args.name or input("Project name: ").strip()
    if not name:
        print("a project name is required", file=sys.stderr)
        return 2

    backend = args.backend
    if backend not in available_backends() and backend != DEFAULT_BACKEND:
        print(f"warning: unknown backend {backend!r}; using it anyway", file=sys.stderr)

    # Sensible window defaults per backend: pixels for vulkan, a grid for ascii.
    if args.width and args.height:
        width, height = args.width, args.height
    elif backend == "ascii":
        width, height = 100, 40
    else:
        width, height = 1280, 720

    root = Path(args.into or ".") / name
    if root.exists() and any(root.iterdir()):
        print(f"{root} already exists and is not empty", file=sys.stderr)
        return 1

    files = {
        "main.py": _MAIN,
        "game/__init__.py": "",
        "game/world.py": _WORLD,
        "game/player.py": _PLAYER,
        "config/game.toml": _CONFIG,
        "assets/README.md": _ASSETS_README,
        "docs/EVENTS.md": _EVENTS_DOC,
        "docs/CAMERA.md": _CAMERA_DOC,
        "README.md": _README,
        ".gitignore": _GITIGNORE,
    }
    for rel, text in files.items():
        _write(root / rel, text, name, backend, width, height)

    print(f"Created {root}")
    print("  cd", name)
    print("  python main.py")
    if backend == "ascii":
        print("  (needs the 'three-ascii' package: pip install three-ascii)")
    return 0


def cmd_backends(_args: argparse.Namespace) -> int:
    names = available_backends()
    print("Available backends:" if names else "No backends available.")
    for n in names:
        mark = "  (default)" if n == DEFAULT_BACKEND else ""
        print(f"  - {n}{mark}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="rome", description="ROME — 3D framework & scaffolder")
    sub = parser.add_subparsers(dest="command", required=True)

    p_new = sub.add_parser("new", help="scaffold a new game project")
    p_new.add_argument("name", nargs="?", help="project name (prompted if omitted)")
    p_new.add_argument("--backend", default=DEFAULT_BACKEND, help="vulkan | ascii | <plugin>")
    p_new.add_argument("--into", help="parent directory to create the project in")
    p_new.add_argument("--width", type=int, help="window width / columns")
    p_new.add_argument("--height", type=int, help="window height / rows")
    p_new.set_defaults(func=cmd_new)

    p_backends = sub.add_parser("backends", help="list available render backends")
    p_backends.set_defaults(func=cmd_backends)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
