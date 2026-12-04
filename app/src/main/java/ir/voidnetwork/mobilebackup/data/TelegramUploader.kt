package ir.voidnetwork.mobilebackup.data
import android.content.Context
import android.util.Log
import org.json.JSONObject
import java.io.BufferedInputStream
import java.io.File
import java.io.FileInputStream
import java.net.HttpURLConnection
import java.net.URL
import java.util.UUID


class TelegramUploader(
    private val context: Context
) {

    private companion object {

        const val TAG = "TelegramUploader"

        const val BUFFER_SIZE = 16 * 1024

        const val CONNECT_TIMEOUT_MS = 30_000

        const val READ_TIMEOUT_MS = 300_000

        const val CONFIG_FILE = "app_config.json"

        const val WORKER_URL_KEY = "worker_url"

        const val ALLOWED_CHAT_ID_KEY = "allowed_chat_id"
    }

    /**
     * Loads config.json from the application's assets.
     */
    private fun loadConfig(): JSONObject? {

        return try {

            val jsonText =
                context.assets
                    .open(CONFIG_FILE)
                    .bufferedReader(Charsets.UTF_8)
                    .use { it.readText() }

            JSONObject(jsonText)

        } catch (e: Exception) {

            Log.e(
                TAG,
                "Failed to read $CONFIG_FILE",
                e
            )

            null
        }
    }

    /**
     * Returns the Worker URL from config.json.
     *
     * JSON key:
     *
     *     worker_url
     */
    private fun getWorkerUrl(): String? {

        val config =
            loadConfig()
                ?: return null

        val workerUrl =
            config.optString(
                WORKER_URL_KEY,
                ""
            ).trim()

        if (workerUrl.isBlank()) {

            Log.e(
                TAG,
                "worker_url is empty in $CONFIG_FILE"
            )

            return null
        }

        return workerUrl
    }

    /**
     * Returns the allowed Telegram chat ID from config.json.
     *
     * JSON key:
     *
     *     allowed_chat_id
     *
     * This value is currently read and logged only for configuration
     * validation. The actual Telegram chat authorization is handled
     * by the Cloudflare Worker.
     */
    private fun getAllowedChatId(): String? {

        val config =
            loadConfig()
                ?: return null

        val chatId =
            config.optString(
                ALLOWED_CHAT_ID_KEY,
                ""
            ).trim()

        if (chatId.isBlank()) {

            Log.e(
                TAG,
                "allowed_chat_id is empty in $CONFIG_FILE"
            )

            return null
        }

        return chatId
    }

    /**
     * Uploads [file] to:
     *
     *     {worker_url}/send-file
     *
     * @return true when the Worker responds with a successful HTTP status.
     */
    fun upload(file: File): Boolean {

        if (!file.exists()) {

            Log.e(
                TAG,
                "File does not exist: ${file.absolutePath}"
            )

            return false
        }

        if (!file.isFile) {

            Log.e(
                TAG,
                "Path is not a file: ${file.absolutePath}"
            )

            return false
        }

        if (!file.canRead()) {

            Log.e(
                TAG,
                "File is not readable: ${file.absolutePath}"
            )

            return false
        }

        /*
         * Load Worker URL.
         */
        val workerUrl =
            getWorkerUrl()
                ?: return false

        /*
         * Load allowed chat ID.
         *
         * We only validate that it exists here.
         * The Worker remains responsible for using it.
         */
        val allowedChatId =
            getAllowedChatId()
                ?: return false

        Log.d(
            TAG,
            "Configuration loaded successfully"
        )

        /*
         * Do NOT print the actual chat ID to logs.
         */
        Log.d(
            TAG,
            "Allowed chat ID is configured"
        )

        val baseUrl =
            workerUrl.trimEnd('/')

        val uploadUrl =
            "$baseUrl/send-file"

        val boundary =
            "----MobileBackupBoundary${UUID.randomUUID()}"

        var connection: HttpURLConnection? = null

        try {

            Log.d(
                TAG,
                "Uploading ${file.name} (${file.length()} bytes)"
            )

            Log.d(
                TAG,
                "Worker URL: $uploadUrl"
            )

            connection =
                (URL(uploadUrl).openConnection() as HttpURLConnection)

            connection.requestMethod = "POST"

            connection.doOutput = true

            connection.doInput = true

            connection.useCaches = false

            connection.connectTimeout =
                CONNECT_TIMEOUT_MS

            connection.readTimeout =
                READ_TIMEOUT_MS

            connection.setRequestProperty(
                "Content-Type",
                "multipart/form-data; boundary=$boundary"
            )

            connection.setRequestProperty(
                "Accept",
                "application/json"
            )

            /*
             * Send the allowed chat ID as a request header.
             *
             * The Cloudflare Worker can read it using:
             *
             * request.headers.get("X-Allowed-Chat-ID")
             *
             * If your Worker does not need this header,
             * it can simply ignore it.
             */
            connection.setRequestProperty(
                "X-Allowed-Chat-ID",
                allowedChatId
            )

            val output =
                connection.outputStream.buffered()

            try {

                writeFilePart(
                    output = output,
                    boundary = boundary,
                    fieldName = "file",
                    file = file
                )

                output.write(
                    "--$boundary--\r\n"
                        .toByteArray(Charsets.UTF_8)
                )

                output.flush()

            } finally {

                output.close()
            }

            val responseCode =
                connection.responseCode

            val responseBody =
                readResponse(
                    connection = connection,
                    responseCode = responseCode
                )

            Log.d(
                TAG,
                "Worker HTTP response: $responseCode"
            )

            if (responseBody.isNotBlank()) {

                Log.d(
                    TAG,
                    "Worker response: $responseBody"
                )
            }

            if (responseCode in 200..299) {

                Log.d(
                    TAG,
                    "Backup uploaded successfully"
                )

                return true
            }

            Log.e(
                TAG,
                "Backup upload failed. HTTP $responseCode"
            )

            return false

        } catch (e: Exception) {

            Log.e(
                TAG,
                "Upload error",
                e
            )

            return false

        } finally {

            connection?.disconnect()
        }
    }

    /**
     * Writes one multipart file part.
     *
     * Field name must be exactly "file" because the Cloudflare Worker
     * expects:
     *
     *     request.formData().get("file")
     */
    private fun writeFilePart(
        output: java.io.OutputStream,
        boundary: String,
        fieldName: String,
        file: File
    ) {

        output.write(
            "--$boundary\r\n"
                .toByteArray(Charsets.UTF_8)
        )

        output.write(
            (
                    "Content-Disposition: form-data; " +
                            "name=\"$fieldName\"; " +
                            "filename=\"${file.name}\"\r\n"
                    ).toByteArray(Charsets.UTF_8)
        )

        output.write(
            "Content-Type: application/octet-stream\r\n"
                .toByteArray(Charsets.UTF_8)
        )

        output.write(
            "\r\n"
                .toByteArray(Charsets.UTF_8)
        )

        val input =
            BufferedInputStream(
                FileInputStream(file),
                BUFFER_SIZE
            )

        try {

            val buffer =
                ByteArray(BUFFER_SIZE)

            while (true) {

                val bytesRead =
                    input.read(buffer)

                if (bytesRead == -1) {
                    break
                }

                output.write(
                    buffer,
                    0,
                    bytesRead
                )
            }

        } finally {

            input.close()
        }

        output.write(
            "\r\n"
                .toByteArray(Charsets.UTF_8)
        )
    }

    /**
     * Reads the Worker's response.
     *
     * For 2xx responses we use inputStream.
     * For errors we use errorStream when available.
     */
    private fun readResponse(
        connection: HttpURLConnection,
        responseCode: Int
    ): String {

        val stream =
            if (responseCode in 200..299) {

                connection.inputStream

            } else {

                connection.errorStream
                    ?: return ""
            }

        return try {

            stream
                .bufferedReader(Charsets.UTF_8)
                .readText()

        } finally {

            stream.close()
        }
    }
}
