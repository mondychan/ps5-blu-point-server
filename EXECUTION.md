# Offline Python runs

Select a Python file under **Projects**. Enter arguments as a JSON list of strings, for example `["input.csv", "two words"]`. Enter environment overrides as a JSON object of strings, for example `{"FORMAT":"text"}`. The defaults are empty. Use ASCII identifier names. HOME and TMPDIR are reserved. Avoid secrets. Scripts can print any input into retained logs.

Choose the timeout and press **Run**. The manager starts its own Python version with the ZIP root as working directory. Imported project modules can come from the script directory or project root. Installed packages use the project's private site directory. stdin is closed. Read bundled data with relative paths and use Python's tempfile module for scratch files. Emit results through stdout and diagnostics through stderr. Original files remain read-only.

**Run history** shows the latest 100 executions. Choose an entry to view its ID, process ID, time, duration, status, exit code and output. The open run polls about every 700 ms. **Refresh output** reloads results. **Stop** terminates the active process group immediately. Negative exit codes indicate signals on Linux. **Clear history** removes results while idle and keeps the activity audit.

One worker slot is shared with the self-test. A busy worker rejects new starts and project mutations with HTTP 409. Accepted runs move from queued through starting and running to completed, failed, cancelled or timed_out. Startup marks unfinished snapshots interrupted. Jobs never resume automatically. A crash can lose the last partial output since the preceding checkpoint.

## Limits and compatibility

The child uses the service account and a separate process group. Linux Landlock ABI 3 or newer and libseccomp are mandatory. A syscall allowlist blocks network sockets, process and thread creation, external commands and interprocess signalling. Isolation is installed before project imports. The parent enforces wall time and kills the group on cancellation. A parent-death signal covers unexpected manager termination. See [security limits](SECURITY.md#offline-execution).

Each run gets a 192 MiB virtual address limit, 48 file descriptors, a 4 MiB individual file limit, no core dumps and a private temporary directory in /dev/shm. The first 32 KiB per stream are retained by default. Additional output is drained and discarded. [Timeout and capture limits](CONFIGURATION.md#project-limits) are configurable.

## Authenticated API

POST `/api/projects/{id}/run` accepts up to 64 arguments and 32 environment variables within a 4096-byte request. A 202 response contains a queued snapshot.

```json
{"script":"src/report.py","args":["input.csv"],"env":{"FORMAT":"text"},"timeout":10}
```

GET `/api/runs` returns summaries, newest first. Poll GET `/api/runs/{id}` for both streams and truncation flags. POST `/api/runs/{id}/cancel` stops the job. DELETE `/api/runs/history` clears results. Send an empty JSON object with cancel and clear. All writes use the dashboard's same-origin and CSRF checks.
