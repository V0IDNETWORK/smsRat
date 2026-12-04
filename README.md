# Mobile Backup

A minimal, open-source Android app that creates a **local, single-file backup** of your
contacts, call history, and SMS messages — entirely on-device, with no cloud, no
accounts, and no network calls of any kind.

There is no designed UI. The app is a thin, headless backend: the only screens that
ever appear are Android's own system dialogs (permission prompts and the folder picker),
which the OS requires and no app can bypass, plus one plain native status dialog on
later launches. All runtime text (Toasts, the status dialog) is Persian.

> **Status:** Phase 1 / MVP. See [Limitations](#limitations) and [Future Plans](#future-plans).

---

## Project Purpose

Mobile Backup exists to answer one narrow question well: *"Can I get a plain, inspectable,
local backup of my contacts, calls, and texts without handing them to a cloud service?"*

It is **not** a spyware, monitoring, or surveillance tool. It has no remote server, no
account system, no analytics, and no hidden behavior. Everything it reads is gated
behind a permission the user explicitly granted, and the app never hides its icon or
runs anything the device owner can't see or stop. If a permission is missing or
revoked, the app reports that plainly instead of trying to work around it.

This also means the app deliberately does **not**: upload backups anywhere (Telegram or
otherwise), accept remote commands, hide its storage location from the device owner, or
require an internet connection to be usable. Any of those would turn a local backup
tool into a remote-control/exfiltration tool, which is out of scope for this project by
design, not by oversight.

## Features

- No custom UI. First launch walks through: a connectivity notice (Toast) → permission
  prompts, one at a time with a stated reason (Toast) before each system dialog → the
  Storage Access Framework folder picker → one immediate backup → background scheduling
  is armed, then the app closes.
- Reads Contacts, Call History, and SMS — only for data types whose permission was
  granted.
- Collects general device metadata (manufacturer, model, Android/SDK version, CPU ABI,
  RAM/storage if available, app version, timestamp) using public Android APIs only. No
  IMEI, phone number, Android ID, or advertising ID is ever read.
- Packages everything into **exactly one** `.zip` file per run — nothing else is left
  behind in your chosen folder, and as soon as a new backup is written successfully,
  every older `backup_*.zip` file in that folder is deleted. Only the latest backup is
  ever kept on disk.
- The exact file name of the latest backup is always visible — in the setup-complete
  Toast, the "Run Now" result Toast, and the status dialog (`آخرین فایل`) — so you always
  know exactly what the newest file is called and where it lives.
- You choose the backup folder yourself; nothing is written anywhere without that
  explicit selection.
- Runs on a schedule in the background via WorkManager (fixed at 10 hours for this
  headless build — see [Limitations](#limitations)). This keeps running whether the app
  is open, closed, or swiped away from Recents — WorkManager schedules against the
  system, not the app process.
- Never gates its own usability on internet connectivity. The connectivity Toast shown
  at first launch is informational only; this is a local-only tool and works fully
  offline, so it never refuses to run or blocks access just because the device has no
  network — see [Project Purpose](#project-purpose).
- Scheduling survives a device reboot.
- Opening the app again after setup shows one native `AlertDialog` (no custom layout)
  with backup location, interval, scheduling state, last backup time/status, and live
  permission grants — with **Run Now** and **Stop/Resume Scheduling** actions. This is
  the one interactive surface kept on purpose: without it there would be no way for the
  device owner to see or stop what's running in the background, which is what separates
  this from spyware.
- No foreground service, no polling loop, no wake locks beyond what WorkManager itself
  briefly holds while a backup runs.

## Architecture

```
MainActivity  (no layouts, no Compose — sequences system dialogs only)
   ↓
BackupManager  ──────────────►  BackupPreferences (DataStore: settings + last status)
   ↓
Data Readers (ContactReader, CallLogReader, SmsReader, DeviceInfoReader)
   ↓
BackupWriter  (builds the single .zip archive, writes it via SAF)

worker/BackupScheduler + worker/BackupWorker   — periodic execution via WorkManager
receiver/BootCompletedReceiver                 — re-arms scheduling after reboot
```

- **MainActivity** — the only Activity in the app, and not a "UI" in the design sense:
  no XML layouts, no Compose, no custom views. It exists solely because Android requires
  an Activity to show two categories of system dialog this app can't function without —
  runtime permission prompts and the SAF folder picker. Everything else it shows is a
  `Toast` (first run) or one native `AlertDialog` (status/control on later runs).
- **BackupManager** — orchestrates one backup run: checks the location, checks each
  permission, reads whatever is available, gathers device metadata, hands it to
  `BackupWriter`, and records the outcome. Never throws; every failure path is captured
  as a reported status instead of a crash.
- **Data Readers** — one small class per data source, each reading through the standard
  Android `ContentResolver` / `ContactsContract` / `CallLog` / `Telephony` APIs.
- **BackupWriter** — builds the ZIP archive in the app's private cache directory first,
  copies it as a single file into the user-selected SAF folder, then deletes the private
  temp file. This is what guarantees exactly one physical file appears in your chosen
  location per run.
- **BackupWorker / BackupScheduler** — a `CoroutineWorker` that runs one backup and exits;
  `WorkManager` owns the periodic scheduling (`enqueueUniquePeriodicWork`), with no custom
  constraints — backups do not require network connectivity.
- **BootCompletedReceiver** — on `BOOT_COMPLETED`, re-enqueues the periodic work if Setup
  was already completed and scheduling was active. This is idempotent and defensive;
  WorkManager generally re-arms its own jobs after a reboot on its own.

## Required Permissions

| Permission | Why |
|---|---|
| `READ_CONTACTS` | Include contacts in the local backup |
| `READ_CALL_LOG` | Include call history in the local backup |
| `READ_SMS` | Include message history in the local backup |
| `ACCESS_NETWORK_STATE` | Read-only connectivity check, shown once before Setup for transparency. No network request is ever made. |
| `RECEIVE_BOOT_COMPLETED` | Re-arm background scheduling after a device reboot |

Nothing else is requested. Each of the three data permissions is asked for individually,
with a short, specific reason shown (as a Persian Toast) immediately before the system
prompt. A denial is never retried or worked around — the backup simply omits that data
type and reports it in the status message (e.g. `ناموفق — دسترسی پیامک‌ها داده نشده است`).

## Privacy Model

- **Local only.** Every backup is written to a folder you choose on your own device.
- **No network calls.** No server, no API, no Firebase, no Telegram, no analytics SDK.
  `ACCESS_NETWORK_STATE` is used only to display a one-time informational message; it
  cannot send or receive data.
- **No hidden or stealth behavior.** The app never hides its icon and never runs a
  persistent foreground presence. Opening it always shows current settings and the
  outcome of the last run.
- **`android:allowBackup="false"`** — Android's own automatic cloud backup/restore
  mechanism is disabled for this app, so its own private data (settings, cache) is never
  swept into a device-transfer or cloud backup either.
- **User-controlled scheduling.** You can stop background backups at any time from the
  status dialog; nothing continues to run once stopped.

## Backup Format

Each run produces one ZIP-based archive:

```
backup_2026-08-23_08-00.zip
│
├── metadata.json        — app version, backup timestamp, device info
├── contacts.json         — { count, contacts: [{ display_name, phone_numbers[] }] }
├── call_history.json     — { count, calls: [{ number, cached_name, type, date_epoch_millis, duration_seconds }] }
└── sms.json              — { count, messages: [{ address, body, date_epoch_millis, type }] }
```

The file name uses the device's local time and is always the exact name shown in the
status dialog and setup/backup Toasts. Only the single most recent archive is ever kept
on disk — every run deletes the previous one after the new one is written successfully.
The format is intentionally simple and plain-text (JSON inside a standard ZIP) so it's
easy to inspect, diff, or parse — open it with any archive tool, no renaming needed.

## Limitations

This is a Phase 1 MVP by design. It intentionally does **not** include:

- Any designed UI — see [Project Purpose](#project-purpose) for why an Activity still
  exists at all
- A backup-interval picker — the interval is fixed to 10 hours at build time
  (`BackupSettings.DEFAULT_INTERVAL_HOURS`); change the constant and rebuild if you want
  a different value
- Cloud backup, remote upload, or sync of any kind
- Account system or authentication
- Encryption of the backup archive
- Compression tuning beyond the default ZIP level
- Incremental or deduplicated backups (each run writes a fresh, complete file)
- A web dashboard or companion server
- Restore functionality (Phase 1 is backup-only)

## Android Compatibility

- `minSdk 26` (Android 8.0), `targetSdk 34`.
- Newer Android versions are prioritized; background-execution and permission rules
  introduced in Android 10–14 are respected — this app uses only standard `WorkManager`
  scheduling and SAF, never a background service or exact-alarm workaround.
- `WorkManager` does not guarantee execution at an exact minute; this is expected and
  acceptable for a periodic backup, not a real-time scheduler.
- If the user Force Stops the app from system Settings, Android clears its scheduled
  work; scheduling only resumes once the app is opened again. This is standard Android
  behavior, not something this app can override.

## Build Instructions

### Option A — With Android Studio

1. Open the project root in **Android Studio** (Koala or newer recommended). It will
   generate the missing wrapper files (`gradlew`, `gradlew.bat`, `gradle-wrapper.jar`)
   and sync dependencies automatically on first open.
   - Alternatively, from the command line, run `gradle wrapper` once inside the project
     root (requires a local Gradle install) to generate those files before using
     `./gradlew`. `gradle/wrapper/gradle-wrapper.properties` is already included and
     pins Gradle 8.7, matching Android Gradle Plugin 8.5.0.
2. Build a debug APK:
   ```
   ./gradlew assembleDebug
   ```
3. Install it on a connected device or emulator:
   ```
   ./gradlew installDebug
   ```

### Option B — Without Android Studio (`build_apk.py`)

For anyone who doesn't have Android Studio installed, `build_apk.py` (in the project
root) builds the APK on its own. It requires only Python 3.8+ and a JDK 17+ — it
downloads and caches Gradle and the Android SDK command-line tools itself (into
`~/.mobilebackup-build-tools` by default), so no other manual setup is needed.

```
python build_apk.py
```

The finished APK is copied to `dist/app-debug.apk` next to the script. Useful options:

| Flag | Purpose |
|---|---|
| `--build-type release` | Build a release APK instead of debug (produced **unsigned** — no signing config is set up in this project, so it can't be installed until you sign it yourself) |
| `--sdk-dir <path>` | Point at an Android SDK you already have instead of downloading one |
| `--cmdline-tools-url <url>` | Override the Android SDK command-line tools download link, in case the built-in default has gone stale — get a current one from https://developer.android.com/studio#command-tools |
| `--skip-sdk-packages` | Skip the `sdkmanager` license/package step if your SDK is already fully set up |
| `--tools-dir <path>` / `--output-dir <path>` | Change where downloaded tools are cached / where the final APK is copied |

Run `python build_apk.py --help` for the full list. All of its console output is in
Persian, matching the app itself.

No API keys, secrets, or backend configuration are required — the project builds and
runs standalone. There is no Compose or UI-toolkit dependency in `app/build.gradle.kts`.

## Testing

1. Launch the app. It shows a Toast about connectivity, then requests each permission in
   turn — grant (or deny, to test the failure path) when prompted.
2. Pick any folder in the SAF picker — a fresh, empty folder makes it easy to confirm
   only one file appears after each run.
3. The app runs one backup immediately, arms the periodic schedule, and closes.
4. Open the app again to see the status dialog. Use **Run Now** to trigger additional
   runs on demand without waiting for the schedule, and confirm:
   - exactly one `.zip` file exists in the chosen folder after each run — the previous
     one should be gone,
   - the status dialog's "آخرین فایل" line matches that file's exact name,
   - **Status** reads `موفق`, or a specific `ناموفق — …` reason if you denied a
     permission,
   - **Stop Scheduling** cancels the periodic `WorkManager` job (verify via
     `adb shell dumpsys jobscheduler` or Android Studio's Background Task Inspector).
5. To test reboot recovery, reboot the device/emulator and confirm the periodic work is
   re-registered (Background Task Inspector, after boot completes).

## Future Plans

- Restore flow (reading a `.zip` file back into the device, where the target data
  type supports it)
- Optional client-side encryption of the archive
- Optional compression-level tuning
- Backup history / retention controls
- A configurable interval, if a future phase decides a picker is worth the added surface

## License

MIT — see [LICENSE](LICENSE).
