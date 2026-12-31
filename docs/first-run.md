# 首次使用 Agent Health

按[安装与快速验证](../README.md)在临时目录创建两个角色。`ah skills list --workspace "$root"` 显示技能分配表。再运行 `ah skills restore --workspace "$root" --check`，确认链接对应有效的 SKILL.md。两项都通过也不代表客户端已经加载或调用了技能。

需要换机恢复时，按[双私仓指南](team-setup.md)提交技能来源、固定版本、保存配置，最后在新的目录复验。无需连接作者的私有环境。

只想检查已有客户端时，先看[健康检查范围](cli-install.md)。`ah skills`、`ah status` 等检查可能读取本机配置并查询已有 AO。数据源缺失时保留未知状态。首次使用无需启动后台服务或提交报告。
