"""Draws a depth frame as a coloured point cloud into an off-screen image."""

from __future__ import annotations

import math
from dataclasses import dataclass, replace

import moderngl
import numpy as np

from .source import Frame
from .view import OrbitView

VERTEX = """
#version 330
uniform usampler2D depth_map;
uniform sampler2D color_map;
uniform mat4 view;
uniform mat4 proj;
uniform vec4 intrinsics;    // fx, fy, cx, cy
uniform vec2 depth_range;   // metres
uniform float edge_limit;   // largest relative depth step to a neighbour
uniform float point_scale;
uniform float half_height;  // output pixels
uniform bool hologram;
uniform vec3 tint;
uniform float tint_amount;  // 0 keeps the real colours, 1 is all tint
uniform float scan_lines;   // 0 to 1
uniform float glitch;       // 0 to 1
uniform float time;         // seconds
out vec3 color;

float step_down(float value, float limit) { return value < limit ? 1.0 : 0.0; }

float depth_at(ivec2 p) {
    ivec2 last = textureSize(depth_map, 0) - 1;
    return float(texelFetch(depth_map, clamp(p, ivec2(0), last), 0).r) * 0.001;
}

float random(float n) { return fract(sin(n * 127.1) * 43758.5453); }

// Slope to the neighbours, ignoring any without depth. Large where the surface turns away.
vec2 slope_at(ivec2 p, float z) {
    float l = depth_at(p - ivec2(2, 0)), r = depth_at(p + ivec2(2, 0));
    float u = depth_at(p - ivec2(0, 2)), d = depth_at(p + ivec2(0, 2));
    vec2 step = vec2((r > 0.0 ? r : z) - (l > 0.0 ? l : z),
                     (d > 0.0 ? d : z) - (u > 0.0 ? u : z));
    return step * intrinsics.xy / (4.0 * z);
}

vec3 hologram_color(vec3 photo, ivec2 p, float z, float y) {
    float light = dot(photo, vec3(0.299, 0.587, 0.114));
    vec2 slope = slope_at(p, z);
    float facing = 1.0 / sqrt(1.0 + dot(slope, slope));
    float rim = pow(1.0 - facing, 1.5);
    float relief = clamp(0.5 - 0.35 * (slope.x + slope.y), 0.0, 1.0);

    float glow = 0.06 + 1.5 * pow(light, 0.8) * (0.5 + 0.6 * relief) + 0.5 * rim;
    float lines = 0.5 + 0.5 * sin(6.2832 * (y * 80.0 + time * 1.5));
    float sweep = exp(-40.0 * abs(fract(y * 0.6 + time * 0.15) - 0.5));
    glow *= mix(1.0, 0.35 + 0.65 * lines, scan_lines) + 0.6 * scan_lines * sweep;
    glow *= 1.0 - 0.15 * glitch * random(floor(time * 24.0));
    // The glow already carries the brightness, so take only the hue from the photo.
    vec3 hue = photo / max(max(photo.r, photo.g), max(photo.b, 0.05));
    vec3 base = mix(hue, tint, tint_amount);
    return mix(base, vec3(1.0), 0.45 * clamp(glow - 0.6, 0.0, 1.0)) * glow;
}

void main() {
    ivec2 size = textureSize(depth_map, 0);
    ivec2 p = ivec2(gl_VertexID % size.x, gl_VertexID / size.x);
    float z = depth_at(p);

    // Stereo smears depth across object outlines; drop those stray points.
    float step = max(
        max(abs(depth_at(p + ivec2(1, 0)) - z), abs(depth_at(p - ivec2(1, 0)) - z)),
        max(abs(depth_at(p + ivec2(0, 1)) - z), abs(depth_at(p - ivec2(0, 1)) - z)));
    if (z <= 0.0 || z < depth_range.x || z > depth_range.y || step > edge_limit * z) {
        gl_Position = vec4(2.0, 2.0, 2.0, 1.0);  // clipped
        gl_PointSize = 1.0;
        color = vec3(0.0);
        return;
    }

    vec3 world = vec3((p.x - intrinsics.z) / intrinsics.x * z,
                      -(p.y - intrinsics.w) / intrinsics.y * z, -z);
    vec3 photo = textureLod(color_map, (vec2(p) + 0.5) / vec2(size), 0.0).rgb;
    color = hologram ? hologram_color(photo, p, z, world.y) : photo;
    if (hologram) {
        // Now and then, a few horizontal bands jump sideways for a moment.
        float tick = floor(time * 12.0);
        float band = floor(world.y * 25.0);
        float jump = step_down(random(tick), 0.25 * glitch)
                     * step_down(random(band + tick * 7.0), 0.3);
        world.x += jump * (random(band * 3.0 + tick) - 0.5) * 0.12;
    }
    vec4 eye = view * vec4(world, 1.0);
    gl_Position = proj * eye;
    // At scale 1 a point covers the area its depth pixel covered.
    float footprint = z / intrinsics.x;
    float covered = footprint * proj[1][1] * half_height / max(-eye.z, 0.001);
    // Whole pixels, as drivers round anyway and the brightness below depends on it.
    gl_PointSize = clamp(round(point_scale * covered), 1.0, 64.0);
    // Hologram points add up where they overlap, so spread the light over their area.
    // Sparse points get a boost, but never so much that the tint burns out to white.
    if (hologram) {
        float gain = covered * covered / (gl_PointSize * gl_PointSize);
        float brightest = max(max(color.r, color.g), max(color.b, 0.001));
        color *= gain > 1.0 ? min(min(gain, 2.0), max(1.0, 1.0 / brightest)) : gain;
    }
}
"""

FRAGMENT = """
#version 330
in vec3 color;
out vec4 fragment;
void main() { fragment = vec4(color, 1.0); }
"""

SCREEN_VERTEX = """
#version 330
out vec2 uv;
void main() {
    uv = vec2(gl_VertexID & 1, gl_VertexID >> 1);
    gl_Position = vec4(uv * 2.0 - 1.0, 0.0, 1.0);
}
"""

SCREEN_FRAGMENT = """
#version 330
uniform sampler2D image;
in vec2 uv;
out vec4 fragment;
void main() { fragment = vec4(texture(image, uv).rgb, 1.0); }
"""


@dataclass
class Style:
    point_scale: float = 1.5
    min_depth: float = 0.3
    max_depth: float = 4.0
    edge_limit: float = 0.05
    background: tuple[float, float, float] = (0.05, 0.05, 0.07)
    hologram: bool = True
    tint: tuple[float, float, float] = (0.2, 0.75, 1.0)
    tint_amount: float = 1.0
    scan_lines: float = 0.6
    glitch: float = 0.4
    sway: float = 0.0  # degrees the view swings to each side


class Renderer:
    def __init__(self, ctx: moderngl.Context, size: tuple[int, int]) -> None:
        self.ctx = ctx
        self.size = size
        self.program = ctx.program(vertex_shader=VERTEX, fragment_shader=FRAGMENT)
        self.program["depth_map"] = 0
        self.program["color_map"] = 1
        self.vao = ctx.vertex_array(self.program, [])
        self.target = ctx.texture(size, 3)
        self.fbo = ctx.framebuffer(self.target, ctx.depth_renderbuffer(size))
        self.screen_vao = ctx.vertex_array(
            ctx.program(vertex_shader=SCREEN_VERTEX, fragment_shader=SCREEN_FRAGMENT), []
        )
        self.depth_map: moderngl.Texture | None = None
        self.color_map: moderngl.Texture | None = None

    def upload(self, frame: Frame) -> None:
        depth_size = frame.depth.shape[::-1]
        color_size = frame.color.shape[1::-1]
        if self.depth_map is None or self.depth_map.size != depth_size:
            self.depth_map = self.ctx.texture(depth_size, 1, dtype="u2", alignment=1)
            self.depth_map.filter = (moderngl.NEAREST, moderngl.NEAREST)
        if self.color_map is None or self.color_map.size != color_size:
            self.color_map = self.ctx.texture(color_size, 3, alignment=1)
            self.color_map.repeat_x = self.color_map.repeat_y = False
        self.depth_map.write(np.ascontiguousarray(frame.depth))
        self.color_map.write(np.ascontiguousarray(frame.color))
        self.program["intrinsics"] = frame.intrinsics

    def render(self, view: OrbitView, style: Style, time: float = 0.0) -> None:
        self.fbo.use()
        self.fbo.clear(*style.background, 1.0, depth=1.0)
        if self.depth_map is None or self.color_map is None:
            return
        if style.hologram:  # see-through: light adds up, nothing hides anything
            self.ctx.enable_only(moderngl.BLEND | moderngl.PROGRAM_POINT_SIZE)
            self.ctx.blend_func = moderngl.ONE, moderngl.ONE
        else:
            self.ctx.enable_only(moderngl.DEPTH_TEST | moderngl.PROGRAM_POINT_SIZE)
        if style.sway:
            swing = math.radians(style.sway) * math.sin(time * 0.8)
            view = replace(view, yaw=view.yaw + swing)
        aspect = self.size[0] / self.size[1]
        p = self.program
        p["view"].write(view.view_matrix().T.astype("f4").tobytes())
        p["proj"].write(view.projection_matrix(aspect).T.astype("f4").tobytes())
        p["depth_range"] = (style.min_depth, style.max_depth)
        p["edge_limit"] = style.edge_limit
        p["point_scale"] = style.point_scale
        p["half_height"] = self.size[1] / 2
        p["hologram"] = style.hologram
        p["tint"] = style.tint
        p["tint_amount"] = style.tint_amount
        p["scan_lines"] = style.scan_lines
        p["glitch"] = style.glitch
        p["time"] = time % 3600
        self.depth_map.use(0)
        self.color_map.use(1)
        self.vao.render(moderngl.POINTS, self.depth_map.width * self.depth_map.height)

    def show(self) -> None:
        """Draw the rendered image over the current framebuffer's viewport."""
        self.ctx.enable_only(moderngl.NOTHING)
        self.target.use(0)
        self.screen_vao.render(moderngl.TRIANGLE_STRIP, 4)

    def read(self) -> np.ndarray:
        """The rendered image as H x W x 3 RGB, top row first."""
        data = np.frombuffer(self.fbo.read(components=3, alignment=1), np.uint8)
        return np.ascontiguousarray(data.reshape(self.size[1], self.size[0], 3)[::-1])
