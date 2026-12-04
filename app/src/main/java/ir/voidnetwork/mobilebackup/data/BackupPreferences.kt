package ir.voidnetwork.mobilebackup.data

import android.content.Context
import androidx.datastore.preferences.core.booleanPreferencesKey
import androidx.datastore.preferences.core.edit
import androidx.datastore.preferences.core.intPreferencesKey
import androidx.datastore.preferences.core.longPreferencesKey
import androidx.datastore.preferences.core.stringPreferencesKey
import androidx.datastore.preferences.preferencesDataStore
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.flow.map

private val Context.dataStore by preferencesDataStore(
    name = "mobile_backup_settings"
)

/**
 * Application settings and information about the last backup run.
 *
 * Backup location is intentionally NOT stored here.
 * Backups are always written to:
 *
 *     context.filesDir/backups
 */
data class BackupSettings(
    val setupComplete: Boolean = false,
    val intervalMinutes: Int = DEFAULT_INTERVAL_MINUTES,
    val schedulingActive: Boolean = false,
    val lastBackupTimestamp: String? = null,
    val lastBackupStatus: String? = null,
    val lastBackupFileName: String? = null,
    val lastBackupEpoch: Long? = null
) {
    companion object {
        /**
         * Default automatic backup interval.
         */
        const val DEFAULT_INTERVAL_MINUTES = 10
    }
}

class BackupPreferences(
    private val context: Context
) {

    private object Keys {
        val SETUP_COMPLETE =
            booleanPreferencesKey("setup_complete")

        val INTERVAL_MINUTES =
            intPreferencesKey("interval_minutes")

        val SCHEDULING_ACTIVE =
            booleanPreferencesKey("scheduling_active")

        val LAST_BACKUP_TS =
            stringPreferencesKey("last_backup_timestamp")

        val LAST_BACKUP_STATUS =
            stringPreferencesKey("last_backup_status")

        val LAST_BACKUP_EPOCH =
            longPreferencesKey("last_backup_epoch")

        val LAST_BACKUP_FILE_NAME =
            stringPreferencesKey("last_backup_file_name")
    }

    /**
     * Observable application settings.
     */
    val settingsFlow: Flow<BackupSettings> =
        context.dataStore.data.map { prefs ->

            BackupSettings(
                setupComplete =
                    prefs[Keys.SETUP_COMPLETE] ?: false,

                intervalMinutes =
                    prefs[Keys.INTERVAL_MINUTES]
                        ?: BackupSettings.DEFAULT_INTERVAL_MINUTES,

                schedulingActive =
                    prefs[Keys.SCHEDULING_ACTIVE] ?: false,

                lastBackupTimestamp =
                    prefs[Keys.LAST_BACKUP_TS],

                lastBackupStatus =
                    prefs[Keys.LAST_BACKUP_STATUS],

                lastBackupFileName =
                    prefs[Keys.LAST_BACKUP_FILE_NAME],

                lastBackupEpoch =
                    prefs[Keys.LAST_BACKUP_EPOCH]
            )
        }

    /**
     * Returns the current settings once.
     */
    suspend fun current(): BackupSettings {
        return settingsFlow.first()
    }

    /**
     * Marks the initial application setup as completed.
     */
    suspend fun setSetupComplete(
        complete: Boolean
    ) {
        context.dataStore.edit { prefs ->
            prefs[Keys.SETUP_COMPLETE] = complete
        }
    }

    /**
     * Changes the automatic backup interval.
     *
     * Minimum accepted value is 1 minute.
     */
    suspend fun setIntervalMinutes(
        minutes: Int
    ) {
        require(minutes >= 1) {
            "Backup interval must be at least 1 minute."
        }

        context.dataStore.edit { prefs ->
            prefs[Keys.INTERVAL_MINUTES] = minutes
        }
    }

    /**
     * Enables or disables automatic scheduling.
     */
    suspend fun setSchedulingActive(
        active: Boolean
    ) {
        context.dataStore.edit { prefs ->
            prefs[Keys.SCHEDULING_ACTIVE] = active
        }
    }

    /**
     * Stores information about the latest backup attempt.
     *
     * @param timestampLabel Human-readable timestamp.
     * @param epochMillis Exact timestamp in milliseconds.
     * @param status Backup status, for example "SUCCESS" or "FAILED".
     * @param fileName Final .backup file name, or null when no file was created.
     */
    suspend fun updateLastBackup(
        timestampLabel: String,
        epochMillis: Long,
        status: String,
        fileName: String?
    ) {
        context.dataStore.edit { prefs ->

            prefs[Keys.LAST_BACKUP_TS] = timestampLabel

            prefs[Keys.LAST_BACKUP_EPOCH] = epochMillis

            prefs[Keys.LAST_BACKUP_STATUS] = status

            if (fileName != null) {
                prefs[Keys.LAST_BACKUP_FILE_NAME] = fileName
            } else {
                prefs.remove(Keys.LAST_BACKUP_FILE_NAME)
            }
        }
    }

    /**
     * Clears information about the previous backup.
     *
     * Useful when resetting application state.
     */
    suspend fun clearLastBackup() {
        context.dataStore.edit { prefs ->

            prefs.remove(Keys.LAST_BACKUP_TS)
            prefs.remove(Keys.LAST_BACKUP_STATUS)
            prefs.remove(Keys.LAST_BACKUP_EPOCH)
            prefs.remove(Keys.LAST_BACKUP_FILE_NAME)
        }
    }

    /**
     * Resets all application preferences to defaults.
     *
     * This does NOT delete existing backup files.
     */
    suspend fun reset() {
        context.dataStore.edit { prefs ->
            prefs.clear()
        }
    }
}