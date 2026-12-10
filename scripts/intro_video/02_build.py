"""대시보드 소개 30초 영상을 만든다. 정지 화면은 카메라 이동(줌·팬)을 넣고,
3D는 실제 움직임 프레임을 이어 붙인다. 나레이션은 Windows 한국어 음성(Heami)."""
import subprocess, sys
from pathlib import Path
import imageio_ffmpeg

FF = imageio_ffmpeg.get_ffmpeg_exe()
SP = Path(__file__).resolve().parent
SHOT = SP / "shots5"
OUTD = SP / "cuts"; OUTD.mkdir(exist_ok=True)
FONT = "C\:/Windows/Fonts/malgun.ttf"
FONTB = "C\:/Windows/Fonts/malgunbd.ttf"
W, H, FPS = 1920, 1080, 30
XF = 0.5                                   # 장면 전환 길이


def run(args):
    r = subprocess.run([FF, "-hide_banner", "-loglevel", "error", *args], capture_output=True, text=True)
    if r.returncode:
        print(" ".join(str(a) for a in args)[:400]); print(r.stderr[-1500:]); sys.exit(1)


def esc(t):
    return t.replace("\\", "\\\\").replace(":", "\:").replace("'", "\u2019").replace("%", "\%")


def label(text, size=46, y="h-180", font=FONTB, color="white", box=1, start=0.0, fade=0.5):
    """아래쪽 자막 한 줄. 서서히 나타난다."""
    a = f"if(lt(t,{start}),0,min(1,(t-{start})/{fade}))"
    return (f"drawtext=fontfile='{font}':text='{esc(text)}':fontsize={size}:fontcolor={color}@1:"
            f"x=(w-text_w)/2:y={y}:box={box}:boxcolor=0x0b0e14@0.72:boxborderw=22:alpha='{a}'")


def kb(src, dur, z0, z1, x0, x1, y0, y1):
    """정지 화면 카메라 이동: 줌 z0→z1, 중심 (x0,y0)→(x1,y1) (0~1 비율)."""
    n = max(1, int(round(dur * FPS)))
    p = f"(on/{n})"
    z = f"{z0}+({z1}-{z0})*{p}"
    xc = f"{x0}+({x1}-{x0})*{p}"
    yc = f"{y0}+({y1}-{y0})*{p}"
    return (f"fps={FPS},scale=3840:2160:flags=lanczos,zoompan=z='{z}':"
            f"x='(iw-iw/zoom)*({xc})':y='(ih-ih/zoom)*({yc})':d=1:s={W}x{H}:fps={FPS}")


def still(name, img, dur, cam, texts=()):
    vf = [kb(img, dur, *cam), "format=yuv420p", *texts]
    run(["-loop", "1", "-framerate", str(FPS), "-t", f"{dur}", "-i", str(SHOT / img),
         "-vf", ",".join(vf), "-c:v", "libx264", "-crf", "18", "-preset", "medium",
         "-pix_fmt", "yuv420p", "-r", str(FPS), "-y", str(OUTD / f"{name}.mp4")])
    print("cut", name, flush=True)


def seq(name, folder, dur, zoom=(1.0, 1.0), cx=(0.5, 0.5), cy=(0.5, 0.5), texts=()):
    """연속 캡처 프레임을 영상으로. 프레임 수에 맞춰 재생 속도를 정한다."""
    frames = sorted((SHOT / folder).glob("f*.png"))
    fr = len(frames) / dur
    n = max(1, int(round(dur * FPS)))
    p = f"(on/{n})"
    vf = [f"fps={FPS}", f"scale=3840:2160:flags=lanczos",
          f"zoompan=z='{zoom[0]}+({zoom[1]}-{zoom[0]})*{p}':"
          f"x='(iw-iw/zoom)*({cx[0]}+({cx[1]}-{cx[0]})*{p})':"
          f"y='(ih-ih/zoom)*({cy[0]}+({cy[1]}-{cy[0]})*{p})':d=1:s={W}x{H}:fps={FPS}",
          "format=yuv420p", *texts]
    run(["-framerate", f"{fr:.4f}", "-i", str(SHOT / folder / "f%03d.png"),
         "-t", f"{dur}", "-vf", ",".join(vf), "-c:v", "libx264", "-crf", "18",
         "-preset", "medium", "-pix_fmt", "yuv420p", "-r", str(FPS), "-y", str(OUTD / f"{name}.mp4")])
    print("cut", name, flush=True)


def stock(name, src, dur, ss, vf_extra=(), zoom=(1.0, 1.12)):
    n = max(1, int(round(dur * FPS)))
    p = f"(on/{n})"
    vf = [f"fps={FPS}", f"scale=2560:1440:force_original_aspect_ratio=increase,crop=2560:1440",
          f"zoompan=z='{zoom[0]}+({zoom[1]}-{zoom[0]})*{p}':x='(iw-iw/zoom)/2':y='(ih-ih/zoom)/2':"
          f"d=1:s={W}x{H}:fps={FPS}",
          "eq=brightness=-0.10:saturation=0.78:contrast=1.05", "format=yuv420p", *vf_extra]
    run(["-ss", str(ss), "-t", f"{dur}", "-i", str(src), "-an", "-vf", ",".join(vf),
         "-c:v", "libx264", "-crf", "18", "-preset", "medium", "-pix_fmt", "yuv420p",
         "-r", str(FPS), "-y", str(OUTD / f"{name}.mp4")])
    print("cut", name, flush=True)


# ---- 컷 구성 (길이는 나레이션에 맞춤) ----
DUR = [5.3, 3.0, 3.2, 5.2, 4.9, 4.8, 4.6, 2.8]
T1 = label("장항제련소 재자연화 · 정화 의사결정 대시보드", 54, "h/2-72", FONTB, start=0.5)
T1b = label("이은호 · 김시준 · 김승은 · 권희정", 34, "h/2+26", FONT, start=1.2)

stock("c1", SP / "stock" / "excavator.webm", DUR[0], 4, (T1, T1b), zoom=(1.0, 1.14))
still("c2", "00_opt.png", DUR[1], (1.02, 1.30, 0.30, 0.22, 0.42, 0.30))
still("c3", "00_opt.png", DUR[2], (1.34, 1.26, 0.80, 0.86, 0.34, 0.46))
seq("c4", "seq_tl", DUR[3], zoom=(1.34, 1.06), cx=(0.52, 0.50), cy=(0.52, 0.48))
still("c5", "06_rec.png", DUR[4], (1.30, 1.30, 0.18, 0.92, 0.52, 0.46))
seq("c6", "seq_body", DUR[5], zoom=(1.10, 1.62), cx=(0.62, 0.66), cy=(0.46, 0.40))
still("c7", "07_src.png", DUR[6], (1.46, 1.10, 0.34, 0.40, 0.22, 0.26))
stock("c8", SP / "stock" / "forest.webm", DUR[7], 8,
      (label("장항 재자연화 DSS", 58, "h/2-26", FONTB, start=0.3),
       label("영상 · KEmel49 (CC BY-SA 4.0), Flykit pro (CC BY 3.0) / Wikimedia Commons",
             20, "h-54", FONT, color="0xc8cfdb", box=0, start=1.0)),
      zoom=(1.16, 1.0))

# ---- 컷 이어 붙이기 (전환 효과를 바꿔 가며) ----
TRANS = ["fade", "wipeleft", "smoothup", "fade", "slideleft", "fadeblack", "circleopen"]
ins, filt, prev, off = [], [], "0:v", 0.0
for i in range(8):
    ins += ["-i", str(OUTD / f"c{i+1}.mp4")]
for i in range(1, 8):
    off += DUR[i - 1] - XF
    out = f"x{i}"
    filt.append(f"[{prev}][{i}:v]xfade=transition={TRANS[i-1]}:duration={XF}:offset={off:.3f}[{out}]")
    prev = out
total = sum(DUR) - 7 * XF

# ---- 하단 나레이션 자막 ----
VO_AT = [0.55, 5.15, 10.50, 15.25, 19.65, 24.00]
VO_LEN = [4.24, 4.97, 4.39, 4.06, 3.93, 3.73]
SUBS = [
    ["정화 사업의 의사결정을 한 화면에서 지원하는 대시보드입니다."],
    ["우선순위만 선택하시면,",
     "예순네 가지 공정 조합을 비교해 최적안을 제시합니다."],
    ["공정 진행 과정은 3D 타임랩스로 미리 확인하실 수 있습니다."],
    ["회수 가능한 금속의 가치와 재순환 경로도 함께 산출합니다."],
    ["주민 노출 수준의 변화는 인체 모형으로 예측해 보여 드립니다."],
    ["모든 수치에는 출처와 검증 결과를 함께 표기했습니다."],
]
sub_f = []
for i, lines in enumerate(SUBS):
    st, en = VO_AT[i] - 0.20, VO_AT[i] + VO_LEN[i] + 0.22
    ys = ["h-116"] if len(lines) == 1 else ["h-162", "h-104"]
    for ln, y in zip(lines, ys):
        sub_f.append(
            f"drawtext=fontfile='{FONT}':text='{esc(ln)}':fontsize=40:fontcolor=white:"
            f"x=(w-text_w)/2:y={y}:box=1:boxcolor=0x05070c@0.70:boxborderw=16:"
            f"shadowcolor=0x000000@0.6:shadowx=2:shadowy=2:"
            f"enable='between(t,{st:.2f},{en:.2f})'")
filt.append(f"[{prev}]" + ",".join(sub_f) +
            f",fade=t=in:st=0:d=0.5,fade=t=out:st={total-0.9:.3f}:d=0.9,format=yuv420p[v]")

# ---- 소리: 나레이션 + 아주 작은 배경 패드 ----
for i in range(6):
    ins += ["-i", str(SP / "vo_mtrim" / f"vo{i+1}.wav")]
pad = (f"sine=frequency=110:duration={total:.2f}:sample_rate=48000[p1];"
       f"sine=frequency=164.81:duration={total:.2f}:sample_rate=48000[p2];"
       f"sine=frequency=220:duration={total:.2f}:sample_rate=48000[p3];"
       f"[p1][p2][p3]amix=inputs=3[pm];"
       f"[pm]tremolo=f=0.18:d=0.5,lowpass=f=320,volume=-31dB,"
       f"afade=t=in:st=0:d=1.5,afade=t=out:st={total-2.0:.2f}:d=2.0[bed]")
filt.append(pad)
for i in range(6):
    ms = int(VO_AT[i] * 1000)
    filt.append(f"[{8+i}:a]adelay={ms}|{ms},aformat=channel_layouts=mono[a{i}]")
filt.append("[bed]" + "".join(f"[a{i}]" for i in range(6)) +
            f"amix=inputs=7:normalize=0:dropout_transition=0,"
            f"alimiter=limit=0.95,aresample=48000,atrim=0:{total:.3f}[a]")

OUT = Path(sys.argv[1]) if len(sys.argv) > 1 else SP / "janghang_dss_30s.mp4"
run([*ins, "-filter_complex", ";".join(filt),
     "-map", "[v]", "-map", "[a]", "-c:v", "libx264", "-crf", "19", "-preset", "slow",
     "-pix_fmt", "yuv420p", "-r", str(FPS), "-c:a", "aac", "-b:a", "192k",
     "-movflags", "+faststart", "-t", f"{total:.3f}", "-y", str(OUT)])
print(f"완성: {OUT}  {total:.2f}s")
