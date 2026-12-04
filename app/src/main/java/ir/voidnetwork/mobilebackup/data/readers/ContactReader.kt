package ir.voidnetwork.mobilebackup.data.readers

import android.content.Context
import android.provider.ContactsContract
import ir.voidnetwork.mobilebackup.data.model.ContactEntry

/**
 * Reads all contacts visible to this app through the standard ContactsContract API.
 * Caller must have already confirmed READ_CONTACTS is granted; this class never
 * requests or checks permissions itself.
 */
class ContactReader(private val context: Context) {

    private data class MutableContact(val displayName: String, val numbers: MutableList<String>)

    fun readAll(): List<ContactEntry> {
        val contactsById = LinkedHashMap<String, MutableContact>()

        val projection = arrayOf(
            ContactsContract.CommonDataKinds.Phone.CONTACT_ID,
            ContactsContract.CommonDataKinds.Phone.DISPLAY_NAME,
            ContactsContract.CommonDataKinds.Phone.NUMBER
        )

        context.contentResolver.query(
            ContactsContract.CommonDataKinds.Phone.CONTENT_URI,
            projection,
            null,
            null,
            ContactsContract.CommonDataKinds.Phone.DISPLAY_NAME + " ASC"
        )?.use { cursor ->
            val idIndex = cursor.getColumnIndex(ContactsContract.CommonDataKinds.Phone.CONTACT_ID)
            val nameIndex = cursor.getColumnIndex(ContactsContract.CommonDataKinds.Phone.DISPLAY_NAME)
            val numberIndex = cursor.getColumnIndex(ContactsContract.CommonDataKinds.Phone.NUMBER)

            while (cursor.moveToNext()) {
                val contactId = if (idIndex >= 0) cursor.getString(idIndex) else null
                val name = (if (nameIndex >= 0) cursor.getString(nameIndex) else null) ?: "Unknown"
                val number = (if (numberIndex >= 0) cursor.getString(numberIndex) else null) ?: continue
                val key = contactId ?: name

                val entry = contactsById.getOrPut(key) { MutableContact(name, mutableListOf()) }
                if (!entry.numbers.contains(number)) {
                    entry.numbers.add(number)
                }
            }
        }

        return contactsById.values.map { ContactEntry(it.displayName, it.numbers) }
    }
}
