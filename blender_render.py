"""블렌더(bpy)로 3D 장면 만들기 -> mp4. 대본 컷에 "blender": {"scene": "gears", "seconds": 5} 를 넣으면 사용.
scene: gears (맞물린 톱니바퀴 2개 회전). 빌드 시간을 줄이려고 저해상도, 낮은 샘플로 렌더한다.
필요: pip install bpy (Linux 전용 wheel), ffmpeg
"""
import math
import shutil
import subprocess
from pathlib import Path


def _gear(bpy, name, teeth, radius, loc, color):
    import bmesh
    bpy.ops.mesh.primitive_cylinder_add(radius=radius, depth=0.25, location=loc)
    body = bpy.context.active_object
    body.name = name
    parts = [body]
    for i in range(teeth):
        a = 2 * math.pi * i / teeth
        bpy.ops.mesh.primitive_cube_add(size=1, location=(loc[0] + math.cos(a) * radius,
                                                          loc[1] + math.sin(a) * radius, loc[2]))
        t = bpy.context.active_object
        t.scale = (0.22, 0.14, 0.3)
        t.rotation_euler = (0, 0, a)
        parts.append(t)
    for p in parts:
        p.select_set(True)
    bpy.context.view_layer.objects.active = body
    bpy.ops.object.join()
    obj = bpy.context.active_object
    mat = bpy.data.materials.new(name + "_mat")
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes.get("Principled BSDF")
    bsdf.inputs["Base Color"].default_value = color
    bsdf.inputs["Metallic"].default_value = 0.9
    bsdf.inputs["Roughness"].default_value = 0.35
    obj.data.materials.append(mat)
    return obj


def render_gears(out_mp4, seconds=5.0, fps=24, width=540, height=960):
    import bpy
    out_mp4 = Path(out_mp4)
    frames = out_mp4.with_suffix("") / "frames"
    frames.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    sc = bpy.context.scene
    sc.render.engine = "CYCLES"
    sc.cycles.device = "CPU"
    sc.cycles.samples = 16
    sc.cycles.use_denoising = True
    sc.render.resolution_x, sc.render.resolution_y = width, height
    sc.render.fps = fps
    sc.frame_start, sc.frame_end = 1, max(1, int(seconds * fps))
    sc.render.image_settings.file_format = "PNG"
    sc.world = bpy.data.worlds.new("bg")
    sc.world.use_nodes = True
    sc.world.node_tree.nodes["Background"].inputs[0].default_value = (0.02, 0.02, 0.03, 1)

    g1 = _gear(bpy, "gearA", 12, 1.0, (-0.9, 0, 0), (0.75, 0.55, 0.3, 1))
    g2 = _gear(bpy, "gearB", 12, 1.0, (1.1, 0.1, 0), (0.7, 0.5, 0.28, 1))
    bpy.ops.object.light_add(type="SUN", location=(3, -4, 6))
    bpy.context.active_object.data.energy = 3.0
    bpy.ops.object.camera_add(location=(0, -6, 0.5), rotation=(math.radians(90), 0, 0))
    bpy.context.scene.camera = bpy.context.active_object

    total = sc.frame_end
    for f in range(1, total + 1):
        t = (f - 1) / max(1, total - 1)
        g1.rotation_euler[2] = t * 2 * math.pi
        g2.rotation_euler[2] = -t * 2 * math.pi * 1.0  # 맞물려 반대 방향
        sc.frame_set(f)
        sc.render.filepath = str(frames / f"f{f:04d}.png")
        bpy.ops.render.render(write_still=True)

    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    cmd = ["ffmpeg", "-y", "-framerate", str(fps), "-i", str(frames / "f%04d.png"),
           "-c:v", "libx264", "-pix_fmt", "yuv420p", str(out_mp4)]
    subprocess.run(cmd, check=True, capture_output=True)
    shutil.rmtree(frames.parent, ignore_errors=True)
    return out_mp4


def render_script(script_json, seconds=6.0):
    """대본의 "blender" 컷을 모두 렌더해서 blender_out/ 에 저장 (파이썬 3.13 단계에서 실행)"""
    import hashlib, json, sys
    data = json.loads(Path(script_json).read_text(encoding="utf-8"))
    stem = Path(script_json).stem
    out_dir = Path(__file__).parent / "blender_out"
    for cut in data["cuts"]:
        if not cut.get("blender"):
            continue
        k = hashlib.sha1("|".join([cut["narration"]]).encode()).hexdigest()[:14]
        target = out_dir / f"{stem}_{k}.mp4"
        if target.exists():
            print("이미 있음:", target.name)
            continue
        print("블렌더 렌더:", cut["narration"][:30])
        render_gears(target, seconds=seconds, fps=24)
    return True


if __name__ == "__main__" and len(__import__("sys").argv) > 1:
    import sys
    render_script(sys.argv[1])
