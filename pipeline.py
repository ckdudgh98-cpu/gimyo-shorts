#!/usr/bin/env python3
"""대본 JSON -> 3단 구성 세로 쇼츠 영상 (v2)

화면: 위쪽 큰 제목(흰색/빨간색) / 가운데 16:9 장면 / 아래 검은 자막 박스
장면 이미지: 1) 위키미디어 공용 실제 사진(쓸 수 있는 라이선스만) 2) 없으면 AI 이미지(fal.ai)
사용:  python pipeline.py script_diatlov.json
       python pipeline.py --photo-test "Dyatlov Pass"   (사진 검색만 시험)
환경변수: FAL_KEY, GEMINI_API_KEY (MOCK=1 이면 외부 API 없이 조립만 테스트)
선택: PEXELS_KEY(무료 실제 영상), FAL_MODEL, TTS_MODEL, TTS_VOICE, ALLOW_CC_BY_SA=1
"""
import hashlib
import json
import os
import re
import subprocess
import sys
import textwrap
import urllib.parse
import urllib.request
import urllib.error
import wave
from pathlib import Path

W, H, FPS = 1080, 1920, 30
SCENE_Y, SCENE_W, SCENE_H = 560, 1080, 608   # 가운데 16:9 장면 위치
SUB_Y = 1230                                 # 자막 박스 위치
MOCK = os.environ.get("MOCK") == "1"
CACHE = Path("cache")                        # 이미지·음성 재사용 폴더 (클라우드 저장소와 동기화)
UA = "gimyo-shorts/1.0 (personal YouTube shorts pipeline)"


def find_font(names):
    for d in ["/usr/share/fonts/opentype/noto", "/usr/share/fonts/truetype/noto"]:
        for n in names:
            p = os.path.join(d, n)
            if os.path.exists(p):
                return p
    return None


FONT_BLACK = find_font(["NotoSansCJK-Black.ttc", "NotoSansCJK-Bold.ttc"])
FONT_BOLD = find_font(["NotoSansCJK-Bold.ttc", "NotoSansCJK-Regular.ttc"])


def run(cmd):
    r = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
    if r.returncode != 0:
        sys.exit("ffmpeg 오류:\n" + r.stderr[-1500:])


def duration(path):
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=nw=1:nk=1", str(path)],
        capture_output=True, text=True, check=True).stdout
    return float(out.strip())


def key(*parts):
    return hashlib.sha1("|".join(parts).encode()).hexdigest()[:14]


def http_get(url, timeout=60):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


# ---------------- 실제 사진 (위키미디어 공용) ----------------

def allowed_license(lic):
    lic = (lic or "").lower().replace(" ", "-")
    if lic.startswith("pd") or "public-domain" in lic or lic.startswith("cc0") or lic == "cc-zero":
        return True
    if re.match(r"^cc-by-\d", lic):
        return True
    if os.environ.get("ALLOW_CC_BY_SA") == "1" and re.match(r"^cc-by-sa-\d", lic):
        return True
    return False


def strip_html(s):
    return re.sub(r"<[^>]+>", "", s or "").strip()


def commons_search(query, limit=15):
    """쓸 수 있는 라이선스의 사진만 돌려줌: [{url, title, author, license, page}]"""
    return commons_query({"generator": "search", "gsrsearch": f"{query} filetype:bitmap",
                          "gsrnamespace": "6", "gsrlimit": str(limit)})


def commons_file(title):
    """정확한 파일 이름으로 한 장 가져오기 (라이선스 확인은 똑같이 함)"""
    t = title if title.startswith("File:") else "File:" + title
    return commons_query({"titles": t})


def commons_query(extra):
    params = {"action": "query", "format": "json", "prop": "imageinfo",
              "iiprop": "url|extmetadata|size", "iiurlwidth": "1920", **extra}
    url = "https://commons.wikimedia.org/w/api.php?" + urllib.parse.urlencode(params)
    data = json.loads(http_get(url))
    pages = sorted(data.get("query", {}).get("pages", {}).values(), key=lambda p: p.get("index", 0))
    out = []
    for p in pages:
        info = (p.get("imageinfo") or [{}])[0]
        meta = info.get("extmetadata", {})
        lic = meta.get("License", {}).get("value", "")
        if not allowed_license(lic) or info.get("width", 0) < 800:
            continue
        out.append({
            "url": info.get("thumburl") or info.get("url"),
            "title": p.get("title", "").replace("File:", ""),
            "author": strip_html(meta.get("Artist", {}).get("value", "")) or "Unknown",
            "license": meta.get("LicenseShortName", {}).get("value", lic),
            "page": info.get("descriptionurl", ""),
        })
    return out


# ---------------- 이미지 / 음성 생성 ----------------

def ai_image(prompt, path):
    if MOCK:
        from PIL import Image, ImageDraw
        img = Image.new("RGB", (1344, 768), (25, 45, 70))
        ImageDraw.Draw(img).ellipse([500, 200, 850, 550], fill=(70, 110, 150))
        img.save(path)
        return
    import fal_client
    result = fal_client.subscribe(
        os.environ.get("FAL_MODEL", "fal-ai/flux/schnell"),
        arguments={"prompt": prompt, "image_size": "landscape_16_9", "num_images": 1},
    )
    Path(path).write_bytes(http_get(result["images"][0]["url"]))


def pexels_video(query, used, credits):
    """Pexels 무료 영상 (상업적 사용 가능). PEXELS_KEY가 없으면 건너뜀."""
    k = os.environ.get("PEXELS_KEY", "").strip()
    if not k or k.lower() == "none" or MOCK:
        return None
    url = "https://api.pexels.com/videos/search?" + urllib.parse.urlencode(
        {"query": query, "orientation": "landscape", "per_page": "10"})
    req = urllib.request.Request(url, headers={"Authorization": k, "User-Agent": UA})
    with urllib.request.urlopen(req, timeout=30) as r:
        data = json.load(r)
    for v in data.get("videos", []):
        if v.get("url") in used:
            continue
        files = [f for f in v.get("video_files", [])
                 if f.get("file_type") == "video/mp4" and (f.get("width") or 0) >= 1280]
        if not files:
            continue
        files.sort(key=lambda f: abs((f.get("width") or 0) - 1920))
        path = CACHE / f"pexels_{v['id']}.mp4"
        if not path.exists():
            path.write_bytes(http_get(files[0]["link"], timeout=120))
        used.add(v.get("url"))
        credits.append({"title": f"Pexels video {v['id']}", "author": v.get("user", {}).get("name", ""),
                        "license": "Pexels License", "page": v.get("url", "")})
        print(f"  실제 영상 사용: Pexels {v['id']}")
        return path
    return None


def scene_source(cut, style, used, credits, block):
    """(종류, 경로) 돌려줌. 종류: video / image. 우선순위: 실제 영상 > 실제 사진 > AI 이미지"""
    q = cut.get("video_query")
    if q:
        try:
            v = pexels_video(q, used, credits)
            if v:
                return "video", v
        except Exception as e:
            print(f"  영상 검색 실패({e})")
    q = cut.get("photo_file") or cut.get("photo_query")
    if q and not MOCK:
        try:
            found = commons_file(q) if cut.get("photo_file") else commons_search(q)
            print(f"  사진 검색 '{q}': 쓸 수 있는 사진 {len(found)}장")
            for cand in found:
                if cand["url"] in used or any(b.lower() in cand["title"].lower() for b in block):
                    continue
                path = CACHE / f"photo_{key(cand['url'])}.jpg"
                if not path.exists():
                    path.write_bytes(http_get(cand["url"]))
                used.add(cand["url"])
                credits.append(cand)
                print(f"  실제 사진 사용: {cand['title']} ({cand['license']})")
                return "image", path
            print(f"  '{q}' 로 쓸 수 있는 사진이 없어 AI 이미지로 대체")
        except Exception as e:
            print(f"  사진 검색 실패({e}) -> AI 이미지로 대체")
    prompt = f"{style}, {cut['image_prompt']}"
    path = CACHE / f"ai_{key(prompt)}.png"
    if not path.exists():
        ai_image(prompt, path)
    return "image", path


def cloud_tts(text, path):
    """구글 클라우드 Text-to-Speech (프로젝트 무료 사용량, API 키 불필요)"""
    import base64
    tok_req = urllib.request.Request(
        "http://metadata.google.internal/computeMetadata/v1/instance/service-accounts/default/token",
        headers={"Metadata-Flavor": "Google"})
    with urllib.request.urlopen(tok_req, timeout=20) as r:
        token = json.load(r)["access_token"]
    voices = [os.environ.get("CLOUD_TTS_VOICE", "ko-KR-Chirp3-HD-Charon"), "ko-KR-Neural2-C", "ko-KR-Wavenet-C"]
    last = ""
    for v in voices:
        body = {"input": {"text": text}, "voice": {"languageCode": "ko-KR", "name": v},
                "audioConfig": {"audioEncoding": "LINEAR16", "sampleRateHertz": 24000}}
        req = urllib.request.Request(
            "https://texttospeech.googleapis.com/v1/text:synthesize", data=json.dumps(body).encode(),
            headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                Path(path).write_bytes(base64.b64decode(json.load(r)["audioContent"]))
            return
        except urllib.error.HTTPError as e:
            last = f"{e.code}: {e.read().decode()[:400]}"
            print(f"  음성 {v} 실패 -> 다음 목소리 시도 ({last[:80]})")
    sys.exit(f"Cloud TTS 오류 {last}")


def gen_audio(text, style, path):
    if MOCK:
        secs = max(2.5, len(text) / 7)
        run(["ffmpeg", "-y", "-f", "lavfi", "-i", f"sine=frequency=220:duration={secs}",
             "-af", "apad=pad_dur=0.8", str(path)])
        return
    if os.environ.get("TTS_ENGINE", "cloud") == "cloud":
        return cloud_tts(text, path)
    model = os.environ.get("TTS_MODEL", "gemini-3.8-flash-tts")
    body = {
        "contents": [{"role": "user", "parts": [{"text": text, "speech_metadata": {"style": style}}]}],
        "generationConfig": {"responseModalities": ["AUDIO"],
                             "speechConfig": {"voiceConfig": {"voice": os.environ.get("TTS_VOICE", "Charon")}}},
    }
    req = urllib.request.Request(
        f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
        data=json.dumps(body).encode(),
        headers={"x-goog-api-key": os.environ["GEMINI_API_KEY"], "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=180) as r:
            resp = json.load(r)
    except urllib.error.HTTPError as e:
        sys.exit(f"Gemini TTS 오류 {e.code}: {e.read().decode()[:600]}")
    import base64
    data = base64.b64decode(resp["candidates"][0]["content"]["parts"][0]["inlineData"]["data"])
    if data[:4] == b"RIFF":
        Path(path).write_bytes(data)
        return
    with wave.open(str(path), "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(24000)
        f.writeframes(data)


def tighten_audio(src, dst, speed):
    """문장 사이 긴 쉼을 0.2초로 줄이고 속도 조절"""
    af = ("silenceremove=start_periods=1:start_threshold=-45dB:"
          "stop_periods=-1:stop_duration=0.3:stop_threshold=-45dB:stop_silence=0.2")
    if abs(speed - 1.0) > 0.01:
        af += f",atempo={speed}"
    run(["ffmpeg", "-y", "-i", str(src), "-af", af, "-ar", "44100", "-ac", "2", str(dst)])


# ---------------- 화면 조립 ----------------

def make_background(img_path, title_lines, out):
    from PIL import Image, ImageFilter, ImageEnhance, ImageDraw, ImageFont
    src = Image.open(img_path).convert("RGB")
    s = max(W / src.width, H / src.height)
    bg = src.resize((int(src.width * s) + 1, int(src.height * s) + 1))
    left, top = (bg.width - W) // 2, (bg.height - H) // 2
    bg = bg.crop((left, top, left + W, top + H)).filter(ImageFilter.GaussianBlur(45))
    bg = ImageEnhance.Brightness(bg).enhance(0.4)
    d = ImageDraw.Draw(bg)
    colors = ["white", (230, 20, 20)]
    ys = [200, 340] if len(title_lines) > 1 else [270]
    for i, t in enumerate(title_lines[:2]):
        size = 116
        f = ImageFont.truetype(FONT_BLACK, size)
        while d.textlength(t, font=f) > W - 70 and size > 60:
            size -= 4
            f = ImageFont.truetype(FONT_BLACK, size)
        w = d.textlength(t, font=f)
        d.text(((W - w) / 2, ys[i]), t, font=f, fill=colors[i], stroke_width=8, stroke_fill="black")
    bg.save(out)


def split_subs(text, max_len=18):
    parts = [p.strip() for p in re.split(r"(?<=[,.?!])\s+", text) if p.strip()]
    chunks = []
    for p in parts:
        if chunks and len(chunks[-1]) + len(p) + 1 <= max_len:
            chunks[-1] += " " + p
        else:
            chunks.append(p)
    return chunks


def wrap(text, width=15):
    return "\n".join(textwrap.wrap(text, width=width, break_long_words=True))


def first_frame(video, out):
    run(["ffmpeg", "-y", "-ss", "1", "-i", str(video), "-frames:v", "1", str(out)])
    return out


def make_clip(i, cut, kind, src, bg, aud, work, snow):
    clip = work / f"clip_{i:02d}.mp4"
    dur = duration(aud) + 0.15
    frames = int(dur * FPS) + 1
    chunks = split_subs(cut["narration"])
    total = sum(len(c) for c in chunks)
    subs, t = [], 0.0
    for k, c in enumerate(chunks):
        span = dur * len(c) / total
        f = work / f"sub_{i:02d}_{k}.txt"
        f.write_text(wrap(re.sub(r"(?<!\d)[.,]|[.,](?!\d)", "", c).strip()), encoding="utf-8")
        end = dur + 1 if k == len(chunks) - 1 else t + span
        subs.append(
            f"drawtext=fontfile={FONT_BOLD}:textfile={f}:fontsize=64:fontcolor=white:"
            f"box=1:boxcolor=black:boxborderw=20:line_spacing=14:"
            f"x=(w-text_w)/2:y={SUB_Y}:enable='between(t,{t:.2f},{end:.2f})'")
        t += span

    inputs = ["-loop", "1", "-framerate", str(FPS), "-i", str(bg)]
    if kind == "image":
        inputs += ["-i", str(src)]
        z = "min(zoom+0.0012,1.18)" if i % 2 else "if(eq(on,1),1.18,max(zoom-0.0012,1.0))"
        px = "iw/2-(iw/zoom/2)" if i % 3 else "(iw-iw/zoom)*on/" + str(frames)   # 가끔 옆으로 흐르는 움직임
        sc = (f"[1:v]scale={SCENE_W * 2}:{SCENE_H * 2}:force_original_aspect_ratio=increase,"
              f"crop={SCENE_W * 2}:{SCENE_H * 2},"
              f"zoompan=z='{z}':x='{px}':y='ih/2-(ih/zoom/2)':d={frames}:s={SCENE_W}x{SCENE_H}:fps={FPS}")
    elif kind == "video":
        inputs += ["-stream_loop", "-1", "-i", str(src)]
        sc = (f"[1:v]scale={SCENE_W}:{SCENE_H}:force_original_aspect_ratio=increase,"
              f"crop={SCENE_W}:{SCENE_H},fps={FPS},setpts=PTS-STARTPTS")
    else:  # graphic (PNG 연속 이미지)
        inputs += ["-framerate", str(FPS), "-i", str(src)]
        sc = f"[1:v]fps={FPS}"
    inputs += ["-i", str(aud)]

    fx = cut.get("fx", [])
    if kind != "graphic":
        sc += ",noise=alls=10:allf=t,eq=brightness='0.025*sin(2*PI*t*2.3)':eval=frame"  # 필름 질감 + 깜빡임
    if "shake" in fx:
        sc += (f",scale={SCENE_W + 24}:{SCENE_H + 14},"
               f"crop={SCENE_W}:{SCENE_H}:x='12+8*sin(t*13)':y='7+5*sin(t*17)'")
    fc = sc + "[sc];"
    if "snow" in fx and snow:
        inputs += ["-stream_loop", "-1", "-i", str(snow)]
        fc += "[sc][3:v]overlay=0:0:shortest=0[sc2];"
        last = "[sc2]"
    else:
        last = "[sc]"
    fc += f"[0:v]{last}overlay=0:{SCENE_Y}:shortest=1," + ",".join(subs) + ",format=yuv420p[v]"
    run(["ffmpeg", "-y", *inputs, "-filter_complex", fc, "-map", "[v]", "-map", "2:a", "-af", "apad",
         "-t", f"{dur:.2f}", "-r", str(FPS), "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
         "-c:a", "aac", "-ar", "44100", "-ac", "2", str(clip)])
    return clip


def main(script_path):
    data = json.loads(Path(script_path).read_text(encoding="utf-8"))
    slug = Path(script_path).stem
    work, out_dir = Path("work") / slug, Path("out")
    for p in (work, out_dir, CACHE):
        p.mkdir(parents=True, exist_ok=True)
    style = data.get("style", "")
    tts_style = data.get("tts_style", "다큐멘터리 내레이터처럼 낮고 차분하게, 긴장감 있게")
    speed = float(data.get("speed", 1.08))
    title_lines = data.get("title_lines") or data.get("top_text", "").split("\n")
    voice = os.environ.get("TTS_ENGINE", "cloud") + os.environ.get("CLOUD_TTS_VOICE", "") + os.environ.get("TTS_VOICE", "Charon")

    import graphics
    snow = None
    if any("snow" in c.get("fx", []) for c in data["cuts"]):
        pat = graphics.render_snow(work / "snow")
        snow = work / "snow.mov"
        run(["ffmpeg", "-y", "-framerate", str(FPS), "-i", str(pat), "-c:v", "png", str(snow)])

    used, credits, scenes, clips = set(), [], {}, []
    last_still = None
    for i, cut in enumerate(data["cuts"], 1):
        raw = CACHE / f"tts_{key(cut['narration'], tts_style, voice)}.wav"
        if not raw.exists():
            gen_audio(cut["narration"], tts_style, raw)
        aud = work / f"aud_{i:02d}.wav"
        tighten_audio(raw, aud, speed)

        ref = cut.get("image_from")
        if ref:
            kind, src, still = scenes[ref]
        elif cut.get("graphic"):
            pat, still = graphics.render_graphic(cut["graphic"], duration(aud) + 0.2, work / f"g_{i:02d}",
                                                 FONT_BLACK, FONT_BOLD, last_still)
            kind, src = "graphic", pat
        else:
            kind, src = scene_source(cut, style, used, credits, data.get("photo_block", []))
            still = first_frame(src, work / f"still_{i:02d}.jpg") if kind == "video" else src
        scenes[i] = (kind, src, still)
        if kind != "graphic":
            last_still = still
        bg = work / f"bg_{i:02d}.png"
        make_background(last_still or still, title_lines, bg)
        clips.append(make_clip(i, cut, kind, src, bg, aud, work, snow))
        print(f"컷 {i}/{len(data['cuts'])} 완료 ({kind})")

    lst = work / "list.txt"
    lst.write_text("".join(f"file '{c.resolve()}'\n" for c in clips), encoding="utf-8")
    joined = work / "joined.mp4"
    run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", str(joined)])
    final = out_dir / f"{slug}.mp4"
    run(["ffmpeg", "-y", "-i", str(joined), "-c:v", "copy",
         "-af", "loudnorm=I=-14:TP=-1.5:LRA=11", "-c:a", "aac", "-b:a", "192k", "-ar", "44100", str(final)])

    # 실제 사진·영상 출처 (유튜브 설명란에 붙여넣기)
    if credits:
        lines = ["[사진·영상 출처]"]
        for c in credits:
            lines.append(f"- {c['title']} / {c['author']} / {c['license']} / {c['page']}")
        (out_dir / f"{slug}_credits.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
        print("\n".join(lines))
    print(f"완성: {final} ({duration(final):.1f}초)")


if __name__ == "__main__":
    if len(sys.argv) > 2 and sys.argv[1] == "--photo-test":
        res = commons_search(sys.argv[2])
        print(f"'{sys.argv[2]}' 쓸 수 있는 사진 {len(res)}장")
        for r in res[:10]:
            print(f"- {r['title']} | {r['license']} | {r['author'][:40]}\n  {r['page']}")
        sys.exit(0)
    if not FONT_BLACK or not FONT_BOLD:
        sys.exit("한글 폰트(Noto Sans CJK)를 찾지 못했습니다.")
    main(sys.argv[1])
