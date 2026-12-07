#pragma once

#include <cstdint>
#include <memory>
#include <string>
#include <tuple>
#include <utility>
#include <vector>

#include "rome/types.hpp"
#include "rome/window.hpp"

namespace rome {

namespace gfx {
class Context;
class Swapchain;
class Renderer;
}  // namespace gfx

struct AppConfig {
    WindowConfig window{};
    bool vsync = true;
    /// Vulkan validation layers. Costly, so default to off and let debug
    /// builds or the caller turn them on deliberately.
    bool validation = false;
    Color clear_color{0.05F, 0.05F, 0.08F, 1.0F};
};

/// Window, Vulkan device and render loop behind one handle.
///
/// The loop is exposed two ways: run() drives it to completion, and tick()
/// steps it once so a caller (notably Python) can own the loop instead.
class App {
public:
    explicit App(const AppConfig& config = {});
    ~App();

    App(const App&) = delete;
    App& operator=(const App&) = delete;
    App(App&&) = delete;
    App& operator=(App&&) = delete;

    /// Processes events and draws one frame. Returns false once the window
    /// has been closed, which makes it directly usable as a while condition.
    bool tick();

    /// Runs tick() until the window closes.
    void run();

    /// Uploads a mesh to the GPU and returns a handle for drawing it later.
    /// `positions` and `normals` are flat xyz triples (same vertex count);
    /// `indices` is a triangle list. Upload once, draw many times.
    std::uint64_t upload_mesh(const std::vector<float>& positions,
                              const std::vector<float>& normals,
                              const std::vector<std::uint32_t>& indices);

    /// Processes events and draws one frame of a scene: each instance's mesh,
    /// lit and depth-tested, seen through `camera`. Returns false once the window
    /// has been closed, so it reads as a while condition like tick().
    bool render_scene(const std::vector<MeshInstance>& instances, const CameraParams& camera,
                      const std::vector<Light>& lights, const ShadingParams& shading,
                      const std::vector<HudItem>& hud);

    /// Renders a scene to an off-screen image (no window needed) and returns its
    /// pixels as RGBA8, width*height*4 bytes, top row first.
    std::vector<std::uint8_t> render_to_image(std::uint32_t width, std::uint32_t height,
                                              const std::vector<MeshInstance>& instances,
                                              const CameraParams& camera,
                                              const std::vector<Light>& lights,
                                              const ShadingParams& shading,
                                              const std::vector<HudItem>& hud);

    /// Set the window title (e.g. an FPS readout).
    void set_title(const std::string& title) {
        window_.set_title(title);
    }

    /// Keys currently held down (see Window::keys_held for the naming).
    [[nodiscard]] std::vector<std::string> keys_held() const;

    /// Keys pressed since the previous call, then cleared.
    std::vector<std::string> take_pressed_keys();

    /// Capture the cursor and report motion as deltas, for mouse-look.
    void set_mouse_look(bool enabled) {
        window_.set_relative_mouse(enabled);
    }

    /// Mouse motion (dx, dy) since the previous call, then reset.
    std::pair<float, float> mouse_delta() {
        return window_.take_mouse_delta();
    }

    /// Cursor position: (x, y) logical, plus (nx, ny) normalised 0..1, for picking.
    [[nodiscard]] std::tuple<float, float, float, float> mouse_position() const {
        return window_.mouse_position();
    }

    /// Mouse buttons held, and the press / release edges since the previous call.
    [[nodiscard]] std::vector<std::string> mouse_buttons_held() const {
        return window_.mouse_buttons_held();
    }
    std::vector<std::string> take_mouse_buttons_pressed() {
        return window_.take_mouse_buttons_pressed();
    }
    std::vector<std::string> take_mouse_buttons_released() {
        return window_.take_mouse_buttons_released();
    }

    void close() {
        window_.request_close();
    }

    [[nodiscard]] bool is_running() const {
        return !window_.should_close();
    }

    [[nodiscard]] Extent2D size() const {
        return window_.framebuffer_size();
    }

    [[nodiscard]] const std::string& gpu_name() const {
        return gpu_name_;
    }

    void set_clear_color(Color color) {
        clear_color_ = color;
    }

    [[nodiscard]] Color clear_color() const {
        return clear_color_;
    }

    /// Seconds since the App was constructed.
    [[nodiscard]] double elapsed() const;

    /// Seconds between the two most recent ticks.
    [[nodiscard]] double delta_time() const {
        return delta_time_;
    }

    [[nodiscard]] double fps() const;

    [[nodiscard]] std::uint64_t frame_count() const {
        return frame_count_;
    }

private:
    void update_timing();

    Window window_;
    // Held by pointer so the Vulkan headers stay out of this one.
    std::unique_ptr<gfx::Context> context_;
    std::unique_ptr<gfx::Swapchain> swapchain_;
    std::unique_ptr<gfx::Renderer> renderer_;

    std::string gpu_name_;
    Color clear_color_{};
    std::uint64_t start_ticks_ = 0;
    std::uint64_t last_ticks_ = 0;
    double delta_time_ = 0.0;
    std::uint64_t frame_count_ = 0;
};

}  // namespace rome
