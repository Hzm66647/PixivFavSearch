# 贡献指南

## 环境

- Windows 10/11，Python 3.12（`requirements.txt` 锁了版本）
- `pip install -r requirements.txt`

## 本地跑

```bash
# 只开放 Pixiv 的内测版（默认）
python pix_search_server.py

# 全功能模式（开发用）
set PFS_EDITION=full

# 隔离测试数据目录（回归脚本会改数据，别在真实目录上跑）
set PFS_APP_DATA=C:\temp\pfs_test
set PIX_PORT=8899
```

## 回归

```bash
set PFS_BASE=http://127.0.0.1:8899
python regress_api.py
python regress_ui.py
```

`PFS_EDITION=lite` 时 `regress_api.py` 会自动 SKIP 多源断言；`full` 时全跑。

## 打包

```bash
python make_release.py            # exe + 安装包（不含便携 zip；要 zip 加 --portable）
python make_release.py --deploy   # 顺便覆盖桌面 exe
```

## 约定

- 版本号只改 `pix_search_server.py` 的 `VERSION` 一处
- 改 `web/app.js` 后跑 `node --check web/app.js`
- 隐私：不要提交个人路径/账号/群 ID；`data/` 下除 `demo_data.json` 外都被 gitignore
