import os
import json
import re
from huggingface_hub import InferenceClient
from dotenv import load_dotenv

load_dotenv()

# Default model served via Hugging Face Inference Providers.
# Override with HF_MODEL in .env. A model may carry an optional provider suffix
# in the form "org/model:provider" (e.g. "google/gemma-4-31B-it:deepinfra"),
# where provider is one of deepinfra, novita, together, groq, fireworks-ai, ...
DEFAULT_MODEL = "google/gemma-4-31B-it:deepinfra"


def _split_model_provider(model_id):
    """
    "org/model:provider" -> ("org/model", "provider")
    "org/model"          -> ("org/model", None)
    (HF model ids never contain ':', so the suffix is unambiguous.)
    """
    if ":" in model_id:
        name, provider = model_id.rsplit(":", 1)
        return name.strip(), provider.strip()
    return model_id.strip(), None


def _get_client(provider=None):
    token = os.getenv("HF_TOKEN") or os.getenv("HUGGINGFACE_API_KEY")
    if not token:
        raise RuntimeError(
            "HF_TOKEN is not set. Get a token at https://huggingface.co/settings/tokens "
            "and put it in a .env file (HF_TOKEN=hf_...) or set the environment variable."
        )
    kwargs = {"api_key": token}
    if provider:
        kwargs["provider"] = provider
    return InferenceClient(**kwargs)


def _extract_json_array(text):
    """
    LLMs often wrap JSON in markdown fences or add commentary.
    Pull out the first JSON array found in the response.
    """
    text = text.replace("```json", "").replace("```", "").strip()
    match = re.search(r"\[.*\]", text, re.DOTALL)
    if match:
        text = match.group(0)
    return json.loads(text)


class ContentBrain:
    def __init__(self, model=None):
        raw_model = model or os.getenv("HF_MODEL", DEFAULT_MODEL)
        self.model, self.provider = _split_model_provider(raw_model)
        self.client = _get_client(self.provider)

    def _chat(self, prompt, max_tokens=2048, temperature=0.8):
        response = self.client.chat_completion(
            model=self.model,
            messages=[{"role": "user", "content": prompt}],
            max_tokens=max_tokens,
            temperature=temperature,
        )
        return response.choices[0].message.content

    def get_trending_topic(self, language="en"):
        """
        In a full build, this would scrape Google Trends or Twitter.
        For now, we ask the LLM to pick a viral niche topic.
        """
        prompt = (
            "Give me 1 specific, viral, and engaging topic for a Short Documentary. "
            "It should be a 'Engaging Did you know' fact or a 'Fun/intriguing Engaging News'. "
            "Return ONLY the topic name, nothing else."
        )
        if language == "ko":
            prompt += " Write the topic name in Korean."
        topic = self._chat(prompt, max_tokens=100).strip().strip('"')
        print(f"🎯 Selected Topic: {topic}")
        return topic

    def generate_script(self, topic, language="en"):
        """
        Generates a structured JSON script with visual cues.
        language: "en" (English narration) or "ko" (Korean narration).
        Visual search keywords stay in English either way (Pexels works best in English).
        """
        print(f"📝 Writing script for: {topic}...")

        if language == "ko":
            language_rule = (
                '- **Language:** Write the "text" field in natural, engaging KOREAN '
                "(다큐멘터리 나레이션 스타일, 존댓말 '~합니다/~습니다'체). "
                "BUT keep visual_1 and visual_2 strictly in ENGLISH — they are stock-video search terms."
            )
        else:
            language_rule = '- **Language:** Write the "text" field in English.'
        prompt = f"""
    You are the lead scriptwriter for a high-retention "Edutainment" YouTube Shorts channel.
    Topic: {topic}

    ### GOAL:
    Create a script where every sentence has a "Visual Switch".
    To keep retention high, we need TWO different stock videos for every single scene.

    ### 1. SCRIPT REQUIREMENTS (The Voiceover):
    {language_rule}
    - **Perspective:** Strictly **3rd Person** ("Scientists found...", "The ocean hides...").
    - **Tone:** Engaging, fast-paced, logical. No fluff.
    - **Structure:** 8-9 Scenes total.
    - **Flow:** Hook -> Context -> Mechanism (How it works) -> Twist -> Outro.

    ### 2. VISUAL REQUIREMENTS (Dual Visuals):
    - For EVERY scene, provide TWO distinct search terms:
      - **visual_1:** Matches the *start* of the sentence.
      - **visual_2:** Matches the *end* of the sentence or provides a reaction/context.
    - **Strictly Literal:** If the text is "The economy crashed," do NOT search "sad man". Search "Stock market red chart".

    ### OUTPUT FORMAT (Strict JSON — respond with ONLY the JSON array, no commentary):
    [
        {{
            "id": 1,
            "text": "In 1995, fourteen wolves were released into Yellowstone Park, and they changed the rivers.",
            "visual_1": "wolves running snow aerial",
            "visual_2": "river flowing forest drone",
            "mood": "intriguing"
        }},
        {{
            "id": 2,
            "text": "It sounds impossible, but the biology is actually simple math.",
            "visual_1": "person shocked looking at camera",
            "visual_2": "blackboard math equations chalk",
            "mood": "educational"
        }}
    ]
    """
        raw = self._chat(prompt, max_tokens=3000)

        try:
            return _extract_json_array(raw)
        except json.JSONDecodeError:
            print("❌ Error parsing JSON. Raw output:")
            print(raw)
            return None


# --- TESTING THE MODULE ---
if __name__ == "__main__":
    brain = ContentBrain()
    topic = brain.get_trending_topic()
    script = brain.generate_script(topic)

    # Save to file to verify
    with open("script.json", "w") as f:
        json.dump(script, f, indent=4)
        print("✅ Script saved to script.json")
