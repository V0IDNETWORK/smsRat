package ir.voidnetwork.mobilebackup.worker

import android.content.Context
import android.util.Log
import androidx.work.CoroutineWorker
import androidx.work.WorkerParameters
import ir.voidnetwork.mobilebackup.data.BackupManager

/**
 * Executes exactly one backup operation.
 *
 * WorkManager is responsible for background execution and scheduling.
 * This worker does not contain a loop and does not create its own wake lock.
 */
class BackupWorker(
    appContext: Context,
    workerParams: WorkerParameters
) : CoroutineWorker(
    appContext,
    workerParams
) {

    companion object {
        private const val TAG = "BackupWorker"

        private const val MAX_RETRY_ATTEMPTS = 3
    }

    override suspend fun doWork(): Result {
        return try {

            Log.d(
                TAG,
                "Starting backup. Attempt=${runAttemptCount + 1}"
            )

            val result = BackupManager(
                applicationContext
            ).performBackup()

            when {
                result.success -> {

                    Log.d(
                        TAG,
                        "Backup completed successfully"
                    )

                    Result.success()
                }

                result.missingPermissions -> {

                    /*
                     * Retrying will not grant Android permissions.
                     * The user must open the app and grant the missing
                     * permissions first.
                     *
                     * We therefore finish this work normally instead
                     * of creating an endless retry loop.
                     */
                    Log.w(
                        TAG,
                        "Backup skipped because required permissions are missing"
                    )

                    Result.success()
                }

                runAttemptCount < MAX_RETRY_ATTEMPTS - 1 -> {

                    Log.w(
                        TAG,
                        "Backup failed. Retrying..."
                    )

                    Result.retry()
                }

                else -> {

                    Log.e(
                        TAG,
                        "Backup failed after maximum retry attempts"
                    )

                    Result.failure()
                }
            }

        } catch (exception: Exception) {

            Log.e(
                TAG,
                "Unexpected error while running backup",
                exception
            )

            if (runAttemptCount < MAX_RETRY_ATTEMPTS - 1) {
                Result.retry()
            } else {
                Result.failure()
            }
        }
    }
}