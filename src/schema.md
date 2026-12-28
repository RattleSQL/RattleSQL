# Stored defaults, generated columns and field layout

- Keep generated expressions restricted to metadata in schema.rt. Accepting them in columns()
  would misalign physical slots. Number cid after filtering and pk before remapping WITHOUT ROWID.
  Preserve SQL defaults separately from decoded values. Run test_table_metadata and test_notes_resize.
- Apply Bounds.missing only to absent trailing fields in tree.rt after validating the physical row.
  Carry the rules through joins and index probes independently of projection. Never replace a stored NULL.
  Check defaults against the declared type and parse the sign with the magnitude for i64::MIN.
  Use Tokens.literal for text and Tokens.blob_literal for BLOBs. Charge decoded bytes against
  one table budget and copy only selected values. Quoted NULL and names starting with non-ASCII spaces can be text.
  Run test_added_columns and make preview-upgrade.
- Skip stored CHECK expressions only inside balanced parentheses. Respect quoted delimiters and comments.
  Never skip a trailing clause that can change field layout, such as a generated column.
