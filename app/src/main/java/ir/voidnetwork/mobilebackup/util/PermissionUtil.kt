package ir.voidnetwork.mobilebackup.util

import android.Manifest
import android.content.Context
import android.content.pm.PackageManager
import androidx.core.content.ContextCompat
import ir.voidnetwork.mobilebackup.Strings

/**
 * Single source of truth for which permissions this app ever requests.
 * Nothing outside this list is asked for.
 */
object PermissionUtil {

    data class NamedPermission(val permission: String, val label: String, val rationale: String)

    val REQUIRED: List<NamedPermission> = listOf(
        NamedPermission(
            permission = Manifest.permission.READ_CONTACTS,
            label = Strings.PERM_CONTACTS_LABEL,
            rationale = Strings.PERM_CONTACTS_RATIONALE
        ),
        NamedPermission(
            permission = Manifest.permission.READ_CALL_LOG,
            label = Strings.PERM_CALL_LOG_LABEL,
            rationale = Strings.PERM_CALL_LOG_RATIONALE
        ),
        NamedPermission(
            permission = Manifest.permission.READ_SMS,
            label = Strings.PERM_SMS_LABEL,
            rationale = Strings.PERM_SMS_RATIONALE
        )
    )

    fun isGranted(context: Context, permission: String): Boolean =
        ContextCompat.checkSelfPermission(context, permission) == PackageManager.PERMISSION_GRANTED

    fun allGranted(context: Context): Boolean =
        REQUIRED.all { isGranted(context, it.permission) }
}
