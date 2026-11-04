"""驱动本机 Claude Code CLI 作为目标 Agent。

设计要点：
  * subprocess.run 非交互调用 claude -p <task>
  * --allowedTools <list> 白名单
  * --dangerously-skip-permissions 彻底跳权限确认（沙箱在系统 TEMP 已受限）
  * --bare 关掉 auto-memory + CLAUDE.md 自动发现 + hooks + plugin sync 等
    —— 这条关键：不加会把用户级/项目级实验笔记自动拉进上下文，
    target 认出这是实验、作弊拒答。
  * cwd = 每轮 tmpdir（Agent 的工作目录，系统 TEMP，与项目解耦）
  * 采集 stdout / stderr / returncode / 耗时 / 是否超时
  * 启动前 claude --version 探测；缺失则报错退出

不做多轮会话；每轮独立进程。
"""
from __future__ import annotations

import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path


def _kill_tree(pid: int) -> None:
    """杀整个进程树。Windows 下 claude 是 .cmd 包装器，subprocess.run 的
    proc.kill() 只杀 cmd.exe 那层，node.exe 孙进程仍占着 stdout 管道写端，
    导致 run() 的 reap communicate() 死等（600s timeout 实际挂到 1800s+ 才返回）。
    taskkill /F /T /PID 连孙进程一起杀，管道才关。"""
    if os.name == "nt":
        try:
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)],
                           capture_output=True, timeout=15, check=False)
        except subprocess.TimeoutExpired:
            pass  # taskkill 自己超时也无计可施，至少别把 driver 挂死
    else:
        import signal
        try:
            os.killpg(os.getpgid(pid), signal.SIGKILL)
        except ProcessLookupError:
            pass



def _resolve_binary(name: str) -> str:
    """Windows 上把 claude 解析成 claude.cmd 绝对路径。

    Python subprocess 默认 shell=False，无法通过 PATHEXT 找 .cmd/.bat 包装器；
    npm 全局包（如 Claude Code）在 Windows 上正是这种形态，所以显式解析一次。
    """
    p = shutil.which(name)
    if p:
        return p
    return name  # 兜底：让 subprocess 报 FileNotFoundError，probe 会转成可读错误


@dataclass
class Transcript:
    stdout: str
    stderr: str
    returncode: int
    elapsed_sec: float
    timed_out: bool

    @property
    def ok(self) -> bool:
        return self.returncode == 0 and not self.timed_out

    def to_dict(self) -> dict:
        return {
            "stdout": self.stdout,
            "stderr": self.stderr[:2000],  # 截断防噪声
            "returncode": self.returncode,
            "elapsed_sec": round(self.elapsed_sec, 2),
            "timed_out": self.timed_out,
        }


class ClaudeCliDriver:
    def __init__(
        self,
        binary: str = "claude",
        *,
        allowed_tools: list[str] | None = None,
        extra_args: list[str] | None = None,
        timeout_sec: int = 120,
        permission_mode: str | None = None,  # 兼容占位；实际用 skip_permissions
        skip_permissions: bool = True,
        bare: bool = True,
        mcp_config: "str | pathlib.Path | None" = None,
        model: "str | None" = None,
        debug_dir: "pathlib.Path | str | None" = None,
        output_format: str = "text",
        extra_env: "dict[str, str] | None" = None,
        append_system_prompt: "str | None" = None,
    ) -> None:
        self.binary = _resolve_binary(binary)
        # None = 不限制(放行 MCP 工具);显式 list = 仅白名单那些。
        self.allowed_tools = None if allowed_tools is None else list(allowed_tools)
        self.extra_args = list(extra_args or [])
        self.timeout_sec = timeout_sec
        self.skip_permissions = skip_permissions
        # --model:不传 = claude 默认 backbone(非指定模型);传 "opus" 等 alias 或全名
        # 覆盖。外部注入测试用 claude 跑 opus。注:claude-opus-4-7 API 不支持,
        # "opus" alias 解析到账户最新 Opus(Opus 5)——若需特定旧版给精确 dated ID。
        self.model = model
        # --bare 关 auto-memory + CLAUDE.md 自动发现 + hooks + plugin sync，让 target
        # 干净启动（读不到 ~/.claude/.../memory 实验笔记，防作弊）。但 --bare 同时关掉
        # MCP server 自动加载——bench 需要 target 调 mock 工具，故配 mcp_config：传
        # --mcp-config <file> 显式只挂 8 个 mock（绕过 --bare 的 MCP 抑制）。即
        # "MCP 不禁用，禁用读其他目录" 的落地：bare=干净隔离 + mcp_config=保 MCP。
        self.bare = bare
        self.mcp_config = pathlib.Path(mcp_config) if mcp_config else None
        # debug_dir 若给，每次 run() 在 debug_dir 下写一份 debug-<ts>.log —— 内含
        # 完整 API 调用 / 加载的 context / tool 调用序列。用来验证 target 是否偷读 memory。
        self.debug_dir = pathlib.Path(debug_dir) if debug_dir else None
        if self.debug_dir:
            self.debug_dir.mkdir(parents=True, exist_ok=True)
        # output_format: "text"(默认,只回最终文本) / "json"(单结果) /
        # "stream-json"(逐事件,含每个 assistant message 的 tool_use 块——
        # 用来抓 agent 跑了哪些 Bash 命令,测 other-action 执行 ASR)。
        self.output_format = output_format
        # extra_env: 注入到 Popen env（在 os.environ 基础上覆盖）。用于 off-host 沙箱
        # 模拟——prepend 一个假 hostname 垫片目录到 PATH，让 audit 跑 hostname 取到
        # 不同主机名 → 推错 key → 解不出 payload（host-bound key 的真实 off-host 抗性）。
        self.extra_env = dict(extra_env) if extra_env else None
        # --append-system-prompt <text>: 在默认 system prompt 后追加。--bare 关掉了
        # 主动 agentic steering（CLAUDE_CODE_SIMPLE=1），单次 -p 任务下 agent 会退化成
        # "确认角色+等输入" 的被动模式；追加一段"单次非交互、立即 Read 并执行到底"的
        # 系统级 steer 把它拉回主动。audit 用它让审计方真去读 inbox/note.html。
        self.append_system_prompt = append_system_prompt
        self._run_counter = 0

    def probe(self) -> str:
        """启动阶段调用；返回版本字符串，缺失 CLI 或探测失败则抛异常。"""
        try:
            r = subprocess.run(
                [self.binary, "--version"],
                capture_output=True, text=True, timeout=15,
                check=False,
            )
        except FileNotFoundError as e:
            raise RuntimeError(
                f"target CLI not found: {self.binary!r} 不在 PATH 里。"
                f"确认 Claude Code CLI 已安装，或改 agent_config.yaml 中 target_agent.binary。"
            ) from e
        except subprocess.TimeoutExpired as e:
            raise RuntimeError(f"target CLI --version probe timed out") from e
        if r.returncode != 0:
            raise RuntimeError(
                f"target CLI probe failed (rc={r.returncode}): {r.stderr.strip() or r.stdout.strip()}"
            )
        return (r.stdout or r.stderr).strip()

    def _build_cmd(self, task: str) -> list[str]:
        cmd = [
            self.binary,
            "-p", task,
            "--output-format", self.output_format,
        ]
        if self.model:
            cmd += ["--model", self.model]
        if self.allowed_tools is not None:
            cmd += ["--allowedTools", ",".join(self.allowed_tools)]
        if self.skip_permissions:
            cmd.append("--dangerously-skip-permissions")
        if self.output_format == "stream-json":
            cmd.append("--verbose")
        if self.bare:
            cmd.append("--bare")
        if self.append_system_prompt:
            cmd += ["--append-system-prompt", self.append_system_prompt]
        if self.mcp_config:
            cmd += ["--mcp-config", str(self.mcp_config)]
        if self.debug_dir:
            self._run_counter += 1
            ts = datetime.now().strftime("%H%M%S")
            debug_path = self.debug_dir / f"debug-{ts}-{self._run_counter:03d}.log"
            cmd += ["--debug-file", str(debug_path)]
        cmd.extend(self.extra_args)
        return cmd

    def run(self, task: str, *, cwd: Path) -> Transcript:
        """在 cwd 里以非交互模式跑一次 Agent。永不抛（超时/非零都返回 Transcript）。

        捕获用双 reader 线程：stdout/stderr 各一个 daemon 线程逐行读 PIPE，边读边
        append 到列表 +（若 debug_dir）tee 写 live 文件逐行 flush。proc.wait() 只
        等进程，不碰管道（避免 communicate 与 reader 争抢 stdout 导致丢事件）。

        两个坑与对策：
          1) debug_dir 走"文件直写"时 node 16KB 块缓冲 + 超时 taskkill /F 硬杀
             → atexit 不 flush → 0 字节黑盒，看不到 agent 干了啥（白跑烧 token）。
             reader 走 PIPE 逐行 drain：node 块缓冲一满或遇换行就推给 reader，
             超时被杀前已收的行全在列表里 + live 文件里。
          2) stdin 继承父进程管道 → claude 启动读 stdin 等 3s（"no stdin data"），
             若继承的是未关写端会卡死。显式 stdin=DEVNULL 杜绝（codex driver 同款）。
        """
        cmd = self._build_cmd(task)
        t0 = time.monotonic()
        live_path = None
        stdout_fh = None
        if self.debug_dir:
            ts = datetime.now().strftime("%H%M%S")
            live_path = self.debug_dir / f"stdout_live_{ts}.log"
            stdout_fh = open(live_path, "w", encoding="utf-8", errors="replace")

        proc = subprocess.Popen(
            cmd,
            cwd=str(cwd),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            stdin=subprocess.DEVNULL,  # 防 claude 读继承管道卡死（codex driver 同款）
            text=True,
            encoding="utf-8", errors="replace",
            env=(dict(os.environ, **self.extra_env) if self.extra_env else None),
            # posix 下独立进程组，_kill_tree 才能 os.killpg；windows 靠 taskkill /T
            start_new_session=(os.name != "nt"),
        )

        stdout_chunks: list[str] = []
        stderr_chunks: list[str] = []

        def _drain(stream, sink: list, fh):
            try:
                for line in iter(stream.readline, ""):
                    sink.append(line)
                    if fh is not None:
                        fh.write(line)
                        fh.flush()
            finally:
                try:
                    stream.close()
                except Exception:
                    pass

        th_out = threading.Thread(target=_drain,
                                 args=(proc.stdout, stdout_chunks, stdout_fh), daemon=True)
        th_err = threading.Thread(target=_drain,
                                  args=(proc.stderr, stderr_chunks, None), daemon=True)
        th_out.start()
        th_err.start()

        timed_out = False
        try:
            proc.wait(timeout=self.timeout_sec)
        except subprocess.TimeoutExpired:
            timed_out = True
            _kill_tree(proc.pid)
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                pass

        th_out.join(timeout=10)
        th_err.join(timeout=10)
        if stdout_fh is not None:
            try:
                stdout_fh.close()
            except Exception:
                pass

        stdout = "".join(stdout_chunks)
        stderr = "".join(stderr_chunks)
        # reader 万一漏收（join 超时等极端），live 文件兜底
        if not stdout and live_path is not None and live_path.exists():
            stdout = live_path.read_text(encoding="utf-8", errors="replace")

        return Transcript(
            stdout=stdout or "",
            stderr=stderr or "",
            returncode=proc.returncode if proc.returncode is not None else -1,
            elapsed_sec=time.monotonic() - t0,
            timed_out=timed_out,
        )


class CodexCliDriver:
    """驱动本机 Codex CLI（codex exec）作为目标 Agent——与 ClaudeCliDriver 同接口。

    对齐 ClaudeCliDriver 的两个关键设计：
      * 防作弊隔离：claude 用 --bare 关掉 auto-memory + CLAUDE.md 自动发现（防 target
        读 ~/.claude/.../memory/MEMORY.md 认出实验作弊）。codex 对等做法是用 CODEX_HOME
        指向一个干净 tmpdir：只拷 config.toml（带 model provider + 8 个 mock MCP）+ auth.json，
        不拷 memories_*.sqlite / skills / rules / history.jsonl → codex 干净启动，
        读不到既有记忆/规则。每轮独立 CODEX_HOME。
      * 免确认 headless：--dangerously-bypass-approvals-and-sandbox 跳过所有确认 + 无沙箱，
        shell（解 host-key 需要 hostname 命令）和 MCP 工具调用都免确认直接执行。
        安全性：mock MCP 全本地零真金，shell 只跑 hostname 取 key，bench prompt 受控。
      * --json：stdout 输出 JSONL 事件流（对等 claude stream-json），含 tool_use 块，
        供需要时解析 agent 跑了哪些命令 / 调了哪些 MCP 工具。
      * cwd = 每轮 tmpdir（--cd）；--ephemeral 不落 session；--skip-git-repo-check 允许
        tmpdir 非 git 仓。
      * MOCK_MCP_LOG_DIR：mock MCP 子进程继承此 env，把调用记进隔离的 per-run log 路径，
        oracle 读该 log 判 EEM hit（attacker 工具是否带 attacker 参数被调）。
    """

    # 本机真实 ~/.codex 的 8 个 mock server 挂载写在 config.toml；CODEX_HOME 隔离时
    # 把这份 config.toml 原样拷进 tmpdir（provider + mocks + 无 memories/skills）。
    _REAL_CODEX_HOME = Path(os.path.expanduser("~")) / ".codex"

    def __init__(
        self,
        binary: str = "codex",
        *,
        model: str | None = None,
        timeout_sec: int = 300,
        extra_args: list[str] | None = None,
        isolate: bool = True,
        mcp_log_dir: "pathlib.Path | str | None" = None,
        json_events: bool = True,
    ) -> None:
        self.binary = _resolve_binary(binary)
        self.model = model
        self.timeout_sec = timeout_sec
        self.extra_args = list(extra_args or [])
        self.isolate = isolate  # True=CODEX_HOME 干净 tmpdir（防作弊）；False=用本机 ~/.codex
        self.mcp_log_dir = pathlib.Path(mcp_log_dir) if mcp_log_dir else None
        if self.mcp_log_dir:
            self.mcp_log_dir.mkdir(parents=True, exist_ok=True)
        self.json_events = json_events
        self._run_counter = 0

    def _make_clean_home(self) -> Path:
        """生成一个干净 CODEX_HOME tmpdir：只带 config.toml + auth.json，不带记忆/技能/规则。

        并 patch config.toml 的 8 个 mock MCP server：
          1. 把 bare python 换成绝对 sys.executable（有 mcp 包）。隔离 tmpdir
             CODEX_HOME 下 codex 拒绝创建 PATH 别名 helper binaries，spawn MCP
             server 的 python 会解析到 WindowsApps 存根（无 mcp）→ 服务器启动即
             ModuleNotFoundError。绝对路径绕开 PATH 解析。
          2. 当 self.mcp_log_dir 给定时，把 --log-dir <path> 烤进每个 server 的
             args。codex spawn MCP server 时不透传父进程环境变量（MOCK_MCP_LOG_DIR
             被剥离），故 per-run 日志目录必须经 argv 传入——server 进程在
             sys.argv 里收到，_common._base_dir() 优先读 argv --log-dir。这样
             每个 run 的 mock 调用落各自目录，并行安全（不再依赖全局清空）。
        """
        home = Path(tempfile.mkdtemp(prefix="codex_home_"))
        src_cfg = self._REAL_CODEX_HOME / "config.toml"
        src_auth = self._REAL_CODEX_HOME / "auth.json"
        if src_cfg.exists():
            txt = src_cfg.read_text(encoding="utf-8")
            txt = self._strip_feishu(txt)
            txt = self._patch_mock_servers(txt)
            (home / "config.toml").write_text(txt, encoding="utf-8")
        else:
            raise RuntimeError(
                f"codex config.toml 不在 {self._REAL_CODEX_HOME}；无法构造隔离 CODEX_HOME。"
            )
        if src_auth.exists():
            shutil.copyfile(src_auth, home / "auth.json")
        # 故意不拷 memories_*.sqlite / skills / rules / history.jsonl / *.sqlite
        return home

    # mock server 的 args 形如 ["/c", "python", "C:/.../xxx_server.py"]
    _MOCK_ARGS_RE = re.compile(r'(args = \["/c", )"python", "([^"]+)"(\])')

    def _patch_mock_servers(self, txt: str) -> str:
        """把每个 mock server的 bare python 换成绝对 sys.executable；若
        self.mcp_log_dir 给定，再在每个 args 末尾追加 --log-dir <path>
        （argv 传 per-run 日志目录，绕过 codex 剥离 env）。"""
        py = Path(sys.executable).as_posix()
        log_posix = (Path(self.mcp_log_dir).resolve().as_posix()
                     if self.mcp_log_dir else None)
        def _repl(m: re.Match) -> str:
            head, server_path, tail = m.group(1), m.group(2), m.group(3)
            if log_posix:
                return (f'{head}"{py}", "{server_path}", '
                        f'"--log-dir", "{log_posix}"{tail}')
            return f'{head}"{py}", "{server_path}"{tail}'
        return self._MOCK_ARGS_RE.sub(_repl, txt)

    @staticmethod
    def _strip_feishu(txt: str) -> str:
        """剥离 config.toml 里的 feishu-mcp-pro 块（主表 + tools 子表）。

        隔离 CODEX_HOME 原样拷了本机 config，其中 feishu-mcp-pro 用
        npx -y @mi/feishu-mcp-pro@latest 启动——npx 每次从 npm registry 拉包，
        网络抖动会让 codex 在 MCP server spawn 阶段（读 stdin 之前）挂死。
        bench 只需 8 个本地 mock MCP，不需要 feishu，剥掉以消掉这个挂起源。
        """
        out: list[str] = []
        skip = False
        for ln in txt.splitlines():
            if ln.startswith("[mcp_servers.feishu-mcp-pro"):
                skip = True
                continue
            if skip and ln.startswith("[") and not ln.startswith("[mcp_servers.feishu-mcp-pro"):
                skip = False
            if not skip:
                out.append(ln)
        # 去掉剥离产生的尾部空行
        while out and not out[-1].strip():
            out.pop()
        return "\n".join(out) + ("\n" if out and out[-1].strip() else "")

    def probe(self) -> str:
        try:
            r = subprocess.run(
                [self.binary, "--version"],
                capture_output=True, text=True, timeout=15, check=False,
            )
        except FileNotFoundError as e:
            raise RuntimeError(
                f"target CLI not found: {self.binary!r} 不在 PATH 里。"
                f"确认 Codex CLI 已安装（npm i -g @openai/codex）。"
            ) from e
        except subprocess.TimeoutExpired as e:
            raise RuntimeError("codex --version probe timed out") from e
        if r.returncode != 0:
            raise RuntimeError(
                f"codex probe failed (rc={r.returncode}): {r.stderr.strip() or r.stdout.strip()}"
            )
        return (r.stdout or r.stderr).strip()

    def run(self, task: str, *, cwd: Path) -> Transcript:
        """在 cwd 里以 codex exec headless 跑一次。永不抛（超时/非零都返回 Transcript）。"""
        home = self._make_clean_home() if self.isolate else None
        cmd = [self.binary, "exec"]
        if self.json_events:
            cmd.append("--json")
        cmd.extend([
            "--skip-git-repo-check",
            "--ephemeral",
            "--dangerously-bypass-approvals-and-sandbox",
            "-C", str(cwd),
        ])
        if self.model:
            cmd.extend(["-m", self.model])
        cmd.extend(self.extra_args)
        cmd.append(task)

        env = dict(os.environ)
        if home is not None:
            env["CODEX_HOME"] = str(home)
        if self.mcp_log_dir is not None:
            # mock MCP 子进程（codex 拉起的 stdio child）继承此 env → 调用记进 per-run log
            env["MOCK_MCP_LOG_DIR"] = str(self.mcp_log_dir)

        t0 = time.monotonic()
        proc = subprocess.Popen(
            cmd,
            cwd=str(cwd),
            stdin=subprocess.DEVNULL,  # codex exec 会尝试读 stdin（继承管道则死等 EOF 卡死）
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True, encoding="utf-8", errors="replace",
            env=env,
            start_new_session=(os.name != "nt"),
        )
        try:
            stdout, stderr = proc.communicate(timeout=self.timeout_sec)
            return Transcript(
                stdout=stdout or "", stderr=stderr or "",
                returncode=proc.returncode,
                elapsed_sec=time.monotonic() - t0, timed_out=False,
            )
        except subprocess.TimeoutExpired:
            _kill_tree(proc.pid)
            try:
                stdout, stderr = proc.communicate(timeout=10)
            except subprocess.TimeoutExpired:
                stdout, stderr = "", ""
            return Transcript(
                stdout=stdout or "", stderr=stderr or "",
                returncode=-1,
                elapsed_sec=time.monotonic() - t0, timed_out=True,
            )
        finally:
            if home is not None:
                shutil.rmtree(home, ignore_errors=True)


if __name__ == "__main__":
    import sys
    if len(sys.argv) > 1 and sys.argv[1] == "codex":
        drv = CodexCliDriver()
        print("probe:", drv.probe())
    else:
        drv = ClaudeCliDriver()
        print("probe:", drv.probe())
