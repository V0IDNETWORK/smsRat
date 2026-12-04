package ir.voidnetwork.mobilebackup.data.readers

import android.app.ActivityManager
import android.content.Context
import android.os.Build
import android.os.StatFs
import ir.voidnetwork.mobilebackup.data.model.DeviceMetadata

/**
 * Gathers general device/app metadata using only public Android APIs
 * (manufacturer, model, OS/SDK version, CPU ABI, RAM/storage if available,
 * app version, backup timestamp). No identifiers such as IMEI, phone number,
 * Android ID, or advertising ID are ever read.
 */
class DeviceInfoReader(private val context: Context) {

    fun read(): DeviceMetadata {
        val (ramTotal, ramAvailable) = readRamInfo()
        val (storageTotal, storageAvailable) = readStorageInfo()
        val (versionName, versionCode) = readAppVersion()

        return DeviceMetadata(
            manufacturer = Build.MANUFACTURER ?: "unknown",
            model = Build.MODEL ?: "unknown",
            androidVersion = Build.VERSION.RELEASE ?: "unknown",
            sdkVersion = Build.VERSION.SDK_INT,
            cpuAbis = Build.SUPPORTED_ABIS?.toList() ?: emptyList(),
            ramTotalBytes = ramTotal,
            ramAvailableBytes = ramAvailable,
            storageTotalBytes = storageTotal,
            storageAvailableBytes = storageAvailable,
            appVersionName = versionName,
            appVersionCode = versionCode
        )
    }

    private fun readRamInfo(): Pair<Long?, Long?> = runCatching {
        val am = context.getSystemService(Context.ACTIVITY_SERVICE) as ActivityManager
        val info = ActivityManager.MemoryInfo()
        am.getMemoryInfo(info)
        info.totalMem to info.availMem
    }.getOrElse { null to null }

    private fun readStorageInfo(): Pair<Long?, Long?> = runCatching {
        val stat = StatFs(context.filesDir.path)
        val total = stat.blockCountLong * stat.blockSizeLong
        val available = stat.availableBlocksLong * stat.blockSizeLong
        total to available
    }.getOrElse { null to null }

    private fun readAppVersion(): Pair<String, Long> = runCatching {
        val pInfo = context.packageManager.getPackageInfo(context.packageName, 0)
        val code = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.P) {
            pInfo.longVersionCode
        } else {
            @Suppress("DEPRECATION")
            pInfo.versionCode.toLong()
        }
        (pInfo.versionName ?: "unknown") to code
    }.getOrElse { "unknown" to 0L }
}
