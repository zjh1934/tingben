package com.tingben.app

import androidx.activity.ComponentActivity
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.compose.ui.test.onNodeWithContentDescription
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.onRoot
import androidx.compose.ui.test.performClick
import com.github.takahirom.roborazzi.ExperimentalRoborazziApi
import com.github.takahirom.roborazzi.captureRoboImage
import com.github.takahirom.roborazzi.captureScreenRoboImage
import com.tingben.app.core.BookStore
import com.tingben.app.core.ClipLibrary
import com.tingben.app.core.PlayQueue
import com.tingben.app.core.Track
import com.tingben.app.core.TaskInfo
import com.tingben.app.core.TaskResume
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config
import org.robolectric.annotation.GraphicsMode

/** 把主要页面渲染成图片，改界面时对着看。不做像素比对。 */
@RunWith(RobolectricTestRunner::class)
@GraphicsMode(GraphicsMode.Mode.NATIVE)
@Config(sdk = [34], qualifiers = "w393dp-h852dp-xxhdpi", application = android.app.Application::class)
class ScreenshotTest {
    @get:Rule val rule = createAndroidComposeRule<ComponentActivity>()

    private fun seedBooks() {
        val c = rule.activity
        val body = (1..12).joinToString("\n\n") { n ->
            "第${n}章 山路与灯火\n" + "天色将晚，山路上积了厚厚一层雪，远处的客栈亮起一盏灯。".repeat(20)
        }
        BookStore.add(c, "山中来信", body, "input")
        BookStore.add(c, "人间草木", body + "\n完", "input")
        BookStore.add(c, "边城", "翠翠在白塔下长大。\n$body", "input")
    }

    private fun seedClips() {
        val c = rule.activity
        listOf("清晨的洱海起了一层薄雾，渔船慢慢划开水面。" to true,
            "今天要记得给窗台上的薄荷浇水。" to true,
            "一段没能合成成功的文字。" to false).forEach { (t, ok) ->
            val item = ClipLibrary.create(c, t)
            if (ok) { item.audio.parentFile?.mkdirs(); item.audio.writeBytes(ByteArray(64044)) }
            ClipLibrary.finish(c, item.id, ok)
        }
    }

    private fun start(dark: Boolean) {
        applyAppTheme(rule.activity, if (dark) 2 else 1)
        PlayQueue.attach(rule.activity)
        rule.setContent { TingbenTheme { App() } }
        rule.waitForIdle()
    }

    private fun shot(name: String) {
        rule.waitForIdle()
        rule.onRoot().captureRoboImage("build/shots/$name.png")
    }

    /** 有弹窗时整屏截（含对话框窗口）。 */
    @OptIn(ExperimentalRoborazziApi::class)
    private fun screen(name: String) {
        rule.waitForIdle()
        captureScreenRoboImage("build/shots/$name.png")
    }

    private fun openShelf() {
        rule.onNodeWithContentDescription("打开书架").performClick()
        rule.waitForIdle()
    }

    private fun tour(prefix: String, dark: Boolean) {
        seedBooks(); seedClips()
        start(dark)
        shot("${prefix}1_home")
        openShelf(); shot("${prefix}2_shelf")
        rule.onNodeWithText("山中来信").performClick()
        shot("${prefix}3_chapters")
    }

    @Test fun light() = tour("l", false)
    @Test fun dark() = tour("d", true)

    @Test fun empty() {
        start(false); shot("e1_home")
        openShelf(); shot("e2_shelf")
    }

    @Test fun settings() {
        start(false); openShelf()
        rule.onNodeWithContentDescription("打开设置").performClick()
        shot("s1_settings")
        rule.onNodeWithText("展开 ›").performClick()
        shot("s2_advanced")
        rule.onNodeWithText("外观").performClick()
        shot("s3_appearance")
    }

    @Test fun produceSettings() {
        seedBooks(); start(false); openShelf()
        rule.onNodeWithText("山中来信").performClick()
        rule.waitForIdle()
        rule.onNodeWithContentDescription("更多").performClick()
        rule.waitForIdle()
        rule.onNodeWithText("声音与制作设置").performClick()
        shot("s4_produce")
    }

    @Test fun chapters() {
        seedBooks(); start(false); openShelf()
        rule.onNodeWithText("山中来信").performClick()
        rule.waitForIdle()
        rule.onNodeWithText("选择章节").performClick()
        rule.onNodeWithText("第2章 山路与灯火").performClick()
        shot("c1_select")
        rule.onNodeWithText("完成").performClick()
        rule.onNodeWithText("第3章 山路与灯火").performClick()
        shot("c2_reader")
    }

    @Test fun working() {
        seedBooks()
        val c = rule.activity
        val book = BookStore.list(c).first { it.title == "人间草木" }
        TaskResume.save(c, TaskInfo(book.id, book.title, null, false, false,
            80, 20, "stopped", "", System.currentTimeMillis()))
        start(false)
        screen("w1_home_work")
        rule.onNodeWithText("《人间草木》").performClick()
        rule.waitForIdle()
        screen("w2_hub_resume")
    }

    @Test fun models() {
        start(false)
        rule.onNodeWithText("去导入 ›").performClick()
        shot("m1_models")
    }

    @Test fun about() {
        start(false); openShelf()
        rule.onNodeWithContentDescription("关于书声", substring = true).performClick()
        screen("a1_about")
    }

    @Test fun files() {
        seedClips(); start(false); openShelf()
        rule.onNodeWithContentDescription("打开设置").performClick()
        rule.onNodeWithText("音频文件").performClick()
        screen("f1_files")
    }

    @Test fun player() {
        val c = rule.activity
        val f = java.io.File(c.filesDir, "demo.wav").apply { writeBytes(ByteArray(64044)) }
        org.robolectric.shadows.ShadowMediaPlayer.addMediaInfo(
            org.robolectric.shadows.util.DataSource.toDataSource(f.absolutePath),
            org.robolectric.shadows.ShadowMediaPlayer.MediaInfo(205000, 0))
        start(false)
        PlayQueue.setTracks(listOf(Track(f, "山中来信 · 第 3 章", id = "demo")), "demo")
        PlayQueue.playFrom(0, id = "demo")
        shot("p1_mini")
        rule.onNodeWithText("第 3 章").performClick()
        shot("p2_player")
    }

    private fun settingsPage(name: String, entry: String, advanced: Boolean = false) {
        start(false); openShelf()
        rule.onNodeWithContentDescription("打开设置").performClick()
        if (advanced) rule.onNodeWithText("展开 ›").performClick()
        rule.onNodeWithText(entry).performClick()
        shot(name)
    }

    @Test fun runtimePage() = settingsPage("s5_runtime", "运行与通知")
    @Test fun permsPage() = settingsPage("s6_perms", "权限")
    @Test fun gatewayPage() = settingsPage("s7_gateway", "语音网关", true)
    @Test fun relayPage() = settingsPage("s8_relay", "跨网中继", true)
    @Test fun archivePage() = settingsPage("s9_archive", "收到的文字", true)

    @Test fun mixer() {
        start(false)
        rule.onNodeWithContentDescription("调音").performClick()
        screen("m2_mixer")
    }
}
