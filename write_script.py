#!/usr/bin/env python3
"""주제 -> 사실 조사(구글 검색) -> 공식에 맞춘 대본 JSON 자동 작성

사용: python3 write_script.py "1872 메리 셀레스트호"
결과: script_<영문slug>.json (파이프라인이 바로 읽는 형식)
"""
import json
import os
import re
import sys
from pathlib import Path

import gcp

RESEARCH = """다음 실제 사건을 쇼츠 대본용으로 조사해. 구글 검색으로 확인된 사실만 써.
사건: {topic}
정리할 것: 정확한 날짜·장소·인원·숫자, 가장 기묘한 사실들(중요도 순), 공식 결론과 남은 논쟁,
흔히 퍼진 잘못된 정보(쓰면 안 되는 것), 영문 사건명, 위키미디어 커먼즈 분류 이름(있으면), 출처 URL 목록."""

WRITE = """너는 미스터리 쇼츠 채널 '기묘한 기록'의 대본 작가다. 아래 [공식]을 정확히 따르고,
[조사]에 있는 사실만 써서 약 {length}초짜리 대본 JSON을 만들어.

규칙:
- 컷 {cuts}개 안팎. 나레이션 글자 수 합계(공백 제외) {min_c}~{max_c}자.
- 한 컷 나레이션은 1~2문장, 자연스러운 한국어 구어체 다큐 톤. 숫자는 아라비아 숫자.
- 컷 1 = 가장 기묘한 사실 한 줄 훅. 마지막 컷 나레이션은 쉼표로 끝나서 컷 1 문장 앞에 붙으면 한 문장이 되게.
- 숫자(기온, 거리, 인원, 날짜)가 핵심인 컷 3~4개는 graphic 사용:
  counter {{"type":"counter","from":0,"to":숫자,"suffix":"단위","label":"설명"}}
  distance {{"type":"distance","from":"출발","to":"도착","value":"거리"}}
  timeline {{"type":"timeline","items":[["날짜","설명"],...]}} (3~4개)
  people {{"type":"people","total":n,"highlight":k,"label":"설명"}}
- graphic이 아닌 컷은 먼저 실제 자료로 찾을 수 있게 검색어를 넣어라 (AI 이미지는 최후의 수단):
  · video_query(영어 2~4단어, Pixabay 영상 검색용): 풍경·배경·분위기 컷에 반드시 넣어.
  · photo_query: 실제 기록 사진이 있을 법한 컷에는 'incategory:"커먼즈분류이름" 키워드' 형식으로 넣어.
  · image_prompt(영어, 사실적인 다큐 재연 장면, 사람 얼굴 클로즈업·시신·피 금지): 위 두 검색어로 실제 자료가 없을 것 같은 컷에만 예비로 넣어.
  photo_query 를 'incategory:"커먼즈분류이름" 키워드' 형식으로.
- fx: 눈/비/폭풍 장면은 ["snow"].
- mood: 컷마다 하나. calm(담담한 설명) / tension(긴장 고조) / shock(충격 사실·반전) / eerie(소름 돋는 디테일) /
  sad(희생·비극) / whisper(마지막 컷 전용). 컷 1은 shock, 마지막 컷은 whisper. 같은 mood가 3번 이상 연속되지 않게.
- title_lines: 상단 고정 2줄 (첫 줄 상황 10자 이내, 둘째 줄 핵심 이상점 12자 이내, 문장부호 없음).
- case_tag: "CASE FILE · 영문사건명 연도" 형식.

JSON 형식:
{{"title": "유튜브 제목(장소/연도+숫자+기묘한 결과, 40자 이내)",
  "yt_description": "설명란 2~3문장 + 출처 링크 목록",
  "tags": ["태그"...],
  "title_lines": ["", ""], "case_tag": "",
  "sources": ["url"...],
  "cuts": [{{"narration": "", "image_prompt": "", "video_query": "", "photo_query": "", "graphic": null, "fx": [], "mood": ""}}]}}

[공식]
{formula}

[조사]
{research}
"""

STYLE = ("cinematic documentary still, realistic historical reconstruction, desaturated cold palette, heavy film grain, "
         "volumetric fog, low-key lighting, 35mm lens, ominous atmosphere, wide 16:9 frame, no text, no watermark")


def load_formula():
    r = gcp.gsutil(f"cat gs://{gcp.bucket()}/formula.json")
    if r.returncode == 0 and r.stdout.strip().startswith("{"):
        return json.loads(r.stdout)
    return json.loads(Path("formula.json").read_text(encoding="utf-8"))


def clean(script):
    cuts = []
    for c in script["cuts"]:
        c = {k: v for k, v in c.items() if v not in (None, "", [], {})}
        if not c.get("graphic") and not c.get("image_prompt"):
            c["image_prompt"] = "ominous empty landscape related to the story, night"
        cuts.append(c)
    script["cuts"] = cuts
    return script


def check(script, formula):
    """간단 검증: 글자 수, 문장부호, 엔딩 연결"""
    total = sum(len(c["narration"].replace(" ", "")) for c in script["cuts"])
    target = formula.get("length_sec", 58) * formula.get("voice_rules", {}).get("pace_chars_per_sec", 6.0)
    problems = []
    if not (target * 0.85 <= total <= target * 1.1):
        problems.append(f"나레이션 {total}자 (목표 약 {int(target)}자)")
    if not script["cuts"][-1]["narration"].rstrip().endswith(","):
        problems.append("마지막 컷이 쉼표로 끝나지 않음(첫 문장과 이어지지 않음)")
    return problems, total


def slugify(s):
    s = re.sub(r"[^a-zA-Z0-9]+", "_", s).strip("_").lower()
    return s[:40] or "topic"


def main(topic):
    formula = load_formula()
    print(f"[1/3] 사실 조사 중: {topic}")
    research = gcp.gemini(RESEARCH.format(topic=topic), search=True, temperature=0.2)
    length = formula.get("length_sec", 58)
    pace = formula.get("voice_rules", {}).get("pace_chars_per_sec", 6.0)
    prompt = WRITE.format(topic=topic, length=length, cuts=formula.get("cuts", 16),
                          min_c=int(length * pace * 0.9), max_c=int(length * pace * 1.05),
                          formula=json.dumps(formula, ensure_ascii=False), research=research)
    script = None
    for attempt in range(3):
        print(f"[2/3] 대본 작성 중 ({attempt + 1})")
        script = clean(gcp.gemini(prompt, json_out=True, temperature=0.8))
        problems, total = check(script, formula)
        if not problems:
            break
        print("  고칠 점: " + " / ".join(problems))
        prompt += "\n\n[직전 결과 문제] " + " / ".join(problems) + " -> 반드시 고쳐서 다시 써."
    script.update({"speed": 1.08, "dark_voice": True, "bgm": True, "style": STYLE,
                   "tts_style": "다큐멘터리 내레이터처럼 낮고 담담하게",
                   "photo_block": ["body", "bodies", "corpse", "autopsy", "morgue", "тело", "тела", "труп",
                                   "Volume", "Page", "verso"],
                   "topic": topic, "research": research[:6000]})
    en = re.search(r"CASE FILE · (.+)", script.get("case_tag", ""))
    name = f"script_{slugify(en.group(1) if en else topic)}.json"
    Path(name).write_text(json.dumps(script, ensure_ascii=False, indent=2), encoding="utf-8")
    gcp.gsutil(f"cp {name} gs://{gcp.bucket()}/scripts/{name}")
    print(f"[3/3] 완성: {name}  (컷 {len(script['cuts'])}개, 나레이션 {total}자)")
    print("\n제목:", script.get("title"))
    for i, c in enumerate(script["cuts"], 1):
        kind = "그래픽" if c.get("graphic") else ("영상" if c.get("video_query") else "이미지")
        print(f"{i:2d}. [{kind}] {c['narration']}")
    print(f"\nSCRIPT_FILE={name}")
    return name


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit('사용법: python3 write_script.py "주제"')
    main(" ".join(sys.argv[1:]))
