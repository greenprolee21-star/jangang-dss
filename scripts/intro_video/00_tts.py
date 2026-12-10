"""나레이션을 남성 한국어 음성(Edge TTS · InJoon)으로 만들고 앞뒤 공백을 다듬는다."""
import asyncio, subprocess, json, sys
from pathlib import Path
import edge_tts, imageio_ffmpeg

FF = imageio_ffmpeg.get_ffmpeg_exe()
FP = FF.replace("ffmpeg", "ffprobe")
SP = Path(__file__).resolve().parent
RAW = SP / "vo_m"; RAW.mkdir(exist_ok=True)
TRIM = SP / "vo_mtrim"; TRIM.mkdir(exist_ok=True)

LINES = [
    "장항제련소 정화 사업의 의사결정을 한 화면에서 지원하는 대시보드입니다.",
    "비용과 기간, 정책 가운데 우선순위를 선택하시면, 예순네 가지 공정 조합을 모두 비교해 최적안을 제시합니다.",
    "착공부터 식생 정착까지 공정이 진행되는 과정을 3D 타임랩스로 미리 확인하실 수 있습니다.",
    "굴착한 토양에서 회수할 수 있는 금속의 가치와 재순환 경로도 함께 산출합니다.",
    "정화 전후 주민 노출 수준의 변화는 인체 모형으로 예측해 보여 드립니다.",
    "모든 수치에는 출처와 검증 결과를 표기해, 근거를 바로 확인하실 수 있습니다.",
]


async def main():
    for i, t in enumerate(LINES, 1):
        c = edge_tts.Communicate(t, "ko-KR-InJoonNeural", rate="-4%", pitch="-2Hz")
        await c.save(str(RAW / f"vo{i}.mp3"))
        print("tts", i, flush=True)

asyncio.run(main())

durs = []
for i in range(1, len(LINES) + 1):
    src, dst = RAW / f"vo{i}.mp3", TRIM / f"vo{i}.wav"
    subprocess.run([FF, "-hide_banner", "-loglevel", "error", "-i", str(src),
                    "-af", "silenceremove=start_periods=1:start_silence=0.03:start_threshold=-45dB:"
                           "stop_periods=-1:stop_silence=0.12:stop_threshold=-45dB,"
                           "loudnorm=I=-16:TP=-1.5:LRA=11,aformat=channel_layouts=mono",
                    "-ar", "48000", "-y", str(dst)], check=True)
    d = float(json.loads(subprocess.run(
        [FP, "-v", "quiet", "-print_format", "json", "-show_format", str(dst)],
        capture_output=True, text=True).stdout)["format"]["duration"])
    durs.append(round(d, 2))
    print(f"vo{i}: {d:.2f}s", flush=True)
print("VO_LEN =", durs)
print("total speech =", round(sum(durs), 2))
