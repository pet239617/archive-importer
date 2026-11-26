# Architecture and integrity model

## Boundaries

This is a coherent local desktop MVP, not a rename script. `PySide6` owns
presentation only; no filesystem business logic depends on Qt. Python's
standard SQLite adapter is sufficient for the deliberately SQLite-only first
external adapter and avoids an unnecessary SQLAlchemy dependency.

| Module | Responsibility |
| --- | --- |
| `models.py` | Serializable file snapshots, operations and plans, stable UUIDs |
| `config.py` | Strict configuration, editable presets and field lists |
| `security.py` | Authorized roots, regular-file policy, symlink / junction rejection |
| `scanner.py` | Read-only iterative traversal, file classes, error accumulation |
| `hashing.py` | Streaming SHA-256, source-change checks, cancellation |
| `metadata.py` | ID3 / Vorbis / MP4 adapters, artwork extraction, payload integrity |
| `duplicates.py` | Exact byte equality and explicitly uncertain metadata candidates |
| `rules.py` | Restricted template grammar, normalization, paths and collision preview |
| `organizer.py` | Preflight, staging, publishing, verification, retry and rollback |
| `storage.py` | Versioned operational SQLite store, settings, events, history |
| `database.py` | Optional existing-schema SQLite inspection, mapping and synchronization |
| `jobs.py` | Progress, cooperative cancellation and pause |
| `runtime.py` | Instance lock and rotating application logs |
| `csv_import.py` | Strict, review-only structured metadata edits |
| `ui/` | Bulgarian desktop, model/proxy table, QThread worker, history and DB review |
| `cli.py` | Headless scan, explicit apply, history, recovery and separate DB stages |

## Data flow

The scanner captures path, device, inode, size, mtime, SHA-256, raw extracted
metadata, duration, tag format, artwork count and warnings. Embedded facts
remain distinct from manual edits. `build_plan` combines those snapshots,
edits and settings without writing files or creating directories. Operations
contain original metadata, proposed metadata, provenance and only approved
field changes. No Queen-specific discography is embedded in the logic.

UI changes invalidate execution until a fresh preview is generated. A cancelled
scan remains visibly partial and cannot be applied. Plans can be exported;
execution does not trust their paths, source snapshots or mode blindly.

## File operation sequence

For all selected operations, preflight validates roots, mode, unique targets,
extension preservation, absence of collisions, regular files and unchanged
device / inode / size / mtime / checksum. All preflight checks finish before
archive directories or copies are created. Every individual source is checked
again immediately before its operation and before destructive commitment.

Each approved plan is committed to the operational journal before processing.
For each file:

1. Record the intended private `.qai-<operation>.tmp` path before creation.
2. Exclusively create a temporary file on the destination filesystem; copy
   in 1 MiB chunks, hash the stream, flush / fsync, then independently hash
   the temporary copy. Never open an existing destination in write mode.
3. If requested, edit tags only on that copy. Re-read the changed fields,
   compare encoded payload hashes and technical format / duration / sample
   rate / channels / bit depth. No decoder or transcoder is invoked.
4. If an original will be replaced or removed after tag edits, exclusively
   create and verify a complete backup in the operational data directory.
5. Commit the staged output hash. Revalidate the original. Cancellation is
   honored before entering the publication boundary.
6. Publish with atomic no-clobber semantics: Windows `os.rename` fails if the
   target exists; POSIX uses `os.link` and later unlinks the temporary name.
   For in-place metadata edits only, `os.replace` replaces the verified,
   backed-up source. Filesystems lacking safe publication fail closed.
7. Verify the published result. For a move / rename, commit the source-removal
   intent, revalidate the source and remove its old path. A cross-filesystem
   move uses this same copy / verify / remove process.
8. Verify the final hash, commit completion and remove the private temporary
   name. POSIX parent directories are fsynced after publishing / removal.

No fallback overwrites an existing target. Name changes involving only letter
case are blocked in rename mode. Conflicting operations never get reordered
into an unreviewed chain of moves.

## Journal and recovery

SQLite uses `synchronous=FULL`, parameterized statements and short transactions.
It contains settings, presets, batches, operations, event transitions and
separate synchronization jobs. `PRAGMA user_version=1` initializes the v1
schema transactionally with an application ID; unknown pre-existing databases
and newer unsupported schemas are refused. Future schema
changes need explicit numbered migrations; no speculative future migrations
are claimed.

Normal transitions are `pending`, `staging`, `staged`, `publishing`,
`published`, `source_removing`, `completed` (in-place edits skip unnecessary
states). Failure / cancellation retains all previously committed evidence.
Intent and actual disk state may differ after process death, so recovery
compares hashes instead of inferring success from a Python return value.

Recovery never silently finishes a destructive move. If both original and
published result exist, they remain for review. A verified original and no
result permits retry. A verified published result and absent original can be
recognized as complete. Only known, contained temporary paths are cleaned,
and only with a verified retained original or matching published result.

Rollback is compensating work, not a time-travel transaction. It restores
original bytes from a backup or unchanged output, refuses occupied / changed
paths, and removes only unchanged generated results. Interrupted rollback
remains rollback work and cannot accidentally become a fresh import retry.
Backups remain available; empty directories are not removed automatically.

## Metadata limitations

The compressed payload check streams MP3 audio excluding ID3, FLAC frames
excluding metadata, MP4 `mdat` contents, WAV data plus `fmt`, AIFF `SSND` plus
`COMM`, and Ogg packets excluding only comment packets. Vorbis setup and Opus
decoder headers are included. Ogg is restricted to one unchained logical
stream, with a 32 MiB packet safety limit. FLAC with a leading external ID3
header is rejected for writing. Technical signatures provide an additional
container-level check. This is not a complete media validator or forensic
verification of every timing structure.

Unchanged unrelated tags / artwork are delegated to Mutagen preservation.
Only the selected standard fields are edited. Multi-valued fields are shown
as joined text; an explicit edit becomes one text value. Archival fields stay
in operation metadata and optional mapped DB columns. Automatic sidecars,
artwork replacement, advanced tag editing and external catalog lookup remain
future work.

## External database boundary

SQLite-only schema inspection uses `mode=ro` and `query_only=ON`. Writes use
`mode=rw`, `foreign_keys=ON`, `BEGIN IMMEDIATE`, validated quoted identifiers
and bound values. The application creates no target schema, indexes, rows of
inferred releases or unknown associations. Tables with triggers / virtual
implementations are refused by the write adapter.

Every proposed item includes an existing-schema snapshot, mapped values,
expected prior values, DB file identity and verified final-file checksum.
Writes require a separate enabled flag and approval. File status and content,
DB identity, schema and row values are checked again. Existing equal values
make a retried item idempotent, including a crash after DB commit but before
local status commit. Rows changed by another program require a new preview.

Each file registration is independently transactional; partial sync is
reported and retriable. Existing entity IDs may be supplied explicitly as
constants and validated by foreign keys. Filesystem work and SQL writes are
not one atomic transaction. File rollback leaves synchronized DB rows alone.

## Threading, scale and privacy

All scans, hashing, plans, file batches and DB work run through QThread workers.
Qt widgets are touched only by main-thread result slots. File byte progress
is throttled. Cancellation / pause use thread events, not thread termination;
native threads are joined before wrapper cleanup. The default executable / CLI
uses an OS-owned single-instance lock for its operational directory.

Hashing and copying are streaming. The current batch retains O(n) lightweight
records / table rows and bounded duplicate evidence, so this is suitable for
thousands of files, not an unlimited paginated catalog. Archive comparison is
optional and rehashes the archive rather than trusting a stale cache.

There is no network client, telemetry, cloud metadata lookup, shell constructed
from filenames, credential storage or external command in the installed app.
Test helpers may call an explicitly discovered FFmpeg executable with an
argument array solely to synthesize local fixtures.

## Boundaries of assurance

Actual tests are recorded separately. Linux / local filesystem / offscreen Qt
checks do not establish Windows packaging, NAS, power-loss, antivirus,
filesystem-driver or physical-media reliability. File fsync and the journal
help process-crash recovery but do not promise immunity to failing storage.
Directory fsync is not portable to Windows through this implementation.

Other programs and separate state directories are not locked by the instance
lock. Repeated path / stat / checksum checks detect routine changes but cannot
provide atomic compare-and-swap against every hostile concurrent path attack.
Run one importer per archive and avoid concurrent external edits.
