"""Framing of the replay's battle and corner cameras (#221): runs web/onboard.js itself in Node, without a browser."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(NODE is None, reason="needs Node.js")
ONBOARD = Path(__file__).resolve().parents[1] / "web" / "onboard.js"

# An oval, driven anticlockwise: 600 m straights joined by half circles of 100 m radius.
SETUP = """
const pts = [];
for (let x = 0; x < 600; x += 20) pts.push([x, 0]);
for (let a = -90; a < 90; a += 10) pts.push([600 + 100 * Math.cos(a * Math.PI / 180), 100 + 100 * Math.sin(a * Math.PI / 180)]);
for (let x = 600; x > 0; x -= 20) pts.push([x, 200]);
for (let a = 90; a < 270; a += 10) pts.push([100 * Math.cos(a * Math.PI / 180), 100 + 100 * Math.sin(a * Math.PI / 180)]);
const scene = PitWallOnboard.create({ track: pts.map(p => p.map(v => v * 10)), pits: [], drivers: [], n: 0, dt: 0.5, t0: 0 });
// Where a point on the ground lands in a W x H picture (0-1 from the left and the top), or null behind the camera
const see = (e, x, y, W, H, middle = 0.44) => {
  const F = Math.max(W * 0.62, H * 0.75), dx = x - e.x, dy = y - e.y;
  const f = dx * Math.cos(e.h) + dy * Math.sin(e.h), r = dx * Math.sin(e.h) - dy * Math.cos(e.h);
  const c = Math.cos(e.pitch), s = Math.sin(e.pitch), far = f * c + e.z * s, up = f * s - e.z * c;
  return far <= 0 ? null : [0.5 + F * r / far / W, middle - F * up / far / H];
};
"""


def _node(body: str):
    script = f"globalThis.Path2D = class {{}};\n{ONBOARD.read_text()}\n{SETUP}\nconsole.log(JSON.stringify((() => {{ {body} }})()));"
    done = subprocess.run([NODE, "-"], input=script, capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


@pytest.mark.parametrize("size", [(1200, 700), (1500, 760), (390, 480)])
def test_battle_camera_keeps_both_cars_in_the_picture(size):
    seen = _node(f"""
        const out = [];
        for (const gap of [0, 5, 20, 60, 150, 300]) for (const swap of [false, true]) {{
          const a = {{ x: 100, y: 0, h: 0 }}, b = {{ x: 100 + gap, y: 2, h: 0 }};
          const v = swap ? scene.battleEye(b, a) : scene.battleEye(a, b);
          const e = {{ x: v.x - Math.cos(v.h) * v.back, y: v.y - Math.sin(v.h) * v.back, z: v.z, h: v.h, pitch: Math.atan2(v.z, v.back) }};
          out.push([gap, v.apart, see(e, a.x, a.y, {size[0]}, {size[1]}), see(e, b.x, b.y, {size[0]}, {size[1]})]);
        }}
        return out;""")
    assert len(seen) == 12
    for gap, apart, rear, front in seen:
        assert apart == pytest.approx(gap, abs=2.1)
        for car in (rear, front):
            assert car is not None and 0 < car[0] < 1 and 0 < car[1] < 0.95, (gap, rear, front)
        if gap >= 20:
            assert front[1] < rear[1]           # the car in front is higher up, whichever was picked first


def test_corner_camera_stands_outside_and_sees_the_corner():
    got = _node("""
        return [[700, 100], [-100, 100]].map(([x, y]) => {
          const e = scene.cornerEye(x, y);
          return { fromMiddle: Math.hypot(e.x - (x > 0 ? 600 : 0), e.y - 100), z: e.z, at: see(e, x, y, 1200, 700) };
        });""")
    for corner in got:
        assert 115 < corner["fromMiddle"] < 130     # the bend has a radius of 100 m
        assert corner["z"] == 8
        assert corner["at"] is not None and all(0 < v < 1 for v in corner["at"])


def test_cars_without_a_position_are_not_drawn():
    """Retired cars and gaps in the positions arrive as `on: false`."""
    before, hidden, shown = _node("""
        const count = cars => {
          let calls = 0;
          const ctx = new Proxy({}, { get: (t, k) => k in t ? t[k] : (...a) => { calls++; return { addColorStop() {}, width: 10 }; }, set: (t, k, v) => (t[k] = v, true) });
          const e = scene.cornerEye(700, 100);
          scene.draw(ctx, 1200, 700, { me: -1, eye: e, cars, labels: true });
          return calls;
        };
        const car = { x: 700, y: 100, h: Math.PI / 2, colour: "#ff8000", code: "NOR", tyre: "#ffffff" };
        return [count([]), count([{ ...car, on: false }]), count([{ ...car, on: true }])];""")
    assert hidden == before < shown
