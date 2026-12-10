# 장항DSS_소개_30초.mp4 — 출처와 라이선스

30.3초, 1920×1080, 30 fps, 한국어 남성 나레이션과 하단 자막 포함. 화면은 v5 기준으로 다시 캡처했다. 다시 만드는 법은 `scripts/intro_video/README.md` 참고.

## 화면
대시보드 화면은 이 저장소의 앱(`app.py`)을 1366×768로 띄워 2배 해상도로 직접 캡처했다.
⑦ 3D 타임랩스와 ⑨ 3D 인체는 정지 화면이 아니라 실제로 움직이는 동안 연속 캡처한 프레임이다.

3D 인체 모형은 HuBMAP CCF 3D Reference Object Library v1.2 (CC BY 4.0), 뇌는 Allen Human
Reference Atlas–3D. 자세한 출처는 `docs/ATTRIBUTION_3D.md`.

지도 배경은 Esri, Maxar, Earthstar Geographics and the GIS User Community (⑦ 화면 안에 표기됨).

## 외부 영상 (Wikimedia Commons)

| 쓰임 | 파일 | 만든이 | 라이선스 |
| --- | --- | --- | --- |
| 오프닝 (굴착) | Excavator digging land and loading truck.webm | KEmel49 | **CC BY-SA 4.0** |
| 엔딩 (숲 항공) | Aerial views of forest in Russia.webm | Flykit pro | CC BY 3.0 |

> **주의**: 오프닝 영상이 CC BY-SA 4.0이라, 이 영상 전체도 **CC BY-SA 4.0**으로 배포해야 한다.
> 그게 곤란하면 오프닝을 빼거나 CC BY·퍼블릭 도메인 영상으로 바꾸면 된다
> (예: Hyundai excavator undergoing excavation work (20240311) V1.webm, CC BY 4.0).

## 소리
- 나레이션: Microsoft Edge TTS 한국어 남성 음성 `ko-KR-InJoonNeural` (rate -2%). 대본은 아래.
  만드는 법은 `scripts/intro_video/00_tts.py`.
- 배경음: 외부 음원 없음. ffmpeg로 만든 아주 작은 저음 패드(-31 dB).

## 나레이션 대본 (화면 하단에 자막으로도 표시)
1. 정화 사업의 의사결정을 한 화면에서 지원하는 대시보드입니다.
2. 우선순위만 선택하시면, 예순네 가지 공정 조합을 비교해 최적안을 제시합니다.
3. 공정 진행 과정은 3D 타임랩스로 미리 확인하실 수 있습니다.
4. 회수 가능한 금속의 가치와 재순환 경로도 함께 산출합니다.
5. 주민 노출 수준의 변화는 인체 모형으로 예측해 보여 드립니다.
6. 모든 수치에는 출처와 검증 결과를 함께 표기했습니다.

대본은 특정 예측값을 읽어 주는 대신 대시보드가 **무엇을 할 수 있는지**를 설명한다.
화면에 보이는 수치는 모두 앱이 계산하거나 `verify/` 레지스트리에 등록된 값이다.

## 자막·타이틀
- 오프닝: 제목 아래 팀원 이름(이은호 · 김시준 · 김승은 · 권희정).
- 엔딩: 제목과 영상 출처 표기만. 저장소 주소는 넣지 않는다.
