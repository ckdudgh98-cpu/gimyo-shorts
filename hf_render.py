"""HyperFrames로 그래픽 컷 만들기 (타이틀 카드, 수치, 타임라인 등)
대본 컷에 "hf": {"lines": ["큰 글씨", "작은 글씨"], "accent": "#ff3b3b"} 를 넣으면 사용된다.
필요: Node.js, hf/ 폴더에서 npm install 완료, Chromium(자동 탐색)
"""
import glob
import html
import os
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).parent
HF = ROOT / "hf"
TEMPLATE = """<!doctype html>
<html lang="ko" data-resolution="portrait">
<head>
<meta charset="UTF-8" />
<script src="./gsap.min.js"></script>
<style>
* {{ margin:0; padding:0; box-sizing:border-box; }}
html, body {{ width:1080px; height:1920px; overflow:hidden; background:#0b0b0f; }}
#root {{ width:1080px; height:1920px; position:relative; font-family:"Noto Sans CJK KR","Noto Sans KR",sans-serif; }}
.line {{ position:absolute; left:0; width:100%; text-align:center; font-weight:900; opacity:0; }}
.big {{ top:760px; color:{accent}; font-size:118px; }}
.small {{ top:960px; color:#fff; font-size:72px;
  text-shadow:-5px -5px 0 #000,5px -5px 0 #000,-5px 5px 0 #000,5px 5px 0 #000,0 6px 0 #000; }}
</style>
</head>
<body>
<div id="root" data-composition-id="main" data-start="0" data-duration="{dur}" data-width="1080" data-height="1920">
{items}
</div>
<script>
const tl = gsap.timeline({{ paused: true }});
{anim}
window.__timelines["main"] = tl;
tl.seek(0);
</script>
</body>
</html>
"""


def _chromium():
    env = os.environ.get("HF_BROWSER")
    if env:
        return env
    for pat in ["/ms-playwright/chromium*/chrome-linux*/chrome",
                "/opt/pw-browsers/chromium*/chrome-linux*/chrome",
                "/root/.cache/ms-playwright/chromium*/chrome-linux*/chrome"]:
        hits = sorted(glob.glob(pat))
        if hits:
            return hits[-1]
    return None


def render_hf(spec, duration, out_mp4):
    """spec: {"lines": [큰글씨, 작은글씨], "accent": "#색"} -> out_mp4 (1080x1920)"""
    out_mp4 = Path(out_mp4)
    work = out_mp4.with_suffix("")
    work.mkdir(parents=True, exist_ok=True)
    lines = spec.get("lines", [])[:2]
    accent = spec.get("accent", "#ff3b3b")
    dur = round(max(1.0, duration), 2)
    items, anim = [], []
    for i, text in enumerate(lines):
        cls = "big" if i == 0 else "small"
        items.append(f'<div id="l{i}" class="line {cls} clip" data-start="0" data-duration="{dur}" data-track-index="{i}">{html.escape(text)}</div>')
        start = 0.0 if i == 0 else 0.5
        anim.append(f'tl.fromTo("#l{i}", {{ opacity:0, y: 30 }}, {{ opacity:1, y:0, duration:0.4 }}, {start});')
    (work / "index.html").write_text(
        TEMPLATE.format(accent=accent, dur=dur, items="\n".join(items), anim="\n".join(anim)), encoding="utf-8")
    shutil.copy(HF / "gsap.min.js", work / "gsap.min.js")
    browser = _chromium()
    cmd = ["npx", "--prefix", str(HF), "hyperframes", "render", "--quality", "draft", "--workers", "1",
           "-o", str(out_mp4.resolve())]
    env = dict(os.environ, HYPERFRAMES_NO_TELEMETRY="1", DO_NOT_TRACK="1")
    if browser:
        env["PUPPETEER_EXECUTABLE_PATH"] = browser
    r = subprocess.run(cmd, cwd=work, env=env, capture_output=True, text=True, timeout=900)
    if r.returncode != 0 or not out_mp4.exists():
        raise RuntimeError(f"HyperFrames 렌더 실패: {r.stderr[-400:]}")
    return out_mp4
