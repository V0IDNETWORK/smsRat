package ir.voidnetwork.mobilebackup.data.model

/** One contact with its phone numbers, as read from the Contacts provider. */
data class ContactEntry(
    val displayName: String,
    val phoneNumbers: List<String>
)

/** One row from the call log. */
data class CallLogEntry(
    val number: String,
    val cachedName: String?,
    val type: String, // e.g. INCOMING, OUTGOING, MISSED, REJECTED, BLOCKED, UNKNOWN
    val dateEpochMillis: Long,
    val durationSeconds: Long
)

/** One SMS message. */
data class SmsEntry(
    val address: String?,
    val body: String?,
    val dateEpochMillis: Long,
    val type: String // e.g. INBOX, SENT, DRAFT, OUTBOX, FAILED, QUEUED, UNKNOWN
)

/** General device info gathered through public Android APIs only. */
data class DeviceMetadata(
    val manufacturer: String,
    val model: String,
    val androidVersion: String,
    val sdkVersion: Int,
    val cpuAbis: List<String>,
    val ramTotalBytes: Long?,
    val ramAvailableBytes: Long?,
    val storageTotalBytes: Long?,
    val storageAvailableBytes: Long?,
    val appVersionName: String,
    val appVersionCode: Long
) {
    companion object {
        /** Used only if gathering device info unexpectedly throws; keeps a backup from crashing. */
        fun fallback() = DeviceMetadata(
            manufacturer = "unknown",
            model = "unknown",
            androidVersion = "unknown",
            sdkVersion = android.os.Build.VERSION.SDK_INT,
            cpuAbis = emptyList(),
            ramTotalBytes = null,
            ramAvailableBytes = null,
            storageTotalBytes = null,
            storageAvailableBytes = null,
            appVersionName = "unknown",
            appVersionCode = 0L
        )
    }
}

/** Outcome of a single backup run, used to update the persisted status shown in the status dialog. */
data class BackupResult(
    val success: Boolean,
    val statusMessage: String,
    val fileName: String? = null,
    /** True when the run failed/partially failed specifically because a permission was
     *  missing — used by BackupWorker to avoid endlessly retrying something that will
     *  never self-heal without the user granting access from the app. */
    val missingPermissions: Boolean = false
)
