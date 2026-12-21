"""只查询 Windows 进程和当前用户的启动目录，不执行启动项。"""

import json
import ntpath
import os
import re
import subprocess
import sys

_PROBE = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$processes = @(Get-CimInstance Win32_Process -Filter "Name='python.exe' OR Name='pythonw.exe' OR Name='uv.exe'" |
    Where-Object { $_.CommandLine -match 'inbox\.py' } |
    Select-Object ProcessId,ParentProcessId,ExecutablePath,CommandLine)
$startup = [Environment]::GetFolderPath('Startup')
if (!$startup) { throw 'Startup unavailable' }
$shell = New-Object -ComObject WScript.Shell
$entries = @(foreach ($file in Get-ChildItem -LiteralPath $startup -File) {
    if ($file.Extension -eq '.lnk') {
        $link = $shell.CreateShortcut($file.FullName)
        @{target=$link.TargetPath; args=$link.Arguments; cwd=$link.WorkingDirectory}
    } elseif ($file.Extension -in '.bat','.cmd','.vbs','.ps1') {
        Get-Content -LiteralPath $file.FullName -Raw
    }
})
@{processes=$processes; entries=$entries} | ConvertTo-Json -Compress -Depth 4
"""


def _probe():
    powershell = ntpath.join(os.environ["SystemRoot"], r"System32\WindowsPowerShell\v1.0\powershell.exe")
    result = subprocess.run(
        [powershell, "-NoProfile", "-NonInteractive", "-Command", _PROBE],
        timeout=8, check=True, capture_output=True, encoding="utf-8",
    )
    return json.loads(result.stdout)


def _args(command):
    return [x.strip('"') for x in re.findall(r'"[^"]*"|\S+', command)]


def _python_script(args):
    options = iter(args)
    for arg in options:
        if arg == "--":
            return next(options, "")
        if arg == "-":
            return ""
        if not arg.startswith("-"):
            return arg
        if arg.startswith("--"):
            if arg == "--check-hash-based-pycs":
                next(options, None)
            continue
        for index, option in enumerate(arg[1:], start=1):
            if option in "cm":
                return ""
            if option in "WXQ":
                # 余下字符是选项参数，只有簇末的带参选项才占用下一项。
                if index == len(arg) - 1:
                    next(options, None)
                break
    return ""


def _startup_target(root, entry):
    base = ntpath.normcase(str(root))
    targets = {ntpath.join(base, name) for name in ("start-inbox.vbs", "start-inbox.bat", "inbox.py")}

    def matches(command, cwd=""):
        if not command:
            return False
        target, *args = command
        exe = ntpath.basename(target).lower().removesuffix(".exe")
        if exe in ("python", "pythonw", "py"):
            target = _python_script(args)
        elif exe in ("wscript", "cscript"):
            target = next((arg for arg in args if not arg.startswith("//")), "")
        elif exe in ("call", "cmd"):
            target = next((arg for arg in args if not arg.startswith("/")), "")
        return ntpath.normcase(ntpath.normpath(ntpath.join(cwd, target))) in targets

    if isinstance(entry, dict):
        return matches([entry["target"], *_args(entry.get("args") or "")], entry.get("cwd") or "")
    if ntpath.normcase(entry) in targets:
        return True
    return any(matches(_args(line.lstrip(" \t@&"))) for line in entry.splitlines())


def instances(root, processes):
    """只计能归属本仓库的 Python，合并 Windows venv 启动器和子进程。"""
    base = ntpath.normcase(str(root))
    script = ntpath.join(base, "inbox.py")
    venv = ntpath.join(base, ".venv", "scripts") + "\\"
    candidates = {}
    local = set()
    for row in processes:
        exe = ntpath.normcase(row.get("ExecutablePath") or "")
        args = _args(row["CommandLine"] or "")
        if not args or ntpath.basename(args[0]).lower() not in ("python", "python.exe", "pythonw.exe"):
            continue
        target = ntpath.normcase(_python_script(args[1:]))
        if target not in (script, "inbox.py", ".\\inbox.py"):
            continue
        pid = row["ProcessId"]
        candidates[pid] = row["ParentProcessId"]
        if target == script or exe.startswith(venv) or ntpath.normcase(args[0]).startswith(venv):
            local.add(pid)
    return sum(candidates[pid] not in local for pid in local)


def check_windows(root, report):
    if sys.platform != "win32":
        report(False, "进程与自启只在 Windows 探测，请手动确认本机运行状态。")
        return
    try:
        info = _probe()
        count = instances(root, info["processes"])
        if count == 1:
            report(True, "本仓库有一个收件箱实例在运行。")
        elif count:
            report(False, f"检测到 {count} 个独立实例，请检查是否重复启动。")
        else:
            report(False, "未识别到本仓库实例，可用 uv run inbox.py 或 start-inbox.bat 启动。")
        found = any(_startup_target(root, entry) for entry in info["entries"])
        if found:
            report(True, "Windows 启动文件夹有本仓库的 start-inbox 启动项。")
        else:
            report(False, "需要登录自启时，在 shell:startup 放入 start-inbox.vbs 的快捷方式。")
    except (OSError, subprocess.SubprocessError, ValueError, TypeError, KeyError, AttributeError):
        report(False, "无法查询 Windows 进程或启动项，请手动检查任务管理器和 shell:startup。")
