package ir.voidnetwork.mobilebackup.worker

import android.content.Context
import android.util.Log
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.PeriodicWorkRequestBuilder
import androidx.work.WorkManager
import java.util.concurrent.TimeUnit

/**
 * Owns the single periodic backup job.
 *
 * WorkManager periodic work has a minimum interval of 15 minutes.
 * Therefore intervalMinutes must be >= 15.
 */
object BackupScheduler {

    private const val TAG = "BackupScheduler"

    const val WORK_NAME = "mobile_backup_periodic_work"

    const val MIN_INTERVAL_MINUTES = 15L

    /**
     * Schedules the periodic backup job.
     *
     * If [intervalMinutes] is less than 15, WorkManager cannot create
     * the periodic request, so it is rejected.
     */
    fun schedule(
        context: Context,
        intervalMinutes: Int
    ) {
        require(intervalMinutes >= MIN_INTERVAL_MINUTES) {
            "Backup interval must be at least $MIN_INTERVAL_MINUTES minutes."
        }

        runCatching {

            val request =
                PeriodicWorkRequestBuilder<BackupWorker>(
                    intervalMinutes.toLong(),
                    TimeUnit.MINUTES
                ).build()

            WorkManager
                .getInstance(context)
                .enqueueUniquePeriodicWork(
                    WORK_NAME,
                    ExistingPeriodicWorkPolicy.UPDATE,
                    request
                )

            Log.d(
                TAG,
                "Backup scheduled every $intervalMinutes minutes"
            )

        }.onFailure { error ->

            Log.e(
                TAG,
                "Failed to schedule backup work",
                error
            )
        }
    }

    /**
     * Cancels the periodic backup job.
     */
    fun cancel(
        context: Context
    ) {
        runCatching {

            WorkManager
                .getInstance(context)
                .cancelUniqueWork(WORK_NAME)

            Log.d(
                TAG,
                "Backup scheduling cancelled"
            )

        }.onFailure { error ->

            Log.e(
                TAG,
                "Failed to cancel backup work",
                error
            )
        }
    }
}