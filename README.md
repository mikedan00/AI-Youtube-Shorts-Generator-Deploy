# 🎬 AutoShorts AI — Streamlit Edition

Faceless YouTube Shorts / TikTok generator, packaged for **Streamlit Community
Cloud**. From a topic it writes a script (Hugging Face LLM), generates a
voiceover (edge-tts), pulls matching stock footage (Pexels), and edits it into a
9:16 short with transitions, an avatar, and optional subtitles.

This directory is the **deploy build**: no secrets, no GPU dependencies, ready to
push to GitHub and deploy. API keys are supplied through **Streamlit Secrets**,
never committed to the repo.

---

## 🚀 Deploy to Streamlit Community Cloud

1. Push this folder to a GitHub repo.
2. Go to [share.streamlit.io](https://share.streamlit.io) → **New app** → pick your
   repo / branch / `app.py`.
3. Open **App settings → Secrets** and paste:

   ```toml
   HF_TOKEN = "hf_your_real_token"
   PEXELS_API_KEY = "your_real_pexels_key"
   HF_MODEL = "meta-llama/Llama-3.3-70B-Instruct"
   ```

4. **Deploy.** `packages.txt` installs FFmpeg and Korean fonts on the container
   automatically.

Get the keys here (both have free tiers):
- Hugging Face token — https://huggingface.co/settings/tokens (Read scope)
- Pexels API key — https://www.pexels.com/api/

---

## 💻 Run locally

```bash
python -m venv venv
venv\Scripts\activate            # Windows  (use: source venv/bin/activate on macOS/Linux)
pip install -r requirements.txt
copy .env.example .env           # then fill in HF_TOKEN + PEXELS_API_KEY
streamlit run app.py
```

FFmpeg must be installed and on your PATH (`winget install ffmpeg` on Windows).

---

## ✨ Features

- **🧠 Script** — Hugging Face chat LLM (default `meta-llama/Llama-3.3-70B-Instruct`)
- **🌏 Korean / English narration** with matching edge-tts voices
- **🎞️ Dual-visual A/B split** stock footage from Pexels
- **✂️ FFmpeg editing** — trimming, xfade transitions, 9:16 1080×1920 output
- **🤖 Avatar** — upload an image (Ken Burns zoom) or a moving video (looped)
- **💬 Optional burned-in subtitles**

---

## ⚠️ Notes & limits

- **Talking avatar (lip-sync) is NOT available on Streamlit Cloud.** That feature
  needs a local NVIDIA GPU (SadTalker) and is intentionally hidden when no GPU
  backend is present. Everything else works on Cloud.
- **Free-tier performance:** video rendering is CPU/RAM heavy. Short clips
  generally work, but the free tier (≈1 GB RAM) can be slow or occasionally
  restart under load. For heavy use, run locally or on a VM.
- **Secrets:** never commit `.env` or `.streamlit/secrets.toml` — both are
  git-ignored. Use Streamlit Secrets in production.
