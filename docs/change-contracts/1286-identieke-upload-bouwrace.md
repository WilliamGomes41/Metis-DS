# #1286 · Identieke gelijktijdige upload en lopende bouwopdracht

Main werd rood na #1283 op `test_native_identical_ingest_retry_has_one_snapshot`.

De testhulp `annotate_trees_at_ingest` vormt een beslisboom direct na upload. Bij een identieke gelijktijdige upload kan de eerste upload de bouwopdracht al hebben gereserveerd. Metis weigert de tweede dan terecht met `processing_attempt_in_progress`. De hulp behandelt die weigering nu net als `annotation_write_conflict`: de tweede upload hergebruikt dezelfde snapshot en start geen eigen bouwopdracht.

Er verandert geen productgedrag. `tests/test_identical_upload_build_race.py` legt de volgorde deterministisch vast.
