#!/usr/bin/env python3
"""대본 JSON -> 3단 구성 세로 쇼츠 영상 (v2)

화면: 위쪽 큰 제목(흰색/빨간색) / 가운데 16:9 장면 / 아래 검은 자막 박스
장면 이미지: 1) 위키미디어 공용 실제 사진(쓸 수 있는 라이선스만) 2) 없으면 AI 이미지(fal.ai)
사용:  python pipeline.py script_diatlov.json
       python pipeline.py --photo-test "Dyatlov Pass"   (사진 검색만 시험)
환경변수: FAL_KEY, GEMINI_API_KEY (MOCK=1 이면 외부 API 없이 조립만 테스트)
선택: PIXABAY_KEY(무료 실제 영상), FAL_MODEL, TTS_MODEL, TTS_VOICE, ALLOW_CC_BY_SA=1
"""
import hashlib
import shutil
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


CLIP_VER = "v3-shift"   # 화면 연출(자막·효과·배경 등)을 바꾸면 이 값을 올리세요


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
            "desc": strip_html(meta.get("ImageDescription", {}).get("value", ""))[:400],
        })
    return out


# ---------------- 이미지 / 음성 생성 ----------------

def gcp_meta(path):
    req = urllib.request.Request("http://metadata.google.internal/computeMetadata/v1/" + path,
                                 headers={"Metadata-Flavor": "Google"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return r.read().decode()


def gcp_token():
    return json.loads(gcp_meta("instance/service-accounts/default/token"))["access_token"]


def studio_image(prompt, path):
    """Google AI Studio(GEMINI_API_KEY) 이미지 생성 - 무료 할당량 사용. 성공하면 True"""
    import base64
    key = os.environ.get("GEMINI_API_KEY", "")
    if not key or key == "none":
        return False
    for m in [os.environ.get("STUDIO_IMAGE_MODEL", "gemini-2.5-flash-image"), "gemini-3.1-flash-image-preview"]:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{m}:generateContent"
        body = {"contents": [{"role": "user", "parts": [{"text": prompt}]}],
                "generationConfig": {"responseModalities": ["TEXT", "IMAGE"],
                                     "imageConfig": {"aspectRatio": "16:9"}}}
        req = urllib.request.Request(url, data=json.dumps(body).encode(),
                                     headers={"x-goog-api-key": key, "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=180) as r:
                resp = json.load(r)
        except urllib.error.HTTPError as e:
            print(f"  AI Studio 이미지 {m} 실패 {e.code} -> 다음 방법 ({e.read().decode()[:90]})")
            continue
        for part in resp.get("candidates", [{}])[0].get("content", {}).get("parts", []):
            d = part.get("inlineData") or part.get("inline_data")
            if d and d.get("data"):
                Path(path).write_bytes(base64.b64decode(d["data"]))
                return True
    return False


def vertex_image(prompt, path):
    """이미지 생성: 1) AI Studio 무료(GEMINI_API_KEY) 2) Vertex 3) (호출자가) fal.ai 대체"""
    import base64
    if studio_image(prompt, path):
        return
    project = os.environ.get("PROJECT_ID") or gcp_meta("project/project-id")
    token = gcp_token()
    models = [os.environ.get("IMAGE_MODEL", "gemini-3.1-flash-image"), "gemini-3.1-flash-image-preview",
              "gemini-3.1-flash-lite-image", "gemini-2.5-flash-image"]
    last = ""
    for m in models:
        url = (f"https://aiplatform.googleapis.com/v1/projects/{project}/locations/global/"
               f"publishers/google/models/{m}:generateContent")
        body = {"contents": [{"role": "USER", "parts": [{"text": prompt}]}],
                "generationConfig": {"responseModalities": ["TEXT", "IMAGE"],
                                     "imageConfig": {"aspectRatio": "16:9"}}}
        req = urllib.request.Request(url, data=json.dumps(body).encode(),
                                     headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json", "x-goog-user-project": os.environ.get("PROJECT_ID", "")})
        try:
            with urllib.request.urlopen(req, timeout=180) as r:
                resp = json.load(r)
        except urllib.error.HTTPError as e:
            last = f"{m} {e.code}: {e.read().decode()[:300]}"
            print(f"  이미지 모델 {m} 실패 -> 다음 모델 ({last[:90]})")
            continue
        for part in resp.get("candidates", [{}])[0].get("content", {}).get("parts", []):
            d = part.get("inlineData") or part.get("inline_data")
            if d and d.get("data"):
                Path(path).write_bytes(base64.b64decode(d["data"]))
                return
        last = f"{m}: 이미지 없음 {str(resp)[:200]}"
        print(f"  {last}")
    raise RuntimeError(f"Vertex 이미지 생성 실패: {last}")


_CHECK = {"ok": None}


def image_matches(img_path, description):
    """AI가 장면을 보고 대본 설명과 맞는지 검사 (Gemini 비전).
    돌려줌: (맞음?, 이유, 검사됨?) - 검사 모델이 안 되면 검사됨=False"""
    if MOCK or os.environ.get("IMAGE_CHECK", "1") != "1" or _CHECK["ok"] is False:
        return True, "", False
    import base64
    import gcp
    mime = "image/png" if str(img_path).endswith(".png") else "image/jpeg"
    q = ("이 이미지가 다음 장면 설명과 맞는지 엄격하게 판단해. 시간대(낮/밤), 장소, 핵심 사물이 다르면 NO. "
         "다큐멘터리 쇼츠에 그대로 써도 될 만큼 맞으면 YES. 첫 단어는 YES 또는 NO, 그다음 한 문장 이유(영어).\n"
         "장면 설명: " + description)
    try:
        ans = gcp.gemini([{"inlineData": {"mimeType": mime, "data": base64.b64encode(Path(img_path).read_bytes()).decode()}},
                          {"text": q}], temperature=0.0,
                         models=[os.environ.get("CHECK_MODEL"), "gemini-3.1-flash", "gemini-2.5-flash", "gemini-3.1-pro"])
        _CHECK["ok"] = True
        ans = ans.strip()
        return not ans.upper().startswith("NO"), ans[:200], True
    except Exception as e:
        _CHECK["ok"] = False
        print(f"  !! 장면 검사 모델을 쓸 수 없음 -> 이후 검사 생략 ({str(e)[:150]})")
        return True, "", False


def ai_image(prompt, path):
    if MOCK:
        from PIL import Image, ImageDraw
        img = Image.new("RGB", (1344, 768), (25, 45, 70))
        ImageDraw.Draw(img).ellipse([500, 200, 850, 550], fill=(70, 110, 150))
        img.save(path)
        return
    if os.environ.get("IMAGE_ENGINE", "vertex") == "vertex":
        try:
            return vertex_image(prompt, path)
        except Exception as e:
            k = os.environ.get("FAL_KEY", "")
            if not k or k == "none":
                sys.exit(str(e))
            print(f"  {e} -> fal.ai로 대체")
    import fal_client
    result = fal_client.subscribe(
        os.environ.get("FAL_MODEL", "fal-ai/flux/schnell"),
        arguments={"prompt": prompt, "image_size": "landscape_16_9", "num_images": 1},
    )
    Path(path).write_bytes(http_get(result["images"][0]["url"]))


NEG_TAGS = {
    "excavator", "bulldozer", "construction", "crane", "digger", "machinery", "machine", "industrial",
    "factory", "skyscraper", "office", "modern", "building", "bridge", "highway", "road", "car",
    "great wall", "china", "chinese", "pyramid", "egypt", "egyptian", "temple of", "roman", "greek",
    "tower", "city", "urban", "airplane", "drone",
}


def pixabay_video(query, used, credits, desc="", avoid=()):
    """Pixabay 무료 영상 (상업적 사용 가능, 출처 표시 권장). PIXABAY_KEY가 없으면 건너뜀."""
    k = os.environ.get("PIXABAY_KEY", "").strip()
    if not k or k.lower() == "none" or MOCK:
        return None
    url = "https://pixabay.com/api/videos/?" + urllib.parse.urlencode(
        {"key": k, "q": query[:100], "video_type": "film", "per_page": "15", "safesearch": "true"})
    data = json.loads(http_get(url, timeout=30))
    print(f"  영상 검색 '{query}': {len(data.get('hits', []))}개")
    words = [w for w in query.lower().split() if len(w) > 2]
    bad = {"sunset", "sunrise", "sun", "summer", "beach", "city", "autumn", "fall", "flower", "spring",
           "woman", "man", "people", "girl", "boy", "fuji", "christmas", "sunny", "golden", "warm"}
    # 시대·지역과 무관한 오매칭 방지 (현대 중장비, 다른 문명 건축물 등)
    neg = set(NEG_TAGS) | {w.lower() for w in avoid}

    def score(v):
        tags = {t.strip() for t in v.get("tags", "").lower().split(",")}
        text = " ".join(tags)
        return sum(w in text for w in words) * 2 - sum(b in text for b in bad) * 5

    def rejected(v):
        tags = " ".join(t.strip() for t in v.get("tags", "").lower().split(","))
        return any(n in tags for n in neg)

    hits = sorted((h for h in data.get("hits", []) if not rejected(h)), key=score, reverse=True)
    for v in hits:
        if score(v) < 2:          # 검색어와 상관없는 영상은 쓰지 않음
            break
        page = v.get("pageURL", "")
        if page in used:
            continue
        vids = v.get("videos", {})
        f = next((vids[q] for q in ("medium", "large", "small") if vids.get(q, {}).get("url")), None)
        if not f or (f.get("width") or 0) < 1280:
            continue
        path = CACHE / f"pixabay_{v['id']}.mp4"
        if not path.exists():
            path.write_bytes(http_get(f["url"], timeout=180))
        if desc:
            still = CACHE / f"pixabay_{v['id']}.jpg"
            run(["ffmpeg", "-y", "-ss", "1", "-i", str(path), "-frames:v", "1", str(still)])
            ok, why, checked = image_matches(still, desc)
            if not checked:
                print("  장면 검사를 할 수 없어 실제 영상 대신 AI 이미지 사용")
                return None
            if not ok:
                print(f"  Pixabay {v['id']} 장면 불일치 -> 다음 영상 ({why[:60]})")
                used.add(page)
                continue
        used.add(page)
        credits.append({"title": f"Pixabay video {v['id']}", "author": v.get("user", ""),
                        "license": "Pixabay Content License", "page": page})
        print(f"  실제 영상 사용: Pixabay {v['id']}")
        return path
    return None


def scene_source(cut, style, used, credits, block):
    """(종류, 경로) 돌려줌. 종류: video / image. 우선순위: 직접 준 이미지 > 실제 영상 > 실제 사진 > AI 이미지"""
    if cut.get("user_image"):   # 사용자가 직접 준 이미지 (assets/ 폴더, 저작권 확인된 것만)
        up = Path(__file__).parent / "assets" / cut["user_image"]
        if up.exists():
            return "image", str(up)
        print(f"  직접 준 이미지 없음: {up}")
    q = cut.get("video_query")
    if q:
        try:
            v = pixabay_video(q, used, credits, cut.get("image_prompt", ""), cut.get("video_avoid", []))
            if v:
                return "video", v
        except Exception as e:
            print(f"  영상 검색 실패({e})")
    q = cut.get("photo_file") or cut.get("photo_query")
    if q and not MOCK:
        try:
            found = commons_file(q) if cut.get("photo_file") else commons_search(q)
            print(f"  사진 검색 '{q}': 쓸 수 있는 사진 {len(found)}장")
            want = [w.lower() for w in cut.get("photo_desc_has", [])]
            is_doc = bool(cut.get("doc"))
            for cand in found:
                if cand["url"] in used:
                    continue
                if not is_doc and any(b.lower() in cand["title"].lower() for b in block):
                    continue
                if want and not any(w in (cand["title"] + " " + cand.get("desc", "")).lower() for w in want):
                    continue
                path = CACHE / f"photo_{key(cand['url'])}.jpg"
                if not path.exists():
                    path.write_bytes(http_get(cand["url"]))
                rule = (" (실제 수사 기록 문서 스캔. 시신·부상·피·부검 사진이 들어 있으면 반드시 NO)" if is_doc else
                        " (실제 기록 사진. 시신, 부상, 피, 부검 장면, 글자만 있는 문서 스캔이면 반드시 NO)")
                ok, why, _ = image_matches(path, cut.get("image_prompt", "") + rule)
                if not ok:
                    print(f"  사진 제외: {cand['title']} ({why[:60]})")
                    used.add(cand["url"])
                    continue
                used.add(cand["url"])
                credits.append(cand)
                print(f"  실제 사진 사용: {cand['title']} ({cand['license']})")
                return ("doc" if is_doc else "image"), path
            print(f"  '{q}' 로 쓸 수 있는 사진이 없어 AI 이미지로 대체")
        except Exception as e:
            print(f"  사진 검색 실패({e}) -> AI 이미지로 대체")
    prompt = f"{style}, {cut['image_prompt']}"
    path = CACHE / f"ai_{key(prompt, os.environ.get('IMAGE_ENGINE', 'vertex'))}.png"
    if not path.exists():
        extra = ""
        for attempt in range(3):          # 장면이 대본과 안 맞으면 최대 2번 다시 그림
            ai_image(prompt + extra, path)
            ok, why, _ = image_matches(path, cut["image_prompt"])
            if ok:
                break
            print(f"  장면 불일치({why}) -> 다시 생성")
            extra = f". IMPORTANT, previous attempt was wrong because: {why}. Follow the description exactly."
    return "image", path


def voice_cfg():
    """목소리 설정: voice.json(샘플 듣고 고른 것) > 기본값(Gemini-TTS Algenib)"""
    cfg = {"engine": "gemini", "voice": "Algenib", "model": "gemini-2.5-pro-tts"}
    if os.path.exists("voice.json"):
        v = json.load(open("voice.json", encoding="utf-8"))
        if v.get("voice", "").startswith("ko-KR-Chirp3-HD-"):   # 예전 선택 -> 같은 이름의 Gemini 목소리로
            v = {"engine": "gemini", "voice": v["voice"].rsplit("-", 1)[-1]}
        cfg.update(v)
    if os.environ.get("TTS_ENGINE"):
        cfg["engine"] = os.environ["TTS_ENGINE"]
    return cfg


def chosen_voice():
    c = voice_cfg()
    return f"{c['engine']}:{c['voice']}:{c.get('model', '')}"


def say(text):
    """읽기 좋게 바꾸기 (화면 자막은 그대로)"""
    t = re.sub(r"(\d)\s*km", r"\1킬로미터", text)
    t = re.sub(r"(\d)\s*m\b", r"\1미터", t)
    t = t.replace("°C", "도").replace("%", "퍼센트")
    t = re.sub(r"(?<!\d)5대", "다섯 대", t)   # 자막은 5대, 음성은 다섯 대 (조사가 붙어도 변환)
    t = t.replace("11,000년", "만천년")   # 자막은 11,000년, 음성은 만천년
    t = t.replace("2,000년", "이천년")   # 자막은 2,000년, 음성은 이천년
    return t


def tts_request(text, path, prompt="", cfg=None):
    """구글 클라우드 Text-to-Speech. Gemini-TTS(톤 지시 가능) 우선, 안 되면 Chirp 3 HD"""
    import base64
    cfg = cfg or voice_cfg()
    tries = []
    if cfg["engine"] == "gemini":
        for m in [cfg.get("model"), "gemini-2.5-pro-tts", "gemini-2.5-flash-tts", "gemini-3.1-flash-tts-preview"]:
            if m:
                tries.append(({"text": text, "prompt": prompt} if prompt else {"text": text},
                              {"languageCode": "ko-KR", "name": cfg["voice"], "model_name": m}))
    chirp = cfg["voice"] if cfg["voice"].startswith("ko-KR-") else f"ko-KR-Chirp3-HD-{cfg['voice']}"
    tries.append(({"text": text}, {"languageCode": "ko-KR", "name": chirp}))
    last = ""
    for inp, voice in tries:
        body = {"input": inp, "voice": voice,
                "audioConfig": {"audioEncoding": "LINEAR16", "sampleRateHertz": 24000}}
        req = urllib.request.Request(
            "https://texttospeech.googleapis.com/v1/text:synthesize", data=json.dumps(body).encode(),
            headers={"Authorization": f"Bearer {gcp_token()}", "Content-Type": "application/json", "x-goog-user-project": os.environ.get("PROJECT_ID", "")})
        try:
            with urllib.request.urlopen(req, timeout=240) as r:
                Path(path).write_bytes(base64.b64decode(json.load(r)["audioContent"]))
            return voice.get("model_name", voice["name"])
        except urllib.error.HTTPError as e:
            last = f"{e.code}: {e.read().decode()[:300]}"
            print(f"  음성 {voice.get('model_name', voice['name'])} 실패 -> 다음 ({last[:90]})")
    sys.exit(f"음성 생성 오류 {last}")


def silences(path, noise="-38dB", d=0.28):
    r = subprocess.run(["ffmpeg", "-i", str(path), "-af", f"silencedetect=n={noise}:d={d}", "-f", "null", "-"],
                       capture_output=True, text=True).stderr
    st = [float(x) for x in re.findall(r"silence_start: ([\d.]+)", r)]
    en = [float(x) for x in re.findall(r"silence_end: ([\d.]+)", r)]
    return [(a, b) for a, b in zip(st, en)]


# 문장별 분위기: 목소리 연기, 배경음 크기·추가 소리, 화면 연출
MOODS = {
    "calm":    {"voice": "담담하고 차분하게", "bed": 0.8},
    "tension": {"voice": "속도는 평소처럼 또렷하게 유지하고, 숨죽이듯 긴장감 있게", "bed": 1.3, "layer": "heart", "visual": "tension"},
    "shock":   {"voice": "한 박자 멈췄다가 무겁고 단호하게 끊어서", "bed": 1.0, "boom": True, "visual": "shock"},
    "eerie":   {"voice": "낮고 느리게, 소름 돋게", "bed": 1.5, "layer": "whine", "visual": "cold"},
    "sad":     {"voice": "낮고 애잔하게, 천천히", "bed": 0.7, "visual": "sad"},
    "whisper": {"voice": "아주 낮게 속삭이듯, 끝을 흐리며", "bed": 1.9, "layer": "whine", "visual": "dark"},
}


def mood_of(i, n, cut):
    if cut.get("mood") in MOODS:
        return cut["mood"]
    if i == n:
        return "whisper"
    if i == 1 or cut.get("narration", "").startswith(("더 이상한", "가장 충격", "그런데")):
        return "shock"
    return "tension" if cut.get("graphic") is None else "calm"


def narrate_whole(cuts, style, work):
    """대본 전체를 한 번에 읽혀 자연스럽게 이어지게 한 뒤, 문장 사이 쉼에서 컷별로 나눔.
    나누기가 확실하지 않으면 None (컷별 생성으로 대체)"""
    cfg = voice_cfg()
    if MOCK or cfg["engine"] != "gemini":
        return None
    lines = [say(c["narration"]) for c in cuts]
    per_line = " / ".join(f"{k + 1}번째 줄: {MOODS[mood_of(k + 1, len(cuts), c)]['voice']}"
                          for k, c in enumerate(cuts))
    prompt = (style + " 각 줄이 끝날 때마다 반드시 1초 정도 쉬고 다음 줄을 읽어. "
              "줄마다 아래 분위기로 연기해(지시 문구는 읽지 마): " + per_line)
    text = "\n".join(lines)
    full = CACHE / f"ttsfull_{key(text, prompt, chosen_voice())}.wav"
    if not full.exists():
        used = tts_request(text, full, prompt, cfg)
        print(f"  나레이션 전체 생성 ({used})")
    n = len(cuts)
    total = duration(full)
    chars = [max(1, len(l.replace(" ", ""))) for l in lines]
    rate = sum(chars) / total
    # 컷 경계는 글자 수로 예상한 위치 근처의 충분히 긴 쉼에서 고름 (문장 중간 쉼에서 끊기지 않게)
    pool = [x for x in silences(full) if x[1] - x[0] >= 0.5]
    cutpts = []
    for k in range(1, n):
        if not pool:
            break
        target = total * sum(chars[:k]) / sum(chars)
        near = [x for x in pool if abs((x[0] + x[1]) / 2 - target) <= 2.5]
        # 예상 위치 근처에서 가장 긴 쉼(문장/줄 끝 쉼)을 고름
        best = max(near, key=lambda x: x[1] - x[0]) if near else min(pool, key=lambda x: abs((x[0] + x[1]) / 2 - target))
        pool.remove(best)
        cutpts.append((best[0] + best[1]) / 2)
    if len(cutpts) < n - 1:
        print(f"  문장 사이 쉼을 {len(cutpts)}개만 찾음 (필요 {n - 1}) -> 컷별 생성으로 대체")
        return None
    cutpts.sort()
    bounds = [0.0] + cutpts + [total]
    segs = []
    for i in range(n):
        d = bounds[i + 1] - bounds[i]
        exp = chars[i] / rate
        # 문장을 덜 읽고 넘어간 경우(짧게 끝남)를 잡아내려고 하한을 올림
        if not (0.6 * exp <= d <= 2.6 * exp + 0.8):
            print(f"  {i + 1}번째 문장 길이가 이상함({d:.1f}초, 예상 {exp:.1f}초) -> 컷별 생성으로 대체")
            return None
        seg = work / f"seg_{i + 1:02d}.wav"
        # 문장 끝 음절이 잘리지 않도록 컷 경계 양쪽에 여유(0.15초)를 둠 (쉼 안이라 다음 문장과 겹치지 않음)
        a = bounds[i]
        b = min(total, bounds[i + 1] + (0.25 if i < n - 1 else 0.0))   # 문장 끝 여유는 뒤쪽만 (길이 늘어남 최소화)
        run(["ffmpeg", "-y", "-i", str(full), "-af", f"atrim={a:.3f}:{b:.3f},asetpts=N/SR/TB",
             str(seg)])
        segs.append(seg)
    print(f"  나레이션을 {n}개 컷으로 나눔")
    return segs


def gen_audio(text, style, path):
    if MOCK:
        secs = max(2.5, len(text) / 7)
        run(["ffmpeg", "-y", "-f", "lavfi", "-i", f"sine=frequency=220:duration={secs}",
             "-af", "apad=pad_dur=0.8", str(path)])
        return
    if voice_cfg()["engine"] in ("gemini", "chirp"):
        tts_request(say(text), path, style)
        return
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


def tighten_audio(src, dst, speed, dark=True, ending=False):
    """앞뒤 무음만 다듬고(말 중간은 건드리지 않음) 속도·톤 정리, 영상 프레임 단위로 길이 맞춤"""
    # 앞 무음만 자른다. 뒤쪽은 자르지 않아서 문장 끝 발음이 잘리지 않게 함
    trim = "silenceremove=start_periods=1:start_threshold=-60dB:start_silence=0.03"
    af = f"aresample=24000,{trim}"
    pitch = float(os.environ.get("VOICE_PITCH", "1.0")) if dark else 1.0
    if abs(pitch - 1.0) > 0.005:
        af += f",asetrate={int(24000 * pitch)},aresample=24000"
    tempo = speed / pitch
    if abs(tempo - 1.0) > 0.01:
        af += f",atempo={tempo:.4f}"
    if dark:
        af += ",equalizer=f=160:t=q:w=1.2:g=1.5,acompressor=threshold=0.2:ratio=2:attack=15:release=250"
    af += ",afade=t=in:d=0.02,areverse,afade=t=in:d=0.06,areverse"
    tmp = Path(str(dst) + ".tmp.wav")
    run(["ffmpeg", "-y", "-i", str(src), "-af", af, "-ar", "44100", "-ac", "2", str(tmp)])
    import math
    PAUSE = float(os.environ.get("SENTENCE_PAUSE", "0.7"))   # 문장 끝 뒤 쉼(초)
    D = math.ceil((duration(tmp) + PAUSE) * FPS) / FPS          # 쉼 + 프레임 정렬
    run(["ffmpeg", "-y", "-i", str(tmp), "-af", f"apad,atrim=0:{D:.4f}", "-ar", "44100", "-ac", "2", str(dst)])
    tmp.unlink()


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


def clean_sub(t):
    return re.sub(r"(?<!\d)[.,]|[.,](?!\d)", "", t).strip()


def split_subs(text, max_len=28):
    """나레이션 -> 화면 자막 조각 (문장부호 기준, 한 조각 최대 max_len자)"""
    parts = [p.strip() for p in re.split(r"(?<=[,.?!])\s+", text) if p.strip()]
    chunks = []
    for p in parts:
        if chunks and len(chunks[-1]) + len(p) + 1 <= max_len:
            chunks[-1] += " " + p
            continue
        words = p.split()
        while len(" ".join(words)) > max_len:       # 너무 길면 어절 단위로 비슷한 길이로 자름
            total = len(" ".join(words))
            best, acc = 1, 0
            cands = [k for k in range(1, len(words)) if len(" ".join(words[:k])) <= max_len] or [1]
            best = min(cands, key=lambda k: break_score(words[:k], words[k:]))
            chunks.append(" ".join(words[:best]))
            words = words[best:]
        chunks.append(" ".join(words))
    return [c for c in chunks if clean_sub(c)]


BOUND = {"건", "채", "것", "수", "줄", "때", "뿐", "만큼", "듯", "적", "데", "바", "중", "뒤", "전", "후"}
PARTICLE_END = ("이", "가", "을", "를", "은", "는", "에", "서", "고", "며", "지만", "의", "도", "로", "과", "와", "면")


def break_score(a_words, b_words):
    """줄을 나눌 위치 점수 (낮을수록 좋음): 길이 균형 + 한국어 끊어 읽기"""
    a, b = " ".join(a_words), " ".join(b_words)
    sc = abs(len(a) - len(b)) + (0 if len(a) >= len(b) else 1.5)
    last, nxt = a_words[-1], b_words[0]
    if nxt in BOUND or nxt.startswith(tuple(w for w in BOUND if len(w) > 1)):
        sc += 12                                   # "찾은 / 건", "향한 / 채" 금지
    if len(last) == 1:
        sc += 10                                   # "단 한 / 사람" 금지
    if last.endswith(PARTICLE_END):
        sc -= 2                                    # 조사 뒤에서 끊기 선호
    return sc


def sub_lines(text, one_line=15):
    """기묘한 밤 스타일: 짧으면 한 줄, 길면 자연스럽게 끊어 두 줄"""
    text = clean_sub(text)
    words = text.split()
    if len(text) <= one_line or len(words) < 2:
        return [text]
    best = min(range(1, len(words)), key=lambda k: break_score(words[:k], words[k:]))
    return [" ".join(words[:best]), " ".join(words[best:])]


def render_sub(text, out, color="white", start=66):
    from PIL import Image, ImageDraw, ImageFont
    lines = sub_lines(text)
    tmp = ImageDraw.Draw(Image.new("RGB", (10, 10)))
    size = start
    f = ImageFont.truetype(FONT_BOLD, size)
    while max(tmp.textlength(l, font=f) for l in lines) > W - 90 and size > 44:   # 화면 밖으로 안 나가게
        size -= 2
        f = ImageFont.truetype(FONT_BOLD, size)
    widths = [tmp.textlength(l, font=f) for l in lines]
    lh, pad = max(88, int(size * 1.3)), 22
    w = int(max(widths)) + pad * 2
    h = lh * len(lines) + pad
    im = Image.new("RGBA", (W, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    x0 = (W - w) // 2
    d.rectangle([x0, 0, x0 + w, h], fill=(0, 0, 0, 255))
    for i, (l, lw) in enumerate(zip(lines, widths)):
        d.text(((W - lw) / 2, pad / 2 + i * lh), l, font=f, fill=color)
    im.save(out)


def first_frame(video, out):
    run(["ffmpeg", "-y", "-ss", "1", "-i", str(video), "-frames:v", "1", str(out)])
    return out


_WHISPER = None
_ALIGN = None


def asr_words(path, script_text=None):
    """대본을 음성에 맞추는 강제 정렬(WhisperX) -> 단어별 (단어, 시작초, 끝초).
    대본 글자를 알고 있으니 음성 인식 대신 정렬을 씀. 실패하면 음성 인식(faster-whisper)으로, 그것도 안 되면 None."""
    global _WHISPER, _ALIGN
    if os.environ.get("NO_ASR"):
        return None
    if script_text:
        try:
            import whisperx
            audio = whisperx.load_audio(str(path))
            if _ALIGN is None:
                _ALIGN = whisperx.load_align_model(language_code="ko", device="cpu")
            model_a, meta = _ALIGN
            dur = len(audio) / 16000.0
            res = whisperx.align([{"text": script_text, "start": 0.0, "end": dur}], model_a, meta, audio, "cpu",
                                 return_char_alignments=False)
            out = [(w["word"], float(w["start"]), float(w["end"]))
                   for sg in res.get("segments", []) for w in sg.get("words", []) if "start" in w and "end" in w]
            if out:
                print(f"  [자막] 강제 정렬 성공: 단어 {len(out)}개")
                return out
        except Exception as e:
            print(f"  강제 정렬 실패({str(e)[:120]}) -> 음성 인식으로 대체")
    try:
        from faster_whisper import WhisperModel
        if _WHISPER is None:
            _WHISPER = WhisperModel(os.environ.get("ASR_MODEL", "small"), device="cpu", compute_type="int8",
                                    download_root=str(CACHE / "whisper"))
        segs, _ = _WHISPER.transcribe(str(path), language="ko", word_timestamps=True, beam_size=3)
        out = [(w.word, w.start, w.end) for sg in segs for w in (sg.words or [])]
        return out or None
    except Exception as e:
        print(f"  음성 인식 실패({e}) -> 글자 비율로 자막 배치")
        return None


def align_chunks(words, chunk_texts, dur):
    """대본 자막 조각을 인식된 단어 시간에 맞춤. 조각마다 (시작, 끝) 초 목록, 맞지 않으면 None"""
    from difflib import SequenceMatcher
    norm = lambda t: re.sub(r"[^가-힣0-9]", "", t)
    ref, bounds = "", []
    for c in chunk_texts:
        n = norm(c)
        bounds.append((len(ref), len(ref) + len(n)))
        ref += n
    hyp, hs, he = "", [], []
    for w, a, b in words:
        for ch in norm(w):
            hyp += ch
            hs.append(a)
            he.append(b)
    if not ref or not hyp:
        return None
    sm = SequenceMatcher(None, ref, hyp, autojunk=False)
    if sm.ratio() < 0.6:
        print(f"  음성 인식 글자 일치율 낮음({sm.ratio():.2f}) -> 글자 비율로 자막 배치")
        return None
    mp = {}
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            for r in range(i1, i2):
                mp[r] = j1 + (r - i1)
    spans, last_end = [], 0.0
    for k, (rs, re_) in enumerate(bounds):
        idx = [mp[x] for x in range(rs, re_) if x in mp]
        if idx:
            st = max(0.0, hs[min(idx)] - 0.05)
            en = min(dur, he[max(idx)] + 0.12)
        else:
            st, en = last_end, last_end
        st = max(st, last_end)
        spans.append((st, max(en, st + 0.2)))
        last_end = spans[-1][1]
    return spans


def make_clip(i, cut, kind, src, bg, aud, work, snow):
    clip = work / f"clip_{i:02d}.mp4"
    dur = round(duration(aud) * FPS) / FPS
    frames = int(round(dur * FPS))
    chunks = split_subs(cut["narration"])
    # 음성으로 읽는 길이 기준으로 자막 시간 배분 (11,000년 -> 만천년 등), 컷 끝 쉼은 제외
    weights = [max(1, len(clean_sub(say(c)).replace(" ", ""))) for c in chunks]
    total = sum(weights)
    active = max(0.5, dur - float(os.environ.get("SENTENCE_PAUSE", "0.7")))
    # 자막 조각 경계를 컷 음성의 실제 쉼 위치에 맞춤 (쉼이 부족하면 글자 수 비율로 대체)
    sil_in = [(a, b) for a, b in silences(aud, noise="-35dB", d=0.15) if a > 0.2 and b < dur - 0.2]
    cuts_t = None
    if len(chunks) > 1 and len(sil_in) >= len(chunks) - 1:
        # 각 자막 경계의 목표 시점(글자 비율)에 가장 가까운 쉼을 골라, 순서를 지키며 배치
        mids = [((a + b) / 2, b - a) for a, b in sil_in]
        cuts_t, cum, last = [], 0, 0.0
        for k in range(len(chunks) - 1):
            cum += weights[k]
            target = active * cum / total
            cands = [(abs(m - target), m) for m, _ in mids if m > last + 0.3]
            if not cands:
                cuts_t = None
                break
            dist, m = min(cands)
            if dist > 1.5:       # 가까운 쉼이 없으면 글자 비율 시점을 사용
                m = target
            cuts_t.append(m)
            last = m
    spans = None
    if len(chunks) >= 1:
        words = asr_words(aud, " ".join(say(c) for c in chunks))
        if words:
            spans = align_chunks(words, [say(c) for c in chunks], dur)
    if spans is None:   # 음성 인식이 안 되면 쉼 위치 또는 글자 비율로 배치
        print("  [자막] 예전 방식(쉼/글자 비율)으로 배치")
        spans, t = [], 0.0
        for k in range(len(chunks)):
            if cuts_t:
                t = 0.0 if k == 0 else cuts_t[k - 1]
                end_k = dur + 1 if k == len(chunks) - 1 else cuts_t[k]
            else:
                span = active * weights[k] / total
                end_k = dur + 1 if k == len(chunks) - 1 else t + span
            spans.append((t, end_k))
            t = end_k
    subs = []
    shift = float(cut.get("sub_shift", 0) or 0)   # 대본의 sub_shift(초): 음수=자막을 앞당김, 양수=늦춤
    for k, c in enumerate(chunks):
        t, end_k = spans[k]
        t = max(0.0, t + shift)
        end_k = max(t + 0.2, end_k + shift)
        f = work / f"sub_{i:02d}_{k}.png"
        if cut.get("sub_style") == "horror":
            render_sub(c, f, "#ff3b3b", start=84)
        else:
            render_sub(c, f)
        subs.append((f, t, end_k))

    inputs = ["-loop", "1", "-framerate", str(FPS), "-i", str(bg)]
    if kind == "image":
        inputs += ["-i", str(src)]
        z = "min(zoom+0.0012,1.18)" if i % 2 else "if(eq(on,1),1.18,max(zoom-0.0012,1.0))"
        px = "iw/2-(iw/zoom/2)" if i % 3 else "(iw-iw/zoom)*on/" + str(frames)   # 가끔 옆으로 흐르는 움직임
        sc = (f"[1:v]scale={SCENE_W * 2}:{SCENE_H * 2}:force_original_aspect_ratio=increase,"
              f"crop={SCENE_W * 2}:{SCENE_H * 2},"
              f"zoompan=z='{z}':x='{px}':y='ih/2-(ih/zoom/2)':d={frames}:s={SCENE_W}x{SCENE_H}:fps={FPS}")
    elif kind == "doc":
        inputs += ["-loop", "1", "-framerate", str(FPS), "-i", str(src)]
        sc = (f"[1:v]scale=1240:-2,crop={SCENE_W}:{SCENE_H}:(iw-{SCENE_W})/2:"
              f"'min(ih-{SCENE_H},ih*0.12+(ih*0.45)*t/{dur:.2f})',"
              f"eq=contrast=1.15:brightness=-0.03:saturation=0.6,colorbalance=rs=0.05:bs=-0.05,vignette=PI/4")
    elif kind == "rendered":   # HyperFrames·블렌더로 만든 영상: 색보정 없이 그대로
        inputs += ["-stream_loop", "-1", "-i", str(src)]
        sc = f"[1:v]scale={SCENE_W}:{SCENE_H}:force_original_aspect_ratio=increase,crop={SCENE_W}:{SCENE_H},fps={FPS},setpts=PTS-STARTPTS"
    elif kind == "video":
        inputs += ["-stream_loop", "-1", "-i", str(src)]
        sc = (f"[1:v]scale={SCENE_W}:{SCENE_H}:force_original_aspect_ratio=increase,"
              f"crop={SCENE_W}:{SCENE_H},fps={FPS},setpts=PTS-STARTPTS,"
              f"eq=saturation=0.45:brightness=-0.07:contrast=1.1,"
              f"colorbalance=rs=-0.08:bs=0.12:rm=-0.05:bm=0.08")
    else:  # graphic (PNG 연속 이미지)
        inputs += ["-framerate", str(FPS), "-i", str(src)]
        sc = f"[1:v]fps={FPS}"
    inputs += ["-i", str(aud)]

    fx = cut.get("fx", [])
    if kind != "graphic":
        sc += ",noise=alls=4:allf=t,eq=brightness='0.025*sin(2*PI*t*2.3)':eval=frame"  # 필름 질감 + 깜빡임
    vis = MOODS.get(cut.get("_mood", ""), {}).get("visual")
    if vis == "shock":      # 번쩍 + 순간 흔들림
        sc += (f",eq=brightness='if(lt(t,0.07),0.4,0)':eval=frame,scale={SCENE_W + 30}:{SCENE_H + 18},"
               f"crop={SCENE_W}:{SCENE_H}:x='15+if(lt(t,0.5),12*sin(t*60),0)':y='9+if(lt(t,0.5),7*sin(t*47),0)'")
    elif vis == "tension" and kind != "graphic":
        sc += f",scale={SCENE_W + 16}:{SCENE_H + 10},crop={SCENE_W}:{SCENE_H}:x='8+3*sin(t*7)':y='5+2*sin(t*9)'"
    elif vis == "cold" and kind != "graphic":
        sc += ",eq=saturation=0.55,colorbalance=bs=0.12:bm=0.08:rs=-0.06"
    elif vis == "sad" and kind != "graphic":
        sc += ",eq=saturation=0.4:brightness=-0.03"
    if cut.get("_ending") or vis == "dark":
        sc += f",vignette=angle='PI/5+PI/5*t/{dur:.2f}':eval=frame"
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
    fc += f"[0:v]{last}overlay=0:{SCENE_Y}:shortest=1[base0];"
    n_in = 4 if ("snow" in fx and snow) else 3
    prev = "[base0]"
    for k, (f, a, b) in enumerate(subs):
        inputs += ["-loop", "1", "-framerate", str(FPS), "-i", str(f)]
        nxt = f"[base{k + 1}]"
        fc += f"{prev}[{n_in + k}:v]overlay=0:{SUB_Y}:enable='between(t,{a:.2f},{b:.2f})'{nxt};"
        prev = nxt
    fc += f"{prev}format=yuv420p[v]"
    run(["ffmpeg", "-y", *inputs, "-filter_complex", fc, "-map", "[v]", "-map", "2:a", "-af", "apad",
         "-t", f"{dur:.2f}", "-r", str(FPS), "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
         "-c:a", "aac", "-ar", "44100", "-ac", "2", str(clip)])
    return clip


FINAL_V = ["-c:v", "libx264", "-preset", "medium", "-crf", "23", "-maxrate", "6M", "-bufsize", "12M",
           "-pix_fmt", "yuv420p", "-movflags", "+faststart"]   # 60초 기준 약 30~45MB


def mix_sound(joined, final, clips, data, work):
    """직접 만든 배경음(저작권 없음): 낮은 드론 + 바람 소리 + 충격음. 목소리가 나오면 배경음이 자동으로 작아짐"""
    D = duration(joined) + 0.5
    drone, wind, boom = work / "drone.wav", work / "wind.wav", work / "boom.wav"
    run(["ffmpeg", "-y", "-f", "lavfi", "-i",
         f"aevalsrc='0.30*sin(2*PI*55*t)*(0.65+0.35*sin(2*PI*0.07*t))"
         f"+0.18*sin(2*PI*82.41*t+0.8*sin(2*PI*0.05*t))"
         f"+0.07*sin(2*PI*164.8*t)*(0.5+0.5*sin(2*PI*0.13*t))':s=44100:d={D:.2f}",
         "-af", "lowpass=f=500,afade=t=in:d=1.5", "-ac", "2", str(drone)])
    run(["ffmpeg", "-y", "-f", "lavfi", "-i", f"anoisesrc=color=brown:amplitude=0.6:d={D:.2f}:r=44100",
         "-af", "bandpass=f=420:w=500,volume='0.55+0.45*sin(2*PI*0.09*t)':eval=frame,afade=t=in:d=2",
         "-ac", "2", str(wind)])
    run(["ffmpeg", "-y", "-f", "lavfi", "-i",
         "aevalsrc='0.9*sin(2*PI*(70-35*t)*t)*exp(-2.8*t)+0.25*random(0)*exp(-14*t)':s=44100:d=1.8",
         "-af", "lowpass=f=900", "-ac", "2", str(boom)])
    # 충격음 위치: 첫 컷 + 그래픽 컷 시작
    times, t, t_end, spans = [], 0.0, 1e9, []
    for i, (c, cut) in enumerate(zip(clips, data["cuts"]), 1):
        m = MOODS.get(cut.get("_mood", ""), {})
        if i == 1 or cut.get("graphic") or "boom" in cut.get("fx", []) or cut.get("_ending") or m.get("boom"):
            times.append(int(t * 1000))
        if cut.get("_ending"):
            t_end = t
        d = duration(c)
        spans.append((t, t + d, m.get("bed", 1.0), m.get("layer")))
        t += d
    n = len(times)
    bed_expr = "1"
    for a, b, v, _ in reversed(spans):
        bed_expr = f"if(between(t,{a:.2f},{b:.2f}),{v},{bed_expr})"
    heart_on = "+".join(f"between(t,{a:.2f},{b:.2f})" for a, b, _, l in spans if l == "heart") or "0"
    whine_on = "+".join(f"between(t,{a:.2f},{b:.2f})" for a, b, _, l in spans if l == "whine") or "0"
    heart, whine = work / "heart.wav", work / "whine.wav"
    run(["ffmpeg", "-y", "-f", "lavfi", "-i",
         f"aevalsrc='0.9*sin(2*PI*48*t)*(exp(-18*mod(t,0.86))+0.7*exp(-18*mod(t-0.22,0.86))*gte(mod(t,0.86),0.22))':s=44100:d={D:.2f}",
         "-af", f"lowpass=f=150,volume='0.5*gt({heart_on},0)':eval=frame", "-ac", "2", str(heart)])
    run(["ffmpeg", "-y", "-f", "lavfi", "-i",
         f"aevalsrc='0.05*sin(2*PI*1180*t)*(0.5+0.5*sin(2*PI*0.4*t))+0.04*sin(2*PI*1245*t)':s=44100:d={D:.2f}",
         "-af", f"volume='0.6*gt({whine_on},0)':eval=frame", "-ac", "2", str(whine)])
    fc = ("[0:a]aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=stereo,asplit=2[v1][v2];"
          "[1:a]aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=stereo[dr];[2:a]aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=stereo[wi];"
          "[4:a]aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=stereo[hb];[5:a]aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=stereo[wh];"
          "[dr][wi][hb][wh]amix=inputs=4:normalize=0,volume=0.22,aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=stereo,"
          f"volume='{bed_expr}':eval=frame[bed];"
          "[bed][v1]sidechaincompress=threshold=0.04:ratio=8:attack=15:release=450[duck];")
    if n:
        fc += f"[3:a]aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=stereo,volume=0.55,asplit={n}" + "".join(f"[b{k}]" for k in range(n)) + ";"
        fc += "".join(f"[b{k}]adelay={ms}|{ms}[d{k}];" for k, ms in enumerate(times))
    fc += "[v2][duck]" + "".join(f"[d{k}]" for k in range(n)) + \
          f"amix=inputs={2 + n}:normalize=0:duration=first,loudnorm=I=-14:TP=-1.5:LRA=11[a]"
    run(["ffmpeg", "-y", "-i", str(joined), "-i", str(drone), "-i", str(wind), "-i", str(boom),
         "-i", str(heart), "-i", str(whine), "-filter_complex", fc, "-map", "0:v", "-map", "[a]", *FINAL_V,
         "-c:a", "aac", "-b:a", "192k", "-ar", "44100", str(final)])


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
    voice = chosen_voice()

    import graphics
    snow = None
    if any("snow" in c.get("fx", []) for c in data["cuts"]):
        pat = graphics.render_snow(work / "snow")
        snow = work / "snow.mov"
        run(["ffmpeg", "-y", "-framerate", str(FPS), "-i", str(pat), "-c:v", "png", str(snow)])

    used, credits, scenes, clips, auds = set(), [], {}, [], []
    last_still = None
    n_cuts = len(data["cuts"])
    segs = narrate_whole(data["cuts"], tts_style, work)      # 전체를 한 번에 읽혀 자연스럽게
    for i, cut in enumerate(data["cuts"], 1):
        ending = i == n_cuts and data.get("eerie_ending", True)
        cut["_ending"] = ending
        cut["_mood"] = mood_of(i, n_cuts, cut)
        if segs:
            raw = segs[i - 1]
        else:
            st = tts_style + " 이 문장은 " + MOODS[cut["_mood"]]["voice"] + "."
            raw = CACHE / f"tts_{key(say(cut['narration']), st, voice)}.wav"   # 음성용 문장 기준 (예전 오대 음성 재사용 방지)
            if not raw.exists():
                gen_audio(cut["narration"], st, raw)
        aud = work / f"aud_{i:02d}.wav"
        tighten_audio(raw, aud, speed, data.get("dark_voice", True), ending=ending)
        auds.append(aud)

        ref = cut.get("image_from")
        if ref:
            kind, src, still = scenes[ref]
        elif cut.get("hf") or cut.get("blender"):   # HyperFrames 그래픽 또는 블렌더 3D 장면
            try:
                dur_s = duration(aud) + 0.2
                if cut.get("hf"):
                    from hf_render import render_hf
                    mp4 = render_hf(cut["hf"], dur_s, work / f"hf_{i:02d}.mp4")
                else:   # 블렌더 장면은 파이썬 3.13 단계에서 미리 만들어 둔 파일을 쓴다
                    mp4 = Path(__file__).parent / "blender_out" / f"{Path(sys.argv[1]).stem}_{key(cut['narration'])}.mp4"
                    if not mp4.exists():
                        raise RuntimeError("블렌더 장면 파일이 없습니다")
                kind, src = "rendered", str(mp4)
                still = first_frame(src, work / f"still_{i:02d}.jpg")
            except Exception as e:
                print(f"  그래픽 렌더 실패({e}) -> 기본 장면으로 대체")
                kind, src = scene_source(cut, style, used, credits, data.get("photo_block", []))
                still = first_frame(src, work / f"still_{i:02d}.jpg") if kind == "video" else src
        elif cut.get("graphic"):
            try:   # 방송용 그래픽 (웹 애니메이션 녹화)
                from motion.render import render_graphic as motion_graphic
                pat, still = motion_graphic(cut["graphic"], duration(aud) + 0.2, work / f"g_{i:02d}",
                                            tag=data.get("case_tag", "CASE FILE"))
            except Exception as e:
                print(f"  고급 그래픽 실패({e}) -> 기본 그래픽")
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
        # 화면 조각 캐시: 대본·음성 길이·장면이 같으면 다시 그리지 않음 (CLIP_VER 올리면 전체 다시 그림)
        cut.setdefault("sub_shift", data.get("sub_shift", 0))
        ck = CACHE / ("clip_" + key(CLIP_VER, cut["narration"], cut["_mood"], str(round(duration(aud), 2)), kind,
                                    Path(str(src)).name, json.dumps(cut.get("fx", [])), str(ending),
                                    json.dumps(title_lines, ensure_ascii=False), data.get("case_tag", ""),
                                    json.dumps(cut.get("graphic"), sort_keys=True, ensure_ascii=False), *([cut["sub_style"]] if cut.get("sub_style") else [])) + ".mp4")
        clip = work / f"clip_{i:02d}.mp4"
        if ck.exists():
            shutil.copy(ck, clip)
            print(f"컷 {i} 화면 재사용 (캐시)")
        else:
            clip = make_clip(i, cut, kind, src, bg, aud, work, snow)
            shutil.copy(clip, ck)
        clips.append(clip)
        print(f"컷 {i}/{len(data['cuts'])} 완료 ({kind})")

    # 영상은 그대로 잇고, 나레이션은 끊김 없이 한 줄로 이어 붙여 합침 (이음새 잡음 방지)
    lst = work / "list.txt"
    lst.write_text("".join(f"file '{c.resolve()}'\n" for c in clips), encoding="utf-8")
    alst = work / "alist.txt"
    alst.write_text("".join(f"file '{a.resolve()}'\n" for a in auds), encoding="utf-8")
    vonly, narr = work / "video_only.mp4", work / "narration.wav"
    run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(lst), "-an", "-c", "copy", str(vonly)])
    run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(alst), "-c:a", "pcm_s16le", str(narr)])
    joined = work / "joined.mkv"
    run(["ffmpeg", "-y", "-i", str(vonly), "-i", str(narr), "-map", "0:v", "-map", "1:a",
         "-c:v", "copy", "-c:a", "pcm_s16le", "-shortest", str(joined)])
    final = out_dir / f"{slug}.mp4"
    if data.get("bgm", True):
        mix_sound(joined, final, clips, data, work)
    else:
        run(["ffmpeg", "-y", "-i", str(joined), *FINAL_V,
             "-af", "loudnorm=I=-14:TP=-1.5:LRA=11", "-c:a", "aac", "-b:a", "192k", "-ar", "44100", str(final)])

    # 실제 사진·영상 출처 (유튜브 설명란에 붙여넣기)
    if credits:
        lines = ["[사진·영상 출처]"]
        for c in credits:
            lines.append(f"- {c['title']} / {c['author']} / {c['license']} / {c['page']}")
        (out_dir / f"{slug}_credits.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
        print("\n".join(lines))
    # 수동 업로드용: 제목·설명·태그를 한 파일에 (출처 포함)
    up = [f"[제목]\n{data.get('title', '')}", f"[설명]\n{data.get('yt_description', '')}"]
    cf = out_dir / f"{slug}_credits.txt"
    if cf.exists():
        up.append(cf.read_text(encoding="utf-8"))
    if data.get("sources"):
        up.append("[참고 자료]\n" + "\n".join(data["sources"]))
    up.append("※ 일부 장면은 AI로 재연한 이미지입니다.\n#shorts #미스터리 #기묘한기록")
    if data.get("tags"):
        up.append("[태그]\n" + ", ".join(data["tags"]))
    up.append("[업로드 시 체크] '변경되거나 합성된 콘텐츠' -> 예")
    (out_dir / f"{slug}_upload.txt").write_text("\n\n".join(up) + "\n", encoding="utf-8-sig")
    print(f"완성: {final} ({duration(final):.1f}초)")


if __name__ == "__main__":
    if len(sys.argv) > 2 and sys.argv[1] == "--photo-test":
        res = commons_search(sys.argv[2], limit=50)
        print(f"'{sys.argv[2]}' 쓸 수 있는 사진 {len(res)}장")
        for r in res[:40]:
            print(f"- {r['title']} | {r['license']} | {r['author'][:40]}\n  {r.get('desc','')[:150]}\n  {r['page']}")
        sys.exit(0)
    if not FONT_BLACK or not FONT_BOLD:
        sys.exit("한글 폰트(Noto Sans CJK)를 찾지 못했습니다.")
    main(sys.argv[1])
