# HaloTV-MiTV · 小米电视桌面构建工具

**第三方修改版，非 HaloTV 官方发行**

维护者 [EternalSunLhx](https://github.com/EternalSunLhx) · [HaloTV 上游](https://github.com/Null9797/halo-tv) · [授权申请 #242](https://github.com/Null9797/halo-tv/issues/242) · [上游许可](https://github.com/Null9797/halo-tv/blob/main/LICENSE-HaloTV.md)

本仓库保存打包脚本、自动化测试和构建中转公钥。应用编译与签名全部在 GitHub Actions 中完成。当前仅供个人适配和试用，公开发布默认关闭。

## 安装与恢复

**已安装本仓库的 HaloTV**，直接跳到[设置默认桌面](#设置默认桌面)。如果还没装，请先看[首次安装或从 Aerial 迁移](#首次安装或从-aerial-迁移)。要换回小米桌面，请看[恢复原厂桌面](#恢复原厂桌面)。

以下示例针对小米 **MiTV-MFTP0 · Android 9 · 固件 6129**，使用电视的主用户 `0`。全程保留小米原厂桌面 `com.mitv.tvhome`，不要停用或卸载它。

### 设置默认桌面

**1. 确认电脑已连接电视。** 在电脑终端运行下面的命令。确认目标电视的状态为 `device`。如果显示 `unauthorized`，请在电视上确认调试授权。连接了多台设备时，先断开其他设备，或按 [ADB 设备选择说明](https://developer.android.com/tools/adb#directingcommands) 指定目标电视。

```sh
adb devices
```

确认电视[当前用户](https://android.googlesource.com/platform/frameworks/base/+/android-9.0.0_r1/services/core/java/com/android/server/am/ActivityManagerShellCommand.java#1558)的编号。如果结果不是 `0`，先确认该用户已安装 HaloTV，并将下文设置、查询和恢复命令中 `--user 0` 的数字换成实际编号。

```sh
adb shell am get-current-user
```

**2. 把 HaloTV 设为默认桌面。** 安装 APK 后还需要执行这一步。请复制完整组件名，保留斜杠后的 `app.orchard.tv.MainActivity`。

```sh
adb shell cmd package set-home-activity --user 0 com.ts.launcher/app.orchard.tv.MainActivity
```

[Android 9 的设置命令](https://android.googlesource.com/platform/frameworks/base/+/android-9.0.0_r1/services/core/java/com/android/server/pm/PackageManagerShellCommand.java#2114) 正常执行后会输出 `Success`。若报错，保留完整输出并查看[排查方法](#排查方法)。

**3. 查询系统当前选择的桌面。** 这条命令只查询，不会改变设置。看输出的最后一行。

```sh
adb shell cmd package resolve-activity --brief --user 0 -a android.intent.action.MAIN -c android.intent.category.HOME
```

| 最后一行 | 含义 |
| --- | --- |
| `com.ts.launcher/app.orchard.tv.MainActivity` | 系统已选中这个组件。确认安装的是本仓库的 HaloTV 后，继续用遥控器验证。 |
| `com.mitv.tvhome/.MainActivityUserMode` | 系统仍选中小米桌面。请查看第 2 步的返回结果和下方排查方法。 |
| 其他结果 | 尚未确认 HaloTV 是默认桌面。先查询可选桌面，保留现有桌面。 |

**4. 用遥控器验证。** 打开任意应用，再短按一次 Home，确认显示 HaloTV。也可以用下面的命令模拟[短按 Home](https://developer.android.com/reference/android/view/KeyEvent#KEYCODE_HOME)。

```sh
adb shell input keyevent 3
```

再分别测试长按 Home 清理进程、重启电视。每次都观察实际回到哪个桌面，是否需要等待，并重复第 3 步。若先出现小米桌面、过一会儿才回到 HaloTV，请记录等待时间，单凭最终画面无法确认默认设置已保留。

### 排查方法

**设置失败或仍返回小米桌面。** 查询系统认可的 [HOME 候选项](https://android.googlesource.com/platform/frameworks/base/+/android-9.0.0_r1/services/core/java/com/android/server/pm/PackageManagerShellCommand.java#2560)，确认列表中有 `com.ts.launcher/app.orchard.tv.MainActivity`。

```sh
adb shell cmd package query-activities --brief --user 0 -a android.intent.action.MAIN -c android.intent.category.HOME
```

如果没有该组件，请核对所装版本和应用是否启用。如果有该组件但系统仍选择小米桌面，检查电视设置中是否提供默认桌面选项。需要反馈时，请附上机型、固件、第 2 步的完整返回值、第 3 步结果和候选列表。

**查询结果是 HaloTV，按 Home 却打开其他桌面。** 若其他桌面启用了 Home 键接管或桌面守护，先在相应应用中暂时关闭，再短按 Home。等画面稳定后，查看前台应用。

```sh
adb shell "dumpsys activity activities | grep -m 1 mResumedActivity"
```

**出现 `com.mitv.tvhome.permission.HOME_STATE`。** 此固件会拒绝 ADB 直接启动小米桌面。请用遥控器短按 Home 或执行第 4 步，再核对实际画面。无需额外授权。

### 首次安装或从 Aerial 迁移

先连接 ADB，执行上方第 3 步记录原桌面组件。再检查有没有同包名的应用。

```sh
adb shell pm path com.ts.launcher
```

如果输出 APK 路径，说明已有同包名应用。Aerial-MiTV 与本版使用相同包名和 HOME 组件，不能只凭路径或组件名区分。可查看版本并在电视应用管理中核对应用名称。

```sh
adb shell "dumpsys package com.ts.launcher | grep -E 'versionName=|versionCode='"
```

本仓库 5.4 版对应 `versionName=5.4` 和 `versionCode=443`。若已经安装本仓库的长期签名版，无需卸载，直接[设置默认桌面](#设置默认桌面)。若确认是 Aerial-MiTV 或临时签名试用版，请备份设置，[恢复原厂桌面](#恢复原厂桌面)并确认能正常使用，再从电视应用管理中卸载旧版。卸载会清除旧版数据。无法确认应用身份时请先保留它。

首次安装时，先核对同一草稿中的 `SHA256SUMS.txt`，再在 APK 所在目录执行下面的命令。示例使用 5.4 自用草稿的文件名，其他版本请换成实际文件名。

```sh
adb install HaloTV-MiTV-5.4-standard.apk
```

安装成功后，回到[设置默认桌面](#设置默认桌面)完成设置。

### 恢复原厂桌面

**只在要换回小米桌面时执行。** 以下组件名仅适用于已确认原厂入口为 `com.mitv.tvhome/.MainActivityUserMode` 的电视。若第三方桌面接管了 Home 键，先在对应应用里暂时关闭按键接管和桌面守护。若当前 HOME 已经是小米桌面，跳过第一条命令。

```sh
adb shell cmd package set-home-activity --user 0 com.mitv.tvhome/.MainActivityUserMode
```

查询默认桌面，确认最后一行是 `com.mitv.tvhome/.MainActivityUserMode`。

```sh
adb shell cmd package resolve-activity --brief --user 0 -a android.intent.action.MAIN -c android.intent.category.HOME
```

短按遥控器 Home，确认小米桌面能稳定显示。若打不开，请保留现有桌面和 ADB 连接，先在电视系统设置中恢复。

## 兼容范围

目标机型为小米 MiTV-MFTP0，Android 9，固件 6129。已在这台电视上验证 Aerial-MiTV 可在保留小米原厂桌面的情况下成为默认 HOME。**本项目的构建尚未完成同机验证**，尤其需要测试重启、长按 Home 清理、回桌面和升级安装。

| 项目 | 约定 |
| --- | --- |
| 构建 | GitHub Actions，JDK 17，Android SDK 36，Standard Release |
| 应用与入口 | `com.ts.launcher/app.orchard.tv.MainActivity` |
| 版本 | 沿用上游 TV 版 versionName 和 versionCode，发布时要求两者递增 |
| 来源 | 只取正式版 `v<版本>-halo` 的源码附件和校验清单 |
| 收取更新 | 发布后，电视匿名访问 `https://github.com/EternalSunLhx/HaloTV-MiTV/releases/latest/download/update.json` |
| 自用草稿 | `HaloTV-MiTV-<版本>-standard.apk`，例如 `HaloTV-MiTV-5.4-standard.apk` |
| 对应源码包 | `HaloTV-MiTV-<版本>-source.zip`，例如 `HaloTV-MiTV-5.4-source.zip` |
| 电视在线更新 | 5.4 客户端按版本标签校验下载地址，保留 `MiTV-<版本>-standard.apk` 路径 |

只改应用包名和更新来源。守护注册、权限匹配和账号类型中的包名引用同步更新。更新器使用本仓库的地址和签名指纹，核验包名、版别、摘要、签名及版本号。保留上游名称、图标、横幅、文案、界面、功能、打赏入口、署名及许可声明。例如 5.4 的应用名为「HaloTV 5.4 元旦特别版」。

首次公开发布之前没有可供电视匿名读取的更新清单。自用草稿只在 GitHub 登录后向有写入权限的账号显示。请勿在电视端保存 GitHub 令牌。公开更新需要电视能访问 GitHub 和 Release 附件域名，安装由系统确认。

## 更新与签名

本仓库的长期签名证书 SHA-256 为 `5969067e65ba7cc41c4402b3c4575a5562c0e29ca5f821a74a2dbc6c19168d94`。自用草稿和授权后的正式发布使用同一密钥。签名作业在独立的运行器中完成，使用仅允许 main 分支访问的 `mitv-release` 环境。签名私钥和密码不写入代码、日志或构建产物。请妥善保管离线备份。

临时签名的试用版和 Aerial-MiTV 都与本版同包名、不同签名。请先备份设置并恢复原厂桌面，再卸载旧版。换用长期签名版后，同一签名且版本号递增的后续版本可以覆盖安装。

## 工作流

- 代码推送到 main 时仅运行脚本测试和版本检测。工作流不安装或启动应用，不连接任何设备。试用仅在小米电视真机上进行。
- 每小时第 17 分钟检查上游 TV 正式版。只选择同时提供源码 ZIP 和 SHA256SUMS.txt 的版本，忽略草稿、预发布和其他产品。首次取最新正式版，此后每次处理一个后续版本。
- 本仓库已配置 `MITV_PERSONAL_BUILDS=true`。新版本会自动签名并保存为 `personal-v<版本>-halo` 自用草稿，包含 APK 和 SHA256SUMS.txt。已有完整草稿的版本会跳过，附件不完整时暂停并提示维护者核对。登录后在 [Releases](https://github.com/EternalSunLhx/HaloTV-MiTV/releases) 下载。请勿手动公开自用草稿。
- 进入 **Actions → TV launcher → Run workflow**，选择 main，版本可填 `v5.4-halo`。勾选 personal 创建自用草稿。两个选项都不勾选时只用临时证书验证构建，不保留包。personal 和 publish 互斥。
- 校验官方源码附件的 SHA-256，解压进临时目录。许可条款、更新代码或预期补丁位置发生未适配的变化时停止，核对后再调整。上游没有发布所需的源码附件时不会用主分支代替。
- Gradle 所在作业没有签名密钥，未签名 APK 加密后才在作业间传递。签名作业重新生成源码并比对构建前的文件树，核对 APK 后签名并复核。
- 获准后，公开发布使用独立的 `v<版本>-halo` 标签。先检查前一版本的清单与证书，确认 APK、对应源码包、`update.json` 和 `SHA256SUMS.txt` 全部上传后才设为 Latest。公开发布和自用草稿独立去重。

## 获准后的配置

[申请 #242](https://github.com/Null9797/halo-tv/issues/242) 记录了本项目的用途和分发申请。

- **名称和图标**　公开发行保留 HaloTV 原名、原图标的兼容版，需明确确认这两项及相应分发范围。
- **GitHub 仓库名称**　个人适配仓库现名为 `HaloTV-MiTV`。仓库命名与 APK 公开分发属于两项独立申请。

核实书面回复涵盖云端构建、原始和修改后源码的再分发、独立签名 APK、更新渠道、版本和期限。若只允许部分用途，先调整工作流。在 **Settings → Secrets and variables → Actions → Variables** 中记录下表内容。程序只校验配置和截止日，授权内容由维护者审核。

| 仓库变量 | 值 |
| --- | --- |
| `MITV_AUTHORIZATION_URL` | 作者在 #242 具体授权回复的永久链接，包含 `#issuecomment-数字` |
| `MITV_APPROVED_TAGS` | 空格分隔的获准标签，例如 `v5.4-halo`。仅在所有后续正式版也获准时使用 `*` |
| `MITV_APPROVED_UNTIL` | 最后授权日，使用 UTC 日期 YYYY-MM-DD。明确长期有效时用 `unlimited` |
| `MITV_CERT_SHA256` | 其他仓库需提供自己的签名证书 SHA-256。本仓库使用工作流固定的证书指纹 |
| `MITV_NAME_APPROVED` | 仅在作者明确允许使用上游应用名称公开发行后设为 `true`，缺省时不发布 |
| `MITV_ICON_APPROVED` | 仅在获准保留上游图标公开发行后设为 `true`，缺省时不发布 |
| `MITV_PUBLISH` | 最后才设为 `true`，开启定时发布。手动发布还需勾选 publish |

验证时注入的临时证书仅在当前作业内使用。准备发布时，将正式签名密钥离线备份，限制 **Settings → Environments → mitv-release** 仅允许 main，按需设置审核人。本仓库已有长期密钥，请勿重新生成。以下创建命令只适用于尚无密钥的独立项目。

```sh
keytool -genkeypair -keystore mitv-release.p12 -storetype PKCS12 -alias mitv-release -keyalg RSA -keysize 3072 -validity 10000 -dname "CN=MiTV Release"
```

导出公钥证书。

```sh
keytool -exportcert -keystore mitv-release.p12 -alias mitv-release -file mitv-release.der
```

计算证书指纹。

```sh
python3 -c "import hashlib; print(hashlib.sha256(open('mitv-release.der','rb').read()).hexdigest())"
```

以下五项属于 **Environment secrets**。不要把它们放在仓库文件、Issue 或 Actions 日志中。

| Secret | 内容 |
| --- | --- |
| `MITV_KEYSTORE_BASE64` | PKCS12 文件的单行 Base64，例如在 macOS 上用 `base64 < mitv-release.p12 \| tr -d '\n' \| pbcopy` 复制 |
| `MITV_KEY_ALIAS` | 上例为 `mitv-release` |
| `MITV_STORE_PASSWORD` | 密钥库密码 |
| `MITV_KEY_PASSWORD` | 私钥密码，以上 PKCS12 示例与密钥库相同 |
| `MITV_TRANSFER_KEY` | 与 `transport.pem` 配对的独立中转私钥，使用单行 Base64。仅用于解密未签名包 |

固定使用同一签名，否则电视无法覆盖升级。若许可失效，清空授权变量、关闭发布并按约定处理既有发行物。

## 开发检查

Python 3.11 及以上，仅使用标准库。在本仓库根目录执行以下命令。

```sh
python3 -m unittest discover -s tests -v
```

可将 `HALOTV_SOURCE` 指向刚解压的正式版源码根目录，以增加真实源码集成测试。测试在临时副本中执行，不调用 Gradle、ADB 或发布接口。

本仓库原创内容的许可见 [LICENSE](LICENSE)。获准发行后，请使用发布页中的 `HaloTV-MiTV-<版本>-source.zip` 查阅对应应用源码、构建说明、改动和版权文件。GitHub 自动生成的源码包只含本工具。
