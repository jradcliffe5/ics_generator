#!/usr/bin/env python3
"""Utility script that converts CSV or XLSX rows into an .ics calendar."""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import sys
import uuid
from pathlib import Path
from typing import Dict, Iterable, List, Sequence

try:
    from zoneinfo import ZoneInfo
except ImportError:  # pragma: no cover - Python < 3.9 fallback
    from backports.zoneinfo import ZoneInfo  # type: ignore

ROW_VALUE = Dict[str, object]
INPUT_HELP = """\
Required columns:
  - summary/title/event/name (one of these columns must exist)
  - date/start_date (YYYY-MM-DD or similar)
Optional columns:
  - end_date, start_time, end_time, duration (start_time + either end_time or duration required for timed events)
  - timezone/tz/time_zone (defaults to the CLI --timezone flag)
  - location, video_call/meeting_url, attendees, attachments, reminders, reminder_message, notes/comment
  - description/details

Example CSV header:
summary,date,start_time,end_time,duration,location,timezone,attendees,reminders,reminder_message,description

Example row:
Planning Meeting,2026-09-01,09:00,10:00,,Main Office,America/New_York,"Alice <alice@example.com>|Bob <bob@example.com>",30m,"Bring deck","Quarterly planning"
"""
DATE_FORMATS = ("%Y-%m-%d", "%d/%m/%Y", "%m/%d/%Y", "%Y%m%d")
TIME_FORMATS = (
    "%H:%M",
    "%H:%M:%S",
    "%I:%M %p",
    "%I:%M:%S %p",
    "%H%M",
)
SUMMARY_KEYS = ("summary", "title", "event", "name")
DATE_KEYS = ("date", "start_date")
END_DATE_KEYS = ("end_date", "finish_date")
START_TIME_KEYS = ("start_time", "begin", "time")
END_TIME_KEYS = ("end_time", "finish_time")
DESCRIPTION_KEYS = ("description", "details")
LOCATION_KEYS = ("location", "room", "place", "address")
VIDEO_URL_KEYS = ("video", "video_call", "meeting_url", "meeting_link", "url")
ATTACHMENT_KEYS = ("attachment", "attachments", "file", "files")
ATTENDEE_KEYS = ("attendee", "attendees", "participant", "participants", "guest", "guests")
TIMEZONE_KEYS = ("timezone", "time_zone", "tz")
DURATION_KEYS = ("duration", "duration_minutes", "length", "length_minutes")
REMINDER_KEYS = ("reminder", "reminders", "alert", "alerts", "reminder_minutes")
REMINDER_MESSAGE_KEYS = ("reminder_message", "reminder_text")
COMMENT_KEYS = ("note", "notes", "comment", "comments")


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        formatter_class=argparse.RawDescriptionHelpFormatter,
        description=(
            "Generate an iCalendar (.ics) file from a CSV or XLSX file. The input "
            "must contain at least a summary/title column and a date column."
        ),
        epilog=INPUT_HELP,
    )
    parser.add_argument(
        "input",
        type=Path,
        help="Path to the source CSV or XLSX file",
    )
    parser.add_argument(
        "-o",
        "--output",
        type=Path,
        help="Path to write the .ics file (defaults to the input stem + .ics)",
    )
    parser.add_argument(
        "-z",
        "--timezone",
        default="UTC",
        help=(
            "IANA timezone to apply to timed events, e.g. 'America/New_York'. "
            "All-day events ignore this value."
        ),
    )
    parser.add_argument(
        "-c",
        "--calendar-name",
        help="Optional calendar name that shows up in calendar apps",
    )
    parser.add_argument(
        "-d",
        "--default-duration",
        type=int,
        default=60,
        help="(deprecated) previously used when start times had no end times",
    )
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        timezone = ZoneInfo(args.timezone)
    except Exception as exc:  # pragma: no cover - user input
        print(f"Unknown timezone '{args.timezone}': {exc}", file=sys.stderr)
        return 1

    input_path: Path = args.input.expanduser().resolve()
    if not input_path.exists():
        print(f"Input file not found: {input_path}", file=sys.stderr)
        return 1

    output_path = args.output
    if not output_path:
        output_path = input_path.with_suffix(".ics")

    try:
        rows = list(read_rows(input_path))
    except Exception as exc:
        print(f"Failed to read {input_path}: {exc}", file=sys.stderr)
        return 1
    if not rows:
        print("Input file does not contain any data rows", file=sys.stderr)
        return 1

    events: List[List[str]] = []
    failures = 0
    for index, row in enumerate(rows, start=2):
        try:
            events.append(row_to_vevent(row, timezone, args.default_duration))
        except ValueError as exc:
            failures += 1
            print(f"Skipping row {index}: {exc}", file=sys.stderr)

    if not events:
        print("No valid rows were converted into events", file=sys.stderr)
        return 1

    calendar_text = build_calendar(events, args.calendar_name)
    try:
        output_path.write_text(calendar_text, encoding="utf-8")
    except OSError as exc:
        print(f"Unable to write {output_path}: {exc}", file=sys.stderr)
        return 1
    if failures:
        print(
            f"Finished with {failures} skipped row(s). Output: {output_path}",
            file=sys.stderr,
        )
    else:
        print(f"Wrote calendar to {output_path}")
    return 0


def build_calendar(events: List[List[str]], calendar_name: str | None) -> str:
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//ics_maker//EN",
        "CALSCALE:GREGORIAN",
    ]
    if calendar_name:
        lines.append(f"X-WR-CALNAME:{escape_text(calendar_name)}")
    for event_lines in events:
        lines.extend(event_lines)
    lines.append("END:VCALENDAR")
    folded: List[str] = []
    for line in lines:
        folded.extend(fold_line(line))
    return "\r\n".join(folded) + "\r\n"


def row_to_vevent(row: ROW_VALUE, timezone: ZoneInfo, default_duration_minutes: int) -> List[str]:
    _ = default_duration_minutes  # retained for backwards compatibility
    summary = pick_value(row, SUMMARY_KEYS)
    if not summary:
        raise ValueError("missing summary/title")
    summary_text = str(summary)

    event_timezone = timezone
    timezone_value = pick_value(row, TIMEZONE_KEYS)
    if timezone_value:
        event_timezone = parse_timezone_value(timezone_value)

    start_date_raw = pick_value(row, DATE_KEYS)
    if not start_date_raw:
        raise ValueError("missing date/start_date column")
    start_date = parse_date(start_date_raw)

    end_date_raw = pick_value(row, END_DATE_KEYS)
    end_date = parse_date(end_date_raw) if end_date_raw else None

    start_time_value = pick_value(row, START_TIME_KEYS)
    end_time_value = pick_value(row, END_TIME_KEYS)
    duration_value = pick_value(row, DURATION_KEYS)

    start_time = parse_time(start_time_value) if start_time_value else None
    end_time = parse_time(end_time_value) if end_time_value else None
    duration_minutes = parse_duration_value(duration_value) if duration_value else None

    has_start_time = start_time is not None
    has_end_time = end_time is not None
    has_duration = duration_minutes is not None

    if has_end_time and not has_start_time:
        raise ValueError("start_time is required when an end_time is provided")
    if has_duration and not has_start_time:
        raise ValueError("start_time is required when a duration is provided")
    if has_start_time and not (has_end_time or has_duration):
        raise ValueError("end_time or duration required when a start_time is provided")

    is_all_day = not (has_start_time and (has_end_time or has_duration))
    event_lines = ["BEGIN:VEVENT"]
    event_lines.append(f"UID:{uuid.uuid4()}@ics_maker")
    event_lines.append(
        f"DTSTAMP:{format_datetime(dt.datetime.now(dt.timezone.utc))}Z"
    )

    if is_all_day:
        dtstart = start_date
        dtend = (end_date or start_date) + dt.timedelta(days=1)
        event_lines.append(f"DTSTART;VALUE=DATE:{dtstart.strftime('%Y%m%d')}")
        event_lines.append(f"DTEND;VALUE=DATE:{dtend.strftime('%Y%m%d')}")
    else:
        assert start_time is not None
        tz_name = getattr(event_timezone, "key", str(event_timezone))
        start_dt = dt.datetime.combine(start_date, start_time, event_timezone)
        if has_end_time:
            effective_end_date = end_date or start_date
            assert end_time is not None
            end_dt = dt.datetime.combine(effective_end_date, end_time, event_timezone)
        else:
            assert duration_minutes is not None
            end_dt = start_dt + dt.timedelta(minutes=duration_minutes)

        if end_dt <= start_dt:
            raise ValueError("end time must be after start time")

        event_lines.append(
            f"DTSTART;TZID={tz_name}:{format_datetime(start_dt)}"
        )
        event_lines.append(
            f"DTEND;TZID={tz_name}:{format_datetime(end_dt)}"
        )

    event_lines.append(f"SUMMARY:{escape_text(summary_text)}")

    description_value = pick_value(row, DESCRIPTION_KEYS)
    if description_value:
        event_lines.append(f"DESCRIPTION:{escape_text(str(description_value))}")

    location_value = pick_value(row, LOCATION_KEYS)
    if location_value:
        event_lines.append(f"LOCATION:{escape_text(str(location_value))}")

    video_value = pick_value(row, VIDEO_URL_KEYS)
    if video_value:
        event_lines.append(f"URL:{escape_text(str(video_value))}")

    attendees_value = pick_value(row, ATTENDEE_KEYS)
    for attendee_name, attendee_uri in parse_attendees(attendees_value):
        event_lines.append(build_attendee_line(attendee_name, attendee_uri))

    attachments_value = pick_value(row, ATTACHMENT_KEYS)
    for attachment in parse_multi_value(attachments_value, separators=(";", "|", "\n")):
        event_lines.append(f"ATTACH:{escape_text(attachment)}")

    comment_value = pick_value(row, COMMENT_KEYS)
    if comment_value:
        event_lines.append(f"COMMENT:{escape_text(str(comment_value))}")

    reminder_value = pick_value(row, REMINDER_KEYS)
    reminder_messages = pick_value(row, REMINDER_MESSAGE_KEYS)
    reminders = parse_reminders(reminder_value) if reminder_value else []
    if reminders:
        message_text = str(reminder_messages or summary_text)
        for minutes in reminders:
            event_lines.extend(build_valarm(minutes, message_text))

    event_lines.append("END:VEVENT")
    return event_lines


def read_rows(path: Path) -> Iterable[ROW_VALUE]:
    suffix = path.suffix.lower()
    if suffix == ".csv":
        yield from read_csv_rows(path)
    elif suffix in {".xlsx", ".xlsm"}:
        yield from read_xlsx_rows(path)
    else:
        raise ValueError("Only .csv and .xlsx/.xlsm files are supported")


def read_csv_rows(path: Path) -> Iterable[ROW_VALUE]:
    with path.open(newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        if not reader.fieldnames:
            return
        for row in reader:
            normalized = {normalize_key(k): (v.strip() if isinstance(v, str) else v) for k, v in row.items()}
            if any(value not in (None, "") for value in normalized.values()):
                yield normalized


def read_xlsx_rows(path: Path) -> Iterable[ROW_VALUE]:
    try:
        from openpyxl import load_workbook
    except ImportError as exc:  # pragma: no cover - optional dependency
        raise RuntimeError("Reading XLSX files requires the 'openpyxl' package") from exc

    workbook = load_workbook(path, data_only=True, read_only=True)
    sheet = workbook.active
    headers: List[str] = []
    header_row = next(sheet.iter_rows(min_row=1, max_row=1, values_only=True), None)
    if not header_row:
        return
    for cell in header_row:
        headers.append(normalize_key(cell))
    for row_cells in sheet.iter_rows(min_row=2, values_only=True):
        row_dict: ROW_VALUE = {}
        empty = True
        for index, header in enumerate(headers):
            value = row_cells[index] if index < len(row_cells) else None
            if isinstance(value, str):
                value = value.strip()
            row_dict[header] = value
            if value not in (None, ""):
                empty = False
        if not empty:
            yield row_dict


def normalize_key(key: object) -> str:
    if key is None:
        return ""
    return str(key).strip().lower()


def pick_value(row: ROW_VALUE, keys: Sequence[str]) -> object | None:
    for key in keys:
        value = row.get(key)
        if value not in (None, ""):
            return value
    return None


def parse_date(value: object) -> dt.date:
    if isinstance(value, dt.datetime):
        return value.date()
    if isinstance(value, dt.date):
        return value
    text = str(value).strip()
    for fmt in DATE_FORMATS:
        try:
            return dt.datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"unable to parse date '{value}'")


def parse_time(value: object) -> dt.time:
    if isinstance(value, dt.datetime):
        return value.time()
    if isinstance(value, dt.time):
        return value
    if isinstance(value, (int, float)):
        float_value = float(value)
        if 0 <= float_value <= 1:
            total_minutes = int(round(float_value * 24 * 60))
        else:
            total_minutes = int(round(float_value))
        hours, minutes = divmod(total_minutes, 60)
        return dt.time(hours % 24, minutes)
    text = str(value).strip()
    for fmt in TIME_FORMATS:
        try:
            return dt.datetime.strptime(text, fmt).time()
        except ValueError:
            continue
    raise ValueError(f"unable to parse time '{value}'")


def format_datetime(value: dt.datetime) -> str:
    return value.strftime("%Y%m%dT%H%M%S")


def escape_text(value: str) -> str:
    return (
        value.replace("\\", "\\\\")
        .replace("\n", "\\n")
        .replace("\r", "")
        .replace(",", "\\,")
        .replace(";", "\\;")
    )


def fold_line(line: str, limit: int = 75) -> List[str]:
    if len(line) <= limit:
        return [line]
    parts: List[str] = []
    current = line
    while len(current) > limit:
        parts.append(current[:limit])
        current = " " + current[limit:]
    parts.append(current)
    return parts


def parse_multi_value(value: object, separators: Sequence[str] = (",", ";", "|", "\n")) -> List[str]:
    if value in (None, ""):
        return []
    if isinstance(value, (list, tuple, set)):
        raw_items = [item for item in value if item not in (None, "")]
    else:
        text = str(value).strip()
        if not text:
            return []
        raw_items = [text]
    tokens: List[str] = []
    for raw in raw_items:
        segments = [str(raw)]
        for separator in separators:
            next_segments: List[str] = []
            for segment in segments:
                next_segments.extend(segment.split(separator))
            segments = next_segments
        for segment in segments:
            cleaned = segment.strip()
            if cleaned:
                tokens.append(cleaned)
    return tokens


def parse_reminders(value: object) -> List[int]:
    if value in (None, ""):
        return []
    if isinstance(value, (int, float)):
        tokens = [str(value)]
    else:
        tokens = parse_multi_value(value, separators=(",", ";", "|", "\n"))
        if not tokens:
            text = str(value).strip()
            tokens = [text] if text else []
    reminders: List[int] = []
    for token in tokens:
        reminders.append(parse_duration_token(token))
    return reminders


def parse_duration_token(token: str) -> int:
    text = token.strip().lower()
    if not text:
        raise ValueError("empty reminder value")
    multiplier = 1
    for suffix, factor in (("min", 1), ("m", 1), ("hour", 60), ("h", 60), ("day", 1440), ("d", 1440), ("week", 10080), ("w", 10080)):
        if text.endswith(suffix):
            multiplier = factor
            text = text[: -len(suffix)]
            break
    try:
        amount = float(text) if text else 1.0
    except ValueError as exc:
        raise ValueError(f"unable to parse reminder '{token}'") from exc
    minutes = int(round(amount * multiplier))
    if minutes < 0:
        raise ValueError("reminder values must be non-negative")
    return minutes


def parse_duration_value(value: object) -> int:
    token = str(value).strip()
    if not token:
        raise ValueError("empty duration value")
    minutes = parse_duration_token(token)
    if minutes <= 0:
        raise ValueError("duration must be greater than zero")
    return minutes


def format_duration_minutes(minutes: int) -> str:
    total_minutes = int(minutes)
    days, remainder = divmod(total_minutes, 1440)
    hours, minutes_part = divmod(remainder, 60)
    components: List[str] = ["P"]
    if days:
        components.append(f"{days}D")
    time_parts: List[str] = []
    if hours:
        time_parts.append(f"{hours}H")
    if minutes_part or (not days and not hours):
        time_parts.append(f"{minutes_part}M")
    if time_parts:
        components.append("T")
        components.append("".join(time_parts))
    return "".join(components)


def build_valarm(minutes_before: int, message: str) -> List[str]:
    duration = format_duration_minutes(minutes_before)
    trigger = f"-{duration}"
    return [
        "BEGIN:VALARM",
        f"TRIGGER:{trigger}",
        "ACTION:DISPLAY",
        f"DESCRIPTION:{escape_text(message)}",
        "END:VALARM",
    ]


def parse_timezone_value(value: object) -> ZoneInfo:
    text = str(value).strip()
    if not text:
        raise ValueError("empty timezone value")
    try:
        return ZoneInfo(text)
    except Exception as exc:
        raise ValueError(f"invalid timezone '{value}'") from exc


def parse_attendees(value: object) -> List[tuple[str | None, str]]:
    if value in (None, ""):
        return []
    tokens = parse_multi_value(value, separators=(";", "|", "\n"))
    attendees: List[tuple[str | None, str]] = []
    for token in tokens:
        name, uri = parse_attendee_token(token)
        attendees.append((name, uri))
    return attendees


def parse_attendee_token(token: str) -> tuple[str | None, str]:
    text = token.strip()
    if not text:
        raise ValueError("empty attendee entry")
    name: str | None = None
    uri_candidate: str | None = None
    if "<" in text and ">" in text:
        start = text.index("<")
        end = text.index(">", start)
        name_part = text[:start].strip().strip('"')
        uri_part = text[start + 1 : end].strip()
        if name_part:
            name = name_part
        uri_candidate = uri_part
    elif "," in text:
        segments = [segment.strip() for segment in text.split(",") if segment.strip()]
        if len(segments) == 2 and "@" in segments[1]:
            name, uri_candidate = segments
    if not uri_candidate:
        lowered = text.lower()
        if lowered.startswith("mailto:") or "://" in text or lowered.startswith("urn:"):
            uri_candidate = text
    if not uri_candidate and "@" in text:
        uri_candidate = text
    if not uri_candidate:
        name = name or text
        uri_candidate = text
    uri = normalize_attendee_uri(uri_candidate)
    return name, uri


def normalize_attendee_uri(value: str) -> str:
    trimmed = value.strip()
    if not trimmed:
        raise ValueError("attendee URI missing")
    lowered = trimmed.lower()
    if lowered.startswith("mailto:") or "://" in trimmed or lowered.startswith("urn:"):
        return trimmed
    if "@" in trimmed:
        return f"mailto:{trimmed}"
    return trimmed


def build_attendee_line(name: str | None, uri: str) -> str:
    params: List[str] = []
    if name:
        params.append(f"CN={escape_text(name)}")
    param_text = f";{';'.join(params)}" if params else ""
    return f"ATTENDEE{param_text}:{escape_text(uri)}"


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
