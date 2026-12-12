#!/usr/bin/env python3
"""쇼츠 설명란 · 태그 · 제목 · 댓글 · 썸네일 분석 -> analysis_meta/<영상ID>.json, meta_formula.json
사용 (Cloud Shell, YOUTUBE_TOKEN 비밀값이 있어야 함):
  export YOUTUBE_TOKEN=$(gcloud secrets versions access latest --secret=YOUTUBE_TOKEN)
  export GEMINI_API_KEY=$(gcloud secrets versions access latest --secret=GEMINI_API_KEY)
  python3 analyze_meta.py
주의: 영상 파일만 보고는 제목·설명·태그·댓글·썸네일을 알 수 없어서, YouTube Data API로 가져와서 분석한다.
고정댓글은 API에 '고정' 표시가 없어서, 가장 위 댓글을 고정댓글 후보로 본다(추정).
"""
import base64
import json
import os
import re
import sys
import urllib.parse
import urllib.request
from pathlib import Path

import gcp
import upload

META = """너는 유튜브 쇼츠 채널 메타데이터 분석가다. 아래 여러 편의 제목, 설명란 전문, 태그, 상위 댓글(고정댓글 후보),
썸네일 이미지(첨부)를 보고, 조회수가 높은 영상이 공통으로 쓴 방식을 뽑아라. 조회수 높은 쪽에 무게를 둬라.
사소한 것까지 빠뜨리지 마. JSON 하나로만 답해:
{
 "title": {"length_chars": "", "patterns": [""], "numbers_used": "", "examples_good": [""], "rules": [""]},
 "description": {"structure": "첫 줄 훅/본문/해시태그/링크 등 순서", "first_line_pattern": "", "length_chars": "", "hashtags_count": "", "keywords_position": "", "examples_good": [""], "rules": [""]},
 "tags": {"count": "", "patterns": [""], "rules": [""]},
 "pinned_comment": {"likely_pattern": "질문/반응 유도/정보 보충/채널 소개 등", "examples_good": [""], "rules": [""]},
 "thumbnail": {"layout": "", "text_on_thumb": "", "font_color_style": "", "face_or_object": "", "background": "", "rules": [""]},
 "upload_timing": {"note": "게시 요일·시간이 데이터에 있으면 패턴"},
 "top_rules_for_channel": ["우리 채널이 따를 메타데이터 규칙 10개 이상, 구체적으로"],
 "confidence": "high/medium/low"
}
데이터:
"""

API = "https://www.googleapis.com/youtube/v3"


def yt_id(url):
    m = re.search(r"(?:shorts/|v=|youtu\.be/)([A-Za-z0-9_-]{11})", url)
    return m.group(1) if m else None


def get_json(url, tok):
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {tok}"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read().decode("utf-8"))


def fetch_thumb(vid):
    for name in ("maxresdefault.jpg", "hqdefault.jpg"):
        try:
            with urllib.request.urlopen(f"https://i.ytimg.com/vi/{vid}/{name}", timeout=30) as r:
                return r.read()
        except Exception:
            continue
    return None


def main():
    raw = os.environ.get("YOUTUBE_TOKEN", "").strip()
    if not raw or raw == "none":
        sys.exit("YOUTUBE_TOKEN이 비어 있습니다. export 명령을 다시 실행하거나, 유튜브 로그인이 안 됐다면 python3 upload.py setup 을 먼저 실행하세요.")
    cred = json.loads(raw)
    tok = upload.access_token(cred)
    refs = []
    for line in Path("refs.txt").read_text(encoding="utf-8").splitlines():
        if "|" in line and "shorts/" in line:
            url, _, v = [x.strip() for x in line.partition("|")]
            refs.append((yt_id(url), int("".join(c for c in v if c.isdigit()) or 0)))
    ids = [r[0] for r in refs]
    views = dict(refs)
    out = Path("analysis_meta")
    out.mkdir(exist_ok=True)

    vids = {}
    for i in range(0, len(ids), 50):
        chunk = ",".join(ids[i:i + 50])
        d = get_json(f"{API}/videos?part=snippet,statistics&id={chunk}", tok)
        for it in d.get("items", []):
            vids[it["id"]] = it
    print(f"[메타데이터] {len(vids)}편 가져옴")

    items = []
    parts = []
    for vid in ids:
        it = vids.get(vid)
        if not it:
            print(f"  없음: {vid}")
            continue
        sn = it["snippet"]
        try:
            c = get_json(f"{API}/commentThreads?part=snippet&videoId={vid}&order=relevance&maxResults=5", tok)
            comments = [x["snippet"]["topLevelComment"]["snippet"]["textDisplay"] for x in c.get("items", [])]
        except Exception:
            comments = []
        entry = {"id": vid, "views": views.get(vid, 0), "title": sn.get("title"), "description": sn.get("description"),
                 "tags": sn.get("tags", []), "publishedAt": sn.get("publishedAt"),
                 "top_comments_pinned_guess": comments[:1], "other_comments": comments[1:]}
        items.append(entry)
        (out / f"{vid}.json").write_text(json.dumps(entry, ensure_ascii=False, indent=2), encoding="utf-8")
        img = fetch_thumb(vid)
        if img:
            parts.append({"inline_data": {"mime_type": "image/jpeg", "data": base64.b64encode(img).decode()}})
            parts.append({"text": f"위 이미지는 영상 {vid}({views.get(vid,0)}회)의 썸네일이다."})

    items.sort(key=lambda x: -x["views"])
    print(f"[분석 중] 영상 {len(items)}편 + 썸네일 {len(parts)//2}장")
    body = [{"text": META + json.dumps(items, ensure_ascii=False)}] + parts
    result = gcp.gemini(body, json_out=True, temperature=0.3)
    Path("meta_formula.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print("\n=== 채널 메타데이터 규칙 ===")
    for r in result.get("top_rules_for_channel", []):
        print("-", r)
    print("\nmeta_formula.json 저장 완료")


if __name__ == "__main__":
    main()
