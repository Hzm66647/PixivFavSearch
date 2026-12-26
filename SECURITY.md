# 安全说明

PixivFavSearch 在本机跑（127.0.0.1:8897），数据只写在 `%LOCALAPPDATA%\PixivFavSearch`。

## 数据与隐私

- 登录态：`data\cookies.json`，只存在本机；「设置 → 高级 → 清除并重新登录」可删。
- 对外请求：检查更新（GitHub Releases API）、导入收藏（pixiv.net API）、下载缩略图。
- 不收集、不上传任何使用数据；没有账号系统。
- 局域网访问：默认要带每台机器自己生成的访问密钥（`secret.json`），并只放行私有网段；不要暴露到公网。

## 报告问题

发现安全问题请走 GitHub 仓库的 Security / Issue（不要公开贴出你自己的 cookie、uid 或数据文件）。
