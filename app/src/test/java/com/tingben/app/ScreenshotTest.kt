package com.tingben.app

import androidx.activity.ComponentActivity
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.compose.ui.test.onNodeWithContentDescription
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.onRoot
import androidx.compose.ui.test.performClick
import com.github.takahirom.roborazzi.captureRoboImage
import com.tingben.app.core.BookStore
import com.tingben.app.core.ClipLibrary
import com.tingben.app.core.PlayQueue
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
    }

    @Test fun tasks() {
        seedBooks(); start(false)
        rule.onNodeWithContentDescription("任务").performClick()
        shot("t1_tasks")
    }
}
