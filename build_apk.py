#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
build_apk.py — ساخت فایل APK پروژه Mobile Backup بدون نیاز به Android Studio.

این اسکریپت خودش Gradle و Android SDK Command-line Tools لازم رو (در صورت نبودن)
دانلود و آماده می‌کنه، پروژه رو Build می‌کنه، و مسیر فایل APK نهایی رو نشون می‌ده.

فقط به موارد زیر نیاز دارید:
  - Python 3.8 یا بالاتر (از قبل روی سیستم شما نصبه، چون همین اسکریپت داره اجرا می‌شه)
  - یک JDK نسخه 17 یا بالاتر، نصب‌شده و در PATH
  - اتصال اینترنت (فقط برای دانلود Gradle و Android SDK، نه برای خودِ برنامه)

استفاده‌ی ساده:
    python build_apk.py

گزینه‌های بیشتر:
    python build_apk.py --help
"""

from __future__ import annotations

import argparse
import os
import platform
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import urllib.request
import urllib.error
import zipfile
from pathlib import Path

# ---------------------------------------------------------------------------
# ثابت‌ها — این نسخه‌ها باید با app/build.gradle.kts و gradle/wrapper هماهنگ بمونن
# ---------------------------------------------------------------------------

GRADLE_VERSION = "8.7"
GRADLE_URL = f"https://services.gradle.org/distributions/gradle-{GRADLE_VERSION}-bin.zip"

ANDROID_PLATFORM = "platforms;android-34"
ANDROID_BUILD_TOOLS = "build-tools;34.0.0"
ANDROID_PLATFORM_TOOLS = "platform-tools"

# نسخه‌ی پیش‌فرض Command-line Tools. اگه این لینک از کار افتاده بود (Google گاهی
# نسخه‌ی جدیدتر منتشر می‌کنه)، با --cmdline-tools-url یه لینک تازه از این صفحه بدید:
# https://developer.android.com/studio#command-tools
CMDLINE_TOOLS_VERSION_TAG = "11076708"
CMDLINE_TOOLS_BASE = "https://dl.google.com/android/repository"

MIN_JAVA_VERSION = 17


# ---------------------------------------------------------------------------
# چاپ پیام‌ها
# ---------------------------------------------------------------------------

def log(msg: str) -> None:
    print(f"[..] {msg}")


def ok(msg: str) -> None:
    print(f"[OK] {msg}")


def warn(msg: str) -> None:
    print(f"[!!] {msg}")


def fail(msg: str) -> None:
    print(f"[XX] {msg}", file=sys.stderr)


class BuildError(Exception):
    """خطای قابل‌فهم برای کاربر — پیام فارسیِ داخلش مستقیم چاپ می‌شه."""


# ---------------------------------------------------------------------------
# ابزارهای عمومی
# ---------------------------------------------------------------------------

def is_windows() -> bool:
    return platform.system() == "Windows"


def is_macos() -> bool:
    return platform.system() == "Darwin"


def make_executable(path: Path) -> None:
    if is_windows():
        return
    current = os.stat(path).st_mode
    os.chmod(path, current | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def download(url: str, dest: Path) -> None:
    """دانلود یک فایل با نمایش درصد پیشرفت، بدون هیچ Dependency خارجی."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    log(f"در حال دانلود: {url}")
    try:
        with urllib.request.urlopen(url, timeout=60) as response:
            total = response.getheader("Content-Length")
            total = int(total) if total else None
            downloaded = 0
            chunk_size = 1024 * 256
            tmp_path = dest.with_suffix(dest.suffix + ".part")
            last_percent_shown = -1
            with open(tmp_path, "wb") as f:
                while True:
                    chunk = response.read(chunk_size)
                    if not chunk:
                        break
                    f.write(chunk)
                    downloaded += len(chunk)
                    if total:
                        percent = int(downloaded * 100 / total)
                        if percent != last_percent_shown and percent % 10 == 0:
                            print(f"    {percent}%")
                            last_percent_shown = percent
            tmp_path.replace(dest)
    except urllib.error.HTTPError as e:
        raise BuildError(
            f"دانلود ناموفق بود (کد {e.code}) از آدرس:\n  {url}\n"
            "اگه این لینک منقضی شده، آدرس تازه رو از صفحه‌ی رسمی بگیرید و با پارامتر "
            "مربوطه (--cmdline-tools-url یا مشابه) به اسکریپت بدید."
        ) from e
    except urllib.error.URLError as e:
        raise BuildError(
            f"اتصال به اینترنت برای دانلود برقرار نشد:\n  {url}\nخطا: {e}"
        ) from e


def extract_zip(zip_path: Path, dest_dir: Path) -> None:
    dest_dir.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_path, "r") as zf:
        zf.extractall(dest_dir)


def run(cmd: list[str], cwd: Path | None = None, env: dict | None = None,
        input_text: str | None = None) -> int:
    """اجرای یک دستور با نمایش زنده‌ی خروجی (بدون قایم کردن پیشرفت Gradle/sdkmanager)."""
    printable = " ".join(str(c) for c in cmd)
    log(f"در حال اجرا: {printable}")
    result = subprocess.run(
        cmd,
        cwd=str(cwd) if cwd else None,
        env=env,
        input=input_text,
        text=True if input_text is not None else None,
    )
    return result.returncode


# ---------------------------------------------------------------------------
# مرحله ۱ — بررسی JDK
# ---------------------------------------------------------------------------

def check_java() -> str:
    """برمی‌گردونه JAVA_HOME معتبر، یا در صورت نبود JDK مناسب، BuildError پرتاب می‌کنه."""
    java_home = os.environ.get("JAVA_HOME")
    java_exe = "java.exe" if is_windows() else "java"

    candidate = None
    if java_home:
        p = Path(java_home) / "bin" / java_exe
        if p.exists():
            candidate = str(p)
    if candidate is None:
        found = shutil.which("java")
        if found:
            candidate = found

    if candidate is None:
        raise BuildError(
            "هیچ JDK ای پیدا نشد.\n"
            f"لطفاً یک JDK نسخه {MIN_JAVA_VERSION} یا بالاتر نصب کنید (مثلاً Eclipse Temurin):\n"
            "  https://adoptium.net/temurin/releases/?version=17\n"
            "بعد از نصب، مطمئن شوید 'java' در PATH سیستم شما در دسترسه و دوباره اسکریپت رو اجرا کنید."
        )

    try:
        result = subprocess.run(
            [candidate, "-version"], capture_output=True, text=True, timeout=15
        )
        version_output = (result.stderr or "") + (result.stdout or "")
    except Exception as e:
        raise BuildError(f"اجرای java برای بررسی نسخه ناموفق بود: {e}")

    match = re.search(r'version "(\d+)(?:\.(\d+))?', version_output)
    if not match:
        warn("نسخه‌ی Java قابل تشخیص نبود؛ ادامه می‌دیم و امیدواریم مشکلی نباشه.")
        return java_home or str(Path(candidate).parent.parent)

    major = int(match.group(1))
    # نسخه‌های قدیمی جاوا با الگوی "1.8" گزارش می‌شدن؛ اون حالت رو هم پوشش می‌دیم.
    if major == 1 and match.group(2):
        major = int(match.group(2))

    if major < MIN_JAVA_VERSION:
        raise BuildError(
            f"نسخه‌ی Java شما {major} است، ولی این پروژه به {MIN_JAVA_VERSION} یا بالاتر نیاز داره.\n"
            "لطفاً یک JDK جدیدتر نصب کنید: https://adoptium.net/temurin/releases/?version=17"
        )

    resolved_home = java_home or str(Path(candidate).parent.parent)
    ok(f"JDK پیدا شد (نسخه {major}) — {resolved_home}")
    return resolved_home


# ---------------------------------------------------------------------------
# مرحله ۲ — آماده‌سازی Gradle (بدون نیاز به نصب جداگانه)
# ---------------------------------------------------------------------------

def ensure_gradle(cache_dir: Path) -> Path:
    gradle_root = cache_dir / f"gradle-{GRADLE_VERSION}"
    gradle_bin = gradle_root / "bin" / ("gradle.bat" if is_windows() else "gradle")

    if gradle_bin.exists():
        ok(f"Gradle {GRADLE_VERSION} از قبل آماده است.")
        make_executable(gradle_bin)
        return gradle_bin

    log(f"Gradle {GRADLE_VERSION} پیدا نشد — در حال دانلود (حدود ۱۵۰ مگابایت)...")
    zip_path = cache_dir / f"gradle-{GRADLE_VERSION}-bin.zip"
    if not zip_path.exists():
        download(GRADLE_URL, zip_path)
    extract_zip(zip_path, cache_dir)

    if not gradle_bin.exists():
        raise BuildError(
            f"بعد از استخراج، فایل اجرایی Gradle در مسیر مورد انتظار پیدا نشد:\n  {gradle_bin}"
        )

    make_executable(gradle_bin)
    ok(f"Gradle {GRADLE_VERSION} آماده شد.")
    return gradle_bin


# ---------------------------------------------------------------------------
# مرحله ۳ — آماده‌سازی Android SDK
# ---------------------------------------------------------------------------

def find_existing_sdk() -> Path | None:
    for env_name in ("ANDROID_HOME", "ANDROID_SDK_ROOT"):
        value = os.environ.get(env_name)
        if value and Path(value).exists():
            return Path(value)
    return None


def cmdline_tools_url() -> str:
    tag = CMDLINE_TOOLS_VERSION_TAG
    if is_windows():
        osname = "win"
    elif is_macos():
        osname = "mac"
    else:
        osname = "linux"
    return f"{CMDLINE_TOOLS_BASE}/commandlinetools-{osname}-{tag}_latest.zip"


def ensure_sdkmanager(sdk_dir: Path, cmdline_tools_url_override: str | None) -> Path:
    """
    سازمان‌دهی صحیح Android SDK اینه که sdkmanager توی مسیر زیر باشه:
        <sdk_dir>/cmdline-tools/latest/bin/sdkmanager
    چون sdkmanager از روی مسیر خودش، ریشه‌ی SDK رو پیدا می‌کنه.
    """
    exe_name = "sdkmanager.bat" if is_windows() else "sdkmanager"
    sdkmanager_path = sdk_dir / "cmdline-tools" / "latest" / "bin" / exe_name
    if sdkmanager_path.exists():
        ok("Android SDK Command-line Tools از قبل آماده است.")
        make_executable(sdkmanager_path)
        return sdkmanager_path

    url = cmdline_tools_url_override or cmdline_tools_url()
    log("Android SDK Command-line Tools پیدا نشد — در حال دانلود...")

    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        zip_path = tmp_path / "cmdline-tools.zip"
        download(url, zip_path)
        extract_dir = tmp_path / "extracted"
        extract_zip(zip_path, extract_dir)

        # فایل zip یک پوشه‌ی "cmdline-tools" در ریشه داره؛ باید محتواش رو به
        # <sdk_dir>/cmdline-tools/latest منتقل کنیم.
        inner = extract_dir / "cmdline-tools"
        if not inner.exists():
            raise BuildError(
                "ساختار فایل دانلودشده‌ی Command-line Tools غیرمنتظره بود؛ "
                "احتمالاً لینک منقضی یا اشتباهه. آدرس تازه رو با --cmdline-tools-url بدید:\n"
                "  https://developer.android.com/studio#command-tools"
            )

        target = sdk_dir / "cmdline-tools" / "latest"
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists():
            shutil.rmtree(target)
        shutil.move(str(inner), str(target))

    if not sdkmanager_path.exists():
        raise BuildError(f"بعد از استخراج، sdkmanager در مسیر مورد انتظار پیدا نشد:\n  {sdkmanager_path}")

    make_executable(sdkmanager_path)
    for extra in ("avdmanager", "avdmanager.bat", "apkanalyzer", "apkanalyzer.bat"):
        p = sdkmanager_path.parent / extra
        if p.exists():
            make_executable(p)

    ok("Android SDK Command-line Tools آماده شد.")
    return sdkmanager_path


def install_sdk_packages(sdkmanager_path: Path, sdk_dir: Path, java_home: str) -> None:
    env = os.environ.copy()
    env["JAVA_HOME"] = java_home
    env["ANDROID_HOME"] = str(sdk_dir)
    env["ANDROID_SDK_ROOT"] = str(sdk_dir)

    licenses_input = "y\n" * 30  # به‌اندازه‌ی کافی برای قبول همه‌ی توافق‌نامه‌ها

    log("در حال پذیرش توافق‌نامه‌های Android SDK...")
    run(
        [str(sdkmanager_path), f"--sdk_root={sdk_dir}", "--licenses"],
        env=env,
        input_text=licenses_input,
    )

    log("در حال نصب بسته‌های لازم SDK (platform-tools، platform 34، build-tools 34)...")
    code = run(
        [
            str(sdkmanager_path),
            f"--sdk_root={sdk_dir}",
            ANDROID_PLATFORM_TOOLS,
            ANDROID_PLATFORM,
            ANDROID_BUILD_TOOLS,
        ],
        env=env,
        input_text=licenses_input,
    )
    if code != 0:
        raise BuildError("نصب بسته‌های Android SDK با خطا مواجه شد (کد خروج بالا رو ببینید).")
    ok("بسته‌های Android SDK نصب شدن.")


# ---------------------------------------------------------------------------
# مرحله ۴ — نوشتن local.properties
# ---------------------------------------------------------------------------

def write_local_properties(project_dir: Path, sdk_dir: Path) -> None:
    # از / به‌جای \ استفاده می‌کنیم چون Gradle/AGP روی ویندوز هم / رو به‌درستی
    # می‌فهمه، و این‌جوری از پیچیدگی Escape کردن \ در فایل properties راحت می‌شیم.
    sdk_path_str = str(sdk_dir).replace("\\", "/")
    content = f"sdk.dir={sdk_path_str}\n"
    (project_dir / "local.properties").write_text(content, encoding="utf-8")
    ok(f"local.properties نوشته شد (sdk.dir={sdk_path_str})")


# ---------------------------------------------------------------------------
# مرحله ۵ — اجرای Build
# ---------------------------------------------------------------------------

def run_gradle_build(gradle_bin: Path, project_dir: Path, build_type: str, java_home: str) -> None:
    env = os.environ.copy()
    env["JAVA_HOME"] = java_home

    task = "assembleDebug" if build_type == "debug" else "assembleRelease"
    log(f"در حال Build گرفتن ({task}) — این مرحله ممکنه چند دقیقه طول بکشه...")
    code = run([str(gradle_bin), task, "--console=plain"], cwd=project_dir, env=env)
    if code != 0:
        raise BuildError(
            "فرآیند Build با خطا مواجه شد. پیام‌های Gradle رو در خروجی بالا ببینید — "
            "معمولاً دقیقاً می‌گه مشکل توی کدوم فایل یا خط بوده."
        )
    ok("Build با موفقیت انجام شد.")


def locate_apk(project_dir: Path, build_type: str) -> Path:
    search_dir = project_dir / "app" / "build" / "outputs" / "apk" / build_type
    if not search_dir.exists():
        raise BuildError(f"پوشه‌ی خروجی APK پیدا نشد: {search_dir}")
    apks = sorted(search_dir.glob("*.apk"))
    if not apks:
        raise BuildError(f"هیچ فایل APK ای در {search_dir} پیدا نشد.")
    return apks[0]


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------

def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="ساخت فایل APK پروژه Mobile Backup بدون Android Studio."
    )
    parser.add_argument(
        "--project-dir", type=Path, default=Path(__file__).resolve().parent,
        help="مسیر ریشه‌ی پروژه (پیش‌فرض: همین پوشه‌ای که این اسکریپت توشه)."
    )
    parser.add_argument(
        "--build-type", choices=["debug", "release"], default="debug",
        help="نوع Build. release بدون تنظیم Keystore، خروجی امضانشده تولید می‌کنه (پیش‌فرض: debug)."
    )
    parser.add_argument(
        "--tools-dir", type=Path, default=Path.home() / ".mobilebackup-build-tools",
        help="محل ذخیره‌ی Gradle و Android SDK دانلودشده (پیش‌فرض: یک پوشه در Home شما)."
    )
    parser.add_argument(
        "--sdk-dir", type=Path, default=None,
        help="مسیر یک Android SDK از قبل نصب‌شده، اگه دارید (وگرنه خودکار دانلود می‌شه)."
    )
    parser.add_argument(
        "--cmdline-tools-url", type=str, default=None,
        help="آدرس دانلود Android SDK Command-line Tools، اگه لینک پیش‌فرض کار نکرد."
    )
    parser.add_argument(
        "--output-dir", type=Path, default=None,
        help="پوشه‌ای که فایل APK نهایی در آن کپی می‌شود (پیش‌فرض: پوشه‌ی dist کنار همین اسکریپت)."
    )
    parser.add_argument(
        "--skip-sdk-packages", action="store_true",
        help="از نصب/به‌روزرسانی بسته‌های SDK صرف‌نظر کن (اگه مطمئنید از قبل کامل نصب‌ان)."
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    project_dir: Path = args.project_dir
    tools_dir: Path = args.tools_dir
    output_dir: Path = args.output_dir or (Path(__file__).resolve().parent / "dist")

    print("=" * 60)
    print(" ساخت APK پروژه Mobile Backup (بدون نیاز به Android Studio)")
    print("=" * 60)

    if not (project_dir / "settings.gradle.kts").exists():
        fail(f"مسیر پروژه معتبر به‌نظر نمی‌رسه (settings.gradle.kts پیدا نشد): {project_dir}")
        return 1

    try:
        java_home = check_java()

        tools_dir.mkdir(parents=True, exist_ok=True)
        gradle_bin = ensure_gradle(tools_dir / "gradle-dist")

        sdk_dir = args.sdk_dir or find_existing_sdk() or (tools_dir / "android-sdk")
        sdk_dir = Path(sdk_dir)
        sdk_dir.mkdir(parents=True, exist_ok=True)

        if not args.skip_sdk_packages:
            sdkmanager_path = ensure_sdkmanager(sdk_dir, args.cmdline_tools_url)
            install_sdk_packages(sdkmanager_path, sdk_dir, java_home)
        else:
            warn("نصب بسته‌های SDK رد شد (--skip-sdk-packages).")

        write_local_properties(project_dir, sdk_dir)
        run_gradle_build(gradle_bin, project_dir, args.build_type, java_home)

        apk_path = locate_apk(project_dir, args.build_type)
        output_dir.mkdir(parents=True, exist_ok=True)
        final_path = output_dir / apk_path.name
        shutil.copy2(apk_path, final_path)

        print("=" * 60)
        ok("تمام شد!")
        print(f"فایل APK آماده است در:\n  {final_path}")
        if args.build_type == "release":
            warn("این یک Build از نوع release بدون امضاست؛ برای نصب روی گوشی باید امضا بشه.")
        print("=" * 60)
        return 0

    except BuildError as e:
        print()
        fail(str(e))
        return 1
    except KeyboardInterrupt:
        print()
        fail("متوقف شد توسط کاربر.")
        return 1


if __name__ == "__main__":
    sys.exit(main())
