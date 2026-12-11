"""해설 그래픽을 웹 애니메이션으로 그려서 프레임 단위로 녹화 (Playwright + Chromium)

render_graphic(g, dur, out_dir) -> (프레임 패턴, 마지막 프레임 경로)
"""
import json
from pathlib import Path

FPS = 30
HERE = Path(__file__).parent


def render_graphic(g, dur, out_dir, tag="CASE FILE"):
    from playwright.sync_api import sync_playwright
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    frames = int(dur * FPS) + 2
    g = {**g, "tag": g.get("tag", tag)}
    with sync_playwright() as p:
        b = p.chromium.launch()
        page = b.new_page(viewport={"width": 1080, "height": 608})
        page.goto((HERE / "template.html").resolve().as_uri())
        page.evaluate(f"window.setup({json.dumps(g, ensure_ascii=False)})")
        for k in range(frames):
            page.evaluate(f"window.render({k / FPS})")
            page.screenshot(path=str(out_dir / f"f_{k:04d}.png"))
        b.close()
    return out_dir / "f_%04d.png", out_dir / f"f_{frames - 1:04d}.png"


if __name__ == "__main__":   # 미리보기: python motion/render.py
    import subprocess, sys
    demos = [
        {"type": "counter", "from": 0, "to": -30, "suffix": "°C", "label": "1959년 2월 1일 밤 · 추정 기온"},
        {"type": "distance", "from": "텐트", "to": "소나무", "value": "1.5km"},
        {"type": "timeline", "items": [["2월 1일", "텐트 탈출"], ["2월 26일", "텐트 발견"], ["5월 4일", "계곡에서\n4명 발견"]]},
        {"type": "people", "total": 10, "highlight": 1, "label": "10명 중 생존 1명"},
    ]
    out = Path(sys.argv[1] if len(sys.argv) > 1 else "motion_preview")
    clips = []
    for i, g in enumerate(demos):
        pat, _ = render_graphic({**g, "tag": "CASE FILE · DYATLOV 1959"}, 3.5, out / f"d{i}")
        clip = out / f"d{i}.mp4"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-framerate", str(FPS), "-i", str(pat),
                        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "18", str(clip)], check=True)
        clips.append(clip)
    (out / "list.txt").write_text("".join(f"file '{c.resolve()}'\n" for c in clips))
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(out / "list.txt"),
                    "-c", "copy", str(out / "preview.mp4")], check=True)
    print(out / "preview.mp4")
