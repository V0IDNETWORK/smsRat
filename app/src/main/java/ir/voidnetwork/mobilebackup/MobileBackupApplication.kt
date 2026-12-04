package ir.voidnetwork.mobilebackup

import android.app.Application

/**
 * No custom WorkManager Configuration is needed here — the default
 * on-demand initialization is sufficient for a single periodic worker,
 * and avoids adding an extra androidx.startup dependency.
 */
class MobileBackupApplication : Application()
