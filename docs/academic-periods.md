# Academic periods — Android integration contract, format 1

Static GET: `https://kaspe81.github.io/ttgt-schedule-data/academic-periods.json`. Availability begins after successful Pages deployment. No credentials, query parameters, per-date server requests or additional API service. All data is cached atomically for offline access. Calendar source: the annual plan for 2026–2027; not a schedule of individual classes or exams.

## Data

- `formatVersion`: 1; reject unsupported versions and keep the last valid cache.
- `academicYear`, `from`, `through`: calendar coverage (inclusive ISO local dates, Europe/Moscow).
- `revision`: SHA-256 of canonical UTF-8 compact JSON body with sorted object keys, no ASCII escaping, and one trailing LF, omitting revision itself. Use as a cache/version token. `calendarSha256` hashes the source JSON canonical bytes; `sourceSha256` identifies the original PDF.
- `groups`: exact printed group name -> zero-based index into `profiles`. Index is local to this revision; never persist it alone. Use the existing canonical group name to join. П-4-1 is present even though the current bundled lesson base does not include it. It must be selectable as a calendar-only group, without inventing a lesson-base ID.
- `profiles[index].theoryWeeks`: semester 1 and semester 2 theoretical-week totals (including current control).
- `profiles[index].periods`: sorted, contiguous, inclusive date intervals. Each has `activity`, `semester` (1/2 or null for winter break), `from`, `through`, `sourceWeekFrom`, `sourceWeekThrough`, `weeks` (source columns) and `days` (calendar days). Last column may contain eight days. Source columns are Tuesday–Monday, independent of application week parity.
- `kinds[activity]`: Russian `label`, `regularLessonsAllowed`, `displayMode` (schedule/period).
- `scheduleIncluded`: always false. The endpoint does not assert that a lesson base is available for any date.

## Display behavior

Use the selected group and date (not merely today's date). In the selected profile, find the period containing the date. Display its label, dates, and duration; the next element is the upcoming period. The entire profile supports an annual timeline and calendar navigation without more network requests.

1. For theoretical study and current control: display normal pairs only when a validated local lesson base covers the exact group, academic year, semester and selected date. Current control can additionally show its label. Existing replacement validation and ordinary weekday/no-class rules still apply. If the correct semester schedule is unavailable, show «Расписание занятий ещё не опубликовано» instead of empty slots or previous-semester pairs. In December 2026, no second-semester lesson base has been published by this server.
2. For practice, assessment, vacation, preparation for GIA, GIA, military training, absent week: show the period label, start/end and duration instead of recurring base pairs. Never invent individual exams, practice hours or lessons. Explicit official date-specific information, if later supported, is a separate feature.
3. For an unknown group, date outside coverage, missing or invalid calendar: do not infer vacation or an empty schedule; retain the valid timetable when available and show calendar unavailable otherwise.
4. Keep parity and academic periods independent. Preserve the official source dates exactly: no automatic shift to Mondays. For each selected local date, look up the group activity by inclusive date interval, and independently calculate Monday–Sunday parity from `week-calendar.json` (or an existing validated lesson-base anchor when applicable). A Tuesday activity transition does not change parity. A Monday parity transition does not change activity unless the source also changes it. Do not assign one activity to an entire Monday–Sunday week. Do not reset parity after holidays, practice or semester transitions. For year navigation beyond the provisional parity horizon of 31 August 2027, do not infer parity or activities for the next academic year. The provisional parity covers summer and non-theory periods but does not authorize lessons.
5. Validate all group indexes, known activity codes, strict dates, ordering and complete coverage before atomic cache replacement. The server validates projection equality to the annual source. Preserve existing base data and replacement behavior. No changes to Android until 11 December.

## Examples (А-4-1)

| Selected date | Label | Display |
| --- | --- | --- |
| 2027-01-12 | Теоретическое обучение | No old pairs; second-semester base needed |
| 2027-03-01 | Теоретическое обучение | Week 1; valid second-semester base needed |
| 2027-03-02 | Производственная практика | Still week 1; period card, 2 March–10 May, 10 weeks |
| 2027-03-08 | Производственная практика | Week 2; same period card |
| 2027-05-11 | Промежуточная аттестация | Period card, 11–17 May |
| 2027-05-18 | Подготовка к ГИА | Period card, 18 May–14 June |
| 2027-06-15 | ГИА | Period card, 15–28 June |

The PDF scan's published totals were cross-checked, but individual transcription errors or later revisions of the annual plan are still possible. Exam subjects are not included. Teacher mode is not inferred from group activities; a teacher can work with several groups.
