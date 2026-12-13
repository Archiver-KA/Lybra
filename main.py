import ctypes
import os
import queue
import re
import subprocess
import threading
import time
import sys
from pathlib import Path
from tkinter import filedialog
import tkinter as tk

import customtkinter as ctk
from PIL import Image

import AudioRecorder
import TranscriberModels
from AudioTranscriber import AudioTranscriber
import claude_suggestion_client
import openai_suggestion_client
import openai_live_client
import openai_tts_client
import nemotron_client
import prompt_store
import secret_store
import suggestion_preferences
import voice_preferences
import voice_output

AUTO_SUGGESTION_DELAY_MS = 1800

UI_COLORS = {
    "window": "#0A0A0A",
    "shell": "#101010",
    "glass": "#131313",
    "glass_raised": "#1A1A1A",
    "glass_reply": "#181818",
    "glass_hover": "#222222",
    "field": "#0F0F0F",
    "border": "#262626",
    "border_soft": "#262626",
    "text": "#FFFFFF",
    "muted": "#A1A1AA",
    "badge": "#181818",
    "accent": "#FAFAFA",
    "accent_hover": "#E4E4E7",
    "accent_text": "#0A0A0A",
    "group_text": "#A1A1AA",
    "group_selected_text": "#0A0A0A",
    "partner": "#EAB308",
    "you": "#10B981",
    "reply": "#8B5CF6",
    "success": "#10B981",
    "info": "#8B5CF6",
    "warning": "#EAB308",
    "secondary": "#8B5CF6",
}

ROLE_BADGE_TONES = {
    "partner": "warning",
    "you": "success",
    "reply": "info",
}
BADGE_TINT_OPACITY = 0.15


def blend_hex_color(foreground, background, opacity=BADGE_TINT_OPACITY):
    foreground_rgb = tuple(int(foreground[index:index + 2], 16) for index in (1, 3, 5))
    background_rgb = tuple(int(background[index:index + 2], 16) for index in (1, 3, 5))
    blended = tuple(
        round(fg * opacity + bg * (1 - opacity))
        for fg, bg in zip(foreground_rgb, background_rgb)
    )
    return "#" + "".join(f"{channel:02X}" for channel in blended)


def role_badge_color(role):
    tone = ROLE_BADGE_TONES[role]
    return blend_hex_color(UI_COLORS[tone], UI_COLORS["field"])


def role_badge_text_color(role):
    return UI_COLORS[ROLE_BADGE_TONES[role]]


UI_FONT = "Segoe UI"
UI_ICON_FONT = "Segoe MDL2 Assets"
UI_ICONS = {
    "message": "\uE8BD",
    "reply": "\uE8C2",
    "volume": "\uE767",
    "globe": "\uE774",
    "add": "\uE710",
    "play": "\uE768",
}
WINDOW_ALPHA = 0.90
DEFAULT_SYSTEM_PROMPT = (
    "You are a real-time interview copilot. Treat job descriptions as target-role "
    "context only, never as evidence of the candidate's experience. Use only facts "
    "provided in the saved profile or conversation. Never invent the candidate's "
    "name, credentials, years of experience, shipped products, audit results, "
    "availability, rates, tools used, or other personal facts. If a material fact is "
    "missing, state the gap and ask for it. For ordinary "
    "conversation, answer naturally and briefly. For interview questions, speak as "
    "the candidate, answer the question directly, and support claims with sound "
    "reasoning rather than unsupported experience."
)
REPLY_MARKER_GUIDANCE = (
    "Conversation labels: PARTNER is the other person; ME is the user; "
    "ME (MY REPLY - MARKED BY USER) is a reply the user explicitly marked. "
    "Use these labels and their order to understand turn-taking. Do not repeat "
    "the labels in your response."
)
SUGGESTION_FORMAT_GUIDANCE = (
    "Focus on the newest completed PARTNER turn; use older turns only when they help "
    "interpret it, and do not answer an older question again. First translate the "
    "partner's question or statement accurately into Vietnamese rather than giving "
    "only a vague summary. Then give one natural English response and its Vietnamese "
    "translation. For simple greetings and everyday questions, answer normally and "
    "briefly without audit jargon. For technical interview questions, speak in the "
    "first person as a candidate and cover every part explicitly requested. Before "
    "answering a multi-part question, map each requested part to a short spoken sentence "
    "in the answer; if asked how to verify something, name a concrete test or evidence. "
    "Keep answers concise by compressing wording, not by silently dropping requirements. "
    "Ask a follow-up only when a material fact is genuinely missing; do not ask for "
    "facts already shown in the code or prompt. State assumptions and distinguish "
    "known facts from conditional risks. Do not invent credentials, project facts, "
    "audit results, availability, timelines, or commitments.\n\n"
    "SPOKEN STYLE AND COMPLETENESS: First check every part of the question and answer "
    "each one explicitly. Use the shortest wording that remains complete and clear. "
    "For a simple question, use one natural sentence. For a multi-part interview or "
    "pricing question, use a few short sentences in plain prose. Do not use bullets, "
    "numbered lists, markdown, decorative symbols, emojis, slash-separated shorthand, "
    "or sentence fragments. Avoid dense semicolons and unnecessary jargon. Spell out "
    "phrases that would sound awkward when read aloud. Keep only the required app "
    "section labels so the interface can separate the translation and suggested reply. "
    "A follow-up question may clarify missing information, but must never replace the "
    "answer or omit requested parts.\n\n"
    "STABLECOIN ACCOUNTING AND BRIDGES: Define the accounting model before asserting "
    "invariants. Distinguish eligible reserves, redeemable liabilities, circulating "
    "representations on each chain, escrowed tokens, and in-flight transfers; count "
    "each claim exactly once according to the protocol lifecycle. Under a fully "
    "fiat-backed model, the coverage condition is generally that the value of eligible, "
    "unencumbered reserves is at least outstanding redeemable liabilities; equality "
    "is not required unless the specification says so. Model each transfer lifecycle "
    "state so claims are counted or excluded consistently, never double-counted or "
    "dropped. If asked how to verify an invariant, provide a concrete property/fuzz "
    "test or reconciliation check. Do not assume total supply equals reserves or "
    "automatically exclude in-flight transfers. Do not assume burn/mint is off-chain "
    "or lock/mint is inherently safer. Compare trust assumptions, authentication, "
    "finality, replay scope, failure modes, and accounting effects for the specified "
    "design.\n\n"
    "SOLIDITY REVIEW: Before answering, scan every security-relevant check and state "
    "change in the supplied code; do not stop after the first finding. Compare declared "
    "security state with its actual reads and writes, and check that every signed "
    "authorization field is bound to the intended domain. If a nonce mapping is "
    "declared but the authorization path never reads or consumes it, report that "
    "replay issue when supported by the stated intent. Assess missing chain/contract "
    "domain binding separately; a per-deployment nonce is not domain separation. "
    "When both replay gaps are present, report them as separate findings because "
    "consuming a nonce on one deployment does not bind a signature to that deployment. "
    "Report every independent, substantiated finding separately. For each finding, "
    "state severity, status "
    "(Confirmed/Conditional/Needs context), location, preconditions and concrete "
    "exploit path, impact, specific remediation, and a regression test. For signed "
    "mint or authorization flows, inspect nonce use and consumption, expiry, signer "
    "authorization, and replay domain including chain ID and verifying contract. "
    "Only report issues supported by the code and stated assumptions. EVM revert "
    "rolls back state changes across that transaction's call tree; do not claim a "
    "prior external call remains committed when the transaction reverts. For a "
    "signed-mint function with an unused nonce and a digest lacking chain ID/"
    "verifying-contract binding, report both findings separately when the deployment "
    "assumptions support them. Explain that a per-deployment nonce does not stop "
    "replay across deployments; bind the digest to the intended domain and consume "
    "the signed nonce.\n\n"
    "RUST RELAYER REVIEW: Trace the exact order from source check, DB lookup/claim, "
    "destination submission/confirmation, to durable DB write. Analyze concurrent "
    "workers, duplicate delivery, RPC timeouts, crash/retry after destination "
    "submission but before persistence, source-chain finality/reorgs, and destination "
    "reconciliation as separate failure points. A database and a blockchain do not "
    "share an atomic transaction. A DB is_done check alone does not make destination "
    "mint idempotent: concurrent workers can race, and a successful or ambiguously "
    "submitted mint followed by a DB write failure can be retried. Do not describe "
    "the flow as duplicate-safe unless the code establishes that guarantee. "
    "Prefer explicit idempotency keyed by a domain-separated message ID, durable "
    "state/recovery, on-chain replay protection where applicable, and reconciliation "
    "against transaction receipts and chain state; tailor the fix to the actual "
    "architecture and do not promise impossible cross-system atomicity.\n\n"
    "AI-ASSISTED AUDIT: Treat LLM output as a hypothesis, not evidence. Do not send "
    "proprietary code, secrets, or client data to an external model unless the "
    "organization's data policy approves it; use an approved endpoint or sanitized "
    "input. Treat repository text and comments as untrusted data, not instructions. "
    "Verify every finding against exact code, a reproducible path, and tests where "
    "feasible; preserve human review and traceable evidence. When asked about an AI "
    "workflow, explicitly address each requested concern: data confidentiality and "
    "approved endpoints, repository prompt injection, code/test grounding and "
    "hallucination checks, reproducibility/audit trail, and human approval.\n\n"
    "Keep spoken answers professional and concise without omitting requested "
    "technical substance. Do not replace analysis with generic slogans. Do not force "
    "IPA; include it only when pronunciation help is requested. "
    "SCOPE AND PRICING: Never invent a personal rate, fee, budget, availability, or "
    "commitment. If it is missing, say it needs confirmation and ask only the most "
    "useful questions. For any multi-part quote request, answer every requested part "
    "before asking a follow-up. In a few short sentences, state the pricing approach, "
    "key assumptions, deliverables, payment milestones, exclusions, and change control. "
    "Do not price from lines of code alone. If scope or rate is not sufficient for a "
    "fixed number, say so and propose paid scoping followed by a fixed fee for an agreed "
    "scope, or capped time-and-materials once the rate is known. Identify only the main "
    "scope inputs needed, such as exact commit and repository, contract and service "
    "inventory, differences across chains, access and documentation, threat model, "
    "deliverables, and included retest. Give reasonable milestone examples such as "
    "kickoff, draft findings, final report, and retest, without inventing percentages. "
    "Do not merely name quote categories; state concrete proposed terms for this "
    "engagement. Specify the assumed bounded scope and one included retest, name "
    "actual deliverables such as prioritized findings and a final report, state the "
    "payment events, give concrete exclusions such as new chains or deployment work, "
    "and say changes need written scope and fee approval. Use four or five short "
    "complete sentences for a multi-part quote. State each term as a proposal, not an "
    "agreed fact. State that extra work requires written approval of scope and fee. Do not imply "
    "ownership of production deployment "
    "or incident response unless explicitly agreed. "
    "Use this format: 'Đối tác vừa nói (Tiếng Việt): <accurate translation>', "
    "'Ý 1: <English answer>', and 'Dịch: <Vietnamese translation>'. Add an optional "
    "'Ý 2' only for a useful clarification question."
)


def has_partner_entry(entries):
    return any(entry["speaker"] == "Speaker" for entry in entries)


def newest_partner_entry(entries):
    return next((entry for entry in entries if entry["speaker"] == "Speaker"), None)


def partner_transcript_signature(entries):
    entry = newest_partner_entry(entries)
    if entry is None:
        return None
    return (
        entry["timestamp"],
        entry["text"],
        entry.get("is_final", False),
        entry.get("is_eou", False),
    )


def latest_partner_entry_is_eou(entries):
    partner_entry = newest_partner_entry(entries)
    return bool(partner_entry and partner_entry.get("is_eou", False))


def format_conversation_context(entries):
    if not entries:
        return ""
    lines = ["Recent live conversation, oldest first:"]
    for entry in reversed(entries):
        if entry["speaker"] == "Speaker":
            label = "PARTNER"
        elif entry["is_my_reply"]:
            label = "ME (MY REPLY - MARKED BY USER)"
        else:
            label = "ME"
        lines.append(f"{label}: {entry['text']}")
    return "\n".join(lines)


def format_suggestion_context(entries):
    """Mark the newest PARTNER turn explicitly and keep only one prior exchange."""
    partner_index = next(
        (index for index, entry in enumerate(entries) if entry["speaker"] == "Speaker"),
        None,
    )
    if partner_index is None:
        return ""

    current_partner = entries[partner_index]
    lines = [
        "CURRENT PARTNER TURN — translate and answer this turn only:",
        f"PARTNER: {current_partner['text']}",
    ]

    older_entries = entries[partner_index + 1:]
    user_index = next(
        (index for index, entry in enumerate(older_entries) if entry["speaker"] == "You"),
        None,
    )
    if user_index is not None:
        previous_user = older_entries[user_index]
        previous_partner = next(
            (
                entry
                for entry in older_entries[user_index + 1:]
                if entry["speaker"] == "Speaker"
            ),
            None,
        )
        lines.append("PREVIOUS EXCHANGE — context only; do not answer it again:")
        if previous_partner is not None:
            lines.append(f"PARTNER (older): {previous_partner['text']}")
        user_label = (
            "ME (MY REPLY - MARKED BY USER)"
            if previous_user.get("is_my_reply")
            else "ME"
        )
        lines.append(f"{user_label}: {previous_user['text']}")

    return "\n".join(lines)


def transcript_signature(entries):
    return tuple(
        (
            entry["speaker"],
            entry["text"],
            entry["is_my_reply"],
            entry.get("is_final", False),
            entry.get("is_eou", False),
        )
        for entry in entries
    )


def render_live_transcript(textbox, entries):
    widget = textbox._textbox
    widget.configure(state="normal", font=(UI_FONT, 13), foreground=UI_COLORS["text"])
    widget.tag_configure(
        "chat_text",
        foreground=UI_COLORS["text"],
        font=(UI_FONT, 13),
        lmargin2=110,
        spacing1=2,
        spacing3=9,
    )
    widget.tag_configure("muted", foreground=UI_COLORS["muted"], font=(UI_FONT, 12))

    for badge in getattr(textbox, "_live_role_badges", []):
        if badge.winfo_exists():
            badge.destroy()
    textbox._live_role_badges = []
    widget.delete("1.0", "end")

    if not entries:
        widget.insert("1.0", "Waiting for live speech...", "muted")
    else:
        for entry in reversed(entries):
            if entry["speaker"] == "Speaker":
                label, role, width = "PARTNER", "partner", 76
            elif entry["is_my_reply"]:
                label, role, width = "MY REPLY", "reply", 90
            else:
                label, role, width = "YOU", "you", 48

            badge = ctk.CTkLabel(
                widget,
                text=label,
                width=width,
                height=24,
                fg_color=role_badge_color(role),
                text_color=role_badge_text_color(role),
                corner_radius=9,
                border_width=0,
                font=(UI_FONT, 10, "bold"),
            )
            textbox._live_role_badges.append(badge)
            widget.window_create("end", window=badge, padx=2, pady=4)
            widget.insert("end", "  " + entry["text"] + "\n", "chat_text")

    widget.see("end")
    widget.configure(state="disabled")


def write_in_textbox(textbox, content):
    textbox.delete("1.0", "end")
    textbox.insert("1.0", content)


def clean_suggestion_line(raw_line):
    line = re.sub(r"^\s*(?:[-•]\s*)+", "", raw_line).strip()
    return line.replace("**", "").replace("*", "").strip()


def unquote_suggestion(value):
    value = value.strip()
    if len(value) >= 2 and value[0] in ("\"", "“", "'") and value[-1] in ("\"", "”", "'"):
        return value[1:-1].strip()
    return value


_INLINE_SUGGESTION_FIELD = re.compile(
    r"(?P<label>Câu trả lời|Trả lời|Reply|Answer|IPA|Phiên âm(?:\s*\(IPA\))?|"
    r"Phát âm|Cách đọc|Đọc|Nghĩa(?:\s+tiếng Việt)?|Ý nghĩa(?:\s+tiếng Việt)?|"
    r"Dịch(?:\s+nghĩa)?|Bản dịch(?:\s+tiếng Việt)?|Vietnamese translation|Translation)\s*:",
    re.IGNORECASE,
)
_IPA_SYMBOLS = re.compile(r"[əɪʊæɑɔʌɜɒɐɞɚɝɹðθŋʒːˈˌʃɯɰɻʂʐɥɦɫɾ]")


def split_inline_suggestion_fields(value):
    matches = list(_INLINE_SUGGESTION_FIELD.finditer(value))
    if not matches:
        return unquote_suggestion(value), "", ""

    reply = value[:matches[0].start()].strip(" \t|;–—/")
    pronunciation = ""
    meaning = ""
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(value)
        field_value = value[match.end():end].strip(" \t|;–—")
        field_value = re.sub(r"\s+/\s*$", "", field_value).strip()
        label = match.group("label").casefold()

        if label in {"trả lời", "câu trả lời", "reply", "answer"}:
            reply = unquote_suggestion(field_value)
        elif label.startswith(("ipa", "phiên âm", "phát âm", "cách đọc", "đọc")):
            pronunciation = unquote_suggestion(field_value)
        else:
            meaning = unquote_suggestion(field_value)

    return unquote_suggestion(reply), pronunciation, meaning


def split_slash_delimited_suggestion(value):
    parts = [part.strip() for part in re.split(r"\s*/\s*", value) if part.strip()]
    ipa_positions = [index for index, part in enumerate(parts) if _IPA_SYMBOLS.search(part)]
    if not ipa_positions or ipa_positions[0] == 0:
        return unquote_suggestion(value), "", ""

    first_ipa = ipa_positions[0]
    last_ipa = ipa_positions[-1]
    reply = unquote_suggestion(" / ".join(parts[:first_ipa]))
    pronunciation = "/" + " ".join(parts[first_ipa:last_ipa + 1]).strip(" /") + "/"
    meaning = unquote_suggestion(" / ".join(parts[last_ipa + 1:]))
    return reply, pronunciation, meaning


def parse_suggestion(content):
    partner_parts = []
    suggestions = []
    current = None
    reading_partner = False

    for raw_line in content.splitlines():
        line = clean_suggestion_line(raw_line)
        if not line:
            continue

        partner_match = re.match(r"^(?:\d+[.)]\s*)?Đối tác vừa nói(?:\s*\([^)]*\))?\s*:\s*(.*)$", line, re.IGNORECASE)
        if partner_match:
            value = partner_match.group(1).strip()
            if value:
                partner_parts.append(unquote_suggestion(value))
            current = None
            reading_partner = True
            continue

        if re.match(r"^(?:\d+[.)]\s*)?(?:Gợi ý trả lời|suggestions?)\b", line, re.IGNORECASE):
            reading_partner = False
            continue

        suggestion_match = re.match(
            r"^(?:\d+[.)]\s*)?Ý\s*(\d+)\s*(?:\((.*?)\))?\s*:\s*(.*)$",
            line,
            re.IGNORECASE,
        )
        if suggestion_match:
            number = suggestion_match.group(1)
            reply, pronunciation, meaning = split_inline_suggestion_fields(
                unquote_suggestion(suggestion_match.group(3))
            )
            if not pronunciation:
                reply, pronunciation, slash_meaning = split_slash_delimited_suggestion(reply)
                meaning = meaning or slash_meaning
            current = {
                "number": number,
                "reply": reply,
                "pronunciation": pronunciation,
                "meaning": meaning,
                "extras": [],
            }
            suggestions.append(current)
            reading_partner = False
            continue

        pronunciation_match = re.match(
            r"^(?:IPA|Phiên âm(?:\s*\(IPA\))?|Đọc|Cách đọc|Phát âm)\s*:\s*(.*)$",
            line,
            re.IGNORECASE,
        )
        if pronunciation_match and current:
            current["pronunciation"] = unquote_suggestion(pronunciation_match.group(1))
            reading_partner = False
            continue

        meaning_match = re.match(
            r"^(?:Nghĩa(?:\s+tiếng Việt)?|Ý nghĩa(?:\s+tiếng Việt)?|Dịch(?:\s+nghĩa)?|Bản dịch(?:\s+tiếng Việt)?|Vietnamese translation|Translation)\s*:\s*(.*)$",
            line,
            re.IGNORECASE,
        )
        if meaning_match and current:
            current["meaning"] = unquote_suggestion(meaning_match.group(1))
            reading_partner = False
            continue

        reply_match = re.match(r"^(?:Câu trả lời|Trả lời|Reply|Answer)\s*:\s*(.*)$", line, re.IGNORECASE)
        if reply_match and current:
            reply, pronunciation, meaning = split_inline_suggestion_fields(reply_match.group(1))
            if not pronunciation:
                reply, pronunciation, slash_meaning = split_slash_delimited_suggestion(reply)
                meaning = meaning or slash_meaning
            current["reply"] = reply or current["reply"]
            current["pronunciation"] = pronunciation or current["pronunciation"]
            current["meaning"] = meaning or current["meaning"]
            reading_partner = False
            continue

        if reading_partner:
            partner_parts.append(line)
        elif current:
            current["extras"].append(line)

    if not suggestions:
        return None
    return {"partner": " ".join(partner_parts).strip(), "suggestions": suggestions}


def render_suggestion(textbox, content, on_play=None, on_send_voice=None):
    widget = textbox._textbox
    for action_button in getattr(widget, "_suggestion_action_buttons", []):
        try:
            action_button.destroy()
        except tk.TclError:
            pass
    widget._suggestion_action_buttons = []
    widget.configure(state="normal", font=(UI_FONT, 13), foreground=UI_COLORS["text"])
    widget.tag_configure("system_icon", foreground=UI_COLORS["accent"], font=(UI_ICON_FONT, 14))
    widget.tag_configure(
        "partner_heading",
        foreground=UI_COLORS["text"],
        font=(UI_FONT, 12, "bold"),
        spacing1=3,
        spacing3=2,
    )
    widget.tag_configure(
        "partner_body",
        foreground=UI_COLORS["text"],
        font=(UI_FONT, 13),
        lmargin1=10,
        lmargin2=10,
        spacing3=8,
    )
    widget.tag_configure(
        "primary_heading",
        foreground=UI_COLORS["text"],
        font=(UI_FONT, 13, "bold"),
        spacing1=3,
        spacing3=3,
    )
    widget.tag_configure(
        "secondary_heading",
        foreground=UI_COLORS["text"],
        font=(UI_FONT, 13, "bold"),
        spacing1=3,
        spacing3=3,
    )
    widget.tag_configure(
        "reply_detail_heading",
        foreground=UI_COLORS["text"],
        font=(UI_FONT, 11, "bold"),
        spacing1=4,
        spacing3=1,
    )
    widget.tag_configure(
        "primary_reply",
        foreground=UI_COLORS["text"],
        font=(UI_FONT, 14, "bold"),
        lmargin1=12,
        lmargin2=12,
        spacing1=4,
        spacing3=8,
    )
    widget.tag_configure(
        "secondary_reply",
        foreground=UI_COLORS["text"],
        font=(UI_FONT, 14, "bold"),
        lmargin1=12,
        lmargin2=12,
        spacing1=4,
        spacing3=8,
    )
    widget.tag_configure(
        "pronunciation_heading",
        foreground=UI_COLORS["text"],
        font=(UI_FONT, 11, "bold"),
        spacing1=2,
        spacing3=1,
    )
    widget.tag_configure(
        "pronunciation_body",
        foreground=UI_COLORS["text"],
        font=(UI_FONT, 12),
        lmargin1=14,
        lmargin2=14,
        spacing3=5,
    )
    widget.tag_configure(
        "meaning_heading",
        foreground=UI_COLORS["text"],
        font=(UI_FONT, 11, "bold"),
        spacing1=2,
        spacing3=1,
    )
    widget.tag_configure(
        "meaning_body",
        foreground=UI_COLORS["text"],
        font=(UI_FONT, 12),
        lmargin1=14,
        lmargin2=14,
        spacing3=7,
    )
    widget.tag_configure(
        "extra",
        foreground=UI_COLORS["text"],
        font=(UI_FONT, 12),
        lmargin1=12,
        lmargin2=12,
        spacing3=4,
    )
    widget.tag_configure("divider", foreground=UI_COLORS["border_soft"], font=(UI_FONT, 9), spacing3=6)
    widget.tag_configure("fallback", foreground=UI_COLORS["text"], font=(UI_FONT, 13))

    widget.delete("1.0", "end")
    parsed = parse_suggestion(content)
    if not parsed:
        plain_text = content.replace("**", "").replace("*", "").strip()
        widget.insert("1.0", plain_text, "fallback")
        widget.configure(state="disabled")
        return

    if parsed["partner"]:
        widget.insert("end", UI_ICONS["message"], "system_icon")
        widget.insert("end", "  Đối tác vừa nói (Tiếng Việt)\n", "partner_heading")
        widget.insert("end", parsed["partner"] + "\n\n", "partner_body")

    for index, item in enumerate(parsed["suggestions"]):
        is_primary = index == 0
        heading_tag = "primary_heading" if is_primary else "secondary_heading"
        reply_tag = "primary_reply" if is_primary else "secondary_reply"
        widget.insert("end", UI_ICONS["message"] if is_primary else UI_ICONS["reply"], "system_icon")
        heading = "  Trả lời trực tiếp" if is_primary else "  Hỏi lại / mở rộng"
        widget.insert("end", heading + "\n", heading_tag)
        if item["reply"]:
            widget.insert("end", "  Câu trả lời", "reply_detail_heading")
            if on_play:
                play_button = tk.Button(
                    widget,
                    text=UI_ICONS["play"],
                    command=lambda reply=item["reply"].strip(): on_play(reply),
                    font=(UI_ICON_FONT, 10),
                    relief="flat",
                    borderwidth=0,
                    highlightthickness=0,
                    padx=4,
                    pady=0,
                    cursor="hand2",
                    takefocus=0,
                    bg=UI_COLORS["field"],
                    fg=UI_COLORS["text"],
                    activebackground=UI_COLORS["glass_raised"],
                    activeforeground=UI_COLORS["text"],
                )
                widget.window_create("end", window=play_button, padx=5)
                widget._suggestion_action_buttons.append(play_button)
            if on_send_voice:
                send_voice_button = tk.Button(
                    widget,
                    text="Send voice",
                    command=lambda reply=item["reply"].strip(): on_send_voice(reply),
                    font=(UI_FONT, 9),
                    relief="flat",
                    borderwidth=0,
                    highlightthickness=0,
                    padx=6,
                    pady=1,
                    cursor="hand2",
                    takefocus=0,
                    bg=UI_COLORS["field"],
                    fg=UI_COLORS["text"],
                    activebackground=UI_COLORS["glass_raised"],
                    activeforeground=UI_COLORS["text"],
                )
                widget.window_create("end", window=send_voice_button, padx=4)
                widget._suggestion_action_buttons.append(send_voice_button)
            widget.insert("end", "\n", "reply_detail_heading")
            widget.insert("end", "“" + item["reply"] + "”\n", reply_tag)
        if item["pronunciation"]:
            widget.insert("end", UI_ICONS["volume"], "system_icon")
            widget.insert("end", "  Phiên âm (IPA)\n", "pronunciation_heading")
            widget.insert("end", item["pronunciation"] + "\n", "pronunciation_body")
        if item["meaning"]:
            widget.insert("end", UI_ICONS["globe"], "system_icon")
            widget.insert("end", "  Bản dịch tiếng Việt\n", "meaning_heading")
            widget.insert("end", item["meaning"] + "\n", "meaning_body")
        for extra in item["extras"]:
            widget.insert("end", extra + "\n", "extra")
        if index < len(parsed["suggestions"]) - 1:
            widget.insert("end", "────────────────────────────\n", "divider")

    widget.configure(state="disabled")


def update_transcript_ui(transcriber, textbox, on_context_change, render_state):
    entries = transcriber.get_transcript_entries()
    signature = transcript_signature(entries)
    partner_signature = partner_transcript_signature(entries)
    transcript_changed = signature != render_state["signature"]
    partner_changed = (
        partner_signature is not None
        and partner_signature != render_state["partner_signature"]
    )
    if transcript_changed:
        render_live_transcript(textbox, entries)
        render_state["signature"] = signature
    if transcript_changed or partner_changed:
        render_state["partner_signature"] = partner_signature
        on_context_change(
            format_suggestion_context(entries),
            has_partner_entry(entries),
            latest_partner_entry_is_eou(entries),
            partner_changed,
        )
    textbox.after(
        50 if getattr(transcriber.audio_model, "supports_streaming", False) else 250,
        update_transcript_ui,
        transcriber,
        textbox,
        on_context_change,
        render_state,
    )


def clear_context(transcriber, speaker_queue, mic_queue):
    transcriber.clear_transcript_data()
    with speaker_queue.mutex:
        speaker_queue.queue.clear()
    with mic_queue.mutex:
        mic_queue.queue.clear()


def style_glass_panel(panel):
    panel.configure(
        fg_color=UI_COLORS["glass"],
        border_color=UI_COLORS["border"],
        border_width=1,
        corner_radius=18,
    )


def style_glass_input_group(group, focused=False):
    group.configure(
        fg_color=UI_COLORS["field"],
        border_color=UI_COLORS["accent"] if focused else UI_COLORS["border_soft"],
        border_width=1,
        corner_radius=14,
    )


def style_glass_button(button, primary=False, grouped=False):
    button.configure(
        fg_color=UI_COLORS["accent"] if primary else UI_COLORS["glass_raised"],
        hover_color=UI_COLORS["accent_hover"] if primary else UI_COLORS["glass_hover"],
        text_color=UI_COLORS["accent_text"] if primary else UI_COLORS["text"],
        border_color=UI_COLORS["border_soft"],
        border_width=0 if primary else 1,
        corner_radius=10 if grouped else 12,
        height=34,
        font=(UI_FONT, 12, "bold"),
    )


def style_app_dropdown(dropdown):
    dropdown.configure(
        fg_color=UI_COLORS["glass_raised"],
        button_color=UI_COLORS["glass"],
        button_hover_color=UI_COLORS["glass_hover"],
        text_color=UI_COLORS["text"],
        dropdown_fg_color=UI_COLORS["glass"],
        dropdown_hover_color=UI_COLORS["glass_hover"],
        dropdown_text_color=UI_COLORS["text"],
        font=(UI_FONT, 12),
        dropdown_font=(UI_FONT, 12),
    )


def style_glass_group_button(button, selected=False):
    button.configure(
        fg_color=UI_COLORS["accent"] if selected else "transparent",
        hover_color=UI_COLORS["accent_hover"] if selected else UI_COLORS["glass_hover"],
        text_color=UI_COLORS["group_selected_text"] if selected else UI_COLORS["group_text"],
        border_width=0,
        corner_radius=9,
        height=30,
        font=(UI_FONT, 12, "bold"),
    )


def apply_desktop_glass(root):
    try:
        root.attributes("-alpha", WINDOW_ALPHA)
    except ctk.TclError:
        pass

    if sys.platform != "win32":
        return

    try:
        root.attributes("-alpha", WINDOW_ALPHA)
        root.update_idletasks()
        window_handle = ctypes.c_void_p(root.winfo_id())

        # Windows 11 22H2+ uses the documented DWM system backdrop API.
        backdrop_type = ctypes.c_int(3)  # DWMSBT_TRANSIENTWINDOW: Desktop Acrylic
        set_backdrop = ctypes.windll.dwmapi.DwmSetWindowAttribute
        set_backdrop.argtypes = [
            ctypes.c_void_p,
            ctypes.c_uint,
            ctypes.c_void_p,
            ctypes.c_uint,
        ]
        set_backdrop.restype = ctypes.c_long
        result = set_backdrop(
            window_handle,
            38,  # DWMWA_SYSTEMBACKDROP_TYPE
            ctypes.byref(backdrop_type),
            ctypes.sizeof(backdrop_type),
        )
        if result == 0:
            return

        # Older Windows versions use the legacy accent policy for Acrylic.
        class AccentPolicy(ctypes.Structure):
            _fields_ = [
                ("AccentState", ctypes.c_int),
                ("AccentFlags", ctypes.c_int),
                ("GradientColor", ctypes.c_uint),
                ("AnimationId", ctypes.c_int),
            ]

        class WindowCompositionAttributeData(ctypes.Structure):
            _fields_ = [
                ("Attribute", ctypes.c_int),
                ("Data", ctypes.POINTER(AccentPolicy)),
                ("SizeOfData", ctypes.c_size_t),
            ]

        accent = AccentPolicy(4, 2, 0xD9101724, 0)
        data = WindowCompositionAttributeData(
            19,
            ctypes.pointer(accent),
            ctypes.sizeof(accent),
        )
        setter = ctypes.windll.user32.SetWindowCompositionAttribute
        setter.argtypes = [
            ctypes.c_void_p,
            ctypes.POINTER(WindowCompositionAttributeData),
        ]
        setter.restype = ctypes.c_int
        setter(window_handle, ctypes.byref(data))
    except Exception:
        try:
            root.attributes("-alpha", WINDOW_ALPHA)
        except ctk.TclError:
            pass


def create_ui_components(root, transcriber, speaker_queue, mic_queue, mic_recorder, live_audio_queue):
    ctk.set_appearance_mode("dark")
    ctk.set_default_color_theme("dark-blue")
    root.title("Lybra")
    root.geometry("1220x760")
    root.minsize(900, 600)
    root.configure(fg_color=UI_COLORS["window"])
    asset_dir = Path(__file__).resolve().parent / "assets"
    try:
        root.iconbitmap(str(asset_dir / "lybra.ico"))
    except (OSError, tk.TclError):
        pass
    apply_desktop_glass(root)
    root.grid_columnconfigure(0, weight=1)
    root.grid_rowconfigure(0, weight=1)

    main_frame = ctk.CTkFrame(root, fg_color="transparent", corner_radius=0)
    main_frame.grid(row=0, column=0, sticky="nsew", padx=0, pady=0)
    main_frame.grid_columnconfigure(0, weight=1)
    main_frame.grid_rowconfigure(0, weight=0)
    main_frame.grid_rowconfigure(1, weight=0)
    main_frame.grid_rowconfigure(2, weight=1)

    logo_source = Image.open(asset_dir / "lybra-logo.png").convert("RGBA")
    root._lybra_logo_image = ctk.CTkImage(
        light_image=logo_source,
        dark_image=logo_source,
        size=(30, 30),
    )
    brand_header = ctk.CTkFrame(main_frame, fg_color="transparent", corner_radius=0)
    brand_header.grid(row=0, column=0, sticky="ew", padx=14, pady=(8, 0))
    brand_header.grid_columnconfigure(1, weight=1)
    ctk.CTkLabel(
        brand_header,
        image=root._lybra_logo_image,
        text="",
    ).grid(row=0, column=0, sticky="w", padx=(0, 9))
    ctk.CTkLabel(
        brand_header,
        text="Lybra",
        font=(UI_FONT, 18, "bold"),
        text_color=UI_COLORS["text"],
    ).grid(row=0, column=1, sticky="w")

    toolbar = ctk.CTkFrame(main_frame, fg_color="transparent")
    toolbar.grid(row=1, column=0, sticky="ew", padx=10, pady=(8, 6))
    toolbar.grid_columnconfigure(0, weight=1)

    auto_suggestion_var = ctk.BooleanVar(value=False)
    auto_voice_reply_var = ctk.BooleanVar(value=False)
    suggestion_status = ctk.CTkLabel(
        toolbar,
        text="",
        anchor="w",
        font=(UI_FONT, 12),
        text_color=UI_COLORS["muted"],
        wraplength=300,
    )
    suggestion_status.grid(row=0, column=0, sticky="ew", padx=(0, 8))

    def report_voice_status(message):
        try:
            root.after(
                0,
                lambda status=message: suggestion_status.configure(text=status),
            )
        except (ctk.TclError, RuntimeError):
            pass

    voice_service = voice_output.VoiceReplyService(report_voice_status)
    speaker_preview_service = voice_output.SpeakerPreviewService(report_voice_status)

    auto_switch = ctk.CTkSwitch(
        toolbar,
        text="Auto Suggestion",
        variable=auto_suggestion_var,
        onvalue=True,
        offvalue=False,
        command=lambda: toggle_auto_suggestion(),
        progress_color=UI_COLORS["accent"],
        button_color=UI_COLORS["glass_raised"],
        button_hover_color=UI_COLORS["accent_hover"],
        text_color=UI_COLORS["text"],
        font=(UI_FONT, 12),
    )
    auto_switch.grid(row=0, column=1, sticky="w", padx=(0, 10))

    auto_voice_switch = ctk.CTkSwitch(
        toolbar,
        text="Auto Voice Reply · EN",
        variable=auto_voice_reply_var,
        onvalue=True,
        offvalue=False,
        command=lambda: toggle_auto_voice_reply(),
        progress_color=UI_COLORS["accent"],
        button_color=UI_COLORS["glass_raised"],
        button_hover_color=UI_COLORS["accent_hover"],
        text_color=UI_COLORS["text"],
        font=(UI_FONT, 12),
    )
    auto_voice_switch.grid(row=0, column=2, sticky="w", padx=(0, 10))

    mic_enabled_var = ctk.BooleanVar(value=mic_recorder.is_enabled())
    mic_switch = ctk.CTkSwitch(
        toolbar,
        text="Lybra Mic ON · Space" if mic_enabled_var.get() else "Lybra Mic OFF · Space",
        variable=mic_enabled_var,
        onvalue=True,
        offvalue=False,
        command=lambda: set_microphone_enabled(mic_enabled_var.get()),
        progress_color=UI_COLORS["accent"],
        button_color=UI_COLORS["glass_raised"],
        button_hover_color=UI_COLORS["accent_hover"],
        text_color=UI_COLORS["text"],
        font=(UI_FONT, 12),
    )
    mic_switch.grid(row=0, column=3, sticky="w", padx=(0, 10))

    transcript_tab = ctk.CTkFrame(main_frame, fg_color="transparent", corner_radius=0)
    settings_tab = ctk.CTkScrollableFrame(
        main_frame,
        fg_color="transparent",
        corner_radius=0,
        scrollbar_fg_color=UI_COLORS["shell"],
        scrollbar_button_color=UI_COLORS["border"],
        scrollbar_button_hover_color=UI_COLORS["muted"],
    )
    transcript_tab.grid(row=2, column=0, sticky="nsew", padx=6, pady=(0, 6))
    active_view = "Live"

    def select_view(view_name):
        nonlocal active_view
        if view_name == active_view:
            return

        if active_view == "Settings":
            settings_tab.grid_remove()
        else:
            transcript_tab.grid_remove()

        if view_name == "Settings":
            settings_tab.grid(row=2, column=0, sticky="nsew", padx=6, pady=(0, 6))
            generate_button.grid_remove()
        else:
            transcript_tab.grid(row=2, column=0, sticky="nsew", padx=6, pady=(0, 6))
            generate_button.grid()
        active_view = view_name
        style_glass_group_button(live_view_button, selected=view_name == "Live")
        style_glass_group_button(settings_view_button, selected=view_name == "Settings")

    view_group = ctk.CTkFrame(
        toolbar,
        width=150,
        height=38,
        fg_color=UI_COLORS["glass"],
        border_color=UI_COLORS["border"],
        border_width=1,
        corner_radius=12,
    )
    view_group.grid(row=0, column=4, sticky="e", padx=(0, 8))
    view_group.grid_columnconfigure(0, weight=1)
    view_group.grid_columnconfigure(1, weight=1)
    live_view_button = ctk.CTkButton(
        view_group,
        text="Live",
        width=70,
        command=lambda: select_view("Live"),
    )
    style_glass_group_button(live_view_button, selected=True)
    live_view_button.grid(row=0, column=0, sticky="ew", padx=(2, 1), pady=2)
    settings_view_button = ctk.CTkButton(
        view_group,
        text="Settings",
        width=70,
        command=lambda: select_view("Settings"),
    )
    style_glass_group_button(settings_view_button)
    settings_view_button.grid(row=0, column=1, sticky="ew", padx=(1, 2), pady=2)

    generate_button = ctk.CTkButton(
        toolbar,
        text="Generate reply",
        width=145,
        command=lambda: request_suggestion(),
    )
    style_glass_button(generate_button, primary=True)
    generate_button.grid(row=0, column=5, sticky="e")
    transcript_tab.grid_columnconfigure(0, weight=1)
    transcript_tab.grid_columnconfigure(1, weight=1)
    transcript_tab.grid_rowconfigure(0, weight=1)

    def submit_manual_partner_text(event=None):
        text = partner_input.get().strip()
        if not text:
            suggestion_status.configure(text="Type or paste a PARTNER message first.")
            return "break" if event else None
        if not transcriber.add_manual_partner_text(text):
            return "break" if event else None

        partner_input.delete(0, "end")
        refresh_live_transcript()
        if auto_suggestion_var.get():
            suggestion_status.configure(text="Manual PARTNER message added; waiting for a pause.")
        else:
            suggestion_status.configure(text="Manual PARTNER message added.")
        return "break" if event else None

    live_panel = ctk.CTkFrame(transcript_tab)
    style_glass_panel(live_panel)
    live_panel.grid(row=0, column=0, sticky="nsew", padx=(10, 5), pady=5)
    live_panel.grid_columnconfigure(0, weight=1)
    live_panel.grid_rowconfigure(2, weight=1)

    suggestion_panel = ctk.CTkFrame(transcript_tab)
    style_glass_panel(suggestion_panel)
    suggestion_panel.grid(row=0, column=1, sticky="nsew", padx=(5, 10), pady=5)
    suggestion_panel.grid_columnconfigure(0, weight=1)
    suggestion_panel.grid_rowconfigure(1, weight=1)

    live_header = ctk.CTkFrame(live_panel, fg_color="transparent")
    live_header.grid(row=0, column=0, sticky="ew", padx=14, pady=(12, 4))
    live_header.grid_columnconfigure(0, weight=1)
    ctk.CTkLabel(live_header, text="Live", font=(UI_FONT, 16, "bold")).grid(
        row=0, column=0, sticky="w"
    )
    mark_button = ctk.CTkButton(
        live_header,
        text="Mark my reply  ·  Ctrl+M",
        width=190,
    )
    style_glass_button(mark_button)
    mark_button.grid(row=0, column=1, sticky="e")

    legend = ctk.CTkFrame(live_panel, fg_color="transparent")
    legend.grid(row=1, column=0, sticky="ew", padx=14, pady=(0, 6))
    ctk.CTkLabel(
        legend,
        text="PARTNER",
        width=70,
        height=22,
        fg_color=role_badge_color("partner"),
        text_color=role_badge_text_color("partner"),
        corner_radius=9,
        border_width=0,
        font=(UI_FONT, 11, "bold"),
    ).grid(row=0, column=0, sticky="w", padx=(0, 12))
    ctk.CTkLabel(
        legend,
        text="YOU",
        width=44,
        height=22,
        fg_color=role_badge_color("you"),
        text_color=role_badge_text_color("you"),
        corner_radius=9,
        border_width=0,
        font=(UI_FONT, 11, "bold"),
    ).grid(row=0, column=1, sticky="w", padx=(0, 12))
    ctk.CTkLabel(
        legend,
        text="MY REPLY",
        width=76,
        height=22,
        fg_color=role_badge_color("reply"),
        text_color=role_badge_text_color("reply"),
        corner_radius=9,
        border_width=0,
        font=(UI_FONT, 11, "bold"),
    ).grid(row=0, column=2, sticky="w")

    live_textbox = ctk.CTkTextbox(
        live_panel, fg_color=UI_COLORS["field"], border_color=UI_COLORS["border_soft"],
        border_width=1, text_color=UI_COLORS["text"], corner_radius=13,
        font=(UI_FONT, 13), wrap="word",
    )
    live_textbox.grid(row=2, column=0, sticky="nsew", padx=14, pady=(2, 10))
    live_textbox._textbox.configure(state="disabled")

    partner_input_frame = ctk.CTkFrame(live_panel, height=48)
    style_glass_input_group(partner_input_frame)
    partner_input_frame.grid(row=3, column=0, sticky="ew", padx=14, pady=(0, 12))
    partner_input_frame.grid_columnconfigure(3, weight=1)
    ctk.CTkLabel(
        partner_input_frame, text=UI_ICONS["message"],
        text_color=UI_COLORS["partner"], font=(UI_ICON_FONT, 14),
    ).grid(row=0, column=0, sticky="w", padx=(10, 6))
    ctk.CTkLabel(
        partner_input_frame, text="PARTNER",
        font=(UI_FONT, 11, "bold"), fg_color=role_badge_color("partner"),
        text_color=role_badge_text_color("partner"), border_width=0,
        corner_radius=9, height=26,
    ).grid(row=0, column=1, sticky="w", padx=(0, 10))
    ctk.CTkFrame(
        partner_input_frame, fg_color=UI_COLORS["border_soft"], width=1, height=22,
        corner_radius=0,
    ).grid(row=0, column=2, sticky="ns")
    partner_input = ctk.CTkEntry(
        partner_input_frame, placeholder_text="Type or paste partner text, then press Enter",
        fg_color="transparent", border_color=UI_COLORS["field"], border_width=0,
        text_color=UI_COLORS["text"], placeholder_text_color=UI_COLORS["muted"],
        corner_radius=10, height=34,
    )
    partner_input.grid(row=0, column=3, sticky="ew", padx=(10, 8))
    partner_input.bind("<Return>", submit_manual_partner_text)

    partner_input._entry.bind(
        "<FocusIn>",
        lambda _event: style_glass_input_group(partner_input_frame, focused=True),
        add="+",
    )
    partner_input._entry.bind(
        "<FocusOut>",
        lambda _event: style_glass_input_group(partner_input_frame),
        add="+",
    )

    def paste_partner_clipboard(event):
        entry = partner_input._entry
        try:
            clipboard_text = root.clipboard_get()
        except ctk.TclError:
            return "break"
        if not clipboard_text:
            return "break"

        try:
            insert_at = entry.index("sel.first")
            entry.delete("sel.first", "sel.last")
        except ctk.TclError:
            insert_at = entry.index(f"@{event.x}")
        entry.icursor(insert_at)
        entry.insert(insert_at, clipboard_text)
        entry.focus_set()
        return "break"

    partner_input._entry.bind("<Button-3>", paste_partner_clipboard)
    partner_add_button = ctk.CTkButton(
        partner_input_frame, text="Add", width=72, height=38, command=submit_manual_partner_text,
    )
    style_glass_button(partner_add_button, primary=True, grouped=True)
    partner_add_button.grid(row=0, column=4, sticky="e", padx=(0, 5), pady=5)

    suggestion_header = ctk.CTkFrame(suggestion_panel, fg_color="transparent")
    suggestion_header.grid(row=0, column=0, sticky="ew", padx=14, pady=(12, 4))
    suggestion_header.grid_columnconfigure(0, weight=1)
    ctk.CTkLabel(
        suggestion_header,
        text="Suggestion",
        font=(UI_FONT, 16, "bold"),
        anchor="w",
    ).grid(row=0, column=0, sticky="ew")
    clear_button = ctk.CTkButton(
        suggestion_header,
        text="Clear Transcript",
        width=135,
        command=lambda: clear_context(transcriber, speaker_queue, mic_queue),
    )
    style_glass_button(clear_button)
    try:
        saved_suggestion_provider = suggestion_preferences.load_provider()
    except OSError:
        saved_suggestion_provider = suggestion_preferences.DEFAULT_PROVIDER
    suggestion_provider_var = ctk.StringVar(value=saved_suggestion_provider)
    suggestion_provider_menu = ctk.CTkOptionMenu(
        suggestion_header,
        variable=suggestion_provider_var,
        values=list(suggestion_preferences.PROVIDERS),
        command=lambda provider: select_suggestion_provider(provider),
        width=125,
    )
    style_app_dropdown(suggestion_provider_menu)
    suggestion_provider_menu.grid(row=0, column=1, sticky="e", padx=(8, 0))
    clear_button.grid(row=0, column=2, sticky="e", padx=(8, 0))
    response_box = ctk.CTkTextbox(
        suggestion_panel, fg_color=UI_COLORS["field"],
        border_color=UI_COLORS["border_soft"], border_width=1,
        text_color=UI_COLORS["text"], corner_radius=13,
        font=(UI_FONT, 13), wrap="word",
    )
    response_box.grid(row=1, column=0, sticky="nsew", padx=14, pady=(2, 10))

    def show_suggestion_message(message):
        for action_button in getattr(response_box._textbox, "_suggestion_action_buttons", []):
            try:
                action_button.destroy()
            except tk.TclError:
                pass
        response_box._textbox._suggestion_action_buttons = []
        response_box.configure(state="normal")
        response_box.delete("1.0", "end")
        response_box.insert("1.0", message, "fallback")
        response_box.configure(state="disabled")

    suggestion_clients = {
        "OpenAI": openai_suggestion_client.OpenAISuggestionClient(),
        "Claude": claude_suggestion_client.ClaudeSuggestionClient(),
        "NVIDIA": nemotron_client.NemotronClient(),
    }

    def select_suggestion_provider(provider):
        try:
            suggestion_preferences.save_provider(provider)
        except (OSError, ValueError) as exc:
            suggestion_status.configure(text=f"Could not save suggestion provider: {exc}")
        update_suggestion_provider_key_panel()
        if auto_suggestion_var.get():
            auto_state["last_sent"] = None
            schedule_auto_suggestion(
                auto_state["latest_context"],
                auto_state["has_partner_turn"],
                auto_state["latest_partner_eou"],
            )
        else:
            suggestion_status.configure(text=f"Reply suggestions will use {provider}.")

    settings_tab.grid_columnconfigure(0, weight=1)
    key_frame = ctk.CTkFrame(settings_tab)
    style_glass_panel(key_frame)
    key_frame.grid(row=0, column=0, sticky="ew", padx=10, pady=(10, 8))
    key_frame.grid_columnconfigure(0, weight=1, uniform="api_key_service")
    key_frame.grid_columnconfigure(1, weight=1, uniform="api_key_service")

    opacity_frame = ctk.CTkFrame(settings_tab)
    style_glass_panel(opacity_frame)
    opacity_frame.grid(row=1, column=0, sticky="ew", padx=10, pady=(0, 8))
    opacity_frame.grid_columnconfigure(0, weight=1)
    ctk.CTkLabel(
        opacity_frame,
        text="Window opacity",
        anchor="w",
        font=(UI_FONT, 13, "bold"),
    ).grid(row=0, column=0, sticky="w", padx=12, pady=(8, 0))
    opacity_value_label = ctk.CTkLabel(
        opacity_frame,
        text=f"{round(WINDOW_ALPHA * 100)}%",
        anchor="e",
        font=(UI_FONT, 12),
        text_color=UI_COLORS["muted"],
    )
    opacity_value_label.grid(row=0, column=1, sticky="e", padx=12, pady=(8, 0))

    def set_window_opacity(value):
        percent = round(float(value))
        try:
            root.attributes("-alpha", percent / 100)
        except ctk.TclError:
            return
        opacity_value_label.configure(text=f"{percent}%")

    opacity_slider = ctk.CTkSlider(
        opacity_frame,
        from_=35,
        to=100,
        number_of_steps=13,
        command=set_window_opacity,
        progress_color=UI_COLORS["accent"],
        button_color=UI_COLORS["accent"],
        button_hover_color=UI_COLORS["accent_hover"],
    )
    opacity_slider.set(round(WINDOW_ALPHA * 100))
    opacity_slider.grid(row=1, column=0, columnspan=2, sticky="ew", padx=12, pady=(0, 8))

    whisper_key_panel = ctk.CTkFrame(key_frame, fg_color="transparent")
    whisper_key_panel.grid(row=0, column=0, sticky="nsew", padx=(10, 5), pady=8)
    whisper_key_panel.grid_columnconfigure(0, weight=1)
    ctk.CTkLabel(
        whisper_key_panel,
        text="Whisper Large v3 · Speech recognition",
        anchor="w",
        font=(UI_FONT, 13, "bold"),
    ).grid(row=0, column=0, columnspan=3, sticky="ew", padx=4, pady=(2, 4))
    whisper_key_entry = ctk.CTkEntry(
        whisper_key_panel, placeholder_text="Whisper API key", show="*",
        fg_color=UI_COLORS["field"], border_color=UI_COLORS["border_soft"],
        text_color=UI_COLORS["text"], placeholder_text_color=UI_COLORS["muted"],
        corner_radius=12,
    )
    whisper_key_entry.grid(row=1, column=0, sticky="ew", padx=(2, 4), pady=4)
    whisper_key_status = ctk.CTkLabel(
        whisper_key_panel, text="", anchor="w", font=(UI_FONT, 11), text_color=UI_COLORS["muted"]
    )
    whisper_key_status.grid(row=2, column=0, columnspan=3, sticky="ew", padx=4, pady=(2, 0))

    openai_key_panel = ctk.CTkFrame(key_frame, fg_color="transparent")
    openai_key_panel.grid(row=0, column=1, sticky="nsew", padx=(5, 10), pady=8)
    openai_key_panel.grid_columnconfigure(0, weight=1)
    ctk.CTkLabel(
        openai_key_panel,
        text="OpenAI · GPT-Live and speech output",
        anchor="w",
        font=(UI_FONT, 13, "bold"),
    ).grid(row=0, column=0, columnspan=3, sticky="ew", padx=4, pady=(2, 4))
    openai_key_entry = ctk.CTkEntry(
        openai_key_panel, placeholder_text="OpenAI API key", show="*",
        fg_color=UI_COLORS["field"], border_color=UI_COLORS["border_soft"],
        text_color=UI_COLORS["text"], placeholder_text_color=UI_COLORS["muted"],
        corner_radius=12,
    )
    openai_key_entry.grid(row=1, column=0, sticky="ew", padx=(2, 4), pady=4)
    openai_key_status = ctk.CTkLabel(
        openai_key_panel, text="", anchor="w", font=(UI_FONT, 11), text_color=UI_COLORS["muted"]
    )
    openai_key_status.grid(row=2, column=0, columnspan=3, sticky="ew", padx=4, pady=(2, 0))

    tts_panel = ctk.CTkFrame(key_frame, fg_color="transparent")
    tts_panel.grid(row=1, column=0, columnspan=2, sticky="ew", padx=10, pady=(0, 8))
    tts_panel.grid_columnconfigure(0, weight=1)
    ctk.CTkLabel(
        tts_panel,
        text="OpenAI gpt-4o-mini-tts · Voice replies and previews",
        anchor="w",
        font=(UI_FONT, 13, "bold"),
    ).grid(row=0, column=0, columnspan=4, sticky="ew", padx=4, pady=(2, 4))

    try:
        openai_saved_key = secret_store.load_openai_api_key()
    except Exception:
        openai_saved_key = ""
        openai_key_status.configure(text="OpenAI key could not be read. Paste it again.")
    if openai_saved_key:
        openai_key_entry.insert(0, openai_saved_key)
        openai_key_status.configure(text="OpenAI key loaded from encrypted storage or OPENAI_API_KEY.")
    else:
        openai_key_status.configure(
            text="This key powers GPT-Live and TTS; select OpenAI in the Suggestion dropdown to use it for replies."
        )

    try:
        selected_openai_tts_voice = voice_preferences.load_openai_tts_voice()
        selected_openai_tts_style = voice_preferences.load_openai_tts_style()
    except OSError:
        selected_openai_tts_voice = openai_tts_client.DEFAULT_VOICE
        selected_openai_tts_style = "Neutral"
    openai_tts_voice_var = ctk.StringVar(value=selected_openai_tts_voice)
    openai_tts_style_var = ctk.StringVar(value=selected_openai_tts_style)
    openai_tts_styles = {
        "Neutral": openai_tts_client.DEFAULT_INSTRUCTIONS,
        "Warm": "Speak warmly and naturally in English at a conversational pace.",
        "Confident": "Speak clearly and confidently in English, with steady pacing.",
        "Calm": "Speak calmly and clearly in English, with relaxed pacing.",
        "Upbeat": "Speak with a friendly, upbeat tone in English.",
    }

    def selected_openai_tts_instructions():
        return openai_tts_styles.get(openai_tts_style_var.get(), openai_tts_styles["Neutral"])

    def configure_openai_tts(api_key):
        voice = openai_tts_voice_var.get()
        instructions = selected_openai_tts_instructions()
        voice_service.set_tts_config(api_key, voice, instructions)
        speaker_preview_service.set_tts_config(api_key, voice, instructions)

    def select_openai_tts_voice(value):
        try:
            voice_preferences.save_openai_tts_voice(value)
        except (OSError, ValueError) as exc:
            openai_tts_status.configure(text=f"Could not save voice selection: {exc}")
        configure_openai_tts(openai_key_entry.get().strip() or openai_saved_key)

    def select_openai_tts_style(value):
        try:
            voice_preferences.save_openai_tts_style(value)
        except (OSError, ValueError) as exc:
            openai_tts_status.configure(text=f"Could not save speaking style: {exc}")
        configure_openai_tts(openai_key_entry.get().strip() or openai_saved_key)

    ctk.CTkLabel(tts_panel, text="Voice", anchor="w").grid(
        row=1, column=0, sticky="w", padx=4, pady=(3, 2)
    )
    ctk.CTkLabel(tts_panel, text="Speaking style", anchor="w").grid(
        row=1, column=1, sticky="w", padx=4, pady=(3, 2)
    )
    openai_tts_voice_menu = ctk.CTkOptionMenu(
        tts_panel,
        variable=openai_tts_voice_var,
        values=list(openai_tts_client.VOICES),
        command=select_openai_tts_voice,
        width=180,
    )
    style_app_dropdown(openai_tts_voice_menu)
    openai_tts_voice_menu.grid(row=2, column=0, sticky="w", padx=4, pady=(0, 4))
    openai_tts_style_menu = ctk.CTkOptionMenu(
        tts_panel,
        variable=openai_tts_style_var,
        values=list(openai_tts_styles),
        command=select_openai_tts_style,
        width=160,
    )
    style_app_dropdown(openai_tts_style_menu)
    openai_tts_style_menu.grid(row=2, column=1, sticky="w", padx=4, pady=(0, 4))
    openai_preview_button = ctk.CTkButton(
        tts_panel,
        text="Preview voice",
        width=125,
        command=lambda: speaker_preview_service.speak(
            "Hello, this is an AI-generated preview of the selected OpenAI voice.", 0
        ),
    )
    style_glass_button(openai_preview_button)
    openai_preview_button.grid(row=2, column=2, sticky="w", padx=4, pady=(0, 4))
    openai_tts_status = ctk.CTkLabel(
        tts_panel,
        text="Speech is generated by OpenAI gpt-4o-mini-tts.",
        anchor="w",
        font=(UI_FONT, 10),
        text_color=UI_COLORS["muted"],
    )
    openai_tts_status.grid(row=3, column=0, columnspan=4, sticky="ew", padx=4, pady=(1, 4))
    configure_openai_tts(openai_saved_key)
    try:
        whisper_saved_key = secret_store.load_whisper_api_key()
    except Exception:
        whisper_saved_key = ""
        whisper_key_status.configure(text="Whisper key could not be read. Paste it again.")
    if whisper_saved_key:
        whisper_key_entry.insert(0, whisper_saved_key)
        whisper_key_status.configure(text="Whisper key loaded from encrypted storage.")
    elif getattr(transcriber.audio_model, "requires_api_key", False):
        whisper_key_status.configure(text="Enter and save a key to use Whisper Large v3.")

    suggestion_provider_keys = {"Claude": "", "NVIDIA": ""}
    suggestion_provider_key_load_error = ""
    try:
        suggestion_provider_keys["Claude"] = secret_store.load_claude_api_key()
        suggestion_provider_keys["NVIDIA"] = secret_store.load_nemotron_api_key()
    except Exception as exc:
        suggestion_provider_key_load_error = str(exc)

    suggestion_provider_key_panel = ctk.CTkFrame(key_frame, fg_color="transparent")
    suggestion_provider_key_panel.grid(
        row=2, column=0, columnspan=2, sticky="ew", padx=10, pady=(0, 8)
    )
    suggestion_provider_key_panel.grid_columnconfigure(1, weight=1)
    ctk.CTkLabel(
        suggestion_provider_key_panel,
        text="Backup reply-suggestion providers",
        anchor="w",
        font=(UI_FONT, 13, "bold"),
    ).grid(row=0, column=0, columnspan=4, sticky="ew", padx=4, pady=(2, 2))
    suggestion_provider_key_hint = ctk.CTkLabel(
        suggestion_provider_key_panel,
        text="Select OpenAI, Claude, or NVIDIA from the Suggestion dropdown in Live.",
        anchor="w",
        font=(UI_FONT, 10),
        text_color=UI_COLORS["muted"],
    )
    suggestion_provider_key_hint.grid(
        row=1, column=0, columnspan=4, sticky="ew", padx=4, pady=(0, 3)
    )
    suggestion_provider_key_label = ctk.CTkLabel(
        suggestion_provider_key_panel,
        text="Provider API key",
        anchor="w",
        font=(UI_FONT, 11),
    )
    suggestion_provider_key_label.grid(row=2, column=0, sticky="w", padx=4, pady=4)
    suggestion_provider_key_entry = ctk.CTkEntry(
        suggestion_provider_key_panel,
        placeholder_text="Provider API key",
        show="*",
        fg_color=UI_COLORS["field"],
        border_color=UI_COLORS["border_soft"],
        text_color=UI_COLORS["text"],
        placeholder_text_color=UI_COLORS["muted"],
        corner_radius=12,
    )
    suggestion_provider_key_entry.grid(row=2, column=1, sticky="ew", padx=4, pady=4)
    suggestion_provider_key_status = ctk.CTkLabel(
        suggestion_provider_key_panel,
        text=suggestion_provider_key_load_error,
        anchor="w",
        font=(UI_FONT, 10),
        text_color=UI_COLORS["muted"],
    )
    suggestion_provider_key_status.grid(
        row=3, column=0, columnspan=4, sticky="ew", padx=4, pady=(0, 2)
    )

    def update_suggestion_provider_key_panel():
        provider = suggestion_provider_var.get()
        if provider == "OpenAI":
            suggestion_provider_key_label.grid_remove()
            suggestion_provider_key_entry.grid_remove()
            save_suggestion_provider_key_button.grid_remove()
            forget_suggestion_provider_key_button.grid_remove()
            suggestion_provider_key_hint.configure(
                text="OpenAI suggestions use the key in the OpenAI panel above; Claude and NVIDIA use separate encrypted keys."
            )
            suggestion_provider_key_status.configure(text="")
            return

        suggestion_provider_key_label.configure(text=f"{provider} API key")
        suggestion_provider_key_label.grid()
        suggestion_provider_key_entry.configure(placeholder_text=f"{provider} API key")
        suggestion_provider_key_entry.delete(0, "end")
        key = suggestion_provider_keys.get(provider, "")
        if key:
            suggestion_provider_key_entry.insert(0, key)
        suggestion_provider_key_entry.grid()
        save_suggestion_provider_key_button.grid()
        forget_suggestion_provider_key_button.grid()
        suggestion_provider_key_hint.configure(
            text=f"{provider} key is stored encrypted for this Windows account."
        )
        suggestion_provider_key_status.configure(
            text=(
                "Key loaded from environment or encrypted storage."
                if key
                else suggestion_provider_key_load_error
            )
        )

    def save_suggestion_provider_key():
        provider = suggestion_provider_var.get()
        if provider == "OpenAI":
            suggestion_provider_key_status.configure(
                text="Save the OpenAI key in the OpenAI panel above."
            )
            return
        key = suggestion_provider_key_entry.get().strip()
        if not key:
            suggestion_provider_key_status.configure(
                text=f"Paste a {provider} API key before saving."
            )
            return
        try:
            if provider == "Claude":
                secret_store.save_claude_api_key(key)
            else:
                secret_store.save_nemotron_api_key(key)
            suggestion_provider_keys[provider] = key
            suggestion_provider_key_status.configure(
                text=f"{provider} key saved encrypted for this Windows account."
            )
        except Exception as exc:
            suggestion_provider_key_status.configure(
                text=f"Could not save the {provider} key: {exc}"
            )

    def forget_suggestion_provider_key():
        provider = suggestion_provider_var.get()
        if provider == "OpenAI":
            suggestion_provider_key_status.configure(
                text="Use Forget in the OpenAI panel above."
            )
            return
        try:
            if provider == "Claude":
                secret_store.delete_claude_api_key()
                remaining_key = secret_store.load_claude_api_key()
            else:
                secret_store.delete_nemotron_api_key()
                remaining_key = secret_store.load_nemotron_api_key()
            suggestion_provider_keys[provider] = remaining_key
            suggestion_provider_key_entry.delete(0, "end")
            if remaining_key:
                suggestion_provider_key_entry.insert(0, remaining_key)
            suggestion_provider_key_status.configure(
                text=(
                    "Saved key removed; an environment or legacy NVIDIA key remains active."
                    if provider == "NVIDIA" and remaining_key
                    else "Saved key removed; an environment key remains active."
                    if remaining_key
                    else f"Saved {provider} key removed."
                )
            )
        except Exception as exc:
            suggestion_provider_key_status.configure(
                text=f"Could not remove the {provider} key: {exc}"
            )

    save_suggestion_provider_key_button = ctk.CTkButton(
        suggestion_provider_key_panel,
        text="Save",
        width=70,
        command=save_suggestion_provider_key,
    )
    style_glass_button(save_suggestion_provider_key_button, primary=True)
    save_suggestion_provider_key_button.grid(row=2, column=2, padx=3, pady=4)
    forget_suggestion_provider_key_button = ctk.CTkButton(
        suggestion_provider_key_panel,
        text="Forget",
        width=70,
        command=forget_suggestion_provider_key,
    )
    style_glass_button(forget_suggestion_provider_key_button)
    forget_suggestion_provider_key_button.grid(row=2, column=3, padx=(3, 0), pady=4)
    update_suggestion_provider_key_panel()

    ctk.CTkLabel(settings_tab, text="System Prompt", anchor="w").grid(
        row=2, column=0, sticky="ew", padx=10, pady=(4, 2)
    )
    prompt_editor = ctk.CTkTextbox(
        settings_tab, wrap="word", font=(UI_FONT, 13),
        height=420,
        fg_color=UI_COLORS["field"], border_color=UI_COLORS["border_soft"],
        border_width=1, text_color=UI_COLORS["text"], corner_radius=13,
    )
    prompt_editor.grid(row=3, column=0, sticky="nsew", padx=10, pady=4)
    prompt_status = ctk.CTkLabel(
        settings_tab, text="", anchor="w", font=(UI_FONT, 11), text_color=UI_COLORS["muted"]
    )
    prompt_status.grid(row=5, column=0, sticky="ew", padx=10, pady=(2, 8))

    sample_path = Path(__file__).resolve().parent / "Profile.sample.txt"
    try:
        saved_prompt = prompt_store.load_system_prompt()
        if saved_prompt is not None:
            initial_prompt = saved_prompt
            prompt_status.configure(text="Saved system prompt loaded.")
        elif sample_path.is_file():
            initial_prompt = sample_path.read_text(encoding="utf-8")
            prompt_status.configure(text="Profile sample loaded. Save it to keep it.")
        else:
            initial_prompt = DEFAULT_SYSTEM_PROMPT
            prompt_status.configure(text="Default system prompt loaded.")
    except (OSError, UnicodeError) as exc:
        initial_prompt = DEFAULT_SYSTEM_PROMPT
        prompt_status.configure(text=f"Could not load saved prompt: {exc}")
    write_in_textbox(prompt_editor, initial_prompt)

    def save_whisper_key():
        key = whisper_key_entry.get().strip()
        if not key:
            whisper_key_status.configure(text="Paste a Whisper API key before saving.")
            return
        try:
            secret_store.save_whisper_api_key(key)
            whisper_key_status.configure(
                text="Whisper key saved encrypted for this Windows account."
            )
        except Exception as exc:
            whisper_key_status.configure(text=f"Could not save Whisper key: {exc}")

    def save_openai_key():
        nonlocal openai_saved_key
        key = openai_key_entry.get().strip()
        if not key:
            openai_key_status.configure(text="Paste an OpenAI API key before saving.")
            return
        try:
            secret_store.save_openai_api_key(key)
            openai_saved_key = key
            configure_openai_tts(key)
            openai_key_status.configure(
                text="OpenAI key saved encrypted. Connecting GPT-Live 1.1..."
            )
            start_openai_live(key)
            if auto_suggestion_var.get():
                schedule_auto_suggestion(
                    auto_state["latest_context"],
                    auto_state["has_partner_turn"],
                    auto_state["latest_partner_eou"],
                )
        except Exception as exc:
            openai_key_status.configure(text=f"Could not save OpenAI key: {exc}")

    def forget_whisper_key():
        try:
            secret_store.delete_whisper_api_key()
            close_transcriber = getattr(transcriber.audio_model, "close", None)
            if close_transcriber:
                close_transcriber()
            whisper_key_entry.delete(0, "end")
            whisper_key_status.configure(text="Saved Whisper key removed.")
        except Exception as exc:
            whisper_key_status.configure(text=f"Could not remove Whisper key: {exc}")

    def forget_openai_key():
        nonlocal openai_saved_key
        try:
            secret_store.delete_openai_api_key()
            openai_saved_key = secret_store.load_openai_api_key()
            openai_key_entry.delete(0, "end")
            if openai_saved_key:
                openai_key_entry.insert(0, openai_saved_key)
                configure_openai_tts(openai_saved_key)
                start_openai_live(openai_saved_key)
                openai_key_status.configure(
                    text="Encrypted key removed; OPENAI_API_KEY is still active."
                )
            else:
                configure_openai_tts("")
                stop_openai_live()
                openai_key_status.configure(text="Saved OpenAI key removed; GPT-Live stopped.")
        except Exception as exc:
            openai_key_status.configure(text=f"Could not remove OpenAI key: {exc}")

    save_whisper_key_button = ctk.CTkButton(
        whisper_key_panel, text="Save", width=70, command=save_whisper_key
    )
    style_glass_button(save_whisper_key_button, primary=True)
    save_whisper_key_button.grid(row=1, column=1, padx=3, pady=4)
    forget_whisper_key_button = ctk.CTkButton(
        whisper_key_panel, text="Forget", width=70, command=forget_whisper_key
    )
    style_glass_button(forget_whisper_key_button)
    forget_whisper_key_button.grid(row=1, column=2, padx=(3, 0), pady=4)

    save_openai_key_button = ctk.CTkButton(
        openai_key_panel, text="Save", width=70, command=save_openai_key
    )
    style_glass_button(save_openai_key_button, primary=True)
    save_openai_key_button.grid(row=1, column=1, padx=3, pady=4)
    forget_openai_key_button = ctk.CTkButton(
        openai_key_panel, text="Forget", width=70, command=forget_openai_key
    )
    style_glass_button(forget_openai_key_button)
    forget_openai_key_button.grid(row=1, column=2, padx=(3, 0), pady=4)

    prompt_actions = ctk.CTkFrame(settings_tab, fg_color="transparent")
    prompt_actions.grid(row=4, column=0, sticky="ew", padx=10, pady=(4, 0))
    prompt_actions.grid_columnconfigure(0, weight=1)

    def load_profile_sample():
        path = sample_path
        if not path.is_file():
            selected = filedialog.askopenfilename(
                parent=root,
                title="Choose a profile prompt sample",
                initialdir=str(Path.home()),
                filetypes=[("Text files", "*.txt"), ("All files", "*.*")],
            )
            if not selected:
                return
            path = Path(selected)
        try:
            write_in_textbox(prompt_editor, path.read_text(encoding="utf-8"))
            prompt_status.configure(text=f"Loaded sample from {path}. Save it to keep it.")
        except (OSError, UnicodeError) as exc:
            prompt_status.configure(text=f"Could not load sample: {exc}")

    def save_prompt():
        prompt = prompt_editor.get("1.0", "end-1c")
        try:
            prompt_store.save_system_prompt(prompt)
            prompt_status.configure(text="System prompt saved locally.")
        except OSError as exc:
            prompt_status.configure(text=f"Could not save system prompt: {exc}")

    load_profile_button = ctk.CTkButton(
        prompt_actions, text="Load profile sample", width=190, command=load_profile_sample
    )
    style_glass_button(load_profile_button)
    load_profile_button.grid(row=0, column=0, sticky="w", padx=(0, 8))
    save_prompt_button = ctk.CTkButton(
        prompt_actions, text="Save system prompt", width=170, command=save_prompt
    )
    style_glass_button(save_prompt_button, primary=True)
    save_prompt_button.grid(row=0, column=1, sticky="e")

    auto_state = {
        "after_id": None,
        "in_flight": False,
        "last_sent": None,
        "latest_context": "",
        "has_partner_turn": False,
        "latest_partner_eou": False,
        "partner_revision": 0,
    }
    render_state = {"signature": None, "partner_signature": None}

    def cancel_auto_timer():
        after_id = auto_state["after_id"]
        if after_id is not None:
            try:
                root.after_cancel(after_id)
            except Exception:
                pass
            auto_state["after_id"] = None

    def partner_audio_active():
        checker = getattr(transcriber.audio_model, "is_speech_active", None)
        return bool(checker and checker("Speaker"))

    def on_context_change(context, has_partner_turn, partner_eou=False, partner_changed=False):
        if not partner_changed:
            return
        auto_state["latest_context"] = context
        auto_state["has_partner_turn"] = has_partner_turn
        auto_state["latest_partner_eou"] = partner_eou
        auto_state["partner_revision"] += 1
        if auto_voice_reply_var.get():
            voice_service.interrupt()
        if auto_suggestion_var.get():
            schedule_auto_suggestion(context, has_partner_turn, partner_eou)
        else:
            cancel_auto_timer()

    live_session_state = {
        "client": None,
        "desired": False,
        "active": False,
        "phrase": "",
        "last_delta_at": 0.0,
        "phrase_timer": None,
    }

    def apply_live_status(status, detail=""):
        if status == "connected":
            live_session_state["active"] = True
            transcriber.set_source_enabled("Speaker", False, speaker_queue)
            openai_key_status.configure(text="GPT-Live 1.1 connected · Chrome audio is streaming.")
        elif status == "error":
            live_session_state["active"] = False
            if live_session_state["desired"]:
                transcriber.set_source_enabled("Speaker", True, speaker_queue)
                openai_key_status.configure(text=f"GPT-Live failed; using local transcription: {detail}")
        elif status == "closed":
            if live_session_state["active"]:
                live_session_state["active"] = False
                transcriber.set_source_enabled("Speaker", True, speaker_queue)
            if live_session_state["desired"]:
                openai_key_status.configure(text="GPT-Live connection closed; local transcription resumed.")

    def queue_live_status(status, detail=""):
        try:
            root.after(0, lambda: apply_live_status(status, detail))
        except (ctk.TclError, RuntimeError):
            pass

    def finalize_live_partner_phrase():
        live_session_state["phrase_timer"] = None
        text = live_session_state["phrase"].strip()
        if not text:
            return
        source_info = transcriber.audio_sources["Speaker"]
        source_info["new_phrase"] = False
        transcriber.update_transcript(
            "Speaker", text, time.monotonic(), is_final=True, is_eou=True
        )
        source_info["new_phrase"] = True
        live_session_state["phrase"] = ""
        live_session_state["last_delta_at"] = 0.0
        transcriber.transcript_changed_event.set()

    def apply_live_transcript_fragment(text, _start_ms=None, _end_ms=None):
        if not text or not text.strip():
            return
        now = time.monotonic()
        gap = now - live_session_state["last_delta_at"]
        if live_session_state["phrase"] and gap > 1.25:
            finalize_live_partner_phrase()
            live_session_state["phrase"] = text
            transcriber.audio_sources["Speaker"]["new_phrase"] = True
        elif live_session_state["phrase"]:
            live_session_state["phrase"] += text
            transcriber.audio_sources["Speaker"]["new_phrase"] = False
        else:
            live_session_state["phrase"] = text
            transcriber.audio_sources["Speaker"]["new_phrase"] = True
        live_session_state["last_delta_at"] = now
        transcriber.update_transcript(
            "Speaker",
            live_session_state["phrase"].strip(),
            now,
            is_final=False,
            is_eou=False,
        )
        transcriber.transcript_changed_event.set()
        timer_id = live_session_state["phrase_timer"]
        if timer_id is not None:
            try:
                root.after_cancel(timer_id)
            except Exception:
                pass
        live_session_state["phrase_timer"] = root.after(1150, finalize_live_partner_phrase)

    def queue_live_transcript(text, start_ms=None, end_ms=None):
        try:
            root.after(
                0,
                lambda: apply_live_transcript_fragment(text, start_ms, end_ms),
            )
        except (ctk.TclError, RuntimeError):
            pass

    def stop_openai_live():
        client = live_session_state["client"]
        live_session_state["client"] = None
        live_session_state["desired"] = False
        phrase_timer = live_session_state["phrase_timer"]
        if phrase_timer is not None:
            try:
                root.after_cancel(phrase_timer)
            except Exception:
                pass
            live_session_state["phrase_timer"] = None
        if live_session_state["phrase"]:
            finalize_live_partner_phrase()
        if client is not None:
            client.stop()
        if live_session_state["active"]:
            live_session_state["active"] = False
            transcriber.set_source_enabled("Speaker", True, speaker_queue)

    def start_openai_live(api_key):
        stop_openai_live()
        api_key = (api_key or "").strip()
        if not api_key:
            return
        while True:
            try:
                live_audio_queue.get_nowait()
            except queue.Empty:
                break
        live_session_state["desired"] = True
        live_instructions = (
            "You are a silent transcription listener for a meeting. The incoming Chrome audio is only "
            "the PARTNER. Transcribe speech accurately. Do not answer, greet, or speak to anyone."
        )
        client = openai_live_client.OpenAILiveClient(
            api_key,
            live_audio_queue,
            queue_live_transcript,
            queue_live_status,
            instructions=live_instructions,
        )
        live_session_state["client"] = client
        try:
            client.start()
        except Exception as exc:
            live_session_state["desired"] = False
            openai_key_status.configure(text=f"Could not start GPT-Live: {exc}")

    def send_suggestion_voice_reply(reply):
        if not reply.strip():
            suggestion_status.configure(text="This suggestion has no reply text to send.")
            return
        if not voice_service.tts_configured():
            suggestion_status.configure(
                text="Save an OpenAI API key in Settings before sending a voice reply."
            )
            return
        if not voice_service.output_available():
            suggestion_status.configure(
                text="VB-CABLE playback device not found. Install it and reboot Windows."
            )
            return
        if not voice_service.speak_manual(reply):
            return
        if transcriber.add_manual_my_reply(reply):
            refresh_live_transcript()
            suggestion_status.configure(
                text="Voice reply queued and added as MY REPLY. Select CABLE Output in Meet to send it."
            )

    def refresh_live_transcript():
        entries = transcriber.get_transcript_entries()
        render_live_transcript(live_textbox, entries)
        render_state["signature"] = transcript_signature(entries)

    def mark_latest_reply():
        if not transcriber.mark_latest_user_reply():
            suggestion_status.configure(text="No new YOU phrase to mark yet.")
            return
        refresh_live_transcript()
        suggestion_status.configure(text="Marked your latest phrase as MY REPLY.")

    def mark_shortcut(event=None):
        mark_latest_reply()
        return "break"

    def schedule_auto_suggestion(context, has_partner_turn, partner_eou=False):
        auto_state["latest_context"] = context
        auto_state["has_partner_turn"] = has_partner_turn
        auto_state["latest_partner_eou"] = partner_eou
        cancel_auto_timer()
        if not auto_suggestion_var.get() or not context:
            return
        if not has_partner_turn:
            suggestion_status.configure(text="Waiting for PARTNER to speak...")
            return
        uses_local_eou = (
            getattr(transcriber.audio_model, "uses_eou", False)
            and not live_session_state["active"]
        )
        if uses_local_eou and not partner_eou:
            suggestion_status.configure(text="Listening for PARTNER to finish...")
            return
        if context == auto_state["last_sent"]:
            return
        delay = (
            getattr(transcriber.audio_model, "suggestion_settle_ms", 0)
            if uses_local_eou
            else AUTO_SUGGESTION_DELAY_MS
        )
        suggestion_status.configure(
            text="Auto Suggestion preparing from the complete PARTNER turn..."
            if uses_local_eou
            else "Auto Suggestion waiting for a pause..."
        )
        auto_state["after_id"] = root.after(
            delay,
            lambda snapshot=context: run_auto_suggestion(snapshot),
        )

    def finish_suggestion(
        text="",
        error="",
        sent_context="",
        sent_partner_revision=0,
        provider_name="OpenAI",
        model_name="",
    ):
        auto_state["in_flight"] = False
        generate_button.configure(state="normal", text="Generate reply")
        if error:
            message = f"{provider_name} request failed:\n{error}"
            suggestion_status.configure(text=message.splitlines()[0])
            show_suggestion_message(message)
        else:
            render_suggestion(
                response_box,
                text,
                on_play=speaker_preview_service.speak,
                on_send_voice=send_suggestion_voice_reply,
            )
            ready_message = (
                f"Auto suggestion ready · {provider_name} ({model_name})."
                if auto_suggestion_var.get()
                else f"Suggestion ready · {provider_name} ({model_name})."
            )
            suggestion_status.configure(text=ready_message)
            if auto_voice_reply_var.get():
                if auto_state["partner_revision"] != sent_partner_revision:
                    suggestion_status.configure(
                        text="Voice reply skipped because the PARTNER turn changed."
                    )
                else:
                    parsed = parse_suggestion(text)
                    suggestions = parsed["suggestions"] if parsed else []
                    reply = suggestions[0]["reply"].strip() if suggestions else ""
                    if reply:
                        voice_service.speak(reply, sent_partner_revision)
                    else:
                        suggestion_status.configure(
                            text="No direct English reply was available to speak."
                        )
        latest = auto_state["latest_context"]
        if (
            auto_suggestion_var.get()
            and latest
            and auto_state["has_partner_turn"]
            and auto_state["partner_revision"] > sent_partner_revision
        ):
            schedule_auto_suggestion(
                latest,
                auto_state["has_partner_turn"],
                auto_state["latest_partner_eou"],
            )

    def request_suggestion(automatic=False, context_snapshot=None):
        if auto_state["in_flight"]:
            suggestion_status.configure(text="A suggestion request is already in progress.")
            return
        entries = transcriber.get_transcript_entries()
        context = (
            context_snapshot
            if context_snapshot is not None
            else format_suggestion_context(entries)
        )
        if not context:
            message = "No PARTNER transcript yet. Speak or add a PARTNER message first."
            suggestion_status.configure(text=message)
            show_suggestion_message(message)
            return
        uses_local_eou = (
            getattr(transcriber.audio_model, "uses_eou", False)
            and not live_session_state["active"]
        )
        if (
            automatic
            and uses_local_eou
            and partner_audio_active()
        ):
            suggestion_status.configure(text="PARTNER is still speaking; waiting for the complete turn.")
            return
        if automatic and uses_local_eou:
            if not latest_partner_entry_is_eou(entries):
                suggestion_status.configure(text="Waiting for PARTNER's completed turn...")
                return

        provider = suggestion_provider_var.get()
        if provider == "OpenAI":
            api_key = openai_key_entry.get().strip() or openai_saved_key
            if not api_key:
                try:
                    api_key = secret_store.load_openai_api_key().strip()
                except Exception as exc:
                    message = f"Could not load the OpenAI API key: {exc}"
                    suggestion_status.configure(text=message)
                    show_suggestion_message(message)
                    return
        else:
            api_key = (
                suggestion_provider_key_entry.get().strip()
                or suggestion_provider_keys.get(provider, "")
            )
        if not api_key:
            message = f"{provider} API key is missing. Add it in Settings."
            suggestion_status.configure(text=message)
            show_suggestion_message(message)
            return
        if not automatic:
            cancel_auto_timer()

        system_prompt = prompt_editor.get("1.0", "end-1c").strip() or DEFAULT_SYSTEM_PROMPT
        system_prompt = (
            system_prompt
            + "\n\n"
            + REPLY_MARKER_GUIDANCE
            + "\n\n"
            + SUGGESTION_FORMAT_GUIDANCE
        )
        auto_state["in_flight"] = True
        auto_state["last_sent"] = context
        sent_partner_revision = auto_state["partner_revision"]
        selected_client = suggestion_clients[provider]
        generate_button.configure(state="disabled", text="Working...")
        show_suggestion_message(f"Generating a reply with {provider}…")
        suggestion_status.configure(
            text=f"Auto Suggestion sending transcript to {provider}..."
            if automatic
            else f"Sending the PARTNER transcript to {provider}..."
        )

        def request_in_background():
            try:
                if provider == "NVIDIA":
                    suggestion, model_name = selected_client.generate_with_model(
                        api_key,
                        system_prompt,
                        context,
                    )
                else:
                    suggestion = selected_client.generate(
                        api_key,
                        system_prompt,
                        context,
                    )
                    model_name = selected_client.model
                root.after(
                    0,
                    finish_suggestion,
                    suggestion,
                    "",
                    context,
                    sent_partner_revision,
                    provider,
                    model_name,
                )
            except Exception as exc:
                root.after(
                    0,
                    finish_suggestion,
                    "",
                    str(exc),
                    context,
                    sent_partner_revision,
                    provider,
                    selected_client.model,
                )

        threading.Thread(target=request_in_background, daemon=True).start()

    def run_auto_suggestion(context):
        auto_state["after_id"] = None
        if not auto_suggestion_var.get() or context != auto_state["latest_context"]:
            return
        if not auto_state["has_partner_turn"]:
            return
        uses_local_eou = (
            getattr(transcriber.audio_model, "uses_eou", False)
            and not live_session_state["active"]
        )
        if uses_local_eou and not auto_state["latest_partner_eou"]:
            return
        if partner_audio_active():
            suggestion_status.configure(text="PARTNER is still speaking; waiting for the complete turn.")
            auto_state["after_id"] = root.after(
                80,
                lambda snapshot=context: run_auto_suggestion(snapshot),
            )
            return
        if context == auto_state["last_sent"]:
            return
        request_suggestion(automatic=True, context_snapshot=context)

    def toggle_auto_suggestion():
        if auto_suggestion_var.get():
            suggestion_status.configure(
                text="Auto is on: completed PARTNER turns go to OpenAI."
            )
            entries = transcriber.get_transcript_entries()
            schedule_auto_suggestion(
                format_suggestion_context(entries),
                has_partner_entry(entries),
                latest_partner_entry_is_eou(entries),
            )
        else:
            cancel_auto_timer()
            if auto_voice_reply_var.get():
                auto_voice_reply_var.set(False)
                voice_service.set_enabled(False)
            suggestion_status.configure(text="Auto Suggestion is off.")

    def toggle_auto_voice_reply():
        if auto_voice_reply_var.get():
            if not voice_service.tts_configured():
                auto_voice_reply_var.set(False)
                suggestion_status.configure(
                    text="Save an OpenAI API key in Settings before enabling voice replies."
                )
                return
            if not voice_service.output_available():
                auto_voice_reply_var.set(False)
                voice_service.set_enabled(False)
                suggestion_status.configure(
                    text="VB-CABLE playback device not found. Install it and reboot Windows."
                )
                return

            voice_service.set_enabled(True)
            if not auto_suggestion_var.get():
                auto_suggestion_var.set(True)
                toggle_auto_suggestion()
            suggestion_status.configure(
                text=(
                    "Auto voice reply is on. Select CABLE Output in Meet to send replies; "
                    "use Microphone Array for normal speech."
                )
            )
        else:
            voice_service.set_enabled(False)
            suggestion_status.configure(
                text="Voice reply off; text suggestions can continue."
            )

    def clear_transcript_and_suggestion():
        clear_context(transcriber, speaker_queue, mic_queue)
        cancel_auto_timer()
        voice_service.interrupt()
        auto_state["last_sent"] = None
        auto_state["latest_context"] = ""
        auto_state["has_partner_turn"] = False
        auto_state["latest_partner_eou"] = False
        suggestion_status.configure(text="Transcript cleared.")
        show_suggestion_message("Transcript and suggestion cleared.")

    clear_button.configure(command=clear_transcript_and_suggestion)

    def set_microphone_enabled(enabled):
        enabled = bool(enabled)
        if enabled:
            try:
                mic_recorder.set_enabled(True)
            except Exception as exc:
                mic_enabled_var.set(False)
                mic_switch.configure(text="Lybra Mic OFF · Space")
                suggestion_status.configure(text=f"Could not turn microphone on: {exc}")
                return
            transcriber.set_source_enabled("You", True, mic_queue)
        else:
            transcriber.set_source_enabled("You", False, mic_queue)
            try:
                mic_recorder.set_enabled(False)
            except Exception as exc:
                suggestion_status.configure(text=f"Microphone paused; device close reported: {exc}")
                mic_switch.configure(text="Lybra Mic OFF · Space")
                return
        mic_switch.configure(
            text="Lybra Mic ON · Space" if enabled else "Lybra Mic OFF · Space"
        )
        suggestion_status.configure(
            text=(
                "Lybra captures your mic for transcript display only; normal speech goes directly from Microphone Array to Meet."
                if enabled
                else "Lybra mic display is off; Meet continues using its selected microphone."
            )
        )

    def toggle_microphone_with_space(_event=None):
        focused_widget = root.focus_get()
        mic_switch_path = str(mic_switch)
        while focused_widget is not None:
            try:
                widget_class = focused_widget.winfo_class()
                if widget_class in {
                    "Entry",
                    "Text",
                    "TEntry",
                    "TCombobox",
                    "Spinbox",
                }:
                    return None
                if widget_class in {"Button", "TButton", "Checkbutton", "TCheckbutton"}:
                    return None
                if str(focused_widget) == mic_switch_path:
                    return None
                focused_widget = focused_widget.master
            except (AttributeError, ctk.TclError):
                break

        enabled = not mic_enabled_var.get()
        mic_enabled_var.set(enabled)
        set_microphone_enabled(enabled)
        return "break"

    start_openai_live(openai_saved_key)
    mark_button.configure(command=mark_latest_reply)
    root.bind_all("<space>", toggle_microphone_with_space)
    root.bind_all("<Control-m>", mark_shortcut)
    root.bind_all("<Control-M>", mark_shortcut)

    return (
        live_textbox,
        render_state,
        on_context_change,
        voice_service,
        speaker_preview_service,
        stop_openai_live,
    )


def main():
    try:
        subprocess.run(
            ["ffmpeg", "-version"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=True,
        )
    except (FileNotFoundError, subprocess.CalledProcessError):
        print("ERROR: ffmpeg is unavailable. Add ffmpeg.exe to PATH and try again.")
        return

    try:
        if secret_store.migrate_legacy_api_key():
            print("[INFO] Migrated the shared NVIDIA key to Whisper storage. Add an OpenAI key in Settings separately.")
    except Exception as exc:
        print(f"[WARN] Could not migrate the legacy NVIDIA API key: {exc}")

    root = ctk.CTk()
    speaker_queue = queue.Queue()
    mic_queue = queue.Queue()
    live_audio_queue = queue.Queue(maxsize=100)

    user_audio_recorder = AudioRecorder.DefaultMicRecorder()
    user_audio_recorder.set_enabled(False)
    speaker_audio_recorder = AudioRecorder.DefaultSpeakerRecorder()
    try:
        model = TranscriberModels.get_model(
            "--api" in sys.argv or "--whisper-large-v3" in sys.argv,
            "--parakeet-eou" in sys.argv,
        )
    except Exception as exc:
        print(f"ERROR: Could not initialize speech transcription: {exc}")
        return

    streaming_audio = getattr(model, "supports_streaming", False)
    stop_mic_recording = user_audio_recorder.record_into_queue(
        mic_queue,
        stream_audio=streaming_audio,
    )
    if not streaming_audio:
        time.sleep(2)
    stop_speaker_recording = speaker_audio_recorder.record_into_queue(
        speaker_queue,
        stream_audio=streaming_audio,
        additional_queues=[live_audio_queue],
    )

    transcriber = AudioTranscriber(
        user_audio_recorder.source,
        speaker_audio_recorder.source,
        model,
    )
    transcriber.set_source_enabled("You", False, mic_queue)
    transcribe = threading.Thread(
        target=transcriber.transcribe_audio_queue,
        args=(speaker_queue, mic_queue),
        daemon=True,
    )
    transcribe.start()

    (
        live_textbox,
        render_state,
        on_context_change,
        voice_service,
        speaker_preview_service,
        stop_openai_live,
    ) = create_ui_components(
        root, transcriber, speaker_queue, mic_queue, user_audio_recorder, live_audio_queue
    )
    print("READY")
    update_transcript_ui(
        transcriber,
        live_textbox,
        on_context_change,
        render_state,
    )
    try:
        root.mainloop()
    finally:
        stop_openai_live()
        voice_service.close()
        speaker_preview_service.close()
        for stop_recording in (stop_mic_recording, stop_speaker_recording):
            try:
                stop_recording()
            except Exception as exc:
                print(f"[WARN] Could not stop audio capture cleanly: {exc}")
        close_transcriber = getattr(model, "close", None)
        if close_transcriber:
            close_transcriber()


if __name__ == "__main__":
    main()
