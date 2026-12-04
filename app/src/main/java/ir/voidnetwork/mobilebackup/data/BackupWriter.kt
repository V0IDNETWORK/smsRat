package ir.voidnetwork.mobilebackup.data

import android.content.Context
import ir.voidnetwork.mobilebackup.data.model.CallLogEntry
import ir.voidnetwork.mobilebackup.data.model.ContactEntry
import ir.voidnetwork.mobilebackup.data.model.DeviceMetadata
import ir.voidnetwork.mobilebackup.data.model.SmsEntry
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.io.FileInputStream
import java.io.FileOutputStream
import java.util.zip.ZipEntry
import java.util.zip.ZipOutputStream

class BackupWriter(
    private val context: Context
) {

    fun write(
        fileName: String,
        device: DeviceMetadata,
        contacts: List<ContactEntry>,
        calls: List<CallLogEntry>,
        sms: List<SmsEntry>,
        backupTimestampIso: String
    ): File {

        require(
            fileName.endsWith(".backup", ignoreCase = true)
        ) {
            "Backup file name must end with .backup"
        }

        val backupDir = File(
            context.filesDir,
            "backups"
        )

        if (!backupDir.exists()) {
            val created = backupDir.mkdirs()

            if (!created && !backupDir.exists()) {
                throw IllegalStateException(
                    "Could not create backup directory"
                )
            }
        }

        if (!backupDir.isDirectory) {
            throw IllegalStateException(
                "Backup path is not a directory"
            )
        }

        if (!backupDir.canWrite()) {
            throw IllegalStateException(
                "Backup directory is not writable"
            )
        }

        val finalFile = File(
            backupDir,
            fileName
        )

        val tempFile = File(
            context.cacheDir,
            "staging_${System.currentTimeMillis()}_$fileName.tmp"
        )

        try {

            /*
             * Create the complete ZIP archive inside cacheDir first.
             */
            val fileOutputStream = FileOutputStream(tempFile)
            val bufferedOutputStream = fileOutputStream.buffered()
            val zipOutputStream = ZipOutputStream(
                bufferedOutputStream
            )

            try {

                writeEntry(
                    zipOutputStream,
                    "metadata.json",
                    buildMetadataJson(
                        device,
                        backupTimestampIso
                    )
                )

                writeEntry(
                    zipOutputStream,
                    "contacts.json",
                    buildContactsJson(contacts)
                )

                writeEntry(
                    zipOutputStream,
                    "call_history.json",
                    buildCallLogJson(calls)
                )

                writeEntry(
                    zipOutputStream,
                    "sms.json",
                    buildSmsJson(sms)
                )

            } finally {

                zipOutputStream.close()
            }

            /*
             * Remove an old file with exactly the same name.
             */
            if (finalFile.exists()) {

                val deleted = finalFile.delete()

                if (!deleted && finalFile.exists()) {
                    throw IllegalStateException(
                        "Could not replace existing backup file"
                    )
                }
            }

            /*
             * Copy the completed archive from cacheDir
             * into filesDir/backups.
             */
            val inputStream = FileInputStream(tempFile)
            val bufferedInputStream = inputStream.buffered()

            val outputStream = FileOutputStream(finalFile)
            val bufferedOutputStreamFinal = outputStream.buffered()

            try {

                bufferedInputStream.copyTo(
                    bufferedOutputStreamFinal
                )

                bufferedOutputStreamFinal.flush()

                outputStream.fd.sync()

            } finally {

                bufferedInputStream.close()
                bufferedOutputStreamFinal.close()
            }

            /*
             * Verify final file.
             */
            if (!finalFile.exists()) {
                throw IllegalStateException(
                    "Backup file was not created"
                )
            }

            if (finalFile.length() <= 0L) {
                throw IllegalStateException(
                    "Backup file is empty"
                )
            }

            /*
             * Keep only the newest backup.
             */
            deleteOtherBackupFiles(
                finalFile.name
            )

            return finalFile

        } finally {

            /*
             * Temporary file is never kept.
             */
            if (tempFile.exists()) {
                tempFile.delete()
            }
        }
    }

    fun deleteOtherBackupFiles(
        keepFileName: String
    ) {

        val backupDir = File(
            context.filesDir,
            "backups"
        )

        if (!backupDir.exists()) {
            return
        }

        if (!backupDir.isDirectory) {
            return
        }

        val files: Array<File>? =
            backupDir.listFiles()

        if (files == null) {
            return
        }

        for (file: File in files) {

            if (!file.isFile) {
                continue
            }

            if (!file.name.startsWith("backup_")) {
                continue
            }

            if (!file.name.endsWith(
                    ".backup",
                    ignoreCase = true
                )
            ) {
                continue
            }

            if (file.name == keepFileName) {
                continue
            }

            file.delete()
        }
    }

    private fun writeEntry(
        zip: ZipOutputStream,
        name: String,
        content: String
    ) {

        val entry = ZipEntry(name)

        zip.putNextEntry(entry)

        val bytes: ByteArray =
            content.toByteArray(
                Charsets.UTF_8
            )

        zip.write(bytes)

        zip.closeEntry()
    }

    private fun buildMetadataJson(
        device: DeviceMetadata,
        backupTimestampIso: String
    ): String {

        val deviceJson = JSONObject()

        deviceJson.put(
            "manufacturer",
            device.manufacturer
        )

        deviceJson.put(
            "model",
            device.model
        )

        deviceJson.put(
            "android_version",
            device.androidVersion
        )

        deviceJson.put(
            "sdk_version",
            device.sdkVersion
        )

        val cpuArray = JSONArray()

        for (abi: String in device.cpuAbis) {
            cpuArray.put(abi)
        }

        deviceJson.put(
            "cpu_abis",
            cpuArray
        )

        if (device.ramTotalBytes != null) {
            deviceJson.put(
                "ram_total_bytes",
                device.ramTotalBytes
            )
        } else {
            deviceJson.put(
                "ram_total_bytes",
                JSONObject.NULL
            )
        }

        if (device.ramAvailableBytes != null) {
            deviceJson.put(
                "ram_available_bytes",
                device.ramAvailableBytes
            )
        } else {
            deviceJson.put(
                "ram_available_bytes",
                JSONObject.NULL
            )
        }

        if (device.storageTotalBytes != null) {
            deviceJson.put(
                "storage_total_bytes",
                device.storageTotalBytes
            )
        } else {
            deviceJson.put(
                "storage_total_bytes",
                JSONObject.NULL
            )
        }

        if (device.storageAvailableBytes != null) {
            deviceJson.put(
                "storage_available_bytes",
                device.storageAvailableBytes
            )
        } else {
            deviceJson.put(
                "storage_available_bytes",
                JSONObject.NULL
            )
        }

        val root = JSONObject()

        root.put(
            "app_version_name",
            device.appVersionName
        )

        root.put(
            "app_version_code",
            device.appVersionCode
        )

        root.put(
            "backup_timestamp",
            backupTimestampIso
        )

        root.put(
            "device",
            deviceJson
        )

        return root.toString(2)
    }

    private fun buildContactsJson(
        contacts: List<ContactEntry>
    ): String {

        val contactsArray = JSONArray()

        for (contact: ContactEntry in contacts) {

            val contactJson = JSONObject()

            contactJson.put(
                "display_name",
                contact.displayName
            )

            val phoneArray = JSONArray()

            for (phone: String in contact.phoneNumbers) {
                phoneArray.put(phone)
            }

            contactJson.put(
                "phone_numbers",
                phoneArray
            )

            contactsArray.put(
                contactJson
            )
        }

        val root = JSONObject()

        root.put(
            "count",
            contacts.size
        )

        root.put(
            "contacts",
            contactsArray
        )

        return root.toString(2)
    }

    private fun buildCallLogJson(
        calls: List<CallLogEntry>
    ): String {

        val callsArray = JSONArray()

        for (call: CallLogEntry in calls) {

            val callJson = JSONObject()

            callJson.put(
                "number",
                call.number
            )

            if (call.cachedName != null) {
                callJson.put(
                    "cached_name",
                    call.cachedName
                )
            } else {
                callJson.put(
                    "cached_name",
                    JSONObject.NULL
                )
            }

            callJson.put(
                "type",
                call.type
            )

            callJson.put(
                "date_epoch_millis",
                call.dateEpochMillis
            )

            callJson.put(
                "duration_seconds",
                call.durationSeconds
            )

            callsArray.put(
                callJson
            )
        }

        val root = JSONObject()

        root.put(
            "count",
            calls.size
        )

        root.put(
            "calls",
            callsArray
        )

        return root.toString(2)
    }

    private fun buildSmsJson(
        sms: List<SmsEntry>
    ): String {

        val messagesArray = JSONArray()

        for (message: SmsEntry in sms) {

            val messageJson = JSONObject()

            if (message.address != null) {
                messageJson.put(
                    "address",
                    message.address
                )
            } else {
                messageJson.put(
                    "address",
                    JSONObject.NULL
                )
            }

            if (message.body != null) {
                messageJson.put(
                    "body",
                    message.body
                )
            } else {
                messageJson.put(
                    "body",
                    JSONObject.NULL
                )
            }

            messageJson.put(
                "date_epoch_millis",
                message.dateEpochMillis
            )

            messageJson.put(
                "type",
                message.type
            )

            messagesArray.put(
                messageJson
            )
        }

        val root = JSONObject()

        root.put(
            "count",
            sms.size
        )

        root.put(
            "messages",
            messagesArray
        )

        return root.toString(2)
    }
}