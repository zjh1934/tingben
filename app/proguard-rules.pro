# 只裁剪不混淆：日志和堆栈保持可读
-dontobfuscate
# 原生层按类名和方法签名回调
-keep class com.tingben.app.diag.EventLog { *; }
-keep class com.tingben.app.engine.NativeEngine { *; }
# Shizuku 的服务进程按类名实例化
-keep class com.tingben.app.update.ShellService { *; }
