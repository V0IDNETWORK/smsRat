package ir.voidnetwork.mobilebackup

/**
 * Centralized Persian-language text used by the Activity.
 *
 * The application does not use a custom UI layer.
 * These are only user-facing messages for Toasts and the status dialog.
 */
object Strings {

    const val APP_TITLE = "بکاپ موبایل"

    // -------------------------------------------------------------------------
    // Connectivity
    // -------------------------------------------------------------------------

    const val INTERNET_ON =
        "اتصال اینترنت شناسایی شد. این برنامه فقط بکاپ محلی می‌گیرد."

    const val INTERNET_OFF =
        "اتصال اینترنتی یافت نشد. این برنامه فقط بکاپ محلی می‌گیرد و نیازی به اینترنت ندارد."

    // -------------------------------------------------------------------------
    // Backup operations
    // -------------------------------------------------------------------------

    const val RUNNING_FIRST_BACKUP =
        "در حال گرفتن اولین بکاپ…"

    const val RUNNING_BACKUP =
        "در حال گرفتن بکاپ…"

    const val SETUP_COMPLETE_PREFIX =
        "تنظیمات کامل شد."

    const val SETUP_COMPLETE_SUFFIX_TEMPLATE =
        "بکاپ‌ها هر %d دقیقه به‌صورت خودکار در پس‌زمینه گرفته می‌شوند."

    const val SAVED_AS_TEMPLATE =
        " فایل ذخیره شد: %s"

    // -------------------------------------------------------------------------
    // Scheduling
    // -------------------------------------------------------------------------

    const val SCHEDULING_STOPPED =
        "زمان‌بندی بکاپ متوقف شد."

    const val SCHEDULING_RESUMED =
        "زمان‌بندی بکاپ از سر گرفته شد."

    // -------------------------------------------------------------------------
    // General errors
    // -------------------------------------------------------------------------

    const val UNEXPECTED_ERROR =
        "خطای غیرمنتظره رخ داد. لطفاً دوباره تلاش کنید."

    const val TELEGRAM_SERVICE_START_FAILED =
        "سرویس دریافت دستورات تلگرام اجرا نشد."

    const val STATUS_PERMISSIONS_REQUIRED =
        "برای گرفتن بکاپ کامل، ابتدا همه دسترسی‌های لازم را فعال کنید."

    // -------------------------------------------------------------------------
    // Status dialog labels
    // -------------------------------------------------------------------------

    const val LABEL_BACKUP_DIRECTORY =
        "محل ذخیره‌سازی"

    const val LABEL_INTERVAL =
        "فاصله زمانی"

    const val LABEL_SCHEDULING =
        "زمان‌بندی"

    const val LABEL_LAST_BACKUP =
        "آخرین بکاپ"

    const val LABEL_LAST_FILE =
        "آخرین فایل"

    const val LABEL_STATUS =
        "وضعیت"

    const val LABEL_PERMISSIONS =
        "دسترسی‌ها"

    // -------------------------------------------------------------------------
    // Status values
    // -------------------------------------------------------------------------

    const val VALUE_NEVER =
        "هرگز"

    const val VALUE_ACTIVE =
        "فعال"

    const val VALUE_STOPPED =
        "متوقف"

    const val VALUE_GRANTED =
        "داده شده"

    const val VALUE_NOT_GRANTED =
        "داده نشده"

    const val VALUE_UNKNOWN =
        "—"

    const val MINUTES_SUFFIX =
        "دقیقه"

    // -------------------------------------------------------------------------
    // Status dialog buttons
    // -------------------------------------------------------------------------

    const val BUTTON_RUN_NOW =
        "اجرای بکاپ اکنون"

    const val BUTTON_STOP_SCHEDULING =
        "توقف زمان‌بندی"

    const val BUTTON_RESUME_SCHEDULING =
        "از سرگیری زمان‌بندی"

    const val BUTTON_CLOSE =
        "بستن"

    // -------------------------------------------------------------------------
    // Permission labels
    // -------------------------------------------------------------------------

    const val PERM_CONTACTS_LABEL =
        "مخاطبین"

    const val PERM_CONTACTS_RATIONALE =
        "برای افزودن مخاطبین به بکاپ محلی، دسترسی به مخاطبین لازم است."

    const val PERM_CALL_LOG_LABEL =
        "تماس‌ها"

    const val PERM_CALL_LOG_RATIONALE =
        "برای افزودن سابقه تماس‌ها به بکاپ محلی، دسترسی به تماس‌ها لازم است."

    const val PERM_SMS_LABEL =
        "پیامک‌ها"

    const val PERM_SMS_RATIONALE =
        "برای افزودن پیامک‌ها به بکاپ محلی، دسترسی به پیامک‌ها لازم است."

    // -------------------------------------------------------------------------
    // Backup status messages
    // -------------------------------------------------------------------------

    const val STATUS_SUCCESS =
        "موفق"

    fun statusFailedPermissions(
        missingLabels: List<String>
    ): String {
        return "ناموفق — دسترسی ${missingLabels.joinToString("، ")} داده نشده است"
    }

    fun statusFailedError(
        message: String
    ): String {
        return "ناموفق — $message"
    }
}