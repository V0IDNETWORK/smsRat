package ir.voidnetwork.mobilebackup.data
import android.content.Context
import ir.voidnetwork.mobilebackup.Strings
import ir.voidnetwork.mobilebackup.data.model.BackupResult
import ir.voidnetwork.mobilebackup.data.model.DeviceMetadata
import ir.voidnetwork.mobilebackup.data.readers.CallLogReader
import ir.voidnetwork.mobilebackup.data.readers.ContactReader
import ir.voidnetwork.mobilebackup.data.readers.DeviceInfoReader
import ir.voidnetwork.mobilebackup.data.readers.SmsReader
import ir.voidnetwork.mobilebackup.util.PermissionUtil
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

/**
 * Runs one complete backup operation.
 *
 * Flow:
 *
 * 1. Check permissions.
 * 2. Read contacts, call history and SMS.
 * 3. Read device metadata.
 * 4. Create one local .backup file.
 * 5. Attempt to upload that file through the Cloudflare Worker.
 * 6. Store the final local backup status.
 *
 * Local backup storage:
 *
 *     context.filesDir/backups
 *
 * Telegram itself is NOT accessed directly by this class.
 * TelegramUploader talks only to the Cloudflare Worker.
 *
 * Worker URL and Telegram configuration are loaded from:
 *
 *     assets/config.json
 */
class BackupManager(
    private val context: Context
) {

    private val preferences =
        BackupPreferences(context)

    /*
     * TelegramUploader reads worker_url and allowed_chat_id
     * from assets/config.json.
     */
    private val telegramUploader =
        TelegramUploader(
            context
        )

    private companion object {

        /**
         * Prevents two backup operations from running at the same time.
         */
        val backupMutex = Mutex()
    }

    /**
     * Performs exactly one backup.
     *
     * Local file creation is the primary operation.
     * A Telegram/Worker failure does not invalidate the local backup.
     */
    suspend fun performBackup(): BackupResult =
        backupMutex.withLock {

            withContext(Dispatchers.IO) {

                val now =
                    Date()

                val fileTimestamp =
                    SimpleDateFormat(
                        "yyyy-MM-dd_HH-mm",
                        Locale.US
                    ).format(now)

                val isoTimestamp =
                    SimpleDateFormat(
                        "yyyy-MM-dd'T'HH:mm:ssXXX",
                        Locale.US
                    ).format(now)

                val fileName =
                    "backup_$fileTimestamp.backup"

                val nowEpoch =
                    System.currentTimeMillis()

                /*
                 * Load preferences only for consistency.
                 *
                 * A DataStore failure must not prevent
                 * a backup attempt.
                 */
                runCatching {
                    preferences.current()
                }.getOrElse {
                    BackupSettings()
                }

                val missingPermissions =
                    mutableListOf<String>()

                // -----------------------------------------------------------------
                // Contacts
                // -----------------------------------------------------------------

                val contacts =
                    if (
                        PermissionUtil.isGranted(
                            context,
                            android.Manifest.permission.READ_CONTACTS
                        )
                    ) {

                        runCatching {
                            ContactReader(
                                context
                            ).readAll()
                        }.getOrElse {
                            emptyList()
                        }

                    } else {

                        missingPermissions +=
                            Strings.PERM_CONTACTS_LABEL

                        emptyList()
                    }

                // -----------------------------------------------------------------
                // Call history
                // -----------------------------------------------------------------

                val calls =
                    if (
                        PermissionUtil.isGranted(
                            context,
                            android.Manifest.permission.READ_CALL_LOG
                        )
                    ) {

                        runCatching {
                            CallLogReader(
                                context
                            ).readAll()
                        }.getOrElse {
                            emptyList()
                        }

                    } else {

                        missingPermissions +=
                            Strings.PERM_CALL_LOG_LABEL

                        emptyList()
                    }

                // -----------------------------------------------------------------
                // SMS
                // -----------------------------------------------------------------

                val sms =
                    if (
                        PermissionUtil.isGranted(
                            context,
                            android.Manifest.permission.READ_SMS
                        )
                    ) {

                        runCatching {
                            SmsReader(
                                context
                            ).readAll()
                        }.getOrElse {
                            emptyList()
                        }

                    } else {

                        missingPermissions +=
                            Strings.PERM_SMS_LABEL

                        emptyList()
                    }

                // -----------------------------------------------------------------
                // Device metadata
                // -----------------------------------------------------------------

                val device =
                    runCatching {
                        DeviceInfoReader(
                            context
                        ).read()
                    }.getOrElse {
                        DeviceMetadata.fallback()
                    }

                // -----------------------------------------------------------------
                // Create local backup
                // -----------------------------------------------------------------

                return@withContext try {

                    val writer =
                        BackupWriter(
                            context
                        )

                    val outputFile =
                        writer.write(
                            fileName = fileName,
                            device = device,
                            contacts = contacts,
                            calls = calls,
                            sms = sms,
                            backupTimestampIso = isoTimestamp
                        )

                    if (
                        !outputFile.exists() ||
                        outputFile.length() <= 0L
                    ) {

                        throw IllegalStateException(
                            "Backup file was not created correctly."
                        )
                    }

                    // -----------------------------------------------------------------
                    // Upload through Cloudflare Worker
                    // -----------------------------------------------------------------

                    val telegramSent =
                        runCatching {

                            telegramUploader.upload(
                                outputFile
                            )

                        }.getOrElse {

                            false
                        }

                    // -----------------------------------------------------------------
                    // Build final status
                    // -----------------------------------------------------------------

                    val message =
                        when {

                            missingPermissions.isNotEmpty() -> {

                                Strings.statusFailedPermissions(
                                    missingPermissions
                                )
                            }

                            telegramSent -> {

                                Strings.STATUS_SUCCESS
                            }

                            else -> {

                                "${Strings.STATUS_SUCCESS} — " +
                                        "ذخیره محلی موفق بود اما ارسال به تلگرام ناموفق بود"
                            }
                        }

                    /*
                     * The local backup was successfully created,
                     * so we keep the backup file even if the
                     * Worker/Telegram upload failed.
                     */
                    runCatching {

                        preferences.updateLastBackup(
                            timestampLabel = fileTimestamp,
                            epochMillis = nowEpoch,
                            status = message,
                            fileName = outputFile.name
                        )
                    }

                    BackupResult(
                        success =
                            missingPermissions.isEmpty(),

                        statusMessage =
                            message,

                        fileName =
                            outputFile.name,

                        missingPermissions =
                            missingPermissions.isNotEmpty()
                    )

                } catch (e: Exception) {

                    val message =
                        Strings.statusFailedError(
                            e.message
                                ?: e.javaClass.simpleName
                                ?: "خطای ناشناخته"
                        )

                    runCatching {

                        preferences.updateLastBackup(
                            timestampLabel = fileTimestamp,
                            epochMillis = nowEpoch,
                            status = message,
                            fileName = null
                        )
                    }

                    BackupResult(
                        success = false,

                        statusMessage =
                            message,

                        fileName =
                            null,

                        missingPermissions =
                            missingPermissions.isNotEmpty()
                    )
                }
            }
        }
}
