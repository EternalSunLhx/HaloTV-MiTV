# 小米电视桌面构建工具

**第三方修改版，非 HaloTV 官方发行**

维护者 [EternalSunLhx](https://github.com/EternalSunLhx) · [HaloTV 上游](https://github.com/Null9797/halo-tv) · [授权申请 #242](https://github.com/Null9797/halo-tv/issues/242) · [上游许可](https://github.com/Null9797/halo-tv/blob/main/LICENSE-HaloTV.md)

本仓库只保存独立构建脚本、资源生成器和测试。开发验证在一次性 GitHub Actions 运行器里完成，使用临时测试签名。验证任务不会上传 APK、应用源码、密钥或创建 Release。提交申请不代表已经获准，正式签名和发布默认关闭。

## 兼容范围

目标机型为小米 MiTV-MFTP0，Android 9，固件 6129。已在这台电视上验证 Aerial-MiTV 可在保留小米原厂桌面的情况下成为默认 HOME。**本项目的构建尚未完成同机验证**，尤其需要测试重启、长按 Home 清理、回桌面和升级安装。

| 项目 | 约定 |
| --- | --- |
| 构建 | GitHub Actions，JDK 17，Android SDK 36，Standard Release |
| 应用与入口 | `com.ts.launcher/app.orchard.tv.MainActivity` |
| 版本 | 沿用上游 TV 版 versionName 和 versionCode，发布时要求两者递增 |
| 来源 | 只取正式版 `v<版本>-halo` 的源码附件和校验清单 |
| 收取更新 | 电视匿名访问 `https://github.com/<owner>/<repo>/releases/latest/download/update.json` |
| 下载 | 固定到同仓库的版本标签和 `MiTV-<版本>-standard.apk` |

应用和桌面守护名称沿用上游每版各语言的原始资源。例如 5.4 的应用名为「HaloTV 5.4 元旦特别版」。使用独立图标、签名和更新地址，同步调整守护注册、权限匹配和账号类型。保留功能、打赏、署名及许可声明。电视需能访问 GitHub 及其 Release 附件域名。保留校验包名、版别、摘要、签名和版本号的逻辑，安装由系统确认。请在首次发布前确定最终仓库名称，已安装客户端会保留构建时的更新地址。

## 工作流

- 代码推送到 main 时，使用一次性证书验证标准版编译、HOME 入口、签名、对应源码压缩包和更新清单。仅文档改动跳过构建。
- 在 Android TV 9 模拟器中安装后，同时检查实际 HOME 解析和按键行为。若系统仍选原桌面，报告警告并单测指定包的 HOME 启动和重启，随后在标准 Android 9 模拟器上验证同一个 APK 能成为默认桌面、强制停止后按 Home 重启并恢复原桌面。各镜像结果单独列在 Actions 摘要中，不能替代小米固件长按 Home 清理的实机验证。
- 模拟器使用 Google 的 Android TV 9 x86 镜像。本项目仅为当前仓库的 main 分支确认了该镜像对应的 2014 年 6 月版 Android SDK Preview 协议。其他仓库和新协议不会自动接受。
- 手动进入 **Actions → TV launcher → Run workflow**，可填 `v5.4-halo`。默认仅验证，不勾选 publish 即可。验证可重复执行，不会读取正式签名密钥。
- 每小时第 17 分钟检测上游正式版。未经配置时只检测版本和运行离线测试。获准并启用分发后，首次取最新正式版，此后每次处理一个尚未发布的后续版本，忽略草稿和预发布。
- 校验官方源码附件的 SHA-256，解压进临时目录。许可条款、更新代码或预期补丁位置发生未适配的变化时停止，核对后再调整。上游没有发布所需的源码附件时不会用主分支代替。
- 获准发布时，Gradle 仅在无签名密钥的作业中运行。新的 runner 重新生成源码并比对构建前的文件树，核对未签名 APK，签名并复核。发布前检查前一版本的清单与证书。
- 先创建草稿，确认 APK、对应源码包、`update.json` 和 `SHA256SUMS.txt` 全部上传后才设为 Latest。若中途留下草稿，先核实并处理草稿。不要重用已发布的版本或覆盖旧附件。

## 获准后的配置

[申请 #242](https://github.com/Null9797/halo-tv/issues/242) 分别征求两项名称许可。

- **应用显示名称**　公开发行保留 HaloTV 原名的兼容版，需获得作者对应用原名及相应分发范围的明确许可。
- **GitHub 仓库名称**　只有作者明确同意后，才将 `mitv-launcher-build` 改名为 `HaloTV-MiTV`。在首次发布前确定最终名称，并核对电视更新地址。仓库命名许可不代表可以发布 APK。

核实书面回复涵盖云端构建、原始和修改后源码的再分发、独立签名 APK、更新渠道、版本和期限。若只允许部分用途，先调整工作流。在 **Settings → Secrets and variables → Actions → Variables** 中记录下表内容。程序只校验配置和截止日，授权内容由维护者审核。

| 仓库变量 | 值 |
| --- | --- |
| `MITV_AUTHORIZATION_URL` | 作者在 #242 具体授权回复的永久链接，包含 `#issuecomment-数字` |
| `MITV_APPROVED_TAGS` | 空格分隔的获准标签，例如 `v5.4-halo`。仅在所有后续正式版也获准时使用 `*` |
| `MITV_APPROVED_UNTIL` | 最后授权日，使用 UTC 日期 YYYY-MM-DD。明确长期有效时用 `unlimited` |
| `MITV_CERT_SHA256` | 独立签名证书 SHA-256，64 位十六进制，无冒号 |
| `MITV_NAME_APPROVED` | 仅在作者明确允许使用上游应用名称公开发行后设为 `true`，缺省时不发布 |
| `MITV_PUBLISH` | 最后才设为 `true`，开启定时发布。手动发布还需勾选 publish |

验证时注入的临时证书仅在当前作业内使用。准备发布时，将正式签名密钥离线备份，限制 **Settings → Environments → mitv-release** 仅允许 main，按需设置审核人。下面的命令只用于在可信设备上首次创建密钥和导出公钥指纹，应用编译全部在云端完成。

```sh
keytool -genkeypair -keystore mitv-release.p12 -storetype PKCS12 -alias mitv-release \
  -keyalg RSA -keysize 3072 -validity 10000 -dname "CN=MiTV Release"
keytool -exportcert -keystore mitv-release.p12 -alias mitv-release -file mitv-release.der
python3 -c "import hashlib; print(hashlib.sha256(open('mitv-release.der','rb').read()).hexdigest())"
```

把下列四项添加到该环境的 **Environment secrets**，不要放在仓库文件、Issue 或 Actions 日志中。

| Secret | 内容 |
| --- | --- |
| `MITV_KEYSTORE_BASE64` | PKCS12 文件的单行 Base64，例如在 macOS 上用 `base64 < mitv-release.p12 \| tr -d '\n' \| pbcopy` 复制 |
| `MITV_KEY_ALIAS` | 上例为 `mitv-release` |
| `MITV_STORE_PASSWORD` | 密钥库密码 |
| `MITV_KEY_PASSWORD` | 私钥密码，以上 PKCS12 示例与密钥库相同 |

固定使用同一签名，否则电视无法覆盖升级。若许可失效，清空授权变量、关闭发布并按约定处理既有发行物。

## 安装与恢复

1. 首次安装前先备份第三方桌面设置，保留小米原厂桌面、遥控器和 ADB 恢复通道。用下方命令记录 HOME 和同包应用。遇到陌生的系统包请停止操作。
2. Aerial-MiTV 也使用 `com.ts.launcher`。不同签名无法覆盖安装。若它是当前 HOME，先恢复原厂桌面并验证能打开，再通过电视应用管理卸载已确认的旧第三方桌面。卸载会清除该应用的数据。
3. 获准发布后从同一 Release 获取标准版 APK 与校验清单，核对后安装。通过系统设置选择新桌面，复查 HOME，测试短按、长按清理及重启。切勿停用或卸载原厂桌面。

```sh
adb shell cmd package resolve-activity --brief -a android.intent.action.MAIN -c android.intent.category.HOME
adb shell pm path com.ts.launcher
```

以下恢复命令仅适用于已核实原厂组件为该名称的 MiTV-MFTP0 固件 6129。执行后再次查询 HOME。若固件拒绝更改，请保留现有桌面并在系统设置恢复。

```sh
adb shell cmd package set-home-activity --user 0 com.mitv.tvhome/.MainActivityUserMode
adb shell am start -a android.intent.action.MAIN -c android.intent.category.HOME
```

## 开发检查

Python 3.11 及以上，仅使用标准库。在本仓库根目录执行 `python3 -m unittest discover -s tests -v`。可将 `HALOTV_SOURCE` 指向刚解压的正式版源码根目录，以增加真实源码集成测试。测试在临时副本中执行，不调用 Gradle、ADB 或发布接口。

本仓库原创内容的许可见 [LICENSE](LICENSE)。获准发行后，请使用发布页中的 `MiTV-<版本>-source.zip` 查阅对应应用源码、构建说明、改动和版权文件。GitHub 自动生成的源码包只含本工具。
