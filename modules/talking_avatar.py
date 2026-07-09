"""
Talking-avatar (lip-sync) generation via a local SadTalker install.

SadTalker runs in its own Python 3.10 venv (heavy torch/CUDA deps) that is
isolated from the main app's Python 3.12 environment, so we drive it as a
subprocess rather than importing it.

Layout created by the setup steps:
    SadTalker/
        venv310/            # dedicated Python 3.10 venv
        inference.py        # SadTalker CLI entry point
        checkpoints/        # model weights
        gfpgan/weights/     # face-enhancer weights
"""
import os
import shutil
import subprocess
import sys
import tempfile

_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SADTALKER_DIR = os.path.join(_PROJECT_ROOT, "SadTalker")
SADTALKER_PYTHON = os.path.join(SADTALKER_DIR, "venv310", "Scripts", "python.exe")
_CHECKPOINT_DIR = os.path.join(SADTALKER_DIR, "checkpoints")


def is_available():
    """True only if the SadTalker venv and model checkpoints are present."""
    if not (os.path.isfile(SADTALKER_PYTHON) and
            os.path.isdir(SADTALKER_DIR) and
            os.path.isfile(os.path.join(SADTALKER_DIR, "inference.py"))):
        return False
    # at least one main model checkpoint must exist
    for name in ("SadTalker_V0.0.2_256.safetensors", "SadTalker_V0.0.2_512.safetensors"):
        if os.path.isfile(os.path.join(_CHECKPOINT_DIR, name)):
            return True
    return False


def _to_wav(audio_path, work_dir):
    """SadTalker is happiest with a wav; convert whatever we were given."""
    wav_path = os.path.join(work_dir, "driver.wav")
    subprocess.run(
        ["ffmpeg", "-y", "-i", audio_path, "-ar", "16000", "-ac", "1", wav_path],
        capture_output=True, check=True,
    )
    return wav_path


def _downscale_source(image_path, work_dir, max_edge=1280):
    """
    With preprocess='full', SadTalker's face enhancer runs on the *entire* frame
    at the source resolution. A 3000px+ portrait makes a 3s clip take minutes, so
    cap the long edge — the final short is only 1080x1920 anyway.
    Returns a (possibly resized) image path.
    """
    from PIL import Image

    img = Image.open(image_path).convert("RGB")
    w, h = img.size
    if max(w, h) <= max_edge:
        return image_path

    scale = max_edge / max(w, h)
    # keep dimensions even (some codecs/filters dislike odd sizes)
    new_w = int(round(w * scale)) // 2 * 2
    new_h = int(round(h * scale)) // 2 * 2
    resized = img.resize((new_w, new_h), Image.LANCZOS)
    out = os.path.join(work_dir, "source_resized.png")
    resized.save(out)
    print(f"   🔧 source downscaled {w}x{h} -> {new_w}x{new_h}")
    return out


def generate_talking_clip(image_path, audio_path, out_path,
                          size=256, enhancer="gfpgan", still=True, preprocess="full",
                          timeout=1200):
    """
    Animate `image_path` to lip-sync `audio_path`; write the result to `out_path`.

    size=256 is fast; 512 is sharper but ~2x slower and needs more VRAM.
    enhancer="gfpgan" restores face detail (recommended); pass None to skip.
    Returns out_path on success, raises RuntimeError otherwise.
    """
    if not is_available():
        raise RuntimeError(
            "SadTalker is not installed. Run SadTalker/download_models.ps1 and "
            "make sure SadTalker/venv310 exists."
        )

    results_dir = tempfile.mkdtemp(prefix="sadtalker_", dir=SADTALKER_DIR)
    try:
        wav_path = _to_wav(audio_path, results_dir)
        src_image = _downscale_source(image_path, results_dir)

        cmd = [
            SADTALKER_PYTHON, "inference.py",
            "--source_image", os.path.abspath(src_image),
            "--driven_audio", os.path.abspath(wav_path),
            "--result_dir", results_dir,
            "--checkpoint_dir", _CHECKPOINT_DIR,
            "--size", str(size),
            "--preprocess", preprocess,
        ]
        if still:
            cmd.append("--still")
        if enhancer:
            cmd += ["--enhancer", enhancer]

        env = dict(os.environ)
        # keep SadTalker from grabbing all VRAM at once on an 8GB laptop GPU
        env.setdefault("PYTORCH_CUDA_ALLOC_CONF", "max_split_size_mb:256")

        print(f"🗣️ SadTalker: animating {os.path.basename(image_path)} "
              f"({size}px, enhancer={enhancer})...")
        proc = subprocess.run(
            cmd, cwd=SADTALKER_DIR, env=env,
            capture_output=True, text=True, timeout=timeout,
        )
        if proc.returncode != 0:
            tail = (proc.stderr or proc.stdout or "")[-1500:]
            raise RuntimeError(f"SadTalker failed (exit {proc.returncode}):\n{tail}")

        # SadTalker writes results_dir/<timestamp>.mp4
        clips = [
            os.path.join(results_dir, f)
            for f in os.listdir(results_dir)
            if f.lower().endswith(".mp4")
        ]
        if not clips:
            raise RuntimeError("SadTalker produced no output video.")

        newest = max(clips, key=os.path.getmtime)
        os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
        shutil.move(newest, out_path)
        print(f"   ✅ Talking clip: {out_path}")
        return out_path
    finally:
        shutil.rmtree(results_dir, ignore_errors=True)


# --- quick manual test ---
if __name__ == "__main__":
    print("SadTalker available:", is_available())
    if len(sys.argv) >= 3:
        generate_talking_clip(sys.argv[1], sys.argv[2],
                              os.path.join(_PROJECT_ROOT, "assets", "temp", "talking_test.mp4"))
