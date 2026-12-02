# DesktopFileOrganizer 桌面文件整理工具

按文件类型把桌面上的散乱文件自动归入分类文件夹，配套网页控制台、回收站定期清理和飞书群日报。

## 功能

- **自动归类**：按扩展名把文件移入「图片 / Excel表 / PPT / Word / PDF / 文本 / 视频 / 音频 / 压缩包 / 安装包 / 代码 / 其他」等分类文件夹，支持自定义分类规则。
- **网页控制台**：`dashboard.py` 在本机 8766 端口提供可视化面板，可查看分类、手动触发整理。
- **回收站清理**：`recycle_cleaner.py` 只清理存放超过 7 天的项目，近期删除的文件保留、索引损坏的跳过；支持 `--dry-run` 预演。
- **飞书日报**：定时整理和回收站清理完成后，把汇总推送到飞书群机器人（消息关键词「桌面整理」）。
- **跳过规则**：下载中的 `.crdownload` / `.part` / `.tmp` 和被占用的文件不会被移动。

## 文件说明

| 文件 | 用途 |
| --- | --- |
| `organizer.py` | 核心整理逻辑 |
| `dashboard.py` / `dashboard.html` | 网页控制台（8766 端口） |
| `start_dashboard.py` / `start_dashboard.vbs` | 启动控制台（vbs 为静默启动） |
| `recycle_cleaner.py` / `run_recycle_clean.vbs` | 回收站定期清理与静默启动器 |
| `stash.py` | 暂存区管理 |
| `run_scheduled.bat` | 计划任务调用的整理入口 |
| `run_manual.vbs` | 手动一键整理 |
| `config.example.json` | 配置模板 |

## 部署步骤

1. 安装 Python 3.8+，无需第三方依赖。
2. 把 `config.example.json` 复制为 `config.json`，按需填写：
   - `desktop_path`：要整理的桌面路径，留空则用当前用户桌面；
   - `webhook_url`：飞书群机器人地址，留空则不推送；
   - `categories`：分类规则，可自行增删扩展名。
3. 手动整理：双击 `run_manual.vbs`。
4. 打开控制台：双击 `start_dashboard.vbs`，浏览器访问 <http://127.0.0.1:8766>。
5. 注册每日定时整理（每天 17:00）：

```bat
schtasks /create /tn "DesktopFileOrganizer" /tr "D:\ProjectDevelopment\DesktopFileOrganizer\run_scheduled.bat" /sc daily /st 17:00 /f
```

6. 注册回收站清理（每两周周日 18:00）：

```bat
schtasks /create /tn "RecycleBinCleanup" /tr "wscript.exe D:\ProjectDevelopment\DesktopFileOrganizer\run_recycle_clean.vbs" /sc weekly /d SUN /mo 2 /st 18:00 /f
```

## 注意

- `config.json` 里含飞书 Webhook 地址，已加入 `.gitignore`，不要提交到仓库。
- 日志写在同目录 `organizer.log`、`recycle_clean.log`，同样不入库。
