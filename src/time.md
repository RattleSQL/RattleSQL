# Date and time functions

- [Time](time.rt) returns NULL for malformed timestamps. Reject unsupported precision, clock reads and
  modifiers explicitly. Compare test_time_matrix with old and new SQLite before widening the range.
  Parse strftime formats before column arguments and keep them in key identity. Check test_strftime across year zero.
  At hour 24, %d, %e, %m, %Y-%m, %F and %Y-%m-%d retain days 1 through 28 while %w and %u follow the instant.
  Share %F with %Y-%m-%d. Keep differently padded fields and %p versus %P distinct in grouping keys.
  Check test_strftime_display_fields for noon and hour 24 before and after a zero shift.
  Keep February 28 in a non-leap year and bare 24:00 in test_strftime_calendar_inputs. The latter
  displays January 2 but uses January 1 at hour 24 as the ordinal anchor. Pin both Turso differences.
  Keep January 28 and 29 side by side in test_strftime_days. A nonzero offset forces UTC conversion.
  For %j, %W and %U count days from January 1 at the same clock time. Keep the hour-24 cases in
  test_strftime_ordinal. Compare %U and ISO week labels only with SQLite 3.46 or later.
  Use Thursday for both ISO year and week. Retain the clock when counting days to Thursday.
  Check 2015-01-04 24:00 against 2015-01-05 00:00 in test_strftime_iso.
  Parse numeric time functions through scalar::numeric_clock. Keep the output in Key::NumericTime
  for grouping. For julianday, normalize hour 24 and divide integer milliseconds from noon once.
  Check test_julianday for REAL output at noon and the adjacent milliseconds.
  Keep the explicit input base in grouping keys. With 'julianday', parse complete numeric strings
  and return NULL for date text instead of attempting the usual date fallback. Run test_julian_modifier
  and keep the year 9999 overflow separate from matches in tools/turso_compare.py.
  With auto on text, keep the written date separate from the instant used for weekdays. Preserve
  None versus Some(0) in input shifts so an explicit zero normalizes hour 24. Check test_auto_text.
  Resolve auto per integer row before applying any shift. Days 0 through 5373484 take priority
  over Unix seconds. Check both cutoffs and mixed storage errors in test_auto_integer.
  For auto on REALs, choose the unit before rounding. Reject Unix input at 5373484.5 and outside
  the Julian interval. Keep the rounding guard and check test_auto_real_julian at midnight.
  Keep Unix seconds distinct from Julian days. Check the integer range before adding the epoch.
  Exercise both i64 extremes in test_unixepoch_modifier. For auto and unixepoch, check the full
  decimal token before parsing integer text. Distinguish overflow (NULL) from unsupported fractions
  and exponents (errors) in test_integer_text_timestamps.
  Use clock_offset for time, datetime, unixepoch and strftime. Bound counts before scaling.
  For datetime with subsec alone, retain the written date even after day 28. A shift or nonzero zone
  forces conversion. Check February 30 and leap day at hour 24 in test_subsec.
  Pass both the normalized day and clock to render_calendar after a shift. Check test_strftime_calendar_shifts.
  Keep ShiftedClock separate from ClockLabel even at zero. Check test_strftime_clock_shifts for hour 24.
  Keep the output format and offset in the grouping key. Check test_time_offsets.
  Preserve the difference between an omitted modifier and zero days. Shift the UTC instant before
  checking the result range. Keep test_datetime_days for hour 24 and both Julian boundaries.
  Keep date and datetime distinct from strftime in key identity. Both pad the year magnitude after the sign.
  Check test_unixepoch_dates for the last second of year -0001 and grouping across UTC midnight.
  Keep the Unix shift in the key for both clock and calendar formats. Apply it before choosing the day.
  Check test_shifted_unix_dates and shifted_limits in tools/turso_compare.py for out-of-range results.
  Share render_calendar between text and Unix inputs. Check disputed_century against the March-based
  year of January 1, using Thursday’s year for ISO weeks. Keep test_unix_calendar_century.
  Refuse conflicting negative century conversions in both. Check test_datetime_negative_century.
  Share epoch_seconds with unixepoch(). Keep INTEGER and REAL keys distinct from %s text in grouping,
  ordering and numeric filters. Parse the modifier before numeric bounds, including derived columns.
  Check test_unixepoch_integer and test_unixepoch_offsets. For explicit Unix input, validate the
  integer before shifting and the result afterward. Keep test_unixepoch_then_shift for both edges.
  Normalize hour 24 before rendering %s. Without subsec, drop fractions before subtracting the epoch so the last
  millisecond of 1969 returns text "-1". Keep %s distinct from %S in test_strftime_epoch_seconds.
  With subsec, compute signed integer milliseconds before dividing once or formatting the magnitude.
  Check -0.001 and the REAL type of 0.0 in test_fractional_epoch.
  Carry milliseconds separately through whole-second shifts. For %f, check Julian rounding at each
  half millisecond. For whole seconds only the last half millisecond of the second matters.
  Keep test_strftime_milliseconds and test_strftime_fraction_digits across midnight and the Unix epoch.
  Share render_clock with time() for strftime clock fields. Keep %M (minutes) separate from %m (months).
  Parse the format before the value and unixepoch after it, including lag offsets. Keep the modifier
  in grouping keys to distinguish Unix seconds from Julian days. Check test_strftime_unixepoch.
  Keep the day and clock together through offset conversion. At hour 24 only explicit dates can retain
  days 1..28. Compare bare 24:00 with January 28 and 29 in test_strftime_timestamp.
  Compare %R and %T on SQLite 3.46+ in test_time_matrix and keep non-midnight events in clock_reports.
  Route bare date() and day offsets through clock_reading. Check test_date_clock_inputs.
  Apply whole-day shifts before checking the Julian range.
  Parse column shifts before filter bounds and keep the shift in key identity. Zero days still normalizes hour 24.
  For period starts preserve written ISO fields until a nonzero zone forces UTC. Check test_date_periods.
  Validate a bare clock before resetting it to 2000-01-01. A Julian input loses its clock at midnight,
  which can precede Julian zero. Check the final date after day shifts in test_date_period_inputs.
  Check the next month before subtracting one day. December 9999 returns NULL in test_current_month_end.
  Match the offset unit to its anchor. Year shifts start in January even for December inputs.
  Reject negative target years where SQLite versions disagree. Check test_month_offsets and test_year_offsets.
  For month offsets subtract the displayed seconds and day minus one before shifting. Check test_month_end.
  Convert day and subday offsets to seconds before weekday selection. Check the intermediate range
  before advancing. Keep test_date_clock_weekday for shifts across midnight in either direction.
  Reject negative intermediate years for this chain. SQLite versions disagree in test_date_payment_terms.
  Compute weekday from the normalized UTC day, including same-day matches. Check test_date_weekday.
  A leading weekday on a bare clock uses its written hour even with a zone. A preceding zero-day shift
  forces UTC conversion. Keep both cases and the disputed Julian anchor in test_date_day_inputs.
  Keep the displayed hour separate for unmodified hour 24. Check test_date_timestamps and test_date_timestamp_shifts.
  Check test_date_matrix and test_date_days for leap centuries, short months and both Julian limits.
  Share text_filter_call between table and derived WHERE so both compare HH:MM:SS with BINARY ordering.
  Check test_derived_time_filters for midnight ranges, bound offsets and invalid inputs.
  Keep constant calls in the scalar evaluator. Bare time predicates test the numeric hour and preserve NULL.
