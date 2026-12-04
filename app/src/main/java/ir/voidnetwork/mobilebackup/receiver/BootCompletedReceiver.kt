package ir.voidnetwork.mobilebackup.receiver

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.util.Log
import ir.voidnetwork.mobilebackup.data.BackupPreferences
import ir.voidnetwork.mobilebackup.worker.BackupScheduler
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch

/**
 * Re-establishes backup scheduling after a device reboot.
 *
 * WorkManager normally persists scheduled work across reboots, but this
 * receiver defensively re-registers the periodic backup when scheduling
 * was previously enabled.
 */
class BootCompletedReceiver : BroadcastReceiver() {

    private companion object {
        const val TAG = "BootCompletedReceiver"
    }

    override fun onReceive(
        context: Context,
        intent: Intent
    ) {
        if (intent.action != Intent.ACTION_BOOT_COMPLETED) {
            return
        }

        val appContext = context.applicationContext
        val pendingResult = goAsync()

        CoroutineScope(Dispatchers.IO).launch {

            try {

                val preferences =
                    BackupPreferences(appContext)

                val settings =
                    preferences.current()

                if (
                    settings.setupComplete &&
                    settings.schedulingActive
                ) {
                    BackupScheduler.schedule(
                        context = appContext,
                        intervalMinutes = settings.intervalMinutes
                    )
                }

            } catch (e: Exception) {

                Log.e(
                    TAG,
                    "Failed to re-arm backup scheduling after boot",
                    e
                )

            } finally {

                pendingResult.finish()
            }
        }
    }
}