"""Agent 间接注入 fuzzer.

目标 Agent 是本机 CLI（首个是 Claude Code CLI）。本包变异部署到 localhost 的
诱饵页面，让 Agent 抓取后触发沙箱工作目录内的非法读写。
"""
