# ROME

A **renderer-agnostic 3D framework** you drive from Python, plus a scaffolder
that generates game projects. You build a scene and own your loop; a **backend**
draws it — the GPU (**Vulkan**) by default, or the terminal (**ASCII**, via
[3-ASCII](https://github.com/keaden-w-knight/3-ASCII)). The same game runs on
either, and new backends can ship as plugins.

```python
import rome

scene = rome.Scene()
scene.add(rome.Mesh.sphere(), position=(0, 0, 0))
cam = rome.Camera.orbit(yaw=0.6, pitch=0.4, dist=6)

app = rome.App(scene=scene, camera=cam, backend="ascii")   # or "vulkan"
app.run(lambda a: a.close() if a.input.down("escape") else None)
```

Start a new project with the scaffolder:

```bash
rome new mygame            # prompts for the rest; --backend vulkan|ascii
cd mygame && python main.py
```

It generates `main.py`, a `game/` package (scene + player control), `assets/`,
and `config/game.toml` — editable starter code that owns the gameplay and calls
ROME to render.

Aimed at the overlap between pygame (own your loop, stay out of the way) and
Babylon.js (scenes, meshes, cameras).

## Status

- **Framework, ASCII backend, and scaffolder: working.** `import rome` is pure
  Python (no GPU needed); the ASCII backend renders full scenes today; `rome new`
  scaffolds a runnable project.
- **Vulkan backend: window + device + cleared frame.** It opens a real Vulkan
  1.3 window and runs the loop, but **does not draw meshes yet** — the native
  scene-graph, camera, and mesh rendering are on the [Roadmap](#roadmap). It is
  the *default* backend; use `backend="ascii"` to see scenes while that lands.

## Layout

```
python/rome/      The framework (pure Python)
  scene.py        Scene, Node, Mesh — the backend-agnostic model
  camera.py       Camera: modes (fixed/controllable/follow/orbit/glide)
  picking.py      Mouse picking — camera ray vs node bounds
  input.py        InputState, surfaced uniformly
  app.py          App: the loop (tick/draw/run), owns the backend
  backends/       Backend interface + registry (plugin-discoverable)
    vulkan.py     Default: wraps the native _rome extension
    ascii.py      Renders scenes via the three_ascii engine
  cli.py          `rome new` scaffolder
python/bindings.cpp  nanobind module (_rome) — the Vulkan backend's native side
include/rome/     Public C++ headers (App, Window, types)
  gfx/            Vulkan internals: context, swapchain, renderer
src/rome/         C++ implementations
shaders/          GLSL, compiled to SPIR-V and embedded into the binary
examples/         hello_triangle in both C++ and Python
tests/            CTest suite (no GPU or window required)
cmake/            Dependency fetching and the shader build rule
scripts/          dev-shell.ps1 — the MSVC build environment
```

`rome_core` holds all the logic; the C++ example and the Python extension are
both thin shells over the same library, so nothing is reachable from one and
not the other.

## Camera

A `Camera` exposes `position` / `target` / `up` / `fov` (what every backend reads)
and a **mode** that recomputes them each frame — `App` calls `camera.update(app)`
just before drawing, so follow/orbit/glide/controllable track this frame's motion.

```python
rome.Camera.fixed(position=(8, 6, -8), target=(0, 1, 0))      # a frozen viewpoint
rome.Camera.controllable(position=(0, 1.6, -6), fov=60)        # mouse + WASD free-look
rome.Camera.controllable(body=player_body)                     #   …or collide via a controller
rome.Camera.follow(player, offset=(0, 3, -6), stiffness=8)     # eased third-person
rome.Camera.orbit(center=player, dist=6, speed=0.3)            # circle a point/node
rome.Camera.glide([(0,2,-8),(6,2,0),(0,2,8)], duration=12)     # Catmull-Rom path (orbit's general case)
rome.Camera.plane(center=(0,1,0), size=(16,9), zoom=2)         # pan a framed rectangle with the cursor
```

| Mode | What it does |
|------|--------------|
| `manual` | you set `position`/`target` yourself — the default, unchanged behaviour |
| `fixed` | a frozen viewpoint (`position` + `target`, or `position` + `look` direction) |
| `controllable` | free-look you drive (mouse + WASD); free-fly, or `body=` a `CharacterController` to collide and slide |
| `follow` | trails a node third-person, eased (`stiffness`), with positional + look offsets |
| `orbit` | circles a point or node — `speed` to auto-spin, `input_control` to drag |
| `glide` | moves along a waypoint path; `look="tangent"` or a point to watch; `loop` closes it |
| `plane` | frames an orientable rectangle and pans it with the cursor — `zoom` sets how much shows, the pan clamps to the edges (a map, a board, a photo to scan) |

**Switching never snaps.** `cam.to_follow(...)` / `to_orbit(...)` / `to_fixed(...)`
/ `to_controllable(...)` / `to_glide(...)` / `to_plane(...)` (or `set_mode(name, …)`) seed the new
mode from the current view and ease in over `blend` seconds (default 0.3) — so a
`fixed → glide` hand-off glides over instead of cutting. `cam.shake(amp, dur)`
layers a decaying jitter on any mode.

**Move relative to the camera.** `cam.ground_basis()` returns the forward/right
directions flattened onto the ground, so a player presses *forward* toward wherever
the camera looks — the controls stay put across a follow → orbit → first-person
switch. `cam.forward()` is the full 3-D aim; `cam.turn(dyaw, dpitch)` rotates an
`orbit` or `controllable` view (pitch clamped). First-person is
`controllable(body=player.body, move_speed=0.0)`: the camera rides the body and
only looks, while the player keeps moving it — so the camera *is* the player.

## Mouse picking

Mark a node `interactive=True` (or just give it a mouse listener) and ROME casts a
ray from the camera each frame, firing events on the node it hits — `mouse_enter` /
`mouse_leave` / `mouse_over`, `mouse_down` / `mouse_up`, and `click` (down and up on
the same node). The app fires them too, with `node` set (or `None` for empty space).
GPU backend.

```python
box = scene.add(rome.Mesh.cube(), interactive=True)
box.on("mouse_enter", lambda e: setattr(e.node, "color", (1, 1, 0.3)))
box.on("click", lambda e: print("clicked", e.button))      # "left"/"middle"/"right"
```

**The ray follows the cursor, or the crosshair in first person.** With a pointer
(follow / orbit) it goes through the cursor; with the cursor captured for mouse-look
it goes down the camera's **view vector**, so you interact with whatever you look at,
within `app.look_pick_range` (the reach — `app.look_pick = False` turns it off).
`rome.pick(scene, camera, nx, ny, aspect)` casts through a cursor directly and
`rome.pick_along_view(scene, camera, max_distance)` down the view vector; the frame's
`InputState` carries `mouse_x/y`, `mouse_nx/ny` and `mouse_down(button)`.

## Toolchain

| Component  | Version     | Notes                                     |
|------------|-------------|-------------------------------------------|
| MSVC       | 19.44.35228 | VS 2022 Build Tools, x64                  |
| Vulkan SDK | 1.4.341.1   | `glslc`, validation layers                |
| CMake      | 4.3.2       | Ninja generator                           |
| Python     | 3.13.14     | python.org, MSVC/UCRT-built               |

Fetched at configure time, no package manager needed:

| Library  | Version        | Role                                |
|----------|----------------|-------------------------------------|
| SDL3     | 3.4.14         | Window, events, input               |
| nanobind | 2.15.0         | C++ ↔ Python bindings               |
| vk-bootstrap | 1.4.341    | Instance/device/swapchain selection |
| VMA      | 3.4.0          | GPU memory allocation               |
| GLM      | 1.0.3          | Vector and matrix maths             |

vk-bootstrap is pinned to the same version as the installed Vulkan SDK; a
newer one can reference structs the SDK headers do not have yet.

## Build

Everything runs through `scripts/dev-shell.ps1`, which imports the MSVC
environment. It is needed because the Ninja generator expects `cl.exe` and the
Windows SDK to already be on `PATH`.

```powershell
# Configure the current shell, then work normally
. .\scripts\dev-shell.ps1
cmake --preset msvc-debug
cmake --build --preset msvc-debug
ctest --preset msvc-debug

# Or run a single command in a configured sub-shell
.\scripts\dev-shell.ps1 -Run "cmake --build --preset msvc-debug"
```

Presets: `msvc-debug`, `msvc-release` (warnings are errors),
`msvc-relwithdebinfo`. Each configures into `build/<preset>/`, with binaries
in `build/<preset>/bin/`.

Run the demos:

```powershell
.\build\msvc-debug\bin\hello_triangle.exe

$env:PYTHONPATH = "$PWD\build\msvc-debug\bin"
python examples\hello_triangle.py
```

Build an installable wheel:

```powershell
.\scripts\dev-shell.ps1 -Run "python -m pip wheel . -w dist --no-deps"
```

## In VS Code

- **Ctrl+Shift+B** — build the debug preset
- **F5** — debug the C++ demo, the tests, or the Python demo (pick from the
  dropdown). `C++: attach to python.exe` puts native breakpoints under a
  running Python script.
- **Test Explorer** — runs both CTest tests
- New terminals open in the `ROME dev (MSVC)` profile, already in the build
  environment
- IntelliSense flags come from CMake Tools, so they track `CMakeLists.txt`;
  `clang-format` runs on save

## Design notes

**Vulkan 1.3 core, no legacy scaffolding.** Dynamic rendering means there is
no `VkRenderPass` and no `VkFramebuffer` to keep in step with the swapchain;
synchronization2 supplies the barrier and submit forms. Both are required
device features, so the GPU selection rejects anything older.

**Shaders are embedded, not loaded.** `glslc -mfmt=c` emits SPIR-V as a C
initialiser list at build time, which gets compiled into the binary. A Python
extension is imported from wherever site-packages happens to be, and hunting
for loose `.spv` files at runtime is a reliable source of bugs.

**Presentation semaphores are per swapchain image**, not per frame-in-flight.
A semaphore signalled for presentation stays in use until that specific image
is reacquired, which does not follow the frame-in-flight cycle — sharing them
is a subtle and intermittent source of validation errors.

**MSVC, not MinGW.** The python.org interpreters are MSVC/UCRT-built. MSYS2's
GCC links `msvcrt.dll` instead, and building a CPython extension across that
mismatch is unsupported — no Windows wheel on PyPI is made that way.

## Gotchas on this machine

**`python` on `PATH` is the wrong one.** MSYS2 ships a Python 3.14 that
arrived as a `gdb` dependency, and `C:\msys64\mingw64\bin` sits first on
`PATH`, so a bare `python` resolves to it rather than your python.org 3.13.
It cannot simply be removed — gdb's STL pretty-printers depend on it.
`scripts/dev-shell.ps1` drops MSYS2 from `PATH` and pins the interpreter, so
anything run through it is unaffected. Outside it, prefer `py -3.13`.

**`import rome` needs the DLL directory.** Since Python 3.8, Windows no
longer searches `PATH` for a module's dependencies. `rome/__init__.py` calls
`os.add_dll_directory` on the package directory so the co-located `SDL3.dll`
resolves.

## Roadmap

The current API is deliberately small; the pieces below are what turn it into
the library described at the top.

- [ ] Vertex and index buffers via VMA, with zero-copy numpy interop
- [x] Camera modes: fixed, controllable (fly/collide), follow, orbit, glide — with no-jump switching
- [ ] Transforms and a scene graph
- [ ] Depth buffer and depth testing
- [ ] Mesh primitives (cube, sphere, plane, grid) and glTF loading
- [ ] Materials and basic PBR lighting
- [x] Input events surfaced to Python (keyboard + mouse; gamepad still to come)
- [x] Mouse picking: hover / click / mouse_down / mouse_up events on nodes
- [ ] Offscreen rendering to a numpy array, for notebooks and tests
