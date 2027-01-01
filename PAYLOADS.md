# Private ELF archive

Use File archive to upload locally owned .elf files, inspect their size and SHA-256 prefix, or delete individual names. Hover over a prefix for the complete digest. The dashboard supports storage only. There are no enable switches, execution ordering, timing controls, device transfers or execution endpoints.

- Maximum 8 MiB per file, 128 names and 32 MiB total logical size.
- Names start with an ASCII letter or digit, followed by up to 99 ASCII letters, digits, dots, underscores or hyphens and a lowercase .elf suffix. Names must be unique.
- The server checks ELF magic, class, byte order, version, header size, object type, machine presence and table bounds. Structural checks cannot establish safety or compatibility.
- Files are written under /data/payloads using SHA-256 names. Identical bytes share storage. Deleting the last reference removes the blob. Leave this directory exclusively under manager control.

Download backup exports a versioned JSON file containing settings, names, sizes, SHA-256 digests and base64 blobs. Treat this file as sensitive. It excludes passwords, sessions, logs and upstream pins. Restore replaces the complete archive and settings. Save a current copy first. Only use trusted backups. A checksum detects corruption and provides no proof of origin.

Restore rejects inputs over 48 MiB, validates metadata and checks every file before replacing database records. Unreferenced content is cleaned at startup. Keep additional free space for staged blobs. Use a stopped-volume snapshot for disaster recovery.

## Validation and recovery

Version 0.2.0 also checks program and section file extents, load segment sizes and overlapping header tables. The inventory shows 32/64-bit class, byte order and the declared machine (or its numeric identifier). A missing file, invalid basic header, symlink or size mismatch is flagged in the dashboard. The list uses a lightweight presence check. Downloading a backup performs a full digest check and fails with HTTP 409 on missing or corrupt content.

Restore a trusted complete backup or remove the damaged record and upload a known-good copy. The stricter parser may reject older malformed files during restore. Preserve a cold volume copy before upgrading.
