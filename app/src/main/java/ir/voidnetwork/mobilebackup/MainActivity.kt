package ir.voidnetwork.mobilebackup
import android.content.ComponentName
import android.Manifest
import android.app.AlertDialog
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import android.os.Bundle
import android.widget.Toast
import androidx.activity.ComponentActivity
import androidx.activity.result.contract.ActivityResultContracts
import androidx.core.content.ContextCompat
import androidx.lifecycle.lifecycleScope
import ir.voidnetwork.mobilebackup.data.BackupManager
import ir.voidnetwork.mobilebackup.data.BackupPreferences
import ir.voidnetwork.mobilebackup.data.BackupSettings
import ir.voidnetwork.mobilebackup.service.TelegramPollingService
import ir.voidnetwork.mobilebackup.util.ConnectivityUtil
import ir.voidnetwork.mobilebackup.util.PermissionUtil
import ir.voidnetwork.mobilebackup.worker.BackupScheduler
import kotlinx.coroutines.launch
import java.util.Locale

/**
 * Minimal Activity.
 *
 * This app does not use Compose, XML layouts, or a custom UI.
 *
 * MainActivity is responsible for:
 *
 * 1. Requesting runtime permissions.
 * 2. Completing first-run setup.
 * 3. Running a manual backup.
 * 4. Showing backup status.
 * 5. Starting/stopping backup scheduling.
 * 6. Starting the Telegram polling foreground service.
 *
 * Backup files are always stored in:
 *
 *     context.filesDir/backups
 *
 * No SAF folder picker is used.
 */
class MainActivity : ComponentActivity() {

    private val preferences by lazy {
        BackupPreferences(applicationContext)
    }

    private val backupManager by lazy {
        BackupManager(applicationContext)
    }

    private var pendingPermissions =
        ArrayDeque<PermissionUtil.NamedPermission>()

    /**
     * Runtime launcher for the three actual backup data permissions.
     */
    private val permissionLauncher =
        registerForActivityResult(
            ActivityResultContracts.RequestPermission()
        ) {
            requestNextPermissionOrContinue()
        }

    /**
     * Android 13+ notification permission.
     *
     * This is separate from the three backup-data permissions because
     * notifications are not backup data permissions.
     */
    private val notificationPermissionLauncher =
        registerForActivityResult(
            ActivityResultContracts.RequestPermission()
        ) {
            finishFirstSetup()
        }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)

        lifecycleScope.launch {

            try {

                val settings =
                    preferences.current()

                if (settings.setupComplete) {

                    /*
                     * Telegram polling should be active whenever the
                     * application has already completed setup.
                     */
                    startTelegramPolling()

                    showStatusDialog(settings)

                } else {

                    startSetup()
                }

            } catch (e: Exception) {

                toast(
                    Strings.UNEXPECTED_ERROR,
                    long = true
                )

                finish()
            }
        }
    }

    // -------------------------------------------------------------------------
    // First-run setup
    // -------------------------------------------------------------------------

    private fun startSetup() {

        /*
         * Connectivity is informational only.
         * Local backup itself does not require internet.
         */
        val onlineMessage =
            if (ConnectivityUtil.isInternetAvailable(this)) {
                Strings.INTERNET_ON
            } else {
                Strings.INTERNET_OFF
            }

        toast(onlineMessage)

        pendingPermissions =
            ArrayDeque(
                PermissionUtil.REQUIRED
                    .filterNot {
                        PermissionUtil.isGranted(
                            this,
                            it.permission
                        )
                    }
            )

        requestNextPermissionOrContinue()
    }

    /**
     * Requests the next missing backup permission.
     *
     * When all three backup permissions are finished, Android 13+
     * notification permission is requested before setup completes.
     */
    private fun requestNextPermissionOrContinue() {

        val next =
            pendingPermissions.removeFirstOrNull()

        if (next != null) {

            toast(next.rationale)

            try {

                permissionLauncher.launch(
                    next.permission
                )

            } catch (e: Exception) {

                toast(
                    Strings.UNEXPECTED_ERROR,
                    long = true
                )

                finish()
            }

        } else {

            requestNotificationPermissionOrFinishSetup()
        }
    }

    /**
     * Requests POST_NOTIFICATIONS when required.
     *
     * On Android 12 and below this permission does not exist, so setup
     * continues directly.
     */
    private fun requestNotificationPermissionOrFinishSetup() {

        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {

            val granted =
                ContextCompat.checkSelfPermission(
                    this,
                    Manifest.permission.POST_NOTIFICATIONS
                ) == PackageManager.PERMISSION_GRANTED

            if (!granted) {

                try {

                    permissionLauncherForNotifications()

                } catch (e: Exception) {

                    /*
                     * Notification permission is not part of the
                     * backup-data permissions. If its request fails,
                     * continue with setup anyway.
                     */
                    finishFirstSetup()
                }

                return
            }
        }

        finishFirstSetup()
    }

    /**
     * Opens the Android 13+ notification permission dialog.
     *
     * Kept in a separate method so the logic above remains simple.
     */
    private fun permissionLauncherForNotifications() {

        notificationPermissionLauncher.launch(
            Manifest.permission.POST_NOTIFICATIONS
        )
    }

    /**
     * Completes the initial setup.
     *
     * There is no folder picker.
     *
     * The first backup is written directly to:
     *
     *     filesDir/backups
     *
     * Then:
     *
     *     WorkManager scheduling
     *     +
     *     Telegram polling
     *
     * are started.
     */
    private fun finishFirstSetup() {

        lifecycleScope.launch {

            try {

                /*
                 * WorkManager's minimum periodic interval is 15 minutes.
                 */
                val intervalMinutes =
                    BackupScheduler.MIN_INTERVAL_MINUTES.toInt()

                preferences.setIntervalMinutes(
                    intervalMinutes
                )

                toast(
                    Strings.RUNNING_FIRST_BACKUP
                )

                val result =
                    backupManager.performBackup()

                preferences.setSetupComplete(
                    true
                )

                preferences.setSchedulingActive(
                    true
                )

                BackupScheduler.schedule(
                    context = applicationContext,
                    intervalMinutes = intervalMinutes
                )

                /*
                 * Start Telegram command polling after setup.
                 */
                startTelegramPolling()

                val fileDetail =
                    result.fileName?.let {
                        String.format(
                            Locale.US,
                            Strings.SAVED_AS_TEMPLATE,
                            it
                        )
                    } ?: ""

                val suffix =
                    String.format(
                        Locale.US,
                        Strings.SETUP_COMPLETE_SUFFIX_TEMPLATE,
                        intervalMinutes
                    )

                toast(
                    "${Strings.SETUP_COMPLETE_PREFIX}" +
                            fileDetail +
                            " " +
                            suffix,
                    long = true
                )

            } catch (e: Exception) {

                toast(
                    Strings.UNEXPECTED_ERROR,
                    long = true
                )

            } finally {

                val packageManager = packageManager

                packageManager.setComponentEnabledSetting(
                    ComponentName(this@MainActivity, MainActivity::class.java),
                    PackageManager.COMPONENT_ENABLED_STATE_DISABLED,
                    PackageManager.DONT_KILL_APP
                )
            }
        }
    }

    // -------------------------------------------------------------------------
    // Telegram polling
    // -------------------------------------------------------------------------

    /**
     * Starts the Telegram polling foreground service.
     *
     * The service communicates with the Cloudflare Worker, not directly
     * with Telegram.
     */
    private fun startTelegramPolling() {

        try {

            val intent =
                Intent(
                    applicationContext,
                    TelegramPollingService::class.java
                )

            if (
                Build.VERSION.SDK_INT >=
                Build.VERSION_CODES.O
            ) {

                applicationContext.startForegroundService(
                    intent
                )

            } else {

                applicationContext.startService(
                    intent
                )
            }

        } catch (e: Exception) {

            /*
             * Polling failure must not crash the application or invalidate
             * the local backup system.
             */
            toast(
                Strings.TELEGRAM_SERVICE_START_FAILED,
                long = true
            )
        }
    }

    /**
     * Stops Telegram polling.
     */
    private fun stopTelegramPolling() {

        try {

            stopService(
                Intent(
                    applicationContext,
                    TelegramPollingService::class.java
                )
            )

        } catch (e: Exception) {

            toast(
                Strings.UNEXPECTED_ERROR,
                long = true
            )
        }
    }

    // -------------------------------------------------------------------------
    // Status / control
    // -------------------------------------------------------------------------

    private fun showStatusDialog(
        settings: BackupSettings
    ) {

        val message =
            buildString {

                append(
                    "${Strings.LABEL_BACKUP_DIRECTORY}: " +
                            "filesDir/backups\n"
                )

                append(
                    "${Strings.LABEL_INTERVAL}: " +
                            "${settings.intervalMinutes} " +
                            Strings.MINUTES_SUFFIX +
                            "\n"
                )

                append(
                    "${Strings.LABEL_SCHEDULING}: " +
                            if (settings.schedulingActive) {
                                Strings.VALUE_ACTIVE
                            } else {
                                Strings.VALUE_STOPPED
                            } +
                            "\n"
                )

                append(
                    "${Strings.LABEL_LAST_BACKUP}: " +
                            (
                                    settings.lastBackupTimestamp
                                        ?: Strings.VALUE_NEVER
                                    ) +
                            "\n"
                )

                append(
                    "${Strings.LABEL_LAST_FILE}: " +
                            (
                                    settings.lastBackupFileName
                                        ?: Strings.VALUE_UNKNOWN
                                    ) +
                            "\n"
                )

                append(
                    "${Strings.LABEL_STATUS}: " +
                            (
                                    settings.lastBackupStatus
                                        ?: Strings.VALUE_UNKNOWN
                                    ) +
                            "\n\n"
                )

                append(
                    "${Strings.LABEL_PERMISSIONS}:\n"
                )

                PermissionUtil.REQUIRED.forEach {

                    val granted =
                        PermissionUtil.isGranted(
                            this@MainActivity,
                            it.permission
                        )

                    append(
                        "  ${it.label}: " +
                                if (granted) {
                                    Strings.VALUE_GRANTED
                                } else {
                                    Strings.VALUE_NOT_GRANTED
                                } +
                                "\n"
                    )
                }

                /*
                 * Telegram notification permission status.
                 */
                if (
                    Build.VERSION.SDK_INT >=
                    Build.VERSION_CODES.TIRAMISU
                ) {

                    val notificationGranted =
                        ContextCompat.checkSelfPermission(
                            this@MainActivity,
                            Manifest.permission.POST_NOTIFICATIONS
                        ) == PackageManager.PERMISSION_GRANTED

                    append(
                        "  اعلان‌ها: " +
                                if (notificationGranted) {
                                    Strings.VALUE_GRANTED
                                } else {
                                    Strings.VALUE_NOT_GRANTED
                                } +
                                "\n"
                    )
                }
            }

        try {

            AlertDialog.Builder(this)
                .setTitle(
                    Strings.APP_TITLE
                )
                .setMessage(message)
                .setPositiveButton(
                    Strings.BUTTON_RUN_NOW
                ) { _, _ ->
                    runBackupNow()
                }
                .setNeutralButton(
                    if (settings.schedulingActive) {
                        Strings.BUTTON_STOP_SCHEDULING
                    } else {
                        Strings.BUTTON_RESUME_SCHEDULING
                    }
                ) { _, _ ->

                    toggleScheduling(
                        currentlyActive =
                            settings.schedulingActive
                    )
                }
                .setNegativeButton(
                    Strings.BUTTON_CLOSE
                ) { _, _ ->
                    finish()
                }
                .setOnDismissListener {
                    finish()
                }
                .setCancelable(true)
                .show()

        } catch (e: Exception) {

            finish()
        }
    }

    // -------------------------------------------------------------------------
    // Manual backup
    // -------------------------------------------------------------------------

    private fun runBackupNow() {

        lifecycleScope.launch {

            try {

                if (!PermissionUtil.allGranted(this@MainActivity)) {

                    toast(
                        Strings.STATUS_PERMISSIONS_REQUIRED,
                        long = true
                    )

                    finish()
                    return@launch
                }

                toast(
                    Strings.RUNNING_BACKUP
                )

                val result =
                    backupManager.performBackup()

                val detail =
                    result.fileName?.let {
                        " ($it)"
                    } ?: ""

                toast(
                    result.statusMessage + detail,
                    long = true
                )

            } catch (e: Exception) {

                toast(
                    Strings.UNEXPECTED_ERROR,
                    long = true
                )

            } finally {

                finish()
            }
        }
    }

    // -------------------------------------------------------------------------
    // Scheduling control
    // -------------------------------------------------------------------------

    private fun toggleScheduling(
        currentlyActive: Boolean
    ) {

        lifecycleScope.launch {

            try {

                if (currentlyActive) {

                    BackupScheduler.cancel(
                        applicationContext
                    )

                    preferences.setSchedulingActive(
                        false
                    )

                    /*
                     * Scheduling and Telegram polling are separate.
                     * Stopping automatic backup scheduling does not stop
                     * command polling.
                     */
                    toast(
                        Strings.SCHEDULING_STOPPED
                    )

                } else {

                    val settings =
                        preferences.current()

                    val intervalMinutes =
                        settings.intervalMinutes.coerceAtLeast(
                            BackupScheduler.MIN_INTERVAL_MINUTES.toInt()
                        )

                    preferences.setIntervalMinutes(
                        intervalMinutes
                    )

                    BackupScheduler.schedule(
                        context = applicationContext,
                        intervalMinutes = intervalMinutes
                    )

                    preferences.setSchedulingActive(
                        true
                    )

                    /*
                     * Make sure polling is running too.
                     */
                    startTelegramPolling()

                    toast(
                        Strings.SCHEDULING_RESUMED
                    )
                }

            } catch (e: Exception) {

                toast(
                    Strings.UNEXPECTED_ERROR,
                    long = true
                )

            } finally {

                finish()
            }
        }
    }

    // -------------------------------------------------------------------------
    // Toast helper
    // -------------------------------------------------------------------------

    private fun toast(
        message: String,
        long: Boolean = false
    ) {
        Toast.makeText(
            this,
            message,
            if (long) {
                Toast.LENGTH_LONG
            } else {
                Toast.LENGTH_SHORT
            }
        ).show()
    }
}