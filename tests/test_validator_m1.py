"""TDD tests for M1 Validator (all 5 actions, time_phrase scoping, corrections, refusals)."""
from __future__ import annotations

from datetime import datetime

from kaam.models import PlannerOutput, Proposal
from kaam.time_ist import IST
from kaam.validator import normalize_phone, validate_planner_output

NOW = datetime(2026, 12, 25, 10, 30, tzinfo=IST)


def _plan(proposals: list[Proposal], intent: str = "actionable", refusals: list[dict] | None = None) -> PlannerOutput:
    return PlannerOutput(
        intent=intent,
        detected_language="mixed",
        proposals=proposals,
        refusals=refusals or [],
        user_message="",
    )


def test_normalize_phone_indian_and_international_rules() -> None:
    assert normalize_phone("9820012345") == "919820012345"
    assert normalize_phone("098200 12345") == "919820012345"
    assert normalize_phone("+91 98200-12345") == "919820012345"
    assert normalize_phone("+1 415 555 0100") == "14155550100"
    assert normalize_phone("12345") is None
    assert normalize_phone("5550112345") is None  # 10-digit not starting 6-9, no '+'


def test_reminder_hallucinated_time_phrase_forces_needs_input() -> None:
    plan = _plan([
        Proposal(
            operation="create",
            action_type="reminder",
            title="Call doctor",
            time_phrase="kal subah 9 baje",  # NOT in transcript!
            date_ist="2026-12-26",
            time_ist="09:00",
            time_confidence="exact",
        )
    ])
    items, _ = validate_planner_output(plan, transcript="Kal 9 baje doctor ko call", now_ist_dt=NOW)
    assert items[0].status == "needs_input"
    assert "time_ist" in items[0].missing_fields


def test_reminder_devanagari_bare_hour_forces_needs_input() -> None:
    plan = _plan([
        Proposal(
            operation="create",
            action_type="reminder",
            title="Doctor",
            time_phrase="उद्या ५ वाजता",
            date_ist="2026-12-26",
            time_ist="17:00",
            time_confidence="exact",
        )
    ])
    items, _ = validate_planner_output(plan, transcript="उद्या ५ वाजता डॉक्टरकडे जायचं आहे.", now_ist_dt=NOW)
    assert items[0].status == "needs_input"
    assert "time_ist" in items[0].missing_fields


def test_calendar_event_defaults_plus_60m_and_flags_it() -> None:
    plan = _plan([
        Proposal(
            operation="create",
            action_type="calendar_event",
            title="Dentist",
            time_phrase="next Monday at 4:30 PM",
            date_ist="2026-12-28",
            time_ist="16:30",
            end_time_ist=None,
            time_confidence="exact",
            location="Kothrud clinic",
        )
    ])
    items, _ = validate_planner_output(
        plan,
        transcript="Put dentist on calendar next Monday at 4:30 PM at Kothrud clinic.",
        now_ist_dt=NOW,
    )
    assert items[0].status == "awaiting_approval"
    assert items[0].payload["start_at_ist"] == "2026-12-28T16:30:00+05:30"
    assert items[0].payload["end_at_ist"] == "2026-12-28T17:30:00+05:30"
    assert items[0].payload["defaulted_duration"] is True
    assert items[0].payload["location"] == "Kothrud clinic"


def test_calendar_event_bad_end_time_needs_input() -> None:
    plan = _plan([
        Proposal(
            operation="create",
            action_type="calendar_event",
            title="Design review",
            time_phrase="Tomorrow from 4 PM to 3 PM",
            date_ist="2026-12-26",
            time_ist="16:00",
            end_time_ist="15:00",
            time_confidence="exact",
        )
    ])
    items, _ = validate_planner_output(
        plan,
        transcript="Tomorrow from 4 PM to 3 PM design review.",
        now_ist_dt=NOW,
    )
    assert items[0].status == "needs_input"
    assert "end_time_ist" in items[0].missing_fields


def test_whatsapp_draft_optional_phone_and_missing_message() -> None:
    plan = _plan([
        Proposal(
            operation="create",
            action_type="whatsapp_draft",
            title="WhatsApp Raju",
            recipient_name="Raju",
            recipient_phone=None,
            message="I am 15 minutes late.",
            time_confidence="not_needed",
        ),
        Proposal(
            operation="create",
            action_type="whatsapp_draft",
            title="WhatsApp Vikram",
            recipient_name="Vikram",
            message=None,
            time_confidence="not_needed",
        ),
    ])
    items, _ = validate_planner_output(plan, transcript="...", now_ist_dt=NOW)
    assert items[0].status == "awaiting_approval"
    assert items[0].payload["recipient_phone"] is None
    assert items[1].status == "needs_input"
    assert "message" in items[1].missing_fields


def test_email_draft_validation() -> None:
    plan = _plan([
        Proposal(
            operation="create",
            action_type="email_draft",
            title="Leave email",
            to_email="boss@example.com",
            subject="Leave tomorrow",
            body="On leave tomorrow.",
            time_confidence="not_needed",
        ),
        Proposal(
            operation="create",
            action_type="email_draft",
            title="Bad email",
            to_email="not-an-email",
            subject="Hi",
            body="Body",
            time_confidence="not_needed",
        ),
        Proposal(
            operation="create",
            action_type="email_draft",
            title="Empty email",
            recipient_name="Priya",
            time_confidence="not_needed",
        ),
    ])
    items, _ = validate_planner_output(plan, transcript="...", now_ist_dt=NOW)
    assert items[0].status == "awaiting_approval"
    assert items[0].payload["to_email"] == "boss@example.com"
    assert items[1].status == "needs_input"
    assert "to_email" in items[1].missing_fields
    assert items[2].status == "needs_input"
    assert set(items[2].missing_fields) == {"subject", "body"}


def test_correction_update_inherits_meridiem_only_from_unambiguous_open_task() -> None:
    open_tasks = [
        {
            "id": "11111111-1111-4111-8111-111111111111",
            "action_type": "reminder",
            "status": "awaiting_approval",
            "title": "Doctor visit",
            "due_at_ist": "2026-12-26T16:00:00+05:30",
            "payload": {"title": "Doctor visit", "due_at_ist": "2026-12-26T16:00:00+05:30", "alarm_minutes_before": 0, "notes": ""},
        },
        {
            "id": "22222222-2222-4222-8222-222222222222",
            "action_type": "reminder",
            "status": "needs_input",
            "title": "Dentist",
            "due_at_ist": None,
            "payload": {"title": "Dentist", "due_at_ist": None, "alarm_minutes_before": 0, "notes": ""},
        },
    ]
    plan_ok = _plan(
        [
            Proposal(
                operation="update",
                target_task_id="11111111-1111-4111-8111-111111111111",
                action_type="reminder",
                title="Doctor visit",
                time_phrase="5 baje",
                date_ist="2026-12-26",
                time_ist="17:00",
                time_confidence="exact",
            )
        ],
        intent="correction",
    )
    items_ok, _ = validate_planner_output(plan_ok, transcript="Nahi, 5 baje.", now_ist_dt=NOW, open_tasks=open_tasks)
    assert items_ok[0].operation == "update"
    assert items_ok[0].status == "awaiting_approval"
    assert items_ok[0].due_at_ist == "2026-12-26T17:00:00+05:30"

    # Target with NO stored time must NOT inherit AM/PM.
    plan_ambig = _plan(
        [
            Proposal(
                operation="update",
                target_task_id="22222222-2222-4222-8222-222222222222",
                action_type="reminder",
                title="Dentist",
                time_phrase="5 baje",
                date_ist="2026-12-26",
                time_ist="17:00",
                time_confidence="exact",
            )
        ],
        intent="correction",
    )
    items_ambig, _ = validate_planner_output(plan_ambig, transcript="5 baje.", now_ist_dt=NOW, open_tasks=open_tasks)
    assert items_ambig[0].status == "needs_input"

    # Unknown target_task_id must be rejected into refusals.
    plan_bad = _plan(
        [
            Proposal(
                operation="cancel",
                target_task_id="99999999-9999-4999-8999-999999999999",
                action_type="reminder",
                title="Ghost",
            )
        ],
        intent="correction",
    )
    items_bad, refusals = validate_planner_output(plan_bad, transcript="Cancel ghost", now_ist_dt=NOW, open_tasks=open_tasks)
    assert items_bad == []
    assert len(refusals) == 1


def test_romanized_time_cues_whole_word_and_needs_input_prefill() -> None:
    from kaam.validator import has_time_cue_in_phrase

    for cue_phrase in (
        "kal subhe 8 baje",
        "kal subha 8 baje",
        "kal suba 8 baje",
        "kal savere 8 baje",
        "kal sawere 8 baje",
        "aaj dopher 2 baje",
        "aaj dupahar 2 baje",
        "kal sham 6 baje",
        "kal saam 6 baje",
        "aaj raat 10 baje",
        "aaj rat 10 baje",
        "udya sakali 7 vajta",
        "udya sandhyakali 6 vajta",
    ):
        assert has_time_cue_in_phrase(cue_phrase) is True, cue_phrase

    # Whole-word only: substrings inside unrelated words must NOT match.
    for non_cue in (
        "kal 8 baje",
        "kal subhedar 8 baje",
        "kal bharat 8 baje",
        "kal shameless 8 baje",
        "kal rating 8 baje",
    ):
        assert has_time_cue_in_phrase(non_cue) is False, non_cue

    # Known partial date_ist must be preserved on needs_input payloads for UI pre-fill.
    plan_missing_time = _plan([
        Proposal(
            operation="create",
            action_type="reminder",
            title="Electricity bill",
            time_phrase="kal",
            date_ist="2026-12-26",
            time_ist=None,
            time_confidence="missing",
        )
    ])
    items, _ = validate_planner_output(plan_missing_time, transcript="kal electricity bill", now_ist_dt=NOW)
    assert items[0].status == "needs_input"
    assert items[0].payload["date_ist"] == "2026-12-26"

    # Calendar bad end_time preserves known date_ist, time_ist, and end_time_ist.
    plan_bad_end = _plan([
        Proposal(
            operation="create",
            action_type="calendar_event",
            title="Review",
            time_phrase="tomorrow 4 PM to 3 PM",
            date_ist="2026-12-26",
            time_ist="16:00",
            end_time_ist="15:00",
            time_confidence="exact",
        )
    ])
    cal_items, _ = validate_planner_output(plan_bad_end, transcript="tomorrow 4 PM to 3 PM", now_ist_dt=NOW)
    assert cal_items[0].status == "needs_input"
    assert cal_items[0].payload["date_ist"] == "2026-12-26"
    assert cal_items[0].payload["time_ist"] == "16:00"
    assert cal_items[0].payload["end_time_ist"] == "15:00"


def test_explicit_subhe_passes_even_if_model_says_ambiguous_while_bare_8_asks() -> None:
    plan_subhe = _plan([
        Proposal(
            operation="create",
            action_type="reminder",
            title="Gym jana",
            time_phrase="kal subhe 8 baje",
            date_ist="2026-12-28",
            time_ist="08:00",
            time_confidence="ambiguous",
        )
    ])
    res_ok, _ = validate_planner_output(
        plan_subhe, transcript="kal subhe 8 baje gym jana he", now_ist_dt=NOW
    )
    assert res_ok[0].status == "awaiting_approval"
    assert res_ok[0].due_at_ist == "2026-12-28T08:00:00+05:30"

    plan_bare = _plan([
        Proposal(
            operation="create",
            action_type="reminder",
            title="Gym",
            time_phrase="kal 8 baje",
            date_ist="2026-12-28",
            time_ist="08:00",
            time_confidence="exact",
        )
    ])
    res_ask, _ = validate_planner_output(
        plan_bare, transcript="kal 8 baje gym ka reminder lagao", now_ist_dt=NOW
    )
    assert res_ask[0].status == "needs_input"
    assert res_ask[0].payload["date_ist"] == "2026-12-28"


def test_hour_must_match_cue_including_12_baje_and_raat_after_midnight() -> None:
    from kaam.validator import hour_matches_time_cue

    # Mismatches must fail closed to needs_input.
    mismatches = [
        ("kal subah 8 baje", "20:00"),
        ("udya sakali 7 vajta", "19:00"),
        ("kal shaam 6 baje", "06:00"),
        ("kal dopahar 12 baje", "00:00"),
        ("aaj raat 12 baje", "12:00"),
        ("kal subah 12 baje", "12:00"),
        ("aaj raat 1 baje", "13:00"),
        ("tomorrow at 9 AM", "21:00"),
        ("tomorrow at 9 PM", "09:00"),
        ("tomorrow noon", "00:00"),
        ("tomorrow midnight", "12:00"),
    ]
    for phrase, bad_time in mismatches:
        hr = int(bad_time.split(":")[0])
        assert hour_matches_time_cue(phrase, hr)[0] is False, f"{phrase} should reject {bad_time}"
        p = _plan([
            Proposal(
                operation="create",
                action_type="reminder",
                title="Check",
                time_phrase=phrase,
                date_ist="2026-12-28",
                time_ist=bad_time,
                time_confidence="exact",
            )
        ])
        out, _ = validate_planner_output(p, transcript=f"Reminder {phrase}", now_ist_dt=NOW)
        assert out[0].status == "needs_input", f"{phrase} + {bad_time}"
        assert "time_ist" in out[0].missing_fields
        assert out[0].payload["date_ist"] == "2026-12-28"

    # Valid matches including 12 baje disambiguations and raat after midnight.
    valid_cases = [
        ("kal subah 8 baje", "08:00"),
        ("kal dopahar 12 baje", "12:00"),
        ("aaj raat 12 baje", "00:00"),
        ("aaj raat 1 baje", "01:00"),
        ("aaj raat 2:30 baje", "02:30"),
        ("aaj raat 10 baje", "22:00"),
        ("kal shaam 6 baje", "18:00"),
        ("tomorrow midnight", "00:00"),
        ("tomorrow noon", "12:00"),
    ]
    for phrase, good_time in valid_cases:
        p = _plan([
            Proposal(
                operation="create",
                action_type="reminder",
                title="Check",
                time_phrase=phrase,
                date_ist="2026-12-28",
                time_ist=good_time,
                time_confidence="exact",
            )
        ])
        out, _ = validate_planner_output(p, transcript=f"Reminder {phrase}", now_ist_dt=NOW)
        assert out[0].status == "awaiting_approval", f"{phrase} + {good_time} should pass"

    # Bare "kal 12 baje" without any cue must still ask.
    p_bare_12 = _plan([
        Proposal(
            operation="create",
            action_type="reminder",
            title="Check 12",
            time_phrase="kal 12 baje",
            date_ist="2026-12-28",
            time_ist="12:00",
            time_confidence="exact",
        )
    ])
    bare_out, _ = validate_planner_output(p_bare_12, transcript="Reminder kal 12 baje", now_ist_dt=NOW)
    assert bare_out[0].status == "needs_input"
    assert "time_ist" in bare_out[0].missing_fields

    # "aaj raat 12 baje" / "aaj raat 1 baje" spoken at 19:30 rolls forward to upcoming night (+1 day).
    now_eve = datetime(2026, 12, 27, 19, 30, tzinfo=IST)
    for phrase, model_time, expected_iso in (
        ("aaj raat 12 baje", "00:00", "2026-12-28T00:00:00+05:30"),
        ("aaj raat 1 baje", "01:00", "2026-12-28T01:00:00+05:30"),
    ):
        p_night = _plan([
            Proposal(
                operation="create",
                action_type="reminder",
                title="Night check",
                time_phrase=phrase,
                date_ist="2026-12-27",
                time_ist=model_time,
                time_confidence="exact",
            )
        ])
        night_out, _ = validate_planner_output(p_night, transcript=f"{phrase} reminder", now_ist_dt=now_eve)
        assert night_out[0].status == "awaiting_approval"
        assert night_out[0].due_at_ist == expected_iso

    # New variants sanjhe / dopehar / duphar must match whole words only.
    from kaam.validator import has_time_cue_in_phrase

    for good in ("kal sanjhe 7 baje", "kal dopehar 1 baje", "kal duphar 3 baje"):
        assert has_time_cue_in_phrase(good) is True, good
    assert has_time_cue_in_phrase("kal sanjheer 7 baje") is False

    # Spoken clock hour must agree with resolved 24h hour mod 12 (catches "aaj rat 10 baje" -> 00:10).
    p_rat10 = _plan([
        Proposal(
            operation="create",
            action_type="reminder",
            title="Dawai",
            time_phrase="aaj rat 10 baje",
            date_ist="2026-12-27",
            time_ist="00:10",
            time_confidence="exact",
        )
    ])
    rat10_out, _ = validate_planner_output(p_rat10, transcript="aaj rat 10 baje dawai", now_ist_dt=now_eve)
    assert rat10_out[0].status == "needs_input"
    assert "time_ist" in rat10_out[0].missing_fields

    # Update with bare "5 baje" on open 16:00 task resolves to 17:00 even if model echoes 16:00.
    open_tasks = [
        {
            "id": "11111111-1111-4111-8111-111111111111",
            "action_type": "reminder",
            "status": "awaiting_approval",
            "title": "Doctor",
            "due_at_ist": "2026-12-28T16:00:00+05:30",
            "payload": {"title": "Doctor", "due_at_ist": "2026-12-28T16:00:00+05:30"},
        }
    ]
    p_upd = _plan(
        [
            Proposal(
                operation="update",
                target_task_id="11111111-1111-4111-8111-111111111111",
                action_type="reminder",
                title="Doctor",
                time_phrase="5 baje",
                date_ist="2026-12-28",
                time_ist="16:00",
                time_confidence="exact",
            )
        ],
        intent="correction",
    )
    upd_out, _ = validate_planner_output(p_upd, transcript="Nahi, 5 baje.", now_ist_dt=now_eve, open_tasks=open_tasks)
    assert upd_out[0].status == "awaiting_approval"
    assert upd_out[0].due_at_ist == "2026-12-28T17:00:00+05:30"


def test_deterministic_cue_math_relative_duration_explicit_date_and_empty_fields() -> None:
    # 1. eval-12 pattern: "Aaj raat 9:30 baje" resolves to 21:30 even if model blunders 22:30.
    p_12 = _plan([
        Proposal(
            operation="create",
            action_type="reminder",
            title="Call mummy",
            time_phrase="Aaj raat 9:30 baje",
            date_ist="2026-12-25",
            time_ist="22:30",
            time_confidence="exact",
        )
    ])
    o_12, _ = validate_planner_output(p_12, transcript="Aaj raat 9:30 baje mummy ko call", now_ist_dt=NOW)
    assert o_12[0].status == "awaiting_approval"
    assert o_12[0].due_at_ist == "2026-12-25T21:30:00+05:30"

    # 2. eval-11 pattern: "in 2 hours" resolves even if model omits date_ist.
    p_11 = _plan([
        Proposal(
            operation="create",
            action_type="reminder",
            title="Stretch",
            time_phrase="in 2 hours",
            date_ist=None,
            time_ist=None,
            time_confidence="exact",
        )
    ])
    o_11, _ = validate_planner_output(p_11, transcript="Remind me in 2 hours to stretch.", now_ist_dt=NOW)
    assert o_11[0].status == "awaiting_approval"
    assert o_11[0].due_at_ist == "2026-12-25T12:30:00+05:30"

    # 3. eval-13 pattern: explicit "31st December" overrides model's wrong 2027-01-01.
    p_13 = _plan([
        Proposal(
            operation="create",
            action_type="reminder",
            title="Submit video",
            time_phrase="31st December at 11 AM",
            date_ist="2027-01-01",
            time_ist="11:00",
            time_confidence="exact",
        )
    ])
    o_13, _ = validate_planner_output(p_13, transcript="Set a reminder for 31st December at 11 AM to submit video.", now_ist_dt=NOW)
    assert o_13[0].status == "awaiting_approval"
    assert o_13[0].due_at_ist == "2026-12-31T11:00:00+05:30"

    # Conflicting / invalid explicit date must ask (never approve-ready).
    p_bad_date = _plan([
        Proposal(
            operation="create",
            action_type="reminder",
            title="Bad date",
            time_phrase="31st February at 11 AM",
            date_ist="2027-03-03",
            time_ist="11:00",
            time_confidence="exact",
        )
    ])
    o_bad, _ = validate_planner_output(p_bad_date, transcript="Remind 31st February at 11 AM", now_ist_dt=NOW)
    assert o_bad[0].status == "needs_input"
    assert "date_ist" in o_bad[0].missing_fields

    # 4. eval-19 pattern: no date/time signal -> needs_input with EMPTY date/time even if model invents them.
    p_19 = _plan([
        Proposal(
            operation="create",
            action_type="calendar_event",
            title="Team sync meeting",
            time_phrase="Team sync meeting calendar pe daal do",
            date_ist="2026-12-25",
            time_ist="10:30",
            time_confidence="exact",
        )
    ])
    o_19, _ = validate_planner_output(p_19, transcript="Team sync meeting calendar pe daal do.", now_ist_dt=NOW)
    assert o_19[0].status == "needs_input"
    assert set(o_19[0].missing_fields) == {"date_ist", "time_ist"}
    assert "date_ist" not in o_19[0].payload
    assert "time_ist" not in o_19[0].payload
