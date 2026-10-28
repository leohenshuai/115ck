# 115CK iOS(嵌入 Python)

## 架构
- ObjC 壳(Sources/main.m):启动时把 backend/ 覆盖复制到 Documents/115ck/(数据文件不动),在 16MB 栈的后台线程里用嵌入的 CPython 3.13(BeeWare Python-Apple-support b18)运行 proxy115.py(端口 8090),WKWebView 打开 http://127.0.0.1:8090/。
- 后端唯一改动:IS_PYTO_RUNTIME 在环境变量 CK115_EMBEDDED 存在时为 False(原生 CPython 线程正常,不走 Pyto 串行分支)。
- 后台保活:UIBackgroundModes=audio + 循环播放静音 PCM,进后台时 beginBackgroundTask。
- HTTPS 证书:backend/cacert.pem + 环境变量 SSL_CERT_FILE(iOS 上的 CPython 没有系统证书库)。

## 数据位置
Documents/115ck/(已开启文件共享,可在「文件」App 里看到):auto_job_config.json、*.db、undo_log.json、embedded_boot.log 等。

## 出包
GitHub Actions → build → Run workflow(只手动触发,不发 Release)。产物 115CK-ipa 里的 115CK.ipa 是未签名包,需自行签名/安装。

## 待真机验证
1. 嵌入 Python 能否启动(看 embedded_boot.log:Python: running proxy115.py)。
2. lib-dynload 的 .so→framework 转换后,_ssl/_sqlite3/_socket 能否被导入。
3. 带 SSL_CERT_FILE 后访问 115 的 HTTPS 是否通过证书校验。
4. 静音音频保活在锁屏/后台能撑多久;被系统回收后定时任务会停。
5. 后端端口被占用时会自动换端口(PORT_FALLBACK_RANGE),此时壳仍探测 8090,会提示启动失败;重启 App 即可。
6. 嵌入式 Python 只能启动一次,「重试」只重新探测端口,不会重启解释器。
