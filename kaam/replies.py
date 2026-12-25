"""Deterministic reply templates built strictly from verified DB state.

Never lets the LLM claim an action succeeded. Honesty contracts:
- reminder / calendar_event done -> "calendar file ready, tap to add" (never "reminder set")
- whatsapp_draft done            -> "draft ready, tap to send" (never "message sent")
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
            return "यह काम अभी Kaam नहीं कर सकता। अभी मैं notes बना सकता हूँ।"
        if lang == "mr-IN":
            return "हे काम सध्या Kaam करू शकत नाही. सध्या मी नोट्स सेव्ह करू शकतो."
        return "Kaam can't do that yet. Right now I can save notes for your approval."

    if not tasks:
        if chitchat_message.strip():
            return chitchat_message.strip()[:240]
        if lang == "hi-IN":
            return "इसमें कोई नया काम नहीं मिला। जब चाहें बोलकर note बनवाएँ।"
        if lang == "mr-IN":
            return "यामध्ये कोणतेही नवीन काम सापडले नाही. नोटसाठी पुन्हा बोला."
        return "I didn't find a task in that note. Tell me what to save whenever you're ready."

    awaiting = sum(1 for t in tasks if t["status"] == "awaiting_approval")
    needs_input = sum(1 for t in tasks if t["status"] == "needs_input")
    parts: list[str] = []

    if lang == "hi-IN":
        if awaiting:
            parts.append(f"{awaiting} नोट approval के लिए तैयार है। Approve बटन दबाएँ।" if awaiting == 1 else f"{awaiting} नोट्स approval के लिए तैयार हैं।")
        if needs_input:
            parts.append(f"{needs_input} काम में और जानकारी चाहिए।")
        if refusals:
            parts.append(f"{len(refusals)} हिस्सा अभी समर्थित नहीं है।")
    elif lang == "mr-IN":
        if awaiting:
            parts.append("१ नोट मंजुरीसाठी तयार आहे. Approve दाबा." if awaiting == 1 else f"{awaiting} नोट्स मंजुरीसाठी तयार आहेत.")
        if needs_input:
            parts.append(f"{needs_input} कामासाठी अधिक माहिती हवी आहे.")
        if refusals:
            parts.append(f"{len(refusals)} भाग सध्या समर्थित नाही.")
    else:
        if awaiting:
            parts.append("1 note is ready for approval. Tap Approve to save it." if awaiting == 1 else f"{awaiting} notes are ready for approval.")
        if needs_input:
            parts.append(f"{needs_input} item needs more detail.")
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
