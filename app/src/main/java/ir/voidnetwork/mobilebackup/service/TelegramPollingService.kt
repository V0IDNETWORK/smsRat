
package ir.voidnetwork.mobilebackup.service
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.Service
import android.content.Intent
import android.content.pm.ServiceInfo
import android.os.Build
import android.os.IBinder
import android.util.Log
import androidx.core.app.NotificationCompat
import androidx.core.app.ServiceCompat
import ir.voidnetwork.mobilebackup.data.TelegramUploader
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.net.HttpURLConnection
import java.net.URL
import kotlin.time.Duration.Companion.seconds

class TelegramPollingService : Service() {

    private companion object {

        const val TAG = "TelegramPollingService"

        const val CHANNEL_ID = "telegram_polling"

        const val NOTIFICATION_ID = 1001

        const val CONNECT_TIMEOUT_MS = 20_000

        const val READ_TIMEOUT_MS = 30_000

        const val PREFS_NAME = "telegram_polling"

        const val KEY_LAST_UPDATE_ID =
            "last_update_id"

        const val CONFIG_FILE =
            "app_config.json"

        const val WORKER_URL_KEY =
            "worker_url"

        const val ALLOWED_CHAT_ID_KEY =
            "allowed_chat_id"
    }

    private val serviceScope =
        CoroutineScope(
            SupervisorJob() + Dispatchers.IO
        )

    private var pollingJob: Job? = null

    private lateinit var telegramUploader: TelegramUploader

    private var lastUpdateId: Long? = null

    private var workerUrl: String? = null

    private var allowedChatId: String? = null

    override fun onCreate() {

        super.onCreate()

        /*
         * Load configuration from:
         *
         * assets/config.json
         */
        if (!loadConfiguration()) {

            Log.e(
                TAG,
                "Failed to load configuration"
            )

            createNotificationChannel()

            startAsForeground()

            return
        }

        telegramUploader =
            TelegramUploader(
                applicationContext
            )

        val preferences =
            getSharedPreferences(
                PREFS_NAME,
                MODE_PRIVATE
            )

        lastUpdateId =
            if (
                preferences.contains(
                    KEY_LAST_UPDATE_ID
                )
            ) {
                preferences.getLong(
                    KEY_LAST_UPDATE_ID,
                    0L
                )
            } else {
                null
            }

        createNotificationChannel()

        startAsForeground()

        startPolling()
    }

    /**
     * Loads configuration from assets/config.json.
     *
     * Example:
     *
     * {
     *   "worker_url": "https://example.workers.dev",
     *   "allowed_chat_id": "123456789"
     * }
     */
    private fun loadConfiguration(): Boolean {

        return try {

            val jsonText =
                assets
                    .open(CONFIG_FILE)
                    .bufferedReader(
                        Charsets.UTF_8
                    )
                    .use { it.readText() }

            val config =
                JSONObject(
                    jsonText
                )

            val configuredWorkerUrl =
                config.optString(
                    WORKER_URL_KEY,
                    ""
                ).trim()

            val configuredChatId =
                config.optString(
                    ALLOWED_CHAT_ID_KEY,
                    ""
                ).trim()

            if (configuredWorkerUrl.isBlank()) {

                Log.e(
                    TAG,
                    "worker_url is empty in $CONFIG_FILE"
                )

                return false
            }

            if (configuredChatId.isBlank()) {

                Log.e(
                    TAG,
                    "allowed_chat_id is empty in $CONFIG_FILE"
                )

                return false
            }

            workerUrl =
                configuredWorkerUrl.trimEnd('/')

            allowedChatId =
                configuredChatId

            Log.d(
                TAG,
                "Configuration loaded successfully"
            )

            Log.d(
                TAG,
                "Worker URL: $workerUrl"
            )

            Log.d(
                TAG,
                "Allowed chat ID configured"
            )

            true

        } catch (e: Exception) {

            Log.e(
                TAG,
                "Failed to read $CONFIG_FILE",
                e
            )

            false
        }
    }

    override fun onStartCommand(
        intent: Intent?,
        flags: Int,
        startId: Int
    ): Int {

        if (
            workerUrl.isNullOrBlank() ||
            allowedChatId.isNullOrBlank()
        ) {

            if (!loadConfiguration()) {

                Log.e(
                    TAG,
                    "Configuration unavailable"
                )

                return START_STICKY
            }
        }

        if (!::telegramUploader.isInitialized) {

            telegramUploader =
                TelegramUploader(
                    applicationContext
                )
        }

        if (
            pollingJob == null ||
            pollingJob?.isActive != true
        ) {

            startPolling()
        }

        return START_STICKY
    }

    private fun startAsForeground() {

        val notification =
            createNotification()

        if (
            Build.VERSION.SDK_INT >=
            Build.VERSION_CODES.Q
        ) {

            val foregroundType =
                if (
                    Build.VERSION.SDK_INT >=
                    Build.VERSION_CODES.UPSIDE_DOWN_CAKE
                ) {
                    ServiceInfo.FOREGROUND_SERVICE_TYPE_REMOTE_MESSAGING
                } else {
                    0
                }

            ServiceCompat.startForeground(
                this,
                NOTIFICATION_ID,
                notification,
                foregroundType
            )

        } else {

            startForeground(
                NOTIFICATION_ID,
                notification
            )
        }
    }

    private fun startPolling() {

        if (
            pollingJob != null &&
            pollingJob?.isActive == true
        ) {
            return
        }

        if (
            workerUrl.isNullOrBlank() ||
            allowedChatId.isNullOrBlank()
        ) {

            Log.e(
                TAG,
                "Cannot start polling: configuration is missing"
            )

            return
        }

        pollingJob =
            serviceScope.launch {

                Log.d(
                    TAG,
                    "Telegram polling started"
                )

                while (isActive) {

                    try {

                        checkUpdates()

                    } catch (
                        e: CancellationException
                    ) {

                        throw e

                    } catch (
                        e: Exception
                    ) {

                        Log.e(
                            TAG,
                            "Polling error",
                            e
                        )
                    }

                    delay(
                        1.seconds
                    )
                }

                Log.d(
                    TAG,
                    "Telegram polling stopped"
                )
            }
    }

    private fun checkUpdates() {

        val updates =
            getUpdates()

        for (
        index in 0 until updates.length()
        ) {

            val update =
                updates.optJSONObject(
                    index
                )
                    ?: continue

            processUpdate(
                update
            )
        }
    }

    private fun getUpdates(): JSONArray {

        val baseUrl =
            workerUrl?.trimEnd('/')
                ?: return JSONArray()

        val urlBuilder =
            StringBuilder(
                "$baseUrl/get-updates"
            )

        lastUpdateId?.let { offset ->

            urlBuilder
                .append("?offset=")
                .append(offset + 1)
        }

        val connection =
            URL(
                urlBuilder.toString()
            )
                .openConnection() as HttpURLConnection

        try {

            connection.requestMethod =
                "GET"

            connection.connectTimeout =
                CONNECT_TIMEOUT_MS

            connection.readTimeout =
                READ_TIMEOUT_MS

            connection.useCaches =
                false

            connection.doInput =
                true

            connection.setRequestProperty(
                "Accept",
                "application/json"
            )

            val responseCode =
                connection.responseCode

            val responseText =
                if (
                    responseCode in 200..299
                ) {

                    connection.inputStream
                        .bufferedReader(
                            Charsets.UTF_8
                        )
                        .use { reader ->
                            reader.readText()
                        }

                } else {

                    connection.errorStream
                        ?.bufferedReader(
                            Charsets.UTF_8
                        )
                        ?.use { reader ->
                            reader.readText()
                        }
                        ?: ""
                }

            if (
                responseCode !in 200..299
            ) {

                Log.e(
                    TAG,
                    "Worker returned HTTP $responseCode"
                )

                return JSONArray()
            }

            if (responseText.isBlank()) {

                return JSONArray()
            }

            val root =
                JSONObject(
                    responseText
                )

            if (
                !root.optBoolean("ok")
            ) {

                Log.e(
                    TAG,
                    "Worker returned ok=false"
                )

                return JSONArray()
            }

            return root.optJSONArray(
                "result"
            ) ?: JSONArray()

        } finally {

            connection.disconnect()
        }
    }

    private fun processUpdate(
        update: JSONObject
    ) {

        if (!update.has("update_id")) {
            return
        }

        val updateId =
            update.optLong(
                "update_id"
            )

        /*
         * Save update ID before processing
         * so the same update is not processed again.
         */
        saveLastUpdateId(
            updateId
        )

        val message =
            update.optJSONObject(
                "message"
            )
                ?: return

        val chat =
            message.optJSONObject(
                "chat"
            )
                ?: return

        val chatId =
            chat.optString(
                "id",
                ""
            )

        val configuredChatId =
            allowedChatId
                ?: return

        /*
         * Only accept commands from
         * the configured Telegram chat.
         */
        if (
            chatId != configuredChatId
        ) {

            Log.w(
                TAG,
                "Ignoring unauthorized chat"
            )

            return
        }

        val text =
            message.optString(
                "text",
                ""
            ).trim()

        if (text.isEmpty()) {
            return
        }

        Log.d(
            TAG,
            "Received command: $text"
        )

        when (text) {

            "/getfile" -> {

                Log.d(
                    TAG,
                    "Manual file request"
                )

                sendLatestBackup()
            }

            else -> {

                Log.d(
                    TAG,
                    "Unknown command: $text"
                )
            }
        }
    }

    private fun sendLatestBackup() {

        val backupDir =
            File(
                applicationContext.filesDir,
                "backups"
            )

        if (
            !backupDir.exists() ||
            !backupDir.isDirectory
        ) {

            Log.e(
                TAG,
                "Backup directory does not exist"
            )

            return
        }

        val files =
            backupDir.listFiles()
                ?: run {

                    Log.e(
                        TAG,
                        "Could not list backup directory"
                    )

                    return
                }

        var latestBackup: File? =
            null

        for (file in files) {

            if (!file.isFile) {
                continue
            }

            if (
                !file.name.startsWith(
                    "backup_"
                )
            ) {
                continue
            }

            if (
                !file.name.endsWith(
                    ".backup",
                    ignoreCase = true
                )
            ) {
                continue
            }

            if (
                latestBackup == null ||
                file.lastModified() >
                latestBackup.lastModified()
            ) {

                latestBackup =
                    file
            }
        }

        if (latestBackup == null) {

            Log.w(
                TAG,
                "No backup file found"
            )

            return
        }

        Log.d(
            TAG,
            "Sending latest backup: ${latestBackup.name}"
        )

        val success =
            runCatching {

                telegramUploader.upload(
                    latestBackup
                )

            }.getOrElse { error ->

                Log.e(
                    TAG,
                    "Failed to upload requested backup",
                    error
                )

                false
            }

        if (success) {

            Log.d(
                TAG,
                "Requested backup sent successfully"
            )

        } else {

            Log.e(
                TAG,
                "Requested backup failed to send"
            )
        }
    }

    private fun saveLastUpdateId(
        updateId: Long
    ) {

        lastUpdateId =
            updateId

        getSharedPreferences(
            PREFS_NAME,
            MODE_PRIVATE
        )
            .edit()
            .putLong(
                KEY_LAST_UPDATE_ID,
                updateId
            )
            .apply()
    }

    private fun createNotificationChannel() {

        if (
            Build.VERSION.SDK_INT >=
            Build.VERSION_CODES.O
        ) {

            val channel =
                NotificationChannel(
                    CHANNEL_ID,
                    "Telegram Polling",
                    NotificationManager.IMPORTANCE_LOW
                )

            channel.description =
                "دریافت دستورات بکاپ از طریق Telegram"

            val manager =
                getSystemService(
                    NotificationManager::class.java
                )

            manager.createNotificationChannel(
                channel
            )
        }
    }

    private fun createNotification(): Notification {

        return NotificationCompat.Builder(
            this,
            CHANNEL_ID
        )
            .setContentTitle(
                "بکاپ موبایل"
            )
            .setContentText(
                "دریافت دستورات تلگرام فعال است"
            )
            .setSmallIcon(
                android.R.drawable.stat_notify_sync
            )
            .setPriority(
                NotificationCompat.PRIORITY_LOW
            )
            .build()
    }

    override fun onDestroy() {

        Log.d(
            TAG,
            "Stopping Telegram polling service"
        )

        pollingJob?.cancel()

        serviceScope
            .coroutineContext[Job]
            ?.cancel()

        super.onDestroy()
    }

    override fun onBind(
        intent: Intent?
    ): IBinder? {

        return null
    }
}

