# PROJECT SPECIFICATION: QUEEN ARCHIVE IMPORTER

## 1. YOUR ROLE

Act as a senior software architect, Python developer, desktop application engineer, database integration specialist, and software tester.

Your task is to design and develop a reliable, production-oriented desktop application named **Queen Archive Importer**.

Do not treat this as a simple file renaming script. It is a configurable, batch-oriented digital archive management application designed to automate the ingestion, metadata processing, organization, validation, and optional database registration of large numbers of media files.

Prioritize data integrity, safety, automation, modular architecture, usability, maintainability, and extensibility.

If your environment supports creating and running project files, implement the actual application, execute the tests, and correct the problems you discover. Do not stop at a conceptual explanation or a collection of disconnected code snippets.

If some requirements cannot be completed in a single implementation cycle, deliver a coherent, runnable minimum viable product first and document what remains unfinished. Never claim that a feature is implemented or tested unless it actually is.

## 2. PROJECT VISION AND PRIMARY OBJECTIVE

The application must automate the repetitive work involved in organizing a large personal media archive, initially focused on the Queen music collection.

The central idea is simple:

The user places hundreds of files into an import directory. The application analyzes them, extracts available metadata, identifies potential duplicates, prepares standardized filenames, calculates destination paths, applies configurable naming and folder rules, optionally edits embedded metadata, and organizes the files into the appropriate locations within the archive.

The application must also support optional synchronization with an existing project database.

**The primary responsibility of this application is managing the actual files and directories on the filesystem. Database management is a separate, optional integration.**

The application must remain useful as a file-management tool even when no external database connection is configured.

Example workflow:

1. The user places 200 audio files into `D:\QueenArchive\IMPORT\`.
2. The application scans the directory and its optionally included subdirectories.
3. It extracts the available metadata and calculates file hashes.
4. It determines what can be inferred reliably and identifies missing or ambiguous information.
5. It proposes standardized filenames, metadata changes, and destination folders.
6. The user reviews and approves the proposed operations.
7. The application processes the files according to the selected rules.
8. It verifies the results and records a detailed operation history.
9. Optionally, it synchronizes the resulting file information with the Queen project's database.

The objective is to eliminate as much repetitive manual work as possible without risking the user's archive.

## 3. RECOMMENDED TECHNOLOGY STACK

Use the following technology stack unless a technically compelling reason requires a different choice.

- Python 3.12 or newer, using a currently supported version.
- PySide6 for the native desktop graphical interface.
- `pathlib` for filesystem path handling.
- `hashlib` for streaming SHA-256 file checksums.
- Mutagen for reading and editing supported audio metadata formats.
- SQLite for application settings, import-session information, job history, and recovery journals.
- SQLAlchemy or a similarly appropriate database abstraction for optional external database connectivity.
- Pytest for automated testing.
- A modular logging system for application and operation logs.

Optional tools such as FFmpeg/ffprobe or ExifTool may provide additional media inspection capabilities. Treat external executables as optional dependencies, verify their availability, and explain any associated limitations.

Do not introduce unnecessary dependencies or require paid services.

The application should run primarily on Windows 10/11, while its architecture should avoid unnecessary platform-specific assumptions wherever practical.

## 4. APPLICATION ARCHITECTURE

Use a modular architecture with clear separation of responsibilities.

Suggested modules:

- `ui/` — windows, dialogs, tables, and user interaction.
- `core/` — import orchestration and business logic.
- `scanner/` — directory scanning and file classification.
- `metadata/` — metadata extraction, normalization, validation, and writing.
- `rules/` — naming templates, directory templates, and processing rules.
- `organizer/` — file copying, moving, and renaming.
- `duplicates/` — checksums and duplicate detection.
- `jobs/` — batch-processing queues, progress, cancellation, and recovery.
- `database/` — optional external database adapters and field mappings.
- `storage/` — application settings and internal SQLite persistence.
- `logging/` — structured logs and audit history.
- `tests/` — automated tests.

These are suggested responsibilities, not mandatory filenames. Choose an equally clear structure if needed.

Apply separation of concerns, type hints, useful documentation, input validation, and consistent error handling.

Keep filesystem operations independent of the graphical interface so that they can be tested and maintained separately.

Do not place the entire application in one large Python file.

## 5. USER INTERFACE

Create a polished, practical desktop application.

The interface should be intuitive enough for non-programmers while providing the controls necessary to manage a large and detailed archival collection.

Use Bulgarian as the initial interface language, where practical, and structure the localization system so that English can be added later.

Provide the following main sections:

### 5.1 Dashboard

Display useful operational information:

- Number of files scanned.
- Number of files ready for import.
- Number of files requiring attention.
- Number of possible duplicates.
- Number of completed operations.
- Number of failed or pending operations.
- Recent import sessions.

### 5.2 Import Workspace

Allow the user to:

- Select the incoming directory.
- Select the destination archive root.
- Enable or disable recursive directory scanning.
- Choose whether the operation is a move, copy, or metadata-only operation.
- Apply filters based on file extensions.
- Exclude selected directories or filenames.
- Select which metadata fields should be processed.
- Start scanning and view progress.
- Cancel a scan safely.
- Open the resulting list of detected files.

### 5.3 Review and Approval Table

Provide a sortable, filterable table showing the imported files.

Include, where relevant:

- Original filename.
- File extension and detected format.
- File size.
- Extracted title.
- Artist.
- Album.
- Release year or date.
- Track number.
- Disc number.
- Detected edition or release information.
- Proposed new filename.
- Proposed destination path.
- Duplicate status.
- Metadata completeness.
- Confidence or validation status.
- Proposed actions.
- Warnings and errors.

Allow the user to edit metadata directly or open a detailed metadata editor.

Support selecting individual files, selecting multiple files, and applying explicitly configured bulk edits.

Clearly distinguish confirmed values, inferred values, missing values, and values manually entered by the user.

Do not hide warnings or silently invent missing information.

### 5.4 Rules and Settings

Provide an interface for configuring:

- Source and destination directories.
- Filename templates.
- Folder structure templates.
- Supported extensions.
- Duplicate detection behavior.
- Metadata normalization.
- Backup policy.
- Conflict resolution.
- Logging and recovery.
- Optional external database connections.
- Metadata field mappings.
- Import presets.

Persist configuration between sessions.

## 6. DIRECTORY SCANNING AND FILE CLASSIFICATION

The application must scan selected directories and identify the files it can process.

At minimum, support the following categories:

- Audio files.
- Video files.
- Images and artwork.
- PDF documents.
- Other files handled by generic file-management operations.

For the initial version, prioritize comprehensive audio-file processing and reliable generic file organization for the other categories.

For every detected file, collect applicable technical information, including:

- Absolute source path.
- Filename and extension.
- File size.
- Modification timestamp.
- Detected media type.
- Available embedded metadata.
- SHA-256 checksum.
- Relevant validation warnings.

Use streaming algorithms when calculating checksums. Do not load entire large media files into memory merely to hash them.

Handle unreadable files, unsupported formats, symbolic links, inaccessible directories, unusual filenames, and filesystem errors safely.

Do not follow symbolic links automatically without a clearly defined, configurable policy.

Scanning must not rename, move, delete, or rewrite any file.

Keep the graphical interface responsive during lengthy operations. Use appropriate worker threads or task execution mechanisms and provide progress reporting.

## 7. METADATA EXTRACTION AND MANAGEMENT

Metadata processing is a core feature.

### 7.1 Audio Metadata

Read available metadata from supported formats, including:

- MP3.
- FLAC.
- M4A/MP4 audio.
- Ogg Vorbis.
- Opus.
- WAV.
- AIFF.

The extent and reliability of tag support vary by format. Detect unsupported operations and report them instead of silently discarding metadata or converting files.

Support applicable fields such as:

- Title.
- Artist.
- Album artist.
- Album.
- Release year and date.
- Genre.
- Track number and total tracks.
- Disc number and total discs.
- Composer.
- Comment or description.
- Record label.
- Catalog number.
- Barcode.
- Media type.
- Edition information, where supported.
- Embedded artwork, where supported.

Provide extensible handling for project-specific information, such as recording venue, location, tour, concert date, source, and release edition.

Do not assume that all these fields can be stored consistently in every audio format. Maintain a distinction between standard embedded tags and project-specific archival metadata.

Where a requested field cannot be written reliably into the file, offer an appropriate alternative, such as a configurable sidecar file or optional database field.

Do not transcode, recompress, or alter the audio content merely to edit metadata.

### 7.2 Metadata Writing

Allow metadata to be edited:

- Individually.
- In bulk.
- Through configurable rules.
- From reliable metadata already present in the source files.
- From user-supplied structured data, such as CSV, when supported.

Preserve unrelated existing metadata and artwork wherever possible.

Before writing tags, show the proposed changes and provide a clear approval step.

Preserve the original file or create a recoverable backup according to the configured policy. Where practical, write changes to a temporary file, validate the result, and replace the destination only after successful verification.

If metadata writing fails, do not leave the user with an unreported partially written file.

### 7.3 Metadata Accuracy

Never fabricate titles, dates, album editions, track numbers, concert details, or other archival facts.

The application may normalize known information, parse filenames, and infer likely matches, but must clearly identify uncertain values.

External metadata lookup must not be required for the core application.

If online metadata sources are introduced in the future, make them optional, disclose their use, and require review of suggested changes before they are applied.

## 8. CONFIGURABLE RENAMING AND DIRECTORY ORGANIZATION

This is one of the most important parts of the application.

The user must be able to define how files are named and where they are stored.

Do not hardcode one folder structure for the entire archive.

### 8.1 Filename Templates

Support templates built from metadata fields and file properties.

For example:

`{track:02d} - {title}.{ext}`

Possible filename:

`01 - Keep Yourself Alive.flac`

Allow users to define templates for different types of content.

Provide configurable rules for:

- Track-number formatting.
- Disc-number formatting.
- Spaces and punctuation.
- Character replacement.
- Case normalization.
- Unicode normalization.
- Filename length limitations.
- Missing values.
- Optional fields.
- Duplicate filenames.

If a required value is unavailable, do not produce confusing names containing literal placeholders or silently invent a value.

### 8.2 Destination Directory Templates

Allow directory structures such as:

`{artist}/{collection}/{year} - {album}/{disc}`

A hypothetical destination might be:

`D:\QueenArchive\Queen\Studio Albums\1974 - Queen\CD 1\01 - Keep Yourself Alive.flac`

This is an example, not a mandatory archive structure.

The user must be able to configure and change the directory hierarchy without modifying source code.

Support different organizational presets for:

- Studio albums.
- Live albums and concerts.
- Singles.
- Compilations.
- Box sets and deluxe editions.
- Demos and unreleased recordings.
- Interviews and spoken-word recordings.
- Music videos and concerts on video.
- Artwork, booklets, scans, and documentation.
- Other archival materials.

Classification should be based on available metadata and configured rules. If the correct category or destination cannot be determined reliably, flag the item for manual review.

### 8.3 Preview Before Execution

Before any file is renamed or relocated, display:

- Current location.
- Proposed filename.
- Proposed destination directory.
- Proposed final path.
- Planned metadata modifications.
- Possible filename or destination conflicts.

Make the preview understandable for both individual files and large batches.

Never silently overwrite an existing destination file.

## 9. DUPLICATE DETECTION

Implement several levels of duplicate analysis.

### Level 1: Exact Duplicates

Calculate SHA-256 hashes and identify files whose content is byte-for-byte identical.

### Level 2: Potential Duplicates

Compare relevant metadata, filenames, durations, file sizes, and other available characteristics.

Use these comparisons to flag files that may represent the same track or recording but differ in format, mastering, encoding, or metadata.

Do not treat a metadata match as proof that two files are identical.

### Level 3: Optional Advanced Detection

Design the application so that acoustic fingerprinting or other advanced similarity analysis can be added later.

Do not make this functionality a mandatory dependency of the first version.

When duplicates are detected:

- Display the evidence.
- Distinguish exact duplicates from potential matches.
- Allow the user to compare the relevant properties.
- Offer configurable actions, including skip, retain both, or flag for review.

Never automatically delete an original file as part of routine duplicate detection.

## 10. ARTWORK AND ASSOCIATED FILES

Support managing album artwork and related archival assets.

Where technically supported, allow the user to:

- Read embedded artwork.
- Embed selected artwork into supported audio files.
- Export embedded artwork.
- Store external artwork in configurable locations.
- Associate images with the relevant album or release.
- Avoid overwriting existing artwork without approval.

Allow a user-defined convention for artwork filenames, for example `cover.jpg` or `front.png`.

Do not assume every image is an album cover or every audio file belongs to a unique album.

If artwork association is ambiguous, ask for confirmation through the review interface.

## 11. SAFE FILE OPERATIONS

Filesystem operations must be designed with data integrity as a priority.

### 11.1 Dry-Run Mode

Provide a true dry-run mode.

It must produce a preview of all intended actions without changing the source files, destination files, file metadata, or archive directory structure.

The user must explicitly initiate a separate execution step after reviewing the plan.

### 11.2 Execution Modes

Support:

- Move files.
- Copy files.
- Rename files.
- Edit metadata without moving files.
- Organize files without changing embedded metadata.
- Execute selected operations only.

Clearly explain the selected mode before execution.

### 11.3 Collision Handling

Detect destination conflicts before processing.

Possible policies include:

- Skip.
- Ask the user.
- Generate a unique destination name.
- Compare hashes and identify exact duplicates.
- Flag for manual resolution.

Never silently overwrite existing files.

Never allow two planned operations to unintentionally target the same destination.

### 11.4 Verification

After copying, moving, or writing metadata, verify that the resulting file exists and that the relevant integrity checks succeed.

For copies, compare source and destination hashes where appropriate.

Use safe temporary paths and atomic replacement where the operating system and operation permit them.

Account for the difference between moving files on the same filesystem and transferring files across different filesystems.

### 11.5 Failure Recovery

Implement an operation journal.

For every batch, record the planned actions, execution status, source and destination paths, checksums, metadata changes, backups, and errors.

The application should be able to identify incomplete operations after a crash or forced shutdown.

Provide recovery and rollback tools where safe and technically possible.

Never promise a rollback that cannot be performed reliably. If restoration is blocked by an external change or a destination conflict, explain the situation and allow the user to resolve it.

## 12. BATCH PROCESSING AND PERFORMANCE

The application must be designed for large import batches, including hundreds or thousands of files.

Implement:

- Overall progress.
- Progress for the current file.
- Current operation status.
- Success, warning, and error counters.
- Safe cancellation.
- Retry of recoverable failures.
- Pause and resume where practical.
- Persistent operation history.
- Clear summaries after completion.

Do not freeze the GUI while scanning, hashing, reading metadata, or processing files.

Avoid loading an entire media collection into memory.

A failed file should not silently cause unrelated files to be lost or incorrectly processed.

If an operation is cancelled, maintain a consistent state and accurately report which actions have already completed.

## 13. OPTIONAL DATABASE INTEGRATION

Database integration is an important extension, but it must remain separate from the primary file-management functionality.

The target may be an existing Queen project database or another supported local database.

Do not assume that the existing project schema, table names, columns, constraints, or identifier conventions are known.

### 13.1 Database Independence

The core file manager must work without an external database connection.

The application's own SQLite database is intended primarily for its settings, jobs, operation journal, and internal history. It must not silently be treated as the authoritative Queen catalog.

### 13.2 Schema Inspection

When an external database connection is configured:

- Start with read-only inspection.
- Identify the database type and accessible schema.
- Present the discovered tables and columns.
- Allow the user to explicitly map file properties and archival metadata to database fields.
- Validate the proposed mappings.
- Do not invent missing tables or alter the schema automatically.

The integration must support a clear separation between archival entities, releases, tracks, physical or digital media, and individual files whenever the target data model supports those distinctions.

Do not assume that one media file always corresponds to one archival release or one database entity.

### 13.3 Synchronization

After the file-processing stage succeeds, allow the user to preview proposed database inserts and updates.

Support applicable functions such as:

- Registering new files.
- Updating file locations after moves.
- Synchronizing approved metadata.
- Associating files with the correct existing archival entities.
- Detecting possible duplicate database records.
- Reporting files that could not be matched.

Use parameterized SQL and appropriate database transactions.

Database writes must be explicitly enabled and approved by the user.

If synchronization fails after filesystem operations have completed, retain an accurate record of the unsynchronized items and allow a safe retry.

Do not claim that filesystem operations and database transactions form one atomic transaction. Implement appropriate recovery procedures for failures occurring between these stages.

Do not delete existing database records automatically.

Document exactly which operations have and have not been synchronized.

## 14. IMPORT PRESETS AND AUTOMATION RULES

Allow users to save reusable import presets.

Examples:

- Import and organize studio-album tracks.
- Import a concert recording.
- Import a collection of singles.
- Import album artwork and scans.
- Standardize filenames without moving the files.
- Validate a previously organized folder.
- Register files in the external database.

Each preset should define the applicable input assumptions, naming templates, metadata rules, destination structure, conflict behavior, and optional database mappings.

The user must be able to review and modify a preset before executing it.

Do not hardcode Queen-specific catalog information into the application logic. Project-specific information should be represented by editable configuration, mapping rules, or future catalog modules.

## 15. SECURITY AND PRIVACY

The default application must operate locally.

Do not upload files, filenames, metadata, database contents, or library inventories to external services.

Do not introduce cloud processing, telemetry, online metadata searches, or background uploads without an explicit opt-in.

Protect database credentials and avoid writing passwords into logs or configuration files in plain text where a suitable secure alternative is available.

Validate input paths and configuration values.

Prevent path traversal and unsafe destination paths.

Do not execute commands constructed from untrusted filenames.

Do not modify files outside the selected and authorized working directories.

## 16. INTERNAL DATABASE AND RECOVERY DATA

Use the application's internal SQLite database to persist appropriate operational information, including:

- Application settings.
- Saved import presets.
- Import sessions.
- Planned and executed operations.
- Job status.
- File fingerprints where useful.
- Error reports.
- Recovery information.
- Database synchronization status.

Choose a clear internal data model and provide schema migrations for future versions.

Do not confuse this internal database with the external Queen project database.

Avoid retaining unnecessary metadata indefinitely. Provide a reasonable way to clear obsolete operational history without deleting the underlying archive.

## 17. TESTING REQUIREMENTS

Create automated tests for the most important functions.

At minimum, cover:

1. Directory scanning.
2. File classification.
3. Metadata extraction.
4. Metadata modification for supported formats.
5. Filename template rendering.
6. Destination path generation.
7. SHA-256 calculation.
8. Exact duplicate detection.
9. Potential duplicate handling.
10. Filename collision prevention.
11. Path validation.
12. Dry-run behavior.
13. Copy and move operations.
14. Interrupted operations and recovery.
15. Error handling for unreadable files.
16. Database mapping validation.
17. Database synchronization failure and retry.
18. Cancellation of large batches.

Use temporary directories and synthetic test files whenever practical.

Tests must not operate on the user's actual archive.

Include regression tests for every significant defect discovered during development.

Provide a small end-to-end test demonstrating the intended import workflow.

Do not mark the application as ready for production until the critical safety and integrity tests pass.

## 18. MINIMUM VIABLE PRODUCT

Develop the application incrementally.

The first genuinely useful version must include:

- A working desktop interface.
- Configurable source and destination directories.
- Directory scanning.
- Audio-file metadata extraction.
- Generic file classification.
- SHA-256 checksums.
- Exact duplicate detection.
- Editable metadata review.
- Configurable file and folder naming rules.
- Proposed destination paths.
- A true dry-run mode.
- Explicit approval before execution.
- Safe file copying, moving, and renaming.
- Supported audio metadata writing.
- Collision prevention.
- An operation log and basic recovery mechanism.
- Internal SQLite persistence.
- Automated tests.
- Clear installation and usage instructions.

Advanced acoustic matching, extensive online metadata lookup, and complex external database integration may be delivered in later phases.

Do not sacrifice the safety of file operations to deliver more features quickly.

## 19. PROJECT DELIVERABLES

Provide the following deliverables.

### Application

A working, runnable application with the actual source code organized into appropriate modules.

### Installation

A complete dependency specification and step-by-step installation instructions for Windows.

Include a launcher or simple run command.

Where supported by the environment, provide instructions for building a standalone executable.

### Documentation

Create a README explaining:

- The purpose of the application.
- Supported features.
- Installation.
- First-time configuration.
- Source and destination directory setup.
- Naming templates.
- Metadata processing.
- Duplicate handling.
- Safe import procedure.
- Recovery and troubleshooting.
- Known limitations.

### Configuration

Provide sample configuration files and sensible defaults.

Include at least one example naming template and destination-folder template. Clearly indicate that the user must adapt these examples to the actual Queen archive structure.

### Testing

Provide the test suite and the results of tests actually executed.

Document any tests that could not be run.

### Development Roadmap

Identify the features implemented, the features partially implemented, and the features deferred to later phases.

Do not describe a placeholder or nonfunctional UI element as a completed feature.

## 20. DEVELOPMENT WORKFLOW

Use the following implementation sequence.

**Phase 1 — Architecture and core models**

Define the data models, module boundaries, internal persistence, configuration, and safe operation model.

**Phase 2 — Scanning and metadata extraction**

Implement directory scanning, file classification, checksums, audio metadata extraction, and validation.

**Phase 3 — Rules and preview**

Implement filename templates, directory templates, review tables, editable metadata, dry runs, and destination-conflict checks.

**Phase 4 — Safe filesystem operations**

Implement copying, moving, renaming, metadata writing, verification, operation journaling, and recovery procedures.

**Phase 5 — Desktop interface**

Complete the user workflows and connect the interface to the core services without blocking the GUI.

**Phase 6 — Optional database integration**

Implement schema inspection, field mapping, previewable synchronization, transaction handling, and retry procedures.

**Phase 7 — Testing and delivery**

Execute the test suite, fix defects, verify installation instructions, and document limitations.

At each phase, deliver functioning code rather than architecture documents alone.

If your environment supports incremental execution, test each phase before proceeding.

If a design decision is unclear, choose the safest configurable default and document the assumption. Do not block implementation on questions that can be resolved later through settings.

## 21. ACCEPTANCE CRITERIA

The application should be considered successful when the following workflow can be completed reliably.

A user places a batch of audio files with mixed filenames and available metadata into an import directory.

The application scans the batch, extracts metadata, calculates checksums, identifies exact duplicates, highlights ambiguous records, and proposes normalized filenames and destination folders.

The user can correct metadata, modify the proposed paths, and preview every planned operation.

Nothing changes during scanning or dry-run preview.

After explicit approval, the application performs the selected file operations, writes supported metadata safely, verifies the results, reports failures, and saves an accurate operation history.

The user can restart the application and inspect the outcome of the completed import session.

The same application remains usable without an external Queen database. When a database is configured, the user can separately review and approve the proposed synchronization.

The process must not silently overwrite existing files, delete originals, fabricate archival facts, or modify an unknown database schema.

## 22. FINAL INSTRUCTIONS

Start by examining the available development environment and identifying any actual limitations.

Then provide a concise architecture overview, followed by implementation of the application.

If you have access to a filesystem and terminal, create the actual project files, run the tests, and correct any issues you can reproduce.

If only text output is available, provide a coherent, complete project implementation in clearly identified files rather than disconnected snippets, and state any parts that require execution or verification.

Prioritize a safe, functioning file-management core over a superficially impressive interface.

The final deliverable must be a practical application that saves time when organizing a large Queen archive, while remaining flexible enough to manage other archival collections in the future.