# 第三方组件与许可证（PixivFavSearch 1.22.17）

本文件随安装包与单文件 exe 一起分发（安装到 `{app}` 目录）。本项目自身是 MIT（见 `LICENSE`），下面列出被打包进 exe 的主要第三方组件及其许可证。

| 组件 | 版本 | 许可证 | 用途 | 源码 / 获取方式 |
|---|---|---|---|---|
| pykakasi | 2.3.0 | GPL-3.0-or-later | 日文假名→罗马音（搜索用） | https://github.com/hiroyuki-komatsu/pykakasi |
| jieba | 0.42.1 | MIT | 中文分词（无空格组合词 AND 匹配） | https://github.com/fxsjy/jieba |
| pywebview | 6.2.1 | BSD-3-Clause | 桌面窗口（WebView2 后端） | https://github.com/r0x0r/pywebview |
| pythonnet | 3.1.0 | MIT | pywebview 的 WinForms 后端 | https://github.com/pythonnet/pythonnet |
| pystray | 0.19.5 | LGPL-3.0 | 系统托盘图标 / 菜单 | https://github.com/moses-palmer/pystray |
| Pillow | 12.3.0 | HPND (MIT-CMU 风格) | 图片缩放 / 缩略图重采样 | https://github.com/python-pillow/Pillow |
| opencc-python-reimplemented | 0.1.7 | Apache-2.0 | 简繁 / 异体字归一 | https://github.com/yichen0831/opencc-python |
| pypinyin | 0.55.0 | MIT | 拼音索引 | https://github.com/mozillazg/python-pinyin |
| PySocks | 1.7.1 | BSD | SOCKS 代理支持 | https://github.com/Anorov/PySocks |
| websocket-client | 1.9.0 | Apache-2.0 | CDP（读 cookie / 驱动浏览器） | https://github.com/websocket-client/websocket-client |
| segno | 1.6.6 | BSD | 手机连接二维码 | https://github.com/heuer/segno |
| PyInstaller | 6.22.2（打包期） | GPL-2.0-with-exception | 打包成 exe | https://pyinstaller.org |

## 关于 GPL 组件（pykakasi）

- pykakasi 以 GPL-3.0-or-later 发布，被打包进 exe 以**未修改的库**形式随程序分发。
- 按 GPL 的要求，本文件给出 pykakasi 的源码地址；如需对应版本源码（2.3.0），可从上面的 GitHub 仓库取得，或向本项目维护者索取一份副本。
- GPL 并不要求本项目的其余代码也改成 GPL（仅作为库使用并不传染；若对 pykakasi 做了修改再分发，才需按 GPL 提供修改后的源码——本项目未修改它）。
- 本说明不构成法律意见；分发者与使用者如有疑问请咨询专业人士。

## 签名说明

- `PixivFavSearch.exe` 与 `PixivFavSearch-Setup-*.exe` **未做代码签名**。Windows SmartScreen 可能会显示「已保护你的电脑」→ 点「更多信息」→「仍要运行」。
- 本程序不联网上传任何数据；仅访问 Pixiv 官方接口和（在你开启时）你配置的代理。
