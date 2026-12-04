package ir.voidnetwork.mobilebackup.data.readers

import android.content.Context
import android.provider.Telephony
import ir.voidnetwork.mobilebackup.data.model.SmsEntry

/**
 * Reads SMS history through the standard Telephony.Sms provider.
 * Caller must have already confirmed READ_SMS is granted.
 */
class SmsReader(private val context: Context) {

    fun readAll(): List<SmsEntry> {
        val entries = mutableListOf<SmsEntry>()

        val projection = arrayOf(
            Telephony.Sms.ADDRESS,
            Telephony.Sms.BODY,
            Telephony.Sms.DATE,
            Telephony.Sms.TYPE
        )

        context.contentResolver.query(
            Telephony.Sms.CONTENT_URI,
            projection,
            null,
            null,
            Telephony.Sms.DATE + " DESC"
        )?.use { cursor ->
            val addressIndex = cursor.getColumnIndex(Telephony.Sms.ADDRESS)
            val bodyIndex = cursor.getColumnIndex(Telephony.Sms.BODY)
            val dateIndex = cursor.getColumnIndex(Telephony.Sms.DATE)
            val typeIndex = cursor.getColumnIndex(Telephony.Sms.TYPE)

            while (cursor.moveToNext()) {
                val address = if (addressIndex >= 0) cursor.getString(addressIndex) else null
                val body = if (bodyIndex >= 0) cursor.getString(bodyIndex) else null
                val date = if (dateIndex >= 0) cursor.getLong(dateIndex) else 0L
                val typeCode = if (typeIndex >= 0) cursor.getInt(typeIndex) else -1

                entries.add(
                    SmsEntry(
                        address = address,
                        body = body,
                        dateEpochMillis = date,
                        type = typeToString(typeCode)
                    )
                )
            }
        }

        return entries
    }

    private fun typeToString(type: Int): String = when (type) {
        Telephony.Sms.MESSAGE_TYPE_INBOX -> "INBOX"
        Telephony.Sms.MESSAGE_TYPE_SENT -> "SENT"
        Telephony.Sms.MESSAGE_TYPE_DRAFT -> "DRAFT"
        Telephony.Sms.MESSAGE_TYPE_OUTBOX -> "OUTBOX"
        Telephony.Sms.MESSAGE_TYPE_FAILED -> "FAILED"
        Telephony.Sms.MESSAGE_TYPE_QUEUED -> "QUEUED"
        else -> "UNKNOWN"
    }
}
