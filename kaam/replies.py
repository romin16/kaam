"""Deterministic reply templates built strictly from verified DB state.

Never lets the LLM claim an action succeeded. Honesty contracts:
- reminder / calendar_event done -> "calendar file ready, tap to add" (never "reminder set")
- whatsapp_draft done            -> "draft ready, tap to send" (never "message sent")
- email_draft done               -> "email draft ready, tap to open" (never "email sent")
"""
from __future__ import annotations

from typing import Any

from kaam.models import ReplyLanguage


def turn_reply(
    lang: ReplyLanguage,
    *,
    tasks: list[dict[str, Any]],
    refusals: list[dict[str, str]],
    chitchat_message: str = "",
) -> str:
    if not tasks and refusals:
        if lang == "hi-IN":
            return "यह काम अभी Kaam नहीं कर सकता। मैं reminders, calendar events, WhatsApp drafts, email drafts और notes बना सकता हूँ।"
        if lang == "mr-IN":
            return "हे काम सध्या Kaam करू शकत नाही. मी reminders, calendar events, WhatsApp drafts, email drafts आणि notes तयार करू शकतो."
        return "Kaam can't do that. I can create reminders, calendar events, WhatsApp drafts, email drafts, or notes."

    if not tasks:
        if chitchat_message.strip():
            return chitchat_message.strip()[:240]
        if lang == "hi-IN":
            return "इसमें कोई नया काम नहीं मिला। जब चाहें बोलकर काम बताएँ।"
        if lang == "mr-IN":
            return "यामध्ये कोणतेही नवीन काम सापडले नाही. तयार झाल्यावर पुन्हा बोला."
        return "I didn't find a task in that note. Tell me what to save whenever you're ready."

    awaiting = sum(1 for t in tasks if t["status"] == "awaiting_approval")
    needs_input = sum(1 for t in tasks if t["status"] == "needs_input")
    cancelled = sum(1 for t in tasks if t["status"] == "cancelled")
    parts: list[str] = []

    if lang == "hi-IN":
        if awaiting:
            parts.append(f"{awaiting} काम approval के लिए तैयार है।" if awaiting == 1 else f"{awaiting} काम approval के लिए तैयार हैं।")
        if needs_input:
            parts.append(f"{needs_input} काम में और जानकारी चाहिए।")
        if cancelled:
            parts.append(f"{cancelled} काम रद्द किया गया।")
        if refusals:
            parts.append(f"{len(refusals)} हिस्सा समर्थित नहीं है और छोड़ दिया गया।")
    elif lang == "mr-IN":
        if awaiting:
            parts.append("१ काम मंजुरीसाठी तयार आहे." if awaiting == 1 else f"{awaiting} कामे मंजुरीसाठी तयार आहेत.")
        if needs_input:
            parts.append(f"{needs_input} कामासाठी अधिक माहिती हवी आहे.")
        if cancelled:
            parts.append(f"{cancelled} काम रद्द केले.")
        if refusals:
            parts.append(f"{len(refusals)} भाग समर्थित नाही म्हणून वगळला.")
    else:
        if awaiting:
            parts.append("1 item is ready for approval." if awaiting == 1 else f"{awaiting} items are ready for approval.")
        if needs_input:
            parts.append("1 item needs more detail." if needs_input == 1 else f"{needs_input} items need more detail.")
        if cancelled:
            parts.append(f"{cancelled} item cancelled.")
        if refusals:
            parts.append(f"{len(refusals)} part wasn't supported and was skipped.")
    return " ".join(parts)


def verified_done_reply(lang: ReplyLanguage, task: dict[str, Any]) -> str:
    action = task["action_type"]
    title = task["title"]
    if action == "note":
        if lang == "hi-IN":
            return f"नोट सेव और verify हो गया: {title}."
        if lang == "mr-IN":
            return f"नोट सेव्ह आणि तपासली आहे: {title}."
        return f"Note saved and verified: {title}."
    if action in {"reminder", "calendar_event"}:
        if lang == "hi-IN":
            return f"कैलेंडर फ़ाइल तैयार है, जोड़ने के लिए tap करें: {title}."
        if lang == "mr-IN":
            return f"कॅलेंडर फाइल तयार आहे, जोडण्यासाठी tap करा: {title}."
        return f"Calendar file ready, tap to add: {title}."
    if action == "whatsapp_draft":
        if lang == "hi-IN":
            return "WhatsApp draft तैयार है, भेजने के लिए tap करें।"
        if lang == "mr-IN":
            return "WhatsApp draft तयार आहे, पाठवण्यासाठी tap करा."
        return "WhatsApp draft ready, tap to send."
    if action == "email_draft":
        if lang == "hi-IN":
            return "Email draft तैयार है, खोलने के लिए tap करें।"
        if lang == "mr-IN":
            return "Email draft तयार आहे, उघडण्यासाठी tap करा."
        return "Email draft ready, tap to open."
    return f"Verified: {title}."


def failed_reply(lang: ReplyLanguage) -> str:
    if lang == "hi-IN":
        return "मैं इसे verify नहीं कर पाया, इसलिए कुछ भी done मार्क नहीं किया गया। कृपया फिर कोशिश करें।"
    if lang == "mr-IN":
        return "मला ते तपासता आले नाही, म्हणून काहीही पूर्ण केलेले नाही. कृपया पुन्हा प्रयत्न करा."
    return "I couldn't verify that action, so nothing was marked done. Please try again."


def cancelled_reply(lang: ReplyLanguage, title: str) -> str:
    if lang == "hi-IN":
        return f"रद्द किया गया: {title}."
    if lang == "mr-IN":
        return f"रद्द केले: {title}."
    return f"Cancelled: {title}."
