package com.hortus.mobile

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.util.Log

/**
 * 覆盖安装完成后系统发 MY_PACKAGE_REPLACED（只发给本包）：把升级好的 MainActivity 拉起来，相当于自动重启。
 * 部分 ROM 对后台启动 Activity 有额外限制，拉不起来时用户在系统安装完成页点「打开」即可，数据不受影响。
 */
class UpdateRestartReceiver : BroadcastReceiver() {

    override fun onReceive(context: Context, intent: Intent) {
        if (intent.action != Intent.ACTION_MY_PACKAGE_REPLACED) return
        val launch = Intent(context, MainActivity::class.java).addFlags(
            Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP
        )
        try {
            context.startActivity(launch)
        } catch (t: Throwable) {
            Log.w("HortusMobile", "auto restart failed: ${t.message}")
        }
    }
}