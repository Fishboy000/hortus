package com.hortus.mobile

import android.content.ContentProvider
import android.content.ContentValues
import android.content.Context
import android.database.Cursor
import android.net.Uri
import android.os.ParcelFileDescriptor
import java.io.File
import java.io.FileNotFoundException

internal const val APK_MIME = "application/vnd.android.package-archive"

/**
 * 只读暴露应用内更新下载好的 APK。Android 7+ 禁止把 file:// 交给别的应用（FileUriExposedException），
 * 系统安装器要 content:// + FLAG_GRANT_READ_URI_PERMISSION；不引 AndroidX，自带一个最小 Provider。
 * 只认 filesDir/update/hortus-update.apk 这一个文件，manifest 里 exported=false、grantUriPermissions=true。
 */
class ApkProvider : ContentProvider() {

    override fun onCreate(): Boolean = true

    override fun getType(uri: Uri): String = APK_MIME

    override fun openFile(uri: Uri, mode: String): ParcelFileDescriptor {
        val ctx = context ?: throw FileNotFoundException("no context")
        val apk = File(File(ctx.filesDir, "update"), UPDATE_APK_NAME)
        if (!apk.exists()) throw FileNotFoundException("update apk not found")
        return ParcelFileDescriptor.open(apk, ParcelFileDescriptor.MODE_READ_ONLY)
    }

    override fun query(
        uri: Uri, projection: Array<out String>?, selection: String?,
        selectionArgs: Array<out String>?, sortOrder: String?
    ): Cursor? = null

    override fun insert(uri: Uri, values: ContentValues?): Uri? = null

    override fun delete(uri: Uri, selection: String?, selectionArgs: Array<out String>?): Int = 0

    override fun update(
        uri: Uri, values: ContentValues?, selection: String?,
        selectionArgs: Array<out String>?
    ): Int = 0

    companion object {
        const val UPDATE_APK_NAME = "hortus-update.apk"

        fun uriFor(ctx: Context, file: File): Uri =
            Uri.Builder()
                .scheme("content")
                .authority(ctx.packageName + ".apkprovider")
                .appendPath(file.name)
                .build()
    }
}