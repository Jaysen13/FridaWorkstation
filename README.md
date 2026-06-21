# FridaWorkstation

Frida 动态插桩图形化工作站，集成设备管理、进程注入、脚本库与 ADB Shell 交互终端。

![Downloads](https://img.shields.io/github/downloads/jaysen13/FridaWorkstation/total.svg)


## 核心功能

- **设备与进程管理** — 自动枚举 USB/TCP 设备，进程搜索过滤，支持 Attach / Spawn 两种注入模式
- **脚本库树形目录** — 多级文件夹展开/回收，双击 `.js` 注入，路径持久化记忆
- **Frida CLI 注入** — 调用本地 `frida` 命令，实时输出着色（Info/Warn/Error），`send()` 消息自动解析
- **自动端口转发** — 注入前检测并执行 `adb forward tcp:27042` / `tcp:27043`
- **ADB Shell 终端** — 持久化会话，真实提示符 + Tab 补全 + 历史只读保护
- **日志自动保存** — 每 60 秒 + 关闭时写入 `logs/` 目录，文件名按启动时间命名


## 界面

![主界面](./README.assets/main.png)


## 快速开始

**环境要求**

| 组件 | 说明 |
|------|------|
| Python >= 3.8 | 运行环境 |
| frida + frida-tools | `pip install -r requirements.txt` |
| adb | Android Platform-Tools，需在 PATH 中 |

**运行**

```shell
python frida_workstation.py
```

**操作流程**

1. 刷新设备 → 选择设备 → 刷新进程
2. 搜索/双击选中目标进程
3. 选择脚本文件夹 → 脚本树中双击 `.js` → 点击 **开始注入**
4. 右侧 **连接 Shell** 可同时操作 ADB 终端

> TCP 设备需先 `adb connect 127.0.0.1:62001`，注入前自动完成端口转发。


## ADB Shell

- 回车发送命令，输出实时追加
- Tab 补全支持绝对/相对路径
- `cd` 切换目录，提示符自动更新

```
d2q:/data $ cd f<Tab>        → cd frida/
d2q:/ $ cd ./data/f<Tab>     → cd ./data/frida/
```


## 常见问题

**Q：提示 "frida-python 未安装"？**
A：`pip install -r requirements.txt`

**Q：ADB Shell 连不上？**
A：确认已选 Android 设备，`adb devices` 能列出设备。

**Q：Tab 补全不生效？**
A：确保 Shell 处于就绪状态（提示符后无正在执行的命令）。

**Q：日志保存在哪？**
A：默认 `./logs/` 目录，文件名 `YYYYMMDD_HHMMSS.log`，可在界面顶部修改。


## 作者

- 作者：JaySen
- 邮箱：3147330392@qq.com
- 微信公众号：**凌霜雁安全志**

> 公众号二维码占位

Bug 或建议欢迎提 [GitHub Issue](https://github.com/Jaysen13/FridaWorkstation/issues)。

### 许可证

CC BY-NC-SA 4.0：允许非商业使用、修改、分发，**禁止商业售卖**。

### Star History

<a href="https://www.star-history.com/?repos=Jaysen13%2FFridaWorkstation&type=date&legend=top-left">
 <picture>
   <source media="(prefers-color-scheme: dark)" srcset="https://api.star-history.com/chart?repos=Jaysen13/FridaWorkstation&type=date&theme=dark&legend=top-left" />
   <source media="(prefers-color-scheme: light)" srcset="https://api.star-history.com/chart?repos=Jaysen13/FridaWorkstation&type=date&legend=top-left" />
   <img alt="Star History Chart" src="https://api.star-history.com/chart?repos=Jaysen13/FridaWorkstation&type=date&legend=top-left" />
 </picture>
</a>
