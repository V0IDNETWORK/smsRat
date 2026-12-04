#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
MR369 — Android Configuration Studio
=====================================

A premium, single-file desktop GUI application (PySide6) for creating and
editing an Android project's `app_config.json` file:

    {
        "worker_url": "...",
        "allowed_chat_id": "..."
    }

Design language: black / charcoal / red, glass-panel cards, subtle glow
and micro-interactions — built to feel like premium developer / Web3
infrastructure tooling rather than a default Tk/Qt form.

This file is intentionally organised into clearly separated classes even
though everything lives in one module, per the project's single-file
requirement:

    Colors              - central color palette
    ConfigError         - domain-specific exception
    ConfigManager       - all app_config.json I/O + validation, no UI code
    PulsingDot          - small animated status dot
    GlowShadow          - helper to attach an animated drop-shadow to a widget
    AnimatedButton      - premium hover/glow QPushButton
    FieldInput          - styled QLineEdit with animated focus glow
    FieldCard           - a labeled glass-panel input card with error state
    JsonHighlighter     - lightweight JSON syntax highlighter
    CodeEditor          - read-only JSON preview with gutter line numbers
    LogoWidget          - brand logo with graceful image fallback
    BackgroundCanvas    - painted gradient + grid backdrop
    MainWindow          - application shell, layout & interaction logic
    main()              - entry point

Run:
    pip install PySide6
    python mr369_configurator.py

No network access, no telemetry, no analytics — purely local file editing.
"""

import os
import re
import sys
import json
import shutil
import zipfile
import subprocess
import traceback
from string import Template
from urllib.parse import urlparse

from PySide6.QtCore import (
    Qt, QTimer, QSize, QRect, QPoint, QUrl, QPropertyAnimation, QEasingCurve,
    QSequentialAnimationGroup, Property,
)
from PySide6.QtGui import (
    QColor, QFont, QPainter, QPen, QLinearGradient, QIcon, QPixmap,
    QSyntaxHighlighter, QTextCharFormat, QTextCursor, QDesktopServices,
)
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QLabel, QLineEdit, QPushButton, QFileDialog, QMessageBox,
    QGraphicsDropShadowEffect, QGraphicsOpacityEffect, QPlainTextEdit,
    QFrame, QSizePolicy, QScrollArea, QCheckBox,
)


# ---------------------------------------------------------------------------
# Palette
# ---------------------------------------------------------------------------

class Colors:
    """Central color palette. Change values here to re-theme the app."""
    BG = "#050505"
    BG_SECONDARY = "#0B0B0B"
    PANEL = "#101010"
    PANEL_HOVER = "#161616"
    BORDER = "#242424"
    BORDER_LIGHT = "#2E2E2E"

    RED_PRIMARY = "#FF1744"
    RED_BRIGHT = "#FF2D55"
    RED_DARK = "#7A0018"
    RED_SOFT = "#3D0A16"

    TEXT = "#F5F5F5"
    TEXT_SECONDARY = "#9A9A9A"
    TEXT_MUTED = "#5C5C5C"

    SUCCESS = "#00E676"
    WARNING = "#FFB300"
    ERROR = "#FF3B3B"


# ---------------------------------------------------------------------------
# Assets (future logo / icon support)
# ---------------------------------------------------------------------------

def _app_dir():
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))


ASSETS_DIR = os.path.join(_app_dir(), "assets")
LOGO_PATH = os.path.join(ASSETS_DIR, "logo.png")
ICON_PATH = os.path.join(ASSETS_DIR, "icon.png")

DEFAULT_CONFIG_FILENAME = "app_config.json"


# ---------------------------------------------------------------------------
# Config domain logic (no Qt / UI dependencies)
# ---------------------------------------------------------------------------

class ConfigError(Exception):
    """Raised for any recoverable configuration read/write problem."""


class ConfigManager:
    """Owns app_config.json parsing, validation and atomic saving.

    Supports two interchangeable sources, auto-detected by file extension:

    - A plain ``app_config.json`` file on disk.
    - An already-built Android ``.apk`` (itself a ZIP archive). In that
      case the manager reads/writes the ``assets/app_config.json`` entry
      inside the archive in place, leaving every other entry byte-for-byte
      untouched. Note this only *edits* an existing APK — it cannot
      create one from nothing, since a valid APK needs a manifest, dex
      code, etc. that this tool has no part in producing.

    Editing an APK's contents invalidates its existing signature; the
    caller (MainWindow) is responsible for warning the user that the APK
    must be zipaligned and re-signed before it can be installed.
    """

    REQUIRED_KEYS = ("worker_url", "allowed_chat_id")
    APK_INTERNAL_PATH = "assets/app_config.json"
    APK_EXTENSIONS = (".apk",)

    def __init__(self):
        self.current_path = None
        self.data = {"worker_url": "", "allowed_chat_id": ""}
        self.source_kind = "json"       # "json" or "apk"
        self.apk_entry_existed = True   # whether the entry pre-existed in the apk

    @classmethod
    def is_apk_path(cls, path: str) -> bool:
        return os.path.splitext(path)[1].lower() in cls.APK_EXTENSIONS

    # -- validation ---------------------------------------------------

    @staticmethod
    def validate_worker_url(value: str):
        value = (value or "").strip()
        if not value:
            return False, "Worker URL is required."
        if len(value) > 2048:
            return False, "Worker URL is too long."
        try:
            parsed = urlparse(value)
        except ValueError:
            return False, "Worker URL could not be parsed."
        if parsed.scheme not in ("http", "https"):
            return False, "Worker URL must start with http:// or https://"
        if not parsed.netloc:
            return False, "Worker URL is missing a valid host."
        host = parsed.hostname or ""
        if not re.match(r"^[a-zA-Z0-9](?:[a-zA-Z0-9\-\.]*[a-zA-Z0-9])?$", host):
            return False, "Worker URL host looks invalid."
        if " " in value:
            return False, "Worker URL must not contain spaces."
        return True, ""

    @staticmethod
    def validate_chat_id(value: str):
        value = (value or "").strip()
        if not value:
            return False, "Allowed Chat ID is required."
        if len(value) > 128:
            return False, "Allowed Chat ID is too long."
        # Telegram-style numeric IDs (optionally negative for group/channel
        # chats) or @usernames / handle-like identifiers are both accepted.
        # Always kept and stored as a plain string, never coerced to int.
        if not re.match(r"^-?[A-Za-z0-9_@]+$", value):
            return False, "Allowed Chat ID contains unsupported characters."
        return True, ""

    # -- public I/O: dispatches to json/apk backend by extension ---------

    def load(self, path: str) -> dict:
        if self.is_apk_path(path):
            return self._load_from_apk(path)
        return self._load_from_json(path)

    def save(self, path: str, worker_url: str, chat_id: str) -> dict:
        if self.is_apk_path(path):
            return self._save_to_apk(path, worker_url, chat_id)
        return self._save_to_json(path, worker_url, chat_id)

    # -- plain app_config.json backend -----------------------------------

    def _load_from_json(self, path: str) -> dict:
        try:
            with open(path, "r", encoding="utf-8") as fh:
                raw = json.load(fh)
        except json.JSONDecodeError as exc:
            raise ConfigError(f"This file is not valid JSON.\n\nDetails: {exc}") from exc
        except FileNotFoundError as exc:
            raise ConfigError("The selected file could not be found.") from exc
        except PermissionError as exc:
            raise ConfigError("Permission denied while reading this file.") from exc
        except UnicodeDecodeError as exc:
            raise ConfigError("The file has an unsupported text encoding (expected UTF-8).") from exc
        except OSError as exc:
            raise ConfigError(f"Could not read the file.\n\nDetails: {exc}") from exc

        if not isinstance(raw, dict):
            raise ConfigError("The root of the JSON file must be an object (e.g. { ... }).")

        worker_url, chat_id = self._coerce_fields(raw)
        self.data = {"worker_url": worker_url, "allowed_chat_id": chat_id}
        self.current_path = path
        self.source_kind = "json"
        return dict(self.data)

    def _save_to_json(self, path: str, worker_url: str, chat_id: str) -> dict:
        payload = {
            "worker_url": (worker_url or "").strip(),
            "allowed_chat_id": (chat_id or "").strip(),
        }
        tmp_path = f"{path}.tmp"
        try:
            with open(tmp_path, "w", encoding="utf-8") as fh:
                json.dump(payload, fh, indent=2, ensure_ascii=False)
                fh.write("\n")
            os.replace(tmp_path, path)  # atomic on POSIX & Windows
        except PermissionError as exc:
            self._cleanup_tmp(tmp_path)
            raise ConfigError("Permission denied while saving this file.") from exc
        except OSError as exc:
            self._cleanup_tmp(tmp_path)
            raise ConfigError(f"Could not save the file.\n\nDetails: {exc}") from exc

        self.data = payload
        self.current_path = path
        self.source_kind = "json"
        return dict(payload)

    # -- APK backend: edits assets/app_config.json inside the zip --------

    def _load_from_apk(self, path: str) -> dict:
        try:
            with zipfile.ZipFile(path, "r") as zf:
                names = set(zf.namelist())
                if self.APK_INTERNAL_PATH not in names:
                    self.data = {"worker_url": "", "allowed_chat_id": ""}
                    self.current_path = path
                    self.source_kind = "apk"
                    self.apk_entry_existed = False
                    return dict(self.data)
                raw_bytes = zf.read(self.APK_INTERNAL_PATH)
        except zipfile.BadZipFile as exc:
            raise ConfigError("This does not look like a valid APK/ZIP file.") from exc
        except FileNotFoundError as exc:
            raise ConfigError("The selected APK could not be found.") from exc
        except PermissionError as exc:
            raise ConfigError("Permission denied while reading this APK.") from exc
        except OSError as exc:
            raise ConfigError(f"Could not read the APK.\n\nDetails: {exc}") from exc

        try:
            raw = json.loads(raw_bytes.decode("utf-8"))
        except json.JSONDecodeError as exc:
            raise ConfigError(
                f"{self.APK_INTERNAL_PATH} inside this APK is not valid JSON.\n\nDetails: {exc}"
            ) from exc
        except UnicodeDecodeError as exc:
            raise ConfigError(
                f"{self.APK_INTERNAL_PATH} inside this APK has an unsupported text encoding."
            ) from exc

        if not isinstance(raw, dict):
            raise ConfigError(f"{self.APK_INTERNAL_PATH} inside this APK must be a JSON object.")

        worker_url, chat_id = self._coerce_fields(raw)
        self.data = {"worker_url": worker_url, "allowed_chat_id": chat_id}
        self.current_path = path
        self.source_kind = "apk"
        self.apk_entry_existed = True
        return dict(self.data)

    def _save_to_apk(self, path: str, worker_url: str, chat_id: str) -> dict:
        payload = {
            "worker_url": (worker_url or "").strip(),
            "allowed_chat_id": (chat_id or "").strip(),
        }
        payload_bytes = (json.dumps(payload, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
        tmp_path = f"{path}.tmp"
        entry_written = False
        try:
            with zipfile.ZipFile(path, "r") as zin:
                infos = zin.infolist()
                with zipfile.ZipFile(tmp_path, "w", zipfile.ZIP_DEFLATED) as zout:
                    for info in infos:
                        data = zin.read(info.filename)
                        if info.filename == self.APK_INTERNAL_PATH:
                            zout.writestr(info, payload_bytes)
                            entry_written = True
                        else:
                            zout.writestr(info, data)
                    if not entry_written:
                        zout.writestr(self.APK_INTERNAL_PATH, payload_bytes)
            os.replace(tmp_path, path)
        except zipfile.BadZipFile as exc:
            self._cleanup_tmp(tmp_path)
            raise ConfigError("This does not look like a valid APK/ZIP file.") from exc
        except FileNotFoundError as exc:
            self._cleanup_tmp(tmp_path)
            raise ConfigError(
                "That APK does not exist yet. MR369 can only edit the config "
                "inside an APK that has already been built — pick an existing .apk file."
            ) from exc
        except PermissionError as exc:
            self._cleanup_tmp(tmp_path)
            raise ConfigError("Permission denied while saving this APK.") from exc
        except OSError as exc:
            self._cleanup_tmp(tmp_path)
            raise ConfigError(f"Could not save the APK.\n\nDetails: {exc}") from exc

        self.data = payload
        self.current_path = path
        self.source_kind = "apk"
        self.apk_entry_existed = True
        return dict(payload)

    # -- APK export: builds a NEW apk, never touches the source apk ------

    def export_apk(self, source_path: str, dest_path: str, worker_url: str, chat_id: str):
        """Builds a brand-new APK at ``dest_path`` from ``source_path`` with
        the config replaced. ``source_path`` is opened strictly read-only
        and is never written to, renamed, or otherwise touched. Writes to a
        ``.tmp`` file next to ``dest_path`` first and only replaces
        ``dest_path`` once the archive is fully and successfully written,
        so a failure never leaves a half-built file at the destination
        name. Raises ConfigError on any failure.

        IMPORTANT: any JAR/APK v1 signature files under META-INF/ (MANIFEST.MF,
        *.SF, *.RSA/.DSA/.EC) are dropped rather than copied verbatim. Once
        a file inside the archive changes, those signature files reference
        stale digests that no longer match — carrying them over produces an
        archive Android's installer flags as corrupt ("There was a problem
        parsing the package") rather than one it correctly recognizes as
        simply unsigned. This is on top of the fact that the v2/v3 APK
        Signing Block (a structure outside the standard ZIP central
        directory) is never present in what zipfile can read or write in
        the first place — this method cannot preserve it, only the
        ApkSigner.sign() step can add a fresh, valid one.

        Returns (payload: dict, stripped_entries: list[str]) — the second
        element is exactly which entries were dropped for the reason above,
        used afterwards by check_structure() to verify nothing else went
        missing.
        """
        payload = {
            "worker_url": (worker_url or "").strip(),
            "allowed_chat_id": (chat_id or "").strip(),
        }
        payload_bytes = (json.dumps(payload, indent=2, ensure_ascii=False) + "\n").encode("utf-8")

        if os.path.normcase(os.path.abspath(dest_path)) == os.path.normcase(os.path.abspath(source_path)):
            raise ConfigError(
                "The export destination must be different from the original APK. "
                "The original file is never modified."
            )

        tmp_path = f"{dest_path}.tmp"
        entry_written = False
        stripped_entries = []
        try:
            with zipfile.ZipFile(source_path, "r") as zin:
                infos = zin.infolist()
                with zipfile.ZipFile(tmp_path, "w", zipfile.ZIP_DEFLATED) as zout:
                    for info in infos:
                        if self._is_stale_signature_entry(info.filename):
                            stripped_entries.append(info.filename)
                            continue
                        data = zin.read(info.filename)
                        if info.filename == self.APK_INTERNAL_PATH:
                            zout.writestr(info, payload_bytes)
                            entry_written = True
                        else:
                            zout.writestr(info, data)
                    if not entry_written:
                        zout.writestr(self.APK_INTERNAL_PATH, payload_bytes)
            os.replace(tmp_path, dest_path)
        except zipfile.BadZipFile as exc:
            self._cleanup_tmp(tmp_path)
            raise ConfigError("The original file does not look like a valid APK/ZIP file.") from exc
        except FileNotFoundError as exc:
            self._cleanup_tmp(tmp_path)
            raise ConfigError("The original APK could not be found.") from exc
        except PermissionError as exc:
            self._cleanup_tmp(tmp_path)
            raise ConfigError("Permission denied while writing the export file.") from exc
        except OSError as exc:
            self._cleanup_tmp(tmp_path)
            raise ConfigError(f"Could not write the export file.\n\nDetails: {exc}") from exc

        return payload, stripped_entries

    @staticmethod
    def _is_stale_signature_entry(filename: str) -> bool:
        """True for JAR/APK v1 signing files under META-INF/ whose digests
        are guaranteed to go stale the moment any other entry's content
        changes (MANIFEST.MF, and the per-signer .SF/.RSA/.DSA/.EC files).
        Deliberately narrow — does NOT match legitimate non-signature
        META-INF content some libraries rely on at runtime (e.g.
        META-INF/services/*, META-INF/*.kotlin_module, version files)."""
        upper = filename.upper()
        if not upper.startswith("META-INF/"):
            return False
        if upper == "META-INF/MANIFEST.MF":
            return True
        return upper.endswith((".SF", ".RSA", ".DSA", ".EC"))

    def check_structure(self, source_path: str, dest_path: str, stripped_entries: list):
        """Rigorously confirms the rebuilt archive's entry set is EXACTLY
        the source's entry set minus the intentionally-stripped stale
        signature files — proving nothing was accidentally dropped,
        duplicated, or corrupted in the central directory during the
        rewrite, rather than only spot-checking a couple of filenames.
        Returns (ok: bool, reason: str)."""
        try:
            with zipfile.ZipFile(source_path, "r") as zsrc:
                source_names = set(zsrc.namelist())
        except (zipfile.BadZipFile, OSError) as exc:
            return False, f"Could not re-read the original APK to compare structure.\n\nDetails: {exc}"

        if not os.path.isfile(dest_path):
            return False, "The output file does not exist on disk."
        try:
            with zipfile.ZipFile(dest_path, "r") as zdst:
                bad_entry = zdst.testzip()
                if bad_entry is not None:
                    return False, f"Corrupt entry detected in the archive: {bad_entry}"
                dest_names = set(zdst.namelist())
        except zipfile.BadZipFile:
            return False, "The output file is not a valid ZIP/APK archive."
        except OSError as exc:
            return False, f"Could not reopen the output file.\n\nDetails: {exc}"

        expected_names = source_names - set(stripped_entries)
        missing = expected_names - dest_names
        unexpected = dest_names - expected_names

        if missing:
            sample = ", ".join(sorted(missing)[:5])
            noun = "entry is" if len(missing) == 1 else "entries are"
            return False, f"{len(missing)} {noun} missing from the output (e.g. {sample})."
        if unexpected:
            sample = ", ".join(sorted(unexpected)[:5])
            noun = "entry" if len(unexpected) == 1 else "entries"
            return False, f"{len(unexpected)} unexpected {noun} found in the output (e.g. {sample})."

        if "AndroidManifest.xml" in source_names and "AndroidManifest.xml" not in dest_names:
            return False, "AndroidManifest.xml is missing from the output APK."

        dex_pattern = re.compile(r"^classes\d*\.dex$")
        source_has_dex = any(dex_pattern.match(n) for n in source_names)
        dest_has_dex = any(dex_pattern.match(n) for n in dest_names)
        if source_has_dex and not dest_has_dex:
            return False, "No classes*.dex entries found in the output APK."

        return True, ""

    def verify_apk_export(self, dest_path: str, expected_payload: dict):
        """Independently re-reads ``dest_path`` from disk (a fresh read,
        not trusting anything cached in memory) and confirms
        assets/app_config.json exactly matches what was meant to be
        written. This is the CONFIG CHECK stage — structural/ZIP-level
        soundness is check_structure()'s job, not this method's. Returns
        (ok: bool, reason: str) — reason is empty on success.
        """
        try:
            with zipfile.ZipFile(dest_path, "r") as zf:
                names = zf.namelist()
                if self.APK_INTERNAL_PATH not in names:
                    return False, f"{self.APK_INTERNAL_PATH} is missing from the output APK."
                raw_bytes = zf.read(self.APK_INTERNAL_PATH)
        except zipfile.BadZipFile:
            return False, "The output file is not a valid ZIP/APK archive."
        except OSError as exc:
            return False, f"Could not reopen the output file.\n\nDetails: {exc}"

        try:
            parsed = json.loads(raw_bytes.decode("utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            return False, f"{self.APK_INTERNAL_PATH} in the output is not valid JSON.\n\nDetails: {exc}"

        if not isinstance(parsed, dict):
            return False, f"{self.APK_INTERNAL_PATH} in the output is not a JSON object."

        if (parsed.get("worker_url") != expected_payload["worker_url"]
                or parsed.get("allowed_chat_id") != expected_payload["allowed_chat_id"]):
            return False, "The values inside the exported APK do not match what was entered."

        return True, ""

    # -- shared helpers ---------------------------------------------------

    @staticmethod
    def _coerce_fields(raw: dict):
        worker_url = raw.get("worker_url", "")
        chat_id = raw.get("allowed_chat_id", "")
        if worker_url is None:
            worker_url = ""
        if chat_id is None:
            chat_id = ""
        if not isinstance(worker_url, str):
            worker_url = str(worker_url)
        if not isinstance(chat_id, str):
            chat_id = str(chat_id)
        return worker_url, chat_id

    @staticmethod
    def _cleanup_tmp(tmp_path: str):
        try:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)
        except OSError:
            pass

    @staticmethod
    def to_json_str(worker_url: str, chat_id: str) -> str:
        payload = {"worker_url": worker_url, "allowed_chat_id": chat_id}
        return json.dumps(payload, indent=2, ensure_ascii=False)


class ApkSigner:
    """Locates Android SDK build-tools and drives aapt2 / zipalign /
    apksigner to independently validate and (optionally) sign an
    already-exported APK **in place**. Only ever called on a freshly
    exported file (never the original APK).

    Keystore paths and passwords live only in memory for the duration of
    one sign() call — nothing here writes them to disk, a settings file,
    or a log. Passwords are piped to apksigner over stdin rather than
    passed as command-line arguments, so they don't end up visible in the
    process list.
    """

    ZIPALIGN_NAME = "zipalign.exe" if os.name == "nt" else "zipalign"
    APKSIGNER_NAME = "apksigner.bat" if os.name == "nt" else "apksigner"
    AAPT2_NAME = "aapt2.exe" if os.name == "nt" else "aapt2"

    @classmethod
    def find_build_tools(cls) -> str:
        """Best-effort search for the newest Android SDK build-tools
        directory containing zipalign + apksigner (the two tools a valid
        export requires at minimum). Returns the directory path, or "" if
        nothing was found (the user can browse manually). Never hardcodes
        a single fixed path — searches the standard env vars and the
        default SDK install locations for each OS."""
        roots = []
        for var in ("ANDROID_HOME", "ANDROID_SDK_ROOT"):
            value = os.environ.get(var)
            if value:
                roots.append(value)

        local_appdata = os.environ.get("LOCALAPPDATA")
        if local_appdata:
            roots.append(os.path.join(local_appdata, "Android", "Sdk"))

        home = os.path.expanduser("~")
        roots.append(os.path.join(home, "AppData", "Local", "Android", "Sdk"))
        roots.append(os.path.join(home, "Library", "Android", "sdk"))
        roots.append(os.path.join(home, "Android", "Sdk"))

        for root in roots:
            bt_dir = os.path.join(root, "build-tools")
            if not os.path.isdir(bt_dir):
                continue
            try:
                versions = sorted(os.listdir(bt_dir), reverse=True)
            except OSError:
                continue
            for version in versions:
                candidate = os.path.join(bt_dir, version)
                if (os.path.isfile(os.path.join(candidate, cls.ZIPALIGN_NAME))
                        and os.path.isfile(os.path.join(candidate, cls.APKSIGNER_NAME))):
                    return candidate
        return ""

    @classmethod
    def tool_status(cls, build_tools_dir: str) -> dict:
        """Returns {'aapt2': bool, 'zipalign': bool, 'apksigner': bool}
        for whether each individual tool exists in build_tools_dir — each
        reported independently, since e.g. very old build-tools versions
        can lack aapt2 while still having the other two."""
        if not build_tools_dir:
            return {"aapt2": False, "zipalign": False, "apksigner": False}
        return {
            "aapt2": os.path.isfile(os.path.join(build_tools_dir, cls.AAPT2_NAME)),
            "zipalign": os.path.isfile(os.path.join(build_tools_dir, cls.ZIPALIGN_NAME)),
            "apksigner": os.path.isfile(os.path.join(build_tools_dir, cls.APKSIGNER_NAME)),
        }

    @classmethod
    def tools_present(cls, build_tools_dir: str) -> bool:
        """The two tools required for signing specifically (aapt2 is used
        only for the manifest-parse check, which is best-effort)."""
        status = cls.tool_status(build_tools_dir)
        return status["zipalign"] and status["apksigner"]

    @staticmethod
    def _run(exe_path: str, args: list, input_text: str = None):
        # apksigner ships as a .bat launcher on Windows, which is not
        # itself a Win32 executable — it must be handed to cmd.exe rather
        # than invoked directly, or CreateProcess fails outright.
        if os.name == "nt" and exe_path.lower().endswith(".bat"):
            cmd = ["cmd", "/c", exe_path] + args
        else:
            cmd = [exe_path] + args
        try:
            return subprocess.run(
                cmd, capture_output=True, text=True, input=input_text, timeout=180,
            )
        except FileNotFoundError as exc:
            raise ConfigError(f"Could not run {os.path.basename(exe_path)}.\n\nDetails: {exc}") from exc
        except subprocess.TimeoutExpired as exc:
            raise ConfigError(f"{os.path.basename(exe_path)} timed out.") from exc

    # -- ZIPALIGN: mandatory repair step ----------------------------------
    #
    # export_apk() rewrites the archive from scratch via Python's zipfile,
    # which shifts every entry's byte offset once assets/app_config.json's
    # size changes. That silently breaks the 4-byte alignment invariants
    # zipalign originally established (needed for resources.arsc and any
    # uncompressed native libs to be mmap-able) — this is repaired here,
    # unconditionally, for every export, not only when signing is requested.

    @classmethod
    def zipalign_apk(cls, apk_path: str, build_tools_dir: str):
        """Re-aligns apk_path IN PLACE. Raises ConfigError on failure."""
        zipalign_exe = os.path.join(build_tools_dir, cls.ZIPALIGN_NAME)
        aligned_path = apk_path + ".aligned.tmp"
        cls._cleanup(aligned_path)

        result = cls._run(zipalign_exe, ["-f", "-p", "4", apk_path, aligned_path])
        if result.returncode != 0:
            cls._cleanup(aligned_path)
            detail = (result.stderr or result.stdout or "").strip()
            raise ConfigError(f"zipalign failed (exit {result.returncode}):\n{detail}")
        if not os.path.isfile(aligned_path):
            raise ConfigError("zipalign reported success but produced no output file.")

        try:
            os.replace(aligned_path, apk_path)
        except OSError as exc:
            cls._cleanup(aligned_path)
            raise ConfigError(f"Aligned successfully but could not finalize the file.\n\nDetails: {exc}") from exc

    @classmethod
    def check_zipalign(cls, apk_path: str, build_tools_dir: str):
        """Independent, read-only confirmation (does not modify the
        file) that apk_path is actually 4-byte aligned. Returns
        (ok: bool, detail: str) — detail is the tool's own output."""
        zipalign_exe = os.path.join(build_tools_dir, cls.ZIPALIGN_NAME)
        result = cls._run(zipalign_exe, ["-c", "-v", "4", apk_path])
        detail = (result.stdout or result.stderr or "").strip()
        return result.returncode == 0, detail

    # -- MANIFEST CHECK: does AndroidManifest.xml actually parse? --------

    @classmethod
    def check_manifest(cls, apk_path: str, build_tools_dir: str):
        """Uses aapt2 to genuinely parse the package's binary manifest —
        catches a corrupt/unparseable manifest that a plain 'is this
        entry present in the zip' check can never catch. Returns
        (ok: bool, detail: str)."""
        aapt2_exe = os.path.join(build_tools_dir, cls.AAPT2_NAME)
        result = cls._run(aapt2_exe, ["dump", "badging", apk_path])
        detail = (result.stdout or result.stderr or "").strip()
        return result.returncode == 0, detail

    # -- SIGNATURE CHECK: does the APK carry a valid signature? -----------

    @classmethod
    def check_signature(cls, apk_path: str, build_tools_dir: str):
        """Uses apksigner's own verifier — the same logic Android itself
        uses — rather than inferring signature validity indirectly.
        Returns (ok: bool, detail: str). ok=False for a genuinely
        unsigned APK is expected/correct, not a bug."""
        apksigner_exe = os.path.join(build_tools_dir, cls.APKSIGNER_NAME)
        result = cls._run(apksigner_exe, ["verify", "--verbose", apk_path])
        detail = (result.stdout or result.stderr or "").strip()
        return result.returncode == 0, detail

    # -- SIGNING (opt-in) ---------------------------------------------------

    @classmethod
    def sign(cls, apk_path: str, keystore_path: str, alias: str,
              store_password: str, key_password: str, build_tools_dir: str):
        """Signs apk_path IN PLACE with apksigner. Expects apk_path to
        already be zipaligned (the export pipeline always aligns before
        this runs — signing before aligning would invalidate the v2/v3
        signature, since alignment changes bytes). Raises ConfigError
        with the tool's own output on any failure; apk_path is left
        untouched if anything goes wrong."""
        if not cls.tools_present(build_tools_dir):
            raise ConfigError(
                "apksigner was not found in the selected build-tools folder. "
                "Point 'Build-Tools' at a folder like "
                "<Android SDK>/build-tools/<version>/."
            )
        if not os.path.isfile(keystore_path):
            raise ConfigError("The selected keystore file could not be found.")
        if not alias.strip():
            raise ConfigError("A key alias is required to sign the APK.")
        if not store_password:
            raise ConfigError("A keystore password is required to sign the APK.")

        apksigner_exe = os.path.join(build_tools_dir, cls.APKSIGNER_NAME)

        # apksigner rewrites the file it's given directly, in place — sign
        # a scratch copy first so a failure never leaves apk_path partially
        # modified, then atomically swap it in only once fully signed.
        tmp_signed = apk_path + ".signed.tmp"
        cls._cleanup(tmp_signed)
        try:
            shutil.copyfile(apk_path, tmp_signed)
        except OSError as exc:
            raise ConfigError(f"Could not prepare the file for signing.\n\nDetails: {exc}") from exc

        use_same_password = not key_password
        sign_args = [
            "sign",
            "--ks", keystore_path,
            "--ks-key-alias", alias.strip(),
            # NOTE: the correct token is the bare word "stdin" — NOT
            # "stdin:". apksigner's --ks-pass/--key-pass formats are
            # pass:<value>, env:<value>, file:<value> (colon + a value)
            # but stdin takes no value, so it has no trailing colon. A
            # colon here makes apksigner's parser reject it outright with
            # "Unsupported password spec ... stdin:".
            "--ks-pass", "stdin",
        ]
        stdin_lines = store_password + "\n"
        if not use_same_password:
            sign_args += ["--key-pass", "stdin"]
            stdin_lines += key_password + "\n"
        sign_args.append(tmp_signed)

        result = cls._run(apksigner_exe, sign_args, input_text=stdin_lines)
        if result.returncode != 0:
            cls._cleanup(tmp_signed)
            detail = (result.stderr or result.stdout or "").strip()
            # apksigner's own error text already explains bad passwords /
            # bad alias clearly enough — surface it verbatim rather than
            # trying to re-interpret it.
            raise ConfigError(f"apksigner failed (exit {result.returncode}):\n{detail}")

        try:
            os.replace(tmp_signed, apk_path)
        except OSError as exc:
            cls._cleanup(tmp_signed)
            raise ConfigError(f"Signed successfully but could not finalize the file.\n\nDetails: {exc}") from exc

        # apksigner may also emit a companion .idsig (APK Signature Scheme
        # v4) next to whatever it just signed — carry it over if present,
        # best-effort, never fatal if this part fails.
        src_idsig = tmp_signed + ".idsig"
        if os.path.isfile(src_idsig):
            try:
                os.replace(src_idsig, apk_path + ".idsig")
            except OSError:
                pass

    @staticmethod
    def _cleanup(path: str):
        try:
            if os.path.exists(path):
                os.remove(path)
        except OSError:
            pass


# ---------------------------------------------------------------------------
# Small animation helpers
# ---------------------------------------------------------------------------
#
# Note: none of these — nor any widget below that paints its own glow —
# use QGraphicsEffect. Qt does not reliably composite a child widget's own
# QGraphicsEffect (drop shadow, opacity, etc.) when an ancestor widget also
# has one; the result is misplaced or entirely missing paint output rather
# than an error. Since cards throughout this app (FieldCard, ExportCard)
# carry their own QGraphicsDropShadowEffect for elevation, every animated
# glow/pulse nested inside them is implemented by hand in paintEvent
# instead, which has no such restriction and composites correctly no
# matter how deeply it's nested.

def shake_widget(widget: QWidget, keep_ref_on):
    """Plays a short horizontal shake animation on `widget`.

    `keep_ref_on` is the object the QPropertyAnimation instance is stashed
    on (as `_shake_anim`) so it is not garbage collected mid-flight.
    """
    start = widget.pos()
    anim = QPropertyAnimation(widget, b"pos")
    anim.setDuration(320)
    anim.setKeyValueAt(0.0, start)
    anim.setKeyValueAt(0.15, start + QPoint(-7, 0))
    anim.setKeyValueAt(0.30, start + QPoint(7, 0))
    anim.setKeyValueAt(0.45, start + QPoint(-5, 0))
    anim.setKeyValueAt(0.60, start + QPoint(5, 0))
    anim.setKeyValueAt(0.80, start + QPoint(-2, 0))
    anim.setKeyValueAt(1.0, start)
    anim.setEasingCurve(QEasingCurve.OutCubic)
    keep_ref_on._shake_anim = anim
    anim.start()


class PulsingDot(QLabel):
    """A small circular status indicator that gently pulses forever."""

    def __init__(self, color: str = Colors.TEXT_SECONDARY, size: int = 9, parent=None):
        super().__init__(parent)
        self._size = size
        self.setFixedSize(size, size)
        self._effect = QGraphicsOpacityEffect(self)
        self.setGraphicsEffect(self._effect)

        self._group = QSequentialAnimationGroup(self)
        fade_out = QPropertyAnimation(self._effect, b"opacity")
        fade_out.setStartValue(1.0)
        fade_out.setEndValue(0.30)
        fade_out.setDuration(900)
        fade_out.setEasingCurve(QEasingCurve.InOutSine)

        fade_in = QPropertyAnimation(self._effect, b"opacity")
        fade_in.setStartValue(0.30)
        fade_in.setEndValue(1.0)
        fade_in.setDuration(900)
        fade_in.setEasingCurve(QEasingCurve.InOutSine)

        self._group.addAnimation(fade_out)
        self._group.addAnimation(fade_in)
        self._group.setLoopCount(-1)

        self.set_color(color)
        self._group.start()

    def set_color(self, color: str):
        radius = self._size // 2
        self.setStyleSheet(
            f"background-color:{color}; border-radius:{radius}px;"
        )


# ---------------------------------------------------------------------------
# Buttons
# ---------------------------------------------------------------------------

class AnimatedButton(QPushButton):
    """Premium push button with a smooth dark->bright red hover transition
    and a soft animated glow ring. Variants: 'primary', 'secondary', 'ghost'.

    The glow is hand-painted in paintEvent (a QPropertyAnimation drives a
    float opacity that triggers repaints) rather than implemented via a
    QGraphicsEffect. This button gets nested inside cards that carry their
    own QGraphicsDropShadowEffect (e.g. ExportCard) — Qt does not reliably
    composite a child widget's own graphics effect when an ancestor widget
    also has one (see FieldInput's docstring for the same issue), so a
    hand-painted glow is the only version that stays visible everywhere
    this button is used, now or in the future.
    """

    def __init__(self, text: str, variant: str = "primary", parent=None):
        super().__init__(text, parent)
        self._variant = variant
        self.setCursor(Qt.PointingHandCursor)
        self.setMinimumHeight(42)
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
        font = QFont("Segoe UI", 10)
        font.setBold(True)
        font.setLetterSpacing(QFont.AbsoluteSpacing, 0.6)
        self.setFont(font)

        self._glow_color = QColor(Colors.RED_PRIMARY if variant == "primary" else Colors.TEXT_MUTED)
        self._glow_opacity = 0.0
        self._anim = QPropertyAnimation(self, b"glowOpacity", self)
        self._anim.setDuration(220)
        self._anim.setEasingCurve(QEasingCurve.OutCubic)

        self._apply_style(hovered=False)

    def _get_glow_opacity(self):
        return self._glow_opacity

    def _set_glow_opacity(self, value):
        self._glow_opacity = value
        self.update()

    glowOpacity = Property(float, _get_glow_opacity, _set_glow_opacity)

    def _animate_glow(self, target: float):
        self._anim.stop()
        self._anim.setStartValue(self._glow_opacity)
        self._anim.setEndValue(target)
        self._anim.start()

    def _apply_style(self, hovered: bool):
        if self._variant == "primary":
            bg = Colors.RED_BRIGHT if hovered else Colors.RED_DARK
            border = Colors.RED_BRIGHT if hovered else Colors.RED_PRIMARY
            text_color = "#FFFFFF"
        elif self._variant == "secondary":
            bg = Colors.PANEL_HOVER if hovered else Colors.PANEL
            border = Colors.RED_PRIMARY if hovered else Colors.BORDER_LIGHT
            text_color = Colors.TEXT
        else:  # ghost
            bg = "transparent"
            border = Colors.BORDER_LIGHT if not hovered else Colors.TEXT_MUTED
            text_color = Colors.TEXT_SECONDARY if not hovered else Colors.TEXT

        self.setStyleSheet(
            "QPushButton {"
            f"background-color:{bg};"
            f"border:1px solid {border};"
            "border-radius:10px;"
            "padding:10px 22px;"
            f"color:{text_color};"
            "}"
            "QPushButton:disabled {"
            f"background-color:{Colors.PANEL};"
            f"border:1px solid {Colors.BORDER};"
            f"color:{Colors.TEXT_MUTED};"
            "}"
        )

    def enterEvent(self, event):
        self._animate_glow(1.0)
        self._apply_style(hovered=True)
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._animate_glow(0.0)
        self._apply_style(hovered=False)
        super().leaveEvent(event)

    def paintEvent(self, event):
        super().paintEvent(event)
        if self._glow_opacity > 0.01:
            painter = QPainter(self)
            painter.setRenderHint(QPainter.Antialiasing)
            color = QColor(self._glow_color)
            color.setAlphaF(0.55 * self._glow_opacity)
            pen = QPen(color, 3)
            painter.setPen(pen)
            rect = self.rect().adjusted(1, 1, -2, -2)
            painter.drawRoundedRect(rect, 10, 10)


# ---------------------------------------------------------------------------
# Input field with animated focus glow
# ---------------------------------------------------------------------------

class FieldInput(QLineEdit):
    """Styled QLineEdit with an animated focus/error glow.

    Note: the glow is drawn manually in paintEvent (rather than via a
    QGraphicsEffect) because this widget lives inside a FieldCard that
    already carries its own QGraphicsDropShadowEffect — Qt does not
    reliably composite a child widget's own graphics effect when an
    ancestor widget also has one, which produces misplaced/overlapping
    rendering. A hand-painted glow avoids that entirely.
    """

    def __init__(self, placeholder: str = "", parent=None):
        super().__init__(parent)
        self.setObjectName("fieldInput")
        self.setPlaceholderText(placeholder)
        self.setMinimumHeight(40)
        font = QFont("Segoe UI", 11)
        self.setFont(font)
        self.setProperty("error", "false")

        self._glow_opacity = 0.0
        self._glow_color = QColor(Colors.RED_PRIMARY)
        self._anim = QPropertyAnimation(self, b"glowOpacity", self)
        self._anim.setDuration(200)
        self._anim.setEasingCurve(QEasingCurve.OutCubic)

    def _get_glow_opacity(self):
        return self._glow_opacity

    def _set_glow_opacity(self, value):
        self._glow_opacity = value
        self.update()

    glowOpacity = Property(float, _get_glow_opacity, _set_glow_opacity)

    def _animate_glow(self, target: float):
        self._anim.stop()
        self._anim.setStartValue(self._glow_opacity)
        self._anim.setEndValue(target)
        self._anim.start()

    def focusInEvent(self, event):
        self._animate_glow(1.0)
        super().focusInEvent(event)

    def focusOutEvent(self, event):
        if self.property("error") != "true":
            self._animate_glow(0.0)
        super().focusOutEvent(event)

    def set_error_state(self, is_error: bool):
        self.setProperty("error", "true" if is_error else "false")
        self.style().unpolish(self)
        self.style().polish(self)
        if is_error:
            self._glow_color = QColor(Colors.ERROR)
            self._animate_glow(1.0)
        else:
            self._glow_color = QColor(Colors.RED_PRIMARY)
            if not self.hasFocus():
                self._animate_glow(0.0)

    def paintEvent(self, event):
        super().paintEvent(event)
        if self._glow_opacity > 0.01:
            painter = QPainter(self)
            painter.setRenderHint(QPainter.Antialiasing)
            color = QColor(self._glow_color)
            color.setAlphaF(0.65 * self._glow_opacity)
            pen = QPen(color, 2)
            painter.setPen(pen)
            rect = self.rect().adjusted(1, 1, -2, -2)
            painter.drawRoundedRect(rect, 8, 8)


class FieldCard(QFrame):
    """A glass-panel card containing a label, an input and an error slot."""

    def __init__(self, title: str, placeholder: str, parent=None):
        super().__init__(parent)
        self.setObjectName("card")

        shadow = QGraphicsDropShadowEffect(self)
        shadow.setColor(QColor(0, 0, 0, 160))
        shadow.setBlurRadius(28)
        shadow.setOffset(0, 6)
        self.setGraphicsEffect(shadow)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 14, 18, 16)
        layout.setSpacing(8)

        self.title_label = QLabel(title.upper())
        title_font = QFont("Segoe UI", 9)
        title_font.setBold(True)
        title_font.setLetterSpacing(QFont.AbsoluteSpacing, 1.1)
        self.title_label.setFont(title_font)
        self.title_label.setStyleSheet(f"color:{Colors.TEXT_SECONDARY}; background:transparent;")

        self.input = FieldInput(placeholder)

        self.error_label = QLabel("")
        self.error_label.setStyleSheet(
            f"color:{Colors.ERROR}; background:transparent; font-size:11px;"
        )
        self.error_label.setWordWrap(True)
        self.error_label.setVisible(False)

        layout.addWidget(self.title_label)
        layout.addWidget(self.input)
        layout.addWidget(self.error_label)

    def text(self) -> str:
        return self.input.text()

    def set_text(self, value: str):
        self.input.setText(value)

    def set_error(self, message):
        if message:
            self.error_label.setText(message)
            self.error_label.setVisible(True)
            self.input.set_error_state(True)
            shake_widget(self, self)
        else:
            self.error_label.setText("")
            self.error_label.setVisible(False)
            self.input.set_error_state(False)


# ---------------------------------------------------------------------------
# APK export pipeline UI
# ---------------------------------------------------------------------------
#
# EXPORT CONFIG vs SAVE CONFIG:
#   SAVE CONFIG never writes to disk when a source APK is loaded — it only
#   validates and commits the two field values as the confirmed "working"
#   values in memory. Only EXPORT APK ever produces a file, and it always
#   builds a brand-new .apk; the originally opened APK is never modified.

EXPORT_STEPS = [
    ("ready", "READY"),
    ("preparing", "PREPARING"),
    ("created", "APK CREATED"),
    ("structure", "STRUCTURE"),
    ("config", "CONFIG"),
    ("manifest", "MANIFEST"),
    ("zipalign", "ZIPALIGN"),
    ("signature", "SIGNATURE"),
    ("installable", "INSTALLABLE"),
]


class PipelineNode(QWidget):
    """One step-indicator circle in the export pipeline. Painted by hand
    (no QGraphicsEffect) so it stays safe to nest inside ExportCard, which
    already carries its own drop-shadow effect — see FieldInput's docstring
    for why nesting two QGraphicsEffect widgets breaks Qt's layout paint.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(14, 14)
        self._state = "pending"  # pending | active | done | failed | skipped
        self._pulse = 1.0

        self._group = QSequentialAnimationGroup(self)
        a1 = QPropertyAnimation(self, b"pulseOpacity", self)
        a1.setStartValue(1.0); a1.setEndValue(0.35); a1.setDuration(550)
        a1.setEasingCurve(QEasingCurve.InOutSine)
        a2 = QPropertyAnimation(self, b"pulseOpacity", self)
        a2.setStartValue(0.35); a2.setEndValue(1.0); a2.setDuration(550)
        a2.setEasingCurve(QEasingCurve.InOutSine)
        self._group.addAnimation(a1)
        self._group.addAnimation(a2)
        self._group.setLoopCount(-1)

    def _get_pulse(self):
        return self._pulse

    def _set_pulse(self, value):
        self._pulse = value
        self.update()

    pulseOpacity = Property(float, _get_pulse, _set_pulse)

    def set_state(self, state: str):
        self._state = state
        if state == "active":
            self._pulse = 1.0
            self._group.start()
        else:
            self._group.stop()
            self._pulse = 1.0
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        rect = self.rect().adjusted(1, 1, -1, -1)
        if self._state == "done":
            painter.setBrush(QColor(Colors.SUCCESS))
            painter.setPen(Qt.NoPen)
        elif self._state == "active":
            color = QColor(Colors.RED_PRIMARY)
            color.setAlphaF(self._pulse)
            painter.setBrush(color)
            painter.setPen(Qt.NoPen)
        elif self._state == "failed":
            painter.setBrush(QColor(Colors.ERROR))
            painter.setPen(Qt.NoPen)
        elif self._state == "skipped":
            # Confirmed-unavailable, not confirmed-passing — a distinct
            # amber to make sure it never reads as a pass at a glance.
            painter.setBrush(QColor(Colors.WARNING))
            painter.setPen(Qt.NoPen)
        else:
            painter.setBrush(QColor(Colors.PANEL_HOVER))
            painter.setPen(QPen(QColor(Colors.BORDER_LIGHT), 1.5))
        painter.drawEllipse(rect)


class ExportPipelineWidget(QWidget):
    """READY → PREPARING → APK CREATED → STRUCTURE → CONFIG → MANIFEST →
    ZIPALIGN → SIGNATURE → INSTALLABLE step indicator, or a single
    EXPORT FAILED message with the exact reason on failure. A step can
    also be marked "skipped" (amber, not green) when the tool needed to
    perform it genuinely isn't available — this is never treated as a
    pass, and downstream logic must not claim full success on the
    strength of a skipped check.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(10)

        row = QWidget()
        row_layout = QHBoxLayout(row)
        row_layout.setContentsMargins(0, 0, 0, 0)
        row_layout.setSpacing(0)

        self._nodes = []
        self._labels = []
        self._tracks = []
        self._skipped = set()

        for i, (_key, text) in enumerate(EXPORT_STEPS):
            col = QWidget()
            col_layout = QVBoxLayout(col)
            col_layout.setContentsMargins(0, 0, 0, 0)
            col_layout.setSpacing(6)
            col_layout.setAlignment(Qt.AlignTop)

            node = PipelineNode()
            col_layout.addWidget(node, 0, Qt.AlignHCenter)

            label = QLabel(text)
            label.setAlignment(Qt.AlignHCenter)
            font = QFont("Segoe UI", 7)
            font.setBold(True)
            label.setFont(font)
            label.setStyleSheet(f"color:{Colors.TEXT_MUTED}; background:transparent;")
            col_layout.addWidget(label, 0, Qt.AlignHCenter)

            self._nodes.append(node)
            self._labels.append(label)
            row_layout.addWidget(col, 0, Qt.AlignTop)

            if i < len(EXPORT_STEPS) - 1:
                # Wrapped in a node-height container so the 2px line centers
                # against the *node circle*, not the taller node+label
                # column — added directly to row_layout it would vertically
                # center against the whole row and cut through the labels.
                track_wrap = QWidget()
                track_wrap.setFixedHeight(14)
                track_wrap_layout = QVBoxLayout(track_wrap)
                track_wrap_layout.setContentsMargins(0, 0, 0, 0)
                track_wrap_layout.setAlignment(Qt.AlignVCenter)
                track = QFrame()
                track.setFixedHeight(2)
                track.setStyleSheet(f"background-color:{Colors.BORDER_LIGHT};")
                track_wrap_layout.addWidget(track)
                row_layout.addWidget(track_wrap, 1, Qt.AlignTop)
                self._tracks.append(track)

        outer.addWidget(row)

        self.failed_label = QLabel("")
        self.failed_label.setWordWrap(True)
        self.failed_label.setVisible(False)
        self.failed_label.setStyleSheet(
            f"color:{Colors.ERROR}; background:transparent; font-size:11.5px; font-weight:600;"
        )
        outer.addWidget(self.failed_label)

        self.reset()

    def _node_color(self, i: int, passed_upto_idx: int) -> str:
        if i in self._skipped:
            return Colors.WARNING
        return Colors.SUCCESS if i < passed_upto_idx else Colors.BORDER_LIGHT

    def mark_skipped(self, stage_key: str):
        """Marks one step as 'could not be checked' (tool unavailable) —
        rendered amber, distinct from both pass (green) and fail (red).
        Does not otherwise change the pipeline's current position."""
        keys = [k for k, _ in EXPORT_STEPS]
        if stage_key not in keys:
            return
        idx = keys.index(stage_key)
        self._skipped.add(idx)
        self._nodes[idx].set_state("skipped")

    def set_stage(self, stage_key: str, failed_reason: str = None):
        keys = [k for k, _ in EXPORT_STEPS]
        idx = keys.index(stage_key) if stage_key in keys else 0

        if failed_reason is not None:
            for i, node in enumerate(self._nodes):
                if i < idx:
                    node.set_state("skipped" if i in self._skipped else "done")
                elif i == idx:
                    node.set_state("failed")
                else:
                    node.set_state("pending")
            for i, track in enumerate(self._tracks):
                track.setStyleSheet(f"background-color:{self._node_color(i, idx)};")
            self.failed_label.setText(f"✕ EXPORT FAILED — {failed_reason}")
            self.failed_label.setVisible(True)
            return

        self.failed_label.setVisible(False)
        for i, node in enumerate(self._nodes):
            if i < idx:
                node.set_state("skipped" if i in self._skipped else "done")
            elif i == idx:
                node.set_state("done" if stage_key == "installable" else "active")
            else:
                node.set_state("pending")
        for i, track in enumerate(self._tracks):
            track.setStyleSheet(f"background-color:{self._node_color(i, idx)};")
        for i, label in enumerate(self._labels):
            color = Colors.TEXT if i <= idx else Colors.TEXT_MUTED
            label.setStyleSheet(f"color:{color}; background:transparent;")

    def reset(self):
        self._skipped = set()
        self.set_stage("ready")


class ExportCard(QFrame):
    """Big, clearly separate card: building a NEW .apk. Only ever shown
    when a source APK is loaded — never touches the original file."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("card")

        shadow = QGraphicsDropShadowEffect(self)
        shadow.setColor(QColor(0, 0, 0, 170))
        shadow.setBlurRadius(30)
        shadow.setOffset(0, 8)
        self.setGraphicsEffect(shadow)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(14)

        header_row = QHBoxLayout()
        header_row.setSpacing(12)

        title_col = QVBoxLayout()
        title_col.setSpacing(2)
        title = QLabel("EXPORT APK")
        title_font = QFont("Segoe UI", 13)
        title_font.setBold(True)
        title.setFont(title_font)
        title.setStyleSheet(f"color:{Colors.TEXT}; background:transparent;")
        subtitle = QLabel("Builds a brand-new .apk with your changes — the original file is never modified.")
        subtitle.setWordWrap(True)
        subtitle.setStyleSheet(f"color:{Colors.TEXT_SECONDARY}; background:transparent; font-size:11px;")
        title_col.addWidget(title)
        title_col.addWidget(subtitle)

        header_row.addLayout(title_col, 1)

        self.export_button = AnimatedButton("EXPORT APK", "primary")
        header_row.addWidget(self.export_button, 0, Qt.AlignTop)
        layout.addLayout(header_row)

        def make_row(parent_layout, label_text, browse_text=None):
            row = QWidget()
            row_layout = QHBoxLayout(row)
            row_layout.setContentsMargins(0, 0, 0, 0)
            row_layout.setSpacing(8)
            label = QLabel(label_text)
            label.setFixedWidth(130)
            label.setStyleSheet(f"color:{Colors.TEXT_SECONDARY}; background:transparent; font-size:11px;")
            row_layout.addWidget(label)
            field = FieldInput()
            field.setMinimumHeight(34)
            row_layout.addWidget(field, 1)
            browse_btn = None
            if browse_text:
                browse_btn = AnimatedButton(browse_text, "ghost")
                browse_btn.setMinimumHeight(34)
                row_layout.addWidget(browse_btn)
            parent_layout.addWidget(row)
            return field, browse_btn

        # -- Build-Tools + toolchain status (always visible) -----------------
        # zipalign is required for EVERY export now (it repairs the ZIP
        # alignment that gets disturbed by rewriting the archive), not
        # only when signing is requested — so this lives outside the
        # opt-in signing panel below.
        toolchain_section = QWidget()
        toolchain_layout = QVBoxLayout(toolchain_section)
        toolchain_layout.setContentsMargins(0, 0, 0, 0)
        toolchain_layout.setSpacing(8)

        self.build_tools_field, self.build_tools_browse_button = make_row(
            toolchain_layout, "Build-Tools", "BROWSE"
        )
        self.build_tools_field.setPlaceholderText("<Android SDK>/build-tools/<version>")
        detected = ApkSigner.find_build_tools()
        if detected:
            self.build_tools_field.setText(detected)

        toolchain_title = QLabel("BUILD TOOLCHAIN")
        toolchain_title_font = QFont("Segoe UI", 9)
        toolchain_title_font.setBold(True)
        toolchain_title.setFont(toolchain_title_font)
        toolchain_title.setStyleSheet(
            f"color:{Colors.TEXT_SECONDARY}; background:transparent; letter-spacing:1px;"
        )
        toolchain_layout.addWidget(toolchain_title)

        toolchain_row = QWidget()
        toolchain_row_layout = QHBoxLayout(toolchain_row)
        toolchain_row_layout.setContentsMargins(0, 0, 0, 0)
        toolchain_row_layout.setSpacing(20)
        self.toolchain_chips = {}
        for tool_key in ("aapt2", "zipalign", "apksigner"):
            chip = QLabel(f"{tool_key}: …")
            chip.setStyleSheet(f"color:{Colors.TEXT_MUTED}; background:transparent; font-size:11px;")
            self.toolchain_chips[tool_key] = chip
            toolchain_row_layout.addWidget(chip)
        toolchain_row_layout.addStretch(1)
        toolchain_layout.addWidget(toolchain_row)

        layout.addWidget(toolchain_section)

        # -- signing options (collapsible, opt-in) ---------------------------
        self.sign_checkbox = QCheckBox("Also sign this APK with my key")
        self.sign_checkbox.setStyleSheet(f"color:{Colors.TEXT}; background:transparent; font-size:12px;")
        layout.addWidget(self.sign_checkbox)

        self.sign_panel = QWidget()
        sign_panel_layout = QVBoxLayout(self.sign_panel)
        sign_panel_layout.setContentsMargins(0, 2, 0, 4)
        sign_panel_layout.setSpacing(8)

        self.keystore_field, self.keystore_browse_button = make_row(
            sign_panel_layout, "Keystore File", "BROWSE"
        )
        self.keystore_field.setPlaceholderText("path/to/release.jks")

        self.alias_field, _ = make_row(sign_panel_layout, "Key Alias")
        self.alias_field.setPlaceholderText("your-key-alias")

        self.store_password_field, _ = make_row(sign_panel_layout, "Store Password")
        self.store_password_field.setEchoMode(QLineEdit.Password)

        self.same_password_checkbox = QCheckBox("Key password is the same as the keystore password")
        self.same_password_checkbox.setChecked(True)
        self.same_password_checkbox.setStyleSheet(
            f"color:{Colors.TEXT_SECONDARY}; background:transparent; font-size:11px;"
        )
        sign_panel_layout.addWidget(self.same_password_checkbox)

        self.key_password_field, _ = make_row(sign_panel_layout, "Key Password")
        self.key_password_field.setEchoMode(QLineEdit.Password)
        # Hide the whole row (label + field), not just the field: hiding a
        # single stretch-factor child inside an HBoxLayout while its
        # fixed-width sibling stays visible makes Qt collapse/re-center the
        # remaining item in a way that looks broken (the label drifts to
        # the middle of the row) — hiding the row widget itself avoids
        # that entirely, same as how sign_panel is toggled as a whole.
        self.key_password_row = self.key_password_field.parentWidget()
        self.key_password_row.setVisible(False)

        self.show_passwords_checkbox = QCheckBox("Show passwords")
        self.show_passwords_checkbox.setStyleSheet(
            f"color:{Colors.TEXT_SECONDARY}; background:transparent; font-size:11px;"
        )
        sign_panel_layout.addWidget(self.show_passwords_checkbox)

        self.sign_error_label = QLabel("")
        self.sign_error_label.setWordWrap(True)
        self.sign_error_label.setStyleSheet(f"color:{Colors.ERROR}; background:transparent; font-size:11px;")
        self.sign_error_label.setVisible(False)
        sign_panel_layout.addWidget(self.sign_error_label)

        layout.addWidget(self.sign_panel)
        self.sign_panel.setVisible(False)

        self.sign_checkbox.toggled.connect(self.sign_panel.setVisible)
        self.same_password_checkbox.toggled.connect(
            lambda checked: self.key_password_row.setVisible(not checked)
        )
        self.show_passwords_checkbox.toggled.connect(self._toggle_password_visibility)
        self.keystore_browse_button.clicked.connect(self._browse_keystore)
        self.build_tools_browse_button.clicked.connect(self._browse_build_tools)
        self.build_tools_field.textChanged.connect(self._refresh_toolchain_status)
        # ---------------------------------------------------------------------

        self.pipeline = ExportPipelineWidget()
        layout.addWidget(self.pipeline)

        self.sign_status_label = QLabel("")
        self.sign_status_label.setWordWrap(True)
        self.sign_status_label.setStyleSheet(
            f"color:{Colors.TEXT_SECONDARY}; background:transparent; font-size:11.5px;"
        )
        self.sign_status_label.setVisible(False)
        layout.addWidget(self.sign_status_label)

        self.output_path_label = QLabel("")
        self.output_path_label.setWordWrap(True)
        self.output_path_label.setStyleSheet(
            f"color:{Colors.SUCCESS}; background:transparent; font-size:11.5px;"
        )
        self.output_path_label.setVisible(False)
        layout.addWidget(self.output_path_label)

        self.open_folder_button = AnimatedButton("OPEN OUTPUT FOLDER", "secondary")
        self.open_folder_button.setVisible(False)
        layout.addWidget(self.open_folder_button, 0, Qt.AlignLeft)

        self._refresh_toolchain_status()

    def _refresh_toolchain_status(self, *_):
        status = ApkSigner.tool_status(self.build_tools_field.text().strip())
        for key, chip in self.toolchain_chips.items():
            found = status[key]
            color = Colors.SUCCESS if found else Colors.ERROR
            text = "FOUND" if found else "NOT FOUND"
            chip.setText(f"{key}: {text}")
            chip.setStyleSheet(f"color:{color}; background:transparent; font-size:11px; font-weight:600;")

    def _toggle_password_visibility(self, show: bool):
        mode = QLineEdit.Normal if show else QLineEdit.Password
        self.store_password_field.setEchoMode(mode)
        self.key_password_field.setEchoMode(mode)

    def _browse_keystore(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Select Keystore", "", "Keystore Files (*.jks *.keystore);;All Files (*)"
        )
        if path:
            self.keystore_field.setText(path)

    def _browse_build_tools(self):
        path = QFileDialog.getExistingDirectory(self, "Select Android build-tools Folder")
        if path:
            self.build_tools_field.setText(path)

    def signing_requested(self) -> bool:
        return self.sign_checkbox.isChecked()

    def get_key_password(self) -> str:
        # Empty string tells ApkSigner.sign() to reuse the store password.
        if self.same_password_checkbox.isChecked():
            return ""
        return self.key_password_field.text()

    def set_sign_error(self, message):
        if message:
            self.sign_error_label.setText(message)
            self.sign_error_label.setVisible(True)
        else:
            self.sign_error_label.setText("")
            self.sign_error_label.setVisible(False)


# ---------------------------------------------------------------------------
# JSON preview: syntax highlighting + gutter line numbers
# ---------------------------------------------------------------------------

class JsonHighlighter(QSyntaxHighlighter):
    def __init__(self, document):
        super().__init__(document)

        self.key_format = QTextCharFormat()
        self.key_format.setForeground(QColor(Colors.RED_BRIGHT))

        self.string_format = QTextCharFormat()
        self.string_format.setForeground(QColor(Colors.SUCCESS))

        self.punct_format = QTextCharFormat()
        self.punct_format.setForeground(QColor(Colors.TEXT_SECONDARY))

        self.brace_format = QTextCharFormat()
        self.brace_format.setForeground(QColor(Colors.TEXT))
        self.brace_format.setFontWeight(QFont.Bold)

        self._key_re = re.compile(r'"[^"\\]*(?:\\.[^"\\]*)*"(?=\s*:)')
        self._string_re = re.compile(r':\s*("(?:[^"\\]|\\.)*")')
        self._punct_re = re.compile(r"[,:]")
        self._brace_re = re.compile(r"[{}\[\]]")

    def highlightBlock(self, text: str):
        for match in self._brace_re.finditer(text):
            self.setFormat(match.start(), 1, self.brace_format)
        for match in self._punct_re.finditer(text):
            self.setFormat(match.start(), 1, self.punct_format)
        for match in self._string_re.finditer(text):
            self.setFormat(match.start(1), len(match.group(1)), self.string_format)
        for match in self._key_re.finditer(text):
            self.setFormat(match.start(), match.end() - match.start(), self.key_format)


class LineNumberArea(QWidget):
    def __init__(self, editor: "CodeEditor"):
        super().__init__(editor)
        self.editor = editor

    def sizeHint(self):
        return QSize(self.editor.line_number_area_width(), 0)

    def paintEvent(self, event):
        self.editor.paint_line_numbers(event)


class CodeEditor(QPlainTextEdit):
    """Read-only, monospace, line-numbered JSON preview."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("jsonPreview")
        self.setReadOnly(True)
        self.setLineWrapMode(QPlainTextEdit.NoWrap)
        self.setFrameShape(QFrame.NoFrame)
        self.setCursorWidth(0)
        mono = QFont("Cascadia Code")
        if not mono.exactMatch():
            mono = QFont("Consolas")
        mono.setStyleHint(QFont.Monospace)
        mono.setPointSize(11)
        self.setFont(mono)

        self.highlighter = JsonHighlighter(self.document())
        self._gutter = LineNumberArea(self)

        self.blockCountChanged.connect(self._update_gutter_width)
        self.updateRequest.connect(self._update_gutter_area)
        self._update_gutter_width()

    def line_number_area_width(self) -> int:
        digits = len(str(max(1, self.blockCount())))
        return 14 + self.fontMetrics().horizontalAdvance("9") * digits + 10

    def _update_gutter_width(self, *_):
        self.setViewportMargins(self.line_number_area_width(), 6, 0, 6)

    def _update_gutter_area(self, rect, dy):
        if dy:
            self._gutter.scroll(0, dy)
        else:
            self._gutter.update(0, rect.y(), self._gutter.width(), rect.height())
        if rect.contains(self.viewport().rect()):
            self._update_gutter_width()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        cr = self.contentsRect()
        self._gutter.setGeometry(QRect(cr.left(), cr.top(), self.line_number_area_width(), cr.height()))

    def paint_line_numbers(self, event):
        painter = QPainter(self._gutter)
        painter.fillRect(event.rect(), QColor(Colors.BG_SECONDARY))
        block = self.firstVisibleBlock()
        block_number = block.blockNumber()
        top = round(self.blockBoundingGeometry(block).translated(self.contentOffset()).top())
        bottom = top + round(self.blockBoundingRect(block).height())

        painter.setPen(QColor(Colors.TEXT_MUTED))
        while block.isValid() and top <= event.rect().bottom():
            if block.isVisible() and bottom >= event.rect().top():
                painter.drawText(
                    0, top, self._gutter.width() - 8, self.fontMetrics().height(),
                    Qt.AlignRight, str(block_number + 1),
                )
            block = block.next()
            top = bottom
            bottom = top + round(self.blockBoundingRect(block).height())
            block_number += 1


# ---------------------------------------------------------------------------
# Branding
# ---------------------------------------------------------------------------

class LogoWidget(QWidget):
    """Displays assets/logo.png when present, otherwise a styled wordmark.

    Architected so a future logo.png simply needs to be dropped into the
    assets/ folder next to this script — no code changes required.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        pixmap = QPixmap(LOGO_PATH) if os.path.isfile(LOGO_PATH) else QPixmap()
        if not pixmap.isNull():
            label = QLabel()
            label.setPixmap(pixmap.scaledToHeight(34, Qt.SmoothTransformation))
            layout.addWidget(label)
        else:
            label = QLabel("MR369")
            font = QFont("Segoe UI", 21)
            font.setWeight(QFont.Black)
            font.setLetterSpacing(QFont.AbsoluteSpacing, 1.5)
            label.setFont(font)
            label.setStyleSheet(f"color:{Colors.TEXT}; background:transparent;")
            layout.addWidget(label)


def build_fallback_icon() -> QIcon:
    """Generates a simple in-memory app icon so the window never ships
    without one, even when assets/icon.png is missing."""
    size = 128
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing)

    painter.setBrush(QColor(Colors.PANEL))
    pen = QPen(QColor(Colors.RED_PRIMARY))
    pen.setWidth(5)
    painter.setPen(pen)
    painter.drawEllipse(6, 6, size - 12, size - 12)

    font = QFont("Segoe UI", 52)
    font.setWeight(QFont.Black)
    painter.setFont(font)
    painter.setPen(QColor(Colors.RED_PRIMARY))
    painter.drawText(pixmap.rect(), Qt.AlignCenter, "M")
    painter.end()
    return QIcon(pixmap)


def load_app_icon() -> QIcon:
    if os.path.isfile(ICON_PATH):
        pixmap = QPixmap(ICON_PATH)
        if not pixmap.isNull():
            return QIcon(pixmap)
    return build_fallback_icon()


# ---------------------------------------------------------------------------
# Painted background: gradient + faint grid + accent glow line
# ---------------------------------------------------------------------------

class BackgroundCanvas(QWidget):
    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        rect = self.rect()

        gradient = QLinearGradient(0, 0, 0, rect.height())
        gradient.setColorAt(0.0, QColor(Colors.BG))
        gradient.setColorAt(1.0, QColor(Colors.BG_SECONDARY))
        painter.fillRect(rect, gradient)

        # faint developer-grid backdrop
        painter.setPen(QPen(QColor(255, 255, 255, 7), 1))
        step = 44
        for x in range(0, rect.width(), step):
            painter.drawLine(x, 0, x, rect.height())
        for y in range(0, rect.height(), step):
            painter.drawLine(0, y, rect.width(), y)

        # subtle top red glow accent line
        glow = QLinearGradient(0, 0, rect.width(), 0)
        glow.setColorAt(0.0, QColor(Colors.RED_DARK).lighter(100))
        glow.setColorAt(0.5, QColor(Colors.RED_PRIMARY))
        glow.setColorAt(1.0, QColor(Colors.RED_DARK))
        painter.fillRect(QRect(0, 0, rect.width(), 2), glow)

        super().paintEvent(event)


# ---------------------------------------------------------------------------
# Global stylesheet
# ---------------------------------------------------------------------------

STYLE_TEMPLATE = Template("""
QWidget {
    color: $text;
    font-family: 'Segoe UI', 'Inter', sans-serif;
    font-size: 13px;
}
QMainWindow {
    background-color: $bg;
}
QFrame#card {
    background-color: $panel;
    border: 1px solid $border;
    border-radius: 14px;
}
QFrame#card:hover {
    background-color: $panel_hover;
    border: 1px solid $border_light;
}
QLineEdit#fieldInput {
    background-color: $bg_secondary;
    border: 1px solid $border;
    border-radius: 9px;
    padding: 9px 12px;
    color: $text;
    selection-background-color: $red_primary;
}
QLineEdit#fieldInput:focus {
    border: 1px solid $red_primary;
}
QLineEdit#fieldInput[error="true"] {
    border: 1px solid $error;
}
QLineEdit#fieldInput::placeholder {
    color: $text_muted;
}
QPlainTextEdit#jsonPreview {
    background-color: $bg_secondary;
    border: 1px solid $border;
    border-radius: 12px;
    color: $text;
    padding: 4px;
}
QScrollBar:vertical {
    background: $bg_secondary;
    width: 10px;
    margin: 4px 2px 4px 0px;
    border-radius: 5px;
}
QScrollBar::handle:vertical {
    background: $border_light;
    border-radius: 5px;
    min-height: 24px;
}
QScrollBar::handle:vertical:hover {
    background: $red_dark;
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0px;
}
QScrollBar:horizontal {
    background: $bg_secondary;
    height: 10px;
    margin: 0px 4px 2px 4px;
    border-radius: 5px;
}
QScrollBar::handle:horizontal {
    background: $border_light;
    border-radius: 5px;
    min-width: 24px;
}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {
    width: 0px;
}
QMessageBox {
    background-color: $panel;
}
QMessageBox QLabel {
    color: $text;
    background: transparent;
}
QMessageBox QPushButton {
    background-color: $bg_secondary;
    border: 1px solid $border_light;
    border-radius: 6px;
    padding: 6px 18px;
    color: $text;
    min-width: 64px;
}
QMessageBox QPushButton:hover {
    background-color: $red_dark;
    border: 1px solid $red_primary;
}
QToolTip {
    background-color: $panel;
    color: $text;
    border: 1px solid $border_light;
    padding: 4px 6px;
}
""")


def build_stylesheet() -> str:
    return STYLE_TEMPLATE.substitute(
        text=Colors.TEXT,
        bg=Colors.BG,
        bg_secondary=Colors.BG_SECONDARY,
        panel=Colors.PANEL,
        panel_hover=Colors.PANEL_HOVER,
        border=Colors.BORDER,
        border_light=Colors.BORDER_LIGHT,
        red_primary=Colors.RED_PRIMARY,
        red_dark=Colors.RED_DARK,
        text_muted=Colors.TEXT_MUTED,
        error=Colors.ERROR,
    )


# ---------------------------------------------------------------------------
# Status model
# ---------------------------------------------------------------------------

STATUS_READY = "ready"
STATUS_LOADED = "loaded"
STATUS_UNSAVED = "unsaved"
STATUS_SAVED = "saved"
STATUS_CONFIG_READY = "config_ready"
STATUS_EXPORT_VERIFIED = "export_verified"
STATUS_EXPORT_FAILED = "export_failed"
STATUS_SIGNING = "signing"
STATUS_SIGNED = "signed"
STATUS_SIGN_FAILED = "sign_failed"
STATUS_VALIDATION_ERROR = "validation_error"
STATUS_ERROR = "error"

STATUS_META = {
    STATUS_READY: (Colors.TEXT_SECONDARY, "●  READY"),
    STATUS_LOADED: (Colors.RED_PRIMARY, "●  CONFIGURATION LOADED"),
    STATUS_UNSAVED: (Colors.WARNING, "●  UNSAVED CHANGES"),
    STATUS_SAVED: (Colors.SUCCESS, "✓  SAVED"),
    STATUS_CONFIG_READY: (Colors.RED_PRIMARY, "●  CONFIG READY"),
    STATUS_EXPORT_VERIFIED: (Colors.SUCCESS, "✓  EXPORT VERIFIED"),
    STATUS_EXPORT_FAILED: (Colors.ERROR, "✕  EXPORT FAILED"),
    STATUS_SIGNING: (Colors.WARNING, "●  SIGNING"),
    STATUS_SIGNED: (Colors.SUCCESS, "✓  SIGNED & READY"),
    STATUS_SIGN_FAILED: (Colors.ERROR, "✕  SIGNING FAILED"),
    STATUS_VALIDATION_ERROR: (Colors.WARNING, "⚠  VALIDATION ERROR"),
    STATUS_ERROR: (Colors.ERROR, "✕  ERROR"),
}


# ---------------------------------------------------------------------------
# Section title helper
# ---------------------------------------------------------------------------

def make_section_title(text: str) -> QWidget:
    container = QWidget()
    layout = QHBoxLayout(container)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(10)

    bar = QFrame()
    bar.setFixedSize(3, 16)
    bar.setStyleSheet(
        f"background-color:{Colors.RED_PRIMARY}; border-radius:1px;"
    )

    label = QLabel(text.upper())
    font = QFont("Segoe UI", 11)
    font.setBold(True)
    font.setLetterSpacing(QFont.AbsoluteSpacing, 1.4)
    label.setFont(font)
    label.setStyleSheet(f"color:{Colors.TEXT}; background:transparent;")

    layout.addWidget(bar)
    layout.addWidget(label)
    layout.addStretch(1)
    return container


# ---------------------------------------------------------------------------
# Main window
# ---------------------------------------------------------------------------

class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.config = ConfigManager()
        self._baseline_data = {"worker_url": "", "allowed_chat_id": ""}
        self._baseline_kind = STATUS_READY
        self._resign_warned_for = None
        self._last_export_path = None

        self.setWindowTitle("MR369 — Configurator")
        self.setWindowIcon(load_app_icon())
        self.resize(1100, 760)
        self.setMinimumSize(860, 640)

        self._build_ui()
        self._center_on_screen()
        self.set_status(STATUS_READY)
        self.update_preview()

    # -- layout construction --------------------------------------------

    def _build_ui(self):
        canvas = BackgroundCanvas()
        self.setCentralWidget(canvas)

        outer = QVBoxLayout(canvas)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        outer.addWidget(self._build_header())

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setStyleSheet("background: transparent;")

        content = QWidget()
        content.setStyleSheet("background: transparent;")
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(36, 26, 36, 26)
        content_layout.setSpacing(18)

        content_layout.addWidget(make_section_title("Configuration"))

        self.url_card = FieldCard("Worker URL", "https://your-worker.example.workers.dev")
        self.chat_card = FieldCard("Allowed Chat ID", "123456789")
        self.url_card.input.textChanged.connect(self._on_field_changed)
        self.chat_card.input.textChanged.connect(self._on_field_changed)
        content_layout.addWidget(self.url_card)
        content_layout.addWidget(self.chat_card)

        self.source_indicator = QLabel("")
        self.source_indicator.setWordWrap(True)
        self.source_indicator.setStyleSheet(
            f"color:{Colors.TEXT_MUTED}; background:transparent; font-size:11px;"
        )
        self.source_indicator.setVisible(False)
        content_layout.addWidget(self.source_indicator)

        content_layout.addWidget(self._build_button_row())

        self.action_message = QLabel("")
        self.action_message.setStyleSheet(f"color:{Colors.TEXT_SECONDARY}; background:transparent; font-size:12px;")
        self._msg_effect = QGraphicsOpacityEffect(self.action_message)
        self._msg_effect.setOpacity(0.0)
        self.action_message.setGraphicsEffect(self._msg_effect)
        content_layout.addWidget(self.action_message)

        self.export_card = ExportCard()
        self.export_card.setVisible(False)
        self.export_card.export_button.clicked.connect(self.handle_export_apk)
        self.export_card.open_folder_button.clicked.connect(self.handle_open_output_folder)
        content_layout.addWidget(self.export_card)

        content_layout.addSpacing(8)
        content_layout.addWidget(make_section_title("JSON Preview"))

        self.preview = CodeEditor()
        self.preview.setMinimumHeight(200)
        content_layout.addWidget(self.preview, 1)

        scroll.setWidget(content)
        outer.addWidget(scroll, 1)

        outer.addWidget(self._build_footer())

        self.setStyleSheet(build_stylesheet())

    def _build_header(self) -> QWidget:
        header = QWidget()
        header.setFixedHeight(92)
        header.setStyleSheet(
            f"background-color:{Colors.BG_SECONDARY}; border-bottom:1px solid {Colors.BORDER};"
        )
        layout = QHBoxLayout(header)
        layout.setContentsMargins(32, 14, 32, 14)
        layout.setSpacing(14)

        left = QVBoxLayout()
        left.setSpacing(3)

        logo_row = QHBoxLayout()
        logo_row.setSpacing(10)
        logo_row.addWidget(LogoWidget())

        badge = QWidget()
        badge_layout = QHBoxLayout(badge)
        badge_layout.setContentsMargins(9, 3, 10, 3)
        badge_layout.setSpacing(6)
        badge.setStyleSheet(
            f"background-color:{Colors.PANEL}; border:1px solid {Colors.BORDER_LIGHT}; border-radius:9px;"
        )
        badge_layout.addWidget(PulsingDot(Colors.SUCCESS, 7))
        badge_label = QLabel("CONFIGURATOR")
        badge_font = QFont("Segoe UI", 8)
        badge_font.setBold(True)
        badge_font.setLetterSpacing(QFont.AbsoluteSpacing, 1.0)
        badge_label.setFont(badge_font)
        badge_label.setStyleSheet(f"color:{Colors.TEXT_SECONDARY}; background:transparent;")
        badge_layout.addWidget(badge_label)
        logo_row.addWidget(badge)
        logo_row.addStretch(1)

        subtitle = QLabel("Android Configuration Studio")
        subtitle.setStyleSheet(f"color:{Colors.TEXT_SECONDARY}; background:transparent; font-size:11.5px;")

        left.addLayout(logo_row)
        left.addWidget(subtitle)

        layout.addLayout(left)
        layout.addStretch(1)
        return header

    def _build_button_row(self) -> QWidget:
        row = QWidget()
        layout = QHBoxLayout(row)
        layout.setContentsMargins(0, 4, 0, 0)
        layout.setSpacing(12)

        self.btn_open = AnimatedButton("OPEN CONFIG", "secondary")
        self.btn_save = AnimatedButton("SAVE CONFIG", "primary")
        self.btn_save_as = AnimatedButton("SAVE AS", "secondary")
        self.btn_reset = AnimatedButton("RESET", "ghost")

        self.btn_open.clicked.connect(self.handle_open)
        self.btn_save.clicked.connect(self.handle_save_config)
        self.btn_save_as.clicked.connect(self.handle_save_as)
        self.btn_reset.clicked.connect(self.handle_reset)

        layout.addWidget(self.btn_open)
        layout.addWidget(self.btn_save)
        layout.addWidget(self.btn_save_as)
        layout.addStretch(1)
        layout.addWidget(self.btn_reset)
        return row

    def _build_footer(self) -> QWidget:
        footer = QWidget()
        footer.setFixedHeight(42)
        footer.setStyleSheet(
            f"background-color:{Colors.BG_SECONDARY}; border-top:1px solid {Colors.BORDER};"
        )
        layout = QHBoxLayout(footer)
        layout.setContentsMargins(28, 0, 28, 0)
        layout.setSpacing(8)

        self.status_dot = PulsingDot(Colors.TEXT_SECONDARY, 8)
        self.status_label = QLabel("READY")
        status_font = QFont("Segoe UI", 9)
        status_font.setBold(True)
        self.status_label.setFont(status_font)
        # Sized for the longest possible status string so painted text
        # (which can render slightly wider than the layout sizeHint once
        # bold/letter-spaced) is never clipped by its own widget rect.
        widest = max((text for _, text in STATUS_META.values()), key=len)
        self.status_label.setMinimumWidth(
            self.status_label.fontMetrics().horizontalAdvance(widest) + 12
        )

        layout.addWidget(self.status_dot)
        layout.addWidget(self.status_label)
        layout.addStretch(1)

        brand = QLabel("MR369 © 2026")
        brand.setStyleSheet(f"color:{Colors.TEXT_MUTED}; background:transparent; font-size:11px;")
        layout.addWidget(brand)
        return footer

    def _center_on_screen(self):
        screen = QApplication.primaryScreen()
        if screen is None:
            return
        geo = screen.availableGeometry()
        frame = self.frameGeometry()
        frame.moveCenter(geo.center())
        self.move(frame.topLeft())

    # -- status -----------------------------------------------------------

    def set_status(self, kind: str):
        color, text = STATUS_META[kind]
        self.status_dot.set_color(color)
        self.status_label.setStyleSheet(f"color:{color}; background:transparent;")
        self.status_label.setText(text)

    def _show_action_message(self, text: str, error: bool = False, transient: bool = True):
        color = Colors.ERROR if error else Colors.TEXT_SECONDARY
        if not error and text.startswith("✓"):
            color = Colors.SUCCESS
        self.action_message.setStyleSheet(f"color:{color}; background:transparent; font-size:12px;")
        self.action_message.setText(text)

        fade_in = QPropertyAnimation(self._msg_effect, b"opacity", self)
        fade_in.setDuration(220)
        fade_in.setStartValue(self._msg_effect.opacity())
        fade_in.setEndValue(1.0)
        fade_in.setEasingCurve(QEasingCurve.OutCubic)
        self._msg_fade_in = fade_in
        fade_in.start()

        if transient:
            QTimer.singleShot(2600, self._fade_action_message)

    def _fade_action_message(self):
        fade_out = QPropertyAnimation(self._msg_effect, b"opacity", self)
        fade_out.setDuration(500)
        fade_out.setStartValue(self._msg_effect.opacity())
        fade_out.setEndValue(0.0)
        fade_out.setEasingCurve(QEasingCurve.InCubic)
        self._msg_fade_out = fade_out
        fade_out.start()

    # -- preview ------------------------------------------------------------

    def update_preview(self):
        text = ConfigManager.to_json_str(self.url_card.text(), self.chat_card.text())
        cursor_pos = self.preview.textCursor().position()
        self.preview.setPlainText(text)
        cursor = self.preview.textCursor()
        cursor.setPosition(min(cursor_pos, len(text)))
        self.preview.setTextCursor(cursor)

    # -- field change tracking ----------------------------------------------

    def _current_field_data(self) -> dict:
        return {
            "worker_url": self.url_card.text(),
            "allowed_chat_id": self.chat_card.text(),
        }

    def _on_field_changed(self, *_):
        self.update_preview()
        self.url_card.set_error(None)
        self.chat_card.set_error(None)
        if self._current_field_data() == self._baseline_data:
            self.set_status(self._baseline_kind)
        else:
            self.set_status(STATUS_UNSAVED)

    # -- actions --------------------------------------------------------

    OPEN_FILTER = "Config or APK (*.json *.apk);;JSON Files (*.json);;Android APK (*.apk);;All Files (*)"
    JSON_SAVE_FILTER = "JSON Files (*.json);;All Files (*)"
    APK_EXPORT_FILTER = "Android APK (*.apk)"

    def _update_mode_ui(self):
        """Refreshes everything that depends on whether the currently
        loaded config came from a plain JSON file or from inside an APK.
        Called after every open/reset."""
        is_apk = self.config.source_kind == "apk" and bool(self.config.current_path)

        if is_apk:
            name = os.path.basename(self.config.current_path)
            self.source_indicator.setText(
                f"Editing {ConfigManager.APK_INTERNAL_PATH}  inside  {name}  "
                "— SAVE CONFIG only confirms values; use EXPORT APK to build a file."
            )
            self.source_indicator.setVisible(True)
            self.export_card.setVisible(True)
            self.btn_save_as.setVisible(False)
        else:
            self.source_indicator.setVisible(False)
            self.export_card.setVisible(False)
            self.btn_save_as.setVisible(True)

        # A fresh open/reset always starts a fresh export lifecycle.
        self.export_card.pipeline.reset()
        self.export_card.output_path_label.setVisible(False)
        self.export_card.open_folder_button.setVisible(False)
        self.export_card.sign_status_label.setVisible(False)
        self.export_card.set_sign_error(None)
        self._last_export_path = None

    def handle_open(self):
        start_dir = os.path.dirname(self.config.current_path) if self.config.current_path else os.getcwd()
        path, _ = QFileDialog.getOpenFileName(self, "Open Configuration", start_dir, self.OPEN_FILTER)
        if not path:
            return
        try:
            data = self.config.load(path)
        except ConfigError as exc:
            self.set_status(STATUS_ERROR)
            self._show_action_message("Failed to open configuration.", error=True)
            QMessageBox.critical(self, "Failed to Open File", str(exc))
            return
        except Exception as exc:  # pragma: no cover - defensive
            traceback.print_exc()
            self.set_status(STATUS_ERROR)
            QMessageBox.critical(self, "Failed to Open File", f"An unexpected error occurred:\n{exc}")
            return

        self._set_fields_silently(data["worker_url"], data["allowed_chat_id"])
        self.url_card.set_error(None)
        self.chat_card.set_error(None)
        self._baseline_data = dict(data)
        self._baseline_kind = STATUS_LOADED
        self.set_status(STATUS_LOADED)
        self.update_preview()
        self._update_mode_ui()

        basename = os.path.basename(path)
        if self.config.source_kind == "apk":
            self.setWindowTitle(f"MR369 — {basename} ({ConfigManager.APK_INTERNAL_PATH})")
            if not self.config.apk_entry_existed:
                self._show_action_message(
                    f"{ConfigManager.APK_INTERNAL_PATH} not found in this APK — it will be added on export."
                )
            else:
                self._show_action_message(f"Loaded config from {basename}")
        else:
            self.setWindowTitle(f"MR369 — {basename}")
            self._show_action_message(f"Loaded {basename}")

    # -- SAVE CONFIG: validates + commits values. Never touches an APK. ---

    def handle_save_config(self):
        if self.config.source_kind == "apk":
            self._commit_apk_working_config()
        else:
            self._save_json_direct(save_as=False)

    def handle_save_as(self):
        if self.config.source_kind == "apk":
            return  # button is hidden in this mode; defensive no-op
        self._save_json_direct(save_as=True)

    def _validate_fields(self) -> bool:
        worker_url = self.url_card.text().strip()
        chat_id = self.chat_card.text().strip()
        ok_url, msg_url = ConfigManager.validate_worker_url(worker_url)
        ok_chat, msg_chat = ConfigManager.validate_chat_id(chat_id)
        self.url_card.set_error(None if ok_url else msg_url)
        self.chat_card.set_error(None if ok_chat else msg_chat)
        if not (ok_url and ok_chat):
            self.set_status(STATUS_VALIDATION_ERROR)
            self._show_action_message("Please fix the highlighted fields.", error=True)
            return False
        return True

    def _commit_apk_working_config(self):
        if not self._validate_fields():
            return
        worker_url = self.url_card.text().strip()
        chat_id = self.chat_card.text().strip()

        self.config.data = {"worker_url": worker_url, "allowed_chat_id": chat_id}
        self._baseline_data = {"worker_url": worker_url, "allowed_chat_id": chat_id}
        self._baseline_kind = STATUS_CONFIG_READY
        self.set_status(STATUS_CONFIG_READY)
        self._show_action_message("Configuration confirmed — use Export APK to build the file.")

    def _save_json_direct(self, save_as: bool):
        if not self._validate_fields():
            return
        worker_url = self.url_card.text().strip()
        chat_id = self.chat_card.text().strip()

        path = self.config.current_path if self.config.source_kind == "json" else None
        if save_as or not path:
            start_dir = os.path.dirname(path) if path else os.getcwd()
            default_name = os.path.basename(path) if path else DEFAULT_CONFIG_FILENAME
            default_path = os.path.join(start_dir, default_name)

            chosen, _used_filter = QFileDialog.getSaveFileName(
                self, "Save Configuration", default_path, self.JSON_SAVE_FILTER, self.JSON_SAVE_FILTER
            )
            if not chosen:
                return
            if not os.path.splitext(chosen)[1]:
                chosen += ".json"
            path = chosen

        self._show_action_message("Saving...", transient=False)
        QApplication.processEvents()

        try:
            self.config.save(path, worker_url, chat_id)
        except ConfigError as exc:
            self.set_status(STATUS_ERROR)
            self._show_action_message("Save failed.", error=True)
            QMessageBox.critical(self, "Save Failed", str(exc))
            return
        except Exception as exc:  # pragma: no cover - defensive
            traceback.print_exc()
            self.set_status(STATUS_ERROR)
            QMessageBox.critical(self, "Save Failed", f"An unexpected error occurred:\n{exc}")
            return

        self._baseline_data = {"worker_url": worker_url, "allowed_chat_id": chat_id}
        self._baseline_kind = STATUS_SAVED
        self.set_status(STATUS_SAVED)
        self._update_mode_ui()
        self.setWindowTitle(f"MR369 — {os.path.basename(path)}")
        QTimer.singleShot(300, lambda: self._show_action_message("✓ Configuration saved"))

    # -- EXPORT APK: the only flow that ever writes an APK. Always a NEW
    #    file; the originally opened APK is opened read-only and never
    #    modified, renamed, or overwritten. ---------------------------------

    def handle_export_apk(self):
        if self.config.source_kind != "apk" or not self.config.current_path:
            return

        if not self._validate_fields():
            self.export_card.pipeline.reset()
            return

        build_tools = self.export_card.build_tools_field.text().strip()
        tool_status = ApkSigner.tool_status(build_tools)

        # zipalign is now MANDATORY for every export, not just signed ones:
        # rebuilding the archive with assets/app_config.json at a different
        # size shifts every later entry's byte offset, which breaks the
        # 4-byte alignment the original build established. Without
        # repairing that, the export is very likely to fail to install
        # ("There was a problem parsing the package") even though it opens
        # fine as a plain ZIP. Refuse to produce output we can't back up
        # rather than silently shipping a probably-broken file.
        if not tool_status["zipalign"]:
            QMessageBox.critical(
                self, "zipalign Not Found",
                "MR369 could not find zipalign in the configured Build-Tools folder.\n\n"
                "zipalign is required to repair the ZIP alignment that gets disturbed "
                "whenever the config file inside the APK changes size. Without it, "
                "the exported APK is very likely to fail to install with an error "
                "like \"There was a problem parsing the package\" — so MR369 will "
                "not produce a file it can't verify.\n\n"
                "Install Android SDK build-tools, or point 'Build-Tools' at the "
                "folder containing zipalign, then try exporting again.",
            )
            return

        if self.export_card.signing_requested():
            sign_ok, sign_reason = self._validate_signing_inputs()
            if not sign_ok:
                self.export_card.set_sign_error(sign_reason)
                return
            self.export_card.set_sign_error(None)

        worker_url = self.url_card.text().strip()
        chat_id = self.chat_card.text().strip()

        source_path = self.config.current_path
        source_dir = os.path.dirname(source_path) or os.getcwd()
        source_base, source_ext = os.path.splitext(os.path.basename(source_path))
        default_export_path = os.path.join(source_dir, f"{source_base}-export{source_ext or '.apk'}")

        chosen, used_filter = QFileDialog.getSaveFileName(
            self, "Export APK As", default_export_path, self.APK_EXPORT_FILTER, self.APK_EXPORT_FILTER
        )
        if not chosen:
            return

        # Export is ALWAYS .apk. Normalize unconditionally — never let a
        # typed ".json" (or anything else) turn this into a non-apk file;
        # this dialog only ever offers the APK filter in the first place.
        stem, ext = os.path.splitext(chosen)
        if ext.lower() != ".apk":
            chosen = stem + ".apk"
        dest_path = chosen

        if os.path.normcase(os.path.abspath(dest_path)) == os.path.normcase(os.path.abspath(source_path)):
            QMessageBox.critical(
                self, "Invalid Export Destination",
                "The export destination must be different from the original APK.\n"
                "The original file is never modified — please choose another name or folder.",
            )
            return

        self.export_card.output_path_label.setVisible(False)
        self.export_card.open_folder_button.setVisible(False)
        self.export_card.sign_status_label.setVisible(False)
        self.export_card.pipeline.reset()
        self.export_card.pipeline.set_stage("preparing")
        self.set_status(STATUS_CONFIG_READY)
        QApplication.processEvents()

        if not os.path.isfile(source_path):
            self.export_card.pipeline.set_stage("preparing", failed_reason="The original APK could not be found anymore.")
            self.set_status(STATUS_EXPORT_FAILED)
            return

        self._export_ctx = {
            "source_path": source_path,
            "dest_path": dest_path,
            "worker_url": worker_url,
            "chat_id": chat_id,
            "build_tools": build_tools,
            "tool_status": tool_status,
        }
        QTimer.singleShot(150, self._export_step_create)

    def _validate_signing_inputs(self):
        keystore = self.export_card.keystore_field.text().strip()
        alias = self.export_card.alias_field.text().strip()
        store_password = self.export_card.store_password_field.text()
        build_tools = self.export_card.build_tools_field.text().strip()

        if not keystore or not os.path.isfile(keystore):
            return False, "Select a valid keystore file."
        if not alias:
            return False, "Enter the key alias to sign with."
        if not store_password:
            return False, "Enter the keystore password."
        if not ApkSigner.tools_present(build_tools):
            return False, (
                "Point 'Build-Tools' at a valid Android SDK build-tools folder "
                "(one containing zipalign and apksigner)."
            )
        return True, ""

    # -- the export pipeline itself: one method per stage, chained via ------
    #    QTimer so each stage's state is visibly painted before the next
    #    one runs. Every stage that touches the output file is followed
    #    immediately by an independent re-check of what actually landed
    #    on disk — nothing here is assumed to have worked just because a
    #    prior call returned without raising.

    def _export_step_create(self):
        ctx = self._export_ctx
        self.export_card.pipeline.set_stage("created")
        QApplication.processEvents()
        try:
            payload, stripped = self.config.export_apk(
                ctx["source_path"], ctx["dest_path"], ctx["worker_url"], ctx["chat_id"]
            )
        except ConfigError as exc:
            self._fail_export("created", str(exc), delete_output=False)
            return
        except Exception as exc:  # pragma: no cover - defensive
            traceback.print_exc()
            self._fail_export("created", f"Unexpected error: {exc}", delete_output=False)
            return
        ctx["expected_payload"] = payload
        ctx["stripped_entries"] = stripped
        QTimer.singleShot(150, self._export_step_structure)

    def _export_step_structure(self):
        ctx = self._export_ctx
        self.export_card.pipeline.set_stage("structure")
        QApplication.processEvents()
        ok, reason = self.config.check_structure(ctx["source_path"], ctx["dest_path"], ctx["stripped_entries"])
        if not ok:
            self._fail_export("structure", reason)
            return
        QTimer.singleShot(150, self._export_step_config)

    def _export_step_config(self):
        ctx = self._export_ctx
        self.export_card.pipeline.set_stage("config")
        QApplication.processEvents()
        ok, reason = self.config.verify_apk_export(ctx["dest_path"], ctx["expected_payload"])
        if not ok:
            self._fail_export("config", reason)
            return
        QTimer.singleShot(150, self._export_step_manifest)

    def _export_step_manifest(self):
        ctx = self._export_ctx
        self.export_card.pipeline.set_stage("manifest")
        QApplication.processEvents()
        if not ctx["tool_status"]["aapt2"]:
            self.export_card.pipeline.mark_skipped("manifest")
            ctx["manifest_confirmed"] = False
            QTimer.singleShot(150, self._export_step_zipalign)
            return
        ok, detail = ApkSigner.check_manifest(ctx["dest_path"], ctx["build_tools"])
        if not ok:
            self._fail_export("manifest", f"AndroidManifest.xml failed to parse:\n{detail}")
            return
        ctx["manifest_confirmed"] = True
        QTimer.singleShot(150, self._export_step_zipalign)

    def _export_step_zipalign(self):
        ctx = self._export_ctx
        self.export_card.pipeline.set_stage("zipalign")
        QApplication.processEvents()
        try:
            ApkSigner.zipalign_apk(ctx["dest_path"], ctx["build_tools"])
        except ConfigError as exc:
            self._fail_export("zipalign", str(exc))
            return
        ok, detail = ApkSigner.check_zipalign(ctx["dest_path"], ctx["build_tools"])
        if not ok:
            self._fail_export("zipalign", f"Alignment check failed after zipalign:\n{detail}")
            return
        QTimer.singleShot(150, self._export_step_sign_if_requested)

    def _export_step_sign_if_requested(self):
        ctx = self._export_ctx
        if self.export_card.signing_requested():
            self.export_card.sign_status_label.setStyleSheet(
                f"color:{Colors.TEXT_SECONDARY}; background:transparent; font-size:11.5px;"
            )
            self.export_card.sign_status_label.setText("🔏 Signing…")
            self.export_card.sign_status_label.setVisible(True)
            QApplication.processEvents()

            keystore = self.export_card.keystore_field.text().strip()
            alias = self.export_card.alias_field.text().strip()
            store_password = self.export_card.store_password_field.text()
            key_password = self.export_card.get_key_password()

            try:
                ApkSigner.sign(ctx["dest_path"], keystore, alias, store_password, key_password, ctx["build_tools"])
            except ConfigError as exc:
                self.export_card.sign_status_label.setStyleSheet(
                    f"color:{Colors.ERROR}; background:transparent; font-size:11.5px; font-weight:600;"
                )
                self.export_card.sign_status_label.setText(f"✕ Signing failed — {exc}")
                # Content is still valid, just unsigned — keep the file.
                self._fail_export("signature", str(exc), delete_output=False)
                return
        QTimer.singleShot(150, self._export_step_signature)

    def _export_step_signature(self):
        ctx = self._export_ctx
        self.export_card.pipeline.set_stage("signature")
        QApplication.processEvents()

        if not ctx["tool_status"]["apksigner"]:
            self.export_card.pipeline.mark_skipped("signature")
            ctx["signature_confirmed"] = False
            QTimer.singleShot(150, self._export_step_installable)
            return

        ok, detail = ApkSigner.check_signature(ctx["dest_path"], ctx["build_tools"])
        ctx["signature_confirmed"] = ok
        ctx["signature_detail"] = detail

        if self.export_card.signing_requested():
            if not ok:
                self._fail_export(
                    "signature", f"Signature verification failed after signing:\n{detail}", delete_output=False
                )
                return
            # ok and signing was requested -> a genuine pass; set_stage()
            # in _export_step_installable will correctly paint it "done".
        else:
            # Not asked to sign, so apksigner correctly reporting "unsigned"
            # here is expected, not a failure — but it's still NOT a
            # confirmed-signed pass, so it gets the same amber treatment
            # as a skipped check rather than being painted green.
            self.export_card.pipeline.mark_skipped("signature")

        QTimer.singleShot(150, self._export_step_installable)

    def _export_step_installable(self):
        ctx = self._export_ctx
        self.export_card.pipeline.set_stage("installable")

        signed_and_valid = ctx.get("signature_confirmed") is True
        if not signed_and_valid:
            # Structurally sound and aligned, but not confirmed installable
            # — honestly distinct from full success, never shown as green.
            self.export_card.pipeline.mark_skipped("installable")

        self._last_export_path = ctx["dest_path"]

        if signed_and_valid:
            self.set_status(STATUS_SIGNED if self.export_card.signing_requested() else STATUS_EXPORT_VERIFIED)
            verdict = "✓ Structurally valid, aligned, and signed — should install normally."
            path_color = Colors.SUCCESS
        else:
            self.set_status(STATUS_EXPORT_VERIFIED)
            if not self.export_card.signing_requested():
                verdict = "⚠ Structurally valid and aligned, but UNSIGNED — Android will refuse to install this until it's signed."
            else:
                verdict = "⚠ Structurally valid and aligned, but the signature could not be independently confirmed (apksigner not found)."
            path_color = Colors.WARNING

        self.export_card.output_path_label.setText(f"{verdict}\n{ctx['dest_path']}")
        self.export_card.output_path_label.setStyleSheet(
            f"color:{path_color}; background:transparent; font-size:11.5px;"
        )
        self.export_card.output_path_label.setVisible(True)
        self.export_card.open_folder_button.setVisible(True)

        if signed_and_valid:
            self.export_card.sign_status_label.setStyleSheet(
                f"color:{Colors.SUCCESS}; background:transparent; font-size:11.5px; font-weight:600;"
            )
            self.export_card.sign_status_label.setText("✓ Signed & zipaligned — ready to install")
            self.export_card.sign_status_label.setVisible(True)
            self._show_action_message("✓ APK exported, verified, and signed")
        else:
            self._show_action_message("APK exported and structurally verified — see status for install readiness")
            if not self.export_card.signing_requested() and self._resign_warned_for != ctx["dest_path"]:
                self._resign_warned_for = ctx["dest_path"]
                QTimer.singleShot(400, lambda: self._show_apk_resign_warning(os.path.basename(ctx["dest_path"])))

    def _fail_export(self, stage_key: str, reason: str, delete_output: bool = True):
        if delete_output:
            dest = self._export_ctx.get("dest_path") if hasattr(self, "_export_ctx") else None
            if dest:
                try:
                    if os.path.exists(dest):
                        os.remove(dest)
                except OSError:
                    pass
        self.export_card.pipeline.set_stage(stage_key, failed_reason=reason)
        self.set_status(STATUS_EXPORT_FAILED)
        QMessageBox.critical(self, "Export Failed", reason)

    def handle_open_output_folder(self):
        if not self._last_export_path or not os.path.exists(self._last_export_path):
            return
        folder = os.path.dirname(self._last_export_path)
        QDesktopServices.openUrl(QUrl.fromLocalFile(folder))

    def _show_apk_resign_warning(self, apk_name: str):
        QMessageBox.information(
            self, "Signing Required Before Install",
            f"{apk_name} is structurally valid and correctly aligned, but is not "
            "signed — Android refuses to install any APK without a valid "
            "signature, sideloaded or not.\n\n"
            "Sign it with Android SDK build-tools:\n\n"
            f"  apksigner sign --ks your-keystore.jks \"{apk_name}\"\n\n"
            "Tip: check \"Also sign this APK with my key\" above and MR369 can do "
            "this for you next time.\n\n"
            "The original APK you opened was never modified.",
        )

    def handle_reset(self):
        reply = QMessageBox.question(
            self, "Reset Configuration",
            "This will clear both fields. This cannot be undone.\n\nContinue?",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        )
        if reply != QMessageBox.Yes:
            return

        self._set_fields_silently("", "")
        self.url_card.set_error(None)
        self.chat_card.set_error(None)
        self.config.current_path = None
        self.config.source_kind = "json"
        self._resign_warned_for = None
        self._baseline_data = {"worker_url": "", "allowed_chat_id": ""}
        self._baseline_kind = STATUS_READY
        self.set_status(STATUS_READY)
        self.update_preview()
        self._update_mode_ui()
        self.setWindowTitle("MR369 — Configurator")
        self._show_action_message("Configuration reset.")

    def _set_fields_silently(self, worker_url: str, chat_id: str):
        self.url_card.input.blockSignals(True)
        self.chat_card.input.blockSignals(True)
        self.url_card.set_text(worker_url)
        self.chat_card.set_text(chat_id)
        self.url_card.input.blockSignals(False)
        self.chat_card.input.blockSignals(False)

    # -- unsaved changes guard on close -----------------------------------

    def closeEvent(self, event):
        if self._current_field_data() != self._baseline_data:
            reply = QMessageBox.question(
                self, "Unsaved Changes",
                "You have unsaved changes. Are you sure you want to exit?",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
            )
            if reply != QMessageBox.Yes:
                event.ignore()
                return
        event.accept()


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def install_exception_hook():
    def hook(exc_type, exc_value, exc_tb):
        traceback.print_exception(exc_type, exc_value, exc_tb)
        try:
            QMessageBox.critical(
                None, "Unexpected Error",
                f"An unexpected error occurred:\n\n{exc_value}",
            )
        except Exception:
            pass
    sys.excepthook = hook


def main():
    try:
        QApplication.setHighDpiScaleFactorRoundingPolicy(
            Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
        )
    except Exception:
        pass

    app = QApplication(sys.argv)
    app.setApplicationName("MR369")
    app.setOrganizationName("MR369")
    app.setStyle("Fusion")
    app.setStyleSheet(build_stylesheet())

    install_exception_hook()

    window = MainWindow()
    window.show()

    sys.exit(app.exec())


if __name__ == "__main__":
    main()
