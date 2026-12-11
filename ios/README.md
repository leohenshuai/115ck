# 115CK iOS(嵌入 Python)

## 架构
- ObjC 壳(Sources/main.m):启动时把 backend/ 覆盖复制到 原生 App 的数据库、撤销记录和日志位于应用私有的 `Library/Application Support/115ck`。首次打开会迁移旧 `Documents/115ck` 中已知的运行文件，并将含凭据的配置迁入本机 Keychain；只有回读一致才移除对应旧配置。遇到两边都有数据或 Keychain 失败时保留数据并停止启动。需要分享时使用 App 内导出。

独立 Python 后端默认在内存中保存含凭据的配置。重启后需要重新设置，旧配置文件仍保留。明确接受本机明文存储时，可通过环境变量 `CK115_ALLOW_PLAINTEXT_CONFIG=1` 恢复原文件读写模式。

AI 接口和媒体库刷新地址须使用 HTTPS。第三方推送默认只发状态，发送文件名与目录需要从通知设置中明确启用。普通故障包只含统计，详细包导出前会显示包含的数据种类。
- 后台保活:UIBackgroundModes=audio + 循环播放静音 PCM,进后台时 beginBackgroundTask。
- HTTPS 证书:backend/cacert.pem + 环境变量 SSL_CERT_FILE(iOS 上的 CPython 没有系统证书库)。

## 数据位置
Documents/115ck/(已开启文件共享,可在「文件」App 里看到):auto_job_config.json、*.db、undo_log.json、embedded_boot.log 等。

## 出包
GitHub Actions → build-ios → Run workflow(只手动触发,不发 Release)。产物 115CK-ipa 里的 115CK.ipa 是未签名包,需自行签名/安装。

## 待真机验证
1. 嵌入 Python 能否启动(看 embedded_boot.log:Python: running proxy115.py)。
2. lib-dynload 的 .so→framework 转换后,_ssl/_sqlite3/_socket 能否被导入。
3. 带 SSL_CERT_FILE 后访问 115 的 HTTPS 是否通过证书校验。
4. 静音音频保活在锁屏/后台能撑多久;被系统回收后定时任务会停。
5. 后端端口被占用时会自动换端口(PORT_FALLBACK_RANGE),此时壳仍探测 8090,会提示启动失败;重启 App 即可。
6. 嵌入式 Python 只能启动一次,「重试」只重新探测端口,不会重启解释器。

## 隐私改动验收

使用旧版本的合成 CK 和测试目录覆盖安装。确认旧数据和自动任务能恢复、Keychain 暂不可用时保留旧文件、普通故障包没有文件名或设备信息、详细导出显示提示、HTTPS 设置生效，以及原生页面重载后会话仍可建立。
