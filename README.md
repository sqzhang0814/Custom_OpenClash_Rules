# Custom OpenClash Rules

这是 Aethersailor 普通重度分流版的个人远程 YAML 覆写模块。生成配置保留业务组的手动选择、地区 `url-test` 自动选择，以及订阅中的全部具体节点。

## OpenClash 远程覆写地址

原方案（上游普通重度分流版）：

```text
https://cdn.jsdelivr.net/gh/sqzhang0814/Custom_OpenClash_Rules@refs/heads/main/overwrite/yaml/Custom_Clash_Full.conf
```

个人定制方案（在原方案基础上增加 Apple 专用规则）：

```text
https://cdn.jsdelivr.net/gh/sqzhang0814/Custom_OpenClash_Rules@refs/heads/main/overwrite/yaml/Custom_Clash_Full_Personal.conf
```

在 OpenClash 的远程覆写模块中选择其中一个地址，并将模块变量 `EN_KEY1` 填为机场订阅链接。原方案下载 `Custom_Clash_Full.yaml`；个人定制方案下载 `Custom_Clash_Full_Personal.yaml`。两个方案相互独立，原方案的行为保持不变。

个人定制方案额外包含 `Apple_Update`、`Apple_PKI`、`Apple_iCloud_CN` 和 `Apple_Dev_CN` 四个 MetaCubeX 规则提供者。系统更新与 PKI 默认进入 `🍎 苹果系统服务`（默认 `🎯 全球直连`，可切换地区组或具体节点），中国区 iCloud 与开发者服务进入 `🍎 苹果服务CN`；该组与 `Ⓜ️ 微软服务CN` 同构，首项为 `🎯 全球直连`，并保留手动选择、自动选择和地区节点候选。原有通用 `GEOSITE,apple` 规则继续指向 `🍎 苹果服务`。

两套方案共同生成 `Novix` 策略组，类型为 `fallback`，从 `provider1` 中按 HY2/Hysteria2 优先、REALITY 其次的顺序筛选节点。Novix 组和 provider1 健康检查间隔为 180 秒；所有业务分流组将 `Novix` 放在第二个候选位置，便于手动切换，默认选中项不变。

两套方案共同加入 `Ⓜ️ 微软服务CN` 独立分流：使用 `Microsoft_CN` 规则提供者，默认 `🎯 全球直连`，选项同 `Ⓜ️ 微软服务`，规则位于 OneDrive/Bing 之后、通用 Microsoft 之前。Gemini 分流由上游原生提供（`GEOSITE,google-gemini` 指向 `🤖 Gemini`），生成器将其纳入业务组校验，保证可手动选择、保留 `provider1`，且规则必须位于通用国外 AI 与 Google 服务之前，避免 Gemini 域名被 `category-ai-!cn` 或 `GEOSITE,google` 先行命中。

## 自动更新

GitHub Actions 每日检查一次上游 `Aethersailor/Custom_OpenClash_Rules` 的普通重度分流 YAML 与覆写模块，并从同一份上游提交生成原方案和个人定制方案。发现变化后会：

1. 从上游重新生成两个 YAML 与两个覆写模块；
2. 在两个 YAML 的 `rules:` 最前面插入 `custom-rules.yaml` 中的个人规则；
3. 在两套方案中加入微软中国规则，校验上游提供的 Gemini 独立分流，仅在个人定制方案中加入 Apple 规则提供者、策略组和规则顺序；
4. 验证地区组仍为 `url-test`、业务组仍为手动选择；生成时为业务组补齐 `provider1`（保留已有订阅来源），再验证两套配置都能选择具体节点；
5. 验证两个 YAML 可解析后再提交；
6. 只有本次提交并成功推送到 `main` 时，才调用 jsDelivr purge 接口清理两个 YAML 和两个 `.conf` 的缓存。

上游结构不再满足这些条件时，工作流会失败并保留上一版有效配置。可在仓库 **Actions** 页面手动运行 `Sync custom OpenClash YAML` 立即更新。

### Personal 模板：错时自动更新与摘要联动

Personal 的模板下载设置为 `force=false, cron=55 5 * * *, restart=false`，外层覆写模块保持 `RESTART = true`、R2S 每日本地时间 **06:00** 更新模块。已有本地模板时启动直接使用；首次没有模板时需要联网下载。两个任务都使用 OpenClash 原生功能：

- **05:55**：下载/校验新 YAML 到 `/etc/openclash/config/Custom_Clash_Full_Personal.yaml`。成功时不重启，所以此时运行中的代理仍使用旧配置。
- **06:00**：外层下载新的 `.conf` 模块。成功（HTTP 200）后用一次 OpenClash 重启同时加载新模块和新 YAML；HTTP 304 或下载失败时不重启，保留现有服务。
- 生成器把最终 Personal YAML 的 SHA-256 写入 `.conf` 的 `# Linked-YAML-SHA256: ...`。因此 YAML 字节变化必然改变模块字节，避免“YAML 变了但模块仍返回 304”导致新 YAML 一直未加载。上游提交元数据也会改变 YAML，所以无业务变化的日子仍可能发生一次原生重启；不会发生 05:55/06:00 两次重启。

当前 R2S 的 OpenClash 启动脚本已修复模板任务被模块任务清理的问题，实际 crontab 中两条任务并存。06:00 模块下载失败后旧模块和旧运行配置仍有效；因为远端模块已比旧模块不同，下一次成功下载会返回 200 并重启。期间 05:55 已落盘的新 YAML 会在该次重启生效。若 YAML 下载失败而模块成功，则先保持完整旧配置；下一次 YAML 成功下载后的重启需要人工触发一次（`/etc/init.d/openclash restart`）。极少数发布恰好跨越 05:55–06:00，模块/YAML 可能要等到下一次成功刷新才齐平。

方案只使用 OpenClash 自带功能，不需要独立更新器、wrapper 或常驻脚本。不要直接编辑生成的 YAML 或 `.conf`；修改上游或 `custom-rules.yaml` 后运行同步工作流即可。

## 修改个人规则

只编辑 [custom-rules.yaml](custom-rules.yaml)，然后手动运行同步工作流。不要直接编辑生成的 YAML 或 `.conf`，下次同步会覆盖它们。
