# NIO Mate

![License: MIT](https://img.shields.io/badge/License-MIT-gray.svg)

NIO Mate 是一个面向**蔚来汽车**的本地车联网数据记录与分析平台，用于保存和查看车况、行程、充电及换电数据。

项目采用 FastAPI、SQLite（WAL）和 React，使用单容器部署，可运行在飞牛、群晖、威联通或其他 Docker 主机上。

本项目基于 [FireFly-Mate](https://github.com/vvlang/Firefly) 改写，采集协议、适配器、充电订单解析、电池配置和前端界面均已按蔚来体系调整。

> **当前兼容性**：项目仅在蔚来汽车部分车型上进行了验证。乐道和萤火虫车型不在本项目支持范围内。

## 使用前请注意

- 项目当前只实现数据读取，不包含锁车、解锁、空调、唤醒或车辆配置修改等控车功能。
- 项目内置代码级只读白名单和控车路径黑名单，仅允许向官方服务端发起只读 `GET` 车况及行程查询请求。
- 访问令牌、`Authorization: Bearer ...` 和抓包文件都属于敏感凭据，请勿提交到公开仓库或发送给他人。
- 数据默认保存在本地 SQLite 数据库中，不经过第三方服务器。
- 只读限制不能替代对代码、部署环境和访问令牌的安全审查。因令牌泄露等原因造成的问题，需要由使用者自行承担相应风险。

## 主要功能

- 车况总览：CDN车模、SOC、电池续航、四轮胎压与胎温、车内外温度、空调、门窗闭锁、守卫模式、固件版本和 MapLibre 地图定位。
- 行程记录：**使用仿AppleMap地图设计**，按月拉取提车至今的历史行程，包括官方逐秒轨迹、原生车速曲线、起止 SOC、百公里电耗、驱动/动能回收/空调能耗拆解和官方驾驶评价。
- 充换电账本：识别直流快充、交流家充和蔚来换电，并统计费用。
- 能耗分析：查看近 30 日行驶里程、不同温度和车速区间的电耗，以及停放期间的掉电情况。
- 数据导入：支持一次粘贴多段抓包内容，识别订单详情、订单列表和车况 `status` 数据，并逐笔幂等入账，同时拆分电费和服务费。
- 消息推送：支持 Bark、企业微信机器人等渠道，可推送充电完成、换电完成、低电量、异常掉电和 Token 过期提醒。

## 蔚来相关适配

### 官方接口

项目适配蔚来 App 的只读接口：

- `icar.nio.com`：车况状态，例如 `/api/2/rvs/vehicle/.../status`
- `app.nio.com`：充电订单、车辆资料和行程网关

请求经过代码级只读白名单处理，控车和写入路径会在发送前被拦截。

### 电池容量估算

项目内置以下电池规格：

- 75 kWh，CLTC 465 km
- 100 kWh，CLTC 635 km

项目会根据官方行程中的 `dump_energy ÷ SOC` 估算电池可用容量。当前实测结果约为标称容量的 94%，因此能耗、功率和百公里电耗会按估算的实际可用容量换算。

其中 100 kWh 版本已经使用 ES8 实测数据验证，75 kWh 版本沿用同一系数估算。

### 充换电数据

项目支持识别蔚来换电、直流快充和交流家充，并可将相关数据纳入充电账本和费用统计。目前支持蔚来官方订单、蔚莱电和浩瀚能源订单，后续计划适配国家电网等第三方充电桩。

### Stash 抓取

蔚来 App 会对完整 URL（path 和 query）进行 sha256 签名。由于签名包含服务端 secret，本地无法重新计算，因此项目提供 iOS Stash 覆写方式，在手机端捕获已经签名的请求和响应体，服务端负责重放和解析。

### 数据库保护

项目内置生产库写入护栏，并拦截不带 `WHERE` 条件的 SQL 操作，以降低误操作损坏真实数据的风险。

## 实机运行截图

| 车况总览 | 行程轨迹与能耗拆解 |
| :---: | :---: |
| ![车况总览](Screenshot/Dashboard.png) | ![行程轨迹](Screenshot/Trips.png) |

| 电池健康 | 系统设置 |
| :---: | :---: |
| ![能耗分析](Screenshot/Battery.png) | ![系统设置](Screenshot/Settings.png) |

## 部署

### Docker Compose

```yaml
services:
  niomate:
    image: ghcr.io/d-w2005/niomate:latest
    container_name: niomate
    restart: unless-stopped
    ports:
      - "8090:8090"
    environment:
      - TZ=Asia/Shanghai
      - NIOMATE_DATA_DIR=/app/data
      - NIOMATE_ADAPTER=nio_app
      - NIOMATE_VEHICLE_NAME=My_NIO
      - NIOMATE_BATTERY_PACK=100
      - NIOMATE_BATTERY_KWH=100
      - NIOMATE_CLTC_RANGE_KM=635
      - NIOMATE_ACCESS_TOKEN=${NIOMATE_ACCESS_TOKEN:-}
    volumes:
      - ./data:/app/data
    logging:
      driver: "json-file"
      options:
        max-size: "10m"
        max-file: "3"
```

启动后访问 `http://<IP>:8090`。首次访问时，打开 NAS 上的 `./data/access_token.txt`，或通过 `docker logs niomate` 获取访问令牌并粘贴到浏览器中。

令牌首次启动时自动生成，并写入 `./data/access_token.txt`（权限 600）。也可以在 `docker-compose.yml` 中通过 `NIOMATE_ACCESS_TOKEN` 自行指定，长度至少为 16 位。

浏览器端使用 `X-Access-Token`，Stash 推送使用 `X-Sync-Token`。令牌可以在「系统设置 → 访问安全」中查看和轮换。轮换后旧令牌立即失效，需要同步更新 Stash 覆写链接和手机端配置。

### 飞牛 NAS（fnOS）

1. 打开飞牛网页端 **Docker → Compose → 新增项目**。
2. 项目名称填写 `niomate`，路径选择本仓库所在目录，例如 `/vol1/1000/docker/niomate`。
3. 选择创建 `docker-compose.yml`，粘贴上面的配置并启动。
4. 浏览器访问 `http://<你的飞牛IP>:8090`。

## 连接蔚来 App

### 方式一：iPhone Stream 抓包

该方式获取的凭据仅保证在 12 小时内有效，过期后部分功能可能失效。

1. 在 App Store 安装 Stream，打开「HTTPS 抓包」并安装 CA 证书。然后在 iPhone 的「设置 → 通用 → VPN 与设备管理」中安装描述文件，再到「设置 → 通用 → 关于本机 → 证书信任设置」中开启对 Stream 证书的完全信任。
2. 在 Stream 中开始抓包，打开蔚来 App 的「爱车」首页并下拉刷新一次，然后停止抓包。
3. 在 Stream 的「抓包历史」中筛选域名 `icar.nio.com`，找到路径包含 `/api/2/rvs/vehicle/.../status` 且状态码为 `200` 的请求，导出整段抓包 HAR 文件。
4. 打开 NIO Mate「系统设置」，将整段文本粘贴到「方式一：一键粘贴抓包文本」，点击「一键识别并连接」。系统会提取 `status_url` 和 `Authorization`，并推导历史行程接口。
5. 进入「行程轨迹」页面，双击「一键同步全部历史行程」。

抓包文本中的 `Authorization: Bearer ...` 是个人登录凭证，请只粘贴到自己的私有实例。抓包完成后请关闭 Stream。

### 方式二：iOS Stash 自动续期

1. 在 NIO Mate「系统设置」中复制「Stash 覆写链接」。链接格式类似 `http://<IP>:8090/api/v1/settings/stash.stoverride?token=...`，并包含访问令牌。
2. 在 Stash 中开启 MITM 证书，进入「覆写 → 从 URL 下载」，粘贴链接并启用。
3. 打开蔚来 App。Stash 会针对 `icar.nio.com` 车况请求和 `app.nio.com` 充电订单捕获数据，并将凭据同步到 NAS。请求默认 10 分钟去重，原始请求继续放行。

## 导入充电订单

### 为什么需要 Stash

当前测试结果如下：

| 尝试 | 结果 |
| :--- | :--- |
| 原样重放已签名的地址 | 200 成功，签名长期有效，不按时间过期 |
| 追加 `page=2`、修改 `timestamp` 或更换 `order_id` | `sign_failed` |
| 更换路径（`/list`、`/history` 等，共 11 个候选） | `sign_failed` |
| 不带 `sign` 访问 | `invalid_param` |
| 网关免签接口 `gateway-front-external.nio.com` | `api_not_accessible` |

因此，NAS 无法自行翻页或拼出其他订单的详情地址。需要让手机 App 自己翻页，再通过 Stash 捕获每一页的请求或响应。

### 路线 A：Stash 自动捕获

1. 在 NIO Mate「系统设置」中复制 Stash 覆写链接。
2. 在 Stash 中开启 MITM 证书，进入「覆写 → 从 URL 下载」，粘贴链接并启用。
3. 打开蔚来 App 的充电记录列表并向下翻页。翻过的页面会被捕获并推送到 NAS，系统逐笔幂等入账。

导入进度可以在「充电换电 → 导入充电信息 → Stash 自动捕获」中查看，包括已捕获订单数、批次和最近捕获时间。

覆写包含三条脚本：

- 响应体脚本：将订单数据推送到 NAS 入账，一次可以处理整页订单。
- 请求脚本：登记已签名地址，用于后续重放核对，不重复入账。
- status 同步脚本：更新车况 Token。

### 路线 B：批量粘贴

在「充电换电 → 导入充电信息」中，将 Stream 抓到的订单详情、订单列表响应和车况 `status` 请求多段拼接后粘贴，点击「一键导入全部」。系统会递归识别其中的订单并逐笔幂等入账，拆分电费和服务费，并返回新增、更新、融合、跳过、失败和待补详情等结果。

粘贴 `icar.nio.com` 车况抓包后，还可以还原车端最近一次充电时段。识别到官方订单后，系统会将其与该时段对账，并补充度数和费用。

## 已知限制

1. 项目已在 ES8 上验证，其他蔚来车型尚未验证。未验证车型运行出错时，请提交 Issue 或发送邮件至Johnjialing@indwjohn.uk并提供相关日志和车型信息。
2. 项目仅针对蔚来汽车进行适配，乐道和萤火虫车型无法使用。萤火虫车主可以使用原项目：[FireFly](https://github.com/vvlang/Firefly)。
3. 项目当前的只读限制和 Token 保护措施不能保证在 Token 泄露或部署环境不安全时避免所有网络安全问题。
4. 不建议在中国范围（含港澳台）外使用该程序，部分功能暂未适配。若有出海需求，请提交 Issue 或发送邮件（地址见上）。

## 版权与许可

本项目基于 [MIT License](LICENSE) 开源发布。

原项目由社区贡献者维护，特此致谢。
