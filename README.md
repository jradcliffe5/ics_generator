# ics_generator

Generate iCalendar (`.ics`) files from CSV or XLSX spreadsheets.

## Installation

Install the package directly from this repository:

```bash
pip install .
```

During development you can keep the package editable:

```bash
pip install -e .
```

For XLSX support install the optional dependency bundle:

```bash
pip install .[xlsx]
```

You can still run the tool locally without installing by executing `python ics_generator.py …`, but packaging keeps the CLI available everywhere as `ics_generator`.

## Basic usage

```
ics_generator INPUT [-o OUTPUT] [-z TIMEZONE] [-c CALENDAR_NAME]
```

| Option | Description |
| --- | --- |
| `INPUT` | Source CSV or XLSX file with one event per row. |
| `-o/--output` | Explicit `.ics` output path (defaults to `<input_stem>.ics`). |
| `-z/--timezone` | Default IANA timezone (e.g. `America/New_York`) for timed events. |
| `-c/--calendar-name` | Human-friendly calendar title embedded as `X-WR-CALNAME`. |

Example commands:

```bash
# Convert CSV while overriding timezone + calendar name
ics_generator events.csv -z America/New_York -c "PC Schedule"

# Generate an ICS from XLSX and write to a custom path
ics_generator meetings.xlsx -o build/meetings.ics
```

## Input format

Every row becomes a VEVENT. The parser is case-insensitive and accepts the following columns (use at least one alias per row):

| Purpose | Accepted headers | Notes |
| --- | --- | --- |
| Summary (required) | `summary`, `title`, `event`, `name` | Becomes `SUMMARY`. |
| Date (required) | `date`, `start_date` | YYYY-MM-DD or common variants. |
| End date | `end_date`, `finish_date` | Required for multi-day all-day events. |
| Start time | `start_time`, `begin`, `time` | Timed events require this. |
| End time | `end_time`, `finish_time` | Provide with start OR omit and use `duration`. |
| Duration | `duration`, `duration_minutes`, `length`, `length_minutes` | Supports `90`, `45m`, `1.5h`, `2d`, etc. Only used if `end_time` missing. |
| Timezone override | `timezone`, `time_zone`, `tz` | Per-event timezone, otherwise falls back to CLI `-z`. |
| Location | `location`, `room`, `place`, `address` | Emits `LOCATION`. |
| Video/URL | `video`, `video_call`, `meeting_url`, `meeting_link`, `url` | Emits `URL`. |
| Attendees | `attendee`, `attendees`, `participant`, `participants`, `guest`, `guests` | Separate with `\|`, `;`, or newlines. Supports `Name <email>` syntax. |
| Attachments | `attachment`, `attachments`, `file`, `files` | Separate with `\|`, `;`, or newlines. |
| Description | `description`, `details` | Emits `DESCRIPTION`. |
| Notes/comment | `note`, `notes`, `comment`, `comments` | Emits `COMMENT`. |
| Reminders | `reminder`, `reminders`, `alert`, `alerts`, `reminder_minutes` | Separate multiple offsets with `\|` (`15m\|1h`). |
| Reminder text | `reminder_message`, `reminder_text` | Defaults to summary if omitted. |

Timed events must include a start time plus either an end time **or** a duration; otherwise the row is turned into an all-day event. All-day rows ignore timezones entirely.

### Example CSV

```csv
summary,date,start_time,end_time,duration,location,timezone,attendees,attachments,reminders,reminder_message,description
Planning Meeting,2026-09-01,09:00,10:00,,Main Office,America/New_York,"Alice Doe <alice@example.com>|bob@example.com","https://docs.example.com/agenda.pdf",30m,"Bring deck","Quarterly planning"
Workshop,2026-09-06,08:45,,2h,Innovation Lab,America/Los_Angeles,"erin@example.com",,15m,,"Prototype deep dive"
All Hands,2026-09-05,,,,Conference Hall,,,,"","Company-wide announcements"
```

You can use the exact same headers in XLSX spreadsheets—the first row is treated as the header row.

## Tips

- Use `ics_generator --help` for the complete CLI reference, including the full column cheat sheet embedded in the help footer.
- Install the optional `[xlsx]` extras (or `openpyxl` manually) before processing `.xlsx`/`.xlsm` inputs.
- If you need to distribute the tool, build a wheel via `python -m build` and publish it to your package index of choice.
