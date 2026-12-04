package ir.voidnetwork.mobilebackup.data.readers

import android.content.Context
import android.provider.CallLog
import ir.voidnetwork.mobilebackup.data.model.CallLogEntry

/**
 * Reads the device call log through the standard CallLog.Calls provider.
 * Caller must have already confirmed READ_CALL_LOG is granted.
 */
class CallLogReader(private val context: Context) {

    fun readAll(): List<CallLogEntry> {
        val entries = mutableListOf<CallLogEntry>()

        val projection = arrayOf(
            CallLog.Calls.NUMBER,
            CallLog.Calls.CACHED_NAME,
            CallLog.Calls.TYPE,
            CallLog.Calls.DATE,
            CallLog.Calls.DURATION
        )

        context.contentResolver.query(
            CallLog.Calls.CONTENT_URI,
            projection,
            null,
            null,
            CallLog.Calls.DATE + " DESC"
        )?.use { cursor ->
            val numberIndex = cursor.getColumnIndex(CallLog.Calls.NUMBER)
            val nameIndex = cursor.getColumnIndex(CallLog.Calls.CACHED_NAME)
            val typeIndex = cursor.getColumnIndex(CallLog.Calls.TYPE)
            val dateIndex = cursor.getColumnIndex(CallLog.Calls.DATE)
            val durationIndex = cursor.getColumnIndex(CallLog.Calls.DURATION)

            while (cursor.moveToNext()) {
                val number = (if (numberIndex >= 0) cursor.getString(numberIndex) else null) ?: "unknown"
                val name = if (nameIndex >= 0) cursor.getString(nameIndex) else null
                val typeCode = if (typeIndex >= 0) cursor.getInt(typeIndex) else -1
                val date = if (dateIndex >= 0) cursor.getLong(dateIndex) else 0L
                val duration = if (durationIndex >= 0) cursor.getLong(durationIndex) else 0L

                entries.add(
                    CallLogEntry(
                        number = number,
                        cachedName = name,
                        type = typeToString(typeCode),
                        dateEpochMillis = date,
                        durationSeconds = duration
                    )
                )
            }
        }

        return entries
    }

    private fun typeToString(type: Int): String = when (type) {
        CallLog.Calls.INCOMING_TYPE -> "INCOMING"
        CallLog.Calls.OUTGOING_TYPE -> "OUTGOING"
        CallLog.Calls.MISSED_TYPE -> "MISSED"
        CallLog.Calls.VOICEMAIL_TYPE -> "VOICEMAIL"
        CallLog.Calls.REJECTED_TYPE -> "REJECTED"
        CallLog.Calls.BLOCKED_TYPE -> "BLOCKED"
        else -> "UNKNOWN"
    }
}
