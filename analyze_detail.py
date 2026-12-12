#!/usr/bin/env python3
"""초 단위 정밀 분석 -> analysis_detail/<영상ID>.json, detail_formula.json
사용 (Cloud Shell):
  python3 analyze_detail.py            # refs.txt 14편 전체
  python3 analyze_detail.py --one URL  # 한 편만 확인
기존 analyze.py보다 세밀하다: 음성 억양·쉼 길이, 자막 애니메이션, 편집 전환, 효과음 시각, 그래픽 등장 방식까지 전부.
"""
import json
import re
import sys
from pathlib import Path

import gcp

DETAIL = """너는 유튜브 쇼츠 편집 분석가다. 이 영상을 0.5초 단위로 쪼개서, 소리와 화면과 편집을 빠짐없이 분석해.
사소한 것도 빠뜨리지 마. 모르는 항목은 "확인불가"라고 적어. JSON 하나로만 답해.
{
 "meta": {"duration_sec": 숫자, "aspect": "9:16 등", "resolution_guess": ""},
 "timeline": [
   {"t_start": 초, "t_end": 초,
    "narration": "그 구간 나레이션 원문",
    "voice": {"pitch_hz_guess": "", "tone": "", "volume_db_guess": "", "speed_chars_per_sec": 숫자, "emotion": "", "effect": "울림/에코/필터 여부"},
    "pause_after_ms": 숫자,
    "subtitle": {"text": "", "appear": "fade/slide/pop/타자치기 등", "color": "", "outline": "", "box": "", "position": "", "font_size_guess": "", "animation": "", "exit": ""},
    "visual": {"source": "실제영상/실제사진/AI이미지/3D그래픽/문서/지도/인포그래픽/텍스트카드 등", "description": "",
               "camera": "줌인/줌아웃/패닝/틸트/정지/흔들림 + 속도", "zoom_pct_per_sec": 숫자, "color_grade": "", "brightness": "", "effects": "비네팅/노이즈/필름그레인 등"},
    "graphics": {"element": "", "appear_at": 초, "animation": "", "exit_at": 초, "color": ""},
    "transition_in": {"type": "컷/크로스디졸브/와이프/화이트플래시/줌블러 등", "duration_ms": 숫자},
    "bgm": {"change": "", "volume_relative": "나레이션 대비 크기"},
    "sfx": [{"at": 초, "sound": "", "volume": ""}],
    "text_overlay_top": {"text": "", "animation": ""}
   }
 ],
 "title_card": {"text": "", "font": "", "color": "", "animation": "", "duration_sec": 숫자, "position": ""},
 "global_style": {"font_family_guess": "", "palette": ["주요 색 3~5개"], "subtitle_max_chars": 숫자, "shot_count": 숫자, "avg_shot_sec": 숫자},
 "bgm_overall": {"genre": "", "tempo_bpm_guess": "", "key_moments": ["초와 변화 내용"]},
 "hook_detail": "첫 3초에 무슨 일이 있는지 0.1초 단위로",
 "ending_detail": "마지막 5초의 편집·자막·음악·마지막 문장",
 "what_makes_it_work": ["이 영상만의 연출 장치 5개 이상"],
 "what_to_copy": ["우리 채널에 그대로 가져갈 세부 기법 10개 이상"]
}"""


def yt_id(url):
    m = re.search(r"(?:shorts/|v=|youtu\.be/)([A-Za-z0-9_-]{11})", url)
    return m.group(1) if m else None


def analyze_detail(url):
    vid = yt_id(url)
    part = {"fileData": {"fileUri": f"https://www.youtube.com/watch?v={vid}", "mimeType": "video/*"}}
    last = None
    for _ in range(2):
        text = gcp.gemini([part, {"text": DETAIL}], json_out=False, temperature=0.2)
        t = text.strip()
        if t.startswith("```"):
            t = t.split("\n", 1)[1].rsplit("```", 1)[0]
        try:
            return json.loads(t)
        except json.JSONDecodeError as e:
            last = (e, text)
    raise RuntimeError(f"JSON 오류: {last[0]}")


def main():
    if len(sys.argv) > 2 and sys.argv[1] == "--one":
        a = analyze_detail(sys.argv[2])
        print(json.dumps(a, ensure_ascii=False, indent=2))
        return
    out = Path("analysis_detail")
    out.mkdir(exist_ok=True)
    done = []
    for line in Path("refs.txt").read_text(encoding="utf-8").splitlines():
        if "|" not in line or "shorts/" not in line:
            continue
        url = line.partition("|")[0].strip()
        vid = yt_id(url)
        f = out / f"{vid}.json"
        if f.exists():
            print(f"[저장된 분석 사용] {vid}")
        else:
            print(f"[정밀 분석 중] {url}")
            try:
                a = analyze_detail(url)
            except Exception as e:
                print(f"  실패: {e}")
                continue
            f.write_text(json.dumps(a, ensure_ascii=False, indent=2), encoding="utf-8")
        done.append(vid)
    print(f"\n완료: {len(done)}편 -> analysis_detail/ 폴더")
    gcp.gsutil(f"-m cp analysis_detail/*.json gs://{gcp.bucket()}/analysis_detail/")


if __name__ == "__main__":
    main()
