# 기묘한 기록 쇼츠 자동 제작

대본 JSON 하나로 60초 세로 쇼츠(3단 구성·실제 사진·해설 그래픽·나레이션)를 만듭니다.

## Cloud Shell에서 실행
```
cd ~/gimyo-shorts && git pull && bash run.sh
```
다른 대본: `bash run.sh script_주제.json`

## 파일
- `pipeline.py` 영상 제작 본체
- `graphics.py` 해설 그래픽 (카운터, 거리, 타임라인, 인원)
- `script_*.json` 영상 대본
- `cloudbuild.yaml`, `run.sh` 구글 클라우드 실행 설정
