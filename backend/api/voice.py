"""Vernacular Pre-Spend Pause Assistant endpoint."""

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile

from backend.api.rate_limit import get_client_ip
from backend.config import get_settings
from backend.privacy import require_external_processing_consent
from backend.sarvam.gateway import run_pre_spend_pause
from backend.schemas.voice import PreSpendResponse

router = APIRouter(prefix="/api", tags=["voice"])


@router.post("/voice/pre-spend-pause", response_model=PreSpendResponse)
async def pre_spend_pause_check(
    request: Request,
    consent_acknowledged: bool = Form(False),
    monthly_budget_remaining_paise: int = Form(1_000_000),
    text_input: str = Form(""),
    language: str = Form("enhi"),
    proposed_spend_paise_override: int | None = Form(None),
    is_recurring_emi: bool | None = Form(None),
    audio: UploadFile | None = File(None),
) -> PreSpendResponse:
    """Evaluate a proposed purchase via Saaras STT, deterministic runway math, Prism, 105B, and Bulbul TTS."""
    settings = get_settings()
    require_external_processing_consent(
        consent_acknowledged=consent_acknowledged,
        is_synthetic_demo=False,
    )

    if monthly_budget_remaining_paise < 0 or monthly_budget_remaining_paise > 1_000_000_000:
        raise HTTPException(
            status_code=400,
            detail={
                "error_code": "invalid_budget_amount",
                "message": "Monthly remaining budget must be between ₹0 and ₹1,00,00,000.",
            },
        )
    if proposed_spend_paise_override is not None and proposed_spend_paise_override <= 0:
        raise HTTPException(
            status_code=400,
            detail={
                "error_code": "invalid_spend_amount",
                "message": "Proposed spend override must be greater than ₹0.",
            },
        )

    audio_bytes: bytes | None = None
    audio_filename: str | None = None
    audio_mime_type: str | None = None

    if audio is not None:
        audio_bytes = await audio.read()
        if len(audio_bytes) > settings.max_audio_bytes:
            raise HTTPException(
                status_code=413,
                detail={
                    "error_code": "audio_too_large",
                    "message": "Voice clip exceeds the 5 MB upload limit (keep clips under 30 seconds).",
                },
            )
        if audio_bytes:
            audio_filename = audio.filename or "clip.webm"
            audio_mime_type = audio.content_type or "audio/webm"
        else:
            audio_bytes = None

    if not audio_bytes and not text_input.strip():
        raise HTTPException(
            status_code=400,
            detail={
                "error_code": "empty_pre_spend_input",
                "message": "Provide a short voice recording or describe your planned spend in text.",
            },
        )

    await request.app.state.rate_limiter.check(get_client_ip(request))

    return await run_pre_spend_pause(
        audio_bytes=audio_bytes,
        audio_filename=audio_filename,
        audio_mime_type=audio_mime_type,
        text_input=text_input,
        monthly_budget_remaining_paise=monthly_budget_remaining_paise,
        language=language,
        proposed_spend_paise_override=proposed_spend_paise_override,
        is_recurring_emi_override=is_recurring_emi,
        settings=settings,
        stt_adapter=getattr(request.app.state, "stt_adapter", None),
        prism_adapter=getattr(request.app.state, "prism_adapter", None),
        llm_adapter=getattr(request.app.state, "llm_adapter", None),
        tts_adapter=getattr(request.app.state, "tts_adapter", None),
    )
