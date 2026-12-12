# 기묘한 기록 쇼츠 자동 제작

## 주제 한 줄로 끝까지 (Cloud Shell)
```
cd ~/gimyo-shorts && git pull && bash make.sh "1872 메리 셀레스트호"
```
사실 조사(구글 검색) → 공식에 맞춘 대본 → 영상(3단 구성·실제 사진/문서/영상·해설 그래픽·나레이션·배경음) → 유튜브 업로드(설정한 경우, 비공개)

## 터진 영상 분석 → 공식 갱신
`refs.txt`에 `유튜브주소 | 조회수` 를 한 줄씩 넣고:
```
python3 analyze.py refs.txt
```

## 기타
- 대본만 다시 만들기: `python3 write_script.py "주제"`
- 기존 대본으로 영상만: `bash run.sh script_xxx.json`
- 목소리 고르기: `python3 voice_samples.py` → `python3 voice_samples.py pick 번호`
- 유튜브 자동 업로드 설정(한 번): `python3 upload.py setup`
- 사진 검색 시험: `python3 pipeline.py --photo-test '검색어'`
