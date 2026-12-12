#!/usr/bin/env python3
"""나레이션 말투(문장 끝맺음·톤) 분석 -> style_formula.json
사용 (Cloud Shell, analyze.py를 먼저 돌려서 analysis/ 폴더가 있어야 함):
  python3 analyze_style.py
이미 저장된 analysis/*.json 의 나레이션(beats)을 Gemini에 보내서 말투만 뽑는다. 영상은 다시 보지 않아 빠르고 저렴하다.
"""
import json
import sys
from pathlib import Path

import gcp

STYLE = """아래는 유튜브 미스터리 쇼츠 여러 편의 나레이션 구간(beats)과 조회수다.
나레이션의 말투만 분석해라. 사실 내용은 무시하고 문장 끝맺음(어미)과 말투에 집중해.
조회수가 높은 영상에 더 무게를 둬라. JSON 하나로만 답해:
{
 "ending_mix": {"습니다": 0~1, "해요": 0~1, "구어체(죠/네요)": 0~1, "질문": 0~1, "명사형/단문": 0~1},
 "high_view_style": "조회수 높은 영상들이 쓴 말투 특징 한 문단",
 "low_view_style": "조회수 낮은 영상들이 쓴 말투 특징 한 문단",
 "good_examples": ["터진 영상에서 뽑은 문장 5개, 그대로"],
 "avoid_examples": ["단조롭거나 지루했던 문장 3개"],
 "ending_rules": ["우리 채널이 따를 문장 끝맺음 규칙 3~5개"],
 "tone_options": [{"name": "무겁게", "rule": "", "pros": "", "cons": ""}, {"name": "가볍게", "rule": "", "pros": "", "cons": ""}],
 "confidence": "high/medium/low"
}
데이터:
"""


def main():
    files = sorted(Path("analysis").glob("*.json"))
    if not files:
        sys.exit("analysis/ 폴더가 없습니다. 먼저 python3 analyze.py 를 실행하세요.")
    refs = {}
    for line in Path("refs.txt").read_text(encoding="utf-8").splitlines():
        if "|" in line and "shorts/" in line:
            url, _, v = [x.strip() for x in line.partition("|")]
            refs[url.split("shorts/")[-1].split("?")[0]] = int("".join(c for c in v if c.isdigit()) or 0)
    items = []
    for f in files:
        a = json.loads(f.read_text(encoding="utf-8"))
        vid = f.stem
        items.append({"id": vid, "views": refs.get(vid, 0),
                      "beats": [{"role": b.get("role"), "narration": b.get("narration")} for b in a.get("beats", [])],
                      "ending": a.get("ending", {}), "voice": a.get("voice", {})})
    items.sort(key=lambda x: -x["views"])
    print(f"[말투 분석] 영상 {len(items)}편")
    result = gcp.gemini(STYLE + json.dumps(items, ensure_ascii=False), json_out=True, temperature=0.3)
    Path("style_formula.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print("\n=== 말투 요약 ===")
    print(result.get("high_view_style", ""))
    print(result.get("low_view_style", ""))
    for r in result.get("ending_rules", []):
        print("-", r)
    print("\nstyle_formula.json 저장 완료")


if __name__ == "__main__":
    main()
