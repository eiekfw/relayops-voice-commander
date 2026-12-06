import os
from dataclasses import dataclass
from dotenv import load_dotenv

load_dotenv()


@dataclass(frozen=True)
class VoiceProfile:
    code: str
    tts_provider: str
    voice: str
    label: str
    stt_lang: str


class Settings:
    port: int = int(os.getenv("PORT", "8000"))
    host: str = os.getenv("HOST", "0.0.0.0")
    public_base_url: str = os.getenv("PUBLIC_BASE_URL", "").rstrip("/")

    gemini_api_key: str = os.getenv("GEMINI_API_KEY", "").strip()
    gemini_model: str = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite").strip()

    twilio_account_sid: str = os.getenv("TWILIO_ACCOUNT_SID", "").strip()
    twilio_auth_token: str = os.getenv("TWILIO_AUTH_TOKEN", "").strip()
    twilio_phone_number: str = os.getenv("TWILIO_PHONE_NUMBER", "").strip()
    twilio_validate_signature: bool = os.getenv("TWILIO_VALIDATE_SIGNATURE", "false").lower() == "true"
    outbound_page_passkey: str = os.getenv("OUTBOUND_PAGE_PASSKEY", "").strip()

    oncall_safety_pin: str = os.getenv("ONCALL_SAFETY_PIN", "7319").strip() or "7319"

    stt_provider: str = os.getenv("STT_PROVIDER", "Deepgram")
    stt_model: str = os.getenv("STT_MODEL", "nova-2-general")

    voices: dict[str, VoiceProfile] = {
        "en-US": VoiceProfile(
            code="en-US",
            tts_provider=os.getenv("EN_TTS_PROVIDER", "Google"),
            voice=os.getenv("EN_VOICE", "en-US-Journey-D"),
            label="English (US)",
            stt_lang="en-US",
        ),
        "zh-TW": VoiceProfile(
            code="zh-TW",
            tts_provider=os.getenv("ZH_TTS_PROVIDER", "Google"),
            voice=os.getenv("ZH_VOICE", "cmn-TW-Wavenet-A"),
            label="繁體中文 (TW)",
            stt_lang="zh-TW",
        ),
        "ja-JP": VoiceProfile(
            code="ja-JP",
            tts_provider=os.getenv("JA_TTS_PROVIDER", "Google"),
            voice=os.getenv("JA_VOICE", "ja-JP-Wavenet-D"),
            label="日本語 (JP)",
            stt_lang="ja-JP",
        ),
    }

    @property
    def twilio_configured(self) -> bool:
        return bool(self.twilio_account_sid and self.twilio_auth_token and self.twilio_phone_number)

    def resolve_public_http_base(self, headers: dict) -> str:
        if self.public_base_url:
            return self.public_base_url
        proto = (headers.get("x-forwarded-proto") or "http").split(",")[0].strip()
        host = headers.get("x-forwarded-host") or headers.get("host") or f"localhost:{self.port}"
        return f"{proto}://{host}"

    @staticmethod
    def http_to_ws(url: str) -> str:
        if url.startswith("https://"):
            return "wss://" + url[len("https://"):]
        if url.startswith("http://"):
            return "ws://" + url[len("http://"):]
        return url


settings = Settings()
