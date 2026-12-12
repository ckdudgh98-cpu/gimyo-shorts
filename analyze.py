#!/usr/bin/env python3
"""터진 쇼츠 분석 자동화 -> 채널 제작 공식(formula.json)

사용 (Cloud Shell):
  1) refs.txt 에 한 줄에 하나씩:  유튜브주소 | 조회수
       https://youtube.com/shorts/1G7NJmiTKtM | 1670000
  2) python3 analyze.py refs.txt
결과: analysis/영상ID.json (영상별 상세 분석), formula.json (공통 공식) -> 클라우드 저장소에도 보관
"""
import json
import re
import sys
from pathlib import Path

import gcp

PER_VIDEO = """너는 유튜브 쇼츠 분석 전문가다. 이 영상을 화면과 소리까지 아주 잘게 쪼개서 분석해.
JSON 하나로만 답해. 필드:
{
 "title_overlay": "화면 상단 고정 제목 문구(있으면)",
 "duration_sec": 숫자,
 "hook": {"first_line": "첫 문장 그대로", "type": "장면/숫자/질문/충격사실/인용 중", "seconds": 숫자},
 "beats": [{"start": 초, "end": 초, "role": "훅/배경/이상징후/반전/절정/해석/감정/연결", "narration": "그 구간 나레이션", "visual": "화면에 보이는 것"}],
 "subtitle": {"avg_seconds_per_caption": 숫자, "lines_per_caption": 숫자, "chars_per_line": 숫자,
              "punctuation": true/false, "position": "위/가운데/아래", "style": "박스/외곽선/색"},
 "visuals": {"avg_shot_seconds": 숫자, "sources": ["실제영상/실제사진/AI이미지/그래픽/문서 등 비율"], "motion": "줌/패닝/정지 등",
             "layout": "화면 구성 설명", "graphics": "인포그래픽/지도/타임라인 등 사용 여부와 방식"},
 "voice": {"gender": "", "pitch": "낮음/보통/높음", "tone": "어둡게/담담/긴장/밝게", "pace_chars_per_sec": 숫자,
           "pauses": "문장 사이 쉼 길이", "effects": "울림/필터 등"},
 "sound": {"bgm": "있음/없음 + 분위기", "sfx": ["효과음 종류와 위치"], "voice_vs_bgm": "배경음 크기"},
 "numbers_used": ["등장한 숫자들"],
 "ending": {"type": "감정한줄/열린결말/처음으로이어짐/구독유도", "last_line": "마지막 문장", "loops_to_start": true/false},
 "why_it_works": ["터진 이유 가설 3개"],
 "weaknesses": ["약점"]
}"""

AGGREGATE = """아래는 같은 장르(미스터리·세계사·기묘한 사건) 쇼츠 여러 편의 상세 분석과 조회수다.
조회수가 높은 영상에 더 큰 무게를 두고, 높은 영상과 낮은 영상의 차이에서 '터지는 원리'를 뽑아
우리 채널 '기묘한 기록'이 그대로 따를 제작 공식을 JSON으로 만들어. 근거가 약한 규칙은 confidence를 낮게.
{
 "summary": "한 문단 요약",
 "length_sec": 숫자, "cuts": 숫자,
 "hook_rules": [], "structure": [{"role": "", "share": 0.0~1.0, "rule": ""}],
 "subtitle_rules": {"seconds_per_caption": 숫자, "max_chars_per_line": 숫자, "lines": 숫자, "punctuation": false, "notes": ""},
 "visual_rules": [], "graphic_rules": [], "voice_rules": {"tone": "", "pace_chars_per_sec": 숫자, "notes": ""},
 "sound_rules": [], "ending_rules": [], "title_rules": [], "topic_rules": [],
 "do_not": [],
 "evidence": [{"rule": "", "confidence": "high/medium/low", "why": ""}]
}
데이터:
"""


def yt_id(url):
    m = re.search(r"(?:shorts/|v=|youtu\.be/)([A-Za-z0-9_-]{11})", url)
    return m.group(1) if m else None


def analyze_one(url):
    vid = yt_id(url)
    if vid:
        part = {"fileData": {"fileUri": f"https://www.youtube.com/watch?v={vid}", "mimeType": "video/*"}}
    elif url.startswith("gs://"):
        part = {"fileData": {"fileUri": url, "mimeType": "video/mp4"}}
    else:
        raise ValueError("유튜브 주소나 gs:// 영상만 됩니다")
    last = None
    for attempt in range(2):   # JSON이 깨지면 한 번 더 요청
        text = gcp.gemini([part, {"text": PER_VIDEO}], json_out=False, temperature=0.2)
        t = text.strip()
        if t.startswith("```"):
            t = t.split("\n", 1)[1].rsplit("```", 1)[0]
        try:
            return json.loads(t)
        except json.JSONDecodeError as e:
            last = (e, text)
    raise RuntimeError(f"JSON 형식 오류(재시도 실패): {last[0]}")


def main(refs_file):
    out = Path("analysis")
    out.mkdir(exist_ok=True)
    items = []
    for line in Path(refs_file).read_text(encoding="utf-8").splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        url, _, views = [x.strip() for x in line.partition("|")]
        views = int(re.sub(r"\D", "", views) or 0)
        key = yt_id(url) or Path(url).stem
        f = out / f"{key}.json"
        if f.exists():
            a = json.loads(f.read_text(encoding="utf-8"))
            print(f"[저장된 분석 사용] {url}")
        else:
            print(f"[분석 중] {url}")
            try:
                a = analyze_one(url)
            except Exception as e:
                print(f"  실패: {e}")
                continue
            f.write_text(json.dumps(a, ensure_ascii=False, indent=2), encoding="utf-8")
            print(f"  훅: {a.get('hook', {}).get('first_line', '')[:40]} / 길이 {a.get('duration_sec')}초")
        items.append({"url": url, "views": views, "analysis": a})
    if not items:
        sys.exit("분석된 영상이 없습니다.")
    items.sort(key=lambda x: -x["views"])
    print(f"\n[공식 만드는 중] 영상 {len(items)}편")
    formula = gcp.gemini(AGGREGATE + json.dumps(items, ensure_ascii=False), json_out=True, temperature=0.3)
    formula["based_on"] = [{"url": i["url"], "views": i["views"]} for i in items]
    Path("formula.json").write_text(json.dumps(formula, ensure_ascii=False, indent=2), encoding="utf-8")
    gcp.gsutil(f"cp formula.json gs://{gcp.bucket()}/formula.json")
    gcp.gsutil(f"-m cp analysis/*.json gs://{gcp.bucket()}/analysis/")
    print("\n=== 공식 요약 ===")
    print(formula.get("summary", ""))
    for r in formula.get("evidence", [])[:12]:
        print(f"- [{r.get('confidence')}] {r.get('rule')}")
    print("\nformula.json 저장 완료 (클라우드 저장소에도 보관). 이제 대본 자동 작성에 쓰입니다.")


def one(url):
    """영상 한 편만 분석해서 화면에 출력 (파일 저장 없음). 음성·효과음·음악·화면 포함"""
    vid = yt_id(url)
    part = {"fileData": {"fileUri": f"https://www.youtube.com/watch?v={vid}", "mimeType": "video/*"}} if vid else None
    if part is None:
        raise ValueError("유튜브 주소만 됩니다")
    text = gcp.gemini([part, {"text": PER_VIDEO}], json_out=False, temperature=0.2)
    t = text.strip()
    if t.startswith("```"):
        t = t.split("\n", 1)[1].rsplit("```", 1)[0]
    try:
        print(json.dumps(json.loads(t), ensure_ascii=False, indent=2))
    except json.JSONDecodeError:
        print("[JSON 형식이 깨져서 원문을 그대로 출력합니다]\n")
        print(text)
    Path("analysis_one.txt").write_text(text, encoding="utf-8")
    print("\n(원문 저장: analysis_one.txt)")


if __name__ == "__main__":
    if len(sys.argv) > 2 and sys.argv[1] == "--one":
        one(sys.argv[2])
    else:
        main(sys.argv[1] if len(sys.argv) > 1 else "refs.txt")
