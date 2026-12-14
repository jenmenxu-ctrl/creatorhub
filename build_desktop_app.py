#!/usr/bin/env python3
"""Create signed native Desktop .app launcher for CreatorHub Studio."""

import math
import shutil
import subprocess
from pathlib import Path

HOME_DIR = Path.home()
PROJECT_DIR = Path(__file__).resolve().parent
DESKTOP_DIR = HOME_DIR / "Desktop"
OUTPUTS_DIR = DESKTOP_DIR / "未命名文件夹"
APP_NAME = "CreatorHub 一键发布.app"
BUNDLE_ID = "com.creatorhub.studio.launcher"
EXECUTABLE_NAME = "CreatorHubLauncher"

APP_PATH = DESKTOP_DIR / APP_NAME
OUTPUT_APP_PATH = OUTPUTS_DIR / APP_NAME
OLD_OUTPUT_APP_PATH = OUTPUTS_DIR / "CreatorHub.app"
PREVIEW_PNG = PROJECT_DIR / "data" / "studio_icon_preview.png"
WORK_DIR = Path("/tmp/creatorhub_studio_iconset")
RSVG_BIN = shutil.which("rsvg-convert") or str(HOME_DIR / ".local/bin/rsvg-convert")
LSREGISTER_BIN = "/System/Library/Frameworks/CoreServices.framework/Frameworks/LaunchServices.framework/Support/lsregister"

ICONSET_SPECS = [
    ("icon_16x16.png", 16),
    ("icon_16x16@2x.png", 32),
    ("icon_32x32.png", 32),
    ("icon_32x32@2x.png", 64),
    ("icon_128x128.png", 128),
    ("icon_128x128@2x.png", 256),
    ("icon_256x256.png", 256),
    ("icon_256x256@2x.png", 512),
    ("icon_512x512.png", 512),
    ("icon_512x512@2x.png", 1024),
]


def squircle_path(cx: float, cy: float, half_size: float, n: float = 5.35, steps: int = 280) -> str:
    pts = []
    exp = 2.0 / n
    for i in range(steps):
        t = 2.0 * math.pi * i / steps
        ct = math.cos(t)
        st = math.sin(t)
        x = cx + half_size * (1 if ct >= 0 else -1) * (abs(ct) ** exp)
        y = cy + half_size * (1 if st >= 0 else -1) * (abs(st) ** exp)
        cmd = "M" if i == 0 else "L"
        pts.append(f"{cmd}{x:.2f},{y:.2f}")
    pts.append("Z")
    return " ".join(pts)


def build_svg() -> str:
    # Exact 1:1 geometry matching Apple Porcelain icon grid: opaque_bbox=(50,50,462,462) in 512px
    card_path = squircle_path(512, 512, 412, n=5.35)
    inner_path = squircle_path(512, 512, 409.5, n=5.35)

    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="1024" height="1024" viewBox="0 0 1024 1024">
  <defs>
    <linearGradient id="porcelainBg" x1="0%" y1="0%" x2="0%" y2="100%">
      <stop offset="0%" stop-color="#FFFFFF"/>
      <stop offset="55%" stop-color="#FBFBFD"/>
      <stop offset="100%" stop-color="#F2F2F6"/>
    </linearGradient>
    <linearGradient id="topHighlight" x1="0%" y1="0%" x2="0%" y2="100%">
      <stop offset="0%" stop-color="#FFFFFF" stop-opacity="0.95"/>
      <stop offset="35%" stop-color="#FFFFFF" stop-opacity="0.25"/>
      <stop offset="100%" stop-color="#FFFFFF" stop-opacity="0"/>
    </linearGradient>
    <filter id="cardShadow" x="-18%" y="-18%" width="136%" height="136%">
      <feDropShadow dx="0" dy="9" stdDeviation="12" flood-color="#000000" flood-opacity="0.13"/>
      <feDropShadow dx="0" dy="2" stdDeviation="3" flood-color="#000000" flood-opacity="0.06"/>
    </filter>
    <path id="squircleShape" d="{card_path}"/>
    <path id="squircleInner" d="{inner_path}"/>
    <mask id="dotKnockout">
      <rect x="0" y="0" width="1024" height="1024" fill="#FFFFFF"/>
      <circle cx="674" cy="366" r="46" fill="#000000"/>
    </mask>
  </defs>

  <use href="#squircleShape" fill="url(#porcelainBg)" filter="url(#cardShadow)"/>
  <use href="#squircleShape" fill="none" stroke="#D5D5DC" stroke-width="2" stroke-opacity="0.9"/>
  <use href="#squircleInner" fill="none" stroke="url(#topHighlight)" stroke-width="2.5"/>

  <g id="glyph">
    <g mask="url(#dotKnockout)">
      <path d="M385,343 A215,215 0 0 1 704,590" fill="none" stroke="#86868B" stroke-width="15" stroke-linecap="round" opacity="0.52"/>
    </g>

    <g mask="url(#dotKnockout)">
      <path d="M616,424 L346,506 L468,566 L528,686 Z"
            fill="#FFFFFF" stroke="#1D1D1F" stroke-width="26"
            stroke-linecap="round" stroke-linejoin="round"/>
      <line x1="468" y1="566" x2="616" y2="424"
            stroke="#86868B" stroke-width="17" stroke-linecap="round"/>
    </g>

    <line x1="362" y1="628" x2="408" y2="582" stroke="#86868B" stroke-width="16" stroke-linecap="round"/>
    <circle cx="674" cy="366" r="21" fill="#0071E3"/>
  </g>
</svg>
"""


def build_swift_launcher_source(project_dir: Path) -> str:
    escaped_project = str(project_dir).replace("\\", "\\\\").replace('"', '\\"')
    return f'''import AppKit
import Foundation

let projectDir = "{escaped_project}"
let pythonBin = projectDir + "/.venv/bin/python"
let logDir = NSHomeDirectory() + "/Library/Logs"
let logFile = logDir + "/creatorhub-studio.log"
let healthURL = URL(string: "http://127.0.0.1:8088/health")!
let studioURL = URL(string: "http://127.0.0.1:8088/studio")!

func isHealthy() -> Bool {{
    let config = URLSessionConfiguration.ephemeral
    config.connectionProxyDictionary = [:]
    config.timeoutIntervalForRequest = 1.0
    config.timeoutIntervalForResource = 1.0
    let session = URLSession(configuration: config)
    let sem = DispatchSemaphore(value: 0)
    var ok = false
    let task = session.dataTask(with: healthURL) {{ _, response, error in
        if error == nil, let http = response as? HTTPURLResponse, http.statusCode == 200 {{
            ok = true
        }}
        sem.signal()
    }}
    task.resume()
    _ = sem.wait(timeout: .now() + 1.2)
    session.invalidateAndCancel()
    return ok
}}

func showAlert(title: String, message: String) {{
    let app = NSApplication.shared
    app.setActivationPolicy(.accessory)
    app.activate(ignoringOtherApps: true)
    let alert = NSAlert()
    alert.messageText = title
    alert.informativeText = message
    alert.alertStyle = .critical
    alert.addButton(withTitle: "好")
    alert.runModal()
}}

func tailLog(lines: Int = 15) -> String {{
    guard let data = try? String(contentsOfFile: logFile, encoding: .utf8) else {{
        return "(暂无日志输出)"
    }}
    let all = data.split(separator: "\\n", omittingEmptySubsequences: false)
    let slice = all.suffix(lines).joined(separator: "\\n").trimmingCharacters(in: .whitespacesAndNewlines)
    return slice.isEmpty ? "(暂无日志输出)" : slice
}}

if !isHealthy() {{
    let fm = FileManager.default
    try? fm.createDirectory(atPath: logDir, withIntermediateDirectories: true)

    guard fm.isExecutableFile(atPath: pythonBin) else {{
        showAlert(
            title: "CreatorHub 一键发布启动失败",
            message: "无法访问工程目录或缺少 Python 虚拟环境：\\n\\(pythonBin)\\n\\n如果系统刚才弹窗询问“桌面文件夹”权限，请点击允许；若曾误点拒绝，请前往「系统设置 -> 隐私与安全性 -> 文件与文件夹」为「CreatorHub 一键发布」开启“桌面文件夹”权限。"
        )
        exit(1)
    }}

    let spawnPy = """
import os, subprocess, sys
project_dir, log_file = sys.argv[1], sys.argv[2]
env = os.environ.copy()
extra_paths = [
    os.path.join(project_dir, ".venv", "bin"),
    os.path.expanduser("~/.local/bin"),
    "/opt/homebrew/bin",
    "/usr/local/bin",
    "/usr/bin",
    "/bin",
]
cur_path = env.get("PATH", "")
env["PATH"] = ":".join(extra_paths + ([cur_path] if cur_path else []))
env["NO_PROXY"] = "127.0.0.1,localhost"
env["no_proxy"] = "127.0.0.1,localhost"
with open(log_file, "a", encoding="utf-8") as fh:
    subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8088"],
        cwd=project_dir,
        stdin=subprocess.DEVNULL,
        stdout=fh,
        stderr=fh,
        start_new_session=True,
        close_fds=True,
        env=env,
    )
"""

    let proc = Process()
    proc.executableURL = URL(fileURLWithPath: pythonBin)
    proc.arguments = ["-c", spawnPy, projectDir, logFile]
    proc.currentDirectoryURL = URL(fileURLWithPath: projectDir)
    proc.standardInput = FileHandle.nullDevice
    let errPipe = Pipe()
    proc.standardOutput = FileHandle.nullDevice
    proc.standardError = errPipe

    do {{
        try proc.run()
        proc.waitUntilExit()
    }} catch {{
        showAlert(
            title: "CreatorHub 一键发布启动失败",
            message: "无法拉起本地服务进程：\\(error.localizedDescription)"
        )
        exit(1)
    }}

    if proc.terminationStatus != 0 {{
        let errData = errPipe.fileHandleForReading.readDataToEndOfFile()
        let errText = String(data: errData, encoding: .utf8) ?? ""
        showAlert(
            title: "CreatorHub 一键发布启动失败",
            message: "启动脚本返回异常状态 (\\(proc.terminationStatus))：\\n\\(errText)"
        )
        exit(1)
    }}

    var ready = false
    for _ in 0..<50 {{
        if isHealthy() {{
            ready = true
            break
        }}
        Thread.sleep(forTimeInterval: 0.3)
    }}

    if !ready {{
        showAlert(
            title: "CreatorHub 本地服务未就绪",
            message: "等待 http://127.0.0.1:8088/health 超时。\\n\\n最近日志（\\(logFile)）：\\n\\(tailLog())"
        )
        exit(1)
    }}
}}

if !NSWorkspace.shared.open(studioURL) {{
    showAlert(
        title: "无法打开浏览器",
        message: "服务已启动，请手动访问：\\(studioURL.absoluteString)"
    )
    exit(1)
}}
'''


def write_app_bundle() -> None:
    if APP_PATH.exists():
        shutil.rmtree(APP_PATH)

    contents = APP_PATH / "Contents"
    macos_dir = contents / "MacOS"
    res_dir = contents / "Resources"
    macos_dir.mkdir(parents=True, exist_ok=True)
    res_dir.mkdir(parents=True, exist_ok=True)

    plist = f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleDevelopmentRegion</key>
  <string>zh_CN</string>
  <key>CFBundleExecutable</key>
  <string>{EXECUTABLE_NAME}</string>
  <key>CFBundleIconFile</key>
  <string>AppIcon</string>
  <key>CFBundleIdentifier</key>
  <string>{BUNDLE_ID}</string>
  <key>CFBundleInfoDictionaryVersion</key>
  <string>6.0</string>
  <key>CFBundleName</key>
  <string>CreatorHub 一键发布</string>
  <key>CFBundleDisplayName</key>
  <string>CreatorHub 一键发布</string>
  <key>CFBundlePackageType</key>
  <string>APPL</string>
  <key>CFBundleShortVersionString</key>
  <string>1.1</string>
  <key>CFBundleVersion</key>
  <string>2</string>
  <key>LSMinimumSystemVersion</key>
  <string>12.0</string>
  <key>LSUIElement</key>
  <true/>
  <key>NSDesktopFolderUsageDescription</key>
  <string>CreatorHub 一键发布需要访问桌面工程目录以启动本地发布服务并读取待发布素材。</string>
</dict>
</plist>
"""
    (contents / "Info.plist").write_text(plist, encoding="utf-8")

    if WORK_DIR.exists():
        shutil.rmtree(WORK_DIR)
    WORK_DIR.mkdir(parents=True)

    swift_src = WORK_DIR / "Launcher.swift"
    swift_src.write_text(build_swift_launcher_source(PROJECT_DIR), encoding="utf-8")
    bin_path = macos_dir / EXECUTABLE_NAME
    subprocess.run(
        ["/usr/bin/swiftc", "-O", "-target", "arm64-apple-macosx12.0", str(swift_src), "-o", str(bin_path)],
        check=True,
    )


def build_icon() -> None:
    PREVIEW_PNG.parent.mkdir(parents=True, exist_ok=True)
    svg_path = WORK_DIR / "icon.svg"
    svg_path.write_text(build_svg(), encoding="utf-8")

    subprocess.run([RSVG_BIN, "-w", "1024", "-h", "1024", str(svg_path), "-o", str(PREVIEW_PNG)], check=True)

    iconset = WORK_DIR / "AppIcon.iconset"
    iconset.mkdir()
    cache: dict[int, Path] = {}
    for fname, px in ICONSET_SPECS:
        if px not in cache:
            p = iconset / f"_tmp_{px}.png"
            subprocess.run([RSVG_BIN, "-w", str(px), "-h", str(px), str(svg_path), "-o", str(p)], check=True)
            cache[px] = p
        shutil.copyfile(cache[px], iconset / fname)
    for p in cache.values():
        p.unlink(missing_ok=True)

    icns_path = APP_PATH / "Contents/Resources/AppIcon.icns"
    subprocess.run(["iconutil", "-c", "icns", str(iconset), "-o", str(icns_path)], check=True)


def sign_and_sync_bundles() -> None:
    subprocess.run(
        ["/usr/bin/codesign", "--force", "--deep", "--sign", "-", "--identifier", BUNDLE_ID, str(APP_PATH)],
        check=True,
    )
    subprocess.run(
        ["/usr/bin/codesign", "--verify", "--deep", "--strict", "--verbose=2", str(APP_PATH)],
        check=True,
    )
    subprocess.run(["/usr/bin/tccutil", "reset", "SystemPolicyDesktopFolder", BUNDLE_ID], check=False)

    if OUTPUTS_DIR.exists():
        if OLD_OUTPUT_APP_PATH.exists():
            shutil.rmtree(OLD_OUTPUT_APP_PATH)
        if OUTPUT_APP_PATH.exists():
            shutil.rmtree(OUTPUT_APP_PATH)
        subprocess.run(["/usr/bin/ditto", str(APP_PATH), str(OUTPUT_APP_PATH)], check=True)
        subprocess.run(
            ["/usr/bin/codesign", "--verify", "--deep", "--strict", "--verbose=2", str(OUTPUT_APP_PATH)],
            check=True,
        )
        subprocess.run([LSREGISTER_BIN, "-f", str(OUTPUT_APP_PATH)], check=False)

    subprocess.run(["/usr/bin/touch", str(APP_PATH)], check=True)
    subprocess.run([LSREGISTER_BIN, "-f", str(APP_PATH)], check=False)
    shutil.rmtree(WORK_DIR, ignore_errors=True)


def main() -> None:
    write_app_bundle()
    build_icon()
    sign_and_sync_bundles()
    print(f"Built & signed: {APP_PATH}")
    if OUTPUT_APP_PATH.exists():
        print(f"Synced bundle: {OUTPUT_APP_PATH}")


if __name__ == "__main__":
    main()
