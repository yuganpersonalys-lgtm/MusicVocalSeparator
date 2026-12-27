import io
import re
import shutil
import subprocess
import sys
import zipfile
from datetime import datetime
from pathlib import Path

import numpy as np
import soundfile as sf
import streamlit as st
import streamlit.components.v1 as components

ROOT = Path(__file__).resolve().parents[1]
UPLOAD_DIR = ROOT / "uploads"
OUTPUT_DIR = ROOT / "outputs"

SUPPORTED = {".mp3", ".wav", ".flac", ".ogg", ".m4a", ".aiff", ".aif"}
MAX_UPLOAD_MB = 200

st.set_page_config(
    page_title="splitperf",
    page_icon="🎧",
    layout="wide",
)


def safe_name(name: str) -> str:
    stem = Path(name).stem
    stem = re.sub(r"[^A-Za-z0-9._-]+", "_", stem).strip("._")
    return (stem or "audio")[:80]


def find_demucs():
    exe = shutil.which("demucs")
    if exe:
        return exe

    candidate = Path(sys.executable).parent / "demucs"
    return str(candidate) if candidate.exists() else None


def get_stems(output_folder: Path):
    if not output_folder.exists():
        return []

    return sorted(
        path
        for path in output_folder.iterdir()
        if path.is_file() and path.suffix.lower() == ".wav"
    )


def make_zip(files, zip_path: Path):
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for file_path in files:
            archive.write(file_path, arcname=file_path.name)


def load_stems(stem_paths):
    """Load stems and align their sample rate, frame count, and channel count."""
    audio_data = []
    sample_rate = None

    for path in stem_paths:
        audio, current_rate = sf.read(
            path,
            dtype="float32",
            always_2d=True,
        )

        if sample_rate is None:
            sample_rate = current_rate
        elif current_rate != sample_rate:
            raise ValueError("The separated stems have different sample rates.")

        audio_data.append(audio)

    if not audio_data:
        raise ValueError("No separated audio tracks were found.")

    min_frames = min(audio.shape[0] for audio in audio_data)
    min_channels = min(audio.shape[1] for audio in audio_data)

    audio_data = [
        audio[:min_frames, :min_channels]
        for audio in audio_data
    ]

    return audio_data, sample_rate


def wav_bytes(audio, sample_rate):
    """Convert a float audio array to downloadable WAV bytes."""
    buffer = io.BytesIO()
    safe_audio = np.clip(audio, -1.0, 1.0)
    sf.write(buffer, safe_audio, sample_rate, format="WAV", subtype="PCM_16")
    return buffer.getvalue()



def make_mixer_html(stem_paths):
    """Build a browser-side mixer: sliders change Web Audio gain nodes without Streamlit reruns."""
    import base64
    import json
    import html

    tracks = []
    for path in stem_paths:
        raw = path.read_bytes()
        tracks.append({
            "name": path.stem.replace("_", " ").title(),
            "data": "data:audio/wav;base64," + base64.b64encode(raw).decode("ascii"),
        })

    tracks_json = json.dumps(tracks).replace("</", "<\\/")
    return r"""
<!doctype html>
<html>
<head>
<meta charset="utf-8">
<style>
  * { box-sizing: border-box; }
  body { margin:0; padding:16px; color:#eef2ff; background:#151d32;
         font-family:Arial,sans-serif; }
  .panel { border:1px solid #394766; border-radius:14px; padding:18px;
           background:linear-gradient(145deg,#202c49,#151d32); }
  h3 { margin:0 0 14px; font-size:18px; }
  .track { padding:12px 0; border-bottom:1px solid #34415e; }
  .track:last-child { border-bottom:0; }
  .track-head { display:flex; justify-content:space-between; gap:12px;
                align-items:center; margin-bottom:8px; font-weight:600; }
  .value { color:#a9c7ff; font-variant-numeric:tabular-nums; }
  input[type=range] { width:100%; accent-color:#79a9ff; cursor:pointer; }
  .controls { display:flex; align-items:center; gap:10px; flex-wrap:wrap;
              margin-top:16px; }
  button { border:0; border-radius:9px; padding:10px 15px; color:#10182b;
           background:#9fc2ff; font-weight:700; cursor:pointer; }
  button:disabled { opacity:.5; cursor:wait; }
  .secondary { color:#eaf0ff; background:#344563; }
  .time { color:#bac6df; font-size:13px; min-width:94px; text-align:center; }
  #seek { flex:1; min-width:150px; }
  #status { color:#bac6df; font-size:12px; margin-top:10px; }
</style>
</head>
<body>
<div class="panel">
  <h3>🎚️ Live audio mixer</h3>
  <div id="tracks"></div>
  <div class="controls">
    <button id="play" disabled>Loading audio…</button>
    <span class="time" id="current">0:00</span>
    <input id="seek" type="range" min="0" max="1000" value="0" disabled>
    <span class="time" id="duration">0:00</span>
  </div>
  <div class="controls">
    <button id="download" class="secondary" disabled>Download current mix (WAV)</button>
  </div>
  <div id="status">Loading separated tracks into your browser…</div>
</div>
<script>
const tracks = __TRACKS__;
const trackBox = document.getElementById('tracks');
const playBtn = document.getElementById('play');
const seek = document.getElementById('seek');
const statusEl = document.getElementById('status');
const downloadBtn = document.getElementById('download');
const currentEl = document.getElementById('current');
const durationEl = document.getElementById('duration');
let ctx, decoded = [], gains = [], sources = [];
let duration = 0, startAt = 0, offset = 0, playing = false, raf = null;

function timeText(s) {
  s = Math.max(0, Math.floor(s));
  return Math.floor(s/60) + ':' + String(s%60).padStart(2,'0');
}
function makeTrackControls() {
  tracks.forEach((track, i) => {
    const row = document.createElement('div');
    row.className = 'track';
    const head = document.createElement('div');
    head.className = 'track-head';
    const name = document.createElement('span');
    name.textContent = track.name;
    const value = document.createElement('span');
    value.className = 'value';
    value.textContent = '100%';
    head.append(name, value);
    const slider = document.createElement('input');
    slider.type = 'range'; slider.min = '0'; slider.max = '150';
    slider.step = '1'; slider.value = '100';
    slider.setAttribute('aria-label', track.name + ' volume');
    slider.addEventListener('input', () => {
      value.textContent = slider.value + '%';
      if (gains[i] && ctx) gains[i].gain.setTargetAtTime(
        Number(slider.value)/100, ctx.currentTime, 0.012
      );
    });
    row.append(head, slider);
    trackBox.append(row);
  });
}
function stopSources() {
  sources.forEach(s => { try { s.stop(); } catch(e) {} });
  sources = [];
}
function startSources(at) {
  stopSources();
  sources = decoded.map((buffer, i) => {
    const source = ctx.createBufferSource();
    source.buffer = buffer;
    source.connect(gains[i]);
    source.start(0, Math.min(at, Math.max(0, buffer.duration - 0.01)));
    return source;
  });
  startAt = ctx.currentTime - at;
  playing = true;
  playBtn.textContent = 'Pause';
  tick();
}
function tick() {
  if (!playing) return;
  offset = Math.min(duration, ctx.currentTime - startAt);
  seek.value = String(Math.round((offset/duration)*1000));
  currentEl.textContent = timeText(offset);
  if (offset >= duration) {
    playing = false; offset = 0; stopSources();
    playBtn.textContent = 'Play';
    seek.value = '0'; currentEl.textContent = '0:00';
    return;
  }
  raf = requestAnimationFrame(tick);
}
playBtn.addEventListener('click', async () => {
  if (!ctx) return;
  await ctx.resume();
  if (playing) {
    offset = Math.min(duration, ctx.currentTime - startAt);
    playing = false; stopSources(); cancelAnimationFrame(raf);
    playBtn.textContent = 'Play';
  } else {
    if (offset >= duration) offset = 0;
    startSources(offset);
  }
});
seek.addEventListener('input', () => {
  if (!duration) return;
  const wasPlaying = playing;
  offset = duration * Number(seek.value)/1000;
  currentEl.textContent = timeText(offset);
  if (wasPlaying) startSources(offset);
});
function wavBlob(buffer) {
  const channels = buffer.numberOfChannels, frames = buffer.length;
  const bytes = 44 + frames * channels * 2;
  const out = new ArrayBuffer(bytes), view = new DataView(out);
  const write = (o,s) => { for(let i=0;i<s.length;i++) view.setUint8(o+i,s.charCodeAt(i)); };
  write(0,'RIFF'); view.setUint32(4,bytes-8,true); write(8,'WAVE');
  write(12,'fmt '); view.setUint32(16,16,true); view.setUint16(20,1,true);
  view.setUint16(22,channels,true); view.setUint32(24,buffer.sampleRate,true);
  view.setUint32(28,buffer.sampleRate*channels*2,true);
  view.setUint16(32,channels*2,true); view.setUint16(34,16,true);
  write(36,'data'); view.setUint32(40,frames*channels*2,true);
  let pos=44;
  for(let i=0;i<frames;i++) for(let c=0;c<channels;c++) {
    let sample=Math.max(-1,Math.min(1,buffer.getChannelData(c)[i]));
    view.setInt16(pos, sample<0 ? sample*32768 : sample*32767, true); pos+=2;
  }
  return new Blob([out],{type:'audio/wav'});
}
downloadBtn.addEventListener('click', async () => {
  downloadBtn.disabled = true; statusEl.textContent = 'Rendering your current mix…';
  try {
    const sampleRate = decoded[0].sampleRate;
    const frames = Math.ceil(duration * sampleRate);
    const offline = new OfflineAudioContext(decoded[0].numberOfChannels, frames, sampleRate);
    decoded.forEach((buffer,i) => {
      const source=offline.createBufferSource(), gain=offline.createGain();
      source.buffer=buffer;
      const slider=trackBox.children[i].querySelector('input');
      gain.gain.value=Number(slider.value)/100;
      source.connect(gain); gain.connect(offline.destination); source.start(0);
    });
    const rendered=await offline.startRendering();
    const blob=wavBlob(rendered), url=URL.createObjectURL(blob);
    const a=document.createElement('a'); a.href=url; a.download='custom_mix.wav';
    a.click(); URL.revokeObjectURL(url);
    statusEl.textContent='Mix downloaded.';
  } catch(e) { statusEl.textContent='Could not render mix: '+e.message; }
  downloadBtn.disabled=false;
});
async function init() {
  makeTrackControls();
  try {
    ctx = new (window.AudioContext || window.webkitAudioContext)();
    for (const track of tracks) {
      const response = await fetch(track.data);
      const bytes = await response.arrayBuffer();
      decoded.push(await ctx.decodeAudioData(bytes));
    }
    duration = Math.min(...decoded.map(b => b.duration));
    decoded.forEach((buffer,i) => {
      const gain=ctx.createGain(); gain.gain.value=1;
      gain.connect(ctx.destination); gains.push(gain);
    });
    durationEl.textContent=timeText(duration);
    playBtn.disabled=false; playBtn.textContent='Play';
    seek.disabled=false; downloadBtn.disabled=false;
    statusEl.textContent='Ready. Move any slider while audio is playing — changes apply immediately.';
  } catch(e) {
    statusEl.textContent='Audio could not load in this browser: '+e.message;
  }
}
init();
</script>
</body>
</html>
""".replace("__TRACKS__", tracks_json)


if "results" not in st.session_state:
    st.session_state.results = None

st.markdown(
    """
    <style>
    .stApp {
        background: linear-gradient(145deg, #101426 0%, #111827 55%, #0b1020 100%);
    }
    .block-container {
        max-width: 1100px;
        padding-top: 2rem;
        padding-bottom: 3rem;
    }
    .hero {
        padding: 1.5rem 1.7rem;
        border: 1px solid #303b5c;
        border-radius: 18px;
        background: linear-gradient(120deg, #202c50, #172033);
        margin-bottom: 1.5rem;
    }
    .hero h1 {
        margin: 0;
        font-size: 2.25rem;
    }
    .muted {
        color: #b5bfd7;
    }
    div.stButton > button,
    div.stDownloadButton > button {
        border-radius: 10px;
        font-weight: 600;
    }
    </style>
    """,
    unsafe_allow_html=True,
)

st.markdown(
    """
    <div class="hero">
        <div class="muted">YOUR PERSONAL AUDIO WORKSPACE</div>
        <h1>🎧 VocalSplit Studio</h1>
        <p class="muted">
            Separate vocals and instruments, build your own mix,
            preview it, and download your audio.
        </p>
    </div>
    """,
    unsafe_allow_html=True,
)

with st.sidebar:
    st.header("⚙️ Separation settings")

    mode = st.radio(
        "Separation mode",
        [
            "2 stems — Vocals + Instrumental",
            "4 stems — Vocals, Drums, Bass, Other",
        ],
    )

    model = st.selectbox(
        "Demucs model",
        ["htdemucs"],
        help="The standard Demucs model.",
    )

    shifts = st.select_slider(
        "Quality / speed",
        options=[0, 1, 2],
        value=0,
        help="Higher values can take longer. Use 0 for the quickest setting.",
    )

    st.divider()
    st.caption("Audio processing runs wherever this app is hosted.")

st.subheader("1. Upload your song")

uploaded = st.file_uploader(
    "Choose an audio file",
    type=["mp3", "wav", "flac", "ogg", "m4a", "aiff", "aif"],
)

if uploaded:
    extension = Path(uploaded.name).suffix.lower()

    if extension not in SUPPORTED:
        st.error("Unsupported audio format.")
        uploaded = None
    elif uploaded.size > MAX_UPLOAD_MB * 1024 * 1024:
        st.error(f"File is larger than the {MAX_UPLOAD_MB} MB upload limit.")
        uploaded = None
    else:
        st.audio(uploaded)
        st.caption(
            f"{uploaded.name} · {uploaded.size / (1024 * 1024):.1f} MB"
        )

st.subheader("2. Separate audio")
st.caption("Processing time depends on the song length and the computer running the app.")

run = st.button(
    "✨ Start separation",
    type="primary",
    disabled=uploaded is None,
    use_container_width=True,
)

if run and uploaded:
    demucs = find_demucs()

    if not demucs:
        st.error("Demucs was not found in this Python environment.")
        st.code(
            "source venv/bin/activate\n"
            "python -m pip install -r requirements.txt"
        )
    else:
        UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
        OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

        base = safe_name(uploaded.name)
        job_id = datetime.now().strftime("%Y%m%d_%H%M%S")
        input_path = (
            UPLOAD_DIR
            / f"{job_id}_{base}{Path(uploaded.name).suffix.lower()}"
        )
        job_output = OUTPUT_DIR / f"{job_id}_{base}"

        input_path.write_bytes(uploaded.getbuffer())
        job_output.mkdir(parents=True, exist_ok=True)

        command = [
            demucs,
            "-n",
            model,
            "-o",
            str(job_output),
        ]

        if mode.startswith("2 stems"):
            command += ["--two-stems", "vocals"]

        command += ["--shifts", str(shifts), str(input_path)]

        with st.status(
            "Demucs is separating your song… Keep this page open.",
            expanded=True,
        ) as status:
            st.write("Loading the AI model and preparing the audio.")
            st.write("Processing time varies with audio length and available resources.")

            try:
                result = subprocess.run(
                    command,
                    capture_output=True,
                    text=True,
                    timeout=60 * 60 * 4,
                )

                if result.returncode != 0:
                    status.update(label="Separation failed", state="error")
                    st.error("Demucs could not finish this file.")

                    with st.expander("Technical details"):
                        st.code(
                            (result.stderr or result.stdout or "No error output")[-12000:]
                        )

                else:
                    model_folder = job_output / model
                    track_dir = model_folder / safe_name(input_path.name)

                    if not track_dir.exists():
                        candidates = (
                            [path for path in model_folder.glob("*") if path.is_dir()]
                            if model_folder.exists()
                            else []
                        )
                        track_dir = candidates[0] if candidates else track_dir

                    stems = get_stems(track_dir)

                    if not stems:
                        status.update(label="No stem files found", state="error")
                        st.error("Demucs finished, but no output WAV files were found.")

                        with st.expander("Demucs output"):
                            st.code((result.stdout or "")[-12000:])
                    else:
                        status.update(label="Separation complete", state="complete")

                        st.session_state.results = {
                            "folder": str(track_dir),
                            "stems": [str(path) for path in stems],
                            "source": uploaded.name,
                        }

                        st.success("Your song has been separated successfully.")

            except subprocess.TimeoutExpired:
                status.update(label="Processing timed out", state="error")
                st.error("The processing time limit was reached. Try a shorter audio file.")

            except Exception as exc:
                status.update(label="Unexpected error", state="error")
                st.exception(exc)

st.divider()
st.subheader("3. Audio mixer")

if st.session_state.results:
    result = st.session_state.results
    stem_paths = [
        Path(path)
        for path in result["stems"]
        if Path(path).exists()
    ]

    st.caption(f"Song: {result['source']}")

    if stem_paths:
        st.caption(
            "Adjust vocals and instruments independently. Slider changes happen "
            "inside your browser and do not rerun Demucs or reload the separated tracks."
        )
        mixer_html = make_mixer_html(stem_paths)
        components.html(mixer_html, height=470, scrolling=False)

        with st.expander("Original separated tracks and downloads"):
            columns = st.columns(2)
            for index, path in enumerate(stem_paths):
                with columns[index % 2]:
                    st.markdown(f"**{path.stem.replace('_', ' ').title()}**")
                    st.download_button(
                        f"Download {path.name}",
                        data=path.read_bytes(),
                        file_name=path.name,
                        mime="audio/wav",
                        key=f"original_download_{path.name}",
                    )
    else:
        st.warning("The previous output files are no longer available. Run separation again.")
else:
    st.info("Upload a song and run separation to open the mixer.")

with st.expander("ℹ️ Supported formats and notes"):
    st.write(
        "Input formats: MP3, WAV, FLAC, OGG, M4A and AIFF. "
        "Some formats may require FFmpeg in the environment."
    )
    st.write(
        "2-stem mode creates vocals and instrumental tracks. "
        "4-stem mode creates vocals, drums, bass and other."
    )
    st.write(
        "The browser mixer adjusts the already-separated WAV stems live. "
        "Moving a volume slider does not rerun Demucs or reload the tracks."
    )
    st.write(
        "The browser mixer supports play, pause, seeking, and instant volume changes. "
        "The current slider mix can be downloaded as a WAV file."
    )