# 新机器 CodeBuddy 迁移执行指令（整套迁移，含 MySQL 数据库）

> 本文件是给**新机器上的 CodeBuddy** 直接照着执行的任务说明，可随代码提交到 Git。
> 目标：把「网络部账号管理后台」的代码、MySQL 全库数据、凭证图片完整迁到本机并跑起来。
> **新机 MySQL 数据库账号 `account_admin` 的密码统一固定为 `123456`**，不要向用户询问、不要沿用旧机密码；`data/mysql.json` 里也直接填 `123456`。这个密码只是后台服务连接 MySQL 用的，与后台登录账号 `admin` 的密码无关。

## 开始前：向用户索取以下输入

执行前先确认用户已把下面 2 项拷到新机器：

1. `account_admin.sql` —— MySQL 全库导出文件（旧机已备好当前快照 `data/account_admin.sql`，约 720KB，含 12 月 378 条客资共 2903 条；正式切机前请旧机停服务后重新导出一次）
2. `data/uploads/` —— 客资上报的凭证图片目录（**不在 MySQL 里，必须单独拷**）

`data/mysql.json` **不要拷旧机的**，新机按第 4 步直接手写，密码填 `123456`。
MySQL root 密码也统一用 `123456`（仅新机自建容器时），CodeBuddy 无需再向用户询问任何密码。

## 执行步骤

### 1. 检查环境

```bash
python3 --version    # 需 3.10+；Windows 用 py -3 --version
git --version
docker --version     # macOS 用 OrbStack 提供 docker 命令
```

缺什么装什么：

- Python：macOS `brew install python`；Windows 官网安装包勾选 Add Python to PATH；Linux `sudo apt install python3`
- Git：https://git-scm.com/downloads ；Linux `sudo apt install git`
- 首次使用 Git 配置：`git config --global user.name "名字"`、`git config --global user.email "邮箱"`
- 若 GitHub 报 HTTP2 错误：`git config --global http.version HTTP/1.1`
- MySQL 8.0（macOS 推荐 OrbStack，https://orbstack.dev/ ）：

```bash
docker run -d --name mysql-docker -p 3306:3306 \
  -e MYSQL_ROOT_PASSWORD='123456' \
  -e MYSQL_DATABASE=test_db \
  -v mysql-data:/var/lib/mysql \
  mysql:8.0
```

Windows / Linux 可安装 MySQL 8.0 服务端或 Docker，确保 3306 可访问。`test_db` 是容器自带空库，**不要用它**。

### 2. 安装 Python 依赖

```bash
python3 -m pip install pymysql openpyxl
# Windows: py -3 -m pip install pymysql openpyxl
```

`pymysql` 必装；`openpyxl` 仅后端导出接口按需使用。

### 3. 拉取代码

```bash
git clone https://github.com/KkyGit/-.git 账号管理后台
cd 账号管理后台
```

确认拉到的是最新版（应包含 `notifications` 表相关代码、`static/app.js` 里有 `renderTrash`、`REPORT_FIELDS`、`renderScreenManage`，HEAD 至少为 `e54a416`）。

### 4. 放置 data 目录

把用户拷来的 `data/` 放到项目根目录（与 `server.py` 同级），确保有：

```text
data/
├── account_admin.sql   # 全库备份
├── uploads/            # 凭证图片，必须存在
├── seed.json           # 可选，空库首次初始化用
└── mysql.json          # 连接配置
```

`data/mysql.json` 格式（`password` 固定填 `123456`，与第 5 步建库密码一致）：

```json
{
  "host": "127.0.0.1",
  "port": 3306,
  "user": "account_admin",
  "password": "123456",
  "database": "account_admin"
}
```

### 5. 建库和账号

用 MySQL root 执行（新机自建容器时 root 密码统一为 `123456`）：

```sql
CREATE DATABASE IF NOT EXISTS account_admin DEFAULT CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE USER IF NOT EXISTS 'account_admin'@'%' IDENTIFIED BY '123456';
GRANT ALL PRIVILEGES ON account_admin.* TO 'account_admin'@'%';
FLUSH PRIVILEGES;
```

容器方式：

```bash
docker exec -it mysql-docker mysql -uroot -p'123456' -e "
CREATE DATABASE IF NOT EXISTS account_admin DEFAULT CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE USER IF NOT EXISTS 'account_admin'@'%' IDENTIFIED BY '123456';
GRANT ALL PRIVILEGES ON account_admin.* TO 'account_admin'@'%';
FLUSH PRIVILEGES;
"
```

### 6. 导入旧库数据

```bash
# macOS / Linux / Git Bash
mysql -h127.0.0.1 -P3306 -uaccount_admin -p'123456' \
  --default-character-set=utf8mb4 account_admin < data/account_admin.sql
```

Windows PowerShell 不支持 `<` 重定向，改用：

```powershell
Get-Content -Encoding UTF8 data/account_admin.sql | mysql -h127.0.0.1 -P3306 -uaccount_admin -p'123456' --default-character-set=utf8mb4 account_admin
```

### 7. 核对导入结果

必须看到 **22 张表**，且行数与旧机一致：

```bash
mysql -h127.0.0.1 -P3306 -uaccount_admin -p'123456' account_admin -e "
SHOW TABLES;
SELECT (SELECT COUNT(*) FROM devices) AS devices,
       (SELECT COUNT(*) FROM sims) AS sims,
       (SELECT COUNT(*) FROM wechats) AS wechats,
       (SELECT COUNT(*) FROM leads) AS leads,
       (SELECT COUNT(*) FROM admins) AS admins,
       (SELECT COUNT(*) FROM employees) AS employees,
       (SELECT COUNT(*) FROM departments) AS departments,
       (SELECT COUNT(*) FROM screen_sign_orders) AS screen_sign_orders,
       (SELECT COUNT(*) FROM screen_visits) AS screen_visits;
"
```

参考基线：devices 155、sims 272、wechats 24、leads 2903、admins 13、employees 12、departments 6、screen_sign_orders 13、screen_visits 10。若表数不对或为空，检查是否导错成 `test_db` 或导入失败。

### 8. 启动后台服务

```bash
python3 server.py --host 0.0.0.0 --port 8000
# Windows: py -3 server.py --host 0.0.0.0 --port 8000
```

默认监听 `0.0.0.0`，局域网可访问；端口被占用可改 `--port 8080`。需要常驻可用 `nohup`（macOS/Linux）或 `start.bat` 放启动目录（Windows）；OrbStack 建议在设置里开启开机自启，或手动 `orb start && docker start mysql-docker`。

### 9. 放行访问

本机访问 `http://127.0.0.1:8000/`；局域网其他电脑/手机访问 `http://<新机IP>:8000/`（macOS `ipconfig getifaddr en0`，Windows `ipconfig`，Linux `hostname -I`）。

防火墙放行 Python 的 8000 端口；如需其他机器直连 MySQL 再放行 3306。Windows 首次启动弹窗勾选「专用网络」。确保同一局域网且未开 AP 隔离。

### 10. 功能验收（必须逐项确认）

1. 打开登录页，用超管 `admin` 登录（密码沿用旧库，不会因换机器改变）
2. 登录后侧栏数量角标（设备账号、手机卡、微信号）与「客资信息」数量与第 7 步一致
3. 「人员管理」左侧部门树（公司 / 网络部 / A组 / B组 / C组）与 12 名人员正常显示
4. 「账号管理」有 4 个组织节点、13 个账号；12 个运营账号权限为「客资上报 + 客资查询」
5. 「回收站」可打开，右上角铃铛显示消息面板
6. 用运营账号上传一张凭证图片 → 超管铃铛出现红标，点击查看详情；超管审核 → 运营铃铛出现红标
7. 旧上报记录的凭证图片缩略图能正常显示（验证 `data/uploads/` 已拷对）
8. 手机浏览器访问 `http://<新机IP>:8000/` 能用运营账号正常上报与查询
9. 打开 `http://<新机IP>:8000/screen`（或后台「大屏 → 目标大屏」）能看到 A/B/C 三组组长与 12 名组员；组长账号可设置本组今日目标，审核通过一条客资后对应组员完成数 +1
10. 「客资上报」为 6 个独立手填字段（联系方式 / UID / 来源 / 性别 / 地区 / 情况），「情况」为独占一行文本域，上报按钮与表单有间距；刷新页面先显示「加载中…」，不闪登录框
11. 上报后超管在「客资列表」点「通过」：弹窗自动提取字段并预填，客资日期自动取上报时间、截流人自动取上传人姓名，确认后「客资信息」新增一条；点「分派」填写对接人后，已同步客资的「对接人」字段同步更新
12. 「大屏 → 网络签单 / 到访记录」可编辑标题、增删改与批量覆盖，保存后 `/screen` 底部两块滚动表同步更新（当前 13 条签单、10 批到访）

## 禁止事项

- **不要** `git add data/`，`data/mysql.json`、`account_admin.sql`、`data/uploads/`、`data-init.zip` 均不得进入 Git
- **不要**修改 `server.py` 里的 `_VAULT_KEY`，否则旧库 `plain_password` 解密失败，超管看到的明文密码为空
- 除本文档约定的 MySQL 连接密码 `123456` 外，不要把其他明文密码写进会被 Git 跟踪的文件
- **不要**重新初始化空库覆盖导入数据；程序启动时会自动做兼容迁移（新增列/索引）
- 多台机器各自跑后台连同一个 MySQL 时，注意 `data/uploads/` 是各机本地目录：A 机上传的图片 B 机看不到，需集中上传或挂共享目录
- 如需每日 22:00 自动把大屏截图发到指定邮箱，在后台「系统 → 大屏邮件」添加发件邮箱、QQ 邮箱 SMTP 授权码、收件人和发送时间，并常驻运行 `python3 daily_screen_mail.py`；配置保存在 `data/mail.json`（不进 Git）

## 常见问题速查

| 现象 | 处理 |
| --- | --- |
| 登录页打不开 / 服务器内部错误 | 检查 `pymysql` 是否安装、`data/mysql.json` 地址密码是否正确、MySQL 容器是否启动（`orb start && docker start mysql-docker`） |
| MySQL 客户端看不到表 | 选中 `account_admin` 库，不要看 `test_db` |
| 新机数据为空 | 导库时误用 `test_db` 或导入失败，重新按第 6 步导入 |
| 凭证图片裂图 | `data/uploads/` 没拷到新机同路径 |
| 明文密码显示为空 | `server.py` 的 `_VAULT_KEY` 被改动，恢复原值 |
| 局域网打不开 | 检查新机 IP、防火墙 8000 端口、同一 Wi-Fi、AP 隔离、`--host 0.0.0.0` |
| `git clone` HTTP2 报错 | `git config --global http.version HTTP/1.1` 后重试 |
