#!/usr/bin/env python3
"""영상의 실제 나레이션 시간을 음성 인식으로 재서 자막과 비교 -> sub_shift 값을 알려줌
사용 (Cloud Shell):
  pip install -q faster-whisper
  python3 check_sync.py 영상.mp4
"""
import sys
import subprocess
from pathlib import Path

from faster_whisper import WhisperModel


def main(video):
    wav = Path(video).with_suffix(".sync.wav")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", video, "-vn", "-ac", "1", "-ar", "16000", str(wav)], check=True)
    model = WhisperModel("small", device="cpu", compute_type="int8")
    segs, _ = model.transcribe(str(wav), language="ko", word_timestamps=True, vad_filter=False)
    print("== 나레이션 인식 결과 (실제 소리가 나오는 시간) ==")
    first = None
    for s in segs:
        print(f"{s.start:6.2f}~{s.end:6.2f}  {s.text.strip()}")
        if first is None:
            first = s.start
    print("\n첫 소리 시작:", f"{first:.2f}초" if first is not None else "인식 실패")
    print("자막 시작 시간은 영상 화면에서 첫 자막이 뜨는 초를 보고 비교하세요.")
    print("차이가 X초이면 대본에 sub_shift = (실제 소리 시작 - 자막 시작) 을 넣으세요.")
    print("예: 자막이 0.5초 늦으면 sub_shift = -0.5")
    wav.unlink(missing_ok=True)


if __name__ == "__main__":
    main(sys.argv[1])
