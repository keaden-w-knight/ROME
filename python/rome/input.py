"""Input, surfaced uniformly to the game regardless of backend.

A backend fills an ``InputState`` each frame. `held` is every key currently
down; `pressed` is the keys that went down *this* frame (edge). Letter keys are
lowercase single characters; a few named keys are spelled out ("escape").
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class InputState:
    held: frozenset[str] = field(default_factory=frozenset)
    pressed: frozenset[str] = field(default_factory=frozenset)
    mouse_dx: float = 0.0  # relative mouse motion this frame (GPU backend)
    mouse_dy: float = 0.0
    # Absolute cursor, for picking / UI (GPU backend, cursor not captured for
    # mouse-look). pixel position, plus the same normalised to 0..1 across the
    # window (top-left origin). mouse_nx is None when there is no pointer this
    # frame — the terminal, or while mouse-look has the cursor captured.
    mouse_x: float = 0.0
    mouse_y: float = 0.0
    mouse_nx: float | None = None
    mouse_ny: float | None = None
    # Mouse buttons: held this frame, went down this frame, released this frame.
    # Names are "left" / "middle" / "right".
    mouse_buttons: frozenset[str] = field(default_factory=frozenset)
    mouse_pressed: frozenset[str] = field(default_factory=frozenset)
    mouse_released: frozenset[str] = field(default_factory=frozenset)

    @classmethod
    def empty(cls) -> "InputState":
        return cls(frozenset(), frozenset())

    def down(self, key: str) -> bool:
        """Is `key` currently held?"""
        return key in self.held

    def just_pressed(self, key: str) -> bool:
        """Did `key` go down this frame?"""
        return key in self.pressed

    def mouse_down(self, button: str = "left") -> bool:
        """Is a mouse button currently held?"""
        return button in self.mouse_buttons

    def mouse_clicked(self, button: str = "left") -> bool:
        """Did a mouse button go down this frame (press edge)?"""
        return button in self.mouse_pressed

    def mouse_released_(self, button: str = "left") -> bool:
        """Was a mouse button released this frame (release edge)?"""
        return button in self.mouse_released

    @property
    def has_pointer(self) -> bool:
        """Whether an absolute cursor position is available this frame."""
        return self.mouse_nx is not None
