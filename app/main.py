import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path
from datetime import datetime

import streamlit as st

ROOT = Path(__file__).resolve().parents[1]
UPLOAD_DIR = ROOT / "uploads"
OUTPUT_DIR = ROOT / "outputs"
SUPPORTED = {".mp3", ".wav", ".flac", ".ogg", ".m4a", ".aiff", ".aif"}
MAX_UPLOAD_MB = 200

st.set_page_config(page_title="VocalSplit Studio", page_icon="🎧", layout="wide")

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
    return sorted(p for p in output_folder.iterdir() if p.is_file() and p.suffix.lower() == ".wav")

def make_zip(files, zip_path: Path):
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for file in files:
            zf.write(file, arcname=file.name)

if "results" not in st.session_state:
    st.session_state.results = None

st.markdown("""
<style>
.stApp { background: radial-gradient(circle at 10% 0%, #20264b 0, #101322 38%, #0b0d16 100%); }
.block-container { max-width: 1120px; padding-top: 2rem; }
.hero { padding: 1.6rem 1.8rem; border: 1px solid #343b61; border-radius: 22px;
        background: linear-gradient(120deg, rgba(67,78,145,.35), rgba(25,29,52,.75)); }
.hero h1 { margin: 0; font-size: 2.4rem; }
.muted { color: #aeb7d5; }
.stButton button { border-radius: 12px; font-weight: 650; }
</style>
""", unsafe_allow_html=True)

st.markdown("""
<div class="hero">
  <div class="muted">AI AUDIO WORKSPACE</div>
  <h1>🎧 VocalSplit Studio</h1>
  <p class="muted">Separate vocals and instruments with Demucs. Preview each stem and export your results.</p>
</div>
""", unsafe_allow_html=True)

with st.sidebar:
    st.header("⚙️ Separation settings")
    mode = st.radio("Separation mode", ["2 stems — Vocals + Instrumental", "4 stems — Vocals, Drums, Bass, Other"])
    model = st.selectbox("Demucs model", ["htdemucs"], help="htdemucs is the standard high-quality model.")
    shifts = st.select_slider("Quality / speed", options=[0, 1, 2], value=0,
                               help="More shifts can improve quality but take longer. Keep at 0 on low-memory laptops.")
    st.divider()
    st.caption("Runs locally on your computer. Audio is not uploaded to a cloud service by this app.")

st.subheader("1. Upload your audio")
uploaded = st.file_uploader("Choose an audio file", type=["mp3", "wav", "flac", "ogg", "m4a", "aiff", "aif"])
if uploaded:
    ext = Path(uploaded.name).suffix.lower()
    if ext not in SUPPORTED:
        st.error("Unsupported audio format.")
        uploaded = None
    elif uploaded.size > MAX_UPLOAD_MB * 1024 * 1024:
        st.error(f"File is larger than the {MAX_UPLOAD_MB} MB upload limit.")
        uploaded = None
    else:
        st.audio(uploaded)
        st.caption(f"{uploaded.name} · {uploaded.size / (1024*1024):.1f} MB")

st.subheader("2. Separate audio")
st.caption("Processing can take several minutes. On a laptop with 4 GB RAM, start with short audio files.")
run = st.button("✨ Start separation", type="primary", disabled=uploaded is None, use_container_width=True)

if run and uploaded:
    demucs = find_demucs()
    if not demucs:
        st.error("Demucs was not found in this Python environment. Activate your project virtual environment and install the requirements.")
        st.code("source venv/bin/activate\npython -m pip install -r requirements.txt")
    else:
        UPLOAD_DIR.mkdir(exist_ok=True)
        OUTPUT_DIR.mkdir(exist_ok=True)
        base = safe_name(uploaded.name)
        job_id = datetime.now().strftime("%Y%m%d_%H%M%S")
        input_path = UPLOAD_DIR / f"{job_id}_{base}{Path(uploaded.name).suffix.lower()}"
        job_output = OUTPUT_DIR / f"{job_id}_{base}"
        input_path.write_bytes(uploaded.getbuffer())
        job_output.mkdir(parents=True, exist_ok=True)

        cmd = [demucs, "-n", model, "-o", str(job_output)]
        if mode.startswith("2 stems"):
            cmd += ["--two-stems", "vocals"]
        cmd += ["--shifts", str(shifts), str(input_path)]

        with st.status("Demucs is separating your audio… Keep this page open.", expanded=True) as status:
            st.write("Preparing audio and loading the AI model.")
            st.write("This can take a while on CPU-only systems.")
            try:
                result = subprocess.run(cmd, capture_output=True, text=True, timeout=60*60*4)
                if result.returncode != 0:
                    status.update(label="Separation failed", state="error")
                    st.error("Demucs could not finish this file.")
                    with st.expander("Technical details"):
                        st.code((result.stderr or result.stdout or "No error output")[-12000:])
                    st.info("Try a shorter WAV/MP3 file, close other applications, and keep Quality / speed at 0.")
                else:
                    # Demucs writes output under <job_output>/<model>/<track-name>/
                    track_dir = job_output / model / safe_name(input_path.name)
                    if not track_dir.exists():
                        # Demucs may normalize the input track name differently; locate the generated stem folder.
                        candidates = [p for p in (job_output / model).glob("*") if p.is_dir()] if (job_output / model).exists() else []
                        track_dir = candidates[0] if candidates else track_dir
                    stems = get_stems(track_dir)
                    if not stems:
                        status.update(label="No stem files found", state="error")
                        st.error("Demucs finished but no output WAV files were found. Check the technical log.")
                        with st.expander("Demucs output"):
                            st.code((result.stdout or "")[-12000:])
                    else:
                        status.update(label="Separation complete", state="complete")
                        st.session_state.results = {"folder": str(track_dir), "stems": [str(p) for p in stems], "source": uploaded.name}
                        st.success("Your audio has been separated successfully.")
            except subprocess.TimeoutExpired:
                status.update(label="Processing timed out", state="error")
                st.error("The 4-hour processing limit was reached. Try a shorter audio file.")
            except Exception as exc:
                status.update(label="Unexpected error", state="error")
                st.exception(exc)

st.divider()
st.subheader("3. Your separated tracks")
if st.session_state.results:
    result = st.session_state.results
    stem_paths = [Path(p) for p in result["stems"] if Path(p).exists()]
    st.caption(f"Source: {result['source']}")
    if stem_paths:
        cols = st.columns(2)
        for i, path in enumerate(stem_paths):
            with cols[i % 2]:
                st.markdown(f"**{path.stem.replace('_', ' ').title()}**")
                st.audio(path.read_bytes(), format="audio/wav")
                st.download_button(f"Download {path.stem}.wav", data=path.read_bytes(),
                                   file_name=f"{path.stem}.wav", mime="audio/wav",
                                   key=f"download_{path}")
        zip_path = Path(result["folder"]).parent.parent / "separated_stems.zip"
        make_zip(stem_paths, zip_path)
        st.download_button("📦 Download all stems (ZIP)", data=zip_path.read_bytes(),
                           file_name="separated_stems.zip", mime="application/zip",
                           use_container_width=True)
    else:
        st.warning("The previous output files are no longer available. Run separation again.")
else:
    st.info("Your separated tracks will appear here after processing.")

with st.expander("ℹ️ Supported formats and notes"):
    st.write("Input formats: MP3, WAV, FLAC, OGG, M4A, AIFF. Demucs decodes audio through its installed audio backend; some formats may require FFmpeg.")
    st.write("2-stem mode produces vocals and no_vocals (instrumental). 4-stem mode produces vocals, drums, bass and other.")
    st.write("Output stems are WAV files. Separation quality depends on the source recording; artifacts can occur.")
