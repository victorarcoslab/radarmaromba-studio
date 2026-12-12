"""Teste do enquadramento (thread "Corrigir enquadramento dos cortes"): baixa no PC trechos de cortes já postados."""
import json, subprocess, sys, shutil
from pathlib import Path
import imageio_ffmpeg
OUT = Path(__file__).with_name("out"); OUT.mkdir(exist_ok=True)
JS = ["--js-runtimes", "node"] if shutil.which("node") else []
for nome, vid, a, b in json.load(open(Path(__file__).with_name("trechos.json"))):
    o = OUT / f"{nome}.mp4"
    r = subprocess.run([sys.executable, "-m", "yt_dlp", *JS, "-f", "bv*[height<=1080][vcodec^=avc]+ba[ext=m4a]/bv*[height<=1080]+ba/b[height<=1080]",
                        "--download-sections", f"*{a}-{b}", "--force-keyframes-at-cuts", "--merge-output-format", "mp4",
                        "--ffmpeg-location", imageio_ffmpeg.get_ffmpeg_exe(), "--no-warnings", "--no-part", "-o", str(o),
                        f"https://www.youtube.com/watch?v={vid}"], capture_output=True, text=True)
    print(nome, r.returncode, (r.stderr or "")[-300:])
