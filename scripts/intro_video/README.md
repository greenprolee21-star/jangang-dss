# 소개 영상 다시 만들기

`docs/video/장항DSS_소개_30초.mp4`를 만든 순서. 출처·라이선스는 `docs/video/CREDITS.md`.

작업 폴더 하나를 정하고(`WORK`), 그 안에서 돌린다.

1. 앱을 띄운다: `streamlit run app.py --server.port 8502 --server.enableStaticServing true`
2. 화면 캡처: `python 01_capture.py WORK/shots2`
   (설치된 Chrome을 쓴다. `pip install playwright` 필요, 브라우저 내려받기는 불필요)
3. 나레이션: Windows 한국어 음성으로 `WORK/vo_trim/vo1..6.wav`를 만든다.
   `docs/video/CREDITS.md`의 대본을 SAPI(Microsoft Heami)로 읽히고, 앞뒤 무음을 자른다.
4. 외부 영상 2개를 `WORK/stock/`에 받는다 (CREDITS.md의 표 참고).
5. 합성: `02_build.py`를 `WORK/`에 두고 `python 02_build.py 출력.mp4`
   (`pip install imageio-ffmpeg` — ffmpeg 바이너리가 같이 온다)
