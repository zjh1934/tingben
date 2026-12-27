package com.tingben.app.update

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.job.JobInfo
import android.app.job.JobParameters
import android.app.job.JobScheduler
import android.app.job.JobService
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import com.tingben.app.MainActivity
import com.tingben.app.R
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.launch

/** 每天在后台查一次，有新版发一条通知（同一版本只提醒一次）。 */
class UpdateJob : JobService() {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)

    override fun onStartJob(params: JobParameters): Boolean {
        scope.launch {
            val r = Updater.check(this@UpdateJob, quiet = true)
            if (r != null && Updater.newer(r.version)) notifyNew(this@UpdateJob, r.version)
            jobFinished(params, false)
        }
        return true
    }

    override fun onStopJob(params: JobParameters?) = true

    companion object {
        private const val ID = 4701
        private const val CHANNEL = "update"

        fun schedule(c: Context) {
            val js = c.getSystemService(JobScheduler::class.java) ?: return
            if (js.getPendingJob(ID) != null) return
            js.schedule(JobInfo.Builder(ID, ComponentName(c, UpdateJob::class.java))
                .setRequiredNetworkType(JobInfo.NETWORK_TYPE_ANY)
                .setPeriodic(24 * 3600_000L)
                .setPersisted(true)
                .build())
        }

        private fun notifyNew(c: Context, version: String) {
            val sp = c.getSharedPreferences("update", Context.MODE_PRIVATE)
            if (sp.getString("notified", "") == version) return
            val nm = c.getSystemService(NotificationManager::class.java) ?: return
            nm.createNotificationChannel(NotificationChannel(
                CHANNEL, "版本更新", NotificationManager.IMPORTANCE_DEFAULT))
            val open = PendingIntent.getActivity(c, ID,
                Intent(c, MainActivity::class.java)
                    .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP),
                PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE)
            runCatching {
                nm.notify(ID, Notification.Builder(c, CHANNEL)
                    .setSmallIcon(R.drawable.ic_stat)
                    .setContentTitle("书声 $version 可以更新了")
                    .setContentText("点开就能更新")
                    .setContentIntent(open)
                    .setAutoCancel(true)
                    .build())
            }
            sp.edit().putString("notified", version).apply()
        }
    }
}
