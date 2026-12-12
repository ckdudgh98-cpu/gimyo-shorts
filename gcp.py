"""구글 클라우드 공통: 인증 토큰, 프로젝트, Gemini 호출 (Cloud Shell과 Cloud Build 둘 다 동작)"""
import json
import os
import subprocess
import time
import urllib.error
import urllib.request

_tok = {"v": None, "t": 0}


def _meta(path):
    req = urllib.request.Request("http://metadata.google.internal/computeMetadata/v1/" + path,
                                 headers={"Metadata-Flavor": "Google"})
    with urllib.request.urlopen(req, timeout=5) as r:
        return r.read().decode()


def project():
    p = os.environ.get("PROJECT_ID") or os.environ.get("GOOGLE_CLOUD_PROJECT")
    if p:
        return p
    try:
        return _meta("project/project-id")
    except Exception:
        out = subprocess.run("gcloud config get-value project", shell=True, capture_output=True, text=True).stdout
        return out.strip() or "gimyo-render"


def token():
    if _tok["v"] and time.time() - _tok["t"] < 1800:
        return _tok["v"]
    try:   # Cloud Build
        v = json.loads(_meta("instance/service-accounts/default/token"))["access_token"]
    except Exception:   # Cloud Shell
        v = subprocess.run("gcloud auth print-access-token", shell=True, capture_output=True, text=True).stdout.strip()
    _tok.update(v=v, t=time.time())
    return v


def post(url, body, timeout=300):
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers={
        "Authorization": f"Bearer {token()}", "Content-Type": "application/json", "x-goog-user-project": os.environ.get("PROJECT_ID", ""),
        "x-goog-user-project": project()})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def studio_post(model, body, timeout=300):
    """Google AI Studio(무료, GEMINI_API_KEY) 호출"""
    b = json.loads(json.dumps(body))
    if "tools" in b:
        b["tools"] = [{"google_search": {}}]
    req = urllib.request.Request(
        f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
        data=json.dumps(b).encode(), headers={"x-goog-api-key": os.environ["GEMINI_API_KEY"],
                                              "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"AI Studio {model} {e.code}: {e.read().decode(errors='replace')[:300]}")


def post_any(model, url, body):
    """무료 AI Studio를 먼저 쓰고, 안 되면 Vertex로"""
    key = os.environ.get("GEMINI_API_KEY", "")
    if key and key != "none":
        try:
            return studio_post(model, body)
        except Exception as e:
            print(f"  AI Studio {model} 실패 -> Vertex 시도 ({str(e)[:300]})")
    return post(url, body)


TEXT_MODELS = ["gemini-3.1-pro", "gemini-3.1-flash", "gemini-2.5-pro", "gemini-2.5-flash"]


def gemini(parts, json_out=False, search=False, models=None, temperature=0.7):
    """Gemini 호출. parts: 문자열 또는 parts 목록. 모델 이름이 없으면 다음 모델로 자동 전환."""
    if isinstance(parts, str):
        parts = [{"text": parts}]
    body = {"contents": [{"role": "USER", "parts": parts}],
            "generationConfig": {"temperature": temperature}}
    if json_out:
        body["generationConfig"]["responseMimeType"] = "application/json"
    if search:
        body["tools"] = [{"googleSearch": {}}]
    last = ""
    for m in (models or [os.environ.get("TEXT_MODEL")] + TEXT_MODELS):
        if not m:
            continue
        url = (f"https://aiplatform.googleapis.com/v1/projects/{project()}/locations/global/"
               f"publishers/google/models/{m}:generateContent")
        try:
            resp = post_any(m, url, body)
        except urllib.error.HTTPError as e:
            last = f"{m} {e.code}: {e.read().decode()[:300]}"
            if e.code in (400, 404, 403):
                print(f"  모델 {m} 사용 불가 -> 다음 모델 ({last[:100]})")
                continue
            raise
        text = "".join(p.get("text", "") for p in resp["candidates"][0]["content"].get("parts", []))
        if json_out:
            t = text.strip()
            if t.startswith("```"):
                t = t.split("\n", 1)[1].rsplit("```", 1)[0]
            return json.loads(t)
        return text
    raise RuntimeError(f"Gemini 호출 실패: {last}")


def gsutil(cmd):
    return subprocess.run(f"gsutil -q {cmd}", shell=True, capture_output=True, text=True)


def bucket():
    return f"shorts-{project()}"
